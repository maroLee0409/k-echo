"""HTTP API: 저장된 아티팩트와 DB를 읽는다. 쓰기는 셋뿐이다: POST /api/events/{id}/status(검토 결과),
POST /api/events/collect(이슈 수집 1회, kecho.issues와 같은 일), 앱이 떠 있는 동안의 자동 수집(kecho.refresh:
KECHO_REFRESH_MIN분마다 공식 출처 이슈, KECHO_MARKET_REFRESH_MIN분마다 일별 시리즈. 0이면 끔).

실행: cd backend && .venv/bin/uvicorn kecho.api:app --port 8000   (127.0.0.1에만 열린다)
CORS 헤더를 보내지 않는다: 다른 웹 페이지의 스크립트는 응답을 읽지 못하고, application/json 본문의 POST는
사전 요청(preflight)에서 막힌다. 사전 요청 없이 보낼 수 있는 폼 전송 등은 본문 형식 검사(415)로 막는다.
GET /api/events/{id}는 이슈 한 건(목록 항목과 같은 모양), GET /api/calendar는 손으로 관리하는 앞으로의 정책 일정(kecho/schedule.csv).
/api/events·/api/calendar 밖의 엔드포인트는 선택 쿼리 version(12자리 소문자 16진수)을 받는다. 없으면 <모델 폴더>/current의 version.
DB: 환경변수 KECHO_DB, 모델 폴더: KECHO_MODELS (kecho.ingest·kecho.model과 같다)
"""
import json
import os
import re
import sqlite3
import threading
from contextlib import asynccontextmanager, closing
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict

from kecho import big, echo, issues, refresh, schedule
from kecho.events import DERIVED, TYPES, groups
from kecho.ingest import ROOT, asof
from kecho.model import ARTIFACT_SCHEMA, models_dir, simulate
from kecho.series import INDICATORS, LABELS, RELEASE, SERIES, UNITS

VERSION = r"^[0-9a-f]{12}$"  # 파일 경로를 만들기 전에 이 형식만 통과시킨다(../ 등 차단)
EVENT_ID = r"^[0-9a-f]{16}$"  # kecho.issues.event_id
# ponytail: 프로세스 안의 잠금이라 uvicorn 작업자 1개(기본)에서만 겹침을 막는다. 작업자를 늘리면 DB 쪽 잠금으로.
COLLECTING = threading.Lock()   # POST /api/events/collect와 자동 수집(kecho.refresh)이 함께 쓴다
TYPE_OF = {(v[0] or t): t for t, v in TYPES.items()}   # 이슈 category → 사건 연구 유형 id (geo 유형은 일별 지수라 category None)


def item(r):
    """issues.events 행 → API 항목: fetched를 빼고 사건 연구 유형 type을 붙인다."""
    return dict({k: v for k, v in r.items() if k != "fetched"}, type=TYPE_OF.get(r["category"]))


def read_events(con, **kw):
    """issues.events(con, **kw). event 테이블이 아직 없으면(수집 전) 빈 목록."""
    try:
        return issues.events(con, **kw)
    except sqlite3.OperationalError:
        if con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'event'").fetchone():
            raise
        return []


@asynccontextmanager
async def lifespan(app):
    stop = refresh.start(COLLECTING)
    yield
    if stop:
        stop.set()


app = FastAPI(title="K-Echo API", lifespan=lifespan)


def artifact(version: str | None = Query(None, pattern=VERSION)):
    """version의 아티팩트 dict. version이 없으면 포인터 current의 것."""
    folder = models_dir()
    if version is None:
        try:
            with open(os.path.join(folder, "current"), encoding="utf-8") as f:
                version = f.read().strip()
        except FileNotFoundError:
            raise HTTPException(503, "모델 포인터 %s가 없다. cd backend && .venv/bin/python -m kecho.model 을 먼저 실행하라"
                                % os.path.join(folder, "current"))
        if not re.fullmatch(VERSION, version):
            raise HTTPException(503, "모델 포인터 내용이 version 형식이 아니다(%r). python -m kecho.model 을 다시 실행하라" % version)
    try:
        with open(os.path.join(folder, version + ".json"), encoding="utf-8") as f:
            art = json.load(f)
    except FileNotFoundError:
        raise HTTPException(404, "모델 version %s가 없다" % version)
    if art.get("schema") != ARTIFACT_SCHEMA:
        raise HTTPException(404, "지원하지 않는 아티팩트 형식이다(version %s, schema %r; 지원 %d). python -m kecho.model 로 다시 만든다"
                            % (version, art.get("schema"), ARTIFACT_SCHEMA))
    return art


