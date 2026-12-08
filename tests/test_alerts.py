"""ntfy 알림 문구·대상 일정 검사 — 일정 표기, '내 예약가 대비' 차액, 일정 2만 알림.

실제 사이트를 열지 않고 모의 put으로 알림 문구와 알림 대상이 만들어지는지 확인한다.
    python3 -m unittest discover -s tests -v
"""
import os
import re
import sys
import unittest
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import check_prices as cp  # noqa: E402

INDEX = os.path.join(ROOT, "docs", "index.html")

# 모의 조회가(원) — 부킹닷컴 표의 조건별 값
FAKE_PRICES = {"breakfast": 3000000, "fc": 2900000, "ro": 2800000, "ai": 4000000, "ai_fc": 4100000}


def booked_from_index():
    """docs/index.html의 DEFAULT_HOTEL_ACTUAL 상수에서 (tag, 호텔 id) -> 유로 금액을 뽑는다."""
    with open(INDEX, encoding="utf-8") as f:
        html = f.read()
    tags = {"DEFAULT_HOTEL_ACTUAL": "", "S2_DEFAULT_HOTEL_ACTUAL": "s2_", "S3_DEFAULT_HOTEL_ACTUAL": "s3_"}
    out = {}
    for name, tag in tags.items():
        m = re.search(r"const " + name + r"\s*=\s*\{(.*?)\};", html, re.S)
        assert m, name + " 를 docs/index.html에서 찾지 못함"
        for hid, val in re.findall(r"'(\d)'\s*:\s*\{v\s*:\s*'([\d.]+)'\s*,\s*cur\s*:\s*'[A-Z]+'\s*\}", m.group(1)):
            out[(tag, hid)] = float(val)
    return out


class SchedHeadTest(unittest.TestCase):
    def test_schedule_names(self):
        self.assertEqual(cp.sched_head("", "9/6~9/10"), "일정 1 · 9/6~9/10")
        self.assertEqual(cp.sched_head("s2_", "9/12~9/16"), "일정 2 · 9/12~9/16")
        self.assertEqual(cp.sched_head("s3_", "9/15~9/18"), "일정 3 · 9/15~9/18")

    def test_without_dates(self):
        self.assertEqual(cp.sched_head(""), "일정 1")
        self.assertEqual(cp.sched_head("s2_"), "일정 2")
        self.assertEqual(cp.sched_head("s3_"), "일정 3")

    def test_url_dates(self):
        self.assertEqual(cp.url_dates("https://www.kayak.co.kr/cars/PMI/2027-09-10-12h/2027-09-14-12h?sort=price_a"),
                         "9/10~9/14")
        self.assertEqual(cp.url_dates("https://www.google.com/travel/flights?q=Flights%20to%20PMI%20from%20BCN%20on%202027-09-10"),
                         "9/10")
        self.assertEqual(cp.url_dates("https://example.com/no-date"), "")


class AlertLineTest(unittest.TestCase):
    def test_label_only_when_no_schedule(self):
        self.assertEqual(cp.alert_line("", "Ohla Eixample", 2000000, 1900000),
                         "[Ohla Eixample] 2,000,000 -> 1,900,000 KRW")

    def test_schedule_prefix_each_plan(self):
        self.assertEqual(cp.alert_line("일정 1 · 9/6~9/10", "Ohla Eixample", 2000000, 1900000),
                         "[일정 1 · 9/6~9/10 | Ohla Eixample] 2,000,000 -> 1,900,000 KRW")
        self.assertEqual(cp.alert_line("일정 2 · 9/12~9/16", "Google Zoëtry Mallorca", 2542635, 2256264),
                         "[일정 2 · 9/12~9/16 | Google Zoëtry Mallorca] 2,542,635 -> 2,256,264 KRW")
        self.assertEqual(cp.alert_line("일정 3 · 9/8~9/12", "Google Zoëtry Mallorca 올인클루시브", 5000000, 4200000),
                         "[일정 3 · 9/8~9/12 | Google Zoëtry Mallorca 올인클루시브] 5,000,000 -> 4,200,000 KRW")

    def test_booked_difference(self):
        self.assertEqual(
            cp.alert_line("일정 2 · 9/12~9/16", "Google Zoëtry Mallorca", 2542635, 2256264, 3733220),
            "[일정 2 · 9/12~9/16 | Google Zoëtry Mallorca] 2,542,635 -> 2,256,264 KRW "
            "(내 예약가 3,733,220원 대비 -1,476,956원)")
        # 조회가가 예약가보다 비싸면 +, 같으면 부호 없음
        self.assertTrue(cp.alert_line("일정 1 · 9/6~9/10", "Ohla Eixample", 1900000, 1850000, 1800000)
                        .endswith("(내 예약가 1,800,000원 대비 +50,000원)"))
        self.assertTrue(cp.alert_line("일정 1 · 9/6~9/10", "Ohla Eixample", 1900000, 1850000, 1850000)
                        .endswith("(내 예약가 1,850,000원 대비 0원)"))


