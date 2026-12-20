#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
신혼여행 가격 자동 추적 (GitHub Actions에서 매일 자동 실행)

실행할 때마다 공개 환율 API(frankfurter → open.er-api)에서 EUR→KRW 환율을 받아
prices.json의 eur_krw / eur_krw_date에 저장한다 (실패하면 저장값, 그다음 1475).

일정 1(9/6~9/18)과 일정 2(9/8~9/22), 일정 3(9/8~9/22 · 마요르카→세비야→포르투→바르셀로나)를 함께 조회한다.
일정 2·3은 같은 호텔·객실 기준 날짜만 바꾼 값이고, 같은 날짜(9/15~9/18 포르투 등)는 앞선 결과를 그대로 재사용해 중복 요청을 줄인다.

호텔(부킹닷컴): 호텔 페이지의 '객실 표'를 한 줄씩 읽어서 조건별 최저가를 구함
  - 조식 포함 / 조식 포함 + 무료 취소 / 조식 미포함 / 올인클루시브
  (부킹닷컴 주소의 필터는 호텔 페이지에서 적용되지 않아서, 표의 조건 문구로 직접 구분)
호텔(구글 호텔): 견적서와 같은 객실의 조식 포함 / 올인클루시브 표시 요금만 읽음 (카약은 자동 조회 차단으로 제외)
호텔(공식 홈페이지): 올라·조에트리·투림(eMascaró 엔진), 아코르(ALL 회원가),
  세비야 센터·원샷·페스타나(mirai 엔진)의 무료 취소·조식 포함 요금
  - mirai는 예약 내용을 URL에 실어 열고, 방 카드에서 '무료 취소'와 '조식 포함'을 클릭해 고른 뒤 금액을 읽음
항공(구글 항공편): 검색 결과 목록의 편도 최저가 + 위탁 수하물 1개(20kg) 요금 x 2인
  - 구글 항공편의 '수하물' 필터는 기내 수하물만 지원하고 위탁 수하물 필터가 없어서,
    최저가 항공편의 예약 화면에 구글이 표시하는 '첫 번째 위탁 수하물 비용'을 더한다 (2026-11 확인)
렌터카(카약): 마요르카 4일 최저가 (자동 변속기, 광고 제외)

결과: docs/prices.json / 확인용 화면 글자: debug/ 폴더
가격이 3만 원 이상 내려가면 휴대폰 푸시 알림 (ntfy 앱, NTFY_TOPIC 설정 시)
  - 알림은 일정 2만 보낸다(2026-12-06 요청). 일정 1·3은 가격을 기록하고 화면에 표시만 한다.
  - 조에트리 마요르카(올인클루시브 숙소)는 구글이 조식 포함 요금만 주므로, 공식 홈페이지에서 확인한
    무료취소 기준 차액(+€360/박, 4박 +€1,440)을 더한 '올인클루시브 환산가'로 한 번만 알린다(2026-12-09 요청).
    구글의 조식 포함 원본(gh_history·gh_fc_history)은 화면·기록용으로만 남기고 그 값으로는 알리지 않는다.
