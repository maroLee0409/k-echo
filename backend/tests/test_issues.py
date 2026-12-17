"""이슈 수집 점검 (네트워크 없음, 메모리 DB). 공식 출처 제목은 2026-11-24에 각 출처에서 실제로 본 것.

실행: cd backend && .venv/bin/python -B tests/test_issues.py
"""
import contextlib
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import issues, news  # noqa: E402
from kecho.issues import (MAX_BYTES, SCHEMA, classify, collect, collect_once, collected, event_id, events,  # noqa: E402
                         item, parse_feed, parse_fedreg, run, set_status, store, utc)

FED_URL = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261028a.htm"

# 연준 피드처럼 BOM과 CDATA, BOK 피드처럼 이중 이스케이프, EIA 피드처럼 EST·연도 없는 날짜·빈 id 링크
RSS = """﻿<?xml version="1.0" encoding="utf-8" ?>
<rss version="2.0"><channel><title>t</title>
<item><title>Federal Reserve issues FOMC statement</title>
  <link><![CDATA[https://www.federalreserve.gov/newsevents/pressreleases/monetary20261028a.htm]]></link>
  <description><![CDATA[<p>설명은 분석에만 쓰고 &amp; 저장하지 않는다</p>]]></description>
  <pubDate><![CDATA[Wed, 28 Oct 2026 18:00:00 GMT]]></pubDate></item>
<item><title> Korea&amp;#39;s First Gold Coins </title><link>https://example.org/a</link>
  <pubDate>Mon, 24 Jun 2024 16:45:40 +0900</pubDate></item>
<item><title>U.S. natural gas inventories end injection season above normal levels</title>
  <link>https://www.eia.gov/todayinenergy/detail.php?id=68484</link><pubDate>Wed, 18 Nov 2026  09:00:00 EST</pubDate></item>
<item><title>no link</title><pubDate>Wed, 18 Nov 2026 09:00:00 GMT</pubDate></item>
<item><link>https://example.org/no-title</link><pubDate>Wed, 18 Nov 2026 09:00:00 GMT</pubDate></item>
<item><title>   </title><link>https://example.org/blank-title</link><pubDate>Wed, 18 Nov 2026 09:00:00 GMT</pubDate></item>
<item><title>no date</title><link>https://example.org/no-date</link></item>
<item><title>Category 2 Hurricane Isaias nears landfall, leading to production shut-ins</title>
  <link>https://www.eia.gov/todayinenergy/detail.php?id=68284</link><pubDate>Fri, 09 Oct  09:00:00 EST</pubDate></item>
<item><title>Oil flows through Middle East chokepoints increased in the third quarter</title>
  <link>https://www.eia.gov/todayinenergy/detail.php?id=</link><pubDate>Thu, 19 Nov 2026 09:00:00 EST</pubDate></item>
<item><title>ftp</title><link>ftp://example.org/x</link><pubDate>Wed, 18 Nov 2026 09:00:00 GMT</pubDate></item>
<item><title>js</title><link>javascript:alert(1)</link><pubDate>Wed, 18 Nov 2026 09:00:00 GMT</pubDate></item>
<item><title>relative</title><link>/press/x.html</link><pubDate>Wed, 18 Nov 2026 09:00:00 GMT</pubDate></item>
</channel></rss>""".encode("utf-8")

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>t</title>
<entry><title type="html">A &amp;amp; B</title><link rel="self" href="https://example.org/self"/>
  <link rel="alternate" href="https://example.org/a"/>
  <published>2026-11-02T08:00:00+09:00</published><updated>2026-11-05T00:00:00Z</updated></entry>
