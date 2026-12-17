"""유사 사건 검색: 새 사건(또는 과거 사건 하나)과 같은 유형 안에서 크기(부호 포함)와 당시의 국면이 가까운 과거 사건 k개를 찾아,
그 사건들 후에 시장(일별)과 경제주체 지표(월간·분기)가 어떻게 움직였는지 기록으로 보여 준다. 아티팩트의 echo 블록(block)과 검색(search),
같은 방법의 표본 외 검증(backtest, metrics, check). 예측이 아니라 유사한 과거 사건 후의 기록이다.
텍스트 기준(text)은 embed.attach가 사건에 적은 텍스트 기반 유사 사건(e["tx"])을 읽을 뿐 여기서 텍스트를 다루지 않는다. LLM은 쓰지 않는다.

- 사건: 유형(TYPES)의 사건 계열(events.events_of) 가운데 표본 시작 이후. 사건 연구의 위기 구간 제외는 쓰지 않는다.
- 국면 특징 7개(FEATURES): 사건일 D의 pre(next_day면 D 이하 마지막 관측, same_day면 D 전 마지막 관측) 이전 값만 쓴다(시간 누수 없음).
  물가 상승률은 두 달 전(CPI_LAG)까지의 값만. 특징이 하나라도 없는 사건은 후보도 질의도 되지 못한다(skipped).
- 사건 후의 기록: 일별 = events.changes(12개 × HORIZONS), 월간 = 사건이 든 달 직전 달에서의 변화(AGENTS 9개 × TABLE),
  분기 = 같은 방식(kr_gdp × Q_HORIZONS). SEASONAL 지표는 1년 전 같은 기간의 변화를 뺀다.
- 거리: 후보 집합에서 잰 표준편차로 나눈 차이 dz. d_size = |dz_size|, d_regime = sqrt(특징 dz² 평균).
  both = sqrt(W_SIZE·d_size² + (1−W_SIZE)·d_regime²). 후보 = 같은 유형에서 기준일보다 gap_days 넘게 앞선 사건.
"""
import math
import statistics
from datetime import date as Date, timedelta

from kecho import events, lp
from kecho.ingest import asof
from kecho.model import DIGITS
from kecho.series import LABELS, RELEASE

TYPES = tuple(t for t, v in events.TYPES.items() if v[2] != "daily")   # geo는 일별 지수라 뺀다
SIZE = {"us_mp": ("%p", "발표 30분 윈도우 금리 선물 변화의 첫 주성분"),   # 유형 → (단위, 뜻). dummy 유형은 크기를 쓰지 않는다
        "eu_mp": ("%p", "ECB 순수 통화정책 충격"),
        "jp_mp": ("%p", "결정일 일본 10년 국채금리 변화"),
        "kr_mp": ("%p", "회의일 국고채 1년 금리 변화"),
        "energy": ("%", "OPEC 발표일 유가 선물 변화"),
        "trade": (None, "크기 없음(서명일 여부만)")}