class BookedMatchesIndexTest(unittest.TestCase):
    def test_booked_eur_matches_index_html(self):
        want = booked_from_index()
        got = {(tag, hid): eur for (tag, hid), (eur, _cond) in cp.BOOKED_EUR.items()}
        self.assertEqual(got, want)

    def test_booked_condition_keys_are_known(self):
        for cond in {c for _e, c in cp.BOOKED_EUR.values()}:
            self.assertIn(cond, set(cp.BOOKED_COND.values()))


def fake_run_hotels(tag, hotels, off_map=None, put=None, prices=None, store=None,
                   google=None, when=None):
    """track_hotels를 사이트 조회 없이 돌린다. put을 주면 그 put으로 기록하고, 없으면 put 호출만 모은다.
    google을 주면 구글 호텔 조회 결과로 쓴다(없으면 조회 실패로 둔다)."""
    calls = []

    def collect(rec, key, val, err_key, err, label, sched="", booked=None, tag=None, alert=True):
        calls.append({"key": key, "label": label, "sched": sched, "booked": booked,
                      "tag": tag, "alert": alert})

    sink = put if put is not None else collect

    def fake_rows(page, h, hid, tag_):
        return ([{"fake": True}], None)

    def fake_analyze(rows, room):
        return (dict(prices or FAKE_PRICES), "모의 객실", ["모의 객실"])

    orig = (cp.fetch_booking_rows, cp.analyze_rows, cp.google_hotel)
    cp.fetch_booking_rows, cp.analyze_rows = fake_rows, fake_analyze
    cp.google_hotel = lambda page, hid, h, tag_: google or (None, "테스트: 구글 호텔 생략")
    try:
        cp.track_hotels(None, hotels, off_map or {}, {} if store is None else store, {}, tag,
                        when or datetime(2026, 11, 30, 9, 0), sink)
    finally:
        cp.fetch_booking_rows, cp.analyze_rows, cp.google_hotel = orig
    return calls


class TrackHotelsTest(unittest.TestCase):
    def setUp(self):
        self._rate = cp.EUR_KRW
        cp.EUR_KRW = 1475

    def tearDown(self):
        cp.EUR_KRW = self._rate

    def test_each_plan_gets_its_own_schedule_label(self):
        for tag, hotels, num in (("", cp.HOTELS, "일정 1"), ("s2_", cp.HOTELS_S2, "일정 2"),
                                 ("s3_", cp.HOTELS_S3, "일정 3")):
            calls = fake_run_hotels(tag, hotels)
            self.assertTrue(calls, f"{num}: put 호출이 없음")
            seen = set()
            for c in calls:
                h = next(h for h in hotels.values() if h["name"] in c["label"])
                self.assertEqual(c["sched"], f"{num} · {h['dates']}", f"{num} {c['label']} {c['key']}")
                # 알림 대상 판단은 sched 문자열이 아니라 이 tag로 한다(한 곳이라도 빠지면 알림이 새거나 사라짐)
                self.assertEqual(c["tag"], tag, f"{num} {c['label']} {c['key']}")
                seen.add(h["name"])
            self.assertEqual(seen, {h["name"] for h in hotels.values()})

    def test_booked_price_reaches_the_matching_condition_only(self):
        for tag, hotels in (("", cp.HOTELS), ("s2_", cp.HOTELS_S2), ("s3_", cp.HOTELS_S3)):
            for c in fake_run_hotels(tag, hotels):
                # put에는 호텔 id가 없으므로 라벨(호텔명)로 호텔을 찾아 기대값을 만든다
                him = next(hid for hid, h in hotels.items() if h["name"] in c["label"])
                eur, cond = cp.BOOKED_EUR.get((tag, him), (None, None))
                want = round(eur * 1475) if eur and cp.BOOKED_COND.get(c["key"]) == cond else None
                self.assertEqual(c["booked"], want, f"{tag} {him} {c['key']}")


