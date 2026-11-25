"""공식 출처의 날짜 있는 제목·링크 → SQLite event (추가 전용). DESIGN.md §9 단계 2 "이슈 수집과 타임라인".

실행: cd backend && .venv/bin/python -B -m kedt.issues
DB: 환경변수 KEDT_DB, 없으면 <저장소>/data/kedt.sqlite
제목과 링크만 저장한다. 기사 본문은 받지도 저장하지도 않는다(RSS description은 읽지 않고 버린다).
실행할 때마다 출처별 결과를 event_run에 남긴다(collected: 출처별 마지막 성공 수집 시각). API의 POST /api/events/collect도 같은 일.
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
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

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
FEDREG_URL = "https://www.federalregister.gov/api/v1/documents.json"
SOURCES = {
    "fed": ("us_mp", "US", 38.9072, -77.0369, "https://www.federalreserve.gov/feeds/press_monetary.xml"),  # 워싱턴 DC
    "ecb": ("eu_mp", "EU", 50.1109, 8.6821, "https://www.ecb.europa.eu/rss/press.html"),                 # 프랑크푸르트
    "boj": ("jp_mp", "JP", 35.6895, 139.6917, "https://www.boj.or.jp/en/rss/whatsnew.xml"),              # 도쿄
    "bok": ("kr_mp", "KR", 37.5665, 126.9780,                                                           # 서울
            "https://www.bok.or.kr/portal/bbs/P0000559/news.rss?menuNo=200690"),  # 보도자료(통화정책)
    "fedreg": ("trade", "US", 38.9072, -77.0369, FEDREG_URL),
}
# 연방관보: 요청 2번(관세를 언급한 대통령 문서, 무역대표부 문서), 각각 최신 100건.
FEDREG_QUERIES = [
    [("conditions[type][]", "PRESDOCU"), ("conditions[term]", "tariff")],
    [("conditions[agencies][]", "trade-representative-office-of-united-states")],
]
FEDREG_COMMON = [("order", "newest"), ("per_page", "100")] + [
    ("fields[]", f) for f in ("title", "html_url", "document_number", "signing_date", "publication_date", "subtype")]
REPUBLISHED = r"^[CR]\d+-"  # 정정(C1-)·재게재(R1-) 문서 번호. 원 문서가 따로 있다. (2005~2010년대 E 접두는 원 문서)

# 화면용 한국어 이름. category의 energy는 아직 출처가 없다(시장 기반 유가 사건이 나중에 쓴다).
LABELS = {
    "category": {"us_mp": "미국 통화정책", "eu_mp": "유럽 통화정책", "jp_mp": "일본 통화정책", "kr_mp": "한국 통화정책",
                 "energy": "유가·원자재", "trade": "관세·무역"},
    "source": {"fed": "미 연준", "ecb": "유럽중앙은행", "boj": "일본은행", "bok": "한국은행", "fedreg": "미 연방관보"},
    "kind": {"decision": "정책 결정", "other": "기타"},
    "status": {"auto": "자동 분류", "approved": "승인", "rejected": "기각"},
}
CATEGORIES = tuple(LABELS["category"])
KINDS = tuple(LABELS["kind"])
STATUSES = tuple(LABELS["status"])
NOTE_KEYS = ("model", "title_ko", "category", "kind", "relevance", "reason")  # event_note(kedt.annotate)에서 돌려줄 열
UA = "Mozilla/5.0 (compatible; feed-reader/1.0)"
TIMEOUT = 30
# ponytail: 표준 라이브러리 XML 파서로 공식 출처만 읽으니 크기 상한만 둔다. 공식이 아닌 출처를 더하면 defusedxml로.
MAX_BYTES = 4 * 1024 * 1024
ATOM = "{http://www.w3.org/2005/Atom}"

SCHEMA = """
CREATE TABLE IF NOT EXISTS event (
  id        TEXT PRIMARY KEY,   -- sha256(source + url) 앞 16자리
  source    TEXT NOT NULL,
  category  TEXT NOT NULL,      -- us_mp | eu_mp | jp_mp | kr_mp | energy | trade
  kind      TEXT NOT NULL,      -- decision | other
  published TEXT NOT NULL,      -- UTC ISO 8601 (YYYY-MM-DDTHH:MM:SSZ)
  title     TEXT NOT NULL,
  url       TEXT NOT NULL,
  country   TEXT NOT NULL,      -- US | EU | JP | KR
  lat       REAL NOT NULL,      -- 출처 기관 소재지 (지도용)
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


def item(title, url, date, subtype=""):
    """정리한 항목 dict. 제목·링크·날짜 중 하나라도 쓸 수 없으면 None. 링크는 http(s)만."""
    title = " ".join(html.unescape(title or "").split())  # 이중 이스케이프(&#39; 등)를 푼다
    url = (url or "").strip()
    when = utc(date)
    p = urllib.parse.urlsplit(url)
    # 값이 빈 쿼리로 끝나는 링크(EIA의 'detail.php?id=')는 아직 없는 글이다.
    if not title or not when or p.scheme not in ("http", "https") or not p.netloc or url.endswith("="):
        return None
    return {"title": title, "url": url, "published": when, "subtype": subtype}


def keep(raw):
    """(항목 또는 None 목록) → ([항목], 건너뛴 수)."""
    items = [x for x in raw if x]
    return items, len(raw) - len(items)


def parse_feed(data):
    """RSS 2.0·Atom 바이트 → ([항목], 건너뛴 수)."""
    root = ET.fromstring(data)
    raw = [item(i.findtext("title"), i.findtext("link"), i.findtext("pubDate")) for i in root.iter("item")]
    for e in root.iter(ATOM + "entry"):
        link = next((a.get("href") for a in e.findall(ATOM + "link") if a.get("rel", "alternate") == "alternate"), None)
        raw.append(item(e.findtext(ATOM + "title"), link, e.findtext(ATOM + "published") or e.findtext(ATOM + "updated")))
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
    """GET 1번, 재시도 없음. MAX_BYTES를 넘는 응답은 예외."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("응답이 %d바이트를 넘는다" % MAX_BYTES)
    return data


def collect(source, get=fetch):
    """출처 하나 → ([항목], 건너뛴 수)."""
    if source != "fedreg":
        return parse_feed(get(SOURCES[source][4]))
    items, skipped = [], 0
    for q in FEDREG_QUERIES:
        a, b = parse_fedreg(get(FEDREG_URL + "?" + urllib.parse.urlencode(q + FEDREG_COMMON)))
        items, skipped = items + a, skipped + b
    return items, skipped


def event_id(source, url):
    return hashlib.sha256((source + url).encode()).hexdigest()[:16]


def store(con, source, items, fetched):
    """새 항목만 넣고 넣은 수를 돌려준다. 이미 있는 id는 그대로 둔다(제목·fetched·status 보존)."""
    category, country, lat, lon, _ = SOURCES[source]
    rows = [(event_id(source, it["url"]), source, category, classify(source, it), it["published"], it["title"],
             it["url"], country, lat, lon, fetched) for it in items]
    with con:
        return con.executemany(
            "INSERT INTO event (id, source, category, kind, published, title, url, country, lat, lon, fetched)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING", rows).rowcount


def events(con, category=None, kind=None, since=None, limit=200, status=None):
    """event 행을 최신순 dict 목록으로. since(날짜 또는 ISO 시각) 이후 게재분만, 최대 limit개.
    행마다 note: LLM 제안(kedt.annotate의 event_note, NOTE_KEYS) dict, 없거나 event_note 테이블이 없으면 None."""
    if category is not None and category not in CATEGORIES:
        raise ValueError("알 수 없는 category: %r" % (category,))
    if kind is not None and kind not in KINDS:
        raise ValueError("알 수 없는 kind: %r" % (kind,))
    if status is not None and status not in STATUSES:
        raise ValueError("알 수 없는 status: %r" % (status,))
    if type(limit) is not int or limit < 1:
        raise ValueError("limit은 1 이상의 정수: %r" % (limit,))
    where, args = [], []
    for col, val in (("category", category), ("kind", kind), ("status", status)):
        if val is not None:
            where.append("e." + col + " = ?")
            args.append(val)
    if since is not None:
        t = utc(since) if isinstance(since, str) else None
        if t is None:
            raise ValueError("since를 날짜로 읽을 수 없다: %r" % (since,))
        where.append("e.published >= ?")
        args.append(t)
    noted = con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'event_note'").fetchone()
    cur = con.execute("SELECT e.*, " + ", ".join(("n." + k) if noted else "NULL" for k in NOTE_KEYS) + " FROM event e"
                      + (" LEFT JOIN event_note n ON n.id = e.id" if noted else "")
                      + (" WHERE " + " AND ".join(where) if where else "")
                      + " ORDER BY e.published DESC, e.id LIMIT ?", args + [limit])
    cols = [c[0] for c in cur.description][:-len(NOTE_KEYS)]
    return [dict(zip(cols, r), note=dict(zip(NOTE_KEYS, r[len(cols):])) if r[len(cols)] is not None else None)
            for r in cur]


def set_status(con, id, status):
    """검토 결과를 event.status에 쓴다(커밋까지). status가 STATUSES 밖이면 ValueError, 없는 id면 KeyError."""
    if status not in STATUSES:
        raise ValueError("알 수 없는 status: %r" % (status,))
    with con:
        if con.execute("UPDATE event SET status = ? WHERE id = ?", (status, id)).rowcount != 1:
            raise KeyError(id)


def record(con, r, ran):
    """수집 결과 r(collect_once의 dict 하나)을 event_run에 쓴다. 성공이면 행 전체를 바꾸고, 실패면 error만 바꿔
    마지막 성공의 ran·fetched·new를 남긴다. 성공한 적이 없는 출처는 fetched 0, ran은 마지막 시도 시각."""
    with con:
        if r["error"] is None:
            con.execute("INSERT OR REPLACE INTO event_run VALUES (?, ?, ?, ?, NULL)", (r["source"], ran, r["fetched"], r["new"]))
        else:
            con.execute("INSERT INTO event_run VALUES (?, ?, 0, 0, ?) ON CONFLICT(source) DO UPDATE SET error = excluded.error,"
                        " ran = CASE WHEN fetched = 0 THEN excluded.ran ELSE ran END", (r["source"], ran, r["error"]))


def collected(con):
    """출처별 마지막 성공 수집 시각(event_run에서 fetched > 0: 성공한 실행은 항목이 1개 이상이다).
    → {"latest": 그중 가장 늦은 시각 또는 None, "by_source": {출처: 시각}}. event_run 테이블이 없으면 비어 있다."""
    by = {}
    if con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'event_run'").fetchone():
        by = dict(con.execute("SELECT source, ran FROM event_run WHERE fetched > 0").fetchall())
    by = {s: by[s] for s in SOURCES if s in by}   # SOURCES 순서, 빠진 출처의 옛 행은 버린다
    return {"latest": max(by.values(), default=None), "by_source": by}


def collect_once(con, get=fetch):
    """모든 출처를 1번씩 받아 저장하고 event_run에 기록. → 출처마다 {source, fetched, new, decisions, skipped,
    latest, error} 목록. 실패한 출처는 수가 0, latest None, error는 "예외 이름: 메시지"(주소의 쿼리는 뺀다)."""
    con.execute(SCHEMA)
    con.execute(RUN_SCHEMA)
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
                     latest=max(it["published"] for it in items))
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
            print("%-6s 받음 %3d  신규 %3d  결정 %2d  건너뜀 %d  최신 %s"
                  % (r["source"], r["fetched"], r["new"], r["decisions"], r["skipped"], r["latest"]))
    return 0 if all(r["error"] is None for r in results) else 1


def main():
    path = os.environ.get("KEDT_DB") or os.path.join(ROOT, "data", "kedt.sqlite")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = sqlite3.connect(path)
    try:
        return run(con)
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
