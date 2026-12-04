"""미국 통화정책 서프라이즈(JK pc1) 일별 사건 연구 분석용 그림 10장과 numbers.json.

실행(저장소 루트에서, 프로젝트 환경은 건드리지 않는다):
  uv run --no-project --with matplotlib --with pandas --with statsmodels python -B analysis/01_us_mp_shock/charts.py \
      [--jk-dir JK_CSV가_있는_폴더]
--jk-dir이 없으면 eventdata.JKFED_URL·JKFED_SRC_URL에서 두 CSV를 내려받는다.

숫자는 kedt.events의 함수(load·review·apply·select·changes·regress·study)로 계산해 모형 산출물(data/models/current)와 같다.
DB와 산출물은 읽기만 한다. 주 표본 재계산이 산출물과 1e-6 안에서 같지 않거나 κ가 DB와 다르면 비정상 종료한다.
"""
import argparse
import csv
import datetime
import io
import json
import logging
import os
import sqlite3
import sys
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import matplotlib
logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from kedt import events as ev
from kedt.eventdata import FROM, JKFED_SRC_URL, JKFED_URL, fetch, jk_fed_rows, parse_jk_kappa
from kedt.ingest import asof
from kedt.series import SERIES

# 색: 새 계열·주 결과 = 파랑, 이전 계열 = 주황, 맥락 = 회색 (dataviz 팔레트, 라이트 모드)
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#8c8c8c"
INK, SEC, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
MID, RED = "#efefef", "#ec4647"   # 발산 팔레트: 파랑 ↔ 빨강, 중간 회색
DPI = 200
OLD_END = "2023-12-13"
JK = "자료: Jarociński–Karadi 연준 충격(CC BY 4.0)"
SRC = JK + ", 한국은행 ECOS"                         # 연준 충격 + 한국 결과 변수
SRC_OLD = JK + ", Bauer–Swanson (2023), 한국은행 ECOS"  # 이전 계열도 쓰는 그림
OUT_NAME = {"kr_fx_d": "원/달러 환율 (%)", "kr_rate3_d": "국고채 3년 (%p)",
            "kr_rate10_d": "국고채 10년 (%p)", "kr_kospi_d": "KOSPI (%)"}
OUT_UNIT = {"kr_fx_d": "%", "kr_rate3_d": "%p", "kr_rate10_d": "%p", "kr_kospi_d": "%"}
OUTS = ev.OUTCOMES

plt.rcParams.update({"font.family": ["Apple SD Gothic Neo", "Malgun Gothic", "NanumGothic", "Noto Sans CJK KR", "sans-serif"],
                     "axes.unicode_minus": False, "figure.facecolor": "#ffffff", "axes.facecolor": "#ffffff",
                     "savefig.facecolor": "#ffffff", "text.color": INK, "axes.labelcolor": SEC,
                     "xtick.color": SEC, "ytick.color": SEC, "xtick.labelsize": 8, "ytick.labelsize": 8,
                     "axes.labelsize": 8.5})


def frame(W, H, title, sub, src, legend=None, left=0.7, right=0.3, bottom=0.8, pad=0.3, **kw):
    """공통 틀: 제목(결론), 부제(무엇을·단위·표본), 하단 출처, 선택 범례. 제목·부제 줄 수에 맞춰 위쪽 여백을 정한다."""
    fig = plt.figure(figsize=(W, H), dpi=DPI)
    t = textwrap.wrap(title, int((W - 0.7) / 0.185))
    s = textwrap.wrap(sub, int((W - 0.7) / 0.12))
    top = 0.2 + 0.27 * len(t) + 0.06 + 0.17 * len(s) + pad
    fig.text(0.35 / W, 1 - 0.2 / H, "\n".join(t), fontsize=12.5, fontweight="bold", va="top", color=INK, linespacing=1.25)
    fig.text(0.35 / W, 1 - (0.2 + 0.27 * len(t) + 0.06) / H, "\n".join(s), fontsize=8.3, va="top", color=SEC, linespacing=1.3)
    fig.text(0.35 / W, 0.14 / H, src, fontsize=7, va="bottom", color=SEC)
    if legend:
        fig.legend(handles=legend, loc="lower right", bbox_to_anchor=(1 - 0.3 / W, 0.1 / H), ncol=len(legend),
                   frameon=False, fontsize=8, labelcolor=SEC, handlelength=1.6, columnspacing=1.2)
    fig.subplots_adjust(left=left / W, right=1 - right / W, top=1 - top / H, bottom=bottom / H, **kw)
    return fig


