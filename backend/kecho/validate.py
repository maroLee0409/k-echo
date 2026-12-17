"""확장 윈도우 유사 표본 외 평가: 기준 전망(BVAR) vs 무변화(rw)·추세 무변화(rw_drift)·AR(1)·축소하지 않은 VAR. 아티팩트의 validation 블록.

원점 E마다 원자료를 E에서 먼저 자르고(보간이 E 뒤 값을 못 쓰게) 같은 스펙·같은 fit으로 다시 적합해
E+k를 전망하고, 전체 패널(최신 값, 보간값 포함)의 실현값과 비교한다.
"""
import warnings

import numpy as np
import pandas as pd

from kecho import bvar
from kecho.model import DIGITS, baseline, dummies, fit, rnd
from kecho.panel import assemble

FIRST = "2014-12"                  # 첫 원점 E. 마지막 원점 = 전체 패널 끝 − 1달
KS = (1, 3, 6, 12)                 # k개월 앞 = E+k 전망 = 기준 전망의 h = k − 1
EXCLUDE = ["2020-03", "2020-12"]   # ex_covid 표에서 뺄 대상 달(양끝 포함)
BENCH = ("rw", "rw_drift", "ar1")
LIMITS = [
    "실시간 vintage가 아니라 최신(개정 후) 값으로 평가한다: 당시 예측자가 본 숫자와 다르다",
    "DB에 vintage가 하나뿐이라 개정 효과를 볼 수 없다",
    "예측구간은 충격의 불확실성만 반영하고 계수 추정 오차는 뺀다",
    "RMSE 차이의 검정(Diebold–Mariano)은 조합마다 따로 한 것이다. 여러 조합을 한꺼번에 보면 우연히 유의한 조합이 나온다",
    "축소 강도(lambda, tau)는 문헌의 표준값으로 고정했다. 원점마다 다시 고르지 않는다",
]


def ar1(y, idx, steps):
    """y_t를 상수·월 더미 11개·y_{t−1}에 OLS(둘째 달부터) → steps달 반복 전망 (steps,). idx = y의 월 PeriodIndex."""
    X = np.column_stack([np.ones(len(y) - 1), dummies(idx[1:]), y[:-1]])
    b = np.linalg.lstsq(X, y[1:], rcond=None)[0]
    fut = pd.period_range(idx[-1] + 1, periods=steps, freq="M")
    out = [y[-1]]
    for d in np.column_stack([np.ones(steps), dummies(fut)]) @ b[:-1]:
        out.append(d + b[-1] * out[-1])
    return np.array(out[1:])


def bench(df):
    """E까지의 패널 → {기준모형: (len(KS), 변수)}. rw = E 값, rw_drift = E 값 + k·(표본 월평균 변화), ar1."""
    y, k = df.to_numpy(), np.array(KS)
    return {"rw": np.tile(y[-1], (len(k), 1)),
            "rw_drift": y[-1] + k[:, None] * (y[-1] - y[0]) / (len(y) - 1),
            "ar1": np.column_stack([ar1(y[:, i], df.index, max(KS))[k - 1] for i in range(y.shape[1])])}


def at(raw, E, spec):
    """원점 E(월 Period): 원자료를 E에서 자른 패널로 적합·전망. 패널이 E에서 끝나지 않으면 None(건너뜀).
    → (VAR 결과, {bvar, var, rw, rw_drift, ar1, lo68, hi68, lo90, hi90: (len(KS), 변수)}). 구간은 BVAR 것."""
    df = assemble(raw, str(E))[0]
    if df.index[-1] != E:
        return None
    res = fit(df, spec)
    var = baseline(res, df, spec)[1]
    _, mean, lo68, hi68, lo90, hi90 = bvar.forecast(*bvar.fit(df, spec), df, spec)
    h = np.array(KS) - 1
    return res, dict(bench(df), var=var[h], bvar=mean[h], lo68=lo68[h], hi68=hi68[h], lo90=lo90[h], hi90=hi90[h])


def dm(e1, e2, k):
    """Diebold–Mariano t값(Harvey–Leybourne–Newbold 보정). e1·e2 = 원점 순서의 예측 오차. d = e1² − e2².
    음수 = e1 모형이 낫다. 장기 분산 g = γ0 + 2·Σ_{j<k} γj(사각 윈도우)가 0 이하이거나 표본이 모자라면 None."""
    d = np.asarray(e1) ** 2 - np.asarray(e2) ** 2
    n = len(d)
    c = d - d.mean() if n else d
    g = c @ c / n + 2 * sum(c[j:] @ c[:-j] / n for j in range(1, k)) if n else 0
    f = (n + 1 - 2 * k + k * (k - 1) / n) / n if n else 0
    if g <= 0 or f <= 0:
        return None
    return float(d.mean() / np.sqrt(g / n) * np.sqrt(f))


