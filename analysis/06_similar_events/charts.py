"""6단계 유사 사건 검색: 그림 10장과 numbers.json.

실행(저장소 루트에서, 프로젝트 환경은 건드리지 않는다):
  uv run --no-project --with matplotlib --with pandas --with statsmodels python -B analysis/06_similar_events/charts.py \
      [--artifact 모형산출물_id]
기본은 data/models/current. 산출물의 echo 블록과 kecho.echo의 search·backtest·metrics만 쓴다(같은 계산을 다시 짜지 않는다).
평가는 워크포워드로 한다: 기준일보다 gap일 넘게 앞선 사건만 후보. DB와 산출물은 읽기만 한다.
"""
import argparse
import json
import os
import sys
import textwrap
import time
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
warnings.simplefilter("ignore")

from common import AXIS, BLUE, GRAY, GRID, INK, MID, ORANGE, RED, SEC, frame, open_data, style, yearfmt
import matplotlib.dates as mdates
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

from kecho import echo
from kecho.validate import dm

cm = LinearSegmentedColormap.from_list("div", [BLUE, "#9dc8f7", MID, "#f7a6a6", RED])
CN = {"all": "유형만", "size": "크기만", "regime": "국면만", "both": "크기+국면(화면 기준)"}
CRIT = ("all", "size", "regime", "both")
UN = {"percent": "%", "points": "p", "percentage points": "%p"}
EVT = [("2008-09", "리먼", "center"), ("2020-03", "코로나", "right"), ("2022-02", "우크라", "left")]   # 코로나는 선 왼쪽, 우크라는 선 오른쪽에 써서 겹치지 않게
DAG = "† 한국 통화정책의 크기는 회의일 국고채 1년 금리 변화라, 같은 날 같은 시장에서 잰 값이다(1일 조합은 사전에 예측한 것이 아니다)."
SRC_T = {"us_mp": "Jarociński–Karadi 충격(CC BY 4.0)", "eu_mp": "Jarociński–Karadi 충격(CC BY 4.0)", "energy": "Känzig OPEC 발표 서프라이즈",
         "jp_mp": "일본은행·일본 재무성", "kr_mp": "한국은행", "trade": "미 연방관보"}


def josa(w, a, b):
    """받침이 있으면 a, 없거나 한글이 아니면 b."""
    c = ord(w[-1]) - 0xAC00
    return a if 0 <= c < 11172 and c % 28 else b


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
        return None if np.isnan(x) else round(float(x), 4)
    return x


def top_in(W, title, sub, pad=0.3):
    """frame이 제목·부제에 쓰는 위쪽 높이(인치)."""
    return 0.2 + 0.27 * len(textwrap.wrap(title, int((W - 0.7) / 0.185))) + 0.06 + 0.17 * len(textwrap.wrap(sub, int((W - 0.7) / 0.12))) + pad


def ink_on(rgb):
    L = 0.2126 * rgb[0] ** 2.2 + 0.7152 * rgb[1] ** 2.2 + 0.0722 * rgb[2] ** 2.2
    return "#ffffff" if L + 0.05 < 0.18 else INK


def heat(ax, M, cols, center, lim, rows=None, marks=None, fmt="%.2f", fs=8):
    """셀 색 = 발산(파랑 = center보다 낮음, 빨강 = 높음). 값이 None·NaN이면 흰 셀에 —. 05 그림 도구와 같다."""
    for i in range(len(M)):
        for j in range(len(cols)):
            v = M[i][j]
            ok = v is not None and not np.isnan(v)
            rgb = cm((np.clip((v - center) / lim, -1, 1) + 1) / 2) if ok else (1, 1, 1, 1)
            m = marks[i][j] if marks else ""
            ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fc=rgb, ec="#ffffff", lw=2))
            ax.text(j, i, (fmt % v + m) if ok else "—", ha="center", va="center", fontsize=fs,
                    fontweight="bold" if ("*" in m and ok) else "normal", color=ink_on(rgb) if ok else SEC)
    ax.set_xlim(-0.5, len(cols) - 0.5)
    ax.set_ylim(len(M) - 0.5, -0.5)
    ax.set_xticks(range(len(cols)), cols, fontsize=8.5, color=INK)
    ax.xaxis.tick_top()
    if rows:
        ax.set_yticks(range(len(M)), rows, fontsize=8.5, color=INK)
    else:
        ax.set_yticks([])
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)


def col_heads(ax, names, per):
    """열 3개(per개)마다 머리글 한 줄과 사이 구분선."""
    for g, n in enumerate(names):
        ax.annotate(n, xy=(g * per + (per - 1) / 2, 1), xycoords=("data", "axes fraction"), xytext=(0, 18), textcoords="offset points",
                    ha="center", fontsize=8.5, fontweight="bold", color=INK)
        if g:
            ax.axvline(g * per - 0.5, color="#ffffff", lw=5, zorder=5)


def nn(v):
    return np.nan if v is None else float(v)


def wsp(W, left, right, gap):
    """subplots 2열에서 패널 사이 간격이 gap(인치)이 되게 하는 wspace."""
    return 2 * gap / (W - left - right - gap)


def mean(xs):
    xs = [x for x in xs if x is not None and not np.isnan(x)]
    return float(np.mean(xs)) if xs else None


def pct(x):
    return "%.1f%%" % (100 * x)


