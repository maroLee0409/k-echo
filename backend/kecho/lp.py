"""월간 국소투영(LP): 충격이 있은 달부터 12개월 뒤까지 월간 지표가 얼마나 움직였는지를 유형별로 추정한다(energy, us_mp).
아티팩트의 monthly_lp 블록.

달 t, 시차 h, 결과 y(log는 100·ln), 충격 s:
  y[t+h] − y[t−1] = a + b_h·s[t] + Σ_{j=1..12}(g_j·Δy[t−j] + d_j·s[t−j]) + 2~12월 더미 + e
NaN이 든 행과 충격 달 t가 제외 구간 안인 행은 뺀다. 표준오차는 HC1. 표시 단위 = 기울기 × c(충격 1단위).
사건 계열(ev_*)은 달별 합(사건 없는 달 0, 마지막 사건 달 후 NaN), 일별 스프레드는 월평균(마지막 달은 덜 찬 달이라 뺀다).
all은 제외 구간을 줄인 추정이다(energy는 제외 없음, us_mp는 2020-03~12만 제외). 비교(variants)는 통제(ctrl)나 충격 계열(raw)만 바꾼 추정이다.
agents는 유형마다 같은 경제주체별 대표 지표(AGENTS) 가운데 그 유형의 결과변수에 없는 것을 주 표본으로 한꺼번에 본 가족이다.
"""
from statistics import NormalDist

import numpy as np
import pandas as pd
from statsmodels.regression.linear_model import OLS

from kecho import events
from kecho.ingest import asof
from kecho.model import dummies, rnd
from kecho.panel import START
from kecho.series import SERIES, UNITS

HORIZONS = list(range(13))   # 개월
TABLE = [0, 1, 3, 6, 12]     # 표에 쓰는 시차(조합 수도 이것으로 센다)
LAGS = 12
PRE = [1, 3, 6]
MDE_FACTOR = 2.8             # 1.96 + 0.84(양측 5%, 검정력 80%)
MONTHLY = ["kr_impp", "kr_impp_oil", "kr_tot", "kr_loan_hh", "kr_loan_firm", "kr_cpi", "kr_rate", "us_rate", "us_mps", "us_mps_kappa",
           "kr_ccsi", "kr_cons", "kr_bsi", "kr_exp", "kr_base", "kr_fxres", "kr_emp", "kr_unemp"]
AGENTS = ("kr_ccsi", "kr_cons", "kr_bsi", "kr_exp", "kr_base", "kr_fxres", "kr_cpi", "kr_emp", "kr_unemp")   # 경제주체 지표 가족: 두 유형이 같은 목록을 본다
AGENTS_NOTE = ("유형마다 미리 정한 전달 경로가 아니라 경제주체별 대표 지표를 한꺼번에 본 것이다. 다중검정 보정 기준(**)은 이 표의 조합 수만으로 따로 정한다. "
               "심리 지수(소비자심리, 기업경기실사)는 그 달 하순에 공표되므로 달 끝에 난 사건은 다음 달 값에 들어간다.")
SPREAD = "kr_spread_aa"      # 저장하지 않는다: 일별 kr_corp_aa_d − kr_rate3_d의 월평균

