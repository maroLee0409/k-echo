"""공식 출처(연준·ECB·일본은행·한국은행 RSS, 미 연방관보 API)의 날짜 있는 제목·링크 → SQLite event (추가 전용). DESIGN.md §9 단계 2 "이슈 수집과 타임라인".
뉴스 기사는 내려받지 않는다(GDELT 수집은 뺐다. DB에 남은 gdelt 행은 지우지 않고 RETIRED로 응답에서 뺀다).

실행: cd backend && .venv/bin/python -B -m kecho.issues
DB: 환경변수 KECHO_DB, 없으면 <저장소>/data/kecho.sqlite
제목과 링크만 저장한다. 기사 본문은 내려받지도 저장하지도 않는다. RSS description은 메모리에서 분석(kecho.news)에만 쓰고 버린다.
분석 결과는 event_analysis(이슈마다 1행)에. 수집할 때마다 분석이 없는 기존 행도 채운다(analyse_missing, 제목만).
지도 위치: 중앙은행은 늘 출처 소재지, 연방관보(TARGETED)는 제목에 나온 미국 아닌 나라가 정확히 하나일 때 그 나라(없거나 둘 이상이면 미국).
수집할 때마다 옛 규칙으로 저장된 행도 고친다(fix_places).
실행할 때마다 출처별 결과를 event_run에 남긴다(collected: 출처별 마지막 성공 수집 시각). API의 POST /api/events/collect와
API 안의 자동 수집(kecho.refresh)도 같은 일.
"""
import datetime
import email.utils
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from kecho import news

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 결정(decision) 규칙: 제목에 대한 정규식(대소문자 무시). 맞으면 decision, 아니면 other. 애매하면 넣지 않는다.
# fedreg는 "하위유형: 제목"(예: "Proclamation: Adjusting Imports of ...")에 맞춘다.
DECISION = {
    "fed": r"^Federal Reserve issues FOMC statement$",       # 회의 결정문. 의사록·경제전망·일정 제외
    "ecb": r"^Monetary policy decisions$",                    # 연설·인터뷰·기타 보도자료 제외
    "boj": r"^Statement on Monetary Policy$",                 # 의견 요지·의사록·통계 제외
    "bok": r"^(통화정책방향|Monetary Policy Decision)\s*(\(|$)",  # "통화정책방향(2026.10.22)". 의사록·기자간담회 제외
    "fedreg": r"^(Proclamation|Executive Order): .*\b(tariffs?|duty|duties|import surcharge|adjust(ing)? imports)\b",
}
# 결정 규칙에 맞아도 decision에서 빼는 규칙(같은 텍스트, 대소문자 무시). 출처별로 여기 한 곳에만 둔다.
# fedreg: 특혜 관세 프로그램(GSP·AGOA·카리브 연안)의 정기 조정, 무역협정 이행 포고문("To Implement ...",
# "... Agreement Implementation Act"), 관세율표 품목 분류 정비("To Modify the Harmonized Tariff Schedule").
# 제목에 "Duty-Free"가 있어도 de minimis 면세 중단·긴급 면세 수입 같은 재량 조치는 그대로 decision이다.
NOT_DECISION = {
    "fedreg": r"Generalized System of Preferences|African Growth and Opportunity Act|Caribbean Basin"
              r"|Agreement Implementation Act|^[^:]*: To Implement\b|^[^:]*: To Modify the Harmonized Tariff Schedule\b",
}