def connect(write=False):
    """DB를 연다(요청마다). 기본은 읽기 전용, write=True(상태 변경 엔드포인트만)는 읽기·쓰기. 둘 다 없는 파일을 만들지 않는다."""
    path = os.environ.get("KECHO_DB") or os.path.join(ROOT, "data", "kecho.sqlite")
    return sqlite3.connect("file:%s?mode=%s" % (path, "rw" if write else "ro"), uri=True)


@app.get("/api/meta")
def meta(art: dict = Depends(artifact)):
    """모델 요약·가정·식별 정보와 카탈로그 시리즈별 최신 관측과 그 직전 관측(prev_period, prev_value)."""
    keys = ("version", "schema", "data_asof", "sample", "n_obs", "lag_order", "stable", "warnings", "variables",
            "imputed", "periods", "spec", "assumptions", "identification")
    out = {k: art[k] for k in keys}
    out["variables"] = {v: dict(x, label=LABELS[v]) for v, x in art["variables"].items()}
    out["with_crisis"] = {"identification": art["with_crisis"]["identification"]}
    out["pre2020"] = {k: x for k, x in art["pre2020"].items() if not k.startswith("irf")}
    out["event_study"] = {k: x for k, x in art["event_study"].items() if not k.startswith("irf")}  # 설명만, 숫자 결과 빼고
    series = {}
    with closing(connect()) as con:
        for s in SERIES:
            obs = asof(con, s)
            periods = sorted(obs)[-2:]
            last = periods[-1] if periods else None
            prev = periods[0] if len(periods) == 2 else None
            vintage = con.execute("SELECT MAX(vintage) FROM observation WHERE series_id = ?", (s,)).fetchone()[0]
            series[s] = {"label": LABELS[s], "unit": UNITS[s], "n_obs": len(obs), "last_period": last,
                         "last_value": obs.get(last), "prev_period": prev, "prev_value": obs.get(prev),
                         "vintage": vintage, "source": SERIES[s][0]}
    out["series"] = series
    return out


def month_of(p):
    """분기 기간 'YYYY-Qn'은 그 분기의 마지막 달 'YYYY-MM', 그 밖은 그대로(start와 길이를 맞춰 비교하려고)."""
    return "%s-%02d" % (p[:4], 3 * int(p[6])) if "Q" in p else p


@app.get("/api/series/{series_id}", dependencies=[Depends(artifact)])
def series(series_id: str, start: str = Query("2000-01", pattern=r"^\d{4}-\d{2}(-\d{2})?$")):
    """최신 vintage 원자료(변환 전) start('YYYY-MM' 또는 'YYYY-MM-DD') 이후. start는 기간 길이까지만 비교한다:
    월간 시리즈에 일 단위 start를 주면 그 달부터, 분기 시리즈는 분기의 마지막 달이 start 이후인 분기부터. version은 다른 엔드포인트와 같은 규칙으로 확인만 한다."""
    if series_id not in SERIES:
        raise HTTPException(404, "시리즈 %s가 없다" % series_id)
    with closing(connect()) as con:
        obs = asof(con, series_id)
    return {"id": series_id, "label": LABELS[series_id], "unit": UNITS[series_id], "transform": SERIES[series_id][2],
            "start": start, "observations": [{"period": p, "value": v} for p, v in obs.items() if month_of(p) >= start[:len(month_of(p))]]}


RECENT = {"D": 260, "M": 120, "Q": 40}   # /api/indicators의 recent: 주기별 마지막 관측 수


def indicator(con, group, sid):
    """INDICATORS의 지표 한 건(/api/indicators의 항목). 파생(events.DERIVED)은 원료에서 계산하고 단위는 %p, 출처·주기는 첫 원료의 것.
    first_seen = 그 시리즈의 가장 이른 vintage(파생은 원료들 가운데 가장 늦은 값). DB에 없으면 start·end·first_seen null, n 0, recent []."""
    if sid in DERIVED:
        label, transform, calc, parts = DERIVED[sid]
        obs, unit = calc(*(asof(con, p) for p in parts)), "%p"
    else:
        label, transform, parts, unit = LABELS[sid], SERIES[sid][2], (sid,), UNITS[sid]
        obs = asof(con, sid)
    seen = [con.execute("SELECT MIN(vintage) FROM observation WHERE series_id = ?", (p,)).fetchone()[0] for p in parts]
    source, code = SERIES[parts[0]][:2]
    freq = code.split("/")[1]   # ponytail: ECOS 코드('통계표/주기/…')만 읽는다. INDICATORS에 FRED 시리즈가 들어오면 주기 규칙을 더한다
    items = sorted(obs.items())
    return {"id": sid, "group": group, "label": label, "unit": unit, "transform": transform, "freq": freq, "source": source,
            "start": items[0][0] if items else None, "end": items[-1][0] if items else None, "n": len(items),
            "first_seen": None if None in seen else max(seen), "release": RELEASE.get(sid),
            "recent": [[p, v] for p, v in items[-RECENT[freq]:]]}