# 결과변수: id → (표시 이름, 분류, 설명). 변환은 SERIES(스프레드는 level)
OUTCOMES = {
    "kr_impp_oil": ("원유 수입물가(계약통화 기준)", "shock", "한국이 들여오는 원유 가격이다(계약통화, 주로 달러). 유가 충격이 한국의 원유 도입 가격에 실제로 닿는지 본다."),
    "us_rate": ("미국 국채 2년 금리(월평균)", "shock", "서프라이즈가 월평균 금리에서도 보이는지 본다."),
    "kr_impp": ("수입물가(원화 기준)", "firm", "기업이 수입품을 들여올 때 치르는 원화 가격이다(총지수). 환율 변화가 섞여 있다."),
    "kr_cpi": ("소비자물가", "people", "가계가 사는 재화·서비스의 가격이다. 계절조정하지 않은 지수라 월 더미로 계절성을 잡는다."),
    "kr_tot": ("순상품교역조건", "firm", "수출 단가 ÷ 수입 단가다. 내려가면 같은 양을 수출해 살 수 있는 수입이 줄어든다."),
    "kr_rate": ("국고채 3년 금리(월평균)", "market", "일별 결과의 국고채 3년 금리와 같은 금리의 월평균이다."),
    "kr_loan_hh": ("가계대출 금리", "household", "예금은행이 그 달에 새로 내준 가계대출의 평균 금리다."),
    "kr_loan_firm": ("기업대출 금리", "firm", "예금은행이 그 달에 새로 내준 기업대출의 평균 금리다."),
    SPREAD: ("신용 스프레드 AA-(월평균)", "firm", "회사채 AA- 3년 금리 − 국고채 3년 금리의 월평균이다."),
    "kr_ccsi": ("소비자심리지수", "household", "가계가 느끼는 경기·물가·소득 전망을 모은 지수다. 값이 클수록 낙관적이다. 그 달 하순에 공표된다."),
    "kr_cons": ("소매판매", "household", "가계가 사는 소비재의 판매 흐름이다. 계절조정 지수다."),
    "kr_bsi": ("기업경기실사지수(전산업 업황 실적)", "firm", "기업이 체감하는 그 달 업황이다. 값이 클수록 좋다는 응답이 많다. 그 달 하순에 공표된다."),
    "kr_exp": ("수출액(통관)", "firm", "통관 기준 수출액이다. 환율과 세계 수요가 함께 움직인다. 월 더미로 계절성을 잡는다."),
    "kr_base": ("한국은행 기준금리", "government", "한국은행이 정하는 정책금리다. 결정이 있는 달에만 바뀌어 반응이 계단 모양으로 나온다."),
    "kr_fxres": ("외환보유액", "government", "한국은행과 정부가 쥔 외화 자산이다. 환율 대응과 평가액 변동이 함께 들어 있다."),
    "kr_emp": ("고용률", "people", "15세 이상 인구 중 일하는 사람의 비율이다. 계절조정하지 않은 원계열이라 월 더미로 계절성을 잡는다."),
    "kr_unemp": ("실업률", "people", "경제활동인구 중 일자리를 찾지만 구하지 못한 사람의 비율이다. 계절조정하지 않은 원계열이라 월 더미로 계절성을 잡는다."),
}
SHOCK_GROUP = {"label": "충격 확인", "note": "충격이 겨냥한 변수다. 이 변수가 움직이지 않으면 아래 반응도 기대하기 어렵다. 조합 수에는 넣지 않는다."}

# 유형: (충격 계열, 충격 확인 변수, 나머지 결과변수, 충격 1단위, 충격 계열 이름, 유형 limits)
TYPES = {
    "energy": ("ev_energy", "kr_impp_oil", ("kr_impp", "kr_cpi", "kr_tot"), "유가 선물을 10% 올리는 OPEC 발표가 있은 달",
               "OPEC 발표 서프라이즈(Känzig)의 달별 합",
               "사전 추세 |t|가 1.96 이상인 변수(! 표시)는 충격 전부터 움직이고 있었다. 그 반응을 충격의 효과로만 읽을 수 없다."),
    "us_mp": ("us_mps", "us_rate", ("kr_rate", "kr_loan_hh", "kr_loan_firm", SPREAD), "미국 2년물 금리를 %gbp 올리는 통화정책 서프라이즈가 있은 달",
              "FOMC 서프라이즈(Bauer–Swanson, 직교화)의 월별 값",
              "월간에서는 발표 전 경제·금융 지표로 예측되는 부분을 걷어 낸 서프라이즈(직교화)를 쓴다. 데이터가 2023-12에서 끝난다."),
}
# 비교: 유형 → (id, 이름, 설명, 충격 계열). 충격 계열이 None이면 주 충격에 target 변화의 시차 통제를 더한다
VARIANTS = {
    "energy": [("ctrl", "원유 수입물가 시차 통제", "주 결과의 통제에 원유 수입물가 변화의 지난 12개월 값을 더했다. 충격 전의 유가 흐름을 걷어 낸 반응이다. "
              "충격 확인 변수와 사전 추세는 주 결과 표를 본다.", None)],
    "us_mp": [("raw", "원 서프라이즈(일별 결과와 같은 계열)의 달별 합",
               "발표 30분 윈도우의 서프라이즈를 달별로 더했다. 서프라이즈가 클수록 그 전 몇 달 동안 "
               "금리가 이미 같은 쪽으로 더 움직여 있었다(사전 추세 t 참고). 이 반응은 충격의 효과로 읽지 않는다.", events.INSTRUMENT)],
}
LIMITS = [
    "월간 데이터는 일별보다 무디다. 최소 탐지 효과는 참 반응이 그 크기일 때 80% 확률로 유의하게 나오는 크기다(양측 5%). 그보다 작은 반응은 있어도 놓치기 쉽다.",
    "조합을 여러 개 한꺼번에 보므로 * 하나는 우연으로도 나온다. ** 는 다중검정 보정 기준을 넘은 조합이다.",
    "충격은 달 단위 값이고 사건이 없는 달은 0이다. 금리와 물가는 월평균이라 달 끝에 난 사건은 그 달(0개월) 값에 조금만 들어간다.",
    "선형·대칭이고 표본 기간 평균이다. 큰 충격이나 위기 때의 반응은 다를 수 있다.",
]


