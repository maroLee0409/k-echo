"""7단계 사건 후 큰 폭 변동: 그림 10장과 numbers.json.

실행(저장소 루트에서, 프로젝트 환경은 건드리지 않는다):
  uv run --no-project --with matplotlib --with pandas --with statsmodels python -B analysis/07_big_moves/charts.py \
      [--artifact 모형산출물_id]
기본은 data/models/current. 일별 원자료는 model.build와 같은 방법(events.load → events.apply)으로 읽고, 임계값·행·워크포워드 추정·평가는
kecho.big의 prep·at·rows·walk·score만 쓴다(같은 계산을 다시 짜지 않는다). DB와 산출물은 읽기만 한다.
"""
import argparse
import json
import math
import os
import sys
import textwrap
import time
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
warnings.simplefilter("ignore")

from common import BLUE, GRAY, GRID, INK, MID, ORANGE, RED, SEC, frame, open_data, style
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

from kecho import big, echo, events

cm = LinearSegmentedColormap.from_list("div", [BLUE, "#9dc8f7", MID, "#f7a6a6", RED])
UN = {"percent": "%", "points": "p", "percentage points": "%p"}
EVT = [("2008-09", "리먼", "center"), ("2020-03", "코로나", "right"), ("2022-02", "우크라", "left")]
DAG = "† 일본·한국 통화정책의 크기는 결정일 시장(국채금리)의 움직임이라, 크기를 쓰는 기준(크기+국면)의 결과는 사전 추정이 아니다."
SRC_T = {"us_mp": "Jarociński–Karadi 충격(CC BY 4.0)", "eu_mp": "Jarociński–Karadi 충격(CC BY 4.0)", "energy": "Känzig OPEC 발표 서프라이즈",
         "jp_mp": "일본은행·일본 재무성", "kr_mp": "한국은행", "trade": "미 연방관보"}
MODELS = [("m0", "기저율"), ("v", "변동성 지표"), ("e", "유사 사건 비율"), ("m1", "변동성 반영"), ("m2", "유사 사건 반영")]
CR = {"regime": "국면만", "both": "크기+국면"}
DAGT = ("jp_mp", "kr_mp")


def rd(x):
    if isinstance(x, dict):
        return {str(k): rd(v) for k, v in x.items()}
    if isinstance(x, np.ndarray):
        return rd(x.tolist())
    if isinstance(x, (list, tuple)):
        return [rd(v) for v in x]
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else round(float(x), 4)
    return x


def top_in(W, title, sub, pad=0.3):
    """frame이 제목·부제에 쓰는 위쪽 높이(인치)."""
    return 0.2 + 0.27 * len(textwrap.wrap(title, int((W - 0.7) / 0.185))) + 0.06 + 0.17 * len(textwrap.wrap(sub, int((W - 0.7) / 0.12))) + pad


def ink_on(rgb):
    L = 0.2126 * rgb[0] ** 2.2 + 0.7152 * rgb[1] ** 2.2 + 0.0722 * rgb[2] ** 2.2
    return "#ffffff" if L + 0.05 < 0.18 else INK


def heat(ax, M, cols, center, lim, rows=None, marks=None, fmt="%.2f", fs=8, cmap=cm):
    """셀 색 = 발산(파랑 = center보다 낮음, 빨강 = 높음). 값이 None·NaN이면 흰 셀에 —. 06 그림 도구와 같다(cmap만 고를 수 있다)."""
    for i in range(len(M)):
        for j in range(len(cols)):
            v = M[i][j]
            ok = v is not None and np.isfinite(v)
            rgb = cmap((np.clip((v - center) / lim, -1, 1) + 1) / 2) if ok else (1, 1, 1, 1)
            m = marks[i][j] if marks else ""
            ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fc=rgb, ec="#ffffff", lw=2))
            ax.text(j, i, (fmt % v + m) if ok else "—", ha="center", va="center", fontsize=fs,
                    fontweight="bold" if ("*" in m and ok) else "normal", color=ink_on(rgb) if ok else SEC)
    ax.set_xlim(-0.5, len(cols) - 0.5)
    ax.set_ylim(len(M) - 0.5, -0.5)
    ax.set_xticks(range(len(cols)), cols, fontsize=8, color=INK)
    ax.xaxis.tick_top()
    if rows:
        ax.set_yticks(range(len(M)), rows, fontsize=8.5, color=INK)
    else:
        ax.set_yticks([])
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)


def col_heads(ax, names, per):
    """열 per개마다 머리글 한 줄과 사이 구분선."""
    for g, n in enumerate(names):
        ax.annotate(n, xy=(g * per + (per - 1) / 2, 1), xycoords=("data", "axes fraction"), xytext=(0, 18), textcoords="offset points",
                    ha="center", fontsize=8, fontweight="bold", color=INK)
        if g:
            ax.axvline(g * per - 0.5, color="#ffffff", lw=5, zorder=5)


def mean(xs):
    xs = [x for x in xs if x is not None and np.isfinite(x)]
    return float(np.mean(xs)) if xs else None


def plim(M, floor):
    v = [abs(x) for r in M for x in r if x is not None and np.isfinite(x)]
    return max(floor, float(np.percentile(v, 90))) if v else floor


def grid(W, nr, nc, ax_h, left, right, gx, gy, title, sub, src_, pad=1.0, bottom=0.4, legend=None):
    """nr × nc 패널 그림 틀. 패널 사이 간격은 가로 gx, 세로 gy(인치)."""
    pw = (W - left - right - (nc - 1) * gx) / nc
    H = top_in(W, title, sub, pad) + nr * ax_h + (nr - 1) * gy + bottom
    fig = frame(W, H, title, sub, src_, legend=legend, left=left, right=right, bottom=bottom, pad=pad, wspace=gx / pw, hspace=gy / ax_h)
    return fig, fig.subplots(nr, nc, squeeze=False)


def ck(c):
    return "%s_%d" % c


def logit(p):
    return math.log(p / (1 - p))


