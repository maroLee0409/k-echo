"""VAR 적합 → 외부 도구(proxy-SVAR) 식별 정규화 IRF, 기준 전망은 BVAR(bvar.py)(+ 일별 사건 연구, events.py)
→ 아티팩트 data/models/{version}.json과 포인터 data/models/current(그 version 문자열만).

실행: cd backend && .venv/bin/python -m kecho.model
모델 폴더: 환경변수 KECHO_MODELS, 없으면 <저장소>/data/models
"""
import hashlib
import json
import os
import sqlite3
import time
import warnings

import numpy as np
import pandas as pd
from statsmodels.regression.linear_model import OLS
from statsmodels.tsa.api import VAR
from statsmodels.tsa.vector_ar.var_model import ma_rep

from kecho import panel as panel_py
from kecho.ingest import ROOT, asof
from kecho.panel import START, load, panel
from kecho.series import SERIES

SPEC = {
    "variables": ["us_ip", "us_cpi", "us_rate", "kr_fx", "kr_rate", "kr_cpi", "kr_cons", "kr_inv"],
    "shock": "us_rate",
    "shock_size": 0.25,          # %p = 25bp
    "instrument": "us_mps",      # shock 식별 도구. 패널 밖(들쭉날쭉한 끝 규칙이 VAR 표본을 자르지 않게)
    # 도구 결측으로 취급하는 달 구간들(양끝 포함).
    # 2008-07~2009-06: 금융위기 정점. Nakamura–Steinsson(2018)의 관례를 따른다. 이 달들의 잔차는 큰 서프라이즈와
    #   겹친 비통화 충격(리먼)이 지배한다(이 구간을 넣으면 2008-09·10 두 달이 us_ip·kr_fx 공분산의 절반 이상).
    # 2020-03~2020-12: 원자료 작성자가 MPS_ORTH를 계산하지 않고 쓰지 말라고 권고한 구간.
    "instrument_exclude": [["2008-07", "2009-06"], ["2020-03", "2020-12"]],
    "with_crisis_exclude": [["2020-03", "2020-12"]],  # 비교 블록 with_crisis의 제외 구간(위기 구간 포함 = 2차 결과)
    "kappa": "us_mps_kappa",     # 정규화 상수: 발표 30분 윈도우 2년물 변화를 도구에 회귀한 기울기
    "maxlags": 6,
    "ic": "aic",
    "horizons": 12,
    "sample_start": START,
    "robustness_end": "2019-12",
    "seasonal_dummies": True,
    "boot_block": 20,            # 이동 블록 길이(개월)
    "boot_reps": 1000,
    "boot_seed": 0,
    "bvar": {"lags": 6, "lambda": 0.2, "tau": 1.0},   # 기준 전망 BVAR: 시차, Minnesota 전체 축소 강도, 계수 합 사전분포 축소 강도
    "split": "2014-12",          # 기간별 안정성: 이 달부터를 뒤 기간으로 본다(기준 전망 검증의 첫 원점과 같은 달)
}
DIGITS = 6
ARTIFACT_SCHEMA = 11 # 아티팩트 형식(2 = event_study 블록, 3 = event_studies 블록 추가, 4 = 결과변수 12개와 경제주체 분류, 5 = 월간 국소투영 블록 monthly_lp, 6 = 기준 전망 BVAR, 검증의 DM, 사건 연구의 표본 외 검증·기간별 안정성, 7 = 새 분류 체계(시장 + 가계·기업·정부·국민)와 월간 경제주체 지표, 8 = echo 블록(유사 사건 검색), 9 = 큰 폭 변동 블록, 10 = 텍스트 기반 유사 사건(text), 11 = 큰 폭 변동의 전체 관측일 모형(big.plain)과 사건의 p_plain). API는 schema가 이 값이 아닌 아티팩트를 받지 않는다
ASSUMPTIONS = [  # 화면에 명시할 가정(아티팩트 assumptions)
    "선형·대칭: +25bp와 −25bp는 부호만 반대이고 50bp는 25bp의 2배다. 큰 충격이나 위기 국면의 비선형성은 잡지 못한다.",
    "입력은 예상 밖 성분이다: FOMC 발표 직후 30분간 2년물 금리가 움직인 폭(bp). 시장이 이미 반영한 인상은 충격 0이다.",
    "금리·환율은 월평균이라 발표 당월 반응에는 발표 이후 남은 일수만큼만 반영된다.",
    "계수는 표본 기간 평균이다. 한국은행의 대응 방식이 바뀌면 맞지 않는다.",
    "소비·투자는 월간 지수(소매판매액지수·설비투자지수)이며 국민계정 수치가 아니다.",
    "결과는 조건부 시나리오이며 확정적 전망이나 투자 조언이 아니다.",
]