FEATURES = {   # id → (이름, 단위, 설명). 이 순서가 사건의 f 순서
    "fx_60": ("원/달러 60영업일 변화", "%", "사건 직전 영업일의 100·ln(환율 / 60영업일 전 환율)이다."),
    "fx_vol": ("원/달러 변동성(20영업일)", "%", "사건 직전까지 마지막 20개 일별 로그 변화(100·ln)의 표준편차다."),
    "kospi_60": ("KOSPI 60영업일 변화", "%", "사건 직전 영업일의 100·ln(지수 / 60영업일 전 지수)이다."),
    "rate3": ("국고채 3년 금리", "%", "사건 직전 영업일의 값이다."),
    "rate3_60": ("국고채 3년 금리 60영업일 변화", "%p", "사건 직전 영업일 값에서 60영업일 전 값을 뺀 것이다."),
    "spread": ("신용 스프레드 AA-", "%p", "사건 직전 영업일의 회사채 AA- 3년 금리 − 국고채 3년 금리다."),
    "cpi_yoy": ("소비자물가 상승률(전년 동월 대비)", "%", "사건이 든 달의 두 달 전 지수와 그 12개월 전 지수의 100·ln 비율이다(공표 시차를 넉넉히 잡았다)."),
}
LOOK, VOL, CPI_LAG = 60, 20, 2
W_SIZE = 0.5   # 크기와 국면을 절반씩. 데이터로 정한 값이 아니다
K, KS = 10, (5, 10, 20)
GAP = {"daily": 45, "monthly": 430, "quarterly": 520}   # backtest에서 기준일보다 이만큼(달력 일수) 넘게 앞선 사건만 후보
MIN_PAST = 30                                            # backtest: 후보가 이보다 적은 질의는 평가하지 않는다
MARKET = ("kr_fx_d", "kr_rate3_d", "kr_kospi_d")
CHECK_H = (1, 5, 20)
SEASONAL = ("kr_exp", "kr_emp", "kr_unemp", "kr_cpi")   # 계절조정하지 않은 월간 지표
QUARTERLY = ("kr_gdp",)
Q_HORIZONS = [0, 1, 2, 4]
NOW_SERIES = ("kr_fx_d", "kr_kospi_d", "kr_rate3_d", "kr_spread_aa_d")
KEY = {"daily": "d", "monthly": "m", "quarterly": "q"}   # 블록 이름 → 사건 안의 키
CRITERIA = ("both", "size", "regime", "all", "text")
LIMITS = [
    "유사한 과거 사건 후의 기록이다. 예측이 아니다. 그 후의 움직임에는 그 사건과 무관한 다른 일도 섞여 있다.",
    "수치 기준(크기·국면)은 같은 유형 안에서 사건의 크기와 당시의 국면(직전 시장 상태 6개와 물가 상승률)으로만 잰다. 사건의 내용은 보지 않는다. "
    "텍스트 기준은 공식 발표문이 있는 유형(연준, ECB, 일본은행, 미국 관세)에서만 쓸 수 있다.",
    "크기와 국면은 절반씩 더한다. 이 비중은 데이터로 정한 값이 아니다.",
    "과거 사건의 월간·분기 지표는 개정된 현재 값이다. 당시에 공표된 값이 아니다.",
    "계절조정하지 않은 지표(수출액, 고용률, 실업률, 소비자물가)는 1년 전 같은 기간의 변화를 빼서 계절을 지운다. 곧 전년 같은 달과 비교한 변화가 사건 직전보다 얼마나 달라졌는지다. "
    "그래서 1년 전에 있던 일이 섞이고, 12개월 뒤 값은 사건이 난 달과 비교하므로 사건 직후에 생겨 그대로 남은 변화는 12개월 시계에서 사라진다.",
    "심리 지수는 그 달이 끝나기 전에 공표된다. 달 끝에 난 사건은 그 달 값이 아니라 다음 달 값에 들어간다.",
    "미국 관세 조치는 크기가 없어 국면만으로 찾는다.",
    "과거 사건을 기준으로 고르면 그보다 %d일 넘게 앞선 사건만 유사 사건 후보가 된다. 유사 사건의 20영업일 기록이 기준 사건 전에 끝나게 하려는 것이다. "
    "그래도 가까운 유사 사건의 월간·분기 기록은 기준 사건 후의 달과 겹친다." % GAP["daily"],
]
NOTE = {   # 유형 → 주의 문장(없으면 None)
    "kr_mp": "크기는 회의일의 국고채 1년 금리 변화다. 결정 내용이 아니라 그날 시장이 움직인 폭이라 회의가 끝나야 알 수 있다. "
             "같은 날의 국고채 금리 지표(1영업일 시계)는 크기와 같은 날 같은 시장에서 잰 값이라 함께 움직인다.",
    "jp_mp": "크기는 결정일의 일본 10년 국채금리 변화다. 결정 내용이 아니라 그날 시장이 움직인 폭이라 결정이 나와야 알 수 있다.",
}


