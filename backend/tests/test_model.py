"""패널·VAR·외부 도구 식별·아티팩트 점검 (네트워크·실제 DB·실제 xlsx 없음).

실행: cd backend && .venv/bin/python tests/test_model.py
"""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import warnings

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import big, bvar, echo, embed, events, lp, model  # noqa: E402
from kecho.ingest import SCHEMA, store  # noqa: E402
from kecho.model import (SPEC, bands, baseline, bootstrap, build, dummies, dumps, first_stage, fit,  # noqa: E402
                        irf, rebuild, resample, response, simulate)
from kecho.panel import panel  # noqa: E402
from test_events import ANN, synth_daily  # noqa: E402

# 마일스톤 6(사건 연구) 이전 코드가 synth_db()로 만든 아티팩트의 월간 부분(version·schema 밖 전부) sha256.
# 월간 모형을 일부러 바꾸면 이 값도 다시 잰다.
# 4단계(BVAR 기준 전망)에서 baseline·validation·spec을 해시 대상에서 뺐다. 아래 값은 4단계 이전 코드(05f2de0)의
# 아티팩트를 이 범위로 잰 것이고, 4단계 코드의 값과 같았다(충격 반응·식별 등 나머지 월간 부분은 그대로).
# 정규화 방법 문장의 "창"을 "윈도우"로 바꾸면서 다시 쟀다. 그 문장만 되돌리면 그전 값(c657d6ef…a448c)과 같다.
MONTHLY_SHA256 = "7747d90ed957bb83900a57a1e2cf774da13a7fc5ed22dd436d84cde48a9ebfb7"


def db():
    con = sqlite3.connect(":memory:")
    con.execute(SCHEMA)
    return con


def raises(fn, *args):
    """ValueError 메시지를 돌려준다. 예외가 없으면 실패."""
    try:
        fn(*args)
    except ValueError as e:
        return str(e)
    raise AssertionError("ValueError가 나야 한다")


def months(start, n):
    return [str(p) for p in pd.period_range(start, periods=n, freq="M")]


def synth_db(strength=1.0):
    """SPEC 변수 8개, 2000-01~2024-12, vintage 2025-01-01. us_cpi 2010-05는 비워 둔다.
    도구 us_mps = strength·(us_rate 충격) + 잡음, 3달에 1번 0, 2000-01~2022-12에만 있다(끝 24개월 없음).
    kappa us_mps_kappa = 0.08 (2022-12). 사건 연구 데이터는 test_events.synth_daily(noise=0.3)(일별 kappa ev_us_mp_kappa = 0.1)."""
    rng = np.random.default_rng(0)
    T = 300
    e = rng.standard_normal((T, 8))
    y = np.zeros((T, 8))
    for t in range(1, T):
        y[t] = 0.8 * y[t - 1] + e[t]
    con = db()
    for i, v in enumerate(SPEC["variables"]):
        x = 3 + y[:, i] / 10 if v.endswith("_rate") else 100 * np.exp(y[:, i] / 100)
        obs = {p: float(xi) for p, xi in zip(months("2000-01", T), x) if not (v == "us_cpi" and p == "2010-05")}
        store(con, v, obs, "2025-01-01")
    z = strength * e[:, 2] + 0.5 * rng.standard_normal(T)
    z[2::3] = 0.0
    store(con, "us_mps", {p: float(x) for p, x in zip(months("2000-01", 276), z)}, "2025-01-01")
    store(con, "us_mps_kappa", {"2022-12": 0.08}, "2025-01-01")
    for s in ("kr_loan_hh", "kr_loan_firm"):                             # 월간 국소투영의 us_mp 유형이 available이 되게
        store(con, s, {p: float(x) for p, x in zip(months("2000-01", T), 3 + rng.standard_normal(T).cumsum() / 10)}, "2025-01-01")
    for s, o in synth_daily(noise=0.3).items():
        if s not in events.DERIVED:                                      # 파생은 load가 원료에서 만든다
            store(con, s, o, "2025-01-01")
    return con


NO_TEXTS = os.path.join(tempfile.mkdtemp(prefix="kecho_texts_"), "none")   # 없는 텍스트 폴더: 실제 data/texts를 읽지 않는다
os.environ["KECHO_TEXTS"] = NO_TEXTS
ART = build(synth_db())


def no_raw(a):
    """아티팩트 monthly_lp에서 us_mp의 raw 비교(일별 사건 계열·일별 kappa를 쓰는 부분)만 뺀 것."""
    t = a["monthly_lp"]["types"]
    return dict(a["monthly_lp"], types=dict(t, us_mp=dict(t["us_mp"], variants=[v for v in t["us_mp"]["variants"] if v["id"] != "raw"])))


