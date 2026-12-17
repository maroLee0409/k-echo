"""일별 사건 연구 점검 (네트워크·실제 DB·실제 xlsx 없음).

실행: cd backend && .venv/bin/python tests/test_events.py
test_model·test_validate·test_api가 synth_daily를 가져다 쓴다(모듈을 읽을 때 무거운 계산 없음).
"""
import math
import os
import sqlite3
import sys
import warnings

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import events  # noqa: E402
from kecho.events import (HORIZONS, INSTRUMENT, KAPPA, LIMITS, OUTCOMES, TYPES, VARIANTS, WINDOW, apply, block,  # noqa: E402
                         changes, latest, load, regress, review, studies, study, us_limits, variants, window)
from kecho.ingest import SCHEMA, store  # noqa: E402
from kecho.model import SPEC  # noqa: E402
from kecho.series import LABELS, SERIES  # noqa: E402

TRUE = {"kr_fx_d": (5.0, 3.0), "kr_rate3_d": (0.8, -0.2), "kr_rate10_d": (0.6, 0.1), "kr_kospi_d": (-10.0, -4.0),   # 앞 4개의 숫자는 그대로
        "kr_cd_d": (0.1, 0.05), "kr_corp_aa_d": (0.5, 0.3), "kr_corp_bbb_d": (0.7, 0.2), "kr_kosdaq_d": (-12.0, -5.0),
        "kr_fx_jpy_d": (4.0, 2.0), "kr_fx_cny_d": (2.0, 1.0), "kr_fflow_d": (-0.3, -0.2)}   # 파생 아닌 것 + 흐름(저장은 kr_fbuy_d)
EXTRA = ["kr_corp_bbb_d", "kr_fbuy_d", "kr_mcap_d"]   # 결과변수는 아니고 파생의 원료로만 저장되는 시리즈
LATE = 3   # kr_rate10_d는 처음 LATE개 발표 다음 날부터 있다 → 그 발표들은 pre가 없다
TAIL = 15  # 데이터는 마지막 발표 다음 15번째 영업일에서 끝난다 → 마지막 발표는 k=20에서만 빠진다
KAPPA_D = 0.1   # 합성 일별 kappa(ev_us_mp_kappa). 월간 us_mps_kappa(0.08)와 일부러 다르다
ANN = [d.strftime("%Y-%m-%d") for d in pd.date_range("2000-02-02", "2024-10-01", freq="45D")]  # 주말·휴일 발표도 있다


def synth_daily(noise=0.0, seed=0):
    """합성 {시리즈: {날짜: 값}} (INSTRUMENT, KAPPA, OUTCOMES). 영업일 = 2000-01-03 ~ 평일 중 무작위 97%(나머지는 휴일).
    발표 = ANN, z ~ N(0, 0.05²). 시리즈의 하루 변화(log는 100·ln 단위, level은 %p) = noise·N(0, 1)에 더해
    발표 다음 1번째 영업일에 a·z, 5번째에 b·z (TRUE의 (a, b)) → 서프라이즈 1단위당 참 반응 k=1,2: a, k≥5: a+b."""
    rng = np.random.default_rng(seed)
    cal = np.array([d for d in pd.bdate_range("2000-01-03", "2024-12-31").strftime("%Y-%m-%d") if rng.random() > 0.03])
    z = rng.normal(0, 0.05, len(ANN))
    first = np.searchsorted(cal, ANN, side="right")  # 발표 다음 첫 영업일
    cal = cal[:first[-1] + TAIL]
    raw = {INSTRUMENT: dict(zip(ANN, z.tolist())), KAPPA: {"2024-10": KAPPA_D}}
    for s, (a, b) in TRUE.items():
        dx = noise * rng.standard_normal(len(cal))
        dx[first] += a * z
        dx[first + 4] += b * z
        x = np.cumsum(dx)
        if s == "kr_fflow_d":   # 흐름: 시가총액 1000 고정이라 순매수 = 10 × 하루 비율, 값 자체가 하루 변화(누적 아님)
            raw["kr_fbuy_d"], raw["kr_mcap_d"] = (dict(zip(cal.tolist(), (10 * dx).tolist())),
                                                  dict.fromkeys(cal.tolist(), 1000.0))
        else:
            raw[s] = dict(zip(cal.tolist(), (1000 * np.exp(x / 100) if SERIES[s][2] == "log" else 3 + x).tolist()))
    for s in ("kr_rate10_d", "kr_corp_bbb_d"):                  # 짧은 시리즈: 처음 LATE개 발표 뒤부터
        raw[s] = {d: v for d, v in raw[s].items() if d > ANN[LATE - 1]}
    for s, (_, _, f, ins) in events.DERIVED.items():
        raw[s] = f(*(raw[i] for i in ins))
    return {s: raw[s] for s in [INSTRUMENT, KAPPA] + OUTCOMES + EXTRA}


def true(s):
    """서프라이즈 1단위당 참 반응. 스프레드 = 회사채 − 국고채 3년(수준 차이라 반응도 차이)."""
    a, b = TRUE[s] if s in TRUE else np.subtract(TRUE[events.DERIVED[s][3][0]], TRUE["kr_rate3_d"])
    return np.array([a if k < 5 else a + b for k in HORIZONS])


def inside(d, ranges):
    return any(lo <= d[:7] <= hi for lo, hi in ranges)


def test_window():
    """수요일 01-03 영업일, 목요일 01-04 휴일, 주말 01-06·07."""
    dates = ["2024-01-02", "2024-01-03", "2024-01-05", "2024-01-08", "2024-01-09", "2024-01-10"]
    assert window(dates, "2024-01-03", 1) == (1, 2)    # 영업일 발표: pre = 그날 종가, post_1 = 휴일 건너 01-05
    assert window(dates, "2024-01-04", 1) == (1, 2)    # 휴일 발표: pre = 전 영업일
    assert window(dates, "2024-01-06", 1) == (2, 3)    # 토요일 발표: pre = 금요일, post_1 = 월요일
    assert window(dates, "2024-01-03", 2) == (1, 3)    # k번째 = 관측이 있는 날로 센다
    assert window(dates, "2024-01-03", 4) == (1, 5)
    assert window(dates, "2024-01-03", 5) is None      # 데이터 끝 넘어감
    assert window(dates, "2024-01-02", 1) == (0, 1)    # 첫 관측일 발표
    assert window(dates, "2024-01-01", 1) is None      # 첫 관측 전 발표: pre 없음
    assert window(dates, "2024-01-10", 1) is None      # 마지막 관측일 발표: post 없음


def test_changes():
    obs = {"2024-01-05": 110.0, "2024-01-02": 100.0, "2024-01-08": 121.0}    # 정렬 안 된 dict도 된다
    days = ["2024-01-01", "2024-01-02", "2024-01-06", "2024-01-08"]
    lg, lv = changes(obs, "log", days, 1), changes(obs, "level", days, 1)
    assert np.isnan(lg[0]) and np.isnan(lg[3]) and np.isnan(lv[0]) and np.isnan(lv[3])
    assert np.allclose(lg[1:3], 100 * np.log(1.1)) and lv[1:3].tolist() == [10.0, 11.0]
    assert np.isclose(changes(obs, "log", days, 2)[1], 100 * np.log(1.21)) and np.isnan(changes(obs, "log", days, 2)[2])


def db_with(raw):
    con = sqlite3.connect(":memory:")
    con.execute(SCHEMA)
    for s, o in raw.items():
        if s not in events.DERIVED:   # 파생은 저장하지 않는다(load가 만든다)
            store(con, s, o, "2025-01-01")
    return con


def test_recovery():
    """잡음 없는 합성 DB: 기울기 = 참 반응(정확히), R² = 1, 끝이 없는 발표는 빠지고 n이 맞는다."""
    raw = load(db_with(synth_daily()), "2025-01-01")
    ex = SPEC["instrument_exclude"]
    sample, r = study(raw, ex, 1.0)
    kept = [d for d in ANN if not inside(d, ex)]
    assert sample == {"start": kept[0], "end": kept[-1], "n": len(kept), "exclude": ex} and len(kept) < len(ANN) - 10
    for s in OUTCOMES:
        assert np.allclose(r[s]["mean"], true(s), atol=1e-6), (s, r[s]["mean"])
        assert np.allclose(r[s]["r2"], 1, atol=1e-6) and max(r[s]["se"]) < 1e-5, s
        late = LATE if s in ("kr_rate10_d", "kr_spread_bbb_d") else 0   # 처음 3개 발표는 짧은 시리즈(kr_rate10_d, BBB-)에서 빠진다(위기 구간 밖)
        assert r[s]["n"] == [len(kept) - late - (k > TAIL) for k in HORIZONS], (s, r[s]["n"])
    assert min(r["kr_spread_bbb_d"]["n"]) < min(r["kr_spread_aa_d"]["n"]) and r["kr_fflow_d"]["n"] == r["kr_cd_d"]["n"]   # 짧은 이력 = 작은 n
    assert study(raw, ex, -2.5)[1]["kr_fx_d"]["mean"] == [round(-2.5 * x, 6) for x in true("kr_fx_d")]


def test_noisy_recovery():
    """잡음이 있으면: 참값이 ±4 SE 안, k가 길수록 SE가 커진다(누적 잡음)."""
    r = study(synth_daily(noise=0.3, seed=1), SPEC["instrument_exclude"], 1.0)[1]
    for s in OUTCOMES:
        m, se = np.array(r[s]["mean"]), np.array(r[s]["se"])
        assert (np.abs(m - true(s)) < 4 * se).all() and se[0] > 0 and se[-1] > 2 * se[0], (s, m, se)