# 이름: (category, country, 위도, 경도, 주소). 좌표는 출처 기관이 있는 도시(지도용 근사).
# 넣지 않은 뉴스(뉴스 기사는 내려받지 않는다): 연합뉴스(RSS는 개인·비상업 용도만, 피드에 "AI 학습 및 활용 금지", 허가 없는 전자적 저장 금지),
# 한국경제(이용약관 제19조: 사전 서면 허가 없는 자동 수집 금지), 정책브리핑(korea.kr: 2026-07-01 RSS 제공 중단,
# 사유 "콘텐츠 저작권 등 권리 보호에 따른 제공방식 변경", https://www.korea.kr/etc/noticeView.do?newsId=132038885).
FEDREG_URL = "https://www.federalregister.gov/api/v1/documents.json"
SOURCES = {
    "fed": ("us_mp", "US", 38.9072, -77.0369, "https://www.federalreserve.gov/feeds/press_monetary.xml"),  # 워싱턴 DC
    "ecb": ("eu_mp", "EU", 50.1109, 8.6821, "https://www.ecb.europa.eu/rss/press.html"),                 # 프랑크푸르트
    "boj": ("jp_mp", "JP", 35.6895, 139.6917, "https://www.boj.or.jp/en/rss/whatsnew.xml"),              # 도쿄
    "bok": ("kr_mp", "KR", 37.5665, 126.9780,                                                           # 서울
            "https://www.bok.or.kr/portal/bbs/P0000559/news.rss?menuNo=200690"),  # 보도자료(통화정책)
    "fedreg": ("trade", "US", 38.9072, -77.0369, FEDREG_URL),
}
RETIRED = {"yna", "gdelt"}   # 더 내려받지 않는 출처(연합뉴스, GDELT 뉴스). DB에 남은 행은 events()가 기본으로 뺀다(include_retired=True면 넣는다)

# 연방관보: 요청 2번(관세를 언급한 대통령 문서, 무역대표부 문서), 각각 최신 100건.
FEDREG_QUERIES = [
    [("conditions[type][]", "PRESDOCU"), ("conditions[term]", "tariff")],
    [("conditions[agencies][]", "trade-representative-office-of-united-states")],
]
FEDREG_COMMON = [("order", "newest"), ("per_page", "100")] + [
    ("fields[]", f) for f in ("title", "html_url", "document_number", "signing_date", "publication_date", "subtype")]
REPUBLISHED = r"^[CR]\d+-"  # 정정(C1-)·재게재(R1-) 문서 번호. 원 문서가 따로 있다. (2005~2010년대 E 접두는 원 문서)

# 화면용 한국어 이름. 공식 출처의 category는 출처가 정한다.
LABELS = {
    "category": {"us_mp": "미국 통화정책", "eu_mp": "유럽 통화정책", "jp_mp": "일본 통화정책", "kr_mp": "한국 통화정책",
                 "energy": "유가·원자재", "trade": "관세·무역", "fx": "환율·외환", "china": "중국 경제",
                 "geo": "지정학·안보", "kr_econ": "국내 경기·물가·고용", "markets": "주식·채권 시장", "general": "기타 경제"},
    "source": {"fed": "미 연준", "ecb": "유럽중앙은행", "boj": "일본은행", "bok": "한국은행", "fedreg": "미 연방관보"},
    # 출처마다 이용 조건 한 문장(2026-11-25에 각 누리집에서 확인. 연방관보는 확인하지 못함)
    "source_note": {
        "fed": "연준 누리집 자료는 공공 영역이라 허락 없이 복제·배포할 수 있고, 출처를 연준으로 밝힌다.",
        "ecb": "ECB 자료는 출처를 ECB로 밝히면 재사용할 수 있다.",
        "boj": "일본은행 누리집 자료는 출처를 밝히면 복제할 수 있다(상업적 이용·이미지 등은 예외).",
        "bok": "한국은행 저작물이다. 공공데이터 목록 밖 정보는 링크로만 쓰고, 그 밖의 이용은 사전 승인을 받으며 출처를 밝힌다.",
        "fedreg": "연방관보에 실린 자료는 누구나 제한 없이 복제·재게재할 수 있다(1 CFR 2.6, 연방관보 누리집의 Copyright 항목).",
    },
    "kind": {"decision": "정책 결정", "other": "기타"},
    "status": {"auto": "자동 분류", "approved": "승인", "rejected": "기각"},
}
CATEGORIES = tuple(LABELS["category"])
EVENT_KINDS = tuple(LABELS["kind"])   # event.kind 전부
STATUSES = tuple(LABELS["status"])
ANALYSIS_KEYS = ("categories", "countries", "direction", "direction_label", "tone", "korea", "importance", "matched")
UA = "Mozilla/5.0 (compatible; feed-reader/1.0)"
TIMEOUT = 30
PAUSE = 1.0   # 같은 사이트에 보내는 요청 사이 최소 간격(초)
_last = {}    # 사이트(host) → 마지막 요청을 마친 시각(time.monotonic)
# ponytail: 표준 라이브러리 XML 파서 + 크기 상한. 외부 엔티티는 풀지 않고 expat 2.4.1 이상은 엔티티 폭증(billion laughs)을
# 막는다(이 환경 2.7.x). 이름이 알려진 출처만 읽는다. 아무 피드나 받게 되면 defusedxml로.
MAX_BYTES = 4 * 1024 * 1024
ATOM = "{http://www.w3.org/2005/Atom}"

