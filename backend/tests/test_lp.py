"""월간 국소투영(lp.py) 점검 (네트워크·실제 DB 없음).

실행: cd backend && .venv/bin/python tests/test_lp.py
"""
import json
import os
import sys
import warnings
from statistics import NormalDist

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import lp  # noqa: E402
from kecho.lp import PRE, TABLE, band, block, estimate, monthly_mean, monthly_sum, pretrend  # noqa: E402
from kecho.model import SPEC  # noqa: E402

EX = SPEC["instrument_exclude"]
KAPPA_D = 0.1


def axis(start, n):
    return pd.period_range(start, periods=n, freq="M")


def lagged(a, j):
    return np.r_[np.zeros(j), a[:len(a) - j]]


def ref(y, s, h, idx, exclude=(), extra=(), pre=False):
    """estimate의 독립 계산(lp를 부르지 않는다): 설계행렬을 행마다 쌓고 닫힌 식으로 푼다. HC1 = n/(n−k) 보정. → (기울기, SE, n)
    pre면 y[t−1] − y[t−1−h]를 상수, s[t], 월 더미에만 회귀한다."""
    X, z = [], []
    for t in range(1 + h if pre else 13, len(y) - (0 if pre else h)):
        if any(lo <= str(idx[t]) <= hi for lo, hi in exclude):
            continue
        row = [1.0, s[t]]
        for j in range(1, 1 if pre else 13):
            row += [y[t - j] - y[t - j - 1], s[t - j]] + [e[t - j] - e[t - j - 1] for e in extra]
        row += [float(idx[t].month == m) for m in range(2, 13)]
        lead = y[t - 1] - y[t - 1 - h] if pre else y[t + h] - y[t - 1]
        if not np.isnan(row + [lead]).any():
            X.append(row)
            z.append(lead)
    X, z = np.array(X), np.array(z)
    P = np.linalg.inv(X.T @ X)
    b = P @ X.T @ z
    V = P @ (X.T * (z - X @ b) ** 2) @ X @ P * len(z) / (len(z) - X.shape[1])
    return b[1], np.sqrt(V[1, 1]), len(z)


def test_known_answer():
    """잡음 없는 합성 데이터: Δy[t] = b·s[t] + Σ g_j·Δy[t−j] + Σ d_j·s[t−j] + 월 효과. 충격은 달마다 독립이다.
    h = 0은 식 그대로라 정확히, 그 밖의 h는 미래 충격이 잡음이 되므로 긴 표본에서 참(충격 펄스의 누적 반응)에 가깝다."""
    T, b0, g, d = 6000, 1.0, {1: 0.3, 2: -0.1}, {0: 1.0, 1: 0.5, 3: -0.4}
    idx = axis("1500-01", T)
    season = np.linspace(-1, 1, 12)[idx.month.to_numpy() - 1]
    s = np.random.default_rng(1).standard_normal(T)
    dy = np.zeros(T)
    for t in range(T):
        dy[t] = season[t] + sum(d.get(j, 0) * s[t - j] for j in range(0, 13) if t >= j) \
            + sum(gj * dy[t - j] for j, gj in g.items() if t >= j)
    y = np.cumsum(dy)
    psi = np.zeros(13)                                   # 충격 1단위 펄스에 대한 Δy의 반응
    for m in range(13):
        psi[m] = d.get(m, 0) + sum(gj * psi[m - j] for j, gj in g.items() if m >= j)
    warnings.simplefilter("ignore")   # 잡음이 없으면 Δy 시차가 s 시차의 조합이라 설계가 특이하다(pinv가 기울기를 정한다)
    b, se, n, lo, hi = estimate(y, s, 0, idx)
    assert abs(b - psi[0]) < 1e-8 and n == T - 13 and se < 1e-6, (b, se, n)
    for h in (1, 3, 6, 12):
        b = estimate(y, s, h, idx)[0]
        assert abs(b - psi[:h + 1].sum()) < 0.15, (h, b, psi[:h + 1].sum())
    c = 10.0                                             # 표시 단위: 기울기와 SE에 c를 곱한다
    got, raw = band(y, s, c, idx, []), [estimate(y, s, h, idx) for h in lp.HORIZONS]
    assert got["mean"] == [round(c * x[0], 6) for x in raw] and got["se"] == [round(c * x[1], 6) for x in raw]
    assert got["n"] == [x[2] for x in raw] and len(got["mean"]) == 13 and len(got["pre_t"]) == len(PRE)
    neg = band(y, s, -c, idx, [])                        # c < 0이어도 lo ≤ hi, SE는 양수
    assert all(a <= b_ for a, b_ in zip(neg["lo"], neg["hi"])) and neg["se"] == got["se"]
    warnings.simplefilter("default")


