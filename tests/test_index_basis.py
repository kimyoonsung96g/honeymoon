"""docs/index.html의 숙소 가격 계산 기준 검사.

실제 사이트를 열지 않고, 페이지 스크립트를 quickjs로 돌려(브라우저 DOM·fetch는 모의)
"실제 예약가가 있는 숙소는 그 금액으로 고정 / 예약가 미확인 숙소는 공식 홈페이지 요금 기준 /
공식 조회가 막힌 숙소만 부킹닷컴·구글 값" 규칙과 화면 표시가 맞는지 확인한다.

    python3 -m unittest discover -s tests -v
"""
import json
import math
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "docs", "index.html")
PRICES = os.path.join(ROOT, "docs", "prices.json")

try:
    import quickjs  # type: ignore
except Exception:  # pragma: no cover - quickjs 없으면 건너뛴다
    quickjs = None

# 최소 DOM·localStorage·fetch 모의. then/catch는 동기 thenable로 처리해 fetch 체인을 바로 돌린다.
STUB = r"""
const __els = {};
function El(tag){
  this.tag=tag||'div'; this.textContent=''; this.innerHTML=''; this.className='';
  this.value=''; this.hidden=false; this.type=''; this.inputMode=''; this.style={};
  this.dataset={}; this.children=[];
  this.classList={add(){}, remove(){}, toggle(){}, contains(){return false;}};
}
El.prototype.appendChild=function(c){ this.children.push(c); return c; };
El.prototype.append=function(){ for(const c of arguments) this.children.push(c); };
El.prototype.insertBefore=function(c){ this.children.push(c); return c; };
El.prototype.setAttribute=function(){};
El.prototype.getAttribute=function(){ return null; };
El.prototype.addEventListener=function(){};
El.prototype.removeEventListener=function(){};
El.prototype.querySelector=function(){ return null; };
El.prototype.querySelectorAll=function(){ return []; };
El.prototype.getElementsByTagName=function(){ return []; };
Object.defineProperty(El.prototype,'lastChild',{get:function(){ return this.children.length?this.children[this.children.length-1]:null; }});
Object.defineProperty(El.prototype,'firstChild',{get:function(){ return this.children.length?this.children[0]:null; }});

const document={
  getElementById(id){ return __els['#'+id] || (__els['#'+id]=new El('div')); },
  createElement(tag){ return new El(tag); },
  createTextNode(text){ const e=new El('#text'); e.textContent=String(text); return e; },
  querySelector(sel){ return __els['q:'+sel] || (__els['q:'+sel]=new El('div')); },
  querySelectorAll(){ return []; },
  addEventListener(){},
  body:new El('body'), head:new El('head')
};
const localStorage={ getItem(){ return null; }, setItem(){}, removeItem(){} };
const window={ scrollTo(){}, matchMedia(){ return {matches:false, addEventListener(){}}; },
               addEventListener(){}, localStorage };
// quickjs에는 ICU가 없어 toLocaleString('ko-KR')이 천 단위 쉼표를 넣지 않는다 — 브라우저와 같게 맞춘다
Number.prototype.toLocaleString=function(loc, opts){
  const n=Number(this);
  if(opts && opts.maximumFractionDigits!==undefined) return n.toFixed(opts.maximumFractionDigits);
  const s=Math.abs(Math.round(n)).toString();
  return (n<0?'-':'')+s.replace(/\B(?=(\d{3})+(?!\d))/g,',');
};
// 구글 호텔 링크의 ts(protobuf)를 만드는 ghTS가 쓰는 base64
function btoa(str){
  const chars='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
  let out='';
  for(let i=0;i<str.length;i+=3){
    const a=str.charCodeAt(i), b=str.charCodeAt(i+1), c=str.charCodeAt(i+2);
    const have2=!isNaN(b), have3=!isNaN(c);
    const n=(a<<16)|((have2?b:0)<<8)|(have3?c:0);
    out+=chars[(n>>18)&63]+chars[(n>>12)&63]+(have2?chars[(n>>6)&63]:'=')+(have3?chars[n&63]:'=');
  }
  return out;
}
function SyncP(v, ok){ this.v=v; this.ok=(ok===undefined?true:ok); }
SyncP.prototype.then=function(fn){
  try{ const r=fn(this.v); return (r && r.then)?r:new SyncP(r); }
  catch(e){ return new SyncP(e,false); }
};
SyncP.prototype.catch=function(fn){
  if(this.ok) return this;
  try{ const r=fn(this.v); return (r && r.then)?r:new SyncP(r); }
  catch(e){ return new SyncP(e,false); }
};
// 페이지는 먼저 GitHub raw(prices.json)를 받아 보고 실패하면 상대 경로로 받는다.
// 모의에서는 raw는 404, 상대 경로는 __prices를 그대로 돌려준다.
function fetch(url){
  if(String(url).indexOf('raw.githubusercontent')<0 && String(url).indexOf('prices.json')>=0){
    return new SyncP({ok:true, json(){ return __prices; }});
  }
  return new SyncP({ok:false, status:404, json(){ return null; }});
}
"""