class TrackExtrasTest(unittest.TestCase):
    def test_flight_uses_name_date_and_car_uses_url_date(self):
        calls = []

        def put(rec, key, val, err_key, err, label, sched="", booked=None, tag=None, alert=True):
            calls.append({"label": label, "sched": sched, "tag": tag})

        orig_flight, orig_car = cp.fetch_flight, cp.fetch_car
        cp.fetch_flight = lambda page, url, key: (None, "테스트")
        cp.fetch_car = lambda page, url, key, prev: (None, "테스트")
        try:
            cp.track_extras(None, cp.EXTRAS, {}, "", datetime(2026, 11, 30, 9, 0), put)
        finally:
            cp.fetch_flight, cp.fetch_car = orig_flight, orig_car
        by_label = {c["label"]: c for c in calls}
        self.assertEqual(by_label["바르셀로나→마요르카 9/10"]["sched"], "일정 1")          # 이름에 이미 날짜
        self.assertEqual(by_label["마요르카 렌터카 자동 최저가 (4일)"]["sched"], "일정 1 · 9/10~9/14")  # URL에서 채움
        self.assertTrue(all(c["tag"] == "" for c in calls), "track_extras가 tag를 put에 넘기지 않음")

    def test_schedule2_extras_carry_its_tag(self):
        calls = []

        def put(rec, key, val, err_key, err, label, sched="", booked=None, tag=None, alert=True):
            calls.append({"label": label, "sched": sched, "tag": tag})

        orig_flight, orig_car = cp.fetch_flight, cp.fetch_car
        cp.fetch_flight = lambda page, url, key: (None, "테스트")
        cp.fetch_car = lambda page, url, key, prev: (None, "테스트")
        try:
            cp.track_extras(None, cp.EXTRAS_S2, {}, "s2_", datetime(2026, 11, 30, 9, 0), put)
        finally:
            cp.fetch_flight, cp.fetch_car = orig_flight, orig_car
        self.assertTrue(calls)
        for c in calls:
            self.assertEqual(c["tag"], "s2_", c["label"])
            self.assertTrue(c["sched"].startswith("일정 2"), c["label"])