SCHEMA = """
CREATE TABLE IF NOT EXISTS event (
  id        TEXT PRIMARY KEY,   -- sha256(source + url) 앞 16자리
  source    TEXT NOT NULL,
  category  TEXT NOT NULL,      -- LABELS["category"]
  kind      TEXT NOT NULL,      -- decision | other
  published TEXT NOT NULL,      -- UTC ISO 8601 (YYYY-MM-DDTHH:MM:SSZ)
  title     TEXT NOT NULL,
  url       TEXT NOT NULL,
  country   TEXT NOT NULL,      -- 지도 위치 나라: 중앙은행은 출처 소재지, fedreg는 제목에 미국 아닌 나라가 정확히 하나일 때만 그 나라(없거나 둘 이상이면 US): KR | US | EU | ...
  lat       REAL NOT NULL,      -- 지도용: 위 나라의 좌표(소재지 또는 나라 수도)
  lon       REAL NOT NULL,
  fetched   TEXT NOT NULL,      -- 처음 본 시각 (UTC)
  status    TEXT NOT NULL DEFAULT 'auto'   -- auto | approved | rejected (set_status, POST /api/events/{id}/status)
)"""

# 출처마다 1행, 수집할 때마다 갱신(record). 조용한 출처도 "확인한 시각"이 남게 event.fetched(처음 본 시각)와 따로 둔다.
RUN_SCHEMA = """
CREATE TABLE IF NOT EXISTS event_run (
  source  TEXT PRIMARY KEY,
  ran     TEXT NOT NULL,      -- 마지막 성공 실행 시각(UTC). 성공한 적이 없으면 마지막 시도 시각
  fetched INTEGER NOT NULL,   -- 그 성공 실행에서 받은 항목 수(성공이면 1 이상). 성공한 적이 없으면 0
  new     INTEGER NOT NULL,   -- 그 성공 실행에서 새로 넣은 수
  error   TEXT                -- 마지막 실행의 오류, 성공했으면 NULL
)"""

# 이슈마다 1행(kecho.news.analyze). event는 추가 전용이라 분석은 따로 둔다. 다시 분석하려면 행을 지우고 수집을 돌린다.
ANALYSIS_SCHEMA = """
CREATE TABLE IF NOT EXISTS event_analysis (
  id       TEXT PRIMARY KEY,   -- event.id
  cluster  TEXT NOT NULL,      -- 자기 id(뉴스 묶음을 쓰던 열. 지금은 쓰지 않는다)
  data     TEXT NOT NULL,      -- analyze 결과 JSON (categories, countries, direction, ..., matched)
  analysed TEXT NOT NULL       -- UTC
)"""

def utc(s):
    """RFC 822, ISO 8601, 날짜만('YYYY-MM-DD') → 'YYYY-MM-DDTHH:MM:SSZ'. 못 읽으면 None.
    시간대가 없으면 UTC로 본다(날짜만이면 그날 00:00 UTC)."""
    s = (s or "").strip()
    try:
        d = email.utils.parsedate_to_datetime(s)
    except ValueError:
        try:
            d = datetime.datetime.fromisoformat(s)
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return d.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def item(title, url, date, subtype="", desc=""):
    """정리한 항목 dict. 제목·링크·날짜 중 하나라도 쓸 수 없으면 None. 링크는 http(s)만.
    desc: RSS 설명(태그를 뺀 한 줄, 최대 500자). 분석에만 쓰고 저장하지 않는다."""
    title = " ".join(html.unescape(title or "").split())  # 이중 이스케이프(&#39; 등)를 푼다
    url = (url or "").strip()
    when = utc(date)
    p = urllib.parse.urlsplit(url)
    # 값이 빈 쿼리로 끝나는 링크(EIA의 'detail.php?id=')는 아직 없는 글이다.
    if not title or not when or p.scheme not in ("http", "https") or not p.netloc or url.endswith("="):
        return None
    desc = " ".join(re.sub(r"<[^>]+>", " ", html.unescape(desc or "")).split())[:500]
    return {"title": title, "url": url, "published": when, "subtype": subtype, "desc": desc}