HARNESS = r"""
globalThis.__read=(id)=> (__els['#'+id]?__els['#'+id].textContent:'');
globalThis.__cell=(sel)=> (__els['q:'+sel]?__els['q:'+sel].textContent:'');
globalThis.__rows=(js)=> js.map(h=>({id:h.id, name:h.name, nights:h.nights, r:h.__calc(h)})).map(o=>o);
"""


def booked_from_index():
    """docs/index.html의 DEFAULT_*_HOTEL_ACTUAL 에서 (tag, 호텔 id) -> (금액, 통화)."""
    with open(INDEX, encoding="utf-8") as f:
        html = f.read()
    tags = {"DEFAULT_HOTEL_ACTUAL": "", "S2_DEFAULT_HOTEL_ACTUAL": "s2_",
            "S3_DEFAULT_HOTEL_ACTUAL": "s3_", "S4_DEFAULT_HOTEL_ACTUAL": "s4_"}
    out = {}
    for name, tag in tags.items():
        m = re.search(r"const " + name + r"\s*=\s*\{(.*?)\};", html, re.S)
        assert m, name + " 를 docs/index.html에서 찾지 못함"
        for hid, val, cur in re.findall(r"'(\d)'\s*:\s*\{v\s*:\s*'([\d.]+)'\s*,\s*cur\s*:\s*'([A-Z]+)'\s*\}", m.group(1)):
            out[(tag, hid)] = (float(val), cur)
    return out


def official_krw(of, fx, nights):
    """prices.json의 공식 요금에서 페이지가 쓰는 값(회원가 → 일반가 → 1박 평균×박수)을 원화로."""
    if not of:
        return None
    for key in ("member", "public"):
        amt = (of.get(key) or {}).get("amt")
        if amt and amt > 0:
            return round(amt * fx) if of.get("cur") == "EUR" else round(amt)
    per = of.get("per_night")
    if per and per > 0:
        v = per * nights
        return round(v * fx) if of.get("cur") == "EUR" else round(v)
    return None