def test_monthly():
    """달별 합: 사건 없는 달 0, 마지막 사건 달 뒤 NaN. 일별 → 월평균: 마지막 달은 뺀다."""
    idx = axis("2019-12", 8)
    s = monthly_sum({"2020-01-05": 1.0, "2020-01-20": 2.0, "2020-04-01": 5.0, "1999-01-01": 9.0}, idx)
    assert s[:5].tolist() == [0, 3, 0, 0, 5] and np.isnan(s[5:]).all()
    m = monthly_mean({"2020-01-01": 1.0, "2020-01-03": 3.0, "2020-02-10": 10.0, "2020-03-05": 7.0}, axis("2019-12", 5))
    assert np.isnan(m[0]) and m[1] == 2.0 and m[2] == 10.0 and np.isnan(m[3:]).all()   # 03월은 마지막 달


def noisy(T=150, seed=0, sparse=3):
    idx = axis("2000-01", T)
    rng = np.random.default_rng(seed)
    s = np.where(rng.random(T) < 1 / sparse, rng.standard_normal(T), 0.0)
    y = np.cumsum(rng.standard_normal(T) + 0.5 * s)
    return y, s, idx


def test_exclude():
    """충격 달이 제외 구간 안인 행이 빠진다."""
    y, s, idx = noisy()
    n0 = estimate(y, s, 2, idx)[2]
    assert estimate(y, s, 2, idx, [["2005-03", "2005-05"]])[2] == n0 - 3
    assert estimate(y, s, 2, idx, [["2005-03", "2005-05"], ["2008-01", "2008-01"]])[2] == n0 - 4
    assert estimate(y, s, 2, idx, [["2005-03", "2005-03"]])[2] == n0 - 1      # 양끝 포함
    assert pretrend(y, s, 3, idx, EX) != pretrend(y, s, 3, idx)
    for ex, extra in (([], ()), ([["2005-03", "2005-05"]], ()), ([], (y[::-1].copy(),))):   # 독립 설계행렬 OLS와 같다(HC1, extra는 Δ의 시차 12개)
        got, want = estimate(y, s, 2, idx, ex, extra=extra), ref(y, s, 2, idx, ex, extra)
        assert np.allclose(got[:2], want[:2], atol=1e-8) and got[2] == want[2], (ex, extra)
    ex, s2 = [["2005-03", "2005-05"]], s.copy()                                 # 제외 구간 안의 큰 충격은 사전 추세에도 안 들어간다
    s2[[str(p) in ("2005-03", "2005-04", "2005-05") for p in idx]] = 50.0
    want = [ref(y, s2, k, idx, ex, pre=True)[0] / ref(y, s2, k, idx, ex, pre=True)[1] for k in PRE]
    assert np.allclose(band(y, s2, 1.0, idx, ex)["pre_t"], want, atol=2e-6) and abs(pretrend(y, s2, 3, idx, ex) - want[1]) < 1e-8


def test_leave_one_out():
    """하나씩 제외 lo·hi = 그 달을 빼고 그대로 다시 추정한 기울기의 최솟값·최댓값."""
    y, s, idx = noisy(T=120, seed=3)
    for ex, extra in (([], ()), ([["2004-01", "2004-06"]], ()), ([], (y[::-1].copy(),))):
        for h in (0, 4):
            b, se, n, lo, hi = estimate(y, s, h, idx, ex, extra=extra)
            brute = []
            for p, x in zip(idx, s):
                if x != 0:
                    r = estimate(y, s, h, idx, ex + [[str(p), str(p)]], extra=extra)
                    if r[2] == n - 1:                                       # 회귀에 들어 있던 행만
                        brute.append(r[0])
            assert len(brute) > 10 and abs(lo - min(brute)) < 1e-9 and abs(hi - max(brute)) < 1e-9, (ex, h)
            assert lo <= b <= hi