def test_exclude():
    """제외는 발표 달 기준, 양끝 달 포함. 주 표본은 두 구간, with_crisis는 2020 구간만."""
    raw = synth_daily(noise=0.3)
    ex, exc = SPEC["instrument_exclude"], SPEC["with_crisis_exclude"]
    base, base_c = study(raw, ex, 1.0), study(raw, exc, 1.0)
    assert base_c[0]["n"] == len([d for d in ANN if not inside(d, exc)]) > base[0]["n"]
    crisis = dict(raw, **{INSTRUMENT: {d: 50.0 if "2008-07" <= d[:7] <= "2009-06" else x for d, x in raw[INSTRUMENT].items()}})
    assert study(crisis, ex, 1.0) == base and study(crisis, exc, 1.0) != base_c
    covid = dict(raw, **{INSTRUMENT: {d: 50.0 if "2020-03" <= d[:7] <= "2020-12" else x for d, x in raw[INSTRUMENT].items()}})
    assert study(covid, ex, 1.0) == base and study(covid, exc, 1.0) == base_c
    for d, moved in (("2008-07-01", False), ("2009-06-30", False), ("2008-06-30", True), ("2009-07-01", True)):
        assert d not in raw[INSTRUMENT]
        extra = dict(raw, **{INSTRUMENT: dict(raw[INSTRUMENT], **{d: 1.0})})
        s, r = study(extra, ex, 1.0)
        assert (s["n"] == base[0]["n"] + 1) == moved and (r != base[1]) == moved, d
        assert study(extra, exc, 1.0)[0]["n"] == base_c[0]["n"] + 1, d


def test_normalization():
    """block: 반응 = 기울기 × shock_size / kappa, SE도 같은 배수. 주 표본과 with_crisis 모두."""
    raw = synth_daily(noise=0.3)
    a = block(raw, SPEC, 0.5)
    sample, r = study(raw, SPEC["instrument_exclude"], 1.0)
    sample_c, r_c = study(raw, SPEC["with_crisis_exclude"], 1.0)
    assert a["sample"] == sample and a["sample_with_crisis"] == sample_c
    for got, slope in ((a["irf"], r), (a["irf_with_crisis"], r_c)):
        for s in OUTCOMES:
            assert np.allclose(got[s]["mean"], 0.5 * np.array(slope[s]["mean"]), atol=2e-6), s   # 0.25 / 0.5
            assert np.allclose(got[s]["se"], 0.5 * np.array(slope[s]["se"]), atol=2e-6), s
            assert got[s]["n"] == slope[s]["n"] and got[s]["r2"] == slope[s]["r2"]
    b, c = block(raw, SPEC, 1.0), block(raw, dict(SPEC, shock_size=0.5), 0.5)
    for s in OUTCOMES:
        for k in ("mean", "se"):
            assert np.allclose(b["irf"][s][k], np.array(a["irf"][s][k]) / 2, atol=2e-6), (s, k)
            assert np.allclose(c["irf"][s][k], np.array(a["irf"][s][k]) * 2, atol=2e-6), (s, k)
    assert a["normalization"] == {"kappa": 0.5, "shock_size": 0.25}


def test_hc1():
    """regress의 SE = HC1 샌드위치 × n/(n−2). 이분산 데이터에서 보통 OLS SE와 다르다."""
    rng = np.random.default_rng(3)
    n = 200
    z = rng.normal(0, 1, n)
    y = 2 + 3 * z + np.abs(z) * 1.5 * rng.normal(0, 1, n)
    y[5] = np.nan                                                          # NaN 행은 빠진다
    b, se, m, r2 = regress(y, z)
    ok = ~np.isnan(y)
    X = np.column_stack([np.ones(ok.sum()), z[ok]])
    XtXi = np.linalg.inv(X.T @ X)
    beta = XtXi @ X.T @ y[ok]
    e = y[ok] - X @ beta
    hc1 = np.sqrt((XtXi @ (X.T * e ** 2) @ X @ XtXi)[1, 1] * m / (m - 2))
    plain = np.sqrt(e @ e / (m - 2) * XtXi[1, 1])
    assert m == n - 1 and np.isclose(b, beta[1]) and np.isclose(se, hc1) and se > 1.2 * plain, (se, hc1, plain)
    assert np.isclose(r2, 1 - e @ e / ((y[ok] - y[ok].mean()) ** 2).sum())
    try:
        regress(np.array([1.0, 2.0, np.nan]), np.array([0.0, 1.0, 2.0]))
    except ValueError as err:
        assert "2개" in str(err)
    else:
        raise AssertionError("발표 2개로는 회귀하지 않는다")


def test_block_fields():
    raw0 = synth_daily()
    a = block(raw0, SPEC, 0.758)
    assert list(a) == ["method", "instrument", "window", "horizons", "outcomes", "groups", "normalization", "sample",
                       "sample_with_crisis", "limits", "warnings", "irf", "irf_with_crisis"]
    assert a["instrument"] == INSTRUMENT and a["horizons"] == HORIZONS == [1, 2, 5, 10, 20] and a["window"] == WINDOW
    assert a["groups"] == events.groups() and list(a["groups"]) == ["market", "household", "firm", "government", "people"]
    assert [x["label"] for x in a["groups"].values()] == ["시장", "가계", "기업", "정부", "국민"] and a["horizons"] == HORIZONS
    assert list(a["outcomes"]) == OUTCOMES == ["kr_fx_d", "kr_fx_jpy_d", "kr_fx_cny_d", "kr_rate3_d", "kr_rate10_d", "kr_cd_d", "kr_kospi_d",
                                              "kr_kosdaq_d", "kr_fflow_d", "kr_corp_aa_d", "kr_spread_aa_d", "kr_spread_bbb_d"]
    assert [o["group"] for o in a["outcomes"].values()] == ["market"] * 9 + ["firm"] * 3
    assert all(list(o) == ["label", "transform", "unit", "group", "start", "note"] for o in a["outcomes"].values())
    assert a["outcomes"]["kr_fx_d"] == {"label": "원/달러 환율", "transform": "log", "unit": "percent", "group": "market",
                                        "start": min(raw0["kr_fx_d"]), "note": ""}
    assert a["outcomes"]["kr_rate3_d"]["unit"] == "percentage points" and a["outcomes"]["kr_rate3_d"]["group"] == "market"
    assert a["outcomes"]["kr_fflow_d"]["transform"] == "sum" and a["outcomes"]["kr_fflow_d"]["unit"] == "percent"
    assert a["outcomes"]["kr_spread_bbb_d"]["start"] == min(raw0["kr_spread_bbb_d"]) > min(raw0["kr_spread_aa_d"])   # 짧은 이력
    assert a["outcomes"]["kr_spread_aa_d"]["label"] == "신용 스프레드 AA-" and a["outcomes"]["kr_cd_d"]["label"] == LABELS["kr_cd_d"]
    assert {o["group"] for o in a["outcomes"].values()} == {"market", "firm"} <= set(a["groups"]) and all(type(o["note"]) is str for o in a["outcomes"].values())
    assert a["limits"] == us_limits(raw0) and a["limits"][:6] == LIMITS and len(LIMITS) == 6 and a["warnings"] == []
    assert LIMITS[4:] == events.OUTCOME_LIMITS
    assert a["sample"]["exclude"] == SPEC["instrument_exclude"] and a["sample_with_crisis"]["exclude"] == SPEC["with_crisis_exclude"]
    for blk in (a["irf"], a["irf_with_crisis"]):
        assert list(blk) == OUTCOMES and all(list(r) == ["mean", "se", "n", "r2"] for r in blk.values())
        assert all(len(x) == len(HORIZONS) for r in blk.values() for x in r.values())


def test_warnings_recorded():
    """block 안의 경고는 event_study warnings에 모이고 밖(월간 모형의 warnings)으로 새지 않는다."""
    real = events.regress

    def noisy(y, z, *lags):
        warnings.warn("시험 경고")
        return real(y, z, *lags)
    events.regress = noisy
    try:
        with warnings.catch_warnings(record=True) as outer:
            warnings.simplefilter("always")
            a = block(synth_daily(), SPEC, 0.5)
    finally:
        events.regress = real
    assert a["warnings"] == ["UserWarning: 시험 경고"] and outer == [], (a["warnings"], outer)


def test_changes_sum():
    """sum: pre 다음 날부터 post_k까지 값의 합(pre는 빼고 post는 넣는다). 윈도우가 데이터 안에 다 없으면 NaN, 두 규칙 모두."""
    obs = {"2024-01-02": 1.0, "2024-01-03": 2.0, "2024-01-05": 4.0, "2024-01-08": 8.0, "2024-01-09": 16.0}
    days = ["2024-01-03", "2024-01-04", "2024-01-09", "2024-01-01"]   # 영업일, 휴일, 마지막 관측일, 첫 관측 전
    nxt, same = changes(obs, "sum", days, 1), changes(obs, "sum", days, 1, "same_day")
    assert nxt[:2].tolist() == [4.0, 4.0] and np.isnan(nxt[2:]).all()                     # post_1 = 01-05 하루
    assert same[:2].tolist() == [2.0, 4.0] and same[2] == 16.0 and np.isnan(same[3])    # same_day 01-03: post_1 = 01-03 자신
    assert changes(obs, "sum", days, 2)[0] == 12.0 and changes(obs, "sum", days, 3)[0] == 28.0   # 4 + 8, 4 + 8 + 16
    assert np.isnan(changes(obs, "sum", days, 4)[0]) and changes(obs, "sum", days, 2, "same_day")[0] == 6.0