def kind(s):
    return "level" if s == SPREAD else SERIES[s][2]


def crit(cells):
    """다중검정 보정 양측 5% 기준(본페로니)의 정규 분위수."""
    return round(NormalDist().inv_cdf(1 - 0.025 / cells), 6)


def axis(*objs):
    """START부터 objs({기간: …}) 가운데 가장 늦은 달까지 빈 달 없이 편 월간 PeriodIndex."""
    return pd.period_range(START, max(max(o)[:7] for o in objs if o), freq="M")


def monthly_obs(obs, idx, log=False):
    """{달: 값}을 달 축에 맞춘 배열(없는 달 NaN). log면 100·ln."""
    a = np.array([obs.get(str(p), np.nan) for p in idx])
    return 100 * np.log(a) if log else a


def monthly_sum(ev, idx):
    """사건 {날짜: 크기}의 달별 합. 사건 없는 달 0, 마지막 사건 달 후는 NaN(데이터가 거기서 끝난다)."""
    pos, out, last = {str(p): i for i, p in enumerate(idx)}, np.zeros(len(idx)), max(ev)[:7]
    for d, x in ev.items():
        if d[:7] in pos:
            out[pos[d[:7]]] += x
    out[[str(p) > last for p in idx]] = np.nan
    return out


def monthly_mean(daily, idx):
    """일별 {날짜: 값}의 월평균. 마지막 달은 덜 찬 달일 수 있어 뺀다(NaN)."""
    tot, cnt = {}, {}
    for d, x in daily.items():
        tot[d[:7]], cnt[d[:7]] = tot.get(d[:7], 0.0) + x, cnt.get(d[:7], 0) + 1
    last = max(daily)[:7]
    return np.array([tot[str(p)] / cnt[str(p)] if str(p) in tot and str(p) != last else np.nan for p in idx])


def inside(idx, exclude):
    """idx 달 가운데 exclude([시작, 끝] 목록, 양끝 포함) 안인 달의 마스크."""
    return np.array([any(lo <= str(p) <= hi for lo, hi in exclude) for p in idx])


