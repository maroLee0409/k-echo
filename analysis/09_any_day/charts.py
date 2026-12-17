"""9단계 비사건일 대조: 변동성 반영이 판별하는 것이 "사건 후의 큰 폭 변동"인가 "전체 관측일의 큰 폭 변동"인가. 그림 10장과 numbers.json.

실행(저장소 루트에서, 프로젝트 환경은 건드리지 않는다):
  uv run --no-project --with matplotlib --with pandas --with statsmodels python -B analysis/09_any_day/charts.py \
      [--artifact 모형산출물_id]
DB·산출물은 읽기만 한다. 전체 관측일 모형·기저율·워크포워드 추정·평가는 kecho.big의 prep·days·past_share·walk_x·score_x·plain·rows·walk·score·auc·cluster_t만 쓰고
(같은 계산을 다시 짜지 않는다), 그림 도구(heat·grid·col_heads·rd·top_in·plim·mean)는 7단계 charts.py를 불러 쓴다.
용어: 전체 관측일 = 사건이 있든 없든 모든 관측일, 사건일 = 어떤 사건의 직전 관측일, 기저율 = 그날까지 윈도우가 끝난 모든 날 가운데 큰 폭 변동의 비율,
전체 관측일 모형 = 모든 날로 추정한 [1, 변동성 지표] 로지스틱, 사건 더미 = 유형별 사건일 더미를 더한 모형.
"""
import argparse
import bisect
import importlib.util
import json
import os
import sys
import time
import warnings
from collections import Counter
from datetime import date as Date
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
warnings.simplefilter("ignore")

from common import BLUE, GRAY, INK, ORANGE, SEC, open_data, style
import numpy as np
from matplotlib.lines import Line2D

from kecho import big, echo, events

_sp = importlib.util.spec_from_file_location("charts07", os.path.join(os.path.dirname(HERE), "07_big_moves", "charts.py"))
C7 = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(C7)   # 07은 main을 __main__ 아래에 막아 뒀다
rd, heat, grid, col_heads, plim, mean, cm = C7.rd, C7.heat, C7.grid, C7.col_heads, C7.plim, C7.mean, C7.cm

T, GAPD, MINP = big.T_STAR, echo.GAP["daily"], echo.MIN_PAST
DRAWS = 200            # 플라시보 사건 추출 횟수
SEED = 20260           # 플라시보 사건 시드(시계마다 SEED + h)
MIN_CELL = 10          # 곡선·보정 그림에서 점을 찍는 데 필요한 최소 날 수(그림 표시용, 데이터로 고른 값이 아니다)
EDG = [0.0, 0.1, 0.2, 0.3, 0.5, 1.0]   # 보정 구간(7단계 그림 7과 같다)
CRISIS = (("2008-09", "2009-06"), ("2020-02", "2020-06"))
ck = lambda c: "%s_%d" % c   # noqa: E731
star = lambda t: "*" if t is not None and abs(t) >= T else ""   # noqa: E731
fm = lambda x, f="%.1f": (f % x) if x is not None else "—"   # noqa: E731


def crisis(pre):
    return any(a <= pre[:7] <= b for a, b in CRISIS)


def summ(xs, f="%+.1f"):
    """값 목록의 (평균, 최소, 최대) 글자. 값이 없으면 —."""
    xs = [x for x in xs if x is not None]
    return (f % float(np.mean(xs)), f % min(xs), f % max(xs)) if xs else ("—", "—", "—")