def test_derived():
    """load의 파생: 스프레드 = 두 원료가 모두 있는 날만, 흐름 = 100 × 순매수 ÷ 직전 영업일 시가총액(없으면 그날 뺀다).
    파생도 as-of 원자료에서 만든다(나중 vintage의 정정이 이전 시점에 새지 않는다)."""
    ds = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08"]
    raw = synth_daily()
    base = {s: dict(zip(ds, [1.0 + i for i in range(5)])) for s in ("kr_corp_aa_d", "kr_corp_bbb_d", "kr_rate3_d")}
    base["kr_corp_aa_d"].pop("2024-01-03")                                     # AA-는 01-03에 없다
    base["kr_rate3_d"].pop("2024-01-05")                                       # 국고채 3년은 01-05에 없다
    base["kr_rate3_d"] = {d: x / 2 for d, x in base["kr_rate3_d"].items()}
    base["kr_fbuy_d"] = dict(zip(["2023-12-29"] + ds, [5.0, 10.0, 20.0, 30.0, 40.0, 50.0]))   # 첫 날은 시가총액 이전
    base["kr_mcap_d"] = {"2024-01-02": 1000.0, "2024-01-04": 2000.0, "2024-01-08": 4000.0}    # 01-03·01-05는 휴장 아님: 관측 없음
    out = load(db_with(dict(raw, **base)), "2025-01-01")
    assert out["kr_spread_aa_d"] == {"2024-01-02": 0.5, "2024-01-04": 1.5, "2024-01-08": 2.5}
    assert out["kr_spread_bbb_d"] == {"2024-01-02": 0.5, "2024-01-03": 1.0, "2024-01-04": 1.5, "2024-01-08": 2.5}
    # 분모 = 그날 전 마지막 시가총액 관측: 01-03·01-04는 01-02(1000), 01-05·01-08은 01-04(2000), 01-02는 이전 값 없음
    assert out["kr_fflow_d"] == {"2024-01-03": 100 * 20.0 / 1000, "2024-01-04": 100 * 30.0 / 1000,
                                 "2024-01-05": 100 * 40.0 / 2000, "2024-01-08": 100 * 50.0 / 2000}, out["kr_fflow_d"]
    assert events.kind("kr_fflow_d") == "sum" and events.kind("kr_spread_aa_d") == "level" and events.kind("kr_kospi_d") == "log"
    con = db_with(dict(raw, **base))
    store(con, "kr_corp_bbb_d", {"2024-01-02": 100.0}, "2025-02-01")           # 이후 vintage의 정정
    assert load(con, "2025-01-01")["kr_spread_bbb_d"] == out["kr_spread_bbb_d"]
    assert load(con, "2025-02-01")["kr_spread_bbb_d"]["2024-01-02"] == 99.5
    for s in EXTRA:                                                            # 원료가 없으면 ingest 안내
        try:
            load(db_with({k: x for k, x in raw.items() if k != s}), "2025-01-01")
        except ValueError as e:
            assert s in str(e) and "python -m kecho.ingest" in str(e), e
        else:
            raise AssertionError("%s 없이 load가 되면 안 된다" % s)


def test_short_history():
    """이력이 짧은 결과변수는 행이 적을 뿐 오류 없이 n이 작다: 세 방법 × 두 윈도우 규칙, sum 포함. 사건이 시리즈 시작 전이면 NaN."""
    for method in METHODS:
        for rule in RULES:
            raw = synth_type(method, rule, noise=0.3, seed=5)
            cut = "2012-01-01"
            for s in ("kr_fflow_d", "kr_fx_cny_d"):
                raw[s] = {d: x for d, x in raw[s].items() if d >= cut}
            r = study(raw, [], 1.0, "ev", method, rule, "2000-01-01")[1]
            for s in ("kr_fflow_d", "kr_fx_cny_d"):
                assert 30 < r[s]["n"][0] < 0.6 * r["kr_cd_d"]["n"][0] and r[s]["n"][4] <= r[s]["n"][0], (method, rule, s, r[s]["n"])
                assert (np.array(r[s]["se"]) > 0).all() and np.isfinite(r[s]["mean"]).all()
    y = changes({"2012-01-02": 1.0, "2012-01-03": 2.0}, "sum", ["2011-06-01", "2012-01-02"], 1, "same_day")
    assert np.isnan(y[0]) and np.isnan(y[1])                                 # 시작 전 사건, 첫 관측일 사건(pre 없음)


def test_load():
    raw = synth_daily()
    con = db_with(raw)
    assert load(con, "2025-01-01") == raw
    store(con, "kr_fx_d", {"2010-01-04": 1.0}, "2025-02-01")
    assert load(con, "2025-01-31") == raw and load(con, "2025-02-01")["kr_fx_d"]["2010-01-04"] == 1.0
    try:
        load(con, "2024-12-31")
    except ValueError as e:
        assert INSTRUMENT in str(e)
    else:
        raise AssertionError("vintage 전에는 관측이 없다")
    con = db_with({k: v for k, v in raw.items() if k != "kr_fx_d"})        # 결과 시리즈가 없으면 ingest 안내
    try:
        load(con, "2025-01-01")
    except ValueError as e:
        assert "kr_fx_d" in str(e) and "kecho.ingest" in str(e) and "kecho.eventdata" not in str(e), e
    else:
        raise AssertionError("kr_fx_d 없이 load가 되면 안 된다")
    for s in (KAPPA, INSTRUMENT):                                          # 환산 배수도 필수: 수집 안내가 메시지에 있다
        con = db_with({k: v for k, v in raw.items() if k != s})
        try:
            load(con, "2025-01-01")
        except ValueError as e:
            assert s in str(e) and "python -m kecho.eventdata" in str(e), e
        else:
            raise AssertionError("%s 없이 load가 되면 안 된다" % s)
    cmp = {"us_mps_fomc": {ANN[0]: 0.1}, "us_mps_kappa": {"2022-12": 0.08}, "ev_us_mp_pure": {ANN[0]: 0.2}, "ev_us_mp_info": {ANN[0]: 0.3}}
    got = load(db_with(dict(raw, **cmp)), "2025-01-01")                  # 비교 계열은 있을 때만 수록한다
    assert got == dict(raw, **cmp) and latest(got) == KAPPA_D and latest(got, "us_mps_kappa") == 0.08 and latest({}) is None


PLANT = {"kr_fx_d": 2.0, "kr_rate3_d": -0.3, "kr_rate10_d": 0.5, "kr_kospi_d": -4.0,
         "kr_cd_d": 0.2, "kr_corp_aa_d": 0.4, "kr_spread_aa_d": 0.1, "kr_spread_bbb_d": -0.2, "kr_kosdaq_d": -6.0,
         "kr_fx_jpy_d": 1.5, "kr_fx_cny_d": 1.0, "kr_fflow_d": 0.7}
RULES = ("next_day", "same_day")
METHODS = ("size", "dummy", "daily")
ENTRY = ["available", "label", "category", "unit", "method", "rule", "source", "review", "sample", "exclude", "n_events",
         "main", "all", "limits"]
ENTRY_SIZE = ENTRY + ["oos", "stability"]   # size 방법이고 available인 유형
CELL = ["mean", "se", "lo68", "hi68", "lo90", "hi90", "n", "r2"]
SPEC2 = dict(SPEC, split="2014-12")   # model.SPEC에 split이 있든 없든 같게
OOS_KEYS = ["n", "ratio", "cw", "sign", "cover68", "cover90"]
STAB_KEYS = ["n_before", "n_after", "before", "after", "diff", "se"]


def synth_type(method, rule, noise=0.0, seed=0):
    """합성 {"ev": 사건 계열, OUTCOMES}. 영업일은 synth_daily처럼 평일 중 97%이고 모든 결과 시리즈에 같다.
    사건 = ANN(45일 간격, 주말·휴일 포함; size는 크기 ~ N(0, 1), dummy는 1), daily는 모든 영업일(크기 ~ N(0, 1)).
    하루 변화 = noise·N(0, 1)에 더해 사건마다 rule의 post_1 날에 PLANT[s]·크기 → k = 1의 참 반응 = PLANT[s]."""
    rng = np.random.default_rng(seed)
    cal = np.array([d for d in pd.bdate_range("2000-01-03", "2024-12-31").strftime("%Y-%m-%d") if rng.random() > 0.03])
    days = cal.tolist() if method == "daily" else ANN
    size = np.ones(len(days)) if method == "dummy" else rng.normal(0, 1, len(days))
    post = np.searchsorted(cal, days, side="right" if rule == "next_day" else "left")
    raw = {"ev": dict(zip(days, size.tolist()))}
    for s in OUTCOMES:
        dx = noise * rng.standard_normal(len(cal) + 1)
        np.add.at(dx, post, PLANT[s] * size)
        x = dx[:-1]
        raw[s] = dict(zip(cal.tolist(), series(s, x).tolist()))
    return raw


def series(s, x):
    """하루 변화 x의 누적으로 만든 값: log는 지수, level은 3 + 누적, sum(흐름)은 하루 값 자체."""
    k = events.kind(s)
    return 1000 * np.exp(np.cumsum(x) / 100) if k == "log" else x if k == "sum" else 3 + np.cumsum(x)


def eventdata(mod, fn, *args):
    """sys.modules의 kecho.eventdata를 mod로 바꿔(None = 모듈 없음) fn(*args). 실제 모듈 유무와 무관한 시험용."""
    saved = sys.modules.get("kecho.eventdata", sys)
    sys.modules["kecho.eventdata"] = mod
    try:
        return fn(*args)
    finally:
        if saved is sys:
            del sys.modules["kecho.eventdata"]
        else:
            sys.modules["kecho.eventdata"] = saved