def scores(fc, actual, keep):
    """fc = {bvar, var, 기준모형, lo68, hi68, lo90, hi90: (원점, k, 변수)}, actual 같은 모양(NaN = 아직 없음),
    keep (원점, k) = 넣을 대상. → n, 방법별 RMSE, BVAR/그 모형 RMSE 비율, DM t값(없으면 NaN), BVAR 구간의 68%·90% 포함률. 각 (k, 변수)."""
    ok = ~np.isnan(actual) & keep[:, :, None]
    n = ok.sum(0)

    def mean(x):
        return np.where(ok, x, 0).sum(0) / n
    err = {m: fc[m] - actual for m in ("bvar", "var") + BENCH}
    rmse = {m: np.sqrt(mean(e ** 2)) for m, e in err.items()}
    # ponytail: ex_covid는 뺀 달의 원점을 지우고 남은 오차를 이어 붙여 DM을 낸다(빠진 구간 양옆이 인접한 것으로 취급된다).
    t = {m: np.array([[np.nan if x is None else x for x in (
            dm(err["bvar"][:, j, i][ok[:, j, i]], err[m][:, j, i][ok[:, j, i]], KS[j]) for i in range(actual.shape[2]))]
                      for j in range(actual.shape[1])]) for m in BENCH + ("var",)}
    return {"n": n, "rmse": rmse, "ratio": {m: rmse["bvar"] / rmse[m] for m in BENCH + ("var",)}, "dm": t,
            "cover68": mean((fc["lo68"] <= actual) & (actual <= fc["hi68"])),
            "cover90": mean((fc["lo90"] <= actual) & (actual <= fc["hi90"]))}


def evaluate(raw, spec):
    """raw = panel.load 결과(DB는 한 번 읽고 원점마다 메모리에서 자른다) → validation dict(반올림).
    원점 E = FIRST ~ 전체 패널 끝 − 1달. statsmodels 경고는 여기서 따로 모은다(최상위 warnings는 그대로)."""
    # ponytail: 원점마다 같은 최신(개정 후) 원자료를 E에서 자를 뿐이다(유사 실시간). vintage가 쌓이면(ALFRED 등)
    # 원점마다 load(con, ids, when=E 당시 날짜)로 읽어 실시간 평가로 바꾼다.
    full, imputed = assemble(raw)
    y = full.to_numpy()
    nan = np.full(y.shape[1], np.nan)
    done, skipped, lags, unstable, fcs, act, tgt = [], [], [], 0, [], [], []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for E in pd.period_range(FIRST, full.index[-1] - 1, freq="M"):
            r = at(raw, E, spec)
            if r is None:
                skipped.append(str(E))
                continue
            res, f = r
            i = full.index.get_loc(E)
            done.append(str(E))
            lags.append(int(res.k_ar))
            unstable += not res.is_stable()
            fcs.append(f)
            act.append([y[i + k] if i + k < len(y) else nan for k in KS])
            tgt.append([str(E + k) for k in KS])
    fc = {m: np.array([f[m] for f in fcs]) for m in fcs[0]}
    act, tgt = np.array(act), np.array(tgt)
    keep = {"all": np.ones(tgt.shape, bool), "ex_covid": ~((tgt >= EXCLUDE[0]) & (tgt <= EXCLUDE[1]))}

    def table(s):
        return {v: {"n": s["n"][:, i].tolist(),
                    "rmse": {m: rnd(a[:, i]) for m, a in s["rmse"].items()},
                    "ratio": {m: rnd(a[:, i]) for m, a in s["ratio"].items()},
                    "dm": {m: [None if np.isnan(x) else round(float(x), DIGITS) for x in a[:, i]] for m, a in s["dm"].items()},
                    "cover68": rnd(s["cover68"][:, i]), "cover90": rnd(s["cover90"][:, i])}
                for i, v in enumerate(spec["variables"])}
    return {
        "method": "확장 윈도우 유사 표본 외 평가: 원점 E마다 E까지의 원자료로 패널을 다시 만들어 기준 전망(BVAR)을 재적합하고"
                  "(비교용 VAR은 시차도 AIC로 재선택), E+k 전망을 전체 패널의 실현값과 비교",
        "origins": {"first": done[0], "last": done[-1], "n": len(done), "skipped": skipped},
        "targets": {"first": str(tgt[0, 0]), "last": str(full.index[-1])},
        "horizons": list(KS),            # k: E+k 전망 = 기준 전망의 h = k − 1. 표의 리스트는 이 순서
        "exclude_targets": EXCLUDE,      # ex_covid 표에서 뺀 대상 달(양끝 포함)
        "imputed_targets": [list(x) for x in imputed if x[1] >= tgt[0, 0]],  # 실현값 중 보간한 값
        "bvar": spec["bvar"],
        "benchmarks": {"rw": "무변화: E 값", "rw_drift": "E 값 + k × (2000-01~E 월평균 변화)",
                       "ar1": "변수별 수준 AR(1), 상수·월 더미 11개, k번 반복",
                       "var": "축소하지 않은 VAR(충격 반응을 내는 모형). 시차는 원점마다 AIC로 다시 고른다"},
        "units": "모형 단위: log 변수는 100·ln(수준), 금리는 %p. ratio = BVAR RMSE / 그 모형 RMSE (>1이면 BVAR이 짐). "
                 "dm = Diebold–Mariano t값(음수 = BVAR이 낫다)",
        "lag_order": {str(p): lags.count(p) for p in sorted(set(lags))},  # 비교용 VAR의 AIC 선택 시차: 원점 수
        "unstable": unstable,            # 비교용 VAR의 동반행렬 고유값 절댓값이 1보다 큰 것이 있는 원점 수(is_stable() 거짓)
        "warnings": sorted({"%s: %s" % (w.category.__name__, w.message) for w in caught}),
        "all": table(scores(fc, act, keep["all"])),
        "ex_covid": table(scores(fc, act, keep["ex_covid"])),
        "limits": LIMITS,
    }


