"""공식 출처 RSS·API와 GDELT 뉴스 목록의 날짜 있는 제목·링크 → SQLite event (추가 전용). DESIGN.md §9 단계 2 "이슈 수집과 타임라인".

실행: cd backend && .venv/bin/python -B -m kedt.issues
DB: 환경변수 KEDT_DB, 없으면 <저장소>/data/kedt.sqlite
제목과 링크만 저장한다. 기사 본문은 받지도 저장하지도 않는다. RSS description은 메모리에서 분석(kedt.news)에만 쓰고 버린다.
GDELT는 GKG 파일의 제목·링크·언론사·주제·위치·어조만 쓰고, 언론사·어조·맞은 주제는 분석(event_analysis)에 넣는다.
분석 결과는 event_analysis(이슈마다 1행)에. 수집할 때마다 분석이 없는 기존 행도 채운다(analyse_missing, 제목만).
지도 위치: 중앙은행은 늘 출처 소재지, 연방관보(TARGETED)는 제목에 나온 미국 아닌 나라가 정확히 하나일 때 그 나라(없거나 둘 이상이면 미국), GDELT는 collect_gdelt가 정한 위치(제목이 말한 나라 → 한국어 제목이면 KR → 기사 위치; place는 그대로 넘긴다). 수집 때 옛 행도 고친다(fix_places).
실행할 때마다 출처별 결과를 event_run에 남긴다(collected: 출처별 마지막 성공 수집 시각). API의 POST /api/events/collect와
API 안의 자동 수집(kedt.refresh)도 같은 일.
"""
import datetime
import email.utils
import hashlib
import html
import io
import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

from kedt import news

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
# 뉴스 출처(gdelt)는 category None(제목 분석으로 정한다), 소재지도 None(항목마다 GDELT 위치 또는 제목의 나라).
# 넣지 않은 뉴스: 연합뉴스(RSS는 개인·비상업 용도만, 피드에 "AI 학습 및 활용 금지", 허가 없는 전자적 저장 금지),
# 한국경제(이용약관 제19조: 사전 서면 허가 없는 자동 수집 금지), 정책브리핑(korea.kr: 2026-07-01 RSS 제공 중단,
# 사유 "콘텐츠 저작권 등 권리 보호에 따른 제공방식 변경", https://www.korea.kr/etc/noticeView.do?newsId=132038885).
FEDREG_URL = "https://www.federalregister.gov/api/v1/documents.json"
# GDELT 2.0 GKG: 15분마다 새 파일. 흐름마다 lastupdate가 가리키는 최신 GKG 파일 하나만 받는다(kedt.issues.collect_gdelt).
GDELT_STREAMS = {"en": "https://data.gdeltproject.org/gdeltv2/lastupdate.txt",               # 영어 기사
                 "tr": "https://data.gdeltproject.org/gdeltv2/lastupdate-translation.txt"}   # 기계 번역(한국어 언론 포함)
SOURCES = {
    "fed": ("us_mp", "US", 38.9072, -77.0369, "https://www.federalreserve.gov/feeds/press_monetary.xml"),  # 워싱턴 DC
    "ecb": ("eu_mp", "EU", 50.1109, 8.6821, "https://www.ecb.europa.eu/rss/press.html"),                 # 프랑크푸르트
    "boj": ("jp_mp", "JP", 35.6895, 139.6917, "https://www.boj.or.jp/en/rss/whatsnew.xml"),              # 도쿄
    "bok": ("kr_mp", "KR", 37.5665, 126.9780,                                                           # 서울
            "https://www.bok.or.kr/portal/bbs/P0000559/news.rss?menuNo=200690"),  # 보도자료(통화정책)
    "fedreg": ("trade", "US", 38.9072, -77.0369, FEDREG_URL),
    "gdelt": (None, None, None, None, GDELT_STREAMS),
}
RETIRED = {"yna"}         # 더 받지 않는 출처. DB에 남은 행은 events()가 기본으로 뺀다(include_retired=True면 넣는다)
# LLM 입력에서 빼는 출처(kedt.llm). yna: 이용 조건이 AI 이용을 금지. gdelt: 데이터 자체는 재사용 가능하나 제목은 각 언론사의
# 것이고 언론사별 AI 이용 조건을 확인하지 않았다. 모델에는 공식 발표와 시장 자료만 보낸다.
NO_AI_SOURCES = {"yna", "gdelt"}