def synth_var(T=3000):
    """당월 영향 B가 하삼각이 아닌 3변수 VAR(1) (a, b, c)와 도구 z = b 구조충격 + 잡음(분산 0.25).
    z는 3달에 1번 0, 끝 20%는 없음(NaN). (데이터, df 행에 맞춘 z, 도구 1단위의 참 IRF (13, 3)).
    도구 1단위의 참 당월 영향 = Cov(u, z)/Var(z) = B[:, 1]·Var(ε_b)/Var(ε_b + 잡음) = 0.8·B[:, 1]."""
    rng = np.random.default_rng(7)
    A = np.array([[0.5, 0.1, 0.0], [0.2, 0.5, 0.1], [-0.1, 0.3, 0.4]])
    B = np.array([[1.0, 0.5, 0.0], [0.4, 0.6, 0.3], [0.2, -0.5, 0.8]])  # b 충격이 a에 당월 0.5: 재귀(a, b, c)로는 0
    eps = rng.standard_normal((T, 3))
    y = np.zeros((T, 3))
    for t in range(1, T):
        y[t] = A @ y[t - 1] + B @ eps[t]
    z = eps[:, 1] + 0.5 * rng.standard_normal(T)
    z[::3] = 0.0
    z[-T // 5:] = np.nan
    unit = np.array([np.linalg.matrix_power(A, h) @ B[:, 1] for h in range(13)]) * 0.8
    return pd.DataFrame(y, index=pd.period_range("1800-01", periods=T, freq="M"), columns=list("abc")), z, unit


SPEC3 = dict(SPEC, variables=["a", "b", "c"], shock="b", boot_reps=200)
KAPPA3 = 0.3  # 합성 사례의 발표 윈도우 통과율. 0.25/0.3·0.8 ≠ 0.25/B[1,1]이라 옛 정규화와 구별된다


def test_synthetic_recovery():
    """계수·충격 행렬·월 효과를 아는 3변수 VAR(1)에서 같은 fit/irf로 정규화 IRF와 월 더미를 복원."""
    rng = np.random.default_rng(42)
    A = np.array([[0.5, 0.1, 0.0], [0.2, 0.5, 0.1], [-0.1, 0.3, 0.4]])
    B = np.array([[1.0, 0.0, 0.0], [0.4, 0.6, 0.0], [0.2, -0.5, 0.8]])  # 하삼각 당월 영향
    season = 3 * np.sin(2 * np.pi * np.arange(12) / 12)                 # 1~12월 효과, 변수 c에만
    T = 3000
    idx = pd.period_range("1800-01", periods=T, freq="M")
    y = np.zeros((T, 3))
    for t in range(1, T):
        y[t] = A @ y[t - 1] + B @ rng.standard_normal(3)
        y[t, 2] += season[idx[t].month - 1]
    df = pd.DataFrame(y, index=idx, columns=["a", "b", "c"])
    spec = dict(SPEC, variables=["a", "b", "c"], shock="b")
    res = fit(df, spec)
    mean, se = irf(res, spec)
    true = np.array([np.linalg.matrix_power(A, h) @ B[:, 1] for h in range(13)]) * 0.25 / B[1, 1]
    assert mean.shape == (13, 3) and abs(mean[0, 1] - 0.25) < 1e-12
    err = np.abs(mean - true).max()
    assert err < 0.02, (err, mean, true)
    assert (se[1:] > 0).all() and se.max() < 0.05, se
    mean2, se2 = irf(res, dict(spec, shock_size=0.5))                  # 정규화는 평균과 SE에 같이 곱한다
    assert np.allclose(mean2, 2 * mean) and np.allclose(se2, 2 * se)
    # 월 더미: c 식의 월별 효과(1월 = 0, 2~12월 = 더미 계수)가 상수 차이를 빼면 참값과 같다
    est = np.r_[0.0, res.coefs_exog[2, 1:]]
    assert np.abs((est - est.mean()) - (season - season.mean())).max() < 0.3, res.coefs_exog[2]
    # 기준 전망 h=0 = 표본 다음 달, 그 달의 더미로 직접 계산한 1기 전망과 같다
    periods, bm = baseline(res, df, spec)[:2]
    assert periods[0] == str(idx[-1] + 1) and len(periods) == 13
    x0 = np.r_[1.0, dummies(pd.period_range(idx[-1] + 1, periods=1, freq="M"))[0]]
    manual = res.coefs_exog @ x0 + sum(res.coefs[i] @ y[-1 - i] for i in range(res.k_ar))
    assert np.allclose(bm[0], manual), (bm[0], manual)


def test_proxy_recovery():
    """비삼각 당월 영향: 도구 식별은 참 IRF(shock_size/kappa × 도구 1단위의 참 영향)를 복원하고,
    재귀 식별은 눈에 띄게 틀린다."""
    df, z, unit = synth_var()
    true = 0.25 / KAPPA3 * unit
    res = fit(df, SPEC3)
    zr = z[res.k_ar:]
    prox = response(res, zr, SPEC3, KAPPA3)
    err = np.abs(prox - true).max()
    assert prox.shape == (13, 3) and err < 0.05, (err, prox, true)
    rec = irf(res, SPEC3)[0]
    assert np.abs(rec - true).max() > 0.15 and abs(rec[0, 0]) < 1e-12   # 재귀는 a 당월 반응을 0으로 묶는다
    assert np.allclose(response(res, zr + 10, SPEC3, KAPPA3), prox)      # 도구 평균은 빼고 계산
    assert np.allclose(response(res, 3 * zr, SPEC3, KAPPA3), prox / 3)   # 도구 단위에 반비례(Cov/Var)
    assert np.allclose(response(res, zr, SPEC3, 2 * KAPPA3), prox / 2)
    assert np.allclose(response(res, zr, dict(SPEC3, shock_size=0.5), KAPPA3), 2 * prox)


def test_first_stage():
    df, z, _ = synth_var()
    res = fit(df, SPEC3)
    zr = z[res.k_ar:]
    ok = ~np.isnan(zr)
    u, x = res.resid[ok, 1], zr[ok]
    fs = first_stage(u, x)
    # 직접 계산: 단순회귀 R² = 상관², F = R²/(1−R²)·(n−2), HC1 = 샌드위치 × n/(n−2)
    n = len(x)
    r2 = np.corrcoef(u, x)[0, 1] ** 2
    X = np.column_stack([np.ones(n), x])
    XtXi = np.linalg.inv(X.T @ X)
    beta = XtXi @ X.T @ u
    e = u - X @ beta
    V = XtXi @ (X.T * e ** 2) @ X @ XtXi * n / (n - 2)
    assert np.isclose(fs["r2"], r2) and np.isclose(fs["F"], r2 / (1 - r2) * (n - 2))
    assert np.isclose(fs["F_robust"], beta[1] ** 2 / V[1, 1]) and not np.isclose(fs["F"], fs["F_robust"])
    assert fs["F_robust"] > 100, fs                                      # 강한 도구
    weak = first_stage(u, np.random.default_rng(1).standard_normal(n))
    assert weak["F_robust"] < 10, weak                                   # 순수 잡음


def test_resample():
    T, L = 103, 20
    u = np.column_stack([np.arange(T) + 100.0, np.ones(T)])             # 평균이 0이 아닌 잔차
    z = np.arange(T, dtype=float)
    z[-5:] = np.nan
    U, Z = resample(u, z, L, 500, np.random.default_rng(0))
    assert U.shape == (500, T, 2) and Z.shape == (500, T)
    pos = np.arange(T) % L                                               # 위치별 중심화 → 블록 내 위치마다 기댓값 0
    assert max(abs(U[:, pos == s, 0].mean()) for s in range(L)) < 3 and np.abs(U[:, :, 1]).max() < 1e-12
    d = U[:, :, 0] - Z                                                   # 쌍째 뽑으면 같은 위치에선 재표본마다 같다
    assert (np.nanmax(d, 0) - np.nanmin(d, 0)).max() < 1e-9
    inner = pos[:-1] != L - 1                                            # 블록 안에서는 연속한 달
    dz = np.diff(Z, axis=1)[:, inner]
    assert (dz[~np.isnan(dz)] == 1).all()
    assert np.isnan(Z).any() and np.nanmax(Z) == T - 6                   # 도구 없는 달도 NaN으로 따라온다


def test_rebuild():
    """원래 잔차를 그대로 넣으면 원래 데이터가 나온다(계수, 처음 k_ar달 실제 값, 실제 달의 더미)."""
    df, _ = panel(synth_db(), SPEC["variables"])
    spec = dict(SPEC, maxlags=3, ic=None)
    res = fit(df, spec)
    Y = rebuild(res, df, res.resid[None], spec)
    assert Y.shape == (1,) + df.shape
    assert np.abs(Y[0] - df.to_numpy()).max() < 1e-8


def test_bootstrap():
    df, z, unit = synth_var()
    true = 0.25 / KAPPA3 * unit
    res = fit(df, SPEC3)
    zr = z[res.k_ar:]
    d = bootstrap(res, df, zr, SPEC3, KAPPA3)
    assert d.shape == (200, 13, 3)
    b = bands(d)
    assert all(np.array_equal(b[k], v) for k, v in bands(bootstrap(res, df, zr, SPEC3, KAPPA3)).items())  # 같은 seed
    assert not np.allclose(b["lo68"], bands(bootstrap(res, df, zr, dict(SPEC3, boot_seed=1), KAPPA3))["lo68"])
    assert not np.allclose(b["lo68"], bands(bootstrap(res, df, zr, dict(SPEC3, boot_block=5), KAPPA3))["lo68"])
    assert (b["lo90"] <= b["lo68"]).all() and (b["lo68"] <= b["hi68"]).all() and (b["hi68"] <= b["hi90"]).all()
    inside = (b["lo90"] <= true + 1e-12) & (true - 1e-12 <= b["hi90"])
    assert inside.mean() >= 0.8, inside
    assert (b["hi90"] - b["lo90"]).max() < 0.1, b                        # 잔차와 도구를 따로 뽑으면 구간이 터진다
    p = bands(np.arange(101.0))
    assert (p["lo90"], p["lo68"], p["hi68"], p["hi90"]) == (5, 16, 84, 95)


def test_bootstrap_keeps_lag():
    """부트스트랩 재적합은 시차를 다시 고르지 않는다(spec의 ic와 무관하게 res.k_ar)."""
    df, z, _ = synth_var(600)
    res = fit(df, dict(SPEC3, maxlags=4, ic=None))                      # 참 시차는 1, 일부러 4
    seen, real = [], model.fit

    def spy(d, s):
        r = real(d, s)
        seen.append(r.k_ar)
        return r
    model.fit = spy
    try:
        bootstrap(res, df, z[4:], dict(SPEC3, boot_reps=20), KAPPA3)    # SPEC3는 ic='aic', maxlags=6
    finally:
        model.fit = real
    assert seen == [4] * 20, seen


def test_determinism():
    con = synth_db()
    a, b = build(con), build(con)
    assert dumps(a) == dumps(b) == dumps(ART) and a["version"] == ART["version"]
    assert len(a["version"]) == 12 and int(a["version"], 16) >= 0
    assert a["schema"] == model.ARTIFACT_SCHEMA == 11
    assert a["assumptions"] == model.ASSUMPTIONS and len(a["assumptions"]) == 6 and all(isinstance(s, str) for s in a["assumptions"])
    assert a["data_asof"] == "2025-01-01" and a["sample"] == {"start": "2000-01", "end": "2024-12"}
    assert a["periods"][0] == "2025-01" and len(a["periods"]) == 13
    assert a["imputed"] == [["us_cpi", "2010-05"]]
    assert a["pre2020"]["sample"]["end"] == "2019-12"
    for blk in (a, a["pre2020"]):
        assert sorted(blk["irf"]) == sorted(SPEC["variables"]) == sorted(blk["irf_recursive"])
        assert list(blk["irf"]["kr_cpi"]) == ["mean", "lo68", "hi68", "lo90", "hi90"]
        assert list(blk["irf_recursive"]["kr_cpi"]) == ["mean", "se"] and len(blk["irf_recursive"]["kr_cpi"]["se"]) == 13
        assert blk["irf"]["us_rate"]["lo90"][0] < blk["irf"]["us_rate"]["hi90"][0]   # 당월 us_rate도 보통 구간
        r = blk["irf_recursive"]                                         # 촐레스키: us_rate 앞 변수의 당월 반응은 0
        assert r["us_ip"]["mean"][0] == r["us_cpi"]["mean"][0] == 0 != blk["irf"]["us_ip"]["mean"][0]
        assert blk["identification"]["normalization"]["kappa"] == 0.08
        assert blk["identification"]["normalization"]["period"] == "2022-12"
    # 식별 표본 = 잔차가 있는 달(2000-01 + 시차부터) ∩ 도구가 있는 달(~2022-12) − 제외 구간들. 0인 달도 관측치.
    # 합성 도구의 t번째 달(2000-01 = 0)은 t % 3 == 2일 때 0. 2008-07~2009-06 = t 102~113, 2020-03~2020-12 = t 242~251.
    p, pp = a["lag_order"], a["pre2020"]["lag_order"]
    i, ip, ic = a["identification"], a["pre2020"]["identification"], a["with_crisis"]["identification"]
    assert i["sample"] == {"start": str(pd.Period("2000-01", "M") + p), "end": "2022-12"} and i["n"] == 276 - p - 12 - 10
    assert ip["sample"] == {"start": str(pd.Period("2000-01", "M") + pp), "end": "2019-12"} and ip["n"] == 240 - pp - 12
    assert ic["sample"] == i["sample"] and ic["n"] == 276 - p - 10
    assert i["n_nonzero"] == sum(1 for t in range(p, 276) if t % 3 != 2 and not 102 <= t <= 113 and not 242 <= t <= 251)
    assert i["instrument_exclude"] == ip["instrument_exclude"] == [["2008-07", "2009-06"], ["2020-03", "2020-12"]]
    assert ic["instrument_exclude"] == [["2020-03", "2020-12"]]
    assert i["bootstrap"] == {"method": "moving block, Jentsch-Lunsford (2019)", "block": 20, "reps": 1000, "seed": 0}
    assert i["first_stage"] != ip["first_stage"]                         # 표본별로 따로
    store(con, "kr_cpi", {"2010-01": 123.456}, "2025-02-01")             # 패널 값 하나 개정
    c = build(con)
    assert c["data_asof"] == "2025-02-01" and c["version"] != a["version"]
    assert dumps(build(con, "2025-01-01")) == dumps(a)                   # 개정 전 시점으로 되돌리면 원래 파일
    store(con, "us_mps", {"2010-01": 0.123}, "2025-03-01")              # 도구 값 하나 개정(패널은 그대로)
    d = build(con)
    assert d["version"] != c["version"] and d["identification"] != c["identification"]
    assert dumps(build(con, "2025-02-01")) == dumps(c)                   # 도구도 기준 시점 값으로
    store(con, "us_mps_kappa", {"2023-01": 0.2}, "2025-04-01")           # 새 kappa(더 늦은 달)
    e = build(con)
    assert e["event_study"] == d["event_study"] and e["event_studies"] == d["event_studies"]   # 일별 블록은 월간 kappa를 쓰지 않는다
    assert e["identification"]["normalization"]["kappa"] == 0.2 and e["identification"]["normalization"]["period"] == "2023-01"
    assert e["version"] != d["version"]
    assert e["monthly_lp"]["types"]["us_mp"]["variants"] == d["monthly_lp"]["types"]["us_mp"]["variants"]   # raw는 일별 kappa라 그대로
    for o, r in d["monthly_lp"]["types"]["us_mp"]["main"].items():       # 월간 us_mp 환산 c = shock_size / kappa: 0.08 → 0.2이면 0.4배
        assert np.allclose(e["monthly_lp"]["types"]["us_mp"]["main"][o]["mean"], 0.4 * np.array(r["mean"]), atol=2e-6), o
    assert dumps(build(con, "2025-03-01")) == dumps(d)                   # kappa도 기준 시점 값으로
    assert e["event_study"]["normalization"] == {"kappa": 0.1, "shock_size": 0.25} == d["event_study"]["normalization"]
    store(con, "ev_us_mp_kappa", {"2025-01": 0.2}, "2025-05-01")        # 일별 kappa(더 늦은 달): 일별 블록만 0.1/0.2배
    f = build(con)
    assert f["version"] != e["version"] and dumps(build(con, "2025-04-01")) == dumps(e)
    for x in ("irf", "irf_with_crisis"):
        for o, r in e["event_study"][x].items():
            for k in ("mean", "se"):
                assert np.allclose(f["event_study"][x][o][k], 0.5 * np.array(r[k]), atol=2e-6), (x, o, k)
            assert f["event_study"][x][o]["n"] == r["n"] and f["event_study"][x][o]["r2"] == r["r2"]
    assert f["event_study"]["normalization"] == {"kappa": 0.2, "shock_size": 0.25}
    assert {k: v for k, v in f.items() if not k.startswith("event_stud") and k not in ("version", "data_asof", "monthly_lp")} == \
        {k: v for k, v in e.items() if not k.startswith("event_stud") and k not in ("version", "data_asof", "monthly_lp")}
    assert no_raw(f) == no_raw(e) and f["monthly_lp"] != e["monthly_lp"]     # 일별 kappa는 월간 국소투영의 raw 비교만 바꾼다
    for blk_e, blk_d in ((e, d), (e["pre2020"], d["pre2020"]), (e["with_crisis"], d["with_crisis"])):
        for v in SPEC["variables"]:                                      # kappa는 고정 상수: 점추정·구간 모두 0.08/0.2배
            for k in ("mean", "lo68", "hi68", "lo90", "hi90"):
                assert np.allclose(blk_e["irf"][v][k], 0.4 * np.array(blk_d["irf"][v][k]), atol=2e-6), (v, k)
        assert blk_e.get("irf_recursive") == blk_d.get("irf_recursive")
        assert blk_e["identification"]["first_stage"] == blk_d["identification"]["first_stage"]


def test_monthly_unchanged():
    """월간 부분(기준 전망 baseline과 validation은 BVAR로 바뀌었으니 제외)은 마일스톤 6 이전 코드의 아티팩트와 같다.
    event_study·event_studies는 같은 DB·스펙·kappa로 events.block·events.studies를 부른 것."""
    mon = {k: v for k, v in ART.items() if k not in ("version", "schema", "event_study", "event_studies", "monthly_lp", "echo",
                                                     "baseline", "validation", "spec")}   # spec: 4단계에서 bvar·split 키가 늘었다
    digest = hashlib.sha256(dumps(mon).encode()).hexdigest()
    assert digest == MONTHLY_SHA256, digest
    assert list(ART)[-5:] == ["event_study", "event_studies", "monthly_lp", "echo", "validation"]
    raw = events.load(synth_db(), "2025-01-01")
    kd = events.latest(raw)                                              # 일별 kappa(ev_us_mp_kappa). 월간 us_mps_kappa 0.08이 아니다
    assert kd == 0.1 and ART["event_study"] == events.block(raw, SPEC, kd) and ART["event_studies"] == events.studies(raw, SPEC, kd)
    assert ART["event_study"]["normalization"]["kappa"] == kd != ART["identification"]["normalization"]["kappa"]
    types = ART["event_studies"]["types"]                               # 합성 DB에는 사건 계열이 FOMC뿐: 나머지는 이유와 함께
    assert types["us_mp"]["available"] and all(not types[t]["available"] and types[t]["reason"] for t in list(types)[1:])
    mp = events.apply(raw, events.review(synth_db()))[0]
    mlp = lp.block(mp, lp.load(synth_db(), "2025-01-01"), SPEC, kd)       # 월간 국소투영: 같은 입력으로 다시 부른 것
    assert ART["monthly_lp"] == mlp and mlp["types"]["us_mp"]["available"]
    ech = echo.block(mp, lp.load(synth_db(), "2025-01-01"), echo.load(synth_db(), "2025-01-01"))   # 같은 입력으로 다시 부른 것
    embed.attach(ech)                                                     # 8단계: 텍스트 폴더가 없으면 tx·doc·lead·text가 모두 None
    ech["big"] = big.block(ech, mp)                                       # 7단계: 빌드와 같은 순서로 big을 붙인다(사건마다 "b"도)
    assert ART["echo"] == ech
    assert not mlp["types"]["energy"]["available"] and "ev_energy" in mlp["types"]["energy"]["reason"]   # 합성 DB에 OPEC 계열과 월간 물가 시리즈가 없다


def test_bvar_baseline():
    """기준 전망 = BVAR 전망(VAR 전망이 아니다). 스펙의 bvar·split, 버전이 BVAR 설정과 소스를 덮는다."""
    df, _ = panel(synth_db(), SPEC["variables"])
    periods, mean, lo68, hi68, lo90, hi90 = bvar.forecast(*bvar.fit(df, SPEC), df, SPEC)
    assert ART["periods"] == periods == [str(p) for p in pd.period_range("2025-01", periods=13, freq="M")]
    for i, v in enumerate(SPEC["variables"]):
        for k, a in (("mean", mean), ("lo68", lo68), ("hi68", hi68), ("lo90", lo90), ("hi90", hi90)):
            assert ART["baseline"][v][k] == model.rnd(a[:, i]), (v, k)
    assert not np.allclose(mean, baseline(fit(df, SPEC), df, SPEC)[1])   # VAR 전망과 다르다
    assert SPEC["bvar"] == {"lags": 6, "lambda": 0.2, "tau": 1.0} and SPEC["split"] == "2014-12" == ART["spec"]["split"]
    assert ART["validation"]["bvar"] == SPEC["bvar"] and ART["spec"]["bvar"] == SPEC["bvar"]
    args = (pd.DataFrame({"a": [1.0]}), (np.array([0.5]),), ("2022-12", 0.5), {"x": {"2024-01-02": 1.5}})
    v0 = model.version(SPEC, *args)
    for key, val in (("lambda", 0.3), ("tau", 0.5), ("lags", 4)):
        assert model.version(dict(SPEC, bvar={**SPEC["bvar"], key: val}), *args) != v0, key


def test_daily_inputs():
    """사건 연구 원자료(일별 시리즈, 발표별 서프라이즈)의 개정은 version·event_study만 바꾼다. version은 결과에 안 쓰인
    일별 값(어느 윈도우의 끝도 아닌 날)까지 덮는다. 기준 시점을 되돌리면 원래 파일."""
    con = synth_db()
    fx = synth_daily(noise=0.3)["kr_fx_d"]
    post = min(p for p in fx if p > ANN[10])                             # ANN[10] 다음 첫 영업일 = k=1 윈도우의 끝
    cal = sorted(fx)
    i = cal.index(post)
    assert cal[i + 6] < ANN[11] and cal[i + 6] not in [cal[i + k - 1] for k in events.HORIZONS]
    quiet = cal[i + 6]                                                   # 7번째 영업일: pre도 post_k도 아님
    monthly = lambda a: {k: v for k, v in a.items() if k not in ("version", "data_asof", "event_study", "event_studies", "monthly_lp", "echo")}  # noqa: E731
    prev = ART
    for vintage, s, obs, moved in (("2025-02-01", "kr_fx_d", {quiet: fx[quiet] * 1.01}, False),
                                   ("2025-03-01", "kr_fx_d", {post: fx[post] * 1.01}, True),
                                   ("2025-04-01", "ev_us_mp", {ANN[20]: 0.3}, True)):
        store(con, s, obs, vintage)
        b = build(con)
        assert b["data_asof"] == vintage and monthly(b) == monthly(ART) and b["version"] != prev["version"], s
        assert (b["monthly_lp"] == ART["monthly_lp"]) if s == "kr_fx_d" else no_raw(b) == no_raw(ART), s   # kr_fx_d는 LP에 안 닿고, 사건 계열은 raw 비교만 바꾼다
        assert (b["event_study"] != prev["event_study"]) == moved, (s, obs)
        prev = b
    assert dumps(build(con, "2025-01-01")) == dumps(ART)


def test_event_series():
    """사건 계열(ev_*)이 DB에 생기면 그 유형만 available이 되고 월간 부분·event_study는 그대로, version은 바뀐다.
    사건 계열 값 하나의 개정도 version과 event_studies를 바꾼다. 30개 미만인 계열은 빌드를 깨지 않는다."""
    con = synth_db()
    rng = np.random.default_rng(8)
    store(con, "ev_trade", {d: 1.0 for d in ANN if d >= "2017"}, "2025-02-01")
    store(con, "ev_eu_mp", dict(zip(ANN, rng.normal(0, 3, len(ANN)).tolist())), "2025-02-01")
    store(con, "ev_kr_mp", {d: 0.1 for d in ANN[:10]}, "2025-02-01")
    a = build(con)
    keep = lambda x: {k: v for k, v in x.items() if k not in ("version", "data_asof", "event_studies", "echo")}  # noqa: E731
    assert keep(a) == keep(ART) and a["version"] != ART["version"] and dumps(build(con)) == dumps(a)
    e = a["echo"]["types"]                                               # 사건 계열이 생긴 유형은 echo에도 사건이 생긴다
    assert e["eu_mp"]["n"] > 0 == ART["echo"]["types"]["eu_mp"]["n"] and e["trade"]["n"] > 0 and e["trade"]["size_sd"] is None
    t = a["event_studies"]["types"]
    assert [x for x in t if t[x]["available"]] == ["us_mp", "eu_mp", "trade"] and t["us_mp"] == ART["event_studies"]["types"]["us_mp"]
    assert "10개" in t["kr_mp"]["reason"] and t["trade"]["sample"]["start"] >= "2017-01-01"
    store(con, "ev_eu_mp", {ANN[5]: 9.0}, "2025-03-01")
    b = build(con)
    assert b["version"] != a["version"] and b["event_studies"]["types"]["eu_mp"] != t["eu_mp"] and keep(b) == keep(a)
    assert dumps(build(con, "2025-02-01")) == dumps(a) and dumps(build(con, "2025-01-01")) == dumps(ART)


def test_review_build():
    """이슈 검토: 모두 auto이거나 검토 대상 밖 category(energy)거나 이미 사건일인 승인이면 아티팩트가 그대로(version까지).
    us_mp 사건일 기각은 event_study와 event_studies us_mp에서 같이 빠지고 version이 바뀐다. 상태를 되돌리면 원래 파일."""
    con = synth_db()
    con.execute("CREATE TABLE event (category TEXT, published TEXT, status TEXT, source TEXT DEFAULT 'fed')")
    con.executemany("INSERT INTO event (category, published, status) VALUES (?, ?, ?)", [("us_mp", ANN[20] + "T19:00:00Z", "auto"),
                                                           ("energy", ANN[21] + "T12:00:00Z", "rejected")])
    assert dumps(build(con)) == dumps(ART)
    con.execute("UPDATE event SET status = 'rejected' WHERE category = 'us_mp'")
    a = build(con)
    us = a["event_studies"]["types"]["us_mp"]
    assert us["review"] == {"excluded": [ANN[20]], "added": [], "unmatched": []} and a["version"] != ART["version"]
    for x in ("sample", "sample_with_crisis"):
        assert a["event_study"][x]["n"] == ART["event_study"][x]["n"] - 1, x
    for name, irf in (("main", "irf"), ("all", "irf_with_crisis")):
        for o, r in a["event_study"][irf].items():
            assert {k: us[name][o][k] for k in ("mean", "se", "n", "r2")} == r != ART["event_study"][irf][o], (name, o)
    keep = lambda x: {k: v for k, v in x.items() if k not in ("version", "event_study", "event_studies", "monthly_lp", "echo")}  # noqa: E731
    assert keep(a) == keep(ART) and no_raw(a) == no_raw(ART)             # 사건 기각은 월간 국소투영의 raw 비교만 바꾼다
    assert ANN[20] in [x["date"] for x in ART["echo"]["types"]["us_mp"]["events"]]   # 기각한 사건은 echo의 사건에서도 빠진다
    assert ANN[20] not in [x["date"] for x in a["echo"]["types"]["us_mp"]["events"]] and a["echo"]["types"]["us_mp"]["n"] == ART["echo"]["types"]["us_mp"]["n"] - 1
    con.execute("UPDATE event SET status = 'approved' WHERE category = 'us_mp'")     # 이미 사건일인 승인: 영향 없음
    assert dumps(build(con)) == dumps(ART)
    con.execute("UPDATE event SET status = 'auto'")
    assert dumps(build(con)) == dumps(ART)


def test_echo_inputs():
    """echo 블록: 합성 DB에는 FOMC 사건뿐이고 분기 데이터가 없다. 분기 원자료(kr_gdp)가 생기면 version과 echo의 분기 기록만 바뀐다."""
    e = ART["echo"]
    assert ART["schema"] == 11 and list(e["types"]) == list(echo.TYPES) and e["now"]["date"] == max(events.load(synth_db(), "2025-01-01")["kr_fx_d"])
    us = e["types"]["us_mp"]
    assert us["n"] > 100 and us["skipped"] > 0 and all(not e["types"][t]["events"] for t in echo.TYPES if t != "us_mp")
    assert all(x["q"] == {"kr_gdp": [None] * 4} for x in us["events"])
    assert e["check"]["us_mp"]["available"] and not e["check"]["eu_mp"]["available"]
    g = e["big"]                                                       # 7단계: 큰 폭 변동 블록(사건마다 "b"도 붙는다)
    assert list(g["check"]) == ["regime", "both"] and list(g["check"]["regime"]) == list(big.SERIES) and g["hs"] == [1, 5]
    assert all(list(x["b"]) == list(big.SERIES) for x in us["events"]) and list(g["now"]) == list(big.SERIES)
    assert echo.meta(e)["big"] == g
    con = synth_db()
    store(con, "kr_gdp", {"%d-Q%d" % (2000 + i // 4, i % 4 + 1): 1000 * float(np.exp(0.005 * i)) for i in range(100)}, "2025-02-01")
    b = build(con)
    gone = ("version", "data_asof", "echo")
    assert b["version"] != ART["version"] and {k: v for k, v in b.items() if k not in gone} == {k: v for k, v in ART.items() if k not in gone}
    ev = [x for x in b["echo"]["types"]["us_mp"]["events"] if "2001-06" <= x["date"] < "2023-01"]   # 분기 데이터가 앞뒤로 닿는 사건
    assert len(ev) > 100 and all(np.allclose(x["q"]["kr_gdp"], [0.5, 1.0, 1.5, 2.5], atol=1e-5) for x in ev)       # 100·ln 변화 = 0.5·(j + 1)
    assert [{**x, "q": None} for x in b["echo"]["types"]["us_mp"]["events"]] == [{**x, "q": None} for x in us["events"]]
    assert dumps(build(con, "2025-01-01")) == dumps(ART)


def write_texts(folder, dates, suffix=""):
    """텍스트 폴더에 doc 테이블(계약 2.1)과 주 모델 임베딩 파일(계약 3.2)을 us_mp의 dates로 만든다. 벡터는 무작위 4차원(정규화)."""
    os.makedirs(folder, exist_ok=True)
    con = sqlite3.connect(os.path.join(folder, "texts.sqlite"))
    con.execute("DROP TABLE IF EXISTS doc")
    con.execute("CREATE TABLE doc (type TEXT NOT NULL, date TEXT NOT NULL, seq INTEGER NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL, "
                "url TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL, fetched TEXT NOT NULL, PRIMARY KEY (type, date, seq))")
    con.executemany("INSERT INTO doc VALUES ('us_mp', ?, 0, 'fed', 'statement', ?, ?, ?, '2026-12-14')",
                    [(d, "https://x.org/" + d, "Statement " + d, "Text of %s. %s" % (d, "word " * 60) + suffix) for d in dates])
    con.commit()
    con.close()
    v = np.random.default_rng(1).standard_normal((len(dates), 4))
    meta = {"model": embed.MAIN, "masked": False, "max_tokens": embed.MAX_TOKENS, "dim": 4, "n": len(dates), "created": "2026-12-15",
            "versions": {}, "texts_sha256": "x"}
    np.savez(os.path.join(folder, embed.slug(embed.MAIN) + ".npz"), keys=np.array(["us_mp|" + d for d in dates]),
             emb=(v / np.linalg.norm(v, axis=1, keepdims=True)).astype("float32"), tokens=np.full(len(dates), 100), meta=json.dumps(meta))


def test_text_neighbors():
    """텍스트 폴더가 없으면 텍스트 기반 유사 사건은 모두 None. 임시 텍스트 폴더(KECHO_TEXTS)에 doc DB와 npz를 두면 사건에 tx·doc·lead가 붙고, big에 text 기준이 생기고,
    version이 달라진다. 텍스트가 바뀌어도 version이 달라진다."""
    e = ART["echo"]
    assert e["text"] is None and echo.meta(e)["text"] is None
    assert all(x["tx"] is None and x["doc"] is None and x["lead"] is None for t in e["types"].values() for x in t["events"])
    assert e["big"]["crits"] == ["regime", "both"] and embed.digest() is None
    dates = [x["date"] for x in e["types"]["us_mp"]["events"]][-60:]
    folder = os.path.join(os.path.dirname(NO_TEXTS), "texts")
    old = os.environ["KECHO_TEXTS"]
    os.environ["KECHO_TEXTS"] = folder
    try:
        write_texts(folder, dates)
        a = build(synth_db())
        write_texts(folder, dates, suffix=" changed")
        b = build(synth_db())
    finally:
        os.environ["KECHO_TEXTS"] = old
    x = a["echo"]
    assert x["text"]["model"] == embed.MAIN and x["text"]["types"]["us_mp"]["with_text"] == 60 and x["text"]["types"]["us_mp"]["source"] == "fed"
    assert x["text"]["types"]["kr_mp"] == {"n": 0, "with_text": 0, "source": None} and "fed" in x["text"]["sources"]
    evs = x["types"]["us_mp"]["events"]
    got = [v for v in evs if v["tx"] is not None]
    assert [v["date"] for v in got] == dates and all(v["doc"][0]["url"] == "https://x.org/" + v["date"] and v["lead"].startswith("Text of") for v in got)
    assert all(v["tx"] is None and v["doc"] is None and v["lead"] is None for v in evs[:-60])
    last = evs[-1]["tx"]
    assert 0 < last["n"] <= 60 and len(last["nb"]) == min(last["n"], embed.TOP) and all(d < dates[-1] for d, _ in last["nb"])
    assert [s for _, s in last["nb"]] == sorted((s for _, s in last["nb"]), reverse=True)
    assert echo.meta(x)["types"]["us_mp"]["events"][-1]["text"] is True and echo.meta(x)["types"]["us_mp"]["events"][0]["text"] is False
    assert x["big"]["crits"] == ["regime", "both", "text"] and list(x["big"]["check"]) == ["regime", "both", "text"]
    r = echo.search(x, "us_mp", dates[-1], criterion="text", gap_days=echo.GAP["daily"])
    assert r["criterion"] == "text" and r["n_candidates"] == last["n"] and [n["date"] for n in r["neighbors"]] == [d for d, _ in last["nb"]][:echo.K]
    assert a["version"] != ART["version"] and b["version"] != a["version"]           # 텍스트가 생기면, 텍스트가 바뀌면 version이 달라진다
    assert a["schema"] == 11 and json.loads(dumps(a))["echo"]["text"]["model"] == embed.MAIN        # JSON으로 쓸 수 있다


def test_instrument_exclude():
    """제외 구간 두 개(양끝 포함). 어느 구간 안의 극단값도 주 결과를 바꾸지 않고, 구간 바로 밖의 같은 값은 바꾼다."""
    con = synth_db()
    store(con, "us_mps", {"2020-03": 50.0, "2020-06": 50.0, "2020-12": 50.0}, "2025-02-01")
    a = build(con)                                                       # 2020 구간은 VAR 모든 블록에서 제외
    gone = dict(data_asof=None, version=None, monthly_lp=None)           # 월간 국소투영은 구간 밖 행의 시차 통제로 이 달들을 쓴다(version도 그 원자료를 해시한다)
    assert a["data_asof"] == "2025-02-01" and dict(a, **gone) == dict(ART, **gone) and a["monthly_lp"] != ART["monthly_lp"]
    store(con, "us_mps", {"2008-07": 50.0, "2009-01": 50.0, "2009-06": 50.0}, "2025-03-01")
    b = build(con)                                                       # 위기 구간: 주·pre2020은 그대로, with_crisis만 바뀜
    for k in ("identification", "irf", "irf_recursive", "baseline", "pre2020"):
        assert b[k] == ART[k], k
    assert b["with_crisis"] != ART["with_crisis"] and b["version"] != ART["version"]
    for month, vintage in (("2009-07", "2025-04-01"), ("2020-02", "2025-05-01")):   # 각 구간 바로 밖
        store(con, "us_mps", {month: 50.0}, vintage)
        c = build(con)
        assert c["irf"] != b["irf"] and c["identification"]["first_stage"] != b["identification"]["first_stage"], month
        b = c
    assert b["pre2020"]["irf"] != ART["pre2020"]["irf"]                  # 2009-07은 pre2020 표본 안


def test_with_crisis():
    """with_crisis = 2020 구간만 뺀 빌드의 주 결과와 같다. 제외 목록이 바뀌면 version도 바뀐다."""
    only2020 = build(synth_db(), spec=dict(SPEC, instrument_exclude=[["2020-03", "2020-12"]]))
    assert ART["with_crisis"] == {"identification": only2020["identification"], "irf": only2020["irf"]}
    assert ART["with_crisis"]["irf"] != ART["irf"] and only2020["version"] != ART["version"]
    assert only2020["irf_recursive"] == ART["irf_recursive"]             # 축약형은 그대로
    extra = build(synth_db(), spec=dict(SPEC, instrument_exclude=SPEC["instrument_exclude"] + [["1990-01", "1990-12"]]))
    assert extra["irf"] == ART["irf"] and extra["version"] != ART["version"]   # 표본 밖 구간: 값은 같아도 스펙이 다르다


def test_weak_instrument():
    assert ART["identification"]["first_stage"]["F_robust"] > 10
    assert not any("weak instrument" in w for w in ART["warnings"]), ART["warnings"]
    weak = build(synth_db(strength=0.0))                                 # 도구 = 순수 잡음
    assert weak["identification"]["first_stage"]["F_robust"] < 10
    assert any("weak instrument" in w for w in weak["warnings"]), weak["warnings"]


def test_weak_warning_rule():
    """경고 기준은 robust F < 10 하나(보통 F는 보지 않는다)."""
    df, z, _ = synth_var(600)
    res = fit(df, SPEC3)
    real = model.first_stage
    try:
        for F, F_robust, weak in ((50.0, 9.99, True), (5.0, 10.0, False)):
            model.first_stage = lambda u, x: {"r2": 0.1, "F": F, "F_robust": F_robust}
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                model.identify(res, df, z, dict(SPEC3, boot_reps=2), KAPPA3)
            assert any("weak instrument" in str(w.message) for w in caught) == weak, (F, F_robust)
    finally:
        model.first_stage = real


def test_no_instrument():
    con = synth_db()
    con.execute("DELETE FROM observation WHERE series_id = 'us_mps'")
    assert "겹치는 달이 없다" in raises(build, con)
    con = synth_db()
    con.execute("DELETE FROM observation WHERE series_id = 'us_mps_kappa'")
    assert "us_mps_kappa" in raises(build, con)
    for s in ("ev_us_mp", "ev_us_mp_kappa", "kr_rate10_d"):              # 사건 연구 데이터도 없으면 실패
        con = synth_db()
        con.execute("DELETE FROM observation WHERE series_id = ?", (s,))
        assert s in raises(build, con)


def test_simulate():
    a = json.loads(dumps(ART))  # API처럼 파일에서 읽은 dict로
    s25, s50, m25, s0 = (simulate(a, bp)["variables"] for bp in (25, 50, -25, 0))
    assert simulate(a, 25)["version"] == a["version"]
    keys = ("response", "lo68", "hi68", "lo90", "hi90")
    for v in SPEC["variables"]:
        r = a["irf"][v]
        assert [s25[v][k] for k in keys] == [r[k] for k in ("mean", "lo68", "hi68", "lo90", "hi90")]
        for k in keys:
            assert s50[v][k] == [2 * x for x in s25[v][k]], (v, k)
        assert m25[v]["response"] == [-x for x in s25[v]["response"]]
        assert m25[v]["lo68"] == [-x for x in s25[v]["hi68"]] and m25[v]["hi68"] == [-x for x in s25[v]["lo68"]]
        assert m25[v]["lo90"] == [-x for x in s25[v]["hi90"]] and m25[v]["hi90"] == [-x for x in s25[v]["lo90"]]
        for s in (s25, s50, m25, s0):
            lo90, lo68, hi68, hi90 = (np.array(s[v][k]) for k in ("lo90", "lo68", "hi68", "hi90"))
            assert (lo90 <= lo68).all() and (lo68 <= hi68).all() and (hi68 <= hi90).all(), v
        inside = (np.array(r["lo68"]) <= r["mean"]) & (np.array(r["mean"]) <= r["hi68"])
        resp = np.array(m25[v]["response"])
        assert ((np.array(m25[v]["lo68"]) <= resp) & (resp <= m25[v]["hi68"]))[inside].all()
        assert all(x == 0 for k in keys for x in s0[v][k])
        assert s0[v]["scenario"] == a["baseline"][v]["mean"]
        assert s25[v]["scenario"] == [b + x for b, x in zip(a["baseline"][v]["mean"], s25[v]["response"])]


def test_simulate_comparisons():
    """비교 블록: 25bp에서 저장값(재귀는 평균 ± 1·SE, ± 1.645·SE), 선형(50 = 2×25, −25 = 부호 반전·구간 뒤집힘), 구간 순서."""
    a = json.loads(dumps(ART))
    c25, c50, m25, c0 = (simulate(a, bp)["comparisons"] for bp in (25, 50, -25, 0))
    assert sorted(c25) == ["pre2020", "recursive", "with_crisis"]
    keys = ("response", "lo68", "hi68", "lo90", "hi90")
    for v in SPEC["variables"]:
        for name, stored in (("with_crisis", a["with_crisis"]["irf"][v]), ("pre2020", a["pre2020"]["irf"][v])):
            assert [c25[name][v][k] for k in keys] == [stored[k] for k in ("mean", "lo68", "hi68", "lo90", "hi90")], name
            assert stored != a["irf"][v]                                 # 주 결과와 다른 블록
        m, se = np.array(a["irf_recursive"][v]["mean"]), np.array(a["irf_recursive"][v]["se"])
        want = {"response": m, "lo68": m - se, "hi68": m + se, "lo90": m - 1.645 * se, "hi90": m + 1.645 * se}
        assert all(np.allclose(c25["recursive"][v][k], want[k], rtol=0, atol=1e-12) for k in keys), v
        for name in c25:
            r25, r50, rm, r0 = ({k: np.array(c[name][v][k]) for k in keys} for c in (c25, c50, m25, c0))
            for k in keys:
                assert np.allclose(r50[k], 2 * r25[k], rtol=0, atol=1e-12), (name, v, k)
                assert (r0[k] == 0).all(), (name, v, k)
            assert np.allclose(rm["response"], -r25["response"], rtol=0, atol=1e-12)
            for lo, hi in (("lo68", "hi68"), ("lo90", "hi90")):
                assert np.allclose(rm[lo], -r25[hi], rtol=0, atol=1e-12) and np.allclose(rm[hi], -r25[lo], rtol=0, atol=1e-12)
            for r in (r25, r50, rm, r0):
                assert (r["lo90"] <= r["lo68"]).all() and (r["lo68"] <= r["hi68"]).all() and (r["hi68"] <= r["hi90"]).all(), (name, v)


def test_simulate_event_study():
    """사건 연구: 25bp에서 저장값(평균 ± 1·SE, ± 1.645·SE), 반응 = 저장값 × shock_bp/25, 음의 충격에서도 구간 순서.
    n(발표 수)·r2는 저장값 그대로, 충격과 무관."""
    a = json.loads(dumps(ART))
    ev = a["event_study"]
    sims = {bp: simulate(a, bp)["event_study"] for bp in (25, 50, -25, 0, -37.5)}
    keys = ("response", "lo68", "hi68", "lo90", "hi90")
    assert ev["irf"] != ev["irf_with_crisis"]
    for bp, sim in sims.items():
        assert list(sim) == ["horizons", "main", "with_crisis"] and sim["horizons"] == ev["horizons"] == [1, 2, 5, 10, 20]
        for name, stored, smp in (("main", ev["irf"], ev["sample"]),
                                  ("with_crisis", ev["irf_with_crisis"], ev["sample_with_crisis"])):
            assert list(sim[name]) == list(stored) == events.OUTCOMES, name
            for o, r in stored.items():
                m, se, c = np.array(r["mean"]) * bp / 25, np.array(r["se"]) * abs(bp) / 25, sim[name][o]
                want = {"response": m, "lo68": m - se, "hi68": m + se, "lo90": m - 1.645 * se, "hi90": m + 1.645 * se}
                assert list(c) == list(keys) + ["n", "r2"] and all(len(c[k]) == 5 for k in c)
                assert all(np.allclose(c[k], want[k], rtol=0, atol=1e-12) for k in keys), (bp, name, o)
                assert c["n"] == r["n"] and c["r2"] == r["r2"], (bp, name, o)
                assert all(type(n) is int and 3 <= n <= smp["n"] for n in c["n"]) and all(0 <= x <= 1 for x in c["r2"])
                lo90, lo68, x, hi68, hi90 = (np.array(c[k]) for k in ("lo90", "lo68", "response", "hi68", "hi90"))
                assert (lo90 <= lo68).all() and (lo68 <= x).all() and (x <= hi68).all() and (hi68 <= hi90).all(), (bp, name, o)
                assert bp == 0 or (se > 0).all()
    for name in ("main", "with_crisis"):                                 # −25 = 25의 거울
        for o in events.OUTCOMES:
            p, m = sims[25][name][o], sims[-25][name][o]
            assert m["response"] == [-x for x in p["response"]] and m["lo68"] == [-x for x in p["hi68"]]
            assert m["lo90"] == [-x for x in p["hi90"]] and m["hi90"] == [-x for x in p["lo90"]]


def test_save():
    """save: {version}.json = dumps(아티팩트), 포인터 current = version 문자열만. 새 version이면 포인터만 옮기고 옛 파일은 남는다."""
    with tempfile.TemporaryDirectory() as d:
        folder = os.path.join(d, "models")                               # 없는 폴더는 만든다
        out = model.save(ART, folder)
        assert out == os.path.join(folder, ART["version"] + ".json")
        with open(out, encoding="utf-8") as f:
            assert f.read() == dumps(ART)
        with open(os.path.join(folder, "current"), "rb") as f:
            assert f.read() == ART["version"].encode()
        model.save(dict(ART, version="0" * 12), folder)
        with open(os.path.join(folder, "current"), encoding="utf-8") as f:
            assert f.read() == "0" * 12
        assert sorted(os.listdir(folder)) == sorted([ART["version"] + ".json", "0" * 12 + ".json", "current"])


def test_panel():
    con = db()
    store(con, "us_ip", {p: 100.0 for p in months("1999-11", 14)}, "2026-01-01")   # 1999-11 ~ 2000-12
    store(con, "us_rate", {p: 2.0 + i for i, p in enumerate(months("2000-01", 10))
                           if p != "2000-04"}, "2026-01-01")                         # 2000-04 단월 공백, 2000-10 끝
    df, imp = panel(con, ["us_rate", "us_ip"])
    assert list(df.columns) == ["us_rate", "us_ip"]
    assert [str(p) for p in df.index] == months("2000-01", 10)                       # 시작 2000-01, 짧은 쪽에서 자름
    assert np.allclose(df["us_ip"], 100 * np.log(100.0))                             # log: 100·ln
    assert df["us_rate"].tolist() == [2.0 + i for i in range(10)]                     # level 그대로, 보간 5.0
    assert imp == [("us_rate", "2000-04")]
    # when: 나중 vintage(개정·신규 기간)는 보이지 않는다
    store(con, "us_rate", {"2000-01": 9.0, "2000-11": 12.0}, "2026-02-01")
    assert panel(con, ["us_rate"], "2026-01-31")[0]["us_rate"].iloc[0] == 2.0
    assert len(panel(con, ["us_rate"], "2026-01-31")[0]) == 10
    assert panel(con, ["us_rate"])[0]["us_rate"].iloc[0] == 9.0
    # 실패하는 경우
    assert "관측이 없다" in raises(panel, con, ["us_rate", "kr_cpi"])                 # 전부 없음
    assert "관측이 없다" in raises(panel, con, ["us_rate"], "2025-12-31")             # when 이전엔 없음
    store(con, "kr_base", {p: 4.0 for p in months("1999-01", 12)}, "2026-01-01")
    assert "관측이 없다" in raises(panel, con, ["kr_base"])                            # 2000-01 이전에만 있음
    store(con, "kr_cpi", {p: 100.0 for p in months("2000-01", 6) if p not in ("2000-03", "2000-04")}, "2026-01-01")
    assert "연속" in raises(panel, con, ["kr_cpi"])                                    # 2개월 공백
    store(con, "kr_fx", {p: 1000.0 for p in months("2000-02", 3)}, "2026-01-01")
    assert "첫 달" in raises(panel, con, ["kr_fx"])                                    # 2000-01 공백은 못 채움
    store(con, "kr_inv", {p: 0.0 for p in months("2000-01", 3)}, "2026-01-01")
    assert "0 이하" in raises(panel, con, ["kr_inv"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
