"""공식 발표문 수집 점검 (네트워크 없음, 메모리 DB, 조각 HTML은 실제 쪽 구조를 줄여 옮겼다).

실행: cd backend && .venv/bin/python -B tests/test_texts.py   (pytest도 가능)
"""
import contextlib
import importlib.util
import io
import json
import os
import sqlite3
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import texts as tx  # noqa: E402
from kecho.eventdata import BOJ_URL  # noqa: E402
from kecho.ingest import SCHEMA  # noqa: E402

BODY = "The Committee decided to maintain the target range for the federal funds rate. " * 4   # MIN_CHARS 이상


def b(s):
    return s.encode()


FED_LIST = """<a class="sr-only-focusable" href="/aboutthefed/fed-financial-statements.htm">Fed Financial Statements</a>
<a href="/monetarypolicy/files/monetary20260128a1.pdf">PDF</a>
<a href="/newsevents/pressreleases/monetary20260128a.htm">HTML</a>
<a href="/newsevents/pressreleases/monetary20260128a1.htm">Implementation Note</a>
<a href="/newsevents/pressreleases/monetary20260128b.htm">Statement on Longer-Run Goals and Monetary Policy Strategy</a>
<a href="/monetarypolicy/fomcpresconf20150318.htm">Press Conference</a>
<a href="/newsevents/pressreleases/monetary20260318a.htm">HTML</a>
<a href="/newsevents/pressreleases/monetary20260429a.htm">HTML</a>"""
FED_OLD_LIST = """<A HREF="/boarddocs/press/general/2001/20010103/">Statement</A>
<a href="/boarddocs/press/monetary/2003/20030129/default.htm">Statement</a>
<a href="/newsevents/press/monetary/20080122a.htm">Press release</a>
<a href="/newsevents/press/monetary/20080122b.htm">Statement</a>
<a href="/newsevents/pressreleases/monetary20150128a.htm">Statement</a>"""
FED_PAGE = """<html><head><title>FOMC</title></head><body><div class="nav">menu</div>
<div id="article">
  <div class="heading"><p class="article__time">January 28, 2026</p><h3 class="title">Federal Reserve issues FOMC statement</h3>
  <p class="releaseTime">For release at 2:00 p.m. EST
  <ul class="list-unstyled"><li class="share"><a href="#">Share</a><ul><!--
  <li><a href="https://twitter.com/share">Twitter</a></li>
  --></ul></li></ul></div>
  <div class="col-xs-12"><p>%s</p><p>Voting for the monetary policy action were A and B.</p>
  <p>Implementation Note issued January 28, 2026</p></div>
</div>
<div id="lastUpdate">Last Update: January 28, 2026</div><footer>Board of Governors</footer></body></html>""" % BODY
FED_OLD_PAGE = """<HTML><HEAD><TITLE>FRB: Press Release -- FOMC statement -- January 3, 2001</TITLE></HEAD>
<BODY><FONT SIZE=+1><I>Release Date: January 3, 2001</I></FONT><P>
<TABLE><TR><TD><FONT SIZE="+1">For immediate release</FONT></TD></TR></TABLE>
<TABLE><TR><TD><p>The Federal Open Market Committee decided today to lower its target to 6 percent.
<p>In a related action, the Board approved a decrease.
</TD></TR></TABLE><P>
<a href="/boarddocs/press/monetary/2001">2001 Monetary policy</a>
<HR NOSHADE><font size="-1"> <A HREF="/">Home</A> | <a href="/newsevents.htm">News and events</a></font></BODY></HTML>"""

ECB_LIST = """<dl><dt>25 January 2024</dt><dd><a href="/press/pr/date/2024/html/ecb.mp240125~f738889bde.en.html">Monetary policy decisions</a>
<a href="/press/pr/date/2024/html/ecb.mp240125~f738889bde.de.html">DE</a>
<a href="/press/press_conference/monetary-policy-statement/2024/html/ecb.is240125~db0f145c32.en.html">Introductory statement</a>
<a href="/press/accounts/2024/html/ecb.mg240222~1af5fcd5f9.en.html">Account</a>
<a href="/press/pr/date/2015/html/pr151203.en.html">old</a><a href="/press/pr/date/2002/html/pr020207_1.en.html">old</a>
<a href="/press/press_conference/monetary-policy-statement/2024/html/ecb.podcast_episode77.en.html">pod</a></dd></dl>"""
def ecb(*ps):
    return b("<html><body><nav>menu</nav><main>%s</main></body></html>" % "".join("<p>%s</p>" % p for p in ps))