# ---- GDELT (검토는 여기만) -----------------------------------------------------------------------------------------
# 이용 조건(https://www.gdeltproject.org/about.html, 2026-11-25 확인): "unlimited and unrestricted use for any academic,
# commercial, or governmental use of any kind without fee", 이용·재배포에는 GDELT Project 인용과 링크가 있어야 한다.
# 쓰는 열: 제목(Extras의 PAGE_TITLE), 링크, 언론사 도메인, 시각(DATE, UTC), 주제, 위치, 어조. 기사는 받지 않는다.
GDELT_FILE = r"^https?://data\.gdeltproject\.org/gdeltv2/(\d{14}(?:\.translation)?\.gkg\.csv\.zip)$"
GDELT_ZIP_MAX = 32 * 1024 * 1024    # 2026-11-25 01:15~01:30 파일: 영어 5.0MB, 번역 6.8MB
GDELT_CSV_MAX = 160 * 1024 * 1024   # 풀면 15MB, 22MB
# 실행마다 저장하는 최대 행 수(두 흐름 합, 중요도 순). 파일은 흐름마다 15분에 1개라 앱이 종일 켜져 있으면 하루 최대
# 96 × 이 값. 10: 2026-11-25 01:15(번역)·01:30(영어) 두 파일(2,773행)에서 아래 조건을 모두 넘은 행이 17개였다(중요도
# 55·55·45·35·35·30·25·25·25·20·20, 나머지 6개 15). 상위 10개면 한국 시장 기사와 미국 관세 기사는 남고 15점짜리
# 해외 기업 기사가 빠진다. 하루 최대 960행: 공식 출처(하루 몇 건)를 화면에서 덮지 않게.
GDELT_CAP = 10
GDELT_MIN = 10   # 중요도 하한: 5(뉴스 기본점)뿐인 행은 제목이 사전의 어떤 낱말·나라도 말하지 않아 '기타 경제'로만 남는다
# 경제 관련 주제(GKG V2Themes). 2026-11-25 두 파일에서 실제로 본 코드만. 넓은 코드는 뺐다: EPU_ECONOMY(_HISTORIC)는
# "economy"라는 낱말만, TAX_ECON_PRICE는 "price"만, ECON_WORLDCURRENCIES_*는 금액만 있어도 붙는다. TAX_*의 대부분은
# 세금이 아니라 분류어(TAX_FNCACT 직함, TAX_ETHNICITY 민족)다.
GDELT_POLICY = [   # 정책 주제: 주요국(GDELT_MAJOR) 위치와 함께면 한국 언급 없이도 넣는다
    "ECON_CENTRALBANK", "WB_1235_CENTRAL_BANKS", "EPU_POLICY_CENTRAL_BANK", "EPU_POLICY_FEDERAL_RESERVE",
    "ECON_INTEREST_RATES", "EPU_POLICY_INTEREST_RATES", "EPU_POLICY_INTEREST_RATE", "EPU_CATS_MONETARY_POLICY",
    "EPU_POLICY_MONETARY_POLICY", "WB_444_MONETARY_POLICY",                                   # 중앙은행·금리
    "EPU_CATS_TRADE_POLICY", "ECON_TRADE_DISPUTE", "ECON_FREETRADE", "WB_778_NON_TARIFF_MEASURES",  # 무역정책
    "WB_445_FISCAL_POLICY", "EPU_CATS_FISCAL_POLICY", "EPU_POLICY_FISCAL_POLICY", "WB_1073_FISCAL_STIMULUS_AND_FISCAL_RULES",
    "ECON_BUDGET_DEFICIT", "EPU_POLICY_DEFICIT", "ECON_SOVEREIGN_DEBT", "EPU_CATS_SOVEREIGN_DEBT_CURRENCY_CRISES",  # 재정
]
GDELT_ECON = GDELT_POLICY + [
    "ECON_INFLATION", "WB_442_INFLATION", "ECON_COST_OF_LIVING", "ECON_HOUSING_PRICES",          # 물가
    "ECON_STOCKMARKET", "WB_332_CAPITAL_MARKETS", "ECON_IPO",                                    # 시장
    "ECON_CURRENCY_EXCHANGE_RATE", "ECON_CURRENCY_RESERVES",                                     # 환율
    "ECON_OILPRICE", "ENV_OIL", "ENV_NATURALGAS", "FUELPRICES", "ECON_GASOLINEPRICE", "ECON_DIESELPRICE",
    "WB_2290_OIL_AND_GAS_EXPORT",                                                                # 에너지
    "UNEMPLOYMENT", "WB_2747_UNEMPLOYMENT", "ECON_FOREIGNINVEST",                                 # 고용·투자
]   # 뺀 것: WB_698_TRADE("노조"의 번역 trade union에도 붙는다), WB_1135_CURRENT_ACCOUNT(음주운전 기사에도 붙었다)
# 번역 흐름에서는 원문이 한국어인 기사만(V2.1TRANSLATIONINFO의 srclc). 분석 사전이 한국어·영어뿐이고, 중국어 제목은
# '中'·'日'(11月25日)이 중국·일본 낱말로 잡힌다.
GDELT_LANG = "kor"
GDELT_WON = r"ECON_WORLDCURRENCIES_(\w+_)?WONS?"   # 원화 언급
# 한국 연관: 위치가 한국(FIPS KS), 원화 주제, 제목의 한국 낱말(kedt.news.KOREA_DIRECT), 제목·기관명의 아래 낱말
GDELT_KOREA = (r"\b(South Korea|Seoul|KOSPI|KOSDAQ|Korean won|Bank of Korea|Samsung|SK hynix|Hyundai|Kia Motors|"
               r"LG Electronics|LG Energy|LG Chem|POSCO|Hanwha|Korea Zinc)\b")