@app.get("/api/indicators", dependencies=[Depends(artifact)])
def indicators():
    """경제주체별 대표 지표(series.INDICATORS) 분류 순서대로: 최신 vintage 원자료의 첫·끝 기간·관측 수, 이 DB가 처음 수집한 날(first_seen),
    공표 시점 문구(release, 없으면 null), 끝에서 일 260·월 120·분기 40개(변환 전). 아직 수집 전인 지표도 수록한다(n 0).
    groups는 events.groups(). version은 다른 엔드포인트와 같은 규칙으로 확인만 한다."""
    with closing(connect()) as con:
        return {"groups": groups(), "indicators": [indicator(con, g, s) for g, ids in INDICATORS.items() for s in ids]}


@app.get("/api/simulate")
def simulate_(shock_bp: float = Query(ge=-100, le=100), art: dict = Depends(artifact)):
    """충격 shock_bp(bp, −100~100)의 반응·구간·기준 전망·시나리오, 비교 블록, 일별 사건 연구. NaN·inf는 범위 검사에서 422."""
    return simulate(art, shock_bp)


@app.get("/api/validation")
def validation(art: dict = Depends(artifact)):
    """기준 전망의 표본 외 평가(아티팩트 validation 블록 그대로)."""
    return art["validation"]


@app.get("/api/event-studies")
def event_studies(art: dict = Depends(artifact)):
    """유형별 일별 사건 연구(아티팩트 event_studies 블록 그대로). 사건 계열이 없는 유형은 available false와 reason."""
    return art["event_studies"]


@app.get("/api/monthly-lp")
def monthly_lp(art: dict = Depends(artifact)):
    """월간 국소투영(아티팩트 monthly_lp 블록 그대로). 시리즈가 없는 유형은 available false와 reason."""
    return art["monthly_lp"]


@app.get("/api/echo/meta")
def echo_meta(art: dict = Depends(artifact)):
    """유사 사건 검색의 설명·사건 목록(날짜와 크기)·지금의 국면·표본 외 검증(echo 블록에서 사건별 기록을 뺀 것)."""
    return echo.meta(art["echo"])


@app.get("/api/echo")
def echo_search(type: str = Query(pattern="^[a-z_]+$"), date: str = Query(pattern=r"^(now|\d{4}-\d{2}-\d{2})$"),
                size: float | None = Query(None, ge=-1000, le=1000), k: int = Query(echo.K),
                criterion: Literal["both", "text"] = Query("both"), art: dict = Depends(artifact)):
    """유형 type의 사건 date(YYYY-MM-DD) 또는 지금(now)과 유사한 과거 사건 k개와 그 후의 기록(echo.search). size는 now일 때만(없으면
    국면만으로 찾는다; 크기가 없는 유형은 무시). criterion = both(수치: 크기·국면, 기본) 또는 text(텍스트: 공식 발표문의 임베딩 기반 유사 사건).
    없는 유형이나 사건이 아닌 날짜, 텍스트가 없는 사건(text)은 404, size를 날짜와 함께 주거나 k가 5·10·20이 아니거나 date=now에 text면 422.
    응답에 big(kecho.big.view: 임계값, 큰 폭 변동 수, 검증을 통과한 조합의 확률)이 붙는다. 아티팩트에 big이 없으면 null."""
    if k not in echo.KS:
        raise HTTPException(422, "k는 %s 가운데 하나여야 한다" % ", ".join(map(str, echo.KS)))
    if size is not None and date != "now":
        raise HTTPException(422, "size는 date=now일 때만 쓴다")
    try:
        res = echo.search(art["echo"], type, date, size, k, criterion, gap_days=0 if date == "now" else echo.GAP["daily"])   # 과거 사건: 유사 사건의 20영업일 기록이 기준 사건 전에 끝나게
    except LookupError as e:   # 없는 유형(KeyError)과 사건이 아닌 날짜, 텍스트가 없는 사건
        raise HTTPException(404, e.args[0])
    except ValueError as e:   # date=now에 criterion=text
        raise HTTPException(422, e.args[0])
    res["big"] = big.view(art["echo"], res)   # 큰 폭 변동(7단계). 아티팩트에 big이 없으면 null
    return res