# 줄여 옮긴 실제 쪽 모양(2010 결정문, 2000·2015·2020·2025 모두발언)
ECB_DEC_PAGE = ecb("PRESS RELEASE", "<h1>Monetary policy decisions</h1>", "14 January 2010", BODY, "CONTACT",
                   "European Central Bank", "Directorate General Communications")
ECB_INTRO_PAGE = ecb("<h1>Introductory statement to the press conference (with Q&amp;A)</h1>",
                     "Mario Draghi, President of the ECB,Frankfurt am Main, 22 January 2015",
                     "Jump to the transcript of the questions and answers", BODY,
                     "We are now at your disposal for questions.", "Question: Two questions. You said that", "* * *")
ECB_INTRO_2000 = ecb("<h1>ECB Press conference: Introductory statement</h1>", "Willem F. Duisenberg, President",
                     "With the transcript of the questions and answers", BODY,
                     "We are now at your disposal, should you have any questions.",
                     "Transcript of the questions asked and the answers given by Dr. Duisenberg", "Question:")
ECB_INTRO_2020 = ecb("<h1>INTRODUCTORY STATEMENT</h1>", "PRESS CONFERENCE", "Christine Lagarde, President of the ECB,Frankfurt am Main",
                     "Jump to the transcript of the questions and answers", BODY,
                     "Before we take your questions, we would like to express our profound gratitude.", "* * *",
                     "How will rates move after this?")
ECB_INTRO_2025 = ecb("<h1>MONETARY POLICY STATEMENT</h1>", "PRESS CONFERENCE", "Christine Lagarde, President of the ECB,",
                     "Florence, 30 October 2025", "Jump to the transcript of the questions and answers", BODY,
                     "We are now ready to take your questions.", "* * *", "Another question here.")

BOJ_LIST = """<a href="/en/mopo/mpmdeci/mpr_2026/k261030c.pdf">(Reference) Decisions regarding ETFs&nbsp;[PDF&nbsp;187KB]</a>
<a href="/en/mopo/mpmdeci/mpr_2026/k261030a.pdf">Statement on Monetary Policy&nbsp;[PDF&nbsp;172KB]</a>
<a href="/en/mopo/mpmdeci/state_2020/k201218a.htm">Statement on Monetary Policy&nbsp;</a>
<a href="/en/mopo/mpmdeci/mpr_2020/k201218a.pdf">Statement on Monetary Policy&nbsp;[PDF&nbsp;215KB]</a>
<a href="/en/mopo/mpmdeci/mpr_2020/k200522a.pdf">Introduction of a New Measure&nbsp;[PDF&nbsp;200KB]</a>
<a href="/en/mopo/mpmdeci/state_2020/k200522b.htm">Statement on Monetary Policy&nbsp;</a>"""
BOJ_PAGE = """<html><body><div id="menu">Menu</div>
      <!-- [START] CONTENT_1 --><p>December 18, 2020<br>
Bank of Japan</p>
<ul class="link-list01"><li><a href="/en/mopo/mpmdeci/mpr_2020/k201218a.pdf">PDF Version [PDF 215KB]</a></li></ul>
<ol><li>%s<ol><li>(1) Yield curve control (an 8-1 majority vote)</li></ol></li></ol></dl><!-- [END] CONTENT_1 -->
<div>Footer</div></body></html>""" % BODY

