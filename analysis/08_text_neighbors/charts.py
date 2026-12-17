"""8단계 텍스트 기반 유사 사건: 발표문 임베딩으로 찾은 유사 사건이 7단계 변동성 모형(M1)에 더하는 것이 있는가. 그림 10장과 numbers.json.

실행(저장소 루트에서, 프로젝트 환경은 건드리지 않는다):
  uv run --no-project --with matplotlib --with pandas --with statsmodels python -B analysis/08_text_neighbors/charts.py \
      [--artifact 모형산출물_id]
DB·산출물·임베딩 파일은 읽기만 한다. 임계값·행·워크포워드 추정·평가는 kecho.big의 prep·at·rows·walk·score·cluster_t만 쓰고,
그림 도구(heat·grid·col_heads·rd·top_in·plim·mean)는 7단계 charts.py를 불러 쓴다.
"""
import argparse
import importlib.util
import json
import os
import sys
import time
import warnings
from datetime import date as Date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
warnings.simplefilter("ignore")

from common import BLUE, GRAY, INK, ORANGE, SEC, frame, open_data, style
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D

from kecho import big, echo, embed, events

_sp = importlib.util.spec_from_file_location("charts07", os.path.join(os.path.dirname(HERE), "07_big_moves", "charts.py"))
C7 = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(C7)   # 07은 main을 __main__ 아래에 막아 뒀다
rd, heat, grid, col_heads, top_in, plim, mean, cm = C7.rd, C7.heat, C7.grid, C7.col_heads, C7.top_in, C7.plim, C7.mean, C7.cm

T, K, MINP, GAPD, TOP = big.T_STAR, echo.K, echo.MIN_PAST, echo.GAP["daily"], embed.TOP
MODELS = [("harrier 0.6b", embed.MAIN), ("harrier 270m", "microsoft/harrier-oss-v1-270m"), ("nemotron 1b", "nvidia/Nemotron-3-Embed-1B-BF16")]
MK = (MODELS[0][0], False)
KS = (1, 3, 5, 10, 20)
SEEDS = range(20)
CRISIS = (("2008-09", "2009-06"), ("2020-02", "2020-06"))
MAINS = ("text", "regime", "recent", "random", "joint")
NM = {"text": "텍스트 기반", "regime": "국면 기반(7단계 기준)", "recent": "직전 사건(대조)", "random": "무작위 추출(대조, 시드 %d개 평균)" % len(SEEDS), "joint": "텍스트+국면 결합"}
SEQ = LinearSegmentedColormap.from_list("seq", ["#ffffff", BLUE])
COL = {"text": BLUE, "regime": ORANGE, "recent": GRAY}
ck = lambda c: "%s_%d" % c   # noqa: E731


def cp(b):
    """블록의 얕은 사본: 사건 dict만 새로 만든다(tx를 바꿔 써도 원본은 그대로)."""
    return {**b, "types": {t: {**ty, "events": [dict(e) for e in ty["events"]]} for t, ty in b["types"].items()}}


def reblock(b, f):
    """텍스트가 있는 사건의 e["tx"]["nb"]를 f(텍스트가 있는 후보 날짜 목록, 날짜순)가 돌려주는 순서(앞 TOP개, 유사도 0.0)로 바꾼 사본. n은 그대로."""
    nb = cp(b)
    for ty in nb["types"].values():
        evs = ty["events"]
        for e in evs:
            if e.get("tx") is None:
                continue
            txd = [c["date"] for c in echo._cands(evs, e["date"], GAPD) if c.get("tx") is not None]
            e["tx"] = {"n": e["tx"]["n"], "nb": [[d, 0.0] for d in f(txd)][:TOP]}
    return nb


def crisis(pre):
    return any(a <= pre[:7] <= b for a, b in CRISIS)