GDELT_MAJOR = {"US", "CH", "JA", "GM", "UK", "FR", "IT", "CA"}   # G7과 중국(FIPS 10-4)
# GDELT 위치의 나라 코드(FIPS 10-4) → ISO(kedt.news.GAZETTEER의 나라). 여기 없는 나라의 위치는 지도에 쓰지 않는다.
FIPS = {"KS": "KR", "US": "US", "CH": "CN", "JA": "JP", "GM": "DE", "FR": "FR", "UK": "GB", "RS": "RU", "UP": "UA",
        "IR": "IR", "IS": "IL", "SA": "SA", "TW": "TW", "KN": "KP", "IN": "IN", "BR": "BR", "MX": "MX", "CA": "CA",
        "VM": "VN", "TU": "TR", "IZ": "IQ", "YM": "YE", "AR": "AR", "VE": "VE", "SN": "SG", "SZ": "CH", "AS": "AU",
        "CO": "CO"}
# GDELT 안에서도 빼는 언론사(도메인과 하위 도메인): 이용 조건이 자동 수집이나 AI 이용을 막는 곳(위 SOURCES 주석)
GDELT_BLOCKED = ("yna.co.kr", "yonhapnews.co.kr", "hankyung.com")
# -------------------------------------------------------------------------------------------------------------------
# 연방관보: 요청 2번(관세를 언급한 대통령 문서, 무역대표부 문서), 각각 최신 100건.
FEDREG_QUERIES = [
    [("conditions[type][]", "PRESDOCU"), ("conditions[term]", "tariff")],
    [("conditions[agencies][]", "trade-representative-office-of-united-states")],
]
FEDREG_COMMON = [("order", "newest"), ("per_page", "100")] + [
    ("fields[]", f) for f in ("title", "html_url", "document_number", "signing_date", "publication_date", "subtype")]
REPUBLISHED = r"^[CR]\d+-"  # 정정(C1-)·재게재(R1-) 문서 번호. 원 문서가 따로 있다. (2005~2010년대 E 접두는 원 문서)