def _r(x):
    """DIGITS로 반올림. None과 NaN은 None."""
    return None if x is None or x != x else round(float(x), DIGITS)


def _mshift(p, n):
    """월 'YYYY-MM'에서 n개월 뒤."""
    i = int(p[:4]) * 12 + int(p[5:7]) - 1 + n
    return "%04d-%02d" % (i // 12, i % 12 + 1)


def _qshift(p, n):
    """분기 'YYYY-Qn'에서 n분기 뒤."""
    i = int(p[:4]) * 4 + int(p[6]) - 1 + n
    return "%04d-Q%d" % (i // 4, i % 4 + 1)


def load(con, when):
    """when 시점에 알 수 있던 분기 원자료 {시리즈: {'YYYY-Qn': 값}}(QUARTERLY). 없으면 빈 dict(그때 분기 기록은 None)."""
    return {s: asof(con, s, when) for s in QUARTERLY}


def _features(raw, ds, mon, day, rule):
    """features의 본체. ds = {시리즈: 정렬된 관측일}(block이 한 번만 만든다)."""
    pos = {s: events.first_post(ds.get(s, ()), day, rule) - 1 for s in NOW_SERIES}   # 계열마다 달력이 달라 pre를 따로 찾는다

    def at(s, back=0):
        i = pos[s] - back
        return raw[s][ds[s][i]] if i >= 0 else None

    def logchg(s):
        a, b = at(s), at(s, LOOK)
        return None if a is None or b is None or a <= 0 or b <= 0 else 100 * math.log(a / b)

    xs = [at("kr_fx_d", j) for j in range(VOL, -1, -1)]
    vol = None if None in xs or min(xs) <= 0 else statistics.stdev([100 * math.log(b / a) for a, b in zip(xs, xs[1:])])
    r0, r1 = at("kr_rate3_d"), at("kr_rate3_d", LOOK)
    cpi, m = mon.get("kr_cpi") or {}, day[:7]
    a, b = cpi.get(_mshift(m, -CPI_LAG)), cpi.get(_mshift(m, -CPI_LAG - 12))
    return [logchg("kr_fx_d"), vol, logchg("kr_kospi_d"), r0, None if r0 is None or r1 is None else r0 - r1, at("kr_spread_aa_d"),
            None if a is None or b is None or a <= 0 or b <= 0 else 100 * math.log(a / b)]


def features(raw, mon, day, rule):
    """사건일 day의 국면 특징 7개(FEATURES 순서), 필요한 관측이 없으면 그 값은 None. raw = 일별 원자료, mon = lp.load의 월간 원자료."""
    return _features(raw, {s: sorted(raw[s]) for s in NOW_SERIES if s in raw}, mon, day, rule)


def _path(obs, log, shift, e, hs, seasonal=False):
    """기간 e(월 또는 분기) 직전 기간에서의 변화 y[e+h] − y[e−1] (h는 hs마다). y = 100·ln(값)(log) 또는 값.
    seasonal이면 1년 전 같은 기간의 변화 (y[e+h−12] − y[e−13])를 뺀다(분기는 쓰지 않는다). 어느 값이든 없으면 None."""
    # ponytail: 계절을 1년 전 같은 기간의 변화로 지운다. 1년 전에 있던 일이 섞이고 h=12에서는 사건 달이 빼는 항에 들어간다.
    # 올리려면 2년 전 같은 기간을 빼거나 그 시점까지의 데이터로 계절조정.
    def y(p):
        v = obs.get(p)
        return None if v is None or (log and v <= 0) else 100 * math.log(v) if log else v

    out = []
    for h in hs:
        v = [y(shift(e, j)) for j in ((h, -1, h - 12, -13) if seasonal else (h, -1))]
        out.append(None if None in v else v[0] - v[1] - (v[2] - v[3] if seasonal else 0))
    return out


def _daily(raw, days, rule):
    """{결과 시리즈: [days마다 HORIZONS 길이 리스트]}. 사건 목록을 한꺼번에 넘겨 시리즈를 한 번만 정렬하게 한다."""
    out = {}
    for s in events.OUTCOMES:
        cols = [events.changes(raw[s], events.kind(s), days, k, rule) for k in events.HORIZONS]
        out[s] = [[_r(c[i]) for c in cols] for i in range(len(days))]
    return out


def block(raw, mon, qtr):
    """아티팩트 echo 블록. raw = events.apply를 거친 일별 원자료, mon = lp.load, qtr = load. 값은 DIGITS로 반올림해 수록한다."""
    ds = {s: sorted(raw[s]) for s in NOW_SERIES if s in raw}
    mspec = [(s, mon.get(s) or {}, lp.kind(s) == "log", s in SEASONAL) for s in lp.AGENTS]
    qspec = [(s, qtr.get(s) or {}, lp.kind(s) == "log") for s in QUARTERLY]
    types = {}
    for t in TYPES:
        cat, sid, method, rule, start, name = events.TYPES[t]
        sized = method == "size"
        ev = {d: x for d, x in sorted(events.events_of(raw.get(sid) or {}, method).items()) if d >= start}
        rows = [(d, x, f) for d, x in ev.items() for f in [_features(raw, ds, mon, d, rule)] if None not in f]
        dd = _daily(raw, [r[0] for r in rows], rule)
        out = []
        for i, (d, x, f) in enumerate(rows):
            qe = "%s-Q%d" % (d[:4], (int(d[5:7]) - 1) // 3 + 1)
            out.append({"date": d, "size": _r(x) if sized else None, "f": [_r(v) for v in f],
                        "d": {s: dd[s][i] for s in dd},
                        "m": {s: [_r(v) for v in _path(o, g, _mshift, d[:7], lp.TABLE, z)] for s, o, g, z in mspec},
                        "q": {s: [_r(v) for v in _path(o, g, _qshift, qe, Q_HORIZONS)] for s, o, g in qspec}})
        unit, meaning = SIZE[t]
        types[t] = {"label": name, "category": cat, "series": sid, "rule": rule, "size": sized,
                    "unit": unit, "meaning": meaning, "note": NOTE.get(t), "n": len(rows), "skipped": len(ev) - len(rows),
                    "size_sd": _r(statistics.stdev([x for _, x, _ in rows]) if sized and len(rows) > 1 else None), "events": out}
    day = min(max(raw[s]) for s in NOW_SERIES)   # 그날 장 마감 후에 사건이 난다고 본다
    eo, mo = events.outcomes(raw), lp.outcomes()
    blk = {
        "k": K, "ks": list(KS), "w_size": W_SIZE, "look": LOOK, "vol": VOL, "cpi_lag": CPI_LAG, "gap": dict(GAP), "min_past": MIN_PAST,
        "features": {f: {"label": x[0], "unit": x[1], "note": x[2]} for f, x in FEATURES.items()},
        "horizons": {"daily": list(events.HORIZONS), "monthly": list(lp.TABLE), "quarterly": list(Q_HORIZONS)},
        "outcomes": {
            "daily": {s: {k: eo[s][k] for k in ("label", "unit", "group")} for s in events.OUTCOMES},
            "monthly": {s: dict({k: mo[s][k] for k in ("label", "unit", "group")}, seasonal=s in SEASONAL, release=RELEASE.get(s, RELEASE.get(s + "_d")))
                        for s in lp.AGENTS},
            "quarterly": {s: {"label": LABELS[s], "unit": "percent", "group": "people", "seasonal": False, "release": RELEASE.get(s)}
                          for s in QUARTERLY}},
        "groups": events.groups(),
        "types": types,
        "now": {"date": day, "f": [_r(v) for v in _features(raw, ds, mon, day, "next_day")], "cpi_month": _mshift(day[:7], -CPI_LAG)},
        "check": None,
        "limits": list(LIMITS),
    }
    blk["check"] = check(blk)
    return blk


def meta(blk):
    """GET /api/echo/meta: echo 블록에서 사건별 기록을 뺀 것(사건은 날짜와 크기만, now의 특징은 {id: 값})."""
    out = {k: blk[k] for k in ("k", "ks", "w_size", "look", "vol", "cpi_lag", "gap", "min_past", "features", "horizons", "outcomes", "groups")}
    out["types"] = {t: dict({k: v for k, v in x.items() if k != "events"}, events=[{"date": e["date"], "size": e["size"], "text": e.get("tx") is not None} for e in x["events"]])
                    for t, x in blk["types"].items()}
    out["now"] = {"date": blk["now"]["date"], "cpi_month": blk["now"]["cpi_month"], "features": dict(zip(FEATURES, blk["now"]["f"]))}
    out["check"], out["limits"] = blk["check"], blk["limits"]
    out["text"] = blk.get("text")   # 8단계: embed.attach가 적는다(없으면 None)
    out["big"] = blk.get("big")   # 7단계: model.build가 big.block을 붙인다(echo는 big을 가져오지 않는다)
    return out


def _rank(qs, qf, cands, criterion, k, tx=None):
    """질의(크기 qs 또는 None, 특징 qf)에 가까운 후보(날짜순) k개. → (실제로 쓴 criterion, {차원: 표준편차}, [(후보, 거리, d_size, d_regime)] 가까운 순)
    표준편차는 후보에서 잰다(ddof=1). 후보가 2개 미만이거나 표준편차가 0인 차원은 뺀다. 동률은 날짜가 늦은 쪽 먼저.
    크기를 쓸 수 없으면(qs None, 또는 크기 차원이 빠짐) both는 regime으로 내려간다. all은 거리 없이 후보 전부(k 무시).
    text는 질의의 텍스트 기반 유사 사건 tx(e["tx"])의 순서대로 후보에 든 것만 앞 k개(거리 = 1 − 유사도, d_size·d_regime은 None). tx가 None이면 LookupError.
    tx는 일별 간격(GAP["daily"])으로 미리 뽑은 앞 embed.TOP개라, 그보다 큰 간격의 후보로 부르면 그 안에서만 걸러진다."""
    if criterion not in CRITERIA:
        raise ValueError("criterion은 %s 가운데 하나여야 한다(%r)" % (", ".join(CRITERIA), criterion))
    if criterion == "text":
        if tx is None:
            raise LookupError("이 사건에는 텍스트가 없다")
        by = {c["date"]: c for c in cands}
        return "text", {}, [(by[d], 1 - s, None, None) for d, s in tx["nb"] if d in by][:k]
    if criterion == "all":
        return "all", {}, [(c, None, None, None) for c in cands]
    cols = {f: [c["f"][j] for c in cands] for j, f in enumerate(FEATURES)}
    if qs is not None:
        cols = dict({"size": [c["size"] for c in cands]}, **cols)
    sd = {x: statistics.stdev(v) for x, v in cols.items() if len(v) >= 2}
    sd = {x: s for x, s in sd.items() if s > 0}
    if criterion == "size" and "size" not in sd:
        raise ValueError("크기로는 찾을 수 없다(크기가 없는 유형이거나, 크기를 주지 않았거나, 후보의 크기가 모두 같다)")
    used = "regime" if criterion == "both" and "size" not in sd else criterion
    qv = dict(zip(FEATURES, qf), size=qs)
    picks = []
    for c in cands:
        cv = dict(zip(FEATURES, c["f"]), size=c["size"])
        z = {x: (qv[x] - cv[x]) / s for x, s in sd.items()}
        sq = [v * v for x, v in z.items() if x != "size"]
        ms = sum(sq) / len(sq) if sq else None                       # 특징 dz² 평균
        zs = abs(z["size"]) if "size" in z else None
        # ponytail: 쓸 수 있는 특징 차원이 하나도 없으면 d_regime은 None이고 거리에서는 0으로 센다(후보 1개일 때 등).
        if used == "size":
            dist = zs
        elif used == "regime":
            dist = math.sqrt(ms or 0.0)
        else:
            dist = math.sqrt(W_SIZE * zs * zs + (1 - W_SIZE) * (ms or 0.0))
        picks.append((c, dist, zs, None if ms is None else math.sqrt(ms)))
    picks.reverse()                                                  # 후보는 날짜순이다: 뒤집고 안정 정렬하면 동률은 늦은 날짜 먼저
    picks.sort(key=lambda p: p[1])
    shown = {x: s for x, s in sd.items() if used == "both" or (x == "size") == (used == "size")}   # 실제로 거리에 쓴 차원
    return used, shown, picks[:k]


def _cands(evs, day, gap_days):
    """evs(날짜순) 가운데 day보다 gap_days 넘게 앞선 사건."""
    cut = (Date.fromisoformat(day) - timedelta(days=gap_days)).isoformat()
    return [c for c in evs if c["date"] < cut]


def _summary(nbs, key, o, n):
    """유사 사건 nbs의 결과 o(길이 n 리스트)의 시계별 {n, median, min, max, up}. 값이 없는 유사 사건은 그 시계에서 뺀다."""
    vs = [[x for nb in nbs if (x := nb[key][o][j]) is not None] for j in range(n)]
    return {"n": [len(v) for v in vs], "median": [_r(statistics.median(v)) if v else None for v in vs],
            "min": [_r(min(v)) if v else None for v in vs], "max": [_r(max(v)) if v else None for v in vs],
            "up": [sum(x > 0 for x in v) for v in vs]}


def search(blk, t, date, size=None, k=K, criterion="both", gap_days=0):
    """유형 t에서 date("now" 또는 그 유형의 사건일)와 유사한 과거 사건 k개와 그 후의 기록(계약 3.2의 응답 dict).
    now는 blk["now"]의 국면 + 주어진 size(크기가 없는 유형은 무시). 없는 유형은 KeyError, 사건이 아니거나 특징이 모자라면 LookupError.
    criterion text는 과거 사건에서만 쓴다(now는 ValueError, 텍스트가 없는 사건은 LookupError)."""
    ty = blk["types"].get(t)
    if ty is None:
        raise KeyError("유형 %s가 없다" % t)
    if date == "now":
        if criterion == "text":
            raise ValueError("텍스트 기준은 과거 사건에서만 쓴다")
        f = blk["now"]["f"]
        if None in f:
            raise LookupError("지금의 국면 특징이 모자라 찾을 수 없다(기준일 %s)" % blk["now"]["date"])
        q = {"date": blk["now"]["date"], "now": True, "size": size if ty["size"] else None, "f": f}
    else:
        e = next((e for e in ty["events"] if e["date"] == date), None)
        if e is None:
            raise LookupError("유형 %s에 %s 사건이 없다(사건일이 아니거나, 국면 특징이 모자라 제외된 사건이다)" % (t, date))
        q = dict(e, now=False)
    cands = _cands(ty["events"], q["date"], gap_days)
    tx = q.get("tx")
    used, sd, picks = _rank(q["size"], q["f"], cands, criterion, k, tx)
    nbs = [p[0] for p in picks]
    return {
        "type": t, "k": k, "criterion": used, "gap_days": gap_days, "n_candidates": tx["n"] if used == "text" else len(cands),
        "query": {"date": q["date"], "now": q["now"], "size": q["size"], "features": dict(zip(FEATURES, q["f"])),
                  "daily": q.get("d"), "monthly": q.get("m"), "quarterly": q.get("q"), "doc": q.get("doc"), "lead": q.get("lead")},
        "scale": {x: _r(s) for x, s in sd.items()},
        "neighbors": [{"date": c["date"], "size": c["size"], "distance": _r(d), "d_size": _r(ds), "d_regime": _r(dr),
                       "sim": _r(1 - d) if used == "text" else None, "doc": c.get("doc"), "lead": c.get("lead"), "features": dict(zip(FEATURES, c["f"])), "daily": c["d"], "monthly": c["m"], "quarterly": c["q"]}
                      for c, d, ds, dr in picks],
        "summary": {name: {o: _summary(nbs, key, o, len(blk["horizons"][name])) for o in blk["outcomes"][name]}
                    for name, key in KEY.items()},
    }


def backtest(blk, t, criterion="both", k=K, kind="daily", outcomes=None, horizons=None, gap_days=None, min_past=MIN_PAST):
    """유형 t의 사건마다(날짜순, 특징 완비) 같은 방법으로 과거 사건에서 유사 사건을 찾고, 유사 사건 후의 값과 실현값을 비교한다.
    후보가 min_past 미만인 질의는 평가하지 않는다. → {"type", "criterion", "k", "kind", "gap_days", "rows": [{date, size, n_cand, dist, cells}]}.
    cells = {결과: {str(h): {actual, n, nn_mean, nn_median, nn_min, nn_max, nn_q1, nn_q3, nn_abs, all_mean, all_abs}}}
    (실현값이나 유사 사건 값이 없는 조합은 수록하지 않는다). criterion all의 dist는 None."""
    ty = blk["types"][t]
    outs = outcomes if outcomes is not None else {"daily": MARKET, "monthly": lp.AGENTS, "quarterly": QUARTERLY}[kind]
    hs = list(horizons if horizons is not None else {"daily": CHECK_H, "monthly": lp.TABLE, "quarterly": Q_HORIZONS}[kind])
    gap = GAP[kind] if gap_days is None else gap_days
    key, col = KEY[kind], [blk["horizons"][kind].index(h) for h in hs]
    rows, used = [], "regime" if criterion == "both" and not ty["size"] else criterion
    for e in ty["events"]:
        cands = _cands(ty["events"], e["date"], gap)
        tx = e.get("tx")
        if (len(cands) if criterion != "text" else -1 if tx is None else tx["n"]) < min_past:   # 텍스트 기준은 텍스트가 있는 후보 수
            continue
        used, _, nbs = _rank(e["size"], e["f"], cands, criterion, k, tx)   # used = 마지막 질의에서 실제로 쓴 기준
        cells = {}
        for o in outs:
            for h, j in zip(hs, col):
                a = e[key][o][j]
                v = [c[key][o][j] for c, *_ in nbs if c[key][o][j] is not None]
                if a is None or not v:
                    continue
                al = [x for c in cands if (x := c[key][o][j]) is not None]
                q1, q3 = statistics.quantiles(v, n=4, method="inclusive")[::2] if len(v) > 1 else (v[0], v[0])
                cells.setdefault(o, {})[str(h)] = {
                    "actual": a, "n": len(v), "nn_mean": statistics.fmean(v), "nn_median": statistics.median(v), "nn_min": min(v),
                    "nn_max": max(v), "nn_q1": q1, "nn_q3": q3, "nn_abs": statistics.fmean(abs(x) for x in v),
                    "all_mean": statistics.fmean(al), "all_abs": statistics.fmean(abs(x) for x in al)}
        ds = [p[1] for p in nbs]
        rows.append({"date": e["date"], "size": e["size"], "n_cand": len(cands),
                     "dist": None if criterion == "all" or not ds else statistics.fmean(ds), "cells": cells})
    return {"type": t, "criterion": used, "k": k, "kind": kind, "gap_days": gap, "rows": rows}


def _ranks(v):
    """순위(1부터, 동률은 평균 순위)."""
    order, out, i = sorted(range(len(v)), key=v.__getitem__), [0.0] * len(v), 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for m in range(i, j + 1):
            out[order[m]] = (i + j) / 2 + 1
        i = j + 1
    return out


def _spearman(x, y):
    """스피어먼 순위상관. n < 3이거나 한쪽이 상수면 None."""
    if len(x) < 3:
        return None
    a, b = _ranks(x), _ranks(y)
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    sa, sb = sum((p - ma) ** 2 for p in a), sum((p - mb) ** 2 for p in b)
    return None if sa == 0 or sb == 0 else sum((p - ma) * (q - mb) for p, q in zip(a, b)) / math.sqrt(sa * sb)


def metrics(rows, outcome, h):
    """backtest 행에서 한 조합(outcome, h)의 평가. 그 조합이 있는 행이 없으면 None.
    mse_zero = actual²의 평균(무변화 예측의 오차), ratio_zero = mse_nn / mse_zero, ratio_all = mse_nn / mse_all,
    cover = 유사 사건의 [최소, 최대] 안에 실현값이 든 비율, cover_iqr = [q1, q3] 안, rank = |actual|과 nn_abs의 스피어먼 순위상관,
    sign = 유사 사건 평균과 실현값이 둘 다 0이 아닌 행 가운데 부호가 같은 비율."""
    cs = [r["cells"][outcome][str(h)] for r in rows if str(h) in r["cells"].get(outcome, {})]
    if not cs:
        return None
    mean = lambda xs: sum(xs) / len(xs)   # noqa: E731
    mn, mz, ma = (mean([f(c) for c in cs]) for f in (lambda c: (c["nn_mean"] - c["actual"]) ** 2, lambda c: c["actual"] ** 2,
                                                      lambda c: (c["all_mean"] - c["actual"]) ** 2))
    both = [c for c in cs if c["nn_mean"] != 0 and c["actual"] != 0]
    return {"n": len(cs), "mse_nn": mn, "mse_zero": mz, "mse_all": ma,
            "ratio_zero": mn / mz if mz else None, "ratio_all": mn / ma if ma else None,
            "cover": mean([c["nn_min"] <= c["actual"] <= c["nn_max"] for c in cs]),
            "cover_iqr": mean([c["nn_q1"] <= c["actual"] <= c["nn_q3"] for c in cs]),
            # 실현값이 유사 사건과 같은 분포에서 나왔다면 n개 유사 사건의 [최소, 최대]에 들 확률 (n−1)/(n+1). 사분위 범위는 그 절반쯤이라 따로 수록하지 않는다.
            "cover_exp": mean([(c["n"] - 1) / (c["n"] + 1) for c in cs]),
            "rank": _spearman([abs(c["actual"]) for c in cs], [c["nn_abs"] for c in cs]),
            "sign": mean([(c["nn_mean"] > 0) == (c["actual"] > 0) for c in both]) if both else None}


def check(blk):
    """아티팩트 check: 유형마다 backtest("both", K, "daily", MARKET, CHECK_H)의 metrics 일부. 평가할 질의가 없으면 available false."""
    out = {}
    for t, ty in blk["types"].items():
        rows = backtest(blk, t, "both", K, "daily", MARKET, CHECK_H)["rows"]
        if not rows:
            n = len(ty["events"])
            out[t] = {"available": False, "reason": "사건이 %d개뿐이라 평가할 질의가 없다" % n if n < MIN_PAST else
                      "평가할 질의가 없다(사건 %d개 가운데 %d일 넘게 앞선 과거 사건이 %d개 이상인 질의가 없다)" % (n, GAP["daily"], MIN_PAST)}
            continue
        cells = {}
        for o in MARKET:
            for h in CHECK_H:
                m = metrics(rows, o, h)
                if m:
                    cells.setdefault(o, {})[str(h)] = dict({"n": m["n"]}, **{x: _r(m[x]) for x in ("ratio_zero", "ratio_all", "cover", "cover_exp", "rank")})
        out[t] = {"available": True, "n": len(rows), "cells": cells}
    return out