def test_window_same_day():
    """same_day: pre = D 전 마지막 관측, post_k = D 포함 k번째. 01-04 휴일, 01-06·07 주말."""
    dates = ["2024-01-02", "2024-01-03", "2024-01-05", "2024-01-08", "2024-01-09", "2024-01-10"]
    w = lambda d, k: window(dates, d, k, "same_day")  # noqa: E731
    assert w("2024-01-03", 1) == (0, 1)                # 영업일 사건: post_1 = D 자신
    assert w("2024-01-04", 1) == (1, 2)                # 휴일 사건: next_day와 같은 윈도우
    assert w("2024-01-06", 1) == (2, 3) == window(dates, "2024-01-06", 1)   # 토요일: 금 → 월
    assert w("2024-01-03", 2) == (0, 2) and w("2024-01-03", 5) == (0, 5) and w("2024-01-03", 6) is None
    assert w("2024-01-02", 1) is None and w("2024-01-01", 1) is None        # 첫 관측일 이하: pre 없음
    assert w("2024-01-10", 1) == (4, 5) and w("2024-01-11", 1) is None      # 마지막 관측일은 post가 될 수 있다
    obs = {"2024-01-02": 100.0, "2024-01-03": 110.0, "2024-01-05": 121.0, "2024-01-08": 133.1}
    days = ["2024-01-03", "2024-01-04", "2024-01-06", "2024-01-02"]
    same, nxt = changes(obs, "level", days, 1, "same_day"), changes(obs, "level", days, 1)
    assert np.allclose(same[:3], [10, 11, 12.1]) and np.isnan(same[3])
    assert np.allclose(nxt, [11, 11, 12.1, 10])        # 휴일·주말 사건은 두 규칙이 같다
    assert np.allclose(changes(obs, "level", days[:1], 2, "same_day"), [21]) and np.allclose(changes(obs, "level", days[:1], 2), [23.1])


def test_methods_recover():
    """방법 3 × 윈도우 규칙 2, 잡음 없는 합성 데이터: k = 1 반응 = 심은 값, R² = 1. size는 모든 k에서 정확, daily는 k > 1에서
    다른 날 값이 잡음이 되어 ±4 SE 안. 다른 규칙으로 추정하면 틀린다."""
    for method in METHODS:
        for rule in RULES:
            raw = synth_type(method, rule)
            r = study(raw, [], 1.0, "ev", method, rule, "2000-01-01")[1]
            for s in OUTCOMES:
                m, se = np.array(r[s]["mean"]), np.array(r[s]["se"])
                assert abs(m[0] - PLANT[s]) < 2e-6 and abs(r[s]["r2"][0] - 1) < 2e-6, (method, rule, s, m)
                assert method != "size" or np.allclose(m, PLANT[s], atol=2e-6), (rule, s, m)
                assert method != "daily" or (np.abs(m - PLANT[s]) < 4 * se + 2e-6).all(), (rule, s, m, se)
            wrong = study(raw, [], 1.0, "ev", method, RULES[rule == "next_day"], "2000-01-01")[1]
            assert all(abs(wrong[s]["mean"][0] - PLANT[s]) > 0.1 * abs(PLANT[s]) for s in OUTCOMES), (method, rule)


def test_dummy_means():
    """dummy의 k = 1 기울기 = 사건 윈도우 영업일의 평균 변화 − 다른 영업일의 평균 변화. 사건 윈도우 영업일은 따로 센다:
    next_day는 D 이하 마지막 영업일, same_day는 D 이상 첫 영업일."""
    for rule in RULES:
        raw = synth_type("dummy", rule, noise=0.3, seed=2)
        r = study(raw, [], 1.0, "ev", "dummy", rule, "2000-01-01")[1]
        for s in OUTCOMES:
            dates = sorted(raw[s])
            rows = [d for d in dates if d <= ANN[-1]]
            hit = {max(d for d in dates if d <= D) if rule == "next_day" else min(d for d in dates if d >= D) for D in ANN}
            assert len(hit) == len(ANN)
            y = changes(raw[s], events.kind(s), rows, 1, rule)
            on = np.array([d in hit for d in rows])
            assert r[s]["n"][0] == (~np.isnan(y)).sum()
            assert abs(r[s]["mean"][0] - (np.nanmean(y[on]) - np.nanmean(y[~on]))) < 2e-6, (rule, s)


def test_own_calendar():
    """dummy·daily: 결과변수마다 자기 영업일 달력으로 행을 만든다. 한 변수에서 영업일을 빼면 그 변수만 n이 달라진다."""
    for method in ("dummy", "daily"):
        for rule in RULES:
            raw = synth_type(method, rule, noise=0.3, seed=6)
            gone = set(sorted(raw["kr_fx_d"])[100:5000:97])
            raw["kr_fx_d"] = {d: x for d, x in raw["kr_fx_d"].items() if d not in gone}
            r = study(raw, [], 1.0, "ev", method, rule, "2000-01-01")[1]
            assert r["kr_fx_d"]["n"][0] != r["kr_rate3_d"]["n"][0], (method, rule)
            if method == "daily":
                assert r["kr_fx_d"]["n"][0] == len(raw["kr_fx_d"]) - 1, (rule, r["kr_fx_d"]["n"])
                continue
            dates = sorted(raw["kr_fx_d"])
            rows = [d for d in dates if d <= ANN[-1]]
            hit = {max(d for d in dates if d <= D) if rule == "next_day" else min(d for d in dates if d >= D) for D in ANN}
            y = changes(raw["kr_fx_d"], "log", rows, 1, rule)
            on = np.array([d in hit for d in rows])
            assert r["kr_fx_d"]["n"][0] == (~np.isnan(y)).sum()
            assert abs(r["kr_fx_d"]["mean"][0] - (np.nanmean(y[on]) - np.nanmean(y[~on]))) < 2e-6, rule


def test_hac():
    """regress(y, z, L) = Bartlett 가중 L 시차 Newey–West × n/(n−2). L = 0이면 HC1. 겹치는 윈도우(양의 자기상관)에서 HC1보다 크다."""
    rng = np.random.default_rng(5)
    n, L = 500, 4
    z = np.convolve(rng.normal(0, 1, n + L), np.ones(L + 1), "valid")
    y = 1 + 2 * z + np.convolve(rng.normal(0, 1, n + L), np.ones(L + 1), "valid")
    b, se, m, _ = regress(y, z, L)
    X = np.column_stack([np.ones(n), z])
    XtXi = np.linalg.inv(X.T @ X)
    g = X * (y - X @ XtXi @ X.T @ y)[:, None]
    S = g.T @ g
    for lag in range(1, L + 1):
        G = g[lag:].T @ g[:-lag]
        S += (1 - lag / (L + 1)) * (G + G.T)
    nw = np.sqrt((XtXi @ S @ XtXi)[1, 1] * n / (n - 2))
    hc1 = regress(y, z)[1]
    assert m == n and np.isclose(se, nw) and np.isclose(regress(y, z, 0)[1], hc1) and se > 1.3 * hc1, (se, nw, hc1)


def test_hac_lags():
    """size는 모든 k에서 HC1(시차 0), dummy·daily는 k − 1 시차. study의 daily k = 5 SE는 HC1과 다르다."""
    seen, real = [], events.regress

    def spy(y, z, lags=0):
        seen.append(lags)
        return real(y, z, lags)
    events.regress = spy
    try:
        for method in METHODS:
            seen.clear()
            study(synth_type(method, "next_day"), [], 1.0, "ev", method, "next_day", "2000-01-01")
            assert seen == ([0] * 5 if method == "size" else [k - 1 for k in HORIZONS]) * len(OUTCOMES), (method, seen)
    finally:
        events.regress = real
    raw = synth_type("daily", "same_day", noise=0.3, seed=4)
    r = study(raw, [], 1.0, "ev", "daily", "same_day", "2000-01-01")[1]["kr_fx_d"]
    y = changes(raw["kr_fx_d"], "log", list(raw["ev"]), 5, "same_day")
    z = np.array(list(raw["ev"].values()))
    assert abs(r["se"][2] - regress(y, z, 4)[1]) < 1e-6 and abs(r["se"][2] - regress(y, z)[1]) > 1e-3, r["se"]


def test_studies_samples():
    """main은 instrument_exclude 달의 사건(dummy는 그 달의 영업일도)을 빼고 all은 아무것도 빼지 않는다(us_mp만
    with_crisis_exclude). trade는 2017-01-01 전 사건과 영업일을 쓰지 않는다."""
    ex = SPEC["instrument_exclude"]
    rng = np.random.default_rng(6)
    raw = dict(synth_daily(noise=0.3), ev_trade={d: 1.0 for d in ANN}, ev_eu_mp=dict(zip(ANN, rng.normal(0, 3, len(ANN)).tolist())))
    a = eventdata(None, studies, raw, SPEC, 0.08)["types"]
    t, eu = a["trade"], a["eu_mp"]
    since = [d for d in ANN if d >= "2017-01-01"]
    kept = [d for d in since if not inside(d, ex)]
    assert t["available"] and t["sample"] == {"start": kept[0], "end": kept[-1]} and t["exclude"] == ex
    assert t["n_events"] == {"main": len(kept), "all": len(since)} and len(since) > len(kept) > 30
    assert eu["n_events"] == {"main": len([d for d in ANN if not inside(d, ex)]), "all": len(ANN)}
    assert eu["sample"] == {"start": ANN[0], "end": [d for d in ANN if not inside(d, ex)][-1]}
    for s in OUTCOMES:
        dates = [d for d in sorted(raw[s]) if "2017-01-01" <= d <= ANN[-1]]
        assert t["main"][s]["n"][0] == len([d for d in dates if not inside(d, ex)]) and t["all"][s]["n"][0] == len(dates), s
    old = dict(raw, kr_fx_d={d: x * (1.1 if d < "2016-12-31" else 1) for d, x in raw["kr_fx_d"].items()},
               ev_trade=dict(raw["ev_trade"], **{"2016-12-28": 1.0, "2016-12-30": 1.0}))
    b = eventdata(None, studies, old, SPEC, 0.08)["types"]
    assert b["trade"] == t and b["eu_mp"] != eu                          # 2017 전 값·사건은 trade와 무관
    for d in ("2020-05-14", "2008-10-15"):                                # 제외 구간 안(목요일, 둘 다 평일)
        assert d not in ANN
        c = eventdata(None, studies, dict(raw, ev_trade=dict(raw["ev_trade"], **{d: 1.0}),
                                          ev_eu_mp=dict(raw["ev_eu_mp"], **{d: 50.0})), SPEC, 0.08)["types"]
        assert c["eu_mp"]["main"] == eu["main"] and c["eu_mp"]["all"] != eu["all"], d
        assert c["trade"]["main"] == t["main"] and (c["trade"]["all"] != t["all"]) == (d >= "2017"), d
    for d, moved in (("2020-05-14", False), ("2008-10-15", True)):        # us_mp: all도 2020 구간은 뺀다
        c = eventdata(None, studies, dict(raw, **{INSTRUMENT: dict(raw[INSTRUMENT], **{d: 1.0})}), SPEC, 0.08)["types"]
        assert c["us_mp"]["main"] == a["us_mp"]["main"] and (c["us_mp"]["all"] != a["us_mp"]["all"]) == moved, d