# 화면용 한국어 이름. 공식 출처의 category는 출처가 정하고, 뉴스의 category는 kedt.news의 분석이 정한다.
LABELS = {
    "category": {"us_mp": "미국 통화정책", "eu_mp": "유럽 통화정책", "jp_mp": "일본 통화정책", "kr_mp": "한국 통화정책",
                 "energy": "유가·원자재", "trade": "관세·무역", "fx": "환율·외환", "china": "중국 경제",
                 "geo": "지정학·안보", "kr_econ": "국내 경기·물가·고용", "markets": "주식·채권 시장", "general": "기타 경제"},
    "source": {"fed": "미 연준", "ecb": "유럽중앙은행", "boj": "일본은행", "bok": "한국은행", "fedreg": "미 연방관보",
               "gdelt": "GDELT(해외 언론)"},
    # 출처마다 이용 조건 한 문장(2026-11-25에 각 누리집에서 확인. 연방관보는 확인하지 못함)
    "source_note": {
        "fed": "연준 누리집 자료는 공공 영역이라 허락 없이 복제·배포할 수 있고, 출처를 연준으로 밝힌다.",
        "ecb": "ECB 자료는 출처를 ECB로 밝히면 재사용할 수 있다.",
        "boj": "일본은행 누리집 자료는 출처를 밝히면 복제할 수 있다(상업적 이용·이미지 등은 예외).",
        "bok": "한국은행 저작물이다. 공공데이터 목록 밖 정보는 링크로만 쓰고, 그 밖의 이용은 사전 승인을 받으며 출처를 밝힌다.",
        "fedreg": "미국 연방정부 공문서다. 연방관보의 이용 조건 페이지는 확인하지 못했다.",
        "gdelt": "GDELT 데이터는 인용·링크를 달면 자유롭게 쓸 수 있다. 제목은 각 언론사의 것이라 언어 모델에는 보내지 않는다.",
    },
    "kind": {"decision": "정책 결정", "other": "기타", "news": "뉴스"},
    "status": {"auto": "자동 분류", "approved": "승인", "rejected": "기각"},
}
CATEGORIES = tuple(LABELS["category"])
KINDS = ("decision", "other")          # 공식 출처의 종류(kedt.annotate가 제안하는 값)
EVENT_KINDS = tuple(LABELS["kind"])   # event.kind 전부: 공식 둘 + news
STATUSES = tuple(LABELS["status"])
NOTE_KEYS = ("model", "title_ko", "category", "kind", "relevance", "reason")  # event_note(kedt.annotate)에서 돌려줄 열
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
  category  TEXT NOT NULL,      -- LABELS["category"]. 뉴스는 넣을 때의 분석 결과
  kind      TEXT NOT NULL,      -- decision | other | news
  published TEXT NOT NULL,      -- UTC ISO 8601 (YYYY-MM-DDTHH:MM:SSZ)
  title     TEXT NOT NULL,
  url       TEXT NOT NULL,
  country   TEXT NOT NULL,      -- 지도 위치 나라: 중앙은행은 출처 소재지, fedreg는 제목에 미국 아닌 나라가 정확히 하나일 때만 그 나라(없거나 둘 이상이면 US), gdelt는 collect_gdelt가 정한 위치: KR | US | EU | ...
  lat       REAL NOT NULL,      -- 지도용: 위 나라의 좌표(소재지 또는 나라 수도), gdelt는 수집 때 정한 위치(나라 수도 또는 기사 위치)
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

# 이슈마다 1행(kedt.news.analyze). event는 추가 전용이라 분석은 따로 둔다. 다시 분석하려면 행을 지우고 수집을 돌린다.
ANALYSIS_SCHEMA = """
CREATE TABLE IF NOT EXISTS event_analysis (
  id       TEXT PRIMARY KEY,   -- event.id
  cluster  TEXT NOT NULL,      -- 같은 이야기 묶음 = 묶음에서 가장 먼저 분석한 뉴스의 id. 공식 출처는 자기 id
  data     TEXT NOT NULL,      -- analyze 결과 JSON (categories, countries, direction, ..., matched)
  analysed TEXT NOT NULL       -- UTC
)"""
ANALYSIS_INDEX = "CREATE INDEX IF NOT EXISTS event_analysis_cluster ON event_analysis (cluster)"

