"""큰 움직임(big.py) 점검 (네트워크·실제 DB 없음, 손으로 계산한 합성 자료와 변동성이 순환하는 합성 시장).

실행: cd backend && KECHO_REFRESH_MIN=0 .venv/bin/python -B tests/test_big.py
"""
import copy
import json
import math
import os
import sys
from datetime import date as Date, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import big, echo, events  # noqa: E402


def close(a, b, tol=1e-9):
    """두 값(또는 같은 길이 리스트)이 tol 안에서 같다. None은 None끼리."""
    if isinstance(a, (list, tuple)):
        assert len(a) == len(b), (a, b)
        for x, y in zip(a, b):
            close(x, y, tol)
        return
    assert (a is None and b is None) or (a is not None and b is not None and abs(a - b) <= tol), (a, b)


def weekdays(n, start=Date(2019, 1, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(1)
    return out


def floats(x):
    if isinstance(x, float):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from floats(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from floats(v)


def sigmoid(z):
    return 1 / (1 + math.exp(-z))


def lg(p):
    return math.log(p / (1 - p))


# ---------------------------------------------------------------- 손으로 센 prep·at

HN = 40
HD = weekdays(HN)
HY = [0.0]
for _j in range(1, HN):
    HY.append(HY[-1] + (1 if _j % 2 else 3))   # 일별 변화가 1, 3 교대(홀수 날 1, 짝수 날 3)
HRAW = {"kr_kospi_d": {d: math.exp(y / 100) for d, y in zip(HD, HY)}}   # kospi는 log: 100·ln(값) = HY
HP = big.prep(HRAW, q=0.5, win=4, lam=0.5)


def test_prep_by_hand():
    """변화 1, 3 교대. EWMA(감쇠 0.5): s2[20] = (10·1 + 10·9)/20 = 5, 21 → 3, 22 → 6, 23 → 3.5, 24 → 6.25, 25 → 3.625.
    a1[j] = j가 짝수면 1, 홀수면 3. 창 4개(두 개씩 1, 3)의 중앙값 = 2. a5[j] = 짝수 9, 홀수 11 → 중앙값 10."""
    assert list(HP) == ["kr_kospi_d"]            # raw에 없는 계열은 뺀다
    x = HP["kr_kospi_d"]
    close(list(x["y"]), HY, 1e-9)
    assert x["dates"] == HD and np.isnan(x["sig"][:20]).all()
    close([x["sig"][j] ** 2 for j in range(20, 26)], [5, 3, 6, 3.5, 6.25, 3.625])
    close(list(x["a"][1][:4]), [1, 3, 1, 3])
    close(list(x["a"][5][:2]), [9, 11])
    assert np.isnan(x["a"][1][HN - 1]) and not np.isnan(x["a"][1][HN - 2]) and np.isnan(x["a"][5][HN - 5]) and not np.isnan(x["a"][5][HN - 6])
    assert np.isnan(x["thr"][1][:4]).all() and np.isnan(x["thr"][5][:8]).all()          # p − h − win + 1 ≥ 0이어야 한다
    close(list(x["thr"][1][4:]), [2.0] * (HN - 4))
    close(list(x["thr"][5][8:]), [10.0] * (HN - 8))
    # 분위는 선형 보간: q = 0.8이면 창 [1, 3, 1, 3]의 정렬 [1, 1, 3, 3]에서 위치 0.8·3 = 2.4 → 3
    close(float(big.prep(HRAW, q=0.8, win=4, lam=0.5)["kr_kospi_d"]["thr"][1][10]), 3.0)
    lv = big.prep({"kr_rate3_d": {d: y for d, y in zip(HD, HY)}}, q=0.5, win=4)["kr_rate3_d"]      # level 계열은 값 그대로
    close(list(lv["y"]), HY)
    close(float(lv["sig"][20] ** 2), 5.0)


def test_at_by_hand():
    d = HD[25]
    a = big.at(HP, "kr_kospi_d", 1, d, "next_day")        # pre = 그날(25번째 관측)
    assert (a["p"], a["pre"], a["post"]) == (25, HD[25], HD[26])
    close([a["thr"], a["v"], a["ratio"]], [2.0, math.log(math.sqrt(3.625) / 2), 1.5])   # a1[25] = 3
    a5 = big.at(HP, "kr_kospi_d", 5, d, "next_day")
    assert (a5["pre"], a5["post"]) == (HD[25], HD[30])
    close([a5["thr"], a5["v"], a5["ratio"]], [10.0, math.log(math.sqrt(3.625) * math.sqrt(5) / 10), 1.1])   # a5[25] = 11
    s = big.at(HP, "kr_kospi_d", 1, d, "same_day")        # same_day의 pre = 전날(24번째), a1[24] = 1
    assert (s["p"], s["post"]) == (24, HD[25])
    close([s["v"], s["ratio"]], [math.log(math.sqrt(6.25) / 2), 0.5])
    end = big.at(HP, "kr_kospi_d", 1, HD[HN - 1], "next_day")   # 자료 끝: 기준은 있고 post·ratio는 없다
    assert end["post"] is None and end["ratio"] is None and abs(end["thr"] - 2.0) < 1e-9
    e5 = big.at(HP, "kr_kospi_d", 5, HD[HN - 3], "next_day")
    assert e5["post"] is None and e5["ratio"] is None
    assert big.at(HP, "kr_kospi_d", 1, HD[19], "next_day") is None      # sig[19]가 NaN
    assert big.at(HP, "kr_kospi_d", 1, "2000-01-01", "next_day") is None   # 첫 관측 전(p < 0)
    assert big.at(HP, "kr_fx_d", 1, d, "next_day") is None              # 없는 계열
    flat = big.prep({"kr_kospi_d": {d: 1000.0 for d in HD}}, q=0.5, win=4)   # 변화가 모두 0이면 thr = 0 → None
    assert big.at(flat, "kr_kospi_d", 1, HD[30], "next_day") is None


# ---------------------------------------------------------------- fit, auc, cluster_t

def test_fit_vs_statsmodels():
    from statsmodels.discrete.discrete_model import Logit
    rng = np.random.default_rng(1)
    X = np.column_stack([np.ones(500), rng.standard_normal(500), rng.standard_normal(500)])
    y = (rng.random(500) < 1 / (1 + np.exp(-(X @ np.array([-1.0, 1.5, -0.7]))))).astype(float)
    b = big.fit(X, y)
    ref = np.asarray(Logit(y, X).fit(disp=0).params)
    assert np.abs(b - ref).max() < 1e-4, (b, ref)
    assert np.abs(big.fit(X, y, b0=ref + 0.3) - b).max() < 1e-6      # 이어 시작해도 같은 답
    x = rng.standard_normal(60)
    sep = big.fit(np.column_stack([np.ones(60), x]), (x > 0).astype(float))   # 완전 분리: 예외 없이 유한한 계수
    assert np.isfinite(sep).all() and sep[1] > 5


def test_auc():
    close(big.auc([0.1, 0.4, 0.35, 0.8], [0, 0, 1, 1]), 0.75)
    close(big.auc([1, 1, 2, 2], [0, 1, 0, 1]), 0.5)                  # 동률은 평균 순위: (0.5 + 0 + 1 + 0.5) / 4
    close(big.auc([3, 2, 1, 0], [1, 1, 0, 0]), 1.0)
    assert big.auc([1, 2, 3], [1, 1, 1]) is None and big.auc([1, 2, 3], [0, 0, 0]) is None


def test_cluster_t():
    d = [float(k) for k in range(10) for _ in range(2)]             # 묶음 k마다 값이 k인 행 2개
    g = [k for k in range(10) for _ in range(2)]
    # d̄ = 4.5, S_k = 2(k − 4.5), ΣS² = 330, N = 20: var = 10/9 · 330 / 400
    close(big.cluster_t(d, g), 4.5 / math.sqrt(10 / 9 * 330 / 400))
    close(big.cluster_t([-x for x in d], g), -4.5 / math.sqrt(10 / 9 * 330 / 400))
    assert big.cluster_t(d[:18], g[:18]) is None                    # 묶음 9개 < MIN_GROUPS
    assert big.cluster_t([2.0] * 20, g) is None                     # 분산 0
    close(big.cluster_t(d, [str(k) for k in g]), big.cluster_t(d, g))   # 묶음 이름은 무엇이든 된다


# ---------------------------------------------------------------- walk

def hand_rows(n=80, seed=3):
    """행 i: pre = D[i], post = D[i + 3]. y는 v에 달렸다(잡음 섞음)."""
    rng = np.random.default_rng(seed)
    D = weekdays(n + 5)
    rs = []
    for i in range(n):
        v = float(rng.standard_normal())
        rs.append({"type": "a" if i % 2 else "b", "date": D[i], "pre": D[i], "post": D[i + 3], "y": int(v + 0.6 * rng.standard_normal() > 0),
                   "ratio": None, "thr": 1.0, "v": v, "m0": float(rng.uniform(0.1, 0.4)), "e": float(rng.uniform(0.1, 0.4)),
                   "base": (1, 5), "nb": (1, 5)})
    return rs


def hand_X(rs):
    one = np.ones(len(rs))
    lm, v, le = (np.array([f(r) for r in rs]) for f in (lambda r: lg(r["m0"]), lambda r: r["v"], lambda r: lg(r["e"])))
    return np.column_stack([one, lm, v]), np.column_stack([one, lm, v, le]), np.array([r["y"] for r in rs], float)


def test_walk_sample():
    """행 i의 학습 표본 = post = D[j + 3] ≤ D[i]인 j ≤ i − 3, 곧 i − 2개. min_train = 20이면 i ≥ 22부터 p가 있다."""
    rs = hand_rows()
    out, coef = big.walk(rs, min_train=20)
    assert out is rs and [r["p1"] is None and r["p2"] is None for r in rs[:22]] == [True] * 22
    assert all(0 < r["p1"] < 1 and 0 < r["p2"] < 1 for r in rs[22:])
    X1, X2, y = hand_X(rs)
    for i in (22, 30, 61):
        n = i - 2
        close(rs[i]["p1"], sigmoid(float(X1[i] @ big.fit(X1[:n], y[:n]))), 1e-6)
        close(rs[i]["p2"], sigmoid(float(X2[i] @ big.fit(X2[:n], y[:n]))), 1e-6)
    close(coef["m1"], list(big.fit(X1, y)), 1e-6)
    close(coef["m2"], list(big.fit(X2, y)), 1e-6)
    assert len(coef["m1"]) == 3 and len(coef["m2"]) == 4
    # y가 없는 행(자료 끝)은 학습에서 빠진다: 마지막 행의 y를 None으로 두면 coef는 앞 행들로만
    rs2 = hand_rows()
    rs2[-1]["y"] = None
    _, coef2 = big.walk(rs2, min_train=20)
    close(coef2["m1"], list(big.fit(X1[:-1], y[:-1])), 1e-6)
    assert big.walk(hand_rows(15), min_train=20)[1] is None and big.walk([], 20) == ([], None)


def test_walk_no_leak():
    """행 40의 학습 표본은 j ≤ 37. 38 이후 행의 y를 뒤집어도 행 40(과 그 앞)의 p는 그대로, 뒤쪽 행은 달라진다."""
    a, b = hand_rows(), hand_rows()
    for r in b[38:]:
        r["y"] = 1 - r["y"]
    big.walk(a, min_train=20)
    big.walk(b, min_train=20)
    for i in range(22, 41):
        assert a[i]["p1"] == b[i]["p1"] and a[i]["p2"] == b[i]["p2"], i
    assert abs(a[60]["p1"] - b[60]["p1"]) > 1e-4


def test_walk_informative():
    """y가 v에 달렸으면 M1의 AUC가 M0(m0는 잡음)보다 높고 0.6을 넘는다."""
    rs = hand_rows(300, seed=5)
    big.walk(rs, min_train=50)
    s = big.score([dict(r, pre=r["pre"]) for r in rs])
    assert s["auc"]["m1"] > 0.6 and s["auc"]["v"] > 0.6 and s["auc"]["m1"] > s["auc"]["m0"], s["auc"]


# ---------------------------------------------------------------- score

def test_score_by_hand():
    rs = []
    for g in range(12):                                              # 분기 12개, 분기마다 y = 1, 0 한 행씩
        pre = "%d-%02d-15" % (2019 + g // 4, 1 + 3 * (g % 4))
        rs.append({"pre": pre, "y": 1, "m0": 0.5, "e": 0.5, "v": 1.0, "p0": 0.6, "p1": 0.7 + 0.01 * g, "p2": 0.8 + 0.01 * g})
        rs.append({"pre": pre, "y": 0, "m0": 0.5, "e": 0.5, "v": -1.0, "p0": 0.4, "p1": 0.3 - 0.01 * g, "p2": 0.2 - 0.01 * g})
    rs += [{"pre": "2019-01-15", "y": 1, "m0": 0.5, "e": 0.5, "v": 1.0, "p0": None, "p1": None, "p2": None},      # p가 없는 행과 y가 없는 행은 뺀다
           {"pre": "2019-01-15", "y": None, "m0": 0.5, "e": 0.5, "v": 1.0, "p0": 0.5, "p1": 0.5, "p2": 0.5}]
    s = big.score(rs)
    assert (s["n"], s["groups"]) == (24, 12) and s["rate"] == 0.5
    close([s["brier"]["m0"], s["brier"]["e"], s["brier"]["mc"]], [0.25, 0.25, 0.16])
    close(s["brier"]["m1"], float(np.mean([(0.3 - 0.01 * g) ** 2 for g in range(12)] + [(0.3 - 0.01 * g) ** 2 for g in range(12)])))
    close([s["auc"]["v"], s["auc"]["m1"], s["auc"]["m2"], s["auc"]["m0"], s["auc"]["e"]], [1.0, 1.0, 1.0, 0.5, 0.5])
    assert s["t"]["m1_mc"] is not None and s["t"]["m1_mc"] < 0       # M1(0.3 − 0.01g 근처)이 M0′(0.4)보다 낫다
    assert s["t"]["e_m0"] is None                                    # 차이가 모두 0
    qs = [big._quarter(r["pre"]) for r in rs[:24]]
    assert qs[0] == "2019-Q1" and qs[-1] == "2021-Q4" and big._quarter("2020-07-01") == "2020-Q3"
    d10 = [(r["p1"] - r["y"]) ** 2 - 0.25 for r in rs[:24]]
    close(s["t"]["m1_m0"], big.cluster_t(d10, qs))
    close(s["t"]["m1_mc"], big.cluster_t([(r["p1"] - r["y"]) ** 2 - (r["p0"] - r["y"]) ** 2 for r in rs[:24]], qs))
    close(s["t"]["m2_m1"], big.cluster_t([(r["p2"] - r["y"]) ** 2 - (r["p1"] - r["y"]) ** 2 for r in rs[:24]], qs))
    assert s["t"]["m1_m0"] < 0 and s["t"]["m2_m1"] < 0 and list(s["t"]) == ["m1_m0", "m1_mc", "m2_m1", "m2_m0", "e_m0"]
    assert list(s["auc"]) == ["m0", "v", "e", "m1", "m2"] and list(s["brier"]) == ["m0", "mc", "e", "m1", "m2"]
    assert big.score([]) is None and big.score([{"pre": "2019-01-15", "y": 1, "m0": .5, "e": .5, "v": 0, "p0": None, "p1": None, "p2": None}]) is None


# ---------------------------------------------------------------- 합성 시장: 변동성이 300일 주기로 e^±1배 순환

N = 3000
DAYS = weekdays(N)


def synth_raw(seed=7):
    rng = np.random.default_rng(seed)
    sg = np.exp(np.sin(2 * np.pi * np.arange(N) / 300))
    raw = {}
    for s in big.SERIES:
        y = np.cumsum(sg * rng.standard_normal(N))
        raw[s] = {d: float(1000 * math.exp(v / 100) if events.kind(s) == "log" else 50 + v) for d, v in zip(DAYS, y)}
    return raw


def synth_blk(seed=11):
    """유형 2개(us_mp는 next_day에 크기 있음, trade는 same_day에 크기 없음), 8영업일마다 사건. 국면 특징·크기는 잡음이다(이웃은 정보가 없다)."""
    rng = np.random.default_rng(seed)

    def evs(off, sized):
        return [{"date": DAYS[i], "size": float(rng.standard_normal()) if sized else None, "f": [float(x) for x in rng.standard_normal(7)]}
                for i in range(300 + off, N - 30, 8)]

    return {"types": {"us_mp": {"rule": "next_day", "size": True, "events": evs(0, True)},
                      "trade": {"rule": "same_day", "size": False, "events": evs(4, False)}},
            "now": {"date": DAYS[-1], "f": [float(x) for x in rng.standard_normal(7)]}}


RAW = synth_raw()
BLK = synth_blk()
PP = big.prep(RAW)
G = big.block(BLK, RAW)
BLK["big"] = G


def text_blk():
    """synth_blk와 같은 사건에 글 이웃을 단 것. us_mp는 후보 가운데 20개를 무작위로 골라 유사도 순으로 달고, trade는 글이 없다."""
    b = synth_blk()
    rng = np.random.default_rng(5)
    evs = b["types"]["us_mp"]["events"]
    for e in evs:
        cands = echo._cands(evs, e["date"], echo.GAP["daily"])
        order = rng.permutation(len(cands))[:20]
        e["tx"] = {"n": len(cands), "nb": [[cands[j]["date"], round(0.9 - 0.01 * r, 6)] for r, j in enumerate(order)]}
    b["text"] = {"model": "t"}
    return b


TB = text_blk()
GT = big.block(TB, RAW)
TB["big"] = GT
CELLS =[(s, h) for s in big.SERIES for h in big.HS]


def walked(blk, pp, crit="regime"):
    rs = big.rows(blk, pp, crit)
    for c in rs:
        big.walk(rs[c])
    return rs


ROWS = walked(BLK, PP)


def test_rows_by_hand():
    """한 사건의 6칸: 이웃은 한 번 구하고 칸마다 같이 쓴다. 센 수는 후보·이웃의 ratio > 1을 직접 센 값과 같다."""
    assert list(ROWS) == CELLS
    evs = BLK["types"]["us_mp"]["events"]
    e = evs[200]
    cands = echo._cands(evs, e["date"], echo.GAP["daily"])
    _, _, picks = echo._rank(e["size"], e["f"], cands, "regime", echo.K)
    assert len(picks) == echo.K
    for (s, h) in CELLS:
        row = next(r for r in ROWS[s, h] if r["type"] == "us_mp" and r["date"] == e["date"])
        lab = lambda ev: big.at(PP, s, h, ev["date"], "next_day")   # noqa: E731
        ls = [a["ratio"] > 1 for a in map(lab, cands) if a and a["ratio"] is not None]
        ns = [a["ratio"] > 1 for a in (lab(c) for c, *_ in picks) if a and a["ratio"] is not None]
        assert row["base"] == (sum(ls), len(ls)) and row["nb"] == (sum(ns), len(ns)), (s, h)
        close([row["m0"], row["e"]], [(sum(ls) + 0.5) / (len(ls) + 1), (sum(ns) + 0.5) / (len(ns) + 1)])
        me = lab(e)
        assert row["pre"] == me["pre"] and row["post"] == me["post"] and row["thr"] == me["thr"] and row["v"] == me["v"]
        assert row["y"] == int(me["ratio"] > 1) and row["ratio"] == me["ratio"]
    for c, rs in ROWS.items():
        assert [(r["pre"], r["type"]) for r in rs] == sorted((r["pre"], r["type"]) for r in rs), c
        assert all(r["post"] > r["pre"] and 0 < r["m0"] < 1 and 0 < r["e"] < 1 and r["y"] in (0, 1, None) for r in rs)
        assert all((r["y"] is None) == (r["ratio"] is None) for r in rs) and {r["type"] for r in rs} == {"us_mp", "trade"}
        assert sum(r["p1"] is not None for r in rs) > 200 and rs[0]["p1"] is None
    both = big.rows(BLK, PP, "both")                                       # 크기 없는 유형은 both가 regime으로 내려간다
    t = lambda rs: [(r["date"], r["nb"]) for r in rs[("kr_fx_d", 1)] if r["type"] == "trade"]   # noqa: E731
    assert t(both) == t(big.rows(BLK, PP, "regime")) and both[("kr_fx_d", 1)] != big.rows(BLK, PP, "regime")[("kr_fx_d", 1)]


def test_no_leak_prep_and_rows():
    """X일 뒤의 원자료를 바꿔도 X일 이전의 thr·sig, 그리고 pre가 X−10일 이전인 행의 모든 값(p1·p2 포함)은 그대로다."""
    X = N // 2
    raw2 = {s: {d: (v * 1.37 + 11 if d > DAYS[X] else v) for d, v in o.items()} for s, o in RAW.items()}
    pp2 = big.prep(raw2)
    for s in big.SERIES:
        for h in big.HS:
            assert np.array_equal(PP[s]["thr"][h][:X + 1], pp2[s]["thr"][h][:X + 1], equal_nan=True), (s, h)
            assert not np.array_equal(PP[s]["thr"][h][X + 50:], pp2[s]["thr"][h][X + 50:], equal_nan=True), (s, h)
        assert np.array_equal(PP[s]["sig"][:X + 1], pp2[s]["sig"][:X + 1], equal_nan=True)
        assert PP[s]["dates"] == pp2[s]["dates"]
    rows2 = walked(BLK, pp2)
    cut = DAYS[X - 10]
    for c in CELLS:
        a = [r for r in ROWS[c] if r["pre"] <= cut]
        b = [r for r in rows2[c] if r["pre"] <= cut]
        assert len(a) == len(b) > 100, c
        for x, y in zip(a, b):
            assert (x["type"], x["date"], x["pre"], x["post"], x["y"], x["base"], x["nb"]) == (y["type"], y["date"], y["pre"], y["post"], y["y"], y["base"], y["nb"])
            close([x[k] for k in ("thr", "v", "m0", "e", "ratio")], [y[k] for k in ("thr", "v", "m0", "e", "ratio")], 1e-12)
            close([x["p1"], x["p2"]], [y["p1"], y["p2"]], 1e-12)
        assert any(x["thr"] != y["thr"] for x, y in zip(ROWS[c][-40:], rows2[c][-40:]))   # 시험이 뭔가를 본다


# ---------------------------------------------------------------- block

def test_block_shape():
    g = G
    assert list(g) == ["q", "win", "lam", "hs", "series", "min_train", "t_star", "k", "now", "crits", "check", "limits"]
    assert g["crits"] == ["regime", "both"] == list(big.crits(BLK)) and big.CRITS == ("regime", "both")   # 글이 없으면 text 기준은 없다
    assert (g["q"], g["win"], g["lam"], g["hs"], g["series"], g["min_train"], g["t_star"], g["k"]) == \
        (0.8, 250, 0.94, [1, 5], ["kr_fx_d", "kr_rate3_d", "kr_kospi_d"], 200, 1.96, echo.K)
    assert g["limits"] == big.LIMITS and len(g["limits"]) == 6 and g["limits"][0].startswith("방향은 말하지 않는다")   # 글이 없으면 글 기준 문장도 없다
    assert list(g["now"]) == list(big.SERIES) and g["now"]["kr_fx_d"]["date"] == DAYS[-1]
    assert len(g["now"]["kr_fx_d"]["thr"]) == 2 and all(x > 0 for s in big.SERIES for x in g["now"][s]["thr"])
    assert list(g["check"]) == ["regime", "both"] and all(list(g["check"][c]) == list(big.SERIES) for c in g["check"])
    for crit in g["check"]:
        for s in big.SERIES:
            assert list(g["check"][crit][s]) == ["1", "5"]
            for h, cell in g["check"][crit][s].items():
                assert list(cell) == ["all", "types", "verified", "coef"] and list(cell["types"]) == ["us_mp", "trade"]
                assert list(cell["verified"]) == ["vol", "echo"] and len(cell["coef"]["m1"]) == 3 and len(cell["coef"]["m2"]) == 4
                a = cell["all"]
                assert a["n"] > 150 and 0.05 < a["rate"] < 0.5 and a["groups"] >= 10, (crit, s, h, a["n"], a["rate"])
                assert all(x is not None and x["n"] >= events.MIN_EVENTS for x in cell["types"].values())
                tt = a["t"]
                ok = lambda x: x is not None and x <= -1.96   # noqa: E731
                assert cell["verified"]["vol"] == (ok(tt["m1_m0"]) and ok(tt["m1_mc"]))      # 두 조건을 모두 통과해야 한다
                assert cell["verified"]["echo"] == (a["t"]["m2_m1"] is not None and a["t"]["m2_m1"] <= -1.96)
    assert json.dumps(g, allow_nan=False) and all(x == round(x, 6) and math.isfinite(x) for x in floats(g))      # JSON, 반올림
    assert big.block(copy.deepcopy(BLK), RAW) == G                                                               # 같은 입력이면 같은 블록


def test_block_signal():
    """변동성이 순환하면 최근 변동성(v)이 큰 움직임을 알려 준다: M1이 M0보다 낫고, 검증을 통과한다. 이웃은 잡음이라 M2의 통과 여부는 보지 않는다."""
    for s in big.SERIES:
        for h in ("1", "5"):
            c = G["check"]["regime"][s][h]
            a = c["all"]
            assert a["auc"]["v"] > 0.6 and a["auc"]["m1"] > 0.6 and a["auc"]["m1"] > a["auc"]["m0"], (s, h, a["auc"])
            assert a["brier"]["m1"] < a["brier"]["m0"] and a["t"]["m1_m0"] < 0 and c["verified"]["vol"], (s, h, a["t"])


def test_block_events():
    """사건마다 b: 6칸의 thr·ratio·p_vol, p_echo는 기준별. 걸어가며 구한 행의 값과 같다(반올림)."""
    for t, ty in BLK["types"].items():
        for e in ty["events"]:
            assert list(e["b"]) == list(big.SERIES) and list(e["b"]["kr_kospi_d"]) == ["thr", "ratio", "p_vol", "p_echo"]
            assert list(e["b"]["kr_kospi_d"]["p_echo"]) == ["regime", "both"] and len(e["b"]["kr_kospi_d"]["thr"]) == 2
    assert json.dumps([e["b"] for e in BLK["types"]["us_mp"]["events"]], allow_nan=False)
    e = BLK["types"]["us_mp"]["events"][200]
    for s in big.SERIES:
        for i, h in enumerate(big.HS):
            a = big.at(PP, s, h, e["date"], "next_day")
            row = next(r for r in ROWS[s, h] if r["type"] == "us_mp" and r["date"] == e["date"])
            assert e["b"][s]["thr"][i] == echo._r(a["thr"]) and e["b"][s]["ratio"][i] == echo._r(a["ratio"])
            assert e["b"][s]["p_vol"][i] == echo._r(row["p1"]) and e["b"][s]["p_vol"][i] is not None
    first = BLK["types"]["us_mp"]["events"][0]                             # 후보가 모자란 첫 사건: 확률은 없다
    assert all(x is None for s in big.SERIES for x in first["b"][s]["p_vol"] + first["b"][s]["p_echo"]["regime"])
    close(G["now"]["kr_kospi_d"]["thr"], [echo._r(big.at(PP, "kr_kospi_d", h, BLK["now"]["date"], "next_day")["thr"]) for h in big.HS])


# ---------------------------------------------------------------- view

def forced(verified=True, src=None):
    """검증 통과 여부를 모두 verified로 고정한 블록 복사본."""
    b = copy.deepcopy(BLK if src is None else src)
    for crit in b["big"]["check"].values():
        for s in crit.values():
            for cell in s.values():
                cell["verified"] = {"vol": verified, "echo": verified}
    return b


def search_like(blk, t, date, criterion="regime", k=echo.K, now=False, gap=45):
    """echo.search가 돌려주는 것 가운데 view가 읽는 부분."""
    evs = blk["types"][t]["events"]
    e = None if now else next(x for x in evs if x["date"] == date)
    cands = echo._cands(evs, blk["now"]["date"] if now else date, 0 if now else gap)
    _, _, picks = echo._rank(None if now else e["size"], blk["now"]["f"] if now else e["f"], cands, criterion, k, None if now else e.get("tx"))
    return {"type": t, "k": k, "criterion": criterion, "gap_days": 0 if now else gap,
            "query": {"date": blk["now"]["date"] if now else date, "now": now}, "neighbors": [{"date": c["date"]} for c, *_ in picks]}


def counts(evs, s, i):
    rs = [e["b"][s]["ratio"][i] for e in evs]
    return [sum(1 for r in rs if r is not None and r > 1), sum(1 for r in rs if r is not None)]


def test_view_past():
    b = forced()
    evs = b["types"]["us_mp"]["events"]
    e = evs[200]
    res = search_like(b, "us_mp", e["date"])
    v = big.view(b, res)
    assert list(v) == ["hs", "q", "win", "cells", "neighbors"] and v["hs"] == [1, 5] and (v["q"], v["win"]) == (0.8, 250)
    assert list(v["cells"]) == list(big.SERIES) and all(len(c) == 2 for c in v["cells"].values())
    cands = echo._cands(evs, e["date"], 45)
    nbs = [x for x in evs if x["date"] in {n["date"] for n in res["neighbors"]}]
    assert len(nbs) == echo.K and set(v["neighbors"]) == {n["date"] for n in res["neighbors"]}
    for s in big.SERIES:
        assert all(v["neighbors"][x["date"]][s] == x["b"][s]["ratio"] for x in nbs)
        for i, h in enumerate(big.HS):
            c = v["cells"][s][i]
            assert c["thr"] == e["b"][s]["thr"][i] and c["ratio"] == e["b"][s]["ratio"][i] and c["ratio"] is not None
            assert c["base"] == counts(cands, s, i) and c["nb"] == counts(nbs, s, i)
            row = next(r for r in ROWS[s, h] if r["type"] == "us_mp" and r["date"] == e["date"])
            assert tuple(c["base"]) == row["base"] and tuple(c["nb"]) == row["nb"]                 # 걸어가며 쓴 수와 같다
            assert c["p_vol"] == e["b"][s]["p_vol"][i] is not None and c["p_echo"] == e["b"][s]["p_echo"]["regime"][i] is not None
    assert json.dumps(v, allow_nan=False)
    v2 = big.view(b, search_like(b, "us_mp", e["date"], "both"))                                    # both 기준: 검증을 통과해도 p_echo는 싣지 않는다
    assert all(v2["cells"][s][i]["p_echo"] is None and v2["cells"][s][i]["p_vol"] == v["cells"][s][i]["p_vol"] for s in big.SERIES for i in range(2))
    r3 = search_like(b, "us_mp", e["date"], k=5)                                                    # k ≠ echo.K: p_echo 없음, p_vol은 그대로
    v3 = big.view(b, r3)
    assert all(v3["cells"][s][i]["p_echo"] is None and v3["cells"][s][i]["p_vol"] == v["cells"][s][i]["p_vol"] for s in big.SERIES for i in range(2))
    v4 = big.view(b, dict(search_like(b, "us_mp", e["date"], "all"), criterion="all"))              # CRITS 밖 기준: p_echo 없음
    assert all(v4["cells"][s][i]["p_echo"] is None for s in big.SERIES for i in range(2))
    nv = forced(False)                                                                              # 검증을 통과하지 못한 칸: 확률은 None
    v5 = big.view(nv, search_like(nv, "us_mp", e["date"]))
    assert all(c["p_vol"] is None and c["p_echo"] is None and c["thr"] is not None for cs in v5["cells"].values() for c in cs)
    half = forced()                                                                                 # 이웃 반영만 통과 못 하면 p_vol만
    for s in half["big"]["check"]["regime"].values():
        for cell in s.values():
            cell["verified"]["echo"] = False
    v6 = big.view(half, search_like(half, "us_mp", e["date"]))
    assert all(c["p_vol"] is not None and c["p_echo"] is None for cs in v6["cells"].values() for c in cs)
    # 과거 후보가 없는 첫 사건: 센 수는 0건, 이웃도 없다
    early = big.view(b, search_like(b, "us_mp", evs[0]["date"]))
    assert early["neighbors"] == {} and early["cells"]["kr_fx_d"][0]["base"] == [0, 0]
    nob = copy.deepcopy(BLK)
    del nob["big"]
    assert big.view(nob, res) is None


def test_view_now():
    b = forced()
    res = search_like(b, "us_mp", None, now=True)
    v = big.view(b, res)
    evs = b["types"]["us_mp"]["events"]
    nbs = [x for x in evs if x["date"] in {n["date"] for n in res["neighbors"]}]
    assert len(nbs) == echo.K
    for s in big.SERIES:
        for i, h in enumerate(big.HS):
            c = v["cells"][s][i]
            assert c["ratio"] is None and c["thr"] == b["big"]["now"][s]["thr"][i]
            assert c["base"] == counts(evs, s, i) and c["nb"] == counts(nbs, s, i)
            m0, e_ = (c["base"][0] + 0.5) / (c["base"][1] + 1), (c["nb"][0] + 0.5) / (c["nb"][1] + 1)
            vv = b["big"]["now"][s]["v"][i]
            ck = b["big"]["check"]["regime"][s][str(h)]["coef"]
            close(c["p_vol"], sigmoid(ck["m1"][0] + ck["m1"][1] * lg(m0) + ck["m1"][2] * vv), 2e-6)
            close(c["p_echo"], sigmoid(ck["m2"][0] + ck["m2"][1] * lg(m0) + ck["m2"][2] * vv + ck["m2"][3] * lg(e_)), 2e-6)
    nv = forced(False)
    v2 = big.view(nv, search_like(nv, "us_mp", None, now=True))
    assert all(c["p_vol"] is None and c["p_echo"] is None for cs in v2["cells"].values() for c in cs)
    t = big.view(b, search_like(b, "trade", None, now=True))                                       # 크기 없는 유형도 같다
    assert all(len(cs) == 2 for cs in t["cells"].values()) and json.dumps(t, allow_nan=False)
    empty = copy.deepcopy(b)                                                                       # 사건이 없는 유형: 칸은 있고 후보 0 → 확률 None
    empty["types"]["trade"]["events"] = []
    te = big.view(empty, search_like(empty, "trade", None, now=True))
    assert all(c["base"] == [0, 0] and c["nb"] == [0, 0] and c["p_vol"] is None and c["p_echo"] is None for cs in te["cells"].values() for c in cs)
    gone = copy.deepcopy(b)                                                                        # 지금의 기준이 없는 계열은 칸이 None
    gone["big"]["now"]["kr_rate3_d"] = None
    assert big.view(gone, search_like(gone, "us_mp", None, now=True))["cells"]["kr_rate3_d"] == [None, None]


def test_view_edges():
    b = forced()
    e = b["types"]["us_mp"]["events"][200]
    b2 = copy.deepcopy(b)                                                    # 과거 사건의 thr가 없는 칸(자료 시작 부근 등)은 None
    next(x for x in b2["types"]["us_mp"]["events"] if x["date"] == e["date"])["b"]["kr_rate3_d"]["thr"][1] = None
    v = big.view(b2, search_like(b2, "us_mp", e["date"]))
    assert v["cells"]["kr_rate3_d"][1] is None and v["cells"]["kr_rate3_d"][0] is not None and v["cells"]["kr_fx_d"][1] is not None
    r0 = ROWS[("kr_kospi_d", 1)][0]                                          # 검증은 통과했지만 학습 표본이 200행 전이라 저장된 p가 None
    assert r0["p1"] is None and b["big"]["check"]["regime"]["kr_kospi_d"]["1"]["verified"] == {"vol": True, "echo": True}
    c = big.view(b, search_like(b, r0["type"], r0["date"]))["cells"]["kr_kospi_d"][0]
    assert c["thr"] is not None and c["p_vol"] is None and c["p_echo"] is None


# ---------------------------------------------------------------- 글 기준(8단계)

def test_walk_ekeys():
    """기본 ekeys는 지금과 같은 숫자. 열을 더하면 M2의 계수가 늘고 손으로 맞춘 값과 같다. 빈 ekeys의 M2는 M1과 같다."""
    a, b = hand_rows(), hand_rows()
    big.walk(a, min_train=20)
    _, cb = big.walk(b, min_train=20, ekeys=("e",))
    assert [(r["p0"], r["p1"], r["p2"]) for r in a] == [(r["p0"], r["p1"], r["p2"]) for r in b]
    rs = hand_rows()
    for i, r in enumerate(rs):
        r["et"] = 0.1 + 0.3 * ((i * 7) % 10) / 10
    _, coef = big.walk(rs, min_train=20, ekeys=("e", "et"))
    assert len(coef["m1"]) == 3 and len(coef["m2"]) == 5 and len(cb["m2"]) == 4
    X1, X2, y = hand_X(rs)
    X3 = np.column_stack([X2, [lg(r["et"]) for r in rs]])
    close(rs[30]["p2"], sigmoid(float(X3[30] @ big.fit(X3[:28], y[:28]))), 1e-6)
    close(coef["m2"], list(big.fit(X3, y)), 1e-6)
    assert [r["p1"] for r in rs] == [r["p1"] for r in b]                      # M1은 ekeys와 무관
    z = hand_rows()
    big.walk(z, min_train=20, ekeys=())
    close([r["p2"] for r in z[22:]], [r["p1"] for r in z[22:]], 1e-9)


def test_text_rows():
    assert big.crits(BLK) == big.CRITS and big.crits(TB) == big.CRITS + ("text",) and big.crits(dict(TB, text=None)) == big.CRITS
    assert big.rows(TB, PP, "regime") == big.rows(BLK, PP, "regime")          # 글을 달아도 숫자 기준은 그대로
    rs = big.rows(TB, PP, "text")
    assert list(rs) == CELLS and all({r["type"] for r in c} == {"us_mp"} for c in rs.values())   # trade는 글이 없어 행이 없다
    evs = TB["types"]["us_mp"]["events"]
    e = evs[200]
    cands = echo._cands(evs, e["date"], echo.GAP["daily"])
    picks = echo._rank(e["size"], e["f"], cands, "text", echo.K, e["tx"])[2]
    assert len(picks) == echo.K and [c["date"] for c, *_ in picks] == [d for d, _ in e["tx"]["nb"][:echo.K]]
    reg = {(r["type"], r["date"]): r for r in big.rows(TB, PP, "regime")[("kr_fx_d", 1)]}
    for (s, h) in CELLS:
        row = next(r for r in rs[s, h] if r["date"] == e["date"])
        ns = [a["ratio"] > 1 for a in (big.at(PP, s, h, c["date"], "next_day") for c, *_ in picks) if a and a["ratio"] is not None]
        assert row["nb"] == (sum(ns), len(ns)), (s, h)
        close([row["m0"], row["e"]], [(row["base"][0] + 0.5) / (row["base"][1] + 1), (sum(ns) + 0.5) / (len(ns) + 1)])
    assert next(r for r in rs[("kr_fx_d", 1)] if r["date"] == e["date"])["base"] == reg[("us_mp", e["date"])]["base"]   # m0는 같은 유형의 앞선 사건 전부
    few = copy.deepcopy(TB)
    few["types"]["us_mp"]["events"][200]["tx"]["n"] = echo.MIN_PAST - 1       # 글이 있는 후보가 모자란 사건은 건너뛴다
    none = copy.deepcopy(TB)
    del none["types"]["us_mp"]["events"][201]["tx"]
    for blk, d in ((few, e["date"]), (none, evs[201]["date"])):
        assert all(r["date"] != d for r in big.rows(blk, PP, "text")[("kr_fx_d", 1)])
    assert {e["date"], evs[201]["date"]} <= {r["date"] for r in rs[("kr_fx_d", 1)]}   # 건너뛰지 않으면 행이 있다


def test_text_block():
    g = GT
    assert g["crits"] == ["regime", "both", "text"] and list(g["check"]) == ["regime", "both", "text"]
    assert g["limits"] == big.LIMITS + [big.TEXT_LIMIT]   # 글이 있을 때만 글 기준 문장이 붙는다
    assert json.dumps(g, allow_nan=False) and all(x == round(x, 6) and math.isfinite(x) for x in floats(g))
    for s in big.SERIES:
        for h, cell in g["check"]["text"][s].items():
            assert list(cell) == ["all", "types", "verified", "coef"] and list(cell["verified"]) == ["vol", "echo"] and len(cell["coef"]["m2"]) == 4
            assert cell["types"]["trade"] is None and cell["types"]["us_mp"] is not None and cell["all"]["n"] > 30   # 글이 있는 유형만으로 검증
            t = cell["all"]["t"]["m2_m1"]
            assert cell["verified"]["echo"] == (t is not None and t <= -1.96)
    assert g["check"]["regime"] == G["check"]["regime"] and g["check"]["both"] == G["check"]["both"]   # 숫자 기준의 검증은 그대로
    evs = TB["types"]["us_mp"]["events"]
    assert all(list(e["b"]["kr_fx_d"]["p_echo"]) == ["regime", "both", "text"] for e in evs)
    assert all(e["b"][s]["p_echo"]["text"] == [None, None] for e in TB["types"]["trade"]["events"] for s in big.SERIES)   # 글이 없는 유형
    rs = big.rows(TB, PP, "text")
    for c in rs:
        big.walk(rs[c])
    e = evs[300]
    for s in big.SERIES:
        for i, h in enumerate(big.HS):
            row = next(r for r in rs[s, h] if r["date"] == e["date"])
            assert e["b"][s]["p_echo"]["text"][i] == echo._r(row["p2"]) is not None


def test_view_text():
    b = forced(src=TB)
    evs = b["types"]["us_mp"]["events"]
    e = evs[300]
    res = search_like(b, "us_mp", e["date"], "text")
    assert res["criterion"] == "text" and len(res["neighbors"]) == echo.K
    v = big.view(b, res)
    nbs = [x for x in evs if x["date"] in {n["date"] for n in res["neighbors"]}]
    cands = echo._cands(evs, e["date"], 45)
    for s in big.SERIES:
        for i, h in enumerate(big.HS):
            c = v["cells"][s][i]
            assert c["base"] == counts(cands, s, i) and c["nb"] == counts(nbs, s, i)
            assert c["p_echo"] == e["b"][s]["p_echo"]["text"][i] is not None and c["p_vol"] == e["b"][s]["p_vol"][i]
    r5 = big.view(b, search_like(b, "us_mp", e["date"], "text", k=5))          # k ≠ echo.K: p_echo 없음
    assert all(c["p_echo"] is None for cs in r5["cells"].values() for c in cs)
    half = forced(src=TB)                                                      # 글 기준의 검증만 통과 못 하면 text의 p_echo만 없다
    for s in half["big"]["check"]["text"].values():
        for cell in s.values():
            cell["verified"]["echo"] = False
    vt = big.view(half, search_like(half, "us_mp", e["date"], "text"))
    assert all(c["p_echo"] is None and c["p_vol"] is not None for cs in vt["cells"].values() for c in cs)
    vr = big.view(half, search_like(half, "us_mp", e["date"], "regime"))
    assert all(c["p_echo"] is not None for cs in vr["cells"].values() for c in cs)
    nv = forced(False, TB)
    assert all(c["p_echo"] is None and c["p_vol"] is None for cs in big.view(nv, search_like(nv, "us_mp", e["date"], "text"))["cells"].values() for c in cs)
    old = forced(src=BLK)                                                      # 글이 없는 블록(check에 text 없음)에 text 응답이 와도 p_echo는 없다
    assert all(c["p_echo"] is None for cs in big.view(old, dict(search_like(old, "us_mp", e["date"]), criterion="text"))["cells"].values() for c in cs)


# ---------------------------------------------------------------- 동률 라벨, 불변식, 음성 대조

def test_ties():
    """호가 단위 0.01의 수준 계열은 |변화|가 평소 기준과 정확히 같은 날이 많다. 정확히 같으면 큰 움직임이 아니다(y = 0).
    라벨(rows)과 화면의 센 수(view)는 같은 값을 써야 한다. 반올림 전의 ratio로 라벨을 정하던 코드는 이 시험이 실패한다."""
    n = 1200
    days = weekdays(n)
    rng = np.random.default_rng(6)
    k = np.cumsum(rng.choice([-2, -1, 0, 1, 2], size=n, p=[0.1, 0.25, 0.3, 0.25, 0.1]))
    raw = {"kr_rate3_d": {d: float(3 + 0.01 * int(x)) for d, x in zip(days, k)}}
    evs = [{"date": days[i], "size": float(rng.standard_normal()), "f": [float(x) for x in rng.standard_normal(7)]} for i in range(300, n - 30, 4)]
    blk = {"types": {"us_mp": {"rule": "next_day", "size": True, "events": evs}}, "now": {"date": days[-1], "f": [float(x) for x in rng.standard_normal(7)]}}
    pp = big.prep(raw)
    rs = big.rows(blk, pp, "regime")
    blk["big"] = big.block(blk, raw)
    for h in (1, 5):
        cell = rs["kr_rate3_d", h]
        ties = [r for r in cell if r["ratio"] == 1.0]
        assert len(ties) > (10 if h == 1 else 0) and all(r["y"] == 0 for r in ties), (h, len(ties))
        assert any(r["y"] == 1 for r in cell) and all(r["y"] == int(r["ratio"] > 1) for r in cell)
        byd = {r["date"]: r for r in cell}
        for e in evs:
            if e["date"] not in byd:
                continue
            c = big.view(blk, search_like(blk, "us_mp", e["date"]))["cells"]["kr_rate3_d"][(1, 5).index(h)]
            assert tuple(c["base"]) == byd[e["date"]]["base"] and tuple(c["nb"]) == byd[e["date"]]["nb"], (h, e["date"])
    assert big.view(blk, search_like(blk, "us_mp", evs[100]["date"]))["cells"]["kr_fx_d"] == [None, None]     # 자료가 없는 계열은 칸이 None


def test_invariants():
    """모든 행에서: 후보(가장 늦은 것)와 이웃의 창이 그 행의 pre 전에 끝난다. 학습 표본은 post ≤ pre인 행뿐이고, 직접 고른 표본으로
    맞춘 p1과 같다(표본이 min_train 미만이면 p가 없다). 같은 날 규칙(trade)도 지난다."""
    byd = {t: {e["date"]: e for e in ty["events"]} for t, ty in BLK["types"].items()}
    picks = {}
    for (s, h), rs in ROWS.items():
        for r in rs:
            t, ty = r["type"], BLK["types"][r["type"]]
            if (t, r["date"]) not in picks:
                e = byd[t][r["date"]]
                cands = echo._cands(ty["events"], e["date"], echo.GAP["daily"])
                picks[t, r["date"]] = [cands[-1]] + [p[0] for p in echo._rank(e["size"], e["f"], cands, "regime", echo.K)[2]]
            for c in picks[t, r["date"]]:
                a = big.at(PP, s, h, c["date"], ty["rule"])
                assert a["post"] is not None and a["post"] <= r["pre"], (s, h, r["date"], c["date"])
    for cell in (("kr_kospi_d", 5), ("kr_rate3_d", 1), ("kr_fx_d", 5)):
        rs = ROWS[cell]
        for r in rs[::40]:
            tr = [x for x in rs if x["y"] is not None and x["post"] <= r["pre"]]
            assert r not in tr and (len(tr) >= big.MIN_TRAIN) == (r["p1"] is not None), (cell, r["date"], len(tr))
            if r["p1"] is not None:
                X = np.array([[1, lg(x["m0"]), x["v"]] for x in tr])
                b = big.fit(X, [x["y"] for x in tr])
                close(r["p1"], sigmoid(float(np.array([1, lg(r["m0"]), r["v"]]) @ b)), 1e-5)
    assert {r["type"] for r in ROWS[("kr_kospi_d", 5)]} == {"us_mp", "trade"} and BLK["types"]["trade"]["rule"] == "same_day"


def test_negative_echo():
    """이웃의 국면 특징·크기가 잡음이면 이웃 비율은 쓸모가 없다: 두 기준 모두 6칸 어디서도 verified.echo가 참이 아니다.
    잡음 변수를 더하면 표본 밖 오차는 나빠지는 쪽이라, 씨앗에 아슬아슬하게 걸리지 않는다."""
    for crit in G["check"]:
        for s in big.SERIES:
            for h, c in G["check"][crit][s].items():
                t = c["all"]["t"]["m2_m1"]
                assert not c["verified"]["echo"] and (t is None or t > -1.96), (crit, s, h, t)


def test_negative_vol():
    """변동성이 일정한 합성 시장(변화가 독립)에서는 v가 큰 움직임과 무관하다: verified.vol이 6칸 모두 거짓, v의 AUC는 0.5 근처.
    판정은 M1이 M0와 보정만 한 M0′ 둘 다 이겨야 서므로, M0가 잡음으로 어긋나도 v 없이 보정만으로 통과하지 못한다."""
    rng = np.random.default_rng(21)
    raw = {s: {d: float(1000 * math.exp(v / 100) if events.kind(s) == "log" else 50 + v) for d, v in zip(DAYS, np.cumsum(rng.standard_normal(N)))}
           for s in big.SERIES}
    g = big.block(synth_blk(), raw)
    for crit in g["check"]:
        for s in big.SERIES:
            for h, c in g["check"][crit][s].items():
                a = c["all"]
                assert a["n"] > 150 and abs(a["auc"]["v"] - 0.5) < 0.15 and not c["verified"]["vol"], (crit, s, h, a["auc"]["v"], a["t"])
                assert a["t"]["m1_mc"] is None or a["t"]["m1_mc"] > -1.96, (crit, s, h, a["t"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
