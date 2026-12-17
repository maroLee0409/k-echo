"""4단계 검증 장치: 기준 전망(BVAR 대 VAR·무변화), 사건 반응의 표본 외 검증, 기간 안정성, 월간 국소투영의 표본 외 평가.
그림 10장과 numbers.json.

실행(저장소 루트에서, 프로젝트 환경은 건드리지 않는다):
  uv run --no-project --with matplotlib --with pandas --with statsmodels --with scipy python -B analysis/04_validation/charts.py \
      [--artifact 모형산출물_id]
기본은 data/models/current. 시작할 때 확장 윈도우 전망을 다시 만들어 산출물 validation의 RMSE와 1e-5 안에서, 사건 기울기 경로 끝값을
산출물 main 평균과 1e-5 안에서 대조하고 다르면 비정상 종료한다. DB와 산출물은 읽기만 한다.
"""
import argparse
import json
import os
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from common import AXIS, BLUE, GRAY, GRID, INK, MID, RED, SEC, frame, open_data, style, yearfmt
import matplotlib.dates as mdates
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle

from kecho import bvar, events as ev, lp
from kecho.model import baseline, dummies, fit
from kecho.panel import assemble, load as load_panel
from kecho.validate import EXCLUDE, FIRST, KS, bench, scores

NB = " "   # 줄바꿈 금지 공백
cm = LinearSegmentedColormap.from_list("div", [BLUE, "#9dc8f7", MID, "#f7a6a6", RED])
VN = {"us_ip": "미국 산업생산", "us_cpi": "미국 소비자물가", "us_rate": "미국 2년 금리", "kr_fx": "원/달러 환율", "kr_rate": "국고채 3년",
      "kr_cpi": "한국 소비자물가", "kr_cons": "소매판매", "kr_inv": "설비투자"}
TN = {"us_mp": "미국 통화정책", "eu_mp": "유럽 통화정책", "jp_mp": "일본 통화정책", "kr_mp": "한국 통화정책", "energy": "유가"}
EN = {"kr_cd_d": "CD 금리", "kr_corp_aa_d": "회사채 AA- 금리", "kr_spread_aa_d": "신용 스프레드 AA-", "kr_spread_bbb_d": "신용 스프레드 BBB-",
      "kr_kospi_d": "KOSPI", "kr_kosdaq_d": "KOSDAQ", "kr_rate3_d": "국고채 3년", "kr_rate10_d": "국고채 10년", "kr_fx_d": "원/달러",
      "kr_fx_jpy_d": "원/엔", "kr_fx_cny_d": "원/위안", "kr_fflow_d": "외국인 순매수"}
LN = {"kr_impp_oil": "원유 수입물가", "kr_impp": "수입물가", "kr_cpi": "소비자물가", "kr_tot": "교역조건", "us_rate": "미국 2년 금리",
      "kr_rate": "국고채 3년", "kr_loan_hh": "가계대출 금리", "kr_loan_firm": "기업대출 금리", "kr_spread_aa": "신용 스프레드"}
SRC_B = "자료: FRED, 한국은행 ECOS"
SRC_E = "자료: Jarociński–Karadi 연준 충격(CC BY 4.0), 한국은행 ECOS"   # 미국 통화정책만 쓰는 그림(7, 9)
SRC_LP = "자료: Känzig OPEC 발표 서프라이즈(유가), FRBSF 통화정책 서프라이즈(Bauer–Swanson)(통화정책), 한국은행 ECOS, FRED"
LAMS, TAUS = (0.05, 0.1, 0.2, 0.4, 1.0), (0.5, 1.0, 2.0, 5.0, 1e6)   # τ 1e6 = 계수 합 사전분포 없음
COMBOS = [(6, l, t) for l in LAMS for t in TAUS] + [(3, 0.2, 1.0), (12, 0.2, 1.0)]
CW = 1.645


def nb(s):
    """제목 끝 낱말 하나가 다음 줄로 떨어지지 않게 마지막 공백을 줄바꿈 금지 공백으로."""
    a, b = s.rsplit(" ", 1)
    return a + NB + b


def r6(x):
    if isinstance(x, dict):
        return {str(k): r6(v) for k, v in x.items()}
    if isinstance(x, np.ndarray):
        return r6(x.tolist())
    if isinstance(x, (list, tuple)):
        return [r6(v) for v in x]
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return None if np.isnan(x) else round(float(x), 6)
    return x


def gm(a):
    return float(np.exp(np.log(np.asarray(a)).mean()))


def spread(ys, gap):
    """직접 이름표 y 위치: 위에서 아래로 gap 이상 떨어지게 민다."""
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    out = list(ys)
    for a, b in zip(order, order[1:]):
        if out[b] - out[a] < gap:
            out[b] = out[a] + gap
    return [y + np.mean(ys) - np.mean(out) for y in out]


def tl(t):
    return "없음" if t >= 1e5 else "%g" % t


# ---------- 기준 전망: 확장 윈도우 전망 다시 만들기 (validate.evaluate와 같은 틀) ----------
def design(y, idx, p):
    return y[p:], np.column_stack([y[p - j:len(y) - j] for j in range(1, p + 1)] + [np.ones(len(y) - p), dummies(idx[p:])])


def ar_sigma(y, p):
    """변수별 AR(p)(상수 포함) 잔차 표준편차."""
    out = []
    for i in range(y.shape[1]):
        Y = y[p:, i]
        X = np.column_stack([np.ones(len(Y))] + [y[p - j:len(y) - j, i] for j in range(1, p + 1)])
        e = Y - X @ np.linalg.lstsq(X, Y, rcond=None)[0]
        out.append(np.sqrt(e @ e / (len(Y) - X.shape[1])))
    return np.array(out)


def log_ml(Y, X, y, p, lam, tau, sig):
    """닫힌 식 주변우도(상수 제외): 데이터+더미 결합 적분 − 더미 적분. 상수·월 더미에는 거의 평탄한 더미(1e-4)."""
    k, m = y.shape[1], X.shape[1] - y.shape[1] * p
    mu = y[:p].mean(0)
    Yd = np.vstack([np.diag(sig) / lam, np.zeros((k * (p - 1), k)), np.diag(sig), np.diag(mu) / tau, np.zeros((m, k))])
    Xd = np.vstack([np.hstack([np.kron(np.diag(np.arange(1.0, p + 1)), np.diag(sig)) / lam, np.zeros((k * p, m))]),
                    np.zeros((k, k * p + m)),
                    np.hstack([np.kron(np.ones((1, p)), np.diag(mu)) / tau, np.zeros((k, m))]),
                    np.hstack([np.zeros((m, k * p)), 1e-4 * np.eye(m)])])

    def part(Yx, Xx):
        T, n = Xx.shape
        B = np.linalg.solve(Xx.T @ Xx, Xx.T @ Yx)
        S = (Yx - Xx @ B).T @ (Yx - Xx @ B)
        return -k / 2 * np.linalg.slogdet(Xx.T @ Xx)[1] - (T - n) / 2 * np.linalg.slogdet(S)[1]
    return part(np.vstack([Y, Yd]), np.vstack([X, Xd])) - part(Yd, Xd)