def keep(raw):
    """(항목 또는 None 목록) → ([항목], 건너뛴 수)."""
    items = [x for x in raw if x]
    return items, len(raw) - len(items)


def parse_feed(data):
    """RSS 2.0·Atom 바이트 → ([항목], 건너뛴 수)."""
    root = ET.fromstring(data)
    raw = [item(i.findtext("title"), i.findtext("link"), i.findtext("pubDate"), desc=i.findtext("description"))
           for i in root.iter("item")]
    for e in root.iter(ATOM + "entry"):
        link = next((a.get("href") for a in e.findall(ATOM + "link") if a.get("rel", "alternate") == "alternate"), None)
        raw.append(item(e.findtext(ATOM + "title"), link, e.findtext(ATOM + "published") or e.findtext(ATOM + "updated"),
                        desc=e.findtext(ATOM + "summary")))
    return keep(raw)


def parse_fedreg(data):
    """연방관보 documents.json 바이트 → ([항목], 건너뛴 수). 날짜는 서명일(signing_date, 대통령 문서), 없으면
    관보 게재일(publication_date, 서명 3~8일 뒤). 정정·재게재 문서(REPUBLISHED)는 건너뛴다: 같은 조치가 두 번 들어가지 않게."""
    return keep([None if re.match(REPUBLISHED, r.get("document_number") or "") else
                 item(r.get("title"), r.get("html_url"), r.get("signing_date") or r.get("publication_date"),
                      r.get("subtype") or "")
                 for r in json.loads(data)["results"]])


def classify(source, it):
    """DECISION 규칙에 맞고 NOT_DECISION 규칙에 맞지 않으면 'decision', 아니면 'other'."""
    text = "%s: %s" % (it["subtype"], it["title"]) if source == "fedreg" else it["title"]
    hit = [bool(rule and re.search(rule, text, re.I)) for rule in (DECISION[source], NOT_DECISION.get(source))]
    return "decision" if hit == [True, False] else "other"


def fetch(url):
    """GET 1번, 재시도 없음. 상한(MAX_BYTES)을 넘는 응답은 예외.
    같은 사이트에는 PAUSE초 간격을 둔다."""
    host = urllib.parse.urlsplit(url).netloc
    wait = _last.get(host, -PAUSE) + PAUSE - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = r.read(MAX_BYTES + 1)
    finally:
        _last[host] = time.monotonic()
    if len(data) > MAX_BYTES:
        raise ValueError("응답이 %d바이트를 넘는다" % MAX_BYTES)
    return data


def collect(source, get=fetch):
    """출처 하나 → ([항목], 건너뛴 수). 요청 하나라도 실패하면 그 출처 전체가 실패다(다음 실행이 따라잡는다)."""
    url = SOURCES[source][4]
    if source != "fedreg":
        return parse_feed(get(url))
    items, skipped = [], 0
    for q in FEDREG_QUERIES:
        a, b = parse_fedreg(get(FEDREG_URL + "?" + urllib.parse.urlencode(q + FEDREG_COMMON)))
        items, skipped = items + a, skipped + b
    return items, skipped


def event_id(source, url):
    return hashlib.sha256((source + url).encode()).hexdigest()[:16]


def analysis(source, it, kind):
    """항목 하나의 kecho.news 분석. 출처의 category를 사전 점수로 더한다."""
    return news.analyze(it["title"], it.get("desc", ""), SOURCES[source][0], kind)