<entry><title>updated only</title><link href="https://example.org/b"/><updated>2026-11-05T01:02:03Z</updated></entry>
<entry><title>date only</title><link href="https://example.org/c"/><updated>2026-11-06</updated></entry>
<entry><title>no link</title><updated>2026-11-06</updated></entry>
<entry><title>mailto</title><link href="mailto:a@example.org"/><updated>2026-11-06</updated></entry>
</feed>"""

# 대통령 문서는 서명일(signing_date)이 있고 게재일은 3~8일 뒤. 무역대표부 문서는 signing_date가 null.
# R1-(재게재)·C1-(정정)은 같은 조치의 두 번째 게재라 건너뛴다. E9-는 2009년 무렵의 원 문서 번호.
FEDREG = json.dumps({"count": 7, "results": [
    {"title": "Adjusting Imports of Robotics, Industrial Machinery, and Their Parts and Components Into the United States",
     "html_url": "https://www.federalregister.gov/documents/2026/11/02/2026-22385/adjusting-imports-of-robotics",
     "document_number": "2026-22385", "signing_date": "2026-10-28", "publication_date": "2026-11-02",
     "subtype": "Proclamation"},
    {"title": "Fiscal Year 2027 Tariff-Rate Quota Allocations for Raw Cane Sugar",
     "html_url": "https://www.federalregister.gov/documents/2026/09/23/x/fy-2027", "document_number": "2026-19123",
     "signing_date": None, "publication_date": "2026-09-23", "subtype": None},
    {"title": "Continuing the Suspension of Duty-Free De Minimis Treatment for All Countries",
     "html_url": "https://www.federalregister.gov/documents/2026/04/09/R1-2026-03829/continuing-the-suspension",
     "document_number": "R1-2026-03829", "signing_date": "2026-02-20", "publication_date": "2026-04-09",
     "subtype": "Executive Order"},
    {"title": "Adjusting Imports of Robotics, Industrial Machinery, and Their Parts and Components Into the United States",
     "html_url": "https://www.federalregister.gov/documents/2026/11/09/C1-2026-22385/adjusting-imports-of-robotics",
     "document_number": "C1-2026-22385", "signing_date": "2026-10-28", "publication_date": "2026-11-09",
     "subtype": "Proclamation"},
    {"title": "Old notice", "html_url": "https://www.federalregister.gov/d/E9-12345", "document_number": "E9-12345",
     "signing_date": "", "publication_date": "2009-05-27", "subtype": None},
    {"title": "no url", "html_url": None, "publication_date": "2026-09-23", "subtype": None},
    {"title": "bad date", "html_url": "https://www.federalregister.gov/d/1", "publication_date": "", "subtype": None},
]}).encode()


def db():
    con = sqlite3.connect(":memory:")
    con.execute("PRAGMA reverse_unordered_selects = ON")  # ORDER BY 없는 조회는 순서가 뒤집혀 테스트에 걸린다
    con.execute(SCHEMA)
    return con


def raises(fn, *args, exc=ValueError, **kw):
    try:
        fn(*args, **kw)
    except exc as e:
        return str(e)
    raise AssertionError("%s가 나야 한다" % exc.__name__)


def test_utc():
    assert utc("Wed, 28 Oct 2026 18:00:00 GMT") == "2026-10-28T18:00:00Z"
    assert utc("Mon, 23 Nov 2026 15:30:00 +0100") == "2026-11-23T14:30:00Z"
    assert utc("Tue, 24 Nov 2026 08:50:00 +0900") == "2026-11-23T23:50:00Z"   # 날짜가 바뀐다
    assert utc("Wed, 18 Nov 2026  09:00:00 EST") == "2026-11-18T14:00:00Z"    # EIA: 공백 2개, 이름 시간대
    assert utc("Wed, 18 Nov 2026 19:00:00 -0000") == "2026-11-18T19:00:00Z"   # 시간대 없음 → UTC
    assert utc("2026-11-02T08:00:00+09:00") == "2026-11-01T23:00:00Z"
    assert utc("2026-11-05T01:02:03Z") == "2026-11-05T01:02:03Z"
    assert utc("2026-11-02") == "2026-11-02T00:00:00Z"
    for bad in ("", None, "garbage", "Fri, 09 Oct  09:00:00 EST", "2026-13-01"):
        assert utc(bad) is None, bad


def test_parse_rss():
    items, skipped = parse_feed(RSS)
    assert skipped == 9, skipped
    assert items == [
        {"title": "Federal Reserve issues FOMC statement", "url": FED_URL,
         "published": "2026-10-28T18:00:00Z", "subtype": "", "desc": "설명은 분석에만 쓰고 & 저장하지 않는다"},
        {"title": "Korea's First Gold Coins", "url": "https://example.org/a",
         "published": "2024-06-24T07:45:40Z", "subtype": "", "desc": ""},
        {"title": "U.S. natural gas inventories end injection season above normal levels",
         "url": "https://www.eia.gov/todayinenergy/detail.php?id=68484", "published": "2026-11-18T14:00:00Z",
         "subtype": "", "desc": ""},
    ], items


def test_parse_atom():
    items, skipped = parse_feed(ATOM)
    assert skipped == 2, skipped
    assert [(x["title"], x["url"], x["published"]) for x in items] == [
        ("A & B", "https://example.org/a", "2026-11-01T23:00:00Z"),   # published가 updated보다 먼저, rel=alternate
        ("updated only", "https://example.org/b", "2026-11-05T01:02:03Z"),
        ("date only", "https://example.org/c", "2026-11-06T00:00:00Z"),
    ], items


def test_parse_fedreg():
    items, skipped = parse_fedreg(FEDREG)
    assert skipped == 4, skipped   # R1-, C1-, 링크 없음, 날짜 없음
    assert [(x["subtype"], x["published"]) for x in items] == [
        ("Proclamation", "2026-10-28T00:00:00Z"),   # 서명일(게재일 11-02가 아니라)
        ("", "2026-09-23T00:00:00Z"),               # signing_date null → 게재일
        ("", "2009-05-27T00:00:00Z")], items       # signing_date "" → 게재일, E9-는 원 문서
    assert items[0]["url"].startswith("https://www.federalregister.gov/documents/2026/11/02/")
    assert not any("R1-" in x["url"] or "C1-" in x["url"] for x in items)


def test_item_links():
    ok = "Wed, 18 Nov 2026 09:00:00 GMT"
    assert item("t", "http://www.boj.or.jp/en/mopo/mpmdeci/mpr_2026/k261030a.pdf", ok)   # BOJ는 http
    for bad in ("ftp://x.org/a", "javascript:alert(1)", "/rel", "https://", "file:///etc/passwd",
                "https://www.eia.gov/todayinenergy/detail.php?id=", ""):
        assert item("t", bad, ok) is None, bad


# (출처, 하위유형, 제목, 기대). 출처에서 실제로 본 제목. ※는 실제로 보지 못한 제목(아래 주석에 이유).
CASES = [
    ("fed", "", "Federal Reserve issues FOMC statement", "decision"),
    ("fed", "", "Minutes of the Federal Open Market Committee, October 27-28, 2026", "other"),
    ("fed", "", "Federal Reserve Board and Federal Open Market Committee release economic projections from the "
                "September 15-16 FOMC meeting", "other"),
    ("fed", "", "Federal Reserve announces revised tentative schedule of Federal Open Market Committee meetings in 2027",
     "other"),
    ("ecb", "", "Monetary policy decisions", "decision"),   # ※ 지금 피드(11/5~11/23)엔 결정 회의가 없다. 브리프의 제목
    ("ecb", "", "Philip R. Lane: Climate change and monetary policy", "other"),
    ("ecb", "", "Isabel Schnabel: Navigating stormy waters: reflections on monetary policy", "other"),
    ("ecb", "", "ECB expands acceptance of DLT-based assets as eligible Eurosystem collateral", "other"),
    ("boj", "", "Statement on Monetary Policy", "decision"),
    ("boj", "", "Summary of Opinions at the Monetary Policy Meeting on October 29 and 30, 2026", "other"),
    ("boj", "", "(Reference) Decisions regarding a Change in the Pace of Sales of ETFs (October 2026)", "other"),
    ("boj", "", "Statement by Governor UEDA concerning the Bank's Semiannual Report on Currency and Monetary Control "
                "(Committee on Financial Affairs, Senate)", "other"),
    ("bok", "", "통화정책방향(2026.10.22)", "decision"),
    ("bok", "", "통화정책방향(2024.8.22)", "decision"),
    ("bok", "", "금융통화위원회 의사록(2026년 제20차)(2026.10.22)", "other"),
    ("bok", "", "[보도자료] 한국은행, 금융중개지원대출 제도 개편", "other"),
    ("bok", "", "통화정책방향 관련 총재 기자간담회", "other"),   # ※ 규칙의 경계를 보이려고 만든 제목
    ("fedreg", "Proclamation", "Adjusting Imports of Robotics, Industrial Machinery, and Their Parts and Components "
                               "Into the United States", "decision"),
    ("fedreg", "Executive Order", "Ending Certain Tariff Actions", "decision"),
    ("fedreg", "Proclamation", "Imposing a Temporary Import Surcharge To Address Fundamental International Payments "
                               "Problems", "decision"),
    ("fedreg", "Proclamation", "National Manufacturing Day, 2026", "other"),
    ("fedreg", "Executive Order", "Implementing the Lindsey O. Graham Sanctioning Russia and Iran Act of 2026", "other"),
    ("fedreg", "Memorandum", "Action by the United States in the Investigation Under Section 301 of the Trade Act of "
                             "1974 of Brazil's Acts, Policies, and Practices Related to Digital Trade and Electronic "
                             "Payment Services; Unfair, Preferential Tariffs; Anti-Corruption Enforcement; Intellectual "
                             "Property Protection; Ethanol Market Access; and Illegal Deforestation", "other"),
    ("fedreg", "", "Fiscal Year 2027 Tariff-Rate Quota Allocations for Raw Cane Sugar", "other"),   # 무역대표부 공고
    # NOT_DECISION의 경계(2017년 이후 연방관보에서 본 제목). "Duty-Free"·"Implementing ... Agreements"가 있어도 재량 조치는 decision
    ("fedreg", "Executive Order", "Suspending Duty-Free De Minimis Treatment for All Countries", "decision"),
    ("fedreg", "Executive Order", "Continuing the Suspension of Duty-Free De Minimis Treatment for All Countries",
     "decision"),
    ("fedreg", "Proclamation", "Declaration of Emergency and Authorization for Temporary Duty-Free Importation of "
                               "Phosphate Fertilizer From Morocco", "decision"),
    ("fedreg", "Executive Order", "Modifying the Scope of Reciprocal Tariffs and Establishing Procedures for "
                                  "Implementing Trade and Security Agreements", "decision"),
    # 특혜 프로그램·협정 이행·관세율표 정비는 other. 앞의 셋은 DECISION에는 맞아서 NOT_DECISION이 뺀다
    ("fedreg", "Proclamation", "To Modify Duty-Free Treatment Under the Generalized System of Preferences and for "
                               "Other Purposes", "other"),
    ("fedreg", "Proclamation", "To Modify the List of Products Eligible for Duty- Free Treatment Under the Generalized "
                               "System of Preferences", "other"),
    ("fedreg", "Proclamation", "To Modify the Harmonized Tariff Schedule of the United States and for Other Purposes",
     "other"),
    ("fedreg", "Proclamation", "To Take Certain Actions Under the African Growth and Opportunity Act and for Other "
                               "Purposes", "other"),
    ("fedreg", "Proclamation", "To Take Certain Actions Under the United States- Mexico-Canada Agreement "
                               "Implementation Act and for Other Purposes", "other"),
    ("fedreg", "Proclamation", "To Implement the United States-Israel Agreement on Trade in Agricultural Products and "
                               "for Other Purposes", "other"),
]
OFFICIAL = [s for s, v in issues.SOURCES.items() if v[0] is not None]


def test_not_decision_only_narrows():
    """NOT_DECISION이 빼는 제목은 DECISION에는 맞는 제목이다(그래야 규칙이 실제로 일을 한다)."""
    for title in ("To Modify Duty-Free Treatment Under the Generalized System of Preferences and for Other Purposes",
                  "To Modify the Harmonized Tariff Schedule of the United States and for Other Purposes"):
        assert re.search(issues.DECISION["fedreg"], "Proclamation: " + title, re.I)
        assert classify("fedreg", {"subtype": "Proclamation", "title": title}) == "other"


def test_classify():
    for source, subtype, title, want in CASES:
        got = classify(source, {"title": title, "subtype": subtype})
        assert got == want, (source, title, got)
    assert {s for s, _, _, k in CASES if k == "decision"} == set(OFFICIAL)
    assert {s for s, _, _, k in CASES if k == "other"} == set(OFFICIAL)


def test_labels():
    """eia는 출처에서 빠졌다(설명 기사뿐). energy는 출처 없이도 유효한 category(시장 기반 유가 사건이 나중에 쓴다).
    LABELS의 category = kecho.news.CATEGORIES. 연합뉴스(yna)와 GDELT는 수집하지 않는다: 출처·이름표에 없고 RETIRED에만 남는다.
    출처마다 이용 조건 한 문장."""
    assert OFFICIAL == list(issues.DECISION) == ["fed", "ecb", "boj", "bok", "fedreg"]
    assert list(issues.SOURCES) == OFFICIAL
    labels = dict(issues.LABELS)
    notes = labels.pop("source_note")
    assert labels == {
        "category": {"us_mp": "미국 통화정책", "eu_mp": "유럽 통화정책", "jp_mp": "일본 통화정책", "kr_mp": "한국 통화정책",
                     "energy": "유가·원자재", "trade": "관세·무역", "fx": "환율·외환", "china": "중국 경제",
                     "geo": "지정학·안보", "kr_econ": "국내 경기·물가·고용", "markets": "주식·채권 시장",
                     "general": "기타 경제"},
        "source": {"fed": "미 연준", "ecb": "유럽중앙은행", "boj": "일본은행", "bok": "한국은행", "fedreg": "미 연방관보"},
        "kind": {"decision": "정책 결정", "other": "기타"},
        "status": {"auto": "자동 분류", "approved": "승인", "rejected": "기각"}}
    assert list(issues.LABELS["source"]) == list(issues.SOURCES) == list(notes)
    assert all(0 < len(n) <= 80 and n.endswith(".") for n in notes.values()), notes
    assert issues.RETIRED == {"yna", "gdelt"} and not set(issues.SOURCES) & issues.RETIRED
    assert issues.STATUSES == ("auto", "approved", "rejected")
    assert issues.CATEGORIES == news.CATEGORIES
    assert {s[0] for s in issues.SOURCES.values()} == {"us_mp", "eu_mp", "jp_mp", "kr_mp", "trade"}
    assert issues.EVENT_KINDS == ("decision", "other")
    assert not any("yna" in str(v[4]) for v in issues.SOURCES.values())          # 연합뉴스 주소는 어디에도 없다


def test_event_id():
    assert event_id("fed", FED_URL) == "80e1e654b4e7ec89"
    assert event_id("fed", FED_URL) == hashlib.sha256(("fed" + FED_URL).encode()).hexdigest()[:16]
    assert event_id("ecb", FED_URL) != event_id("fed", FED_URL)


def rows(con, *cols):
    return con.execute("SELECT %s FROM event ORDER BY id" % ", ".join(cols)).fetchall()


def test_store_insert_only():
    con = db()
    items, _ = parse_feed(RSS)
    assert store(con, "fed", items, "2026-11-24T00:00:00Z") == 3
    assert "설명은 분석에만" not in "\n".join(con.iterdump())   # RSS 설명(desc)은 저장하지 않는다
    first = rows(con, "*")
    assert len(first) == 3
    r = con.execute("SELECT * FROM event WHERE url = ?", (FED_URL,)).fetchone()
    assert r == (event_id("fed", FED_URL), "fed", "us_mp", "decision", "2026-10-28T18:00:00Z",
                 "Federal Reserve issues FOMC statement", FED_URL, "US", 38.9072, -77.0369,
                 "2026-11-24T00:00:00Z", "auto"), r
    assert store(con, "fed", items, "2026-11-25T00:00:00Z") == 0   # 다시 돌려도 그대로
    assert rows(con, "*") == first
    with con:
        con.execute("UPDATE event SET status = 'approved' WHERE url = ?", (FED_URL,))
    changed = [dict(x, title="Federal Reserve issues FOMC statement (revised)", published="2026-10-29T00:00:00Z")
               for x in items]
    assert store(con, "fed", changed, "2026-11-26T00:00:00Z") == 0
    assert con.execute("SELECT title, published, fetched, status FROM event WHERE url = ?", (FED_URL,)).fetchone() == (
        "Federal Reserve issues FOMC statement", "2026-10-28T18:00:00Z", "2026-11-24T00:00:00Z", "approved")
    assert store(con, "ecb", items[:1], "2026-11-26T00:00:00Z") == 1   # 같은 URL도 출처가 다르면 다른 사건
    assert store(con, "fed", items + items, "2026-11-26T00:00:00Z") == 0


class FakeResponse:
    def __init__(self, data):
        self.data, self.asked = data, None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        self.asked = n
        return self.data if n is None or n < 0 else self.data[:n]


def test_fetch_byte_cap():
    seen = []
    real, pause = issues.urllib.request.urlopen, issues.PAUSE
    issues.PAUSE = 0.05
    try:
        for size, ok in ((MAX_BYTES, True), (MAX_BYTES + 1, False), (MAX_BYTES * 3, False)):
            resp = FakeResponse(b"x" * size)
            issues.urllib.request.urlopen = lambda req, timeout: seen.append((req, timeout, time.monotonic())) or resp
            if ok:
                assert len(issues.fetch("https://example.org/feed")) == MAX_BYTES
            else:
                assert "바이트" in raises(issues.fetch, "https://example.org/feed")
            assert resp.asked == MAX_BYTES + 1, resp.asked   # 상한까지만 읽는다
        resp = FakeResponse(b"x")
        issues.fetch("https://example.net/feed")             # 다른 사이트
    finally:
        issues.urllib.request.urlopen, issues.PAUSE = real, pause
    req, timeout, _ = seen[0]
    ua = req.get_header("User-agent")
    assert ua and "kecho" not in ua.lower() and "python" not in ua.lower(), ua
    assert 0 < timeout <= 60
    assert MAX_BYTES <= 8 * 1024 * 1024
    t = [x[2] for x in seen]
    assert t[1] - t[0] >= 0.05 and t[2] - t[1] >= 0.05 and t[3] - t[2] < 0.05   # 같은 사이트만 간격을 둔다
    assert issues.PAUSE >= 1


def test_events():
    con = db()
    pub = ["2026-11-01T00:00:00Z", "2026-11-03T00:00:00Z", "2026-11-02T12:00:00Z", "2026-10-30T00:00:00Z"]
    for i, (src, p) in enumerate(zip(["fed", "fed", "bok", "boj"], pub)):
        store(con, src, [{"title": "%s %d" % (src, i), "url": "https://x.org/%d" % i, "published": p,
                          "subtype": ""}], "2026-11-24T00:00:00Z")
    with con:
        con.execute("UPDATE event SET kind = 'decision' WHERE title = 'fed 0'")
    assert [e["title"] for e in events(con)] == ["fed 1", "bok 2", "fed 0", "boj 3"]   # 최신순
    assert events(con, category="energy") == []   # 출처 없는 category도 유효
    e = events(con)[0]
    assert set(e) == {"id", "source", "category", "kind", "published", "title", "url", "country", "lat", "lon",
                      "fetched", "status", "analysis"}   # LLM 제안 note는 없다
    assert [e["title"] for e in events(con, category="us_mp")] == ["fed 1", "fed 0"]
    assert [e["title"] for e in events(con, kind="decision")] == ["fed 0"]
    assert [e["title"] for e in events(con, category="us_mp", kind="other")] == ["fed 1"]
    assert [e["title"] for e in events(con, since="2026-11-02")] == ["fed 1", "bok 2"]
    assert [e["title"] for e in events(con, since="2026-11-02T21:00:00+09:00")] == ["fed 1", "bok 2"]   # 12:00Z 포함
    assert [e["title"] for e in events(con, since="2026-11-02T21:00:01+09:00")] == ["fed 1"]
    assert [e["title"] for e in events(con, limit=2)] == ["fed 1", "bok 2"]
    assert events(con, category="kr_mp", since="2026-12-01") == []
    assert events(con, category="geo") == []
    raises(events, con, kind="news")                  # 뉴스 종류는 없다
    for kw in ({"category": "cn_mp"}, {"category": "US"}, {"kind": "decided"}, {"kind": ""}, {"since": "yesterday"},
               {"since": 20261101}, {"limit": 0}, {"limit": -1}, {"limit": "5"}, {"limit": True}, {"limit": 2.0},
               {"status": "approve"}, {"status": ""}, {"status": "AUTO"}):
        raises(events, con, **kw)


def test_status():
    """status 필터와 set_status."""
    con = db()
    for i, src in enumerate(["fed", "bok", "boj"]):
        store(con, src, [{"title": "%s %d" % (src, i), "url": "https://x.org/%d" % i,
                          "published": "2026-11-0%dT00:00:00Z" % (3 - i), "subtype": ""}], "2026-11-24T00:00:00Z")
    fed, bok, boj = [e["id"] for e in events(con)]
    assert [e["id"] for e in events(con, status="auto")] == [fed, bok, boj] and events(con, status="approved") == []
    set_status(con, bok, "approved")
    set_status(con, boj, "rejected")
    assert [e["id"] for e in events(con, status="approved")] == [bok]
    assert [e["id"] for e in events(con, status="rejected", category="jp_mp")] == [boj]
    assert [e["id"] for e in events(con, status="auto")] == [fed]
    before = rows(con, "*")
    assert "status" in raises(set_status, con, fed, "approve")
    assert "status" in raises(set_status, con, fed, None)
    raises(set_status, con, "0" * 16, "approved", exc=KeyError)
    raises(set_status, con, "", "approved", exc=KeyError)
    assert rows(con, "*") == before
    set_status(con, bok, "auto")
    assert [e["id"] for e in events(con, status="auto")] == [fed, bok]
    con2 = sqlite3.connect(":memory:")
    con2.execute(SCHEMA)
    raises(set_status, con2, fed, "approved", exc=KeyError)                   # 빈 테이블


def sample(source):
    """출처마다 다른 링크 2개짜리 RSS."""
    return ("""<rss><channel>