"""
import base64, json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
BASE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(BASE, "docs", "prices.json")
DEBUG_DIR = os.path.join(BASE, "debug")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
DROP_ALERT_KRW = 30000  # 이 금액 이상 내려가면 알림

# ntfy 푸시를 보낼 일정(track_hotels/track_extras의 tag). ''=일정 1, 's2_'=일정 2, 's3_'=일정 3.
# 일정 1·3은 예전처럼 가격 기록과 화면 표시를 모두 하되 알림만 보내지 않는다.
ALERT_TAGS = {"s2_"}

BQ = "&group_adults=2&no_rooms=1&selected_currency=KRW"
KQ = "/2adults?fs=freebies=free-breakfast"
HOTELS = {
    "1": {"name": "Ohla Eixample", "dates": "9/6~9/10", "nights": 4, "room": ["Essential", "에센셜", "=더블룸"],
          "k_room": (["더블룸", "Double Room"], ["디럭스", "Deluxe", "수페리어", "Superior", "스위트", "Suite", "트윈", "Twin"]),
          "g_room": (["더블룸", "Double Room"], ["수페리어", "슈페리어", "디럭스", "Deluxe", "트윈", "Twin", "스위트", "Suite", "싱글", "Single"]),
          "gh_name": ["Hotel Ohla Eixample Barcelona", "Ohla Eixample Barcelona"],
          "booking": "https://www.booking.com/hotel/es/ohla-eixample.ko.html?checkin=2027-09-06&checkout=2027-09-10" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/Ohla-Eixample,Barcelona,Spain-c22567-h2502753-details/2027-09-06/2027-09-10" + KQ},
    "2": {"name": "Zoëtry Mallorca", "dates": "9/10~9/14", "nights": 4, "room": ["=포넨트 더블룸", "Ponent Double", "Double Ponent"],
          "k_room": (["Ponent", "포넨트"], ["스위트", "Suite", "주니어", "Junior", "디럭스", "Deluxe"]),
          "g_room": (["Ponent", "포넨트"], ["스위트", "Suite", "주니어", "Junior", "디럭스", "Deluxe"]),
          "gh_name": ["Zoëtry Mallorca", "Zoetry Mallorca"],
          "booking": "https://www.booking.com/hotel/es/hotel-sa-torre-mallorca.ko.html?checkin=2027-09-10&checkout=2027-09-14" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/Zoetry-Mallorca-Wellness-Spa,Llucmajor,Spain-h2495579-details/2027-09-10/2027-09-14" + KQ,
          "all_inclusive": True},
    "3": {"name": "Mercure Porto Centro", "dates": "9/14~9/17", "nights": 3, "room": ["Standard Double", "스탠다드 더블"],
          "k_room": (["Superior Double", "슈페리어 더블", "슈피리어룸, 더블", "슈피리어 더블"], ["Twin", "트윈", "Family", "패밀리", "Suite", "스위트"]),
          "g_room": (["슈페리어룸", "Superior Double", "슈페리어 더블"], ["싱글", "트윈", "트리플", "스위트", "패밀리", "Twin", "Single", "Triple", "Suite", "Family"]),
          "gh_name": ["호텔 머큐어 포르토 센트로", "Mercure Porto Centro Santa Catarina", "Hotel Mercure Porto Centro"],
          "booking": "https://www.booking.com/hotel/pt/mercure-batalha-porto.ko.html?checkin=2027-09-14&checkout=2027-09-17" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/Mercure-Porto-Centro-Santa-Catarina,Porto,Portugal-c22089-h74862-details/2027-09-14/2027-09-17" + KQ},
    "4": {"name": "TURIM Boulevard", "dates": "9/17~9/18", "nights": 1, "room": ["=수페리어 더블룸", "=Superior Double Room"],
          "k_room": (["슈피리어 더블룸", "슈페리어 더블룸", "수페리어 더블룸", "Superior Double"], ["Twin", "트윈"]),
          "g_room": (["Superior", "슈페리어", "수페리어"], ["Twin", "트윈", "싱글", "Single"]),
          "gh_name": ["TURIM Boulevard Hotel", "TURIM Boulevard Hotel Lisbon"],
          "booking": "https://www.booking.com/hotel/pt/turim-boulevard.ko.html?checkin=2027-09-17&checkout=2027-09-18" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/TURIM-Boulevard-Hotel,Lisbon,Portugal-c21721-h4855678-details/2027-09-17/2027-09-18" + KQ},
}


# ---------------- 일정 2 (2027-09-08~09-22, 14박 · 11/27 여행사 견적서 기준) ----------------
# 바르셀로나 9/8~9/12(4박) · 마요르카 9/12~9/16(4박) · 세비야 9/16~9/19(3박) · 포르투 9/19~9/22(3박)
HOTELS_S2 = {
    "1": {"name": "Ohla Eixample", "dates": "9/8~9/12", "nights": 4, "room": ["Essential", "에센셜", "=더블룸"],
          "k_room": (["더블룸", "Double Room"], ["디럭스", "Deluxe", "수페리어", "Superior", "스위트", "Suite", "트윈", "Twin"]),
          "g_room": (["더블룸", "Double Room"], ["수페리어", "슈페리어", "디럭스", "Deluxe", "트윈", "Twin", "스위트", "Suite", "싱글", "Single"]),
          "gh_name": ["Hotel Ohla Eixample Barcelona", "Ohla Eixample Barcelona"],
          "gh": ("Hotel Ohla Eixample Barcelona", "2027-09-08", "2027-09-12"),
          "booking": "https://www.booking.com/hotel/es/ohla-eixample.ko.html?checkin=2027-09-08&checkout=2027-09-12" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/Ohla-Eixample,Barcelona,Spain-c22567-h2502753-details/2027-09-08/2027-09-12" + KQ},
    "2": {"name": "Zoëtry Mallorca", "dates": "9/12~9/16", "nights": 4, "room": ["=포넨트 더블룸", "Ponent Double", "Double Ponent"],
          "k_room": (["Ponent", "포넨트"], ["스위트", "Suite", "주니어", "Junior", "디럭스", "Deluxe"]),
          "g_room": (["Ponent", "포넨트"], ["스위트", "Suite", "주니어", "Junior", "디럭스", "Deluxe"]),
          "gh_name": ["Zoëtry Mallorca", "Zoetry Mallorca"],
          "gh": ("Zoetry Mallorca", "2027-09-12", "2027-09-16"),
          "booking": "https://www.booking.com/hotel/es/hotel-sa-torre-mallorca.ko.html?checkin=2027-09-12&checkout=2027-09-16" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/Zoetry-Mallorca-Wellness-Spa,Llucmajor,Spain-h2495579-details/2027-09-12/2027-09-16" + KQ,
          "all_inclusive": True},
    "3": {"name": "Hotel Sevilla Center", "dates": "9/16~9/19", "nights": 3, "room": ["Standard", "스탠다드", "더블", "Double"],
          "k_room": (["Standard", "스탠다드"], ["Suite", "스위트", "Junior", "주니어", "Triple", "트리플"]),
          "g_room": (["Standard", "스탠다드"], ["Suite", "스위트", "Junior", "주니어", "Triple", "트리플", "Single", "싱글"]),
          "gh_name": ["Hotel Sevilla Center", "호텔 세비야 센터"],
          "gh": ("Hotel Sevilla Center", "2027-09-16", "2027-09-19"),
          "booking": "https://www.booking.com/hotel/es/sevillacenter.ko.html?checkin=2027-09-16&checkout=2027-09-19" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/Hotel-Sevilla-Center,Seville,Spain-h45843-details/2027-09-16/2027-09-19" + KQ},
    "4": {"name": "One Shot Aliados Goldsmith", "dates": "9/19~9/22", "nights": 3, "room": ["Standard", "스탠다드"],
          "k_room": (["Standard", "스탠다드"], ["Superior", "수페리어", "슈페리어", "Deluxe", "디럭스", "Suite", "스위트"]),
          "g_room": (["Standard", "스탠다드"], ["Superior", "수페리어", "슈페리어", "Deluxe", "디럭스", "Suite", "스위트", "Single", "싱글"]),
          "gh_name": ["One Shot Aliados Goldsmith"],
          "gh": ("One Shot Aliados Goldsmith", "2027-09-19", "2027-09-22"),
          "booking": "https://www.booking.com/hotel/pt/one-shot-aliados-goldsmith-12.ko.html?checkin=2027-09-19&checkout=2027-09-22" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/One-Shot-Aliados-Goldsmith,Porto,Portugal-c22089-h4293956-details/2027-09-19/2027-09-22" + KQ},
}


# ---------------- 일정 3 (2027-09-08~09-22, 14박) ----------------
# 바르셀로나 입국(9/8) → 당일 마요르카 이동 · 마요르카 9/8~9/12(4박) · 세비야 9/12~9/15(숙소 미정)
# ---------------- 일정 3 (2027-09-08~09-22, 14박 · 11/27 마요르카 선투숙 견적서 기준) ----------------
# 마요르카 9/8~9/12(4박) · 포르투 9/12~9/15(3박) · 세비야 9/15~9/18(3박) · 바르셀로나 9/18~9/22(4박) → 9/22 귀국
HOTELS_S3 = {
    "1": {"name": "Zoëtry Mallorca", "dates": "9/8~9/12", "nights": 4, "room": ["=포넨트 더블룸", "Ponent Double", "Double Ponent"],
          "k_room": (["Ponent", "포넨트"], ["스위트", "Suite", "주니어", "Junior", "디럭스", "Deluxe"]),
          "g_room": (["Ponent", "포넨트"], ["스위트", "Suite", "주니어", "Junior", "디럭스", "Deluxe"]),
          "gh_name": ["Zoëtry Mallorca", "Zoetry Mallorca"],
          "gh": ("Zoetry Mallorca", "2027-09-08", "2027-09-12"),
          "booking": "https://www.booking.com/hotel/es/hotel-sa-torre-mallorca.ko.html?checkin=2027-09-08&checkout=2027-09-12" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/Zoetry-Mallorca-Wellness-Spa,Llucmajor,Spain-h2495579-details/2027-09-08/2027-09-12" + KQ,
          "all_inclusive": True},
    "2": {"name": "One Shot Aliados Goldsmith", "dates": "9/12~9/15", "nights": 3, "room": ["Standard", "스탠다드"],
          "k_room": (["Standard", "스탠다드"], ["Superior", "수페리어", "슈페리어", "Deluxe", "디럭스", "Suite", "스위트"]),
          "g_room": (["Standard", "스탠다드"], ["Superior", "수페리어", "슈페리어", "Deluxe", "디럭스", "Suite", "스위트", "Single", "싱글"]),
          "gh_name": ["One Shot Aliados Goldsmith"],
          "gh": ("One Shot Aliados Goldsmith", "2027-09-12", "2027-09-15"),
          "booking": "https://www.booking.com/hotel/pt/one-shot-aliados-goldsmith-12.ko.html?checkin=2027-09-12&checkout=2027-09-15" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/One-Shot-Aliados-Goldsmith,Porto,Portugal-c22089-h4293956-details/2027-09-12/2027-09-15" + KQ},
    "3": {"name": "Hotel Sevilla Center", "dates": "9/15~9/18", "nights": 3, "room": ["Standard", "스탠다드", "더블", "Double"],
          "k_room": (["Standard", "스탠다드"], ["Suite", "스위트", "Junior", "주니어", "Triple", "트리플"]),
          "g_room": (["Standard", "스탠다드"], ["Suite", "스위트", "Junior", "주니어", "Triple", "트리플", "Single", "싱글"]),
          "gh_name": ["Hotel Sevilla Center", "호텔 세비야 센터"],
          "gh": ("Hotel Sevilla Center", "2027-09-15", "2027-09-18"),
          "booking": "https://www.booking.com/hotel/es/sevillacenter.ko.html?checkin=2027-09-15&checkout=2027-09-18" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/Hotel-Sevilla-Center,Seville,Spain-h45843-details/2027-09-15/2027-09-18" + KQ},
    "4": {"name": "Pestana Arena Barcelona", "dates": "9/18~9/22", "nights": 4, "room": ["Standard", "스탠다드", "더블", "Double"],
          "k_room": (["Standard", "스탠다드"], ["Suite", "스위트", "Junior", "주니어", "Family", "패밀리"]),
          "g_room": (["Standard", "스탠다드"], ["Suite", "스위트", "Junior", "주니어", "Family", "패밀리", "Single", "싱글"]),
          "gh_name": ["Pestana Arena Barcelona", "페스타나 아레나 바르셀로나"],
          "gh": ("Pestana Arena Barcelona", "2027-09-18", "2027-09-22"),
          "booking": "https://www.booking.com/hotel/es/pestana-arena-barcelona.ko.html?checkin=2027-09-18&checkout=2027-09-22" + BQ,
          "kayak": "https://www.kayak.co.kr/hotels/Pestana-Arena-Barcelona,Barcelona,Spain-c22567-h145852-details/2027-09-18/2027-09-22" + KQ},
}
REUSE_HOTELS_S3 = set()          # 일정 2 순서 변경(BCN→PMI→SVQ→OPO)으로 일정 3과 날짜·호텔이 달라져 독립 조회


# ---------------- 구글 호텔 검색 URL ----------------
# 구글 호텔은 날짜와 통화를 URL의 ts(protobuf, base64url) 파라미터로 받는다.
# checkin / checkout / curr 파라미터만 붙이면 무시되어 '오늘~내일' 가격이 US$(미국 러너 기준)로 뜬다.
# 그래서 일정과 KRW를 담은 ts를 직접 만들어 붙인다 (구글이 만든 ts와 바이트 단위로 같은 값이 나오는 것을 확인).
# ap=ugEGcHJpY2Vz 는 상세 화면의 '가격' 탭을 가리키는 값.
GH_Q = {"1": ("Hotel Ohla Eixample Barcelona", "2027-09-06", "2027-09-10"),
        "2": ("Zoetry Mallorca", "2027-09-10", "2027-09-14"),
        "3": ("Mercure Porto Centro Santa Catarina", "2027-09-14", "2027-09-17"),
        "4": ("TURIM Boulevard Hotel Lisbon", "2027-09-17", "2027-09-18")}


def fetch_eur_krw(prev=None):
    """현재 EUR→KRW 환율을 공개 API에서 조회해 (원 단위 정수, 기준일, 출처)로 반환.
    API가 모두 실패하면 저장돼 있던 이전 값, 그것도 없으면 EUR_KRW_DEFAULT(1475)를 쓴다."""
    for name, url in EUR_KRW_API:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "honeymoon-price-check/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode("utf-8"))
            raw = (d.get("rates") or {}).get("KRW")
            if raw is None:
                continue
            rate = float(raw)
            if not (500 <= rate <= 5000):  # 단위가 바뀐 응답은 쓰지 않는다
                continue
            date = d.get("date") or datetime.now(KST).strftime("%Y-%m-%d")
            return round(rate), date, name
        except Exception as e:
            print(f"환율 조회 실패({name}): {str(e)[:80]}")
    if prev:
        try:
            return int(float(prev)), None, "저장값"
        except (TypeError, ValueError):
            pass
    return EUR_KRW_DEFAULT, None, "기본값"


def _pb_varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _pb_len(field, payload):
    return _pb_varint(field << 3 | 2) + _pb_varint(len(payload)) + payload


def _pb_num(field, n):
    return _pb_varint(field << 3) + _pb_varint(n)


def gh_ts(ci, co, adults=2, cur="KRW"):
    """구글 호텔 ts 파라미터: [체크인, 체크아웃, 인원수, 통화]"""
    a = tuple(int(x) for x in ci.split("-"))
    b = tuple(int(x) for x in co.split("-"))
    d1 = _pb_num(1, a[0]) + _pb_num(2, a[1]) + _pb_num(3, a[2])
    d2 = _pb_num(1, b[0]) + _pb_num(2, b[1]) + _pb_num(3, b[2])
    inner = _pb_len(2, _pb_len(1, d1) + _pb_len(2, d2)) + _pb_len(6, _pb_num(1, adults))
    raw = _pb_num(1, 0) + _pb_len(3, _pb_len(2, inner)) + _pb_len(5, _pb_len(1, _pb_len(7, cur.encode())))
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _gh(q, ci, co):
    return ("https://www.google.com/travel/search?q=" + urllib.parse.quote(q) +
            f"&checkin={ci}&checkout={co}&adults=2&hl=ko&gl=kr&curr=KRW" +
            f"&ts={gh_ts(ci, co)}&ap=ugEGcHJpY2Vz")


def _gf(frm, to, date):
    return ("https://www.google.com/travel/flights?q=Flights%20from%20" + frm + "%20to%20" + to +
            "%20on%20" + date + "%20one%20way&curr=KRW&hl=ko&gl=KR")


EXTRAS = {
    "fl_bcn_pmi": {"name": "바르셀로나→마요르카 9/10", "kind": "flight", "url": _gf("BCN", "PMI", "2027-09-10")},
    "fl_pmi_opo": {"name": "마요르카→포르투 9/14", "kind": "flight", "url": _gf("PMI", "OPO", "2027-09-14")},
    "fl_lis_bcn": {"name": "리스본→바르셀로나 9/18", "kind": "flight", "url": _gf("LIS", "BCN", "2027-09-18")},
    "car_small": {"name": "마요르카 렌터카 자동 최저가 (4일)", "kind": "car",
                  "url": "https://www.kayak.co.kr/cars/PMI/2027-09-10-12h/2027-09-14-12h?sort=price_a"},
    "car_suv": {"name": "마요르카 렌터카 자동 SUV (4일)", "kind": "car",
                "url": "https://www.kayak.co.kr/cars/PMI/2027-09-10-12h/2027-09-14-12h?sort=price_a&fs=carclass=suv"},
}
CAR_DAYS = 4

# 일정 2 도시 간 이동·렌터카 (바르셀로나→마요르카 9/12, 마요르카→세비야 9/16, 세비야→포르투 9/19, 포르투→바르셀로나 9/22, 마요르카 렌터카 9/12~9/16 4일)
EXTRAS_S2 = {
    "fl_bcn_pmi": {"name": "바르셀로나→마요르카 9/12", "kind": "flight", "url": _gf("BCN", "PMI", "2027-09-12")},
    "fl_pmi_svq": {"name": "마요르카→세비야 9/16", "kind": "flight", "url": _gf("PMI", "SVQ", "2027-09-16")},
    "fl_svq_opo": {"name": "세비야→포르투 9/19", "kind": "flight", "url": _gf("SVQ", "OPO", "2027-09-19")},
    "fl_opo_bcn": {"name": "포르투→바르셀로나 9/22", "kind": "flight", "url": _gf("OPO", "BCN", "2027-09-22")},
    "car_small": {"name": "마요르카 렌터카 자동 최저가 (9/12~9/16, 4일)", "kind": "car",
                  "url": "https://www.kayak.co.kr/cars/PMI/2027-09-12-12h/2027-09-16-12h?sort=price_a"},
    "car_suv": {"name": "마요르카 렌터카 자동 SUV (9/12~9/16, 4일)", "kind": "car",
                "url": "https://www.kayak.co.kr/cars/PMI/2027-09-12-12h/2027-09-16-12h?sort=price_a&fs=carclass=suv"},
}

# 일정 3 도시 간 이동·렌터카 (바르셀로나→마요르카 9/8, 마요르카→포르투 9/12, 포르투→세비야 9/15, 세비야→바르셀로나 9/18, 마요르카 렌터카 9/8~9/12 4일)
EXTRAS_S3 = {
    "fl_bcn_pmi": {"name": "바르셀로나→마요르카 9/8", "kind": "flight", "url": _gf("BCN", "PMI", "2027-09-08")},
    "fl_pmi_opo": {"name": "마요르카→포르투 9/12", "kind": "flight", "url": _gf("PMI", "OPO", "2027-09-12")},
    "fl_opo_svq": {"name": "포르투→세비야 9/15", "kind": "flight", "url": _gf("OPO", "SVQ", "2027-09-15")},
    "fl_svq_bcn": {"name": "세비야→바르셀로나 9/18", "kind": "flight", "url": _gf("SVQ", "BCN", "2027-09-18")},
    "car_small": {"name": "마요르카 렌터카 자동 최저가 (9/8~9/12, 4일)", "kind": "car",
                  "url": "https://www.kayak.co.kr/cars/PMI/2027-09-08-12h/2027-09-12-12h?sort=price_a"},
    "car_suv": {"name": "마요르카 렌터카 자동 SUV (9/8~9/12, 4일)", "kind": "car",
                "url": "https://www.kayak.co.kr/cars/PMI/2027-09-08-12h/2027-09-12-12h?sort=price_a&fs=carclass=suv"},
}
REUSE_EXTRAS_S3 = set()  # 일정 2 날짜 변경으로 독립 조회

WON = re.compile(r"(?:₩\s*([\d,]+)|([\d,]{5,})\s*원)")
NO_ROOM = ["선택하신 날짜에 이용 가능한 객실이 없습니다", "예약 가능한 객실이 없습니다", "예약 가능한 객실 없음",
           "선택 날짜에는 본 사이트 상 예약 불가", "no availability"]
BLOCK = ["로봇", "robot", "captcha", "보안 확인", "Please confirm", "unusual traffic", "비정상적인 트래픽", "실제 KAYAK 사용자임을 확인", "본인 확인:"]
BREAKFAST = ["조식 포함", "조식이 포함", "breakfast included", "훌륭한 조식 포함"]
FREE_CANCEL = ["무료 취소", "free cancellation"]
ALL_INC = ["올 인클루시브", "올인클루시브", "all-inclusive", "all inclusive"]
PRICE_SEL = '[data-testid="price-and-discounted-price"], .prco-valign-middle-helper, .bui-price-display__value, .hprt-price-price'


def won_values(text, lo, hi):
    out = []
    for m in WON.finditer(text or ""):
        v = int((m.group(1) or m.group(2)).replace(",", ""))
        if lo <= v <= hi:
            out.append(v)
    return out


def has(text, words):
    t = (text or "").lower()
    return any(w.lower() in t for w in words)


def save_debug(name, text):
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        with open(os.path.join(DEBUG_DIR, name), "w", encoding="utf-8") as f:
            f.write(text[:20000])
    except Exception:
        pass


# ---------------- 부킹닷컴: 객실 표 분석 ----------------
def fetch_booking_rows(page, h, hid, tag=""):
    """객실 표의 각 줄을 (조건 문구, 숙박 전체 가격)으로 반환"""
    page.goto(h["booking"], wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(7000)
    body = page.inner_text("body")
    if any(k in body for k in NO_ROOM):
        save_debug(f"booking_{tag}{hid}.txt", body)
        return None, "해당 날짜 예약 가능한 객실 없음 (매진이거나 아직 판매 전)"
    rows, room = [], ""
    for tr in page.query_selector_all("#hprt-table tbody tr, table.hprt-table tbody tr"):
        t = (tr.inner_text() or "").strip()
        pe = tr.query_selector(PRICE_SEL)
        if not pe:
            continue
        # 가격 칸만 읽음 (세금 줄 제외). 정가와 할인가가 같이 있으면 작은 값이 실제 가격
        vals = won_values(pe.inner_text(), 50000, 40000000)
        if vals:
            price = min(vals)
            # '불포함 사항: 10 % 부가가치세(VAT)'처럼 VAT가 빠진 가격이면 VAT를 더해 실제 결제액으로 맞춤
            vat = re.search(r"불포함[^%]{0,40}?(\d+(?:\.\d+)?)\s*%\s*부가가치세", t)
            if vat:
                price = round(price * (1 + float(vat.group(1)) / 100))
            t1 = re.sub(r"\s+", " ", t)
            # 객실명은 객실 종류의 첫 줄에만 나오고, 아래 줄은 같은 객실의 다른 요금
            if "제곱미터" in t1:
                room = re.sub(r"\s*\d+(\.\d+)?$", "", t1.split(" 제곱미터")[0])
                room = re.sub(r"\s*남은 객실 \d+개", "", room).strip()
            # 2인 여행이므로 '1인 전용' 요금(최대 투숙 인원 1명)은 제외
            if "1인 전용" in t1 or re.search(r"최대 투숙 인원:\s*1(\s|$)", t1):
                continue
            rows.append((room, t1, price))
    fixed = rows
    save_debug(f"booking_{tag}{hid}.txt", "\n\n".join(f"[{p:,}] <{r}> {t}" for r, t, p in fixed) or body)
    if not fixed:
        return None, "객실 표를 찾지 못함 (사이트 차단 가능)"
    return fixed, None


def analyze_rows(rows, room_words):
    """견적서 객실이 표에 있으면 그 객실 요금만, 없으면 전체 최저가"""
    # 키워드를 순서대로 시도: '='로 시작하면 객실명이 정확히 같아야 함, 아니면 포함
    matched = []
    for w in room_words:
        if w.startswith("="):
            matched = [r for r in rows if r[0].lower() == w[1:].lower()]
        else:
            matched = [r for r in rows if w.lower() in r[0].lower()]
        if matched:
            break
    use = matched or rows
    room_used = matched[0][0] if matched else None

    def mn(cond):
        v = [p for r, t, p in use if cond(t)]
        return min(v) if v else None
    return {
        "breakfast": mn(lambda t: has(t, BREAKFAST) and not has(t, ALL_INC)),
        "fc": mn(lambda t: has(t, BREAKFAST) and has(t, FREE_CANCEL) and not has(t, ALL_INC)),
        "ro": mn(lambda t: not has(t, BREAKFAST) and not has(t, ALL_INC) and "석식" not in t),
        "ai": mn(lambda t: has(t, ALL_INC)),
        "ai_fc": mn(lambda t: has(t, ALL_INC) and has(t, FREE_CANCEL)),
    }, room_used, sorted({r for r, _, _ in rows if r})


# ---------------- 구글 호텔 ----------------
# 호텔 상세(엔티티) 화면의 '가격' 탭에서 예약 사이트별 요금을 읽음.
# 일정·통화는 URL의 ts로 넘기고, 실제 화면의 날짜/통화가 맞는지 확인한 뒤 값만 사용.
GH_NO_BF = ["조식 불포함", "조식 별도", "조식 미포함",
            "아침식사 불포함", "아침식사 별도", "아침식사 미포함", "아침식사 없음"]
# 구글 호텔 한국어 화면은 아침 식사 포함 요금을 '조식 포함'(예약 사이트 카드) 또는 '아침식사'(객실 요금 줄)로 쓴다.
GH_BF = ["조식", "아침식사"]

# 예약 사이트 카드(제목 h3)와 객실 줄(h4)을 문서 순서대로 읽어 (사이트, 객실, 조건문구, 가격들)로 반환
GH_EXTRACT_JS = r"""
(args) => {
  const EX = /비슷한 호텔|관련 항목|근처 공유숙박|인기 호텔|웹 검색결과|주변 장소|최근에 본|저장된 항목|모든 검색결과/;
  const out = {heads: [], dates: {}, offers: [], entity: false, won: 0, usd: 0, cur: '', date_ok: false, tabs: []};
  const flat = (s) => (s || '').replace(/\s+/g, ' ').trim();
  out.heads = [...document.querySelectorAll('h1')].map(e => flat(e.innerText)).slice(0, 4);
  out.tabs = [...document.querySelectorAll('[role=tab]')].map(t => flat(t.innerText));
  out.entity = out.tabs.some(t => t === '가격');
  document.querySelectorAll('[aria-label="체크인"],[aria-label="체크아웃"]').forEach(e => {
    out.dates[e.getAttribute('aria-label')] = flat(e.value || e.innerText);
  });
  const body = document.body.innerText || '';
  out.won = (body.match(/₩/g) || []).length;
  out.usd = (body.match(/US\$/g) || []).length;
  // 화면에 고른 표시 통화('통화 KRW', '통화 USD' — 사이에 보이지 않는 문자가 끼기도 함).
  // 본문의 ₩/US$ 개수만으로는 판단하지 않는다: 스폰서 카드·다른 목록에 US$ 표시가 섞여 들어온다.
  const curM = body.replace(/[\u200b-\u200f\ufeff]/g, '').match(/통화\s*([A-Z]{3})/);
  out.cur = curM ? curM[1] : '';
  out.date_ok = !!args.ci && body.indexOf(args.ci) >= 0;
  const provFromText = (t) => {
    let s = t.replace(/₩\s?[\d,]+/g, ' ').replace(/US\$\s?[\d,.]+/g, ' ');
    s = s.split(/무료|조식|회원가|취소|Wi-Fi|와이파이|·|정가|\d+월|\d+일|반려|주차|수영장|사이트 방문/)[0].trim();
    return /^[\x20-\x7e]{2,40}$/.test(s) ? s : null;
  };
  // 상세 화면은 탭마다(개요/가격) 가격 목록을 따로 그리므로 값이 있는 탭을 모두 읽어 합친다.
  const panes = [...document.querySelectorAll('[role=tabpanel]')];
  const roots = panes.length ? panes : [document.querySelector('main') || document.body];
  for (const root of roots) {
    let lastProv = null;
    for (const el of root.querySelectorAll('h3, a, div[role=link]')) {
      if (el.tagName === 'H3') { lastProv = flat(el.innerText); continue; }
      const t = flat(el.innerText);
      // 예약 사이트 요금 줄만 인정 (검색 결과 카드의 '최저가 ₩…' 줄과 섞이지 않게)
      if (!/사이트 방문|가격 보기|숨은 비용 없음/.test(t)) continue;
      const vals = [...t.matchAll(/₩\s?([\d,]+)/g)].map(m => parseInt(m[1].replace(/,/g, ''))).filter(v => v >= 10000);
      if (!vals.length) continue;
      let up = el.parentElement, sect = null, d = 0;
      while (up && d < 15) {
        d++;
        const h2 = up.querySelector('h2');
        if (h2) { sect = flat(h2.innerText); break; }
        up = up.parentElement;
      }
      if (sect && EX.test(sect)) continue;
      const h3 = el.querySelector('h3'), h4 = el.querySelector('h4');
      const room = h4 ? flat(h4.innerText) : null;
      let prov = h3 ? flat(h3.innerText) : null;
      if (!prov) prov = h4 ? lastProv : provFromText(t);
      if (!prov) continue;
      out.offers.push({prov: prov, room: room, text: t.slice(0, 300), vals: vals});
    }
  }
  return out;
}
"""


def _click_text(page, text, timeout=4000, exact=True):
    try:
        page.get_by_text(text, exact=exact).first.click(timeout=timeout)
        return True
    except Exception:
        return False


def _md(s):
    m = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", s or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def _gh_click_card(page, h, force_price=False):
    """검색 결과 목록이면 해당 호텔 카드를 눌러 상세 패널을 연다."""
    if not force_price:
        for nm in h.get("gh_name", []):
            for exact in (True, False):
                try:
                    loc = page.get_by_role("link", name=nm, exact=exact).first
                    if loc.count() and loc.is_visible():
                        loc.click(timeout=8000)
                        page.wait_for_timeout(6000)
                        return nm
                except Exception:
                    continue
    # 이름이 화면 언어와 달라 못 찾으면 첫 번째 결과(정확한 호텔명으로 검색했으므로 통상 1순위가 그 호텔)
    for role in ("link", "button"):
        try:
            loc = page.get_by_role(role, name="가격 보기").first
            if loc.count():
                loc.click(timeout=8000)
                page.wait_for_timeout(6000)
                return "첫 결과 가격 보기"
        except Exception:
            continue
    return None


def _gh_price_tab(page):
    """상세 화면의 '가격' 탭을 연다. 이미 열려 있으면 그대로 둔다."""
    try:
        tab = page.get_by_role("tab", name="가격", exact=True).first
        if tab.count():
            if (tab.get_attribute("aria-selected") or "").lower() == "true":
                return True
            tab.click(timeout=8000)
            page.wait_for_timeout(6000)
            return True
    except Exception:
        pass
    return False


def gh_total(vals, nights):
    """한 줄에 [할인 1박, 정가 1박, 정가 총액] 이 (중복 렌더로 두 번) 들어오는 구조를 처리.
    값이 급락하면 새 묶음으로 보고, 묶음마다 가장 큰 값(그 묶음의 숙박 총액)을 쓴 뒤 가장 싼 묶음을 고른다.
    총액이 없는 묶음(1박 요금만 있는 줄: 할인·정가 두 값이 비슷함)은 1박 요금 x 숙박일수."""
    groups, cur = [], []
    for v in vals:
        if cur and v < cur[-1] * 0.6:
            groups.append(cur)
            cur = [v]
        else:
            cur.append(v)
    if cur:
        groups.append(cur)
    totals = []
    for g in groups:
        if not g:
            continue
        m = max(g)
        # 값이 둘뿐이고 서로 비슷하면 숙박 총액 없이 1박 요금(할인·정가)만 있는 줄이다
        # (예: 2027-09-18~22 오라 — ₩556,961 ₩529,116). 이걸 총액으로 읽으면 4배 가량 낮아진다.
        if len(g) == 1 or (len(g) == 2 and m < min(g) * 1.5):
            totals.append(m * nights)
        else:
            totals.append(m)
    return min(totals) if totals else None


def _gh_extract(page, ci):
    return page.evaluate(GH_EXTRACT_JS, {"ci": f"{ci[:4]}년 {int(ci[5:7])}월 {int(ci[8:10])}일"})


def _gh_wait(page, ci, tries=6, delay=3000, need_room=False):
    """페이지가 늦게 그려지므로 사이트별 가격이 잡힐 때까지 몇 번 더 읽는다.
    need_room=True면 객실명이 붙은 요금이 나올 때까지 기다린다(가격 탭의 사이트 카드 목록)."""
    info = _gh_extract(page, ci)
    for _ in range(tries):
        if info.get("offers") and (not need_room or any(o.get("room") for o in info["offers"])):
            break
        page.wait_for_timeout(delay)
        info = _gh_extract(page, ci)
    return info


def _gh_open(page, hid, h):
    """검색 → (필요하면) 목록에서 호텔 카드 클릭 → '가격' 탭. 화면 상태를 반환."""
    q, ci, co = h.get("gh") or GH_Q[hid]
    page.goto(_gh(q, ci, co), wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(9000)
    body = page.inner_text("body")
    if has(body, BLOCK):
        return None, "차단", body
    info = _gh_wait(page, ci, 4)
    how = "상세 화면 바로 열림"
    if not info.get("entity"):
        clicked = _gh_click_card(page, h)
        if clicked:
            how = f"목록에서 '{clicked}' 클릭 → 상세"
            info = _gh_wait(page, ci, 8, 3500)
        if not info.get("offers"):
            clicked2 = _gh_click_card(page, h, force_price=True)
            if clicked2:
                how += f" / 재시도 '{clicked2}'"
                info = _gh_wait(page, ci, 8, 3500)
    if info.get("entity") and _gh_price_tab(page):
        # 가격 탭은 사이트 카드/객실 줄이 늦게 그려지므로 객실 정보가 나올 때까지 조금 더 기다림
        more = _gh_wait(page, ci, 8, 3000, need_room=True)
        if more.get("offers"):
            info = more
    return info, how, body


def gh_cur_ok(info):
    """화면 표시 통화가 원화인지 확인한다.
    화면의 통화 표시('통화 KRW')가 있으면 그것으로 판단하고, 없을 때만 본문의 ₩/US$ 개수를 본다.
    구글 호텔 본문에는 스폰서 호텔 카드 등에 US$ 금액이 섞여 들어와(₩ 55회, US$ 4회)
    개수만으로 판단하면 실제 요금이 원화여도 '원화로 표시되지 않음'으로 잘못 버려진다."""
    cur = (info.get("cur") or "").strip().upper()
    if cur:
        return cur == "KRW"
    return info.get("won", 0) > 0 and info.get("usd", 0) == 0


def gh_cur_label(info):
    return (info.get("cur") or "미상").strip().upper() or "미상"


def gh_is_breakfast(text):
    """구글 호텔 요금 문구가 '조식 포함' 조건인지 ('조식 포함'과 '아침식사' 둘 다 인정)."""
    return any(w in text for w in GH_BF) and not has(text, GH_NO_BF) and not has(text, ALL_INC)


def google_hotel(page, hid, h, tag=""):
    """반환: ({'breakfast': [...], 'fc': [...], 'ai': [...]}, 오류)
    각 항목은 (숙박 전체 금액, 설명문, 객실명, 예약사이트)"""
    q, ci, co = h.get("gh") or GH_Q[hid]
    want_ci, want_co = _md(f"{ci[5:7]}월 {ci[8:10]}일"), _md(f"{co[5:7]}월 {co[8:10]}일")
    nights = h["nights"]
    err = "구글 호텔 조회 실패"
    for attempt in range(2):
        info, how, body = _gh_open(page, hid, h)
        if info is None:
            err = "구글이 자동 조회를 차단함"
            save_debug(f"google_{tag}{hid}.txt", body)
            page.wait_for_timeout(4000)
            continue
        dates_ok = bool(info.get("date_ok")) or (
            _md(info["dates"].get("체크인", "")) == want_ci and _md(info["dates"].get("체크아웃", "")) == want_co)
        cur_ok = gh_cur_ok(info)
        uniq = {}
        for o in info.get("offers", []):
            total = gh_total(o["vals"], nights)
            if not total:
                continue
            uniq.setdefault((o["prov"], o["room"], total), (total, o["text"], o["room"], o["prov"]))
        found = list(uniq.values())
        head = (f"=== {h['name']} / {how} / 시도 {attempt + 1} / "
                f"날짜 {info.get('dates')} (요청 {ci}~{co}, 적용 {'확인' if dates_ok else '실패'}) / "
                f"통화 {gh_cur_label(info)} / ₩ {info.get('won', 0)}회 US$ {info.get('usd', 0)}회 / 탭 {info.get('tabs')} ===\n"
                f"=== 제목 {info.get('heads')} ===\n")
        save_debug(f"google_{tag}{hid}.txt", head +
                   "\n".join(f"[{t:,}] <{r}> {p} | {x}" for t, x, r, p in found[:250]) +
                   "\n\n=== 화면 전체 ===\n" + body[:12000])
        if not dates_ok:
            err = f"구글 호텔에 요청 일정이 적용되지 않음 (화면: {info.get('dates')})"
        elif not cur_ok:
            err = (f"구글 호텔이 원화로 표시되지 않음 (통화 {gh_cur_label(info)}, "
                   f"₩ {info.get('won', 0)}회, US$ {info.get('usd', 0)}회)")
        elif not found:
            err = "상세 가격 목록을 찾지 못함"
        else:
            res = {
                "breakfast": [f for f in found if gh_is_breakfast(f[1])],
                "ai": [f for f in found if has(f[1], ALL_INC)],
            }
            res["fc"] = [f for f in res["breakfast"] if has(f[1], FREE_CANCEL)]
            return res, None
        page.wait_for_timeout(4000)  # 빈 화면·목록만 뜬 경우 한 번 더 시도
    return None, err


def gh_pick(cands, h, ref, label):
    """견적서와 같은 조건으로 비교: 견적 객실(g_room)에 해당하는 요금만 사용.
    견적 객실이 목록에 없고 구글이 객실을 구분해 보여주지도 않으면 전체 최저가를 쓰되 문구에 남김.
    값은 구글이 보여준 1박 요금 x 숙박일수. 부킹닷컴과 40% 넘게 차이 나면 제외."""
    if not cands:
        return None, f"구글 호텔에 {label} 표시 요금이 없음"
    inc, exc = h.get("g_room") or h["k_room"]
    rooms = sorted({c[2] for c in cands if c[2]})
    match = [c for c in cands if c[2] and any(w.lower() in c[2].lower() for w in inc)
             and not any(x.lower() in c[2].lower() for x in exc)]
    note = ""
    if match:
        use = match
    elif rooms:
        use = cands
        note = " · 견적 객실 없어 전체 최저가"
    else:
        use = cands
        note = " · 구글이 객실 구분 없이 표시"
    total = min(c[0] for c in use)
    if ref and not (0.6 * ref <= total <= 1.4 * ref):
        return None, f"부킹닷컴과 차이가 커서 제외 (구글 {total:,}원{note})"
    err = note.strip(" ·") or None
    return total, err


# ---------------- 구글 항공편 (위탁 수하물 1개 20kg 포함 기준) ----------------
# 구글 항공편의 '수하물' 필터는 기내 수하물 0/1개만 고를 수 있고 위탁 수하물 필터가 없다 (2026-11 확인).
# 대신 항공편을 고르면 나오는 예약 화면에 구글이 그 항공편의 수하물 요금을 보여준다.
#   기내 수하물 1개 비용: 18,239~52,569원 (총 가격에 포함)
#   첫 번째 위탁 수하물 비용: 31,381~87,600원
# 위탁 수하물 요금 범위의 최대값을 20kg 가방 요금으로 보고(구글도 '총 가격'을 최대 수하물 요금으로 계산),
# 목록 최저가에 그 요금을 더해 '20kg 포함' 실결제 예상가를 만든다. 2인 기준으로 ×2.
# 예약 화면에서 수하물 요금을 못 읽으면 항공사별 공시 20kg 요금 추정치를 쓴다(아래 BAG20_EST_KRW).
FLIGHT_JS = r"""
() => [...document.querySelectorAll('li')].map((e, i) => {
    const t = (e.innerText || '').replace(/\s+/g, ' ').trim();
    const a = e.querySelector('[role="link"][aria-label]') || e.querySelector('a[aria-label]') || e.querySelector('a');
    return {i, t: t.slice(0, 500), al: a ? (a.getAttribute('aria-label') || '') : '', href: a ? (a.getAttribute('href') || a.href || '') : ''};
  })
  .filter(r => /₩/.test(r.t) && /(시간|분)/.test(r.t) && /(직항|경유)/.test(r.t))
