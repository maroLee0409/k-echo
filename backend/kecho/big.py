"""큰 폭 변동: 사건 후 h영업일 동안 시장(원/달러, 국고채 3년, KOSPI)이 큰 폭으로 움직일지를 미리 알 수 있는가.
임계값 = 지난 WIN개 h영업일 |변화|의 Q분위. 큰 폭 변동 = 사건 후 |변화|가 그 임계값을 넘음. 방향은 보지 않는다.
점수를 워크포워드(walk-forward)로 비교한다: M0 = 같은 유형 과거 사건의 기저율, M0′ = M0만 보정한 로지스틱, M1 = M0와 최근 변동성(EWMA)의 로지스틱,
M2 = M1 + 유사 사건의 비율. 변동성이 쓸모 있다는 판정(verified.vol)은 M1이 M0와 M0′ 둘 다 이길 때만 선다.
유사 사건은 echo의 것을 그대로 쓴다(echo는 이 모듈을 가져다 쓰지 않는다). 텍스트 기준 유사 사건은 embed.attach가 사건에 적은 것(e["tx"])을 읽는다. LLM은 쓰지 않는다.

9단계(전체 관측일과 비교): 같은 변동성의 전체 관측일(사건이 있든 없든 모든 날)에도 큰 폭 변동이 그만큼 자주 나타나는지 본다(days, walk_x, plain).

시간 누수 없음: thr[h][p]와 sig[p]는 y[..p]만 쓰고, 행 i의 학습 표본은 윈도우가 pre_i 이전에 끝난 행뿐이다.
"""
import bisect
import itertools
import math

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from kecho import echo, events

Q, WIN, LAM = 0.8, 250, 0.94     # 임계값 = 지난 WIN개 h영업일 |변화|의 Q분위, EWMA 감쇠계수(RiskMetrics). 데이터로 고른 값이 아니다
INIT = 20                        # EWMA 분산의 첫 값 = 처음 INIT개 일별 변화 제곱의 평균
HS = (1, 5)                      # 영업일. events.HORIZONS의 부분집합
SERIES = echo.MARKET             # ("kr_fx_d", "kr_rate3_d", "kr_kospi_d")
MIN_TRAIN = 200                  # 결합 모형을 추정하는 데 필요한 과거 행 수(유형을 합쳐서). 데이터로 고른 값이 아니다
CRITS = ("regime", "both")       # 유사 사건을 고르는 기준. regime = 사건 전에 아는 정보만, both = 크기를 안다고 가정. 텍스트가 있으면 text가 더해진다(crits)
T_STAR = 1.96
MIN_DAYS = 250                   # 전체 관측일 모형을 추정하는 데 필요한 과거 날 수. 데이터로 고른 값이 아니다
RIDGE_EV = 1.0                   # 사건 더미 계수를 0 쪽으로 당기는 세기(로그 오즈에 분산 1의 사전 분포를 둔 것과 같다). 데이터로 고른 값이 아니다
STEP = 20                        # 전체 관측일 모형은 학습 행이 이만큼 늘 때마다 다시 추정한다(한 달쯤)
MIN_GROUPS = 10                  # 분기 단위 군집이 이보다 적으면 t는 None
LIMITS = [
    "방향은 말하지 않는다. 크게 움직일지만 본다.",
    "임계값은 지난 %d개 h영업일 변화의 상위 %d%% 경계다. 이 정의(%d, %d%%)는 데이터로 고른 값이 아니다." % (WIN, round(100 * (1 - Q)), WIN, round(100 * (1 - Q))),
    "최근 변동성은 EWMA(감쇠계수 %s)로 잰다. GARCH를 추정하지 않았다." % LAM,
    "결합 모형은 유형을 합쳐 추정한다. 유형마다 다른 관계는 반영하지 못한다.",
    "일본·한국 통화정책의 크기는 결정일 시장의 움직임이라, 크기를 쓰는 기준(both)의 결과는 사전 추정이 아니다.",
    "t는 분기 단위 군집으로 구했다. 여러 조합을 한꺼번에 본 데 대한 다중검정 보정은 하지 않았다.",
    "\"전체 관측일 기준\"은 사건이 있든 없든 모든 관측일로 추정한 값이다. 비사건일만 고른 것이 아니고, 5영업일 윈도우에는 다른 사건이 들어 있는 날이 많다.",
    "다루지 않는 발표(미국 고용·물가 등)가 있는 날도 전체 관측일에 들어 있다.",
]
TEXT_LIMIT = "텍스트 기준의 검증은 공식 발표문이 있는 유형의 사건만으로 한다. 발표문은 사건 때 나오므로 텍스트 기준은 사전 추정이 아니다."   # 텍스트가 있을 때만 블록의 limits에 붙인다