def origins(raw, spec, full):
    """원점 E마다: 제품 BVAR·VAR·기준 모형 전망, VAR 구간, 격자(COMBOS) BVAR 전망, 주변우도 선택(p = 6), 12월 원점의 12개월 경로."""
    y, h, nan = full.to_numpy(), np.array(KS) - 1, np.full(len(spec["variables"]), np.nan)
    R = {k: [] for k in ("fc", "vint", "act", "tgt", "pick", "E")}
    R["grid"], R["paths"] = {c: [] for c in COMBOS}, {}
    for E in pd.period_range(FIRST, full.index[-1] - 1, freq="M"):
        df = assemble(raw, str(E))[0]
        if df.index[-1] != E:
            continue
        i, yy = full.index.get_loc(E), df.to_numpy()
        vb = baseline(fit(df, spec), df, spec)
        bv = bvar.forecast(*bvar.fit(df, spec), df, spec)
        R["fc"].append(dict(bench(df), var=vb[1][h], bvar=bv[1][h], lo68=bv[2][h], hi68=bv[3][h], lo90=bv[4][h], hi90=bv[5][h]))
        R["vint"].append([vb[k][h] for k in (2, 3, 4, 5)])   # VAR 구간 lo68, hi68, lo90, hi90
        R["act"].append([y[i + k] if i + k < len(y) else nan for k in KS])
        R["tgt"].append([str(E + k) for k in KS])
        R["E"].append(str(E))
        for c in COMBOS:
            sp = dict(spec, bvar={"lags": c[0], "lambda": c[1], "tau": c[2]})
            R["grid"][c].append(bvar.forecast(*bvar.fit(df, sp), df, sp)[1][h])
        Y, X = design(yy, df.index, 6)
        sig = ar_sigma(yy, 6)
        ml = {(l, t): log_ml(Y, X, yy, 6, l, t, sig) for l in LAMS for t in TAUS}
        R["pick"].append(max(ml, key=ml.get))
        if E.month == 12:
            R["paths"][str(E)] = (vb[1][:12], bv[1][:12], yy[-1])
    for k in ("fc", "vint", "act", "tgt", "E"):
        R[k] = np.array(R[k]) if k != "fc" else {m: np.array([f[m] for f in R["fc"]]) for m in R["fc"][0]}
    R["grid"] = {c: np.array(v) for c, v in R["grid"].items()}
    return R


# ---------- 사건: 표본 외 기울기 경로, 시점을 모르는 구조변화 검정 ----------
def slope(z, y, tr):
    """학습 사건 tr로 y = a + b·z를 OLS. → (b, HC1 표준오차)."""
    zt, yt = z[tr], y[tr]
    zc = zt - zt.mean()
    sxx = zc @ zc
    b = zc @ yt / sxx
    e = (yt - yt.mean()) - b * zc
    return b, np.sqrt((zc ** 2 * e ** 2).sum() / sxx ** 2 * len(tr) / (len(tr) - 2))


def us_paths(raw, spec, kappa, outs):
    """us_mp 주 표본의 사건 i마다 학습 사건(윈도우가 i의 pre 전에 끝난 이전 사건)으로 추정한 기울기 × c, 표준오차 × |c|, 학습 수. k = 1.
    끝값 = 모든 사건을 쓴 기울기 × c (산출물 main 평균과 대조용)."""
    _, sid, method, rule, start, _ = ev.TYPES["us_mp"]
    assert rule == "next_day"
    e = ev.select(ev.events_of(raw[sid], method), start, spec["instrument_exclude"])
    days, z, c = list(e), np.array(list(e.values())), spec["shock_size"] / kappa
    out = {}
    for s in outs:
        y = ev.changes(raw[s], ev.kind(s), days, 1, rule)
        dates = sorted(raw[s])
        w = [ev.window(dates, d, 1, rule) for d in days]
        P = np.array([dates[x[0]] if x else "" for x in w])
        Q = np.array([dates[x[1]] if x else "" for x in w])
        has, rows = ~np.isnan(y), []
        for i in np.flatnonzero(has):
            tr = np.flatnonzero(has[:i] & (Q[:i] <= P[i]))
            if len(tr) >= ev.MIN_EVENTS and np.ptp(z[tr]) > 0:
                b, se = slope(z, y, tr)
                rows.append((days[i], b * c, se * abs(c), len(tr)))
        out[s] = {"rows": rows, "end": slope(z, y, np.flatnonzero(has))[0] * c}
    return out


REPS = 1999   # 최소 p = 1/2000. 60개 조합 본페로니 기준(0.05/60)보다 작아야 그 기준을 넘을 수 있다


def sup_wald(y, z, rng, reps=REPS, trim=0.15):
    """기울기 분할의 sup-Wald(HC1)과 고정 회귀변수 야생 부트스트랩 p값. 분할 후보 = 사건 순서의 15~85%.
    부트스트랩 반복을 행렬로 한꺼번에 풀어(식은 m2_events.py의 hc1_t와 같다) 60개 조합을 짧게 돌린다."""
    ok = ~np.isnan(y)
    y, z = y[ok], z[ok]
    n = len(y)
    Xs = []
    for c in range(int(np.ceil(trim * n)), int(np.floor((1 - trim) * n))):
        d = (np.arange(n) >= c).astype(float)
        Xs.append(np.column_stack([np.ones(n), z, d, z * d]))

    def tsq(X, Y):   # Y = (n, 반복) → 기울기 변화 계수의 HC1 t²
        P = np.linalg.inv(X.T @ X)
        XtY = X.T @ Y
        E = Y - X @ (P @ XtY)
        return (P[3] @ XtY) ** 2 / (((X @ P[3]) ** 2) @ (E ** 2) * n / (n - 4))
    ts = [tsq(X, y[:, None])[0] for X in Xs]
    k = int(np.argmax(ts))
    e = y - Xs[k] @ np.linalg.lstsq(Xs[k], y, rcond=None)[0]
    W = e[:, None] * rng.standard_normal((reps, n)).T   # 난수는 한 번만 뽑는다: 분할 후보마다 새로 뽑으면 최댓값이 부풀어 p가 1로 간다
    boot = np.max([tsq(X, W) for X in Xs], axis=0)
    return float((1 + (boot >= ts[k]).sum()) / (reps + 1))


# ---------- 월간 국소투영: 충격 항을 넣은 식 대 뺀 식의 표본 외 평가 (m4_lp.py와 같다) ----------
def hac_t(f, L):
    f = np.asarray(f)
    n = len(f)
    if n < 10:
        return None
    d = f - f.mean()
    g = d @ d / n + 2 * sum((1 - j / (L + 1)) * (d[j:] @ d[:-j]) / n for j in range(1, L + 1))
    return float(f.mean() / np.sqrt(g / n)) if g > 0 else None


def lp_cell(y, s, h, idx, ex):
    n = len(y)
    lag = lambda a, j: np.r_[np.full(j, np.nan), a[:n - j]]   # noqa: E731
    dlag = lambda a, j: lag(np.r_[np.nan, np.diff(a)], j)   # noqa: E731
    lead = np.r_[y[h:], np.full(h, np.nan)] - lag(y, 1)
    cols = [np.ones(n), s]
    for j in range(1, lp.LAGS + 1):
        cols += [dlag(y, j), lag(s, j)]
    X = np.column_stack(cols + [dummies(idx)])
    X0 = np.delete(X, 1, axis=1)
    pos = np.flatnonzero(~np.isnan(lead) & ~np.isnan(X).any(1) & ~ex)
    rec = []
    for t0 in pos:
        tr = pos[pos + h <= t0 - 1]   # y[t'+h]가 t0 전에 알려진 행
        if str(idx[t0]) < FIRST or len(tr) < X.shape[1] + 30:
            continue
        b1 = np.linalg.lstsq(X[tr], lead[tr], rcond=None)[0]
        b0 = np.linalg.lstsq(X0[tr], lead[tr], rcond=None)[0]
        rec.append((lead[t0], X[t0] @ b1, X0[t0] @ b0))
    if len(rec) < 20:
        return None
    a, f1, f0 = (np.array(v) for v in zip(*rec))
    e1, e0 = a - f1, a - f0
    return float(np.sqrt((e1 ** 2).mean() / (e0 ** 2).mean())), hac_t(e0 ** 2 - (e1 ** 2 - (f0 - f1) ** 2), h)