<item><title>%s one</title><link>https://x.org/%s/1</link><pubDate>Wed, 18 Nov 2026 09:00:00 GMT</pubDate></item>
<item><title>%s two</title><link>https://x.org/%s/2</link><pubDate>Thu, 19 Nov 2026 09:00:00 GMT</pubDate></item>
</channel></rss>""" % (source, source, source, source)).encode()


def stub(fail=()):
    """출처 주소 → 표본 응답. fail에 든 출처는 주소(쿼리 포함)가 담긴 예외. 공식 출처는 링크 2개짜리 RSS."""
    by_url = {v[4]: k for k, v in issues.SOURCES.items()}
    calls = []

    def get(url):
        calls.append(url)
        source = "fedreg" if url.startswith(issues.FEDREG_URL + "?") else by_url[url]
        if source in fail:
            raise OSError("connection refused for %s" % url)
        return FEDREG if source == "fedreg" else sample(source)
    return get, calls


def test_retired_sources():
    """RETIRED 출처(yna, gdelt)의 옛 행: events()는 기본으로 빼고 include_retired=True면 넣는다. 분석 채우기는 건너뛴다.
    gdelt 행이 옛 분석 JSON(cluster·publisher 키 포함)과 함께 남아 있어도 응답에 그 행도, 그 키도 나오지 않는다."""
    con = db()
    store(con, "fed", [{"title": "fed 0", "url": "https://x.org/0", "published": "2026-11-01T00:00:00Z", "subtype": ""}],
          "2026-11-24T00:00:00Z")
    con.execute(issues.RUN_SCHEMA)
    old = {"categories": [{"id": "markets", "score": 2}], "countries": ["KR"], "direction": None, "direction_label": None,
           "tone": None, "korea": 2, "importance": 40, "matched": [], "publisher": "news.example", "gdelt_tone": -1.5,
           "gdelt_themes": ["ECON_STOCKMARKET"], "cluster": "x", "cluster_size": 2}
    with con:
        for i, (src, kind) in enumerate((("yna", "other"), ("gdelt", "news"))):
            id_ = str(i) * 16
            con.execute("INSERT INTO event VALUES (?, ?, 'markets', ?, '2026-11-02T00:00:00Z', '옛 행', "
                        "'https://old.example/1', 'KR', 37.5665, 126.978, '2026-11-24T00:00:00Z', 'auto')", (id_, src, kind))
            con.execute("INSERT INTO event_analysis VALUES (?, 'x', ?, '2026-11-24T00:00:00Z')", (id_, json.dumps(old)))
        con.execute("INSERT INTO event_run VALUES ('yna', '2026-11-24T00:00:00Z', 3, 3, NULL)")
        con.execute("INSERT INTO event_run VALUES ('gdelt', '2026-11-24T00:00:00Z', 3, 3, NULL)")
    assert [x["source"] for x in events(con)] == ["fed"]
    assert sorted(x["source"] for x in events(con, include_retired=True)) == ["fed", "gdelt", "yna"]
    got = {x["source"]: x["analysis"] for x in events(con, include_retired=True)}
    assert all(set(a) == set(issues.ANALYSIS_KEYS) for a in got.values()), got   # 옛 키는 내보내지 않는다
    assert issues.analyse_missing(con) == 0                              # SOURCES에 없는 출처는 분석하지 않는다
    for gid in ("0" * 16, "1" * 16):                                     # 숨긴 행의 검토 상태는 바꿀 수 없다(없는 id와 같다)
        raises(issues.set_status, con, gid, "approved", exc=KeyError)
    assert con.execute("SELECT status FROM event WHERE id IN (?, ?)", ("0" * 16, "1" * 16)).fetchall() == [("auto",)] * 2
    assert collected(con)["by_source"] == {}                             # event_run의 옛 행은 이름표에 없으면 버린다
    out = collect_once(con, stub()[0])                                   # 옛 행이 있어도 수집은 된다
    assert all(r["error"] is None for r in out) and [r["source"] for r in out] == list(issues.SOURCES)
    assert "gdelt" not in collected(con)["by_source"] and "yna" not in collected(con)["by_source"]


def quiet(fn, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(*args)
    return code, out.getvalue().splitlines()


def test_collect_fedreg():
    get, calls = stub()
    items, skipped = collect("fedreg", get)
    assert len(calls) == 2 and (len(items), skipped) == (6, 8)
    qs = [urllib.parse.parse_qs(urllib.parse.urlsplit(u).query) for u in calls]
    assert qs[0]["conditions[type][]"] == ["PRESDOCU"] and qs[0]["conditions[term]"] == ["tariff"]
    assert qs[1]["conditions[agencies][]"] == ["trade-representative-office-of-united-states"]
    for q in qs:
        assert q["order"] == ["newest"]
        assert {"html_url", "subtype", "signing_date", "publication_date", "document_number"} <= set(q["fields[]"])


def test_run_one_failure():
    con = db()
    get, calls = stub(fail=("ecb", "fedreg"))
    code, lines = quiet(run, con, get)
    assert code == 1
    assert len(calls) == len(issues.SOURCES)   # 출처마다 1번, fedreg는 첫 요청에서 실패
    assert len(lines) == len(issues.SOURCES) and [x.split()[0] for x in lines] == list(issues.SOURCES), lines
    bad = [x for x in lines if "실패" in x]
    assert [x.split()[0] for x in bad] == ["ecb", "fedreg"], lines
    assert all("?" not in x and "conditions" not in x for x in bad), bad   # 쿼리 문자열은 출력하지 않는다
    got = dict(con.execute("SELECT source, COUNT(*) FROM event GROUP BY source").fetchall())
    assert got == {"fed": 2, "boj": 2, "bok": 2}, got
    assert "fed    수집   2  신규   2  결정  0  건너뜀 0  최신 2026-11-19T09:00:00Z" in lines, lines
    code, lines = quiet(run, con, stub()[0])   # 다 되면 0, 이미 있는 것은 신규 0
    assert code == 0 and not any("실패" in x for x in lines)
    assert "fed    수집   2  신규   0  결정  0  건너뜀 0  최신 2026-11-19T09:00:00Z" in lines, lines
    assert any(x.startswith("fedreg 수집   6  신규   3  결정  2  건너뜀 8") for x in lines), lines   # 같은 표본 2번
    assert con.execute("SELECT COUNT(*) FROM event WHERE url LIKE '%R1-%' OR url LIKE '%C1-%'").fetchone() == (0,)
    assert con.execute("SELECT published FROM event WHERE source = 'fedreg' AND url LIKE '%2026-22385%'").fetchall() == [
        ("2026-10-28T00:00:00Z",)]   # 서명일, 한 번만


def runs(con):
    return {r[0]: r[1:] for r in con.execute("SELECT source, ran, fetched, new, error FROM event_run")}


def test_collect_once_and_runs():
    """출처마다 결과 dict, event_run은 실행마다 갱신하되 실패는 마지막 성공(ran·fetched·new)을 남긴다."""
    con = db()
    assert collected(con) == {"latest": None, "by_source": {}}                 # event_run 테이블 없음
    out = collect_once(con, stub(fail=("ecb", "fedreg"))[0])
    keys = ["source", "fetched", "new", "decisions", "skipped", "latest", "error"]
    assert [list(r) for r in out] == [keys] * len(issues.SOURCES) and [r["source"] for r in out] == list(issues.SOURCES)
    assert out[0] == {"source": "fed", "fetched": 2, "new": 2, "decisions": 0, "skipped": 0,
                      "latest": "2026-11-19T09:00:00Z", "error": None}
    assert out[1] == {"source": "ecb", "fetched": 0, "new": 0, "decisions": 0, "skipped": 0, "latest": None,
                      "error": "OSError: connection refused for https://www.ecb.europa.eu/rss/press.html"}
    assert out[4]["error"].startswith("OSError: connection refused for https://www.federalregister.gov/api/v1/documents.json")
    assert "?" not in out[4]["error"]                                             # 쿼리 문자열은 남기지 않는다
    r = runs(con)
    t = r["fed"][0]
    assert utc(t) == t and r["fed"] == (t, 2, 2, None) and r["ecb"] == (t, 0, 0, out[1]["error"])
    c = collected(con)
    assert c == {"latest": t, "by_source": {"fed": t, "boj": t, "bok": t}}, c   # 성공한 적 없는 출처는 빠진다
    with con:                                                                    # 앞선 실행처럼 보이게 시각을 옛날로
        con.execute("UPDATE event_run SET ran = '2026-01-0' || (rowid % 9 + 1) || 'T00:00:00Z'")
    old = runs(con)
    out = collect_once(con, stub(fail=("fed", "ecb"))[0])
    r = runs(con)
    t2 = r["boj"][0]
    assert t2 > old["boj"][0] and r["boj"] == (t2, 2, 0, None)                    # 성공: 새 시각, 신규 0
    assert r["fed"] == old["fed"][:3] + (out[0]["error"],) and out[0]["error"]    # 실패: 마지막 성공을 남기고 error만
    assert r["ecb"] == (t2, 0, 0, out[1]["error"])                               # 성공한 적 없음: 시도 시각
    assert r["fedreg"] == (t2, 6, 3, None)                                       # 같은 표본 2번: 신규 3
    c = collected(con)
    assert list(c["by_source"]) == ["fed", "boj", "bok", "fedreg"] and c["by_source"]["fed"] == old["fed"][0]
    assert c["latest"] == t2
    collect_once(con, stub()[0])                                                 # 다시 성공하면 error는 NULL
    assert all(x[3] is None and x[1] > 0 for x in runs(con).values())
    assert list(collected(con)["by_source"]) == list(issues.SOURCES)
    with con:
        con.execute("INSERT INTO event_run VALUES ('eia', '2099-01-01T00:00:00Z', 3, 0, NULL)")   # 빠진 출처의 옛 행
    assert "eia" not in collected(con)["by_source"] and collected(con)["latest"] < "2099"


def test_run_empty_source_fails():
    con = db()
    get, _ = stub()
    code, lines = quiet(run, con, lambda url: b"<rss><channel></channel></rss>" if "boj" in url else get(url))
    assert code == 1 and any(x.startswith("boj    실패") for x in lines), lines


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