def test_pretrend():
    """충격 전에 이미 움직인 데이터는 t가 크고, 독립이면 작다."""
    rng = np.random.default_rng(5)
    T = 400
    idx = axis("2000-01", T)
    s = rng.standard_normal(T)
    u = rng.standard_normal(T)
    u[:-1] += 0.8 * s[1:]                                # y[t−1]의 변화가 s[t]를 따라간다
    assert pretrend(np.cumsum(u), s, 1, idx) > 5
    assert pretrend(np.cumsum(rng.standard_normal(T)), s, 1, idx) < 2.5


def synth_lp(T=276, seed=0):
    """block 입력 (raw, mon): 월간 시리즈 2000-01부터 T개월, 일별 금리 두 개, 사건 계열 둘(ev_energy, ev_us_mp)."""
    rng = np.random.default_rng(seed)
    ms = [str(p) for p in axis("2000-01", T)]
    walk = lambda sd: np.cumsum(sd * rng.standard_normal(T))   # noqa: E731
    mon = {s: dict(zip(ms, (100 * np.exp(walk(0.01))).tolist())) for s in ("kr_impp", "kr_impp_oil", "kr_tot", "kr_cpi")}
    for s in ("kr_rate", "us_rate", "kr_loan_hh", "kr_loan_firm"):
        mon[s] = dict(zip(ms, (3 + walk(0.1)).tolist()))
    mon["us_mps"] = dict(zip(ms, np.where(rng.random(T) < 0.6, rng.standard_normal(T) * 0.05, 0.0).tolist()))
    mon["us_mps_kappa"] = {"2010-06": 0.3, "2022-12": 0.08}   # 환산은 가장 최근 값(0.08)을 쓴다
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2000-01-03", ms[-1] + "-28")]
    raw = {"kr_corp_aa_d": dict(zip(days, (4 + np.cumsum(0.01 * rng.standard_normal(len(days)))).tolist())),
           "kr_rate3_d": dict(zip(days, (3 + np.cumsum(0.01 * rng.standard_normal(len(days)))).tolist())),
           "ev_energy": {d: float(x) for d, x in zip(days[::40], rng.standard_normal(len(days[::40])) * 3)},
           "ev_us_mp": {d: float(x) for d, x in zip(days[::30], rng.standard_normal(len(days[::30])) * 0.05)}}
    return raw, mon


RAW, MON = synth_lp()
BLOCK = block(RAW, MON, SPEC, KAPPA_D)


