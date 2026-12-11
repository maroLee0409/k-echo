"""미국 통화정책 서프라이즈가 한국 가계·기업·정부·국가 간 지표 12개에 미치는 반응: 분석용 그림 10장과 numbers.json.

실행(저장소 루트에서, 프로젝트 환경은 건드리지 않는다):
  uv run --no-project --with matplotlib --with pandas --with statsmodels python -B analysis/02_agent_outcomes/charts.py \
      [--artifact 모형산출물_id]
기본은 data/models/current. 숫자는 kecho.events의 함수(load·review·apply·select·changes·regress·study)로 계산한다.
DB와 산출물은 읽기만 한다. 미국 통화정책(us_mp) 주 표본 재계산(12개 결과 × 5개 지평의 mean·se·n)이
산출물과 1e-6 안에서 같지 않으면 비정상 종료한다.
"""
import argparse
import json
import os
import sys
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from common import AXIS, BLUE, GRAY, GRID, INK, MID, RED, SEC, SRC, frame, open_data, r4, sg, style
import datetime
import matplotlib.dates as mdates
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from matplotlib.ticker import FormatStrFormatter, MultipleLocator

from kecho import events as ev

OUTS = ev.OUTCOMES
HZ = ev.HORIZONS
SHORT = {"kr_cd_d": "CD", "kr_corp_aa_d": "회사채 AA-", "kr_spread_aa_d": "스프레드 AA-", "kr_spread_bbb_d": "스프레드 BBB-",
         "kr_kospi_d": "KOSPI", "kr_kosdaq_d": "KOSDAQ", "kr_rate3_d": "국고채 3년", "kr_rate10_d": "국고채 10년",
         "kr_fx_d": "원/달러", "kr_fx_jpy_d": "원/100엔", "kr_fx_cny_d": "원/위안", "kr_fflow_d": "외국인 순매수"}
CRIT = 1.645
NAME = {"kr_cd_d": "CD 91일 금리", "kr_corp_aa_d": "회사채 AA- 3년 금리", "kr_spread_aa_d": "신용 스프레드 AA-", "kr_spread_bbb_d": "신용 스프레드 BBB-",
        "kr_kospi_d": "KOSPI", "kr_kosdaq_d": "KOSDAQ", "kr_rate3_d": "국고채 3년 금리", "kr_rate10_d": "국고채 10년 금리",
        "kr_fx_d": "원/달러 환율", "kr_fx_jpy_d": "원/100엔 환율", "kr_fx_cny_d": "원/위안 환율", "kr_fflow_d": "외국인 순매수(시가총액 대비)"}
cm = LinearSegmentedColormap.from_list("div", [BLUE, "#9dc8f7", MID, "#f7a6a6", RED])
LIM = 6.0
LEG = [Line2D([], [], color=BLUE, marker="o", ms=4, lw=1.8, label="점추정"),
       Patch(fc=BLUE, alpha=0.35, label="68% 구간"), Patch(fc=BLUE, alpha=0.15, label="90% 구간")]


def tstat(m, k=0):
    return m["mean"][k] / m["se"][k]


def sig(m, k):
    return abs(tstat(m, k)) >= CRIT


def cell_text(ax, x, y, t, fs=8.5):
    """t 값을 칸 중앙에. 어두운 칸만 흰 글씨, |t| ≥ 1.645면 굵게 + *."""
    rgb = cm((np.clip(t, -LIM, LIM) + LIM) / (2 * LIM))[:3]
    L = 0.2126 * rgb[0] ** 2.2 + 0.7152 * rgb[1] ** 2.2 + 0.0722 * rgb[2] ** 2.2
    s = abs(t) >= CRIT
    ax.text(x, y, "%.1f%s" % (t + 0.0 if round(t, 1) else 0.0, "*" if s else ""), ha="center", va="center", fontsize=fs,
            fontweight="bold" if s else "normal", color="#ffffff" if (L + 0.05) < 0.18 else INK)


def colorbar(fig, rect):
    im = matplotlib_im(cm)
    cax = fig.add_axes(rect)
    cb = fig.colorbar(im, cax=cax, orientation="horizontal", ticks=[-6, -3, 0, 3, 6])
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=7.5, length=2)
    cb.set_label("t통계량 (±6 이상은 같은 색)", fontsize=7.5, color=SEC)