def main():
    t0 = tic = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact", default="current")
    mid, art, con = open_data(ap.parse_args().artifact)
    assert "echo" in art, "산출물에 echo 블록이 없다(스키마 8 이상 산출물이 필요하다)"
    blk = art["echo"]
    WHEN = art["data_asof"]
    fig_dir = os.path.join(HERE, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    out = lambda n: os.path.join(fig_dir, n)   # noqa: E731
    NUM = {"generated_by": "analysis/07_big_moves/charts.py"}
    K, MIN_PAST, GAPD, T = echo.K, echo.MIN_PAST, echo.GAP["daily"], big.T_STAR
    TT = blk["types"]
    TY = list(TT)
    SH = {t: TT[t]["label"].split("(")[0].strip() for t in TY}
    OD = blk["outcomes"]["daily"]
    SER, HS = list(big.SERIES), list(big.HS)
    CELLS = [(s, h) for s in SER for h in HS]
    SL = {s: OD[s]["label"] for s in SER}
    CN = {c: "%s %d영업일" % (SL[c[0]], c[1]) for c in CELLS}
    HCOLS = ["%d일" % h for s in SER for h in HS]
    NOW = blk["now"]
    RK = ["all"] + TY
    LW = 0.14 * max(len(x) for x in list(SH.values()) + ["전체(유형 합)"]) + 0.65
    src = lambda ts_: "자료: " + ", ".join(dict.fromkeys(SRC_T[t] for t in ts_)) + ", 한국은행 ECOS. 산출물 %s" % mid   # noqa: E731
    SRC_ALL, SRC_MKT = src(TY), "자료: 한국은행 ECOS. 산출물 %s" % mid
    DEF1 = ("큰 폭 변동 = 사건 직전 관측에서 h영업일 후까지 |변화|가 지난 %d개 h영업일 |변화|의 %.0f%% 분위(임계값)를 넘는 것. "
            "변동성 지표 = ln(최근 변동성·√h ÷ 임계값)(최근 변동성은 감쇠계수 %.2f의 지수가중 표준편차)." % (big.WIN, 100 * big.Q, big.LAM))
    DEF = (DEF1 + " 기저율 = 같은 유형 과거 사건 가운데 큰 폭 변동이 나타난 비율, 변동성 반영 = 기저율에 변동성 지표를 더한 로지스틱 모형, "
           "유사 사건 반영 = 변동성 반영에 유사 사건(%d건)의 큰 폭 변동 비율을 더한 모형. "
           "워크포워드로 추정한다: 각 사건은 윈도우가 그 사건 전에 끝난 사건만으로 추정한 모형으로 평가한다." % K)
    TSTAR = "t는 분기 단위 군집 강건 t, * = |t| ≥ %.2f(다중검정 보정은 하지 않았다)." % T

    raw, _ = events.apply(events.load(con, WHEN), events.review(con))
    PP = {}

    def prep(q=big.Q, win=big.WIN):
        if (q, win) not in PP:
            PP[(q, win)] = big.prep(raw, q, win)
        return PP[(q, win)]
    pp = prep()

    def lap(n):
        nonlocal tic
        print("그림 %s %.1fs" % (n, time.time() - tic))
        tic = time.time()

    def evaluate(cells):
        res = {}
        for c in CELLS:
            rs = cells[c]["rows"]
            tys = {}
            for t in TY:
                x = big.score([r for r in rs if r["type"] == t])
                tys[t] = x if x and x["n"] >= events.MIN_EVENTS else None
            res[c] = {"all": big.score(rs), "types": tys}
        return res

    RUNS = {}

    def run(q=big.Q, win=big.WIN, crit="regime", k=K):
        key = (q, win, crit, k)
        if key not in RUNS:
            rws = big.rows(blk, prep(q, win), crit, k)
            cells = {}
            for c in CELLS:
                x = rws.get(c) or []
                r, coef = big.walk(x) if x else ([], None)
                cells[c] = {"rows": r, "coef": coef}
            RUNS[key] = {"cells": cells, "sc": evaluate(cells)}
        return RUNS[key]
    RUN = {c: run(crit=c) for c in big.CRITS}
    RG = RUN["regime"]["cells"]
    SC = {c: RUN[c]["sc"] for c in big.CRITS}
    lap("행·워크포워드 추정(regime, both)")

    def getsc(crit, c, rk):
        return SC[crit][c]["all"] if rk == "all" else SC[crit][c]["types"][rk]

    def mat(crit, f):
        return [[None if (x := getsc(crit, c, rk)) is None else f(x) for c in CELLS] for rk in RK]

    def mk(crit, f):
        return [["" if (x := getsc(crit, c, rk)) is None else f(x) for c in CELLS] for rk in RK]

    def tstar(key):
        return lambda x: "*" if x["t"][key] is not None and abs(x["t"][key]) >= T else ""
    skill = lambda x: 100 * (1 - x["brier"]["m1"] / x["brier"]["m0"]) if x["brier"]["m0"] else None   # noqa: E731
    is_sig = lambda x, key: x is not None and x["t"].get(key) is not None and x["t"][key] <= -T   # noqa: E731
    vol_ok = lambda x: is_sig(x, "m1_m0") and is_sig(x, "m1_mc")   # 검증 통과(vol): 기저율과도, 같은 식으로 적합한 기저율과도 유의하게 낫다   # noqa: E731
    rl = lambda crit: ["전체(유형 합)"] + [SH[t] + ("†" if crit == "both" and t in DAGT else "") for t in TY]   # noqa: E731
    sers = [SL[s] for s in SER]
    LOWT = [t for t in TY if all(SC["regime"][c]["types"][t] is None for c in CELLS)]
    NOTE4 = ("%s는 평가 사건이 %d건 미만이라 유형별 값을 제시하지 않는다(전체에는 들어 있다)." % ("·".join(SH[t] for t in LOWT), events.MIN_EVENTS)) if LOWT else ""

    # 임계값 밖으로 나간 날의 비율(전체 관측일)
    # 큰 폭 변동 = 반올림한 ratio(= |변화| ÷ 임계값)가 1 초과. big.at과 같은 규칙이라 임계값과 정확히 같으면 넘지 않은 것이다
    exceed = lambda a, th: np.round(a / th, echo.DIGITS) > 1   # noqa: E731
    BASE, TIES = {}, {}
    for c in CELLS:
        s, h = c
        a, th = np.asarray(pp[s]["a"][h], float), np.asarray(pp[s]["thr"][h], float)
        ok = np.isfinite(a) & np.isfinite(th)
        BASE[c] = {"k": int(exceed(a[ok], th[ok]).sum()), "n": int(ok.sum())}
        BASE[c]["rate"] = BASE[c]["k"] / BASE[c]["n"]
        TIES[c] = {"days_tied": int((np.round(a[ok] / th[ok], echo.DIGITS) == 1.0).sum()), "days": int(ok.sum())}

    # 평가 표본
    ev_pre = sorted(r["pre"] for c in CELLS for r in RG[c]["rows"] if r["p1"] is not None and r["p2"] is not None and r["y"] is not None)
    NUM["config"] = {"q": big.Q, "win": big.WIN, "lam": big.LAM, "k": K, "min_train": big.MIN_TRAIN, "hs": HS, "series": SER, "t_star": T,
                     "min_past": MIN_PAST, "gap_days": GAPD, "min_events": events.MIN_EVENTS, "data_end": NOW["date"], "data_asof": WHEN,
                     "artifact": mid, "evaluated_first_pre": ev_pre[0] if ev_pre else None, "evaluated_last_pre": ev_pre[-1] if ev_pre else None,
                     "types": TY, "series_labels": SL}
    NUM["events"] = {t: {"n": TT[t]["n"], "skipped": TT[t]["skipped"], "first": TT[t]["events"][0]["date"] if TT[t]["events"] else None,
                         "last": TT[t]["events"][-1]["date"] if TT[t]["events"] else None,
                         "evaluated_rows_by_cell": {ck(c): sum(r["type"] == t for r in RG[c]["rows"]) for c in CELLS},
                         "scored_by_cell": {ck(c): (SC["regime"][c]["types"][t]["n"] if SC["regime"][c]["types"][t] else None) for c in CELLS}} for t in TY}
    NUM["check"] = {crit: {ck(c): SC[crit][c] for c in CELLS} for crit in big.CRITS}
    NUM["coef_last"] = {crit: {ck(c): RUN[crit]["cells"][c]["coef"] for c in CELLS} for crit in big.CRITS}
    NUM["baseline_all_days"] = {ck(c): BASE[c] for c in CELLS}
    # 평가에 든 행과 빠진 사건(regime 기준). eligible = 과거 후보가 MIN_PAST건 이상인 사건, rows = 임계값·유사 사건 비율이 있어 행이 된 사건,
    # unlabeled = 행은 있으나 h영업일 뒤 값이 없어 라벨(y)이 없는 행, unfitted = 라벨은 있으나 워크포워드로 추정한 확률이 아직 없는 행(학습 표본 부족)
    EVAL = {}
    for c in CELLS:
        sc_ = SC["regime"][c]["all"]
        used = [r for r in RG[c]["rows"] if r["y"] is not None and r["p1"] is not None and r["p2"] is not None]
        pre = sorted(r["pre"] for r in used)
        EVAL[ck(c)] = {"rows_scored": len(used), "score_n": sc_["n"] if sc_ else None, "first_pre": pre[0] if pre else None, "last_pre": pre[-1] if pre else None, "types": {}}
        for t in TY:
            el = sum(len(echo._cands(TT[t]["events"], e["date"], GAPD)) >= MIN_PAST for e in TT[t]["events"])
            rt = [r for r in RG[c]["rows"] if r["type"] == t]
            EVAL[ck(c)]["types"][t] = {"eligible": el, "rows": len(rt), "no_row": el - len(rt), "unlabeled": sum(r["y"] is None for r in rt),
                                       "unfitted": sum(r["y"] is not None and (r["p1"] is None or r["p2"] is None) for r in rt),
                                       "scored": sum(r["y"] is not None and r["p1"] is not None and r["p2"] is not None for r in rt)}
    NUM["eval"] = EVAL
    for c in CELLS:
        TIES[c]["rows_tied"] = sum(r["ratio"] == 1.0 for r in RG[c]["rows"])
        TIES[c]["rows"] = len(RG[c]["rows"])
    NUM["ties"] = {ck(c): TIES[c] for c in CELLS}   # 반올림한 ratio가 정확히 1.0인(= 임계값과 같아 넘지 않은 것으로 센) 날·행

    # 강건성(그림에는 없다): 분기 단위 군집 t는 big.score의 값 그대로, 연도 단위 군집과 위기 분기를 뺀 t는 같은 행에서 새로 잰다
    qtr = lambda pre: "%s-Q%d" % (pre[:4], (int(pre[5:7]) - 1) // 3 + 1)   # noqa: E731
    CRISIS = {"2008-Q3", "2008-Q4", "2009-Q1", "2009-Q2", "2020-Q1", "2020-Q2"}
    PAIRS = {"m1_m0": ("p1", "m0"), "m1_mc": ("p1", "p0"), "m2_m1": ("p2", "p1")}   # 브라이어 차이 = (앞 − 실현값)² − (뒤 − 실현값)², 음수 = 앞 모형이 낫다
    dl = lambda rs, a, b: [(r[a] - r["y"]) ** 2 - (r[b] - r["y"]) ** 2 for r in rs]   # noqa: E731
    ROB = {}
    for crit in big.CRITS:
        ROB[crit] = {}
        for c in CELLS:
            rs = [r for r in RUN[crit]["cells"][c]["rows"] if all(r.get(k_) is not None for k_ in ("y", "p0", "p1", "p2"))]
            sc_ = SC[crit][c]["all"]
            rx = [r for r in rs if qtr(r["pre"]) not in CRISIS]
            yrs = [r["pre"][:4] for r in rs]
            ROB[crit][ck(c)] = {
                "n": len(rs), "brier": {k_: (sc_["brier"].get(k_) if sc_ else None) for k_ in ("m0", "mc", "m1", "m2")},
                "t_quarter": {k_: (sc_["t"].get(k_) if sc_ else None) for k_ in PAIRS},
                "t_year": dict({k_: big.cluster_t(dl(rs, *p), yrs) for k_, p in PAIRS.items()}, groups=len(set(yrs))),
                "t_ex_crisis": dict({k_: big.cluster_t(dl(rx, *p), [qtr(r["pre"]) for r in rx]) for k_, p in PAIRS.items()}, rows=len(rx))}
    NUM["robust"] = ROB

    # ================= 1. 임계값의 정의 =================
    d = pp["kr_kospi_d"]
    x1 = pd.DatetimeIndex(d["dates"])
    a1, th1 = np.asarray(d["a"][1], float), np.asarray(d["thr"][1], float)
    m1_ = np.asarray(x1 >= pd.Timestamp("2000-01-01"))
    okk = m1_ & np.isfinite(a1) & np.isfinite(th1)
    over = okk & exceed(a1, th1)
    ithr = np.where(np.isfinite(th1) & m1_)[0]
    imin, imax = ithr[np.argmin(th1[ithr])], ithr[np.argmax(th1[ithr])]
    share1 = float(over.sum() / okk.sum())
    title = "KOSPI 1영업일 임계값은 %s의 %.2f%%에서 %s의 %.2f%%까지 움직였고, 임계값을 넘은 날은 전체의 %.1f%%다" % (
        d["dates"][imin][:7], th1[imin], d["dates"][imax][:7], th1[imax], 100 * share1)
    sub = ("회색 막대 = KOSPI 1영업일 |변화|(100·ln 비율, %%), 파란 선 = 그날까지의 임계값(지난 %d개 1영업일 |변화|의 %.0f%% 분위), 주황 점 = 임계값을 넘은 날(임계값과 정확히 같으면 넘지 않은 것으로 센다). "
           "임계값은 그날까지의 데이터만 쓴다. 점선 = 2008-09 리먼·2020-03 코로나·2022-02 우크라이나 전쟁. 표본 = 2000년 이후 관측일 %d개 가운데 임계값이 있는 %d일. "
           "%.0f%%·%d는 데이터로 고른 값이 아니다." % (big.WIN, 100 * big.Q, int(m1_.sum()), int(okk.sum()), 100 * big.Q, big.WIN))
    W = 12.4
    fig = frame(W, top_in(W, title, sub, 0.3) + 4.0, title, sub, SRC_MKT, left=0.7, right=0.3, bottom=0.65, pad=0.3)
    ax = style(fig.subplots(1, 1), "y")
    # 날짜를 1970-01-01부터의 일수로 바꿔 숫자 축에 그리고 눈금은 직접 단다(날짜 단위 변환에 기대지 않는다)
    dn = lambda s_: np.datetime64(s_, "D").astype(float)   # noqa: E731
    xn = x1.values.astype("datetime64[D]").astype(float)
    ax.vlines(xn[okk], 0, a1[okk], color=GRAY, lw=0.35, alpha=0.7)
    ax.plot(xn[over], a1[over], ".", color=ORANGE, ms=1.6)
    ax.plot(xn[m1_], th1[m1_], color=BLUE, lw=1.5)
    for e_, l_, ha_ in EVT:
        E = dn(e_ + "-01")
        ax.axvline(E, color=SEC, ls=":", lw=0.9)
        ax.text(E, 1.01, l_, transform=ax.get_xaxis_transform(), fontsize=7, color=SEC, ha=ha_, va="bottom")
    ax.set_xlim(dn("2000-01-01"), xn[-1] + 180)
    ax.set_ylim(0, float(np.nanmax(a1[okk])) * 1.05)
    yrs = list(range(2000, int(d["dates"][-1][:4]) + 1, 2))
    ax.set_xticks([dn("%d-01-01" % y) for y in yrs], [str(y) for y in yrs])
    ax.set_ylabel("1영업일 |변화| (%)")
    fig.savefig(out("01_definition.png"))
    NUM["fig1"] = {"series": "kr_kospi_d", "h": 1, "n_days": int(okk.sum()), "share_over": share1, "thr_min": float(th1[imin]), "thr_min_date": d["dates"][imin],
                   "thr_max": float(th1[imax]), "thr_max_date": d["dates"][imax], "thr_last": float(th1[-1]) if np.isfinite(th1[-1]) else None,
                   "thr_last_date": d["dates"][-1], "a_max": float(np.nanmax(a1[okk]))}
    lap(1)

    # ================= 2. 사건 후 큰 폭 변동 비율 =================
    E2 = {}
    for t in TY:
        for c in CELLS:
            k_ = n_ = 0
            for e in TT[t]["events"]:
                r = big.at(pp, c[0], c[1], e["date"], TT[t]["rule"])
                if r is None or r["ratio"] is None:
                    continue
                n_ += 1
                k_ += r["ratio"] > 1
            p = k_ / n_ if n_ else None
            pt = (k_ + 0.5) / (n_ + 1)
            hw = 1.96 * math.sqrt(pt * (1 - pt) / n_) if n_ else None
            b = BASE[c]["rate"]
            E2[(t, c)] = {"k": int(k_), "n": n_, "rate": p, "half_width": hw, "base": b,
                          "above": bool(n_ and p - hw > b), "below": bool(n_ and p + hw < b)}
    n_above = sum(v["above"] for v in E2.values())
    n_below = sum(v["below"] for v in E2.values())
    bmin, bmax = min(BASE[c]["rate"] for c in CELLS), max(BASE[c]["rate"] for c in CELLS)
    title = "사건 후 큰 폭 변동 비율이 전체 관측일의 기준선(%.0f~%.0f%%)보다 구간 밖에서 높은 조합은 %d개, 낮은 조합은 %d개다(유형 %d × 시장 조합 %d = %d개)" % (
        100 * bmin, 100 * bmax, n_above, n_below, len(TY), len(CELLS), len(TY) * len(CELLS))
    sub = ("셀 = 그 유형 사건 직전 관측에서 h영업일 후까지 |변화|가 그 시점의 임계값을 넘은 사건의 비율(%%). 맨 위 줄 = 전체 관측일의 같은 비율(기준선). "
           "± = 정규 근사 95%% 구간 반폭(%%p, p는 (큰 폭 변동 수+0.5)/(사건 수+1)로 부드럽게 해 쓴다), * = 구간이 기준선을 벗어남. 사건 수 n은 임계값이 있는 사건만 센다. 사건 윈도우가 겹치면 구간은 좁게 나온다. %s"
           % DEF1)
    W = 12.4
    fig, axs = grid(W, 1, 1, 0.78 * (len(TY) + 1), LW + 0.3, 0.3, 0.1, 0.1, title, sub, SRC_ALL, pad=0.7, bottom=0.4)
    M = [[100 * BASE[c]["rate"] for c in CELLS]] + [[None if E2[(t, c)]["rate"] is None else 100 * E2[(t, c)]["rate"] for c in CELLS] for t in TY]
    Mk = [["\nn=%d" % BASE[c]["n"] for c in CELLS]] + [["" if E2[(t, c)]["n"] == 0 else
          ("*" if E2[(t, c)]["above"] or E2[(t, c)]["below"] else "") + "\n±%.0f\nn=%d" % (100 * E2[(t, c)]["half_width"], E2[(t, c)]["n"]) for c in CELLS] for t in TY]
    heat(axs[0][0], M, HCOLS, 100 * float(np.mean([BASE[c]["rate"] for c in CELLS])), 20, rows=["전체 관측일(기준선)"] + [SH[t] for t in TY], marks=Mk, fmt="%.0f%%", fs=8)
    col_heads(axs[0][0], sers, len(HS))
    fig.savefig(out("02_event_share.png"))
    NUM["fig2"] = {"baseline": {ck(c): BASE[c] for c in CELLS}, "types": {t: {ck(c): E2[(t, c)] for c in CELLS} for t in TY}, "cells_above": n_above, "cells_below": n_below,
                   "cells_total": len(TY) * len(CELLS), "baseline_min": bmin, "baseline_max": bmax}
    lap(2)

    # ================= 3. 변동성 곡선 =================
    DEC = {}
    for c in CELLS:
        s, h = c
        sg, th, a = (np.asarray(x, float) for x in (pp[s]["sig"], pp[s]["thr"][h], pp[s]["a"][h]))
        ok = np.isfinite(sg) & np.isfinite(th) & np.isfinite(a) & (sg > 0) & (th > 0)
        v = np.log(sg[ok] * math.sqrt(h) / th[ok])
        yb = exceed(a[ok], th[ok])
        di = np.searchsorted(np.quantile(v, np.linspace(0, 1, 11)[1:-1]), v, side="right")
        DEC[c] = {"n": int(ok.sum()), "overall": float(yb.mean()), "rate": [float(yb[di == i].mean()) for i in range(10)],
                  "v_edges": [float(q) for q in np.quantile(v, np.linspace(0, 1, 11))]}
    top_r = [DEC[c]["rate"][9] for c in CELLS]
    bot_r = [DEC[c]["rate"][0] for c in CELLS]
    title = "변동성 지표의 가장 높은 10분위에서 큰 폭 변동 비율은 %.0f~%.0f%%, 가장 낮은 10분위에서는 %.0f~%.0f%%다(6개 조합 범위)" % (
        100 * min(top_r), 100 * max(top_r), 100 * min(bot_r), 100 * max(bot_r))
    sub = ("전체 관측일(비사건일 포함)에서 변동성 지표(= ln(최근 변동성·√h ÷ 임계값), 최근 변동성은 감쇠계수 %.2f의 지수가중 표준편차)를 열 구간(10분위)으로 나눠 구간별로 큰 폭 변동(h영업일 |변화| > 그날의 임계값)이 난 날의 비율. "
           "점선 = 그 조합의 전체 관측일 비율. 표본 = 조합마다 변동성·임계값·h영업일 후 값이 모두 있는 날(%s일). 임계값은 %d개 h영업일 |변화|의 %.0f%% 분위."
           % (big.LAM, "·".join(str(DEC[c]["n"]) for c in CELLS), big.WIN, 100 * big.Q))
    W = 11.4
    fig, axs = grid(W, len(HS), len(SER), 2.2, 0.8, 0.3, 0.45, 0.65, title, sub, SRC_MKT, pad=0.3, bottom=0.6)
    ymax = 1.12 * max(max(DEC[c]["rate"]) for c in CELLS)
    for i, h in enumerate(HS):
        for j, s in enumerate(SER):
            ax = style(axs[i][j], "y")
            c = (s, h)
            ax.bar(range(1, 11), [100 * r for r in DEC[c]["rate"]], color=BLUE, width=0.7)
            ax.axhline(100 * DEC[c]["overall"], color=SEC, ls="--", lw=0.9)
            for q_, r in enumerate(DEC[c]["rate"]):
                ax.text(q_ + 1, 100 * r + 1, "%.0f" % (100 * r), ha="center", va="bottom", fontsize=6.5, color=INK)
            ax.set_ylim(0, 100 * ymax)
            ax.set_xticks(range(1, 11))
            ax.set_title(CN[c], fontsize=9, color=INK, loc="left", pad=6)
            if i == len(HS) - 1:
                ax.set_xlabel("변동성 지표의 10분위(1 = 가장 낮음)")
            if j == 0:
                ax.set_ylabel("큰 폭 변동 비율(%)")
    fig.savefig(out("03_vol_curve.png"))
    NUM["fig3"] = {"cells": {ck(c): DEC[c] for c in CELLS}, "top_decile_min": min(top_r), "top_decile_max": max(top_r),
                   "bottom_decile_min": min(bot_r), "bottom_decile_max": max(bot_r)}
    lap(3)

    # ================= 4. AUC =================
    AUC_MEAN = {k_: mean([SC["regime"][c]["all"]["auc"][k_] for c in CELLS if SC["regime"][c]["all"]]) for k_, _ in MODELS}
    title = "전체 6개 조합 평균 AUC는 기저율 %s, 변동성 지표 %s, 유사 사건 비율 %s, 변동성 반영 %s, 유사 사건 반영 %s이다" % tuple(("%.2f" % AUC_MEAN[k_]) if AUC_MEAN[k_] is not None else "—" for k_, _ in MODELS)
    sub = ("점수가 높을수록 큰 폭 변동이 난 사건에 높게 나올 확률(AUC, 0.5 = 판별 못함, 1 = 완전히 판별). 같은 행에서 다섯 점수를 비교한다(워크포워드로 추정한 변동성 반영·유사 사건 반영이 있는 사건만). "
           "행 = 전체(유형을 합친 6개 조합)와 유형별(평가 사건 %d건 이상인 유형만), 유사 사건은 국면만으로 고름. 유사 사건 비율 = 유사 사건 %d건 가운데 큰 폭 변동 비율, 변동성 반영 = 기저율에 변동성 지표를 더한 모형, 유사 사건 반영 = 변동성 반영에 유사 사건 비율을 더한 모형. %s %s" % (events.MIN_EVENTS, K, NOTE4, DEF1))
    W = 13.2
    fig, axs = grid(W, 2, 3, 0.42 * len(RK), LW, 0.3, 0.3, 1.0, title, sub, SRC_ALL, pad=1.0, bottom=0.4)
    for n_, ((k_, nm), ax) in enumerate(zip(MODELS, axs.flat)):
        heat(ax, mat("regime", lambda x, k_=k_: x["auc"][k_]), HCOLS, 0.5, 0.15, rows=rl("regime") if n_ % 3 == 0 else None, fs=7)
        col_heads(ax, sers, len(HS))
        ax.set_title(nm, fontsize=9.5, color=INK, loc="left", pad=40)
    axs[1][2].set_axis_off()
    fig.savefig(out("04_auc.png"))
    NUM["fig4"] = {"criterion": "regime", "mean_auc_all_cells": AUC_MEAN,
                   "auc": {k_: {rk: {ck(c): (getsc("regime", c, rk) or {}).get("auc", {}).get(k_) for c in CELLS} for rk in RK} for k_, _ in MODELS}}
    lap(4)

    # ================= 5. M1 브라이어 점수 감소율 =================
    nA = sum(is_sig(SC["regime"][c]["all"], "m1_m0") for c in CELLS)
    tyc = [(t, c) for t in TY for c in CELLS if SC["regime"][c]["types"][t] is not None and SC["regime"][c]["types"][t]["t"]["m1_m0"] is not None]
    nT = sum(is_sig(SC["regime"][c]["types"][t], "m1_m0") for t, c in tyc)
    sk_all = [skill(SC["regime"][c]["all"]) for c in CELLS if SC["regime"][c]["all"]]
    sk_all = [x for x in sk_all if x is not None]
    nAmc = sum(is_sig(SC["regime"][c]["all"], "m1_mc") for c in CELLS)
    nAboth = sum(vol_ok(SC["regime"][c]["all"]) for c in CELLS)
    title = "최근 변동성을 더하면 기저율보다 브라이어 점수가 유의하게 낮아진(t ≤ −1.96) 조합은 전체 %d개 가운데 %d개, 유형별 %d개 가운데 %d개다" % (len(CELLS), nA, len(tyc), nT)
    sub = ("브라이어 점수 = (확률 − 실현값)²의 평균, 낮을수록 좋다. 브라이어 점수 감소율 = 1 − (변동성 반영 브라이어 점수 ÷ 기저율 브라이어 점수), 양수 = 변동성 반영이 낫다. 전체 조합의 브라이어 점수 감소율은 %s%%. 같은 행에서 비교하고 워크포워드로 추정한 값만 쓴다. "
           "오른쪽 = 두 브라이어 점수 차이(변동성 반영 − 기저율)의 t(음수 = 변동성 반영이 낫다). %s "
           "행 = 전체와 유형별(평가 사건 %d건 이상). 기저율·변동성 반영은 유사 사건을 쓰지 않아 기준과 무관하다. "
           "변동성 반영과 같은 식(로지스틱)으로 워크포워드 추정한 적합한 기저율과 비교한 t로도 유의한 조합은 전체 %d개 가운데 %d개이고, 두 비교 모두에서 유의한 조합은 %d개다. %s %s" % (
               (("%.1f~%.1f" % (min(sk_all), max(sk_all))) if sk_all else "—"), TSTAR, events.MIN_EVENTS, len(CELLS), nAmc, nAboth, NOTE4, DEF1))
    W = 12.6
    fig, axs = grid(W, 1, 2, 0.5 * len(RK), LW, 0.3, 0.4, 0.1, title, sub, SRC_ALL, pad=0.7, bottom=0.4)
    Ms = mat("regime", skill)
    heat(axs[0][0], Ms, HCOLS, 0, plim(Ms, 1.0), rows=rl("regime"), marks=mk("regime", tstar("m1_m0")), fmt="%+.1f", fs=8, cmap=cm.reversed())
    Mt = mat("regime", lambda x: x["t"]["m1_m0"])
    heat(axs[0][1], Mt, HCOLS, 0, 3.0, marks=mk("regime", tstar("m1_m0")), fmt="%+.1f", fs=8)
    for ax, nm in zip(axs[0], ("기저율 대비 브라이어 점수 감소율(%)  파랑 = 변동성 반영이 나음", "브라이어 점수 차이의 t  파랑 = 변동성 반영이 나음")):
        col_heads(ax, sers, len(HS))
        ax.set_title(nm, fontsize=9.5, color=INK, loc="left", pad=40)
    fig.savefig(out("05_skill_vol.png"))
    NUM["fig5"] = {"criterion": "regime", "all_cells_sig": nA, "all_cells_sig_mc": nAmc, "all_cells_sig_both": nAboth, "type_cells_sig": nT,
                   "t_m1_mc": {rk: {ck(c): (None if getsc("regime", c, rk) is None else getsc("regime", c, rk)["t"].get("m1_mc")) for c in CELLS} for rk in RK}, "type_cells_with_t": len(tyc), "skill_all": {ck(c): skill(SC["regime"][c]["all"]) if SC["regime"][c]["all"] else None for c in CELLS},
                   "skill": {rk: {ck(c): (None if getsc("regime", c, rk) is None else skill(getsc("regime", c, rk))) for c in CELLS} for rk in RK},
                   "t_m1_m0": {rk: {ck(c): (None if getsc("regime", c, rk) is None else getsc("regime", c, rk)["t"]["m1_m0"]) for c in CELLS} for rk in RK}}
    lap(5)

    # ================= 6. M2 − M1 =================
    cnt6 = {}
    for crit in big.CRITS:
        tc = [(t, c) for t in TY for c in CELLS if SC[crit][c]["types"][t] is not None and SC[crit][c]["types"][t]["t"]["m2_m1"] is not None]
        cnt6[crit] = {"all_sig": sum(is_sig(SC[crit][c]["all"], "m2_m1") for c in CELLS), "type_sig": sum(is_sig(SC[crit][c]["types"][t], "m2_m1") for t, c in tc),
                      "type_with_t": len(tc)}
    r_, b_ = cnt6["regime"], cnt6["both"]
    title = "유사 사건을 더해 변동성 반영보다 유의하게 나아진 조합은 전체 %d개 가운데 국면만 %d개, 크기+국면 %d개이고, 유형별로는 국면만 %d/%d개, 크기+국면 %d/%d개다" % (
        len(CELLS), r_["all_sig"], b_["all_sig"], r_["type_sig"], r_["type_with_t"], b_["type_sig"], b_["type_with_t"])
    sub = ("왼쪽 = 브라이어 점수 차이(유사 사건 반영 − 변동성 반영, ×1000, 브라이어 점수 = (확률 − 실현값)²의 평균이라 낮을수록 좋고 음수 = 유사 사건 반영이 낫다), 오른쪽 = 그 차이의 t. "
           "위 줄 = 유사 사건을 사건 전에 아는 정보(국면)로만 고름(국면만), 아래 줄 = 크기도 안다고 가정하고 고름(크기+국면). "
           "%s 행 = 전체와 유형별(평가 사건 %d건 이상). 우연이면 별이 조합의 약 5%%에서 붙는다(음의 쪽은 그 절반). %s %s %s"
           % (TSTAR, events.MIN_EVENTS, NOTE4, DAG, DEF1))
    W = 12.6
    fig, axs = grid(W, 2, 2, 0.46 * len(RK), LW, 0.3, 0.4, 1.0, title, sub, SRC_ALL, pad=1.0, bottom=0.4)
    dfm = lambda x: 1000 * (x["brier"]["m2"] - x["brier"]["m1"])   # noqa: E731
    for i, crit in enumerate(big.CRITS):
        Md = mat(crit, dfm)
        heat(axs[i][0], Md, HCOLS, 0, plim(Md, 0.5), rows=rl(crit), marks=mk(crit, tstar("m2_m1")), fmt="%+.1f", fs=7.5)
        heat(axs[i][1], mat(crit, lambda x: x["t"]["m2_m1"]), HCOLS, 0, 3.0, marks=mk(crit, tstar("m2_m1")), fmt="%+.1f", fs=7.5)
        for j, nm in enumerate(("브라이어 점수 차이(×1000)", "t")):
            col_heads(axs[i][j], sers, len(HS))
            axs[i][j].set_title("유사 사건 기준 %s: %s" % (CR[crit], nm), fontsize=9.5, color=INK, loc="left", pad=40)
    fig.savefig(out("06_skill_echo.png"))
    sig6 = []
    for crit in big.CRITS:
        for rk in RK:
            for c in CELLS:
                x = getsc(crit, c, rk)
                if is_sig(x, "m2_m1"):
                    sig6.append({"criterion": crit, "type": rk, "series": c[0], "h": c[1], "n": x["n"], "brier_diff": x["brier"]["m2"] - x["brier"]["m1"], "t": x["t"]["m2_m1"]})
    NUM["fig6"] = {"sig": sig6, "counts": cnt6, "brier_diff_x1000": {crit: {rk: {ck(c): (None if getsc(crit, c, rk) is None else dfm(getsc(crit, c, rk))) for c in CELLS} for rk in RK} for crit in big.CRITS},
                   "t_m2_m1": {crit: {rk: {ck(c): (None if getsc(crit, c, rk) is None else getsc(crit, c, rk)["t"]["m2_m1"]) for c in CELLS} for rk in RK} for crit in big.CRITS},
                   "dagger_types": list(DAGT)}
    lap(6)

    # ================= 7. 보정 =================
    rs7 = [r for c in CELLS for r in RG[c]["rows"] if r["y"] is not None and r["p1"] is not None and r["p2"] is not None]
    y7 = np.array([r["y"] for r in rs7], float)
    P7 = {"m0": np.array([r["m0"] for r in rs7], float), "m1": np.array([r["p1"] for r in rs7], float), "m2": np.array([r["p2"] for r in rs7], float)}
    EDG = [0.0, 0.1, 0.2, 0.3, 0.5, 1.0]

    def bins(p):
        idx = np.digitize(p, EDG[1:-1])
        res = []
        for i in range(5):
            m = idx == i
            n = int(m.sum())
            res.append({"lo": EDG[i], "hi": EDG[i + 1], "n": n, "rate": float(y7[m].mean()) if n else None, "mean_p": float(p[m].mean()) if n else None})
        return res
    B7 = {k_: bins(p) for k_, p in P7.items()}
    fb = lambda b: "%.0f%%(%d건)" % (100 * b["rate"], b["n"]) if b["n"] else "없음"   # noqa: E731
    title = "확률 0.5 이상 구간의 실제 큰 폭 변동 비율은 변동성 반영 %s, 유사 사건 반영 %s이고, 0.1 미만 구간은 변동성 반영 %s, 유사 사건 반영 %s다" % (fb(B7["m1"][4]), fb(B7["m2"][4]), fb(B7["m1"][0]), fb(B7["m2"][0]))
    sub = ("모형이 준 확률을 다섯 구간(0~0.1, 0.1~0.2, 0.2~0.3, 0.3~0.5, 0.5~1)으로 나눠 구간 안 평균 확률(가로)과 실제 큰 폭 변동 비율(세로). 점선 = 일치. 막대 = 정규 근사 95%% 구간(사건 윈도우가 겹쳐 좁게 나온다), 점 옆 숫자 = 행 수. "
           "6개 조합(원/달러·국고채 3년·KOSPI × 1·5영업일)의 행을 합쳤고(%d행), 유사 사건은 국면만으로 고름. 기저율·변동성 반영·유사 사건 반영은 그림 4~6과 같다. 워크포워드로 추정한 확률만 쓴다. %s" % (len(rs7), DEF1))
    W = 12.0
    fig, axs = grid(W, 1, 3, 3.6, 0.8, 0.3, 0.45, 0.1, title, sub, SRC_ALL, pad=0.7, bottom=0.7)
    lim7 = max(0.6, max((b["rate"] + 1.96 * math.sqrt(b["rate"] * (1 - b["rate"]) / b["n"]) if b["n"] else 0) for k_ in B7 for b in B7[k_]),
               max((b["mean_p"] or 0) for k_ in B7 for b in B7[k_])) * 1.08
    lim7 = min(lim7, 1.0)
    for ax, (k_, nm), col in zip(axs[0], (MODELS[0], MODELS[3], MODELS[4]), (GRAY, BLUE, ORANGE)):
        style(ax, "both")
        ax.plot([0, lim7], [0, lim7], color=SEC, ls=":", lw=1)
        for b in B7[k_]:
            if not b["n"]:
                continue
            se = math.sqrt(b["rate"] * (1 - b["rate"]) / b["n"])
            ax.errorbar(b["mean_p"], b["rate"], yerr=1.96 * se, fmt="o", color=col, ms=5, lw=1.2, capsize=2)
            ax.annotate("%d" % b["n"], (b["mean_p"], b["rate"]), xytext=(6, -10), textcoords="offset points", fontsize=7, color=INK)
        ax.set_xlim(0, lim7)
        ax.set_ylim(0, lim7)
        ax.set_aspect("equal")
        ax.set_title(nm, fontsize=9.5, color=INK, loc="left", pad=6)
        ax.set_xlabel("구간 안 평균 확률")
        ax.set_ylabel("실제 큰 폭 변동 비율")
    fig.savefig(out("07_reliability.png"))
    NUM["fig7"] = {"criterion": "regime", "rows": len(rs7), "rate": float(y7.mean()) if len(y7) else None, "edges": EDG, "bins": B7}
    lap(7)

    # ================= 8. 순위상관: 원래 값 대 임계값으로 나눈 값 =================
    HI = {h: blk["horizons"]["daily"].index(h) for h in HS}
    EVD = {t: {e["date"]: e for e in TT[t]["events"]} for t in TY}
    NB = {}

    def nbrs(t, e):
        key = (t, e["date"])
        if key not in NB:
            cands = echo._cands(TT[t]["events"], e["date"], GAPD)
            NB[key] = [p[0] for p in echo._rank(e["size"], e["f"], cands, "regime", K)[2]] if len(cands) >= MIN_PAST else []
        return NB[key]

    def ratio_of(t, date, s, h):
        r = big.at(pp, s, h, date, TT[t]["rule"])
        return None if r is None else r["ratio"]

    R8 = {}
    for t in TY:
        for c in CELLS:
            s, h = c
            X, Xn, R, Rn = [], [], [], []
            for r in RG[c]["rows"]:
                if r["type"] != t or r["ratio"] is None:
                    continue
                e = EVD[t][r["date"]]
                act = e["d"][s][HI[h]]
                nbs = nbrs(t, e)
                na = [abs(n["d"][s][HI[h]]) for n in nbs if n["d"][s][HI[h]] is not None]
                nr = [x for x in (ratio_of(t, n["date"], s, h) for n in nbs) if x is not None]
                if act is None or not na or not nr:
                    continue
                X.append(abs(act))
                Xn.append(float(np.mean(na)))
                R.append(r["ratio"])
                Rn.append(float(np.mean(nr)))
            n_ = len(X)
            rx, ry = (echo._spearman(X, Xn), echo._spearman(R, Rn)) if n_ >= 3 else (None, None)
            sx = lambda q: q is not None and n_ > 1 and abs(q) * math.sqrt(n_ - 1) >= T   # noqa: E731
            R8[(t, c)] = {"n": n_, "rho_raw": rx, "rho_ratio": ry, "sig_raw": bool(sx(rx)), "sig_ratio": bool(sx(ry))}
    V8 = {k_: v for k_, v in R8.items() if v["rho_raw"] is not None and v["rho_ratio"] is not None}
    pos = lambda v, w: v["sig_" + w] and v["rho_" + w] > 0   # noqa: E731
    cA = sum(pos(v, "raw") for v in V8.values())
    cB = sum(pos(v, "ratio") for v in V8.values())
    cC = sum(pos(v, "raw") and pos(v, "ratio") for v in V8.values())
    cN = sum(v["sig_raw"] and v["rho_raw"] < 0 for v in V8.values()), sum(v["sig_ratio"] and v["rho_ratio"] < 0 for v in V8.values())
    title = "%d개 조합 가운데 원래 값의 순위상관이 유의하게 양인 조합은 %d개, 임계값으로 나눈 값에서도 유의하게 양인 조합은 %d개이고 양쪽 모두에서 그런 조합은 %d개다" % (len(V8), cA, cB, cC)
    sub = ("조합 = 유형 6 × 시장 3 × 시계 2(후보가 30건 이상인 사건, 유사 사건은 국면만으로 고른 %d건). 가로 = |실현된 변화|와 유사 사건 |변화| 평균의 스피어먼 순위상관(원래 값), 세로 = 임계값의 몇 배인지(= |변화| ÷ 임계값)를 실제와 유사 사건 평균끼리 비교한 순위상관. "
           "유의 = |상관|×√(n−1) ≥ 1.96(6단계와 같은 기준). 파랑 = 양쪽 모두 유의하게 양, 주황 = 원래 값만 유의하게 양, 회색 = 그 밖. 음으로 유의한 조합: 원래 값 %d개, 나눈 값 %d개. "
           "나눈 값끼리의 상관이 사라지면 6단계의 상관은 변동성 수준이 같이 움직인 것으로 설명될 수 있다." % (K, cN[0], cN[1]))
    W = 8.4
    fig = frame(W, top_in(W, title, sub, 0.3) + 5.6, title, sub, SRC_ALL, left=0.8, right=0.4, bottom=0.75, pad=0.3)
    ax = style(fig.subplots(1, 1), "both")
    ax.legend(handles=[Line2D([], [], marker="o", color=BLUE, ls="", ms=6, label="양쪽 유의(양)"), Line2D([], [], marker="o", color=ORANGE, ls="", ms=6, label="원래 값만 유의(양)"),
                       Line2D([], [], marker="o", color=GRAY, ls="", ms=6, label="그 밖")], loc="upper left", frameon=False, fontsize=8, labelcolor=SEC)
    lo8 = min(-0.3, min(min(v["rho_raw"], v["rho_ratio"]) for v in V8.values()) - 0.05) if V8 else -0.3
    hi8 = max(0.8, max(max(v["rho_raw"], v["rho_ratio"]) for v in V8.values()) + 0.05) if V8 else 0.8
    ax.plot([lo8, hi8], [lo8, hi8], color=SEC, ls=":", lw=0.9)
    ax.axhline(0, color=GRID, lw=1)
    ax.axvline(0, color=GRID, lw=1)
    for (t, c), v in V8.items():
        both_ = pos(v, "raw") and pos(v, "ratio")
        col = BLUE if both_ else ORANGE if pos(v, "raw") else GRAY
        ax.plot(v["rho_raw"], v["rho_ratio"], "o", color=col, ms=6 if both_ else 5, mew=0, alpha=0.9 if col != GRAY else 0.6, zorder=3 if both_ else 2)
        if both_:
            ax.annotate("%s %s %d일" % (SH[t], SL[c[0]], c[1]), (v["rho_raw"], v["rho_ratio"]), xytext=(4, 4), textcoords="offset points", fontsize=6.5, color=INK)
    ax.set_xlim(lo8, hi8)
    ax.set_ylim(lo8, hi8)
    ax.set_xlabel("원래 값의 순위상관(|실현된 변화| 대 유사 사건 |변화| 평균)")
    ax.set_ylabel("임계값으로 나눈 값의 순위상관")
    fig.savefig(out("08_rank_decomp.png"))
    NUM["fig8"] = {"criterion": "regime", "k": K, "cells": len(V8), "sig_pos_raw": cA, "sig_pos_ratio": cB, "sig_pos_both": cC, "sig_pos_raw_only": cA - cC,
                   "sig_neg_raw": cN[0], "sig_neg_ratio": cN[1], "mean_rho_raw": mean([v["rho_raw"] for v in V8.values()]),
                   "mean_rho_ratio": mean([v["rho_ratio"] for v in V8.values()]), "table": {t: {ck(c): R8[(t, c)] for c in CELLS} for t in TY}}
    lap(8)

    # ================= 9. 민감도 =================
    b0 = (big.Q, big.WIN, K)
    top_ = lambda q: "임계값 상위 %.0f%%" % (100 * (1 - q))   # noqa: E731
    SETS = [(top_(0.7), (0.7, big.WIN, K)), (top_(big.Q), b0), (top_(0.9), (0.9, big.WIN, K)), ("윈도우 %d일" % big.WIN, b0), ("윈도우 750일", (big.Q, 750, K)),
            ("유사 사건 5건", (big.Q, big.WIN, 5)), ("유사 사건 %d건" % K, b0), ("유사 사건 20건", (big.Q, big.WIN, 20))]
    SETS = [(nm + (" (기본)" if v == b0 else ""), v) for nm, v in SETS]
    S9 = {}
    for v in dict.fromkeys(v for _, v in SETS):
        S9[v] = run(q=v[0], win=v[1], crit="regime", k=v[2])["sc"]
    sk9 = lambda v, c: None if S9[v][c]["all"] is None else skill(S9[v][c]["all"])   # noqa: E731
    tt9 = lambda v, c: None if S9[v][c]["all"] is None else S9[v][c]["all"]["t"]["m2_m1"]   # noqa: E731
    tm9 = lambda v, c: None if S9[v][c]["all"] is None else S9[v][c]["all"]["t"]["m1_m0"]   # noqa: E731
    uv = list(S9)
    n_pos = sum(1 for v in uv for c in CELLS if (sk9(v, c) or 0) > 0)
    n_m1 = sum(1 for v in uv for c in CELLS if tm9(v, c) is not None and tm9(v, c) <= -T)
    n_m2 = sum(1 for v in uv for c in CELLS if tt9(v, c) is not None and tt9(v, c) <= -T)
    tmc9 = lambda v, c: None if S9[v][c]["all"] is None else S9[v][c]["all"]["t"].get("m1_mc")   # noqa: E731
    n_both = sum(1 for v in uv for c in CELLS if vol_ok(S9[v][c]["all"]))
    title = "설정 %d가지 × %d개 조합 = %d개 가운데 변동성 반영이 기저율보다 브라이어 점수를 낮춘 조합은 %d개, 기저율·적합한 기저율 모두보다 유의하게 낮춘 조합은 %d개이고, 유사 사건 반영이 변동성 반영보다 유의하게 나아진 조합은 %d개다" % (
        len(uv), len(CELLS), len(CELLS) * len(uv), n_pos, n_both, n_m2)
    sub = ("강건성 점검으로 설정을 하나씩만 바꿨다(기본: 임계값 상위 %.0f%%, 윈도우 %d일, 유사 사건 %d건, 유사 사건은 국면만으로 고름). 값은 전체 조합(유형을 합침)의 결과. "
           "임계값 상위 N%% = 임계값을 직전 윈도우의 |변화| 가운데 상위 N%% 분위로 잡은 것, 윈도우 = 그 임계값에 쓰는 과거 h영업일 변화의 개수, 유사 사건 수 = 유사 사건 반영이 쓰는 유사 사건의 수. "
           "왼쪽 = 변동성 반영의 브라이어 점수 감소율(%%) = 1 − (변동성 반영 브라이어 점수 ÷ 기저율 브라이어 점수), 브라이어 점수 = (확률 − 실현값)²의 평균, 양수 = 변동성 반영이 낫다(* = 두 브라이어 점수 차이의 |t| ≥ 1.96). "
           "오른쪽 = 유사 사건 반영 − 변동성 반영 브라이어 점수 차이의 t(음수 = 유사 사건 반영이 낫다). 유사 사건 수는 변동성 반영에 들어가지 않는다(왼쪽 값이 기본과 다르면 평가한 사건 수가 달라진 것이다). 기본 설정은 데이터로 고른 값이 아니다. %s"
           % (100 * (1 - big.Q), big.WIN, K, TSTAR))
    W = 12.0
    fig, axs = grid(W, 1, 2, 0.48 * len(SETS), 1.9, 0.3, 0.4, 0.1, title, sub, SRC_MKT, pad=0.7, bottom=0.4)
    M9a = [[sk9(v, c) for c in CELLS] for _, v in SETS]
    M9b = [[tt9(v, c) for c in CELLS] for _, v in SETS]
    mk9a = [["*" if tm9(v, c) is not None and abs(tm9(v, c)) >= T else "" for c in CELLS] for _, v in SETS]
    mk9b = [["*" if tt9(v, c) is not None and abs(tt9(v, c)) >= T else "" for c in CELLS] for _, v in SETS]
    heat(axs[0][0], M9a, HCOLS, 0, plim(M9a, 1.0), rows=[nm for nm, _ in SETS], marks=mk9a, fmt="%+.1f", fs=8, cmap=cm.reversed())
    heat(axs[0][1], M9b, HCOLS, 0, 3.0, marks=mk9b, fmt="%+.1f", fs=8)
    for ax, nm in zip(axs[0], ("브라이어 점수 감소율(%)  파랑 = 변동성 반영이 나음", "브라이어 점수 차이의 t  파랑 = 유사 사건 반영이 나음")):
        col_heads(ax, sers, len(HS))
        ax.set_title(nm, fontsize=9.5, color=INK, loc="left", pad=40)
    fig.savefig(out("09_sensitivity.png"))
    NUM["fig9"] = {"base": {"q": b0[0], "win": b0[1], "k": b0[2]}, "settings": {nm: {"q": v[0], "win": v[1], "k": v[2], "cells": {ck(c): {
        "n": S9[v][c]["all"]["n"] if S9[v][c]["all"] else None, "skill_m1": sk9(v, c), "t_m1_m0": tm9(v, c), "t_m1_mc": tmc9(v, c), "t_m2_m1": tt9(v, c),
        "brier_diff_m2_m1": (S9[v][c]["all"]["brier"]["m2"] - S9[v][c]["all"]["brier"]["m1"]) if S9[v][c]["all"] else None} for c in CELLS}} for nm, v in SETS},
        "distinct_settings": len(uv), "cells_skill_positive": n_pos, "cells_m1_sig": n_m1, "cells_m1_sig_both": n_both, "cells_m2_sig": n_m2}
    lap(9)

    # ================= 10. 지금 =================
    sg = lambda p: 1 / (1 + math.exp(-p))   # noqa: E731
    NOWC = {}
    for c in CELLS:
        s, h = c
        r = big.at(pp, s, h, NOW["date"], "next_day")
        sc = SC["regime"][c]["all"]
        ver = bool(vol_ok(sc))
        coef = RG[c]["coef"]
        tys = {}
        for t in TY:
            lab = []
            for cd in echo._cands(TT[t]["events"], NOW["date"], 0):   # 화면의 '지금' 질의와 같게 과거 사건 전부(간격 0일)
                x = ratio_of(t, cd["date"], s, h)
                if x is not None:
                    lab.append(x > 1)
            m0 = (sum(lab) + 0.5) / (len(lab) + 1) if lab else None
            p1 = None
            if r and m0 is not None and coef and coef.get("m1"):
                b = coef["m1"]
                p1 = sg(b[0] + b[1] * logit(m0) + b[2] * r["v"])
            tys[t] = {"base": [int(sum(lab)), len(lab)], "m0": m0, "m1": p1, "m1_shown": bool(ver and p1 is not None)}
        NOWC[c] = {"thr": r["thr"] if r else None, "v": r["v"] if r else None, "verified": ver, "t_m1_m0": sc["t"]["m1_m0"] if sc else None, "types": tys}
    nver = sum(v["verified"] for v in NOWC.values())
    th_ = lambda s, h: ("±%.2f%s" % (NOWC[(s, h)]["thr"], UN[OD[s]["unit"]])) if NOWC[(s, h)]["thr"] is not None else "—"   # noqa: E731
    title = "지금(%s) 1영업일 임계값은 %s %s, %s %s, %s %s이고, 변동성 반영이 검증을 통과한 조합은 %d개 가운데 %d개다" % (
        NOW["date"], SL[SER[0]], th_(SER[0], 1), SL[SER[1]], th_(SER[1], 1), SL[SER[2]], th_(SER[2], 1), len(CELLS), nver)
    sub = ("마지막 관측일(%s) 장 마감 후에 유형별 사건이 난다고 보고, 기저율(같은 유형 과거 사건 가운데 큰 폭 변동이 나타난 비율, 회색 마름모)과 변동성 반영(기저율에 최근 변동성을 더한 것, 마지막 계수로 구한 파란 점)을 그렸다. "
           "패널 제목 = 임계값과 변동성 지표(= ln(최근 변동성·√h ÷ 임계값), 0보다 크면 최근 변동성이 임계값보다 크다). "
           "변동성 반영은 전체 조합의 검증(변동성 반영 − 기저율 브라이어 점수 차이의 t ≤ −1.96이고 적합한 기저율과 비교한 t도 ≤ −1.96, 브라이어 점수 = (확률 − 실현값)²의 평균)을 통과한 조합만 채운 점으로 그렸고, 통과하지 못한 조합은 빈 점으로 참고만 한다. 점선 = 임계값의 정의상 비율 %.0f%%. "
           "큰 폭 변동 확률이고 방향은 말하지 않는다. 과거 데이터로 잰 값이다." % (NOW["date"], 100 * (1 - big.Q)))
    W = 12.6
    legend = [Line2D([], [], marker="D", color=GRAY, ls="", ms=5, label="기저율"), Line2D([], [], marker="o", color=BLUE, ls="", ms=6, label="변동성 반영(검증 통과)"),
              Line2D([], [], marker="o", mfc="#ffffff", mec=BLUE, ls="", ms=6, alpha=0.6, label="변동성 반영(검증 미통과, 참고)")]
    fig, axs = grid(W, len(HS), len(SER), 2.5, LW, 0.3, 0.3, 0.8, title, sub, SRC_ALL, pad=0.5, bottom=0.8, legend=legend)
    allp = [x for v in NOWC.values() for q in v["types"].values() for x in (q["m0"], q["m1"]) if x is not None]
    xmax = max(0.5, max(allp) if allp else 0.5) * 1.12
    for i, h in enumerate(HS):
        for j, s in enumerate(SER):
            ax = style(axs[i][j], "x")
            c = (s, h)
            v = NOWC[c]
            ax.axvline(1 - big.Q, color=SEC, ls=":", lw=1)
            for y_, t in enumerate(TY):
                q = v["types"][t]
                if q["m0"] is not None:
                    ax.plot(q["m0"], y_, "D", color=GRAY, ms=5, mew=0, zorder=3)
                    ax.annotate("%.0f%%" % (100 * q["m0"]), (q["m0"], y_), xytext=(0, -9), textcoords="offset points", fontsize=6.5, color=SEC, ha="center", va="top")
                if q["m1"] is not None:
                    if q["m1_shown"]:
                        ax.plot(q["m1"], y_, "o", color=BLUE, ms=6, mew=0, zorder=4)
                        ax.annotate("%.0f%%" % (100 * q["m1"]), (q["m1"], y_), xytext=(0, 5), textcoords="offset points", fontsize=6.5, color=INK, ha="center", va="bottom")
                    else:
                        ax.plot(q["m1"], y_, "o", mfc="#ffffff", mec=BLUE, ms=6, alpha=0.5, zorder=4)
            ax.set_xlim(0, xmax)
            ax.set_ylim(len(TY) - 0.5, -0.6)
            ax.set_xticks([x for x in np.arange(0, xmax, 0.1)], ["%.0f%%" % (100 * x) for x in np.arange(0, xmax, 0.1)])
            ax.tick_params(axis="y", length=0)
            if j == 0:
                ax.set_yticks(range(len(TY)), [SH[t] for t in TY], fontsize=8.5, color=INK)
            else:
                ax.set_yticks([])
            ax.set_title("%s: 임계값 %s, 변동성 지표 %s%s" % (CN[c], th_(s, h), ("%+.2f" % v["v"]) if v["v"] is not None else "—", "" if v["verified"] else " (미통과)"),
                         fontsize=8.5, color=INK, loc="left", pad=6)
    fig.savefig(out("10_now.png"))
    NUM["fig10"] = {"now_date": NOW["date"], "gap_days": 0, "cells_verified": nver,
                    "cells": {ck(c): dict(NOWC[c], unit=OD[c[0]]["unit"]) for c in CELLS}}
    lap(10)

    with open(os.path.join(HERE, "numbers.json"), "w") as f:
        json.dump(rd(NUM), f, ensure_ascii=False, indent=1)
    print("전체 %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