FEDREG_TEXT = """<html>
<head>
<title>Federal Register, Volume 90 Issue 84 (Friday, May 2, 2025)</title>
</head>
<body><pre>
[Federal Register Volume 90, Number 84 (Friday, May 2, 2025)]
[Presidential Documents]
[Pages 18899-18903]
From the Federal Register Online via the Government Publishing Office [<a href="http://www.gpo.gov">www.gpo.gov</a>]
[FR Doc No: 2025-07833]

[[Page 18897]]

Proclamation 10925--Amendments to Adjusting Imports of Automobiles and
Automobile Parts Into the United States

[[Page 18899]]

                Proclamation 10925 of April 29, 2025

Amendments to Adjusting Imports of Automobiles
                and Automobile Parts Into the United States

                By the President of the United States of America

                A Proclamation
                1. %s [[Page 18900]] More text &amp; more.
[FR Doc. 2025-07833 Filed 5-1-25; 8:45 am]
Billing code 3395-F4-P
</pre></body></html>""" % BODY


def raises(exc, fn, *args):
    try:
        fn(*args)
    except exc as e:
        return str(e)
    raise AssertionError("%s가 나야 한다" % exc.__name__)


def test_plain():
    html = ("<html><head><title>T</title><style>p{}</style></head><body><nav>menu</nav><P>A&nbsp;&amp; <b>B</b></P>"
            "<script>x()</script><p>C<br>D</p><!-- 주석 --><footer>f</footer></body></html>")
    assert tx.plain(html) == "A & B\nC\nD"
    assert tx.plain("") == "" and tx.plain("<p>  </p>") == ""


def test_fed():
    got = tx.parse_fed_list(FED_LIST)
    assert got == {"2026-01-28": [tx.FED + "/newsevents/pressreleases/monetary20260128a.htm"],   # 이행 노트·장기 목표는 뺀다
                   "2026-03-18": [tx.FED + "/newsevents/pressreleases/monetary20260318a.htm"],
                   "2026-04-29": [tx.FED + "/newsevents/pressreleases/monetary20260429a.htm"]}
    old = tx.parse_fed_list(FED_OLD_LIST)
    assert old["2001-01-03"] == [tx.FED + "/boarddocs/press/general/2001/20010103/"]
    assert old["2003-01-29"] == [tx.FED + "/boarddocs/press/monetary/2003/20030129/default.htm"]
    assert old["2008-01-22"][0].endswith("monetary/20080122b.htm")   # "Statement" 링크가 우선
    assert old["2015-01-28"] == [tx.FED + "/newsevents/pressreleases/monetary20150128a.htm"]
    title, text = tx.parse_fed(b(FED_PAGE))
    assert title == "Federal Reserve issues FOMC statement"
    lines = text.split("\n")
    assert lines[0] == BODY.strip() and lines[1].startswith("Voting for") and len(lines) == 2   # 머리말·공유·꼬리말 없음
    title, text = tx.parse_fed(b(FED_OLD_PAGE))
    assert title.startswith("FRB: Press Release")
    assert text == "The Federal Open Market Committee decided today to lower its target to 6 percent.\n" \
                   "In a related action, the Board approved a decrease."


def test_ecb():
    got = tx.parse_ecb_list(ECB_LIST)
    assert got["2024-01-25"] == [tx.ECB + "/press/pr/date/2024/html/ecb.mp240125~f738889bde.en.html",
                                 tx.ECB + "/press/press_conference/monetary-policy-statement/2024/html/ecb.is240125~db0f145c32.en.html"]
    assert tx.ECB + "/press/pr/date/2002/html/pr020207_1.en.html" in got["2002-02-07"]
    assert "2024-02-22" not in got and len(got["2015-12-03"]) == 1   # ecb.mg·다른 언어·팟캐스트는 뺀다
    title, text = tx.parse_ecb(ECB_DEC_PAGE)
    assert title == "Monetary policy decisions" and text == BODY.strip()   # 머리말·날짜 줄·CONTACT 아래 연락처 없음
    for page in (ECB_INTRO_PAGE, ECB_INTRO_2000, ECB_INTRO_2025):
        text = tx.parse_ecb(page, True)[1]
        assert text == BODY.strip()
        assert not any(w in text for w in ("Question", "* * *", "disposal", "ready to take", "ranscript of the questions"))
    text = tx.parse_ecb(ECB_INTRO_2020, True)[1]   # 표지가 "* * *"뿐: 본문 마지막 문장은 남고 질문은 없다
    assert text == BODY.strip() + "\nBefore we take your questions, we would like to express our profound gratitude."
    page = "<main><h1>T</h1><p>%s</p></main>" % ("x " * tx.INTRO_MAX)   # 표지가 없으면 앞 INTRO_MAX자
    assert len(tx.parse_ecb(b(page), True)[1]) <= tx.INTRO_MAX
    assert len(tx.parse_ecb(b(page))[1]) > tx.INTRO_MAX