def style(ax, grid="y"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(AXIS)
        ax.spines[s].set_linewidth(0.8)
    ax.tick_params(length=2.5, color=AXIS)
    ax.set_axisbelow(True)
    if grid:
        ax.grid(axis=grid if grid != "both" else "both", color=GRID, linewidth=0.8)
    return ax


def sg(v, d=2):
    return ("%+." + str(d) + "f") % v


def r4(x):
    if isinstance(x, dict):
        return {k: r4(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [r4(v) for v in x]
    return round(float(x), 4) if isinstance(x, (float, np.floating)) else x


def jk_texts(jk_dir):
    if jk_dir:
        rd = lambda f: open(os.path.join(jk_dir, f), "rb").read().decode("utf-8-sig")
        return rd("shocks_fed_jk_t.csv"), rd("fomc_surprises_jk.csv")
    return fetch(JKFED_URL).decode("utf-8-sig"), fetch(JKFED_SRC_URL).decode("utf-8-sig")


def fit_est(raw, ex, c, days_vals, series_id, start):
    """사건 {날짜: 크기}에 study를 돌려 {시리즈: {mean, se, n(k=1)}} (k = 1)."""
    _, out = ev.study(dict(raw, _tmp=days_vals), ex, c, "_tmp", "size", "next_day", start)
    return {o: {"mean": out[o]["mean"][0], "se": out[o]["se"][0], "n": out[o]["n"][0]} for o in OUTS}


def forest(fig, rows, outs_ci, ylabels, colors, bold=()):
    """rows: 행마다 {시리즈: (mean, se)}. 4개 결과를 나란히, 행 라벨은 맨 왼쪽 패널에만. 점 + 굵은 68% + 가는 90%."""
    axs = fig.subplots(1, 4, sharey=True)
    for ax, o in zip(axs, OUTS):
        style(ax, "x")
        for i, r in enumerate(rows):
            m, e = r[o]
            ax.plot([m - 1.645 * e, m + 1.645 * e], [i, i], color=colors[i], lw=1.4, solid_capstyle="round", zorder=3)
            ax.plot([m - e, m + e], [i, i], color=colors[i], lw=4.2, solid_capstyle="round", zorder=3)
            ax.plot([m], [i], "o", color="#ffffff", ms=3.4, zorder=4)
        ax.axvline(0, color=AXIS, lw=1, zorder=1)
        ax.set_title(OUT_NAME[o], fontsize=9, color=INK, loc="left", pad=8)
        ax.set_ylim(len(rows) - 0.4, -0.6)
        ax.spines["left"].set_visible(False)
        ax.tick_params(axis="y", length=0)
        ax.locator_params(axis="x", nbins=4)
    axs[0].set_yticks(range(len(rows)), ylabels)
    for lab, i in zip(axs[0].get_yticklabels(), range(len(rows))):
        lab.set_color(INK)
        lab.set_fontsize(8.3)
        lab.set_fontweight("bold" if i in bold else "normal")
    return axs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jk-dir")
    a = ap.parse_args()
    fig_dir = os.path.join(HERE, "figures")
    os.makedirs(fig_dir, exist_ok=True)

    # ---- 자료: 아티팩트, DB(읽기 전용), 사건 계열 ----
    mid = open(os.path.join(ROOT, "data", "models", "current")).read().strip()
    art = json.load(open(os.path.join(ROOT, "data", "models", mid + ".json")))
    spec, ex = art["spec"], art["spec"]["instrument_exclude"]
    studies = art["event_studies"]["types"]
    con = sqlite3.connect("file:%s?mode=ro" % os.path.join(ROOT, "data", "kedt.sqlite"), uri=True)
    daily = ev.load(con, art["data_asof"])
    raw, info = ev.apply(daily, ev.review(con))
    kappa = ev.latest(daily)
    c = spec["shock_size"] / kappa
    start = ev.TYPES["us_mp"][4]
    new = raw[ev.INSTRUMENT]
    main_ev = ev.select(new, start, ex)
    days, z = list(main_ev), np.array(list(main_ev.values()))
    sm, main = ev.study(raw, ex, c)
    num = {"artifact": {"id": mid, "data_asof": art["data_asof"]}}

    # 아티팩트와 같은지 확인
    am = studies["us_mp"]["main"]
    for o in OUTS:
        for key in ("mean", "se", "lo68", "hi68", "lo90", "hi90"):
            assert np.allclose(main[o][key], am[o][key], atol=1e-6, rtol=0), (o, key, main[o][key], am[o][key])
        assert main[o]["n"] == am[o]["n"], o
    assert sm["n"] == studies["us_mp"]["n_events"]["main"] == len(days)

    # ---- κ: JK 두 파일에서 다시 재서 DB와 맞춘다 ----
    shocks_txt, src_txt = jk_texts(a.jk_dir)
    kap, n_k, r2_k = parse_jk_kappa(shocks_txt, src_txt)
    k_file = list(kap.values())[0]
    assert abs(k_file - kappa) < 1e-6, (k_file, kappa)
    srows = jk_fed_rows(shocks_txt, "pc1")
    tf = {r["start"][:16]: float(r["TFUT02"]) for r in csv.DictReader(io.StringIO(src_txt)) if r["TFUT02"] != ""}
    pairs = [(float(r["pc1"]), tf[r["start"]]) for r in srows
             if r["pc1"] != "" and r["start"] >= FROM and r["start"] in tf]
    assert len(pairs) == n_k
    kx, ky = (np.array(v) for v in zip(*pairs))
    num["kappa"] = {"slope": k_file, "r2": r2_k, "n": n_k, "se_hc1": ev.regress(ky, kx)[1]}
    times = [r["start"] for r in srows if r["start"][:10] >= FROM]
    hrs = np.array([int(t[11:13]) + int(t[14:16]) / 60 for t in times])
    early = times[int(np.argmin(hrs))]
    num["announce_time"] = {"n": len(times), "earliest": early[11:] + " (%s)" % early[:10],
                            "latest": times[int(np.argmax(hrs))][11:] + " (%s)" % times[int(np.argmax(hrs))][:10]}

    # ---- 그림 1: 서프라이즈 시계열 ----
    bp = lambda v: np.asarray(v) * kappa * 100
    all_d = sorted(new)
    dd = [datetime.date.fromisoformat(d) for d in all_d]
    y = bp([new[d] for d in all_d])
    n_new = sum(d > OLD_END for d in days)
    fig = frame(8, 4.5, "새 계열로 2024~2026년 발표 %d건이 늘었다" % n_new,
                "발표일별 서프라이즈(JK pc1)를 2년물 금리 bp로 환산한 값. %s~%s, 발표일 %d개(주 표본 %d개)." % (
                    all_d[0], all_d[-1], len(all_d), len(days)), JK, pad=0.08)
    ax = style(fig.add_subplot(111))
    ax.vlines(dd, 0, y, color=BLUE, lw=0.9)
    ax.set_ylim(y.min() * 1.08, y.max() * 1.45)
    for lo, hi, lab in ((datetime.date(2008, 7, 1), datetime.date(2009, 6, 30), "주 표본에서\n뺀 구간"),
                        (datetime.date(2020, 3, 1), datetime.date(2020, 12, 31), "주 표본에서\n뺀 구간")):
        ax.axvspan(lo, hi, color=GRAY, alpha=0.18, lw=0)
        ax.text(lo + (hi - lo) / 2, ax.get_ylim()[1] * 0.97, lab, ha="center", va="top", fontsize=7.5, color=SEC)
    od = datetime.date.fromisoformat(OLD_END)
    ax.axvline(od, color=SEC, lw=1, ls=(0, (4, 3)))
    ax.text(od + datetime.timedelta(days=70), ax.get_ylim()[1] * 0.97, "이전 계열은\n2023-12까지", ha="left", va="top",
            fontsize=7.5, color=SEC)
    ax.axhline(0, color=AXIS, lw=0.8)
    ax.set_xlim(datetime.date(1999, 10, 1), datetime.date(2027, 9, 1))
    ax.xaxis.set_major_locator(mdates.YearLocator(4, month=1))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.set_ylabel("서프라이즈 (2년물 bp 환산)")
    fig.savefig(os.path.join(fig_dir, "01_surprise_series.png"))
    num["series"] = {"n_dates": len(all_d), "first": all_d[0], "last": all_d[-1], "n_main": len(days), "n_after_old_end": n_new}

    # ---- 그림 2: 이전 계열 대 새 계열 ----
    gone = set(info["us_mp"]["excluded"])
    old = {d: x for d, x in raw["us_mps_fomc"].items() if d not in gone}
    both = sorted(d for d in old if d in new)
    ox, ny = np.array([old[d] for d in both]), np.array([new[d] for d in both])
    corr, slope = float(np.corrcoef(ox, ny)[0, 1]), float(np.polyfit(ox, ny, 1)[0])
    mm = [i for i, d in enumerate(both) if d in main_ev]
    num["old_vs_new"] = {"n": len(both), "corr": corr, "slope": slope, "n_main": len(mm), "corr_main": float(np.corrcoef(ox[mm], ny[mm])[0, 1])}
    fig = frame(8, 4.5, "두 계열은 같은 발표에서 거의 같이 움직인다",
                "같은 발표일의 이전 계열(가로)과 새 계열(세로), 원 단위(%%p). 두 계열이 모두 있는 %d개 발표, 상관계수 %.2f(주 표본 %d건만 %.2f)." % (
                    len(both), corr, len(mm), num["old_vs_new"]["corr_main"]), JK + ", Bauer–Swanson (2023)", left=0.75)
    ax = style(fig.add_subplot(111), "both")
    ax.scatter(ox, ny, s=14, color=BLUE, alpha=0.5, lw=0)
    xs = np.array([ox.min(), ox.max()])
    b0 = ny.mean() - slope * ox.mean()
    ax.plot(xs, b0 + slope * xs, color=INK, lw=1.4)
    ax.axhline(0, color=AXIS, lw=0.8)
    ax.axvline(0, color=AXIS, lw=0.8)
    ax.set_xlabel("이전 계열 Bauer–Swanson (%p)")
    ax.set_ylabel("새 계열 JK pc1 (%p)")
    ax.text(0.03, 0.96, "기울기 %.2f\n상관계수 %.2f (n = %d)" % (slope, corr, len(both)), transform=ax.transAxes, va="top", fontsize=8.5)
    fig.savefig(os.path.join(fig_dir, "02_old_vs_new.png"))

    # ---- 그림 3: κ ----
    b0 = ky.mean() - k_file * kx.mean()
    fig = frame(8, 4.5, "서프라이즈 1단위는 2년물 %.2f%%p에 해당한다 (환산 배수 κ)" % k_file,
                "발표 30분 창의 2년물 금리 변화(세로, %%p)를 서프라이즈 pc1(가로)에 회귀. %s년 이후 발표 %d개, 기울기 %.3f, R² %.3f." % (
                    FROM[:4], n_k, k_file, r2_k), JK, left=0.75)
    ax = style(fig.add_subplot(111), "both")
    ax.scatter(kx, ky, s=14, color=BLUE, alpha=0.5, lw=0)
    xs = np.array([kx.min(), kx.max()])
    ax.plot(xs, b0 + k_file * xs, color=INK, lw=1.4)
    ax.axhline(0, color=AXIS, lw=0.8)
    ax.axvline(0, color=AXIS, lw=0.8)
    ax.set_xlabel("서프라이즈 pc1")
    ax.set_ylabel("30분 창 2년물 금리 변화 (%p)")
    ax.text(0.03, 0.96, "κ = %.3f\nR² = %.3f (n = %d)" % (k_file, r2_k, n_k), transform=ax.transAxes, va="top", fontsize=8.5)
    fig.savefig(os.path.join(fig_dir, "03_kappa.png"))

    # ---- 그림 4: 발표 시각 ----
    fig = frame(8, 4.5, "모든 발표가 미 동부 02:30 이후에 나왔다",
                "발표 시각(미 동부)별 발표 수, 30분 구간. %s년 이후 발표 %d건, 가장 이른 시각 %s." % (FROM[:4], len(times), num["announce_time"]["earliest"]),
                JK, left=0.65)
    ax = style(fig.add_subplot(111))
    ax.hist(hrs, bins=np.arange(0, 24.5, 0.5), color=BLUE, rwidth=0.92)
    ax.axvline(2.5, color=SEC, lw=1.2)
    ax.text(2.8, ax.get_ylim()[1] * 0.95, "한국 종가 이후 경계 (02:30)", fontsize=8, color=SEC, va="top")
    ax.set_xlim(0, 24)
    ax.set_xticks(range(0, 25, 3), ["%02d:00" % h for h in range(0, 25, 3)])
    ax.set_ylabel("발표 수 (건)")
    ax.set_xlabel("미 동부 시각")
    fig.savefig(os.path.join(fig_dir, "04_announce_time.png"))

    # ---- 그림 5: 사건별 산점도 (k = 1) ----
    fig = frame(8, 6.4, "긴축 서프라이즈 다음 날 평균적으로 원화는 약해지고 금리는 오르고 주가는 내린다",
                "주 표본 %d건. 서프라이즈(2년물 bp 환산, 가로)와 다음 영업일 변화(세로), 회귀선과 2년물 +25bp당 반응(모형 산출물 값)." % len(days),
                SRC, left=0.75, right=0.35, hspace=0.38, wspace=0.28)
    axs = fig.subplots(2, 2, sharex=True).ravel()
    xb = bp(z)
    for ax, o in zip(axs, OUTS):
        style(ax, "both")
        yv = ev.changes(raw[o], SERIES[o][2], days, 1)
        ok = ~np.isnan(yv)
        slope_o = ev.regress(yv, z)[0] / (kappa * 100)       # 단위: 변화 / bp
        ax.scatter(xb[ok], yv[ok], s=11, color=BLUE, alpha=0.4, lw=0)
        ex_ = np.array([xb.min(), xb.max()])
        icpt = yv[ok].mean() - slope_o * xb[ok].mean()
        ax.plot(ex_, icpt + slope_o * ex_, color=INK, lw=1.5)
        ax.axhline(0, color=AXIS, lw=0.8)
        ax.axvline(0, color=AXIS, lw=0.8)
        ax.set_title(OUT_NAME[o], fontsize=9.5, color=INK, loc="left", pad=6)
        ax.text(0.03, 0.95, "+25bp당 %s%s" % (sg(am[o]["mean"][0]), OUT_UNIT[o]), transform=ax.transAxes, va="top", fontsize=9,
                fontweight="bold", bbox=dict(fc="#ffffff", ec="none", alpha=0.85, pad=1.5))
        assert abs(slope_o * 25 - am[o]["mean"][0]) < 1e-3
    for ax in axs[2:]:
        ax.set_xlabel("서프라이즈 (2년물 bp 환산)")
    fig.savefig(os.path.join(fig_dir, "05_event_scatter.png"))

    # ---- 그림 6: 지평별 반응 ----
    hz = ev.HORIZONS
    leg = [Line2D([], [], color=BLUE, marker="o", ms=4, lw=1.8, label="점추정"),
           Patch(fc=BLUE, alpha=0.35, label="68% 구간"), Patch(fc=BLUE, alpha=0.15, label="90% 구간")]
    fig = frame(8, 6.4, "환율·KOSPI 반응은 20영업일까지 0과 구별되고, 금리 반응은 길어야 2영업일까지 구별된다",
                "2년물 +25bp당 반응, 발표 후 k영업일 누적. 주 표본 %d건, 표준오차 기준 구간." % len(days),
                SRC, legend=leg, left=0.75, right=0.35, hspace=0.38, wspace=0.28)
    axs = fig.subplots(2, 2).ravel()
    for ax, o in zip(axs, OUTS):
        style(ax, "y")
        m = am[o]
        ax.fill_between(hz, m["lo90"], m["hi90"], color=BLUE, alpha=0.15, lw=0)
        ax.fill_between(hz, m["lo68"], m["hi68"], color=BLUE, alpha=0.30, lw=0)
        ax.plot(hz, m["mean"], color=BLUE, lw=2, marker="o", ms=4.5, mec="#ffffff", mew=1.2)
        ax.axhline(0, color=SEC, lw=0.9)
        ax.set_xticks(hz)
        ax.set_title(OUT_NAME[o], fontsize=9.5, color=INK, loc="left", pad=6)
        ax.set_xlabel("영업일")
    fig.savefig(os.path.join(fig_dir, "06_horizons.png"))

    # ---- 그림 7: 계열·성분 비교 ----
    var = {v["id"]: v for v in studies["us_mp"]["variants"]}
    rows7 = [(am, "주 결과 (새 계열, %d건)" % sm["n"], BLUE),
             (var["bs"]["main"], "이전 계열 Bauer–Swanson (%d건)" % var["bs"]["n_events"], ORANGE),
             (var["pure"]["main"], "순수 통화정책 성분 (%d건)" % var["pure"]["n_events"], GRAY),
             (var["info"]["main"], "정보 효과 성분 (%d건)" % var["info"]["n_events"], GRAY)]
    fig7 = lambda W, H, t, s, rows, lab, col, **kw: forest(frame(W, H, t, s, SRC_OLD, legend=LEG, left=2.45, right=0.25, bottom=0.8, wspace=0.14), rows, None, lab, col, **kw)
    LEG = [Line2D([], [], color=SEC, lw=4.2, solid_capstyle="round", label="68% 구간"),
           Line2D([], [], color=SEC, lw=1.4, label="90% 구간")]
    axs = fig7(10, 4.0, "이전 계열로도 부호와 크기가 비슷하고, 반응은 순수 통화정책 성분에서 뚜렷하다",
               "2년물 +25bp당 다음 영업일 반응의 추정치(흰 점)와 구간. 주 표본: 2008-07~2009-06, 2020-03~2020-12 제외.",
               [{o: (r[o]["mean"][0], r[o]["se"][0]) for o in OUTS} for r, _, _ in rows7], [l for _, l, _ in rows7],
               [col for _, _, col in rows7], bold=(0,))
    axs[0].figure.savefig(os.path.join(fig_dir, "07_variants.png"), dpi=160)
    num["main"] = {o: {k: am[o][k] for k in ("mean", "se", "lo90", "hi90", "n")} for o in OUTS}
    num["variants"] = {"main": {"n_events": sm["n"]}, **{v["id"]: {"n_events": v["n_events"], **{
        o: {k: v["main"][o][k][0] for k in ("mean", "se", "lo90", "hi90")} for o in OUTS}} for v in studies["us_mp"]["variants"]}}

    # ---- 그림 8: 표본 나누기 ----
    old_main = ev.select(old, start, ex)
    same = {d: old_main[d] for d in old_main if d in new}
    k_old = ev.latest(daily, "us_mps_kappa")
    new_same = {d: new[d] for d in same}
    new22 = {d: x for d, x in main_ev.items() if d > OLD_END}
    split = [("이전 계열, %d건 (~2023-12)" % len(old_main), fit_est(raw, ex, spec["shock_size"] / k_old, old_main, "x", start), ORANGE, len(old_main)),
             ("새 계열, 같은 %d일" % len(same), fit_est(raw, ex, c, new_same, "x", start), BLUE, len(same)),
             ("새 계열, %d건 (주 결과)" % len(main_ev), fit_est(raw, ex, c, main_ev, "x", start), BLUE, len(main_ev)),
             ("%d년 이후 %d건만" % (int(OLD_END[:4]) + 1, len(new22)), fit_est(raw, ex, c, new22, "x", start), BLUE, len(new22))]
    bsm = var["bs"]["main"]
    assert len(old_main) == var["bs"]["n_events"]
    for o in OUTS:
        assert abs(split[0][1][o]["mean"] - bsm[o]["mean"][0]) < 1e-6 and abs(split[0][1][o]["se"] - bsm[o]["se"][0]) < 1e-6
    extra = sorted(d for d in main_ev if d <= OLD_END and d not in old_main)   # 새 계열 주 표본에만 있는 이전 날짜
    assert len(same) + len(extra) + len(new22) == len(main_ev), (len(same), len(extra), len(new22), len(main_ev))
    assert all(abs(split[2][1][o]["mean"] - am[o]["mean"][0]) < 1e-6 for o in OUTS)
    title8 = "같은 발표일에서 계열만 바꾸면 KOSPI 반응이 커지고 나머지는 거의 같다"
    axs = fig7(10, 4.0, title8, "2년물 +25bp당 다음 영업일 반응의 추정치(흰 점)와 구간. 이전 계열은 이전 계열의 κ, 새 계열은 새 κ로 환산. %d건 = 같은 %d일 + 이전 계열에 없던 %d건 + %d년 이후 %d건." % (
                   len(main_ev), len(same), len(extra), int(OLD_END[:4]) + 1, len(new22)),
               [{o: (s[1][o]["mean"], s[1][o]["se"]) for o in OUTS} for s in split], [s[0] for s in split],
               [s[2] for s in split], bold=(2,))
    axs[0].figure.savefig(os.path.join(fig_dir, "08_sample_split.png"), dpi=160)
    num["sample_split"] = {s[0]: {o: s[1][o] for o in OUTS} for s in split}
    num["sample_split_note"] = {"kappa_old": k_old, "kappa_new": kappa, "same_days_in_old_not_in_new": sorted(set(old_main) - set(new)), "in_new_main_not_in_old": extra}

    # ---- 그림 9: 하나씩 빼기 ----
    fig = frame(8, 6.4, "발표 하나를 빼도 부호와 크기가 유지된다",
                "주 표본 %d건에서 한 건씩 빼고 다시 추정한 다음 영업일 반응 %d개의 분포(2년물 +25bp당). 세로선 = 전체 표본 추정치." % (len(days), len(days)),
                SRC, left=0.75, right=0.35, hspace=0.4, wspace=0.28)
    axs = fig.subplots(2, 2).ravel()
    num["leave_one_out"] = {}
    for ax, o in zip(axs, OUTS):
        style(ax, "y")
        yv = ev.changes(raw[o], SERIES[o][2], days, 1)
        est = np.array([ev.regress(np.delete(yv, i), np.delete(z, i))[0] * c for i in range(len(days))])
        full, lo, hi = am[o]["mean"][0], est.min(), est.max()
        assert abs(full - ev.regress(yv, z)[0] * c) < 1e-6
        assert np.all(np.sign(est) == np.sign(full))
        num["leave_one_out"][o] = {"full": full, "min": lo, "max": hi, "min_date": days[int(est.argmin())],
                                   "max_date": days[int(est.argmax())], "n": len(est)}
        cnt, _, _ = ax.hist(est, bins=20, color=BLUE, rwidth=0.9)
        ax.set_ylim(0, cnt.max() / 0.55)
        pad = (hi - lo) * 0.45
        ax.set_xlim(lo - pad, hi + pad)
        ax.axvline(full, color=INK, lw=1.3)
        yt = ax.get_ylim()[1]
        ax.text(full, yt * 0.70, "전체 %s" % sg(full, 3), ha="center", va="bottom", fontsize=8, color=INK,
                bbox=dict(fc="#ffffff", ec="none", alpha=0.85, pad=1))
        ax.text(0.02, 0.98, "최소 %s\n(%s 제외)" % (sg(lo, 3), days[int(est.argmin())]), transform=ax.transAxes, va="top", ha="left",
                fontsize=8, color=SEC)
        ax.text(0.98, 0.98, "최대 %s\n(%s 제외)" % (sg(hi, 3), days[int(est.argmax())]), transform=ax.transAxes, va="top", ha="right",
                fontsize=8, color=SEC)
        ax.plot([lo, hi], [0, 0], "|", color=INK, ms=7, clip_on=False)
        ax.set_title(OUT_NAME[o], fontsize=9.5, color=INK, loc="left", pad=6)
        ax.set_xlabel("+25bp당 반응 (%s)" % OUT_UNIT[o])
        ax.set_ylabel("건수")
    fig.savefig(os.path.join(fig_dir, "09_leave_one_out.png"))

    # ---- 그림 10: 유형별 t통계량 ----
    types = [(t, v) for t, v in studies.items()]
    num["types_tstat"] = {}
    skipped = [t for t, v in types if not v["available"]]
    types = [(t, v) for t, v in types if v["available"]]
    T = np.array([[v["main"][o]["mean"][0] / v["main"][o]["se"][0] for o in OUTS] for _, v in types])
    for (t, v), row in zip(types, T):
        num["types_tstat"][t] = {"label": v["label"], "n_events": v["n_events"]["main"],
                                 **{o: {"mean": v["main"][o]["mean"][0], "se": v["main"][o]["se"][0], "t": tt}
                                    for o, tt in zip(OUTS, row)}}
    num["types_tstat_skipped"] = skipped
    cm = LinearSegmentedColormap.from_list("div", [BLUE, "#9dc8f7", MID, "#f7a6a6", RED])
    lim = 6.0
    fig = frame(8, 4.8, "네 변수 모두에서 0과 구별되는 사건 유형은 미국 통화정책뿐이다",
                "첫 영업일 창(k = 1) 반응의 t통계량(추정치 ÷ 표준오차). 굵은 글씨와 *는 |t| ≥ 1.645(90% 수준). 주 표본.",
                "자료: K-EDT 모형 산출물 %s. 유형별 원자료 출처는 산출물에 있다" % mid, left=2.55, right=0.3, bottom=1.0)
    ax = fig.add_subplot(111)
    im = ax.imshow(np.clip(T, -lim, lim), cmap=cm, vmin=-lim, vmax=lim, aspect="auto")
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_xticks(range(4), [OUT_NAME[o].split(" (")[0] for o in OUTS], fontsize=8.5, color=INK)
    ax.xaxis.tick_top()
    ax.set_yticks(range(len(types)), ["\n".join(textwrap.wrap(v["label"], 15)) for _, v in types], fontsize=8.3, color=INK)
    ax.tick_params(length=0)
    ax.set_xticks(np.arange(-0.5, 4, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(types), 1), minor=True)
    ax.grid(which="minor", color="#ffffff", lw=2.5)
    ax.tick_params(which="minor", length=0)
    lum = lambda h: [(v / 255 / 12.92 if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4) for v in bytes.fromhex(h[1:])]
    for i in range(len(types)):
        for j in range(4):
            t = T[i, j]
            rgb = cm((np.clip(t, -lim, lim) + lim) / (2 * lim))[:3]
            L = 0.2126 * rgb[0] ** 2.2 + 0.7152 * rgb[1] ** 2.2 + 0.0722 * rgb[2] ** 2.2
            col = "#ffffff" if (L + 0.05) < 0.18 else INK        # 어두운 칸만 흰 글씨(INK와 흰색 중 대비가 큰 쪽)
            ax.text(j, i, "%.1f%s" % (t + 0.0 if round(t, 1) else 0.0, "*" if abs(t) >= 1.645 else ""), ha="center", va="center", fontsize=9.5,
                    fontweight="bold" if abs(t) >= 1.645 else "normal", color=col)
    cax = fig.add_axes([0.45, 0.17 / 4.8 * 1 + 0.12, 0.3, 0.02])
    cb = fig.colorbar(im, cax=cax, orientation="horizontal", ticks=[-6, -3, 0, 3, 6])
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=7.5, length=2)
    cb.set_label("t통계량 (±6 이상은 같은 색)", fontsize=7.5, color=SEC)
    fig.savefig(os.path.join(fig_dir, "10_types_tstat.png"))
    num["types_tstat_n_sig"] = {t: int((abs(row) >= 1.645).sum()) for (t, _), row in zip(types, T)}

    with open(os.path.join(HERE, "numbers.json"), "w", encoding="utf-8") as f:
        json.dump(r4(num), f, ensure_ascii=False, indent=1)
    print("완료:", fig_dir)
    for k in ("kappa", "old_vs_new", "announce_time", "series"):
        print(k, r4(num[k]))
    for k, v in num["sample_split"].items():
        print(k, {o: (round(x["mean"], 3), round(x["se"], 3), x["n"]) for o, x in v.items()})
    print("loo", r4(num["leave_one_out"]))
    print("t", {t: [round(x, 2) for x in row] for (t, _), row in zip(types, T)}, "skipped", skipped)


if __name__ == "__main__":
    main()