def main():
    t0 = tic = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact", default="current")
    mid, art, _con = open_data(ap.parse_args().artifact)
    assert "echo" in art, "산출물에 echo 블록이 없다(스키마 8 산출물이 필요하다)"
    blk = art["echo"]
    fig_dir = os.path.join(HERE, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    out = lambda n: os.path.join(fig_dir, n)   # noqa: E731
    NUM = {"generated_by": "analysis/06_similar_events/charts.py"}
    K, MIN_PAST, GAPD = echo.K, echo.MIN_PAST, echo.GAP["daily"]
    TY = list(blk["types"])
    TT = blk["types"]
    SH = {t: TT[t]["label"].split("(")[0].strip() for t in TY}
    LW = 0.14 * max(len(s) for s in SH.values()) + 0.45   # 행 이름이 들어갈 왼쪽 여백(인치, 9pt 한글)
    FE = blk["features"]
    FID = list(FE)
    OD, OM, OQ = blk["outcomes"]["daily"], blk["outcomes"]["monthly"], blk["outcomes"]["quarterly"]
    MK = list(echo.MARKET)
    HD, HMo, HQ = blk["horizons"]["daily"], blk["horizons"]["monthly"], blk["horizons"]["quarterly"]
    CH = list(echo.CHECK_H)
    NOW = blk["now"]
    can = lambda t, c: c in ("all", "regime") or bool(TT[t]["size"])   # noqa: E731
    src = lambda ts_, extra="": "자료: " + ", ".join(dict.fromkeys(SRC_T[t] for t in ts_)) + ", 한국은행 ECOS. 산출물 %s%s" % (mid, extra)   # noqa: E731
    SRC_ALL = src(TY)
    BT = {}

    def bt(t, c, k=K, kind="daily"):
        if (t, c, k, kind) not in BT:
            BT[(t, c, k, kind)] = echo.backtest(blk, t, criterion=c, k=k, kind=kind)
        return BT[(t, c, k, kind)]

    def lap(n):
        nonlocal tic
        print("그림 %s %.1fs" % (n, time.time() - tic))
        tic = time.time()

    def cells_of(rows, o, h):
        return [r["cells"][o][str(h)] for r in rows if str(h) in r["cells"].get(o, {})]

    # ================= 1. 사건 카탈로그 =================
    ns = {t: TT[t]["n"] for t in TY}
    tot = sum(ns.values())
    hi_t, lo_t = max(TY, key=lambda t: ns[t]), min(TY, key=lambda t: ns[t])
    if ns[hi_t] == ns[lo_t]:
        title = "사건 카탈로그에는 전체 %d건이 있고 유형마다 %d건으로 같다" % (tot, ns[hi_t])
    else:
        title = "사건 카탈로그에는 전체 %d건이 있다. 가장 많은 유형은 %s(%d건), 가장 적은 유형은 %s(%d건)이다" % (tot, SH[hi_t], ns[hi_t], SH[lo_t], ns[lo_t])
    skp = ", ".join("%s %d건" % (SH[t], TT[t]["skipped"]) for t in TY if TT[t]["skipped"])
    sub = ("유형(행)별 사건 날짜. 세로 눈금 하나 = 사건 하나. 같은 날 여러 유형의 사건이 있으면 각 행에 따로 센다. 국면 변수 7개가 모두 있는 사건만 센다"
           + ("(빠진 사건: %s)." % skp if skp else "(빠진 사건 없음).") + " 오른쪽 = 유형별 건수와 첫·끝 사건 달.")
    W = 11.4
    H = top_in(W, title, sub, 0.3) + 0.5 * len(TY) + 0.5 + 0.5
    fig = frame(W, H, title, sub, SRC_ALL, left=LW, right=2.3, bottom=0.5, pad=0.3)
    ax = style(fig.subplots(1, 1), "x")
    D1 = {t: [e["date"] for e in TT[t]["events"]] for t in TY}
    for i, t in enumerate(TY):
        ax.vlines(pd.to_datetime(D1[t]), i - 0.33, i + 0.33, color=BLUE, lw=0.8)
        ax.text(1.015, i, "%d건" % ns[t], transform=ax.get_yaxis_transform(), fontsize=9, fontweight="bold", va="center", color=INK)
        ax.text(1.12, i, "%s ~ %s" % (D1[t][0][:7], D1[t][-1][:7]), transform=ax.get_yaxis_transform(), fontsize=7.5, va="center", color=SEC)
    ax.set_yticks(range(len(TY)), [SH[t] for t in TY], fontsize=9, color=INK)
    ax.set_ylim(len(TY) - 0.5, -0.6)
    ax.set_xlim(pd.Timestamp("2000-01-01"), pd.Timestamp(NOW["date"]) + pd.DateOffset(months=8))
    ax.xaxis.set_major_locator(mdates.YearLocator(2))
    ax.xaxis.set_major_formatter(yearfmt)
    ax.tick_params(axis="y", length=0)
    fig.savefig(out("01_catalog.png"))
    NUM["fig1"] = {"total": tot, "types": {t: {"n": ns[t], "skipped": TT[t]["skipped"], "first": D1[t][0], "last": D1[t][-1]} for t in TY},
                   "most": hi_t, "least": lo_t}
    lap(1)

    # ================= 2. 국면 특징의 흐름 =================
    pool = {}
    for t in TY:
        for e in TT[t]["events"]:
            pool.setdefault(e["date"], e["f"])
    PD = sorted(pool)
    px = pd.to_datetime(PD)
    nowx = pd.Timestamp(NOW["date"])
    st2, inb, outb = {}, 0, []
    for j, f in enumerate(FID):
        vals = np.array([nn(pool[d][j]) for d in PD])
        v_ok = vals[~np.isnan(vals)]
        q1, q2, q3 = np.percentile(v_ok, [25, 50, 75])
        nv = NOW["f"][j]
        s = {"n": int(len(v_ok)), "q1": q1, "median": q2, "q3": q3, "now": nv, "pos": None, "in_band": None}
        if nv is not None:
            s["pos"] = float(((v_ok < nv).sum() + 0.5 * (v_ok == nv).sum()) / len(v_ok))
            s["in_band"] = bool(q1 <= nv <= q3)
            inb += s["in_band"]
            if not s["in_band"]:
                outb.append("%s(%s 쪽, 과거의 %.0f%% 위치)" % (FE[f]["label"], "높은" if nv > q3 else "낮은", 100 * s["pos"]))
        st2[f] = s
    nv_n = sum(s["now"] is not None for s in st2.values())
    title = "지금(%s) 국면 변수 %d개 가운데 과거 사건 값의 25~75%% 띠 안에 든 것은 %d개다" % (NOW["date"], nv_n, inb)
    sub = ("모든 유형의 사건을 날짜순으로 모아(같은 날짜에 여러 유형의 사건이 있으면 먼저 나온 유형의 값을 한 번만 쓴다) 변수마다 그린 값. 회색 띠 = 과거 사건 값의 25~75%%(%d개 날짜 기준), 점선 = 2008-09 리먼·2020-03 코로나·2022-02 우크라이나 전쟁, "
           "오른쪽 끝 점 = 지금 값(%s의 시장 마감 기준). 띠 밖: %s." % (len(PD), NOW["date"], "; ".join(outb) if outb else "없음"))
    W = 12.4
    fig = frame(W, top_in(W, title, sub, 0.3) + 5.0, title, sub, "자료: 한국은행 ECOS. 산출물 %s" % mid, left=0.6, right=0.3, bottom=0.45, pad=0.3, wspace=0.3, hspace=0.55)
    axs = fig.subplots(2, 4)
    for ax, f, j in zip(axs.flat, FID, range(len(FID))):
        style(ax, "y")
        s = st2[f]
        ax.axhspan(s["q1"], s["q3"], color=GRID, zorder=0)
        ok = [i for i, d in enumerate(PD) if pool[d][j] is not None]
        ax.plot(px[ok], [pool[PD[i]][j] for i in ok], color=BLUE, lw=0.7)
        for e_, l_, ha_ in EVT:
            E = pd.Timestamp(e_ + "-01")
            ax.axvline(E, color=SEC, ls=":", lw=0.9)
            ax.text(E, 1.01, l_, transform=ax.get_xaxis_transform(), fontsize=6.5, color=SEC, ha=ha_, va="bottom")
        if s["now"] is not None:
            ax.plot(nowx, s["now"], "o", color=INK, ms=4, zorder=5)
            ax.annotate("%.2f" % s["now"], (nowx, s["now"]), xytext=(5, 0), textcoords="offset points", fontsize=7.5, color=INK, va="center", annotation_clip=False)
        ax.set_xlim(pd.Timestamp("2000-01-01"), nowx + pd.DateOffset(years=5))
        ax.xaxis.set_major_locator(mdates.YearLocator(10))
        ax.xaxis.set_major_formatter(yearfmt)
        ax.set_title("%s (%s)" % (FE[f]["label"], FE[f]["unit"]), fontsize=8.8, color=INK, loc="left", pad=14)
    axs.flat[-1].set_axis_off()
    fig.savefig(out("02_regime.png"))
    NUM["fig2"] = {"dates": len(PD), "now_date": NOW["date"], "in_band": inb, "with_value": nv_n, "features": st2}
    lap(2)

    # ================= 3. 예시 질의의 유사 사건 =================
    qd = TT["us_mp"]["events"][-1]["date"]
    r0 = echo.search(blk, "us_mp", qd, k=K, gap_days=GAPD)   # 그림 3·4가 같이 쓴다
    nc = r0["n_candidates"]
    rA = echo.search(blk, "us_mp", qd, k=nc, gap_days=GAPD)
    nbA = rA["neighbors"]
    top3 = nbA[:K]
    q5 = pd.Timestamp(qd) - pd.DateOffset(years=5)
    in5 = sum(pd.Timestamp(n["date"]) >= q5 for n in top3)
    su, qsz = TT["us_mp"]["unit"], rA["query"]["size"]
    title = "기준 사건(%s)의 유사 사건 %d건 가운데 기준일 이전 5년 이내는 %d건이다" % (qd, len(top3), in5)
    sub = ("예시 기준 사건 = 미국 통화정책 사건 가운데 가장 최근(%s, 크기 %s%s). 검색 기준 %s. 거리 = 크기와 국면 변수 7개의 차이를 각각 후보 사건의 표준편차로 나눠 절반씩 합친 값(작을수록 비슷). "
           "후보 = 기준일보다 %d일 넘게 앞선 같은 유형 사건 %d건 전부(유사 사건의 이후 기록이 기준일 전에 끝나게). 파란 점 = 가까운 %d건(번호 = 가까운 순서, 날짜는 오른쪽 목록)."
           % (qd, ("%+.3f" % qsz) if qsz is not None else "없음", su, CN[rA["criterion"]], GAPD, nc, len(top3)))
    W = 11.4
    fig = frame(W, top_in(W, title, sub, 0.3) + 4.4, title, sub, src(["us_mp"]), left=0.8, right=2.3, bottom=0.55, pad=0.3)
    ax = style(fig.subplots(1, 1), "y")
    ax.plot(pd.to_datetime([n["date"] for n in nbA[K:]]), [n["distance"] for n in nbA[K:]], "o", color=GRAY, ms=3, mew=0, alpha=0.7)
    ax.plot(pd.to_datetime([n["date"] for n in top3]), [n["distance"] for n in top3], "o", color=BLUE, ms=6, mew=0, zorder=4)
    ax.axvline(pd.Timestamp(qd), color=SEC, ls="--", lw=1)
    ax.text(pd.Timestamp(qd), 1.01, "기준일", transform=ax.get_xaxis_transform(), fontsize=8, color=INK, ha="right", va="bottom")
    ax.set_xlim(pd.Timestamp("2000-01-01"), pd.Timestamp(qd) + pd.DateOffset(months=6))
    offs = [(5, 4), (-9, 4), (5, -10), (-9, -10)]   # 번호는 점 둘레 네 자리를 돌아가며(무리 지은 점에서 겹치지 않게)
    for i, n in enumerate(top3):
        ax.annotate(str(i + 1), (pd.Timestamp(n["date"]), n["distance"]), xytext=offs[i % 4], textcoords="offset points", fontsize=7.5, fontweight="bold", color=INK)
    ax.text(1.02, 1.0, "가까운 순서 · 날짜 · 거리", transform=ax.transAxes, fontsize=7.5, color=SEC, va="top")
    for i, n in enumerate(top3):
        ax.text(1.02, 0.95 - 0.06 * i, "%2d   %s   %.2f" % (i + 1, n["date"], n["distance"]), transform=ax.transAxes, fontsize=8, color=INK, va="top")
    ax.set_ylim(0, max(n["distance"] for n in nbA) * 1.08)
    ax.xaxis.set_major_locator(mdates.YearLocator(2))
    ax.xaxis.set_major_formatter(yearfmt)
    ax.set_ylabel("거리")
    fig.savefig(out("03_example_neighbors.png"))
    NUM["fig3"] = {"query": {"date": qd, "size": qsz, "features": rA["query"]["features"]}, "criterion": rA["criterion"], "n_candidates": nc, "gap_days": GAPD,
                   "within_5y": int(in5), "distance_min": top3[0]["distance"], "distance_max": nbA[-1]["distance"],
                   "neighbors": [{"date": n["date"], "size": n["size"], "distance": n["distance"]} for n in top3]}
    lap(3)

    # ================= 4. 예시 질의 후 시장 =================
    def paths(ax, x0, xs, nb, med, act, zero_line):
        X = [x0] + list(xs)
        for p in nb:
            ax.plot(X, [0] + [nn(v) for v in p], color=GRAY, lw=0.7, alpha=0.7)
        ax.plot(X, [0] + [nn(v) for v in med], color=INK, lw=1.7, marker="o", ms=2.5)
        if act is not None and any(v is not None for v in act):
            ax.plot(X, [0] + [nn(v) for v in act], color=BLUE, lw=1.7, marker="o", ms=3.2, zorder=4)
        ax.axhline(0, color=SEC, lw=0.8)
        if zero_line:
            ax.axvline(0, color=SEC, lw=0.8, ls=":")
        ax.set_xticks(X)

    def inside(act, sm, j):
        a, lo_, hi_ = act[j], sm["min"][j], sm["max"][j]
        return None if (a is None or lo_ is None) else bool(lo_ <= a <= hi_)

    leg = [Line2D([], [], color=GRAY, lw=0.9, label="유사 사건 %d건 각각" % K), Line2D([], [], color=INK, lw=1.7, marker="o", ms=3, label="유사 사건 중앙값"),
           Line2D([], [], color=BLUE, lw=1.7, marker="o", ms=3.5, label="기준 사건의 실현 경로")]
    nb4 = r0["neighbors"]
    P4, n_in4, n_av4, hs4 = {}, 0, 0, set()
    for o in MK:
        act = r0["query"]["daily"][o] if r0["query"]["daily"] else None
        sm = r0["summary"]["daily"][o]
        jj = [j for j in range(len(HD)) if act is not None and act[j] is not None and sm["min"][j] is not None]
        j = jj[-1] if jj else None
        ins = inside(act, sm, j) if j is not None else None
        P4[o] = {"h": HD[j] if j is not None else None, "actual": act[j] if j is not None else None, "min": sm["min"][j] if j is not None else None,
                 "max": sm["max"][j] if j is not None else None, "inside": ins, "actual_path": act, "median_path": sm["median"], "n_neighbors": sm["n"]}
        if ins is not None:
            n_av4 += 1
            n_in4 += ins
            hs4.add(HD[j])
    hh = "20영업일" if hs4 == {20} else ("·".join(str(h) for h in sorted(hs4)) + "영업일") if hs4 else ""
    if n_av4 == 0:
        title = "기준 사건(%s)은 아직 사건 후 값이 없어 유사 사건의 범위와 비교할 수 없다" % qd
    else:
        title = "%s 실현값이 유사 사건 %d건의 최소~최대 범위 안에 든 패널은 %d개 가운데 %d개다" % (hh, len(nb4), len(MK), n_in4) if n_av4 == len(MK) else \
            "실현값이 있는 패널 %d개 가운데 가장 긴 시계(%s)의 값이 유사 사건 %d건의 최소~최대 범위 안에 든 것은 %d개다" % (n_av4, hh, len(nb4), n_in4)
    sub = ("예시 기준 사건 %s(미국 통화정책, %s)의 유사 사건 %d건이 사건 후 0·1·2·5·10·20영업일에 보인 변화. 0에서\u00a00. 원/달러·KOSPI는 %%(100·ln 비율), 국고채 3년은 %%p. "
           "시계마다 값이 없는 유사 사건은 그 점만 뺐다. 유사 사건의 최소~최대는 그 시계에서 값이 있는 유사 사건끼리 잰다. 후보 = 기준일보다 %d일 넘게 앞선 같은 유형 사건(%d건)." % (
               qd, "크기 " + ("%+.3f%s" % (qsz, su) if qsz is not None else "없음"), len(nb4), GAPD, nc))
    W = 11.4
    fig = frame(W, top_in(W, title, sub, 0.3) + 3.7, title, sub, src(["us_mp"]), legend=leg, left=0.65, right=0.3, bottom=0.8, pad=0.3, wspace=0.28)
    axs = fig.subplots(1, 3)
    for ax, o in zip(axs, MK):
        style(ax, "y")
        sm = r0["summary"]["daily"][o]
        paths(ax, 0, HD, [n["daily"][o] for n in nb4 if n["daily"].get(o)], sm["median"], P4[o]["actual_path"], False)
        ax.set_title("%s (%s)" % (OD[o]["label"], UN[OD[o]["unit"]]), fontsize=9, color=INK, loc="left", pad=6)
        ax.set_xlabel("사건 후 영업일")
    fig.savefig(out("04_example_market.png"))
    NUM["fig4"] = {"query": {"date": qd, "size": qsz}, "gap_days": GAPD, "n_candidates": nc, "inside": n_in4, "available": n_av4, "panels": P4,
                   "neighbors": [{"date": n["date"], "size": n["size"], "distance": n["distance"]} for n in nb4]}
    lap(4)

    # ================= 5. 오래된 예시 후 경제주체 지표 =================
    qd5 = max(e["date"] for e in TT["us_mp"]["events"] if e["date"] <= "2022-06-15")
    GAPM = echo.GAP["monthly"]
    r5 = echo.search(blk, "us_mp", qd5, k=K, gap_days=GAPM)   # 유사 사건의 12개월 경로가 기준일 전에 끝나게
    nb5 = r5["neighbors"]
    PAN = [(o, "monthly", OM[o]) for o in OM] + [(o, "quarterly", OQ[o]) for o in OQ]
    P5, n_in5, n_av5 = {}, 0, 0
    for o, bk, mt in PAN:
        hz = HMo if bk == "monthly" else HQ
        act = (r5["query"][bk] or {}).get(o)
        sm = r5["summary"][bk][o]
        j = len(hz) - 1   # 12개월 뒤(분기는 4분기 뒤)
        ins = inside(act, sm, j) if act is not None else None
        P5[o] = {"block": bk, "h": hz[j], "actual": act[j] if act else None, "min": sm["min"][j], "max": sm["max"][j], "inside": ins, "actual_path": act,
                 "median_path": sm["median"], "n_neighbors": sm["n"], "seasonal": mt.get("seasonal")}
        if ins is not None:
            n_av5 += 1
            n_in5 += ins
    if n_av5 == len(PAN):
        title = "12개월 뒤(분기는 4분기 뒤) 실현값이 유사 사건 %d건의 최소~최대 범위 안에 든 지표는 %d개 가운데 %d개다" % (len(nb5), len(PAN), n_in5)
    else:
        title = "실현값이 있는 지표 %d개 가운데 12개월 뒤(분기는 4분기 뒤) 값이 유사 사건 %d건의 최소~최대 범위 안에 든 것은 %d개다" % (n_av5, len(nb5), n_in5)
    sub = ("예시 기준 사건 %s(미국 통화정책, 크기 %s%s)의 유사 사건 %d건. 직전 달(분기) = −1에서 0, 0 = 사건이 든 달(분기). 월간은 0·1·3·6·12개월, 분기는 0·1·2·4분기 뒤. "
           "계절 처리 = 전년 동기 변화를 뺀 값. 단위: %%, p = 지수 포인트, %%p. 월간·분기 값은 개정된 현재 값이다. 유사 사건의 최소~최대는 값이 있는 유사 사건끼리 잰다. "
           "후보 = 기준일보다 %d일 넘게 앞선 같은 유형 사건(%d건)."
           % (qd5, "%+.3f" % r5["query"]["size"] if r5["query"]["size"] is not None else "없음", su, len(nb5), GAPM, r5["n_candidates"]))
    W = 13.2
    fig = frame(W, top_in(W, title, sub, 0.3) + 5.6, title, sub, src(["us_mp"]), legend=leg, left=0.55, right=0.3, bottom=0.8, pad=0.3, wspace=0.32, hspace=0.75)
    axs = fig.subplots(2, 5)
    for ax, (o, bk, mt) in zip(axs.flat, PAN):
        style(ax, "y")
        hz = HMo if bk == "monthly" else HQ
        paths(ax, -1, hz, [n[bk][o] for n in nb5 if (n[bk] or {}).get(o)], r5["summary"][bk][o]["median"], P5[o]["actual_path"], True)
        ax.set_title("%s\n(%s%s)" % (mt["label"], UN[mt["unit"]], ", 계절 처리" if mt.get("seasonal") else ""), fontsize=8.3, color=INK, loc="left", pad=6)
        ax.tick_params(labelsize=7)
    fig.savefig(out("05_example_agents.png"))
    NUM["fig5"] = {"query": {"date": qd5, "size": r5["query"]["size"]}, "gap_days": GAPM, "n_candidates": r5["n_candidates"], "inside": n_in5, "available": n_av5, "panels": P5,
                   "neighbors": [{"date": n["date"], "size": n["size"], "distance": n["distance"]} for n in nb5]}
    lap(5)

    # ================= 6. 누가 유사 사건이 되나 =================
    CS = ("size", "regime", "both")
    G6, J6, N6 = {}, {}, {}
    for t in TY:
        cs = list(CS) if TT[t]["size"] else ["regime"]
        gaps = {c: [] for c in cs}
        jac = []
        for e in TT[t]["events"]:
            res = {"regime": echo.search(blk, t, e["date"], k=K, criterion="regime", gap_days=GAPD)}
            if res["regime"]["n_candidates"] < MIN_PAST:   # 후보가 적은 앞쪽 질의는 평가하지 않는다(후보 2건 미만이면 크기 기준은 오류다)
                continue
            for c in cs:
                if c != "regime":
                    res[c] = echo.search(blk, t, e["date"], k=K, criterion=c, gap_days=GAPD)
            q = pd.Timestamp(e["date"])
            for c in cs:
                nbs = res[c]["neighbors"]
                if nbs:
                    gaps[c].append(float(np.mean([(q - pd.Timestamp(n["date"])).days / 365.25 for n in nbs])))
            if "size" in res:
                a, b = {n["date"] for n in res["size"]["neighbors"]}, {n["date"] for n in res["regime"]["neighbors"]}
                if a | b:
                    jac.append(len(a & b) / len(a | b))
        G6[t] = {c: mean(v) for c, v in gaps.items()}
        J6[t] = mean(jac)
        N6[t] = len(gaps["regime"])
        print("  그림 6 %s: 질의 %d건 %.1fs" % (SH[t], N6[t], time.time() - t0))
    both_t = [t for t in TY if G6[t].get("size") is not None and G6[t].get("regime") is not None]
    R6, S6 = mean([G6[t]["regime"] for t in both_t]), mean([G6[t]["size"] for t in both_t])
    d6 = S6 - R6
    if abs(d6) < 0.05:
        title = "국면 기반 유사 사건과 크기 기반 유사 사건은 기준일에서 비슷한 거리에 있다(국면 %.1f년, 크기 %.1f년, %d개 유형 평균)" % (R6, S6, len(both_t))
    else:
        title = "국면 기반 유사 사건은 크기 기반 유사 사건보다 기준일에서 평균 %.1f년 더 %s(국면 %.1f년, 크기 %.1f년, %d개 유형 평균)" % (
            abs(d6), "가깝다" if d6 > 0 else "멀다", R6, S6, len(both_t))
    sub = ("유형마다 평가 대상 기준 사건(국면 변수가 완비되고 기준일보다 %d일 넘게 앞선 후보가 %d건 이상)을 워크포워드로 평가하며 유사 사건 %d건을 찾고, 기준일과 유사 사건 날짜의 시간 차(년)를 기준 사건별로 평균한 뒤 유형 안에서 다시 평균. "
           "(오른쪽) 크기 기반과 국면 기반 유사 사건의 겹침 = 자카드(교집합 ÷ 합집합)의 유형 평균. %s는 크기가 없어 국면만 있다(크기·크기+국면 값은 비웠다)."
           % (GAPD, MIN_PAST, K, "·".join(SH[t] for t in TY if not TT[t]["size"]) or "없음"))
    MC = {"size": ("s", ORANGE), "regime": ("o", BLUE), "both": ("D", INK)}
    leg6 = [Line2D([], [], marker=MC[c][0], color=MC[c][1], ls="", ms=6, label=CN[c]) for c in CS]
    W = 11.4
    H = top_in(W, title, sub, 0.3) + 0.55 * len(TY) + 1.0
    fig = frame(W, H, title, sub, SRC_ALL, legend=leg6, left=LW, right=0.4, bottom=0.8, pad=0.3, wspace=0.1)
    axA, axB = fig.subplots(1, 2, sharey=True, gridspec_kw={"width_ratios": [3, 2]})
    style(axA, "x")
    style(axB, "x")
    for i, t in enumerate(TY):
        for c in CS:
            if G6[t].get(c) is not None:
                axA.plot(G6[t][c], i, MC[c][0], color=MC[c][1], ms=7 if c != "both" else 5.5, mew=0, zorder=3)
        if J6[t] is not None:
            axB.barh(i, J6[t], height=0.55, color=BLUE)
            axB.text(J6[t] + 0.01, i, "%.2f" % J6[t], va="center", fontsize=8, color=INK)
        else:
            axB.text(0.01, i, "—", va="center", fontsize=8, color=SEC)
    axA.set_yticks(range(len(TY)), [SH[t] for t in TY], fontsize=9, color=INK)
    axA.set_ylim(len(TY) - 0.5, -0.6)
    axA.set_xlim(0, max(v for g in G6.values() for v in g.values() if v is not None) * 1.1)
    axA.set_xlabel("기준일과 유사 사건 날짜의 평균 시간 차(년)")
    axA.tick_params(axis="y", length=0)
    axB.set_xlim(0, 1)
    axB.set_xlabel("크기·국면 기반 유사 사건의 겹침(자카드 평균)")
    axA.set_title("(왼쪽) 어떤 사건이 선택되나", fontsize=9, color=INK, loc="left", pad=6)
    axB.set_title("(오른쪽) 두 기준의 유사 사건이 겹치나", fontsize=9, color=INK, loc="left", pad=6)
    fig.savefig(out("06_who_are_neighbors.png"))
    NUM["fig6"] = {"gap_years": G6, "jaccard": J6, "queries": N6, "mean_regime": R6, "mean_size": S6, "types_compared": both_t, "gap_days": GAPD, "min_past": MIN_PAST}
    lap(6)

    # ================= 7, 8. 워크포워드 평가 =================
    def cell_stat(c, t, o, h):
        rows = bt(t, c)["rows"]
        cs = cells_of(rows, o, h)
        m = echo.metrics(rows, o, h)
        if not m or not cs:
            return None
        key = "all_mean" if c == "all" else "nn_mean"
        ok = [x for x in cs if x.get(key) is not None]
        a, p = np.array([x["actual"] for x in ok], float), np.array([x[key] for x in ok], float)
        tt = dm(a - p, a, 1) if len(ok) > 2 else None
        n = m["n"]
        rk = m["rank"]
        return {"n": n, "ratio_zero": m["ratio_zero"], "ratio_all": m["ratio_all"], "rank": rk, "dm_t": tt,
                "star_dm": bool(tt is not None and abs(tt) >= 1.96), "star_rank": bool(rk is not None and n > 1 and abs(rk) * np.sqrt(n - 1) >= 1.96)}

    CS7 = {c: {t: {o: {h: (cell_stat(c, t, o, h) if can(t, c) else None) for h in CH} for o in MK} for t in TY} for c in CRIT}
    lap("7용 평가")
    colsd = ["%d일" % h for h in CH]
    flat = lambda c, f: [(t, o, h, CS7[c][t][o][h]) for t in TY for o in MK for h in CH if CS7[c][t][o][h] and f(CS7[c][t][o][h]) is not None]   # noqa: E731

    dag = lambda c, t, o: c in ("size", "both") and t == "kr_mp" and o == "kr_rate3_d"   # noqa: E731

    def panel_grid(fig, vf, mf, center, lim):
        axs = fig.subplots(2, 2)
        for ax, c in zip(axs.flat, CRIT):
            M = [[(vf(CS7[c][t][o][h]) if CS7[c][t][o][h] else None) for o in MK for h in CH] for t in TY]
            mk = [[(mf(CS7[c][t][o][h]) + ("†" if dag(c, t, o) else "") if CS7[c][t][o][h] else "") for o in MK for h in CH] for t in TY]
            heat(ax, M, colsd * len(MK), center, lim, rows=[SH[t] for t in TY], marks=mk, fs=7.5)
            col_heads(ax, [OD[o]["label"] for o in MK], len(CH))
            ax.set_title("검색 기준 %s" % CN[c] if c != "all" else "검색 기준 유형만(유사 사건 = 후보 전체)", fontsize=9.5, color=INK, loc="left", pad=40)
        return axs

    # --- 7
    tot7 = lt1 = lt1s = gt1s = 0
    per7 = {}
    for c in CRIT:
        L = flat(c, lambda s: s["ratio_zero"])
        a_ = sum(s["ratio_zero"] < 1 for *_, s in L)
        b_ = sum(s["ratio_zero"] < 1 and s["star_dm"] for *_, s in L)
        c_ = sum(s["ratio_zero"] > 1 and s["star_dm"] for *_, s in L)
        per7[c] = {"cells": len(L), "lt1": a_, "lt1_sig": b_, "gt1_sig": c_, "chance": 0.05 * len(L)}
        tot7, lt1, lt1s, gt1s = tot7 + len(L), lt1 + a_, lt1s + b_, gt1s + c_
    pb = per7["both"]
    title = "화면 기준(크기+국면)에서 유사 사건 평균의 MSE가 무변화 예측보다 작은(비율 1 미만) 조합은 %d개 가운데 %d개이고 그 가운데 유의한 조합은 %d개, 1을 넘으면서 유의한 조합은 %d개다" % (
        pb["cells"], pb["lt1"], pb["lt1_sig"], pb["gt1_sig"])
    oth = ", ".join("%s %d개 조합 중 1 미만 %d개(유의 %d개), 1 초과 유의 %d개" % (CN[c], per7[c]["cells"], per7[c]["lt1"], per7[c]["lt1_sig"], per7[c]["gt1_sig"]) for c in ("all", "size", "regime"))
    sub = ("MSE 비율 = 유사 사건 평균의 MSE ÷ 무변화 예측(0)의 MSE. 파랑(1 미만) = 유사 사건 평균이 낫다. 기준 사건마다 워크포워드로 평가(후보 = 기준일보다 %d일 넘게 앞선 사건, 후보 %d건 이상인 기준 사건만), 유사 사건 %d건. "
           "* = 디볼드–마리아노 |t| ≥ 1.96(예측 오차 = 실현값 − 유사 사건 평균, '유형만'은 후보 전체 평균, 사건 간 겹침은 반영하지 않았다). 화면 기준 조합 수 %d의 5%% = 우연으로 기대되는 별 %.1f개. "
           "다른 기준: %s. %s는 크기가 없어 '크기만'·'크기+국면' 조합을 비웠다. %s"
           % (GAPD, MIN_PAST, K, pb["cells"], pb["chance"], oth, "·".join(SH[t] for t in TY if not TT[t]["size"]) or "해당 유형 없음", DAG))
    W = 12.6
    fig = frame(W, top_in(W, title, sub, 1.0) + 6.8, title, sub, SRC_ALL, left=LW, right=0.3, bottom=0.4, pad=1.0, wspace=wsp(W, LW, 0.3, LW + 0.5), hspace=0.7)
    panel_grid(fig, lambda s: s["ratio_zero"], lambda s: "*" if s["star_dm"] else "", 1.0, 0.3)
    fig.savefig(out("07_backtest_mse.png"))
    NUM["fig7"] = {"cells": tot7, "lt1": lt1, "lt1_sig": lt1s, "gt1_sig": gt1s, "chance_stars": 0.05 * tot7, "per_criterion": per7,
                   "grid": {c: {t: {o: {str(h): CS7[c][t][o][h] for h in CH} for o in MK} for t in TY} for c in CRIT}}
    lap(7)

    # --- 8
    pos8 = {}
    for c in CRIT:
        L = flat(c, lambda s: s["rank"])
        pos8[c] = {"cells": len(L), "sig_pos": sum(s["rank"] > 0 and s["star_rank"] for *_, s in L), "sig_neg": sum(s["rank"] < 0 and s["star_rank"] for *_, s in L)}
    title = "유사 사건 변동 크기와 실현값의 순위상관이 유의하게 양(+)인 조합은 " + ", ".join("%s %d/%d개" % (CN[c].split("(")[0], pos8[c]["sig_pos"], pos8[c]["cells"]) for c in CRIT) + "이다"
    sub = ("|실현된 변화|와 유사 사건 |변화| 평균의 스피어먼 순위상관(기준 사건들 사이). '유형만'은 후보 전체의 |변화| 평균을 쓴다. 파랑 = 음, 빨강 = 양. * = |상관|×√(n−1) ≥ 1.96. "
           "음의 쪽도 유의한 조합: " + ", ".join("%s %d개" % (CN[c].split("(")[0], pos8[c]["sig_neg"]) for c in CRIT) + ". 우연이면 양 쪽 별은 조합 수의 약 2.5%%. 평가 설정은 그림 7과 같다(유사 사건 %d건). " % K + DAG)
    fig = frame(W, top_in(W, title, sub, 1.0) + 6.8, title, sub, SRC_ALL, left=LW, right=0.3, bottom=0.4, pad=1.0, wspace=wsp(W, LW, 0.3, LW + 0.5), hspace=0.7)
    panel_grid(fig, lambda s: s["rank"], lambda s: "*" if s["star_rank"] else "", 0.0, 0.4)
    fig.savefig(out("08_backtest_size.png"))
    NUM["fig8"] = {"per_criterion": pos8, "grid": {c: {t: {o: {str(h): CS7[c][t][o][h] and {k_: CS7[c][t][o][h][k_] for k_ in ("n", "rank", "star_rank")} for h in CH}
                                                    for o in MK} for t in TY} for c in CRIT}}
    lap(8)

    # ================= 9. 범위 포함률 =================
    HM9 = [h for h in (1, 3, 6, 12) if h in HMo]
    BASE = "kr_base"   # 변화가 0인 달이 대부분이라 경계를 포함해 세면 포함률이 부푼다: 평균·기준선에서 빼고 따로 그린다
    SH9 = {t: SH[t] + ("" if TT[t]["size"] else "(국면만)") for t in TY}
    LW9 = 0.14 * max(len(s) for s in SH9.values()) + 0.45

    def cover_rows(kind, outs, hs):
        res = {}
        for t in TY:
            rows = bt(t, "both", K, kind)["rows"]
            res[t] = {o: {h: echo.metrics(rows, o, h) for h in hs} for o in outs}
        return res
    CVd, CVm = cover_rows("daily", MK, CH), cover_rows("monthly", list(OM), HM9)
    def agg(CV, key, skip=()):
        return [m[key] for t in CV for o in CV[t] if o not in skip for m in CV[t][o].values() if m and m.get(key) is not None]
    md, mm_ = mean(agg(CVd, "cover")), mean(agg(CVm, "cover", (BASE,)))
    qd_, qm_ = mean(agg(CVd, "cover_iqr")), mean(agg(CVm, "cover_iqr", (BASE,)))
    ex_d, ex_m = mean(agg(CVd, "cover_exp")), mean(agg(CVm, "cover_exp", (BASE,)))   # 같은 분포라면 최소~최대가 담을 기대 비율(조합의 유사 사건 수로 조합마다 다르다)
    EXP = [(ex_d, ex_d / 2), (ex_m, ex_m / 2)]   # 사분위는 inclusive 분위수라 최소~최대 기대의 절반
    title = ("유사 사건 최소~최대 범위가 실현값을 포함한 비율은 시장 일별 평균 %s(유사 사건과 같은 분포라면 약 %s), 경제주체 월간 평균 %s(약 %s)이고, 사분위 범위는 %s(약 %s), %s(약 %s)이다"
             % (pct(md), pct(ex_d), pct(mm_), pct(ex_m), pct(qd_), pct(ex_d / 2), pct(qm_), pct(ex_m / 2)))
    sub = ("검색 기준 크기+국면, 유사 사건 %d건. 점 하나 = 유형 × 지표 × 시계 한 조합의 비율(왼쪽 시장 일별 3지표 × 시계 %s일, 오른쪽 경제주체 월간 %d지표 × 시계 %s개월), 마름모 = 유형 안 조합 평균. "
           "파랑 = 유사 사건 최소~최대가 실현값을 포함한 비율, 주황 = 유사 사건 25~75%% 범위가 포함한 비율. 점선 = 실현값이 유사 사건과 같은 분포에서 나왔다면 기대되는 값(조합마다 유사 사건 수 n으로 (n−1)/(n+1), 사분위는 그 절반을 조합 평균). "
           "기준금리는 변화가 0인 달이 대부분이라 경계를 포함해 세면 포함률이 부풀어, 평균·점선에서 빼고 빈 점으로 따로 표시했다. %s는 크기가 없어 국면만으로 찾았다."
           % (K, "·".join(map(str, CH)), len(OM), "·".join(map(str, HM9)), "·".join(SH[t] for t in TY if not TT[t]["size"]) or "해당 유형 없음"))
    leg9 = [Line2D([], [], marker="o", color=BLUE, ls="", ms=5, label="최소~최대 범위"), Line2D([], [], marker="o", color=ORANGE, ls="", ms=5, label="25~75% 범위"),
            Line2D([], [], marker="D", color=INK, ls="", ms=5, mfc="#ffffff", label="유형 안 평균(마름모)"),
            Line2D([], [], marker="o", color=GRAY, ls="", ms=5, mfc="#ffffff", label="기준금리(평균에서 뺌)")]
    W = 11.4
    H = top_in(W, title, sub, 0.5) + 0.55 * len(TY) + 1.35
    fig = frame(W, H, title, sub, SRC_ALL, left=LW9, right=0.4, bottom=1.05, pad=0.5, wspace=0.1)
    fig.legend(handles=leg9, loc="lower right", bbox_to_anchor=(1 - 0.3 / W, 0.34 / H), ncol=len(leg9), frameon=False, fontsize=8,
               labelcolor=SEC, handlelength=1.6, columnspacing=1.2)   # 범례가 넓어 출처 줄과 겹친다. 한 줄 위에 둔다
    axs = fig.subplots(1, 2, sharey=True, sharex=True)
    for ax, CV, nm_, ex in zip(axs, (CVd, CVm), ("시장 일별", "경제주체 월간"), EXP):
        style(ax, "x")
        for i, t in enumerate(TY):
            for key, col, dy in (("cover", BLUE, -0.15), ("cover_iqr", ORANGE, 0.15)):
                v = [m[key] for o in CV[t] if o != BASE for m in CV[t][o].values() if m]
                ax.plot(v, [i + dy] * len(v), "o", color=col, ms=3.5, mew=0, alpha=0.55)
                ax.plot(mean(v), i + dy, "D", color=col, ms=6.5, mec="#ffffff", mew=0.8, zorder=4)
                vb = [m[key] for m in CV[t].get(BASE, {}).values() if m]
                if vb:
                    ax.plot(vb, [i + dy] * len(vb), "o", mfc="#ffffff", mec=GRAY, ms=3.5, mew=0.9)
        for b in ex:
            ax.axvline(b, color=SEC, ls="--", lw=0.9)
            ax.text(b, 1.01, "같은 분포라면 약 %s" % pct(b), transform=ax.get_xaxis_transform(), fontsize=7.5, color=INK, ha="center", va="bottom")
        ax.set_xlim(0, 1.02)
        ax.set_xlabel("유사 사건 범위의 실현값 포함률")
        ax.set_title(nm_, fontsize=9.5, color=INK, loc="left", pad=18)
    axs[0].set_yticks(range(len(TY)), [SH9[t] for t in TY], fontsize=9, color=INK)
    axs[0].set_ylim(len(TY) - 0.5, -0.6)
    axs[0].tick_params(axis="y", length=0)
    fig.savefig(out("09_coverage.png"))
    NUM["fig9"] = {"k": K, "excluded_from_means": BASE, "mean_cover_daily": md, "mean_cover_monthly": mm_, "mean_iqr_daily": qd_, "mean_iqr_monthly": qm_,
                   "expected_minmax_daily": ex_d, "expected_minmax_monthly": ex_m, "expected_iqr_daily": ex_d / 2, "expected_iqr_monthly": ex_m / 2,
                   "daily": {t: {o: {str(h): m and {k_: m.get(k_) for k_ in ("n", "cover", "cover_iqr", "cover_exp")} for h, m in d.items()} for o, d in CVd[t].items()} for t in TY},
                   "monthly": {t: {o: {str(h): m and {k_: m.get(k_) for k_ in ("n", "cover", "cover_iqr", "cover_exp")} for h, m in d.items()} for o, d in CVm[t].items()} for t in TY}}
    lap(9)

    # ================= 10. 경제주체 지표에서 유사 사건 평균 =================
    def pooled(o, h, kind):
        s_nn = s_0 = s_all = n = 0
        for t in TY:
            for x in cells_of(bt(t, "both", K, kind)["rows"], o, h):
                if x.get("nn_mean") is None or x.get("all_mean") is None:
                    continue
                s_nn += (x["actual"] - x["nn_mean"]) ** 2
                s_0 += x["actual"] ** 2
                s_all += (x["actual"] - x["all_mean"]) ** 2
                n += 1
        return {"n": n, "ratio_zero": s_nn / s_0 if n and s_0 else None, "ratio_all": s_nn / s_all if n and s_all else None}
    P10 = {o: {h: pooled(o, h, "monthly") for h in HM9} for o in OM}
    G10 = {o: {h: pooled(o, h, "quarterly") for h in HQ if h in (1, 2, 4)} for o in OQ}
    n10 = sum(1 for d in (P10, G10) for o in d for v in d[o].values() if v["ratio_zero"] is not None)
    na10 = sum(1 for d in (P10, G10) for o in d for v in d[o].values() if v["ratio_all"] is not None)
    lz = sum(1 for d in (P10, G10) for o in d for v in d[o].values() if v["ratio_zero"] is not None and v["ratio_zero"] < 1)
    la = sum(1 for d in (P10, G10) for o in d for v in d[o].values() if v["ratio_all"] is not None and v["ratio_all"] < 1)
    title = "유사 사건 평균의 MSE가 후보 전체 평균보다 작은(비율 1 미만) 조합은 %d개 가운데 %d개이고, 무변화 예측보다 작은 조합은 %d개 가운데 %d개다" % (na10, la, n10, lz)
    sub = ("검색 기준 크기+국면, 유사 사건 %d건, 유형 %d개를 합쳤다(유형별 제곱오차를 더해 비율을 냈다: 왼쪽 Σ(실현값 − 유사 사건 평균)² ÷ Σ실현값², 오른쪽 Σ(실현값 − 유사 사건 평균)² ÷ Σ(실현값 − 후보 전체 평균)²). "
           "왼쪽(무변화 예측과 비교)은 실질 GDP·소매판매·외환보유액처럼 추세가 있는 계열에서 추세만으로도 1 미만이 나올 수 있어, 유사 사건을 고른 효과는 오른쪽(후보 전체 평균과 비교)으로 읽는다. "
           "%s는 크기가 없어 국면만으로 찾은 유사 사건이다. 파랑(1 미만) = 유사 사건 평균이 낫다. 월간 지표 열 = 1·3·6·12개월, 맨 아래 실질 GDP는 분기 지표라 1·2·4분기를 3·6·12개월 열에 맞춰 놓았다. 계절 처리 = 전년 동기 변화를 뺀 값."
           % (K, len(TY), "·".join(SH[t] for t in TY if not TT[t]["size"]) or "없음"))
    W = 10.8
    H = top_in(W, title, sub, 0.9) + 4.6 + 0.5
    fig = frame(W, H, title, sub, src(TY), left=2.6, right=0.3, bottom=0.5, pad=0.9, wspace=0.12, hspace=0.3)
    axs = fig.subplots(2, 2, gridspec_kw={"height_ratios": [len(OM), 1]})
    rows_m = [OM[o]["label"] + (" (계절 처리)" if OM[o].get("seasonal") else "") for o in OM]
    for k_, key in enumerate(("ratio_zero", "ratio_all")):
        heat(axs[0][k_], [[P10[o][h][key] for h in HM9] for o in OM], ["%d개월" % h for h in HM9], 1.0, 0.3, rows=rows_m if k_ == 0 else None, fs=8)
        gq = [[None] + [G10[o][h][key] if h in G10[o] else None for h in (1, 2, 4)] for o in OQ]
        heat(axs[1][k_], gq, ["", "1분기", "2분기", "4분기"], 1.0, 0.3, rows=[OQ[o]["label"] for o in OQ] if k_ == 0 else None, fs=8)
        axs[0][k_].set_title("무변화 예측과 비교(비율)" if key == "ratio_zero" else "후보 전체 평균과 비교(비율)", fontsize=9.5, color=INK, loc="left", pad=22)
    fig.savefig(out("10_agents_backtest.png"))
    NUM["fig10"] = {"cells_vs_zero": n10, "cells_vs_all": na10, "lt1_vs_zero": lz, "lt1_vs_all": la,
                    "monthly": {o: {str(h): v for h, v in d.items()} for o, d in P10.items()}, "quarterly": {o: {str(h): v for h, v in d.items()} for o, d in G10.items()}}
    lap(10)

    # ================= 그림에 없는 것: k 민감도 =================
    KSN = {}
    for t in TY:
        KSN[t] = {}
        for k in (3, 5, 10, 20):
            rows = bt(t, "both", k, "daily")["rows"]
            ms = [echo.metrics(rows, o, h) for o in MK for h in CH]
            KSN[t][str(k)] = {"cells": sum(1 for m in ms if m), "ratio_zero": mean([m["ratio_zero"] for m in ms if m]), "rank": mean([m["rank"] for m in ms if m])}
    NUM["k_sens"] = KSN
    lap("k 민감도")

    with open(os.path.join(HERE, "numbers.json"), "w") as f:
        json.dump(rd(NUM), f, ensure_ascii=False, indent=1)
    print("전체 %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