def dummies(idx):
    """2~12월 더미 11개(1월 기준). idx는 월간 PeriodIndex."""
    return (idx.month.to_numpy()[:, None] == np.arange(2, 13)).astype(float)


def fit(df, spec):
    """수준 VAR, 상수 포함, 시차는 ic로 maxlags까지에서 선택. 월 더미는 외생변수."""
    exog = dummies(df.index) if spec["seasonal_dummies"] else None
    # ponytail: 블록 외생성 미부과(비제약 VAR) → 한국 변수 시차가 미국 식에 들어가 소국 가정이 깨질 수 있다.
    # 강제하려면 미국 식의 한국 계수를 0으로 묶은 제약 추정(SUR/GLS)으로 교체.
    return VAR(df.to_numpy(), exog=exog).fit(maxlags=spec["maxlags"], ic=spec["ic"], trend="c")


def irf(res, spec):
    """비교용 촐레스키(변수 순서) 직교 IRF 중 shock 열, 당월 shock 자기 반응 = shock_size로 정규화. (평균, SE) 각 (h+1, 변수)."""
    j = spec["variables"].index(spec["shock"])
    ir = res.irf(spec["horizons"])
    c = spec["shock_size"] / ir.orth_irfs[0, j, j]
    # ponytail: 정규화 상수 c를 고정값으로 보고 점근 SE에 곱한다(c의 추정 오차 무시, 그래서 당월 shock 자기 반응에도 SE가 남는다).
    # 부트스트랩으로 정규화까지 다시 뽑으면 해결.
    return ir.orth_irfs[:, :, j] * c, ir.stderr(orth=True)[:, :, j] * c


def response(res, z, spec, kappa):
    """외부 도구 식별 정규화 IRF (h+1, 변수). z = res.resid 행에 맞춘 도구 값(없는 달 NaN, 0은 관측치).

    당월 영향 s = (shock_size / kappa)·Cov(u, z) / Var(z): z가 있는 달에서, 그 표본 평균을 빼고 계산.
    kappa = 도구 1단위가 발표 윈도우에서 2년물을 움직이는 폭이라, 충격 = 발표 윈도우에서 2년물을 shock_size만큼
    움직이는 서프라이즈. 월평균 shock 변수의 당월 반응은 고정되지 않는다. IRF_h = Φ_h s (축약형 MA 표현).
    """
    ok = ~np.isnan(z)
    zc = z[ok] - z[ok].mean()
    c = zc @ (res.resid[ok] - res.resid[ok].mean(0))
    return ma_rep(res.coefs, spec["horizons"]) @ (spec["shock_size"] / kappa * c / (zc @ zc))


def first_stage(u, z):
    """도구 관련성: shock 변수 잔차 u를 상수와 z에 회귀. R², 보통 F, 이분산 강건(HC1) F."""
    m = OLS(u, np.column_stack([np.ones(len(z)), z]))
    plain = m.fit()
    return {"r2": float(plain.rsquared), "F": float(plain.fvalue), "F_robust": float(m.fit(cov_type="HC1").fvalue)}