def crits(blk):
    """유사 사건을 고르는 기준들. 블록에 텍스트 기반 유사 사건(blk["text"])이 있으면 text가 더해진다."""
    return CRITS + (("text",) if blk.get("text") else ())


def prep(raw, q=Q, win=WIN, lam=LAM):
    """계열 s마다 {"dates", "y", "sig", "a": {h}, "thr": {h}}. raw = events.apply를 거친 일별 원자료. 없는 계열은 뺀다.
    sig[j](EWMA 변동성)와 thr[h][p](임계값)는 y[..j], y[..p]만 쓴다. 데이터가 모자란 곳은 NaN."""
    out = {}
    for s in SERIES:
        if s not in raw:
            continue
        dates = sorted(raw[s])
        v = np.array([raw[s][d] for d in dates], float)
        y = 100 * np.log(v) if events.kind(s) == "log" else v
        n = len(y)
        r = np.full(n, np.nan)
        r[1:] = np.diff(y)
        sig = np.full(n, np.nan)
        if n > INIT:
            s2 = float(np.mean(r[1:INIT + 1] ** 2))
            sig[INIT] = math.sqrt(s2)
            for j in range(INIT + 1, n):
                s2 = lam * s2 + (1 - lam) * r[j] ** 2
                sig[j] = math.sqrt(s2)
        a, thr = {}, {}
        for h in HS:
            a[h], thr[h] = np.full(n, np.nan), np.full(n, np.nan)
            if n > h:
                a[h][:n - h] = np.abs(y[h:] - y[:n - h])
            if n - h >= win:   # p의 윈도우 = a[p−h−win+1 .. p−h]: j + h ≤ p인 마지막 win개
                thr[h][h + win - 1:] = np.quantile(sliding_window_view(a[h][:n - h], win), q, axis=1)
        out[s] = {"dates": dates, "y": y, "sig": sig, "a": a, "thr": thr}
    return out


def at(pp, s, h, day, rule):
    """사건일 day의 한 조합(s, h) 값 {"p", "pre", "post", "thr", "v", "ratio"}. pre = echo와 같은 사건 직전 관측.
    임계값이 없으면(데이터 시작 부근) None. post·ratio는 데이터 끝을 넘으면 None. v = ln(sig·√h / thr). ratio > 1이 큰 폭 변동.
    ratio는 여기서 한 번만 6자리로 반올림하고 라벨·b·view가 모두 이 값을 쓴다. 호가 단위 때문에 |변화|가 임계값과 정확히 같은 날이 있어
    부동소수 잡음(1.0000000000000075)으로 라벨이 갈리지 않게 한 것이다. 정확히 같으면 "넘지 않음"이다."""
    x = pp.get(s)
    if x is None:
        return None
    dates = x["dates"]
    p = events.first_post(dates, day, rule) - 1
    if p < 0:
        return None
    thr, sg, ak = x["thr"][h][p], x["sig"][p], x["a"][h][p]
    if not (thr > 0 and sg > 0):   # NaN도 걸러진다
        return None
    return {"p": p, "pre": dates[p], "post": dates[p + h] if p + h < len(dates) else None, "thr": float(thr),
            "v": math.log(sg * math.sqrt(h) / thr), "ratio": echo._r(ak / thr)}