def test_boj():
    got = tx.parse_boj_list(BOJ_LIST)
    assert "2026-10-30" in got and got["2026-10-30"] == [(tx.BOJ + "/en/mopo/mpmdeci/mpr_2026/k261030a.pdf", "Statement on Monetary Policy")]
    assert got["2020-12-18"] == [(tx.BOJ + "/en/mopo/mpmdeci/state_2020/k201218a.htm", "Statement on Monetary Policy")]   # HTML만
    assert [u[-12:] for u, _ in got["2020-05-22"]] == ["k200522a.pdf", "k200522b.htm"]   # 목록 순
    title, text = tx.parse_boj_html(b(BOJ_PAGE))
    assert title == "" and text.startswith("December 18, 2020\nBank of Japan\n") and "PDF Version" not in text
    assert "Menu" not in text and "Footer" not in text and "(1) Yield curve control" in text
    assert tx.parse_boj_html(b("<p>%s</p>" % BODY))[1] == BODY.strip()   # 표지가 없으면 전체
    two = "<nav>Menu</nav><!-- [START] CONTENT_1 --><p>July 28, 2023</p><!-- [END] CONTENT_1 --><!-- [START] CONTENT_2 --><p>%s</p><!-- [END] CONTENT_2 --><p>Footer</p>" % BODY
    assert tx.parse_boj_html(b(two))[1] == "July 28, 2023\n" + BODY.strip()   # 2022-09부터: 본문은 CONTENT_2


def test_boj_pdf():
    if importlib.util.find_spec("pypdf") is None:
        assert "pypdf가 필요하다" in raises(RuntimeError, tx.parse_boj_pdf, b"%PDF")
        return
    from pypdf import PdfWriter
    w, buf = PdfWriter(), io.BytesIO()
    w.add_blank_page(72, 72)
    w.write(buf)
    assert tx.parse_boj_pdf(buf.getvalue()) == ("", "")   # 빈 쪽이라 텍스트가 없다


def test_fedreg_text():
    title, text = tx.parse_fedreg_text(b(FEDREG_TEXT))
    assert title == "" and text.startswith("Proclamation 10925 of April 29, 2025 Amendments to Adjusting Imports")
    assert "[[Page" not in text and "Billing code" not in text and "FR Doc" not in text and "<" not in text
    assert text.endswith("More text & more.") and "\n" not in text and "Federal Register Volume" not in text


def evcon(series):
    con = sqlite3.connect(":memory:")
    con.execute(SCHEMA)
    for sid, obs in series.items():
        con.executemany("INSERT INTO observation VALUES (?, ?, ?, ?)", [(sid, p, v, "2026-12-01") for p, v in obs.items()])
    return con


def fake(pages):
    calls = []

    def get(url):
        calls.append(url)
        return pages[url]   # 없는 주소는 KeyError(= 404 대역)
    get.calls = calls
    return get


def rows(tcon, t):
    return tcon.execute("SELECT date, seq, source, kind, url, title, text FROM doc WHERE type = ? ORDER BY date, seq", (t,)).fetchall()


