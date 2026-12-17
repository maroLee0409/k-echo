"""5단계 새 분류 체계(시장 + 가계·기업·정부·국민)와 경제주체별 대표 지표: 그림 10장과 numbers.json.

실행(저장소 루트에서, 프로젝트 환경은 건드리지 않는다):
  uv run --no-project --with matplotlib --with pandas --with statsmodels --with scipy python -B analysis/05_agent_indicators/charts.py \
      [--artifact 모형산출물_id]
기본은 data/models/current. 월간 국소투영 경제주체 지표(agents)는 산출물에서 읽고, 지표 데이터는 DB(최신 vintage)에서 읽는다.
월간 변화를 쓰는 그림(6, 9)에서 계절성이 있는 월간 지표(kr_exp, kr_cons, kr_emp, kr_unemp, kr_cpi)는 STL(period 12, robust)의
계절 성분을 뺀 값을 쓴다(그림용). DB와 산출물은 읽기만 한다.
"""
import argparse
import json
import os
import sys
import textwrap
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from common import AXIS, BLUE, GRAY, GRID, INK, MID, ORANGE, RED, SEC, frame, open_data, style, yearfmt
import matplotlib.dates as mdates
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from statsmodels.tsa.seasonal import STL

from kecho import events as ev, lp, series as S
from kecho.ingest import asof

NB = " "   # 줄바꿈 금지 공백
cm = LinearSegmentedColormap.from_list("div", [BLUE, "#9dc8f7", MID, "#f7a6a6", RED])
SRC = "자료: 한국은행 ECOS"
# id → (최소 일수, 최대 일수, "확인"|"추정", 표시 문구). 대상 기간이 끝난 날부터 공표일까지. 2026년 하반기 공표일에서 읽었다(README 4절에 날짜와 출처).
# "확인" = 공표 기관의 보도자료나 공표 일정에서 읽은 날짜가 하나 이상 있다. "추정" = 보도에 나온 날짜뿐이다. "시장" = 시장 가격(공표일 없음).
LAG = {
    "kr_fx_d": (0, 0, "시장", "그날 장 마감"), "kr_rate3_d": (0, 0, "시장", "그날 장 마감"), "kr_kospi_d": (0, 0, "시장", "그날 장 마감"),
    "kr_spread_aa_d": (0, 0, "시장", "그날 장 마감"),   # "시장" = 시장 가격이라 공표일이 따로 없다(확인·추정 개수에 넣지 않는다)
    "kr_ccsi": (-6, -4, "확인", "그 달 24~27일"),            # 10월분 10/27, 11월분 11/24
    "kr_bsi": (-6, -2, "확인", "그 달 24~29일"),             # 10월분 10/29(확인), 11월분 11/24~25(보도)
    "kr_loan_hh": (25, 30, "확인", "다음 달 25~30일"),       # 8월분 9/30(확인), 9월분 10/29·10월분 11/25(보도)
    "kr_cons": (30, 30, "추정", "다음 달 30일경"),           # 10월분 11/30(보도). 공식 일정은 열지 못했다
    "kr_exp": (1, 1, "확인", "다음 달 1일(잠정치)"),         # 11월분 12/1 관세청 잠정치. ECOS 반영은 더 늦다
    "kr_base_d": (0, 0, "확인", "결정 회의 당일"),           # 2026-11-26 회의와 보도자료가 같은 날
    "kr_fxres": (3, 3, "확인", "다음 달 3일"),               # 11월 말 기준 12/3
    "kr_cpi": (2, 3, "확인", "다음 달 2~3일"),               # 10월분 11/3, 11월분 12/2
    "kr_emp": (9, 16, "확인", "다음 달 9~16일"), "kr_unemp": (9, 16, "확인", "다음 달 9~16일"),   # 5~10월분: 6/11, 7/15, 8/12, 9/9, 10/16, 11/11
    "kr_gdp": (23, 27, "확인", "분기 후 23~27일(속보치)"),   # 2분기 7/23(확인), 3분기 10/27(보도)
}
FQ = {"D": "일별", "M": "월간", "Q": "분기"}
SEAS = ("kr_exp", "kr_emp", "kr_unemp", "kr_cpi")   # 계절조정하지 않은 월간 원계열(kr_cons는 계절조정 지수라 뺀다: ECOS 901Y100 T3)
EVT = [("2008-09", "리먼", "2008", "center"), ("2020-03", "코로나", "2020", "right"), ("2022-02", "우크라", "2022", "left")]
SH = {"kr_fx_d": "원/달러", "kr_rate3_d": "국고채 3년", "kr_kospi_d": "KOSPI", "kr_ccsi": "소비자심리지수", "kr_loan_hh": "가계대출 금리",
      "kr_cons": "소매판매", "kr_bsi": "기업경기실사지수", "kr_exp": "수출액", "kr_spread_aa_d": "신용 스프레드 AA-", "kr_base_d": "기준금리",
      "kr_fxres": "외환보유액", "kr_cpi": "소비자물가", "kr_emp": "고용률", "kr_unemp": "실업률", "kr_gdp": "실질 GDP",
      "kr_fx_jpy_d": "원/엔", "kr_fx_cny_d": "원/위안", "kr_rate10_d": "국고채 10년", "kr_cd_d": "CD 금리", "kr_kosdaq_d": "KOSDAQ",
      "kr_fflow_d": "외국인 순매수", "kr_corp_aa_d": "회사채 AA-", "kr_spread_bbb_d": "신용 스프레드 BBB-", "kr_base": "기준금리",
      "kr_impp": "수입물가", "kr_impp_oil": "원유 수입물가", "kr_tot": "교역조건", "kr_loan_firm": "기업대출 금리", "kr_rate": "국고채 3년",
      "kr_spread_aa": "신용 스프레드 AA-", "kr_fx": "원/달러"}
ETY = {"energy": "유가 충격", "us_mp": "미국 통화정책 충격"}


def nm(i):
    return SH.get(i) or ev.NAMES.get(i) or S.LABELS.get(i) or ev.DERIVED[i][0]


def nb(s):
    a, b = s.rsplit(" ", 1)
    return a + NB + b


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
    if isinstance(x, pd.Timestamp):
        return x.strftime("%Y-%m-%d")
    return x


def spread(ys, gap):
    """직접 이름표 y 위치: 아래로 gap 이상 떨어지게 민다(평균은 유지)."""
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    out = list(ys)
    for a, b in zip(order, order[1:]):
        if out[b] - out[a] < gap:
            out[b] = out[a] + gap
    return [y + np.mean(ys) - np.mean(out) for y in out]


def top_in(W, title, sub, pad=0.3):
    """frame이 제목·부제에 쓰는 위쪽 높이(인치)."""
    return 0.2 + 0.27 * len(textwrap.wrap(title, int((W - 0.7) / 0.185))) + 0.06 + 0.17 * len(textwrap.wrap(sub, int((W - 0.7) / 0.12))) + pad


# ---------- 그림 도구 (04_validation/charts.py와 같다) ----------
def ink_on(rgb):
    L = 0.2126 * rgb[0] ** 2.2 + 0.7152 * rgb[1] ** 2.2 + 0.0722 * rgb[2] ** 2.2
    return "#ffffff" if L + 0.05 < 0.18 else INK


def grouped(blocks):
    """[(머리글, [행 이름])] → 행 y 위치, 행 이름, 머리글 [(y, 글)]. 분류 앞에 머리글 한 줄을 둔다."""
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