def main():
    t0 = tic = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact", default="current")
    mid, art, con = open_data(ap.parse_args().artifact)
    assert "echo" in art, "산출물에 echo 블록이 없다(스키마 8 이상 산출물이 필요하다)"
    blk = art["echo"]
    ART = (blk.get("big") or {}).get("plain")
    if not ART:
        print("산출물에 echo.big.plain이 없다(스키마 11 이상 산출물이 필요하다)")
        return
    WHEN = art["data_asof"]
    fig_dir = os.path.join(HERE, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    out = lambda n: os.path.join(fig_dir, n)   # noqa: E731
    NUM = {"generated_by": "analysis/09_any_day/charts.py"}

    def lap(n):
        nonlocal tic
        print("그림 %s %.1fs" % (n, time.time() - tic))
        tic = time.time()

    TT = blk["types"]
    TY = list(TT)
    SH = {t: TT[t]["label"].split("(")[0].strip() for t in TY}
    OD = blk["outcomes"]["daily"]
    SER, HS = list(big.SERIES), list(big.HS)
    CELLS = [(s, h) for s in SER for h in HS]
    SL = {s: OD[s]["label"] for s in SER}
    CN = {c: "%s %d영업일" % (SL[c[0]], c[1]) for c in CELLS}
    HCOLS = ["%d일" % h for s in SER for h in HS]
    sers = [SL[s] for s in SER]
    RK = TY + ["all"]
    RNAME = [SH[t] for t in TY] + ["전체 사건일"]
    LW = lambda names: 0.14 * max(len(x) for x in names) + 0.65   # noqa: E731
    SRC = "자료: " + ", ".join(dict.fromkeys(C7.SRC_T[t] for t in TY if t in C7.SRC_T)) + ", 한국은행 ECOS. 산출물 %s" % mid
    DEF = ("전체 관측일 = 사건이 있든 없든 모든 관측일(비사건일만이 아니다). 사건일 = 어떤 사건의 직전 관측일. "
           "큰 폭 변동 = 그날 종가에서 h영업일 후까지 |변화|가 임계값(지난 %d개 h영업일 |변화|의 %.0f%% 분위)을 넘는 것. 변동성 지표 = ln(최근 변동성·√h ÷ 임계값). "
           "기저율 = 그날까지 윈도우가 종료된 전체 관측일 가운데 큰 폭 변동의 비율((큰 폭 변동 수+0.5)÷(날 수+1)). "
           "전체 관측일 모형 = 전체 관측일로 워크포워드 추정한 [1, 변동성 지표] 로지스틱(앞선 날 %d일 이상이 쌓인 후부터, 학습 행이 %d일 늘 때마다 다시 추정한다), "
           "사건 더미를 더한 모형 = 거기에 유형별 사건일 더미 %d개를 더한 모형(사건 더미의 계수는 0 쪽으로 축소해 추정한다(능형 %g, 데이터로 고른 값이 아니다)). 차이 = 사건일의 실제 큰 폭 변동 비율 − 전체 관측일 모형이 예측한 비율(%%p). "
           "브라이어 점수 = (확률 − 실현값)²의 평균, 변화율(%%) = 100·(새 − 기준) ÷ 기준, 음수 = 새 모형이 낫다. t는 분기 단위 군집 강건 t, * = |t| ≥ %.2f(다중검정 보정 없음). "
           "비사건일의 5영업일 윈도우에는 다른 사건이 든 날이 많고, 다루지 않는 공표가 있는 날도 전체 관측일에 들어 있다."
           % (big.WIN, 100 * big.Q, big.MIN_DAYS, big.STEP, len(TY), big.RIDGE_EV, T))

    # ---------- 데이터·계산 ----------
    raw, _ = events.apply(events.load(con, WHEN), events.review(con))
    pp = big.prep(raw)
    RR = big.rows(blk, pp, "regime")
    REG = {c: (big.walk(RR[c])[0] if RR.get(c) else []) for c in CELLS}
    pl, look = big.plain(blk, pp, REG)
    lap("준비(prep·rows·walk·plain)")

    # 문서의 숫자와 화면의 숫자가 같은지: 다시 계산한 check 전체를 산출물의 echo.big.plain.check와 재귀로 비교한다
    # (숫자는 산출물의 반올림 자릿수에 맞춘 허용 오차, bool·None·문자열·키 집합은 정확히)
    tol = 0.5 * 10 ** -echo.DIGITS + 1e-9
    AGREE = {"leaves": 0, "failed": []}

    def norm(x):
        if isinstance(x, (bool, np.bool_)):
            return bool(x)
        if isinstance(x, (int, np.integer)):
            return int(x)
        if isinstance(x, (float, np.floating)):
            return None if not np.isfinite(x) else float(x)
        if isinstance(x, tuple):
            return list(x)
        return x

    def agree(path, a, b):
        a, b = norm(a), norm(b)
        if isinstance(a, dict) or isinstance(b, dict):
            if not (isinstance(a, dict) and isinstance(b, dict)) or set(a) != set(b):
                AGREE["leaves"] += 1
                AGREE["failed"].append({"path": path, "why": "키 집합", "script": sorted(a) if isinstance(a, dict) else a, "artifact": sorted(b) if isinstance(b, dict) else b})
                return
            for k_ in a:
                agree(path + "/" + str(k_), a[k_], b[k_])
        elif isinstance(a, list) or isinstance(b, list):
            if not (isinstance(a, list) and isinstance(b, list)) or len(a) != len(b):
                AGREE["leaves"] += 1
                AGREE["failed"].append({"path": path, "why": "목록 길이", "script": a, "artifact": b})
                return
            for i_, (x, y) in enumerate(zip(a, b)):
                agree("%s[%d]" % (path, i_), x, y)
        else:
            AGREE["leaves"] += 1
            if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None or isinstance(a, str) or isinstance(b, str):
                good = type(a) is type(b) and a == b
            else:
                good = abs(a - b) <= tol
            if not good:
                AGREE["failed"].append({"path": path, "why": "값", "script": a, "artifact": b})
    agree("check", pl["check"], ART["check"])
    NUM["agreement"] = {"tolerance": tol, "all_ok": not AGREE["failed"], "checked": AGREE["leaves"], "failed_count": len(AGREE["failed"]), "failed": AGREE["failed"][:20]}
    assert NUM["agreement"]["all_ok"], "스크립트의 전체 관측일 모형 점수가 산출물 echo.big.plain.check와 다르다(%d곳): %s" % (len(AGREE["failed"]), AGREE["failed"][:5])

    DAYS = {c: sorted(look.get(c, {}).values(), key=lambda r: r["pre"]) for c in CELLS}
    ok = lambda r: r["y"] is not None and r.get("pa") is not None and r.get("px") is not None and r.get("pc") is not None   # noqa: E731
    EVAL = {c: [r for r in DAYS[c] if ok(r)] for c in CELLS}
    sel = lambda c, rk: [r for r in EVAL[c] if (bool(r["ev"]) if rk == "all" else rk in r["ev"])]   # noqa: E731
    qtr = big._quarter
    yr = lambda pre: pre[:4]   # noqa: E731

    def evstat(rs, grp=qtr):
        """사건일 행 rs(y·pc·pa·px가 있는 행)의 요약. n이 MIN_EVENTS 미만이면 None."""
        if len(rs) < events.MIN_EVENTS:
            return None
        sx = big.score_x(rs, {"a": "pa", "x": "px"}, [("x", "a")])
        if sx is None:
            return None
        gs = [grp(r["pre"]) for r in rs]
        y = np.array([r["y"] for r in rs], float)
        pc, pa, px = (np.array([r[k] for r in rs], float) for k in ("pc", "pa", "px"))
        b = sx["brier"]
        # t(사건 더미 추가) = score_x의 x_a와 같은 식((x − y)² − (a − y)²)을 같은 군집 gs로 구한다. 분기 단위 군집이면 score_x의 값과 같다.
        return {"n": len(rs), "rate": float(y.mean()), "mean_pc": float(pc.mean()), "mean_pa": float(pa.mean()),
                "gap_pc": 100 * float((y - pc).mean()), "t_pc": big.cluster_t(y - pc, gs),
                "excess": 100 * float((y - pa).mean()), "t_excess": big.cluster_t(y - pa, gs),
                "brier_a": b["a"], "brier_x": b["x"], "change_pct": (100 * (b["x"] - b["a"]) / b["a"]) if b["a"] else None, "t_xa": big.cluster_t((px - y) ** 2 - (pa - y) ** 2, gs)}
    ST = {(rk, c): evstat(sel(c, rk)) for rk in RK for c in CELLS}
    ev_pre = {c: ([EVAL[c][0]["pre"], EVAL[c][-1]["pre"]] if EVAL[c] else [None, None]) for c in CELLS}
    allpre = sorted(p for c in CELLS for p in ev_pre[c] if p)
    NUM["config"] = {"artifact": mid, "data_asof": WHEN, "q": big.Q, "win": big.WIN, "min_days": big.MIN_DAYS, "step": big.STEP, "t_star": T, "min_events": events.MIN_EVENTS,
                     "ridge_ev": big.RIDGE_EV, "min_past": MINP, "gap_days": GAPD, "draws": DRAWS, "seed": SEED, "hs": HS, "series": SER, "series_labels": SL, "types": TY,
                     "evaluated_first_pre": allpre[0] if allpre else None, "evaluated_last_pre": allpre[-1] if allpre else None,
                     "evaluated_period_by_cell": {ck(c): ev_pre[c] for c in CELLS}, "min_cell_display": MIN_CELL}
    NUM["definitions"] = {"any_day": "사건이 있든 없든 전체 관측일", "event_day": "어떤 사건의 직전 관측일", "base_share": "그날까지 윈도우가 종료된 전체 관측일 가운데 큰 폭 변동의 비율, (큰 폭 변동 수+0.5)÷(날 수+1)",
                          "any_day_model": "전체 관측일로 워크포워드 추정한 로지스틱 [1, v]", "event_flag_model": "[1, v, 유형별 사건일 더미]", "excess": "사건일의 실제 큰 폭 변동 비율 − 전체 관측일 모형 평균 확률(%p)",
                          "brier_change_pct": "100×(새 − 기준) ÷ 기준, 음수 = 새 모형이 낫다", "text": DEF}
    NUM["check"] = pl["check"]
    NUM["step7"] = {}
    for c in CELLS:
        x = big.score(REG[c])
        NUM["step7"][ck(c)] = None if x is None else {"n": x["n"], "rate": x["rate"], "brier_m0": x["brier"]["m0"], "brier_m1": x["brier"]["m1"],
                                                       "skill_m1_vs_m0": (100 * (1 - x["brier"]["m1"] / x["brier"]["m0"])) if x["brier"]["m0"] else None, "t_m1_m0": x["t"]["m1_m0"]}
    lap("평가 표본")

    def two(W, nr, title, sub, left, ratios=None, row_h=0.5, pad=1.0, bottom=0.4):
        return grid(W, 1, 2, row_h * nr, left, 0.3, 0.4, 0.1, title, sub, SRC, pad=pad, bottom=bottom)

    def heat_page(fname, W, M, Mk, rows, title, sub, center, lim, fmt, cmap=cm, row_h=0.5, pad=0.9):
        fig, axs = grid(W, 1, 1, row_h * len(rows), LW(rows), 0.3, 0.1, 0.1, title, sub, SRC, pad=pad, bottom=0.4)
        heat(axs[0][0], M, HCOLS, center, lim, rows=rows, marks=Mk, fmt=fmt, fs=8, cmap=cmap)
        col_heads(axs[0][0], sers, len(HS))
        fig.savefig(out(fname))

    cellmat = lambda f: [[(None if (x := ST[(rk, c)]) is None else f(x)) for c in CELLS] for rk in RK]   # noqa: E731
    cellmk = lambda key: [[("" if (x := ST[(rk, c)]) is None else star(x[key])) for c in CELLS] for rk in RK]   # noqa: E731
    cellnum = lambda x: None if x is None else {k: x.get(k) for k in ("n", "rate", "mean_pc", "mean_pa", "gap_pc", "t_pc", "excess", "t_excess", "brier_a", "brier_x", "change_pct", "t_xa")}   # noqa: E731
    allrow = lambda key: [ST[("all", c)][key] for c in CELLS if ST[("all", c)] is not None and ST[("all", c)][key] is not None]   # noqa: E731
    nsig = lambda key: sum(abs(x) >= T for x in allrow(key))   # noqa: E731

    # ================= 1. 날의 구성 =================
    f0 = SER[0]
    P1 = {}
    for h in HS:
        rs = EVAL[(f0, h)]
        n_ = len(rs)
        ev_t = {t: sum(t in r["ev"] for r in rs) for t in TY}
        ev_all = sum(bool(r["ev"]) for r in rs)
        both = sum(bool(r["ev"]) and r["mid"] for r in rs)
        mid_only = sum((not r["ev"]) and r["mid"] for r in rs)
        P1[h] = {"n": n_, "event_by_type": ev_t, "event_any": ev_all, "event_and_mid": both, "mid_only": mid_only, "neither": n_ - ev_all - mid_only}
    p5 = P1[HS[-1]]
    names1 = [SH[t] + " 사건일" for t in TY] + ["전체 사건일(겹치면 한 번)", "비사건일, 윈도우 안에 다른 사건", "둘 다 아닌 날"]
    title = "%s %d영업일 조합에서 평가한 %d일 가운데 사건일은 %d일(%.1f%%)이고, 사건일은 아니나 윈도우 안에 다른 사건이 든 날은 %d일(%.1f%%)이다" % (
        SL[f0], HS[-1], p5["n"], p5["event_any"], 100 * p5["event_any"] / max(p5["n"], 1), p5["mid_only"], 100 * p5["mid_only"] / max(p5["n"], 1))
    sub = ("%s의 시계별 평가에 쓰인 날(전체 관측일 모형의 확률이 나온 날)을 사건일(유형별, 한 날에 유형이 둘 이상일 수 있어 합이 전체와 다르다), 사건일은 아니나 윈도우 안에 다른 사건이 시작하는 날, 둘 다 아닌 날로 나눴다. "
           "1영업일 윈도우에는 다른 사건이 들 수 없다. 나머지 두 시장 조합의 날 수는 numbers.json에 있다. %s" % (SL[f0], DEF))
    W = 12.6
    fig, axs = two(W, len(names1), title, sub, LW(names1), row_h=0.46, pad=0.6, bottom=0.8)
    for ax, h in zip(axs[0], HS):
        style(ax, "x")
        p = P1[h]
        vals = [p["event_by_type"][t] for t in TY] + [p["event_any"], p["mid_only"], p["neither"]]
        cols = [BLUE] * (len(TY) + 1) + [ORANGE, GRAY]
        for i, (v_, c_) in enumerate(zip(vals, cols)):
            ax.barh(i, v_, color=c_, height=0.55)
            ax.text(v_ + p["n"] * 0.01, i, "%d일(%.1f%%)" % (v_, 100 * v_ / max(p["n"], 1)), va="center", fontsize=7.5, color=INK)
        ax.set_ylim(len(vals) - 0.5, -0.5)
        ax.set_xlim(0, max(max(vals), 1) * 1.3)
        ax.set_title("%s %d영업일: 평가한 날 %d일" % (SL[f0], h, p["n"]), fontsize=9.5, color=INK, loc="left", pad=6)
        ax.set_xlabel("날 수")
        if ax is axs[0][0]:
            ax.set_yticks(range(len(vals)), names1, color=INK, fontsize=8.5)
        else:
            ax.set_yticks([])
    fig.savefig(out("01_days.png"))
    NUM["fig1"] = {"series": f0, "by_h": {str(h): P1[h] for h in HS},
                   "all_cells": {ck(c): {"n": len(EVAL[c]), "event_any": sum(bool(r["ev"]) for r in EVAL[c]), "mid_only": sum((not r["ev"]) and r["mid"] for r in EVAL[c]),
                                         "event_and_mid": sum(bool(r["ev"]) and r["mid"] for r in EVAL[c]),
                                         "event_by_type": {t: sum(t in r["ev"] for r in EVAL[c]) for t in TY}} for c in CELLS}}
    lap(1)

    # ================= 2. 단순 차이 =================
    M2, M3 = cellmat(lambda x: x["gap_pc"]), cellmat(lambda x: x["excess"])
    lim23 = plim(M2 + M3, 2.0)   # 02와 03이 같은 색 범위
    a2 = summ(allrow("gap_pc"))
    title = "사건일의 큰 폭 변동 비율 − 기저율은 %d개 조합 평균 %s%%p(조합별 %s~%s)이고, |t| ≥ %.2f인 조합은 %d개 가운데 %d개다" % (
        len(allrow("gap_pc")), a2[0], a2[1], a2[2], T, len(allrow("t_pc")), nsig("t_pc"))
    sub = ("셀 안 숫자 = 그 유형 사건일의 실제 큰 폭 변동 비율 − 기저율(그날까지 윈도우가 종료된 전체 관측일 가운데 큰 폭 변동의 비율)의 평균(%%p). 빨강 = 사건일이 기저율보다 더 자주 크게 움직였다. "
           "변동성은 통제하지 않은 단순 차이다(그림 3과 같은 색 범위). 평가 사건일이 %d일 미만인 조합은 비웠다(—). %s" % (events.MIN_EVENTS, DEF))
    heat_page("02_raw_gap.png", 12.6, M2, cellmk("t_pc"), RNAME, title, sub, 0, lim23, "%+.1f")
    NUM["fig2"] = {"cells": {rk: {ck(c): cellnum(ST[(rk, c)]) for c in CELLS} for rk in RK}, "all_row_mean_gap_pp": mean(allrow("gap_pc")), "all_row_cells_sig": nsig("t_pc"), "color_limit": lim23}
    lap(2)

    # ================= 3. 변동성을 통제한 차이 =================
    a3 = summ(allrow("excess"))
    title = "변동성을 통제한 뒤 사건일의 차이(실제 − 전체 관측일 모형)는 %d개 조합 평균 %s%%p(조합별 %s~%s)이고, |t| ≥ %.2f인 조합은 %d개 가운데 %d개다" % (
        len(allrow("excess")), a3[0], a3[1], a3[2], T, len(allrow("t_excess")), nsig("t_excess"))
    sub = ("셀 안 숫자 = 그 유형 사건일의 실제 큰 폭 변동 비율 − 전체 관측일 모형이 예측한 평균 확률(%%p, 전체 관측일로 워크포워드 추정한 [1, 변동성 지표] 모형). 빨강 = 같은 변동성의 전체 관측일보다 사건일이 더 자주 크게 움직였다. "
           "그림 2와 같은 색 범위. 평가 사건일이 %d일 미만인 조합은 비웠다(—). %s" % (events.MIN_EVENTS, DEF))
    heat_page("03_excess.png", 12.6, M3, cellmk("t_excess"), RNAME, title, sub, 0, lim23, "%+.1f")
    NUM["fig3"] = {"cells": {rk: {ck(c): cellnum(ST[(rk, c)]) for c in CELLS} for rk in RK}, "all_row_mean_excess_pp": mean(allrow("excess")), "all_row_cells_sig": nsig("t_excess"),
                   "types_cells_sig": sum(1 for t in TY for c in CELLS if ST[(t, c)] and ST[(t, c)]["t_excess"] is not None and abs(ST[(t, c)]["t_excess"]) >= T),
                   "types_cells_with_value": sum(1 for t in TY for c in CELLS if ST[(t, c)] and ST[(t, c)]["t_excess"] is not None)}
    lap(3)

    # ================= 4. 변동성 구간별 큰 폭 변동 비율 =================
    DEC = {}
    for c in CELLS:
        rs = [r for r in DAYS[c] if r["y"] is not None]
        v = np.array([r["v"] for r in rs], float)
        y = np.array([r["y"] for r in rs], float)
        isev = np.array([bool(r["ev"]) for r in rs])
        edges = np.quantile(v, np.linspace(0, 1, 11)[1:-1])
        di = np.searchsorted(edges, v, side="right")
        d = {"n": len(rs), "n_event": int(isev.sum()), "overall": float(y.mean()), "event": [], "other": [], "n_event_bin": [], "n_other_bin": []}
        for i in range(10):
            me, mo = (di == i) & isev, (di == i) & ~isev
            d["n_event_bin"].append(int(me.sum()))
            d["n_other_bin"].append(int(mo.sum()))
            d["event"].append(float(y[me].mean()) if me.sum() >= MIN_CELL else None)
            d["other"].append(float(y[mo].mean()) if mo.sum() >= MIN_CELL else None)
        DEC[c] = d
    top_e = [DEC[c]["event"][9] for c in CELLS]
    top_o = [DEC[c]["other"][9] for c in CELLS]
    bot_e = [DEC[c]["event"][0] for c in CELLS]
    bot_o = [DEC[c]["other"][0] for c in CELLS]
    pct = lambda xs: summ([None if x is None else 100 * x for x in xs], "%.0f")   # noqa: E731
    cnt4 = [sum(v is not None for v in l) for l in (top_e, top_o, bot_e, bot_o)]
    nc4 = str(cnt4[0]) if len(set(cnt4)) == 1 else "%d~%d" % (min(cnt4), max(cnt4))
    title = "변동성 지표 가장 높은 10분위의 큰 폭 변동 비율은 사건일 %s~%s%%, 비사건일 %s~%s%%이고, 가장 낮은 10분위는 사건일 %s~%s%%, 비사건일 %s~%s%%다(값이 있는 %s개 조합의 범위)" % (
        pct(top_e)[1], pct(top_e)[2], pct(top_o)[1], pct(top_o)[2], pct(bot_e)[1], pct(bot_e)[2], pct(bot_o)[1], pct(bot_o)[2], nc4)
    sub = ("전체 관측일(h영업일 후 값이 있는 날)을 변동성 지표의 10분위(1 = 가장 낮음)로 나눠, 구간마다 사건일(파랑)과 비사건일(회색)의 큰 폭 변동 비율(%%). "
           "같은 변동성 구간에서 두 선이 겹치면 사건일의 큰 폭 변동은 변동성으로 설명된다. 구간 안 날이 %d일 미만이면 점을 찍지 않았다(조합별 날 수는 numbers.json). 점선 = 그 조합 전체 관측일의 비율. %s" % (MIN_CELL, DEF))
    W = 11.4
    legend = [Line2D([], [], marker="o", color=BLUE, lw=1.2, ms=4, label="사건일"), Line2D([], [], marker="o", color=GRAY, lw=1.2, ms=4, label="비사건일")]
    fig, axs = grid(W, len(HS), len(SER), 2.2, 0.8, 0.3, 0.45, 0.65, title, sub, SRC, pad=0.3, bottom=0.8, legend=legend)
    nanl = lambda xs: [np.nan if x is None else 100 * x for x in xs]   # noqa: E731
    ymax = 100 * 1.1 * max([x for c in CELLS for x in DEC[c]["event"] + DEC[c]["other"] if x is not None] or [0.5])
    for i, h in enumerate(HS):
        for j, s in enumerate(SER):
            ax = style(axs[i][j], "y")
            c = (s, h)
            for key, col, lab in (("event", BLUE, "사건일"), ("other", GRAY, "비사건일")):
                ys = nanl(DEC[c][key])
                ax.plot(range(1, 11), ys, "-o", color=col, lw=1.2, ms=3.5, mew=0)
                if i == 0 and j == 0:
                    last = [(k, y_) for k, y_ in enumerate(ys, 1) if np.isfinite(y_)]
                    if last:
                        ax.annotate(lab, last[-1], xytext=(4, 0), textcoords="offset points", fontsize=7, color=INK, va="center")
            ax.axhline(100 * DEC[c]["overall"], color=SEC, ls="--", lw=0.8)
            ax.set_ylim(0, ymax)
            ax.set_xlim(0.5, 11.6)
            ax.set_xticks(range(1, 11))
            ax.set_title(CN[c], fontsize=9, color=INK, loc="left", pad=6)
            if i == len(HS) - 1:
                ax.set_xlabel("변동성 지표의 10분위(1 = 가장 낮음)")
            if j == 0:
                ax.set_ylabel("큰 폭 변동 비율(%)")
    fig.savefig(out("04_curve.png"))
    NUM["fig4"] = {"cells": {ck(c): DEC[c] for c in CELLS}, "top_decile_event": top_e, "top_decile_other": top_o, "bottom_decile_event": bot_e, "bottom_decile_other": bot_o}
    lap(4)

    D0 = big.days(blk, pp)

    def fitrows(rs, rv=big.RIDGE_EV):
        """일 행 rs(pre 순)에 기저율 pc, 전체 관측일 모형 pa, 사건 더미 모형 px를 big 함수로 붙인 새 행 목록."""
        if not rs:
            return []
        pre, post = [r["pre"] for r in rs], [r["post"] for r in rs]
        y = np.array([np.nan if r["y"] is None else r["y"] for r in rs], float)
        XA = np.array([[1.0, r["v"]] for r in rs], float)
        XX = np.array([[1.0, r["v"]] + [float(t in r["ev"]) for t in TY] for r in rs], float)
        pa = big.walk_x(XA, y, pre, post)[0]
        px = big.walk_x(XX, y, pre, post, ridge=np.array([1e-6, 1e-6] + [rv] * len(TY)))[0]
        pc = big.past_share([r["y"] for r in rs], pre, post)
        return [{**r, "pc": c_, "pa": a_, "px": x_} for r, c_, a_, x_ in zip(rs, pc, pa, px)]

    def fitall(Dv, flt=None, rv=big.RIDGE_EV):
        return {c: fitrows([r for r in Dv.get(c, []) if flt is None or flt(r)], rv) for c in CELLS}
    # 능형 민감도(숫자만): 같은 행에서 사건 더미 모형만 능형을 바꿔 다시 추정한다. 1.0은 기본(ST)
    RV = (0.1, big.RIDGE_EV, 10.0)
    SENS = {}
    for rv in RV:
        if rv == big.RIDGE_EV:
            stv = {(rk, c): ST[(rk, c)] for rk in RK for c in CELLS}
        else:
            Fv = fitall(D0, rv=rv)
            stv = {}
            for c in CELLS:
                evr = [r for r in Fv[c] if r["ev"] and ok(r)]
                stv[("all", c)] = evstat(evr)
                for t in TY:
                    stv[(t, c)] = evstat([r for r in evr if t in r["ev"]])
        tt = [stv[(t, c)]["t_xa"] for t in TY for c in CELLS if stv[(t, c)] and stv[(t, c)]["t_xa"] is not None]
        ta = [stv[("all", c)]["t_xa"] if stv[("all", c)] else None for c in CELLS]
        SENS[rv] = {"t_xa_all_by_cell": {ck(c): t_ for c, t_ in zip(CELLS, ta)}, "all_cells_pass": sum(t_ is not None and t_ <= -T for t_ in ta),
                    "types_cells_pass": sum(x <= -T for x in tt), "types_cells_worse": sum(x >= T for x in tt), "types_cells_with_t": len(tt)}
    lap("능형 민감도")

    # ================= 5. 사건 더미를 더하면 브라이어 점수가 낮아지는가 =================
    M5 = cellmat(lambda x: x["change_pct"])
    t_xa = lambda x: x["t_xa"]   # noqa: E731
    pass5 = {rk: sum(1 for c in CELLS if ST[(rk, c)] and ST[(rk, c)]["t_xa"] is not None and ST[(rk, c)]["t_xa"] <= -T) for rk in RK}
    val5 = {rk: sum(1 for c in CELLS if ST[(rk, c)] and ST[(rk, c)]["t_xa"] is not None) for rk in RK}
    pt, vt = sum(pass5[t] for t in TY), sum(val5[t] for t in TY)
    worse5 = sum(1 for rk in RK for c in CELLS if ST[(rk, c)] and ST[(rk, c)]["t_xa"] is not None and ST[(rk, c)]["t_xa"] >= T)
    title = "사건 더미를 더해 전체 관측일 모형보다 브라이어 점수가 유의하게 낮아진(t ≤ −%.2f) 조합은 전체 사건일 %d개 가운데 %d개, 유형별 %d개 가운데 %d개다" % (T, val5["all"], pass5["all"], vt, pt)
    sub = ("셀 안 숫자 = 브라이어 점수 변화율(%%) = 100·(사건 더미를 더한 모형 − 전체 관측일 모형) ÷ 전체 관측일 모형, 파랑 = 사건 더미가 브라이어 점수를 낮춘다. 두 모형을 같은 사건일 행에서, 전체 관측일로 워크포워드 추정한 확률로 비교했다. "
           "유의하게 나빠진 조합(t ≥ %.2f)은 %d개. 사건 더미의 능형을 %s으로 바꾸면 전체 사건일에서 브라이어 점수가 유의하게 낮아지는 조합은 %s개(%d개 중)이다. 평가 사건일이 %d일 미만인 조합은 비웠다(—). %s"
           % (T, worse5, " / ".join("%g" % r for r in RV), " / ".join(str(SENS[r]["all_cells_pass"]) for r in RV), val5["all"], events.MIN_EVENTS, DEF))
    heat_page("05_event_flag.png", 12.6, M5, cellmk("t_xa"), RNAME, title, sub, 0, plim(M5, 2.0), "%+.1f")
    NUM["fig5"] = {"cells": {rk: {ck(c): cellnum(ST[(rk, c)]) for c in CELLS} for rk in RK}, "cells_passed": pass5, "cells_with_t": val5, "types_cells_passed": pt, "types_cells_with_t": vt,
                   "cells_worse_any_row": worse5,
                   "ridge_sensitivity": {"%g" % rv: SENS[rv] for rv in RV}}
    lap(5)

    # ================= 6. 사건으로 추정한 M1과 전체 관측일 모형 =================
    RK6 = TY + ["all"]
    RN6 = [SH[t] for t in TY] + ["전체(유형 합)"]
    V6 = {}
    for rk in RK6:
        for c in CELLS:
            rs = [{**r, "pa": (look.get(c, {}).get(r["pre"]) or {}).get("pa")} for r in REG[c] if rk == "all" or r["type"] == rk]
            sx = big.score_x(rs, {"m1": "p1", "a": "pa"}, [("a", "m1")])
            if sx is None or sx["n"] < events.MIN_EVENTS:
                V6[(rk, c)] = None
                continue
            b = sx["brier"]
            V6[(rk, c)] = {"n": sx["n"], "rate": sx["rate"], "brier_m1": b["m1"], "brier_a": b["a"], "change_pct": (100 * (b["a"] - b["m1"]) / b["m1"]) if b["m1"] else None, "t_a_m1": sx["t"]["a_m1"]}
    M6 = [[(None if V6[(rk, c)] is None else V6[(rk, c)]["change_pct"]) for c in CELLS] for rk in RK6]
    Mk6 = [[("" if V6[(rk, c)] is None else star(V6[(rk, c)]["t_a_m1"])) for c in CELLS] for rk in RK6]
    tv = lambda rk, c: None if V6[(rk, c)] is None else V6[(rk, c)]["t_a_m1"]   # noqa: E731
    a_better = sum(1 for c in CELLS if tv("all", c) is not None and tv("all", c) <= -T)
    m_better = sum(1 for c in CELLS if tv("all", c) is not None and tv("all", c) >= T)
    chg6 = summ([V6[("all", c)]["change_pct"] for c in CELLS if V6[("all", c)] is not None])
    title = "사건 행에서 전체 관측일 모형의 브라이어 점수는 사건으로 추정한 M1보다 %d개 조합 평균 %s%%이고, 전체 관측일 모형이 유의하게 나은 조합은 %d개, M1이 유의하게 나은 조합은 %d개다" % (
        sum(V6[("all", c)] is not None for c in CELLS), chg6[0], a_better, m_better)
    sub = ("셀 안 숫자 = 브라이어 점수 변화율(%%) = 100·(전체 관측일 모형 − M1) ÷ M1, 파랑 = 전체 관측일 모형이 낫다. M1 = 같은 유형 과거 사건 가운데 큰 폭 변동 비율과 변동성 지표를 사건만으로 워크포워드 추정한 7단계 모형. "
           "7단계의 평가 사건(국면 기준 행)에서 두 모형을 같은 행으로 비교했다(전체 관측일 모형 확률이 없는 사건은 제외한다). t는 두 브라이어 점수 차이(전체 관측일 모형 − M1)의 분기 단위 군집 t. "
           "평가 사건이 %d건 미만인 조합은 비웠다(—). %s" % (events.MIN_EVENTS, DEF))
    heat_page("06_vs_m1.png", 12.6, M6, Mk6, RN6, title, sub, 0, plim(M6, 2.0), "%+.1f")
    NUM["fig6"] = {"cells": {rk: {ck(c): V6[(rk, c)] for c in CELLS} for rk in RK6}, "all_row_cells_any_day_better": a_better, "all_row_cells_m1_better": m_better, "all_row_mean_change_pct": mean([V6[("all", c)]["change_pct"] for c in CELLS if V6[("all", c)]]),
                   "step7_skill_m1_vs_m0_official": {ck(c): (NUM["step7"][ck(c)] or {}).get("skill_m1_vs_m0") for c in CELLS}}
    lap(6)

    # ================= 7. 판별력 =================
    G7 = [("전체 관측일", lambda c: EVAL[c]), ("비사건일", lambda c: [r for r in EVAL[c] if not r["ev"]]), ("사건일(전체)", lambda c: sel(c, "all"))] + [(SH[t] + " 사건일", lambda c, t=t: sel(c, t)) for t in TY]
    A7, N7 = {}, {}
    for nm, f in G7:
        for c in CELLS:
            rs = f(c)
            N7[(nm, c)] = len(rs)
            A7[(nm, c)] = big.auc([r["v"] for r in rs], [r["y"] for r in rs]) if rs and (nm in ("전체 관측일", "비사건일") or len(rs) >= events.MIN_EVENTS) else None
    names7 = [nm for nm, _ in G7]
    M7 = [[A7[(nm, c)] for c in CELLS] for nm in names7]
    mA = {nm: mean(M7[i]) for i, nm in enumerate(names7)}
    n7 = lambda nm: sum(A7[(nm, c)] is not None for c in CELLS)   # noqa: E731
    cn7 = [n7("전체 관측일"), n7("비사건일"), n7("사건일(전체)")]
    title = "변동성 지표의 AUC는 %s개 조합 평균 전체 관측일 %s, 비사건일 %s, 사건일(전체) %s이다" % (
        str(cn7[0]) if len(set(cn7)) == 1 else "값이 있는 %s" % "·".join(str(x) for x in cn7),
        fm(mA["전체 관측일"], "%.2f"), fm(mA["비사건일"], "%.2f"), fm(mA["사건일(전체)"], "%.2f"))
    sub = ("변동성 지표(v) 하나만으로 큰 폭 변동이 난 날을 판별하는 정도(AUC, 0.5 = 판별 못함, 1 = 완전히 판별, 파랑 = 더 잘 판별). 행은 전체 관측일 모형이 평가한 날을 전체 관측일, 비사건일, 사건일(전체), 유형별 사건일로 나눈 것이다. "
           "사건일 행은 %d일 미만이면 비웠다(—). %s" % (events.MIN_EVENTS, DEF))
    heat_page("07_auc.png", 12.6, M7, None, names7, title, sub, 0.5, 0.15, "%.2f", cmap=cm.reversed(), row_h=0.46)
    NUM["fig7"] = {"auc": {nm: {ck(c): A7[(nm, c)] for c in CELLS} for nm in names7}, "n": {nm: {ck(c): N7[(nm, c)] for c in CELLS} for nm in names7}, "mean_auc": mA}
    lap(7)

    # ================= 8. 플라시보 사건 =================
    def pseudo(byt):
        """byt = {유형: [일 행(pre 순)]} → big.walk·big.score가 받는 행((pre, 유형) 순). m0 = 같은 유형에서 pre가 GAPD일 넘게 앞선 행(MINP개 이상)의 큰 폭 변동 비율. e = m0."""
        o = []
        for t, rs in byt.items():
            pres = [r["pre"] for r in rs]
            cb, cl = [0], [0]
            for r in rs:
                cb.append(cb[-1] + int(r["y"] == 1))
                cl.append(cl[-1] + int(r["y"] is not None))
            for i, r in enumerate(rs):
                cut = (Date.fromisoformat(r["pre"]) - timedelta(days=GAPD)).isoformat()
                j = bisect.bisect_left(pres, cut)
                if j < MINP or cl[j] == 0:
                    continue
                m0 = (cb[j] + 0.5) / (cl[j] + 1)
                o.append({"type": t, "date": r["pre"], "pre": r["pre"], "post": r["post"], "y": r["y"], "v": r["v"], "m0": m0, "e": m0})
        o.sort(key=lambda r: (r["pre"], r["type"]))
        return o

    def skill_of(rws):
        if not rws:
            return None, 0
        sc = big.score(big.walk(rws)[0])
        if sc is None or not sc["brier"]["m0"]:
            return None, 0
        return 100 * (1 - sc["brier"]["m1"] / sc["brier"]["m0"]), sc["n"]

    REAL8, PLA8, RAT = {}, {}, {}
    for h in HS:
        cs = [(s, h) for s in SER]
        if any(c not in look for c in cs):
            continue
        common = set.intersection(*(set(look[c]) for c in cs))   # 세 시장에 모두 있는 날. 실제 쪽도 이 날만 쓴다(플라시보와 같은 조건)
        for c in cs:
            REAL8[c] = skill_of(pseudo({t: [r for r in DAYS[c] if r["pre"] in common and t in r["ev"]] for t in TY}))
        cnt = Counter((t, r["pre"][:4]) for r in DAYS[cs[0]] if r["pre"] in common for t in r["ev"])
        pool = {}
        for p in sorted(common):
            if all(not look[c][p]["ev"] for c in cs):
                pool.setdefault(p[:4], []).append(p)
        rng = np.random.default_rng(SEED + h)
        for c in cs:
            PLA8[c] = []
        for dr in range(DRAWS):
            td = time.time()
            pick = {}
            for (t, y_), n in sorted(cnt.items()):
                pl_ = pool.get(y_, [])
                if not pl_:
                    continue
                for i in rng.choice(len(pl_), size=min(n, len(pl_)), replace=False):
                    pick.setdefault(t, []).append(pl_[int(i)])
            for c in cs:
                byt = {t: [look[c][p] for p in sorted(ps)] for t, ps in pick.items()}
                PLA8[c].append(skill_of(pseudo(byt))[0])
            if dr == 0 and h == HS[0]:
                print("  플라시보 사건 한 번 %.1fs, 전체 예상 %.0f분" % (time.time() - td, (time.time() - td) * DRAWS * len(HS) / 60))
            if (dr + 1) % 20 == 0:
                print("  플라시보 사건 h=%d: %d/%d번 %.1fs" % (h, dr + 1, DRAWS, time.time() - tic))
    S8 = {}
    for c in CELLS:
        sk = [x for x in PLA8.get(c, []) if x is not None]
        real = REAL8.get(c, (None, 0))[0]
        off = NUM["step7"][ck(c)]["skill_m1_vs_m0"] if NUM["step7"][ck(c)] else None
        S8[c] = {"real": real, "real_n": REAL8.get(c, (None, 0))[1], "official_step7": off, "draws": len(sk), "mean": float(np.mean(sk)) if sk else None, "sd": float(np.std(sk)) if sk else None,
                 "p05": float(np.percentile(sk, 5)) if sk else None, "p95": float(np.percentile(sk, 95)) if sk else None,
                 "share_ge_real": float(np.mean([x >= real for x in sk])) if (sk and real is not None) else None, "skill": sk}
    sh8 = [100 * S8[c]["share_ge_real"] for c in CELLS if S8[c]["share_ge_real"] is not None]
    nd = [S8[c]["draws"] for c in CELLS if S8[c]["draws"]]
    ndt = (str(nd[0]) if len(set(nd)) == 1 else "%d~%d" % (min(nd), max(nd))) if nd else "0"   # 값이 나온 추출 수(조합마다 다르면 최소~최대)
    nm8 = [S8[c]["mean"] for c in CELLS if S8[c]["mean"] is not None]
    nr8 = [S8[c]["real"] for c in CELLS if S8[c]["real"] is not None]
    title = "플라시보 사건 %s번 가운데 실제 사건일보다 브라이어 점수 감소율이 큰 비율은 %d개 조합에서 %s~%s%%이고, 플라시보의 %d개 조합 평균은 %s%%, 실제 사건(간이 방식)은 %s%%다" % (
        ndt, len(sh8), summ(sh8, "%.0f")[1], summ(sh8, "%.0f")[2], len(nm8), summ(nm8, "%.1f")[0], summ(nr8, "%.1f")[0])
    sub = ("유형마다 해마다 실제 사건일과 같은 수의 날을 비사건일(세 시장 모두에 있는 날)에서 뽑아 플라시보 사건을 만들고, 7단계 M0·M1을 같은 방식으로 돌렸다(후보 = %d일 넘게 앞선 같은 유형 %d건 이상, 워크포워드 추정). "
           "브라이어 점수 감소율 = 100·(1 − M1 브라이어 점수 ÷ M0 브라이어 점수), 양수 = 변동성 반영이 낫다. 막대 = 플라시보 %s번의 분포(회색, 패널 안 문구의 비율은 분모가 값이 나온 뽑기 수), 파랑 실선 = 실제 사건일(세 시장에 모두 있는 날만)을 같은 간이 방식으로 돌린 값, 주황 점선 = 7단계 공식 값(유사 사건 행·유형 후보 기준이라 간이 방식과 같지 않다). "
           "M2는 쓰지 않았고 e = M0로 넣었다. 시드 고정(시계마다 %d + h). %s" % (GAPD, MINP, ndt, SEED, DEF))
    W = 11.4
    legend = [Line2D([], [], color=BLUE, lw=1.5, label="실제 사건일(간이 방식)"), Line2D([], [], color=ORANGE, lw=1.2, ls="--", label="7단계 공식 값")]
    fig, axs = grid(W, len(HS), len(SER), 2.3, 0.8, 0.3, 0.45, 0.65, title, sub, SRC, pad=0.3, bottom=0.8, legend=legend)
    allsk = [x for c in CELLS for x in S8[c]["skill"]] + [S8[c][k] for c in CELLS for k in ("real", "official_step7") if S8[c][k] is not None]
    lo8, hi8 = (min(allsk), max(allsk)) if allsk else (-1.0, 1.0)
    pad8 = 0.08 * (hi8 - lo8 or 1.0)
    for i, h in enumerate(HS):
        for j, s in enumerate(SER):
            ax = style(axs[i][j], "y")
            c = (s, h)
            d = S8[c]
            if d["skill"]:
                ax.hist(d["skill"], bins=np.linspace(lo8 - pad8, hi8 + pad8, 25), color=GRAY, alpha=0.7)
            if d["real"] is not None:
                ax.axvline(d["real"], color=BLUE, lw=1.5)
                ax.text(1, 1.02, "실제 %s%%, 플라시보의 %s%%가 더 큼" % (fm(d["real"], "%+.1f"), fm(None if d["share_ge_real"] is None else 100 * d["share_ge_real"], "%.0f")),
                        transform=ax.transAxes, fontsize=7, color=INK, ha="right", va="bottom")
            if d["official_step7"] is not None:
                ax.axvline(d["official_step7"], color=ORANGE, lw=1.2, ls="--")
            ax.set_xlim(lo8 - pad8, hi8 + pad8)
            ax.set_title(CN[c], fontsize=9, color=INK, loc="left", pad=6)
            if i == len(HS) - 1:
                ax.set_xlabel("브라이어 점수 감소율(%)")
            if j == 0:
                ax.set_ylabel("플라시보 반복 수")
    fig.savefig(out("08_placebo.png"))
    NUM["fig8"] = {"draws": DRAWS, "seed": SEED, "cells": {ck(c): S8[c] for c in CELLS}, "share_ge_real_pct_by_cell": {ck(c): (None if S8[c]["share_ge_real"] is None else 100 * S8[c]["share_ge_real"]) for c in CELLS},
                   "note": "real = 간이 방식으로 돌린 실제 사건일, official_step7 = 7단계 공식 값(NUM.step7)"}
    lap(8)

    # ================= 9. 강건성 점검 =================
    F0 = fitall(D0)
    dpa, dpx, mism = [], [], 0   # 이 파일이 big.walk_x로 다시 추정한 pa·px가 big.plain의 것과 같은지
    for c in CELLS:
        assert len(F0[c]) == len(DAYS[c]), "조합 %s: 다시 추정한 행 수가 big.plain과 다르다" % (c,)
        for a, b in zip(F0[c], DAYS[c]):
            assert a["pre"] == b["pre"], "조합 %s: 행 날짜가 big.plain과 다르다" % (c,)
            for k_, lst in (("pa", dpa), ("px", dpx)):
                if (a[k_] is None) != (b[k_] is None):
                    mism += 1
                elif a[k_] is not None:
                    lst.append(abs(a[k_] - b[k_]))
    NUM["same_as_plain"] = {"rows_compared_pa": len(dpa), "rows_compared_px": len(dpx), "none_mismatch": mism, "max_abs_diff_pa": max(dpa) if dpa else None,
                            "max_abs_diff_px": max(dpx) if dpx else None, "same_rows": True}
    assert mism == 0 and max(dpa + [0.0]) <= 1e-12 and max(dpx + [0.0]) <= 1e-12, "다시 추정한 pa·px가 big.plain과 다르다: %s" % NUM["same_as_plain"]
    PPs = {q: big.prep(raw, q, big.WIN) for q in (0.7, 0.9)}
    PPs["w750"] = big.prep(raw, big.Q, 750)
    VAR = [("기본(임계값 상위 20%, 윈도우 250개)", F0, qtr),
           ("임계값 상위 30%(70% 분위)", fitall(big.days(blk, PPs[0.7])), qtr),
           ("임계값 상위 10%(90% 분위)", fitall(big.days(blk, PPs[0.9])), qtr),
           ("임계값 윈도우 750개", fitall(big.days(blk, PPs["w750"])), qtr),
           ("위기 구간을 제외한 것", fitall(D0, lambda r: not crisis(r["pre"])), qtr),
           ("t를 연도 단위 군집으로 구한 것", F0, yr),
           ("윈도우 안에 다른 사건이 든 날을 제외한 것", fitall(D0, lambda r: not r["mid"]), qtr)]
    R9 = {}
    for nm, F, grp in VAR:
        R9[nm] = {}
        for c in CELLS:
            ev = [r for r in F[c] if r["ev"] and ok(r)]
            R9[nm][c] = {"all": evstat(ev, grp), "types": {t: evstat([r for r in ev if t in r["ev"]], grp) for t in TY},
                         "days_used": len(F[c]), "days_scored": sum(ok(r) for r in F[c])}
    names9 = [nm for nm, _, _ in VAR]
    BASE9, MID9 = names9[0], names9[-1]
    # 같은 값이라 세지 않는 조합: 윈도우 안 다른 사건을 뺀 줄의 1영업일 조합(h=1이면 mid가 늘 False라 기본과 같다). 기본 줄은 비교할 기준이라 세지 않는다.
    same9 = lambda nm, c: nm == MID9 and c[1] == 1   # noqa: E731
    cnt9 = lambda nm, c: nm != BASE9 and not same9(nm, c)   # noqa: E731
    shown = lambda nm, c: None if same9(nm, c) else R9[nm][c]["all"]   # noqa: E731
    M9a = [[(shown(nm, c) or {}).get("excess") for c in CELLS] for nm in names9]
    M9b = [[(shown(nm, c) or {}).get("t_excess") for c in CELLS] for nm in names9]
    Mk9 = [[star((shown(nm, c) or {}).get("t_excess")) for c in CELLS] for nm in names9]
    tx9 = lambda x: x is not None and x["t_xa"] is not None   # noqa: E731
    PS9 = {nm: {"all": sum(1 for c in CELLS if cnt9(nm, c) and tx9(R9[nm][c]["all"]) and R9[nm][c]["all"]["t_xa"] <= -T),
                "types": sum(1 for c in CELLS for t in TY if cnt9(nm, c) and tx9(R9[nm][c]["types"][t]) and R9[nm][c]["types"][t]["t_xa"] <= -T),
                "types_with_t": sum(1 for c in CELLS for t in TY if cnt9(nm, c) and tx9(R9[nm][c]["types"][t])),
                "counted": nm != BASE9} for nm in names9}
    PS9_total = {k_: sum(PS9[nm][k_] for nm in names9 if nm != BASE9) for k_ in ("all", "types", "types_with_t")}
    flat = [R9[nm][c]["all"]["excess"] for nm in names9 for c in CELLS if cnt9(nm, c) and R9[nm][c]["all"] is not None]
    tcnt = [R9[nm][c]["all"]["t_excess"] for nm in names9 for c in CELLS if cnt9(nm, c) and R9[nm][c]["all"] is not None and R9[nm][c]["all"]["t_excess"] is not None]
    n9 = {"counted": len(tcnt), "sig_pos": sum(x >= T for x in tcnt), "sig_neg": sum(x <= -T for x in tcnt)}
    title = "설정을 %d가지로 바꿔도 전체 사건일의 차이(실제 − 전체 관측일 모형)는 %s~%s%%p이고, 유의하게 양(t ≥ %.2f)인 조합은 %d개 가운데 %d개, 유의하게 음인 조합은 %d개다" % (
        len(VAR) - 1, fm(min(flat), "%+.1f") if flat else "—", fm(max(flat), "%+.1f") if flat else "—", T, n9["counted"], n9["sig_pos"], n9["sig_neg"])
    sub = ("기본 줄은 비교 기준으로 같이 그렸고 세지 않았다. 윈도우 750개는 평가 시작이 2년쯤 늦다. 윈도우 안에 다른 사건이 든 날을 제외한 줄의 1영업일 조합은 기본과 같아(h=1이면 늘 해당 없음) 비우고 세지 않았다. "
           "왼쪽 = 전체 사건일의 차이(%%p, 실제 큰 폭 변동 비율 − 전체 관측일 모형 평균 확률), 오른쪽 = 그 차이의 t(분기 단위 군집, 연도 줄만 연도 단위 군집). * = |t| ≥ %.2f. "
           "임계값 70%%·90%% = 임계값 분위를 바꾼 것, 윈도우 750 = 임계값에 쓰는 과거 h영업일 변화의 개수, 위기 구간 = 직전 관측이 2008-09~2009-06, 2020-02~2020-06인 날을 학습과 평가에서 제외한 것, "
           "윈도우 안 다른 사건 = 윈도우 안에 다른 사건이 시작하는 날을 학습과 평가에서 제외한 것. 줄마다 모형을 새로 워크포워드로 추정했다. 사건 더미 추가로 브라이어 점수가 유의하게 낮아진(t ≤ −%.2f) 유형별 조합 수는 numbers.json. %s" % (T, T, DEF))
    W = 12.6
    fig, axs = grid(W, 1, 2, 0.5 * len(names9), LW(names9), 0.3, 0.4, 0.1, title, sub, SRC, pad=1.0, bottom=0.4)
    heat(axs[0][0], M9a, HCOLS, 0, plim(M9a, 2.0), rows=names9, marks=Mk9, fmt="%+.1f", fs=8)
    heat(axs[0][1], M9b, HCOLS, 0, 3.0, marks=Mk9, fmt="%+.1f", fs=8)
    for ax, nm in zip(axs[0], ("차이(%p)  빨강 = 사건일이 더 자주 크게 움직임", "차이의 t")):
        col_heads(ax, sers, len(HS))
        ax.set_title(nm, fontsize=9.5, color=INK, loc="left", pad=40)
    fig.savefig(out("09_robust.png"))
    b9 = lambda c: (R9[BASE9][c]["all"] or {}).get("excess")   # noqa: E731
    NUM["fig9"] = {"variants": {nm: {ck(c): dict({"all": cellnum(R9[nm][c]["all"]), "days_used": R9[nm][c]["days_used"], "days_scored": R9[nm][c]["days_scored"],
                                                  "types": {t: cellnum(R9[nm][c]["types"][t]) for t in TY}, "counted": bool(cnt9(nm, c))},
                                                 **({"same_as_base": True, "excess_diff_vs_base": ((R9[nm][c]["all"] or {}).get("excess") - b9(c)) if (R9[nm][c]["all"] and b9(c) is not None) else None}
                                                    if same9(nm, c) else {})) for c in CELLS} for nm in names9},
                   "base_variant": BASE9, "pass_x_a": PS9, "pass_x_a_total_excl_base": PS9_total,
                   "cells_counted": n9["counted"], "cells_sig_pos": n9["sig_pos"], "cells_sig_neg": n9["sig_neg"],
                   "excess_min": min(flat) if flat else None, "excess_max": max(flat) if flat else None, "crisis": [list(x) for x in CRISIS]}
    lap(9)

    # ================= 10. 전체 관측일 모형의 확률은 맞나 =================
    CAL = {}
    for c in CELLS:
        CAL[c] = {}
        for key, f in (("event", lambda r: bool(r["ev"])), ("other", lambda r: not r["ev"])):
            rs = [r for r in EVAL[c] if f(r)]
            p = np.array([r["pa"] for r in rs], float)
            y = np.array([r["y"] for r in rs], float)
            idx = np.digitize(p, EDG[1:-1])
            bl = []
            for k in range(len(EDG) - 1):
                m = idx == k
                n = int(m.sum())
                bl.append({"lo": EDG[k], "hi": EDG[k + 1], "n": n, "rate": float(y[m].mean()) if n else None, "mean_p": float(p[m].mean()) if n else None})
            CAL[c][key] = bl
    gap10 = {}
    for key in ("event", "other"):
        bs = [b for c in CELLS for b in CAL[c][key] if b["n"] >= MIN_CELL]
        gap10[key] = (100 * sum(b["n"] * abs(b["rate"] - b["mean_p"]) for b in bs) / sum(b["n"] for b in bs)) if bs else None
    sgap = {}   # 부호 있는 가중 차이(실제 − 확률, %p): 구분마다 Σ n·(rate − mean_p) ÷ Σ n, 조합별로 구한 뒤 조합 평균
    for c in CELLS:
        for key in ("event", "other"):
            bs = [b for b in CAL[c][key] if b["n"] >= MIN_CELL]
            sgap[(key, c)] = (100 * sum(b["n"] * (b["rate"] - b["mean_p"]) for b in bs) / sum(b["n"] for b in bs)) if bs else None
    sg10 = {key: mean([sgap[(key, c)] for c in CELLS]) for key in ("event", "other")}
    sgn10 = {key: sum(sgap[(key, c)] is not None for c in CELLS) for key in ("event", "other")}
    title = "전체 관측일 모형의 확률과 실제 큰 폭 변동 비율의 차이(실제 − 확률)는 날 수로 가중해 비사건일 %s%%p, 사건일 %s%%p다" % (fm(sg10["other"], "%+.1f"), fm(sg10["event"], "%+.1f"))
    sub = ("모형이 준 확률을 다섯 구간(0~0.1, 0.1~0.2, 0.2~0.3, 0.3~0.5, 0.5~1)으로 나눠 구간 안 평균 확률(가로)과 실제 큰 폭 변동 비율(세로). 점선 = 일치, 막대 = 정규 근사 95%% 구간(윈도우가 겹쳐 좁게 나온다). "
           "파랑 = 사건일, 회색 = 비사건일. 구간 안 날이 %d일 미만이면 찍지 않았다. 제목의 차이 = 구분(사건일, 비사건일)마다 Σ n·(실제 비율 − 평균 확률) ÷ Σ n을 조합별로 구해 값이 있는 조합(%s)의 평균을 낸 부호 있는 값이다. 절댓값 평균은 날 수가 적을수록 커지므로 제목에 쓰지 않았다(numbers.json의 weighted_abs_gap_pp). %s"
           % (MIN_CELL, "·".join("%s %d" % ({"event": "사건일", "other": "비사건일"}[k_], v_) for k_, v_ in sgn10.items()), DEF))
    W = 11.4
    legend = [Line2D([], [], marker="o", color=BLUE, lw=0, ms=5, label="사건일"), Line2D([], [], marker="o", color=GRAY, lw=0, ms=5, label="비사건일")]
    fig, axs = grid(W, len(HS), len(SER), 3.0, 0.8, 0.3, 0.45, 0.65, title, sub, SRC, pad=0.3, bottom=0.8, legend=legend)
    pts = [b for c in CELLS for key in CAL[c] for b in CAL[c][key] if b["n"] >= MIN_CELL]
    lim10 = min(1.0, 1.1 * max([max(b["mean_p"], b["rate"]) for b in pts] or [0.5]))
    for i, h in enumerate(HS):
        for j, s in enumerate(SER):
            ax = style(axs[i][j], "both")
            c = (s, h)
            ax.plot([0, lim10], [0, lim10], color=SEC, ls=":", lw=0.9)
            for key, col in (("other", GRAY), ("event", BLUE)):
                for b in CAL[c][key]:
                    if b["n"] < MIN_CELL:
                        continue
                    se = float(np.sqrt(b["rate"] * (1 - b["rate"]) / b["n"]))
                    ax.errorbar(b["mean_p"], b["rate"], yerr=1.96 * se, fmt="o", color=col, ms=4, lw=0.9, capsize=1.5, mew=0)
            ax.set_xlim(0, lim10)
            ax.set_ylim(0, lim10)
            ax.set_aspect("equal")
            ax.set_title(CN[c], fontsize=9, color=INK, loc="left", pad=6)
            if i == len(HS) - 1:
                ax.set_xlabel("구간 안 평균 확률")
            if j == 0:
                ax.set_ylabel("실제 큰 폭 변동 비율")
    fig.savefig(out("10_calib.png"))
    NUM["fig10"] = {"edges": EDG, "cells": {ck(c): CAL[c] for c in CELLS}, "weighted_abs_gap_pp": gap10,
                    "weighted_gap_pp": {"event": sg10["event"], "other": sg10["other"], "cells_with_value": sgn10, "by_cell": {ck(c): {"event": sgap[("event", c)], "other": sgap[("other", c)]} for c in CELLS}}}
    lap(10)

    NUM["runtime_sec"] = time.time() - t0
    with open(os.path.join(HERE, "numbers.json"), "w") as f:
        json.dump(rd(NUM), f, ensure_ascii=False, indent=1)
    print("전체 %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