# 처리한 GDELT 파일(파일마다 1행): 같은 파일은 두 번 처리하지 않는다.
GDELT_SCHEMA = """
CREATE TABLE IF NOT EXISTS gdelt_file (
  name      TEXT PRIMARY KEY,   -- GKG 파일 이름(예: 20261125013000.gkg.csv.zip)
  stream    TEXT NOT NULL,      -- GDELT_STREAMS: en | tr
  rows      INTEGER NOT NULL,   -- 읽은 행
  relevant  INTEGER NOT NULL,   -- 관련 있고(parse_gkg) 중요도 하한을 넘고 지도 위치가 있는 행(링크마다 하나)
  kept      INTEGER NOT NULL,   -- 상한(GDELT_CAP) 안에 들어 저장으로 넘긴 행
  processed TEXT NOT NULL       -- UTC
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


_ECON, _POLICY = set(GDELT_ECON), set(GDELT_POLICY)


def parse_gkg(text):
    """GDELT GKG 2.1 CSV(탭 구분 27열) 텍스트 → (관련 있는 [항목], 읽은 행 수, 건너뛴 수).
    관련: 원문이 영어 또는 한국어(GDELT_LANG)이고, 경제 주제(GDELT_ECON)가 있고, 한국 연관(GDELT_KOREA 주석)이거나
    정책 주제(GDELT_POLICY)와 주요국(GDELT_MAJOR) 위치가 있다.
    건너뜀: 형식이 틀린 행, 제목·링크·시각이 없는 행, 막은 언론사(GDELT_BLOCKED).
    항목에 더하는 것: where = 글에서 처음 나온, FIPS에 있는 나라의 GDELT 위치 (ISO, 위도, 경도) 또는 None
    (collect_gdelt가 제목의 나라를 먼저 쓴다),
    extra = 분석에 넣을 {publisher, gdelt_tone(평균 어조), gdelt_themes(맞은 경제 주제)}. 분석은 제목만 본다."""
    out, rows, skipped = [], 0, 0
    for line in text.splitlines():
        rows += 1
        try:
            f = line.split("\t")
            title = re.search(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", f[26]) if len(f) == 27 else None
            d, domain = f[1], f[3].lower()
            it = title and item(title.group(1), f[4], "%s-%s-%sT%s:%s:%sZ" % (d[:4], d[4:6], d[6:8], d[8:10], d[10:12], d[12:14]))
            if not it or any(domain == b or domain.endswith("." + b) for b in GDELT_BLOCKED):
                skipped += 1
                continue
            themes = {t.split(",")[0] for t in f[8].split(";") if t}
            lang = re.match(r"srclc:(\w+)", f[25])
            if not themes & _ECON or (lang and lang.group(1) != GDELT_LANG):
                continue
            # V2 위치: 종류#이름#나라#ADM1#ADM2#위도#경도#지명ID#글 안의 위치. 글에서 먼저 나온 순서로.
            locs = sorted((int(x[8] or 0), x) for x in (s.split("#") for s in f[10].split(";") if s) if len(x) == 9)
            fips = {x[2] for _, x in locs}
            korea = ("KS" in fips or any(re.fullmatch(GDELT_WON, t) for t in themes)
                     or news.hits(news._DIRECT, it["title"]) or re.search(GDELT_KOREA, it["title"] + ";" + f[13], re.I))
            if not (korea or (themes & _POLICY and fips & GDELT_MAJOR)):
                continue
            where = next(((FIPS[x[2]], float(x[5]), float(x[6])) for _, x in locs if x[2] in FIPS and x[5] and x[6]), None)
            it.update(where=where, extra={"publisher": domain, "gdelt_tone": round(float(f[15].split(",")[0]), 2),
                                          "gdelt_themes": sorted(themes & _ECON)})
        except (ValueError, IndexError):
            skipped += 1
            continue
        out.append(it)
    return out, rows, skipped


def gkg_file(data):
    """lastupdate 파일 바이트 → (GKG 파일 이름, MD5, https 주소). GDELT 서버의 GKG 파일 줄이 없으면 ValueError."""
    for line in data.decode("utf-8", "replace").splitlines():
        p = line.split()
        m = len(p) == 3 and re.match(GDELT_FILE, p[2])
        if m:
            return m.group(1), p[1].lower(), "https://data.gdeltproject.org/gdeltv2/" + m.group(1)
    raise ValueError("lastupdate에 GKG 파일이 없다")


def unzip(data):
    """GKG zip(파일 1개) → 텍스트. 푼 크기가 GDELT_CSV_MAX를 넘으면 ValueError."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if len(names) != 1:
            raise ValueError("GKG zip에 파일이 %d개" % len(names))
        with z.open(names[0]) as f:
            raw = f.read(GDELT_CSV_MAX + 1)
    if len(raw) > GDELT_CSV_MAX:
        raise ValueError("GKG 파일이 %d바이트를 넘는다" % GDELT_CSV_MAX)
    return raw.decode("utf-8", "replace")