def rows(blk, pp, criterion="regime", k=echo.K):
    """{(s, h): [행]} (pre, 유형 순). 유사 사건은 사건마다 한 번만 구하고 6개 조합이 같이 쓴다(echo의 _cands·_rank 그대로).
    라벨 = 그 사건 자신의 ratio > 1. base = (후보 중 큰 폭 변동 수, 라벨 있는 후보 수), nb = 유사 사건에서 같은 것."""
    cells = [(s, h) for s in SERIES for h in HS]
    out = {c: [] for c in cells}
    for t, ty in blk["types"].items():
        evs = ty["events"]
        ats = {c: [at(pp, c[0], c[1], e["date"], ty["rule"]) for e in evs] for c in cells}
        lab = {c: [None if a is None or a["ratio"] is None else a["ratio"] > 1 for a in ats[c]] for c in cells}
        # 후보는 날짜순 앞쪽 접두라서 누적 합으로 센다
        big = {c: [0] + list(itertools.accumulate(x is True for x in lab[c])) for c in cells}
        got = {c: [0] + list(itertools.accumulate(x is not None for x in lab[c])) for c in cells}
        idx = {e["date"]: i for i, e in enumerate(evs)}
        for i, e in enumerate(evs):
            cands = echo._cands(evs, e["date"], echo.GAP["daily"])
            tx = e.get("tx")
            if len(cands) < echo.MIN_PAST or (criterion == "text" and (tx is None or tx["n"] < echo.MIN_PAST)):
                continue
            _, _, picks = echo._rank(e["size"], e["f"], cands, criterion, k, tx)
            js = [idx[c["date"]] for c, *_ in picks]
            for c in cells:
                a = ats[c][i]
                if a is None:
                    continue
                b0, b1 = big[c][len(cands)], got[c][len(cands)]
                n0, n1 = sum(lab[c][j] is True for j in js), sum(lab[c][j] is not None for j in js)
                if b1 == 0 or n1 == 0:
                    continue
                out[c].append({"type": t, "date": e["date"], "pre": a["pre"], "post": a["post"],
                               "y": None if a["ratio"] is None else int(a["ratio"] > 1), "ratio": a["ratio"], "thr": a["thr"], "v": a["v"],
                               "m0": (b0 + 0.5) / (b1 + 1), "e": (n0 + 0.5) / (n1 + 1), "base": (b0, b1), "nb": (n0, n1)})
    for rs in out.values():
        rs.sort(key=lambda r: (r["pre"], r["type"]))
    return out


def _sig(z):
    return 1 / (1 + np.exp(-np.clip(z, -35, 35)))


def _lg(p):
    return math.log(p / (1 - p))


def fit(X, y, ridge=1e-6, iters=25, b0=None):
    """로지스틱 회귀 계수(뉴턴법, IRLS). β = b0(없으면 0)에서 시작, 최대 변화 < 1e-8이면 멈춘다. ridge는 분리돼도 풀리게 하는 아주 작은 값."""
    # ponytail: statsmodels Logit은 완전 분리에서 예외를 내고 수천 번 추정하기에 느려서 직접 푼다(테스트에서 Logit과 비교한다).
    # b0는 워크포워드로 추정할 때 앞 계수에서 이어 시작하려는 것이다.
    X, y = np.asarray(X, float), np.asarray(y, float)
    b = np.zeros(X.shape[1]) if b0 is None else np.array(b0, float)
    for _ in range(iters):
        p = _sig(X @ b)
        H = X.T @ (X * (p * (1 - p))[:, None]) + ridge * np.eye(len(b))
        step = np.linalg.solve(H, X.T @ (y - p) - ridge * b)
        b = b + step
        if np.abs(step).max() < 1e-8:
            break
    return b