# ---------- 그림 도구 ----------
def ink_on(rgb):
    L = 0.2126 * rgb[0] ** 2.2 + 0.7152 * rgb[1] ** 2.2 + 0.0722 * rgb[2] ** 2.2
    return "#ffffff" if L + 0.05 < 0.18 else INK


def grouped(blocks):
    """[(머리글, [행 이름])] → 행 y 위치, 행 이름, 머리글 [(y, 글)]. 묶음 앞에 머리글 한 줄을 둔다."""
    p, pos, lab, heads = 0.0, [], [], []
    for h, ls in blocks:
        heads.append((p, h))
        p += 0.85
        for l in ls:
            pos.append(p)
            lab.append(l)
            p += 1.0
        p += 0.2
    return pos, lab, heads


def heat(ax, M, cols, center, lim, rows=None, marks=None, fmt="%.2f", pos=None, heads=(), fs=8.5):
    """셀 색 = 발산(파랑 = center보다 낮음, 빨강 = 높음), 글 = 값 + 표시. 값이 None·NaN이면 흰 셀에 —."""
    pos = list(range(len(M))) if pos is None else pos
    for i, y0 in enumerate(pos):
        for j in range(len(cols)):
            v = M[i][j]
            ok = v is not None and not np.isnan(v)
            rgb = cm((np.clip((v - center) / lim, -1, 1) + 1) / 2) if ok else (1, 1, 1, 1)
            m = marks[i][j] if marks else ""
            ax.add_patch(Rectangle((j - 0.5, y0 - 0.5), 1, 1, fc=rgb, ec="#ffffff", lw=2))
            ax.text(j, y0, (fmt % v + m) if ok else "—", ha="center", va="center", fontsize=fs,
                    fontweight="bold" if m else "normal", color=ink_on(rgb) if ok else SEC)
    for y0, h in heads:
        ax.text(-0.5, y0, h, ha="left", va="center", fontsize=8.5, fontweight="bold", color=INK)
    ax.set_xlim(-0.5, len(cols) - 0.5)
    ax.set_ylim(pos[-1] + 0.5, (heads[0][0] if heads else pos[0]) - 0.5)
    ax.set_xticks(range(len(cols)), cols, fontsize=8.5, color=INK)
    ax.xaxis.tick_top()
    if rows:
        ax.set_yticks(pos, rows, fontsize=8.5, color=INK)
    else:
        ax.set_yticks([])
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)


def star(v, crit=1.96):
    return "*" if v is not None and not np.isnan(v) and abs(v) >= crit else ""


def oos_cells(e):
    c = e["oos"]["cells"]
    return [(o, j, c[o]["ratio"][j], c[o]["cw"][j]) for o in c for j in range(len(c[o]["ratio"])) if c[o]["ratio"][j] is not None]


def good(r, cw):
    return r < 1 and cw is not None and cw > CW


def stab_t(e):
    c = e["stability"]["cells"]
    return [c[o]["diff"][j] / c[o]["se"][j] for o in c for j in range(len(c[o]["diff"])) if c[o]["diff"][j] is not None and c[o]["se"][j]]


