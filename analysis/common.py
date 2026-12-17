"""분석 그림 스크립트들이 같이 쓰는 것: 팔레트·글꼴 설정, 그림 틀(frame), 축 꾸밈(style), forest, 반올림, 산출물·DB 읽기.
import 전에 sys.path에 이 폴더를 넣는다. 이 모듈은 backend를 sys.path에 넣고 matplotlib을 Agg로 설정한다."""
import json
import logging
import os
import sqlite3
import sys
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import matplotlib
logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# 색: 주 결과 = 파랑, 이전 계열 = 주황, 맥락 = 회색 (dataviz 팔레트, 라이트 모드)
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#8c8c8c"
INK, SEC, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
MID, RED = "#efefef", "#ec4647"   # 발산 팔레트: 파랑 ↔ 빨강, 중간 회색
DPI = 200
JK = "자료: Jarociński–Karadi 연준 충격(CC BY 4.0)"
SRC = JK + ", 한국은행 ECOS"                         # 연준 충격 + 한국 결과 변수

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


def yearfmt(x, _=None):
    """날짜 축의 연도 눈금 글자. mdates.DateFormatter는 운영체제의 시간대 파일을 거치는데, 그 파일이 틀린 서버에서 1월 1일 눈금이 전해로 찍혔다."""
    return str(np.datetime64(int(round(x)), "D"))[:4]


def forest(fig, rows, ylabels, colors, outs, names, bold=()):
    """rows: 행마다 {시리즈: (mean, se)}. outs를 나란히, 행 라벨은 맨 왼쪽 패널에만. 점 + 굵은 68% + 가는 90%."""
    axs = fig.subplots(1, len(outs), sharey=True)
    for ax, o in zip(axs, outs):
        style(ax, "x")
        for i, r in enumerate(rows):
            m, e = r[o]
            ax.plot([m - 1.645 * e, m + 1.645 * e], [i, i], color=colors[i], lw=1.4, solid_capstyle="round", zorder=3)
            ax.plot([m - e, m + e], [i, i], color=colors[i], lw=4.2, solid_capstyle="round", zorder=3)
            ax.plot([m], [i], "o", color="#ffffff", ms=3.4, zorder=4)
        ax.axvline(0, color=AXIS, lw=1, zorder=1)
        ax.set_title(names[o], fontsize=9, color=INK, loc="left", pad=8)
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


def open_data(artifact="current"):
    """(아티팩트 id, 아티팩트 dict, DB 읽기 전용 연결). 둘 다 읽기만 한다."""
    mid = artifact if artifact != "current" else open(os.path.join(ROOT, "data", "models", "current")).read().strip()
    art = json.load(open(os.path.join(ROOT, "data", "models", mid + ".json")))
    con = sqlite3.connect("file:%s?mode=ro" % os.path.join(ROOT, "data", "kecho.sqlite"), uri=True)
    return mid, art, con