# 지도 위치를 제목이 가리키는 상대국(하나일 때만)에 두는 공식 출처. 연방관보는 발표 주체가 늘 미국이라 소재지는 정보가 없다.
# 나머지 공식 출처(중앙은행)는 늘 출처 소재지.
TARGETED = {"fedreg"}


def place(source, countries):
    """지도 위치 (나라, 위도, 경도). 중앙은행은 늘 그 소재지(제목이 다른 나라를 말해도 그 나라는
    분석의 countries에 남는다). TARGETED(연방관보)는 제목에 나온 소재지 아닌 나라가 정확히 하나일 때만 그 나라의
    수도 좌표(둘 이상이면 어느 한 나라의 이슈가 아니다). 없거나 둘 이상이면 소재지."""
    _, home, lat, lon, _ = SOURCES[source]
    others = [c for c in countries if c != home]
    c = others[0] if source in TARGETED and len(others) == 1 else home
    return (home, lat, lon) if c == home else (c,) + news.GAZETTEER[c][:2]


def fix_places(con):
    """저장된 공식 출처 행의 지도 위치를 지금 규칙(place)의 위치로 맞춘다: 중앙은행은 소재지, TARGETED는 저장된 분석
    (event_analysis)의 countries로 계산한 나라. 분석이 없거나 읽을 수 없는(깨진 JSON, countries 없음, 사전에 없는 나라) TARGETED 행,
    SOURCES에 없는 출처(RETIRED: yna, gdelt)의 행은 그대로.
    여러 번 돌려도 같은 결과, 트랜잭션 하나. → 고친 행 수."""
    con.execute(ANALYSIS_SCHEMA)
    rows = con.execute("SELECT e.id, e.source, e.country, e.lat, e.lon, a.data FROM event e"
                       " LEFT JOIN event_analysis a ON a.id = e.id WHERE e.source IN (%s)"
                       % ",".join("?" * len(SOURCES)), list(SOURCES)).fetchall()
    moved = []
    for id_, source, *now, data in rows:
        if source in TARGETED and data is None:
            continue
        try:
            p = place(source, json.loads(data)["countries"] if source in TARGETED else [])
        except (ValueError, KeyError, TypeError):   # 분석 JSON이 깨졌거나 countries가 없거나 사전에 없는 나라: 그 행만 건너뛴다
            continue
        if list(p) != now:
            moved.append(p + (id_,))
    with con:
        con.executemany("UPDATE event SET country = ?, lat = ?, lon = ? WHERE id = ?", moved)
    return len(moved)


def save_analysis(con, rows, analysed):
    """rows [(id, source, published, title, 분석)]를 event_analysis에 넣는다. 이미 있는 id는 그대로 둔다
    (트랜잭션은 호출한 쪽). cluster 열에는 자기 id를 넣는다(군집은 쓰지 않는다)."""
    con.execute(ANALYSIS_SCHEMA)
    rows = list({r[0]: r for r in rows}.values())
    con.executemany("INSERT INTO event_analysis VALUES (?, ?, ?, ?) ON CONFLICT(id) DO NOTHING",
                    [(i, i, json.dumps(a, ensure_ascii=False), analysed) for i, _, _, _, a in rows])


def store(con, source, items, fetched):
    """새 항목만 넣고 넣은 수를 돌려준다. 이미 있는 id는 그대로 둔다(제목·fetched·status 보존).
    분석(event_analysis)이 없는 항목은 분석해 넣는다. 지도 위치는 place가 정한다."""
    con.execute(ANALYSIS_SCHEMA)
    ids = [event_id(source, it["url"]) for it in items]
    have = {r[0] for r in con.execute("SELECT id FROM event_analysis WHERE id IN (%s)" % ",".join("?" * len(ids)), ids)
            } if ids else set()
    rows, notes = [], []
    for id_, it in zip(ids, items):
        if id_ in have:   # 이미 넣고 분석한 항목: INSERT는 어차피 무시된다
            continue
        kind = classify(source, it)
        a = analysis(source, it, kind)
        rows.append((id_, source, SOURCES[source][0], kind, it["published"], it["title"],
                     it["url"]) + place(source, a["countries"]) + (fetched,))
        notes.append((id_, source, it["published"], it["title"], a))
    with con:
        n = con.executemany(
            "INSERT INTO event (id, source, category, kind, published, title, url, country, lat, lon, fetched)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING", rows).rowcount
        save_analysis(con, notes, fetched)
    return n