def walk(rows, min_train=MIN_TRAIN, ekeys=("e",)):
    """워크포워드 추정. rows = 한 조합의 행((pre, 유형) 순). 행마다 p0(M0′ = [1, logit(m0)] 로지스틱), p1(M1), p2(M2)를 적는다
    (M2의 유사 사건 열 = logit(r[k]) for k in ekeys. 기본은 "e"뿐이고, 분석에서 열을 더해 쓸 수 있다)
    (학습 표본이 min_train 미만이면 None). M0′는 보정만 한 모형이라 coef에는 넣지 않는다.
    행 i의 학습 표본 = y가 있고 post ≤ pre_i인 행. 표본은 post 순 포인터로 늘려 간다. → (rows, coef): coef = y 있는 모든 행으로 추정한
    {"m1", "m2"} 마지막 계수(질의용), 행이 min_train 미만이면 None."""
    lm, lv = (np.array([f(r) for r in rows], float) for f in (lambda r: _lg(r["m0"]), lambda r: r["v"]))
    le = [np.array([_lg(r[k]) for r in rows], float) for k in ekeys]
    X0, X1, X2 = (np.column_stack([np.ones(len(rows)), *c]) for c in ((lm,), (lm, lv), (lm, lv, *le)))
    y = np.array([np.nan if r["y"] is None else r["y"] for r in rows], float)
    order = sorted((i for i, r in enumerate(rows) if r["y"] is not None), key=lambda i: rows[i]["post"])
    ptr, done, b0, b1, b2 = 0, -1, None, None, None
    for i, r in enumerate(rows):
        while ptr < len(order) and rows[order[ptr]]["post"] <= r["pre"]:
            ptr += 1
        if ptr < min_train:
            r["p0"] = r["p1"] = r["p2"] = None
            continue
        if ptr != done:   # 표본이 그대로면 다시 추정하지 않는다
            tr = order[:ptr]
            b0, b1, b2 = fit(X0[tr], y[tr], b0=b0), fit(X1[tr], y[tr], b0=b1), fit(X2[tr], y[tr], b0=b2)
            done = ptr
        r["p0"], r["p1"], r["p2"] = (float(_sig(X[i] @ b)) for X, b in ((X0, b0), (X1, b1), (X2, b2)))
    if len(order) < min_train:
        return rows, None
    return rows, {"m1": fit(X1[order], y[order]).tolist(), "m2": fit(X2[order], y[order]).tolist()}


