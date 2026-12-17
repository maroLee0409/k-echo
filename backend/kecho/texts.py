"""사건의 공식 발표문 수집 (8단계). 유형별로 사건일의 텍스트를 내려받아 <텍스트 폴더>/texts.sqlite의 doc 테이블에 남긴다.

내려받는 것: us_mp 연준 FOMC 성명, eu_mp ECB 결정문과 기자회견 모두발언(질의응답 제외), jp_mp 일본은행 성명,
trade 미국 연방관보의 관세 조치 포고문·행정명령(API와 raw_text_url만 쓴다).
이용 조건은 kecho.issues.LABELS["source_note"]의 문구를 따른다.
한국은행(kr_mp)과 OPEC(energy)은 이용 조건 때문에 내려받지 않고, 두 누리집에는 요청을 보내지 않는다.

실행: cd backend && .venv/bin/python -B -m kecho.texts [유형 ...] [--force]   (유형: us_mp eu_mp jp_mp trade, 없으면 전부)
사건일 = 사건 DB(KECHO_DB, 없으면 <저장소>/data/kecho.sqlite, 읽기 전용)의 유형별 사건 날짜.
텍스트 폴더: 환경변수 KECHO_TEXTS, 없으면 <저장소>/data/texts. 내려받은 페이지는 메모리에서만 읽고 doc 테이블의 텍스트만 남긴다.
ECB는 robots.txt의 Crawl-delay에 맞춰 요청 사이를 5초 둔다(나머지는 eventdata.GAP).
"""
import datetime
import io
import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from html import unescape
from html.parser import HTMLParser

from kecho import events
from kecho.eventdata import BOJ_URL, FEDREG_QUERY, FEDREG_URL, TRADE_FROM, fetch
from kecho.ingest import ROOT, asof
from kecho.issues import REPUBLISHED, classify

MIN_CHARS = 200        # 이보다 짧은 본문은 잘못 뽑은 것으로 본다
MAX_CHARS = 200_000
INTRO_MAX = 30_000     # ECB 모두발언에서 질의응답 표지를 못 찾았을 때 쓰는 앞부분 길이
SLOW = {"www.ecb.europa.eu": 5.0}   # 호스트 → 요청 사이 최소 간격(초)
HOSTS = {"www.federalreserve.gov", "www.ecb.europa.eu", "www.boj.or.jp", "www.federalregister.gov"}   # 요청을 보내도 되는 호스트

DDL = """CREATE TABLE IF NOT EXISTS doc (
  type TEXT NOT NULL, date TEXT NOT NULL, seq INTEGER NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL,
  url TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL, fetched TEXT NOT NULL, PRIMARY KEY (type, date, seq))"""

FED = "https://www.federalreserve.gov"
FED_HIST = FED + "/monetarypolicy/fomchistorical%s.htm"   # 2020년까지
FED_CAL = FED + "/monetarypolicy/fomccalendars.htm"       # 2021년부터
ECB = "https://www.ecb.europa.eu"
ECB_DEC = ECB + "/press/govcdec/mopo/%s/html/index_include.en.html"
ECB_INTRO = ECB + "/press/press_conference/monetary-policy-statement/%s/html/index_include.en.html"
BOJ = "https://www.boj.or.jp"
FEDREG_FIELDS = ("title", "document_number", "signing_date", "subtype", "raw_text_url", "html_url")
FEDREG_Q = [(k, v) for k, v in FEDREG_QUERY if k != "fields[]"] + [("fields[]", f) for f in FEDREG_FIELDS]

