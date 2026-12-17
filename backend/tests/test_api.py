"""HTTP API 점검: 합성 DB·아티팩트를 임시 폴더에 만들고 uvicorn을 백그라운드 스레드(127.0.0.1 빈 포트)로 띄워
urllib로 부른다. localhost 밖 네트워크·실제 DB·실제 아티팩트 없음.

실행: cd backend && .venv/bin/python tests/test_api.py
"""
import copy
import http.client
import json
import logging
import os
import re
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import date as Date, timedelta

import numpy as np
import pandas as pd
import uvicorn

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import big, echo, issues, model, refresh  # noqa: E402
from kecho.api import COLLECTING, app  # noqa: E402
from kecho.ingest import SCHEMA, store  # noqa: E402
from kecho.model import SPEC, build, dumps, save, simulate  # noqa: E402
from kecho.series import INDICATORS, LABELS, RELEASE, SERIES, UNITS  # noqa: E402
from kecho.events import DERIVED, GROUPS, OUTCOMES  # noqa: E402
from test_events import synth_daily  # noqa: E402
from test_issues import stub  # noqa: E402


def no_network(url):
    raise AssertionError("시험이 네트워크를 쓰려 했다: %s" % url)


issues.fetch = no_network   # POST /api/events/collect는 호출 때 issues.fetch를 찾는다. 시험마다 대역으로 바꾼다
os.environ["KECHO_REFRESH_MIN"] = "0"   # 앱 시작 때의 자동 수집을 끈다. test_auto_refresh만 직접 켠다
AUTO_OFF = {"enabled": False, "interval_min": 0, "last": None, "next": None, "market_last": None}
NO_RUNS = {"latest": None, "by_source": {}, "auto": AUTO_OFF}
ANALYSIS_KEYS = ["categories", "countries", "direction", "direction_label", "tone", "korea", "importance", "matched"]
SOURCE_KEYS = ["source", "fetched", "new", "decisions", "skipped", "latest", "error"]

TMP = tempfile.mkdtemp(prefix="kecho_api_")
DB = os.path.join(TMP, "kecho.sqlite")
os.environ["KECHO_TEXTS"] = os.path.join(TMP, "texts")   # 없는 폴더: 합성 아티팩트에는 텍스트 기반 유사 사건이 없다(실제 data/texts를 읽지 않는다)
MODELS = os.path.join(TMP, "models")
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # 프록시 설정을 무시하고 직접 localhost로
ENDPOINTS = (("/api/meta", {}), ("/api/series/us_ip", {}), ("/api/simulate", {"shock_bp": 25}), ("/api/validation", {}),
             ("/api/event-studies", {}), ("/api/monthly-lp", {}), ("/api/indicators", {}),
             ("/api/echo/meta", {}), ("/api/echo", {"type": "us_mp", "date": "now"}))
B, OLD, V1, V2, V3, V4, V5, V6, V7, V8, V9, V10, T = ("b" * 12, "a" * 12, "c" * 12, "d" * 12, "e" * 12, "f" * 11 + "0", "f" * 11 + "1", "f" * 11 + "2",
                                                 "f" * 11 + "3", "f" * 11 + "4", "f" * 11 + "5", "f" * 11 + "6", "9" * 12)  # 두 번째 아티팩트, schema 없는 옛 형식, schema 1(사건 연구 이전), 2(event_studies 이전), 3(결과변수 4개), 4(monthly_lp 이전), 5(BVAR 이전), 6(새 분류 체계 이전), 7(echo 이전), 8(big 이전), 9(텍스트 기반 유사 사건 이전), 10(전체 관측일 모형 이전), T(마지막 FOMC에 텍스트 기반 유사 사건을 단 아티팩트)
# 합성 이슈 (출처, 하위유형, 제목, 게재 시각). kind는 issues.classify가 정한다. 최신순 = BOK, FED, ROBOT, ECB, TRQ
BOK, FED, ROBOT, ECB, TRQ = EVENTS = [
    ("bok", "", "통화정책방향 관련 총재 기자간담회", "2026-11-02T01:00:00Z"),                         # other
    ("fed", "", "Federal Reserve issues FOMC statement", "2026-10-28T18:00:00Z"),                   # decision
    ("fedreg", "Proclamation", "Adjusting Imports of Robotics Into the United States", "2026-10-28T00:00:00Z"),  # decision
    ("ecb", "", "Monetary policy decisions", "2026-01-01T00:00:00Z"),                               # decision, since 경계
    ("fedreg", "", "Fiscal Year 2027 Tariff-Rate Quota Allocations", "2025-12-31T23:59:59Z"),     # other
]
EVENT_KEYS = ["id", "source", "category", "kind", "published", "title", "url", "country", "lat", "lon", "status",
              "analysis", "type"]
FED_ID = issues.event_id("fed", "https://x.org/%d" % EVENTS.index(FED))


def months(start, n):
    return [str(p) for p in pd.period_range(start, periods=n, freq="M")]


def synth():
    """test_model.synth_db와 같은 합성 데이터(파일 DB, 사건 연구 데이터 포함)와 표시용 us_ffr(1999-01~, 2024-12는 다음
    vintage에 개정). kr_base는 넣지 않는다(DB에 없는 카탈로그 시리즈). → (원자료 {시리즈: {기간: 값}}, 아티팩트)."""
    rng = np.random.default_rng(0)
    T = 300
    e = rng.standard_normal((T, 8))
    y = np.zeros((T, 8))
    for t in range(1, T):
        y[t] = 0.8 * y[t - 1] + e[t]
    raw = {}
    for i, v in enumerate(SPEC["variables"]):
        x = 3 + y[:, i] / 10 if v.endswith("_rate") else 100 * np.exp(y[:, i] / 100)
        raw[v] = {p: float(xi) for p, xi in zip(months("2000-01", T), x)}
    z = e[:, 2] + 0.5 * rng.standard_normal(T)
    z[2::3] = 0.0
    raw["us_mps"] = {p: float(x) for p, x in zip(months("2000-01", 276), z)}
    raw["us_mps_kappa"] = {"2022-12": 0.08}
    for s in ("kr_loan_hh", "kr_loan_firm"):                     # 월간 국소투영의 us_mp 유형이 available이 되게
        raw[s] = {p: 3 + float(x) for p, x in zip(months("2000-01", T), rng.standard_normal(T).cumsum() / 10)}
    raw["us_ffr"] = {p: 1.0 + i / 100 for i, p in enumerate(months("1999-01", 312))}
    raw.update(synth_daily(noise=0.3))
    raw["us_mps_fomc"] = {d: x * 0.9 for d, x in raw["ev_us_mp"].items()}   # 이전 계열(비교용 variants의 bs)
    con = sqlite3.connect(DB)
    con.execute(SCHEMA)
    for s, o in raw.items():
        if s not in DERIVED:                                     # 파생은 load가 원료에서 만든다
            store(con, s, o, "2025-01-01")
    store(con, "us_ffr", {"2024-12": 9.5}, "2025-02-01")
    raw["us_ffr"]["2024-12"] = 9.5
    con.execute(issues.SCHEMA)
    for i, (src, sub, title, pub) in enumerate(EVENTS):
        issues.store(con, src, [{"title": title, "url": "https://x.org/%d" % i, "published": pub, "subtype": sub}],
                     "2026-11-24T00:00:00Z")
    con.commit()
    art = build(con, spec=dict(SPEC, boot_reps=20))
    con.close()
    return raw, art


RAW, ART = synth()
save(ART, MODELS)
with open(os.path.join(MODELS, ART["version"] + ".json"), encoding="utf-8") as f:
    A = json.load(f)  # API가 읽는 것과 같은 dict