def test_collect_fed():
    con = evcon({"ev_us_mp": {"2026-01-28": 0.1, "2026-03-18": -0.2, "2026-04-29": 0.0, "1999-12-21": 0.3}})
    p28 = tx.FED + "/newsevents/pressreleases/monetary20260128a.htm"
    no318 = FED_LIST.replace('<a href="/newsevents/pressreleases/monetary20260318a.htm">HTML</a>', "")
    pages = {tx.FED_CAL: b(no318), p28: b(FED_PAGE)}   # 03-18은 목록에 없다(못 찾음), 04-29는 목록에는 있는데 쪽이 없다(실패)
    tcon = sqlite3.connect(":memory:")
    get = fake(pages)
    r = tx.collect(con, tcon, ["us_mp", "kr_mp"], get)   # kr_mp는 수집하지 않는다
    assert list(r) == ["us_mp"]
    assert r["us_mp"] == {"events": 3, "have": 1, "new": 1, "missing": ["2026-03-18"], "failed": ["2026-04-29"]}   # 2000년 이전 사건은 뺀다
    d, seq, src, kind, url, title, text = rows(tcon, "us_mp")[0]
    assert (d, seq, src, kind, url) == ("2026-01-28", 0, "fed", "statement", p28) and title.startswith("Federal Reserve")
    assert len(text) >= tx.MIN_CHARS
    n = get.calls.count(p28)
    r = tx.collect(con, tcon, ["us_mp"], get)   # 이미 있는 사건은 다시 수집하지 않는다
    assert r["us_mp"]["new"] == 0 and r["us_mp"]["have"] == 1 and get.calls.count(p28) == n
    pages[p28] = b(FED_PAGE.replace("maintain", "raise"))
    r = tx.collect(con, tcon, ["us_mp"], get, force=True)   # --force는 그 사건의 행을 교체한다
    assert r["us_mp"]["new"] == 1 and len(rows(tcon, "us_mp")) == 1 and "raise" in rows(tcon, "us_mp")[0][6]