def matplotlib_im(cmap):
    import matplotlib.cm as mcm
    from matplotlib.colors import Normalize
    return mcm.ScalarMappable(Normalize(-LIM, LIM), cmap)


def layout(groups, step=1.0, gap=0.35):
    """묶음별 항목 수 리스트 → 항목마다 위치(0부터, 묶음 사이에 gap)."""
    pos, p = [], 0.0
    for gi, n in enumerate(groups):
        for _ in range(n):
            pos.append(p)
            p += step
        p += gap
    return pos


def bands(ax, m, color=BLUE):
    ax.fill_between(HZ, m["lo90"], m["hi90"], color=color, alpha=0.15, lw=0)
    ax.fill_between(HZ, m["lo68"], m["hi68"], color=color, alpha=0.30, lw=0)
    ax.plot(HZ, m["mean"], color=color, lw=2, marker="o", ms=4.5, mec="#ffffff", mew=1.2)
    ax.axhline(0, color=SEC, lw=0.9)
    ax.set_xticks(HZ)
    ax.set_xlabel("발표 후 영업일")


def panels(n, W, H, title, sub, src, legend=LEG, fmt="%.2f", step=None, **kw):
    fig = frame(W, H, title, sub, src, legend=legend, left=0.75, right=0.3, wspace=0.12, **kw)
    axs = np.atleast_1d(fig.subplots(1, n, sharey=True))
    for ax in axs:
        style(ax, "y")
        ax.yaxis.set_major_formatter(FormatStrFormatter(fmt))
        if step:
            ax.yaxis.set_major_locator(MultipleLocator(step))
    return fig, axs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact", default="current")
    a = ap.parse_args()
    fig_dir = os.path.join(HERE, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    mid, art, con = open_data(a.artifact)
    spec, ex = art["spec"], art["spec"]["instrument_exclude"]
    es = art["event_studies"]
    types, outs, groups = es["types"], es["outcomes"], es["groups"]
    assert list(outs) == OUTS and es["horizons"] == HZ
    daily = ev.load(con, art["data_asof"])
    raw, _ = ev.apply(daily, ev.review(con))
    kappa = ev.latest(daily)
    c = spec["shock_size"] / kappa
    start = ev.TYPES["us_mp"][4]
    main_ev = ev.select(raw[ev.INSTRUMENT], start, ex)
    days, z = list(main_ev), np.array(list(main_ev.values()))
    sm, main = ev.study(raw, ex, c)
    am = types["us_mp"]["main"]
    for o in OUTS:   # 아티팩트와 같은지
        for key in ("mean", "se"):
            assert np.allclose(main[o][key], am[o][key], atol=1e-6, rtol=0), (o, key)
        assert main[o]["n"] == am[o]["n"], o
    assert sm["n"] == types["us_mp"]["n_events"]["main"] == len(days)
    L = dict(NAME)
    gorder = list(groups)
    gsizes = [sum(outs[o]["group"] == g for o in OUTS) for g in gorder]
    assert [outs[o]["group"] for o in OUTS] == [g for g, n in zip(gorder, gsizes) for _ in range(n)]
    num = {"artifact": {"id": mid, "data_asof": art["data_asof"]}}
    num["us_mp_main"] = {o: {"group": outs[o]["group"], "label": outs[o]["label"], "label_chart": L[o], "unit": outs[o]["unit"], "start": outs[o]["start"],
                             **{k: am[o][k] for k in ("mean", "se", "lo90", "hi90", "n")},
                             "t": [tstat(am[o], k) for k in range(len(HZ))]} for o in OUTS}
    sd_bp = float(z.std(ddof=1) * kappa * 100)
    num["typical"] = {"surprise_sd_bp_2y": sd_bp, "sd_over_25": sd_bp / 25, "n_main": len(days), "kappa": kappa}
    src_id = "자료: K-Echo 모형 산출물 %s. 유형별 원자료 출처는 산출물에 있다" % mid
    unit = lambda o: "%p" if outs[o]["unit"] == "percentage points" else "%"

    # 같은 사건으로 맞춘 비교: y를 target, 사건은 ref의 변화가 있는 것만
    def same_sample(target, ref):
        res = {"mean": [], "se": [], "n": []}
        for k in HZ:
            yv = ev.changes(raw[target], ev.kind(target), days, k)
            ok = ~np.isnan(ev.changes(raw[ref], ev.kind(ref), days, k))
            b, se, n, _ = ev.regress(yv[ok], z[ok])
            res["mean"].append(b * c)
            res["se"].append(se * c)
            res["n"].append(n)
        return res
    own = same_sample("kr_kospi_d", "kr_kospi_d")
    assert np.allclose(own["mean"], am["kr_kospi_d"]["mean"], atol=1e-6)
    ss = {"kospi_on_kosdaq": same_sample("kr_kospi_d", "kr_kosdaq_d"),
          "fx_on_cny": same_sample("kr_fx_d", "kr_fx_cny_d"),
          "fx_on_jpy": same_sample("kr_fx_d", "kr_fx_jpy_d")}
    num["same_sample"] = ss

    # ---------- 그림 1: t 히트맵 ----------
    T = np.array([[tstat(am[o], k) for k in range(len(HZ))] for o in OUTS])
    nsig1 = int((abs(T) >= CRIT).sum())
    rows_sig = {o: [int(HZ[k]) for k in range(len(HZ)) if sig(am[o], k)] for o in OUTS}
    allsig = [o for o in OUTS if len(rows_sig[o]) == 5]
    nosig = [o for o in OUTS if not rows_sig[o]]
    assert allsig == ["kr_kospi_d", "kr_kosdaq_d", "kr_fx_d"], allsig
    assert nosig == ["kr_spread_aa_d", "kr_spread_bbb_d", "kr_fflow_d"], nosig
    title = "원/달러·KOSPI·KOSDAQ의 반응은 20영업일까지 0과 구별되고, 신용 스프레드와 외국인 순매수는 한 칸도 구별되지 않는다"
    pos = layout(gsizes)
    W, H = 7.6, 6.3
    fig = frame(W, H, title, "미국 통화정책 서프라이즈(2년물 +25bp)당 반응의 t통계량(추정치 ÷ 표준오차), 주 표본(208건, 결과 변수에 따라 90~208건). "
                "굵은 글씨와 *는 |t| ≥ 1.645(90%% 수준). %d칸 중 %d칸." % (T.size, nsig1), SRC, left=3.0, right=0.3, bottom=1.1)
    ax = fig.add_subplot(111)
    for i, o in enumerate(OUTS):
        for j in range(len(HZ)):
            ax.add_patch(Rectangle((j - 0.5, pos[i] - 0.5), 1, 1, fc=cm((np.clip(T[i, j], -LIM, LIM) + LIM) / (2 * LIM)), ec="#ffffff", lw=2))
            cell_text(ax, j, pos[i], T[i, j], 9.5)
    ax.set_xlim(-0.5, len(HZ) - 0.5)
    ax.set_ylim(pos[-1] + 0.5, -0.5)
    ax.set_yticks(pos, [L[o] for o in OUTS], fontsize=8.5, color=INK)
    ax.set_xticks(range(len(HZ)), ["%d영업일" % k for k in HZ], fontsize=8.5, color=INK)
    ax.xaxis.tick_top()
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    i0 = 0
    for g, n in zip(gorder, gsizes):
        ymid = (pos[i0] + pos[i0 + n - 1]) / 2
        ax.annotate(groups[g]["label"], xy=(0, ymid), xycoords=("axes fraction", "data"), xytext=(-2.55 * 72, 0),
                    textcoords="offset points", ha="left", va="center", fontsize=9.5, fontweight="bold", color=INK)
        i0 += n
    colorbar(fig, [0.47, 0.17 / H * 1 + 0.1, 0.3, 0.018])
    fig.savefig(os.path.join(fig_dir, "01_agent_overview.png"))

    # ---------- 그림 2: 금리 ----------
    ids = ["kr_rate3_d", "kr_corp_aa_d", "kr_cd_d"]
    r = {o: am[o] for o in ids}
    assert 0.10 < r["kr_corp_aa_d"]["mean"][0] < 0.13 and 0.10 < r["kr_rate3_d"]["mean"][0] < 0.13 and r["kr_cd_d"]["mean"][0] < 0.03
    assert 0.06 < r["kr_cd_d"]["mean"][2] < 0.08 and sig(r["kr_cd_d"], 2) and sig(r["kr_cd_d"], 0)
    fig, axs = panels(3, 8.6, 4.6, "국고채·회사채 금리는 첫날 0.11~0.12%p 오르지만 CD 금리는 0.02%p만 오르고 5영업일에야 0.07%p가 된다",
                      "미국 통화정책 서프라이즈(2년물 +25bp)당 금리 반응(%%p), 발표 후 k영업일 누적. 주 표본 %d건, 표준오차 기준 구간(68%%·90%%)." % len(days), SRC, bottom=0.95)
    for ax, o in zip(axs, ids):
        bands(ax, am[o])
        ax.set_title(L[o], fontsize=9.5, color=INK, loc="left", pad=6)
    axs[0].set_ylabel("%p")
    fig.savefig(os.path.join(fig_dir, "02_rates_passthrough.png"))

    # ---------- 그림 3: 전날과 같은 날의 비율 ----------
    zs = {}
    for s in ("kr_cd_d", "kr_corp_aa_d", "kr_corp_bbb_d", "kr_rate3_d", "kr_rate10_d"):
        d = sorted(daily[s])
        ch = np.diff([daily[s][x] for x in d])
        zero = np.abs(ch) < 1e-9
        late = np.array([x >= "2015-01-01" for x in d[1:]])
        zs[s] = {"all": float(zero.mean()), "since_2015": float(zero[late].mean()), "n_days": int(len(ch)), "n_days_since_2015": int(late.sum())}
    num["zero_change_share"] = zs
    order = sorted(zs, key=lambda s: -zs[s]["all"])
    assert order[0] == "kr_cd_d" and 0.70 < zs["kr_cd_d"]["all"] < 0.80 and all(zs[s]["all"] < 0.12 for s in order[1:])
    nm3 = {"kr_cd_d": "CD 91일", "kr_corp_aa_d": "회사채 AA- 3년", "kr_corp_bbb_d": "회사채 BBB- 3년", "kr_rate3_d": "국고채 3년", "kr_rate10_d": "국고채 10년"}
    fig = frame(7.6, 3.6, "CD 금리는 넷 중 사흘은 전날과 같다",
                "각 계열의 관측일 가운데 직전 관측과 값이 같은 날의 비율, 계열 전체 기간. 2015년 이후만 보면 CD %.0f%%, 나머지 네 계열은 %.1f~%.1f%%." % (
                    100 * zs["kr_cd_d"]["since_2015"], 100 * min(zs[s]["since_2015"] for s in order[1:]), 100 * max(zs[s]["since_2015"] for s in order[1:])),
                "자료: 한국은행 ECOS", left=1.7, right=0.7, bottom=0.65)
    ax = style(fig.add_subplot(111), "x")
    ys = range(len(order))
    ax.barh(list(ys), [100 * zs[s]["all"] for s in order], color=BLUE, height=0.55)
    for i, s in enumerate(order):
        ax.text(100 * zs[s]["all"] + 1, i, "%.1f%%" % (100 * zs[s]["all"]), va="center", fontsize=9, color=INK)
    ax.set_yticks(list(ys), [nm3[s] for s in order], color=INK, fontsize=9)
    ax.set_ylim(len(order) - 0.4, -0.6)
    ax.set_xlim(0, 100)
    ax.set_xlabel("전날과 같은 날의 비율 (%)")
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    fig.savefig(os.path.join(fig_dir, "03_zero_change_days.png"))

    # ---------- 그림 4: 신용 스프레드 ----------
    assert not any(sig(am[o], k) for o in ("kr_spread_aa_d", "kr_spread_bbb_d") for k in range(5))
    fig, axs = panels(2, 6.4, 4.4, "신용 스프레드의 반응은 "
                      "20영업일까지 0과 구별되지 않는다",
                      "미국 통화정책 서프라이즈(2년물 +25bp)당 신용 스프레드(회사채 3년 금리 − 국고채 3년 금리) 반응(%%p), 발표 후 k영업일 누적. 주 표본 AA- %d건, BBB- %d건, 구간은 표준오차 기준." % (
                          am["kr_spread_aa_d"]["n"][0], am["kr_spread_bbb_d"]["n"][0]), SRC, bottom=0.95, fmt="%.2f")
    for ax, o in zip(axs, ("kr_spread_aa_d", "kr_spread_bbb_d")):
        bands(ax, am[o])
        ax.set_title(L[o], fontsize=9.5, color=INK, loc="left", pad=6)
    axs[0].set_ylabel("%p")
    fig.savefig(os.path.join(fig_dir, "04_credit_spreads.png"))

    # ---------- 그림 5: 주가 ----------
    kd, kp, ks = am["kr_kosdaq_d"], am["kr_kospi_d"], ss["kospi_on_kosdaq"]
    num_mult = [kd["mean"][i] / ks["mean"][i] for i in range(5)]
    num["same_sample"]["kosdaq_over_kospi_same"] = num_mult
    print("kosdaq/kospi same", [round(x, 2) for x in num_mult], ks["n"], [round(x, 2) for x in ks["mean"]])
    assert all(sig(kd, k) for k in range(5)) and all(sig(kp, k) for k in range(5))
    dif = {"slope": [], "se": [], "t": [], "n": []}   # 사건별 (KOSDAQ 변화 − KOSPI 변화)를 서프라이즈에 회귀: 주 결과와 같은 HC1, 같은 κ 환산
    for k in HZ:
        yd = ev.changes(raw["kr_kosdaq_d"], ev.kind("kr_kosdaq_d"), days, k) - ev.changes(raw["kr_kospi_d"], ev.kind("kr_kospi_d"), days, k)
        b, se, n, _ = ev.regress(yd, z)
        dif["slope"].append(b * c)
        dif["se"].append(se * c)
        dif["t"].append(b / se)
        dif["n"].append(n)
    num["equity"] = {"kosdaq_minus_kospi": dif}
    assert all(abs(t) < CRIT for t in dif["t"]) and dif["n"] == ks["n"], dif
    tr = "%.1f~%.1f" % (min(dif["t"]), max(dif["t"]))
    LEG5 = LEG + [Line2D([], [], color=GRAY, marker="o", ms=3.5, lw=1.4, label="KOSPI(KOSDAQ과 같은 발표)")]
    fig, axs = panels(2, 7.4, 4.6, "KOSDAQ도 KOSPI처럼 20영업일까지 0과 구별되게 내리고, 같은 발표로 맞추면 두 지수의 하락폭 차이는 0과 구별되지 않는다",
                      "미국 통화정책 서프라이즈(2년물 +25bp)당 주가 반응(%%), 발표 후 k영업일 누적. KOSPI는 %d건, KOSDAQ은 2003년 이후라 %d건. 회색 = KOSPI를 KOSDAQ과 같은 %d건으로 다시 추정. 두 지수의 차이(KOSDAQ − KOSPI)의 t는 다섯 창 모두 %s." % (
                          kp["n"][0], kd["n"][0], ks["n"][0], tr), SRC, legend=LEG5, bottom=0.95, fmt="%.0f", step=5)
    for ax, o in zip(axs, ("kr_kospi_d", "kr_kosdaq_d")):
        bands(ax, am[o])
        ax.set_title(L[o], fontsize=9.5, color=INK, loc="left", pad=6)
    axs[1].plot(HZ, ks["mean"], color=GRAY, lw=1.6, marker="o", ms=3.5, mec="#ffffff", mew=0.8, zorder=5)
    axs[0].set_ylabel("%")
    fig.savefig(os.path.join(fig_dir, "05_equity.png"))

    # ---------- 그림 6: 환율 ----------
    fx, jp, cn = am["kr_fx_d"], am["kr_fx_jpy_d"], am["kr_fx_cny_d"]
    sj, sc = ss["fx_on_jpy"], ss["fx_on_cny"]
    print("jpy sig", [sig(jp, k) for k in range(5)], "cny sig", [sig(cn, k) for k in range(5)], [round(tstat(jp, k), 2) for k in range(5)])
    assert all(sig(fx, k) for k in range(5))
    LEG6 = LEG + [Line2D([], [], color=GRAY, marker="o", ms=3.5, lw=1.4, label="원/달러(같은 발표)")]
    fig, axs = panels(3, 9.2, 4.7, "원화는 달러에 20영업일까지, 위안에 10영업일까지 약해지고, 엔에 대해서는 2영업일째에만 0과 구별된다",
                      "미국 통화정책 서프라이즈(2년물 +25bp)당 환율 반응(%%, 양수 = 원화 약세), 발표 후 k영업일 누적. 원/달러 %d건, 원/100엔 %d건(2005-03부터), 원/위안 %d건(2014-12부터). "
                      "회색 = 원/달러를 같은 발표로 다시 추정: 엔과 같은 %d건, 위안과 같은 %d건." % (
                          fx["n"][0], jp["n"][0], cn["n"][0], sj["n"][0], sc["n"][0]), SRC, legend=LEG6, bottom=0.95, fmt="%.0f", step=1)
    for ax, o in zip(axs, ("kr_fx_d", "kr_fx_jpy_d", "kr_fx_cny_d")):
        bands(ax, am[o])
        ax.set_title(L[o], fontsize=9.5, color=INK, loc="left", pad=6)
    for ax, s in ((axs[1], sj), (axs[2], sc)):
        ax.plot(HZ, s["mean"], color=GRAY, lw=1.6, marker="o", ms=3.5, mec="#ffffff", mew=0.8, zorder=5)
    axs[0].set_ylabel("%")
    fig.savefig(os.path.join(fig_dir, "06_fx.png"))

    # ---------- 그림 7: 외국인 순매수 ----------
    ff = am["kr_fflow_d"]
    assert not any(sig(ff, k) for k in range(5))
    fig, axs = panels(1, 5.6, 4.3, "외국인 순매수의 반응은 "
                      "20영업일까지 0과 구별되지 않는다",
                      "미국 통화정책 서프라이즈(2년물 +25bp)당 외국인 유가증권시장 순매수 누적 반응(직전 영업일 시가총액 대비 %%, 양수 = 순매수), 발표 후 k영업일 누적. 주 표본 %d건(2003년 이후), 구간은 표준오차 기준." % ff["n"][0],
                      SRC, bottom=0.95, fmt="%.2f")
    bands(axs[0], ff)
    axs[0].set_ylabel("시가총액 대비 %")
    fig.savefig(os.path.join(fig_dir, "07_foreign_flow.png"))

    # ---------- 그림 8: 표본 범위 ----------
    last = sm["end"]
    first_used = {}
    for o in OUTS:
        yv = ev.changes(raw[o], ev.kind(o), days, 1)
        first_used[o] = days[int(np.argmax(~np.isnan(yv)))]
    num["sample_coverage"] = {"last_event": last, "first_event_used_k1": first_used, "start": {o: outs[o]["start"] for o in OUTS},
                              "n_k1": {o: am[o]["n"][0] for o in OUTS}}
    pos = layout(gsizes)
    W, H = 8.0, 5.0
    fig = frame(W, H, "결과 변수마다 시작 시점이 달라 쓰는 발표 수가 다르다",
                "결과 변수 자료의 첫 날짜부터 마지막 사건일(%s)까지, 오른쪽은 주 표본에서 다음 영업일(k=1) 반응에 쓰인 발표 수. 원/위안 90건, KOSDAQ·외국인 순매수 182건." % last,
                "자료: 한국은행 ECOS, Jarociński–Karadi 연준 충격(CC BY 4.0)", left=3.0, right=0.9, bottom=0.75)
    ax = style(fig.add_subplot(111), "x")
    d0 = lambda s: datetime.date.fromisoformat(s)
    for i, o in enumerate(OUTS):
        ax.hlines(pos[i], d0(outs[o]["start"]), d0(last), color=BLUE, lw=5, capstyle="butt")
        ax.text(d0("2027-03-01"), pos[i], "n = %d" % am[o]["n"][0], va="center", fontsize=8.5, color=INK)
    ax.set_xlim(d0("2000-01-01"), d0("2027-01-01"))
    ax.set_ylim(pos[-1] + 0.6, -0.6)
    ax.set_yticks(pos, [L[o] for o in OUTS], fontsize=8.5, color=INK)
    ax.xaxis.set_major_locator(mdates.YearLocator(5, month=1))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    i0 = 0
    for g, n in zip(gorder, gsizes):
        ymid = (pos[i0] + pos[i0 + n - 1]) / 2
        ax.annotate(groups[g]["label"], xy=(0, ymid), xycoords=("axes fraction", "data"), xytext=(-2.65 * 72, 0),
                    textcoords="offset points", ha="left", va="center", fontsize=9.5, fontweight="bold", color=INK)
        i0 += n
    fig.savefig(os.path.join(fig_dir, "08_sample_coverage.png"))

    # ---------- 그림 9: 공통 표본 ----------
    cs = max(outs[o]["start"] for o in OUTS)
    smc, com = ev.study(raw, ex, c, ev.INSTRUMENT, "size", "next_day", cs)
    assert len({com[o]["n"][0] for o in OUTS}) == 1, {o: com[o]["n"][0] for o in OUTS}
    num["common_sample"] = {"start": cs, "n_events": smc["n"], "outcomes": {o: {
        "full": {"mean": am[o]["mean"][0], "se": am[o]["se"][0], "n": am[o]["n"][0]},
        "common": {"mean": com[o]["mean"][0], "se": com[o]["se"][0], "n": com[o]["n"][0]}} for o in OUTS}}
    same_sign = [o for o in OUTS if np.sign(am[o]["mean"][0]) == np.sign(com[o]["mean"][0])]
    wider = [o for o in OUTS if com[o]["se"][0] > am[o]["se"][0]]
    sig_f = [o for o in OUTS if sig(am[o], 0)]
    sig_c = [o for o in OUTS if sig(com[o], 0)]
    print("same sign", len(same_sign), "wider", len(wider), "sig full", sig_f, "sig common", sig_c)
    print("se ratio", {SHORT[o]: round(com[o]["se"][0] / am[o]["se"][0], 2) for o in OUTS})
    assert len(same_sign) == 12 and len(sig_f) == 8 and sig_c == ['kr_corp_aa_d', 'kr_rate3_d', 'kr_rate10_d', 'kr_fx_d', 'kr_fx_cny_d']
    num['common_sample']['n_sig_full'], num['common_sample']['n_sig_common'], num['common_sample']['n_se_wider'] = len(sig_f), len(sig_c), len(wider)
    W, H = 10.4, 7.8
    leg9 = [Line2D([], [], color=SEC, lw=4.2, solid_capstyle="round", label="68% 구간"), Line2D([], [], color=SEC, lw=1.4, label="90% 구간")]
    fig = frame(W, H, "표본을 %s 이후 %d건으로 맞춰도 12개 모두 부호가 같지만, 0과 구별되는 변수는 8개에서 5개로 줄어 KOSPI·KOSDAQ·CD가 빠진다" % (cs[:7], smc["n"]),
                "미국 통화정책 서프라이즈(2년물 +25bp)당 다음 영업일(k = 1) 반응. 파랑 = 전체 표본(결과 변수마다 90~208건), 회색 = 모든 결과 변수가 같은 %d건(원/위안 자료가 시작되는 %s 이후)을 쓴 추정. "
                "패널마다 x축 단위와 범위가 다르다." % (smc["n"], cs), "자료: Jarociński–Karadi 연준 충격(CC BY 4.0), 한국은행 ECOS",
                legend=leg9, left=1.0, right=0.3, bottom=0.8, pad=0.6, hspace=0.78, wspace=0.14)
    axs = fig.subplots(3, 4, sharey=True)
    for ax, o in zip(axs.ravel(), OUTS):
        style(ax, "x")
        for i, (m, col) in enumerate(((am[o], BLUE), (com[o], GRAY))):
            mu, se = m["mean"][0], m["se"][0]
            ax.plot([mu - CRIT * se, mu + CRIT * se], [i, i], color=col, lw=1.4, solid_capstyle="round", zorder=3)
            ax.plot([mu - se, mu + se], [i, i], color=col, lw=4.2, solid_capstyle="round", zorder=3)
            ax.plot([mu], [i], "o", color="#ffffff", ms=3.4, zorder=4)
        ax.axvline(0, color=AXIS, lw=1, zorder=1)
        ax.set_title("%s (%s)" % (L[o], unit(o)), fontsize=9, color=INK, loc="left", pad=15)
        ax.text(0, 1.03, "n %d → %d" % (am[o]["n"][0], com[o]["n"][0]), transform=ax.transAxes, fontsize=7.5, color=SEC, va="bottom")
        ax.set_ylim(1.6, -0.6)
        ax.spines["left"].set_visible(False)
        ax.tick_params(axis="y", length=0)
        ax.locator_params(axis="x", nbins=4)
    for ax in axs[:, 0]:
        ax.set_yticks([0, 1], ["전체 표본", "공통 표본"], fontsize=8.3, color=INK)
    fig.savefig(os.path.join(fig_dir, "09_common_sample.png"))

    # ---------- 그림 10: 유형 × 결과 ----------
    tl = [(t, v) for t, v in types.items() if v["available"]]
    assert len(tl) == 7
    TT = np.array([[tstat(v["main"][o]) for o in OUTS] for _, v in tl])
    tot = int((abs(TT) >= CRIT).sum())
    num["types_tstat"] = {t: {"label": v["label"], "n_events": v["n_events"]["main"],
                              **{o: {"mean": v["main"][o]["mean"][0], "se": v["main"][o]["se"][0], "t": tstat(v["main"][o]),
                                     "n": v["main"][o]["n"][0]} for o in OUTS}} for t, v in tl}
    num["types_n_sig"] = {**{t: int((abs(row) >= CRIT).sum()) for (t, _), row in zip(tl, TT)}, "total": tot, "n_cells": int(TT.size),
                          "expected_by_chance_10pct": 0.1 * TT.size,
                          "by_outcome": {o: int((abs(TT[:, j]) >= CRIT).sum()) for j, o in enumerate(OUTS)}}
    print("types sig", num["types_n_sig"])
    pr = layout(gsizes)   # 열 위치
    pr_rows = list(range(len(tl)))
    W, H = 10.4, 5.5
    only_us = [o for o in ("kr_fx_d", "kr_kospi_d", "kr_kosdaq_d") if [t for (t, _), row in zip(tl, TT) if abs(row[OUTS.index(o)]) >= CRIT] == ["us_mp"]]
    assert only_us == ["kr_fx_d", "kr_kospi_d", "kr_kosdaq_d"] and tot == 24 and sum(v["rule"] == "same_day" for _, v in tl) == 3
    title10 = "84칸 가운데 %d칸이 0과 구별되지만(우연이면 약 8칸), 원/달러·KOSPI·KOSDAQ에서 구별되는 유형은 미국 통화정책뿐이다" % tot
    fig = frame(W, H, title10, SUB10 % (TT.size, tot, 0.1 * TT.size), src_id, left=2.2, right=0.2, bottom=0.95, pad=0.95)
    ax = fig.add_subplot(111)
    for i in pr_rows:
        for j in range(len(OUTS)):
            ax.add_patch(Rectangle((pr[j] - 0.5, i - 0.5), 1, 1, fc=cm((np.clip(TT[i, j], -LIM, LIM) + LIM) / (2 * LIM)), ec="#ffffff", lw=2))
            cell_text(ax, pr[j], i, TT[i, j], 8.3)
    ax.set_xlim(-0.5, pr[-1] + 0.5)
    ax.set_ylim(len(tl) - 0.5, -0.5)
    ax.set_xticks(pr, ["\n".join(textwrap.wrap(SHORT[o], 6)) if len(SHORT[o]) > 6 else SHORT[o] for o in OUTS], fontsize=8, color=INK)
    ax.xaxis.tick_top()
    ax.xaxis.set_tick_params(pad=1)
    ax.set_yticks(pr_rows, ["\n".join(textwrap.wrap(v["label"], 15)) for _, v in tl], fontsize=8.3, color=INK)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    i0 = 0
    for g, n in zip(gorder, gsizes):
        x0, x1 = pr[i0] - 0.45, pr[i0 + n - 1] + 0.45
        ax.annotate("", xy=(x0, 1.2), xytext=(x1, 1.2), xycoords=("data", "axes fraction"), textcoords=("data", "axes fraction"),
                    arrowprops=dict(arrowstyle="-", color=AXIS, lw=1))
        ax.text((x0 + x1) / 2, 1.25, groups[g]["label"], transform=ax.get_xaxis_transform(), ha="center", va="bottom",
                fontsize=9.5, fontweight="bold", color=INK)
        i0 += n
    colorbar(fig, [0.45, 0.5 / H, 0.3, 0.018])
    fig.savefig(os.path.join(fig_dir, "10_types_by_agent.png"))

    with open(os.path.join(HERE, "numbers.json"), "w", encoding="utf-8") as f:
        json.dump(r4(num), f, ensure_ascii=False, indent=1)
    print("완료:", fig_dir)


SUB10 = ("첫 영업일 창(k = 1) 반응의 t통계량(추정치 ÷ 표준오차), 주 표본. 일본·한국 통화정책과 지정학 위험은 같은 날 창이고 나머지 네 유형은 다음 영업일 창이다. "
         "굵은 글씨와 *는 |t| ≥ 1.645: %d칸 가운데 %d칸이고, 우연이라면 10%% 수준에서 약 %.0f칸이다. "
         "한국·일본 통화정책 유형은 충격의 크기가 결정일의 금리 변화 자체여서, 금리 칸은 그날 금리가 함께 움직인 정도다(한국은 거의 기계적).")

if __name__ == "__main__":
    main()