def heat(ax, M, cols, center, lim, rows=None, marks=None, texts=None, fmt="%.2f", pos=None, heads=(), fs=8.5):
    """셀 색 = 발산(파랑 = center보다 낮음, 빨강 = 높음). 글 = texts[i][j]가 있으면 그것, 없으면 값 + 표시. 값이 None·NaN이면 흰 셀에 —."""
    pos = list(range(len(M))) if pos is None else pos
    for i, y0 in enumerate(pos):
        for j in range(len(cols)):
            v = M[i][j]
            ok = v is not None and not np.isnan(v)
            rgb = cm((np.clip((v - center) / lim, -1, 1) + 1) / 2) if ok else (1, 1, 1, 1)
            m = marks[i][j] if marks else ""
            ax.add_patch(Rectangle((j - 0.5, y0 - 0.5), 1, 1, fc=rgb, ec="#ffffff", lw=2))
            txt = texts[i][j] if (texts and ok) else ((fmt % v + m) if ok else "—")
            ax.text(j, y0, txt, ha="center", va="center", fontsize=fs, fontweight="bold" if (m and ok) else "normal",
                    color=ink_on(rgb) if ok else SEC)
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


# ---------- 데이터 ----------
def ts(p):
    """기간 문자열(일 YYYY-MM-DD, 월 YYYY-MM, 분기 YYYY-Qn) → 그 기간 첫날 Timestamp."""
    if "Q" in p:
        return pd.Timestamp(int(p[:4]), 3 * int(p[-1]) - 2, 1)
    return pd.Timestamp(p + "-01" if len(p) == 7 else p)


def yr(p):
    t = ts(p)
    return t.year + (t.day_of_year - 1) / 365.25


def freq_of(d):
    k = min(d)
    return "Q" if "Q" in k else "D" if len(k) == 10 else "M"


def tser(d, f):
    """{기간: 값} → 빈 달(분기)을 NaN으로 채운 규칙 Series. f = 'MS' 또는 'QS'."""
    s = pd.Series({ts(p): v for p, v in d.items()}).sort_index()
    return s.reindex(pd.date_range(s.index[0], s.index[-1], freq=f))


def mser(d):
    return tser(d, "MS")


def dmean(d):
    """일별 {날짜: 값}의 월평균. 마지막 달은 덜 찬 달이라 뺀다(lp.monthly_mean과 같다)."""
    s = pd.Series({ts(p): v for p, v in d.items()}).sort_index().resample("MS").mean()
    return s.iloc[:-1]


def shift_m(E, k):
    return E + pd.DateOffset(months=k)


def at(s, E, k):
    return float(s.get(shift_m(E, k), np.nan))


def tr(i, s):
    """저장 변환: log면 100·ln."""
    return 100 * np.log(s) if S.SERIES[i][2] == "log" else s


def uout(i):
    """lp.outcomes와 같은 단위 기호."""
    return "%" if S.SERIES[i][2] == "log" else "p" if S.UNITS.get(i) == "지수" else "%p"


def ev_stat(s, E, a, b):
    """s의 E+a ~ E+b개월 윈도우: 직전 달(E−1) 값, 최솟값·달, 최댓값·달."""
    w = s.loc[shift_m(E, a):shift_m(E, b)].dropna()
    assert len(w), (E, a, b)
    return {"pre": at(s, E, -1), "min": float(w.min()), "min_at": w.idxmin().strftime("%Y-%m"),
            "max": float(w.max()), "max_at": w.idxmax().strftime("%Y-%m")}