def estimate(y, s, h, idx, exclude=(), lags=LAGS, extra=(), pre=False):
    """달 축 배열 y, s로 한 조합(y, 시차 h)의 기울기. → (기울기, HC1 SE, n, 하나씩 제외 최솟값, 최댓값).
    y[t+h] − y[t−1]을 상수, s[t], Δy·s의 시차 lags개, extra(수준 배열들)의 Δ 시차 lags개, 2~12월 더미에 회귀한다.
    pre면 y[t−1] − y[t−1−h]를 상수, s[t], 월 더미에만(시차 통제 없음). 충격 달 t가 exclude 안인 행과 NaN이 든 행은 뺀다.
    하나씩 제외 = 회귀에 든 행 가운데 s ≠ 0인 달을 하나씩 빼고 다시 추정한 기울기의 범위(닫힌 식 b − (X'X)⁻¹x·e/(1−h))."""
    n = len(y)
    lag = lambda a, j: np.r_[np.full(j, np.nan), a[:n - j]]   # noqa: E731
    dlag = lambda a, j: lag(np.r_[np.nan, np.diff(a)], j)   # noqa: E731  Δa[t−j]
    lead = lag(y, 1) - lag(y, 1 + h) if pre else np.r_[y[h:], np.full(h, np.nan)] - lag(y, 1)
    cols = [np.ones(n), s]
    for j in range(1, 1 + (0 if pre else lags)):
        cols += [dlag(y, j), lag(s, j)] + [dlag(e, j) for e in extra]
    X = np.column_stack(cols + [dummies(idx)])
    keep = ~np.isnan(lead) & ~np.isnan(X).any(1) & ~inside(idx, exclude)
    X = X[keep]
    r = OLS(lead[keep], X).fit(cov_type="HC1")
    b, ev = r.params[1], s[keep] != 0
    P = r.normalized_cov_params   # (X'X)⁻¹
    hii = np.einsum("ij,jk,ik->i", X[ev], P, X[ev])
    loo = b - (X[ev] @ P[:, 1]) * r.resid[ev] / (1 - hii)
    return b, r.bse[1], int(keep.sum()), (loo.min() if len(loo) else b), (loo.max() if len(loo) else b)


def pretrend(y, s, k, idx, exclude=()):
    """사전 추세: y[t−1] − y[t−1−k]를 상수, s[t], 월 더미에 회귀한 s의 t값."""
    b, se = estimate(y, s, k, idx, exclude, pre=True)[:2]
    return b / se


def band(y, s, c, idx, exclude, **kw):
    """한 결과변수의 {mean, se, mde, n, lo, hi, pre_t}: 리스트는 HORIZONS(pre_t는 PRE) 순서, 표시 단위(× c)."""
    b, se, n, lo, hi = (np.array(x) for x in zip(*(estimate(y, s, h, idx, exclude, **kw) for h in HORIZONS)))
    e = se * abs(c)
    return {"mean": rnd(b * c), "se": rnd(e), "mde": rnd(MDE_FACTOR * e), "n": n.tolist(),
            "lo": rnd(np.minimum(lo * c, hi * c)), "hi": rnd(np.maximum(lo * c, hi * c)),
            "pre_t": rnd([pretrend(y, s, k, idx, exclude) for k in PRE])}


def have(sid, raw, mon):
    """sid의 원자료가 있나: ev_*는 raw(일별 사건 계열), 스프레드는 raw의 두 일별 금리, 나머지는 mon."""
    if sid == SPREAD:
        return bool(raw.get("kr_corp_aa_d") and raw.get("kr_rate3_d"))
    return bool((raw if sid.startswith("ev_") else mon).get(sid))


def series(sid, raw, mon, idx):
    """달 축 배열: ev_*는 달별 합, 스프레드는 월평균, 저장 시리즈는 변환 후 값(없는 달 NaN)."""
    if sid.startswith("ev_"):
        return monthly_sum(raw[sid], idx)
    if sid == SPREAD:
        return monthly_mean(events.diff(raw["kr_corp_aa_d"], raw["kr_rate3_d"]), idx)
    return monthly_obs(mon[sid], idx, kind(sid) == "log")


def shock_info(s, idx, exclude, c, sid, label):
    """충격 요약: 값이 있는 첫·끝 달, 제외 구간 밖 s ≠ 0인 달 수, 제외 구간 밖 sd(ddof 1)를 표시 단위로."""
    ok = ~np.isnan(s)
    out = ok & ~inside(idx, exclude)
    return {"series": sid, "label": label, "start": str(idx[ok][0]), "end": str(idx[ok][-1]),
            "nonzero": int((s[out] != 0).sum()), "sd": round(float(np.std(s[out], ddof=1)) / abs(c), 6)}