@app.get("/api/events")
def events(kind: str | None = Query(None, pattern="^(%s)$" % "|".join(issues.EVENT_KINDS)),
           category: str | None = Query(None, pattern="^(%s)$" % "|".join(issues.CATEGORIES)),
           since: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
           limit: int = Query(300, ge=1, le=1000),
           status: str | None = Query(None, pattern="^(%s)$" % "|".join(issues.STATUSES))):
    """수집한 공식 발표 이슈(kecho.issues) 최신순, since(그날 00:00 UTC) 이후 게재분만. 모델 version과 무관.
    이슈마다 analysis: 규칙 기반 분석(kecho.news) 또는 null(분석 전),
    type: category에 맞는 사건 연구 유형 id 또는 null. event 테이블이 아직 없으면(수집 전) 빈 목록.
    collected: 출처별 마지막 성공 수집 시각(kecho.issues.collected)과 auto(자동 수집 상태, kecho.refresh). 필터와 무관."""
    with closing(connect()) as con:
        try:
            rows = read_events(con, category=category, kind=kind, since=since, limit=limit, status=status)  # 인자 검사가 조회보다 먼저
        except ValueError as e:  # 형식은 맞지만 없는 날짜(2026-02-30)
            raise HTTPException(422, str(e))
        collected = dict(issues.collected(con), auto=refresh.status())
    return {"events": [item(r) for r in rows], "collected": collected, "labels": issues.LABELS}


@app.get("/api/events/{id}")
def event(id: str = Path(pattern=EVENT_ID)):
    """이슈 한 건: {"event": /api/events 항목과 같은 모양, "labels"}. 없거나 수집을 멈춘 출처의 행이면 404.
    GET /api/events/collect도 이 함수로 와서 id 형식 검사에 걸려 422다(POST /api/events/collect는 그대로)."""
    with closing(connect()) as con:
        rows = read_events(con, id=id)
    if not rows:
        raise HTTPException(404, "이슈 %s가 없다" % id)
    return {"event": item(rows[0]), "labels": issues.LABELS}


@app.get("/api/calendar")
def calendar():
    """앞으로의 통화정책 회의 일정(kecho/schedule.csv, 손 관리) 전부를 날짜순으로. 지난 일정을 거르는 일은 화면이 한다.
    at: 시각이 있을 때만 UTC ISO. 모델 version과 무관. 파일이 틀렸으면 500(어느 줄이 왜 틀렸는지 로그에)."""
    return {"events": schedule.load(), "labels": {"institution": {k: v[0] for k, v in schedule.INSTITUTIONS.items()},
                                  "source_note": {k: issues.LABELS["source_note"][k] for k in schedule.INSTITUTIONS}}, "notice": schedule.NOTICE}


class StatusBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal[issues.STATUSES]


def json_body(request: Request):
    """본문이 application/json이 아니면 415. 폼·text/plain·형식 없는 본문은 다른 페이지가 사전 요청 없이 보낼 수 있다."""
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "본문은 application/json이어야 한다")


@app.post("/api/events/{id}/status", dependencies=[Depends(json_body)])
def event_status(body: StatusBody, id: str = Path(pattern=EVENT_ID)):
    """검토 결과(auto | approved | rejected)를 event.status에 쓴다. API의 유일한 쓰기 경로."""
    with closing(connect(write=True)) as con:
        try:
            issues.set_status(con, id, body.status)
        except KeyError:
            raise HTTPException(404, "이슈 %s가 없다" % id)
    return {"id": id, "status": body.status}


class CollectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")   # 본문은 {}


@app.post("/api/events/collect", dependencies=[Depends(json_body)])
def collect(body: CollectBody):
    """공식 출처에서 이슈를 1번 수집해 저장한다(python -m kecho.issues와 같다, 추가만). 출처마다 결과, 하나라도 실패하면
    ok false(상태 코드는 200, 실패는 출처별 error). 수집이 이미 진행 중이면 409. 출처가 느리면 수십 초 걸릴 수 있다."""
    if not COLLECTING.acquire(blocking=False):
        raise HTTPException(409, "이슈 수집이 이미 진행 중이다. 끝난 뒤 다시 요청하라")
    try:
        with closing(connect(write=True)) as con:
            sources = issues.collect_once(con, issues.fetch)   # 호출 때 찾는다: 시험에서 대역으로 바꾼다
    finally:
        COLLECTING.release()
    return {"ok": all(r["error"] is None for r in sources), "sources": sources}