def test_block():
    b = BLOCK
    json.dumps(b, allow_nan=False)                                          # NaN 없음
    assert (b["horizons"], b["table"], b["lags"], b["pre"], b["mde_factor"]) == (list(range(13)), [0, 1, 3, 6, 12], 12, [1, 3, 6], 2.8)
    assert list(b["groups"]) == ["shock", "market", "household", "firm", "government", "people"]
    assert b["groups"]["household"] == {"label": "가계", "note": ""} and b["groups"]["shock"]["label"] == "충격 확인"
    assert list(b["outcomes"]) == ["kr_impp_oil", "us_rate", "kr_impp", "kr_cpi", "kr_tot", "kr_rate", "kr_loan_hh",
                                   "kr_loan_firm", "kr_spread_aa", "kr_ccsi", "kr_cons", "kr_bsi", "kr_exp", "kr_base", "kr_fxres",
                                   "kr_emp", "kr_unemp"]
    assert b["outcomes"]["kr_cpi"]["unit"] == "percent" and b["outcomes"]["kr_loan_hh"]["unit"] == "percentage points"
    assert b["outcomes"]["kr_spread_aa"]["group"] == "firm" and b["outcomes"]["us_rate"]["group"] == "shock"
    assert {s: o["group"] for s, o in b["outcomes"].items() if s != "us_rate" and s != "kr_impp_oil"} == {   # 새 분류
        "kr_impp": "firm", "kr_cpi": "people", "kr_tot": "firm", "kr_rate": "market", "kr_loan_hh": "household", "kr_loan_firm": "firm",
        "kr_spread_aa": "firm", "kr_ccsi": "household", "kr_cons": "household", "kr_bsi": "firm", "kr_exp": "firm", "kr_base": "government",
        "kr_fxres": "government", "kr_emp": "people", "kr_unemp": "people"}
    assert [b["outcomes"][s]["unit"] for s in ("kr_ccsi", "kr_bsi", "kr_exp", "kr_fxres", "kr_cons", "kr_base", "kr_emp", "kr_unemp")] == [
        "points", "points", "percent", "percent", "percent", "percentage points", "percentage points", "percentage points"]
    assert all(o["note"] for o in b["outcomes"].values())
    assert list(b["types"]) == ["energy", "us_mp"]
    for t, outs, cells, crit in (("energy", ["kr_impp_oil", "kr_impp", "kr_cpi", "kr_tot"], 15, 2.935),
                                 ("us_mp", ["us_rate", "kr_rate", "kr_loan_hh", "kr_loan_firm", "kr_spread_aa"], 20, 3.023)):
        e = b["types"][t]
        assert e["available"] and list(e["main"]) == outs == list(e["all"]) and e["target"] == outs[0]
        assert e["cells"] == cells == (len(outs) - 1) * len(TABLE) and round(e["crit"], 3) == crit
        assert e["exclude"] == EX and len(e["limits"]) == 5 and e["limits"][1].startswith("월간 데이터는")
        for bd, npre in ((e["main"], 3), (e["all"], 3), *((v["main"], 0 if v["id"] == "ctrl" else 3) for v in e["variants"])):
            for r in bd.values():
                assert [len(r[k]) for k in ("mean", "se", "mde", "n", "lo", "hi", "pre_t")] == [13] * 6 + [npre]
                assert np.allclose(r["mde"], 2.8 * np.array(r["se"]), atol=2e-6)
                assert all(l <= m + 1e-9 <= h for l, m, h in zip(r["lo"], r["mean"], r["hi"]))
    en, us = b["types"]["energy"], b["types"]["us_mp"]
    assert en["unit"] == "유가 선물을 10% 올리는 OPEC 발표가 있은 달" and us["unit"] == "미국 2년물 금리를 25bp 올리는 통화정책 서프라이즈가 있은 달"
    assert [v["id"] for v in en["variants"]] == ["ctrl"] and [v["id"] for v in us["variants"]] == ["raw"]
    assert en["variants"][0]["shock"] == en["shock"] and us["variants"][0]["shock"]["series"] == "ev_us_mp"
    ctrl = en["variants"][0]["main"]                                        # ctrl: 충격 확인 변수 행과 사전 추세 없음, 통제가 들어가 값이 달라진다
    assert list(ctrl) == ["kr_impp", "kr_cpi", "kr_tot"] and all(r["pre_t"] == [] for r in ctrl.values()) and ctrl["kr_cpi"]["mean"] != en["main"]["kr_cpi"]["mean"]
    sh = en["shock"]
    assert sh["series"] == "ev_energy" and sh["start"] == "2000-01" and sh["end"] == max(RAW["ev_energy"])[:7]
    assert sh["nonzero"] == sum(1 for p in {d[:7] for d in RAW["ev_energy"]} if not any(lo <= p <= hi for lo, hi in EX))
    assert us["shock"]["end"] == "2022-12" and 0 < us["shock"]["sd"]
    c = SPEC["shock_size"] / MON["us_mps_kappa"]["2022-12"]                  # us_mp의 표시 단위
    y, s = lp.series("kr_loan_hh", RAW, MON, lp.axis(*MON.values(), RAW["kr_corp_aa_d"])), MON["us_mps"]
    idx = lp.axis(*MON.values(), RAW["kr_corp_aa_d"])
    assert us["main"]["kr_loan_hh"]["mean"] == band(y, lp.monthly_obs(s, idx), c, idx, EX)["mean"]
    # 아래는 lp를 다시 부르지 않는 독립 계산이다(합성 데이터는 빈 달이 없다)
    month, ex_in = [str(p) for p in idx], lambda m, ex: any(lo <= m <= hi for lo, hi in ex)   # noqa: E731
    msum = lambda ev: np.array([sum(x for d, x in ev.items() if d[:7] == m) if m <= max(ev)[:7] else np.nan for m in month])   # noqa: E731
    col = lambda sid, log=False: 100 * np.log([MON[sid][m] for m in month]) if log else np.array([MON[sid][m] for m in month])   # noqa: E731
    close = lambda got, want: np.allclose(got, want, atol=2e-6)   # noqa: E731
    means = lambda y_, s_, c_, ex, extra=(): [ref(y_, s_, h, idx, ex, extra)[0] * c_ for h in range(13)]   # noqa: E731
    s_en, s_mp, s_raw, c_en, c_raw = msum(RAW["ev_energy"]), col("us_mps"), msum(RAW["ev_us_mp"]), 10.0, SPEC["shock_size"] / KAPPA_D
    cpi, oil, loan, rate = col("kr_cpi", True), col("kr_impp_oil", True), col("kr_loan_hh"), col("us_rate")
    assert np.allclose(lp.series("kr_cpi", RAW, MON, idx), cpi) and np.allclose(lp.series("kr_loan_hh", RAW, MON, idx), loan)   # 로그는 100·ln
    d = pd.Series(RAW["kr_corp_aa_d"]) - pd.Series(RAW["kr_rate3_d"])        # 스프레드 = 회사채 − 국고채의 월평균, 마지막 달은 뺀다
    mm = d.groupby(lambda x: x[:7]).mean().iloc[:-1]
    assert np.allclose(lp.series(lp.SPREAD, RAW, MON, idx), [mm.get(m, np.nan) for m in month], equal_nan=True)
    for blk, s_, c_ in ((en, s_en, c_en), (us, s_mp, c), (us["variants"][0], s_raw, c_raw)):   # 충격 sd = 제외 구간 밖 값의 sd(ddof 1) / |c|
        v = [x for x, m in zip(s_, month) if not np.isnan(x) and not ex_in(m, EX)]
        assert abs(blk["shock"]["sd"] - np.std(v, ddof=1) / abs(c_)) < 1e-6, blk["shock"]["series"]
    assert close(en["main"]["kr_cpi"]["mean"], means(cpi, s_en, c_en, EX)) and close(us["main"]["kr_loan_hh"]["mean"], means(loan, s_mp, c, EX))
    en_all, us_all = en["all"]["kr_cpi"], us["all"]["kr_loan_hh"]            # all: energy는 제외 없음, us_mp는 2020-03~12만 제외
    assert close(en_all["mean"], means(cpi, s_en, c_en, [])) and en_all["n"][0] == ref(cpi, s_en, 0, idx)[2] > en["main"]["kr_cpi"]["n"][0]
    assert close(us_all["mean"], means(loan, s_mp, c, SPEC["with_crisis_exclude"])) and us_all["n"] == [ref(loan, s_mp, h, idx, SPEC["with_crisis_exclude"])[2] for h in range(13)]
    assert us["main"]["kr_loan_hh"]["n"][0] < us_all["n"][0] < ref(loan, s_mp, 0, idx)[2]
    assert close(en["main"]["kr_cpi"]["pre_t"], [(lambda r: r[0] / r[1])(ref(cpi, s_en, k, idx, EX, pre=True)) for k in PRE])
    assert close(ctrl["kr_cpi"]["mean"], means(cpi, s_en, c_en, EX, [oil])) and close(ctrl["kr_tot"]["mean"], means(col("kr_tot", True), s_en, c_en, EX, [oil]))   # 통제 = Δ원유의 12개월 시차
    raw = us["variants"][0]["main"]                                          # raw는 일별과 같은 환산(shock_size / kappa_d)이고 target 행과 pre_t를 수록한다
    assert list(raw) == list(us["main"]) and close(raw["us_rate"]["mean"], means(rate, s_raw, c_raw, EX)) and len(raw["us_rate"]["pre_t"]) == 3