def main():
    t0 = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact", default="current")
    a = ap.parse_args()
    fig_dir = os.path.join(HERE, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    out = lambda n: os.path.join(fig_dir, n)   # noqa: E731
    mid, art, con = open_data(a.artifact)
    when = art["data_asof"]
    M = art["monthly_lp"]
    HZ, TB = M["horizons"], M["table"]
    assert TB == lp.TABLE and HZ == lp.HORIZONS
    TI = [HZ.index(h) for h in TB]
    NUM = {"artifact": mid, "data_asof": when, "generated_by": "analysis/05_agent_indicators/charts.py"}
    G = ev.groups()
    gl = {g: x["label"] for g, x in G.items()}
    assert list(G) == ["market", "household", "firm", "government", "people"], list(G)
    IDS = [i for ids in S.INDICATORS.values() for i in ids]
    assert len(IDS) == 15 and len(set(IDS)) == 15, IDS

    def obs(i):
        """{기간: 값}: 파생(스프레드)은 원료 두 계열이 모두 있는 기간만."""
        if i in ev.DERIVED:
            _, _, f, ins = ev.DERIVED[i]
            return f(*(asof(con, x) for x in ins))
        return asof(con, i)

    cache, FILL = {}, {}

    def sa(s, i):
        """월간 Series의 STL(period 12, robust) 계절 성분을 뺀 값. 안쪽 빈 달은 선형 보간(FILL에 개수)."""
        ok = s.dropna()
        s2 = s.loc[ok.index[0]:ok.index[-1]]
        FILL[i] = int(s2.isna().sum())
        s2 = s2.interpolate(limit_area="inside")
        seas = STL(s2.to_numpy(dtype=float), period=12, robust=True).fit().seasonal
        return s2 - pd.Series(seas, index=s2.index)

    def agent_level(i):
        """경제주체 지표의 월간 수준(변환 후, 계절성이 있으면 STL로 제거)."""
        if i not in cache:
            v = tr(i, mser(obs(i)))
            cache[i] = sa(v, i) if i in SEAS else v
        return cache[i]

    META = {}
    for g, ids in S.INDICATORS.items():
        for i in ids:
            d = obs(i)
            assert d, "시리즈 %s가 DB에 없다" % i
            ks = sorted(d)
            META[i] = {"group": g, "freq": freq_of(d), "start": ks[0], "end": ks[-1], "n": len(ks), "name": nm(i)}
    print("데이터 읽기 %.1fs" % (time.time() - t0))

    def ind_rows():
        return grouped([(gl[g], [nm(i) for i in ids]) for g, ids in S.INDICATORS.items()])

    # ================= 1. 분류 체계 개관 =================
    cells = {(g, f): [] for g in G for f in "DMQ"}
    for i, m in art["event_study"]["outcomes"].items():
        cells[(m["group"], "D")].append(i)
    for i, m in M["outcomes"].items():
        if m["group"] != "shock":
            assert m["group"] in G, (i, m["group"])
            cells[(m["group"], "M")].append(i)
    extra_daily = []
    for g, ids in S.INDICATORS.items():
        for i in ids:
            f = META[i]["freq"]
            if f == "D":
                if i not in cells[(g, "D")]:
                    extra_daily.append(i)
            elif i not in cells[(g, f)]:
                cells[(g, f)].append(i)
    assert len(art["event_study"]["outcomes"]) == 12
    dg = [g for g in G if cells[(g, "D")]]
    rest = [g for g in G if g not in dg]
    assert dg and rest and all(cells[(g, "M")] or cells[(g, "Q")] for g in rest), (dg, rest)
    if set(dg) == {"market", "firm"}:
        title = "일별 사건 연구의 결과변수는 시장과 기업에만 있고, 가계·정부·국민은 월간·분기 지표로 본다"
    else:   # 일별 셀이 채워진 분류가 달라졌으면 문장도 따라 바꾼다
        a1, a2 = "·".join(gl[g] for g in dg), "·".join(gl[g] for g in rest)
        title = f"일별 지표가 있는 분류는 {a1}{josa(a1, '이고', '고')}, {a2}{josa(a2, '은', '는')} 월간·분기 지표로만 보인다"
    sub = ("분류(열) × 주기(행)별 변수. 일별 = 사건 연구 결과변수 12개, 월간 = 월간 국소투영 결과변수(충격 확인 변수 제외)와 대표 지표, 분기 = 실질 GDP. "
           "굵은 글씨 = 경제주체별 대표 지표 15개." + ((" 일별 대표 지표 중 사건 연구 결과변수가 아닌 것(%s)은 이 표의 일별 셀에 넣지 않았다." % "·".join(nm(i) for i in extra_daily)) if extra_daily else ""))
    W = 10.4
    def lines(n):
        return max(n, 1)
    hts = [0.5 + 0.2 * max(lines(len(cells[(g, f)])) for g in G) for f in "DMQ"]
    H = top_in(W, title, sub, 0.5) + 4.7 + 0.5
    fig = frame(W, H, title, sub, "자료: K-Echo 모형 산출물 %s, 한국은행 ECOS" % mid, left=0.85, right=0.25, bottom=0.5, pad=0.5)
    ax = fig.subplots(1, 1)
    y0, rowc = 0.0, []
    for r, f in enumerate("DMQ"):
        rowc.append(y0 + hts[r] / 2)
        for c, g in enumerate(G):
            ids = cells[(g, f)]
            if not ids:
                ax.add_patch(Rectangle((c, y0), 1, hts[r], fc="#f3f3f3", ec="#ffffff", lw=3))
                ax.text(c + 0.5, y0 + hts[r] / 2, "없음", ha="center", va="center", fontsize=8.5, color=SEC)
                continue
            ax.add_patch(Rectangle((c, y0), 1, hts[r], fc="#ffffff", ec=AXIS, lw=1))
            for k, i in enumerate(ids):
                ax.text(c + 0.05, y0 + 0.3 + 0.2 * k, nm(i), ha="left", va="center", fontsize=8,
                        fontweight="bold" if i in IDS else "normal", color=INK)
        y0 += hts[r]
    ax.set_xlim(0, 5)
    ax.set_ylim(y0, 0)
    ax.set_xticks([c + 0.5 for c in range(5)], [gl[g] for g in G], fontsize=9.5, fontweight="bold", color=INK)
    ax.set_yticks(rowc, [FQ[f] for f in "DMQ"], fontsize=9.5, color=INK)
    ax.xaxis.tick_top()
    ax.tick_params(length=0)
    for s_ in ax.spines.values():
        s_.set_visible(False)
    fig.savefig(out("01_frame_map.png"))
    NUM["fig1"] = {"counts": {g: {FQ[f]: len(cells[(g, f)]) for f in "DMQ"} for g in G},
                   "ids": {g: {FQ[f]: cells[(g, f)] for f in "DMQ"} for g in G}, "daily_groups": dg, "extra_daily_indicators": extra_daily}
    print("그림 1 %.1fs" % (time.time() - t0))

    # ================= 2. 데이터 기간 =================
    mo = lambda p: ts(p).strftime("%Y-%m")   # noqa: E731
    common = max(mo(META[i]["start"]) for i in IDS)
    late = [nm(i) for i in IDS if mo(META[i]["start"]) == common]
    assert all(mo(META[i]["end"]) >= common for i in IDS)
    early = [nm(i) for i in IDS if META[i]["start"].startswith("1990")]
    title = "대표 지표 %d개가 모두 있는 것은 %s부터다. 가장 늦게 시작하는 것은 %s이다" % (len(IDS), common, "·".join(late))
    sub = ("원자료 첫 기간 ~ 끝 기간(K-Echo DB 기준). 신용 스프레드는 회사채 AA- 3년과 국고채 3년이 모두 있는 기간. 오른쪽 글자 = 주기 · 시작 ~ 끝 · 관측 수."
           + ((" %s%s 수집을 1990년부터 했다(원자료는 더 이르다)." % ("·".join(early), josa(early[-1], "은", "는"))) if early else ""))
    W = 11.6
    pos, lab, heads = ind_rows()
    H = top_in(W, title, sub, 0.5) + 0.27 * (pos[-1] + 1.4) + 0.6
    fig = frame(W, H, title, sub, SRC + "(K-Echo DB)", left=1.55, right=3.4, bottom=0.55, pad=0.5)
    ax = style(fig.subplots(1, 1), "x")
    lo_x = min(yr(META[i]["start"]) for i in IDS) - 1
    hi_x = max(yr(META[i]["end"]) for i in IDS) + 1
    for k, i in enumerate(IDS):
        m = META[i]
        x0, x1 = yr(m["start"]), yr(m["end"])
        ax.barh(pos[k], max(x1 - x0, 0.15), left=x0, height=0.55, color=BLUE)
        ax.text(1.015, pos[k], "%s · %s ~ %s · %s개" % (FQ[m["freq"]], m["start"], m["end"], format(m["n"], ",")),
                transform=ax.get_yaxis_transform(), fontsize=8, va="center", color=INK)
    for y_, h in heads:
        ax.text(0.01, y_, h, transform=ax.get_yaxis_transform(), fontsize=8.5, fontweight="bold", color=INK, va="center")
    xc = yr(common)
    ax.axvline(xc, color=SEC, ls="--", lw=1)
    ax.text(xc, 1.005, "공통 시작 " + common, transform=ax.get_xaxis_transform(), fontsize=8, color=INK, ha="center", va="bottom")
    ax.set_yticks(pos, lab, fontsize=8.5, color=INK)
    ax.set_ylim(pos[-1] + 0.6, heads[0][0] - 0.5)
    ax.set_xlim(lo_x, hi_x)
    ax.set_xticks([y for y in range(1970, 2041, 5) if lo_x <= y <= hi_x])
    ax.tick_params(axis="y", length=0)
    fig.savefig(out("02_coverage.png"))
    NUM["fig2"] = {"common_start": common, "latest_starters": late, "indicators": {i: {k: META[i][k] for k in ("group", "freq", "start", "end", "n")} for i in IDS}}
    print("그림 2 %.1fs" % (time.time() - t0))

    # ================= 3. 공표 시차 =================
    LG = {i: v for i, v in LAG.items() if i in IDS and isinstance(v, (tuple, list)) and len(v) == 4}
    miss = [i for i in IDS if i not in LG]
    monthly_lag = [i for i in LG if META[i]["freq"] == "M"]

    def rng_txt(i):
        lo_, hi_ = LG[i][0], LG[i][1]
        return ("%g일" % hi_) if lo_ == hi_ else ("%g~%g일" % (lo_, hi_)) + ("(추정)" if LG[i][2] == "추정" else "")
    if not LG:
        title = "대표 지표의 공표 시차는 아직 확인하지 못했다"
    elif not monthly_lag:
        title = "대표 지표 %d개 가운데 공표 시차를 채운 것은 %d개이고 월간 지표는 아직 없다" % (len(IDS), len(LG))
    else:
        early = [i for i in monthly_lag if LG[i][1] < 0]
        late = [i for i in monthly_lag if LG[i][0] >= 25]
        if early and late:
            ne, nl = "·".join(nm(i) for i in early), "·".join(nm(i) for i in late)
            title = "%s%s 그 달이 끝나기 전에 나오고, %s%s 약 한 달 뒤에 나온다" % (ne, josa(ne, "은", "는"), nl, josa(nl, "은", "는"))
        else:
            fast = min(monthly_lag, key=lambda i: (LG[i][1], LG[i][0]))
            slow = max(monthly_lag, key=lambda i: (LG[i][1], LG[i][0]))

            def nd(i):
                lo_, hi_ = LG[i][0], LG[i][1]
                if hi_ < 0:
                    return "끝나기 %g일 전" % -hi_ if lo_ == hi_ else "끝나기 %g~%g일 전" % (-hi_, -lo_)
                return "끝나고 %g일 후" % hi_ if lo_ == hi_ else "끝나고 %g~%g일 후" % (lo_, hi_)
            title = "월간 지표 가운데 공표가 가장 빠른 것은 %s(%s)이다" % (nm(fast), nd(fast))
            if slow != fast:
                title = "월간 지표 가운데 공표가 가장 빠른 것은 %s(%s)이고, 가장 느린 것은 %s(%s)이다" % (nm(fast), nd(fast), nm(slow), nd(slow))
    qtxt = "".join(" %s 속보치는 분기가 끝나고 %g~%g일 후." % (nm(i), LG[i][0], LG[i][1]) for i in LG if META[i]["freq"] == "Q")
    sub = ("대상 기간이 끝난 날(0)에서 공표까지의 일수 범위. 파란 막대 = 공표 기관의 자료에서 읽은 공표일이 하나 이상 있는 지표(확인), 빈 막대 = 보도에서만 읽은 지표(추정), 회색 글자 = 미확인. 음수 = 대상 기간 안에 공표. "
           "확인 %d개, 추정 %d개, 미확인 %d개. 회색 막대 = 일별 시장 지표 %d개(공표일이 따로 없어 그날 장 마감을 0으로 본다)."
           % (sum(v[2] == "확인" for v in LG.values()), sum(v[2] == "추정" for v in LG.values()), len(miss), sum(v[2] == "시장" for v in LG.values())) + qtxt)
    W = 10.2
    pos, lab, heads = ind_rows()
    H = top_in(W, title, sub, 0.4) + 0.27 * (pos[-1] + 1.4) + 0.8
    fig = frame(W, H, title, sub, "자료: 한국은행·국가데이터처·관세청의 공표 일정과 보도자료 등록일(README 4절)", left=1.55, right=0.4, bottom=0.7, pad=0.4)
    ax = style(fig.subplots(1, 1), "x")
    xs = [v for i in LG for v in LG[i][:2]] + [0, 30]
    x_lo, x_hi = min(xs) - 9, max(xs)   # 왼쪽 여백: 0보다 먼저 끝나는 막대의 글자 자리
    span = x_hi - x_lo
    for k, i in enumerate(IDS):
        if i not in LG:
            ax.text(0, pos[k], "미확인", fontsize=8, color=SEC, va="center", ha="left")
            continue
        lo_, hi_, kd, txt = LG[i]
        w_ = max(hi_ - lo_, 1.0)
        c_ = SEC if kd == "시장" else BLUE   # 시장 가격은 공표일이 없으니 "확인"과 같은 색으로 칠하지 않는다
        ax.barh(pos[k], w_, left=lo_ - (0.5 if hi_ == lo_ else 0), height=0.5, color="#ffffff" if kd == "추정" else c_, ec=c_, lw=1.4)
        lab_ = txt + (" (추정)" if kd == "추정" else "")
        if hi_ < 0:   # 0 왼쪽에서 끝나는 막대는 글자를 왼쪽에 둔다(0 기준선과 겹치지 않게)
            ax.text(lo_ - 0.02 * span, pos[k], lab_, fontsize=8, color=INK, va="center", ha="right")
        else:
            ax.text(hi_ + 0.02 * span + (0.5 if hi_ == lo_ else 0), pos[k], lab_, fontsize=8, color=INK, va="center", ha="left")
    for y_, h in heads:
        ax.text(0.005, y_, h, transform=ax.get_yaxis_transform(), fontsize=8.5, fontweight="bold", color=INK, va="center")
    ax.axvline(0, color=SEC, lw=1)
    ax.set_yticks(pos, lab, fontsize=8.5, color=INK)
    ax.set_ylim(pos[-1] + 0.6, heads[0][0] - 0.5)
    ax.set_xlim(x_lo, x_hi + 0.35 * span)
    ax.set_xlabel("대상 기간이 끝난 날부터 공표까지 일수")
    ax.tick_params(axis="y", length=0)
    fig.savefig(out("03_release_lag.png"))
    NUM["fig3"] = {"lag": {i: {"min": v[0], "max": v[1], "kind": v[2], "text": v[3]} for i, v in LG.items()}, "missing": miss}
    print("그림 3 %.1fs" % (time.time() - t0))

    # ================= 4, 5. 지표의 흐름 =================
    x0, xl = pd.Timestamp("2000-01-01"), None
    yoy = lambda s, k: 100 * (s / s.shift(k) - 1)   # noqa: E731

    def flow(fig, specs):
        axs = fig.subplots(2, 3, squeeze=False)
        last_all = max(s.dropna().index[-1] for _, s, _ in specs)
        for ax, (ttl, s, f) in zip(axs.flat, specs):
            style(ax, "y")
            s = s.loc[x0:].dropna()
            ax.plot(s.index, s.values, color=BLUE, lw=1.6)
            for e_, lab_, _y, ha in EVT:
                E = pd.Timestamp(e_ + "-01")
                ax.axvline(E, color=SEC, ls=":", lw=1)
                ax.text(E, 1.01, lab_, transform=ax.get_xaxis_transform(), fontsize=6.5, color=SEC, ha=ha, va="bottom")
            ax.plot(s.index[-1], s.iloc[-1], "o", color=BLUE, ms=3.5)
            ax.annotate((f % s.iloc[-1]) + "\n(" + s.index[-1].strftime("%Y-%m") + ")", (s.index[-1], s.iloc[-1]), xytext=(4, 0), textcoords="offset points",
                        fontsize=7, color=INK, va="center", ha="left", annotation_clip=False)
            ax.set_xlim(x0 - pd.DateOffset(months=6), last_all + pd.DateOffset(years=5))
            ax.xaxis.set_major_locator(mdates.YearLocator(5))
            ax.xaxis.set_major_formatter(yearfmt)
            ax.set_title(ttl, fontsize=9, color=INK, loc="left", pad=16)
        return axs

    EVD = "점선 = 2008-09 리먼, 2020-03 코로나, 2022-02 우크라이나 전쟁."
    ccsi, bsi = mser(obs("kr_ccsi")), mser(obs("kr_bsi"))
    loan, cons_y, exp_y = mser(obs("kr_loan_hh")), yoy(mser(obs("kr_cons")), 12), yoy(mser(obs("kr_exp")), 12)
    spr = dmean(obs("kr_spread_aa_d"))
    SP4 = [("kr_ccsi", "소비자심리지수(지수)", ccsi, "%.1f", "min"), ("kr_loan_hh", "가계대출 금리(%)", loan, "%.2f", "max"),
           ("kr_cons", "소매판매(전년 동월 대비 %)", cons_y, "%.1f", "min"),
           ("kr_bsi", "기업경기실사지수(지수)", bsi, "%.1f", "min"), ("kr_exp", "수출액(전년 동월 대비 %)", exp_y, "%.1f", "min"),
           ("kr_spread_aa_d", "신용 스프레드 AA-(월평균 %p)", spr, "%.2f", "max")]
    st4 = {i: {e_[0]: ev_stat(s, pd.Timestamp(e_[0] + "-01"), 0, 6) for e_ in EVT} for i, _, s, _, _ in SP4}
    cnt4 = {}
    for i in ("kr_ccsi", "kr_bsi"):
        ok_ = [e_[0] for e_ in EVT if not np.isnan(st4[i][e_[0]]["pre"])]
        cnt4[i] = (sum(st4[i][e]["min"] < st4[i][e]["pre"] for e in ok_), len(ok_))
    assert cnt4["kr_ccsi"][1] >= 2 and cnt4["kr_bsi"][1] >= 2, cnt4
    (a_c, n_c), (a_b, n_b) = cnt4["kr_ccsi"], cnt4["kr_bsi"]
    if a_c == n_c == a_b == n_b:
        title = "세 번 모두 소비자심리지수와 기업경기실사지수는 사건 달부터 6개월 안에 사건 직전 달보다 낮아졌다" if n_c == 3 else \
            "소비자심리지수와 기업경기실사지수는 데이터가 있는 %d번 모두 사건 달부터 6개월 안에 사건 직전 달보다 낮아졌다" % n_c
    else:
        title = "사건 달부터 6개월 안에 사건 직전 달보다 낮아진 횟수는 소비자심리지수 %d/%d, 기업경기실사지수 %d/%d이다" % (a_c, n_c, a_b, n_b)
    sub = ("가계(위)·기업(아래) 지표의 월간 흐름. 전년 동월 대비 = 같은 달 1년 전 대비 변화율, 신용 스프레드 = 회사채 AA- 3년 − 국고채 3년의 일별 값의 월평균. "
           + EVD + " 제목의 횟수는 사건 달부터 6개월 뒤까지(사건 달 포함 7개월)의 최저값을 사건 직전 달과 비교한 것(소비자심리지수는 2008-07부터 있어 2008-09의 직전 달은 2008-08). 각 패널 오른쪽 끝 = 최근 값.")
    W = 10.2
    fig = frame(W, top_in(W, title, sub, 0.3) + 5.4, title, sub, SRC, left=0.6, right=0.3, bottom=0.45, pad=0.3, wspace=0.28, hspace=0.5)
    flow(fig, [(t, s, f) for _, t, s, f, _ in SP4])
    fig.savefig(out("04_household_firm.png"))
    NUM["fig4"] = {"events": [e_[0] for e_ in EVT], "stats": st4, "lower_counts": {i: {"lower": c[0], "of": c[1]} for i, c in cnt4.items()},
                   "last": {i: {"period": s.dropna().index[-1].strftime("%Y-%m"), "value": float(s.dropna().iloc[-1])} for i, _, s, _, _ in SP4}}
    print("그림 4 %.1fs" % (time.time() - t0))

    base = mser(obs("kr_base"))
    fxr = mser(obs("kr_fxres")) / 1e5   # 천달러 → 억 달러
    cpi_y = yoy(mser(obs("kr_cpi")), 12)
    emp, une = sa(mser(obs("kr_emp")), "kr_emp"), sa(mser(obs("kr_unemp")), "kr_unemp")
    gdp_y = yoy(tser(obs("kr_gdp"), "QS"), 4)
    SP5 = [("기준금리(%)", base, "%.2f"), ("외환보유액(억 달러)", fxr, "%.0f"), ("소비자물가(전년 동월 대비 %)", cpi_y, "%.1f"),
           ("고용률(%, 계절성 제거)", emp, "%.1f"), ("실업률(%, 계절성 제거)", une, "%.1f"), ("실질 GDP(전년 동기 대비 %, 분기)", gdp_y, "%.1f")]
    dirs, st5 = [], {}
    for e_, _l, y_, _h in EVT:
        E = pd.Timestamp(e_ + "-01")
        p0, p12 = at(base, E, -1), at(base, E, 12)
        assert not (np.isnan(p0) or np.isnan(p12)), e_
        d = p12 - p0
        dirs.append(("내려갔" if d < -1e-9 else "올랐" if d > 1e-9 else "그대로였", d))
        Eq = E.to_period("Q").start_time
        w_u, w_g = une.loc[E:shift_m(E, 12)].dropna(), gdp_y.loc[Eq:shift_m(E, 12)].dropna()
        assert len(w_u) and len(w_g), e_
        st5[e_] = {"base_pre": p0, "base_12": p12, "base_change": d, "unemp_max": float(w_u.max()), "unemp_max_at": w_u.idxmax().strftime("%Y-%m"),
                   "unemp_pre": at(une, E, -1), "gdp_yoy_min": float(w_g.min()), "gdp_yoy_min_at": w_g.idxmin().strftime("%Y-%m")}
    by = {}
    for (e_, _l, y_, _h), (w, _d) in zip(EVT, dirs):
        by.setdefault(w, []).append(y_ + "년")
    if len(by) == 1:
        title = "기준금리는 사건 달 직전과 12개월 뒤를 비교하면 세 번 모두 %s다" % next(iter(by))
    else:
        ps = ["%s에는 %s%s" % ("과 ".join(ys) if len(ys) == 2 else ", ".join(ys), w, "다" if k == len(by) - 1 else "고") for k, (w, ys) in enumerate(by.items())]
        title = "기준금리는 사건 달 직전과 12개월 뒤를 비교하면 " + " ".join(ps)
    sub = ("정부(기준금리, 외환보유액)·국민(물가, 고용률, 실업률, 실질 GDP) 지표의 흐름. 외환보유액은 천달러를 ÷ 100000해 억 달러로 썼다. 고용률·실업률은 원계열에서 STL(주기 12, robust)의 계절 성분을 뺀 값(그림용), "
           "소비자물가는 전년 동월 대비, 실질 GDP(계절조정)는 전년 동기 대비. " + EVD + " 제목은 사건 달의 직전 달과 12개월 뒤 달의 기준금리 차이의 부호. 각 패널 오른쪽 끝 = 최근 값.")
    fig = frame(W, top_in(W, title, sub, 0.3) + 5.4, title, sub, SRC, left=0.6, right=0.3, bottom=0.45, pad=0.3, wspace=0.28, hspace=0.5)
    flow(fig, SP5)
    fig.savefig(out("05_government_people.png"))
    NUM["fig5"] = {"events": st5, "interpolated_months": {k: v for k, v in FILL.items() if k in ("kr_emp", "kr_unemp")},
                   "last": {t: {"period": s.dropna().index[-1].strftime("%Y-%m"), "value": float(s.dropna().iloc[-1])} for t, s, _ in SP5}}
    print("그림 5 %.1fs" % (time.time() - t0))

    # ================= 6. 시장 변화 후 경제주체 지표 =================
    MK = [("kr_kospi_d", "KOSPI", "%", tr("kr_kospi_d", dmean(obs("kr_kospi_d"))).diff()),
          ("kr_fx", "원/달러", "%", tr("kr_fx", mser(obs("kr_fx"))).diff()),
          ("kr_rate", "국고채 3년", "%p", mser(obs("kr_rate")).diff())]
    AGt = list(lp.AGENTS)
    AG = {i: agent_level(i).diff() for i in AGt}
    HS = list(range(7))
    grp6 = {}
    for i in AGt:
        grp6.setdefault(lp.OUTCOMES[i][1], []).append(i)
    assert [i for ids in grp6.values() for i in ids] == AGt, "AGENTS가 분류별로 이어져 있지 않다"
    R6, N6 = {}, {}
    for mk, mn, mu, m in MK:
        R6[mk], N6[mk] = np.full((len(AGt), len(HS)), np.nan), np.zeros((len(AGt), len(HS)), int)
        for r, i in enumerate(AGt):
            for h in HS:
                df = pd.concat([m, AG[i].shift(-h)], axis=1, sort=False).loc[x0:].dropna()
                N6[mk][r, h] = len(df)
                if len(df) > 20:
                    R6[mk][r, h] = df.iloc[:, 0].corr(df.iloc[:, 1])
    allc = [(mk, i, h, R6[mk][r, h], N6[mk][r, h]) for mk, *_ in MK for r, i in enumerate(AGt) for h in HS if not np.isnan(R6[mk][r, h])]
    is_st = lambda c: abs(c[3]) >= 1.96 / np.sqrt(c[4])   # noqa: E731
    c1 = [c for c in allc if c[2] >= 1]
    n_all, n_h1 = sum(map(is_st, allc)), sum(map(is_st, c1))
    top = max(c1, key=lambda c: abs(c[3]))
    mname = {mk: mn for mk, mn, *_ in MK}
    assert len(allc) == 3 * len(AGt) * len(HS) - sum(np.isnan(v).sum() for v in R6.values())
    title = "%s%s 오른 달의 %d개월 뒤에 %s%s %s 쪽의 상관이 가장 뚜렷하다(상관 %.2f)" % (
        mname[top[0]], josa(mname[top[0]], "이", "가"), top[2], nm(top[1]), josa(nm(top[1]), "이", "가"), "오르는" if top[3] > 0 else "내리는", top[3])
    sub = ("시장 변화[t]와 경제주체 지표 변화[t+h]의 상관(h = 0~6개월, 인과가 아니다). 시장 변화: KOSPI(일별의 월평균) 100·Δln, 원/달러 100·Δln, 국고채 3년 Δ. "
           "경제주체 지표 변화: 로그 변환 지표는 100·Δln, 나머지 Δ, 계절성이 있는 지표는 STL(주기 12, robust)로 계절 성분을 뺀 뒤 계산(그림용). 표본 2000-01 이후 두 계열이 모두 있는 달(2020-03~12 포함, 기술 통계). "
           "색 = 상관(±0.5), * = |r| ≥ 1.96/√n. * 조합은 %d개 중 %d개(h ≥ 1은 %d개 중 %d개)이고 우연으로 기대되는 조합은 %.1f개(h ≥ 1은 %.1f개). 소비자심리지수는 2008-07부터라 표본이 짧다."
           % (len(allc), n_all, len(c1), n_h1, 0.05 * len(allc), 0.05 * len(c1)))
    W = 11.6
    pos, lab, heads = grouped([(gl[g], [nm(i) for i in ids]) for g, ids in grp6.items()])
    H = top_in(W, title, sub, 0.7) + 0.32 * (pos[-1] + 1.2) + 0.4
    fig = frame(W, H, title, sub, SRC, left=1.55, right=0.3, bottom=0.4, pad=0.7, wspace=0.12)
    axs = fig.subplots(1, 3)
    for k, (ax, (mk, mn, mu, _)) in enumerate(zip(axs, MK)):
        Mx = R6[mk]
        heat(ax, Mx, ["h=%d" % h for h in HS], 0.0, 0.5, rows=lab if k == 0 else None, pos=pos, heads=heads, fs=7,
             marks=[["*" if (not np.isnan(Mx[r, h]) and abs(Mx[r, h]) >= 1.96 / np.sqrt(N6[mk][r, h])) else "" for h in HS] for r in range(len(AGt))])
        ax.set_title("%s 변화(%s)" % (mn, mu), fontsize=9, color=INK, loc="left", pad=24)
    fig.savefig(out("06_market_to_agents.png"))
    NUM["fig6"] = {"corr": {mk: {i: [None if np.isnan(R6[mk][r, h]) else R6[mk][r, h] for h in HS] for r, i in enumerate(AGt)} for mk, *_ in MK},
                   "n": {mk: {i: N6[mk][r].tolist() for r, i in enumerate(AGt)} for mk, *_ in MK},
                   "top_h1": {"market": top[0], "agent": top[1], "h": top[2], "r": top[3], "n": top[4]},
                   "stars_all": n_all, "cells_all": len(allc), "chance_all": 0.05 * len(allc),
                   "stars_h1": n_h1, "cells_h1": len(c1), "chance_h1": 0.05 * len(c1),
                   "interpolated_months": {k: v for k, v in FILL.items() if v}}
    print("그림 6 %.1fs" % (time.time() - t0))

    # ================= 7. 두 충격 후 경제주체 지표의 월간 반응 =================
    types = [t for t in ("energy", "us_mp") if t in M["types"] and M["types"][t].get("agents")]
    assert types, "산출물 monthly_lp.types에 agents가 없다(스키마 7 산출물이 필요하다)"
    A = {t: M["types"][t]["agents"] for t in types}
    unit_lp = lambda o: {"percent": "%", "points": "p"}.get(M["outcomes"][o]["unit"], "%p")   # noqa: E731

    def tval(m, k):
        return m["mean"][k] / m["se"][k] if m["se"][k] else np.nan

    def rows_of(t):
        ids = list(A[t]["main"])
        gs = [g for g in M["groups"] if g != "shock" and any(M["outcomes"][o]["group"] == g for o in ids)]
        return gs, ids
    n7, L7 = {}, {}
    for t in types:
        cr, ids = A[t]["crit"], list(A[t]["main"])
        cl = []
        for o in ids:
            m = A[t]["main"][o]
            for j, k in enumerate(TI):
                tv = tval(m, k)
                if not np.isnan(tv) and abs(tv) >= 1.96:
                    cl.append({"o": o, "h": TB[j], "mean": m["mean"][k], "se": m["se"][k], "t": tv, "double": bool(abs(tv) >= cr)})
        n7[t] = {"cells": A[t]["cells"], "crit": cr, "star": len(cl), "dstar": sum(c["double"] for c in cl), "list": cl,
                 "pre_flag": [o for o in ids if A[t]["main"][o].get("pre_t") and max(abs(x) for x in A[t]["main"][o]["pre_t"]) >= 1.96]}
    cells_all = sum(n7[t]["cells"] for t in types)
    star_all, dstar_all = sum(n7[t]["star"] for t in types), sum(n7[t]["dstar"] for t in types)
    exp_t = {t: 0.05 * n7[t]["cells"] for t in types}
    per = ", ".join("%s %d개" % (ETY[t].replace(" 충격", ""), n7[t]["star"]) for t in types)
    exs = ", ".join("%s개" % ("%.2f" % exp_t[t]).rstrip("0").rstrip(".") for t in types)   # 2.25를 2.2로 깎지 않는다
    if dstar_all == 0:
        title = "경제주체 지표 %d개 조합 가운데 다중검정 보정 기준을 넘는 조합은 없고, 개별 기준(|t| ≥ 1.96)을 넘는 조합은 %s이다(우연 기대 %s)" % (cells_all, per, exs)
    else:
        title = "경제주체 지표 %d개 조합 가운데 다중검정 보정 후에도 남는 조합은 %d개이고, 개별 기준(|t| ≥ 1.96)을 넘는 조합은 %s이다(우연 기대 %s)" % (cells_all, dstar_all, per, exs)
    sub = ("충격 1단위 후 0·1·3·6·12개월의 누적 반응(월간 국소투영, 주 표본). 색 = t-통계량(±4), 글자 = 점추정(행 이름 괄호의 단위, %는 %, p는 지수 포인트, %p는 %포인트), "
           "* = |t| ≥ 1.96, ** = |t| ≥ 다중검정 보정 기준(" + ", ".join("%s %.2f" % (ETY[t].replace(" 충격", ""), A[t]["crit"]) for t in types)
           + "). 이름 옆 ! = 사전 추세 |t| ≥ 1.96(충격 전부터 움직이고 있었다). 두 유형의 결과변수에 이미 든 지표는 그 유형에서 빠진다. 다중검정 보정 기준은 이 표의 조합 수로 정한다.")
    W = 12.4
    nrow = max(len(rows_of(t)[1]) + len(rows_of(t)[0]) * 1.05 for t in types)
    H = top_in(W, title, sub, 0.9) + 0.34 * (nrow + 1.2) + 0.4
    fig = frame(W, H, title, sub, "자료: K-Echo 모형 산출물 %s(월간 국소투영), Känzig OPEC 발표 서프라이즈, FRBSF 통화정책 서프라이즈, 한국은행 ECOS, FRED" % mid,
                left=1.9, right=0.3, bottom=0.4, pad=0.9, wspace=0.85)
    axs = fig.subplots(1, len(types), squeeze=False)[0]
    for ax, t in zip(axs, types):
        gs, ids = rows_of(t)
        pos, lab, heads = grouped([(M["groups"][g]["label"], [o for o in ids if M["outcomes"][o]["group"] == g]) for g in gs])
        order = [o for g in gs for o in ids if M["outcomes"][o]["group"] == g]
        T7 = [[tval(A[t]["main"][o], k) for k in TI] for o in order]
        mk7 = [["**" if (not np.isnan(v) and abs(v) >= A[t]["crit"]) else "*" if (not np.isnan(v) and abs(v) >= 1.96) else "" for v in r] for r in T7]
        tx7 = []
        for o, r_m in zip(order, mk7):
            m = A[t]["main"][o]
            tx7.append(["%s%s" % (("%+.2f" if abs(m["mean"][k]) >= 0.1 else "%+.3f") % m["mean"][k], mk) for k, mk in zip(TI, r_m)])
        rows7 = ["%s (%s)%s" % (nm(o), unit_lp(o), " !" if o in n7[t]["pre_flag"] else "") for o in order]
        heat(ax, T7, ["%d개월" % h for h in TB], 0.0, 4.0, rows=rows7, marks=mk7, texts=tx7, pos=pos, heads=heads, fs=8)
        ax.set_title("\n".join(textwrap.wrap("%s: 1단위 = %s" % (ETY[t], M["types"][t]["unit"]), 34)), fontsize=8.8, color=INK, loc="left", pad=26)
    fig.savefig(out("07_lp_agents.png"))
    NUM["fig7"] = {"types": n7, "cells_all": cells_all, "star_all": star_all, "dstar_all": dstar_all, "chance": exp_t, "agents_note": {t: A[t]["note"] for t in types}}
    print("그림 7 %.1fs" % (time.time() - t0))

    # ================= 8. 최소 탐지 효과 =================
    i12, i3 = HZ.index(12), HZ.index(3)
    ids8 = [i for i in lp.AGENTS if any(i in A[t]["main"] for t in types)]
    sd12 = {i: float(tr(i, mser(obs(i))).diff(12).loc[x0:].dropna().std()) for i in ids8}
    sd3 = {i: float(tr(i, mser(obs(i))).diff(3).loc[x0:].dropna().std()) for i in ids8}
    r12 = {t: {o: A[t]["main"][o]["mde"][i12] / sd12[o] for o in A[t]["main"]} for t in types}
    r3 = {t: {o: A[t]["main"][o]["mde"][i3] / sd3[o] for o in A[t]["main"]} for t in types}
    nlt = {t: sum(v < 1 for v in r12[t].values()) for t in types}
    if sum(nlt.values()) == 0:
        title = "충격 1단위의 12개월 반응이 통상적인 연간 변화보다 작아도 탐지할 수 있는 지표는 없다: 가장 작은 비율도 %.1f배다" % min(v for t in types for v in r12[t].values())
    else:
        title = "충격 1단위의 12개월 반응이 통상적인 연간 변화보다 작아도 탐지할 수 있는 지표는 %s이다" % ", ".join("%s %d/%d개" % (ETY[t].replace(" 충격", ""), nlt[t], len(r12[t])) for t in types)
    sub = ("최소 탐지 효과(2.8 × 표준오차, 충격 1단위의 12개월 누적 반응) ÷ 그 지표의 12개월 변화의 표준편차(변환 후 값, 2000-01 이후, 겹치는 윈도우 그대로). "
           "1보다 작으면 통상적인 연간 변화보다 작은 반응도 탐지된다. 1보다 크면 연간 변화보다 큰 반응이어야 탐지된다. 3개월 시계의 비율은 numbers.json에 있다.")
    W = 9.6
    gs8 = [g for g in M["groups"] if g != "shock" and any(M["outcomes"][o]["group"] == g for o in ids8)]
    pos, lab, heads = grouped([(M["groups"][g]["label"], [nm(o) for o in ids8 if M["outcomes"][o]["group"] == g]) for g in gs8])
    ord8 = [o for g in gs8 for o in ids8 if M["outcomes"][o]["group"] == g]
    H = top_in(W, title, sub, 0.3) + 0.3 * (pos[-1] + 1.4) + 0.9
    leg = [Line2D([], [], color=GRAY, marker="o", ls="", ms=6, label="유가 충격"), Line2D([], [], color=BLUE, marker="o", ls="", ms=6, label="미국 통화정책 충격")]
    fig = frame(W, H, title, sub, "자료: K-Echo 모형 산출물 %s(월간 국소투영), 한국은행 ECOS" % mid, legend=leg, left=1.7, right=0.4, bottom=0.8, pad=0.3)
    ax = style(fig.subplots(1, 1), "x")
    allx = [v for t in types for v in r12[t].values()]
    for k, o in enumerate(ord8):
        pts = [(t, r12[t][o]) for t in types if o in r12[t]]
        if len(pts) > 1:
            ax.plot([p[1] for p in pts], [pos[k]] * len(pts), color=AXIS, lw=2, zorder=2)
        for t, v in pts:
            ax.plot(v, pos[k], "o", color=BLUE if t == "us_mp" else GRAY, ms=6.5, zorder=3 if t == "us_mp" else 4)
        ax.text(max(p[1] for p in pts) + 0.03 * max(allx), pos[k], "%.1f" % max(p[1] for p in pts), fontsize=7.5, color=SEC, va="center")
    for y_, h in heads:
        ax.text(0.005, y_, h, transform=ax.get_yaxis_transform(), fontsize=8.5, fontweight="bold", color=INK, va="center")
    ax.axvline(1, color=SEC, lw=1)
    ax.text(1, 1.0, "연간 변화만큼", transform=ax.get_xaxis_transform(), fontsize=7.5, color=SEC, ha="center", va="bottom")
    ax.set_yticks(pos, lab, fontsize=8.5, color=INK)
    ax.set_ylim(pos[-1] + 0.6, heads[0][0] - 0.5)
    ax.set_xlim(0, max(allx) * 1.15)
    ax.set_xlabel("최소 탐지 효과 ÷ 12개월 변화의 표준편차")
    ax.tick_params(axis="y", length=0)
    fig.savefig(out("08_detectability.png"))
    NUM["fig8"] = {"below_1": nlt, "of": {t: len(r12[t]) for t in types},
                   "indicators": {t: {o: {"mde3": A[t]["main"][o]["mde"][i3], "mde12": A[t]["main"][o]["mde"][i12], "sd3": sd3[o], "sd12": sd12[o],
                                          "ratio3": r3[t][o], "ratio12": r12[t][o], "n_min": min(A[t]["main"][o]["n"]), "n_max": max(A[t]["main"][o]["n"])}
                                      for o in A[t]["main"]} for t in types}}
    print("그림 8 %.1fs" % (time.time() - t0))

    # ================= 9. 세 번의 큰 사건 후 경로 =================
    KS = list(range(-3, 13))
    ECOL = {"2008": GRAY, "2020": BLUE, "2022": ORANGE}
    P9 = {i: {} for i in AGt}
    for i in AGt:
        v = agent_level(i)
        for e_, _l, y_, _h in EVT:
            E = pd.Timestamp(e_ + "-01")
            p0 = at(v, E, -1)
            P9[i][e_] = np.array([at(v, E, k) - p0 for k in KS])
    k_c = []
    for e_, *_ in EVT:
        pc = P9["kr_ccsi"][e_][3:]
        assert not np.all(np.isnan(pc)), e_
        k_c.append(int(np.nanargmin(pc)))
    title = "소비자심리지수가 사건 달부터 12개월 안에 가장 낮았던 때는 사건 후 %s개월째다" % "·".join(map(str, k_c))
    sub = ("사건 달(0)의 직전 달 대비 변화: 로그 변환 지표는 100·ln 차이(%), 나머지는 차이(지수는 p, 금리·비율은 %p). 계절성이 있는 지표는 STL(주기 12, robust)로 계절 성분을 뺀 뒤 계산(그림용). "
           "데이터가 없는 달은 선을 끊었다(소비자심리지수는 2008-07부터). 세 사건은 성격이 다르다. 평균이나 예측이 아니라 기록이다.")
    W = 10.4
    leg = [Line2D([], [], color=ECOL[y_], lw=2, label="%s(%s)" % (y_, l_)) for _e, l_, y_, _h in EVT]
    fig = frame(W, top_in(W, title, sub, 0.3) + 6.2, title, sub, SRC, legend=leg, left=0.65, right=0.3, bottom=0.8, pad=0.3, wspace=0.32, hspace=0.55)
    axs = fig.subplots(3, 3)
    for k, (ax, i) in enumerate(zip(axs.flat, AGt)):
        style(ax, "y")
        ax.axhline(0, color=SEC, lw=0.9)
        ax.axvline(0, color=SEC, lw=0.9, ls=":")
        ends = []
        for e_, _l, y_, _h in EVT:
            ax.plot(KS, P9[i][e_], color=ECOL[y_], lw=1.7)
            if not np.isnan(P9[i][e_][-1]):
                ends.append((P9[i][e_][-1], y_))
        lo_, hi_ = ax.get_ylim()
        if ends:
            for y_adj, (y_end, y_) in zip(spread([e[0] for e in ends], 0.17 * (hi_ - lo_)), ends):
                ax.plot([12, 12.6], [y_end, y_adj], color=GRAY, lw=0.6, clip_on=False)
                ax.text(12.8, y_adj, y_, fontsize=7.5, color=INK, va="center")
        ax.set_xlim(-3.3, 16.5)
        ax.set_xticks([-3, 0, 6, 12])
        ax.set_title("%s (%s)" % (nm(i), uout(i)), fontsize=8.8, color=INK, loc="left", pad=6)
        if k >= 6:
            ax.set_xlabel("사건 달 기준 개월")
    fig.savefig(out("09_episodes.png"))
    ex9 = {}
    for i in AGt:
        ex9[i] = {}
        for e_, *_ in EVT:
            p = P9[i][e_]
            w = p[3:]
            ex9[i][e_] = {"path": dict(zip(KS, p.tolist())),
                          "min": None if np.all(np.isnan(w)) else float(np.nanmin(w)), "min_k": None if np.all(np.isnan(w)) else int(np.nanargmin(w)),
                          "max": None if np.all(np.isnan(w)) else float(np.nanmax(w)), "max_k": None if np.all(np.isnan(w)) else int(np.nanargmax(w))}
    NUM["fig9"] = {"events": [e_[0] for e_ in EVT], "ks": KS, "agents": ex9, "ccsi_trough_k": dict(zip([e_[0] for e_ in EVT], k_c)),
                   "interpolated_months": {k: v for k, v in FILL.items() if v}}
    print("그림 9 %.1fs" % (time.time() - t0))

    # ================= 10. 환율과 외환보유액 =================
    dx = tr("kr_fx", mser(obs("kr_fx"))).diff().loc[x0:]
    dy = tr("kr_fxres", mser(obs("kr_fxres"))).diff().loc[x0:]
    df = pd.concat([dx, dy], axis=1, keys=["x", "y"], sort=False).dropna()
    n10 = len(df)
    assert n10 > 100, n10
    b10, a10 = np.polyfit(df["x"], df["y"], 1)
    r10 = float(df["x"].corr(df["y"]))
    thr = float(df["x"].abs().quantile(0.95))
    hi = df[df["x"].abs() >= thr]
    lab10 = hi.reindex(hi["x"].abs().sort_values(ascending=False).index).head(5)
    if abs(r10) < 0.1:
        title = "원/달러 환율 변화와 외환보유액 변화 사이에 뚜렷한 상관은 없다(상관 %.2f)" % r10
    else:
        title = "원/달러 환율이 오른 달에 외환보유액은 %s(상관 %.2f)" % ("줄어드는 쪽이다" if r10 < 0 else "늘어나는 쪽이다", r10)
    sub = ("월간 변화(100·Δln), 2000-01 이후 %d개월. 파랑 = 환율 변화의 절댓값이 상위 5%%(|x| ≥ %.1f%%)인 달, 연-월 라벨은 그 가운데 가장 큰 5개. 직선 = 최소제곱. "
           "한계: 달러가 강해지면 다른 통화 자산의 달러 환산액도 줄어든다. 개입만의 효과가 아니다." % (n10, thr))
    W = 8.6
    fig = frame(W, top_in(W, title, sub, 0.3) + 4.9, title, sub, SRC, left=0.85, right=0.4, bottom=0.7, pad=0.3)
    ax = style(fig.subplots(1, 1), "both")
    rest_ = df.drop(hi.index)
    ax.plot(rest_["x"], rest_["y"], "o", color=GRAY, ms=3.6, alpha=0.7, mew=0)
    ax.plot(hi["x"], hi["y"], "o", color=BLUE, ms=5, mew=0)
    xs_ = np.array([df["x"].min(), df["x"].max()])
    ax.plot(xs_, a10 + b10 * xs_, color=INK, lw=1.4)
    ax.axhline(0, color=SEC, lw=0.8)
    ax.axvline(0, color=SEC, lw=0.8)
    for k, (d_, r_) in enumerate(lab10.iterrows()):
        ax.annotate(d_.strftime("%Y-%m"), (r_["x"], r_["y"]), xytext=(6, 6 if k % 2 == 0 else -11), textcoords="offset points", fontsize=7.5, color=INK)
    ax.text(0.02, 0.97, "기울기 %.2f, 상관 %.2f\nn = %d" % (b10, r10, n10), transform=ax.transAxes, fontsize=8.5, color=INK, va="top",
            bbox=dict(fc="#ffffff", ec="none", pad=2))
    ax.set_xlabel("원/달러 환율 월간 변화(%)")
    ax.set_ylabel("외환보유액 월간 변화(%)")
    fig.savefig(out("10_fx_reserves.png"))
    NUM["fig10"] = {"n": n10, "corr": r10, "slope": float(b10), "intercept": float(a10), "threshold_abs_x": thr, "highlighted_n": len(hi),
                    "labelled": [{"month": d_.strftime("%Y-%m"), "x": r_["x"], "y": r_["y"]} for d_, r_ in lab10.iterrows()]}
    print("그림 10 %.1fs" % (time.time() - t0))

    with open(os.path.join(HERE, "numbers.json"), "w") as f:
        json.dump(rd(NUM), f, ensure_ascii=False, indent=1)
    print("전체 %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