def test_collect_ecb_boj_trade():
    series = {"ev_eu_mp": {"2024-01-25": 0.05},
              "ev_jp_mp": {"2020-12-18": 0.01, "2020-05-22": 0.02, "2020-10-29": 0.0},
              "ev_trade": {"2025-04-29": 1.0, "2025-05-01": 0.0}}   # dummy 0.0은 사건이 아니다
    con = evcon(series)
    dec, intro = (tx.ECB + "/press/pr/date/2024/html/ecb.mp240125~f738889bde.en.html",
                  tx.ECB + "/press/press_conference/monetary-policy-statement/2024/html/ecb.is240125~db0f145c32.en.html")
    boj = tx.BOJ + "/en/mopo/mpmdeci"
    api = [{"title": "Amendments to Adjusting Imports of Automobiles", "document_number": "2025-07833",
            "signing_date": "2025-04-29", "subtype": "Proclamation", "html_url": "https://www.federalregister.gov/a", "raw_text_url": "https://www.federalregister.gov/a.txt"},
           {"title": "Addressing Certain Tariffs on Imported Articles", "document_number": "2025-07700",
            "signing_date": "2025-04-29", "subtype": "Executive Order", "html_url": "https://www.federalregister.gov/b", "raw_text_url": "https://www.federalregister.gov/b.txt"},
           {"title": "Adjusting Imports (correction)", "document_number": "C1-2025-07833", "signing_date": "2025-04-29",
            "subtype": "Proclamation", "html_url": "https://www.federalregister.gov/c", "raw_text_url": "https://www.federalregister.gov/c.txt"},
           {"title": "World Intellectual Property Day, 2025", "document_number": "2025-07570", "signing_date": "2025-04-29",
            "subtype": "Proclamation", "html_url": "https://www.federalregister.gov/d", "raw_text_url": "https://www.federalregister.gov/d.txt"}]
    pages = {
        tx.ECB_DEC % "2024": b(ECB_LIST), tx.ECB_INTRO % "2024": b(ECB_LIST), dec: ECB_DEC_PAGE, intro: ECB_INTRO_PAGE,
        BOJ_URL.format(year=2020): b(BOJ_LIST), boj + "/state_2020/k201218a.htm": b(BOJ_PAGE),
        boj + "/state_2020/k200522b.htm": b("<p>짧다</p>"),
        tx.FEDREG_URL + "?" + urllib.parse.urlencode(tx.FEDREG_Q): json.dumps({"count": 4, "results": api}).encode(),
        "https://www.federalregister.gov/a.txt": b(FEDREG_TEXT), "https://www.federalregister.gov/b.txt": b(FEDREG_TEXT.replace("10925", "14289")),
    }   # k200522a.pdf는 pypdf 대역이 없어도 실패로만 센다(주소가 pages에 없다)
    tcon = sqlite3.connect(":memory:")
    r = tx.collect(con, tcon, ["eu_mp", "jp_mp", "trade"], fake(pages))
    assert r["eu_mp"] == {"events": 1, "have": 1, "new": 1, "missing": [], "failed": []}
    e = rows(tcon, "eu_mp")
    assert [(x[1], x[2], x[3], x[4]) for x in e] == [(0, "ecb", "decision", dec), (1, "ecb", "intro", intro)]
    assert e[1][5] == "Introductory statement to the press conference (with Q&A)" and "Question" not in e[1][6]
    # 일본: 2020-12-18은 HTML 한 건, 2020-05-22는 PDF(주소가 pages에 없어 내려받기 실패) + 짧은 HTML → 문서 하나라도 실패하면 사건 전체가 실패, 2020-10-29는 목록에 없다
    assert r["jp_mp"] == {"events": 3, "have": 1, "new": 1, "missing": ["2020-10-29"], "failed": ["2020-05-22"]}
    j = rows(tcon, "jp_mp")
    assert len(j) == 1 and j[0][:5] == ("2020-12-18", 0, "boj", "statement", boj + "/state_2020/k201218a.htm")
    assert j[0][5] == "Statement on Monetary Policy" and "PDF Version" not in j[0][6]
    # 연방관보: 문서 번호 순(2025-07700 먼저), 정정·결정이 아닌 문서는 빠진다, url은 html_url
    assert r["trade"] == {"events": 1, "have": 1, "new": 1, "missing": [], "failed": []}
    f = rows(tcon, "trade")
    assert [(x[1], x[3], x[4], x[5]) for x in f] == [
        (0, "executive_order", "https://www.federalregister.gov/b", "Addressing Certain Tariffs on Imported Articles"),
        (1, "proclamation", "https://www.federalregister.gov/a", "Amendments to Adjusting Imports of Automobiles")]
    assert all(x[2] == "fedreg" and x[6].startswith("Proclamation") for x in f)


def test_collect_failures():
    con = evcon({"ev_jp_mp": {"2020-12-18": 0.01}, "ev_eu_mp": {"2024-01-25": 0.05}, "ev_trade": {"2025-04-29": 1.0}})
    tcon = sqlite3.connect(":memory:")
    r = tx.collect(con, tcon, ["jp_mp", "eu_mp", "trade"], fake({}))   # 목록·API를 못 내려받는다 → 사건만 실패로 센다, 예외는 없다
    assert [r[t]["failed"] for t in ("jp_mp", "eu_mp", "trade")] == [["2020-12-18"], ["2024-01-25"], ["2025-04-29"]]
    assert all(r[t]["new"] == 0 and r[t]["have"] == 0 and r[t]["missing"] == [] for t in r)
    assert tcon.execute("SELECT COUNT(*) FROM doc").fetchone() == (0,)


def test_main_unknown_type():
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        assert tx.main(["kr_mp"]) == 2 and tx.main(["energy", "--force"]) == 2
    assert "모르는 유형" in err.getvalue()