def test_unavailable():
    """사건 계열이 없거나, 주 표본 사건이 30개 미만이거나, 기간 형식이 틀리면 available false와 이유. 나머지는 그대로."""
    raw = synth_daily(noise=0.3)
    a = eventdata(None, studies, raw, SPEC, 0.08)["types"]
    assert list(a) == list(TYPES) == ["us_mp", "eu_mp", "jp_mp", "kr_mp", "energy", "trade", "geo"] and a["us_mp"]["available"]
    for t in list(TYPES)[1:]:
        assert a[t]["available"] is False and TYPES[t][1] in a[t]["reason"] and "없다" in a[t]["reason"], t
        assert list(a[t]) == ["available", "label", "category", "unit", "method", "rule", "source", "review", "reason"], t
        assert a[t]["review"] == events.NO_REVIEW, t
    ex = SPEC["instrument_exclude"]
    rng = np.random.default_rng(7)
    out = [d for d in ANN if inside(d, ex)]                               # 주 표본 밖 사건은 세지 않는다
    for n, ok in ((29, False), (30, True)):
        ev = {d: float(rng.normal()) for d in [d for d in ANN if not inside(d, ex)][:n] + out}
        b = eventdata(None, studies, dict(raw, ev_jp_mp=ev), SPEC, 0.08)["types"]
        assert b["jp_mp"]["available"] is ok and b["us_mp"] == a["us_mp"] and b["geo"] == a["geo"], n
        assert ok or "29개" in b["jp_mp"]["reason"]
        assert not ok or (b["jp_mp"]["n_events"] == {"main": 30, "all": 30 + len(out)} and list(b["jp_mp"]) == ENTRY_SIZE)
    bad = eventdata(None, studies, dict(raw, ev_geo={d[:7]: 1.0 for d in ANN}), SPEC, 0.08)["types"]["geo"]
    assert bad["available"] is False and "YYYY-MM-DD" in bad["reason"]


def test_studies_us_mp():
    """event_studies의 us_mp = event_study 블록의 숫자(main = irf, all = irf_with_crisis)."""
    raw = synth_daily(noise=0.3)
    blk, u = block(raw, SPEC, KAPPA_D), eventdata(None, studies, raw, SPEC, KAPPA_D)["types"]["us_mp"]
    for name, irf in (("main", blk["irf"]), ("all", blk["irf_with_crisis"])):
        assert list(u[name]) == OUTCOMES
        for o in OUTCOMES:
            assert {k: u[name][o][k] for k in ("mean", "se", "n", "r2")} == irf[o], (name, o)
    assert u["n_events"] == {"main": blk["sample"]["n"], "all": blk["sample_with_crisis"]["n"]}
    assert u["sample"] == {k: blk["sample"][k] for k in ("start", "end")} and u["exclude"] == blk["sample"]["exclude"]
    assert u["limits"] == blk["limits"] == us_limits(raw) and u["limits"][:6] == LIMITS and len(u["limits"]) == 12
    assert u["unit"].startswith("발표 30분 윈도우에서 미국 2년물 금리를 25bp") and u["variants"] == []   # 비교 계열이 없으면 변형도 없다
    assert any("마지막 발표는 %s" % max(raw[INSTRUMENT]) in x for x in u["limits"])
    assert blk["normalization"]["kappa"] == KAPPA_D


def test_studies_shape():
    """블록 형식, 구간 = 평균 ± 1·1.645 SE, 표시 이름·출처는 kecho.eventdata.SOURCES가 있으면 그것, 없으면 내장값."""
    import types
    raw = dict(synth_daily(noise=0.3), ev_geo=synth_type("daily", "same_day", seed=3)["ev"])
    plain = eventdata(None, studies, raw, SPEC, 0.08)
    assert plain["horizons"] == HORIZONS
    assert list(plain) == ["horizons", "groups", "outcomes", "types"] and plain["groups"] == events.groups()
    assert list(plain["outcomes"]) == OUTCOMES and all(list(o) == ["label", "unit", "group", "start", "note"] for o in plain["outcomes"].values())
    assert plain["outcomes"]["kr_fflow_d"] == {"label": events.DERIVED["kr_fflow_d"][0], "unit": "percent", "group": "market",
                                               "start": min(raw["kr_fflow_d"]), "note": events.META["kr_fflow_d"][1]}
    assert plain["outcomes"]["kr_cd_d"]["group"] == "market" and plain["outcomes"]["kr_cd_d"]["unit"] == "percentage points"
    g = plain["types"]["geo"]
    assert list(g) == ENTRY and g["available"] and g["category"] is None and g["source"] is None
    assert (g["label"], g["method"], g["rule"]) == (TYPES["geo"][5], "daily", "same_day") and len(g["limits"]) == 7
    assert g["n_events"]["main"] == len([d for d in raw["ev_geo"] if not inside(d, SPEC["instrument_exclude"])])
    for name in ("main", "all"):
        for o in OUTCOMES:
            c = g[name][o]
            assert list(c) == CELL and all(len(x) == 5 for x in c.values()), (name, o)
            m, se = np.array(c["mean"]), np.array(c["se"])
            for k, want in (("lo68", m - se), ("hi68", m + se), ("lo90", m - 1.645 * se), ("hi90", m + 1.645 * se)):
                assert np.allclose(c[k], want, atol=3e-6), (name, o, k)
            assert all(type(n) is int for n in c["n"]) and (se > 0).all()
    assert plain["types"]["us_mp"]["source"] is None                      # 내장 대체값은 없다: 출처는 SOURCES에서만
    fake = types.ModuleType("kecho.eventdata")
    fake.SOURCES = {"ev_geo": {"label": "지정학 위험 지수", "citation": "C&I", "url": "https://x.org", "licence": "free",
                               "unit": "표준편차"}}
    f = eventdata(fake, studies, raw, SPEC, 0.08)["types"]
    assert f["geo"]["label"] == "지정학 위험 지수" and f["geo"]["source"] == {"citation": "C&I", "url": "https://x.org", "licence": "free"}
    assert f["geo"]["unit"] == g["unit"] + " (원자료 단위: 표준편차)" and f["geo"]["main"] == g["main"]
    assert f["trade"] == plain["types"]["trade"] and f["us_mp"] == plain["types"]["us_mp"]   # 키가 없으면 내장값
    import kecho.eventdata as real
    assert eventdata(real, studies, raw, SPEC, 0.08)["types"]["us_mp"]["source"]["url"].endswith("shocks_fed_jk_t.csv")


def test_daily_calendar_days():
    """daily: 주말·휴일 값은 같은 윈도우의 영업일(same_day: 다음, next_day: 전 영업일) 값과 평균해 영업일 하나로 센다.
    매일 값이 있고 영업일의 하루 변화 = PLANT·(그 영업일에 놓인 값들의 평균)이면 k = 1 반응 = PLANT, R² = 1,
    n = 윈도우가 있는 영업일 수(달력일 수가 아니다)."""
    rng = np.random.default_rng(9)
    cal = np.array([d for d in pd.bdate_range("2000-01-03", "2024-12-31").strftime("%Y-%m-%d") if rng.random() > 0.03])
    days = pd.date_range("2000-01-01", "2025-01-05").strftime("%Y-%m-%d").tolist()   # 달력 처음·끝 밖의 날도
    x = rng.normal(0, 1, len(days))
    for rule in RULES:
        home = np.searchsorted(cal, days, side="left") if rule == "same_day" else np.searchsorted(cal, days, side="right") - 1
        ok = (home >= 0) & (home < len(cal))
        mean = np.bincount(home[ok], x[ok], len(cal)) / np.bincount(home[ok], minlength=len(cal))
        raw = {"ev": dict(zip(days, x.tolist()))}
        for s in OUTCOMES:
            dx = np.zeros(len(cal) + 1)
            dx[np.arange(len(cal)) + (rule == "next_day")] += PLANT[s] * mean   # 영업일 i 윈도우의 post_1에
            raw[s] = dict(zip(cal.tolist(), series(s, dx[:-1]).tolist()))
        r = study(raw, [], 1.0, "ev", "daily", rule, "2000-01-01")[1]
        for s in OUTCOMES:
            assert abs(r[s]["mean"][0] - PLANT[s]) < 2e-6 and abs(r[s]["r2"][0] - 1) < 2e-6, (rule, s, r[s]["mean"])
            assert r[s]["n"][0] == len(cal) - 1 < 0.75 * len(days), (rule, s, r[s]["n"])   # 끝 영업일 하나는 윈도우가 없다