class AlertFilterTest(unittest.TestCase):
    """ntfy 알림은 일정 2만 나가고, 일정 1·3은 가격만 기록되는지 확인한다."""

    def setUp(self):
        self._rate = cp.EUR_KRW
        cp.EUR_KRW = 1475

    def tearDown(self):
        cp.EUR_KRW = self._rate

    def test_alert_tags_are_schedule2_only(self):
        self.assertEqual(cp.ALERT_TAGS, {"s2_"})
        self.assertTrue(cp.alert_enabled("s2_"))
        for tag in ("", "s3_", None):
            self.assertFalse(cp.alert_enabled(tag), tag)

    def test_only_schedule2_alerts_after_a_drop(self):
        high = {k: v + 100000 for k, v in FAKE_PRICES.items()}  # 어제(10만 원 비싼) 값
        got = {}
        for tag, hotels, num in (("", cp.HOTELS, "일정 1"), ("s2_", cp.HOTELS_S2, "일정 2"),
                                 ("s3_", cp.HOTELS_S3, "일정 3")):
            store, alerts = {}, []
            fake_run_hotels(tag, hotels, prices=high, store=store, put=cp.make_put([], "2026-12-05"))
            fake_run_hotels(tag, hotels, prices=FAKE_PRICES, store=store,
                            put=cp.make_put(alerts, "2026-12-06"))
            got[num] = (store, alerts)
        self.assertEqual(got["일정 1"][1], [], "일정 1 알림이 만들어짐")
        self.assertEqual(got["일정 3"][1], [], "일정 3 알림이 만들어짐")
        self.assertTrue(got["일정 2"][1], "일정 2 알림이 없음")
        for line in got["일정 2"][1]:
            self.assertTrue(line.startswith("[일정 2 · "), line)
            self.assertIn(" -> ", line)
        # 일정 1·3도 기록은 그대로 남는다(다음 조회의 비교 기준·화면 표시)
        self.assertTrue(got["일정 1"][0])
        self.assertTrue(got["일정 3"][0])

    def test_small_drop_is_not_alerted_even_for_schedule2(self):
        alerts = []
        put = cp.make_put(alerts, "2026-12-06")
        hotel = cp.HOTELS_S2["1"]
        store = {"1": {"method": "rows-v6", "gh_method": "gh-entity-v1",
                       "history": [{"date": "2026-12-05", "krw": 3000000 + 29999}]}}
        fake_run_hotels("s2_", {"1": hotel}, prices={**FAKE_PRICES, "breakfast": 3000000}, store=store, put=put)
        self.assertEqual(alerts, [])

    def test_make_put_with_explicit_tags(self):
        alerts = []
        put = cp.make_put(alerts, "2026-12-06", tags={""})
        rec = {"history": [{"date": "2026-12-05", "krw": 3000000}]}
        put(rec, "history", 2000000, "last_error", None, "Ohla Eixample", sched="일정 1 · 9/6~9/10", tag="")
        put(rec, "history", 2000000, "last_error", None, "Ohla Eixample", sched="일정 2 · 9/8~9/12", tag="s2_")
        self.assertEqual(len(alerts), 1)
        self.assertTrue(alerts[0].startswith("[일정 1 · "))


# 구글 호텔 조식 포함 요금(올인 표시 없음) 모의 응답 — (금액, 조건문구, 객실명, 예약사이트)
def gh_breakfast(bf, fc=None):
    return ({"breakfast": [(bf, "조식 포함 · 무료 취소", "Ponent Double", "Booking.com")],
             "fc": [((fc if fc is not None else bf), "조식 포함 · 무료 취소", "Ponent Double", "Booking.com")],
             "ai": []}, None)