def test_unavailable():
    """시리즈가 없으면 그 유형만 available false와 reason(빌드는 계속), 비교에 필요한 계열만 없으면 그 비교만 빠진다."""
    mon = {k: v for k, v in MON.items() if k != "kr_loan_firm"}
    raw = {k: v for k, v in RAW.items() if k != "ev_energy"}
    b = block(raw, mon, SPEC, KAPPA_D)["types"]
    assert b["energy"]["available"] is False and "ev_energy" in b["energy"]["reason"] and b["energy"]["label"]
    assert b["us_mp"]["available"] is False and "kr_loan_firm" in b["us_mp"]["reason"] and "main" not in b["us_mp"]
    assert list(b["energy"]) == ["available", "label", "reason"]
    only = block({k: v for k, v in RAW.items() if k != "ev_us_mp"}, MON, SPEC, KAPPA_D)["types"]["us_mp"]
    assert only["available"] and only["variants"] == [] and only["main"] == BLOCK["types"]["us_mp"]["main"]
    assert block(RAW, MON, SPEC, None)["types"]["us_mp"]["variants"] == []                   # 일별 kappa가 없어도 주 결과는 나온다
    spread = {k: v for k, v in RAW.items() if k != "kr_rate3_d"}
    assert "kr_spread_aa" in block(spread, MON, SPEC, KAPPA_D)["types"]["us_mp"]["reason"]