def test_guard():
    seen = []
    g = tx.guard(lambda u: seen.append(u) or b"x")   # 대역 get은 쉬지 않고 검사만 지난다
    assert g("https://www.boj.or.jp/a?x=1") == b"x" and seen == ["https://www.boj.or.jp/a?x=1"]
    for u in ("https://example.org/a", "http://www.boj.or.jp/a", "https://www.boj.or.jp.evil.org/a", "file:///etc/passwd"):
        assert "허용하지 않은 호스트" in raises(ValueError, g, u)
    assert seen == ["https://www.boj.or.jp/a?x=1"]
    h = tx._Redirect()   # 리디렉트도 같은 검사
    assert "허용하지 않은 호스트" in raises(ValueError, h.redirect_request, None, None, 302, "Found", {}, "https://example.org/x")
    assert "허용하지 않은 호스트" in raises(ValueError, h.redirect_request, None, None, 302, "Found", {}, "http://example.org/x")
    r = h.redirect_request(urllib.request.Request(tx.FED + "/a"), None, 302, "Found", {}, "http://www.federalreserve.gov/b")
    assert r.full_url == tx.FED + "/b"   # 같은 기관의 http 리디렉트는 https로 바꿔 따라간다


def test_hosts_blocked():
    con = evcon({"ev_us_mp": {"2026-01-28": 0.1}, "ev_trade": {"2025-04-29": 1.0}})
    tcon = sqlite3.connect(":memory:")
    bad_list = '<a href="https://example.org/newsevents/pressreleases/monetary20260128a.htm">HTML</a>'
    api = [{"title": "Adjusting Imports of X", "document_number": "2025-1", "signing_date": "2025-04-29", "subtype": "Proclamation",
            "html_url": "https://www.federalregister.gov/a", "raw_text_url": "https://example.org/a.txt"}]
    get = fake({tx.FED_CAL: b(bad_list),
                tx.FEDREG_URL + "?" + urllib.parse.urlencode(tx.FEDREG_Q): json.dumps({"count": 1, "results": api}).encode()})
    with contextlib.redirect_stderr(io.StringIO()) as err:
        r = tx.collect(con, tcon, ["us_mp", "trade"], get)
    assert r["us_mp"]["failed"] == ["2026-01-28"] and r["trade"]["failed"] == ["2025-04-29"]
    assert not any("example.org" in u for u in get.calls) and len(get.calls) == 2   # 허용하지 않은 주소로는 get이 불리지 않는다
    assert "실패 us_mp 2026-01-28" in err.getvalue() and "?" not in err.getvalue()


def test_ecb_all_or_nothing():
    con = evcon({"ev_eu_mp": {"2024-01-25": 0.05}})
    dec, intro = (tx.ECB + "/press/pr/date/2024/html/ecb.mp240125~f738889bde.en.html",
                  tx.ECB + "/press/press_conference/monetary-policy-statement/2024/html/ecb.is240125~db0f145c32.en.html")
    for pages in ({tx.ECB_INTRO % "2024": b(ECB_LIST), dec: ECB_DEC_PAGE, intro: ECB_INTRO_PAGE},   # 결정문 목록만 실패
                  {tx.ECB_DEC % "2024": b(ECB_LIST), tx.ECB_INTRO % "2024": b(ECB_LIST), dec: ECB_DEC_PAGE}):   # 모두발언 쪽 실패
        tcon = sqlite3.connect(":memory:")
        with contextlib.redirect_stderr(io.StringIO()):
            r = tx.collect(con, tcon, ["eu_mp"], fake(pages))
        assert r["eu_mp"]["failed"] == ["2024-01-25"] and r["eu_mp"]["new"] == 0
        assert tcon.execute("SELECT COUNT(*) FROM doc").fetchone() == (0,)


def test_boj_duplicate_and_fedreg_truncated():
    row = '<a href="/en/mopo/mpmdeci/state_2020/k201218a.htm">Statement on Monetary Policy&nbsp;</a>'
    assert len(tx.parse_boj_list(row + row)["2020-12-18"]) == 1
    con = evcon({"ev_trade": {"2025-04-29": 1.0}})
    api = json.dumps({"count": 5, "results": []}).encode()   # 내려받은 수보다 count가 크면 잘린 것
    with contextlib.redirect_stderr(io.StringIO()):
        r = tx.collect(con, sqlite3.connect(":memory:"), ["trade"], fake({tx.FEDREG_URL + "?" + urllib.parse.urlencode(tx.FEDREG_Q): api}))
    assert r["trade"]["failed"] == ["2025-04-29"] and r["trade"]["missing"] == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