ART_B = dict(A, version=B, data_asof="2099-01-01", irf={v: {k: [2 * x for x in r[k]] for k in r} for v, r in A["irf"].items()})
TXT = copy.deepcopy(dict(A, version=T))                    # 마지막 FOMC(기준일)에만 텍스트 기반 유사 사건·문서를 수작업으로 단다. 유사 사건은 45일 넘게 앞선 사건 12개
_ev = TXT["echo"]["types"]["us_mp"]["events"]
_past = [x["date"] for x in _ev if x["date"] < (Date.fromisoformat(_ev[-1]["date"]) - timedelta(days=45)).isoformat()]
_ev[-1]["tx"] = {"n": len(_past), "nb": [[d, round(0.9 - 0.01 * r, 6)] for r, d in enumerate(_past[::-1][:12])]}
_ev[-1]["doc"] = [{"source": "fed", "kind": "statement", "title": "FOMC statement", "url": "https://x.org/statement"}]
_ev[-1]["lead"] = "lead text"
TXT["echo"]["text"] = {"model": "m", "dim": 2, "max_tokens": 4096, "masked": False, "top": 20, "gap": 45, "created": "2026-12-15",
                       "types": {"us_mp": {"n": len(_ev), "with_text": 1, "source": "fed"}}, "sources": {"fed": {"label": "Federal Reserve Board", "note": "n"}},
                       "limits": ["l"]}
for name, art in ((T, TXT), (V10, dict(A, schema=10)), (V9, dict(A, schema=9)), (B, ART_B), (OLD, {k: x for k, x in A.items() if k != "schema"}), (V1, dict(A, schema=1)),
                  (V2, dict({k: x for k, x in A.items() if k != "event_studies"}, schema=2)), (V3, dict(A, schema=3)),
                  (V4, dict({k: x for k, x in A.items() if k != "monthly_lp"}, schema=4)), (V5, dict(A, schema=5)), (V6, dict(A, schema=6)),
                  (V7, dict({k: x for k, x in A.items() if k != "echo"}, schema=7)), (V8, dict(A, schema=8))):
    with open(os.path.join(MODELS, name + ".json"), "w", encoding="utf-8") as f:
        f.write(dumps(art))
with open(os.path.join(TMP, "outside.json"), "w", encoding="utf-8") as f:  # 모델 폴더 밖의 정상 아티팩트(../ 시험용)
    f.write(dumps(A))
os.environ["KECHO_DB"], os.environ["KECHO_MODELS"] = DB, MODELS
BASE = None


def no_nan(token):
    raise AssertionError("응답에 %s" % token)


def get(path, method="GET", **query):
    """(상태 코드, JSON). NaN·Infinity가 있으면 실패. 500은 본문(텍스트)을 그대로."""
    req = urllib.request.Request(BASE + path + ("?" + urllib.parse.urlencode(query) if query else ""), method=method)
    try:
        with OPEN(req, timeout=30) as r:
            code, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read()
    return code, (body if code == 500 else json.loads(body, parse_constant=no_nan))


def pointer(text=None):
    """포인터 current를 text로 바꾼다(None이면 지운다). 원래 내용을 돌려준다."""
    p = os.path.join(MODELS, "current")
    old = None
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            old = f.read()
    if text is None:
        os.remove(p)
    else:
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    return old


def test_meta():
    code, m = get("/api/meta")
    assert code == 200, (code, m)
    assert list(m) == ["version", "schema", "data_asof", "sample", "n_obs", "lag_order", "stable", "warnings", "variables",
                       "imputed", "periods", "spec", "assumptions", "identification", "with_crisis", "pre2020",
                       "event_study", "series"]
    for k in ("version", "schema", "data_asof", "sample", "n_obs", "lag_order", "stable", "warnings", "imputed",
              "periods", "spec", "assumptions", "identification"):
        assert m[k] == A[k], k
    assert m["schema"] == 11 and m["assumptions"] == model.ASSUMPTIONS and m["data_asof"] == "2025-02-01"
    assert m["variables"]["kr_fx"] == {"transform": "log", "unit": "percent", "label": "원·달러 환율"}
    assert m["variables"] == {v: dict(x, label=LABELS[v]) for v, x in A["variables"].items()}
    assert m["with_crisis"] == {"identification": A["with_crisis"]["identification"]}
    assert m["pre2020"] == {k: A["pre2020"][k] for k in ("sample", "n_obs", "lag_order", "stable", "identification")}
    desc = ("method", "instrument", "window", "horizons", "outcomes", "groups", "normalization", "sample", "sample_with_crisis",
            "limits", "warnings")                                                 # 사건 연구 설명만, 숫자 결과(irf*)는 빼고
    assert m["event_study"] == {k: A["event_study"][k] for k in desc} and list(A["event_study"]) == list(desc) + [
        "irf", "irf_with_crisis"]
    s = m["series"]
    assert list(s) == list(SERIES)
    assert s["us_ffr"] == {"label": "미국 연방기금금리", "unit": "%", "n_obs": 312, "last_period": "2024-12",
                           "last_value": 9.5, "prev_period": "2024-11", "prev_value": RAW["us_ffr"]["2024-11"],
                           "vintage": "2025-02-01", "source": "fred"}                                         # 개정된 최신 값과 그 직전
    assert s["kr_fx"] == {"label": "원·달러 환율", "unit": "원", "n_obs": 300, "last_period": "2024-12",
                          "last_value": RAW["kr_fx"]["2024-12"], "prev_period": "2024-11",
                          "prev_value": RAW["kr_fx"]["2024-11"], "vintage": "2025-01-01", "source": "ecos"}
    assert s["kr_base"] == {"label": "한국은행 기준금리", "unit": "%", "n_obs": 0, "last_period": None,
                            "last_value": None, "prev_period": None, "prev_value": None,
                            "vintage": None, "source": "ecos"}                                                 # DB에 없는 시리즈
    assert s["us_mps_kappa"]["prev_period"] is None and s["us_mps_kappa"]["prev_value"] is None   # 관측 1개
    assert s["us_mps_kappa"]["n_obs"] == 1 and s["us_mps_kappa"]["last_value"] == 0.08
    fx = RAW["kr_fx_d"]
    prev = sorted(fx)[-2]
    assert s["kr_fx_d"] == {"label": "원·달러 환율 종가", "unit": "원", "n_obs": len(fx), "last_period": max(fx),
                            "last_value": fx[max(fx)], "prev_period": prev, "prev_value": fx[prev],
                            "vintage": "2025-01-01", "source": SERIES["kr_fx_d"][0]}          # 일별 시리즈
    assert s["us_mps_fomc"]["n_obs"] == len(RAW["us_mps_fomc"]) and len(s["us_mps_fomc"]["last_period"]) == 10
    assert all(s[x]["label"] == LABELS[x] and s[x]["unit"] == UNITS[x] and s[x]["source"] == SERIES[x][0] for x in SERIES)


def test_series():
    code, r = get("/api/series/us_ffr")
    assert code == 200, (code, r)
    assert {k: r[k] for k in ("id", "label", "unit", "transform", "start")} == {
        "id": "us_ffr", "label": "미국 연방기금금리", "unit": "%", "transform": "level", "start": "2000-01"}
    assert r["observations"] == [{"period": p, "value": v} for p, v in RAW["us_ffr"].items() if p >= "2000-01"]
    assert len(r["observations"]) == 300 and r["observations"][-1] == {"period": "2024-12", "value": 9.5}
    code, r = get("/api/series/us_ffr", start="1999-06")
    assert code == 200 and len(r["observations"]) == 307 and r["observations"][0]["period"] == "1999-06"
    code, r = get("/api/series/us_ip", start="2024-01")                 # 변환 전 원자료(100·ln이 아님)
    assert code == 200 and r["transform"] == "log" and r["unit"] == "지수"
    assert r["observations"] == [{"period": p, "value": RAW["us_ip"][p]} for p in months("2024-01", 12)]
    assert get("/api/series/us_ip", start="2030-01") == (200, dict(r, start="2030-01", observations=[]))
    assert get("/api/series/us_ip", start="2024-01-15") == (200, dict(r, start="2024-01-15"))  # 일 단위 start: 그 달부터
    fx = RAW["kr_fx_d"]
    code, r = get("/api/series/kr_fx_d")                                 # 일별 시리즈, 기본 start 2000-01
    assert code == 200 and {k: r[k] for k in ("id", "label", "unit", "transform", "start")} == {
        "id": "kr_fx_d", "label": "원·달러 환율 종가", "unit": "원", "transform": "log", "start": "2000-01"}
    assert r["observations"] == [{"period": p, "value": v} for p, v in sorted(fx.items())]
    for start in ("2024-06-04", "2024-06-01", "2024-06"):               # 일·달 단위 start, 휴일·주말 start
        code, r = get("/api/series/kr_fx_d", start=start)
        assert code == 200 and r["start"] == start
        assert r["observations"] == [{"period": p, "value": v} for p, v in sorted(fx.items()) if p >= start], start
        assert r["observations"][0]["period"] == min(p for p in fx if p >= start)
    code, r = get("/api/series/us_mps_fomc", start="2020-01-01")
    assert code == 200 and r["observations"] == [{"period": p, "value": v} for p, v in sorted(RAW["us_mps_fomc"].items())
                                                 if p >= "2020-01-01"] and r["observations"]