def analyse_missing(con):
    """분석이 없는 event 행을 게재 순서대로 분석해 넣는다(제목만: RSS 설명은 저장하지 않으니). SOURCES에 없는 출처(RETIRED)의
    행은 건너뛴다. → 분석한 행 수. event 열은 건드리지 않는다(지도 위치는 fix_places)."""
    con.execute(ANALYSIS_SCHEMA)
    rows = con.execute("SELECT id, source, kind, published, title FROM event e WHERE NOT EXISTS"
                       " (SELECT 1 FROM event_analysis a WHERE a.id = e.id) AND source IN (%s) ORDER BY published, id"
                       % ",".join("?" * len(SOURCES)), list(SOURCES)).fetchall()
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    notes = [(id_, source, published, title, analysis(source, {"title": title}, kind))
             for id_, source, kind, published, title in rows]
    with con:
        save_analysis(con, notes, now)
    return len(notes)


def has(con, table):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


def events(con, category=None, kind=None, since=None, limit=300, status=None, include_retired=False, id=None):
    """event 행을 최신순 dict 목록으로. since(날짜 또는 ISO 시각) 이후 게재분만, 최대 limit개. id를 주면 그 행만(없으면 빈 목록).
    RETIRED 출처의 행은 include_retired=True일 때만.
    analysis: kecho.news 분석 dict(ANALYSIS_KEYS만: 옛 분석 JSON에 남은 다른 키는 내보내지 않는다), 아직 없으면 None."""
    if category is not None and category not in CATEGORIES:
        raise ValueError("알 수 없는 category: %r" % (category,))
    if kind is not None and kind not in EVENT_KINDS:
        raise ValueError("알 수 없는 kind: %r" % (kind,))
    if status is not None and status not in STATUSES:
        raise ValueError("알 수 없는 status: %r" % (status,))
    if type(limit) is not int or limit < 1:
        raise ValueError("limit은 1 이상의 정수: %r" % (limit,))
    where, args = [], []
    for col, val in (("category", category), ("kind", kind), ("status", status), ("id", id)):
        if val is not None:
            where.append("e." + col + " = ?")
            args.append(val)
    if since is not None:
        t = utc(since) if isinstance(since, str) else None
        if t is None:
            raise ValueError("since를 날짜로 읽을 수 없다: %r" % (since,))
        where.append("e.published >= ?")
        args.append(t)
    if not include_retired:
        where.append("e.source NOT IN (%s)" % ",".join("?" * len(RETIRED)))
        args += sorted(RETIRED)
    analysed = has(con, "event_analysis")
    extra = ["a.data" if analysed else "NULL"]
    cur = con.execute("SELECT e.*, " + ", ".join(extra) + " FROM event e"
                      + (" LEFT JOIN event_analysis a ON a.id = e.id" if analysed else "")
                      + (" WHERE " + " AND ".join(where) if where else "")
                      + " ORDER BY e.published DESC, e.id LIMIT ?", args + [limit])
    k = len(cur.description) - len(extra)
    cols = [c[0] for c in cur.description][:k]
    return [dict(zip(cols, r[:k]),
                 analysis={k: v for k, v in json.loads(r[-1]).items() if k in ANALYSIS_KEYS} if r[-1] is not None else None)
            for r in cur]


def set_status(con, id, status):
    """검토 결과를 event.status에 쓴다(커밋까지). status가 STATUSES 밖이면 ValueError, 없는 id(수집을 멈춘 출처 RETIRED의
    행 포함: 응답에서 숨긴 행이라 없는 것으로 본다)면 KeyError."""
    if status not in STATUSES:
        raise ValueError("알 수 없는 status: %r" % (status,))
    with con:
        if con.execute("UPDATE event SET status = ? WHERE id = ? AND source NOT IN (%s)" % ",".join("?" * len(RETIRED)),
                       [status, id] + sorted(RETIRED)).rowcount != 1:
            raise KeyError(id)