def main():
    t0 = tic = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact", default="current")
    mid, art, con = open_data(ap.parse_args().artifact)
    assert "echo" in art, "산출물에 echo 블록이 없다"
    blk = art["echo"]
    if not blk.get("text"):
        print("산출물에 텍스트 기반 유사 사건이 없다")
        return
    fig_dir = os.path.join(HERE, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    out = lambda n: os.path.join(fig_dir, n)   # noqa: E731
    NUM = {"generated_by": "analysis/08_text_neighbors/charts.py"}

    def lap(n):
        nonlocal tic
        print("그림 %s %.1fs" % (n, time.time() - tic))
        tic = time.time()

    raw, _ = events.apply(events.load(con, art["data_asof"]), events.review(con))
    pp = big.prep(raw)
    DD = embed.docs()
    EMB, missing = {}, []
    for nm, m in MODELS:
        for mk in (False, True):
            meta, vecs = embed.load(embed.path(m, mk))
            if vecs:
                EMB[(nm, mk)] = (meta, vecs)
            else:
                missing.append(os.path.basename(embed.path(m, mk)))
    if MK not in EMB:
        print("주 모델 원문 임베딩이 없다: %s" % embed.path(embed.MAIN, False))
        return
    BL = {}

    def block(key):
        if key not in BL:
            b = cp(blk)
            embed.attach(b, emb=EMB[key], dd=DD)
            BL[key] = b
        return BL[key]
    B0 = block(MK)
    TT = B0["types"]
    TY = list(TT)
    SH = {t: TT[t]["label"].split("(")[0].strip() for t in TY}
    EVD = {t: {e["date"]: e for e in TT[t]["events"]} for t in TY}
    SER, HS = list(big.SERIES), list(big.HS)
    CELLS = [(s, h) for s in SER for h in HS]
    SL = {s: blk["outcomes"]["daily"][s]["label"] for s in SER}
    sers = [SL[s] for s in SER]
    HCOLS = ["%d일" % h for s in SER for h in HS]
    LW = lambda names: 0.14 * max(len(x) for x in names) + 0.65   # noqa: E731
    SRC = lambda emb=None: ("자료: 연준, ECB, 일본은행, 미 연방관보(발표문), Jarociński–Karadi 충격(CC BY 4.0), 한국은행 ECOS. 산출물 %s, 임베딩 %s"   # noqa: E731
                           % (mid, emb or "%s(원문)" % embed.MAIN))
    DEF = (("큰 폭 변동 = 사건 직전 관측에서 h영업일 후까지 |변화|가 지난 %d개 h영업일 |변화|의 %.0f%% 분위(임계값)를 넘는 것. M1 = 같은 유형 과거 사건 가운데 큰 폭 변동이 있었던 비율(기저율)에 변동성 지표를 더한 로지스틱, "
           "M2 = M1에 유사 사건 비율(유사 사건 k건 가운데 큰 폭 변동 비율)을 더한 모형. 워크포워드로 추정한다(각 사건은 그 사건 전에 끝난 사건만으로 추정한 모형으로 평가). "
           "브라이어 점수 = (확률 − 실현값)²의 평균, 변화율(%%) = 100·(M2 브라이어 점수 − M1 브라이어 점수) ÷ M1 브라이어 점수, 음수 = 유사 사건 반영이 M1보다 낫다. "
           "t는 분기 단위 군집 강건 t(M2 − M1 브라이어 점수 차이), * = |t| ≥ %.2f(다중검정 보정 없음). 평가 사건 = 텍스트가 있고 과거 후보 텍스트가 %d건 이상인 사건이며, 비교하는 모든 기준(텍스트·국면·직전·무작위 시드·임베딩 파일 %d개)에서 유사 사건 비율이 나오는 사건(모두 같은 집합)."
           % (big.WIN, 100 * big.Q, T, MINP, len(EMB))).replace(" = ", "\u00a0=\u00a0").replace(" ≥ ", "\u00a0≥\u00a0")
           .replace(" − ", "\u00a0−\u00a0").replace(" ÷ ", "\u00a0÷\u00a0"))   # 등호·부등호·연산 기호에서 줄이 갈리지 않게

    # ---------- 계산 ----------
    key = lambda r: (r["type"], r["date"])   # noqa: E731
    RT, RR = big.rows(B0, pp, "text", K), big.rows(B0, pp, "regime", K)
    BREC = reblock(B0, lambda txd: txd[::-1][:TOP])   # 가장 최근의 텍스트가 있는 후보부터
    RC = big.rows(BREC, pp, "text", K)
    RRND = []   # 무작위 추출 시드마다 행
    for sd in SEEDS:
        rng = np.random.default_rng(sd)
        RRND.append(big.rows(reblock(B0, lambda txd: [txd[i] for i in rng.permutation(len(txd))[:TOP]]), pp, "text", K))
    RMOD = {k_: big.rows(block(k_), pp, "text", K) for k_ in EMB}   # 임베딩 파일마다 행
    ks = lambda rws, c: {key(r) for r in rws[c]}   # noqa: E731
    # 평가 집합: 유사 사건 비율이 안 나오는(라벨 있는 유사 사건이 0개라 big.rows가 버린) 사건이 기준마다 달라 M1 학습 표본이 갈리지 않도록,
    # 텍스트·국면·직전·무작위 시드·임베딩 파일 모두에 행이 있는 사건만 쓴다. 빠진 사건 수는 numbers.json의 set_dropped, 까닭은 set_dropped_by.
    S = {c: ks(RT, c) & ks(RR, c) & ks(RC, c) & set.intersection(*(ks(x, c) for x in RRND)) & set.intersection(*(ks(x, c) for x in RMOD.values())) for c in CELLS}

    def fit(rws, ekeys=("e",), pre=None, keep=None):
        o = {}
        for c in CELLS:
            ks_ = (keep or S)[c]
            rs = [r for r in rws[c] if key(r) in ks_]
            if pre:
                for r in rs:
                    pre(c, r)
            o[c] = big.walk(rs, ekeys=ekeys)[0] if rs else []
        return o

    def stat(rs):
        x = big.score(rs)
        if x is None:
            return None
        b1, b2 = x["brier"]["m1"], x["brier"]["m2"]
        return {"n": x["n"], "rate": x["rate"], "brier_m0": x["brier"]["m0"], "brier_m1": b1, "brier_m2": b2,
                "change_pct": 100 * (b2 - b1) / b1 if b1 else None, "t": x["t"]["m2_m1"], "auc": x["auc"]}
    stats = lambda w: {c: stat(w[c]) for c in CELLS}   # noqa: E731

    def stats_ty(w, t):
        o = {}
        for c in CELLS:
            x = stat([r for r in w[c] if r["type"] == t])
            o[c] = x if x and x["n"] >= events.MIN_EVENTS else None
        return o

    def same_p1(a, b):   # m0·v는 유사 사건과 무관하니 같은 사건 집합이면 M1 확률이 같아야 한다
        for c in CELLS:
            x, y = ([np.nan if r["p1"] is None else r["p1"] for r in w[c]] for w in (a, b))
            if len(x) != len(y) or not np.allclose(x, y, equal_nan=True):
                return False
        return True

    RRe = {c: {key(r): r["e"] for r in RR[c]} for c in CELLS}
    W_ = {"text": fit(RT), "regime": fit(RR), "recent": fit(RC),
          "joint": fit(big.rows(B0, pp, "text", K), ekeys=("e", "e2"), pre=lambda c, r: r.update(e2=RRe[c][key(r)]))}
    for n in ("regime", "recent", "joint"):
        assert same_p1(W_["text"], W_[n]), "M1 확률이 %s와 텍스트 기준에서 다르다(사건 집합이 다르다)" % n
    RND, rnd_same = {c: [] for c in CELLS}, True
    for sd, rws in zip(SEEDS, RRND):
        w = fit(rws)
        assert same_p1(W_["text"], w), "무작위 시드 %d에서 M1 확률이 텍스트 기준과 다르다" % sd
        rnd_same &= same_p1(W_["text"], w)
        for c in CELLS:
            RND[c].append(stat(w[c]))

    def agg(lst):
        lst = [x for x in lst if x]
        if not lst:
            return None
        ch = [x["change_pct"] for x in lst]
        return {"n": lst[0]["n"], "rate": lst[0]["rate"], "brier_m1": mean([x["brier_m1"] for x in lst]), "brier_m2": mean([x["brier_m2"] for x in lst]),
                "change_pct": float(np.mean(ch)), "change_min": float(min(ch)), "change_max": float(max(ch)), "t": mean([x["t"] for x in lst]),
                "auc": {k: mean([x["auc"][k] for x in lst]) for k in lst[0]["auc"]}, "seeds": len(lst)}
    R = {n: stats(W_[n]) for n in ("text", "regime", "recent", "joint")}
    R["random"] = {c: agg(RND[c]) for c in CELLS}
    sig = lambda x: x is not None and x["t"] is not None and x["t"] <= -T   # noqa: E731
    worse = lambda x: x is not None and x["t"] is not None and x["t"] >= T   # noqa: E731
    star = lambda x: "*" if x is not None and x["t"] is not None and abs(x["t"]) >= T else ""   # noqa: E731
    npass = lambda r: sum(sig(r[c]) for c in CELLS)   # noqa: E731
    mchg = lambda r: mean([r[c]["change_pct"] for c in CELLS if r[c]])   # noqa: E731
    PASS = {n: npass(R[n]) for n in MAINS}
    lap("계산(텍스트·국면·직전·무작위·결합)")

    # 강건성: (a) 연도 단위 군집 t, (b) 위기 구간을 평가에서 뺀 t(분기 단위 군집), (c) 유사도로 가중한 유사 사건 비율
    def robust(w):
        o = {}
        for c in CELLS:
            rs = [r for r in w[c] if r["y"] is not None and r["p1"] is not None and r["p2"] is not None]
            d = lambda x: [(r["p2"] - r["y"]) ** 2 - (r["p1"] - r["y"]) ** 2 for r in x]   # noqa: E731
            rx = [r for r in rs if not crisis(r["pre"])]
            o[ck(c)] = {"n": len(rs), "t_year": big.cluster_t(d(rs), [r["pre"][:4] for r in rs]), "t_quarter": (R_ := stat(rs)) and R_["t"],
                        "rows_ex_crisis": len(rx), "t_ex_crisis": big.cluster_t(d(rx), [big._quarter(r["pre"]) for r in rx]) if rx else None}
        return o

    def wset(c, r):
        e, rule, num, den = EVD[r["type"]][r["date"]], TT[r["type"]]["rule"], 0.0, 0.0
        for d, s in e["tx"]["nb"][:K]:
            a = big.at(pp, c[0], c[1], d, rule)
            if a is None or a["ratio"] is None:
                continue
            wt = max(s, 0.0)   # 음의 유사도는 0으로
            den += wt
            num += wt * (a["ratio"] > 1)
        r["e"] = (num + 0.5) / (den + 1)
    W_["weighted"] = fit(big.rows(B0, pp, "text", K), pre=wset)
    R["weighted"] = stats(W_["weighted"])
    ROB = {n: robust(W_[n]) for n in ("text", "regime", "recent", "joint", "weighted")}
    lap("강건성")

    # 임베딩 파일마다 텍스트 기반 유사 사건 기준 결과
    MS, MP1 = {}, {}
    TXD = {}
    for k_ in EMB:
        b = block(k_)
        w = fit(RMOD[k_])
        assert same_p1(W_["text"], w), "임베딩 %s에서 M1 확률이 텍스트 기준과 다르다" % (k_,)
        MS[k_], MP1[k_] = stats(w), same_p1(W_["text"], w)
        TXD[k_] = {(t, e["date"]): [d for d, _ in e["tx"]["nb"][:K]] for t in TY for e in b["types"][t]["events"] if e.get("tx") and e["tx"]["n"] >= MINP}
    EVU = sorted(set().union(*S.values()))
    ovl = lambda a, b: mean([len(set(TXD[a][x]) & set(TXD[b][x])) for x in EVU if x in TXD[a] and x in TXD[b]])   # noqa: E731
    lap("모델·마스킹한 텍스트")

    # k에 따른 변화
    KR, KN = {}, {}
    for k in KS:
        if k == K:
            KR[k], KN[k] = {n: R[n] for n in ("text", "regime", "recent")}, {ck(c): 0 for c in CELLS}
            continue
        rk = {"text": big.rows(B0, pp, "text", k), "regime": big.rows(B0, pp, "regime", k), "recent": big.rows(BREC, pp, "text", k)}
        # k가 작으면 라벨 있는 유사 사건이 없어 빠지는 행이 기준마다 다르다. 세 기준에 모두 있는 사건만 쓴다.
        Sk = {c: S[c] & {key(r) for r in rk["text"][c]} & {key(r) for r in rk["regime"][c]} & {key(r) for r in rk["recent"][c]} for c in CELLS}
        wk = {n: fit(rk[n], keep=Sk) for n in rk}
        for n in ("regime", "recent"):
            assert same_p1(wk["text"], wk[n]), "k=%d에서 M1 확률이 %s와 텍스트 기준에서 다르다" % (k, n)
        KR[k], KN[k] = {n: stats(wk[n]) for n in wk}, {ck(c): len(S[c]) - len(Sk[c]) for c in CELLS}
    lap("k")

    # 유사 사건의 시간 거리와 겹침(주 모델 원문)
    YR, OV = {}, {}
    yrs = lambda a, b: (Date.fromisoformat(a) - Date.fromisoformat(b)).days / 365.25   # noqa: E731
    for t, d in EVU:
        e = EVD[t][d]
        cands = echo._cands(TT[t]["events"], d, GAPD)
        txc = [c["date"] for c in cands if c.get("tx") is not None]
        nbs = {"text": TXD[MK][(t, d)], "regime": [p[0]["date"] for p in echo._rank(e["size"], e["f"], cands, "regime", K)[2]], "recent": txc[-K:], "all": txc}
        for n, ds in nbs.items():
            YR.setdefault(t, {}).setdefault(n, []).extend(yrs(d, x) for x in ds)
        o = OV.setdefault(t, {"tr": [], "tc": [], "exp_tr": [], "exp_tc": []})
        o["tr"].append(len(set(nbs["text"]) & set(nbs["regime"])))
        o["tc"].append(len(set(nbs["text"]) & set(nbs["recent"])))
        o["exp_tr"].append(K * K / len(cands))
        o["exp_tc"].append(K * K / len(txc))
    TYT = [t for t in TY if t in YR]
    lap("거리·겹침")

    def two(W, nr, title, sub, src_, ratios, left, row_h=0.5, pad=1.0, bottom=0.4):
        fig = frame(W, top_in(W, title, sub, pad) + nr * row_h + bottom, title, sub, src_, left=left, right=0.3, bottom=bottom, pad=pad, wspace=0.12)
        return fig, fig.subplots(1, 2, gridspec_kw={"width_ratios": ratios})

    # ================= 1. 텍스트가 있는 사건 =================
    WT = B0["text"]["types"]
    nev, nwt = {t: WT[t]["n"] for t in TY}, {t: WT[t]["with_text"] for t in TY}
    kinds = {}
    for (t, _), ds in DD.items():
        for x in ds:
            kinds.setdefault(t, {}).setdefault(x["source"], set()).add(x["kind"])
    kd = {t: " + ".join("%s %s" % (embed.LABEL[s], "·".join(sorted(k))) for s, k in sorted(kinds[t].items())) if t in kinds else "텍스트 없음" for t in TY}
    notxt = [SH[t] for t in TY if nwt[t] == 0]
    title = "공식 발표문이 있는 사건은 전체 %d건 가운데 %d건(%.0f%%)이고, 텍스트가 있는 유형은 %d개, 텍스트가 없는 유형은 %s이다" % (
        sum(nev.values()), sum(nwt.values()), 100 * sum(nwt.values()) / sum(nev.values()), len(TY) - len(notxt), "·".join(notxt) if notxt else "없음")
    sub = ("유형별 사건 수(회색)와 그 가운데 발표문이 있는 사건 수(파랑). 사건마다 같은 날의 발표문 문서를 이어 임베딩한다. 출처별 문서 종류: %s. "
           "한국은행·OPEC의 발표문은 이용 조건 때문에 쓰지 않는다." % "; ".join("%s\u00a0=\u00a0%s" % (SH[t], kd[t]) for t in TY))
    W = 11.4
    fig, axs = grid(W, 1, 1, 0.55 * len(TY) + 0.4, LW(SH.values()), 1.3, 0.1, 0.1, title, sub, SRC(), pad=0.5, bottom=0.85)
    ax = style(axs[0][0], "x")
    for i, t in enumerate(TY):
        ax.barh(i, nev[t], color=GRAY, alpha=0.35, height=0.6)
        ax.barh(i, nwt[t], color=BLUE, height=0.6)
        ax.text(nev[t] + 4, i, "%d / %d건" % (nwt[t], nev[t]) + ("  텍스트 없음" if nwt[t] == 0 else ""), va="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(TY)), [SH[t] for t in TY], color=INK, fontsize=8.5)
    ax.set_ylim(len(TY) - 0.5, -0.5)
    ax.set_xlim(0, max(nev.values()) * 1.18)
    ax.set_xlabel("사건 수")
    fig.savefig(out("01_events_with_text.png"))
    NUM["fig1"] = {"events": nev, "with_text": nwt, "kinds": {t: {s: sorted(k) for s, k in kinds.get(t, {}).items()} for t in TY}, "no_text_types": notxt}
    lap(1)

    # ================= 2. 텍스트 길이 =================
    z = np.load(embed.path(embed.MAIN, False), allow_pickle=False)
    mt = int(EMB[MK][0]["max_tokens"])
    TK = {}
    for k_, n_ in zip(z["keys"], z["tokens"]):
        TK.setdefault(str(k_).split("|")[0], []).append(int(n_))
    tstat = {t: {"n": len(TK[t]), "median": float(np.median(TK[t])), "max": int(max(TK[t])), "truncated": int(sum(x > mt for x in TK[t]))} for t in TY if t in TK}
    ntr, nall = sum(v["truncated"] for v in tstat.values()), sum(v["n"] for v in tstat.values())
    title = ("잘린 텍스트는 %d건(%.1f%%)이고, 텍스트 길이의 중앙값은 유형별로 %.0f~%.0f토큰이다" % (ntr, 100 * ntr / nall, min(v["median"] for v in tstat.values()), max(v["median"] for v in tstat.values()))
             if ntr else "잘린 텍스트는 없고, 텍스트 길이의 중앙값은 유형별로 %.0f~%.0f토큰이다" % (min(v["median"] for v in tstat.values()), max(v["median"] for v in tstat.values())))
    sub = ("사건마다 이어 붙인 발표문의 토큰 수(자르기 전, 주 모델 토크나이저). 상자 = 사분위, 주황 = 중앙값, 점 = 상자 밖 값. 세로 점선 = 읽는 한도 %d토큰(앞부분만 읽는다). 가로축은 로그 눈금. "
           "오른쪽 숫자 = 한도를 넘어 잘린 텍스트 수 / 텍스트 수." % mt)
    W = 11.4
    fig, axs = grid(W, 1, 1, 0.55 * len(TY) + 0.4, LW(SH.values()), 1.3, 0.1, 0.1, title, sub, SRC(), pad=0.5, bottom=0.85)
    ax = style(axs[0][0], "x")
    ax.set_xscale("log")
    hi = max(max(v) for v in TK.values())
    xr = max(hi, mt) * 1.3   # 숫자 라벨 위치: 읽는 한도 선과 가장 긴 텍스트의 오른쪽
    ax.set_xlim(min(min(v) for v in TK.values()) * 0.7, xr * 2.2)
    for i, t in enumerate(TY):
        if t not in TK:
            ax.text(ax.get_xlim()[0] * 1.1, i, "텍스트 없음", va="center", fontsize=8, color=SEC)
            continue
        ax.boxplot([TK[t]], vert=False, positions=[i], widths=0.5, boxprops=dict(color=BLUE), medianprops=dict(color=ORANGE, lw=1.6), whiskerprops=dict(color=BLUE),
                   capprops=dict(color=BLUE), flierprops=dict(marker=".", mec=GRAY, ms=3))
        ax.text(xr, i, "%d / %d" % (tstat[t]["truncated"], tstat[t]["n"]), va="center", fontsize=8, color=INK)
    ax.axvline(mt, color=SEC, ls=":", lw=1)
    ax.set_yticks(range(len(TY)), [SH[t] for t in TY], color=INK, fontsize=8.5)
    ax.set_ylim(len(TY) - 0.5, -0.5)
    ax.set_xlabel("텍스트 길이(토큰)")
    fig.savefig(out("02_text_length.png"))
    NUM["fig2"] = {"max_tokens": mt, "by_type": tstat, "truncated": ntr, "texts": nall}
    lap(2)

    # ================= 3. 유사 사건은 얼마나 가까운 때의 사건인가 =================
    SN = [("text", "텍스트 기반"), ("regime", "국면 기반"), ("recent", "직전 사건"), ("all", "모든 후보")]
    SC3 = dict(COL, all=INK)
    med = lambda ys: float(np.median(ys)) if ys else None   # noqa: E731
    Y3 = {t: {n: med(YR[t][n]) for n, _ in SN} for t in TYT}
    P3 = {n: med([x for t in TYT for x in YR[t][n]]) for n, _ in SN}
    Y3["전체"] = P3
    title = ("텍스트 기반 유사 사건과 기준 사건 사이 햇수의 중앙값은 %.1f년으로 모든 후보 %.1f년보다 %s(국면 기반 유사 사건 %.1f년, 직전 사건 %.1f년)" %
             (P3["text"], P3["all"], "가깝다" if P3["text"] < P3["all"] else "멀거나 같다", P3["regime"], P3["recent"]))
    sub = ("사건마다 유사 사건 %d건(모든 후보는 텍스트가 있는 후보 전부)과 기준 사건 사이의 햇수(날짜 차이 ÷ 365.25)를 모아 유형별 중앙값을 냈다. 직전 사건 = 텍스트가 있는 후보 가운데 가장 최근 %d건. "
           "텍스트 기반 유사 사건이 최근 사건만 고르는지, 아니면 오래된 사건도 고르는지를 본다. 평가 집합(그림 5와 같은 사건)의 사건만 센다." % (K, K))
    W = 10.6
    names3 = [SH[t] for t in TYT] + ["전체"]
    fig, axs = grid(W, 1, 1, 0.55 * len(names3) + 0.4, LW(names3), 0.4, 0.1, 0.1, title, sub, SRC(), pad=0.5, bottom=0.85)
    ax = style(axs[0][0], "x")
    for i, nm in enumerate(names3):
        for n, _ in SN:
            ax.plot(Y3[nm if nm == "전체" else TYT[i]][n], i, "D" if n == "all" else "o", color=SC3[n], ms=6, mew=0, zorder=3)
    ax.legend(handles=[Line2D([], [], marker="D" if n == "all" else "o", color=SC3[n], ls="", ms=6, label=lab) for n, lab in SN], loc="lower left",
              bbox_to_anchor=(0, 1.0), ncol=len(SN), frameon=False, fontsize=8, labelcolor=SEC)
    ax.set_yticks(range(len(names3)), names3, color=INK, fontsize=8.5)
    ax.set_ylim(len(names3) - 0.4, -0.6)
    ax.set_xlim(0, max(v for r in Y3.values() for v in r.values()) * 1.1)
    ax.set_xlabel("기준 사건과 유사 사건 사이 햇수의 중앙값(년)")
    fig.savefig(out("03_neighbor_age.png"))
    NUM["fig3"] = {"median_years": Y3, "pairs": {t: {n: len(YR[t][n]) for n, _ in SN} for t in TYT}}
    lap(3)

    # ================= 4. 유사 사건이 겹치는 정도 =================
    O4 = {t: {k: float(np.mean(v)) for k, v in OV[t].items()} | {"events": len(OV[t]["tr"])} for t in TYT}
    OP = {k: float(np.mean([x for t in TYT for x in OV[t][k]])) for k in ("tr", "tc", "exp_tr", "exp_tc")}
    title = "텍스트 기반 유사 사건 %d건 가운데 국면 기반과 평균 %.1f건, 직전 사건과 평균 %.1f건이 겹친다(우연이면 각각 %.1f건, %.1f건)" % (K, OP["tr"], OP["tc"], OP["exp_tr"], OP["exp_tc"])
    sub = ("사건마다 텍스트 기반 유사 사건 %d건과 국면 기반 유사 사건·직전 사건(대조군) %d건의 겹치는 수를 유형별로 평균했다. 검은 막대 = 우연히 겹칠 기대값(K² ÷ 후보 수의 평균; 국면은 모든 후보, 직전 사건은 텍스트가 있는 후보 기준). "
           "평가 집합의 사건만 센다." % (K, K))
    W = 10.6
    fig, axs = grid(W, 1, 1, 0.8 * len(TYT) + 0.4, LW(SH.values()), 1.0, 0.1, 0.1, title, sub, SRC(), pad=0.5, bottom=0.85)
    ax = style(axs[0][0], "x")
    for i, t in enumerate(TYT):
        for dy, (k, ek, col, lab) in zip((-0.18, 0.18), (("tr", "exp_tr", BLUE, "국면 기반과"), ("tc", "exp_tc", ORANGE, "직전 사건과"))):
            ax.barh(i + dy, O4[t][k], height=0.3, color=col)
            ax.plot([O4[t][ek]] * 2, [i + dy - 0.15, i + dy + 0.15], color=INK, lw=2)
            ax.text(max(O4[t][k], O4[t][ek]) + 0.1, i + dy, "%s %.1f" % (lab, O4[t][k]), va="center", fontsize=7.5, color=col)
    ax.set_yticks(range(len(TYT)), [SH[t] for t in TYT], color=INK, fontsize=8.5)
    ax.set_ylim(len(TYT) - 0.4, -0.6)
    ax.set_xlim(0, K * 1.05)
    ax.set_xlabel("텍스트 기반 유사 사건 %d건 중 겹친 건수(평균)" % K)
    fig.savefig(out("04_overlap.png"))
    NUM["fig4"] = {"by_type": O4, "pooled_mean": OP, "k": K}
    lap(4)

    # ================= 5. 주 결과 =================
    names5 = [NM[n] for n in MAINS]
    M5 = [[R[n][c]["change_pct"] if R[n][c] else None for c in CELLS] for n in MAINS]
    Mk5 = [[(star(R[n][c]) + ("\n(%+.1f~%+.1f)" % (R[n][c]["change_min"], R[n][c]["change_max"]) if n == "random" and R[n][c] else "")) if R[n][c] else "" for c in CELLS] for n in MAINS]
    title = "텍스트 기반 유사 사건을 더해 M1보다 유의하게 나아진 조합은 6개 중 %d개이고, 6개 조합 평균 변화율은 텍스트 기반 %+.1f%%, 국면 기반 %+.1f%%, 직전 사건 %+.1f%%, 무작위 추출 %+.1f%%이다" % (
        PASS["text"], mchg(R["text"]), mchg(R["regime"]), mchg(R["recent"]), mchg(R["random"]))
    sub = ("셀 안 숫자 = 브라이어 점수 변화율(%%), 파랑 = 유사 사건 반영이 M1보다 낫다. 같은 사건 집합(조합마다 n = %s건)에서 유사 사건 고르는 기준만 바꿨다. 텍스트 기반 유사 사건 = 임베딩 유사도가 큰 같은 유형 과거 사건 %d건. "
           "직전 사건·무작위 추출은 텍스트가 있는 후보에서 고른 대조군(무작위 추출은 시드 %d개 평균, 괄호 = 시드 사이 최소~최대, t는 평균). 텍스트+국면 = 텍스트 기반 유사 사건 비율과 국면 기반 유사 사건 비율을 둘 다 넣은 모형. "
           "M1 통과 조합(t ≤ −%.2f): 텍스트 %d, 국면 %d, 직전 %d, 무작위 %d, 결합 %d. %s" % (
               "·".join(str(R["text"][c]["n"]) for c in CELLS), K, len(SEEDS), T, *(PASS[n] for n in MAINS), DEF))
    W = 12.6
    fig, axs = grid(W, 1, 1, 0.66 * len(MAINS), LW(names5), 0.3, 0.1, 0.1, title, sub, SRC(), pad=0.9, bottom=0.4)
    heat(axs[0][0], M5, HCOLS, 0, plim(M5, 2.0), rows=names5, marks=Mk5, fmt="%+.1f", fs=8)
    col_heads(axs[0][0], sers, len(HS))
    fig.savefig(out("05_main.png"))
    cellnum = lambda x: None if x is None else {k: x.get(k) for k in ("n", "rate", "brier_m1", "brier_m2", "change_pct", "t", "change_min", "change_max", "seeds")}   # noqa: E731
    NUM["main"] = {n: {ck(c): cellnum(R[n][c]) for c in CELLS} for n in MAINS}
    NUM["fig5"] = {"cells_passed": PASS, "mean_change_pct": {n: mchg(R[n]) for n in MAINS}, "cells_worse": {n: sum(worse(R[n][c]) for c in CELLS) for n in MAINS},
                   "random_seeds": list(SEEDS), "random_p1_same": bool(rnd_same), "p1_same_asserted": ["regime", "recent", "joint"],
                   "set_size": {ck(c): len(S[c]) for c in CELLS}, "set_dropped": {ck(c): len(ks(RT, c) - S[c]) for c in CELLS},
                   "set_dropped_by": {ck(c): {"regime": len(ks(RT, c) - ks(RR, c)), "recent": len(ks(RT, c) - ks(RC, c)),
                                              "random": len(ks(RT, c) - set.intersection(*(ks(x, c) for x in RRND))),
                                              "models": len(ks(RT, c) - set.intersection(*(ks(x, c) for k_, x in RMOD.items() if k_ != MK)))} for c in CELLS}}
    NUM["robust"] = {"a_year_b_ex_crisis": ROB, "c_weighted": {ck(c): cellnum(R["weighted"][c]) for c in CELLS}, "weighted_cells_passed": npass(R["weighted"]),
                     "weighted_mean_change_pct": mchg(R["weighted"]), "crisis": [list(x) for x in CRISIS]}
    lap(5)

    # ================= 6. 유형별 =================
    TXT = [t for t in TY if nwt[t] > 0]
    TS = {t: stats_ty(W_["text"], t) for t in TXT}
    rows6 = ["전체(텍스트 있는 유형 합)"] + [SH[t] for t in TXT]
    M6 = [[R["text"][c]["change_pct"] if R["text"][c] else None for c in CELLS]] + [[TS[t][c]["change_pct"] if TS[t][c] else None for c in CELLS] for t in TXT]
    Mk6 = [[star(R["text"][c]) for c in CELLS]] + [[star(TS[t][c]) for c in CELLS] for t in TXT]
    cells6 = [x for t in TXT for x in TS[t].values() if x]
    n_sig6, n_wor6 = sum(sig(x) for x in cells6), sum(worse(x) for x in cells6)
    title = "유형별로 텍스트 기반 유사 사건이 M1보다 유의하게 나아진 조합은 %d개, 유의하게 나빠진 조합은 %d개다(값이 있는 %d개 조합 가운데)" % (n_sig6, n_wor6, len(cells6))
    sub = ("텍스트 기반 유사 사건 기준의 브라이어 점수 변화율(%%)을 텍스트가 있는 유형 × 6개 조합으로 나눴다. 평가 행이 %d건 미만인 유형·조합은 비웠다(—). 텍스트가 없는 유형(%s)은 행이 없다. 파랑 = 유사 사건 반영이 M1보다 낫다. %s"
           % (events.MIN_EVENTS, "·".join(notxt) if notxt else "없음", DEF))
    W = 12.6
    fig, axs = grid(W, 1, 1, 0.5 * len(rows6), LW(rows6), 0.3, 0.1, 0.1, title, sub, SRC(), pad=0.8, bottom=0.4)
    heat(axs[0][0], M6, HCOLS, 0, plim(M6, 2.0), rows=rows6, marks=Mk6, fmt="%+.1f", fs=8)
    col_heads(axs[0][0], sers, len(HS))
    fig.savefig(out("06_by_type.png"))
    NUM["fig6"] = {"by_type": {t: {ck(c): cellnum(TS[t][c]) for c in CELLS} for t in TXT}, "cells_with_value": len(cells6), "cells_sig": n_sig6, "cells_worse": n_wor6}
    lap(6)

    # ================= 7. 모델 3개(원문) =================
    mods = [nm for nm, _ in MODELS if (nm, False) in EMB]
    M7 = [[MS[(nm, False)][c]["change_pct"] if MS[(nm, False)][c] else None for c in CELLS] for nm in mods]
    Mk7 = [[star(MS[(nm, False)][c]) for c in CELLS] for nm in mods]
    O7 = [[ovl((a, False), (b, False)) for b in mods] for a in mods]
    off = [O7[i][j] for i in range(len(mods)) for j in range(len(mods)) if i != j and O7[i][j] is not None]
    P7 = {nm: npass(MS[(nm, False)]) for nm in mods}
    C7m = {nm: mchg(MS[(nm, False)]) for nm in mods}
    title = ("임베딩 모델 %d개의 텍스트 기반 유사 사건이 M1보다 유의하게 나아진 조합은 %s이고, 모델 사이 유사 사건은 평균 %.1f~%.1f건(%d건 중) 겹친다" % (
        len(mods), ", ".join("%s %d개" % (nm, P7[nm]) for nm in mods), min(off), max(off), K)) if off else (
        "임베딩 모델 %d개의 텍스트 기반 유사 사건이 M1보다 유의하게 나아진 조합은 %s이다" % (len(mods), ", ".join("%s %d개" % (nm, P7[nm]) for nm in mods)))
    sub = ("왼쪽 = 모델별 텍스트 기반 유사 사건(원문)의 브라이어 점수 변화율(%%), 파랑 = 유사 사건 반영이 M1보다 낫다. 6개 조합 평균: %s. 오른쪽 = 모델 사이 텍스트 기반 유사 사건 %d건의 평균 겹침 건수(평가 사건 기준). 없는 임베딩 파일은 건너뛴다. %s"
           % (", ".join("%s %+.1f%%" % (nm, C7m[nm]) for nm in mods), K, DEF))
    W = 13.2
    fig, axs = two(W, len(mods), title, sub, SRC("·".join("%s(원문)" % n for n in mods)), [6.6, 2.6], LW(mods), pad=1.1)
    heat(axs[0], M7, HCOLS, 0, plim(M7, 2.0), rows=mods, marks=Mk7, fmt="%+.1f", fs=8)
    col_heads(axs[0], sers, len(HS))
    heat(axs[1], O7, mods, K / 2, K / 2, fmt="%.1f", fs=8, cmap=SEQ)
    fig.savefig(out("07_models.png"))
    NUM["fig7"] = {"models": {nm: {ck(c): cellnum(MS[(nm, False)][c]) for c in CELLS} for nm in mods}, "cells_passed": P7, "mean_change_pct": C7m,
                   "overlap": {a: {b: O7[i][j] for j, b in enumerate(mods)} for i, a in enumerate(mods)}, "p1_same": {nm: MP1[(nm, False)] for nm in mods}}
    lap(7)

    # ================= 8. 마스킹한 텍스트와 원문 =================
    ks8 = [(nm, mk) for nm in mods for mk in (False, True) if (nm, mk) in EMB]
    rows8 = ["%s %s" % (nm, "마스킹" if mk else "원문") for nm, mk in ks8]
    M8 = [[MS[k_][c]["change_pct"] if MS[k_][c] else None for c in CELLS] + [mchg(MS[k_])] for k_ in ks8]
    Mk8 = [[star(MS[k_][c]) for c in CELLS] + [""] for k_ in ks8]
    OM = {nm: ovl((nm, False), (nm, True)) if (nm, True) in EMB else None for nm in mods}
    M8b = [[OM[nm] if mk else None] for nm, mk in ks8]
    mo = [v for v in OM.values() if v is not None]
    title = ("마스킹한 텍스트로 찾은 유사 사건의 6개 조합 평균 변화율은 %s(원문 %s)이고, 원문 유사 사건과 평균 %.1f건(%d건 중) 겹친다" % (
        ", ".join("%s %+.1f%%" % (nm, mchg(MS[(nm, True)])) for nm in mods if (nm, True) in EMB),
        ", ".join("%s %+.1f%%" % (nm, mchg(MS[(nm, False)])) for nm in mods if (nm, True) in EMB), float(np.mean(mo)), K)) if mo else "마스킹한 텍스트 임베딩 파일이 없다"
    sub = ("마스킹한 텍스트 = 달·요일 이름, 숫자, 문장 처음이 아닌 대문자 낱말을 마스킹한 텍스트(날짜·숫자·고유명사로 유사 사건이 선정되는 것을 줄이려는 점검). 왼쪽 = 원문·마스킹한 텍스트의 브라이어 점수 변화율(%%)과 6개 조합 평균(맨 오른쪽 열), "
           "오른쪽 = 같은 모델에서 원문 유사 사건과 마스킹한 텍스트 유사 사건 %d건의 평균 겹침(마스킹 줄에만 적는다). 파랑 = 유사 사건 반영이 M1보다 낫다. %s" % (K, DEF))
    W = 13.2
    fig, axs = two(W, len(ks8), title, sub, SRC("·".join("%s(원문·마스킹)" % n for n in mods)), [7.2, 1.6], LW(rows8), row_h=0.46, pad=1.1)
    heat(axs[0], M8, HCOLS + ["평균"], 0, plim(M8, 2.0), rows=rows8, marks=Mk8, fmt="%+.1f", fs=8)
    col_heads(axs[0], sers + [""], len(HS))
    heat(axs[1], M8b, ["겹침"], K / 2, K / 2, fmt="%.1f", fs=8, cmap=SEQ)
    fig.savefig(out("08_masked.png"))
    NUM["fig8"] = {"results": {"%s|%s" % (nm, "masked" if mk else "orig"): {"cells": {ck(c): cellnum(MS[(nm, mk)][c]) for c in CELLS}, "mean_change_pct": mchg(MS[(nm, mk)]),
                                                                          "cells_passed": npass(MS[(nm, mk)]), "p1_same": MP1[(nm, mk)]} for nm, mk in ks8},
                   "overlap_orig_vs_masked": OM}
    lap(8)

    # ================= 9. k에 따른 변화 =================
    CH9 = {n: [mchg(KR[k][n]) for k in KS] for n in COL}
    PS9 = {n: [npass(KR[k][n]) for k in KS] for n in COL}
    fz = lambda f, x: {"-0.0": "+0.0"}.get(f % x, f % x)   # noqa: E731  반올림해 0이면 부호 없이 +0.0
    rg = lambda lo, hi_, f: fz(f, lo) if fz(f, lo) == fz(f, hi_) else fz(f, lo) + "~" + fz(f, hi_)   # noqa: E731  최소·최대가 같으면 값 하나
    title = "k를 %d에서 %d까지 바꿔도 텍스트 기반 유사 사건의 6개 조합 평균 변화율은 %s%%이고, M1 통과 조합은 %s개다" % (
        KS[0], KS[-1], rg(min(CH9["text"]), max(CH9["text"]), "%+.1f"), rg(min(PS9["text"]), max(PS9["text"]), "%d"))
    sub = ("유사 사건 수 k를 바꿔 비교했다. 평가 사건은 k = %d 기준 평가 집합 가운데 그 k에서 세 기준 모두 유사 사건 비율이 나오는 사건이다(k가 작으면 임계값이 없는 유사 사건만 뽑힌 사건이 빠진다. 빠진 수는 numbers.json의 set_dropped_by_k). 왼쪽 = 6개 조합 평균 브라이어 점수 변화율(%%, 음수 = 유사 사건 반영이 M1보다 낫다), 오른쪽 = M1보다 유의하게 나아진 조합 수(t ≤ −%.2f, 6개 중). "
           "k가 작으면 유사 사건 비율이 몇 가지 값뿐이다. 직전 사건은 텍스트가 있는 후보 가운데 가장 최근 k건. 값은 k마다 워크포워드로 다시 추정한 것이다. %s" % (K, T, DEF))
    W = 11.4
    fig, axs = grid(W, 1, 2, 3.4, 0.8, 0.3, 0.8, 0.1, title, sub, SRC(), pad=0.9, bottom=0.95)
    for ax, D, yl in zip(axs[0], (CH9, PS9), ("6개 조합 평균 브라이어 점수 변화율(%)", "M1보다 나아진 조합 수")):
        style(ax, "y")
        for n in COL:
            ax.plot(range(len(KS)), D[n], "-o", color=COL[n], lw=1.6, ms=5)
        ax.axhline(0, color=SEC, lw=0.8)
        ax.set_xticks(range(len(KS)), [str(k) for k in KS])
        ax.set_xlim(-0.2, len(KS) - 1 + 0.2)
        ax.set_xlabel("유사 사건 수 k")
        ax.set_ylabel(yl)
    axs[0][1].set_ylim(-0.3, len(CELLS) + 0.3)   # 조합 수는 0~6의 정수다
    axs[0][1].set_yticks(range(len(CELLS) + 1))
    axs[0][0].legend(handles=[Line2D([], [], marker="o", color=COL[n], lw=1.6, ms=5, label=NM[n].split("(")[0]) for n in COL], loc="lower left",
                     bbox_to_anchor=(0, 1.0), ncol=len(COL), frameon=False, fontsize=8, labelcolor=SEC)
    fig.savefig(out("09_k.png"))
    NUM["fig9"] = {"ks": list(KS), "set_dropped_by_k": {str(k): KN[k] for k in KS},"mean_change_pct": CH9, "cells_passed": PS9,
                   "cells": {str(k): {n: {ck(c): cellnum(KR[k][n][c]) for c in CELLS} for n in COL} for k in KS}}
    lap(9)

    # ================= 10. 점수 하나만의 판별력 =================
    SC10 = [("기저율(M0)", lambda c: R["text"][c]["auc"]["m0"]), ("변동성 지표", lambda c: R["text"][c]["auc"]["v"]), ("텍스트 기반 유사 사건 비율", lambda c: R["text"][c]["auc"]["e"]),
            ("국면 기반 유사 사건 비율", lambda c: R["regime"][c]["auc"]["e"]), ("직전 사건 비율", lambda c: R["recent"][c]["auc"]["e"]), ("무작위 추출 비율(평균)", lambda c: R["random"][c]["auc"]["e"])]
    M10 = [[f(c) for c in CELLS] for _, f in SC10]
    mA = {nm: mean(M10[i]) for i, (nm, _) in enumerate(SC10)}
    best = max(mA, key=lambda k: mA[k])
    title = "6개 조합 평균 AUC는 텍스트 기반 유사 사건 비율 %.2f, 국면 기반 유사 사건 비율 %.2f, 직전 사건 비율 %.2f이고, 가장 높은 점수는 %s(%.2f)이다" % (
        mA["텍스트 기반 유사 사건 비율"], mA["국면 기반 유사 사건 비율"], mA["직전 사건 비율"], best, mA[best])
    sub = ("점수 하나만으로 큰 폭 변동이 난 사건을 판별하는 정도(AUC, 0.5 = 판별 못함, 1 = 완전히 판별, 파랑 = 더 잘 판별). 같은 평가 사건(그림 5와 같은 집합)의 행에서 비교했다. "
           "유사 사건 비율 = 유사 사건 %d건 가운데 큰 폭 변동 비율(유사 사건 선정 기준만 다르다). 무작위 추출은 시드 %d개의 AUC 평균. %s" % (K, len(SEEDS), DEF))
    names10 = [nm for nm, _ in SC10]
    W = 12.6
    fig, axs = grid(W, 1, 1, 0.5 * len(names10), LW(names10), 0.3, 0.1, 0.1, title, sub, SRC(), pad=0.8, bottom=0.4)
    heat(axs[0][0], M10, HCOLS, 0.5, 0.15, rows=names10, fmt="%.2f", fs=8, cmap=cm.reversed())
    col_heads(axs[0][0], sers, len(HS))
    fig.savefig(out("10_auc.png"))
    NUM["fig10"] = {"auc": {nm: {ck(c): M10[i][j] for j, c in enumerate(CELLS)} for i, nm in enumerate(names10)}, "mean_auc": mA}
    lap(10)

    # ---------- 요약 ----------
    title_of = lambda e: e["doc"][0]["title"] if e.get("doc") else None   # noqa: E731
    EX = {}
    for t in ("us_mp", "trade"):
        e = next((x for x in reversed(TT.get(t, {"events": []})["events"]) if x.get("tx") and x["tx"]["nb"]), None)
        if e:
            EX[t] = {"date": e["date"], "title": title_of(e), "neighbors": [{"date": d, "title": title_of(EVD[t][d]), "similarity": s} for d, s in e["tx"]["nb"][:5]]}
    NUM["config"] = {"artifact": mid, "k": K, "min_past": MINP, "gap_days": GAPD, "top": TOP, "t_star": T, "min_events": events.MIN_EVENTS, "ks": list(KS), "seeds": len(SEEDS),
                     "models": {nm: m for nm, m in MODELS}, "q": big.Q, "win": big.WIN}
    NUM["text_block"] = {"model": B0["text"]["model"], "dim": B0["text"]["dim"], "max_tokens": B0["text"]["max_tokens"], "masked": B0["text"]["masked"],
                         "types": B0["text"]["types"], "artifact_text_model": blk["text"]["model"]}
    NUM["examples"] = EX
    NUM["missing"] = missing
    NUM["runtime_sec"] = time.time() - t0
    with open(os.path.join(HERE, "numbers.json"), "w") as f:
        json.dump(rd(NUM), f, ensure_ascii=False, indent=1)
    print("전체 %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