class AiConversionTest(unittest.TestCase):
    """조에트리(올인클루시브 숙소)는 구글 조식 포함가 + 올인 차액(€360/박)을 더한 환산가로만 알린다."""

    def setUp(self):
        self._r, self._pr = cp.EUR_KRW, cp.EUR_KRW_PREV
        cp.EUR_KRW, cp.EUR_KRW_PREV = 1426, 1426

    def tearDown(self):
        cp.EUR_KRW, cp.EUR_KRW_PREV = self._r, self._pr

    def test_uplift_is_360_per_night(self):
        h = cp.HOTELS_S2["2"]
        self.assertTrue(h.get("all_inclusive"))
        self.assertEqual(h["nights"], 4)
        self.assertEqual(cp.ai_uplift_krw(h), 1440 * 1426)          # 4박 +€1,440
        self.assertEqual(cp.ai_uplift_krw(h), 2053440)
        self.assertEqual(cp.ai_uplift_krw({"nights": 3}), 360 * 3 * 1426)
        self.assertEqual(cp.ai_conv_label(h), "Google Zoëtry Mallorca 올인 환산(조식 포함+€1,440)")

    def test_converted_value_matches_the_brief_example(self):
        # 2026-12-08 실제 값: 구글 조식 포함 1,977,184원 · EUR_KRW 1,426 · 일정 2 올인 예약가 €2,557
        conv = 1977184 + cp.ai_uplift_krw(cp.HOTELS_S2["2"])
        self.assertEqual(conv, 4030624)
        booked = round(2557 * 1426)
        self.assertEqual(booked, 3646282)
        self.assertEqual(
            cp.alert_line("일정 2 · 9/12~9/16", cp.ai_conv_label(cp.HOTELS_S2["2"]),
                          4153440, 4053440, booked),
            "[일정 2 · 9/12~9/16 | Google Zoëtry Mallorca 올인 환산(조식 포함+€1,440)] "
            "4,153,440 -> 4,053,440 KRW (내 예약가 3,646,282원 대비 +407,158원)")

    def test_only_one_google_alert_and_it_is_the_all_in_price(self):
        hotels = {"2": cp.HOTELS_S2["2"]}
        store, alerts = {}, []
        # 첫날: 비교 기준이 없어 알림 없음. 조식 포함·무료취소는 기록만
        fake_run_hotels("s2_", hotels, prices=FAKE_PRICES, store=store,
                        google=gh_breakfast(2100000, 2200000), when=datetime(2026, 12, 8, 9, 0),
                        put=cp.make_put(alerts, "2026-12-08"))
        rec = store["2"]
        self.assertEqual(alerts, [])
        self.assertEqual(rec["gh_history"][-1]["krw"], 2100000)
        self.assertEqual(rec["gh_fc_history"][-1]["krw"], 2200000)
        self.assertEqual(rec["gh_ai_conv_history"][-1]["krw"], 2100000 + 2053440)

        # 둘째날: 조식 포함·무료취소가 함께 내려도 알림은 올인 환산 한 줄뿐
        alerts2 = []
        fake_run_hotels("s2_", hotels, prices=FAKE_PRICES, store=store,
                        google=gh_breakfast(2000000, 2100000), when=datetime(2026, 12, 9, 9, 0),
                        put=cp.make_put(alerts2, "2026-12-09"))
        gh = [a for a in alerts2 if "Google" in a]
        self.assertEqual(len(gh), 1, alerts2)
        self.assertTrue(gh[0].startswith("[일정 2 · 9/12~9/16 | Google Zoëtry Mallorca 올인 환산(조식 포함+€1,440)] "), gh[0])
        self.assertIn("4,153,440 -> 4,053,440 KRW", gh[0])
        self.assertIn("(내 예약가 3,646,282원 대비 +407,158원)", gh[0])
        self.assertFalse([a for a in alerts2 if "무료취소" in a or a.endswith("Mallorca] 2,200,000 -> 2,100,000 KRW")], alerts2)
        # 기록은 그대로 남는다(화면·다음 조회의 비교 기준)
        self.assertEqual(rec["gh_history"][-1]["krw"], 2000000)
        self.assertEqual(rec["gh_fc_history"][-1]["krw"], 2100000)

    def test_seed_from_yesterdays_breakfast_price(self):
        # 새 기록을 처음 만들 때는 직전 조회(어제)의 조식 포함가를 어제 환율로 환산해 이어 둔다
        cp.EUR_KRW, cp.EUR_KRW_PREV = 1426, 1427
        rec = {"gh_history": [{"date": "2026-12-07", "krw": 2200785},
                             {"date": "2026-12-08", "krw": 1977184}]}
        cp.seed_ai_conv(rec, cp.HOTELS_S2["2"], "2026-12-09")
        self.assertEqual(rec["gh_ai_conv_history"],
                         [{"date": "2026-12-08", "krw": 1977184 + 1440 * 1427}])
        # 이미 기록이 있으면 건드리지 않는다
        cp.seed_ai_conv(rec, cp.HOTELS_S2["2"], "2026-12-09")
        self.assertEqual(len(rec["gh_ai_conv_history"]), 1)

    def test_non_all_inclusive_hotel_keeps_plain_google_alerts(self):
        hotels = {"1": cp.HOTELS_S2["1"]}
        store, alerts = {}, []
        fake_run_hotels("s2_", hotels, prices=FAKE_PRICES, store=store,
                        google=gh_breakfast(2100000), when=datetime(2026, 12, 8, 9, 0),
                        put=cp.make_put(alerts, "2026-12-08"))
        alerts2 = []
        fake_run_hotels("s2_", hotels, prices=FAKE_PRICES, store=store,
                        google=gh_breakfast(2000000), when=datetime(2026, 12, 9, 9, 0),
                        put=cp.make_put(alerts2, "2026-12-09"))
        self.assertNotIn("gh_ai_conv_history", store["1"])
        self.assertTrue(any("Google Ohla Eixample] 2,100,000 -> 2,000,000 KRW" in a for a in alerts2), alerts2)


if __name__ == "__main__":
    unittest.main()