def resample(u, z, block, reps, rng):
    """이동 블록 재표본 reps개: (잔차 행, 도구 값) 쌍을 길이 block 블록째 뽑아 이어 붙이고 T개로 자른다.
    도구 없는 달은 NaN 그대로 따라간다. 잔차는 블록 내 위치별 평균을 빼서 부트스트랩 기댓값을 0으로
    맞춘다(Jentsch–Lunsford 2019). (reps, T, K), (reps, T)."""
    T = len(u)
    starts = rng.integers(0, T - block + 1, size=(reps, -(-T // block)))
    idx = (starts[:, :, None] + np.arange(block)).reshape(reps, -1)[:, :T]
    centre = np.array([u[s:s + T - block + 1].mean(0) for s in range(block)])
    return u[idx] - centre[np.arange(T) % block], z[idx]


def rebuild(res, df, U, spec):
    """추정 계수로 데이터를 재귀 생성 (reps, 월, K). 처음 k_ar달은 실제 값, 상수·월 더미는 실제 달의 것.
    U = (reps, 월 − k_ar, K) 잔차."""
    p, y = res.k_ar, df.to_numpy()
    x = np.ones((len(y), 1))
    if spec["seasonal_dummies"]:
        x = np.column_stack([x, dummies(df.index)])
    det = x @ res.coefs_exog.T
    Y = np.empty((len(U),) + y.shape)
    Y[:, :p] = y[:p]
    for t in range(p, len(y)):
        Y[:, t] = det[t] + U[:, t - p] + sum(Y[:, t - 1 - i] @ res.coefs[i].T for i in range(p))
    return Y


def bootstrap(res, df, z, spec, kappa):
    """이동 블록 부트스트랩 정규화 IRF 표본 (reps, h+1, 변수). z = res.resid 행에 맞춘 도구.
    재적합은 시차를 res.k_ar로 고정하고 statsmodels로 한다(1회 ~1ms라 numpy로 바꿀 이유가 없다)."""
    U, Z = resample(res.resid, z, spec["boot_block"], spec["boot_reps"], np.random.default_rng(spec["boot_seed"]))
    fixed = dict(spec, maxlags=res.k_ar, ic=None)
    # ponytail: kappa는 고정값으로 둔다(발표 단위 회귀의 표본 오차, 상대 약 6%를 구간에서 뺀다).
    # 개선: 발표 데이터도 함께 재표본해 복제마다 kappa를 다시 추정.
    return np.array([response(fit(pd.DataFrame(y, index=df.index), fixed), zb, spec, kappa)
                     for y, zb in zip(rebuild(res, df, U, spec), Z)])


def bands(draws):
    """백분위 구간: 68% = 16~84, 90% = 5~95."""
    lo90, lo68, hi68, hi90 = np.percentile(draws, [5, 16, 84, 95], axis=0)
    return {"lo68": lo68, "hi68": hi68, "lo90": lo90, "hi90": hi90}


def identify(res, df, z, spec, kappa):
    """외부 도구 식별. z = df 행에 맞춘 도구 값(없으면 NaN). (정규화 IRF 점추정, 구간 dict, 식별 정보 dict).
    식별 표본 = VAR 잔차와 도구 값이 둘 다 있는 달. 월간 1단계(나누는 값이 아니라 월간 데이터가 말해 주는
    정도의 진단)의 robust F < 10이면 경고."""
    zr = z[res.k_ar:]
    ok = ~np.isnan(zr)
    if not ok.any():
        raise ValueError("%s: VAR 잔차와 겹치는 달이 없다" % spec["instrument"])
    months = df.index[res.k_ar:][ok]
    fs = first_stage(res.resid[ok, spec["variables"].index(spec["shock"])], zr[ok])
    if fs["F_robust"] < 10:
        warnings.warn("weak instrument %s~%s (제외 %s): 1단계 robust F %.2f < 10" % (
            months[0], months[-1], ", ".join("%s~%s" % tuple(r) for r in spec["instrument_exclude"]), fs["F_robust"]))
    info = {"method": "proxy SVAR (external instrument)",
            "instrument": spec["instrument"],
            "instrument_exclude": spec["instrument_exclude"],
            "sample": {"start": str(months[0]), "end": str(months[-1])},
            "n": int(ok.sum()),
            "n_nonzero": int((zr[ok] != 0).sum()),
            "first_stage": {k: round(v, DIGITS) for k, v in fs.items()},
            "bootstrap": {"method": "moving block, Jentsch-Lunsford (2019)", "block": spec["boot_block"],
                          "reps": spec["boot_reps"], "seed": spec["boot_seed"]}}
    return response(res, zr, spec, kappa), bands(bootstrap(res, df, zr, spec, kappa)), info


def baseline(res, df, spec):
    """축소하지 않은 VAR의 무조건부 전망 h=0..horizons(h=0 = 표본 다음 달). 기준 전망은 bvar.forecast이고, 이것은 검증의 비교 모형 var.
    (기간 라벨, 평균, 68% 하·상, 90% 하·상)."""
    steps = spec["horizons"] + 1
    fut = pd.period_range(df.index[-1] + 1, periods=steps, freq="M")
    ex = dummies(fut) if spec["seasonal_dummies"] else None
    y0 = df.to_numpy()[-res.k_ar:]
    # ponytail: 구간은 충격 MSE만 반영하고 계수 추정 오차는 뺀다(statsmodels는 exog가 있으면 'auto' 미지원).
    # 필요하면 부트스트랩 예측구간으로 교체.
    mean, lo68, hi68 = res.forecast_interval(y0, steps, alpha=0.32, exog_future=ex)
    _, lo90, hi90 = res.forecast_interval(y0, steps, alpha=0.10, exog_future=ex)
    return [str(p) for p in fut], mean, lo68, hi68, lo90, hi90


def rnd(a):
    return [round(float(x), DIGITS) for x in a]


def by_var(spec, **cols):
    """{변수: {이름: 반올림 리스트}}. cols 값은 (h, 변수) 배열."""
    return {v: {k: rnd(a[:, i]) for k, a in cols.items()} for i, v in enumerate(spec["variables"])}


def instrument(zd, idx, ranges):
    """도구 {달: 값}을 idx 달에 맞춘 배열. 값이 없는 달과 ranges([시작, 끝] 목록, 양끝 포함) 안의 달은 NaN."""
    return np.array([np.nan if any(lo <= str(p) <= hi for lo, hi in ranges) else zd.get(str(p), np.nan) for p in idx])


def version(spec, df, zs, kappa, daily, meta=None, monthly=None):
    """sha256(스펙 + 패널 값 + 블록별로 쓴 도구 값(제외 후) + (kappa 달, kappa) + 사건 연구 원자료 daily(일별 결과
    시리즈와 모든 사건 계열) + panel.py·model.py·validate.py·events.py·lp.py·bvar.py·echo.py·big.py·embed.py·series.py 소스 + 월간 국소투영이 읽은 월간 원자료 monthly(있으면) + meta(있으면: 사건 계열의 표시 이름·출처와
    이슈 검토 반영, 유사 사건 검색이 읽은 분기 원자료 qtr, 텍스트 기반 유사 사건이 읽은 임베딩·발표문의 해시 text)) 앞 12자리."""
    h = hashlib.sha256(json.dumps(spec, sort_keys=True).encode())
    h.update(df.to_csv().encode())
    h.update(repr([z.tolist() for z in zs]).encode())
    h.update(repr(kappa).encode())
    h.update(repr(daily).encode())
    if monthly is not None:
        h.update(repr(monthly).encode())
    here = os.path.dirname(__file__)
    for f in (panel_py.__file__, __file__, os.path.join(here, "validate.py"), os.path.join(here, "events.py"),
              os.path.join(here, "lp.py"), os.path.join(here, "bvar.py"), os.path.join(here, "echo.py"), os.path.join(here, "big.py"), os.path.join(here, "embed.py"),
              os.path.join(here, "series.py")):
        with open(f, "rb") as fh:
            h.update(fh.read())
    if meta is not None:
        h.update(json.dumps(meta, sort_keys=True).encode())
    return h.hexdigest()[:12]


def build(con, when=None, spec=SPEC):
    """패널·도구 → 적합 → 아티팩트 dict. when=None이면 DB의 최신 vintage. 같은 DB·코드면 같은 결과."""
    from kecho import big, bvar, echo, embed, events, lp  # bvar·validate·events·echo·big·embed가 이 모듈을 가져다 쓴다: 순환 import를 피해 여기서
    from kecho.validate import evaluate
    if when is None:
        when = con.execute("SELECT MAX(vintage) FROM observation").fetchone()[0]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        df, imputed = panel(con, spec["variables"], when)
        zd = asof(con, spec["instrument"], when)
        z = instrument(zd, df.index, spec["instrument_exclude"])
        zc = instrument(zd, df.index, spec["with_crisis_exclude"])
        kd = asof(con, spec["kappa"], when)
        if not kd:
            raise ValueError("%s: %s 기준 값이 없다" % (spec["kappa"], when))
        kp = max(kd)  # 가장 최근 달의 값
        norm = {"method": "shock_size/kappa x Cov(u,z)/Var(z); kappa = 발표 30분 윈도우 회귀 %s (FOMC 발표)"
                          % SERIES[spec["kappa"]][1].rsplit("/", 1)[1],
                "kappa": round(kd[kp], DIGITS), "period": kp}
        res = fit(df, spec)
        mean, se = irf(res, spec)
        pmean, pband, ident = identify(res, df, z, spec, kd[kp])
        pmean_c, pband_c, ident_c = identify(res, df, zc, dict(spec, instrument_exclude=spec["with_crisis_exclude"]), kd[kp])
        periods, bm, lo68, hi68, lo90, hi90 = bvar.forecast(*bvar.fit(df, spec), df, spec)  # 기준 전망 = BVAR(반응은 위 VAR에서)
        pre = df.loc[:spec["robustness_end"]]
        res_pre = fit(pre, spec)
        mean_pre, se_pre = irf(res_pre, spec)
        pmean_pre, pband_pre, ident_pre = identify(res_pre, pre, z[:len(pre)], spec, kd[kp])
    daily = events.load(con, when)
    adjusted, reviewed = events.apply(daily, events.review(con))  # 이슈 검토(승인·기각)를 사건 목록에 반영
    monthly = lp.load(con, when)  # 월간 국소투영이 읽는 월간 원자료
    qtr = echo.load(con, when)  # 유사 사건 검색이 읽는 분기 원자료
    ech = echo.block(adjusted, monthly, qtr)  # 유사 사건 검색(사건 유형 6개, 유사 사건 후의 기록과 표본 외 검증)
    embed.attach(ech)  # 텍스트 기반 유사 사건(8단계): 사건마다 tx·doc·lead와 ech["text"]를 적는다. 텍스트 폴더가 없으면 전부 None
    ech["big"] = big.block(ech, adjusted)  # 큰 폭 변동(7단계): 유사 사건 검색의 사건마다 "b"를 적고 워크포워드로 추정한 검증을 수록한다
    kappa_d = events.latest(daily)  # 일별 사건 연구의 환산 배수(JK 발표별 회귀). 월간 식별의 kd[kp]와 다르다
    return {
        "version": version(spec, df, (z, zc), (kp, kd[kp]), daily,
                           {"sources": {t[1]: events.source(t[1]) for t in events.TYPES.values()}, "review": reviewed, "qtr": qtr, "text": embed.digest()}, monthly),
        "schema": ARTIFACT_SCHEMA,
        "spec": spec,
        "data_asof": when,
        "sample": {"start": str(df.index[0]), "end": str(df.index[-1])},
        "n_obs": int(res.nobs),  # 추정에 쓴 관측 수 = 패널 월 수 − 시차
        "lag_order": int(res.k_ar),
        "stable": bool(res.is_stable()),
        "warnings": sorted({"%s: %s" % (w.category.__name__, w.message) for w in caught}),
        # unit = 반응의 단위. log 변수의 기준 전망 값 자체는 100·ln(수준)이다.
        "variables": {v: {"transform": SERIES[v][2],
                          "unit":"percent" if SERIES[v][2] == "log" else "percentage points"}
                      for v in spec["variables"]},
        "imputed": [list(x) for x in imputed],
        "periods": periods,  # h=0..horizons의 달
        "assumptions": ASSUMPTIONS,
        "identification": dict(ident, normalization=norm),
        "irf": by_var(spec, mean=pmean, **pband),  # mean = 점추정, 구간 = 부트스트랩 백분위
        "irf_recursive": by_var(spec, mean=mean, se=se),  # 비교용 촐레스키
        "baseline": by_var(spec, mean=bm, lo68=lo68, hi68=hi68, lo90=lo90, hi90=hi90),
        "pre2020": {
            "sample": {"start": str(pre.index[0]), "end": str(pre.index[-1])},
            "n_obs": int(res_pre.nobs),
            "lag_order": int(res_pre.k_ar),
            "stable": bool(res_pre.is_stable()),
            "identification": dict(ident_pre, normalization=norm),
            "irf": by_var(spec, mean=pmean_pre, **pband_pre),
            "irf_recursive": by_var(spec, mean=mean_pre, se=se_pre),
        },
        # 비교: 같은 축약형, 위기 구간을 빼지 않은 식별(with_crisis_exclude만 제외)
        "with_crisis": {
            "identification": dict(ident_c, normalization=norm),
            "irf": by_var(spec, mean=pmean_c, **pband_c),
        },
        "event_study": events.block(adjusted, spec, kappa_d),  # 일별 사건 연구(같은 제외 구간, 일별 kappa, 경고도 따로)
        "event_studies": events.studies(adjusted, spec, kappa_d, reviewed),  # 유형별(us_mp = event_study와 같은 숫자)
        "monthly_lp": lp.block(adjusted, monthly, spec, kappa_d),  # 월간 국소투영(유형 energy·us_mp)
        "echo": ech,  # 유사 사건 검색 + 큰 폭 변동(big)
        "validation": evaluate(load(con, spec["variables"], when), spec),  # 기준 전망의 표본 외 평가(경고도 따로)
    }


def dumps(art):
    return json.dumps(art, ensure_ascii=False, indent=1, allow_nan=False) + "\n"


def scale(irf_v, k):
    """저장된 백분위 구간 IRF(mean, lo68, hi68, lo90, hi90) × k. k < 0이면 아래·위가 뒤바뀌므로 다시 정렬한다."""
    r = {x: np.array(irf_v[x]) * k for x in ("mean", "lo68", "hi68", "lo90", "hi90")}
    return {"response": r["mean"].tolist(),
            "lo68": np.minimum(r["lo68"], r["hi68"]).tolist(), "hi68": np.maximum(r["lo68"], r["hi68"]).tolist(),
            "lo90": np.minimum(r["lo90"], r["hi90"]).tolist(), "hi90": np.maximum(r["lo90"], r["hi90"]).tolist()}


def scale_se(irf_v, k):
    """(mean, se) IRF(재귀 식별, 사건 연구) × k. 구간 = 반응 ± 1·SE(68%), ± 1.645·SE(90%), SE는 |k|배."""
    m, se = np.array(irf_v["mean"]) * k, np.array(irf_v["se"]) * abs(k)
    return {"response": m.tolist(), "lo68": (m - se).tolist(), "hi68": (m + se).tolist(),
            "lo90": (m - 1.645 * se).tolist(), "hi90": (m + 1.645 * se).tolist()}


def simulate(art, shock_bp):
    """충격 shock_bp(bp)의 시나리오. 순수 함수(DB·재적합 없음), 선형: 반응·구간 = 저장값 × k, k = shock_bp / 25.

    시나리오 = 기준 전망 평균 + 반응. comparisons = 비교 블록(재귀 식별, 위기 구간 포함, 2019-12까지)의 반응·구간.
    event_study = 일별 사건 연구의 k영업일 반응·구간(주 표본, 위기 구간 포함)과 회귀의 발표 수 n·R² r2(충격과 무관),
    리스트는 horizons 순서.
    """
    k = shock_bp / (art["spec"]["shock_size"] * 100)
    vs = art["spec"]["variables"]
    ev = art["event_study"]
    out = {}
    for v in vs:
        r, b = scale(art["irf"][v], k), art["baseline"][v]
        out[v] = dict(r, baseline=b, scenario=(np.array(b["mean"]) + np.array(r["response"])).tolist())
    return {"version": art["version"], "data_asof": art["data_asof"], "shock_bp": shock_bp,
            "periods": art["periods"], "variables": out,
            "comparisons": {"recursive": {v: scale_se(art["irf_recursive"][v], k) for v in vs},
                            "with_crisis": {v: scale(art["with_crisis"]["irf"][v], k) for v in vs},
                            "pre2020": {v: scale(art["pre2020"]["irf"][v], k) for v in vs}},
            "event_study": {"horizons": ev["horizons"],
                            "main": {o: dict(scale_se(r, k), n=r["n"], r2=r["r2"]) for o, r in ev["irf"].items()},
                            "with_crisis": {o: dict(scale_se(r, k), n=r["n"], r2=r["r2"])
                                            for o, r in ev["irf_with_crisis"].items()}}}


def models_dir():
    return os.environ.get("KECHO_MODELS") or os.path.join(ROOT, "data", "models")


def save(art, folder):
    """folder에 {version}.json을 쓰고 포인터 current를 그 version으로 바꾼다. 아티팩트 경로를 돌려준다."""
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, art["version"] + ".json")
    with open(out, "w", encoding="utf-8") as f:
        f.write(dumps(art))
    with open(os.path.join(folder, "current"), "w", encoding="utf-8") as f:  # 아티팩트를 다 쓴 뒤에
        f.write(art["version"])
    return out


def main():
    path = os.environ.get("KECHO_DB") or os.path.join(ROOT, "data", "kecho.sqlite")
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)  # 읽기 전용
    t0 = time.perf_counter()
    art = build(con)
    secs = time.perf_counter() - t0
    con.close()
    out = save(art, models_dir())
    pre = art["pre2020"]
    print("version   %s  (%s, current 갱신)" % (art["version"], out))
    print("data_asof %s" % art["data_asof"])
    print("sample    %s ~ %s  n_obs %d  lag %d  stable %s" % (
        art["sample"]["start"], art["sample"]["end"], art["n_obs"], art["lag_order"], art["stable"]))
    bv = art["spec"]["bvar"]
    print("기준 전망 BVAR  시차 %d  lambda %g  tau %g (충격 반응은 위 VAR)" % (bv["lags"], bv["lambda"], bv["tau"]))
    print("pre2020   %s ~ %s  n_obs %d  lag %d  stable %s" % (
        pre["sample"]["start"], pre["sample"]["end"], pre["n_obs"], pre["lag_order"], pre["stable"]))
    crisis = art["with_crisis"]
    for name, blk in (("식별", art), ("식별 pre", pre), ("식별 위기포함", crisis)):
        i, fs = blk["identification"], blk["identification"]["first_stage"]
        print("%-9s %s, 도구 %s (제외 %s), %s ~ %s  n %d  도구≠0 %d  월간 1단계(진단) R² %.4f  F %.2f  robust F %.2f" % (
            name, i["method"], i["instrument"], ", ".join("%s~%s" % tuple(r) for r in i["instrument_exclude"]),
            i["sample"]["start"], i["sample"]["end"], i["n"], i["n_nonzero"], fs["r2"], fs["F"], fs["F_robust"]))
    nm = art["identification"]["normalization"]
    print("정규화    kappa %.6f (%s, 마지막 발표 달 %s): %s" % (nm["kappa"], art["spec"]["kappa"], nm["period"], nm["method"]))
    from kecho.events import KAPPA
    print("일별 kappa %.6f (%s): 일별 사건 연구의 환산 배수" % (art["event_study"]["normalization"]["kappa"], KAPPA))
    s, size = art["spec"]["shock"], art["spec"]["shock_size"]
    print("%-9s h=0 반응 / %.2f = %.3f (주), %.3f (pre2020), %.3f (with_crisis)" % (
        s, size, art["irf"][s]["mean"][0] / size, pre["irf"][s]["mean"][0] / size, crisis["irf"][s]["mean"][0] / size))
    b = art["identification"]["bootstrap"]
    print("bootstrap %s, block %d, reps %d, seed %d" % (b["method"], b["block"], b["reps"], b["seed"]))
    print("imputed   %s" % (", ".join("%s %s" % tuple(x) for x in art["imputed"]) or "-"))
    print("warnings  %s" % ("; ".join(art["warnings"]) or "-"))
    print("runtime   %.1fs (build)" % secs)
    hs = (0, 1, 3, 6, 12)
    band = lambda r, h: "%+.3f [%+.3f, %+.3f]" % (r["mean"][h], r["lo68"][h], r["hi68"][h])  # noqa: E731
    for title, irfs, cell in (
            ("외부 도구 식별: 점추정 [68% 구간]", art["irf"], band),
            ("비교: 위기 구간 포함(with_crisis) 외부 도구 식별: 점추정 [68% 구간]", crisis["irf"], band),
            ("비교: 촐레스키 재귀 식별: 평균 (SE)", art["irf_recursive"],
             lambda r, h: "%+.3f (%.3f)" % (r["mean"][h], r["se"][h]))):
        print("\n%s 충격(외부 도구는 발표 윈도우 2년물 +25bp, 재귀는 월평균 +25bp) 반응, %s" % (art["spec"]["shock"], title))
        print("%-8s %-18s" % ("", "단위") + "".join("%25s" % ("h=%d" % h) for h in hs))
        for v in art["spec"]["variables"]:
            print("%-8s %-18s" % (v, art["variables"][v]["unit"]) + "".join("%25s" % cell(irfs[v], h) for h in hs))
    ev = art["event_study"]
    for title, irfs, smp in (("주 표본", ev["irf"], ev["sample"]), ("위기 구간 포함", ev["irf_with_crisis"], ev["sample_with_crisis"])):
        print("\n일별 사건 연구(%s): 발표 %d개 %s ~ %s (제외 %s), 발표 윈도우 2년물 +25bp 서프라이즈의 k영업일 반응: 평균 (SE) n" % (
            title, smp["n"], smp["start"], smp["end"], ", ".join("%s~%s" % tuple(r) for r in smp["exclude"])))
        print("%-12s %-18s" % ("", "단위") + "".join("%22s" % ("k=%d" % k) for k in ev["horizons"]))
        for o, r in irfs.items():
            print("%-12s %-18s" % (o, ev["outcomes"][o]["unit"]) + "".join(
                "%22s" % ("%+.3f (%.3f) %d" % (r["mean"][j], r["se"][j], r["n"][j])) for j in range(len(ev["horizons"]))))
    print("사건 연구 경고 %s" % ("; ".join(ev["warnings"]) or "-"))
    from kecho.validate import show
    show(art["validation"], art["spec"])
    es = art["event_studies"]
    print("\n유형별 일별 사건 연구(event_studies): 충격 1단위의 k영업일 반응, 평균 (SE) n")
    for t, e in es["types"].items():
        if not e["available"]:
            print("%-7s 없음: %s" % (t, e["reason"]))
            continue
        print("\n%-7s %s, %s·%s, 사건 %d개(all %d) %s ~ %s, 1단위 = %s" % (
            t, e["label"], e["method"], e["rule"], e["n_events"]["main"], e["n_events"]["all"],
            e["sample"]["start"], e["sample"]["end"], e["unit"]))
        print("%-12s %-18s" % ("", "단위") + "".join("%26s" % x for x in ("main k=1", "main k=20", "all k=1", "all k=20")))
        for o in es["outcomes"]:
            print("%-12s %-18s" % (o, es["outcomes"][o]["unit"]) + "".join(
                "%26s" % ("%+.3f (%.3f) %d" % (e[b][o]["mean"][j], e[b][o]["se"][j], e[b][o]["n"][j]))
                for b in ("main", "all") for j in (0, -1)))


if __name__ == "__main__":
    main()