def collect_gdelt(con, get):
    """GDELT 두 흐름 → ([항목], 건너뛴 수). 흐름마다 lastupdate가 가리키는 최신 GKG 파일을, gdelt_file에 없을 때만 받아
    (MD5 확인) 메모리에서 읽는다. 관련 있는 행 중 중요도(kedt.news)가 GDELT_MIN 이상인 행을 링크마다 하나로 모아 중요도
    높은 순(같으면 맞은 경제 주제가 많은 순)으로, 제목이 같은 행(여러 지역 신문에 실린 통신 기사)은 처음 것만, GDELT_CAP개.
    지도 위치: 제목이 나라를 말하면 그 나라(kedt.news.position, 수도 좌표), 나라 없는 한국어 제목은 한국(국내 기사:
    kedt.news의 국내 경기 규칙과 같은 판단), 아니면 GDELT 위치, 모두 없으면 뺀다. GDELT의 첫 위치는 본문에서 처음 나온
    곳이라 한국 언론의 국내 기사도 미국·일본에 놓였다(2026-11-25 실행).
    받은 파일은 gdelt_file에 남긴다(파일 하나라도 실패하면 아무것도 남기지 않고 예외: 다음 실행이 다시 받는다)."""
    # ponytail: 파일 기록은 저장(store) 전에 커밋한다. 저장이 실패하면 그 15분치는 잃는다(앱이 꺼져 있던 시간처럼).
    con.execute(GDELT_SCHEMA)
    files, found, skipped = [], {}, 0
    for stream, url in GDELT_STREAMS.items():
        name, md5, zurl = gkg_file(get(url))
        if con.execute("SELECT 1 FROM gdelt_file WHERE name = ?", (name,)).fetchone():
            continue
        data = get(zurl)
        if hashlib.md5(data, usedforsecurity=False).hexdigest() != md5:
            raise ValueError("GDELT 파일 %s의 MD5가 lastupdate와 다르다" % name)
        items, rows, bad = parse_gkg(unzip(data))
        skipped += bad
        relevant = 0
        for it in items:
            a = analysis("gdelt", it, "news")
            c = news.position(a["countries"]) or ("KR" if re.search("[가-힣]", it["title"]) else None)
            it["where"] = (c and (c,) + news.GAZETTEER[c][:2]) or it["where"]
            if it["where"] and a["importance"] >= GDELT_MIN and it["url"] not in found:
                found[it["url"]] = (-a["importance"], -len(it["extra"]["gdelt_themes"]), it["url"], stream, it)
                relevant += 1
        files.append([name, stream, rows, relevant, 0])
    titles = set()
    keep = [k for k in sorted(found.values()) if not (k[4]["title"] in titles or titles.add(k[4]["title"]))][:GDELT_CAP]
    for f in files:
        f[4] = sum(k[3] == f[1] for k in keep)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with con:
        con.executemany("INSERT OR IGNORE INTO gdelt_file VALUES (?, ?, ?, ?, ?, ?)", [f + [now] for f in files])
    return [k[4] for k in keep], skipped


def classify(source, it):
    """뉴스 출처는 'news'. 공식 출처는 DECISION 규칙에 맞고 NOT_DECISION 규칙에 맞지 않으면 'decision', 아니면 'other'."""
    if SOURCES[source][0] is None:
        return "news"
    text = "%s: %s" % (it["subtype"], it["title"]) if source == "fedreg" else it["title"]
    hit = [bool(rule and re.search(rule, text, re.I)) for rule in (DECISION[source], NOT_DECISION.get(source))]
    return "decision" if hit == [True, False] else "other"