"""

# 예약 화면에서 수하물 요금을 못 읽었을 때 쓰는 항공사별 1인 편도 20kg 위탁 수하물 공시 요금 (유로, 2026-11 확인)
#   라이언 20kg: 구글 표시 범위 상단이 약 €59 (BCN→PMI 실측 ₩87,600)
#   부엘링 20kg 온라인: €14~96 (항공사 공시, 성수기·단거리는 상단 근처)
#   TAP 유럽 노선 첫 위탁: 온라인 €30부터, 통상 €39~45
#   이베리아·에어유로파·이지젯·볼로테아 비슷한 유럽 단거리 20~23kg 온라인 요금대
BAG20_EST_EUR = {
    "라이언에어": 59, "부엘링": 55, "이베리아": 50, "이베리아항공": 50, "에어유로파": 40,
    "에어노스트룸": 40, "TAP": 45, "Tap Air Portugal": 45, "포르투갈항공": 45, "이지젯": 40, "볼로테아": 45,
}
BAG20_EST_DEFAULT_EUR = 45


def _flight_airline(row):
    """'최저가는 … 라이언에어의 직항 항공편입니다' 같은 문장에서 항공사 이름을 뽑는다."""
    for txt in (row.get("al") or "", row.get("t") or ""):
        for part in re.split(r"[.\n]", txt):
            m = re.search(r"([가-힣A-Za-z][가-힣A-Za-z0-9 &]{0,20}?)의 (?:\d회 )?(?:직항|경유)", part)
            if m:
                return m.group(1).strip()
        m = re.search(r"(?:오전|오후)\s*[\d:]+\s+([가-힣A-Za-z][가-힣A-Za-z0-9 &]{1,20}?)\s*(?:·|운항사)", txt)
        if m:
            return m.group(1).strip()
    return ""


def _bag_fee(body):
    """구글 항공편 예약 화면에서 기내·위탁 수하물 요금을 읽는다.
    화면 글자('위탁 수하물 1개: ₩31,381~87,600')와 숨김 접근성 문구
    ('첫 번째 위탁 수하물 비용: 31381 대한민국 원~87600 대한민국 원') 둘 다 받는다."""
    t = (body or "").replace("₩", "")

    def rng(label):
        m = re.search(label + r"[^0-9\n]{0,15}([0-9,]{4,})\s*(?:대한민국 원|원)?\s*[~∼\-]\s*([0-9,]{4,})", t)
        if m:
            return int(m.group(1).replace(",", "")), int(m.group(2).replace(",", ""))
        m = re.search(label + r"[^0-9\n]{0,15}([0-9,]{4,})\s*(?:대한민국 원|원)", t)
        if m:
            v = int(m.group(1).replace(",", ""))
            return v, v
        return None

    carry = rng(r"(?:기내 수하물 1개 비용|기내 수하물 1개)")
    # '무료 기내 수하물 1개'는 기내 수하물이 이미 포함됬다는 표시
    carry_incl = bool(re.search(r"무료 기내 수하물 1개", t)) or \
        bool(re.search(r"기내 수하물 1개[^\n]{0,60}총 가격에 포함", t))
    checked = rng(r"(?:첫 번째 위탁 수하물 비용|위탁 수하물 1개)")
    return carry, carry_incl, checked


def fetch_flight(page, url, key):
    """위탁 수하물 1개(20kg) 포함 2인 편도 요금을 구한다."""
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(12000)
    rows = page.evaluate(FLIGHT_JS)
    save_debug(f"flight_{key}.txt", "=== 항공편 목록으로 읽은 부분 ===\n" +
               "\n".join(r["t"] for r in rows) + "\n\n=== 화면 전체 ===\n" + page.inner_text("body"))
    cand = []
    for r in rows:
        vals = won_values(r["t"], 10000, 3000000)
        if vals:
            cand.append((min(vals), _flight_airline(r), r))
    if not cand:
        return None, "아직 판매 전이거나 항공편 목록을 찾지 못함"
    fare, airline, row = min(cand, key=lambda c: c[0])

    # 최저가 항공편의 예약 화면에서 구글이 표시하는 수하물 요금을 읽는다
    carry = carry_incl = checked = None
    note = ""
    booking = row.get("href") or ""
    target = page
    try:
        if "/booking" in booking:
            page.goto(booking, wait_until="domcontentloaded", timeout=60000)
        else:
            li = page.locator("li").nth(int(row["i"]))
            try:
                det = li.locator("button[aria-label^='항공편 세부정보']").first
                if det.count():
                    det.click(timeout=20000)
                    page.wait_for_timeout(2500)
            except Exception:
                pass
            picked = False
            for cand in (li.locator("button:has-text('항공편 선택')").first,
                         li.locator("[role='link'][aria-label]").first):
                try:
                    if not cand.count():
                        continue
                    cand.click(timeout=20000)
                except Exception:
                    continue
                page.wait_for_timeout(4000)
                pages = page.context.pages
                target = pages[-1] if len(pages) > 1 else page
                picked = True
                break
            if not picked:
                target = page
        target.wait_for_timeout(6000)
        try:
            target.wait_for_function(
                "() => document.body.innerText.includes('수하물')", timeout=15000)
        except Exception:
            pass
        body = target.inner_text("body")
        # 구글이 오류 화면을 돌려주면 한 번만 다시 열어 본다
        if "죄송합니다. 오류가 발생했습니다" in body or "반환된 결과가 없습니다" in body:
            try:
                target.reload(wait_until="domcontentloaded", timeout=60000)
                target.wait_for_timeout(8000)
                body = target.inner_text("body")
            except Exception:
                pass
        # 숨김 접근성 문구(aria-label)까지 함께 읽어 수하물 요금을 놓치지 않게 한다
        body += "\n" + target.evaluate(
            "() => [...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).join('\\n')")
        save_debug(f"flight_bag_{key}.txt", body)
        if "운항 일정 요약" not in body:
            note = (note + " · " if note else "") + "예약 화면을 열지 못해 위탁 수하물 요금 조회 실패"
        carry, carry_incl, checked = _bag_fee(body)
    except Exception as e:
        note = f"수하물 요금 화면 조회 실패: {str(e)[:60]}"

    if checked:
        bag, bag_src = checked[1], "google"          # 범위의 최대값 = 20kg 가방 요금
    else:
        eur = BAG20_EST_EUR.get(airline, BAG20_EST_DEFAULT_EUR)
        bag = int(round(eur * EUR_KRW / 1000.0)) * 1000
        bag_src = "추정"
        note = (note + " · " if note else "") + (
            f"구글이 이 항공사의 위탁 요금을 안 줘서 {airline or '항공사'} 공시 €{eur} 적용")
    # 기준은 '위탁 수하물 1개(20kg) 포함'이므로 기내 수하물 요금은 합계에 넣지 않고 참고로만 남긴다
    per = fare + bag
    err = note if bag_src != "google" else None
    return {"total": per * 2, "per": per, "fare": fare, "airline": airline,
            "carry": 0, "carry_range": carry, "carry_incl": carry_incl,
            "checked": bag, "bag_src": bag_src}, err


# ---------------- 카약 렌터카 ----------------
# 견적서 조건(자동 변속기)에 맞춰 '수동' 차량은 제외. 광고 칸도 제외. 가격은 카약이 표시한 4일 총액.
_CAR_CACHE = {}


def fetch_car(page, url, key, prev_total):
    # 최저가와 SUV를 같은 페이지에서 읽어 카약 접속 횟수를 줄임
    if url not in _CAR_CACHE:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(15000)
        _CAR_CACHE[url] = page.inner_text("body")
    body = _CAR_CACHE[url]
    save_debug(f"car_{key}.txt", body)
    if has(body, BLOCK):
        return None, "카약이 자동 조회를 차단함 (사용자 확인 요구)"
    want_suv = "suv" in key
    vals = []
    for blk in body.split("상세 정보 보기")[1:]:
        if "광고" in blk.split("상품 확인")[0][-40:]:
            continue
        if "수동" in blk:
            continue
        if want_suv and "SUV" not in blk:
            continue
        v = won_values(blk, 10000, 5000000)
        if v:
            vals.append(v[0])  # 칸의 첫 가격이 할인 적용된 총액
    if not vals:
        return None, "자동 변속기" + (" SUV" if want_suv else "") + " 차량을 찾지 못함"
    return min(vals), None



# ---------------- 호텔 공식 홈페이지(무료 취소 회원가) ----------------
# 오라·조에트리·투림은 같은 예약엔진(eMascaró bookcore), 메르쿠르는 아코르(all.accor.com).
# 엔진 화면의 'Price with discount'(할인 적용가)와 회원가(Privilege Club / World of Hyatt / TURIM Club / ALL)를 읽는다.
EUR_KRW_DEFAULT = 1475  # 환율 조회가 모두 실패했을 때 쓰는 기본값 (2026-11-26 기준)
EUR_KRW = EUR_KRW_DEFAULT  # 실행할 때마다 fetch_eur_krw()가 갱신하고, 공식 홈페이지 유로 요금 환산에 쓴다
# 직전 실행이 쓴 환율(prices.json에 저장돼 있던 값). 올인 환산 기록을 처음 만들 때 어제 값을 어제 환율로 맞춘다.
EUR_KRW_PREV = EUR_KRW_DEFAULT
# 유로→원 환율 공개 API (앞에서부터 시도, 실패하면 다음 것으로)
EUR_KRW_API = [
    ("frankfurter", "https://api.frankfurter.app/latest?from=EUR&to=KRW"),
    ("er-api", "https://open.er-api.com/v6/latest/EUR"),
]
EMAS_OCC = ("%5B%7B%22adults%22%3A%202%2C%20%22children%22%3A%200%2C%20%22ages%22%3A%20%22%22%7D%5D")
OFFICIAL = {
    "1": {"site": "올라 공식(Privilege Club)", "engine": "emascaro", "cur": "auto",
          "home": "https://booking.ohlaboutiquehotels.com/en/",
          "url": "https://booking.ohlaboutiquehotels.com/en/bookcore/availability/ohlcrs/{ci}/{co}/2/0/?rrc=1&adults=2&occupancies=" + EMAS_OCC + "&occp=1",
          "ci": "2027-09-06", "co": "2027-09-10", "nights": 4,
          "room": ["essential"], "cancel": "Free cancellation", "meal": "Bed & Breakfast"},
    "2": {"site": "조에트리 공식(World of Hyatt)", "engine": "emascaro", "cur": "auto",
          "url": "https://bookings.hyattinclusivecollection.com/bookcore/availability/satorre/{ci}/{co}/2/0/?rrc=1&adults=2&occupancies=" + EMAS_OCC + "&occp=1",
          "ci": "2027-09-10", "co": "2027-09-14", "nights": 4,
          "room": ["ponent"], "cancel": "Free cancellation", "meal": "Bed & Breakfast"},
    "3": {"site": "아코르 공식(ALL 회원가)", "engine": "accor", "cur": "EUR",
          "url": "https://all.accor.com/booking/en/accor/hotel/1975?dateIn={ci}&nights=3&compositions=2&stayplus=false",
          "ci": "2027-09-14", "co": "2027-09-17", "nights": 3,
          "room": ["superior room with 1 double bed"], "cancel": "Free cancellation", "meal": "Breakfast included"},
    "4": {"site": "투림 공식(TURIM Club)", "engine": "emascaro", "cur": "auto",
          "url": "https://bookings.turim-hotels.com/en/bookcore/availability/turimboulevard/{ci}/{co}/2/0/?rrc=1&adults=2&occupancies=" + EMAS_OCC + "&occp=1",
          "ci": "2027-09-17", "co": "2027-09-18", "nights": 1,
          "room": ["double superior"], "cancel": "Free cancellation", "meal": "Bed & Breakfast"},
}

# ---------------- 세비야 센터·원샷·페스타나: mirai 예약엔진 ----------------
# 호텔 공식 사이트의 예약 화면을 체크인·박수·2인을 실은 URL로 바로 열면 그 날짜 요금이 뜬다.
# 화면은 방 카드마다 '취소 조건 / 요금(Offer) / 식사(Accommodation plan)'을 고르게 되어 있고,
# 카드 오른쪽 아래에 지금 고른 조합의 숙박 전체 금액(회원 혜택 적용가)과 1박 평균이 나온다.
# 기본 선택은 가장 싼 조합(보통 환불불가)이라, 실제 예약 조건인 '무료 취소 + 조식 포함'을 클릭해 고른 뒤 금액을 읽는다.
# (페스타나 아레나 바르셀로나는 무료 취소 요금이 없어 환불불가 요금 그대로 기록한다)
MIRAI_PARTIES = "W3siYWR1bHRzIjoyLCJjaGlsZHJlbiI6W119XQ%3D%3D"  # [{"adults":2,"children":[]}]


def mirai_url(cfg):
    """mirai 예약엔진 화면 URL (체크인 DD/MM/YYYY, 박수, 2인)."""
    a = datetime.strptime(cfg["ci"], "%Y-%m-%d")
    b = datetime.strptime(cfg["co"], "%Y-%m-%d")
    nights = cfg.get("nights") or (b - a).days
    cin = urllib.parse.quote(a.strftime("%d/%m/%Y"), safe="")
    return (f"https://{cfg['host']}{cfg['path']}?chainSelectorValue={cfg['chain']}"
            f"&checkin={cin}&idtokenprovider={cfg['idtoken']}&currency=KRW&idchain={cfg['idchain']}"
            f"&clientCode=&hsri=02080&lang=en&nights={nights}&parties={MIRAI_PARTIES}&type=chain&step=1")


# 일정 2 공식 홈페이지 (바르셀로나 올라 9/8~9/12 · 마요르카 조에트리 9/12~9/16 · 세비야 센터 9/16~9/19 · 원샷 포르투 9/19~9/22)
OFFICIAL_S2 = {
    "1": {"site": "올라 공식(Privilege Club)", "engine": "emascaro", "cur": "auto",
          "home": "https://booking.ohlaboutiquehotels.com/en/",
          "url": "https://booking.ohlaboutiquehotels.com/en/bookcore/availability/ohlcrs/{ci}/{co}/2/0/?rrc=1&adults=2&occupancies=" + EMAS_OCC + "&occp=1",
          "ci": "2027-09-08", "co": "2027-09-12", "nights": 4,
          "room": ["essential"], "cancel": "Free cancellation", "meal": "Bed & Breakfast"},
    "2": {"site": "조에트리 공식(World of Hyatt)", "engine": "emascaro", "cur": "auto",
          "url": "https://bookings.hyattinclusivecollection.com/bookcore/availability/satorre/{ci}/{co}/2/0/?rrc=1&adults=2&occupancies=" + EMAS_OCC + "&occp=1",
          "ci": "2027-09-12", "co": "2027-09-16", "nights": 4,
          "room": ["ponent"], "cancel": "Free cancellation", "meal": "Bed & Breakfast"},
    "3": {"site": "세비야 센터 공식(Hoteles Center)", "engine": "mirai",
          "host": "www.hotelescenter.es", "path": "/en/bookingstep1/", "home": "https://www.hotelescenter.es/en/",
          "chain": "410", "idtoken": "33409455", "idchain": "500343",
          "ci": "2027-09-16", "co": "2027-09-19", "nights": 3,
          "room": ["standard"], "exclude": ["extra bed", "suite"]},
    "4": {"site": "원샷 공식(One Shot)", "engine": "mirai",
          "host": "www.oneshothotels.com", "path": "/reservations/bookingstep1.html",
          "chain": "17576", "idtoken": "100377172", "idchain": "501180",
          "ci": "2027-09-19", "co": "2027-09-22", "nights": 3,
          "room": ["standard"], "exclude": ["single"]},
}

# 일정 3 공식 홈페이지 (마요르카 조에트리 9/8~9/12 · 포르투 원샷 9/12~9/15 · 세비야 센터 9/15~9/18 · 페스타나 바르셀로나 9/18~9/22)
OFFICIAL_S3 = {
    "1": {"site": "조에트리 공식(World of Hyatt)", "engine": "emascaro", "cur": "auto",
          "url": "https://bookings.hyattinclusivecollection.com/bookcore/availability/satorre/{ci}/{co}/2/0/?rrc=1&adults=2&occupancies=" + EMAS_OCC + "&occp=1",
          "ci": "2027-09-08", "co": "2027-09-12", "nights": 4,
          "room": ["ponent"], "cancel": "Free cancellation", "meal": "Bed & Breakfast"},
    "2": {"site": "원샷 공식(One Shot)", "engine": "mirai",
          "host": "www.oneshothotels.com", "path": "/reservations/bookingstep1.html",
          "chain": "17576", "idtoken": "100377172", "idchain": "501180",
          "ci": "2027-09-12", "co": "2027-09-15", "nights": 3,
          "room": ["standard"], "exclude": ["single"]},
    "3": {"site": "세비야 센터 공식(Hoteles Center)", "engine": "mirai",
          "host": "www.hotelescenter.es", "path": "/en/bookingstep1/", "home": "https://www.hotelescenter.es/en/",
          "chain": "410", "idtoken": "33409455", "idchain": "500343",
          "ci": "2027-09-15", "co": "2027-09-18", "nights": 3,
          "room": ["standard"], "exclude": ["extra bed", "suite"]},
    "4": {"site": "페스타나 공식(Pestana Guest Club)", "engine": "mirai",
          "host": "www.pestana.com", "path": "/step1",
          "chain": "36249", "idtoken": "100378245", "idchain": "500659",
          "ci": "2027-09-18", "co": "2027-09-22", "nights": 4,
          "room": ["standard"], "exclude": ["suite", "premium", "family"]},
}

OFF_FIG_JS = r"""
() => [...document.querySelectorAll('figure')].map(f => ({
  heads: [...f.querySelectorAll('h3')].map(h => h.innerText.replace(/\s+/g, ' ').trim()),
  text: f.innerText
})).filter(r => /€|₩/.test(r.text))
"""

ACCOR_CARD_JS = r"""
() => [...document.querySelectorAll('h3')].map(h => {
  let el = h.parentElement, d = 0;
  while (el && d < 6 && (el.innerText || '').length < 1600) { el = el.parentElement; d++; }
  return {head: (h.innerText || '').trim(), text: ((el || h).innerText || '').slice(0, 1500)};
}).filter(r => /€|₩/.test(r.text))
"""

OFF_MONEY = re.compile(r"(?:€|₩)\s*([\d.,]+)")
PENSIONS = ("Bed & Breakfast", "Room Only", "Half Board", "All Inclusive", "Full Board")


def _amt(s):
    s = s.strip().replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", "")
    return float(s)


def _money_in(text):
    out = []
    for m in OFF_MONEY.finditer(text):
        try:
            out.append(_amt(m.group(1)))
        except ValueError:
            pass
    return out


def parse_emascaro(rooms, cfg):
    """예약엔진 화면의 방/요금 블록에서 (객실, 요금명, 무료취소 문구, 기준가, 회원가)를 뽑는다."""
    nights = cfg["nights"]
    for r in rooms:
        heads = r.get("heads") or []
        if not heads:
            continue
        room = heads[0]
        if not any(w in room.lower() for w in cfg["room"]):
            continue
        text = r.get("text") or ""
        # 요금 이름(h3) 위치로 블록을 나눈다
        idx = []
        for h in heads[1:]:
            i = text.find(h)
            if i >= 0:
                idx.append((i, h))
        idx.sort()
        blocks = []
        for n, (i, h) in enumerate(idx):
            j = idx[n + 1][0] if n + 1 < len(idx) else len(text)
            blocks.append((h, text[i:j]))
        if not blocks:
            blocks = [(heads[0], text)]
        for rate, seg in blocks:
            if cfg["cancel"].lower() not in seg.lower():
                continue
            lines = [l.strip() for l in seg.split("\n") if l.strip()]
            # 식사 조건 단위로 나눔
            chunks, cur = [], []
            for l in lines:
                if l in PENSIONS and cur:
                    chunks.append(cur)
                    cur = [l]
                elif l in PENSIONS:
                    cur = [l]
                else:
                    cur.append(l)
            if cur:
                chunks.append(cur)
            for ch in chunks:
                body = "\n".join(ch)
                meal = ch[0] if ch and ch[0] in PENSIONS else ""
                if cfg["meal"].lower() not in (meal or "").lower():
                    continue
                # 회원가: 'UNLOCK PRICE <프로그램>' 다음 금액
                member = None
                for k, l in enumerate(ch):
                    if l.upper().startswith("UNLOCK PRICE"):
                        v = _money_in(l)
                        if not v:
                            for l2 in ch[k + 1:k + 4]:
                                v = _money_in(l2)
                                if v:
                                    break
                        if v:
                            member = v[0]
                        break
                # 할인 적용가: 'Price with discount' 다음 금액
                base = disc = None
                vals = _money_in("\n".join(l for l in ch if not l.upper().startswith("UNLOCK PRICE")))
                if vals:
                    base = vals[0]
                for k, l in enumerate(ch):
                    if l.lower().startswith("price with discount"):
                        for l2 in ch[k + 1:k + 2]:
                            v = _money_in(l2)
                            if v:
                                disc = v[0]
                        break
                if disc is None and vals:
                    disc = vals[-1]
                # 1박 요금으로 표시된 경우 숙박 전체로 환산
                low = body.lower()
                per_night = "average price/night" in low or "average price per night" in low
                mult = nights if per_night else 1
                cur_sym = "EUR" if "€" in body else ("KRW" if "₩" in body else cfg["cur"])
                cancel = next((l for l in lines if "free cancellation" in l.lower()), "")
                if disc:
                    return {"room": room, "rate": rate, "meal": meal, "cancel": cancel.strip(),
                            "cur": cur_sym, "public": disc * mult,
                            "member": (member * mult) if member else None,
                            "per_night": per_night, "raw": body[:600]}
    return None


def fetch_official_emascaro(page, key, cfg):
    url = cfg["url"].format(ci=cfg["ci"], co=cfg["co"])
    # 일부 엔진(올라)은 예약 화면을 그리기 전에 사이트 첫 화면에서 받는 쿠키가 필요함
    if cfg.get("home"):
        try:
            page.goto(cfg["home"], wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(4000)
        except Exception:
            pass
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    rooms = []
    no_avail = False
    for attempt in range(2):
        for _ in range(10):
            page.wait_for_timeout(4000)
            # 해당 날짜에 객실이 없으면 엔진이 no-availability 화면으로 넘어간다
            if "no-availability" in (page.url or ""):
                no_avail = True
                break
            try:
                rooms = page.evaluate(OFF_FIG_JS) or []
            except Exception:
                rooms = rooms or []
            if any(r.get("heads") and OFF_MONEY.search(r.get("text") or "") for r in rooms):
                if not any("Nombre de la tarifa." in (r.get("text") or "") for r in rooms):
                    break
        if no_avail or rooms:
            break
        # 첫 방문에서 화면이 비어 있으면 쿠키가 잡힌 뒤 한 번 더 들어간다
        page.wait_for_timeout(3000)
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
    if no_avail:
        save_debug(f"official_{key}.txt", f"=== {cfg['site']} {cfg['ci']}~{cfg['co']} / no-availability 화면 ===\n{page.url}")
        return None, "공식 사이트에 해당 날짜 예약 가능한 객실 없음 (판매 전이거나 매진)"
    res = parse_emascaro(rooms, cfg)
    try:
        body_txt = page.inner_text("body")[:2000]
    except Exception:
        body_txt = ""
    save_debug(f"official_{key}.txt",
               f"=== {cfg['site']} {cfg['ci']}~{cfg['co']} / 방 {len(rooms)}개 ===\n"
               f"=== 화면 앞부분 ===\n{body_txt}\n\n" +
               ("\n".join(f"- {r['heads'][0] if r.get('heads') else '?'} | {len(r.get('text',''))}자" for r in rooms[:12])) +
               "\n\n" + (f"선택: {res}\n" if res else "요금 블록을 찾지 못함\n") +
               "\n=== 원문(첫 3000자) ===\n" + "\n---\n".join((r.get("text") or "")[:1500] for r in rooms[:3]))
    if not res:
        return None, "공식 사이트에서 해당 객실의 무료 취소 요금을 찾지 못함"
    return res, None


def fetch_official_accor(page, key, cfg):
    url = cfg["url"].format(ci=cfg["ci"])
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    cards = []
    for _ in range(10):
        page.wait_for_timeout(4000)
        cards = page.evaluate(ACCOR_CARD_JS) or []
        if any("member rate" in (c.get("text") or "").lower() for c in cards):
            break
    # 무료 취소 + 조식 포함 조건으로 거르기
    for label in ("Free cancellation", "Breakfast included"):
        try:
            box = page.get_by_role("checkbox", name=label).first
            if box.count() and not box.is_checked():
                box.check(timeout=6000)
                page.wait_for_timeout(5000)
        except Exception:
            pass
    cards2 = page.evaluate(ACCOR_CARD_JS) or cards
    res = None
    for c in cards2:
        head = (c.get("head") or "").lower()
        if not any(w in head for w in cfg["room"]):
            continue
        t = c.get("text") or ""
        m_mem = re.search(r"Member rate\s*\n?\s*From\s*€\s*([\d.,]+)", t)
        m_pub = re.search(r"Public rate from\s*€\s*([\d.,]+)", t)
        if not m_pub and not m_mem:
            continue
        res = {"room": c.get("head"), "rate": "FLEXIBLE/무료취소·조식 필터", "meal": "Breakfast included",
               "cancel": "Free cancellation 필터 적용", "cur": "EUR",
               "public": _amt(m_pub.group(1)) if m_pub else None,
               "member": _amt(m_mem.group(1)) if m_mem else None,
               "per_night": False, "raw": t[:600]}
        break
    save_debug(f"official_{key}.txt",
               f"=== {cfg['site']} {cfg['ci']} / 카드 {len(cards2)}개 ===\n" +
               (f"선택: {res}\n" if res else "카드를 찾지 못함\n") +
               "\n=== 원문 ===\n" + "\n---\n".join((c.get("text") or "")[:800] for c in cards2[:6]))
    if not res:
        return None, "아코르 공식에서 해당 객실 요금을 찾지 못함"
    return res, None


# ---------------- 호텔 공식 홈페이지(mirai 예약엔진) ----------------
# 방 카드마다 (방 이름, 지금 고른 조합의 숙박 전체 금액·정가·1박 평균, 고를 수 있는 옵션 목록)을 읽는다.
MIRAI_CARDS_JS = r"""
() => {
  const out = [];
  for (const h of document.querySelectorAll('ui-text[aria-level="2"], h2, h3')) {
    let el = h, card = null;
    for (let i = 0; i < 8 && el; i++) {
      el = el.parentElement; if (!el) break;
      const t = el.innerText || '';
      if (/per night/i.test(t) && /Accommodation plan/i.test(t) && t.length < 4000) { card = el; break; }
    }
    if (!card) continue;
    const perEl = [...card.querySelectorAll('ui-text')].find(t => /per night/i.test(t.innerText || ''));
    let cells = [];
    if (perEl && perEl.parentElement) {
      const pv = [...perEl.parentElement.querySelectorAll('ui-view')].find(v => {
        const xs = [...v.querySelectorAll('ui-text')];
        return xs.length <= 3 && xs.some(t => /^[₩€]\s?[\d,.]+$/.test((t.innerText || '').trim()))
               && !/per night/i.test(v.innerText || '');
      });
      if (pv) cells = [...pv.querySelectorAll('ui-text')].map(t => ({p: (t.innerText || '').trim(), strike: /lineThrough/i.test(t.className || '')}));
    }
    const opts = [...card.querySelectorAll('ui-pressable')].map(p => ({t: (p.innerText || '').replace(/\s+/g, ' ').trim(), checked: /checked/i.test(p.className || '')})).filter(o => o.t && o.t.length < 160);
    out.push({room: (h.innerText || '').trim(), cells: cells,
              per: perEl ? (perEl.innerText || '').trim() : '', opts: opts,
              member: /Members' benefits applied/i.test(card.innerText || ''),
              mbadge: ((card.innerText || '').match(/Members' benefits applied\s*-?\d+%/i) || [''])[0]});
  }
  return out;
}
"""

# 카드 안에서 지정한 옵션(무료 취소·조식 포함)을 고르기 위한 요소 찾기
MIRAI_CLICK_JS = r"""
([idx, prefix]) => {
  const cards = [];
  for (const h of document.querySelectorAll('ui-text[aria-level="2"], h2, h3')) {
    let el = h, card = null;
    for (let i = 0; i < 8 && el; i++) {
      el = el.parentElement; if (!el) break;
      const t = el.innerText || '';
      if (/per night/i.test(t) && /Accommodation plan/i.test(t) && t.length < 4000) { card = el; break; }
    }
    if (card) cards.push(card);
  }
  const card = cards[idx];
  if (!card) return null;
  return [...card.querySelectorAll('ui-pressable')].find(p =>
    ((p.innerText || '').replace(/\s+/g, ' ').trim().toLowerCase().startsWith(prefix))) || null;
}
"""


def _mirai_num(s):
    """'₩1,234,567'·'€1.234,56' 같은 표시 금액을 (숫자, 통화)로."""
    s = (s or "").strip()
    cur = "EUR" if "€" in s else ("KRW" if "₩" in s else "")
    v = re.sub(r"[^\d.,]", "", s)
    if not v:
        return None, cur
    v = v.replace(".", "").replace(",", ".") if cur == "EUR" else v.replace(",", "")
    try:
        return float(v), cur
    except ValueError:
        return None, cur


def mirai_cards(page):
    try:
        return page.evaluate(MIRAI_CARDS_JS) or []
    except Exception:
        return []


def mirai_pick(cards, cfg):
    """설정한 객실(첫 카드)의 위치와 카드 내용"""
    keep = [w.lower() for w in (cfg.get("room") or ["standard"])]
    skip = [w.lower() for w in (cfg.get("exclude") or [])]
    for i, c in enumerate(cards):
        room = (c.get("room") or "").strip().lower()
        if not room or not any(w in room for w in keep):
            continue
        if any(w in room for w in skip):
            continue
        if not (c.get("cells") or []):
            continue
        return i, c
    return None, None


def mirai_opt(card, prefix):
    for o in (card or {}).get("opts") or []:
        if (o.get("t") or "").strip().lower().startswith(prefix):
            return o
    return None


def mirai_click(page, cfg, prefix):
    """카드의 해당 옵션을 실제 클릭으로 고르고, 화면에서 골라진 것을 확인한다.
    (화면이 다시 그려지며 요소가 바뀌므로 매번 다시 찾고, 안 되면 글자·좌표 클릭으로도 시도한다)"""
    for attempt in range(4):
        idx, card = mirai_pick(mirai_cards(page), cfg)
        o = mirai_opt(card, prefix)
        if not card or not o:
            return False
        if o.get("checked"):
            return True
        # 앞선 선택으로 아직 다시 그리는 중이면 기다렸다 누른다
        try:
            page.wait_for_load_state("networkidle", timeout=6000)
        except Exception:
            pass
        page.wait_for_timeout(1500)
        try:
            h = page.evaluate_handle(MIRAI_CLICK_JS, [idx, prefix.lower()])
            el = h.as_element() if h else None
        except Exception:
            el = None
        if el is None:
            page.wait_for_timeout(3000)
            continue
        try:
            el.scroll_into_view_if_needed(timeout=8000)
        except Exception:
            pass
        clicked = False
        for how in ("normal", "label", "force", "point"):
            try:
                if how == "normal":
                    el.click(timeout=10000)
                elif how == "label":
                    lab = el.query_selector("ui-text") or el
                    lab.click(timeout=6000)
                elif how == "force":
                    el.click(timeout=8000, force=True)
                else:
                    box = el.bounding_box()
                    if not box:
                        continue
                    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                clicked = True
            except Exception:
                clicked = False
            if clicked:
                break
        if not clicked:
            page.wait_for_timeout(3000)
            continue
        # 선택이 화면에 반영될 때까지(요금이 다시 계산될 때까지) 기다린다
        for _ in range(12):
            page.wait_for_timeout(1500)
            _, c2 = mirai_pick(mirai_cards(page), cfg)
            o2 = mirai_opt(c2, prefix)
            if o2 and o2.get("checked"):
                return True
    return False


def fetch_official_mirai(page, key, cfg):
    """mirai 예약엔진 화면에서 무료 취소·조식 포함 요금(숙박 전체, 회원 혜택 적용가)을 읽는다."""
    url = mirai_url(cfg)
    home = cfg.get("home")

    def blocked():
        try:
            t = page.inner_text("body")[:800]
        except Exception:
            t = ""
        return any(k in t for k in ("403 ERROR", "Request blocked", "Access Denied", "비정상적인 트래픽"))

    # 호텔 홈페이지를 먼저 열어 쿠키를 받고(WAF 통과), 예약 화면을 연다.
    # 차단 화면(403)이 나오면 홈페이지부터 다시 시도한다.
    ok = False
    for attempt in range(2):
        if home:
            try:
                page.goto(home, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(5000)
            except Exception:
                pass
        try:
            if home:
                page.goto(url, wait_until="domcontentloaded", timeout=60000, referer=home)
            else:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            print(f"  {cfg['site']}: 화면 열기 오류({attempt + 1}/2) {str(e)[:80]}")
            page.wait_for_timeout(6000)
            continue
        page.wait_for_timeout(3000)
        if not blocked():
            ok = True
            break
        print(f"  {cfg['site']}: 차단 화면(403) - {attempt + 1}/2번째 재시도")
        page.wait_for_timeout(10000)
    if not ok:
        try:
            body = page.inner_text("body")[:800]
        except Exception:
            body = ""
        save_debug(f"official_{key}.txt",
                   f"=== {cfg['site']} {cfg['ci']}~{cfg['co']} / 차단됨 ===\n{url}\n\n{body}")
        return None, "공식 사이트가 자동 조회를 차단함(403) — 부킹닷컴·구글 호텔 값으로 비교"
    # 쿠키 안내가 떠 있으면 닫아 둔다(없으면 그냥 지나감)
    try:
        b = page.get_by_role("button", name=re.compile(r"accept|agree", re.I)).first
        if b.count() and b.is_visible():
            b.click(timeout=4000)
            page.wait_for_timeout(1000)
    except Exception:
        pass

    cards, card = [], None
    for _ in range(18):
        page.wait_for_timeout(4000)
        cards = mirai_cards(page)
        _, card = mirai_pick(cards, cfg)
        if card:
            break
        try:
            body = page.inner_text("body")
        except Exception:
            body = ""
        low = body.lower()
        if has(body, NO_ROOM) or "no rooms available" in low or "no availability" in low or "no results" in low:
            save_debug(f"official_{key}.txt",
                       f"=== {cfg['site']} {cfg['ci']}~{cfg['co']} / 예약 가능한 객실 없음 ===\n{url}")
            return None, "공식 사이트에 해당 날짜 예약 가능한 객실 없음 (판매 전이거나 매진)"
    if not card:
        try:
            body = page.inner_text("body")[:1200]
        except Exception:
            body = ""
        save_debug(f"official_{key}.txt",
                   f"=== {cfg['site']} {cfg['ci']}~{cfg['co']} / 객실 카드 없음 ===\n{url}\n\n{body}\n\n" +
                   "\n".join(f"- {c.get('room')}" for c in cards[:20]))
        return None, "공식 사이트에서 해당 객실을 찾지 못함"

    # 실제 예약 조건에 맞춰 '무료 취소' → '조식 포함'을 차례로 고른다 (없는 조건은 그대로 둠)
    notes = []
    if mirai_opt(card, "free cancellation") is None:
        notes.append("무료 취소 요금 없음(환불불가 요금 기록)")
    elif not mirai_opt(card, "free cancellation").get("checked"):
        if not mirai_click(page, cfg, "free cancellation"):
            notes.append("무료 취소 선택 실패")
    page.wait_for_timeout(1200)
    _, card = mirai_pick(mirai_cards(page), cfg)
    if not card:
        return None, "공식 사이트 화면을 다시 읽지 못함"
    if mirai_opt(card, "breakfast included") is not None and not mirai_opt(card, "breakfast included").get("checked"):
        if not mirai_click(page, cfg, "breakfast included"):
            notes.append("조식 포함 선택 실패")
    page.wait_for_timeout(1500)
    idx, card = mirai_pick(mirai_cards(page), cfg)
    if not card:
        return None, "공식 사이트 화면을 다시 읽지 못함"

    final = strike = None
    cur = cfg.get("cur") or "KRW"
    for c in card.get("cells") or []:
        v, cu = _mirai_num(c.get("p"))
        if v is None:
            continue
        if cu:
            cur = cu
        if c.get("strike"):
            strike = v
        elif final is None:
            final = v
    if final is None:
        save_debug(f"official_{key}.txt", f"=== {cfg['site']} {cfg['ci']}~{cfg['co']} / 금액 읽기 실패 ===\n{url}\n{card}")
        return None, "공식 사이트 요금을 읽지 못함"
    per = None
    m = re.search(r"[₩€]\s*[\d.,]+\s*per night", card.get("per") or "", re.I)
    if m:
        per, _ = _mirai_num(m.group(0))

    # 어떤 요금으로 골랐는지(요금 이름·취소 조건)를 남긴다
    offer = next((o.get("t") for o in card.get("opts") or []
                  if o.get("checked") and re.search(r"%\s*off|rate|offer", o.get("t") or "", re.I)
                  and not (o.get("t") or "").lower().startswith(
                      ("free cancellation", "breakfast", "half board", "full board", "room only"))), "")
    fco = mirai_opt(card, "free cancellation")
    if fco and fco.get("checked"):
        cancel = fco.get("t")
    else:
        nr = next((o.get("t") for o in card.get("opts") or []
                   if o.get("checked") and re.match(r"(non[ -]?refundable|환불)", o.get("t") or "", re.I)), "")
        cancel = nr or "환불불가 요금"
    mo = mirai_opt(card, "breakfast included")
    meal = "Breakfast included" if (mo and mo.get("checked")) else "Room Only"
    badge = (card.get("mbadge") or "").replace("Members' benefits applied", "회원 혜택 적용").strip()
    rate = " · ".join(x for x in [offer, badge if card.get("member") else ""] if x) or "공식 요금"

    res = {"room": card.get("room"), "rate": rate, "meal": meal, "cancel": cancel,
           "cur": cur, "public": None, "member": final, "per_night": per, "strike": strike,
           "note": "; ".join(notes) or None}
    save_debug(f"official_{key}.txt",
               f"=== {cfg['site']} {cfg['ci']}~{cfg['co']} / {url} ===\n선택: {res}\n메모: {res['note']}\n" +
               "\n".join(f"- {c.get('room')} | {c.get('cells')} | {c.get('per')}" for c in cards[:12]))
    return res, None


def fetch_official(page, key, cfg):
    if cfg["engine"] == "accor":
        return fetch_official_accor(page, key, cfg)
    if cfg["engine"] == "mirai":
        return fetch_official_mirai(page, key, cfg)
    return fetch_official_emascaro(page, key, cfg)


# ---------------- 기록, 알림 ----------------
def record(rec, key, price, today):
    hist = rec.setdefault(key, [])
    prev = hist[-1]["krw"] if hist else None
    if hist and hist[-1]["date"] == today:
        hist[-1]["krw"] = price
    else:
        hist.append({"date": today, "krw": price})
    rec[key] = hist[-120:]
    return prev


def prune_store(store, keep):
    """현재 설정에 없는 옛 키(호텔 순서가 바뀌기 전 기록)를 덜어낸다. 지운 키 목록을 돌려준다."""
    gone = [k for k in list(store) if k not in keep]
    for k in gone:
        store.pop(k, None)
    return gone


def notify(title, msg):
    if not NTFY_TOPIC:
        return
    try:
        req = urllib.request.Request(f"https://ntfy.sh/{NTFY_TOPIC}", data=msg.encode("utf-8"),
                                     headers={"Title": title, "Tags": "airplane"})
        urllib.request.urlopen(req, timeout=15)
    except Exception as e:
        print("알림 실패:", e)


# ---------------- 알림 문구 ----------------
# 일정 구분은 track_hotels/track_extras가 받는 tag로 정해진다('' = 일정 1, 's2_' = 일정 2, 's3_' = 일정 3).
SCHED_NAMES = {"": "일정 1", "s2_": "일정 2", "s3_": "일정 3"}

# 내가 실제로 예약한 금액(유로, 현장 도시세 제외) — docs/index.html의 DEFAULT_HOTEL_ACTUAL·
# S2_DEFAULT_HOTEL_ACTUAL·S3_DEFAULT_HOTEL_ACTUAL과 같은 값이다(화면과 다르면 화면이 기준).
# key: (tag, 호텔 id) → (유로 금액, 예약한 요금 조건). 같은 조건의 조회가가 내려가면 예약가와 차이를 함께 알린다.
BOOKED_EUR = {
    ("", "1"): (1222.65, "breakfast"),     # 일정 1 올라 에이샴플레(조식 포함) [w3c0u2was1]
    ("", "2"): (2661, "ai"),               # 일정 1 조에트리 마요르카(올인클루시브) [grscmdzhf]
    ("s2_", "1"): (1259.70, "fc"),         # 일정 2 올라 에이샴플레(조식 포함 · 무료 취소) [tamcctcef1]
    ("s2_", "2"): (2557, "ai"),             # 일정 2 조에트리 마요르카(올인클루시브 20% 할인) [hggxhgg6h1]
    ("s3_", "1"): (2731, "ai"),             # 일정 3 조에트리 마요르카(올인클루시브) [esbgq9jtt]
}

# 기록 키 → 요금 조건. 조건이 다른 기록에는 예약가를 견주지 않는다(예: 올인클루시브 예약가를 조식 요금과 비교 금지).
BOOKED_COND = {"history": "breakfast", "gh_history": "breakfast",
               "fc_history": "fc", "gh_fc_history": "fc",
               "ai_history": "ai", "gh_ai_history": "ai",
               # 구글 조식 포함가 + 올인 차액 = 올인클루시브 환산가라서 조건은 'ai'
               "gh_ai_conv_history": "ai"}

# 조식 포함 → 올인클루시브 차액 (2인, 1박당 유로).
# 조에트리 공식(World of Hyatt) 무료취소 회원가 실조회: 2027-09-12~16 포넨트 룸 4박 기준
# 조식 포함 대비 올인클루시브가 +€1,440 (+€360/박) — 2026-12-09 확인.
AI_UPGRADE_EUR_PER_NIGHT = 360


def sched_head(tag, dates=""):
    """알림 머리에 붙일 '일정 2 · 9/12~9/16' 같은 표기를 만든다. 날짜를 모르면 일정 번호만."""
    name = SCHED_NAMES.get(tag, tag.rstrip("_") or tag)
    return f"{name} · {dates}" if dates else name


def url_dates(url):
    """조회 URL에 든 날짜를 '9/10~9/14'(하루면 '9/10')로 줄여 돌려준다. 날짜가 없으면 빈 문자열."""
    ds = re.findall(r"20\d{2}-(\d{2})-(\d{2})", url or "")
    if not ds:
        return ""
    first = f"{int(ds[0][0])}/{int(ds[0][1])}"
    if len(ds) > 1 and ds[1] != ds[0]:
        return f"{first}~{int(ds[1][0])}/{int(ds[1][1])}"
    return first


def alert_enabled(tag):
    """이 일정(tag)의 가격 하락을 ntfy로 보낼지. 지금은 일정 2만 보낸다."""
    return tag in ALERT_TAGS


def alert_line(sched, label, prev, val, booked_krw=None):
    """푸시 알림 한 줄. 예: [일정 2 · 9/12~9/16 | Google Zoëtry Mallorca] 2,542,635 -> 2,256,264 KRW (내 예약가 3,733,220원 대비 -1,476,956원)"""
    head = f"{sched} | {label}" if sched else label
    line = f"[{head}] {prev:,} -> {val:,} KRW"
    if booked_krw:
        d = val - booked_krw
        sign = "+" if d > 0 else ("-" if d < 0 else "")
        line += f" (내 예약가 {booked_krw:,}원 대비 {sign}{abs(d):,}원)"
    return line


def ai_uplift_krw(h, rate=None):
    """조식 포함 요금에 더할 올인클루시브 차액(원). 4박이면 +€1,440."""
    r = EUR_KRW if rate is None else rate
    return round(AI_UPGRADE_EUR_PER_NIGHT * (h.get("nights") or 1) * r)


def ai_conv_label(h):
    """올인 환산 기록·알림 이름. 조식 포함 원본과 섞이지 않게 기준을 이름에 적는다."""
    eur = int(AI_UPGRADE_EUR_PER_NIGHT * (h.get("nights") or 1))
    return f"Google {h['name']} 올인 환산(조식 포함+€{eur:,})"


def seed_ai_conv(rec, h, today):
    """올인 환산 기록을 처음 만들 때, 마지막 구글 조식 포함 기록(직전 조회)을 같은 기준으로 환산해 이어 둔다.
    그래야 첫날부터 그날의 하락을 알릴 수 있고, 비교 기준이 '조식 포함 + 올인 차액'으로 같다.
    (그날 값은 put이 오늘 날짜로 기록하므로 여기서는 오늘 이전 값만 옮긴다)"""
    if rec.get("gh_ai_conv_history"):
        return
    prev = [e for e in (rec.get("gh_history") or []) if e.get("date") != today and e.get("krw")]
    if not prev:
        return
    last = prev[-1]
    rec["gh_ai_conv_history"] = [{"date": last["date"],
                                  "krw": last["krw"] + ai_uplift_krw(h, EUR_KRW_PREV)}]


def track_hotels(page, hotels, off_map, store, off_store, tag, now, put):
    """호텔 묶음(일정 1 또는 일정 2)을 부킹닷컴 → 구글 호텔 → 공식 홈페이지 순서로 조회해 기록한다.
    tag는 debug 파일 이름 접두사('' 또는 's2_')로, 두 일정의 확인용 화면 글자가 섞이지 않게 한다."""
    for hid, h in hotels.items():
        rec = store.setdefault(hid, {})
        rec["name"], rec["dates"] = h["name"], h["dates"]
        sched = sched_head(tag, h.get("dates", ""))  # 어느 일정·날짜의 가격인지 알림에 함께 적는다

        def booked_krw(key):
            """이 기록과 같은 요금 조건으로 실제 예약한 금액을 오늘 환율로 환산한다. 없으면 None."""
            eur, cond = BOOKED_EUR.get((tag, hid), (None, None))
            if not eur or BOOKED_COND.get(key) != cond:
                return None
            return round(eur * EUR_KRW)
        rec["last_check"] = now.strftime("%Y-%m-%d %H:%M")
        # 계산 방식이 바뀐 예전 기록(VAT 미포함 등)은 정확하지 않아 한 번 비움
        # 구글 호텔 조회 방식이 바뀌어(상세 화면 + ts) 이전 구글 값은 한 번 비움
        if rec.get("gh_method") != "gh-entity-v1":
            rec["gh_history"], rec["gh_fc_history"], rec["gh_ai_history"] = [], [], []
            rec["gh_method"] = "gh-entity-v1"
        if rec.get("method") != "rows-v6":
            for k in ("history", "fc_history", "ro_history", "ai_history", "ai_fc_history", "gh_history", "gh_fc_history", "gh_ai_history"):
                rec[k] = []
            rec["method"] = "rows-v6"
            for k in [x for x in rec if x.startswith("kayak_")]:
                rec.pop(k, None)

        try:
            rows, err = fetch_booking_rows(page, h, hid, tag)
        except Exception as e:
            rows, err = None, f"조회 오류: {str(e)[:80]}"
        if rows:
            r, room_used, rooms = analyze_rows(rows, h["room"])
            rec["room_used"] = room_used or f"견적 객실을 찾지 못해 전체 최저가 사용 (표의 객실: {', '.join(rooms)[:150]})"
        else:
            r = {"breakfast": None, "fc": None, "ro": None, "ai": None, "ai_fc": None}
        nb = "조식 포함 요금이 표에 없음" if rows and r["breakfast"] is None else err
        put(rec, "history", r["breakfast"], "last_error", nb, h["name"], sched=sched, booked=booked_krw("history"), tag=tag)
        put(rec, "fc_history", r["fc"], "fc_error", ("조식 포함 무료 취소 요금이 없음" if rows and r["fc"] is None else err), h["name"] + " 무료취소", sched=sched, booked=booked_krw("fc_history"), tag=tag)
        put(rec, "ro_history", r["ro"], "ro_error", ("조식 미포함 요금이 없음" if rows and r["ro"] is None else err), h["name"] + " 조식없음", sched=sched, tag=tag)
        if h.get("all_inclusive"):
            put(rec, "ai_history", r["ai"], "ai_error", ("올인클루시브 요금이 표에 없음" if rows and r["ai"] is None else err), h["name"] + " 올인클루시브", sched=sched, booked=booked_krw("ai_history"), tag=tag)
            put(rec, "ai_fc_history", r["ai_fc"], "ai_fc_error", ("올인클루시브 무료 취소 요금이 표에 없음" if rows and r["ai_fc"] is None else err), h["name"] + " 올인클루시브 무료취소", sched=sched, tag=tag)

        try:
            g, gerr = google_hotel(page, hid, h, tag)
        except Exception as e:
            g, gerr = None, f"조회 오류: {str(e)[:80]}"
        notes = []

        def gp(cands, ref, label):
            v, e = gh_pick(cands, h, ref, label)
            if v is not None and e:
                notes.append(label + ": " + e)
            return v, e

        if g:
            k, kerr2 = gp(g["breakfast"], r["breakfast"], "조식 포함")
            kf, kferr = gp(g["fc"], r["fc"], "조식 포함 무료 취소")
        else:
            k, kerr2, kf, kferr = None, gerr, None, gerr
        # 올인클루시브 숙소는 구글 조식 포함 값 대신 아래 올인 환산가로 한 번만 알린다.
        # (같은 하락을 조식·무료취소·올인 환산으로 세 번 알리면 어떤 조건의 가격인지 헷갈린다 — 2026-12-09 요청)
        put(rec, "gh_history", k, "gh_error", kerr2, "Google " + h["name"], sched=sched, booked=booked_krw("gh_history"), tag=tag, alert=not h.get("all_inclusive"))
        put(rec, "gh_fc_history", kf, "gh_fc_error", kferr, "Google " + h["name"] + " 무료취소", sched=sched, booked=booked_krw("gh_fc_history"), tag=tag, alert=not h.get("all_inclusive"))
        if h.get("all_inclusive"):
            # 구글 호텔은 조식 포함 요금만 주므로(올인 표시 없음), 공식 홈페이지 무료취소 기준 차액을 더한
            # 올인클루시브 환산가를 따로 기록하고 이 값으로 알린다. 예약가 비교는 실제 올인 예약가(BOOKED_EUR 'ai').
            seed_ai_conv(rec, h, now.strftime("%Y-%m-%d"))
            conv = k + ai_uplift_krw(h) if k is not None else None
            put(rec, "gh_ai_conv_history", conv, "gh_ai_conv_error", kerr2 if k is None else None,
                ai_conv_label(h), sched=sched, booked=booked_krw("gh_ai_conv_history"), tag=tag)
            print("  google 올인 환산:", conv, ai_conv_label(h))
            ka, aerr = gp(g["ai"], r["ai"], "올인클루시브") if g else (None, gerr)
            put(rec, "gh_ai_history", ka, "gh_ai_error", aerr, "Google " + h["name"] + " 올인클루시브", sched=sched, booked=booked_krw("gh_ai_history"), tag=tag)
        rec["gh_note"] = "; ".join(notes) or None
        print(tag or "s1", h["name"], r, "| google:", k, kerr2 or "", rec["gh_note"] or "")

        oc = off_map.get(hid)
        if oc:
            orec = off_store.setdefault(hid, {})
            # 호텔 순서가 바뀌어 같은 키에 다른 호텔 기록이 남아 있으면 추이를 이어 쓰지 않는다(헛 알림·잘못된 비교 방지)
            if orec.get("name") and orec["name"] != oc["site"]:
                for k in ("history", "member_history", "public", "member", "room", "rate", "cancel", "meal", "per_night"):
                    orec.pop(k, None)
                orec["error"] = None
                orec["member_error"] = None
            orec["name"], orec["last_check"] = oc["site"], now.strftime("%Y-%m-%d %H:%M")
            try:
                ov, oerr = fetch_official(page, tag + hid, oc)
            except Exception as e:
                ov, oerr = None, f"조회 오류: {str(e)[:100]}"
            orec["error"] = oerr
            if ov:
                def to_krw(v):
                    return round(v * EUR_KRW) if ov["cur"] == "EUR" else round(v)
                orec["room"], orec["rate"], orec["cancel"], orec["meal"] = ov["room"], ov["rate"], ov["cancel"], ov["meal"]
                orec["cur"] = ov["cur"]
                if ov.get("per_night") is not None:
                    orec["per_night"] = ov["per_night"]
                else:
                    orec.pop("per_night", None)
                # 조회하면서 남긴 메모(무료 취소 요금 없음·조식 선택 실패 등)
                orec["note"] = ov.get("note")
                if ov.get("public") is not None:
                    orec["public"] = {"amt": round(ov["public"], 2), "krw": to_krw(ov["public"])}
                else:
                    orec.pop("public", None)
                if ov.get("member") is not None:
                    orec["member"] = {"amt": round(ov["member"], 2), "krw": to_krw(ov["member"])}
                    put(orec, "member_history", to_krw(ov["member"]), "member_error", None, oc["site"] + " 회원", sched=sched, tag=tag)
                else:
                    orec.pop("member", None)
                # mirai 엔진처럼 회원가 하나만 보여 주는 사이트는 그 금액을 가격 추이 기록에도 남긴다
                hist = ov["public"] if ov.get("public") is not None else ov.get("member")
                if hist is not None:
                    put(orec, "history", to_krw(hist), "error", None, oc["site"], sched=sched, tag=tag)
            print("  official:", oc["site"], ov and {kk: ov[kk] for kk in ("room", "rate", "public", "member", "cur")}, oerr or "")


def track_extras(page, extra_map, store, tag, now, put):
    """도시 간 항공·렌터카 참고가를 조회해 기록한다."""
    for key, e in extra_map.items():
        rec = store.setdefault(key, {})
        rec["name"] = e["name"]
        rec["last_check"] = now.strftime("%Y-%m-%d %H:%M")
        if rec.get("method") != "list-v3-bag20":
            rec["history"] = []
            rec["method"] = "list-v3-bag20"
        prev_hist = rec.get("history") or []
        try:
            if e["kind"] == "flight":
                res, verr = fetch_flight(page, e["url"], tag + key)
                if res:
                    rec["fare_base"] = res["fare"]
                    rec["airline"] = res["airline"]
                    rec["bag20"] = res["checked"]
                    rec["bag20_src"] = res["bag_src"]
                    rec["carry_add"] = res["carry"]
                    if res.get("carry_range"):
                        rec["carry_range"] = list(res["carry_range"])
                        rec["carry_incl"] = bool(res.get("carry_incl"))
                    v = res["total"]
                else:
                    v = None
            else:
                v, verr = fetch_car(page, e["url"], tag + key, prev_hist[-1]["krw"] if prev_hist else None)
        except Exception as err:
            v, verr = None, f"조회 오류: {str(err)[:80]}"
        # 이름에 이미 날짜가 있으면(항공 '바르셀로나→마요르카 9/12') 일정 번호만,
        # 없으면(렌터카) 조회 URL의 날짜를 붙여 어느 일정·날짜의 가격인지 알림에서 바로 보이게 한다
        sched = sched_head(tag, "" if re.search(r"\d{1,2}/\d{1,2}", e["name"]) else url_dates(e.get("url")))
        put(rec, "history", v, "error", verr, e["name"], sched=sched, tag=tag)
        print(e["name"], v, verr or "")


def make_put(alerts, today, tags=None):
    """가격을 기록하고, 알릴 만큼(3만 원 이상) 내려갔고 그 일정이 알림 대상이면 alerts에 한 줄 더한다.
    tags를 주면 그 일정만 알린다(기본은 ALERT_TAGS — 일정 2)."""

    def put(rec, key, val, err_key, err, label, sched="", booked=None, tag=None, alert=True):
        rec[err_key] = err
        if val is None:
            return
        prev = record(rec, key, val, today)
        if not alert:
            return  # 기록만 하고 알림은 보내지 않는다(같은 가격을 다른 기준으로 이미 알리는 경우)
        if prev is None or prev - val < DROP_ALERT_KRW:
            return
        if not (alert_enabled(tag) if tags is None else tag in tags):
            return  # 기록만 하고 알림은 보내지 않는 일정
        alerts.append(alert_line(sched, label, prev, val, booked))

    return put


def main():
    from playwright.sync_api import sync_playwright
    global EUR_KRW, EUR_KRW_PREV
    only = ""
    for a in sys.argv[1:]:
        if a.lstrip("-") in ("s1", "s2", "s3"):
            only = a.lstrip("-")
    data = {"updated": None, "hotels": {}}
    if os.path.exists(DATA_PATH):
        with open(DATA_PATH, encoding="utf-8") as f:
            data = json.load(f)
    now = datetime.now(KST)
    today = now.strftime("%Y-%m-%d")
    alerts = []

    # 직전 실행이 저장해 둔 환율(올인 환산 기록을 처음 만들 때 어제 값을 어제 환율로 맞추는 데 쓴다)
    try:
        pr = float(data.get("eur_krw") or 0)
        EUR_KRW_PREV = pr if 500 <= pr <= 5000 else EUR_KRW_DEFAULT
    except (TypeError, ValueError):
        EUR_KRW_PREV = EUR_KRW_DEFAULT

    # 최신 유로 환율을 받아 오늘 기록에 남기고, 공식 홈페이지 유로 요금 환산에도 쓴다
    rate, rate_date, rate_src = fetch_eur_krw(data.get("eur_krw"))
    EUR_KRW = rate
    data["eur_krw"] = rate
    if rate_date:
        data["eur_krw_date"] = rate_date
    data["eur_krw_src"] = rate_src
    data["eur_krw_updated"] = now.strftime("%Y-%m-%d %H:%M")
    print(f"환율 1 EUR = {rate:,}원 ({rate_src}{', 기준일 ' + rate_date if rate_date else ''})")

    put = make_put(alerts, today)  # 알림은 ALERT_TAGS(일정 2)만

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(locale="ko-KR", viewport={"width": 1366, "height": 900},
                                  user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                             "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36")
        page = ctx.new_page()

        if only in ("", "s1"):
            h1, o1, e1 = data.setdefault("hotels", {}), data.setdefault("official", {}), data.setdefault("extras", {})
            track_hotels(page, HOTELS, OFFICIAL, h1, o1, "", now, put)
            track_extras(page, EXTRAS, e1, "", now, put)
            # 설정에서 빠진 옛 호텔·요금 키는 남기지 않는다
            for store, keep, label in ((h1, HOTELS, "호텔"), (o1, OFFICIAL, "공식 요금"), (e1, EXTRAS, "이동·렌터카")):
                gone = prune_store(store, keep)
                if gone:
                    print(f"옛 기록 정리(일정 1 {label}): {', '.join(gone)}")
        if only in ("", "s2"):
            h2, o2, e2 = data.setdefault("hotels_s2", {}), data.setdefault("official_s2", {}), data.setdefault("extras_s2", {})
            track_hotels(page, HOTELS_S2, OFFICIAL_S2, h2, o2, "s2_", now, put)
            track_extras(page, EXTRAS_S2, e2, "s2_", now, put)
            # 호텔 순서가 바뀌기 전(세비야·포르투 이전) 남은 옛 키는 지운다
            for store, keep, label in ((h2, HOTELS_S2, "호텔"), (o2, OFFICIAL_S2, "공식 요금"), (e2, EXTRAS_S2, "이동·렌터카")):
                gone = prune_store(store, keep)
                if gone:
                    print(f"옛 기록 정리(일정 2 {label}): {', '.join(gone)}")
        if only in ("", "s3"):
            s3hot = data.setdefault("hotels_s3", {})
            s3off = data.setdefault("official_s3", {})
            s3ex = data.setdefault("extras_s3", {})
            track_hotels(page, {k: v for k, v in HOTELS_S3.items() if k not in REUSE_HOTELS_S3},
                         {k: v for k, v in OFFICIAL_S3.items() if k not in REUSE_HOTELS_S3},
                         s3hot, s3off, "s3_", now, put)
            track_extras(page, {k: v for k, v in EXTRAS_S3.items() if k not in REUSE_EXTRAS_S3}, s3ex, "s3_", now, put)
            # 같은 날짜(포르투 9/15~9/18, 세비야→포르투 9/15)는 일정 2 결과를 그대로 쓴다
            for hid in REUSE_HOTELS_S3:
                if data.get("hotels_s2", {}).get(hid):
                    s3hot[hid] = json.loads(json.dumps(data["hotels_s2"][hid]))
                if data.get("official_s2", {}).get(hid):
                    s3off[hid] = json.loads(json.dumps(data["official_s2"][hid]))
            for k in REUSE_EXTRAS_S3:
                if data.get("extras_s2", {}).get(k):
                    s3ex[k] = json.loads(json.dumps(data["extras_s2"][k]))
            # 설정에 없는 옛 호텔·요금 키(옛 올라·아코르 메르쿠르 기록)는 남기지 않는다
            for store, keep, label in ((s3hot, HOTELS_S3, "호텔"), (s3off, OFFICIAL_S3, "공식 요금"), (s3ex, EXTRAS_S3, "이동·렌터카")):
                gone = prune_store(store, keep)
                if gone:
                    print(f"옛 기록 정리(일정 3 {label}): {', '.join(gone)}")
        browser.close()

    data["updated"] = now.strftime("%Y-%m-%d %H:%M")
    os.makedirs(os.path.dirname(DATA_PATH), exist_ok=True)
    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    if alerts:
        notify("Honeymoon price drop", "\n".join(alerts))


if __name__ == "__main__":
    main()
