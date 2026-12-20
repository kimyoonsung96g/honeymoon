"""구글 호텔 파싱 검사 — 화면 통화 판정과 조식 문구 인식.

실제 구글 호텔을 열지 않고, 2026-12-20 조회에서 나온 화면 문구로 확인한다.
    python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import check_prices as cp  # noqa: E402

try:
    import quickjs  # type: ignore
except Exception:  # pragma: no cover - quickjs 없으면 건너뛴다
    quickjs = None


class GoogleCurrencyTest(unittest.TestCase):
    def test_krw_page_with_sponsored_usd_is_ok(self):
        # 12-20 화면: 본문에 스폰서 호텔 카드 US$ 4회가 섞여 들어와도 표시 통화는 KRW
        self.assertTrue(cp.gh_cur_ok({"cur": "KRW", "won": 55, "usd": 4}))

    def test_usd_page_is_not_ok(self):
        self.assertFalse(cp.gh_cur_ok({"cur": "USD", "won": 0, "usd": 0}))

    def test_falls_back_to_counts_when_no_currency_label(self):
        self.assertTrue(cp.gh_cur_ok({"won": 10, "usd": 0}))
        self.assertFalse(cp.gh_cur_ok({"won": 10, "usd": 1}))
        self.assertFalse(cp.gh_cur_ok({"won": 0, "usd": 0}))

    def test_currency_label_in_error(self):
        self.assertEqual(cp.gh_cur_label({"cur": "USD"}), "USD")
        self.assertEqual(cp.gh_cur_label({}), "미상")

    @unittest.skipUnless(quickjs, "quickjs 없음")
    def test_extract_js_reads_currency_label(self):
        def run(body):
            ctx = quickjs.Context()
            ctx.eval("var document={body:{innerText:%r, querySelectorAll:function(){return [];}},"
                     "querySelectorAll:function(){return [];}, querySelector:function(){return null;}};" % body)
            return json.loads(ctx.eval("JSON.stringify((" + cp.GH_EXTRACT_JS + ")({ci: '2027년 9월 10일'}))"))

        o = run("스폰서· Expedia.com | 뉴서울호텔 | US$123\nZoëtry Mallorca ₩449,074\n"
                "2027년 9월 10일~14일\n통화\u200bKRW\n")
        self.assertEqual(o["cur"], "KRW")
        self.assertEqual((o["won"], o["usd"]), (1, 1))
        self.assertTrue(o["date_ok"])
        self.assertTrue(cp.gh_cur_ok(o))

        o2 = run("결과 없음\n통화\u200bUSD\n")
        self.assertEqual(o2["cur"], "USD")
        self.assertFalse(cp.gh_cur_ok(o2))


class GoogleBreakfastTextTest(unittest.TestCase):
    def test_room_line_says_achim_siksa(self):
        # 구글 호텔 객실 요금 줄은 '아침식사'로 표시한다 (2026-12 확인)
        self.assertTrue(cp.gh_is_breakfast(
            "더블룸, 테라스 (포넨트)더블 사이즈 침대 1개 · 아침식사₩533,655₩599,643₩2,398,573사이트 방문"))

    def test_provider_card_says_josik_poham(self):
        self.assertTrue(cp.gh_is_breakfast("Stayforlong | Stayforlong 조식 포함 ₩475,759 사이트 방문"))

    def test_excluded_when_breakfast_not_included(self):
        self.assertFalse(cp.gh_is_breakfast("스탠다드룸 · 아침식사 불포함₩203,982₩224,390₩673,169사이트 방문"))
        self.assertFalse(cp.gh_is_breakfast("스탠다드룸 · 조식 별도 ₩203,982₩224,390₩673,169사이트 방문"))
        self.assertFalse(cp.gh_is_breakfast("스탠다드룸 무료 취소 기한: 9월 9일 ₩203,988₩224,396₩673,187사이트 방문"))

    def test_all_inclusive_is_not_plain_breakfast(self):
        self.assertFalse(cp.gh_is_breakfast("주니어 스위트 · 올인클루시브 아침식사 ₩1,000,000사이트 방문"))


if __name__ == "__main__":
    unittest.main()