def show(val, spec):
    """python -m kecho.model 요약 출력."""
    o, t = val["origins"], val["targets"]
    print("\n표본 외 검증  원점 E %s ~ %s  n %d  건너뜀 %d (%s)  대상 %s ~ %s  k개월 앞 = E+k (h = k−1)" % (
        o["first"], o["last"], o["n"], len(o["skipped"]), ", ".join(o["skipped"]) or "-", t["first"], t["last"]))
    b = val["bvar"]
    print("기준 전망 BVAR  시차 %d  lambda %g  tau %g" % (b["lags"], b["lambda"], b["tau"]))
    print("비교용 VAR 시차(AIC) %s  불안정 원점 %d/%d  보간된 실현값 %s  경고 %s" % (
        ", ".join("%s:%d" % x for x in val["lag_order"].items()), val["unstable"], o["n"],
        ", ".join("%s %s" % tuple(x) for x in val["imputed_targets"]) or "-", "; ".join(val["warnings"]) or "-"))
    ks, ms = val["horizons"], BENCH + ("var",)
    print("\n검증(전체 대상): BVAR RMSE(모형 단위), RMSE 비율 BVAR/그 모형(>1 = BVAR이 짐, * = DM |t| ≥ 1.96), 68%·90% 구간 포함률")
    for j, k in enumerate(ks):
        print("k=%-2d n %-4d %9s %7s %7s %7s %7s %6s %6s" % (
            k, val["all"][spec["variables"][0]]["n"][j], "RMSE", "/rw", "/drift", "/ar1", "/var", "68%", "90%"))
        for v in spec["variables"]:
            r = val["all"][v]
            star = lambda m: "%5.2f%s" % (r["ratio"][m][j], "*" if r["dm"][m][j] is not None and abs(r["dm"][m][j]) >= 1.96 else " ")  # noqa: E731
            print("  %-10s %9.3f %s %6.2f %6.2f" % (v, r["rmse"]["bvar"][j], " ".join(star(m) for m in ms), r["cover68"][j], r["cover90"][j]))
    ex = val["ex_covid"]
    print("\n검증(대상 %s~%s 제외): RMSE 비율 BVAR/rw BVAR/rw_drift BVAR/ar1 BVAR/var" % tuple(val["exclude_targets"]))
    print("%-12s" % "" + "".join("%-30s" % ("k=%d n %d" % (k, ex[spec["variables"][0]]["n"][j])) for j, k in enumerate(ks)))
    for v in spec["variables"]:
        print("%-12s" % v + "".join("%-30s" % " ".join("%5.2f" % ex[v]["ratio"][m][j] for m in ms)
                                    for j in range(len(ks))))