SKIP = {"script", "style", "nav", "header", "footer", "title"}
BLOCK = {"p", "div", "br", "li", "ul", "ol", "tr", "td", "th", "table", "dl", "dt", "dd", "section", "article", "main",
         "blockquote", "pre", "h1", "h2", "h3", "h4", "h5", "h6"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        elif tag in BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def tidy(s):
    """줄 안의 공백(nbsp 포함)을 하나로, 앞뒤 공백과 빈 줄을 뺀다."""
    return "\n".join(l for l in (re.sub(r"[ \t\r\f\v\xa0]+", " ", l).strip() for l in s.split("\n")) if l)


def plain(html):
    """HTML → 태그를 뺀 텍스트. script·style·nav·header·footer·title은 건너뛰고 블록 태그마다 줄을 나눈다."""
    p = _Text()
    p.feed(html)
    p.close()
    return tidy("".join(p.out))


def part(s, *pats):
    """첫 번째로 맞는 패턴의 그룹 1. 하나도 안 맞으면 s 전체."""
    for p in pats:
        m = re.search(p, s, re.S | re.I)
        if m:
            return m.group(1)
    return s


def title_of(s):
    """첫 h1~h3의 텍스트, 없으면 <title>의 텍스트, 없으면 빈 문자열."""
    m = re.search(r"<h[1-3][^>]*>(.*?)</h[1-3]>", s, re.S | re.I) or re.search(r"<title[^>]*>(.*?)</title>", s, re.S | re.I)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", m.group(1))).split()) if m else ""


def cut(lines, pat):
    """pat에 맞는 첫 줄 앞까지."""
    for n, l in enumerate(lines):
        if re.search(pat, l, re.I):
            return lines[:n]
    return lines


def day6(yymmdd):
    return "20%s-%s-%s" % (yymmdd[:2], yymmdd[2:4], yymmdd[4:])


# ---- 연준 ----
FED_HREF = re.compile(r"(?:boarddocs/press/\w+/\d{4}/|newsevents/press/monetary/|newsevents/pressreleases/monetary)"
                      r"(\d{4})(\d\d)(\d\d)([a-z]\d*)?(?:/|\.htm)")
FED_NOT = re.compile(r"Implementation|Longer-Run|Press Conference|Minutes|Transcript|Projection|PDF", re.I)


def parse_fed_list(html):
    """연준 FOMC 목록 HTML → {날짜: [성명 주소, ...]}. 같은 날 후보가 여럿이면 "Statement"·"HTML" 링크, 접미사가 앞선 것 순서."""
    got = {}
    for m in re.finditer(r"<a\b[^>]*?href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", html, re.S | re.I):
        h = FED_HREF.search(m.group(1))
        label = " ".join(plain(m.group(2)).split())
        if h and not FED_NOT.search(label):
            got.setdefault("%s-%s-%s" % h.groups()[:3], []).append(
                (label not in ("Statement", "HTML"), h.group(4) or "", urllib.parse.urljoin(FED + "/", m.group(1))))
    return {d: list(dict.fromkeys(u for _, _, u in sorted(c))) for d, c in got.items()}


def parse_fed(data):
    """연준 성명 페이지 → (제목, 본문). 2006년부터는 <div id="article"> 안, 그 전 쪽은 body 전체. 머리말·꼬리말을 뺀다."""
    s = part(data.decode("utf-8", "replace"), r"""(<div[^>]*id=["']article["'].*)""")
    title = title_of(s)
    lines = plain(s).split("\n")
    for n, l in enumerate(lines[:8]):
        if re.match(r"For (immediate )?release", l, re.I):
            lines = lines[n + 1:]
            break
    if lines and lines[0] == "Share":
        lines = lines[1:]
    return title, "\n".join(cut(lines, r"^(Last Update|Implementation Note|Home \||\d{4} Monetary policy$)"))


def plan_fed(dates, get):
    idx, bad = lists(dates, lambda y: FED_HIST % y if int(y) <= 2020 else FED_CAL, parse_fed_list, get)
    return {d: [("statement", u[0], u[0], parse_fed, "")] for d, u in idx.items() if u}, bad


# ---- ECB ----
ECB_NAME = re.compile(r"/(?:ecb\.)?(pr|mp|is)(\d{6})[^/]*\.en\.html$")
# ponytail: 질의응답 표지는 2000·2005·2015·2020·2025년 쪽 5개에서 본 표지다. 다른 시기에 새 문구가 있으면 늘린다. 못 찾으면 앞 INTRO_MAX자
ECB_QA = r"at your disposal|ready to take your questions|^\* \* \*$|^Transcript of the questions|^Question\b[^:]{0,20}:"
ECB_HEAD = r"transcript of the questions and answers$"   # 모두발언 머리말의 마지막 줄("Jump to the transcript …")
ECB_DATE = r"^\d{1,2} [A-Z][a-z]+ \d{4}$"                # 결정문 머리말의 마지막 줄


def parse_ecb_list(html):
    """ECB 연도별 목록 HTML → {날짜: [영어 주소, ...]}. 결정문(pr·mp)과 모두발언(is)만. ecb.mg 같은 것은 뺀다."""
    got = {}
    for h in re.findall(r"href=[\"']([^\"']+\.en\.html)[\"']", html):
        m = ECB_NAME.search(h)
        if m:
            u = urllib.parse.urljoin(ECB + "/", h)
            if u not in got.setdefault(day6(m.group(2)), []):
                got[day6(m.group(2))].append(u)
    return got


def parse_ecb(data, intro=False):
    """ECB 페이지 → (제목, 본문). <main> 안에서 머리말(모두발언은 앞 10줄 안의 "…transcript of the questions and answers"
    줄까지, 결정문은 앞 5줄 안의 날짜 줄까지, 없으면 제목 줄까지)을 버리고 "CONTACT" 줄부터 버린다.
    intro면 질의응답이 시작되는 줄 앞까지(표지가 없으면 앞 INTRO_MAX자)."""
    s = part(data.decode("utf-8", "replace"), r"<main\b[^>]*>(.*?)</main>")
    title = title_of(s)
    lines = plain(s).split("\n")
    head, pat = (10, ECB_HEAD) if intro else (5, ECB_DATE)
    hit = [n for n, l in enumerate(lines[:head]) if re.search(pat, l, 0 if pat == ECB_DATE else re.I)]
    if hit:
        lines = lines[hit[-1] + 1:]
    elif title in lines:
        lines = lines[lines.index(title) + 1:]
    lines = lines[:lines.index("CONTACT")] if "CONTACT" in lines else lines
    if intro:
        short = cut(lines, ECB_QA)
        lines = short if len(short) < len(lines) else "\n".join(lines)[:INTRO_MAX].split("\n")
    return title, "\n".join(lines)


def parse_ecb_intro(data):
    return parse_ecb(data, True)


def plan_ecb(dates, get):
    a, ba = lists(dates, lambda y: ECB_DEC % y, parse_ecb_list, get)
    b, bb = lists(dates, lambda y: ECB_INTRO % y, parse_ecb_list, get)
    out = {}
    for d in dates:
        us = list(dict.fromkeys((a.get(d) or []) + (b.get(d) or [])))
        dec = [u for u in us if ECB_NAME.search(u).group(1) != "is"][:2]
        out[d] = [("decision", u, u, parse_ecb, "") for u in dec] + [
            ("intro", u, u, parse_ecb_intro, "") for u in [u for u in us if ECB_NAME.search(u).group(1) == "is"][:1]]
    return out, ba | bb   # 목록 둘 중 하나라도 내려받지 못한 해는 실패(일부만 저장하지 않는다)


# ---- 일본은행 ----
def parse_boj_list(html):
    """일본은행 연도별 목록 HTML → {날짜: [(주소, 제목), ...]}(목록 순, 3건까지). "(Reference)"는 빼고,
    같은 문서(kYYMMDDx)의 HTML과 PDF가 둘 다 있으면 HTML만."""
    rows = {}
    for m in re.finditer(r"<a\b[^>]*?href=[\"']([^\"']*/(k(\d\d)(\d\d)(\d\d)[a-z]?)\.(htm|pdf))[\"'][^>]*>(.*?)</a>", html, re.S | re.I):
        title = re.sub(r"\s*\[PDF.*", "", " ".join(plain(m.group(7)).split()))
        row = (m.group(2), m.group(6), urllib.parse.urljoin(BOJ + "/", m.group(1)), title)
        day = rows.setdefault("20%s-%s-%s" % m.group(3, 4, 5), [])
        if not title.startswith("(Reference)") and all(x[2] != row[2] for x in day):   # 같은 주소가 또 나오면 한 번만
            day.append(row)
    return {
        d: [(u, t) for st, ext, u, t in r if ext == "htm" or not any(s == st and e == "htm" for s, e, _, _ in r)][:3]
        for d, r in rows.items()}


def parse_boj_html(data):
    """일본은행 성명 HTML → ("", 본문). CONTENT_1 시작 표지부터 마지막 CONTENT_n 끝 표지까지(2022-09부터는 본문이 CONTENT_2에 있다),
    없으면 <main>, 없으면 전체. "PDF Version" 링크 줄은 뺀다."""
    s = part(data.decode("utf-8", "replace"), r"<!-- \[START\] CONTENT_1 -->(.*)<!-- \[END\] CONTENT_\d+ -->",
             r"<main\b[^>]*>(.*?)</main>")
    return "", "\n".join(l for l in plain(s).split("\n") if not l.startswith("PDF Version"))


def parse_boj_pdf(data):
    """일본은행 성명 PDF → ("", 본문). 쪽마다 extract_text()를 이어 붙인다(30쪽까지)."""
    try:
        from pypdf import PdfReader   # 이 함수에서만 쓰는 선택 의존성
    except ImportError:
        raise RuntimeError("pypdf가 필요하다") from None
    return "", "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages[:30])


def plan_boj(dates, get):
    idx, bad = lists(dates, lambda y: BOJ_URL.format(year=y), parse_boj_list, get)
    return {d: [("statement", u, u, parse_boj_pdf if u.endswith(".pdf") else parse_boj_html, t) for u, t in rows]
            for d, rows in idx.items() if rows}, bad


# ---- 연방관보 ----
def parse_fedreg_text(data):
    """raw_text_url 응답(<pre> 안의 평문) → ("", 본문). 앞머리 대괄호 줄과 목차는 "Proclamation 1234 of ..." 줄부터 자른다. 공백은 한 칸으로."""
    s = part(data.decode("utf-8", "replace"), r"<pre>(.*?)</pre>")
    s = unescape(re.sub(r"<[^>]+>", "", s))
    m = re.search(r"^\s*(?:Proclamation|Executive Order)\s+\d+\s+of\s", s, re.M)
    s = s[m.start():] if m else re.sub(r"^(?:\[.*\]|From the Federal Register Online.*)$", "", s, flags=re.M)
    s = re.sub(r"\[\[Page \d+\]\]", " ", re.split(r"\[FR Doc\.|Billing code", s)[0])
    return "", " ".join(s.split())


def plan_fedreg(dates, get):
    """API 한 번. parse_tariffs와 같은 기준(정정·재게재 제외, TRADE_FROM 이후, classify == decision)으로 서명일마다 문서 번호 순 5건."""
    try:
        p = json.loads(get(FEDREG_URL + "?" + urllib.parse.urlencode(FEDREG_Q)))
        rs = p["results"]
        if p["count"] > len(rs):   # ponytail: per_page 1000을 넘으면 전부 실패로 친다. 그때 페이지를 나눈다
            raise ValueError("전체 %d건 중 %d건만 내려받았다" % (p["count"], len(rs)))
    except Exception as e:
        warn("fedreg", FEDREG_URL, e)
        return {}, set(dates)
    want, out = set(dates), {}
    for r in sorted(rs, key=lambda r: r.get("document_number") or ""):
        d = r.get("signing_date") or ""
        if (d in want and d >= TRADE_FROM and r.get("raw_text_url") and len(out.get(d, ())) < 5
                and not re.match(REPUBLISHED, r.get("document_number") or "")
                and classify("fedreg", {"subtype": r.get("subtype") or "", "title": r.get("title") or ""}) == "decision"):
            out.setdefault(d, []).append(("proclamation" if r.get("subtype") == "Proclamation" else "executive_order",
                                          r.get("html_url") or r["raw_text_url"], r["raw_text_url"], parse_fedreg_text,
                                          r.get("title") or ""))
    return out, set()


# ---- 수집 ----
PLAN = {"us_mp": ("fed", plan_fed), "eu_mp": ("ecb", plan_ecb), "jp_mp": ("boj", plan_boj), "trade": ("fedreg", plan_fedreg)}
_last = {}


def check(url):
    """https이고 HOSTS에 든 호스트만 통과. 아니면 ValueError."""
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or u.netloc not in HOSTS:
        raise ValueError("허용하지 않은 호스트: %s" % url.split("?")[0])


def _wait(host):
    """SLOW에 든 호스트는 지난 요청 뒤 그 초만큼 쉬고 시각을 적는다."""
    if host in SLOW:
        time.sleep(max(0, _last.get(host, 0) + SLOW[host] - time.monotonic()))
        _last[host] = time.monotonic()


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        newurl = re.sub(r"^http://", "https://", newurl)   # 연준은 옛 성명 주소를 http 주소로 넘긴다. https로 바꿔 따라간다(호스트 검사는 그대로)
        check(newurl)
        _wait(urllib.parse.urlsplit(newurl).netloc)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(_Redirect())


def guard(get):
    """모든 요청 전에 check. get이 fetch면 리디렉트도 검사하는 OPENER로 내려받고 SLOW 호스트는 쉰다(대역 get은 쉬지 않는다)."""
    def g(url):
        check(url)
        if get is not fetch:
            return get(url)
        _wait(urllib.parse.urlsplit(url).netloc)
        try:
            return fetch(url, OPENER)
        finally:
            if urllib.parse.urlsplit(url).netloc in SLOW:
                _last[urllib.parse.urlsplit(url).netloc] = time.monotonic()
    return g


def warn(what, where, e):
    print("실패 %s %s: %r" % (what, where.split("?")[0], e), file=sys.stderr)


def lists(dates, listurl, parse_list, get):
    """연도별 목록을 한 번씩 내려받아 ({날짜: 목록의 항목}, 목록을 내려받지 못한 해의 날짜 집합)."""
    memo, idx, bad = {}, {}, set()
    for d in dates:
        u = listurl(d[:4])
        if u not in memo:
            try:
                memo[u] = parse_list(get(u).decode("utf-8", "replace"))
            except Exception as e:
                warn("목록", u, e)
                memo[u] = None
        if memo[u] is None:
            bad.add(d)
        else:
            idx[d] = memo[u].get(d)
    return idx, bad


def grab(items, get):
    """항목 (kind, 보일 주소, 내려받을 주소, 파서, 제목) → [(kind, url, title, text)]. 하나라도 내려받기·파싱에 실패하면 예외(그 사건 전체가 실패)."""
    return [(kind, url, title or t or kind, tidy(x)[:MAX_CHARS])
            for kind, url, src, parse, title in items for t, x in [parse(get(src))]]


def collect(con, tcon, types=events.TYPES, get=fetch, force=False):
    """유형마다 {"events", "have", "new", "missing", "failed"}. 텍스트가 있는 사건 수(have)에는 이번에 내려받은 것도 든다.
    missing = 목록에 텍스트가 없는 사건, failed = 목록을 내려받지 못한 해의 사건, 문서 하나라도 내려받기·파싱에 실패한 사건(하나도 저장하지 않는다),
    허용하지 않은 호스트로 가야 하는 사건, 짧은 본문(MIN_CHARS 미만)을 빼고 남은 문서가 없는 사건. 실패 까닭은 stderr에 한 줄씩 남는다."""
    get = guard(get)
    tcon.execute(DDL)
    out, today = {}, datetime.date.today().isoformat()
    for t in [t for t in types if t in PLAN]:
        src, plan = PLAN[t]
        sid, method, start = events.TYPES[t][1], events.TYPES[t][2], events.TYPES[t][4]
        dates = sorted(d for d in events.events_of(asof(con, sid), method) if d >= start)
        known = {d for (d,) in tcon.execute("SELECT DISTINCT date FROM doc WHERE type = ?", (t,))}
        todo = [d for d in dates if force or d not in known]
        items, bad = plan(todo, get) if todo else ({}, set())
        r = out[t] = {"events": len(dates), "have": 0, "new": 0, "missing": [], "failed": []}
        for d in todo:
            try:
                if d in bad:
                    raise ValueError("목록을 내려받지 못했다")
                if not items.get(d):
                    r["missing"].append(d)
                    continue
                docs = [x for x in grab(items[d], get) if len(x[3]) >= MIN_CHARS]
                if not docs:
                    raise ValueError("본문이 짧다")
            except Exception as e:
                warn(t, d, e)
                r["failed"].append(d)
                continue
            with tcon:
                tcon.execute("DELETE FROM doc WHERE type = ? AND date = ?", (t, d))
                tcon.executemany("INSERT INTO doc VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                 [(t, d, n, src, k, u, ti, x, today) for n, (k, u, ti, x) in enumerate(docs)])
            r["new"] += 1
        r["have"] = len({d for (d,) in tcon.execute("SELECT DISTINCT date FROM doc WHERE type = ?", (t,))} & set(dates))
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    force = "--force" in argv
    types = [a for a in argv if a != "--force"]
    unknown = [t for t in types if t not in PLAN]
    if unknown:
        print("모르는 유형: %s (가능: %s)" % (", ".join(unknown), ", ".join(PLAN)), file=sys.stderr)
        return 2
    path = os.environ.get("KECHO_DB") or os.path.join(ROOT, "data", "kecho.sqlite")
    folder = os.environ.get("KECHO_TEXTS") or os.path.join(ROOT, "data", "texts")
    os.makedirs(folder, exist_ok=True)
    con = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(os.path.abspath(path)), uri=True)
    tcon = sqlite3.connect(os.path.join(folder, "texts.sqlite"))
    try:
        for t, r in collect(con, tcon, types or list(PLAN), force=force).items():
            miss = r["missing"]
            print("%-6s 사건 %4d  텍스트 있는 사건 %4d  새로 %4d  못 찾음 %3d%s  실패 %3d" % (
                t, r["events"], r["have"], r["new"], len(miss), " (%s%s)" % (", ".join(miss[:5]), ", ..." if len(miss) > 5 else "")
                if miss else "", len(r["failed"])))
    finally:
        con.close()
        tcon.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