def test_notes():
    """유형별 주의가 limits 끝에 붙는다: energy는 1단위와 주 표본 표준편차의 비, eu_mp는 마지막 사건 날짜,
    kr_mp·jp_mp는 같은 윈도우의 금리 변화라는 것, geo는 1 표준편차라 작다는 것."""
    ex = SPEC["instrument_exclude"]
    size = np.random.default_rng(10).normal(0, 2.5, len(ANN))
    ev = dict(zip(ANN, size.tolist()))
    raw = dict(synth_daily(noise=0.3), ev_energy=ev, ev_eu_mp=ev, ev_jp_mp=ev, ev_kr_mp=ev,
               ev_geo=synth_type("daily", "same_day", seed=3)["ev"])
    a = eventdata(None, studies, raw, SPEC, 0.08)["types"]
    sd = np.std([x for d, x in ev.items() if not inside(d, ex)], ddof=1)
    note = a["energy"]["limits"][-1]
    assert note.startswith("+10%%는 이 계열 표준편차(%.2f%%)의 %.1f배다." % (sd, 10 / sd)) and "%.2f배다" % (sd / 10) in note, note
    assert len(a["energy"]["limits"]) == 6 and "2026년" in a["eu_mp"]["limits"][-1] and ANN[-1] in a["eu_mp"]["limits"][-1]
    for t in ("kr_mp", "jp_mp"):
        assert "식별된 통화정책 충격의 효과가 아니라" in a[t]["limits"][-1] and len(a[t]["limits"]) == 6, t
    assert "1 표준편차" in a["geo"]["limits"][-1] and "평균" in a["geo"]["limits"][2]
    assert a["us_mp"]["limits"] == us_limits(raw) and len(a["us_mp"]["limits"]) == 12


def test_dummy_zero():
    """dummy: 값이 0인 날짜는 사건이 아니다(지운 사건). 사건 수, 지시변수, 표본 끝(마지막 사건일) 모두 0이 아닌 값만으로.
    size의 0은 관측치로 남는다."""
    ex = SPEC["instrument_exclude"]
    since = [d for d in ANN if d >= "2017-01-01"]
    base = synth_daily(noise=0.3)
    gone = {since[3], since[10], "2018-03-08", "2024-10-01"}               # 지운 사건 둘, 사건 아닌 평일 둘(하나는 마지막 사건 후)
    assert not ({"2018-03-08", "2024-10-01"} & set(ANN)) and "2024-10-01" < max(base["kr_fx_d"])
    zeroed = dict({d: 1.0 for d in since}, **{d: 0.0 for d in gone})
    clean = {d: 1.0 for d in since if d not in gone}
    size = dict(zip(ANN, np.random.default_rng(11).normal(0, 1, len(ANN)).tolist()), **{ANN[5]: 0.0})
    a = eventdata(None, studies, dict(base, ev_trade=zeroed, ev_eu_mp=size), SPEC, 0.08)["types"]
    b = eventdata(None, studies, dict(base, ev_trade=clean), SPEC, 0.08)["types"]
    assert a["trade"] == b["trade"] and a["trade"]["available"], a["trade"].get("reason")
    assert a["trade"]["n_events"] == {"main": len([d for d in clean if not inside(d, ex)]), "all": len(clean)}
    assert a["trade"]["sample"]["end"] == since[-1]
    assert a["eu_mp"]["n_events"] == {"main": len([d for d in ANN if not inside(d, ex)]), "all": len(ANN)}   # 0도 센다
    few = dict({d: 0.0 for d in since}, **{d: 1.0 for d in [d for d in since if not inside(d, ex)][:29]})
    c = eventdata(None, studies, dict(base, ev_trade=few), SPEC, 0.08)["types"]["trade"]
    assert c["available"] is False and "29개" in c["reason"], c


def issue_db(rows):
    """event 테이블(검토에 쓰는 열만)과 행 (category, published, status)."""
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE event (category TEXT, published TEXT, status TEXT, source TEXT DEFAULT 'fed')")
    con.executemany("INSERT INTO event (category, published, status, source) VALUES (?, ?, ?, ?)",
                    [r + ("fed",) if len(r) == 3 else r for r in rows])
    return con


def test_review_read():
    """review: published의 UTC 날짜, auto는 읽지 않는다. event 테이블이 없으면 {}."""
    assert review(sqlite3.connect(":memory:")) == {}
    con = issue_db([("trade", "2018-03-08T23:59:59Z", "rejected"), ("trade", "2018-03-09T00:00:00Z", "approved"),
                    ("us_mp", "2020-01-29T19:00:00Z", "auto"), ("energy", "2020-03-06T12:00:00Z", "approved"),
                    ("trade", "2018-03-12T00:00:00Z", "approved", "gdelt")])   # 수집을 멈춘 출처의 행은 읽지 않는다
    assert review(con) == {"trade": {"approved": {"2018-03-09"}, "rejected": {"2018-03-08"}},
                           "energy": {"approved": {"2020-03-06"}, "rejected": set()}}


def test_review_apply():
    """rejected 사건일은 main·all에서 빠지고 excluded에, approved 새 날짜는 dummy면 사건으로 더해 added에, size면 unmatched에.
    사건일이 아닌 기각·이미 사건일인 승인·auto·다른 category(energy)·같은 날 승인과 기각(기각이 이김)은 계산에 영향 없음."""
    since = [d for d in ANN if d >= "2017-01-01"]
    rng = np.random.default_rng(12)
    base = dict(synth_daily(noise=0.3), ev_trade={d: 1.0 for d in since}, ev_eu_mp=dict(zip(ANN, rng.normal(0, 1, len(ANN)).tolist())),
                ev_energy=dict(zip(ANN, rng.normal(0, 3, len(ANN)).tolist())))
    same, none = apply(base, {})
    plain = eventdata(None, studies, same, SPEC, 0.08, none)
    assert all(e["review"] == events.NO_REVIEW for e in plain["types"].values())
    assert plain == eventdata(None, studies, base, SPEC, 0.08)                          # 검토 없음 = 원래 계산
    new = "2018-03-08"                                                                     # 사건이 아닌 평일
    assert new not in ANN
    rev = {"trade": {"rejected": {since[4], "2019-01-01"}, "approved": {new, since[6]}},  # 사건일 아닌 기각, 이미 사건인 승인
           "eu_mp": {"rejected": {ANN[7]}, "approved": {new, ANN[9]}},
           "us_mp": {"rejected": {ANN[30]}, "approved": set()},
           "kr_mp": {"rejected": set(), "approved": {new}},                                # 계열 없음: unmatched로만
           "energy": {"rejected": {ANN[3]}, "approved": {new}},                            # 검토 대상 아님
           "jp_mp": {"rejected": {new}, "approved": {new}}}                                # 같은 날 승인과 기각: 기각이 이긴다
    adj, info = apply(base, rev)
    assert info["trade"] == {"excluded": [since[4]], "added": [new], "unmatched": []}
    assert info["eu_mp"] == {"excluded": [ANN[7]], "added": [], "unmatched": [new]}
    assert info["us_mp"] == {"excluded": [ANN[30]], "added": [], "unmatched": []}
    assert info["kr_mp"] == {"excluded": [], "added": [], "unmatched": [new]}
    assert info["energy"] == info["geo"] == info["jp_mp"] == events.NO_REVIEW
    assert base["ev_trade"].get(new) is None and since[4] in base["ev_trade"]            # 원래 raw는 그대로
    got = eventdata(None, studies, adj, SPEC, 0.08, info)["types"]
    want = eventdata(None, studies, dict(base, ev_trade=dict({d: 1.0 for d in since if d != since[4]}, **{new: 1.0}),
                                         ev_eu_mp={d: x for d, x in base["ev_eu_mp"].items() if d != ANN[7]},
                                         **{INSTRUMENT: {d: x for d, x in base[INSTRUMENT].items() if d != ANN[30]}}),
                     SPEC, 0.08)["types"]
    for t in TYPES:
        assert got[t]["review"] == info[t] and dict(got[t], review=None) == dict(want[t], review=None), t
    assert got["trade"]["n_events"]["all"] == len(since) and got["trade"]["main"] != plain["types"]["trade"]["main"]
    assert got["energy"] == plain["types"]["energy"] and got["eu_mp"]["n_events"]["all"] == len(ANN) - 1
    blk = block(adj, SPEC, 0.08)                                                           # FOMC 블록도 같은 제외
    assert blk["sample_with_crisis"]["n"] == block(base, SPEC, 0.08)["sample_with_crisis"]["n"] - 1
    for name, irf in (("main", blk["irf"]), ("all", blk["irf_with_crisis"])):
        assert all({k: got["us_mp"][name][o][k] for k in ("mean", "se", "n", "r2")} == irf[o] for o in OUTCOMES), name


def test_load_events():
    """load는 DB에 있는 사건 계열을 더하고, 없는 것은 오류 없이 뺀다."""
    raw = synth_daily()
    con = db_with(dict(raw, ev_trade={"2018-03-08": 1.0}))
    got = load(con, "2025-01-01")
    assert list(got) == [INSTRUMENT, KAPPA] + OUTCOMES + EXTRA + ["ev_trade"] and got["ev_trade"] == {"2018-03-08": 1.0}