def one(t, raw, mon, spec, kappa_d, idx):
    """유형 t의 블록. 필요한 시리즈가 없으면 available false와 이유. 비교(variants)에 필요한 계열만 없으면 그 비교만 뺀다.
    ctrl은 충격 확인 변수 행과 사전 추세(pre_t = [])를 수록하지 않는다. raw는 둘 다 수록한다."""
    sid, target, outs, unit, slabel, limit = TYPES[t]
    src = events.TYPES[t][1]
    meta = events.source(src)
    e = {"available": True, "label": meta.get("label") or events.TYPES[t][5]}
    need = [sid, target, *outs] + ([spec["kappa"]] if t == "us_mp" else [])
    miss = [x for x in need if not have(x, raw, mon)]
    if miss:
        return dict(e, available=False, reason="시리즈 %s이(가) DB에 없다(아직 수집 전)" % ", ".join(miss))
    ex = spec["instrument_exclude"]
    c = events.SHOCKS["energy"][0] if t == "energy" else spec["shock_size"] / events.latest(mon, spec["kappa"])
    ids = [a for a in AGENTS if have(a, raw, mon) and a not in (target, *outs)]   # 경제주체 지표: 없는 시리즈는 그 지표만 뺀다
    s = series(sid, raw, mon, idx)
    ys = {o: series(o, raw, mon, idx) for o in (target, *outs, *ids)}
    run = lambda sh, k, ex_, names=(target, *outs), **kw: {o: band(ys[o], sh, k, idx, ex_, **kw) for o in names}   # noqa: E731
    out = dict(e, unit=unit % (spec["shock_size"] * 100) if t == "us_mp" else unit,
               shock=shock_info(s, idx, ex, c, sid, slabel), exclude=ex, target=target, cells=len(outs) * len(TABLE))
    out["crit"] = crit(out["cells"])
    # all은 us_mp만 2020-03~12를 뺀다(원자료 작성자가 MPS_ORTH를 쓰지 말라고 권고한 구간). events.event_studies와 같은 관례
    out.update(main=run(s, c, ex), all=run(s, c, spec["with_crisis_exclude"] if t == "us_mp" else []), variants=[])
    if ids:   # 주 표본만. 다중검정 보정 기준은 이 가족의 조합 수만으로 센다
        out["agents"] = {"cells": len(ids) * len(TABLE), "crit": crit(len(ids) * len(TABLE)), "main": run(s, c, ex, ids), "note": AGENTS_NOTE}
    for vid, label, note, vsid in VARIANTS[t]:
        if vsid:   # 충격만 바꾸는 비교는 일별과 같은 환산(shock_size / kappa_d)이다
            if not (have(vsid, raw, mon) and kappa_d):
                continue
            sv, cv = series(vsid, raw, mon, idx), spec["shock_size"] / kappa_d
            info, main = shock_info(sv, idx, ex, cv, vsid, label), run(sv, cv, ex)
        else:      # 통제만 바꾸는 비교: 충격 확인 변수 행과 사전 추세는 주 결과와 같아(extra를 안 쓴다) 수록하지 않는다
            info, main = out["shock"], run(s, c, ex, outs, extra=[ys[target]])
            for r in main.values():
                r["pre_t"] = []
        out["variants"].append({"id": vid, "label": label, "note": note, "shock": info, "main": main})
    out["limits"] = [limit] + LIMITS
    return out


def load(con, when):
    """when 시점에 알 수 있던 월간 원자료 {시리즈: {달: 값}}: MONTHLY 가운데 DB에 있는 것(model.version이 해시한다)."""
    return {s: o for s in MONTHLY if (o := asof(con, s, when))}


def outcomes():
    unit = lambda s: "percent" if kind(s) == "log" else "points" if UNITS.get(s) == "지수" else "percentage points"   # noqa: E731
    return {s: {"label": x[0], "unit": unit(s), "group": x[1], "note": x[2]} for s, x in OUTCOMES.items()}


def block(raw, mon, spec, kappa_d):
    """아티팩트 monthly_lp 블록. raw = events.apply를 거친 일별 원자료, mon = load, kappa_d = 일별 환산 배수(events.latest(raw))."""
    idx = axis(*mon.values(), *(raw.get(x) for x in ("kr_corp_aa_d", "ev_energy", events.INSTRUMENT)))
    return {"horizons": HORIZONS, "table": TABLE, "lags": LAGS, "pre": PRE, "mde_factor": MDE_FACTOR,
            "groups": dict(shock=SHOCK_GROUP, **{g: {"label": x["label"], "note": ""} for g, x in events.groups().items()}),
            "outcomes": outcomes(),
            "types": {t: one(t, raw, mon, spec, kappa_d, idx) for t in TYPES}}
