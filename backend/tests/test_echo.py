"""유사 사건 검색(echo.py) 점검 (네트워크·실제 DB 없음, 수작업으로 계산한 합성 데이터).

실행: cd backend && .venv/bin/python tests/test_echo.py
"""
import copy
import itertools
import json
import math
import os
import statistics
import sys
from datetime import date as Date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import echo, events, lp  # noqa: E402
from kecho.echo import FEATURES, MARKET, backtest, block, check, features, metrics, search  # noqa: E402
from kecho.series import LABELS, RELEASE  # noqa: E402


def close(a, b, tol=1e-6):
    """두 리스트가 같다(None은 None끼리, 숫자는 tol 안)."""
    assert len(a) == len(b), (a, b)
    for x, y in zip(a, b):
        assert (x is None and y is None) or (x is not None and y is not None and abs(x - y) <= tol), (a, b)


def raises(exc, fn, *args, **kw):
    try:
        fn(*args, **kw)
    except exc as e:
        return e
    raise AssertionError("%s가 나야 한다" % exc.__name__)


def floats(x):
    if isinstance(x, float):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from floats(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from floats(v)


def weekdays(n, start=Date(2019, 1, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(1)
    return out


def month(k, y0=2018):
    return "%04d-%02d" % (y0 + k // 12, k % 12 + 1)


# ---------------------------------------------------------------- 국면 특징

FD = weekdays(200)
CHG = [0.0] + [1.0 if i % 2 else 3.0 for i in range(1, 200)]   # 환율의 일별 100·ln 변화(%): 1, 3 교대 → 어느 60개를 잡아도 합 120
LNX = list(itertools.accumulate(CHG))
CPI = {month(k): 100 * math.exp(0.002 * k) for k in range(48)}   # 12개월 차 = 2.4%


def feat_raw():
    """환율(1, 3% 교대), KOSPI(영업일마다 +0.2%), 금리(3 + 0.01·i), 스프레드(0.5 + 0.001·i, 100번째 날은 관측 없음)."""
    return {"kr_fx_d": {d: 1000 * math.exp(s / 100) for d, s in zip(FD, LNX)},
            "kr_kospi_d": {d: 2000 * math.exp(0.002 * i) for i, d in enumerate(FD)},
            "kr_rate3_d": {d: 3 + 0.01 * i for i, d in enumerate(FD)},
            "kr_spread_aa_d": {d: 0.5 + 0.001 * i for i, d in enumerate(FD) if i != 100}}


def test_features_known():
    """수작업 계산: 사건일 FD[100](2019-05-21). next_day의 pre = 그날(100번째 관측), same_day의 pre = 전날(99번째). 스프레드는 그날 관측이
    없는 달력이라 두 규칙 모두 99번째. 물가는 2019-05의 두 달 전(2019-03)과 그 12개월 전."""
    raw, mon, D = feat_raw(), {"kr_cpi": CPI}, FD[100]
    sd = math.sqrt(20 / 19)   # 20개 변화 = 1이 10개, 3이 10개: 편차 ±1, 표본 분산 20/19
    close(features(raw, mon, D, "next_day"), [120.0, sd, 12.0, 4.0, 0.6, 0.599, 2.4], 1e-9)
    close(features(raw, mon, D, "same_day"), [120.0, sd, 12.0, 3.99, 0.6, 0.599, 2.4], 1e-9)
    assert list(FEATURES) == ["fx_60", "fx_vol", "kospi_60", "rate3", "rate3_60", "spread", "cpi_yoy"]
    # 관측이 모자라면 그 특징만 None: 30번째 날은 60영업일 전이 없고, 물가는 12개월 전(2017-12)이 없다
    close(features(raw, mon, FD[30], "next_day"), [None, sd, None, 3.3, None, 0.53, None], 1e-9)
    assert features(raw, mon, FD[10], "next_day")[1] is None          # 변동성은 직전 변화 20개가 필요하다
    assert features(raw, mon, "2018-12-01", "next_day") == [None] * 7  # 첫 관측 전
    assert features(raw, {}, D, "next_day")[6] is None and features({}, mon, D, "next_day")[:6] == [None] * 6


def test_features_no_leak():
    """pre 후의 일별 값과 두 달 전보다 늦은 물가를 아무리 바꿔도 특징은 그대로. pre 값을 바꾸면 달라진다(시험이 뭔가를 본다)."""
    raw, mon, D = feat_raw(), {"kr_cpi": CPI}, FD[100]
    for rule, pre in (("next_day", 100), ("same_day", 99)):
        want = features(raw, mon, D, rule)
        late = {s: {d: (v * 3.7 + 100 if d > FD[pre] else v) for d, v in o.items()} for s, o in raw.items()}   # 사건일 후(same_day는 사건일 포함)
        cpi2 = {m: (v * 5 if m > "2019-03" else v) for m, v in CPI.items()}                                   # 2019-03 이후 전부
        assert features(late, {"kr_cpi": cpi2}, D, rule) == want, rule
        now = {s: dict(o, **{FD[pre]: o[FD[pre]] * 1.1}) for s, o in raw.items() if s != "kr_spread_aa_d"}
        assert features(dict(raw, **now), mon, D, rule) != want, rule
    assert features(raw, {"kr_cpi": dict(CPI, **{"2019-03": CPI["2019-03"] * 1.1})}, D, "next_day") != features(raw, {"kr_cpi": CPI}, D, "next_day")


# ---------------------------------------------------------------- 사건 후의 기록

def test_paths():
    assert echo._mshift("2020-01", -14) == "2018-11" and echo._mshift("2020-12", 1) == "2021-01" and echo._mshift("2020-03", 0) == "2020-03"
    assert echo._qshift("2020-Q1", -1) == "2019-Q4" and echo._qshift("2020-Q4", 5) == "2022-Q1"
    # y[k] = 2k + 3·(k mod 12) + (사건 달 k = 17부터 +7): 추세와 계절 + 올해만의 일
    y = lambda k: 2 * k + 3 * (k % 12) + (7 if k >= 17 else 0)   # noqa: E731
    obs = {month(k, 2019): float(y(k)) for k in range(36)}
    E, hs = "2020-06", lp.TABLE
    assert echo._path(obs, False, echo._mshift, E, hs) == [12, 17, 27, 42, 36]        # y[E+h] − y[E−1]: 계절이 섞인다
    assert echo._path(obs, False, echo._mshift, E, hs, True) == [7, 7, 7, 7, 0]       # 1년 전 같은 기간의 변화를 뺀다: 12개월 뒤는 1년 전 값에 올해 일이 들어가 0
    gap = {m: v for m, v in obs.items() if m != month(20, 2019)}                      # E+3이 없다
    assert echo._path(gap, False, echo._mshift, E, hs) == [12, 17, None, 42, 36]
    assert echo._path(gap, False, echo._mshift, E, hs, True) == [7, 7, None, 7, 0]
    assert echo._path(obs, False, echo._mshift, "2019-03", hs, True) == [None] * 5    # 13개월 전이 없다
    close(echo._path({m: math.exp(v / 100) for m, v in obs.items()}, True, echo._mshift, E, hs, True), [7, 7, 7, 7, 0], 1e-9)   # log: 100·ln
    assert echo._path({m: (0.0 if m == month(16, 2019) else v) for m, v in obs.items()}, True, echo._mshift, E, hs) == [None] * 5   # 0 이하는 log 불가
    q = {echo._qshift("2019-Q1", k): 100 * math.exp(0.5 * k) for k in range(12)}      # 100·ln 변화 = 50·(j + 1)
    close(echo._path(q, True, echo._qshift, "2020-Q2", echo.Q_HORIZONS), [50, 100, 150, 250], 1e-9)
    close(echo._path(q, True, echo._qshift, "2021-Q3", echo.Q_HORIZONS), [50, 100, None, None], 1e-9)   # 2021-Q4까지만 있다: +2, +4분기는 데이터 밖
    assert echo._path({}, True, echo._qshift, "2020-Q2", echo.Q_HORIZONS) == [None] * 4


# ---------------------------------------------------------------- 블록

N = 700
DAYS = weekdays(N)
IDX = [10, 30] + list(range(80, 620, 6))   # 사건이 있는 영업일 위치. 앞의 둘은 국면 특징이 모자라 빠진다
SIZES = {i: ((i * 37) % 11 - 5) / 50 for i in IDX}


def curve(s):
    if s == "kr_spread_aa_d":
        return lambda i: 0.5 + 0.001 * i
    if events.kind(s) == "log":
        c = 0.002 if s == "kr_kospi_d" else 0.001
        return lambda i: 1000 * math.exp(c * i)
    return lambda i: 3 + 0.01 * i


def synth():
    """결과변수 12개(영업일 700개, 환율은 690개, 스프레드는 695개까지), 사건 계열(ev_us_mp), 월간(물가·소비자심리·수출), 분기(GDP)."""
    raw = {}
    for s in events.OUTCOMES:
        f = curve(s)
        raw[s] = {d: f(i) for i, d in enumerate(DAYS[:{"kr_fx_d": 690, "kr_spread_aa_d": 695}.get(s, N)])}
    raw["ev_us_mp"] = {DAYS[i]: SIZES[i] for i in IDX}
    mon = {"kr_cpi": {month(k): 100 * math.exp(0.002 * k) for k in range(48)},
           "kr_ccsi": {month(k): 100 + 0.5 * k for k in range(48)},
           "kr_exp": {month(k): 1000 * math.exp(0.002 * k) for k in range(48)}}
    qtr = {"kr_gdp": {echo._qshift("2018-Q1", k): 1000 * math.exp(0.005 * k) for k in range(24)}}
    return raw, mon, qtr


RAW, MON, QTR = synth()
BLK = block(RAW, MON, QTR)
GOOD = [i for i in IDX if i >= 80]


def test_block_shape():
    b = BLK
    assert list(b) == ["k", "ks", "w_size", "look", "vol", "cpi_lag", "gap", "min_past", "features", "horizons", "outcomes", "groups",
                       "types", "now", "check", "limits"]
    assert (b["k"], b["ks"], b["w_size"], b["look"], b["vol"], b["cpi_lag"], b["min_past"]) == (10, [5, 10, 20], 0.5, 60, 20, 2, 30)
    assert b["gap"] == {"daily": 45, "monthly": 430, "quarterly": 520}
    assert list(b["features"]) == list(FEATURES) and all(list(x) == ["label", "unit", "note"] for x in b["features"].values())
    assert b["horizons"] == {"daily": [1, 2, 5, 10, 20], "monthly": [0, 1, 3, 6, 12], "quarterly": [0, 1, 2, 4]}
    o = b["outcomes"]
    assert list(o["daily"]) == events.OUTCOMES and o["daily"]["kr_fx_d"] == {"label": "원/달러 환율", "unit": "percent", "group": "market"}
    assert o["daily"]["kr_spread_aa_d"]["unit"] == "percentage points"
    assert list(o["monthly"]) == list(lp.AGENTS) and list(o["monthly"]["kr_exp"]) == ["label", "unit", "group", "seasonal", "release"]
    assert [s for s, x in o["monthly"].items() if x["seasonal"]] == ["kr_exp", "kr_cpi", "kr_emp", "kr_unemp"]
    assert o["monthly"]["kr_ccsi"]["unit"] == "points" and o["monthly"]["kr_ccsi"]["release"] == RELEASE.get("kr_ccsi")
    assert o["quarterly"] == {"kr_gdp": {"label": LABELS["kr_gdp"], "unit": "percent", "group": "people", "seasonal": False,
                                         "release": RELEASE.get("kr_gdp")}}
    assert list(b["groups"]) == list(events.GROUPS)
    assert list(b["types"]) == list(echo.TYPES) == ["us_mp", "eu_mp", "jp_mp", "kr_mp", "energy", "trade"]
    assert len(b["limits"]) == 8 and b["limits"][0].startswith("유사한 과거 사건 후의 기록이다. 예측이 아니다.")
    assert "45일 넘게 앞선" in b["limits"][7] and "12개월 뒤 값은 사건이 난 달과 비교하므로" in b["limits"][4]
    assert o["monthly"]["kr_base"]["release"] == RELEASE["kr_base_d"] is not None   # 월간 kr_base는 kr_base_d의 발표 시점
    assert [b["types"][t]["label"] for t in echo.TYPES] == [events.TYPES[t][5] for t in echo.TYPES]   # 계열 이름이 아니라 유형 이름
    assert [t for t in echo.TYPES if b["types"][t]["note"]] == ["jp_mp", "kr_mp"] and b["types"]["us_mp"]["note"] is None
    assert list(b["types"]["us_mp"])[:8] == ["label", "category", "series", "rule", "size", "unit", "meaning", "note"]
    assert json.dumps(b, allow_nan=False) and block(RAW, MON, QTR) == b       # NaN 없음, 같은 입력이면 같은 블록
    assert all(x == round(x, 6) and math.isfinite(x) for x in floats(b))      # 반올림
    for t in echo.TYPES[1:]:                                                  # 사건 계열이 없는 유형은 사건 0건, 같은 모양
        x = b["types"][t]
        assert (x["n"], x["skipped"], x["events"], x["size_sd"]) == (0, 0, [], None) and list(x) == list(b["types"]["us_mp"]), t
    assert b["types"]["trade"]["size"] is False and b["types"]["trade"]["unit"] is None and b["types"]["us_mp"]["unit"] == "%p"


def test_block_events():
    u = BLK["types"]["us_mp"]
    assert (u["n"], u["skipped"], u["size"], u["series"], u["rule"], u["category"]) == (90, 2, True, "ev_us_mp", "next_day", "us_mp")
    assert u["size_sd"] == round(statistics.stdev([SIZES[i] for i in GOOD]), 6)
    ev = u["events"]
    assert [e["date"] for e in ev] == [DAYS[i] for i in GOOD]                     # 날짜순, 특징이 모자란 둘(10, 30번째)은 빠졌다
    for e in ev:
        assert list(e) == ["date", "size", "f", "d", "m", "q"] and len(e["f"]) == 7 and None not in e["f"]
        assert list(e["d"]) == events.OUTCOMES and all(len(v) == 5 for v in e["d"].values())
        assert list(e["m"]) == list(lp.AGENTS) and all(len(v) == 5 for v in e["m"].values()) and list(e["q"]) == ["kr_gdp"] and len(e["q"]["kr_gdp"]) == 4
    e = ev[0]                                                                     # 80번째 영업일(2019-04-23)
    assert e["date"] == DAYS[80] == "2019-04-23" and e["size"] == SIZES[80]
    close(e["f"], [6.0, 0.0, 12.0, 3.8, 0.6, 0.58, 2.4], 1e-6)                    # 환율 +0.1%씩 60일, 변동성 0, KOSPI +0.2%씩, 금리, 스프레드, 물가 12개월 2.4%
    close(e["d"]["kr_fx_d"], [0.1, 0.2, 0.5, 1.0, 2.0], 1e-6)                    # 100·ln 변화 = 0.1·k
    close(e["d"]["kr_rate3_d"], [0.01, 0.02, 0.05, 0.1, 0.2], 1e-6)               # 수준 차이 = 0.01·k
    close(e["m"]["kr_cpi"], [0.0] * 5, 1e-6)                                      # 추세만 있는 계절 지표는 계절을 빼면 0
    close(e["m"]["kr_exp"], [0.0] * 5, 1e-6)
    close(e["m"]["kr_ccsi"], [0.5, 1.0, 2.0, 3.5, 6.5], 1e-6)                    # 0.5·(h + 1)
    assert e["m"]["kr_cons"] == [None] * 5                                        # 월간 원자료가 없는 지표
    close(e["q"]["kr_gdp"], [0.5, 1.0, 1.5, 2.5], 1e-6)                           # 2019-Q2, 분기마다 +0.5%
    last = ev[-1]
    assert last["date"] == DAYS[614] and last["m"]["kr_ccsi"][3] is not None and last["m"]["kr_ccsi"][4] is None   # 12개월 뒤는 데이터 밖
    assert last["q"]["kr_gdp"][-1] is not None
    n = BLK["now"]                                                                # 환율이 가장 일찍 끝난다(690번째)
    assert n["date"] == DAYS[689] and n["cpi_month"] == echo._mshift(DAYS[689][:7], -2)
    close(n["f"], [6.0, 0.0, 12.0, 9.89, 0.6, 1.189, 2.4], 1e-6)


def test_block_check():
    c = BLK["check"]
    assert c == check(BLK) and list(c) == list(echo.TYPES)
    assert all(c[t]["available"] is False and isinstance(c[t]["reason"], str) for t in echo.TYPES[1:])
    u = c["us_mp"]
    assert u["available"] and 20 < u["n"] < 90 and list(u["cells"]) == list(MARKET)
    for o in MARKET:
        assert list(u["cells"][o]) == ["1", "5", "20"]
        assert all(list(x) == ["n", "ratio_zero", "ratio_all", "cover", "cover_exp", "rank"] and x["n"] == u["n"] for x in u["cells"][o].values())
    assert "사건이 0개뿐이라" in c["eu_mp"]["reason"]


def test_block_same_day():
    """same_day 유형(jp_mp)의 일별 기록과 특징은 events.changes·features를 same_day로 부른 값과 같고 next_day와 다르다."""
    fx = {d: v * (1 + 0.01 * (i % 7)) for i, (d, v) in enumerate(RAW["kr_fx_d"].items())}   # 일별로 들쭉날쭉하게
    raw = dict(RAW, kr_fx_d=fx, ev_jp_mp=RAW["ev_us_mp"])
    e = next(x for x in block(raw, MON, QTR)["types"]["jp_mp"]["events"] if x["date"] == DAYS[80])
    for j, k in enumerate(events.HORIZONS):
        same, nxt = (events.changes(fx, "log", [DAYS[80]], k, r)[0] for r in ("same_day", "next_day"))
        assert e["d"]["kr_fx_d"][j] == round(float(same), 6) and round(float(same), 6) != round(float(nxt), 6), k
    want = features(raw, MON, DAYS[80], "same_day")
    close(e["f"], want, 1e-6)
    assert abs(e["f"][3] - 3.79) < 1e-9                                       # 금리: pre = 79번째 관측(3 + 0.01·79)


def test_block_start():
    """표본 시작일(trade는 2017-01-01) 앞의 사건은 사건도 skipped도 아니다. dummy의 값 0은 사건이 아니다."""
    raw = dict(RAW, ev_trade={"2016-12-30": 1.0, DAYS[100]: 1.0, DAYS[120]: 0.0})
    t = block(raw, MON, QTR)["types"]["trade"]
    assert [x["date"] for x in t["events"]] == [DAYS[100]] and (t["n"], t["skipped"]) == (1, 0) and t["events"][0]["size"] is None


def test_block_no_leak():
    """이른 질의의 결과는 나중 데이터(영업일 200번째부터의 일별 값, 물가 2020-10부터)를 바꿔도 그대로다."""
    raw2 = {s: {d: (v * 3 + 1 if i >= 200 else v) for i, (d, v) in enumerate(o.items())} if s != "ev_us_mp" else o for s, o in RAW.items()}
    mon2 = dict(MON, kr_cpi={m: (v * 3 if k >= 33 else v) for k, (m, v) in enumerate(MON["kr_cpi"].items())})   # k = 33: 2020-10
    b2 = block(raw2, mon2, QTR)
    assert b2["now"] != BLK["now"]
    a, b = BLK["types"]["us_mp"]["events"], b2["types"]["us_mp"]["events"]
    for x, y in zip(a, b):
        i = DAYS.index(x["date"])
        if i <= 190:
            assert x["f"] == y["f"], x["date"]                                    # 특징은 사건 전 값만 쓴다
        if i <= 179:
            assert x["d"] == y["d"], x["date"]
    q = DAYS[140]
    assert search(BLK, "us_mp", q) == search(b2, "us_mp", q)
    assert search(BLK, "us_mp", q, k=5, criterion="size") == search(b2, "us_mp", q, k=5, criterion="size")


# ---------------------------------------------------------------- 거리와 검색

TAIL = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]   # 모든 사건에서 같다: 표준편차 0이라 빠지는 차원


def ev(date, size, f0, d=None, m=None):
    return {"date": date, "size": size, "f": [f0] + TAIL, "d": {"x": d or [None, None]}, "m": {"y": m or [None]}, "q": {}}


def mini(evs, size=True):
    return {"types": {"us_mp": {"size": size, "events": evs}}, "now": {"date": "2020-05-01", "f": [0.5] + TAIL},
            "outcomes": {"daily": {"x": {}}, "monthly": {"y": {}}, "quarterly": {}},
            "horizons": {"daily": [1, 2], "monthly": [0], "quarterly": []}}


C1, C2, C3, C4 = (ev("2020-01-01", 0.0, 0.0, [1.0, None]), ev("2020-02-01", 1.0, 1.0, [2.0, 4.0], [3.0]),
                  ev("2020-03-01", 2.0, 2.0, [-1.0, 6.0]), ev("2020-04-01", 3.0, 3.0, [0.0, None]))
Q = ev("2020-06-01", 2.0, 0.5, [9.0, 9.0], [7.0])   # 기준 사건: 크기 2.0, 국면 f0 = 0.5
B1 = mini([C1, C2, C3, C4, Q])
S = math.sqrt(5 / 3)   # 후보 C1~C4의 크기와 f0의 표준편차(0, 1, 2, 3 → 분산 5/3)
DATES = lambda r: [n["date"] for n in r["neighbors"]]   # noqa: E731
DIST = lambda r, key="distance": [n[key] for n in r["neighbors"]]   # noqa: E731


def test_distance():
    """d_size = |크기 차|/S, d_regime = |f0 차|/S(다른 차원은 표준편차 0이라 빠진다), both = sqrt(½·d_size² + ½·d_regime²)."""
    r = search(B1, "us_mp", "2020-06-01", k=3)
    assert (r["type"], r["k"], r["criterion"], r["n_candidates"]) == ("us_mp", 3, "both", 4)
    assert DATES(r) == ["2020-02-01", "2020-03-01", "2020-01-01"]
    close(DIST(r), [math.sqrt(0.375), math.sqrt(0.675), math.sqrt(1.275)], 2e-6)
    close(DIST(r, "d_size"), [1 / S, 0.0, 2 / S], 2e-6)
    close(DIST(r, "d_regime"), [0.5 / S, 1.5 / S, 0.5 / S], 2e-6)
    assert list(r["scale"]) == ["size", "fx_60"]
    close(list(r["scale"].values()), [S, S], 2e-6)                            # 차원 5개(f의 나머지)는 sd 0이라 빠졌다
    n = r["neighbors"][0]
    assert list(n) == ["date", "size", "distance", "d_size", "d_regime", "sim", "doc", "lead", "features", "daily", "monthly", "quarterly"]
    assert n["sim"] is None and n["doc"] is None and n["lead"] is None       # 옛 블록(tx·doc·lead 없음)과 숫자 기준: None
    assert n["size"] == 1.0 and n["features"] == dict(zip(FEATURES, [1.0] + TAIL)) and n["daily"] == {"x": [2.0, 4.0]} and n["monthly"] == {"y": [3.0]}
    assert r["query"] == {"date": "2020-06-01", "now": False, "size": 2.0, "features": dict(zip(FEATURES, [0.5] + TAIL)),
                          "daily": {"x": [9.0, 9.0]}, "monthly": {"y": [7.0]}, "quarterly": {}, "doc": None, "lead": None}
    rs = search(B1, "us_mp", "2020-06-01", k=4, criterion="size")             # 동률(C4, C2: 크기 차 1.0)은 날짜가 늦은 쪽 먼저
    assert DATES(rs) == ["2020-03-01", "2020-04-01", "2020-02-01", "2020-01-01"] and rs["criterion"] == "size" and list(rs["scale"]) == ["size"]
    close(DIST(rs), [0.0, 1 / S, 1 / S, 2 / S], 2e-6)
    assert DIST(rs)[1] == DIST(rs)[2]
    rr = search(B1, "us_mp", "2020-06-01", k=4, criterion="regime")           # C1과 C2는 f0 차 0.5로 동률
    assert DATES(rr) == ["2020-02-01", "2020-01-01", "2020-03-01", "2020-04-01"] and rr["criterion"] == "regime" and list(rr["scale"]) == ["fx_60"]
    close(DIST(rr), [0.5 / S, 0.5 / S, 1.5 / S, 2.5 / S], 2e-6)
    ra = search(B1, "us_mp", "2020-06-01", k=1, criterion="all")              # 거리 없이 후보 전부, 날짜순(k 무시)
    assert DATES(ra) == ["2020-01-01", "2020-02-01", "2020-03-01", "2020-04-01"] and ra["criterion"] == "all" and ra["scale"] == {}
    assert DIST(ra) == [None] * 4 and DIST(ra, "d_size") == [None] * 4 and DIST(ra, "d_regime") == [None] * 4
    assert len(search(B1, "us_mp", "2020-06-01", k=10)["neighbors"]) == 4     # 후보가 k보다 적으면 있는 만큼
    t = mini([ev("2020-01-01", 1.0, 1.0), ev("2020-01-02", 1.0, 1.0), ev("2020-01-03", 1.0, 1.0), ev("2020-02-01", 1.0, 1.0)])
    assert DATES(search(t, "us_mp", "2020-02-01", k=3)) == ["2020-01-03", "2020-01-02", "2020-01-01"]   # 모두 동률(sd 0, 거리 0): 늦은 날짜 먼저
    assert DIST(search(t, "us_mp", "2020-02-01")) == [0.0] * 3
    for gap, n in ((0, 4), (60, 4), (61, 3)):                                 # 2020-06-01 − 61일 = 2020-04-01: C4는 거기보다 앞서지 않는다
        assert search(B1, "us_mp", "2020-06-01", gap_days=gap)["n_candidates"] == n, gap


def test_scale_and_few_candidates():
    one = search(B1, "us_mp", "2020-02-01")                                   # 후보 하나: 표준편차를 못 재서 차원이 모두 빠진다
    assert one["criterion"] == "regime" and one["scale"] == {} and one["n_candidates"] == 1
    assert DATES(one) == ["2020-01-01"] and DIST(one) == [0.0] and DIST(one, "d_size") == [None] and DIST(one, "d_regime") == [None]
    none = search(B1, "us_mp", "2020-01-01")                                  # 후보 없음
    assert none["neighbors"] == [] and none["n_candidates"] == 0 and none["scale"] == {}
    assert all(c["n"] == [0] * len(c["n"]) and c["median"] == [None] * len(c["n"]) and c["min"] == c["max"] == [None] * len(c["n"])
               for g in none["summary"].values() for c in g.values())
    same = mini([ev("2020-01-01", 1.0, 0.0), ev("2020-02-01", 1.0, 1.0), ev("2020-03-01", 1.0, 2.0), ev("2020-04-01", 1.0, 0.5)])   # 크기가 모두 같다
    r = search(same, "us_mp", "2020-04-01")
    assert r["criterion"] == "regime" and list(r["scale"]) == ["fx_60"] and DIST(r, "d_size") == [None] * 3
    assert "크기" in str(raises(ValueError, search, same, "us_mp", "2020-04-01", criterion="size"))


def test_criterion_fallback():
    r = search(B1, "us_mp", "now", size=2.0, k=3)                             # 질의 크기 2.0, f0 0.5: 위 질의와 같고 후보도 같다(06-01 사건은 now 후)
    q = search(B1, "us_mp", "2020-06-01", k=3)
    assert r["neighbors"] == q["neighbors"] and r["scale"] == q["scale"] and r["summary"] == q["summary"] and r["criterion"] == "both"
    assert r["query"] == {"date": "2020-05-01", "now": True, "size": 2.0, "features": dict(zip(FEATURES, [0.5] + TAIL)),
                          "daily": None, "monthly": None, "quarterly": None, "doc": None, "lead": None}
    r = search(B1, "us_mp", "now", k=4)                                       # 크기를 안 주면 국면만으로
    assert r["criterion"] == "regime" and r["query"]["size"] is None and "size" not in r["scale"]
    assert DATES(r) == DATES(search(B1, "us_mp", "2020-06-01", k=4, criterion="regime"))
    assert "크기" in str(raises(ValueError, search, B1, "us_mp", "now", criterion="size"))
    dummy = mini([ev("2020-0%d-01" % m, None, float(m)) for m in (1, 2, 3, 4)], size=False)   # 크기 없는 유형(dummy)
    for size in (None, 2.0):                                                  # size를 줘도 무시한다
        r = search(dummy, "us_mp", "now", size=size)
        assert r["criterion"] == "regime" and r["query"]["size"] is None and "size" not in r["scale"] and len(r["neighbors"]) == 4
        assert all(n["size"] is None and n["d_size"] is None for n in r["neighbors"])
    r = search(dummy, "us_mp", "2020-04-01")
    assert r["criterion"] == "regime" and DATES(r) == ["2020-03-01", "2020-02-01", "2020-01-01"]
    assert "크기" in str(raises(ValueError, search, dummy, "us_mp", "now", size=1.0, criterion="size"))
    assert "criterion" in str(raises(ValueError, search, B1, "us_mp", "now", criterion="nope"))


def test_search_errors():
    assert isinstance(raises(KeyError, search, B1, "geo", "now"), KeyError) and "geo" in raises(KeyError, search, B1, "geo", "now").args[0]
    e = raises(LookupError, search, B1, "us_mp", "2020-06-02")
    assert not isinstance(e, KeyError) and "2020-06-02" in e.args[0]
    no_now = copy.deepcopy(B1)
    no_now["now"]["f"][2] = None
    assert "특징" in raises(LookupError, search, no_now, "us_mp", "now").args[0]


def test_search_no_future():
    """기준일 후의 사건을 더하거나 바꿔도 결과(유사 사건, 거리, scale, 요약)는 그대로다."""
    later = copy.deepcopy(B1)
    later["types"]["us_mp"]["events"] += [ev("2021-01-01", -50.0, 99.0, [100.0, 100.0], [100.0])]   # 더한다
    later["types"]["us_mp"]["events"][3]["f"][0], later["types"]["us_mp"]["events"][3]["size"] = -30.0, 80.0   # C4를 바꾼다(2020-04-01)
    later["types"]["us_mp"]["events"][3]["d"] = {"x": [55.0, 55.0]}
    assert search(later, "us_mp", "2020-03-01") == search(B1, "us_mp", "2020-03-01")         # C4와 Q는 이 기준일 후
    assert search(later, "us_mp", "2020-03-01", k=1, criterion="size") == search(B1, "us_mp", "2020-03-01", k=1, criterion="size")
    now1, now2 = search(B1, "us_mp", "now", size=1.0), search(later, "us_mp", "now", size=1.0)
    assert now1["n_candidates"] == now2["n_candidates"] == 4 and now1 != now2   # 바꾼 C4(04-01)는 now보다 앞서서 후보다: 값이 달라 결과가 다르다
    only_after = copy.deepcopy(B1)
    evs = only_after["types"]["us_mp"]["events"]
    evs[4]["size"] = 99.0                                                      # now(2020-05-01) 후인 Q를 바꾸고
    evs.insert(4, ev("2020-05-02", 0.0, 0.0))                                  # 이후의 사건을 더한다
    assert search(only_after, "us_mp", "now", size=1.0) == now1


def test_summary():
    r = search(B1, "us_mp", "2020-06-01", k=3)                                # 유사 사건 C2, C3, C1
    assert r["summary"]["daily"]["x"] == {"n": [3, 2], "median": [1.0, 5.0], "min": [-1.0, 4.0], "max": [2.0, 6.0], "up": [2, 2]}   # h1: 2, −1, 1 / h2: 4, 6, (없음)
    assert r["summary"]["monthly"]["y"] == {"n": [1], "median": [3.0], "min": [3.0], "max": [3.0], "up": [1]}
    assert r["summary"]["quarterly"] == {}
    r = search(B1, "us_mp", "2020-06-01", k=2, criterion="size")              # 유사 사건 C3, C4: h1 −1, 0 (0은 오른 것이 아니다), h2 6
    assert r["summary"]["daily"]["x"] == {"n": [2, 1], "median": [-0.5, 6.0], "min": [-1.0, 6.0], "max": [0.0, 6.0], "up": [0, 1]}
    assert r["summary"]["monthly"]["y"] == {"n": [0], "median": [None], "min": [None], "max": [None], "up": [0]}   # 값이 모두 없는 조합


# ---------------------------------------------------------------- 사후 검증

def cell(a, m, lo, hi, q1, q3, na, al=0.0):
    return {"actual": a, "n": 5, "nn_mean": m, "nn_median": m, "nn_min": lo, "nn_max": hi, "nn_q1": q1, "nn_q3": q3, "nn_abs": na,
            "all_mean": al, "all_abs": 1.0}


def test_metrics_by_hand():
    rows = [{"cells": {"o": {"1": cell(1.0, 2.0, 0.0, 3.0, 0.5, 2.5, 2.0)}}},
            {"cells": {"o": {"1": cell(-2.0, -1.0, -3.0, 0.0, -2.0, -0.5, 1.0)}}},
            {"cells": {"o": {"1": cell(3.0, -3.0, -4.0, -2.0, -3.5, -2.5, 3.0)}}},
            {"cells": {"o": {"1": cell(0.0, 1.0, 0.5, 2.0, 0.6, 1.5, 0.5)}}},
            {"cells": {}}]                                                    # 이 조합이 없는 행은 세지 않는다
    m = metrics(rows, "o", 1)
    assert list(m) == ["n", "mse_nn", "mse_zero", "mse_all", "ratio_zero", "ratio_all", "cover", "cover_iqr", "cover_exp", "rank", "sign"] and m["n"] == 4
    assert abs(m["cover_exp"] - 4 / 6) < 1e-12                                 # 유사 사건 5개: (5−1)/(5+1)
    assert m["mse_nn"] == (1 + 1 + 36 + 1) / 4 == 9.75 and m["mse_zero"] == 3.5 and m["mse_all"] == 3.5   # all_mean = 0이라 mse_all = mse_zero
    assert abs(m["ratio_zero"] - 9.75 / 3.5) < 1e-12 and abs(m["ratio_all"] - 9.75 / 3.5) < 1e-12
    assert m["cover"] == 0.5 and m["cover_iqr"] == 0.5                         # 1, 2번째 행만 안(경계 포함)
    assert abs(m["rank"] - 0.8) < 1e-12                                        # |actual| = 1, 2, 3, 0 / nn_abs = 2, 1, 3, 0.5: 순위차² 합 2 → 1 − 6·2/(4·15)
    assert abs(m["sign"] - 2 / 3) < 1e-12                                      # 4번째 행은 actual = 0이라 뺀다, 3번째만 부호가 다르다
    assert metrics(rows, "o", 5) is None and metrics(rows, "z", 1) is None and metrics([], "o", 1) is None
    assert metrics(rows[:2], "o", 1)["rank"] is None                           # n < 3
    flat = [{"cells": {"o": {"1": cell(a, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)}}} for a in (1.0, 2.0, 3.0)]
    m = metrics(flat, "o", 1)
    assert m["rank"] is None and m["sign"] is None and m["cover"] == 0.0       # nn_abs가 상수, nn_mean이 0
    zero = metrics([{"cells": {"o": {"1": cell(0.0, 1.0, 0.0, 2.0, 0.5, 1.5, 1.0)}}}], "o", 1)
    assert zero["ratio_zero"] is None and zero["mse_zero"] == 0                # actual이 모두 0이면 비율을 못 낸다
    assert echo._ranks([1, 2, 2, 3]) == [1.0, 2.5, 2.5, 4.0] and echo._ranks([5, 5, 5]) == [2.0] * 3 and echo._ranks([3, 1, 2]) == [3.0, 1.0, 2.0]
    assert abs(echo._spearman([1, 2, 2, 3], [1, 2, 3, 4]) - 4.5 / math.sqrt(22.5)) < 1e-12


def bt_blk(value, size=True):
    """사건 60개(10일 간격). 국면 f0 = 0(짝수 사건)·100(홀수 사건), 크기는 모두 0, 결과 = value(i)."""
    d0, evs = Date(2000, 1, 1), []
    for i in range(60):
        evs.append({"date": (d0 + timedelta(10 * i)).isoformat(), "size": 0.0 if size else None, "f": [100.0 * (i % 2)] + TAIL,
                    "d": {s: [value(i)] * 3 for s in MARKET}, "m": {}, "q": {}})
    return {"types": {"us_mp": {"size": size, "events": evs}}, "horizons": {"daily": [1, 5, 20], "monthly": [], "quarterly": []},
            "outcomes": {"daily": {}, "monthly": {}, "quarterly": {}}}


def run(blk, **kw):
    return backtest(blk, "us_mp", "regime", 5, "daily", ("kr_fx_d",), (1, 5, 20), min_past=20, **kw)


def test_backtest_informative():
    """결과가 국면(짝수/홀수 사건)으로 정해지면 같은 국면의 유사 사건 평균이 정확히 맞는다. 국면과 무관한 결과는 '무변화 예측'보다 못하다."""
    blk = bt_blk(lambda i: 5.0 if i % 2 == 0 else -5.0)
    res = run(blk)
    assert list(res) == ["type", "criterion", "k", "kind", "gap_days", "rows"] and (res["k"], res["kind"], res["gap_days"]) == (5, "daily", 45)
    rows = res["rows"]
    assert len(rows) == 36 and rows[0]["date"] == blk["types"]["us_mp"]["events"][24]["date"] and rows[0]["n_cand"] == 20   # 후보 j ≤ i − 5(45일 넘게 앞선 것)
    assert [r["date"] for r in rows] == sorted(r["date"] for r in rows) and all(list(r) == ["date", "size", "n_cand", "dist", "cells"] for r in rows)
    r = rows[-1]                                                               # 59번째: 후보 55개(0~54), 홀수 사건이라 실현값 −5
    assert r["n_cand"] == 55 and r["dist"] == 0.0 and r["size"] == 0.0
    c = r["cells"]["kr_fx_d"]["1"]
    assert list(r["cells"]["kr_fx_d"]) == ["1", "5", "20"] and list(c) == ["actual", "n", "nn_mean", "nn_median", "nn_min", "nn_max", "nn_q1", "nn_q3",
                                                                          "nn_abs", "all_mean", "all_abs"]
    assert (c["actual"], c["n"], c["nn_mean"], c["nn_median"], c["nn_min"], c["nn_max"], c["nn_q1"], c["nn_q3"], c["nn_abs"]) == (-5.0, 5, -5.0, -5.0, -5.0, -5.0, -5.0, -5.0, 5.0)
    assert abs(c["all_mean"] - 5 / 55) < 1e-12 and c["all_abs"] == 5.0         # 후보 55개: 짝수 28(+5), 홀수 27(−5)
    m = metrics(rows, "kr_fx_d", 1)
    assert m["n"] == 36 and m["ratio_zero"] == 0.0 and m["ratio_all"] == 0.0 and m["cover"] == 1.0 and m["sign"] == 1.0 and m["rank"] is None   # |actual|이 상수라 순위상관 없음
    assert backtest(blk, "us_mp", "both", 5, "daily", ("kr_fx_d",), (1,), min_past=20)["criterion"] == "regime"   # 후보 크기가 모두 같아 내려간 기준
    assert run(blk)["criterion"] == "regime" and backtest(blk, "us_mp", "both", 5, "daily", ("kr_fx_d",), (1,), min_past=20)["rows"][-1]["dist"] == 0.0
    bad = metrics(run(bt_blk(lambda i: 5.0 * (-1) ** (i // 2)))["rows"], "kr_fx_d", 1)   # 유사 사건 5개의 값 합이 −실현값: 유사 사건 평균 −y/5, 예측 오차 −1.2y
    assert abs(bad["ratio_zero"] - 1.44) < 1e-9 and bad["n"] == 36 and bad["ratio_zero"] > 1


def test_backtest_options():
    blk = bt_blk(lambda i: 5.0 if i % 2 == 0 else -5.0)
    g0 = run(blk, gap_days=0)                                                  # gap이 후보를 실제로 자른다: 후보 j ≤ i − 1
    assert g0["gap_days"] == 0 and len(g0["rows"]) == 40 and g0["rows"][0]["n_cand"] == 20 and g0["rows"][0]["date"] == blk["types"]["us_mp"]["events"][20]["date"]
    assert run(blk)["rows"][-1]["n_cand"] == 55 and g0["rows"][-1]["n_cand"] == 59
    assert run(blk, gap_days=49)["rows"][-1]["n_cand"] == 55                   # 59번째 사건일 − 50일 = 54번째 사건일: 그날은 앞선 것이 아니다(엄격히 앞선 것만)
    assert run(blk, gap_days=50)["rows"][-1]["n_cand"] == 54
    assert backtest(blk, "us_mp", "regime", 5, "daily", ("kr_fx_d",), (1,), min_past=60)["rows"] == []
    assert [backtest(blk, "us_mp", kind=k, outcomes=(), horizons=())["gap_days"] for k in ("daily", "monthly", "quarterly")] == [45, 430, 520]
    ra = backtest(blk, "us_mp", "all", 5, "daily", ("kr_fx_d",), (1,), min_past=20)                  # 후보 전부
    assert ra["criterion"] == "all" and ra["rows"][-1]["dist"] is None
    c = ra["rows"][-1]["cells"]["kr_fx_d"]["1"]
    assert c["n"] == 55 and c["nn_mean"] == c["all_mean"] and c["nn_abs"] == c["all_abs"]
    miss = copy.deepcopy(blk)
    miss["types"]["us_mp"]["events"][40]["d"]["kr_fx_d"] = [None] * 3          # 실현값이 없으면 그 조합을 수록하지 않는다
    rm = run(miss)["rows"]
    assert len(rm) == 36 and "kr_fx_d" not in [r for r in rm if r["date"] == miss["types"]["us_mp"]["events"][40]["date"]][0]["cells"]
    assert metrics(rm, "kr_fx_d", 1)["n"] == 35
    nosize = backtest(bt_blk(lambda i: 1.0, size=False), "us_mp", "both", 5, "daily", ("kr_fx_d",), (1,), min_past=20)   # 크기 없는 유형: both는 regime
    assert nosize["criterion"] == "regime" and nosize["rows"][0]["size"] is None
    assert "크기" in str(raises(ValueError, backtest, bt_blk(lambda i: 1.0, size=False), "us_mp", "size", 5, "daily", ("kr_fx_d",), (1,)))


def test_check_function():
    blk = bt_blk(lambda i: 5.0 if i % 2 == 0 else -5.0)
    blk["types"]["trade"] = {"size": False, "events": [dict(e, size=None) for e in blk["types"]["us_mp"]["events"][:3]]}
    c = check(blk)
    assert list(c) == ["us_mp", "trade"] and c["trade"]["available"] is False and "3개" in c["trade"]["reason"]
    u = c["us_mp"]
    assert u["available"] is True and u["n"] == 26 and list(u["cells"]) == list(MARKET)   # n_cand = i − 4 ≥ 30 → i = 34..59
    assert u["cells"]["kr_fx_d"]["1"] == {"n": 26, "ratio_zero": 0.0, "ratio_all": 0.0, "cover": 1.0, "cover_exp": 0.818182, "rank": None}   # check는 유사 사건 K = 10개: (10 − 1) / (10 + 1)
    short = copy.deepcopy(blk)
    short["types"]["us_mp"]["events"] = short["types"]["us_mp"]["events"][:33]   # 사건은 30개 이상이지만 45일 넘게 앞선 후보가 30개에 못 미친다
    r = check(short)["us_mp"]
    assert r["available"] is False and "사건이 33개뿐" not in r["reason"] and "평가할 질의가 없다" in r["reason"]
    assert list(u["cells"]["kr_rate3_d"]) == ["1", "5", "20"]


def test_meta_big():
    """meta는 big을 그대로 수록한다(없으면 None). echo는 big을 가져오지 않는다."""
    assert echo.meta(BLK)["big"] is None and "big" not in sys.modules["kecho.echo"].__dict__
    assert echo.meta(dict(BLK, big={"x": 1}))["big"] == {"x": 1}


# ---------------------------------------------------------------- 텍스트 기준(8단계)

def tx_blk():
    """B1에 텍스트 기반 유사 사건을 수작업으로 단 것. 기준 사건 Q(2020-06-01)의 텍스트 기반 유사 사건은 C3, C1, C2, C4 순(유사도 .9 .8 .7 .6), C2는 텍스트 기반 유사 사건이 C1 하나뿐이고 C1·C3·C4에는 tx가 없다."""
    b = copy.deepcopy(B1)
    evs = b["types"]["us_mp"]["events"]
    doc = lambda t: [{"source": "fed", "kind": "statement", "title": t, "url": "https://x/" + t}]   # noqa: E731
    evs[4]["tx"] = {"n": 4, "nb": [["2020-03-01", 0.9], ["2020-01-01", 0.8], ["2020-02-01", 0.7], ["2020-04-01", 0.6]]}
    evs[4]["doc"], evs[4]["lead"] = doc("Q"), "lead Q"
    evs[1]["tx"] = {"n": 1, "nb": [["2020-01-01", 0.5]]}
    evs[1]["doc"], evs[1]["lead"] = doc("C2"), "lead C2"
    return b


def test_text_rank_and_search():
    b = tx_blk()
    evs = b["types"]["us_mp"]["events"]
    used, sd, picks = echo._rank(2.0, evs[4]["f"], evs[:4], "text", 3, evs[4]["tx"])
    assert used == "text" and sd == {} and [p[0]["date"] for p in picks] == ["2020-03-01", "2020-01-01", "2020-02-01"]
    close([p[1] for p in picks], [0.1, 0.2, 0.3], 1e-9)
    assert all(p[2] is None and p[3] is None for p in picks)
    cut = [p[0]["date"] for p in echo._rank(2.0, evs[4]["f"], evs[:3], "text", 10, evs[4]["tx"])[2]]   # 후보에 없는 날짜는 건너뛴다
    assert cut == ["2020-03-01", "2020-01-01", "2020-02-01"] and len(echo._rank(None, evs[4]["f"], evs[:2], "text", 10, evs[4]["tx"])[2]) == 2
    assert "텍스트가 없다" in raises(LookupError, echo._rank, 2.0, evs[4]["f"], evs[:4], "text", 3).args[0]
    r = search(b, "us_mp", "2020-06-01", k=3, criterion="text", gap_days=45)
    assert r["criterion"] == "text" and r["n_candidates"] == 4 and r["scale"] == {} and DATES(r) == ["2020-03-01", "2020-01-01", "2020-02-01"]
    close(DIST(r), [0.1, 0.2, 0.3], 2e-6)
    close(DIST(r, "sim"), [0.9, 0.8, 0.7], 2e-6)
    assert DIST(r, "d_size") == [None] * 3 and DIST(r, "d_regime") == [None] * 3
    assert r["query"]["doc"] == evs[4]["doc"] and r["query"]["lead"] == "lead Q"
    assert [n["doc"] for n in r["neighbors"]] == [None, None, evs[1]["doc"]] and [n["lead"] for n in r["neighbors"]] == [None, None, "lead C2"]
    assert r["summary"]["daily"]["x"]["n"] == [3, 2]                          # 유사 사건 C3, C1, C2의 기록: h1 −1, 1, 2 / h2 6, 4
    assert len(search(b, "us_mp", "2020-06-01", k=2, criterion="text")["neighbors"]) == 2
    assert DATES(search(b, "us_mp", "2020-06-01", k=4, criterion="text", gap_days=61)) == ["2020-03-01", "2020-01-01", "2020-02-01"]   # C4(04-01)는 61일 앞이라 간격 61에서 빠진다
    assert search(b, "us_mp", "2020-06-01", k=4, criterion="text", gap_days=61)["n_candidates"] == 4                                  # 텍스트 기준은 tx의 n
    n = search(b, "us_mp", "2020-06-01", k=3)                                 # 숫자 기준에서도 doc·lead는 채워지고 sim은 None
    assert n["criterion"] == "both" and DIST(n, "sim") == [None] * 3 and n["query"]["lead"] == "lead Q"
    assert [x["doc"] for x in n["neighbors"]] == [evs[1]["doc"], None, None] and DATES(n) == DATES(search(B1, "us_mp", "2020-06-01", k=3))
    assert "텍스트 기준" in raises(ValueError, search, b, "us_mp", "now", criterion="text").args[0]
    e = raises(LookupError, search, b, "us_mp", "2020-03-01", criterion="text")   # 텍스트가 없는 사건
    assert not isinstance(e, KeyError) and "텍스트가 없다" in e.args[0]


def test_text_backtest_and_meta():
    blk = bt_blk(lambda i: 5.0 if i % 2 == 0 else -5.0)
    evs = blk["types"]["us_mp"]["events"]
    for i, e in enumerate(evs):
        if i >= 5 and i != 40:                                                 # 40번째 사건은 텍스트가 없다
            e["tx"] = {"n": i - 4, "nb": [[evs[j]["date"], 0.9 - 0.01 * (i - j)] for j in range(i - 5, i - 10, -1) if j >= 0]}
    bt = lambda **kw: backtest(blk, "us_mp", "text", 5, "daily", ("kr_fx_d",), (1, 5, 20), **kw)   # noqa: E731
    res = bt(min_past=20)
    assert res["criterion"] == "text" and len(res["rows"]) == 35 and evs[40]["date"] not in [r["date"] for r in res["rows"]]   # 텍스트가 없는 사건과 n < 20은 건너뛴다
    r = res["rows"][-1]                                                        # 59번째: 유사 사건 54, 53, 52, 51, 50 → 값 +5 −5 +5 −5 +5
    c = r["cells"]["kr_fx_d"]["1"]
    assert r["date"] == evs[59]["date"] and r["n_cand"] == 55 and c["n"] == 5 and abs(c["nn_mean"] - 1.0) < 1e-9 and abs(r["dist"] - 0.17) < 1e-9
    assert len(bt(min_past=30)["rows"]) == 25                                  # i − 4 ≥ 30, 40번째 제외
    assert backtest(blk, "us_mp", "regime", 5, "daily", ("kr_fx_d",), (1,), min_past=20)["rows"][0]["date"] == evs[24]["date"]   # 숫자 기준은 그대로
    b2 = copy.deepcopy(BLK)
    assert echo.meta(b2)["text"] is None and all(x == {"date": x["date"], "size": x["size"], "text": False} for x in echo.meta(b2)["types"]["us_mp"]["events"])
    b2["types"]["us_mp"]["events"][0]["tx"] = {"n": 1, "nb": []}
    b2["text"] = {"model": "m"}
    m = echo.meta(b2)
    assert m["text"] == {"model": "m"} and [x["text"] for x in m["types"]["us_mp"]["events"][:2]] == [True, False]
    assert "text" in echo.CRITERIA and "텍스트 기준" in echo.LIMITS[1]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
