"""월간 국소투영 파일럿(energy·us_mp): 분석용 그림 10장과 numbers.json.

실행(저장소 루트에서, 프로젝트 환경은 건드리지 않는다):
  uv run --no-project --with matplotlib --with pandas --with statsmodels python -B analysis/03_monthly_lp/charts.py \
      [--artifact 모형산출물_id]
기본은 data/models/current. 산출물(monthly_lp)에 있는 숫자는 산출물에서 읽고, 시작할 때 kecho.lp 함수로 main 조합(mean·se·n)을
다시 계산해 1e-6 안에서 같지 않으면 비정상 종료한다. 산출물에 없는 것(순열 플라시보 검정, 강건성 점검)만 kecho.lp로 계산한다.
DB와 산출물은 읽기만 한다.
"""
import argparse
import json
import os
import sys
import time
from statistics import NormalDist

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from common import AXIS, BLUE, GRAY, GRID, INK, MID, ORANGE, RED, SEC, forest, frame, open_data, style, yearfmt
import matplotlib.dates as mdates
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from statsmodels.regression.linear_model import OLS  # noqa: F401  (lp.estimate와 같은 식)

from kecho import events as ev
from kecho import lp
from kecho.model import dummies

NB = " "   # 줄바꿈 금지 공백
HZ, TB = lp.HORIZONS, lp.TABLE
TI = [HZ.index(h) for h in TB]
LIM = 6.0
cm = LinearSegmentedColormap.from_list("div", [BLUE, "#9dc8f7", MID, "#f7a6a6", RED])
SHORT = {"kr_impp_oil": "원유 수입물가", "kr_impp": "수입물가", "kr_cpi": "소비자물가", "kr_tot": "교역조건", "us_rate": "미국 2년 금리",
         "kr_rate": "국고채 3년", "kr_loan_hh": "가계대출 금리", "kr_loan_firm": "기업대출 금리", "kr_spread_aa": "신용 스프레드"}
ETY = {"energy": "유가 충격", "us_mp": "통화정책 충격"}
S_K = "Känzig OPEC 발표 서프라이즈"
S_FR = "FRBSF 통화정책 서프라이즈(Bauer–Swanson)"
S_JK = "Jarociński–Karadi 연준 충격"
S_EC, S_FD = "한국은행 ECOS", "FRED"
SRC_EN = "자료: %s, %s" % (S_K, S_EC)
SRC_MP = "자료: %s, %s, %s" % (S_FR, S_EC, S_FD)
SRC_MP_RAW = "자료: %s, %s, %s, %s" % (S_FR, S_JK, S_EC, S_FD)
TICK = [0, 1, 3, 6, 12]


def tab(m):
    """BAND → table 시차만 뽑은 {mean, se, mde, n, t, lo, hi}."""
    g = lambda k: [m[k][i] for i in TI]   # noqa: E731
    return {**{k: g(k) for k in ("mean", "se", "mde", "n", "lo", "hi")}, "t": [m["mean"][i] / m["se"][i] for i in TI]}


def cell_text(ax, x, y, t, mark, fs=9):
    rgb = cm((np.clip(t, -LIM, LIM) + LIM) / (2 * LIM))[:3]
    L = 0.2126 * rgb[0] ** 2.2 + 0.7152 * rgb[1] ** 2.2 + 0.0722 * rgb[2] ** 2.2
    ax.text(x, y, "%.1f%s" % (t + 0.0 if round(t, 1) else 0.0, mark), ha="center", va="center", fontsize=fs,
            fontweight="bold" if mark else "normal", color="#ffffff" if (L + 0.05) < 0.18 else INK)


def mark(t, crit, target=False):
    return "**" if (abs(t) >= crit and not target) else ("*" if abs(t) >= 1.96 else "")


# ---------- 순열 플라시보 검정용 빠른 t (lp.estimate와 같은 식) ----------
def base_x(y, idx):
    """설계 행렬 가운데 충격과 무관한 열: 상수, Δy 시차 12개, 월 더미."""
    n = len(y)
    d = np.r_[np.nan, np.diff(y)]
    return np.column_stack([np.ones(n)] + [np.r_[np.full(j, np.nan), d[:n - j]] for j in range(1, lp.LAGS + 1)] + [dummies(idx)])


def shock_x(s):
    n = len(s)
    return np.column_stack([s] + [np.r_[np.full(j, np.nan), s[:n - j]] for j in range(1, lp.LAGS + 1)])


def fast_t(B, SX, out, y, h):
    """y[t+h] − y[t−1]를 [B, SX]에 회귀한 s 기울기의 HC1 t."""
    n = len(y)
    lead = np.r_[y[h:], np.full(h, np.nan)] - np.r_[np.nan, y[:n - 1]]
    X = np.column_stack([B, SX])
    keep = ~np.isnan(lead) & ~np.isnan(X).any(1) & ~out
    Xk, yk = X[keep], lead[keep]
    P = np.linalg.inv(Xk.T @ Xk)
    b = P @ Xk.T @ yk
    e = yk - Xk @ b
    nn, k = Xk.shape
    V = P @ ((Xk * (e ** 2)[:, None]).T @ Xk) @ P * nn / (nn - k)
    j = B.shape[1]
    return b[j] / np.sqrt(V[j, j])


def r6(x):
    if isinstance(x, dict):
        return {k: r6(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [r6(v) for v in x]
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, np.integer)):
        return int(x)
    return round(float(x), 6) if isinstance(x, (float, np.floating)) else x


def nb(s):
    """제목 끝 낱말 하나가 다음 줄로 떨어지지 않게 마지막 공백을 줄바꿈 금지 공백으로."""
    a, b = s.rsplit(" ", 1)
    return a + NB + b


def spread(ys, gap):
    """직접 이름표 y 위치: 위에서 아래로 gap 이상 떨어지게 민다."""
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    out = list(ys)
    for a, b in zip(order, order[1:]):
        if out[b] - out[a] < gap:
            out[b] = out[a] + gap
    mid = (np.mean(ys) - np.mean(out))
    return [y + mid for y in out]