def test_agents():
    """경제주체 지표 가족: 유형의 결과변수에 없는 AGENTS 가운데 원자료가 있는 것만, 조합 수·crit는 이 가족의 조합으로 따로 센다.
    시리즈가 없으면 그 지표만 빠지고, 기존 숫자(main·all·variants·cells·crit)는 가족을 더해도 그대로다."""
    assert "agents" not in BLOCK["types"]["energy"]                           # 기본 합성 데이터: kr_cpi는 energy의 결과변수라 겹친다
    base = BLOCK["types"]["us_mp"]["agents"]
    assert list(base) == ["cells", "crit", "main", "note"] and list(base["main"]) == ["kr_cpi"] and base["cells"] == len(TABLE)
    assert base["note"].startswith("유형마다 미리 정한 전달 경로가 아니라") and "다음 달 값" in base["note"]
    idx = lp.axis(*MON.values(), RAW["kr_corp_aa_d"])                        # 독립 계산: 주 표본, us_mp의 환산
    c = SPEC["shock_size"] / MON["us_mps_kappa"]["2022-12"]
    got = band(lp.series("kr_cpi", RAW, MON, idx), lp.monthly_obs(MON["us_mps"], idx), c, idx, EX)
    assert base["main"]["kr_cpi"] == got
    rng = np.random.default_rng(7)
    ms = list(MON["kr_cpi"])
    walk = lambda sd: np.cumsum(sd * rng.standard_normal(len(ms)))   # noqa: E731
    extra = {"kr_ccsi": 100 + walk(1.0), "kr_exp": 1e6 * np.exp(walk(0.01)), "kr_unemp": 3 + walk(0.05)}
    mon = dict(MON, **{s: dict(zip(ms, x.tolist())) for s, x in extra.items()})
    more = block(RAW, mon, SPEC, KAPPA_D)["types"]
    for t in ("energy", "us_mp"):
        for k in ("cells", "crit", "main", "all", "variants", "shock", "limits"):   # 가족을 더해도 기존 숫자 그대로
            assert more[t][k] == BLOCK["types"][t][k], (t, k)
    en, us = more["energy"]["agents"], more["us_mp"]["agents"]
    assert list(en["main"]) == ["kr_ccsi", "kr_exp", "kr_unemp"]               # kr_cpi는 energy의 결과변수
    assert list(us["main"]) == ["kr_ccsi", "kr_exp", "kr_cpi", "kr_unemp"]     # AGENTS 순서, 원자료가 없는 것은 뺀다
    for a, n in ((en, 3), (us, 4)):
        assert a["cells"] == n * len(TABLE) and a["crit"] == round(NormalDist().inv_cdf(1 - 0.025 / a["cells"]), 6)
        assert all(len(r["mean"]) == 13 and len(r["pre_t"]) == len(PRE) for r in a["main"].values())
    assert us["main"]["kr_cpi"] == base["main"]["kr_cpi"]                      # 다른 지표가 있어도 한 지표의 숫자는 같다
    less = block(RAW, {k: v for k, v in mon.items() if k != "kr_ccsi"}, SPEC, KAPPA_D)["types"]["us_mp"]["agents"]
    assert list(less["main"]) == ["kr_exp", "kr_cpi", "kr_unemp"] and less["cells"] == 3 * len(TABLE)   # 그 지표만 빠진다
    assert all(less["main"][s] == us["main"][s] for s in less["main"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