def record(con, r, ran):
    """수집 결과 r(collect_once의 dict 하나)을 event_run에 쓴다. 성공이면 행 전체를 바꾸고, 실패면 error만 바꿔
    마지막 성공의 ran·fetched·new를 남긴다. 성공한 적이 없는 출처는 fetched 0, ran은 마지막 시도 시각."""
    with con:
        if r["error"] is None:   # 성공은 항목이 1개 이상이다(0개면 collect_once가 예외로 실패 처리)
            con.execute("INSERT OR REPLACE INTO event_run VALUES (?, ?, ?, ?, NULL)", (r["source"], ran, r["fetched"], r["new"]))
        else:
            con.execute("INSERT INTO event_run VALUES (?, ?, 0, 0, ?) ON CONFLICT(source) DO UPDATE SET error = excluded.error,"
                        " ran = CASE WHEN fetched = 0 THEN excluded.ran ELSE ran END", (r["source"], ran, r["error"]))


def collected(con):
    """출처별 마지막 성공 수집 시각(event_run에서 fetched > 0: 성공한 실행은 항목이 1개 이상이다).
    → {"latest": 그중 가장 늦은 시각 또는 None, "by_source": {출처: 시각}}. event_run 테이블이 없으면 비어 있다."""
    by = {}
    if has(con, "event_run"):
        by = dict(con.execute("SELECT source, ran FROM event_run WHERE fetched > 0").fetchall())
    by = {s: by[s] for s in SOURCES if s in by}   # SOURCES 순서, 빠진 출처의 옛 행은 버린다
    return {"latest": max(by.values(), default=None), "by_source": by}


def collect_once(con, get=fetch):
    """분석이 없는 기존 행을 채우고(analyse_missing), 공식 출처 행의 지도 위치를 지금 규칙으로 맞추고(fix_places) 모든 출처를 1번씩 내려받아 저장하고 event_run에 기록.
    → 출처마다 {source, fetched, new, decisions, skipped, latest, error} 목록. 실패한 출처는 수가 0, latest None,
    error는 "예외 이름: 메시지"(주소의 쿼리는 뺀다)."""
    con.execute(SCHEMA)
    con.execute(RUN_SCHEMA)
    analyse_missing(con)   # 분석 전에 넣은 행(제목만). 새 항목은 store가 설명까지 써서 분석한다
    fix_places(con)        # 지금 규칙과 다른 위치에 있는 공식 출처 행을 고친다
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for source in SOURCES:
        r = {"source": source, "fetched": 0, "new": 0, "decisions": 0, "skipped": 0, "latest": None, "error": None}
        try:
            items, skipped = collect(source, get)
            if not items:
                raise ValueError("항목 0개 (건너뜀 %d)" % skipped)
            r.update(new=store(con, source, items, now), fetched=len(items), skipped=skipped,
                     decisions=sum(classify(source, it) == "decision" for it in items),
                     latest=max((it["published"] for it in items), default=None))
        except Exception as e:
            msg = re.sub(r"(https?://[^\s?]+)\?\S*", r"\1", " ".join(str(e).split()))  # 주소의 쿼리는 뺀다
            r["error"] = "%s: %s" % (type(e).__name__, msg[:200])
        record(con, r, now)
        out.append(r)
    return out


def run(con, get=fetch):
    """collect_once 후 출처마다 한 줄 출력. 하나라도 실패하면 1, 아니면 0."""
    results = collect_once(con, get)
    for r in results:
        if r["error"]:
            print("%-6s 실패: %s" % (r["source"], r["error"]))
        else:
            print("%-6s 수집 %3d  신규 %3d  결정 %2d  건너뜀 %d  최신 %s"
                  % (r["source"], r["fetched"], r["new"], r["decisions"], r["skipped"], r["latest"]))
    return 0 if all(r["error"] is None for r in results) else 1


def main():
    path = os.environ.get("KECHO_DB") or os.path.join(ROOT, "data", "kecho.sqlite")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = sqlite3.connect(path)
    try:
        return run(con)
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