def unit_of(o, M):
    return "%p" if M["outcomes"][o]["unit"] == "percentage points" else "%"


def irf(ax, m, color=BLUE, line=True, a1=0.15, a2=0.30):
    mean, se = np.array(m["mean"]), np.array(m["se"])
    ax.fill_between(HZ, mean - 1.645 * se, mean + 1.645 * se, color=color, alpha=a1, lw=0)
    ax.fill_between(HZ, mean - se, mean + se, color=color, alpha=a2, lw=0)
    if line:
        ax.plot(HZ, mean, color=color, lw=1.9, marker="o", ms=3.6, mec="#ffffff", mew=1)
    ax.axhline(0, color=SEC, lw=0.9, zorder=1)
    ax.set_xticks(TICK)


LEG = [Line2D([], [], color=BLUE, marker="o", ms=4, lw=1.8, label="점추정"),
       Patch(fc=BLUE, alpha=0.35, label="68% 구간(±1 표준오차)"), Patch(fc=BLUE, alpha=0.15, label="90% 구간(±1.645 표준오차)")]


def grid(fig, nr, nc, sharey=False):
    axs = fig.subplots(nr, nc, squeeze=False, sharey=sharey)
    for ax in axs.flat:
        style(ax, "y")
    return axs


def main():
    t0 = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact", default="current")
    a = ap.parse_args()
    fig_dir = os.path.join(HERE, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    mid, art, con = open_data(a.artifact)
    spec, when = art["spec"], art["data_asof"]
    M = art["monthly_lp"]
    assert M["horizons"] == HZ and M["table"] == TB and M["lags"] == lp.LAGS and M["pre"] == lp.PRE
    daily = ev.load(con, when)
    raw, _ = ev.apply(daily, ev.review(con))
    mon = lp.load(con, when)
    kd = ev.latest(daily)
    idx = lp.axis(*mon.values(), *(raw.get(x) for x in ("kr_corp_aa_d", "ev_energy", ev.INSTRUMENT)))
    ex = spec["instrument_exclude"]
    T = M["types"]
    assert T["energy"]["available"] and T["us_mp"]["available"]
    CC = {"energy": ev.SHOCKS["energy"][0], "us_mp": spec["shock_size"] / ev.latest(mon, spec["kappa"])}
    CRAW = spec["shock_size"] / kd
    S = {t: lp.series(lp.TYPES[t][0], raw, mon, idx) for t in lp.TYPES}
    SRAW = lp.series(ev.INSTRUMENT, raw, mon, idx)
    Y = {o: lp.series(o, raw, mon, idx) for o in lp.OUTCOMES}

    # ---- 산출물과 같은지: main 조합 mean·se·n (두 유형 + raw + ctrl 제외하고 main) ----
    def check(blk, s, c, outs, label):
        for o in outs:
            r = [lp.estimate(Y[o], s, h, idx, ex) for h in HZ]
            assert np.allclose([x[0] * c for x in r], blk[o]["mean"], atol=1e-6, rtol=0), (label, o, "mean")
            assert np.allclose([x[1] * abs(c) for x in r], blk[o]["se"], atol=1e-6, rtol=0), (label, o, "se")
            assert [x[2] for x in r] == blk[o]["n"], (label, o, "n")
    for t in T:
        check(T[t]["main"], S[t], CC[t], T[t]["main"], t)
    raw_v = next(v for v in T["us_mp"]["variants"] if v["id"] == "raw")
    check(raw_v["main"], SRAW, CRAW, raw_v["main"], "raw")
    print("산출물 재계산 일치 %.1fs" % (time.time() - t0))

    outs_of = {t: [T[t]["target"]] + [o for o in T[t]["main"] if o != T[t]["target"]] for t in T}
    assert outs_of["energy"] == ["kr_impp_oil", "kr_impp", "kr_cpi", "kr_tot"], outs_of
    assert outs_of["us_mp"] == ["us_rate", "kr_rate", "kr_loan_hh", "kr_loan_firm", "kr_spread_aa"], outs_of
    # ---- 순열 플라시보 검정 ----
    out_m = lp.inside(idx, ex)
    PERM = {}
    for key, t_, s, nm in (("energy", "energy", S["energy"], "energy 주 결과"), ("us_mp", "us_mp", S["us_mp"], "us_mp 주 결과"), ("us_mp_raw", "us_mp", SRAW, "us_mp raw")):
        outs = [o for o in outs_of[t_] if o != T[t_]["target"]]
        Bs = {o: base_x(Y[o], idx) for o in outs}
        blk = T["us_mp"]["variants"][0]["main"] if key == "us_mp_raw" else T[t_]["main"]
        sx = shock_x(s)
        act = [[fast_t(Bs[o], sx, out_m, Y[o], h) for h in TB] for o in outs]
        for oi, o in enumerate(outs):   # lp.estimate의 t와 같은지
            ref = [lp.estimate(Y[o], s, h, idx, ex)[:2] for h in TB]
            assert np.allclose(act[oi], [b / e for b, e in ref], atol=1e-8, rtol=1e-8), (key, o)
            assert np.allclose(act[oi], [blk[o]["mean"][i] / blk[o]["se"][i] for i in TI], atol=1e-4, rtol=1e-4), (key, o)
        act = np.abs(np.array(act))
        rng = np.random.default_rng(0)
        ok = ~np.isnan(s)
        vals = s[ok]
        mx = np.empty(999)
        for r in range(999):
            sp = s.copy()
            sp[ok] = rng.permutation(vals)
            sx = shock_x(sp)
            mx[r] = max(abs(fast_t(Bs[o], sx, out_m, Y[o], h)) for o in outs for h in TB)
        PERM[key] = {"name": nm, "actual": float(act.max()), "q95": float(np.quantile(mx, 0.95)), "p": (1 + int((mx >= act.max()).sum())) / 1000,
                     "any_196": float((mx >= 1.96).mean()), "n_cells": int(act.size), "n_over_196": int((act >= 1.96).sum()), "n_over_crit": int((act >= T[t_]["crit"]).sum()),
                     "perm_max": mx.tolist()}
    print("순열 플라시보 검정 %.1fs" % (time.time() - t0))

    # ---- 강건성 점검: energy kr_impp, kr_cpi × h 1·6 ----
    RB, RH = ["kr_impp", "kr_cpi"], [1, 6]
    c_e = CC["energy"]
    en = T["energy"]
    ctrl = en["variants"][0]["main"]
    def mk(o, h, **kw):
        b, se, n = lp.estimate(Y[o], S["energy"], h, idx, kw.pop("ex", ex), **kw)[:3]
        return {"mean": b * c_e, "se": se * c_e, "n": n}
    def art_cell(blk, o, h):
        i = HZ.index(h)
        return {"mean": blk[o]["mean"][i], "se": blk[o]["se"][i], "n": blk[o]["n"][i]}
    ROB_ROWS = [("main", "주 결과"), ("ctrl", "원유 수입물가 시차 통제"), ("all", "제외 구간 없음"), ("lags6", "시차 6개"),
                ("pre2013", "2012년까지"), ("post2013", "2013년부터")]
    ROB = {}
    for o in RB:
        for h in RH:
            ROB["%s_h%d" % (o, h)] = {"main": art_cell(en["main"], o, h), "ctrl": art_cell(ctrl, o, h), "all": art_cell(en["all"], o, h),
                                      "lags6": mk(o, h, lags=6),
                                      "pre2013": mk(o, h, ex=ex + [["2013-01", "2099-12"]]),
                                      "post2013": mk(o, h, ex=ex + [["2000-01", "2012-12"]])}
    print("강건성 점검 %.1fs" % (time.time() - t0))
    figures(**{k: v for k, v in locals().items() if k not in ("t", "s", "o", "h", "key", "blk", "sx", "mx", "r", "sp", "ok", "vals", "rng", "oi", "ref", "act", "Bs", "outs", "t_", "nm", "k", "v", "i", "q")})
    print("전체 %.1fs" % (time.time() - t0))



def figures(**g):
    globals().update(g)
    out = lambda n: os.path.join(fig_dir, n)   # noqa: E731
    lab = lambda o: SHORT[o]   # noqa: E731
    en, mp = T["energy"], T["us_mp"]
    rawm = mp["variants"][0]["main"]
    ctrlm = en["variants"][0]["main"]
    TT = {"energy": {o: tab(en["main"][o]) for o in en["main"]}, "us_mp": {o: tab(mp["main"][o]) for o in mp["main"]}}
    TRAW = {o: tab(rawm[o]) for o in rawm}
    crit = {"energy": en["crit"], "us_mp": mp["crit"]}
    nonT = {t: [o for o in outs_of[t] if o != T[t]["target"]] for t in T}
    tt = lambda t, o, k: TT[t][o]["t"][k]   # noqa: E731
    N = {}   # 제목 근거 숫자

    # ================= 1. 히트맵 =================
    cnt = {t: {"star": sum(abs(x) >= 1.96 for o in nonT[t] for x in TT[t][o]["t"]),
               "dstar": sum(abs(x) >= crit[t] for o in nonT[t] for x in TT[t][o]["t"])} for t in T}
    assert cnt["energy"]["star"] == 8 and cnt["energy"]["dstar"] == 0 and cnt["us_mp"]["star"] == 0 and cnt["us_mp"]["dstar"] == 0, cnt
    assert all(x > 0 for o in ("kr_impp", "kr_cpi") for x in TT["energy"][o]["t"]) and all(x < 0 for x in TT["energy"]["kr_tot"]["t"])
    assert en["cells"] == 15 and mp["cells"] == 20
    title = nb("유가 충격 후 수입물가와 소비자물가는 오르고 15개 조합 중 %d개가 개별 기준을 넘지만, 다중검정 보정 기준을 넘는 조합은 없다. 미국 통화정책 충격은 20개 조합 모두 유의하지 않다" % cnt["energy"]["star"])
    sub = ("충격 1단위당 반응의 t-통계량(추정치 ÷ 표준오차, HC1). 유가: 선물 10%% 상승 OPEC 발표가 있은 달(표본 277개월), 미국 통화정책: 2년물 +25bp 서프라이즈(직교화)가 있은 달(253개월). "
           "* |t| ≥ 1.96, ** |t| ≥ 다중검정 보정 기준(유가 %.2f, 통화정책 %.2f). 충격 확인 행은 조합 수에 넣지 않고 *까지만 표시." % (en["crit"], mp["crit"]))
    W, H = 12.4, 6.2
    fig = frame(W, H, title, sub, SRC_EN + ", " + S_FR.split("(")[0] + ", " + S_FD, left=0.35, right=0.35, bottom=0.6)
    cell, gap = 0.62, 0.35
    ytop = fig.subplotpars.top * H - 0.6
    cax_dummy = None
    for t, x0, hdr in (("energy", 2.1, "유가 충격: 원유 수입물가 → 수입물가 → 소비자물가·교역조건"), ("us_mp", 8.1, "미국 통화정책 충격(직교화)")):
        rows = outs_of[t]
        pos = [0.0] + [1.0 + gap + i for i in range(len(rows) - 1)]
        ax = fig.add_axes([x0 / W, (ytop - (pos[-1] + 1) * cell) / H, 4.0 / W, (pos[-1] + 1) * cell / H])
        for i, o in enumerate(rows):
            for j, k in enumerate(TI):
                v = M_T = T[t]["main"][o]["mean"][k] / T[t]["main"][o]["se"][k]
                ax.add_patch(Rectangle((j - 0.5, pos[i] - 0.5), 1, 1, fc=cm((np.clip(v, -LIM, LIM) + LIM) / (2 * LIM)), ec="#ffffff", lw=2))
                cell_text(ax, j, pos[i], v, mark(v, crit[t], o == T[t]["target"]), 9.5)
        ax.set_xlim(-0.5, 4.5)
        ax.set_ylim(pos[-1] + 0.5, -0.5)
        ax.set_yticks(pos, [lab(o) + (" (충격 확인)" if o == T[t]["target"] else "") for o in rows], fontsize=8.7, color=INK)
        ax.set_xticks(range(5), ["%d개월" % h for h in TB], fontsize=8.5, color=INK)
        ax.xaxis.tick_top()
        ax.tick_params(length=0)
        for s_ in ax.spines.values():
            s_.set_visible(False)
        ax.set_title(hdr, fontsize=9.5, fontweight="bold", color=INK, loc="left", pad=24, x=-0.43)
    import matplotlib.cm as mcm
    from matplotlib.colors import Normalize
    cax = fig.add_axes([4.4 / W, 0.55 / H, 3.6 / W, 0.016 * 6.7 / H])
    cb = fig.colorbar(mcm.ScalarMappable(Normalize(-LIM, LIM), cm), cax=cax, orientation="horizontal", ticks=[-6, -3, 0, 3, 6])
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=7.5, length=2)
    cb.set_label("t-통계량 (±6 이상은 같은 색)", fontsize=7.5, color=SEC)
    fig.savefig(out("01_overview.png"))
    N["fig1"] = {"energy_cells_over_196": cnt["energy"]["star"], "energy_cells_over_crit": cnt["energy"]["dstar"], "us_mp_over_196": cnt["us_mp"]["star"], "us_mp_over_crit": cnt["us_mp"]["dstar"]}

    # ================= 2. 충격 =================
    dates = [p.to_timestamp() for p in idx]
    sh = {t: S[t] / CC[t] for t in T}
    stats = {}
    for t in T:
        o_ = ~out_m & ~np.isnan(S[t])
        stats[t] = {"max_abs_outside": float(np.nanmax(abs(sh[t][o_]))), "nonzero": int((S[t][o_] != 0).sum()), "sd": float(np.std(S[t][o_], ddof=1) / abs(CC[t])), "max_abs": float(np.nanmax(abs(sh[t]))),
                    "share_ge1": float((abs(sh[t][o_]) >= 1).sum() / (S[t][o_] != 0).sum())}
        assert stats[t]["nonzero"] == T[t]["shock"]["nonzero"] and abs(stats[t]["sd"] - T[t]["shock"]["sd"]) < 1e-5, t
    assert all(stats[t]["sd"] < 0.2 and stats[t]["share_ge1"] == 0 for t in T)
    title = nb("충격이 있는 달은 유가 %d개, 미국 통화정책 %d개이고, 보통 달의 크기는 1단위의 %.2f배와 %.2f배다"
               % (stats["energy"]["nonzero"], stats["us_mp"]["nonzero"], stats["energy"]["sd"], stats["us_mp"]["sd"]))
    assert max(stats[t]["max_abs_outside"] for t in T) < 1.0
    sub = "달별 충격을 표시 단위(1 = 유가 선물 10%% 상승, 또는 미국 2년물 금리 25bp 상승)로 환산한 값. 회색 띠는 제외 구간(2008-07~2009-06, 2020-03~2020-12). 표준편차·달 수는 제외 구간 밖. 유가는 %s, 통화정책은 %s까지 데이터가 있다." % (T["energy"]["shock"]["end"], T["us_mp"]["shock"]["end"])
    fig = frame(12, 6.0, title, sub, SRC_EN + ", " + S_FR.split("(")[0], left=0.7, right=0.3, bottom=0.6, hspace=0.55)
    axs = grid(fig, 2, 1)[:, 0]
    for ax, t, nm in zip(axs, T, ("유가 충격: OPEC 발표 서프라이즈의 달별 합", "미국 통화정책 충격: 직교화한 서프라이즈의 월별 값")):
        for lo, hi in ex:
            ax.axvspan(dates[idx.get_loc(lo)] - np.timedelta64(15, "D"), dates[idx.get_loc(hi)] + np.timedelta64(15, "D"), color="#ececec", lw=0, zorder=0)
        v = sh[t]
        ax.bar(dates, np.nan_to_num(v), width=24, color=BLUE, lw=0, zorder=3)
        ax.axhline(0, color=SEC, lw=0.9)
        ax.set_xlim(dates[0] - np.timedelta64(100, "D"), dates[-1] + np.timedelta64(100, "D"))
        ax.xaxis.set_major_locator(mdates.YearLocator(2))
        ax.xaxis.set_major_formatter(yearfmt)
        ax.set_title("%s   (충격이 있는 달 %d개월, 표준편차 %.2f단위)" % (nm, stats[t]["nonzero"], stats[t]["sd"]), fontsize=9, color=INK, loc="left", pad=8)
        ax.set_ylabel("충격(단위)")
        last = str(idx[~np.isnan(S[t])][-1])
        if last < str(idx[-1]):
            ax.text(dates[idx.get_loc(last)] + np.timedelta64(60, "D") * (1 if t == "us_mp" else -1), ax.get_ylim()[1] * 0.85, "데이터 끝 " + last, fontsize=7.5, color=SEC, va="top", ha="left" if t == "us_mp" else "right")
    for ax_ in axs:
        ax_.text(dates[idx.get_loc(ex[0][0])] + np.timedelta64(8, "D"), ax_.get_ylim()[1] * 0.97 if ax_ is axs[0] else ax_.get_ylim()[0] * 0.97, "제외 구간", fontsize=7.5, color=SEC, va="top" if ax_ is axs[0] else "bottom")
    fig.savefig(out("02_shocks.png"))
    N["fig2"] = stats

    # ================= 3. energy 반응 =================
    c90 = lambda t, o: [h for h in HZ if abs(T[t]["main"][o]["mean"][h] / T[t]["main"][o]["se"][h]) >= 1.645]   # noqa: E731
    for o in ("kr_impp", "kr_cpi"):
        assert all(x > 0 for x in en["main"][o]["mean"])
    assert all(x < 0 for x in en["main"]["kr_tot"]["mean"])
    n90 = {o: len(c90("energy", o)) for o in outs_of["energy"]}
    assert (n90["kr_impp"], n90["kr_cpi"], n90["kr_tot"]) == (12, 12, 4), n90
    title = nb("유가 충격 후 수입물가와 소비자물가의 점추정은 13개 시계 모두 양(+), 교역조건은 모두 음(−)이다. 90%% 구간이 0을 벗어나는 시계는 수입물가 %d개, 소비자물가 %d개, 교역조건 %d개다"
               % (n90["kr_impp"], n90["kr_cpi"], n90["kr_tot"]))
    sub = "유가 선물을 10% 올리는 OPEC 발표가 있은 달(충격 1단위) 이후 0~12개월의 누적 반응. 단위는 패널 제목. 월간 국소투영, 표본 2001-02~ (제외 구간 2008-07~2009-06, 2020-03~2020-12), 277개월."
    fig = frame(12, 3.95, title, sub, SRC_EN, legend=LEG, left=0.75, right=0.3, bottom=0.85, wspace=0.28)
    axs = grid(fig, 1, 4)[0]
    for ax, o in zip(axs, outs_of["energy"]):
        irf(ax, en["main"][o])
        ax.set_title("%s (%s)%s" % (lab(o), unit_of(o, M), " · 충격 확인" if o == en["target"] else ""), fontsize=9, color=INK, loc="left", pad=8)
        ax.set_xlabel("충격 후 개월")
    fig.savefig(out("03_energy_irf.png"))
    N["fig3"] = {"n_over_1645": n90}

    # ================= 4. us_mp 반응 =================
    over = [(o, h) for o in outs_of["us_mp"] for h in HZ if abs(mp["main"][o]["mean"][h] / mp["main"][o]["se"][h]) >= 1.645]
    assert over == [("kr_spread_aa", 2)], over
    assert abs(mp["main"]["us_rate"]["mean"][1]) < 0.3
    title = nb("미국 통화정책 충격(직교화) 후 65개 반응 가운데 90% 구간이 0을 벗어나는 곳은 신용 스프레드 2개월째 하나뿐이고, 충격 확인 변수인 미국 2년 금리도 유의하지 않다")
    sub = "미국 2년물 금리를 25bp 올리는 통화정책 서프라이즈(직교화)가 있은 달 이후 0~12개월의 누적 반응. 단위는 패널 제목. 월간 국소투영, 253개월(제외 구간 2008-07~2009-06, 2020-03~2020-12)."
    fig = frame(10.4, 6.5, title, sub, SRC_MP, legend=LEG, left=0.75, right=0.3, bottom=0.85, wspace=0.3, hspace=0.62)
    axs = grid(fig, 2, 3)
    for ax, o in zip(axs.flat, outs_of["us_mp"]):
        irf(ax, mp["main"][o])
        ax.set_title("%s (%s)%s" % (lab(o), unit_of(o, M), "  충격 확인" if o == mp["target"] else ""), fontsize=9, color=INK, loc="left", pad=8)
        ax.set_xlabel("충격 후 개월")
    axs.flat[-1].axis("off")
    fig.savefig(out("04_us_mp_irf.png"))
    N["fig4"] = {"over_1645": over}

    # ================= 5. 최소 탐지 효과 =================
    d3 = art["event_studies"]["types"]["us_mp"]["main"]["kr_rate3_d"]
    assert art["event_studies"]["outcomes"]["kr_rate3_d"]["unit"] == "percentage points"
    daily_mde = d3["se"][0] * lp.MDE_FACTOR
    mon_mde = mp["main"]["kr_rate"]["mde"][0]
    ratio = mon_mde / daily_mde
    assert 2.5 < ratio < 3.0
    assert all(en["main"][o]["mde"][12] > en["main"][o]["mde"][0] for o in nonT["energy"]) and all(mp["main"][o]["mde"][12] > mp["main"][o]["mde"][0] for o in nonT["us_mp"])
    title = nb("월간 데이터는 일별보다 무디다: 국고채 3년 금리가 충격 달에 보이려면 %.2f%%p 움직여야 해 일별(%.2f%%p)의 %.1f배이고, 최소 탐지 효과는 시계가 길수록 커진다" % (mon_mde, daily_mde, ratio))
    sub = "최소 탐지 효과 = 2.8 × 표준오차(양측 5%, 검정력 80%로 유의하려면 필요한 최소 반응). 충격 1단위당(왼쪽: 미국 2년물 +25bp, 오른쪽: 유가 선물 +10%). 충격 확인 변수(미국 2년 금리, 원유 수입물가)는 뺐다. 마름모는 일별 결과(충격 후 1영업일)."
    fig = frame(11.4, 4.7, title, sub, SRC_MP + ", " + S_K, left=0.75, right=0.3, bottom=0.9, wspace=0.28)
    axs = grid(fig, 1, 2)[0]
    sty = {0: (BLUE, "o", "-"), 1: (ORANGE, "s", "-"), 2: (GRAY, "^", "-"), 3: ("#4d4d4d", "D", "--")}
    for ax, t, ttl, uu in ((axs[0], "us_mp", "미국 통화정책 충격(직교화)", "%p"), (axs[1], "energy", "유가 충격", "%")):
        ys = []
        for i, o in enumerate(nonT[t]):
            col, mk_, ls = sty[i]
            ax.plot(HZ, T[t]["main"][o]["mde"], color=col, ls=ls, lw=1.8, marker=mk_, ms=3.4, mec="#ffffff", mew=0.8)
            ys.append(T[t]["main"][o]["mde"][-1])
        top = max(ys + [daily_mde if t == "us_mp" else 0])
        for i, (y_, o) in enumerate(zip(spread(ys, 0.075 * top), nonT[t])):
            col, mk_, ls = sty[i]
            ax.plot([12.4, 13.2], [y_, y_], color=col, ls=ls, lw=1.8, clip_on=False)
            ax.plot([12.8], [y_], marker=mk_, color=col, ms=3.8, mec="#ffffff", mew=0.6, clip_on=False)
            ax.text(13.5, y_, lab(o), fontsize=8.2, color=INK, va="center")
        ax.set_xlim(-0.4, 17.2)
        ax.set_ylim(0, top * 1.1)
        ax.set_xticks(TICK)
        ax.set_xlabel("충격 후 개월")
        ax.set_ylabel("최소 탐지 효과 (%s)" % uu)
        ax.set_title(ttl, fontsize=9.5, color=INK, loc="left", pad=8)
    ax = axs[0]
    ax.plot([0], [daily_mde], "D", color=INK, ms=6, mfc="#ffffff", mew=1.3, zorder=5)
    ax.annotate("일별 국고채 3년\n(1영업일) %.2f%%p" % daily_mde, xy=(0, daily_mde), xytext=(1.0, 0.02), fontsize=8, color=INK, va="bottom",
                arrowprops=dict(arrowstyle="-", color=SEC, lw=0.8))
    fig.savefig(out("05_mde.png"))
    daily_cmp = {"daily_se_0": d3["se"][0], "daily_mde": daily_mde, "monthly_se_0": mp["main"]["kr_rate"]["se"][0], "monthly_mde_0": mon_mde, "ratio_mde": ratio}

    # ================= 6. 사전 추세 =================
    groups6 = [("유가 충격: 주 결과", [en["main"][o]["pre_t"] for o in outs_of["energy"]], [lab(o) + (" (충격 확인)" if o == en["target"] else "") for o in outs_of["energy"]]),
               ("미국 통화정책 충격: 주 결과(직교화)", [mp["main"][o]["pre_t"] for o in outs_of["us_mp"]], [lab(o) + (" (충격 확인)" if o == mp["target"] else "") for o in outs_of["us_mp"]]),
               ("미국 통화정책 충격: 비교(원 서프라이즈의 달별 합)", [rawm[o]["pre_t"] for o in outs_of["us_mp"]], [lab(o) + (" (충격 확인)" if o == mp["target"] else "") for o in outs_of["us_mp"]])]
    ge = lambda ls: max(abs(x) for r in ls for x in r)   # noqa: E731
    en_non = [en["main"][o]["pre_t"] for o in nonT["energy"]]
    assert ge(en_non) < 1.96 and ge(groups6[1][1]) < 1.96 and ge(groups6[2][1]) >= 3.8
    raw_us = rawm["us_rate"]["pre_t"]
    assert max(raw_us) > 3.8 and max(raw_us) == raw_us[1]
    over_en = [o for o in outs_of["energy"] if max(abs(x) for x in en["main"][o]["pre_t"]) >= 1.96]
    assert over_en == ["kr_impp_oil"] and all(abs(x) < 1.96 for o in outs_of["us_mp"] for x in mp["main"][o]["pre_t"])
    title = nb("원 서프라이즈는 충격 전부터 금리가 오르고 있었다(미국 2년 금리 t = %.1f). 직교화한 서프라이즈는 모두 1.96 아래이고, 유가 충격은 원유 수입물가만 넘는다" % raw_us[1])
    sub = "충격 직전 k개월(k = 1·3·6) 동안의 변화를 충격에 회귀한 t-통계량. 0에서 멀수록 충격 전부터 한쪽으로 움직이고 있었다. 속이 찬 점은 |t| ≥ 1.96. 제외 구간 밖 표본, HC1."
    n_rows = sum(len(g[1]) for g in groups6) + 2 * 0.9
    fig = frame(9.4, 7.0, title, sub, SRC_MP_RAW + ", " + S_K, left=2.4, right=0.4, bottom=0.8)
    ax = fig.add_subplot(111)
    style(ax, "x")
    pos, p_ = [], 0.0
    mk6 = {0: "o", 1: "s", 2: "^"}
    for gname, vals, names in groups6:
        ax.text(-4.4, p_ - 0.1, gname, fontsize=9, fontweight="bold", color=INK, ha="left", va="center", bbox=dict(fc="#ffffff", ec="none", pad=1.5), zorder=4)
        ax.text(0.0, 0, "")
        p_ += 0.55
        for v_, nm_ in zip(vals, names):
            for kk, x in enumerate(v_):
                ax.plot([x], [p_ + (kk - 1) * 0.17], mk6[kk], color=BLUE, ms=5.2, mfc=BLUE if abs(x) >= 1.96 else "#ffffff", mew=1.2, zorder=3)
            pos.append((p_, nm_))
            p_ += 1.0
        p_ += 0.7
    ax.axvline(0, color=SEC, lw=0.9)
    for xv in (-1.96, 1.96):
        ax.axvline(xv, color=GRAY, lw=0.9, ls="--", zorder=1)
    ax.set_yticks([p for p, _ in pos], [n for _, n in pos], fontsize=8.5, color=INK)
    ax.set_ylim(p_ - 0.7, -0.6)
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("사전 추세 t-통계량")
    ax.set_xlim(-4.5, 4.5)
    ax.legend(handles=[Line2D([], [], color=BLUE, marker=mk6[i], ls="", ms=5, mfc="#ffffff", mew=1.2, label="k = %d개월" % k_) for i, k_ in enumerate(lp.PRE)] + [Line2D([], [], color=GRAY, ls="--", label="±1.96")],
              loc="lower right", frameon=False, fontsize=8, labelcolor=SEC)
    fig.savefig(out("06_pretrend.png"))
    pre_t = {"energy": {o: en["main"][o]["pre_t"] for o in outs_of["energy"]}, "us_mp": {o: mp["main"][o]["pre_t"] for o in outs_of["us_mp"]},
             "us_mp_raw": {o: rawm[o]["pre_t"] for o in outs_of["us_mp"]}}

    # ================= 7. raw vs 직교화 =================
    r_over = [(o, h) for o in nonT["us_mp"] for h in TB if abs(rawm[o]["mean"][h] / rawm[o]["se"][h]) >= mp["crit"]]
    assert r_over == [("kr_loan_firm", 6)], r_over
    assert all(abs(mp["main"][o]["mean"][h] / mp["main"][o]["se"][h]) < 1.96 for o in nonT["us_mp"] for h in TB)
    lf = rawm["kr_loan_firm"]["mean"][6]
    pre_us = max(abs(x) for x in rawm["us_rate"]["pre_t"])
    assert pre_us >= 1.96
    title = nb("원 서프라이즈로 추정하면 기업대출 금리가 6개월 뒤 %.2f%%p 올라 다중검정 보정 기준도 넘지만, 서프라이즈가 클수록 그 전부터 미국 2년 금리가 이미 더 올라 있었고(사전 추세 t = %.1f) 직교화한 주 결과에서는 어느 조합도 유의하지 않다" % (lf, pre_us))
    sub = "미국 2년물 금리를 25bp 올리는 서프라이즈가 있은 달 이후 0~12개월의 누적 반응, 구간은 68%(±1 표준오차). 파랑 = 직교화 서프라이즈(주 결과, 253개월), 회색 = 비교(일별 결과와 같은 원 서프라이즈의 달별 합, 286개월). 충격 확인 변수는 미국 2년 금리."
    leg7 = [Line2D([], [], color=BLUE, marker="o", ms=4, lw=1.8, label="주 결과(직교화)"), Line2D([], [], color=GRAY, marker="o", ms=4, lw=1.8, label="비교(원 서프라이즈의 달별 합)"),
            Patch(fc=GRAY, alpha=0.3, label="68% 구간")]
    fig = frame(12, 4.2, title, sub, SRC_MP_RAW, legend=leg7, left=0.75, right=0.3, bottom=0.85, wspace=0.28)
    axs = grid(fig, 1, 4)[0]
    for ax, o in zip(axs, ["us_rate", "kr_rate", "kr_loan_hh", "kr_loan_firm"]):
        for m_, col in ((rawm[o], GRAY), (mp["main"][o], BLUE)):
            mean, se = np.array(m_["mean"]), np.array(m_["se"])
            ax.fill_between(HZ, mean - se, mean + se, color=col, alpha=0.28, lw=0)
            ax.plot(HZ, mean, color=col, lw=1.9, marker="o", ms=3.4, mec="#ffffff", mew=1)
        ax.axhline(0, color=SEC, lw=0.9, zorder=1)
        ax.set_xticks(TICK)
        ax.set_xlabel("충격 후 개월")
        ax.set_title("%s (%%p)%s" % (lab(o), "  충격 확인" if o == "us_rate" else ""), fontsize=9, color=INK, loc="left", pad=8)
    fig.savefig(out("07_raw_vs_orth.png"))
    N["fig7"] = {"raw_loan_firm_6": lf, "raw_loan_firm_6_t": rawm["kr_loan_firm"]["mean"][6] / rawm["kr_loan_firm"]["se"][6]}

    # ================= 8. 하나씩 제외 =================
    for o in outs_of["energy"]:
        m = en["main"][o]
        for h in HZ:
            assert (m["lo"][h] > 0) == (m["mean"][h] > 0) and (m["hi"][h] > 0) == (m["mean"][h] > 0), (o, h)
            assert m["lo"][h] <= m["mean"][h] + 1e-9 and m["mean"][h] <= m["hi"][h] + 1e-9
    title = nb("사건월을 하나씩 제외해도 유가 충격 반응의 부호는 네 변수의 13개 시계 모두에서 바뀌지 않는다")
    sub = "점추정과, 회귀에 든 사건월(충격 ≠ 0) 가운데 하나를 뺀 재추정값의 최솟값~최댓값(띠). 유가 선물 10% 상승 OPEC 발표가 있은 달 이후 0~12개월, 단위는 패널 제목."
    leg8 = [Line2D([], [], color=BLUE, marker="o", ms=4, lw=1.8, label="점추정"), Patch(fc=BLUE, alpha=0.25, label="하나씩 제외 범위(최솟값~최댓값)")]
    fig = frame(12, 3.95, title, sub, SRC_EN, legend=leg8, left=0.75, right=0.3, bottom=0.85, wspace=0.28)
    axs = grid(fig, 1, 4)[0]
    for ax, o in zip(axs, outs_of["energy"]):
        m = en["main"][o]
        ax.fill_between(HZ, m["lo"], m["hi"], color=BLUE, alpha=0.25, lw=0)
        ax.plot(HZ, m["mean"], color=BLUE, lw=1.9, marker="o", ms=3.4, mec="#ffffff", mew=1)
        ax.axhline(0, color=SEC, lw=0.9, zorder=1)
        ax.set_xticks(TICK)
        ax.set_xlabel("충격 후 개월")
        ax.set_title("%s (%s)%s" % (lab(o), unit_of(o, M), " · 충격 확인" if o == en["target"] else ""), fontsize=9, color=INK, loc="left", pad=8)
    fig.savefig(out("08_leave_one_out.png"))

    # ================= 9. 순열 플라시보 검정 =================
    P = PERM
    assert all(P[k]["actual"] < P[k]["q95"] and P[k]["p"] > 0.05 for k in P)
    title = nb("충격의 달을 섞어도 비슷한 크기의 t가 나온다: 세 추정 모두 실제 최대 |t|가 순열 95%% 분위를 넘지 못한다(p = %.2f, %.2f, %.3f)"
               % (P["energy"]["p"], P["us_mp"]["p"], P["us_mp_raw"]["p"]))
    sub = "충격이 있는 달의 값을 무작위로 섞어(999번, seed 0) 같은 식으로 다시 추정하고, 충격 확인 변수를 뺀 결과변수 × 시계(0·1·3·6·12개월) 조합의 max|t|를 모았다. p = (1 + 순열 ≥ 실제인 횟수) / 1000."
    fig = frame(12, 4.3, title, sub, SRC_MP_RAW + ", " + S_K, left=0.7, right=0.3, bottom=0.75, wspace=0.18)
    axs = grid(fig, 1, 3, sharey=True)[0]
    bins = np.linspace(0.0, 6.0, 61)
    for ax, k in zip(axs, ("energy", "us_mp", "us_mp_raw")):
        ax.hist(np.clip(P[k]["perm_max"], 0.0, 6.0), bins=bins, color=BLUE, alpha=0.5, lw=0)
        ax.axvline(P[k]["actual"], color=ORANGE, lw=2)
        ax.axvline(P[k]["q95"], color=SEC, lw=1.2, ls="--")
        ytop_ = ax.get_ylim()[1]
        ax.set_ylim(0, ytop_ * 1.28)
        ax.text(P[k]["actual"] - 0.06, ytop_ * 1.2, "실제 %.2f" % P[k]["actual"], color=INK, fontsize=8.3, ha="right", va="top", fontweight="bold")
        ax.text(P[k]["q95"] + 0.06, ytop_ * 1.2, "95%% 분위 %.2f" % P[k]["q95"], color=INK, fontsize=8.3, ha="left", va="top")
        ax.set_title("%s   p = %.3f" % ({"energy": "유가 충격: 주 결과", "us_mp": "미국 통화정책: 주 결과(직교화)", "us_mp_raw": "미국 통화정책: 원 서프라이즈"}[k], P[k]["p"]), fontsize=9, color=INK, loc="left", pad=8)
        ax.set_xlabel("순열 max|t| (조합 %d개)" % P[k]["n_cells"])
        ax.set_xlim(0.0, 6.0)
    axs[0].set_ylabel("순열 횟수")
    fig.savefig(out("09_placebo.png"))

    # ================= 10. 강건성 점검 =================
    allm = [(k, a_, v_) for k, d_ in ROB.items() for a_, v_ in d_.items()]
    assert len(allm) == 24 and all(v_["mean"] > 0 for _, _, v_ in allm)
    zero = lambda v_: v_["mean"] - 1.645 * v_["se"] <= 0   # noqa: E731
    assert all(zero(ROB[k]["pre2013"]) for k in ROB) and all(zero(ROB[k]["ctrl"]) for k in ("kr_cpi_h1", "kr_cpi_h6"))
    assert not any(zero(ROB[k]["main"]) for k in ROB if k != "kr_cpi_h6")
    n_in = sum(not zero(v_) for _, _, v_ in allm)
    title = nb("수입물가와 소비자물가의 점추정은 설정 24개 모두 양(+)이지만, 2012년까지만 보면 90% 구간이 모두 0을 포함하고 원유 수입물가 시차를 통제하면 소비자물가도 0을 포함한다")
    sub = "유가 선물 10% 상승 OPEC 발표가 있은 달 이후 1개월·6개월의 누적 반응(%). 점 = 추정치, 굵은 선 = 68%, 가는 선 = 90% 구간. 시차 6개는 통제 시차를 12개에서 6개로, 2012년까지·2013년부터는 반대쪽 기간을 제외 구간에 더했다."
    names = {"kr_impp_h1": "수입물가 · 1개월", "kr_impp_h6": "수입물가 · 6개월", "kr_cpi_h1": "소비자물가 · 1개월", "kr_cpi_h6": "소비자물가 · 6개월"}
    rows = [{k: (ROB[k][r]["mean"], ROB[k][r]["se"]) for k in ROB} for r, _ in ROB_ROWS]
    fig = frame(12, 4.4, title, sub, SRC_EN, left=2.4, right=0.3, bottom=0.65, wspace=0.12)
    axs = forest(fig, rows, [n for _, n in ROB_ROWS], [BLUE] + [GRAY] * 5, list(ROB), names, bold=(0,))
    for ax in axs:
        ax.set_xlabel("%")
    fig.savefig(out("10_robustness.png"))

    # ================= numbers.json =================
    for t in TT:
        for o in TT[t]:
            TT[t][o]["target"] = o == T[t]["target"]
    num = {"artifact": {"id": mid, "data_asof": when},
           "types": {t: {"cells": T[t]["cells"], "crit": T[t]["crit"], "unit": T[t]["unit"], "shock": T[t]["shock"], "target": T[t]["target"], "exclude": T[t]["exclude"]} for t in T},
           "table_horizons": TB,
           "table": {t: {"outcomes": {o: {"label": M["outcomes"][o]["label"], "unit": M["outcomes"][o]["unit"], **TT[t][o]} for o in TT[t]}} for t in T},
           "pre_t": pre_t,
           "variants": {"energy_ctrl": {o: tab(ctrlm[o]) for o in ctrlm}, "us_mp_raw": TRAW},
           "all": {t: {o: tab(T[t]["all"][o]) for o in T[t]["all"]} for t in T},
           "placebo": {k: {a_: b_ for a_, b_ in v_.items() if a_ != "perm_max"} for k, v_ in PERM.items()},
           "robustness": {"rows": dict(ROB_ROWS), "horizons": RH, "cells": {k: {a_: {**b_, "t": b_["mean"] / b_["se"]} for a_, b_ in v_.items()} for k, v_ in ROB.items()}},
           "daily_comparison": daily_cmp,
           "star_counts": {"energy": cnt["energy"], "us_mp": cnt["us_mp"], "us_mp_raw": {"star": sum(abs(x) >= 1.96 for o in nonT["us_mp"] for x in TRAW[o]["t"]),
                                                                                          "dstar": sum(abs(x) >= mp["crit"] for o in nonT["us_mp"] for x in TRAW[o]["t"])}},
           "shock_stats": stats, "title_facts": N}
    with open(os.path.join(HERE, "numbers.json"), "w") as f:
        json.dump(r6(num), f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