def fetch(url):
    """GET 1번, 재시도 없음. 상한(GDELT GKG zip은 GDELT_ZIP_MAX, 나머지는 MAX_BYTES)을 넘는 응답은 예외.
    같은 사이트에는 PAUSE초 간격을 둔다."""
    limit = GDELT_ZIP_MAX if re.match(GDELT_FILE, url) else MAX_BYTES
    host = urllib.parse.urlsplit(url).netloc
    wait = _last.get(host, -PAUSE) + PAUSE - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = r.read(limit + 1)
    finally:
        _last[host] = time.monotonic()
    if len(data) > limit:
        raise ValueError("응답이 %d바이트를 넘는다" % limit)
    return data


def collect(source, get=fetch, con=None):
    """출처 하나 → ([항목], 건너뛴 수). gdelt는 처리한 파일을 con(gdelt_file)에서 본다(collect_gdelt).
    요청 하나라도 실패하면 그 출처 전체가 실패다(다음 실행이 따라잡는다)."""
    if source == "gdelt":
        return collect_gdelt(con, get)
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
    """항목 하나의 kedt.news 분석 + 항목의 extra(GDELT: publisher, gdelt_tone, gdelt_themes).
    공식 출처는 출처의 category를 사전 점수로 더한다."""
    return dict(news.analyze(it["title"], it.get("desc", ""), SOURCES[source][0], kind), **it.get("extra", {}))


# 지도 위치를 제목이 가리키는 상대국(하나일 때만)에 두는 공식 출처. 연방관보는 발표 주체가 늘 미국이라 소재지는 정보가 없다.
# 나머지 공식 출처(중앙은행)는 늘 출처 소재지.
TARGETED = {"fedreg"}


def place(source, countries, where=None):
    """지도 위치 (나라, 위도, 경도). 중앙은행은 늘 그 소재지(제목이 다른 나라를 말해도 그 나라는
    분석의 countries에 남는다). TARGETED(연방관보)는 제목에 나온 소재지 아닌 나라가 정확히 하나일 때만 그 나라의
    수도 좌표(둘 이상이면 어느 한 나라의 이슈가 아니다). 없거나 둘 이상이면 소재지. 소재지가 없는 출처(gdelt)는 collect_gdelt가 정한 항목의 위치(where)를 그대로."""
    _, home, lat, lon, _ = SOURCES[source]
    if not home:
        return tuple(where)
    others = [c for c in countries if c != home]
    c = others[0] if source in TARGETED and len(others) == 1 else home
    return (home, lat, lon) if c == home else (c,) + news.GAZETTEER[c][:2]