def test_indicators():
    """INDICATORS의 분류·지표 순서, DB에 있는 지표는 최신 vintage 원자료, 파생(스프레드)은 원료에서 계산, 아직 없는 지표는 n 0으로 수록한다."""
    code, r = get("/api/indicators")
    assert code == 200 and list(r) == ["groups", "indicators"], (code, r)
    assert r["groups"] == A["event_studies"]["groups"] and list(r["groups"]) == ["market", "household", "firm", "government", "people"]
    assert [(x["group"], x["id"]) for x in r["indicators"]] == [(g, s) for g, ids in INDICATORS.items() for s in ids]
    keys = ["id", "group", "label", "unit", "transform", "freq", "source", "start", "end", "n", "first_seen", "release", "recent"]
    assert all(list(x) == keys for x in r["indicators"])
    by = {x["id"]: x for x in r["indicators"]}
    fx = RAW["kr_fx_d"]
    assert by["kr_fx_d"] == {"id": "kr_fx_d", "group": "market", "label": LABELS["kr_fx_d"], "unit": "원", "transform": "log", "freq": "D",
                             "source": "ecos", "start": min(fx), "end": max(fx), "n": len(fx), "first_seen": "2025-01-01", "release": RELEASE.get("kr_fx_d"),
                             "recent": [[p, fx[p]] for p in sorted(fx)[-260:]]}                  # 일별은 끝에서 260개, 변환 전 값
    cpi = by["kr_cpi"]
    assert (cpi["freq"], cpi["n"], cpi["start"], cpi["end"], cpi["unit"], cpi["transform"]) == ("M", 300, "2000-01", "2024-12", "지수", "log")
    assert cpi["recent"] == [[p, RAW["kr_cpi"][p]] for p in months("2015-01", 120)]            # 월간은 끝에서 120개
    sp, x = RAW["kr_spread_aa_d"], by["kr_spread_aa_d"]                                       # 파생: 저장하지 않고 원료에서 계산
    assert (x["label"], x["unit"], x["transform"], x["freq"], x["source"]) == (DERIVED["kr_spread_aa_d"][0], "%p", "level", "D", "ecos")
    assert (x["n"], x["start"], x["end"], x["first_seen"]) == (len(sp), min(sp), max(sp), "2025-01-01")
    assert x["recent"] == [[d, sp[d]] for d in sorted(sp)[-260:]]
    for s, freq in (("kr_ccsi", "M"), ("kr_gdp", "Q"), ("kr_fxres", "M")):                    # DB에 아직 없다: 목록에서 빼지 않는다
        x = by[s]
        assert (x["freq"], x["n"], x["start"], x["end"], x["first_seen"], x["recent"]) == (freq, 0, None, None, None, []), s
        assert x["label"] == LABELS[s] and x["unit"] == UNITS[s] and x["transform"] == SERIES[s][2] and x["release"] == RELEASE.get(s)
    with closing(sqlite3.connect(DB)) as con:                                                  # 분기 시리즈: 기간 'YYYY-Qn', 끝에서 40개
        store(con, "kr_gdp", {"%d-Q%d" % (2000 + i // 4, i % 4 + 1): 100.0 + i for i in range(50)}, "2025-03-01")
        try:
            x = {x["id"]: x for x in get("/api/indicators")[1]["indicators"]}["kr_gdp"]
            assert (x["freq"], x["n"], x["start"], x["end"], x["first_seen"]) == ("Q", 50, "2000-Q1", "2012-Q2", "2025-03-01")
            assert len(x["recent"]) == 40 and x["recent"][0] == ["2002-Q3", 110.0] and x["recent"][-1] == ["2012-Q2", 149.0]
            for start, first in (("2000-12", "2000-Q4"), ("2001-01", "2001-Q1"), ("2000-12-15", "2000-Q4"), ("2000-01", "2000-Q1")):
                obs = get("/api/series/kr_gdp", start=start)[1]["observations"]                # 분기는 마지막 달로 start와 비교
                assert obs[0]["period"] == first and obs[-1]["period"] == "2012-Q2", start
            con.execute("UPDATE observation SET vintage = '2025-02-01' WHERE series_id = 'kr_corp_aa_d'")   # 파생 first_seen = 원료 가운데 가장 늦은 값
            con.commit()
            x = {x["id"]: x for x in get("/api/indicators")[1]["indicators"]}["kr_spread_aa_d"]
            assert x["first_seen"] == "2025-02-01" and x["n"] == len(sp)
        finally:
            con.execute("DELETE FROM observation WHERE series_id = 'kr_gdp'")
            con.execute("UPDATE observation SET vintage = '2025-01-01' WHERE series_id = 'kr_corp_aa_d'")
            con.commit()
    assert get("/api/indicators", version=B)[0] == 200
    assert set(INDICATORS) <= set(GROUPS) and all(s in SERIES or s in DERIVED for ids in INDICATORS.values() for s in ids)


def test_simulate():
    for bp in (25, -25, 50, 0, -37.5, 100, -100):
        code, r = get("/api/simulate", shock_bp=bp)
        assert code == 200, (bp, code, r)
        assert r == simulate(A, float(bp)), bp
        assert r["shock_bp"] == bp and sorted(r["comparisons"]) == ["pre2020", "recursive", "with_crisis"]
        assert list(r["event_study"]) == ["horizons", "main", "with_crisis"] and list(r["event_study"]["main"]) == OUTCOMES
        for name, blk in (("main", "irf"), ("with_crisis", "irf_with_crisis")):
            for o, x in r["event_study"][name].items():
                assert list(x) == ["response", "lo68", "hi68", "lo90", "hi90", "n", "r2"]
                assert x["n"] == A["event_study"][blk][o]["n"] and x["r2"] == A["event_study"][blk][o]["r2"]
        assert all(sorted(r["comparisons"][c]) == sorted(SPEC["variables"]) for c in r["comparisons"])


def test_validation():
    """아티팩트 validation 블록 그대로(BVAR 기준 전망 평가, 비교 모형에 축소하지 않은 VAR)."""
    code, v = get("/api/validation")
    assert (code, v) == (200, A["validation"]) and A["schema"] == 11
    assert set(v) == {"method", "origins", "targets", "horizons", "exclude_targets", "imputed_targets", "units", "warnings",
                      "lag_order", "unstable", "bvar", "benchmarks", "all", "ex_covid", "limits"}, set(v)
    assert v["bvar"] == SPEC["bvar"] and set(v["benchmarks"]) == {"rw", "rw_drift", "ar1", "var"}
    for part in ("all", "ex_covid"):
        assert list(v[part]) == SPEC["variables"], part
        for x in v[part].values():
            assert set(x) == {"n", "rmse", "ratio", "dm", "cover68", "cover90"}
            assert set(x["rmse"]) == {"bvar", "var", "rw", "rw_drift", "ar1"} and set(x["ratio"]) == set(x["dm"]) == {"rw", "rw_drift", "ar1", "var"}
            assert all(len(c) == len(v["horizons"]) for c in [x["n"], x["cover68"], x["cover90"]] + list(x["rmse"].values())
                       + list(x["ratio"].values()) + list(x["dm"].values()))


def test_event_studies():
    """아티팩트 event_studies 블록 그대로. 합성 DB의 사건 계열은 FOMC뿐: us_mp만 available, 나머지는 이유와 함께."""
    code, r = get("/api/event-studies")
    assert code == 200 and r == A["event_studies"], (code, r)
    assert list(r) == ["horizons", "groups", "outcomes", "types"] and r["horizons"] == [1, 2, 5, 10, 20]
    assert list(r["outcomes"]) == OUTCOMES and len(OUTCOMES) == 12
    assert list(r["groups"]) == ["market", "household", "firm", "government", "people"] and r["groups"]["market"]["label"] == "시장"
    assert OUTCOMES[:9] == ["kr_fx_d", "kr_fx_jpy_d", "kr_fx_cny_d", "kr_rate3_d", "kr_rate10_d", "kr_cd_d", "kr_kospi_d", "kr_kosdaq_d", "kr_fflow_d"]
    assert [r["outcomes"][o]["group"] for o in OUTCOMES] == ["market"] * 9 + ["firm"] * 3
    assert all(list(o) == ["label", "unit", "group", "start", "note"] and o["group"] in r["groups"] for o in r["outcomes"].values())
    code, m = get("/api/meta")                                           # 설명 블록(event_study)에도 groups와 outcome 메타가 간다
    assert code == 200 and m["event_study"]["groups"] == r["groups"] and m["event_study"]["outcomes"]["kr_fflow_d"]["group"] == "market"
    assert list(r["types"]) == ["us_mp", "eu_mp", "jp_mp", "kr_mp", "energy", "trade", "geo"]
    u = r["types"]["us_mp"]
    assert u["available"] is True and u["method"] == "size" and u["rule"] == "next_day" and u["category"] == "us_mp"
    assert [v["id"] for v in u["variants"]] == ["bs"] and u["variants"][0]["n_events"] == u["n_events"]["main"]   # 비교 계열은 이전 BS뿐
    for name, blk in (("main", "irf"), ("all", "irf_with_crisis")):
        for o, x in u[name].items():
            assert list(x) == ["mean", "se", "lo68", "hi68", "lo90", "hi90", "n", "r2"]
            assert {k: x[k] for k in ("mean", "se", "n", "r2")} == A["event_study"][blk][o], (name, o)
    assert all(r["types"][t]["available"] is False and r["types"][t]["reason"] for t in list(r["types"])[1:])
    assert list(u["oos"]) == ["min_train", "note", "cells"] and u["oos"]["min_train"] == 30 and u["oos"]["note"] is None   # size 유형: 표본 외 검증
    assert list(u["oos"]["cells"]) == OUTCOMES and list(u["stability"]) == ["cut", "cells"] and u["stability"]["cut"] == SPEC["split"]
    assert list(u["stability"]["cells"]) == OUTCOMES
    for o in OUTCOMES:
        assert list(u["oos"]["cells"][o]) == ["n", "ratio", "cw", "sign", "cover68", "cover90"], o
        assert list(u["stability"]["cells"][o]) == ["n_before", "n_after", "before", "after", "diff", "se"], o
        assert all(len(x) == 5 for x in list(u["oos"]["cells"][o].values()) + list(u["stability"]["cells"][o].values())), o
    assert u["oos"]["cells"]["kr_fx_d"]["n"][0] > 30 and u["stability"]["cells"]["kr_fx_d"]["n_after"][0] >= 15   # 합성 FOMC 사건 약 200개
    assert get("/api/event-studies", version=B) == (200, ART_B["event_studies"])


def test_monthly_lp():
    """아티팩트 monthly_lp 블록 그대로. 합성 DB는 월간 물가 시리즈와 OPEC 계열이 없어 energy는 이유와 함께 available false."""
    code, r = get("/api/monthly-lp")
    assert code == 200 and r == A["monthly_lp"], (code, r)
    assert list(r) == ["horizons", "table", "lags", "pre", "mde_factor", "groups", "outcomes", "types"]
    assert list(r["types"]) == ["energy", "us_mp"] and list(r["groups"])[0] == "shock"
    assert r["types"]["energy"]["available"] is False and "ev_energy" in r["types"]["energy"]["reason"]
    u = r["types"]["us_mp"]
    assert u["available"] is True and u["target"] == "us_rate" and u["cells"] == 20 and [v["id"] for v in u["variants"]] == ["raw"]
    assert list(u["main"]) == ["us_rate", "kr_rate", "kr_loan_hh", "kr_loan_firm", "kr_spread_aa"]
    assert list(u["main"]["kr_rate"]) == ["mean", "se", "mde", "n", "lo", "hi", "pre_t"] and len(u["main"]["kr_rate"]["mean"]) == 13
    assert list(u["agents"]) == ["cells", "crit", "main", "note"] and list(u["agents"]["main"]) == ["kr_cons", "kr_cpi"]   # DB에 있는 경제주체 지표만
    assert u["agents"]["cells"] == 10 and u["agents"]["crit"] < u["crit"] and "agents" not in r["types"]["energy"]
    assert r["outcomes"]["kr_ccsi"]["unit"] == "points" and r["outcomes"]["kr_cpi"]["group"] == "people"
    assert get("/api/monthly-lp", version=B) == (200, ART_B["monthly_lp"])


def test_echo_meta():
    """echo 블록에서 사건별 기록을 뺀 것. 사건은 날짜와 크기만. 합성 DB에는 FOMC 사건뿐이라 다른 유형은 사건 0건."""
    code, m = get("/api/echo/meta")
    assert code == 200 and m == echo.meta(A["echo"]) and m["big"] == A["echo"]["big"], (code, m)
    assert list(m) == ["k", "ks", "w_size", "look", "vol", "cpi_lag", "gap", "min_past", "features", "horizons", "outcomes", "groups", "types", "now",
                       "check", "limits", "text", "big"]
    assert m["text"] is None                                               # 합성 DB에는 텍스트 기반 유사 사건이 없다
    assert m["ks"] == [5, 10, 20] and list(m["features"]) == list(echo.FEATURES) and len(m["limits"]) == 8
    assert list(m["types"]) == list(echo.TYPES) == ["us_mp", "eu_mp", "jp_mp", "kr_mp", "energy", "trade"]
    u = m["types"]["us_mp"]
    assert list(u) == ["label", "category", "series", "rule", "size", "unit", "meaning", "note", "n", "skipped", "size_sd", "events"]
    assert u["n"] == len(u["events"]) > 100 and u["skipped"] > 0 and u["size"] is True and u["unit"] == "%p"
    assert all(list(x) == ["date", "size", "text"] and x["text"] is False for x in u["events"]) and [x["date"] for x in u["events"]] == sorted(x["date"] for x in u["events"])
    assert m["types"]["trade"]["size"] is False and m["types"]["trade"]["events"] == [] and m["types"]["eu_mp"]["n"] == 0
    assert list(m["now"]) == ["date", "cpi_month", "features"] and list(m["now"]["features"]) == list(echo.FEATURES)
    assert m["now"]["date"] == max(RAW["kr_fx_d"]) and m["check"]["us_mp"]["available"] and not m["check"]["trade"]["available"]
    assert get("/api/echo/meta", version=B) == (200, echo.meta(ART_B["echo"]))


def want(*a, **kw):
    """echo.search(저장된 블록)에 big.view를 붙인 것(API 응답의 기대값)."""
    res = echo.search(A["echo"], *a, **kw)
    return dict(res, big=big.view(A["echo"], res))


def test_echo():
    """검색 응답 = echo.search(저장된 블록) + big.view 그대로. 사건 날짜·now(+크기, 크기 없이)·크기 없는 유형·k, 404, 422."""
    ev = A["echo"]["types"]["us_mp"]["events"]
    day = ev[-1]["date"]
    code, r = get("/api/echo", type="us_mp", date=day)
    assert code == 200 and r == want("us_mp", day, gap_days=45), (code, r)
    assert r["k"] == 10 and r["criterion"] == "both" and len(r["neighbors"]) == 10 and r["query"]["now"] is False
    cut = (Date.fromisoformat(day) - timedelta(days=45)).isoformat()
    assert r["gap_days"] == 45 and r["query"]["daily"] is not None and all(n["date"] < cut for n in r["neighbors"])   # 과거 사건: 45일 넘게 앞선 것만
    assert [n["distance"] for n in r["neighbors"]] == sorted(n["distance"] for n in r["neighbors"])
    b = r["big"]                                                                    # 큰 폭 변동: 3 계열 × 2 시계
    assert list(b) == ["hs", "q", "win", "cells", "neighbors"] and b["hs"] == [1, 5] and list(b["cells"]) == list(echo.MARKET)
    assert all(len(c) == 2 for c in b["cells"].values()) and len(b["neighbors"]) == 10
    assert all(x is None or (x["thr"] > 0 and len(x["base"]) == 2 and len(x["nb"]) == 2) for c in b["cells"].values() for x in c)
    code, r = get("/api/echo", type="us_mp", date="now", size="0.03", k=5)
    assert code == 200 and r == want("us_mp", "now", 0.03, 5) and len(r["neighbors"]) == 5 and r["gap_days"] == 0   # now는 겹침 걱정이 없다
    assert r["query"] == {"date": A["echo"]["now"]["date"], "now": True, "size": 0.03, "features": r["query"]["features"],
                          "daily": None, "monthly": None, "quarterly": None, "doc": None, "lead": None} and r["criterion"] == "both" and "size" in r["scale"]
    assert all(n["sim"] is None and n["doc"] is None and n["lead"] is None for n in r["neighbors"])   # 합성 DB에는 텍스트가 없다
    assert all(x["ratio"] is None for c in r["big"]["cells"].values() for x in c if x)   # now는 실제 배수가 없다
    code, r = get("/api/echo", type="us_mp", date="now", k=20)
    assert code == 200 and r["criterion"] == "regime" and r["query"]["size"] is None and "size" not in r["scale"] and len(r["neighbors"]) == 20
    code, r = get("/api/echo", type="trade", date="now", size="1")                  # 크기 없는 유형: size는 무시, 합성 DB에 사건이 없다
    assert code == 200 and r["criterion"] == "regime" and r["query"]["size"] is None and r["neighbors"] == [] and r["n_candidates"] == 0
    assert all(c["n"] == [0] * len(c["n"]) and c["median"] == [None] * len(c["n"]) for g in r["summary"].values() for c in g.values())
    assert get("/api/echo", type="us_mp", date="now", version=B)[0] == 200
    for q, text in (({"type": "nope", "date": "now"}, "nope"), ({"type": "us_mp", "date": "2000-01-02"}, "2000-01-02"),
                    ({"type": "us_mp", "date": ev[0]["date"][:8] + "99"}, "99"), ({"type": "us_mp", "date": "2000-02-02"}, "특징"),
                    ({"type": "eu_mp", "date": day}, day), ({"type": "geo", "date": "now"}, "geo")):   # 첫 FOMC는 국면 특징이 모자라 제외
        code, r = get("/api/echo", **q)
        assert code == 404 and text in r["detail"], (q, code, r)
    for q in ({"type": "us_mp", "date": day, "size": "0.03"}, {"type": "us_mp", "date": "now", "k": 7}, {"type": "us_mp", "date": "now", "k": 0},
              {"type": "us_mp", "date": "now", "size": "1001"}, {"type": "us_mp", "date": "now", "size": "-1001"},
              {"type": "us_mp", "date": "now", "size": "abc"}, {"type": "us_mp", "date": "now", "size": "nan"},
              {"type": "us_mp", "date": "2025-1-1"}, {"type": "us_mp", "date": "later"}, {"type": "us_mp", "date": "now\n"},
              {"type": "US", "date": "now"}, {"type": "us_mp"}, {"date": "now"}, {},
              {"type": "us_mp", "date": day, "criterion": "nope"}, {"type": "us_mp", "date": day, "criterion": "size"},
              {"type": "us_mp", "date": day, "criterion": "regime"}, {"type": "us_mp", "date": day, "criterion": "all"}):   # 숫자 기준은 both만
        code, r = get("/api/echo", **q)
        assert code == 422, (q, code, r)
    assert get("/api/echo", method="POST", type="us_mp", date="now")[0] == 405
    assert get("/api/echo", type="us_mp", date=day, criterion="both") == get("/api/echo", type="us_mp", date=day)   # 기본값 = both


def test_echo_text():
    """텍스트 기준: 텍스트 기반 유사 사건(tx)이 있는 사건만. 응답 = echo.search(저장된 블록, 텍스트 기준) + big.view. 텍스트가 없는 사건 404, now와 text 422."""
    ev = TXT["echo"]["types"]["us_mp"]["events"]
    day = ev[-1]["date"]
    res = echo.search(TXT["echo"], "us_mp", day, criterion="text", gap_days=45)
    code, r = get("/api/echo", type="us_mp", date=day, criterion="text", version=T)
    assert code == 200 and r == dict(res, big=big.view(TXT["echo"], res)), (code, r)
    assert r["criterion"] == "text" and r["scale"] == {} and r["n_candidates"] == len(_past) and len(r["neighbors"]) == 10
    assert [n["date"] for n in r["neighbors"]] == _past[::-1][:10] and r["neighbors"][0]["sim"] == 0.9 and r["neighbors"][0]["distance"] == 0.1
    assert all(n["d_size"] is None and n["d_regime"] is None for n in r["neighbors"]) and [n["sim"] for n in r["neighbors"]] == sorted((n["sim"] for n in r["neighbors"]), reverse=True)
    assert r["query"]["doc"] == ev[-1]["doc"] and r["query"]["lead"] == "lead text" and all(n["doc"] is None for n in r["neighbors"])
    assert len(get("/api/echo", type="us_mp", date=day, criterion="text", k=5, version=T)[1]["neighbors"]) == 5
    num = get("/api/echo", type="us_mp", date=day, version=T)[1]                  # 숫자 기준 응답에도 기준 사건의 doc·lead가 수록된다
    assert num["criterion"] == "both" and num["query"]["doc"] == ev[-1]["doc"] and all(n["sim"] is None for n in num["neighbors"])
    code, r = get("/api/echo", type="us_mp", date=ev[-2]["date"], criterion="text", version=T)   # 텍스트가 없는 사건
    assert code == 404 and "텍스트가 없다" in r["detail"], (code, r)
    assert get("/api/echo", type="us_mp", date=day, criterion="text")[0] == 404          # 텍스트가 없는 아티팩트
    code, r = get("/api/echo", type="us_mp", date="now", criterion="text", version=T)
    assert code == 422 and "텍스트 기준" in r["detail"], (code, r)
    code, m = get("/api/echo/meta", version=T)
    assert code == 200 and m == echo.meta(TXT["echo"]) and m["text"]["model"] == "m"
    assert [x["text"] for x in m["types"]["us_mp"]["events"]] == [False] * (len(ev) - 1) + [True]


def titles(**query):
    code, r = get("/api/events", **query)
    assert code == 200, (query, code, r)
    return [e["title"] for e in r["events"]]


def test_events():
    code, r = get("/api/events")
    assert code == 200 and list(r) == ["events", "collected", "labels"], (code, r)
    assert r["collected"] == NO_RUNS                                                   # event_run 테이블 없음
    assert r["labels"] == issues.LABELS and r["labels"]["source"]["fedreg"] == "미 연방관보"
    assert [e["title"] for e in r["events"]] == [x[2] for x in EVENTS]                 # 최신순, 기본 limit 300
    assert all(list(e) == EVENT_KEYS for e in r["events"])                             # fetched는 빼고 정확히 이 키
    assert all(list(e["analysis"]) == ANALYSIS_KEYS for e in r["events"])
    url = "https://x.org/%d" % EVENTS.index(ROBOT)
    rid = issues.event_id("fedreg", url)
    robot = r["events"][2]
    assert dict(robot, analysis=None) == {
        "id": rid, "source": "fedreg", "category": "trade", "kind": "decision", "published": ROBOT[3], "title": ROBOT[2],
        "url": url, "country": "US", "lat": 38.9072, "lon": -77.0369, "status": "auto", "analysis": None,
        "type": "trade"}
    assert robot["analysis"] == {"categories": [{"id": "trade", "score": 5}], "countries": ["US"], "direction": None,
                                 "direction_label": None, "tone": None, "korea": 0, "importance": 45,
                                 "matched": ["Imports"]}, robot["analysis"]
    assert [e["type"] for e in r["events"]] == ["kr_mp", "us_mp", "trade", "eu_mp", "trade"]
    assert [e["analysis"]["categories"][0]["id"] for e in r["events"]] == ["kr_mp", "us_mp", "trade", "eu_mp", "trade"]
    assert r["events"][0]["analysis"]["korea"] == 2 and r["events"][0]["country"] == "KR"   # 한국은행 출처
    assert titles(category="geo") == [] and titles(category="general") == []
    assert get("/api/events", kind="news")[0] == 422 and "news" not in r["labels"]["kind"] and "gdelt" not in r["labels"]["source"]
    assert r["events"][1]["id"] == FED_ID and r["events"][1]["kind"] == "decision"
    assert all("note" not in e for e in r["events"])                                          # LLM 제안은 없다
    assert r["labels"]["status"] == {"auto": "자동 분류", "approved": "승인", "rejected": "기각"}
    assert titles(status="auto") == [x[2] for x in EVENTS] and titles(status="approved") == titles(status="rejected") == []
    assert titles(kind="decision") == [FED[2], ROBOT[2], ECB[2]]
    assert titles(kind="other") == [BOK[2], TRQ[2]]
    assert titles(category="trade") == [ROBOT[2], TRQ[2]]
    assert titles(category="kr_mp") == [BOK[2]]
    assert titles(category="energy") == []                                              # 출처 없는 category도 유효
    assert titles(since="2026-01-01") == [BOK[2], FED[2], ROBOT[2], ECB[2]]             # 00:00Z 포함, 그 전날 23:59:59 제외
    assert titles(since="2026-10-29") == [BOK[2]]
    assert titles(since="2027-01-01") == []
    assert titles(category="trade", since="2026-01-01", limit=2) == [ROBOT[2]]
    assert titles(kind="decision", category="eu_mp") == [ECB[2]]
    assert titles(limit=2) == [BOK[2], FED[2]] and titles(limit=1) == [BOK[2]] and len(titles(limit=500)) == 5
    old = pointer(None)                                                                 # 모델 version과 무관
    try:
        assert get("/api/events", version="zz")[0] == 200
    finally:
        pointer(old)


def test_event_one():
    _, r = get("/api/events")
    for e in r["events"]:                                                               # 목록 항목과 같은 dict
        code, one = get("/api/events/" + e["id"])
        assert code == 200 and list(one) == ["event", "labels"] and one["event"] == e and one["labels"] == issues.LABELS, one
    assert "note" not in get("/api/events/" + FED_ID)[1]["event"]
    code, r = get("/api/events/" + "0" * 16)                                           # 형식은 맞지만 없는 id
    assert code == 404 and r["detail"] == "이슈 %s가 없다" % ("0" * 16), (code, r)
    for bad in ("zz", "A" * 16, "0" * 15, "0" * 17, "status"):
        assert get("/api/events/" + bad)[0] == 422, bad
    assert get("/api/events/collect")[0] == 422                                         # id 형식이 아니다. POST /collect는 test_collect가 따로 본다
    gone = "f" * 16                                                                     # 수집을 멈춘 출처(yna)의 행은 목록처럼 404
    with closing(sqlite3.connect(DB)) as con:
        with con:   # 커밋해야 서버의 읽기 전용 연결이 본다
            con.execute("INSERT INTO event (id, source, category, kind, published, title, url, country, lat, lon, fetched) "
                        "SELECT ?, 'yna', category, kind, published, title, url, country, lat, lon, fetched FROM event WHERE id = ?",
                        (gone, FED_ID))
        try:
            assert get("/api/events/" + gone)[0] == 404 and gone not in [e["id"] for e in get("/api/events")[1]["events"]]
            retired, issues.RETIRED = issues.RETIRED, set()                             # 걸러내기를 없애면 행이 보여야 시험이 의미가 있다
            try:
                assert get("/api/events/" + gone)[0] == 200
            finally:
                issues.RETIRED = retired
        finally:
            with con:
                con.execute("DELETE FROM event WHERE id = ?", (gone,))


def test_gdelt_rows_hidden():
    """DB에 gdelt 행이 옛 분석 JSON(cluster·publisher 키)과 남아 있어도 목록·단건에 나오지 않는다. 공식 행의 분석은 정해진 키만."""
    gone = "e" * 16
    old = {"categories": [{"id": "markets", "score": 2}], "countries": ["KR"], "direction": None, "direction_label": None,
           "tone": None, "korea": 2, "importance": 40, "matched": [], "publisher": "news.example", "gdelt_tone": -1.5,
           "gdelt_themes": [], "cluster": gone, "cluster_size": 1}
    with closing(sqlite3.connect(DB)) as con:
        with con:
            con.execute("INSERT INTO event VALUES (?, 'gdelt', 'markets', 'news', '2026-11-03T00:00:00Z', '옛 뉴스', "
                        "'https://news.example/1', 'KR', 37.5665, 126.978, '2026-11-24T00:00:00Z', 'auto')", (gone,))
            con.execute("INSERT INTO event_analysis VALUES (?, ?, ?, '2026-11-24T00:00:00Z')", (gone, gone, json.dumps(old)))
        try:
            code, r = get("/api/events", limit=1000)
            assert code == 200 and gone not in [e["id"] for e in r["events"]] and "옛 뉴스" not in titles(limit=1000)
            assert all(list(e["analysis"]) == ANALYSIS_KEYS for e in r["events"])
            assert get("/api/events/" + gone)[0] == 404
            assert "gdelt" not in r["collected"]["by_source"]
        finally:
            with con:
                con.execute("DELETE FROM event_analysis WHERE id = ?", (gone,))
                con.execute("DELETE FROM event WHERE id = ?", (gone,))


def test_calendar():
    code, r = get("/api/calendar")
    assert code == 200 and list(r) == ["events", "labels", "notice"], (code, r)
    assert r["labels"]["institution"] == {"fed": "미국 연방준비제도", "ecb": "유럽중앙은행", "boj": "일본은행", "bok": "한국은행"}
    assert r["labels"]["source_note"] == {k: issues.LABELS["source_note"][k] for k in ("fed", "ecb", "boj", "bok")}   # 이용 조건
    assert r["events"] and all(list(e) == ["id", "date", "time", "tz", "at", "institution", "type", "title", "changed", "note",
                                           "source_url", "checked"] for e in r["events"])
    assert [e["date"] for e in r["events"]] == sorted(e["date"] for e in r["events"]) and "투자 조언이 아니다" in r["notice"]
    assert get("/api/calendar", version="zz")[0] == 200                                 # 모델 version과 무관


def test_events_422():
    for name, bad in (("kind", "news"), ("kind", "decided"), ("kind", ""), ("kind", "Decision"), ("category", "cn_mp"),
                      ("category", "US"), ("category", "us_mp|trade"), ("since", "2026-1-01"), ("since", "20260101"),
                      ("since", "2026-01-01T00:00:00Z"), ("since", "yesterday"), ("since", " 2026-01-01"),
                      ("limit", 0), ("limit", 1001), ("limit", -1), ("limit", "abc"), ("limit", 2.5), ("limit", ""),
                      ("status", "approve"), ("status", ""), ("status", "AUTO"), ("status", "auto|approved")):
        code, r = get("/api/events", **{name: bad})
        assert code == 422 and r["detail"][0]["loc"] == ["query", name], (name, bad, code, r)
    for bad in ("2026-02-30", "2026-13-01", "0000-01-01"):                              # 형식은 맞지만 없는 날짜
        code, r = get("/api/events", since=bad)
        assert code == 422 and "since" in r["detail"], (bad, code, r)


def test_events_no_table():
    """event 테이블이 없으면(수집 전) 빈 목록. 읽기 전용이라 테이블을 만들지 않는다."""
    path = os.path.join(TMP, "no_event.sqlite")
    con = sqlite3.connect(path)
    con.execute(SCHEMA)
    con.close()
    os.environ["KECHO_DB"] = path
    try:
        assert get("/api/events") == (200, {"events": [], "collected": NO_RUNS, "labels": issues.LABELS})
        assert get("/api/events", kind="decision", since="2026-01-01", limit=3) == (
            200, {"events": [], "collected": NO_RUNS, "labels": issues.LABELS})
        assert get("/api/events", since="2026-02-30")[0] == get("/api/events", limit=0)[0] == 422   # 검사는 그대로
        assert get("/api/events/" + "0" * 16)[0] == 404                                 # 단건도 테이블 없이 404
    finally:
        os.environ["KECHO_DB"] = DB
    con = sqlite3.connect(path)
    assert con.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() == [("observation",)]
    con.close()


def post(path, body, ctype="application/json"):
    """(상태 코드, JSON). http.client라서 ctype=None이면 Content-Type 헤더 없이 보낸다(urllib은 폼 형식을 붙인다)."""
    u = urllib.parse.urlsplit(BASE)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
    try:
        c.request("POST", path, body if isinstance(body, bytes) else json.dumps(body).encode(),
                  {} if ctype is None else {"Content-Type": ctype})
        r = c.getresponse()
        code, data = r.status, r.read()
    finally:
        c.close()
    return code, (data if code == 500 else json.loads(data))


def event_rows():
    with closing(sqlite3.connect(DB)) as con:
        return con.execute("SELECT * FROM event ORDER BY id").fetchall()


def test_status_post():
    path = "/api/events/%s/status" % FED_ID
    before = event_rows()
    assert post(path, {"status": "approved"}) == (200, {"id": FED_ID, "status": "approved"})
    assert post(path, {"status": "approved"}) == (200, {"id": FED_ID, "status": "approved"})        # 같은 값 다시
    assert titles(status="approved") == [FED[2]] and FED[2] not in titles(status="auto")
    assert post(path, {"status": "rejected"}, "application/json; charset=utf-8") == (200, {"id": FED_ID, "status": "rejected"})
    assert titles(status="rejected") == [FED[2]] and titles(status="approved") == []
    assert post(path, {"status": "auto"}) == (200, {"id": FED_ID, "status": "auto"})
    assert event_rows() == before                                                                # 원래대로
    code, r = post("/api/events/%s/status" % ("0" * 16), {"status": "approved"})
    assert code == 404 and "0" * 16 in r["detail"], (code, r)
    for bad in ("0" * 15, "0" * 17, FED_ID.upper(), "g" * 16, FED_ID + "%20"):
        code, r = post("/api/events/%s/status" % bad, {"status": "approved"})
        assert code == 422 and r["detail"][0]["loc"] == ["path", "id"], (bad, code, r)
    for body in ({"status": "approve"}, {"status": ""}, {"status": None}, {"status": 1}, {"status": "AUTO"}, {},
                 {"status": "auto", "note": 1}, ["auto"], "approved", None, b"{", b""):
        code, r = post(path, body)
        assert code == 422 and r["detail"][0]["loc"][0] == "body", (body, code, r)
    form = b'--x\r\nContent-Disposition: form-data; name="status"\r\n\r\napproved\r\n--x--\r\n'
    for ctype, body in (("text/plain", {"status": "approved"}), ("text/plain;charset=UTF-8", {"status": "approved"}),
                        ("application/x-www-form-urlencoded", b"status=approved"),
                        ("multipart/form-data; boundary=x", form), (None, {"status": "approved"}),
                        ("", {"status": "approved"}), ("application/vnd.api+json", {"status": "approved"})):
        code, r = post(path, body, ctype)
        assert code == 415 and "application/json" in r["detail"], (ctype, code, r)              # 다른 페이지의 단순 POST
    assert event_rows() == before
    assert get(path)[0] == 405


def copy_db(name):
    """합성 DB 사본을 KECHO_DB로. 수집 시험이 다른 시험의 DB를 바꾸지 않게."""
    path = os.path.join(TMP, name)
    shutil.copy(DB, path)
    os.environ["KECHO_DB"] = path
    return path


def test_collect():
    path = copy_db("collect.sqlite")
    try:
        get_, calls = stub()
        issues.fetch = get_
        code, r = post("/api/events/collect", {})
        assert code == 200 and list(r) == ["ok", "sources"] and r["ok"] is True, (code, r)
        assert len(calls) == len(issues.SOURCES) + 1                 # fedreg 요청 2번
        assert [x["source"] for x in r["sources"]] == list(issues.SOURCES)
        assert all(list(x) == SOURCE_KEYS for x in r["sources"])
        assert r["sources"][0] == {"source": "fed", "fetched": 2, "new": 2, "decisions": 0, "skipped": 0,
                                   "latest": "2026-11-19T09:00:00Z", "error": None}
        assert r["sources"][4] == {"source": "fedreg", "fetched": 6, "new": 3, "decisions": 2, "skipped": 8,
                                   "latest": "2026-10-28T00:00:00Z", "error": None}
        code, g = get("/api/events", limit=500)
        c = g["collected"]
        assert list(c["by_source"]) == list(issues.SOURCES) and len(set(c["by_source"].values())) == 1, c
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", c["latest"]) and c["latest"] == c["by_source"]["fed"]
        assert len(g["events"]) == len(EVENTS) + 2 * 4 + 3                                # RSS 4곳 × 2건 + 연방관보 3건
        code, r = post("/api/events/collect", {})                                         # 다시: 신규 0, 그래도 확인 시각은 갱신
        assert code == 200 and r["ok"] and [x["new"] for x in r["sources"]] == [0] * len(issues.SOURCES)
        with closing(sqlite3.connect(path)) as con, con:
            con.execute("UPDATE event_run SET ran = '2026-01-01T00:00:00Z' WHERE source = 'ecb'")
        issues.fetch = stub(fail=("ecb",))[0]
        code, r = post("/api/events/collect", {})                                         # 한 출처 실패: 200, ok false
        assert code == 200 and r["ok"] is False, (code, r)
        assert r["sources"][1] == {"source": "ecb", "fetched": 0, "new": 0, "decisions": 0, "skipped": 0, "latest": None,
                                   "error": "OSError: connection refused for https://www.ecb.europa.eu/rss/press.html"}
        assert [x["error"] for x in r["sources"]].count(None) == len(issues.SOURCES) - 1
        c = get("/api/events")[1]["collected"]
        assert c["by_source"]["ecb"] == "2026-01-01T00:00:00Z"                             # 실패는 마지막 성공 시각을 남긴다
        assert c["latest"] == c["by_source"]["fed"] > "2026-01-01T00:00:00Z" and list(c["by_source"]) == list(issues.SOURCES)
        with closing(sqlite3.connect(path)) as con:
            assert con.execute("SELECT error FROM event_run WHERE source = 'ecb'").fetchone()[0].startswith("OSError")
    finally:
        issues.fetch = no_network
        os.environ["KECHO_DB"] = DB


def test_collect_415_422_409():
    path = copy_db("collect_guard.sqlite")
    try:
        form = b'--x\r\nContent-Disposition: form-data; name="a"\r\n\r\nb\r\n--x--\r\n'
        for ctype, body in (("text/plain", {}), ("application/x-www-form-urlencoded", b""), (None, {}), ("", {}),
                            ("multipart/form-data; boundary=x", form), ("application/vnd.api+json", {})):
            code, r = post("/api/events/collect", body, ctype)
            assert code == 415 and "application/json" in r["detail"], (ctype, code, r)
        for body in ({"x": 1}, [], "go", None, b"", b"{"):
            code, r = post("/api/events/collect", body)
            assert code == 422 and r["detail"][0]["loc"][0] == "body", (body, code, r)
        with closing(sqlite3.connect(path)) as con:                                      # 아무것도 돌지 않았다
            assert not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'event_run'").fetchone()
        assert get("/api/events/collect")[0] == 422   # GET은 /api/events/{id}로 가서 id 형식 검사에 걸린다(POST 경로는 그대로)
        base, _ = stub()
        started, release = threading.Event(), threading.Event()

        def slow(url):
            started.set()
            assert release.wait(20)
            return base(url)
        issues.fetch = slow
        first = []
        t = threading.Thread(target=lambda: first.append(post("/api/events/collect", {})))
        t.start()
        try:
            assert started.wait(20)
            code, r = post("/api/events/collect", {})                                      # 첫 수집이 도는 중
            assert code == 409 and "진행 중" in r["detail"], (code, r)
        finally:
            release.set()
            t.join(60)
        assert first[0][0] == 200 and first[0][1]["ok"] is True, first
        issues.fetch = base
        assert post("/api/events/collect", {})[0] == 200 and not COLLECTING.locked()      # 잠금이 풀렸다
    finally:
        issues.fetch = no_network
        os.environ["KECHO_DB"] = DB


def test_auto_refresh():
    """자동 수집: 이 시험이 직접 켠다(KECHO_REFRESH_MIN=1). 첫 실행은 바로, 상태는 GET /api/events의 collected.auto.
    수집 엔드포인트가 잠금을 쥐고 있으면 자동 수집은 그 차례를 건너뛰고, 자동 수집이 쥐고 있으면 엔드포인트는 409."""
    path = copy_db("auto.sqlite")
    saved = dict(refresh.STATE)
    os.environ["KECHO_REFRESH_MIN"], os.environ["KECHO_MARKET_REFRESH_MIN"] = "1", "0"
    get_, calls = stub()
    issues.fetch = get_
    stop = None
    try:
        stop = refresh.start(COLLECTING)
        deadline = time.time() + 20
        while refresh.STATE["last"] is None:
            assert time.time() < deadline
            time.sleep(0.02)
        auto = get("/api/events")[1]["collected"]["auto"]
        assert auto["enabled"] is True and auto["interval_min"] == 1 and auto["market_last"] is None, auto
        assert auto["last"] == get("/api/events")[1]["collected"]["latest"]               # 그 실행이 event_run에 남았다
        assert len(calls) == len(issues.SOURCES) + 1
        stop.set()
        base, started, release = stub()[0], threading.Event(), threading.Event()

        def slow(url):
            started.set()
            assert release.wait(20)
            return base(url)
        issues.fetch = slow
        first = []
        t = threading.Thread(target=lambda: first.append(post("/api/events/collect", {})))
        t.start()
        try:
            assert started.wait(20)
            assert refresh.tick(COLLECTING, False) is False                                 # 엔드포인트가 수집 중: 건너뜀
        finally:
            release.set()
            t.join(60)
        assert first[0][0] == 200
        started.clear()
        release.clear()
        t = threading.Thread(target=refresh.tick, args=(COLLECTING, False))
        t.start()
        try:
            assert started.wait(20)
            assert post("/api/events/collect", {})[0] == 409                                # 자동 수집 중: 409
        finally:
            release.set()
            t.join(60)
        assert not COLLECTING.locked()
    finally:
        if stop:
            stop.set()
        refresh.STATE.update(saved)
        os.environ["KECHO_REFRESH_MIN"] = "0"
        del os.environ["KECHO_MARKET_REFRESH_MIN"]
        issues.fetch = no_network
        os.environ["KECHO_DB"] = DB
    assert os.path.exists(path)


def test_versions():
    """기본 = 포인터 current의 version(요청마다 읽는다), version을 주면 그 파일."""
    with open(os.path.join(MODELS, "current"), encoding="utf-8") as f:
        current = f.read()
    assert get("/api/meta")[1]["version"] == ART["version"] == current
    code, m = get("/api/meta", version=B)
    assert code == 200 and m["version"] == B and m["data_asof"] == "2099-01-01"
    assert get("/api/simulate", shock_bp=-25, version=B) == (200, simulate(ART_B, -25.0))
    assert simulate(ART_B, -25.0)["variables"] != simulate(A, -25.0)["variables"]
    assert get("/api/validation", version=B)[0] == get("/api/series/us_ip", version=B)[0] == 200
    assert get("/api/meta", version=ART["version"])[1]["version"] == ART["version"]
    old = pointer(B)
    try:
        assert get("/api/meta")[1]["version"] == B and get("/api/simulate", shock_bp=10)[1]["version"] == B
    finally:
        pointer(old)


def test_422():
    assert os.path.exists(os.path.join(MODELS, "..", "outside.json"))  # 검사가 없으면 ../outside는 200이 된다
    for path, q in ENDPOINTS:
        for bad in ("../outside", "0123456789AB", "0123456789a", "0123456789abc", "0123456789ab\n", "", " " + B):
            code, r = get(path, version=bad, **q)
            assert code == 422 and r["detail"][0]["loc"] == ["query", "version"], (path, bad, code, r)
    for bad in (100.5, -101, "abc", "nan", "inf", "-inf", ""):
        code, r = get("/api/simulate", shock_bp=bad)
        assert code == 422 and r["detail"][0]["loc"] == ["query", "shock_bp"], (bad, code, r)
    assert get("/api/simulate")[0] == 422                               # shock_bp는 필수
    for bad in ("2000-1", "200001", "abcd-ef", " 2000-01", "2000-01-1", "2000-01-001", "2000-01-01 ", "2000-1-01",
                "2000-01-01T00", "20000101", "2000-01-"):
        code, r = get("/api/series/us_ip", start=bad)
        assert code == 422 and r["detail"][0]["loc"] == ["query", "start"], (bad, code, r)


def test_404():
    for path, q in ENDPOINTS:
        code, r = get(path, version="f" * 12, **q)
        assert code == 404 and "없다" in r["detail"], (path, code, r)
        for v in (OLD, V1, V2, V3, V4, V5, V6, V7, V8, V9, V10):         # schema가 없거나 11이 아님
            code, r = get(path, version=v, **q)
            assert code == 404 and "지원하지 않는 아티팩트 형식" in r["detail"] and "지원 11" in r["detail"], (path, v, code, r)
    code, r = get("/api/series/nope")
    assert code == 404 and "nope" in r["detail"]
    assert get("/api/meta", method="POST")[0] == 405                     # 읽기 전용: GET만


def test_503():
    """포인터가 없거나 형식이 틀리면 version 없는 요청은 503. version을 주면 포인터 없이도 된다."""
    old = pointer(None)
    try:
        for path, q in ENDPOINTS:
            code, r = get(path, **q)
            assert code == 503 and "python -m kecho.model" in r["detail"], (path, code, r)
            assert get(path, version=ART["version"], **q)[0] == 200
        for text in ("../outside", "", ART["version"] + "x"):
            pointer(text)
            code, r = get("/api/meta")
            assert code == 503 and "python -m kecho.model" in r["detail"], (text, code, r)
    finally:
        pointer(old)
    assert get("/api/meta")[0] == 200


def test_db_read_only():
    """DB는 읽기 전용(mode=ro)으로 연다: 없는 DB 파일을 만들지 않는다."""
    missing = os.path.join(TMP, "missing.sqlite")
    os.environ["KECHO_DB"] = missing
    logging.disable(logging.ERROR)                                       # 예상한 500의 traceback은 숨긴다
    try:
        assert get("/api/series/us_ip")[0] == get("/api/events")[0] == 500           # 파일 없음 ≠ 테이블 없음
        assert post("/api/events/%s/status" % FED_ID, {"status": "approved"})[0] == 500   # 쓰기 경로도 파일을 만들지 않는다
        assert post("/api/events/collect", {})[0] == 500 and not COLLECTING.locked()       # 실패해도 잠금은 풀린다
    finally:
        logging.disable(logging.NOTSET)
        os.environ["KECHO_DB"] = DB
    assert not os.path.exists(missing)


def serve():
    """빈 포트에 묶은 소켓으로 uvicorn을 백그라운드 스레드에서 띄운다."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    while not server.started:
        assert thread.is_alive(), "uvicorn이 뜨지 못했다"
        time.sleep(0.01)
    return server, thread, "http://127.0.0.1:%d" % sock.getsockname()[1]


if __name__ == "__main__":
    server, thread, BASE = serve()
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_"):
                fn()
                print("ok", name)
    finally:
        server.should_exit = True
        thread.join()
        shutil.rmtree(TMP)