def test_variants():
    """us_mp variants: 이전 BS 계열(배수 = shock_size / us_mps_kappa 최신값)과 JK 두 성분(배수 = shock_size / 일별 kappa)을
    주 표본 규칙으로 추정한 main. 계열이 없으면 그 변형만 빠지고, 검토로 뺀 날짜는 변형에서도 빠진다."""
    rng = np.random.default_rng(13)
    rand = lambda: dict(zip(ANN, rng.normal(0, 1, len(ANN)).tolist()))  # noqa: E731
    raw = synth_daily(noise=0.3)
    cmp = {"us_mps_fomc": rand(), "us_mps_kappa": {"2022-12": 0.08, "2023-12": 0.05}, "ev_us_mp_pure": rand(), "ev_us_mp_info": rand()}
    full = dict(raw, **cmp)
    ex = SPEC["instrument_exclude"]
    u = eventdata(None, studies, full, SPEC, KAPPA_D)["types"]["us_mp"]
    v = u["variants"]
    assert [x["id"] for x in v] == list(VARIANTS) == ["bs", "pure", "info"]
    for x, (sid, k) in zip(v, (("us_mps_fomc", 0.05), ("ev_us_mp_pure", KAPPA_D), ("ev_us_mp_info", KAPPA_D))):
        sm, want = study(full, ex, SPEC["shock_size"] / k, sid, "size", "next_day", "2000-01-01")
        assert list(x) == ["id", "label", "note", "sample", "n_events", "main"] and (x["label"], x["note"]) == VARIANTS[x["id"]][2:]
        assert x["main"] == want and x["n_events"] == sm["n"] and x["sample"] == {"start": sm["start"], "end": sm["end"]}, x["id"]
        assert list(x["main"]) == OUTCOMES and all(list(r) == CELL for r in x["main"].values())
    assert variants(full, SPEC, None) == v
    same = dict(full, us_mps_fomc=raw[INSTRUMENT], us_mps_kappa={"2023-12": KAPPA_D})   # 같은 계열·같은 배수면 주 결과와 같다
    assert variants(same, SPEC, None)[0]["main"] == u["main"]
    for gone, rest in (("ev_us_mp_pure", ["bs", "info"]), ("us_mps_kappa", ["pure", "info"]), ("us_mps_fomc", ["pure", "info"])):
        got = eventdata(None, studies, {k: x for k, x in full.items() if k != gone}, SPEC, KAPPA_D)["types"]["us_mp"]
        assert [x["id"] for x in got["variants"]] == rest and got["main"] == u["main"], gone
    thin = dict(full, ev_us_mp_info={d: x for d, x in cmp["ev_us_mp_info"].items() if d < "2003"})   # 주 표본 30개 미만
    assert [x["id"] for x in eventdata(None, studies, thin, SPEC, KAPPA_D)["types"]["us_mp"]["variants"]] == ["bs", "pure"]
    adj, info = apply(full, {"us_mp": {"rejected": {ANN[30]}, "approved": set()}})
    r = eventdata(None, studies, adj, SPEC, KAPPA_D, info)["types"]["us_mp"]["variants"]
    assert [x["n_events"] for x in r] == [x["n_events"] - 1 for x in v] and [x["main"] for x in r] != [x["main"] for x in v]
    gone = {d: x for d, x in cmp["ev_us_mp_pure"].items() if d != ANN[30]}
    assert r[1]["main"] == study(dict(full, ev_us_mp_pure=gone), ex, SPEC["shock_size"] / KAPPA_D, "ev_us_mp_pure", "size",
                                 "next_day", "2000-01-01")[1]
    none = eventdata(None, studies, {k: x for k, x in full.items() if k != INSTRUMENT}, SPEC, KAPPA_D)["types"]["us_mp"]
    assert none["available"] is False and "variants" not in none


def test_daily_kappa_not_monthly():
    """block·studies의 배수는 인자 kappa(= 일별 ev_us_mp_kappa)이고 raw의 월간 us_mps_kappa와 무관하다."""
    raw = dict(synth_daily(noise=0.3), us_mps_kappa={"2022-12": 0.08})
    a, b = block(raw, SPEC, KAPPA_D), block(dict(raw, us_mps_kappa={"2022-12": 0.5}), SPEC, KAPPA_D)
    assert a == b and a["normalization"] == {"kappa": KAPPA_D, "shock_size": 0.25}
    assert a["irf"]["kr_fx_d"]["mean"] == study(raw, SPEC["instrument_exclude"], 0.25 / KAPPA_D)[1]["kr_fx_d"]["mean"]


def oos_arrays(n, span=5, seed=0):
    """사건 n개의 (y, z, P, Q): 사건 i의 윈도우 = 날짜 10·i ~ 10·i + span(문자열 비교용으로 0을 채운 수)."""
    rng = np.random.default_rng(seed)
    z = rng.normal(0, 1, n)
    return (0.5 * z + rng.normal(0, 1, n), z, ["%06d" % (10 * i) for i in range(n)], ["%06d" % (10 * i + span) for i in range(n)])


def test_oos_no_future():
    """사건 i의 예측은 이전 사건의 값만 쓴다: 50번째 사건부터 y·z를 바꿔도 앞 50개의 예측과 sd는 그대로,
    학습이 30개 모이는 30번째 사건부터 예측이 있고, 예측은 이전 사건 전체의 직선 적합과 같다."""
    y, z, P, Q = oos_arrays(80)
    yh, sd = events.oos_predict(y, z, P, Q, "next_day")
    assert np.isnan(yh[:30]).all() and not np.isnan(yh[30:]).any() and (sd[30:] > 0).all()
    y2, z2 = y.copy(), z.copy()
    y2[50:], z2[50:] = np.random.default_rng(1).normal(5, 3, 30), np.random.default_rng(2).normal(2, 3, 30)
    yh2, sd2 = events.oos_predict(y2, z2, P, Q, "next_day")
    assert np.array_equal(yh[:50], yh2[:50], equal_nan=True) and np.array_equal(sd[:50], sd2[:50], equal_nan=True)
    assert not np.allclose(yh[50:], yh2[50:])
    b, a = np.polyfit(z[:40], y[:40], 1)
    assert np.isclose(yh[40], a + b * z[40])


def test_oos_window_rule():
    """학습은 윈도우가 사건 i의 pre 전에 끝난 사건뿐이다. 윈도우 끝 = 10·j + 20일 때 next_day는 Q_j ≤ P_i (j ≤ i−2),
    same_day는 Q_j < P_i (j ≤ i−3)이라 첫 평가 사건이 31번째와 32번째. y가 없는 사건은 학습에서 빠진다."""
    y, z, P, Q = oos_arrays(60, span=20)
    first = lambda yy, rule: int(np.flatnonzero(~np.isnan(events.oos_predict(yy, z, P, Q, rule)[0]))[0])  # noqa: E731
    assert first(y, "next_day") == 31 and first(y, "same_day") == 32
    yh = events.oos_predict(y, z, P, Q, "next_day")[0]
    b, a = np.polyfit(z[:30], y[:30], 1)                      # i = 31: j = 0..29 (j = 29는 Q = P_31, 포함)
    assert np.isclose(yh[31], a + b * z[31])
    b, a = np.polyfit(z[:30], y[:30], 1)
    assert np.isclose(events.oos_predict(y, z, P, Q, "same_day")[0][32], a + b * z[32])   # i = 32: j = 0..29
    hole = y.copy()
    hole[0] = np.nan
    assert first(hole, "next_day") == 32 and first(hole, "same_day") == 33


def test_oos_min_events():
    """학습 30개 미만이면 평가하지 않고, 평가 사건이 30개 미만이면 조합이 None이다. 학습 z가 모두 같으면 평가하지 않는다."""
    assert events.oos_cell(*oos_arrays(30), "next_day") is None    # 평가 0개
    assert events.oos_cell(*oos_arrays(59), "next_day") is None    # 평가 29개
    got = events.oos_cell(*oos_arrays(60), "next_day")
    assert got["n"] == 30 and set(got) == set(OOS_KEYS)
    y, z, P, Q = oos_arrays(80)
    assert events.oos_cell(y, np.ones(80), P, Q, "next_day") is None


def test_oos_sign_zero():
    """sign은 실제 변화 y가 정확히 0인 평가 사건을 뺀다(0을 틀림이나 맞음으로 세지 않는다). 평가 사건 30개 중 10개를
    y = 0으로 만들고, 사건마다 polyfit 예측을 for 반복문으로 구해 수작업으로 계산한 값과 비교한다."""
    y, z, P, Q = oos_arrays(60)
    y[30:40] = 0.0
    hits, used = 0, 0
    for i in range(30, 60):
        b, a = np.polyfit(z[:i], y[:i], 1)              # span = 5라 이전 사건 전부가 학습
        h = a + b * z[i]
        if y[i] != 0 and h != 0:
            used += 1
            hits += (y[i] > 0) == (h > 0)
    assert used == 20 and 0 < hits < used                  # 0인 10개는 빠지고, 나머지에 맞음과 틀림이 섞여 있다
    got = events.oos_cell(y, z, P, Q, "next_day")["sign"]
    assert abs(got - round(hits / used, 6)) < 1e-9, (got, hits, used)


def ref_oos(obs, s, days, z, k, rule):
    """for 반복문과 np.polyfit으로 따로 계산한 표본 외 검증 한 조합(없으면 None). events의 새 함수를 쓰지 않는다."""
    dates = sorted(obs)
    y = changes(obs, events.kind(s), days, k, rule)
    pre, post = [], []
    for d in days:
        w = window(dates, d, k, rule)
        pre.append(dates[w[0]] if w else None)
        post.append(dates[w[1]] if w else None)
    rows = []
    for i in range(len(days)):
        if np.isnan(y[i]):
            continue
        tr = [j for j in range(i) if not np.isnan(y[j]) and (post[j] <= pre[i] if rule == "next_day" else post[j] < pre[i])]
        if len(tr) < 30:
            continue
        b, a = np.polyfit(z[tr], y[tr], 1)
        res = y[tr] - a - b * z[tr]
        zb = z[tr].mean()
        sd = math.sqrt((res ** 2).sum() / (len(tr) - 2) * (1 + 1 / len(tr) + (z[i] - zb) ** 2 / ((z[tr] - zb) ** 2).sum()))
        rows.append((y[i], a + b * z[i], sd))
    if len(rows) < 30:
        return None
    n = len(rows)
    f = np.array([y * y - ((y - h) ** 2 - h * h) for y, h, _ in rows])
    both = [(y > 0) == (h > 0) for y, h, _ in rows if y != 0 and h != 0]
    return {"n": n, "ratio": math.sqrt(sum((y - h) ** 2 for y, h, _ in rows) / sum(y * y for y, _, _ in rows)),
            "cw": f.mean() / (f.std(ddof=1) / math.sqrt(n)), "sign": sum(both) / len(both) if both else None,
            "cover68": sum(abs(y - h) <= sd for y, h, sd in rows) / n,
            "cover90": sum(abs(y - h) <= 1.645 * sd for y, h, sd in rows) / n}