def fix_places(con):
    """저장된 공식 출처 행의 지도 위치를 지금 규칙(place)의 위치로 맞춘다: 중앙은행은 소재지, TARGETED는 저장된 분석
    (event_analysis)의 countries로 계산한 나라. 분석이 없거나 읽을 수 없는(깨진 JSON, countries 없음, 사전에 없는 나라) TARGETED 행, gdelt, SOURCES에 없는 출처(RETIRED)의 행은 그대로.
    여러 번 돌려도 같은 결과, 트랜잭션 하나. → 고친 행 수."""
    con.execute(ANALYSIS_SCHEMA)
    rows = con.execute("SELECT e.id, e.source, e.country, e.lat, e.lon, a.data FROM event e"
                       " LEFT JOIN event_analysis a ON a.id = e.id WHERE e.source IN (%s)"
                       % ",".join("?" * len(SOURCES)), list(SOURCES)).fetchall()
    moved = []
    for id_, source, *now, data in rows:
        if not SOURCES[source][1] or (source in TARGETED and data is None):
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
    (트랜잭션은 호출한 쪽). 뉴스는 앞뒤 48시간의 뉴스와 같은 이야기로 묶는다(kedt.news.clusters). 공식 출처는 자기 id."""
    con.execute(ANALYSIS_SCHEMA)
    con.execute(ANALYSIS_INDEX)
    rows = list({r[0]: r for r in rows}.values())
    fresh = [(i, p, t) for i, s, p, t, _ in rows if SOURCES[s][0] is None]
    cluster = {}
    if fresh:
        span = datetime.timedelta(hours=news.WINDOW_HOURS)
        lo = (news.when(min(r[1] for r in fresh)) - span).strftime("%Y-%m-%dT%H:%M:%SZ")
        hi = (news.when(max(r[1] for r in fresh)) + span).strftime("%Y-%m-%dT%H:%M:%SZ")
        pool = con.execute("SELECT e.id, e.published, e.title, a.cluster FROM event e JOIN event_analysis a ON a.id = e.id"
                           " WHERE e.kind = 'news' AND e.published BETWEEN ? AND ?", (lo, hi)).fetchall()
        cluster = news.clusters(fresh, pool)
    con.executemany("INSERT INTO event_analysis VALUES (?, ?, ?, ?) ON CONFLICT(id) DO NOTHING",
                    [(i, cluster.get(i, i), json.dumps(a, ensure_ascii=False), analysed) for i, _, _, _, a in rows])


def store(con, source, items, fetched):
    """새 항목만 넣고 넣은 수를 돌려준다. 이미 있는 id는 그대로 둔다(제목·fetched·status 보존).
    분석(event_analysis)이 없는 항목은 분석해 넣는다. 뉴스의 category는 분석에서, 지도 위치는 place가 정한다."""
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
        rows.append((id_, source, SOURCES[source][0] or a["categories"][0]["id"], kind, it["published"], it["title"],
                     it["url"]) + place(source, a["countries"], it.get("where")) + (fetched,))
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
    notes = [(id_, source, published, title, analysis(source, {"title": title}, kind)) for id_, source, kind, published, title in rows]
    with con:
        save_analysis(con, notes, now)
    return len(notes)


def has(con, table):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


def events(con, category=None, kind=None, since=None, limit=300, status=None, include_retired=False, id=None):
    """event 행을 최신순 dict 목록으로. since(날짜 또는 ISO 시각) 이후 게재분만, 최대 limit개. id를 주면 그 행만(없으면 빈 목록).
    RETIRED 출처의 행은 include_retired=True일 때만.
    행마다 note: LLM 제안(kedt.annotate의 event_note, NOTE_KEYS) dict, 없거나 event_note 테이블이 없으면 None.
    analysis: kedt.news 분석 dict + cluster(묶음 id)·cluster_size(묶음의 항목 수), 아직 없으면 None."""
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
    noted, analysed = has(con, "event_note"), has(con, "event_analysis")
    extra = [("n." + k) if noted else "NULL" for k in NOTE_KEYS] + (
        ["a.data", "a.cluster", "(SELECT COUNT(*) FROM event_analysis b WHERE b.cluster = a.cluster)"] if analysed
        else ["NULL"] * 3)
    cur = con.execute("SELECT e.*, " + ", ".join(extra) + " FROM event e"
                      + (" LEFT JOIN event_note n ON n.id = e.id" if noted else "")
                      + (" LEFT JOIN event_analysis a ON a.id = e.id" if analysed else "")
                      + (" WHERE " + " AND ".join(where) if where else "")
                      + " ORDER BY e.published DESC, e.id LIMIT ?", args + [limit])
    k = len(cur.description) - len(extra)
    cols = [c[0] for c in cur.description][:k]
    return [dict(zip(cols, r[:k]), note=dict(zip(NOTE_KEYS, r[k:-3])) if r[k] is not None else None,
                 analysis=dict(json.loads(r[-3]), cluster=r[-2], cluster_size=r[-1]) if r[-3] is not None else None)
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
        if r["error"] is None and not r["fetched"]:   # gdelt: 새 파일이 없거나 관련 행 0. 확인 시각만, 수는 그대로
            con.execute("UPDATE event_run SET ran = ?, error = NULL WHERE source = ?", (ran, r["source"]))
        elif r["error"] is None:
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
    """분석이 없는 기존 행을 채우고(analyse_missing), 공식 출처 행의 지도 위치를 지금 규칙으로 맞추고(fix_places) 모든 출처를 1번씩 받아 저장하고 event_run에 기록.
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
            items, skipped = collect(source, get, con)
            if not items and source != "gdelt":   # gdelt는 새 파일이 없으면 0개가 정상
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