def main():
    t0 = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact", default="current")
    a = ap.parse_args()
    fig_dir = os.path.join(HERE, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    out = lambda n: os.path.join(fig_dir, n)   # noqa: E731
    mid, art, con = open_data(a.artifact)
    spec, when, V = art["spec"], art["data_asof"], art["spec"]["variables"]
    Vd, E = art["validation"], art["event_studies"]
    HZ = E["horizons"]
    assert Vd["horizons"] == list(KS) and HZ == ev.HORIZONS and len(V) == 8
    kb = spec["bvar"]
    SRC_A = f"자료: K-Echo 모형 산출물 {mid}. 유형별 원자료 출처는 산출물에 있다"
    NUM = {"artifact": mid, "data_asof": when, "generated_by": "analysis/04_validation/charts.py"}

    # ---- 확장 윈도우 전망 다시 만들고 산출물과 대조 ----
    raw = load_panel(con, V, when)
    full = assemble(raw)[0]
    R = origins(raw, spec, full)
    fc, act, tgt = R["fc"], R["act"], R["tgt"]
    keep = {"all": np.ones(tgt.shape, bool), "ex": ~((tgt >= EXCLUDE[0]) & (tgt <= EXCLUDE[1]))}
    S = {k: scores(fc, act, m) for k, m in keep.items()}
    SA, SX = S["all"], S["ex"]
    assert len(act) == Vd["origins"]["n"], (len(act), Vd["origins"]["n"])
    for i, v in enumerate(V):
        for m in ("bvar", "var", "rw"):
            assert np.allclose(SA["rmse"][m][:, i], Vd["all"][v]["rmse"][m], atol=1e-5, rtol=0), (v, m)
    assert np.allclose(R["grid"][(6, 0.2, 1.0)], fc["bvar"], atol=1e-8)
    print("산출물 전망 재계산 일치 %.1fs" % (time.time() - t0))
    ok = ~np.isnan(act)
    cov = lambda lo, hi: np.where(ok, (lo <= act) & (act <= hi), 0).sum(0) / ok.sum(0)   # noqa: E731
    VI = np.array(R["vint"])   # (원점, 4, 시계, 변수)
    cv = {"var68": cov(VI[:, 0], VI[:, 1]), "var90": cov(VI[:, 2], VI[:, 3]), "bvar68": SA["cover68"], "bvar90": SA["cover90"]}
    rm = lambda f: np.sqrt(np.nanmean((f - act) ** 2, axis=0))   # noqa: E731
    gs = {c: gm(rm(f) / rm(fc["rw"])) for c, f in R["grid"].items()}
    ratio_rw, ratio_var = SA["ratio"]["rw"], SA["ratio"]["var"]   # BVAR ÷ 그 모형, (시계, 변수)
    var_rw = SA["rmse"]["var"] / SA["rmse"]["rw"]
    n_or, o_first, o_last = len(act), R["E"][0], R["E"][-1]

    # ---- 사건 쪽 다시 계산 ----
    daily = ev.load(con, when)
    raw_e, _ = ev.apply(daily, ev.review(con))
    kappa = ev.latest(daily)
    PO = ("kr_kospi_d", "kr_rate3_d", "kr_fx_d")
    P9 = us_paths(raw_e, spec, kappa, PO)
    Tus = E["types"]["us_mp"]
    for s in PO:
        assert abs(P9[s]["end"] - Tus["main"][s]["mean"][0]) < 1e-5, (s, P9[s]["end"], Tus["main"][s]["mean"][0])
    print("사건 경로 끝값 일치 %.1fs" % (time.time() - t0))
    _, sid, method, rule, start, _ = ev.TYPES["us_mp"]
    e_us = ev.select(ev.events_of(raw_e[sid], method), start, spec["instrument_exclude"])
    days_us, z_us = list(e_us), np.array(list(e_us.values()))
    rng, sup_p = np.random.default_rng(0), {}
    for s in ev.OUTCOMES:
        for j, k in enumerate(HZ):
            sup_p[(s, j)] = sup_wald(ev.changes(raw_e[s], ev.kind(s), days_us, k, rule), z_us, rng)
    assert 0.1 < np.median(list(sup_p.values())) < 0.9, sorted(sup_p.values())   # 변화가 없으면 p는 고르게 퍼진다. 한쪽 끝에 몰리면 부트스트랩이 틀렸다
    assert 1 / (REPS + 1) < 0.05 / len(sup_p), (REPS, len(sup_p))
    print("sup-Wald %.1fs" % (time.time() - t0))
    mon = lp.load(con, when)
    idx = lp.axis(*mon.values(), *(raw_e.get(x) for x in ("kr_corp_aa_d", "ev_energy", ev.INSTRUMENT)))
    exm = lp.inside(idx, spec["instrument_exclude"])
    LPO = {}
    for t, (lsid, target, outs, *_) in lp.TYPES.items():
        s = lp.series(lsid, raw_e, mon, idx)
        for o in (target, *outs):
            y = lp.series(o, raw_e, mon, idx)
            LPO[(t, o)] = [lp_cell(y, s, h, idx, exm) for h in lp.TABLE]
    print("월간 국소투영 평가 %.1fs" % (time.time() - t0))

    types = [t for t in TN if t in E["types"] and "oos" in E["types"][t]]
    same = {t: E["types"][t]["rule"] == "same_day" for t in types}
    ostat = {t: {"star": sum(good(r, cw) for _, _, r, cw in oos_cells(E["types"][t])), "n": len(oos_cells(E["types"][t]))} for t in types}
    sstat = {t: {"star": sum(abs(x) >= 1.96 for x in stab_t(E["types"][t])), "n": len(stab_t(E["types"][t]))} for t in types}
    sub_b = f"원점 {n_or}개({o_first}~{o_last}), 기준 전망 = 시차 {kb['lags']}, λ {kb['lambda']:g}, τ {kb['tau']:g}."
    sub_e = "사건 반응: 사건별 변화를 상수와 사건 크기에 회귀. 표본 외 = 이전 사건만으로 추정해 다음 사건을 예측."

    # ================= 1. 한눈에 보기 =================
    g_var, g_bvar = gm(var_rw), gm(ratio_rw)
    assert 0.9 < g_bvar < 1 < g_var, (g_bvar, g_var)
    others = [ostat[t]["star"] for t in types if t != "us_mp" and not same[t]]
    assert ostat["us_mp"]["star"] > max(others) + 5 and max(others) <= 1 and all(same[t] for t in ("jp_mp", "kr_mp")), (ostat, same)
    title = nb(f"기준 전망은 BVAR로 바꿔 무변화와 비슷한 수준이 됐고(기하평균 {g_var:.3f} → {g_bvar:.3f}), 표본 외 예측이 유의한 사건 유형은 미국 통화정책뿐이다")
    sub = (f"(가) 변수 8 × 시점 4 = 32개 조합의 rw 대비 RMSE 비율, 기하평균(전체 대상). (나) 사건 유형별 표본 외 검증 조합 가운데 RMSE 비율 < 1이고 Clark–West t > {CW}인 조합. "
           "(다) 앞뒤 기간(2014-12 분할) 반응 차이 |t| ≥ 1.96인 조합. 같은 날은 충격을 결과와 같은 날 재서 예측이 아니다. " + sub_b)
    leg = [Patch(fc=GRID, label="계산된 조합"), Patch(fc=BLUE, label="기준을 넘은 조합: 미국 통화정책"), Patch(fc=GRAY, label="그 밖 유형"),
           Line2D([], [], color=INK, marker="|", ls="", ms=9, mew=2, label="우연 기대 조합 수")]
    fig = frame(12.6, 5.3, title, sub, SRC_A, legend=leg, left=0.5, right=0.3, bottom=0.9, pad=0.6, wspace=0.6)
    axs = fig.subplots(1, 3, gridspec_kw={"width_ratios": [0.8, 1.2, 1.0]})
    ax = style(axs[0], "y")
    ax.bar(range(3), [1.0, g_var, g_bvar], color=["#cfcfcf", GRAY, BLUE], width=0.6)
    for x, v in enumerate([1.0, g_var, g_bvar]):
        ax.text(x, v + 0.02, f"{v:.3f}", ha="center", fontsize=8.5, color=INK)
    ax.set_xticks(range(3), ["무변화", "VAR", "BVAR"], color=INK)
    ax.set_ylim(0, 1.3)
    ax.set_title("(가) 기준 전망: rw 대비 RMSE\n비율의 기하평균", fontsize=8.8, color=INK, loc="left", pad=8)
    lab_t = [TN[t] + (" (같은 날)" if same[t] else "") for t in types]
    for ax, st, ttl in ((axs[1], ostat, "(나) 사건 표본 외 검증:\n기준을 넘은 조합 / 계산된 조합"), (axs[2], sstat, "(다) 기간별 안정성:\n|t| ≥ 1.96인 조합 / 계산된 조합")):
        style(ax, "x")
        ax.barh(range(len(types)), [st[t]["n"] for t in types], color=GRID, height=0.62)
        ax.barh(range(len(types)), [st[t]["star"] for t in types], color=[BLUE if t == "us_mp" else GRAY for t in types], height=0.62)
        for i, t in enumerate(types):
            ax.text(st[t]["n"] + 1, i, f"{st[t]['star']}/{st[t]['n']}", va="center", fontsize=8.5, color=INK)
        ax.set_yticks(range(len(types)), lab_t, color=INK)
        ax.set_ylim(len(types) - 0.4, -0.6)
        ax.set_xlim(0, max(st[t]["n"] for t in types) * 1.22)
        ax.set_title(ttl, fontsize=8.8, color=INK, loc="left", pad=8)
    for i, t in enumerate(types):
        axs[2].plot([0.05 * sstat[t]["n"]] * 2, [i - 0.36, i + 0.36], color=INK, lw=2, zorder=5)
    fig.savefig(out("01_overview.png"))
    NUM["fig1"] = {"geo_ratio_var": g_var, "geo_ratio_bvar": g_bvar, "oos": ostat, "stability": sstat, "same_day": same,
                   "expected_stability": {t: 0.05 * sstat[t]["n"] for t in types}}

    # ================= 2. BVAR ÷ 무변화 히트맵 =================
    for v in ("us_cpi", "kr_cpi"):
        assert (ratio_rw[:, V.index(v)] < 1).all(), v
    for v in ("kr_fx", "kr_rate", "us_ip"):
        assert (ratio_rw[:, V.index(v)] > 1).all(), v
    dmr = SA["dm"]["rw"]
    lose, winc = int((ratio_rw > 1).sum()), int((ratio_rw < 1).sum())
    sig_ = np.array([[star(x) == "*" for x in r] for r in dmr])
    lose_s, win_s = int(((ratio_rw > 1) & sig_).sum()), int(((ratio_rw < 1) & sig_).sum())
    title = nb(f"물가(미국·한국)에서는 BVAR이 무변화보다 RMSE가 낮고 금리·환율·미국 생산에서는 높다: 32개 조합 중 {lose}개는 무변화에 지고, 유의하게 지는 조합은 {lose_s}개다")
    sub = ("BVAR RMSE ÷ 무변화(rw) RMSE. 파랑 = BVAR이 낫다(1 미만), 빨강 = 무변화가 낫다. * = Diebold–Mariano |t| ≥ 1.96(조합마다 따로, 다중검정 보정 없음). "
           "변수 8 × 예측 시점(1·3·6·12개월 앞) 4. " + sub_b)
    fig = frame(10.6, 5.7, title, sub, SRC_B, left=1.55, right=0.3, bottom=0.45, pad=0.6, wspace=0.1)
    axs = fig.subplots(1, 2)
    for ax, key, nm in zip(axs, ("all", "ex"), ("전체 대상", f"{EXCLUDE[0]}~{EXCLUDE[1]} 대상 제외")):
        Mx, Dx = S[key]["ratio"]["rw"].T, S[key]["dm"]["rw"].T
        heat(ax, Mx, [f"{k}개월" for k in KS], 1.0, 0.3, rows=[VN[v] for v in V] if key == "all" else None,
             marks=[[star(x) for x in r] for r in Dx])
        ax.set_title(nm, fontsize=9, color=INK, loc="left", pad=22)
    fig.savefig(out("02_baseline_heatmap.png"))
    NUM["fig2"] = {"ratio_all": {v: SA["ratio"]["rw"][:, i] for i, v in enumerate(V)}, "ratio_ex": {v: SX["ratio"]["rw"][:, i] for i, v in enumerate(V)},
                   "dm_all": {v: dmr[:, i] for i, v in enumerate(V)}, "lose": lose, "win": winc, "lose_star": lose_s, "win_star": win_s,
                   "lose_ex": int((SX["ratio"]["rw"] > 1).sum()), "origins": n_or}

    # ================= 3. BVAR 대 VAR 덤벨 =================
    dv = SA["dm"]["var"]
    n_win, n_lose = int((ratio_var < 1).sum()), int((ratio_var > 1).sum())
    w_s, l_s = int((dv < -1.96).sum()), int((dv > 1.96).sum())
    assert n_win > 16 and l_s == 0 and n_win + n_lose == 32, (n_win, n_lose, w_s, l_s)
    title = nb(f"축소(BVAR)는 32개 조합 중 {n_win}개에서 VAR보다 RMSE가 낮고, 그중 {w_s}개는 유의하며 VAR이 유의하게 나은 조합은 {l_s}개다")
    sub = ("조합마다 rw 대비 RMSE 비율: 회색 = 축소하지 않은 VAR, 파랑 = BVAR. 1(세로선)보다 작으면 무변화보다 낫다. 변수별로 묶고 예측 시점(1·3·6·12개월 앞) 순. "
           f"유의 = Diebold–Mariano |t| ≥ 1.96(BVAR 대 VAR). " + sub_b)
    leg = [Line2D([], [], color=GRAY, marker="o", ls="", ms=6, label="VAR"), Line2D([], [], color=BLUE, marker="o", ls="", ms=6, label="BVAR")]
    fig = frame(10.4, 6.6, title, sub, SRC_B, legend=leg, left=1.0, right=0.3, bottom=0.75, wspace=0.28)
    axs = fig.subplots(1, 2, sharex=True)
    xs_all = np.r_[ratio_rw.ravel(), var_rw.ravel()]
    for ax, vs in zip(axs, (V[:4], V[4:])):
        style(ax, "x")
        pos, lab, heads = grouped([(VN[v], [f"{k}개월 앞" for k in KS]) for v in vs])
        for vi, v in enumerate(vs):
            i = V.index(v)
            for j in range(4):
                y0 = pos[vi * 4 + j]
                ax.plot([ratio_rw[j, i], var_rw[j, i]], [y0, y0], color=AXIS, lw=2, zorder=2)
                ax.plot(var_rw[j, i], y0, "o", color=GRAY, ms=6, zorder=3)
                ax.plot(ratio_rw[j, i], y0, "o", color=BLUE, ms=6, zorder=4)
        for y0, h in heads:
            ax.text(0.01, y0, h, transform=ax.get_yaxis_transform(), fontsize=8.5, fontweight="bold", color=INK, va="center")
        ax.axvline(1, color=SEC, lw=1)
        ax.set_yticks(pos, lab, fontsize=8, color=INK)
        ax.set_ylim(pos[-1] + 0.6, heads[0][0] - 0.5)
        ax.set_xlim(xs_all.min() - 0.05, xs_all.max() + 0.05)
        ax.set_xlabel("RMSE ÷ 무변화 RMSE")
        ax.tick_params(axis="y", length=0)
    fig.savefig(out("03_bvar_vs_var.png"))
    NUM["fig3"] = {"bvar_better": n_win, "bvar_worse": n_lose, "better_sig": w_s, "worse_sig": l_s,
                   "ratio_bvar_rw": {v: ratio_rw[:, i] for i, v in enumerate(V)}, "ratio_var_rw": {v: var_rw[:, i] for i, v in enumerate(V)},
                   "ratio_bvar_var": {v: ratio_var[:, i] for i, v in enumerate(V)}}

    # ================= 4. 사전분포 민감도 =================
    G = np.array([[gs[(6, l, t)] for t in TAUS] for l in LAMS])
    ci, cj = LAMS.index(kb["lambda"]), TAUS.index(kb["tau"])
    gmin = np.unravel_index(G.argmin(), G.shape)
    assert G.min() < G[ci, cj], (G.min(), G[ci, cj])
    assert (np.diff(G, axis=0) > 0).all() and tuple(gmin) == (0, 0), (G.round(3).tolist(), gmin)   # λ가 작을수록 작고, 최솟값은 가장 작은 λ·τ 셀
    title = nb(f"더 강하게 축소할수록 RMSE가 낮아진다: 고른 값(λ {kb['lambda']:g}, τ {kb['tau']:g})은 {G[ci, cj]:.3f}, 격자에서 가장 좋은 값은 {G.min():.3f}(λ {LAMS[gmin[0]]:g}, τ {tl(TAUS[gmin[1]])})")
    sub = (f"왼쪽: λ(Minnesota 축소 강도) × τ(계수 합 축소 강도) 격자의 rw 대비 RMSE 비율, 기하평균(32개 조합, 전체 대상, p = 6). 테두리\u00a0=\u00a0제품 고정값. "
           f"사후에 가장 좋은 값으로 바꾸면 표본 외 평가가 오염되므로 고정값을 유지했다. 가운데: 원점마다 주변우도가 가장 큰 조합. 오른쪽: 시차\u00a0p. " + sub_b)
    fig = frame(11.6, 4.9, title, sub, SRC_B, left=0.95, right=0.3, bottom=0.7, wspace=0.55)
    axs = fig.subplots(1, 3, gridspec_kw={"width_ratios": [1.5, 1.0, 0.7]})
    heat(axs[0], G, [f"τ {tl(t)}" for t in TAUS], 1.0, max(abs(G - 1).max(), 0.01), rows=[f"λ {l:g}" for l in LAMS], fmt="%.3f")
    axs[0].add_patch(Rectangle((cj - 0.5, ci - 0.5), 1, 1, fill=False, ec=INK, lw=2.6, zorder=5))
    top = Counter(R["pick"]).most_common(8)
    style(axs[1], "x")
    axs[1].barh(range(len(top)), [n for _, n in top], color=BLUE, height=0.62)
    for i, (_, n) in enumerate(top):
        axs[1].text(n + 1, i, str(n), va="center", fontsize=8.5, color=INK)
    axs[1].set_yticks(range(len(top)), [f"λ {l:g} · τ {tl(t)}" for (l, t), _ in top], color=INK)
    axs[1].set_ylim(len(top) - 0.4, -0.6)
    axs[1].set_xlim(0, top[0][1] * 1.2)
    axs[1].set_title(f"원점 {n_or}개에서 주변우도가\n가장 큰 조합(상위 {len(top)})", fontsize=8.8, color=INK, loc="left", pad=8)
    style(axs[2], "y")
    pv = [gs[(p, 0.2, 1.0)] for p in (3, 6, 12)]
    axs[2].bar(range(3), pv, color=[GRAY, BLUE, GRAY], width=0.6)
    for x, v in enumerate(pv):
        axs[2].text(x, v + 0.004, f"{v:.3f}", ha="center", fontsize=8.5, color=INK)
    axs[2].set_xticks(range(3), ["p 3", "p 6", "p 12"], color=INK)
    axs[2].set_ylim(min(pv) - 0.08, max(pv) + 0.03)
    axs[2].set_title("시차 p(λ 0.2, τ 1)\n비율 기하평균", fontsize=8.8, color=INK, loc="left", pad=8)
    fig.savefig(out("04_prior_sensitivity.png"))
    NUM["fig4"] = {"grid": {f"lambda {l:g} tau {tl(t)}": G[i, j] for i, l in enumerate(LAMS) for j, t in enumerate(TAUS)}, "chosen": G[ci, cj],
                   "min": G.min(), "min_at": {"lambda": LAMS[gmin[0]], "tau": TAUS[gmin[1]]}, "max": G.max(),
                   "picks": {f"lambda {l:g} tau {tl(t)}": n for (l, t), n in Counter(R["pick"]).most_common()},
                   "p_compare": {f"p{p}": v for p, v in zip((3, 6, 12), pv)}}

    # ================= 5. 예측구간 포함률 =================
    b_m, v12, b12 = float(cv["bvar68"].mean()), float(cv["var68"][3].mean()), float(cv["bvar68"][3].mean())
    assert abs(b_m - 0.68) < 0.03 and v12 < 0.65 and v12 < b12, (b_m, v12, b12)
    title = nb(f"BVAR의 68% 예측구간 포함률은 평균 {b_m:.2f}로 명목값 0.68에 가깝고, VAR은 12개월 앞에서 평균 {v12:.2f}로 구간이 좁아 포함률이 낮다")
    sub = ("68% 예측구간 포함률(변수별, 예측 시점 1·3·6·12개월 앞). 점선 = 명목 0.68. 두 구간 모두 충격의 불확실성만 반영하고 계수 추정 오차는 뺐다. "
           "90% 예측구간 포함률은 numbers.json에 있다. " + sub_b)
    leg = [Line2D([], [], color=GRAY, marker="o", ms=6, lw=2, label="VAR"), Line2D([], [], color=BLUE, marker="o", ms=6, lw=2, label="BVAR"),
           Line2D([], [], color=SEC, ls="--", lw=1, label="명목 0.68")]
    fig = frame(11.0, 5.3, title, sub, SRC_B, legend=leg, left=0.7, right=0.3, bottom=0.8, wspace=0.12, hspace=0.5)
    axs = fig.subplots(2, 4, sharex=True, sharey=True)
    for ax, (i, v) in zip(axs.flat, enumerate(V)):
        style(ax, "y")
        ax.axhline(0.68, color=SEC, ls="--", lw=1)
        ax.plot(KS, cv["var68"][:, i], "-o", color=GRAY, lw=2, ms=5.5)
        ax.plot(KS, cv["bvar68"][:, i], "-o", color=BLUE, lw=2, ms=5.5)
        ax.set_xticks(KS)
        ax.set_ylim(0.2, 1.0)
        ax.set_title(VN[v], fontsize=9, color=INK, loc="left", pad=6)
    NUM["fig5"] = {"bvar68": {v: cv["bvar68"][:, i] for i, v in enumerate(V)}, "var68": {v: cv["var68"][:, i] for i, v in enumerate(V)},
                   "bvar90": {v: cv["bvar90"][:, i] for i, v in enumerate(V)}, "var90": {v: cv["var90"][:, i] for i, v in enumerate(V)},
                   "mean68_bvar": b_m, "mean68_var": float(cv["var68"].mean()), "mean90_bvar": float(cv["bvar90"].mean()), "mean90_var": float(cv["var90"].mean()),
                   "mean68_bvar_by_k": cv["bvar68"].mean(1), "mean68_var_by_k": cv["var68"].mean(1), "mean90_bvar_by_k": cv["bvar90"].mean(1),
                   "var68_min": float(cv["var68"].min()), "var68_12": {v: cv["var68"][3, i] for i, v in enumerate(V)}}
    fig.savefig(out("05_coverage.png"))

    # ================= 6. 예측 경로 =================
    rc, rf = ratio_rw[3, V.index("kr_cpi")], ratio_rw[3, V.index("kr_fx")]
    assert rc < 1 < rf and len(R["paths"]) >= 10, (rc, rf, len(R["paths"]))
    title = nb(f"12개월 앞 RMSE는 한국 소비자물가에서 무변화의 {rc:.2f}배로 낮고, 원/달러 환율에서는 {rf:.2f}배로 높다")
    sub = ("실현값(검정)과 매년 12월 원점에서 낸 12개월 앞 전망 경로: 파랑 = BVAR, 회색 = VAR. 단위는 모형 단위로 100·ln(수준). "
           "배수 = 12개월 앞 BVAR RMSE ÷ 무변화 RMSE(전체 원점). " + sub_b)
    leg = [Line2D([], [], color=INK, lw=2.4, label="실현값"), Line2D([], [], color=BLUE, lw=2, label="BVAR 전망"), Line2D([], [], color=GRAY, lw=2, label="VAR 전망")]
    fig = frame(11.0, 4.5, title, sub, SRC_B, legend=leg, left=0.8, right=0.3, bottom=0.85, wspace=0.2)
    axs = fig.subplots(1, 2)
    sel = full.index >= pd.Period("2014-01", freq="M")
    for ax, v, ttl in zip(axs, ("kr_cpi", "kr_fx"), (f"한국 소비자물가(무변화의 {rc:.2f}배)", f"원/달러 환율(무변화의 {rf:.2f}배)")):
        style(ax, "y")
        i = V.index(v)
        for e_, (pv_, pb_, y0) in R["paths"].items():
            E0 = pd.Period(e_, freq="M")
            xs = [E0.to_timestamp()] + [m.to_timestamp() for m in pd.period_range(E0 + 1, periods=12, freq="M")]
            ax.plot(xs, [y0[i]] + list(pv_[:, i]), color=GRAY, lw=1.6, zorder=2)
            ax.plot(xs, [y0[i]] + list(pb_[:, i]), color=BLUE, lw=1.8, zorder=3)
        ax.plot(full.index[sel].to_timestamp(), full[v][sel], color=INK, lw=2.4, zorder=4)
        ax.xaxis.set_major_locator(mdates.YearLocator(2))
        ax.xaxis.set_major_formatter(yearfmt)
        ax.set_title(ttl, fontsize=9, color=INK, loc="left", pad=8)
        ax.set_ylabel("100·ln(수준)")
    fig.savefig(out("06_forecast_paths.png"))
    NUM["fig6"] = {"ratio_12_kr_cpi": rc, "ratio_12_kr_fx": rf, "origins_december": list(R["paths"])}

    # ================= 7. 미국 통화정책 표본 외 검증 히트맵 =================
    cu = Tus["oos"]["cells"]
    grp = {}
    for o, m in E["outcomes"].items():
        grp.setdefault(m["group"], []).append(o)
    blocks = [(E["groups"][g]["label"], os_) for g, os_ in grp.items()]
    order = [o for _, os_ in blocks for o in os_]
    allc = oos_cells(Tus)
    rr = np.array([r for _, _, r, _ in allc])
    n_lt, n_st = int((rr < 1).sum()), ostat["us_mp"]["star"]
    d1 = [(o, r) for o, j, r, cw in allc if j == 0 and good(r, cw)]
    assert len(d1) >= 3 and all(0.9 < r < 1 for _, r in d1) and len(allc) == len(order) * len(HZ) == 60, (d1, len(allc))
    lo1, hi1 = 100 * (1 - max(r for _, r in d1)), 100 * (1 - min(r for _, r in d1))
    title = nb(f"미국 통화정책 충격은 1영업일 후 결과변수 {len(order)}개 가운데 {len(d1)}개에서 RMSE를 {lo1:.1f}~{hi1:.1f}% 낮추고, 60개 조합 중 기준을 넘은 조합은 {n_st}개다")
    sub = (f"표본 외 RMSE ÷ 무변화(0) 예측 RMSE. 파랑 = 충격으로 줄어든다(1 미만), 빨강 = 늘어난다. * = 비율 < 1이고 Clark–West t > {CW}(단측, 다중검정 보정 없음). "
           f"— = 계산할 수 없는 조합(평가 사건 {ev.MIN_EVENTS}개 미만). 미국 통화정책 충격(+25bp 환산)의 사건 {Tus['n_events']['main']}개, 학습 {ev.MIN_EVENTS}개 이상부터 확장 윈도우.")
    pos, lab, heads = grouped([(g, [EN[o] for o in os_]) for g, os_ in blocks])
    fig = frame(8.8, 6.9, title, sub, SRC_E, left=1.75, right=0.4, bottom=0.45)
    ax = fig.subplots(1, 1)
    heat(ax, [[cu[o]["ratio"][j] for j in range(len(HZ))] for o in order], [f"{k}영업일" for k in HZ], 1.0, 0.08, rows=lab, pos=pos, heads=heads, fmt="%.3f",
         marks=[["*" if cu[o]["ratio"][j] is not None and good(cu[o]["ratio"][j], cu[o]["cw"][j]) else "" for j in range(len(HZ))] for o in order])
    fig.savefig(out("07_us_mp_oos.png"))
    NUM["fig7"] = {"computed": len(allc), "below_1": n_lt, "stars": n_st, "min": float(rr.min()), "median": float(np.median(rr)),
                   "day1_star_outcomes": {o: r for o, r in d1}, "day1_reduction_pct": [lo1, hi1],
                   "ratio": {o: cu[o]["ratio"] for o in order}, "cw": {o: cu[o]["cw"] for o in order}}

    # ================= 8. 이론 상한 =================
    pts = []
    for t in types:
        for o, j, r, _ in oos_cells(E["types"][t]):
            r2 = E["types"][t]["main"][o]["r2"][j]
            pts.append((t, o, j, r2, 1 - r, 1 - np.sqrt(1 - r2)))
    bd = np.array([p[5] for p in pts])
    n_small = int((bd < 0.01).sum())
    over_ns = [p for p in pts if not same[p[0]] and p[4] > p[5] + 0.005]
    over_s = [p for p in pts if same[p[0]] and p[4] > p[5] + 0.005]
    assert n_small > len(pts) / 2, (n_small, len(pts))
    title = nb(f"R²가 허락하는 개선폭이 {len(pts)}개 조합 중 {n_small}개({100 * n_small / len(pts):.0f}%)에서 1% 미만이다: 반응을 정확히 알아도 줄일 수 있는 RMSE가 작다")
    sub = ("점 하나 = 사건 유형 × 결과변수 × 시점의 조합. 가로 = 전체 표본 R², 세로 = 표본 외 개선폭(1 − RMSE 비율). 회색 곡선 = 전체 표본 R²로 계산한 기대 상한 1 − √(1 − R²). "
           f"평가 구간이 달라 점이 곡선을 넘을 수 있다(사전 예측 유형에서 0.5%p 넘게 넘는 조합 {len(over_ns)}개, 같은 날 잰 유형 {len(over_s)}개). 일본·한국 통화정책은 충격을 결과와 같은 날 재서 예측이 아니라 같은 날 동행이다. " + sub_e)
    leg = [Line2D([], [], color=BLUE, marker="o", ls="", ms=6, label="미국 통화정책"), Line2D([], [], color=GRAY, marker="o", ls="", ms=6, label="유럽 통화정책·유가"),
           Line2D([], [], color=GRAY, marker="o", mfc="#ffffff", mew=1.3, ls="", ms=6, label="일본·한국 통화정책(같은 날)"), Line2D([], [], color=GRAY, lw=1.5, label="이론 상한")]
    fig = frame(9.4, 5.8, title, sub, SRC_A, legend=leg, left=0.9, right=0.4, bottom=0.8)
    ax = style(fig.subplots(1, 1), "both")
    xr = np.linspace(0, max(p[3] for p in pts) * 1.05, 100)
    ax.plot(xr, 1 - np.sqrt(1 - xr), color=GRAY, lw=1.6, zorder=2)
    ax.axhline(0, color=SEC, lw=0.9)
    for t in sorted(types, key=lambda t: t == "us_mp"):
        q = [p for p in pts if p[0] == t]
        col = BLUE if t == "us_mp" else GRAY
        ax.plot([p[3] for p in q], [p[4] for p in q], "o", color=col, mfc="#ffffff" if same[t] else col, mew=1.2, ms=5.5, alpha=0.9, zorder=3)
    ax.set_xlabel("전체 표본 R²")
    ax.set_ylabel("표본 외 개선폭(1 − RMSE 비율)")
    fig.savefig(out("08_bound.png"))
    NUM["fig8"] = {"cells": len(pts), "bound_below_1pct": n_small, "above_bound_predictive": len(over_ns), "above_bound_same_day": len(over_s),
                   "max_bound": float(bd.max()), "max_gain_us_mp": max(p[4] for p in pts if p[0] == "us_mp")}

    # ================= 9. 기간별 안정성 =================
    cs = Tus["stability"]["cells"]
    Tm = [[(cs[o]["diff"][j] / cs[o]["se"][j]) if cs[o]["diff"][j] is not None else None for j in range(len(HZ))] for o in order]
    st_t = stab_t(Tus)
    n_s9 = sum(abs(x) >= 1.96 for x in st_t)
    n_d1 = sum(1 for r in Tm if r[0] is not None and abs(r[0]) >= 1.96)
    pvals = np.array([sup_p[(o, j)] for o in order for j in range(len(HZ))])
    n_sup, n_bon = int((pvals < 0.05).sum()), int((pvals < 0.05 / len(pvals)).sum())
    assert n_d1 == 0 and n_bon == 0 and len(pvals) == 60, (n_d1, n_bon, len(pvals))
    title = nb(f"미국 통화정책 반응이 2014년 전후로 달라졌다는 증거는 약하다: |t| ≥ 1.96인 조합이 {len(st_t)}개 중 {n_s9}개이고 1영업일 반응에는 없으며, 다중검정 보정 시 {n_bon}개다")
    ks = cs["kr_kospi_d"]
    sub = (f"왼쪽: 앞뒤 기간({Tus['stability']['cut']} 분할) 반응 차이의 t = 차이 ÷ 표준오차(HC1), * = |t| ≥ 1.96. — = 앞이나 뒤 사건이 {ev.MIN_ARM}개 미만. "
           f"시점을 모르고 분할점을 찾는 sup-Wald 검정(wild bootstrap {REPS}회)은 분할 시점을 정하지 않아 60개 조합 모두 계산되며, p < 0.05인 조합은 60개 중 {n_sup}개, 0.05/60 기준은 {n_bon}개. "
           "오른쪽: 사건이 쌓일 때마다 이전 사건만으로 다시 추정한 1영업일 반응(25bp 환산)과 ±1.96 표준오차, 점선 = 분할.")
    fig = frame(12.2, 6.9, title, sub, SRC_E, left=1.75, right=0.4, bottom=0.6, wspace=0.55, hspace=0.6)
    gsp = fig.add_gridspec(3, 2, width_ratios=[1.0, 1.05])
    ax = fig.add_subplot(gsp[:, 0])
    heat(ax, Tm, [f"{k}영업일" for k in HZ], 0.0, 4.0, rows=lab, pos=pos, heads=heads, fmt="%.1f",
         marks=[["*" if x is not None and abs(x) >= 1.96 else "" for x in r] for r in Tm])
    cut = pd.Timestamp(Tus["stability"]["cut"] + "-01")
    prev = None
    for r_, (s, nm) in enumerate(zip(PO, ("KOSPI(%)", "국고채 3년(%p)", "원/달러(%)"))):
        ax = style(fig.add_subplot(gsp[r_, 1], sharex=prev), "y")
        prev = ax
        d, b, se, _ = zip(*P9[s]["rows"])
        xs, b, se = pd.to_datetime(list(d)).to_numpy(), np.array(b), np.array(se)
        ax.fill_between(xs, b - 1.96 * se, b + 1.96 * se, color=BLUE, alpha=0.18, lw=0)
        ax.plot(xs, b, color=BLUE, lw=2)
        ax.axhline(0, color=SEC, lw=0.9)
        ax.axvline(cut, color=SEC, ls="--", lw=1)
        ax.set_title(f"{nm}: 이전 사건만으로 추정한 반응", fontsize=8.8, color=INK, loc="left", pad=6)
        if r_ < 2:
            ax.tick_params(labelbottom=False)
    ax.xaxis.set_major_locator(mdates.YearLocator(4))
    ax.xaxis.set_major_formatter(yearfmt)
    fig.savefig(out("09_stability.png"))
    NUM["fig9"] = {"computed": len(st_t), "t_over_196": n_s9, "day1_over_196": n_d1, "sup_p_below_005": n_sup, "sup_p_bonferroni": n_bon,
                   "kospi_day1": {"before": ks["before"][0], "after": ks["after"][0], "diff": ks["diff"][0], "t": ks["diff"][0] / ks["se"][0]},
                   "t": {o: Tm[i] for i, o in enumerate(order)}, "sup_p": {o: [sup_p[(o, j)] for j in range(len(HZ))] for o in order},
                   "path_end": {s: P9[s]["end"] for s in PO}, "path_n": {s: len(P9[s]["rows"]) for s in PO}}

    # ================= 10. 월간 국소투영 표본 외 =================
    TB, HI = lp.TABLE, {"energy": "kr_cpi", "us_mp": "kr_rate"}
    en_r = [c[0] for o in ("kr_impp", "kr_cpi") for c in LPO[("energy", o)] if c]
    en_lt = sum(r < 1 for r in en_r)
    assert en_lt > len(en_r) / 2 and 0.97 < min(en_r) and max(en_r) < 1.01, en_r
    mp_c = [c for (t, o), cs_ in LPO.items() if t == "us_mp" for c in cs_ if c]
    mp_n = sum(1 for r, cw in mp_c if good(r, cw))
    title = nb(f"월간에서는 유가 충격이 물가 예측 RMSE를 {len(en_r)}개 조합 중 {en_lt}개에서 낮추지만 폭은 최대 {100 * (1 - min(en_r)):.1f}%에 그치고, 통화정책 충격은 {len(mp_c)}개 조합 중 {mp_n}개만 기준을 넘는다")
    sub = (f"충격 항을 넣은 식 ÷ 뺀 식의 표본 외 RMSE(1 미만이면 충격이 예측을 돕는다). 확장 윈도우, 평가 시작 {FIRST}, 시계 0·1·3·6·12개월. "
           f"채운 점 = Clark–West t > {CW}(HAC, 시차 h), 빈 점 = 아니다. 파랑 = 소비자물가(유가), 국고채 3년(통화정책).")
    leg = [Line2D([], [], color=SEC, marker="o", ls="", ms=6, label=f"Clark–West t > {CW}"), Line2D([], [], color=SEC, marker="o", mfc="#ffffff", mew=1.3, ls="", ms=6, label="그 밖")]
    fig = frame(11.0, 4.6, title, sub, SRC_LP, legend=leg, left=0.75, right=0.3, bottom=0.85, wspace=0.12)
    axs = fig.subplots(1, 2, sharey=True)
    allv = [1.0]
    for ax, t, ttl in zip(axs, lp.TYPES, ("유가 충격", "미국 통화정책 충격")):
        style(ax, "y")
        ax.axhline(1, color=SEC, lw=1)
        ends = []
        for o in [lp.TYPES[t][1], *lp.TYPES[t][2]]:
            cs_ = LPO[(t, o)]
            xs = [h for h, c in zip(TB, cs_) if c]
            ys = [c[0] for c in cs_ if c]
            col = BLUE if o == HI[t] else GRAY
            ax.plot(xs, ys, color=col, lw=2.4 if o == HI[t] else 1.7, zorder=4 if o == HI[t] else 3)
            for x, c in zip(xs, [c for c in cs_ if c]):
                ax.plot(x, c[0], "o", color=col, mfc=col if good(c[0], c[1]) else "#ffffff", mew=1.3, ms=5.5, zorder=5)
            ends.append((ys[-1], o))
        for y_, (y_end, o) in zip(spread([e[0] for e in ends], 0.006), ends):
            ax.plot([12, 12.5], [y_end, y_], color=GRAY, lw=0.7, zorder=2)   # 선 끝에서 라벨까지 지시선
            ax.text(12.7, y_, LN[o], fontsize=8.2, color=INK, va="center", fontweight="bold" if o == HI[t] else "normal")
            allv += [y_end, y_]
        ax.set_xlim(-0.4, 17.5)
        ax.set_xticks(TB)
        ax.set_xlabel("충격 후 개월")
        ax.set_title(ttl, fontsize=9, color=INK, loc="left", pad=8)
    allv += [c[0] for cs_ in LPO.values() for c in cs_ if c]
    axs[0].set_ylim(min(allv) - 0.003, max(allv) + 0.003)   # 라벨 위치까지 포함(sharey)
    axs[0].set_ylabel("RMSE 비율(충격 넣은 식 ÷ 뺀 식)")
    fig.savefig(out("10_monthly_lp_oos.png"))
    NUM["fig10"] = {"horizons": TB, "ratio": {f"{t}|{o}": [c[0] if c else None for c in v] for (t, o), v in LPO.items()},
                    "cw": {f"{t}|{o}": [c[1] if c else None for c in v] for (t, o), v in LPO.items()},
                    "us_mp_cells": len(mp_c), "us_mp_over_cw": mp_n, "energy_price_ratio_range": [min(en_r), max(en_r)]}

    with open(os.path.join(HERE, "numbers.json"), "w") as f:
        json.dump(r6(NUM), f, ensure_ascii=False, indent=1)
    print("전체 %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
