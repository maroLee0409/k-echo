"""표본 외 검증 점검 (네트워크·실제 DB 없음).

실행: cd backend && .venv/bin/python tests/test_validate.py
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
os.environ["KECHO_TEXTS"] = os.path.join(tempfile.mkdtemp(prefix="kecho_texts_"), "none")   # 없는 텍스트 폴더: 실제 data/texts를 읽지 않는다
from kecho import big, bvar, echo, embed, events, lp, model, panel, series, validate  # noqa: E402
from kecho.ingest import SCHEMA, store  # noqa: E402
from kecho.model import SPEC, baseline, build, dumps, fit  # noqa: E402
from kecho.panel import assemble, load  # noqa: E402
from kecho.series import SERIES  # noqa: E402
from kecho.validate import EXCLUDE, KS, at, bench, dm, evaluate, scores  # noqa: E402
from test_events import synth_daily  # noqa: E402

VARS = SPEC["variables"]
GAP = ("us_cpi", "2016-05")   # 원점 구간 안의 단월 공백: 그 달 원점은 건너뛰어야 한다
END = "2024-12"


def months(start, n):
    return [str(p) for p in pd.period_range(start, periods=n, freq="M")]


def synth(T=300, seed=0):
    """SPEC 변수 8개의 정상 VAR(1) y_t = A y_{t−1} + e_t (2000-01 ~ 2024-12). 원자료 {시리즈: {달: 값}}와 y.
    log 변수는 exp(y/100), 금리는 y로 저장해 변환 후 패널 = y. GAP 한 달은 비운다."""
    rng = np.random.default_rng(seed)
    A = 0.3 * np.eye(8) + 0.2 * np.eye(8, k=-1)
    y = np.zeros((T, 8))
    for t in range(1, T):
        y[t] = A @ y[t - 1] + rng.standard_normal(8)
    raw = {v: {p: float(x if SERIES[v][2] == "level" else np.exp(x / 100))
               for p, x in zip(months("2000-01", T), y[:, i]) if (v, p) != GAP} for i, v in enumerate(VARS)}
    return raw, y


RAW, Y = synth()
VAL = evaluate(RAW, SPEC)


def test_bench():
    idx = pd.period_range("2001-01", periods=3, freq="M")
    b = bench(pd.DataFrame({"a": [1.0, 2.0, 4.0], "b": [5.0, 5.0, 2.0]}, index=idx))
    assert KS == (1, 3, 6, 12)
    assert b["rw"].tolist() == [[4.0, 2.0]] * 4                          # E 값 그대로
    assert np.allclose(b["rw_drift"], [[5.5, 0.5], [8.5, -2.5], [13, -7], [22, -16]])  # 월평균 변화 1.5, −1.5
    # ar1: y_t = 2 + 0.9·y_{t−1} + s(월), 잡음 없음 → OLS가 계수를 그대로 찾고 전망은 같은 점화식
    s = np.r_[0.0, np.linspace(-3, 3, 11)]                               # 1월 = 0(기준), 2~12월 효과
    idx = pd.period_range("2001-01", periods=61, freq="M")               # 끝 2006-01 → 전망 2006-02 ~ 2007-01
    y = [50.0]
    for p in idx[1:]:
        y.append(2 + 0.9 * y[-1] + s[p.month - 1])
    want = [y[-1]]
    for p in pd.period_range(idx[-1] + 1, periods=12, freq="M"):
        want.append(2 + 0.9 * want[-1] + s[p.month - 1])
    got = bench(pd.DataFrame({"a": y}, index=idx))["ar1"][:, 0]
    assert np.allclose(got, np.array(want)[list(KS)], atol=1e-8), (got, want)
    assert np.allclose(validate.ar1(np.array(y), idx, 12), want[1:], atol=1e-8)


def test_scores():
    """원점 3 × k 2 × 변수 1. 뒤 두 원점은 긴 k의 실현값이 없다(NaN). 경계값은 구간 안."""
    nan = np.nan
    a = lambda x: np.array(x, float)[:, :, None]  # noqa: E731
    actual = a([[0, 0], [0, nan], [0, nan]])
    fc = {"bvar": a([[1, 3], [1, 9], [2, 9]]),
          "var": a([[2, 3], [0, 9], [4, 0]]),
          "rw": a([[2, 1], [2, 0], [2, 0]]),
          "rw_drift": a([[1, 3], [1, 0], [4, 0]]),
          "ar1": a([[-1, -3], [-1, 0], [-2, 0]]),
          "lo68": a([[-1, 1], [0, -9], [0.5, -9]]), "hi68": a([[1, 2], [1, 9], [1, 9]]),
          "lo90": a([[-5, -1], [-5, -9], [-5, -9]]), "hi90": a([[5, 1], [5, 9], [5, 9]])}
    s = scores(fc, actual, np.ones((3, 2), bool))
    assert s["n"][:, 0].tolist() == [3, 1]
    assert np.allclose(s["rmse"]["bvar"][:, 0], [np.sqrt(6 / 3), 3])
    assert np.allclose(s["rmse"]["var"][:, 0], [np.sqrt(20 / 3), 3])     # 예측 오차 2, 0, 4 / 3
    assert np.allclose(s["rmse"]["rw"][:, 0], [2, 1]) and np.allclose(s["rmse"]["rw_drift"][:, 0], [np.sqrt(6), 3])
    assert np.allclose(s["ratio"]["rw"][:, 0], [np.sqrt(2) / 2, 3])      # BVAR / 그 모형
    assert np.allclose(s["ratio"]["rw_drift"][:, 0], [1 / np.sqrt(3), 1]) and np.allclose(s["ratio"]["ar1"], 1)
    assert np.allclose(s["ratio"]["var"][:, 0], [np.sqrt(6 / 20), 1])
    assert list(s["ratio"]) == ["rw", "rw_drift", "ar1", "var"] and list(s["rmse"]) == ["bvar", "var", "rw", "rw_drift", "ar1"]
    assert np.allclose(s["cover68"][:, 0], [2 / 3, 0]) and np.allclose(s["cover90"][:, 0], [1, 1])
    # DM: k0 열은 원점 3개의 예측 오차로 dm()과 같고, k1 열은 원점 1개라 NaN
    e = {m: (fc[m] - actual)[:, 0, 0] for m in ("bvar", "rw", "var")}
    assert np.isnan(s["dm"]["rw"][1, 0]) and s["dm"]["rw"].shape == (2, 1)
    for m in ("rw", "var"):
        want = dm(e["bvar"], e[m], KS[0])
        assert (want is None and np.isnan(s["dm"][m][0, 0])) or np.isclose(s["dm"][m][0, 0], want), m
    keep = np.array([[True, True], [True, True], [False, True]])         # 원점 2의 k0 대상 제외
    s = scores(fc, actual, keep)
    assert s["n"][:, 0].tolist() == [2, 1]
    assert np.allclose(s["rmse"]["bvar"][:, 0], [1, 3]) and np.allclose(s["ratio"]["rw"][:, 0], [0.5, 3])
    assert np.allclose(s["ratio"]["var"][:, 0], [1 / np.sqrt(2), 1])     # 제외된 원점의 예측 오차 4는 빠진다
    assert np.allclose(s["ratio"]["rw_drift"][:, 0], [1, 1]) and np.allclose(s["cover68"][:, 0], [1, 0])


def test_scores_dm_horizons():
    """scores는 k칸마다 그 k(KS[j])로 dm을 부른다. 예측 오차가 누적합이라 자기상관이 커서 k를 1로 넘기면 값이 달라진다."""
    rng = np.random.default_rng(5)
    n = 60
    walk = lambda: np.cumsum(rng.standard_normal((n, len(KS), 1)), axis=0) * 0.3  # noqa: E731
    fc = {m: walk() for m in ("bvar", "var", "rw", "rw_drift", "ar1")}
    fc.update(lo68=-np.ones((n, len(KS), 1)), hi68=np.ones((n, len(KS), 1)),
              lo90=-2 * np.ones((n, len(KS), 1)), hi90=2 * np.ones((n, len(KS), 1)))
    s = scores(fc, np.zeros((n, len(KS), 1)), np.ones((n, len(KS)), bool))   # 실현값 0: 예측 오차 = 전망값
    for j in (1, 3):
        for m in ("rw", "var"):
            e1, e2 = fc["bvar"][:, j, 0], fc[m][:, j, 0]
            want, with_one = dm(e1, e2, KS[j]), dm(e1, e2, 1)
            assert want is not None and with_one is not None and abs(want - with_one) > 1e-3, (j, m, want, with_one)
            assert np.isclose(s["dm"][m][j, 0], want), (j, m, s["dm"][m][j, 0], want)


def test_dm():
    """수작업 계산: d = e1² − e2² = [1, 4, 1, 4]인 k = 1은 γ0 = 2.25, t = 2.5/sqrt(2.25/4)·sqrt(3/4) = 5√3/3.
    k = 2는 γ1 = −1.6875라 g = −1.125 ≤ 0 → None. d = [1, 1, 4, 4]인 k = 2는 γ1 = 0.5625, g = 3.375, t = 5/3."""
    z = np.zeros(4)
    assert np.isclose(dm(np.array([1.0, 2, 1, 2]), z, 1), 5 * np.sqrt(3) / 3)
    assert dm(np.array([1.0, 2, 1, 2]), z, 2) is None
    assert np.isclose(dm(np.array([1.0, 1, 2, 2]), z, 2), 5 / 3)
    assert np.isclose(dm(z, np.array([1.0, 1, 2, 2]), 2), -5 / 3)        # 두 모형을 맞바꾸면 부호만 바뀐다
    assert dm(z, z, 1) is None and dm(np.array([]), np.array([]), 1) is None   # 차이가 전혀 없음, 빈 표본


def test_no_lookahead():
    """E 뒤 관측을 모두 바꿔도(일부는 지워도) E의 전망(BVAR, VAR, 기준모형, 구간)은 비트 단위로 같다."""
    rng = np.random.default_rng(1)
    E = pd.Period("2016-03", "M")
    base = at(RAW, E, SPEC)
    assert base is not None
    assert sorted(base[1]) == sorted(("bvar", "var") + validate.BENCH + ("lo68", "hi68", "lo90", "hi90"))
    for drop in (0.0, 0.2):
        alt = {s: {p: v * (1 + rng.uniform(-0.5, 0.5)) if p > str(E) else v
                   for p, v in o.items() if p <= str(E) or rng.random() >= drop} for s, o in RAW.items()}
        other = at(alt, E, SPEC)
        for m in base[1]:
            assert np.array_equal(base[1][m], other[1][m]), (drop, m)
    # E까지의 y로 직접 추정한 BVAR(구간 포함)과 VAR: k개월 앞 = h = k − 1
    i = (E - pd.Period("2000-01", "M")).n
    df = pd.DataFrame(Y[:i + 1], index=pd.period_range("2000-01", E, freq="M"), columns=VARS)
    _, mean, lo68, hi68, lo90, hi90 = bvar.forecast(*bvar.fit(df, SPEC), df, SPEC)
    h = np.array(KS) - 1
    for m, want in (("bvar", mean), ("lo68", lo68), ("hi68", hi68), ("lo90", lo90), ("hi90", hi90),
                    ("var", baseline(fit(df, SPEC), df, SPEC)[1])):
        assert np.allclose(base[1][m], want[h], atol=1e-8), m
    assert not np.allclose(base[1]["bvar"], base[1]["var"])             # 두 모형은 서로 다른 전망을 낸다
    assert np.allclose(base[1]["rw"], Y[i], atol=1e-10)


def test_gap_skipped():
    """E 달의 공백은 E+1이 있어야 채울 수 있다 → 그 E는 건너뛴다. 전체 패널(실현값)은 채운다."""
    g = pd.Period(GAP[1], "M")
    assert at(RAW, g, SPEC) is None
    assert at(RAW, g - 1, SPEC) is not None and at(RAW, g + 1, SPEC) is not None
    assert assemble(RAW)[1] == [GAP] and assemble(RAW, str(g))[0].index[-1] == g - 1
    assert VAL["origins"]["skipped"] == [GAP[1]] and VAL["imputed_targets"] == [list(GAP)]


def test_synthetic():
    """정상 VAR(1) 합성 데이터: 정렬(원점·대상·n·rw RMSE를 수작업으로), BVAR이 k=1에서 rw를 이기고 구간 포함률은 명목값보다 조금 낮다."""
    done = [p for p in pd.period_range("2014-12", "2024-11", freq="M") if str(p) != GAP[1]]
    assert len(done) == 119 and VAL["origins"] == {"first": "2014-12", "last": "2024-11", "n": 119, "skipped": [GAP[1]]}
    assert VAL["targets"] == {"first": "2015-01", "last": END} and VAL["horizons"] == [1, 3, 6, 12]
    assert VAL["exclude_targets"] == EXCLUDE == ["2020-03", "2020-12"]
    assert VAL["lag_order"] == {"1": 119} and VAL["unstable"] == 0 and VAL["warnings"] == []   # 비교용 VAR: 참 시차 1, 정상
    assert VAL["bvar"] == SPEC["bvar"] and list(VAL["benchmarks"]) == ["rw", "rw_drift", "ar1", "var"]
    assert SPEC["split"] == validate.FIRST == VAL["origins"]["first"]    # 기간별 안정성의 경계 = 검증의 첫 원점
    assert len(VAL["limits"]) == 5 and not any("유의성은 검정하지 않는다" in s for s in VAL["limits"])
    end = pd.Period(END, "M")
    full = Y.copy()                                                       # 실현값 = 전체 패널: GAP 달은 선형보간값
    g, c = (pd.Period(GAP[1], "M") - pd.Period("2000-01", "M")).n, VARS.index(GAP[0])
    full[g, c] = (Y[g - 1, c] + Y[g + 1, c]) / 2
    for j, k in enumerate(KS):
        Es = [E for E in done if E + k <= end]
        ex = [E for E in Es if not EXCLUDE[0] <= str(E + k) <= EXCLUDE[1]]
        assert len(ex) == len(Es) - 10
        for name, sel in (("all", Es), ("ex_covid", ex)):
            idx = np.array([(E - pd.Period("2000-01", "M")).n for E in sel])
            rw = np.sqrt(((full[idx + k] - full[idx]) ** 2).mean(0))
            for i, v in enumerate(VARS):
                r = VAL[name][v]
                assert r["n"][j] == len(sel), (name, k, v)
                assert abs(r["rmse"]["rw"][j] - rw[i]) < 2e-6, (name, k, v, r["rmse"]["rw"][j], rw[i])
                assert list(r["rmse"]) == ["bvar", "var", "rw", "rw_drift", "ar1"]
                assert list(r["ratio"]) == list(r["dm"]) == ["rw", "rw_drift", "ar1", "var"]
                for m in r["ratio"]:
                    assert abs(r["ratio"][m][j] - r["rmse"]["bvar"][j] / r["rmse"][m][j]) < 1e-5, (name, k, v, m)
                    t = r["dm"][m][j]                                    # d̄의 부호 = MSE 차이의 부호 = 비율 − 1의 부호
                    assert t is None or (t < 0) == (r["ratio"][m][j] < 1), (name, k, v, m, t, r["ratio"][m][j])
    r = [VAL["all"][v] for v in VARS]
    assert max(x["ratio"]["rw"][0] for x in r) < 0.95, [x["ratio"]["rw"][0] for x in r]
    t1 = [x["dm"]["rw"][0] for x in r]                                   # 원점 119개: 모두 음수이고 중앙값은 5% 기준(−1.96)을 넘는다(변수별 t는 시드에 따라 −1.7~−2.9)
    assert all(t < 0 for t in t1) and np.median(t1) < -1.96, t1
    # 변수 평균 포함률. 식마다 설명변수 60개에 표본 180~300개라 구간(표본 내 잔차 분산, 계수 추정 오차 없음)이 명목값보다 좁다
    # (서버 실측 k=1: 68% 0.581, 90% 0.841). 명목값보다 낮지만 무너지지는 않았는지만 본다.
    for j in range(len(KS)):
        c68, c90 = np.mean([x["cover68"][j] for x in r]), np.mean([x["cover90"][j] for x in r])
        assert 0.55 < c68 < 0.78 and 0.80 < c90 < 0.97, (KS[j], c68, c90)


def test_warnings_recorded():
    """평가 중 경고는 validation.warnings에 모인다. 원점마다 같은 스펙 그대로 fit(시차 AIC 재선택)한다.
    원점 2014-12 ~ 2015-12만 쓰는 짧은 데이터."""
    short = {s: {p: v for p, v in o.items() if p <= "2016-01"} for s, o in RAW.items()}
    real, seen = validate.fit, []

    def noisy(df, spec):
        warnings.warn("시험 경고")
        seen.append((str(df.index[-1]), spec))
        return real(df, spec)
    validate.fit = noisy
    try:
        v = evaluate(short, SPEC)
    finally:
        validate.fit = real
    assert v["origins"]["n"] == 13 and v["warnings"] == ["UserWarning: 시험 경고"], v["warnings"]
    assert seen == [(str(p), SPEC) for p in pd.period_range("2014-12", "2015-12", freq="M")]


def test_artifact():
    """build는 validation을 수록하고, 두 번 돌리면 바이트 단위로 같다. version은 사건 연구 원자료와
    validate.py·events.py·bvar.py 소스와 BVAR 설정까지 덮는다."""
    con = sqlite3.connect(":memory:")
    con.execute(SCHEMA)
    for s, o in RAW.items():
        store(con, s, o, "2025-01-01")
    store(con, "us_mps", {p: float(x) for p, x in zip(months("2000-01", 276), Y[:276, 2])}, "2025-01-01")
    store(con, "us_mps_kappa", {"2022-12": 0.5}, "2025-01-01")
    for s, o in synth_daily().items():
        if s not in events.DERIVED:                                      # 파생은 load가 원료에서 만든다
            store(con, s, o, "2025-01-01")
    spec = dict(SPEC, boot_reps=20)
    a, b = build(con, spec=spec), build(con, spec=spec)
    assert dumps(a) == dumps(b) and list(a)[-1] == "validation"
    assert a["validation"] == evaluate(load(con, VARS, "2025-01-01"), spec)
    assert a["imputed"] == [list(GAP)] and a["validation"]["origins"]["skipped"] == [GAP[1]]
    store(con, "kr_cpi", {"2016-01": 123.0}, "2025-02-01")              # 나중 vintage의 개정
    assert build(con, spec=spec)["validation"] != a["validation"]
    assert dumps(build(con, "2025-01-01", spec)) == dumps(a)             # 검증도 기준 시점 원자료로
    df, zs, kappa, daily = pd.DataFrame({"a": [1.0]}), (np.array([0.5]),), ("2022-12", 0.5), {"x": {"2024-01-02": 1.5}}
    h = hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode())
    for part in (df.to_csv(), repr([[0.5]]), repr(kappa), repr(daily)):
        h.update(part.encode())
    for f in (panel.__file__, model.__file__, validate.__file__, events.__file__, lp.__file__, bvar.__file__,
              echo.__file__, big.__file__, embed.__file__, series.__file__):
        with open(f, "rb") as fh:
            h.update(fh.read())
    assert model.version(SPEC, df, zs, kappa, daily) == h.hexdigest()[:12]
    assert model.version(SPEC, df, zs, kappa, {"x": {"2024-01-02": 1.6}}) != h.hexdigest()[:12]
    tighter = dict(SPEC, bvar=dict(SPEC["bvar"], tau=0.5))
    assert model.version(tighter, df, zs, kappa, daily) != model.version(SPEC, df, zs, kappa, daily)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