def test_oos_reference():
    """checks의 표본 외 검증 조합 = 독립 참조(for 반복문 + polyfit): 두 윈도우 규칙 × 결과변수 12개 × 시계 5개, 모든 지표."""
    for rule in RULES:
        raw = synth_type("size", rule, noise=0.3, seed=21)
        ev = events.select(raw["ev"], "2000-01-01", [])
        days, z = list(ev), np.array(list(ev.values()))
        oos = events.checks(raw, ev, rule, 1.0, "2014-12")[0]
        assert list(oos) == OUTCOMES
        for s in OUTCOMES:
            assert list(oos[s]) == OOS_KEYS and all(len(v) == len(HORIZONS) for v in oos[s].values())
            for ki, k in enumerate(HORIZONS):
                want = ref_oos(raw[s], s, days, z, k, rule)
                assert want is not None, (rule, s, k)
                for m in OOS_KEYS:
                    got = oos[s][m][ki]
                    assert (got == want[m]) if m == "n" else (got is None) == (want[m] is None) and (
                        got is None or abs(got - want[m]) < 2e-6), (rule, s, k, m, got, want[m])
        r = oos["kr_fx_d"]                                      # 심은 반응(2.0 × 크기)이 있으면 예측이 무변화 예측보다 낫다
        assert r["ratio"][0] < 0.5 and r["cw"][0] > 1.645 and r["sign"][0] > 0.8 and 0.55 < r["cover68"][0] < 0.8, r


def synth_stab(before, after, noise, seed, split="2014-12"):
    """합성 {"ev": 크기 ~ N(0, 1), OUTCOMES}: next_day post_1의 변화 = 기울기 × 크기(split 달 전 before, 이후 after) + noise·N(0, 1)."""
    rng = np.random.default_rng(seed)
    cal = np.array([d for d in pd.bdate_range("2000-01-03", "2024-12-31").strftime("%Y-%m-%d") if rng.random() > 0.03])
    z = rng.normal(0, 1, len(ANN))
    slope = np.where([d[:7] >= split for d in ANN], after, before)
    dx = noise * rng.standard_normal(len(cal) + 1)
    np.add.at(dx, np.searchsorted(cal, ANN, side="right"), slope * z)
    return dict({"ev": dict(zip(ANN, z.tolist()))}, **{s: dict(zip(cal.tolist(), series(s, dx[:-1]).tolist())) for s in OUTCOMES})


def test_stability():
    """앞·뒤 기간의 기울기를 다르게 심으면 before·after가 기울기 × c, diff = after − before, 사건 수는 기간별로 센다.
    잡음이 있으면 SE는 수작업으로 계산한 상호작용 회귀의 HC1, before·after는 기간별 따로 회귀한 기울기 × c."""
    split, c = "2014-12", 0.5
    raw = synth_stab(2.0, -1.0, 0.0, 30)
    ev = events.select(raw["ev"], "2000-01-01", [])
    days = list(ev)
    late = np.array([d[:7] >= split for d in days])
    st = events.checks(raw, ev, "next_day", c, split)[1]
    for s in OUTCOMES:
        assert list(st[s]) == STAB_KEYS
        for ki, k in enumerate(HORIZONS):
            ok = ~np.isnan(changes(raw[s], events.kind(s), days, k))
            assert st[s]["n_before"][ki] == (ok & ~late).sum() and st[s]["n_after"][ki] == (ok & late).sum(), (s, k)
            assert abs(st[s]["before"][ki] - 1.0) < 1e-5 and abs(st[s]["after"][ki] + 0.5) < 1e-5, (s, k, st[s])
            assert abs(st[s]["diff"][ki] - (st[s]["after"][ki] - st[s]["before"][ki])) < 2e-6 and st[s]["se"][ki] < 1e-5
    assert (late.sum(), (~late).sum()) == (sum(d[:7] >= split for d in ANN), sum(d[:7] < split for d in ANN)) and late.sum() > 50
    c = -0.7                                                    # 음수 c: se는 |c| 배, 부호는 기울기 쪽
    raw = synth_stab(2.0, -1.0, 0.5, 31)
    ev = events.select(raw["ev"], "2000-01-01", [])
    z = np.array(list(ev.values()))
    st = events.checks(raw, ev, "next_day", c, split)[1]
    for s in ("kr_fx_d", "kr_rate10_d", "kr_fflow_d"):
        for ki, k in enumerate(HORIZONS):
            y = changes(raw[s], events.kind(s), days, k)
            ok = ~np.isnan(y)
            d = late[ok].astype(float)
            X = np.column_stack([np.ones(ok.sum()), z[ok], d, z[ok] * d])
            XtXi = np.linalg.inv(X.T @ X)
            beta = XtXi @ X.T @ y[ok]
            g = X * (y[ok] - X @ beta)[:, None]
            se = math.sqrt((XtXi @ (g.T @ g) @ XtXi)[3, 3] * ok.sum() / (ok.sum() - 4)) * abs(c)
            got = {m: st[s][m][ki] for m in STAB_KEYS}
            assert abs(got["se"] - se) < 2e-6 and abs(got["diff"] - beta[3] * c) < 2e-6, (s, k, got, se)
            assert abs(got["before"] - regress(y[~late], z[~late])[0] * c) < 2e-6, (s, k)
            assert abs(got["after"] - regress(y[late], z[late])[0] * c) < 2e-6, (s, k)
            assert got["se"] > 0.01 and abs(got["before"] - 2.0 * c) < 4 * got["se"] + 0.5, (s, k, got)


def test_stability_min_arm():
    """앞·뒤 기간 사건이 각각 15개 이상일 때만 계산한다: 한쪽이 14개면 그 조합의 모든 값이 None, 15개면 값이 있다."""
    split = "2014-12"
    raw = synth_stab(2.0, -1.0, 0.3, 32)
    ev = events.select(raw["ev"], "2000-01-01", [])
    early, late = [d for d in ev if d[:7] < split], [d for d in ev if d[:7] >= split]
    for keep_early, keep_late, ok in ((len(early), 14, False), (len(early), 15, True), (14, len(late), False), (15, len(late), True)):
        sub = {d: ev[d] for d in early[:keep_early] + late[:keep_late]}
        st = events.checks(raw, sub, "next_day", 1.0, split)[1]["kr_fx_d"]
        assert (st["before"][0] is not None) == ok and (st["n_before"][0] is not None) == ok, (keep_early, keep_late, st)
        assert ok or all(st[m][0] is None for m in STAB_KEYS)
        assert not ok or (st["n_before"][0], st["n_after"][0]) == (keep_early, keep_late)


def test_studies_checks():
    """size이고 available인 유형(us_mp, eu_mp, jp_mp)에만 oos·stability가 있다. 같은 날 유형(jp_mp)에만 note.
    kr_mp·energy(사건 계열 없음)·trade(dummy)·geo(daily)에는 없다. 조합은 주 표본·유형의 윈도우 규칙·충격 단위로 계산된다."""
    rng = np.random.default_rng(40)
    rand = lambda: dict(zip(ANN, rng.normal(0, 3, len(ANN)).tolist()))  # noqa: E731
    raw = dict(synth_daily(noise=0.3), ev_eu_mp=rand(), ev_jp_mp=rand(), ev_trade={d: 1.0 for d in ANN},
               ev_geo=synth_type("daily", "same_day", seed=3)["ev"])
    a = eventdata(None, studies, raw, SPEC2, KAPPA_D)["types"]
    ex = SPEC2["instrument_exclude"]
    for t, sid, c, rule in (("us_mp", INSTRUMENT, 0.25 / KAPPA_D, "next_day"), ("eu_mp", "ev_eu_mp", 0.10, "next_day"),
                            ("jp_mp", "ev_jp_mp", 0.10, "same_day")):
        o, st = a[t]["oos"], a[t]["stability"]
        assert list(o) == ["min_train", "note", "cells"] and o["min_train"] == events.MIN_EVENTS == 30
        assert o["note"] == (events.SAME_DAY_NOTE if rule == "same_day" else None), t
        assert list(o["cells"]) == OUTCOMES and list(st) == ["cut", "cells"] and st["cut"] == "2014-12" and list(st["cells"]) == OUTCOMES
        assert all(list(o["cells"][s]) == OOS_KEYS and list(st["cells"][s]) == STAB_KEYS for s in OUTCOMES)
        assert all(len(v) == 5 for s in OUTCOMES for v in list(o["cells"][s].values()) + list(st["cells"][s].values()))
        ev = events.select(raw[sid], "2000-01-01", ex)
        assert (o["cells"], st["cells"]) == events.checks(raw, ev, rule, c, "2014-12"), t
        days, z = list(ev), np.array(list(ev.values()))
        late = np.array([d[:7] >= "2014-12" for d in days])
        y = changes(raw["kr_fx_d"], "log", days, 1, rule)
        assert abs(st["cells"]["kr_fx_d"]["before"][0] - regress(y[~late], z[~late])[0] * c) < 2e-6, t   # c = 충격 1단위
    assert a["jp_mp"]["oos"]["note"].startswith("충격 크기를 결과와 같은 날에")
    for t in ("kr_mp", "energy"):
        assert a[t]["available"] is False and "oos" not in a[t] and "stability" not in a[t], t
    for t in ("trade", "geo"):
        assert a[t]["available"] and "oos" not in a[t] and "stability" not in a[t], t
    assert list(a["us_mp"])[-3:] == ["oos", "stability", "variants"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