def auc(score, y):
    """맨–휘트니 AUC(동률은 평균 순위). 한쪽 라벨이 없으면 None."""
    y = np.asarray(y)
    n1 = int((y == 1).sum())
    n0 = len(y) - n1
    if n1 == 0 or n0 == 0:
        return None
    rk = np.array(echo._ranks([float(x) for x in score]))
    return float((rk[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def cluster_t(d, groups):
    """군집(groups[i] = 행 i의 군집 이름) 강건 t. var = G/(G−1)·ΣS_g²/N², S_g = 군집 안 (d − d̄)의 합.
    군집이 MIN_GROUPS 미만이거나 var ≤ 0이면 None."""
    d = np.asarray(d, float)
    gs = sorted(set(groups))
    if len(gs) < MIN_GROUPS:
        return None
    dev, S = d - d.mean(), dict.fromkeys(gs, 0.0)
    for g, x in zip(groups, dev):
        S[g] += x
    var = len(gs) / (len(gs) - 1) * sum(x * x for x in S.values()) / len(d) ** 2
    return None if var <= 0 else float(d.mean() / math.sqrt(var))


def _quarter(pre):
    return "%s-Q%d" % (pre[:4], (int(pre[5:7]) - 1) // 3 + 1)


def score(rows):
    """y, p0, p1, p2가 모두 있는 행에서 모형을 같은 행으로 평가. 없으면 None. 브라이어 차이의 t는 음수 = 앞 모형이 낫다.
    mc = 보정만 한 M0′(p0), m1_mc = M1이 M0′보다 나은가(변동성이 보정 말고 더하는 것)."""
    rs = [r for r in rows if r["y"] is not None and all(r.get(k) is not None for k in ("p0", "p1", "p2"))]
    if not rs:
        return None
    y = np.array([r["y"] for r in rs], float)
    sc = {m: np.array([r[k] for r in rs], float) for m, k in (("m0", "m0"), ("mc", "p0"), ("e", "e"), ("m1", "p1"), ("m2", "p2"))}
    br = {m: (x - y) ** 2 for m, x in sc.items()}
    qs = [_quarter(r["pre"]) for r in rs]
    t = lambda a, b: cluster_t(br[a] - br[b], qs)   # noqa: E731
    return {"n": len(rs), "rate": float(y.mean()), "brier": {m: float(x.mean()) for m, x in br.items()},
            "auc": {"m0": auc(sc["m0"], y), "v": auc([r["v"] for r in rs], y), "e": auc(sc["e"], y), "m1": auc(sc["m1"], y), "m2": auc(sc["m2"], y)},
            "t": {"m1_m0": t("m1", "m0"), "m1_mc": t("m1", "mc"), "m2_m1": t("m2", "m1"), "m2_m0": t("m2", "m0"), "e_m0": t("e", "m0")}, "groups": len(set(qs))}


def _rr(x):
    """아티팩트에 수록하는 값: 숫자는 echo._r(NaN은 None), 튜플은 리스트, numpy 타입은 파이썬 타입으로."""
    if isinstance(x, dict):
        return {k: _rr(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_rr(v) for v in x]
    if isinstance(x, (bool, str)) or x is None:
        return x
    if isinstance(x, (int, np.integer)):
        return int(x)
    return echo._r(x)


def _ok(t):
    return t is not None and t <= -T_STAR


def days(blk, pp):
    """{(s, h): [행]} 모든 관측일의 행(날짜순). 계열이 pp에 없으면 그 조합은 없다. 임계값(thr)·변동성(sig)이 없는 날은 뺀다(at과 같은 조건).
    행 = {"pre", "post"(데이터 끝이면 None), "y", "ratio"(at과 같은 값), "v", "ev": 그날이 직전 관측일인 사건의 유형들(blk["types"] 순), "mid": 윈도우 안에서 다른 사건이 시작하는가}."""
    out = {}
    for s in SERIES:
        x = pp.get(s)
        if x is None:
            continue
        dates = x["dates"]
        n, evd = len(dates), {}
        for t, ty in blk["types"].items():
            for e in ty["events"]:
                p = events.first_post(dates, e["date"], ty["rule"]) - 1
                if p >= 0:
                    evd.setdefault(p, set()).add(t)
        qs, sg = sorted(evd), x["sig"].tolist()
        for h in HS:
            thr, a, rs = x["thr"][h].tolist(), x["a"][h].tolist(), []
            for p in range(n):
                if not (thr[p] > 0 and sg[p] > 0):   # NaN도 걸러진다
                    continue
                ratio = echo._r(a[p] / thr[p]) if p + h < n else None
                i = bisect.bisect_right(qs, p)   # qs[i] = p 다음 첫 사건 직전 관측
                rs.append({"pre": dates[p], "post": dates[p + h] if p + h < n else None, "y": None if ratio is None else int(ratio > 1), "ratio": ratio,
                           "v": math.log(sg[p] * math.sqrt(h) / thr[p]), "ev": tuple(t for t in blk["types"] if t in evd.get(p, ())),
                           "mid": i < len(qs) and qs[i] < p + h})
            out[s, h] = rs
    return out


def past_share(y, pre, post):
    """행마다 기저율: post_j ≤ pre_i이고 y_j가 있는 행 j에서 (큰 폭 변동 수 + 0.5) ÷ (행 수 + 1). 그런 행이 없으면 None.
    행은 pre 순이라 post 순이기도 하다(post가 None인 행은 끝에만 있다). 포인터 하나로 센다."""
    out, ptr, nb, n = [], 0, 0, 0
    for i in range(len(pre)):
        while ptr < len(pre) and post[ptr] is not None and post[ptr] <= pre[i]:
            if y[ptr] is not None:
                nb, n = nb + y[ptr], n + 1
            ptr += 1
        out.append((nb + 0.5) / (n + 1) if n else None)
    return out


def walk_x(X, y, pre, post, min_train=MIN_DAYS, step=STEP, ridge=1e-6):
    """전체 관측일 모형의 워크포워드 추정. X = 설계 행렬(상수항 포함), y = 0/1 또는 NaN, pre·post = 날짜 문자열(post는 None 가능), 행은 pre 순.
    p[i] = post_j ≤ pre_i이고 y_j가 있는 행으로 추정한 로지스틱의 확률(그런 행이 min_train 미만이면 None). 학습 행이 앞 추정보다 step 이상 늘 때만
    다시 추정하고(앞 계수에서 이어 시작) 그 사이 행은 앞 계수를 쓴다. ridge = fit의 ridge(열마다 다른 배열도 된다). → (p, coef): coef = y 있는 모든 행으로 추정한 계수, min_train 미만이면 None."""
    X, y = np.asarray(X, float), np.asarray(y, float)
    ok = ~np.isnan(y)
    order = sorted((i for i in range(len(y)) if ok[i] and post[i] is not None), key=lambda i: post[i])
    p, ptr, done, b = [None] * len(y), 0, 0, None
    for i in range(len(y)):
        while ptr < len(order) and post[order[ptr]] <= pre[i]:
            ptr += 1
        if ptr < min_train:
            continue
        if b is None or ptr - done >= step:
            tr = order[:ptr]
            b, done = fit(X[tr], y[tr], ridge=ridge, b0=b), ptr
        p[i] = float(_sig(X[i] @ b))
    return p, (fit(X[ok], y[ok], ridge=ridge).tolist() if ok.sum() >= min_train else None)


def _use(rows, keys):
    return [r for r in rows if r["y"] is not None and all(r.get(k) is not None for k in keys)]


def score_x(rows, keys, pairs):
    """y와 keys(수록하는 이름 → 행의 키)의 값이 모두 있는 행에서 {"n", "rate", "groups", "brier": 평균 (p − y)², "t": {"a_b": 브라이어 차 a − b의 분기 단위 군집 t}}.
    음수 = a가 낫다. pairs = [(a, b)]. 행이 없으면 None."""
    rs = _use(rows, keys.values())
    if not rs:
        return None
    y = np.array([r["y"] for r in rs], float)
    br = {m: (np.array([r[k] for r in rs], float) - y) ** 2 for m, k in keys.items()}
    qs = [_quarter(r["pre"]) for r in rs]
    return {"n": len(rs), "rate": float(y.mean()), "groups": len(set(qs)), "brier": {m: float(x.mean()) for m, x in br.items()},
            "t": {"%s_%s" % (a, b): cluster_t(br[a] - br[b], qs) for a, b in pairs}}


def plain(blk, pp, reg):
    """전체 관측일 모형(변동성만)과 사건 더미를 더한 모형을 모든 날로 워크포워드 추정하고 7단계 M1과 비교한다. reg = {(s, h): walk를 거친 regime 행}.
    → (아티팩트 블록, look). look[s, h] = {pre: 행}(행에 pc·pa·px). 행의 pre 이후 데이터는 쓰지 않는다(past_share, walk_x)."""
    types, D = list(blk["types"]), days(blk, pp)
    look, check = {}, {}
    for (s, h), d in D.items():
        v = np.array([r["v"] for r in d], float)
        XA = np.column_stack([np.ones(len(d)), v])
        XX = np.column_stack([XA, *[np.array([float(t in r["ev"]) for r in d]) for t in types]])
        y, pre, post = [r["y"] for r in d], [r["pre"] for r in d], [r["post"] for r in d]
        pa, ca = walk_x(XA, y, pre, post)
        px, cx = walk_x(XX, y, pre, post, ridge=np.array([1e-6, 1e-6] + [RIDGE_EV] * len(types)))   # 더미 열은 한쪽 라벨뿐이어도 계수가 날아가지 않게 당긴다
        for r, c, a, x in zip(d, past_share(y, pre, post), pa, px):
            r["pc"], r["pa"], r["px"] = c, a, x
        look[s, h] = by = {r["pre"]: r for r in d}
        dsc = score_x(d, {"c": "pc", "a": "pa"}, [("a", "c")])
        if dsc:
            u = _use(d, ("pc", "pa"))
            dsc["auc"] = {"v": auc([r["v"] for r in u], [r["y"] for r in u])}

        def ev(rs):
            sc = score_x(rs, {"a": "pa", "x": "px"}, [("x", "a")])
            if sc is None or sc["n"] < events.MIN_EVENTS:
                return None
            u = _use(rs, ("pa", "px"))
            ex = np.array([r["y"] - r["pa"] for r in u], float)
            sc["excess"], sc["t_excess"] = float(ex.mean()), cluster_t(ex, [_quarter(r["pre"]) for r in u])
            return sc

        def m1(rs):
            sc = score_x([dict(r, pa=(by.get(r["pre"]) or {}).get("pa")) for r in rs], {"m1": "p1", "a": "pa"}, [("a", "m1")])
            return sc if sc and sc["n"] >= events.MIN_EVENTS else None

        evt = {t: ev([r for r in d if t in r["ev"]]) for t in types}
        rg = reg.get((s, h), [])
        check.setdefault(s, {})[str(h)] = {
            "days": dsc,
            "events": {"all": ev([r for r in d if r["ev"]]), "types": evt},
            "m1": {"all": m1(rg), "types": {t: m1([r for r in rg if r["type"] == t]) for t in types}},
            "verified": {"plain": _ok(dsc["t"]["a_c"]) if dsc else False, "event": {t: evt[t] is not None and _ok(evt[t]["t"]["x_a"]) for t in types}},
            "coef": {"a": ca, "x": cx} if ca is not None and cx is not None else None}
    return {"min_days": MIN_DAYS, "step": STEP, "ridge_ev": RIDGE_EV, "types": types, "check": check}, look


def block(blk, raw):
    """아티팩트 big 블록. blk = echo 블록, raw = events.apply를 거친 일별 원자료. blk의 사건마다 "b"를 적는다."""
    pp = prep(raw)
    R, coef, cr = {}, {}, crits(blk)
    for crit in cr:
        for c, rs in rows(blk, pp, crit).items():
            R[crit, c], coef[crit, c] = walk(rs)
    check = {}
    for crit in cr:
        check[crit] = {s: {} for s in SERIES}
        for s in SERIES:
            for h in HS:
                rs = R[crit, (s, h)]
                al = score(rs)
                types = {}
                for t in blk["types"]:
                    sc = score([r for r in rs if r["type"] == t])
                    types[t] = sc if sc and sc["n"] >= events.MIN_EVENTS else None
                tt = al["t"] if al else {}
                check[crit][s][str(h)] = {"all": al, "types": types, "verified": {"vol": _ok(tt.get("m1_m0")) and _ok(tt.get("m1_mc")), "echo": _ok(tt.get("m2_m1"))},
                                          "coef": coef[crit, (s, h)]}
    pl, plook = plain(blk, pp, {c: R["regime", c] for c in itertools.product(SERIES, HS)})
    look = {(crit, c): {(r["type"], r["date"]): r for r in rs} for (crit, c), rs in R.items()}
    for t, ty in blk["types"].items():
        for e in ty["events"]:
            b = {}
            for s in SERIES:
                ats = [at(pp, s, h, e["date"], ty["rule"]) for h in HS]
                pv = lambda crit, h, k: (look[crit, (s, h)].get((t, e["date"])) or {}).get(k)   # noqa: E731
                b[s] = {"thr": [a and a["thr"] for a in ats], "ratio": [a and a["ratio"] for a in ats],
                        "p_vol": [pv("regime", h, "p1") for h in HS], "p_echo": {crit: [pv(crit, h, "p2") for h in HS] for crit in cr},
                        "p_plain": [a and (plook.get((s, h), {}).get(a["pre"]) or {}).get("pa") for a, h in zip(ats, HS)]}
            e["b"] = _rr(b)
    now = {}
    for s in SERIES:
        cs = [at(pp, s, h, blk["now"]["date"], "next_day") for h in HS]
        ok = next((c for c in cs if c), None)
        now[s] = None if ok is None else {"date": ok["pre"], "thr": [c and c["thr"] for c in cs], "v": [c and c["v"] for c in cs]}
    return _rr({"q": Q, "win": WIN, "lam": LAM, "hs": list(HS), "series": list(SERIES), "min_train": MIN_TRAIN, "t_star": T_STAR, "k": echo.K,
                "now": now, "crits": list(cr), "check": check, "limits": list(LIMITS) + ([TEXT_LIMIT] if "text" in cr else []), "plain": pl})


def _count(evs, s, i):
    """사건 목록 evs의 조합(s, 시계 i)에서 [큰 폭 변동 수, 라벨 있는 수]."""
    rs = [e["b"][s]["ratio"][i] for e in evs]
    return [sum(r > 1 for r in rs if r is not None), sum(r is not None for r in rs)]


def view(blk, res):
    """검색 응답 res(echo.search)에 붙일 큰 폭 변동 요약(계약 2.8). blk에 big이 없으면 None.
    검증을 통과하지 못한 조합의 확률(p_vol, p_echo)은 None이다. p_echo는 검색 기준이 regime 또는 text이고 k가 echo.K일 때만 수록한다(그 기준의 검증을 쓴다)."""
    big = blk.get("big")
    if big is None:
        return None
    ty = blk["types"][res["type"]]
    byd = {e["date"]: e for e in ty["events"]}
    now, crit = res["query"]["now"], res["criterion"]
    cands = echo._cands(ty["events"], res["query"]["date"], res["gap_days"])
    nbs = [byd[n["date"]] for n in res["neighbors"]]
    q = None if now else byd[res["query"]["date"]]["b"]
    cells = {}
    for s in SERIES:
        row = []
        for i, h in enumerate(HS):
            nw = big["now"].get(s) if now else None
            thr = (nw and nw["thr"][i]) if now else q[s]["thr"][i]
            if thr is None:
                row.append(None)
                continue
            base, nb = _count(cands, s, i), _count(nbs, s, i)
            m0 = (base[0] + 0.5) / (base[1] + 1) if base[1] else None
            e_ = (nb[0] + 0.5) / (nb[1] + 1) if nb[1] else None
            ck = big["check"]["regime"][s][str(h)]
            pv = pe = None
            if ck["verified"]["vol"] and m0 is not None:
                c = ck["coef"]["m1"] if ck["coef"] else None
                pv = (float(_sig(np.dot([1, _lg(m0), nw["v"][i]], c))) if c else None) if now else q[s]["p_vol"][i]
            # 유사 사건을 반영한 값은 국면만으로 고른 유사 사건(regime)일 때만 수록한다. 크기를 쓰는 기준(both)의 검증에는 결정일 시장에서 잰
            # 크기(한국·일본 통화정책)가 섞여 있어 사전 추정이 아니다. both의 평가는 check와 사건의 p_echo["both"]에 기록으로만 남는다.
            # 텍스트 기준(text)도 같은 조건이다. 그 기준의 검증(check[crit])과 사건의 p_echo[crit]을 쓴다.
            ce = big["check"].get(crit) if crit in ("regime", "text") else None
            if ce and ce[s][str(h)]["verified"]["echo"] and res["k"] == echo.K and m0 is not None and e_ is not None:
                c = ce[s][str(h)]["coef"]["m2"] if ce[s][str(h)]["coef"] else None
                pe = (float(_sig(np.dot([1, _lg(m0), nw["v"][i], _lg(e_)], c))) if c else None) if now else q[s]["p_echo"][crit][i]
            # 전체 관측일 모형(9단계): 그 조합의 검증을 통과했을 때만 수록한다. 옛 산출물에는 plain이 없다.
            pk = (((big.get("plain") or {}).get("check") or {}).get(s) or {}).get(str(h))
            pa = None
            if pk and pk["verified"]["plain"]:
                c = pk["coef"]["a"] if pk["coef"] else None
                pa = (float(_sig(np.dot([1, nw["v"][i]], c))) if c else None) if now else (q[s].get("p_plain") or [None] * len(HS))[i]
            row.append({"thr": echo._r(thr), "ratio": None if now else echo._r(q[s]["ratio"][i]), "base": base, "nb": nb,
                        "p_vol": echo._r(pv), "p_echo": echo._r(pe), "p_plain": echo._r(pa),
                        "ev_diff": bool(pk and pk["verified"]["event"].get(res["type"]))})
        cells[s] = row
    return {"hs": list(HS), "q": Q, "win": WIN, "cells": cells,
            "neighbors": {e["date"]: {s: list(e["b"][s]["ratio"]) for s in SERIES} for e in nbs}}