@unittest.skipIf(quickjs is None, "quickjs 모듈이 없어 페이지 스크립트를 돌릴 수 없음")
class IndexBasisTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(INDEX, encoding="utf-8") as f:
            html = f.read()
        js = re.search(r"<script>(.*)</script>", html, re.S).group(1)
        with open(PRICES, encoding="utf-8") as f:
            cls.data = json.load(f)
        cls.ctx = quickjs.Context()
        cls.ctx.eval(STUB)
        cls.ctx.eval("var __prices=" + json.dumps(cls.data, ensure_ascii=False) + ";")
        cls.ctx.eval(js)      # 페이지 스크립트 실행(모의 fetch 체인이 동기로 끝난다)
        cls.ctx.eval(HARNESS)
        cls.fx = float(cls.data.get("eur_krw") or 1475)
        cls.booked = booked_from_index()

    def js(self, expr):
        return self.ctx.eval(expr)

    def jsj(self, expr):
        """JS 값을 JSON으로 받아 파이썬 객체로."""
        return json.loads(self.ctx.eval(f"JSON.stringify({expr})"))

    def rows(self, schedule):
        """[{id,name,nights,calc}] — 페이지의 HOTELS 배열과 그 계산 결과."""
        calc = {"s1": "hotelCalc", "s2": "s2HotelCalc", "s3": "s3HotelCalc", "s4": "s4HotelCalc"}[schedule]
        arr = {"s1": "HOTELS", "s2": "S2_HOTELS", "s3": "S3_HOTELS", "s4": "S4_HOTELS"}[schedule]
        return self.jsj(f"{arr}.map(h=>({{id:h.id, name:h.name, nights:h.nights, r:{calc}(h)}}))")

    def test_helpers(self):
        self.assertTrue(self.js("typeof officialBasis==='function'"))
        self.assertTrue(self.js("typeof basisLabel==='function'"))
        self.assertEqual(self.js("(officialBasis({cur:'EUR',cancel:'Free cancellation',public:{amt:100},member:{amt:80}},4)||{}).kind"), "회원가")
        self.assertEqual(self.js("(officialBasis({cur:'EUR',cancel:'Free cancellation',public:{amt:100},member:{amt:80}},4)||{}).amt"), 80)
        self.assertEqual(self.js("(officialBasis({cur:'KRW',public:{amt:100000},member:{amt:80000}},4)||{}).krw"), 80000)
        self.assertEqual(self.js("(officialBasis({cur:'EUR',cancel:'Free cancellation',member:{amt:80}},4)||{}).kind"), "회원가")
        self.assertEqual(self.js("(officialBasis({cur:'EUR',cancel:'Free cancellation',public:{amt:100}},4)||{}).kind"), "일반가")
        self.assertEqual(self.js("(officialBasis({cur:'KRW',per_night:1000},3)||{}).krw"), 3000)
        self.assertIsNone(self.js("officialBasis({error:'403'},3)"))

    def check_schedule(self, schedule, official_key, tag):
        rows = self.rows(schedule)
        self.assertTrue(rows, schedule + ": 호텔 목록이 비어 있음")
        official = self.data.get(official_key) or {}
        for row in rows:
            hid, name, r = row["id"], row["name"], row["r"]
            fixed = self.booked.get((tag, hid))
            if fixed:
                amt, cur = fixed
                want = amt * self.fx if cur == "EUR" else amt
                self.assertTrue(r["actual"], f"{tag} {name}: 실제 예약가가 우선되어야 함")
                self.assertAlmostEqual(r["v"], want, delta=1, msg=f"{tag} {name}: 실제 예약가 고정이 깨짐")
                self.assertEqual(r.get("basis"), "actual")
                continue
            if r.get("pending"):
                continue
            want = official_krw(official.get(hid), self.fx, row["nights"])
            if want is not None:
                self.assertEqual(r.get("basis"), "official",
                                 f"{tag} {name}: 공식 홈페이지 기준이어야 함 (지금 {r.get('basis')})")
                self.assertAlmostEqual(r["v"], want, delta=2,
                                       msg=f"{tag} {name}: 공식 요금 {want:,} vs 페이지 {r['v']:,.0f}")
                self.assertFalse(r.get("offMiss"))
            else:
                # 공식 조회가 막힌 숙소는 부킹닷컴·구글 값으로 돌아가되 0원이 되면 안 된다
                self.assertEqual(r.get("basis"), "booking", f"{tag} {name}: 공식 조회 불가 시 부킹닷컴·구글 기준이어야 함")
                self.assertTrue(r.get("offMiss"))
                self.assertGreater(r["v"], 0, f"{tag} {name}: 공식 조회 불가 숙소가 0원이 됨")

    def test_schedule_1(self):
        self.check_schedule("s1", "official", "")

    def test_schedule_2(self):
        self.check_schedule("s2", "official_s2", "s2_")

    def test_schedule_3(self):
        self.check_schedule("s3", "official_s3", "s3_")

    def test_schedule_4(self):
        self.check_schedule("s4", "official_s2", "s4_")

    def test_labels_and_notes(self):
        self.js("calculate(); s2Calc(); s3Calc(); s4Calc();")
        notes = {k: self.js(f"__read('{el}')") for k, el in
                 (("s1", "aiNote"), ("s2", "s2bHotelNote"), ("s3", "s3bHotelNote"), ("s4", "s4bHotelNote"))}
        for k, text in notes.items():
            self.assertIn("공식 홈페이지", text, f"{k} 기준 안내가 없음: {text}")
        # 세비야 센터는 공식 사이트가 403으로 막혀 부킹닷컴·구글 값으로 계산한다는 안내가 붙는다
        for k in ("s2", "s3", "s4"):
            if any(o.get("error") and not (o.get("public") or o.get("member"))
                   for hid, o in (self.data.get("official_s2") or {}).items() if hid in ("3",)):
                self.assertIn("공식 조회 불가", notes[k], f"{k}: {notes[k]}")

    def test_displayed_price_matches_calc(self):
        """각 일정 화면의 호텔별 금액·합계가 계산 결과와 같아야 한다."""
        self.js("calculate(); s2Calc(); s3Calc(); s4Calc();")
        fmt = lambda n: f"{math.floor(n + 0.5):,}원"
        for schedule, cells in (("s1", "bHotel"), ("s2", "s2bHotel"), ("s3", "s3bHotel"), ("s4", "s4bHotel")):
            rows = self.rows(schedule)
            want = fmt(sum(r["r"]["v"] for r in rows))
            got = self.js(f"__read('{cells}')")
            self.assertEqual(got, want, f"{schedule} 호텔 합계 표시가 계산과 다름")
        call = {"s1": ("hotelCalc", "HOTELS"), "s2": ("s2HotelCalc", "S2_HOTELS"),
                "s3": ("s3HotelCalc", "S3_HOTELS"), "s4": ("s4HotelCalc", "S4_HOTELS")}
        # 일정 1은 호텔 카드에 data 속성을 두지 않아 합계로만 확인한다
        for schedule, ids in (("s2", ["1", "2", "3", "4"]), ("s3", ["1", "2", "3", "4"]), ("s4", ["1", "3", "4"])):
            fn, arr = call[schedule]
            for hid in ids:
                want = fmt(self.js(f"{fn}({arr}.find(h=>h.id==='{hid}')).v"))
                sel = f'[data-{schedule}price="{hid}"]'
                got = self.js(f"__cell('{sel}')")
                self.assertEqual(got, want, f"{schedule} {hid} 표시 금액이 계산과 다름")

if __name__ == "__main__":
    unittest.main()
