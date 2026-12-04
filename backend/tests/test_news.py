"""뉴스 규칙 분석·저장·자동 수집 점검 (네트워크 없음, 메모리 DB).

공식 출처(연준·ECB·일본은행·한국은행·미 연방관보)의 제목은 실제로 본 것이다. 한국어 뉴스 제목과 영어 뉴스 제목은 기사 제목
형식대로 지어낸 것이다(실제 기사가 아니다). ※ 표시는 규칙의 경계를 보이려고 만든 짧은 제목.
실행: cd backend && .venv/bin/python -B tests/test_news.py
"""
import os
import sqlite3
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kedt import ingest, issues, news, refresh  # noqa: E402
from kedt.news import analyze, clusters, countries, grams, jaccard, position  # noqa: E402

# 한국어 보도자료 RSS 형식(한국은행 피드처럼 CDATA 제목·설명, +0900 날짜, dc 이름공간). 항목은 지어낸 것
KR_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
 <channel>
  <title><![CDATA[보도자료]]></title>
  <item>
   <title><![CDATA[[외환] 원/달러 환율 3.1원 내린 1,347.5원(15:30 기준가)]]></title>
   <link>https://example.kr/news/1</link>
   <pubDate>Tue, 24 Nov 2026 15:30:00 +0900</pubDate>
   <dc:creator>담당 부서</dc:creator>
   <description><![CDATA[<p>원/달러 환율이 <b>하락</b>했다.</p>]]></description>
  </item>
  <item>
   <title><![CDATA[日증시, 반도체주 강세에 급등…닛케이지수 2.8%↑(종합)]]></title>
   <link>https://example.kr/news/2</link>
   <pubDate>Wed, 25 Nov 2026 00:05:12 +0900</pubDate>
  </item>
 </channel>
</rss>""".encode("utf-8")


def raises(fn, *args, exc=Exception):
    try:
        fn(*args)
    except exc:
        return
    raise AssertionError("%s가 나야 한다" % exc.__name__)


def test_parse_korean_rss():
    items, skipped = issues.parse_feed(KR_RSS)
    assert skipped == 0
    assert [(x["title"], x["url"], x["published"]) for x in items] == [
        ("[외환] 원/달러 환율 3.1원 내린 1,347.5원(15:30 기준가)", "https://example.kr/news/1", "2026-11-24T06:30:00Z"),  # KST
        ("日증시, 반도체주 강세에 급등…닛케이지수 2.8%↑(종합)", "https://example.kr/news/2", "2026-11-24T15:05:12Z")], items
    assert items[0]["desc"] == "원/달러 환율이 하락 했다." and news.clean("<p>a <b>b</b></p>") == "a b"   # 태그를 뺀다


def db():
    con = sqlite3.connect(":memory:")
    con.execute(issues.SCHEMA)
    return con


def gdelt_items(rows, where=("KR", 37.5665, 126.978)):
    """(제목, 링크 번호, ISO 시각) → gdelt 항목(collect_gdelt가 돌려주는 모양: 위치와 분석에 넣을 extra가 있다)."""
    return [{"title": t, "url": "https://news.example/%d" % n, "published": p, "subtype": "", "desc": "",
             "where": where, "extra": {"publisher": "news.example", "gdelt_tone": -1.5, "gdelt_themes": ["ECON_STOCKMARKET"]}}
            for t, n, p in rows]


def test_store_news_rows():
    """뉴스 행: kind news, category = 분석의 첫 category, 지도 위치 = 항목의 위치, 언론사·어조·주제는 분석에.
    설명은 DB 어디에도 없다."""
    con = db()
    items = gdelt_items([("日증시, 반도체주 강세에 급등…닛케이지수 2.8%↑(종합)", 1, "2026-11-24T15:05:12Z"),
                         ("유통업체 A사, 준법경영 국제표준 인증 갱신", 2, "2026-11-24T15:05:12Z")])
    items[0].update(desc="비밀설명문구 일본 증시가 급등했다.", where=("JP", 35.0, 139.0))
    assert issues.store(con, "gdelt", items, "2026-11-25T00:00:00Z") == 2
    assert issues.store(con, "gdelt", items, "2026-11-25T00:10:00Z") == 0                         # 같은 링크는 한 행
    rows = con.execute("SELECT kind, category, country, lat, lon, title FROM event ORDER BY url").fetchall()
    assert rows == [("news", "markets", "JP", 35.0, 139.0, items[0]["title"]),
                    ("news", "general", "KR", 37.5665, 126.978, items[1]["title"])], rows
    assert "비밀설명문구" not in "\n".join(con.iterdump())                                         # 설명은 저장하지 않는다
    e = {x["title"]: x["analysis"] for x in issues.events(con)}
    assert [e[x["title"]]["categories"][0]["id"] for x in items] == ["markets", "general"]
    a = e[items[0]["title"]]
    assert a["direction"] == "up" and a["countries"] == ["JP"]
    assert (a["publisher"], a["gdelt_tone"], a["gdelt_themes"]) == ("news.example", -1.5, ["ECON_STOCKMARKET"])


# ---- 분류: category마다 맞아야 하는 제목 2개 이상, 맞으면 안 되는 제목 1개 이상 (공식 출처는 prior 없이 제목만) ----
CATEGORY_CASES = {
    "us_mp": (["미국 연은 다수, 내달 회의서 금리인상 지지", "Federal Reserve issues FOMC statement"],
              ["美 소비심리지수 석달 만에 반등…연말 소비 기대"]),
    "eu_mp": (["ECB expands acceptance of DLT-based assets as eligible Eurosystem collateral",
               "Philip R. Lane: The practice and science of monetary policy communication: the ECB experience"],
              ["EU, 회원국 3곳에 재정적자 시정 권고"]),
    "jp_mp": (["Statement by Governor UEDA concerning the Bank's Semiannual Report on Currency and Monetary Control "
               "(Committee on Financial Affairs, Senate)", "Japanese Government Bonds Held by the Bank of Japan"],
              ["日증시, 반도체주 강세에 급등…닛케이지수 2.8%↑(종합)"]),
    "kr_mp": (["채권 전문가 과반 \"다음 금통위서 기준금리 인상 예상\"", "통화정책방향(2026.10.22)",
               "이창용 \"성장 둔화 우려…통화정책 유연하게 운용\""],
              ["[게시판] 신한은행, 중소기업 금융지원 협약 체결"]),                # '신한은행'의 '한은'
    "energy": (["산업부 \"겨울철 원유 도입 물량 충분히 확보\"", "\"석유 가격 상한제, 효과 있었지만 출구전략 고민해야\""],
               ["\"석유화학 구조조정, 설비 감축보다 고부가 제품 전환이 먼저\""]),     # '석유화학'의 '석유'
    "trade": (["\"美USTR, 이르면 다음주 '철강 관세' 조사 결과 발표\"(종합)",
               "Adjusting Imports of Robotics, Industrial Machinery, and Their Parts and Components Into the United States",
               "한국 수출, 3분기 연속 증가…반도체가 성장 견인", "US ready to slap tariffs on steel imports from 12 countries"],
              ["로봇 업체 A사, 스타트업 투자 계획 철회…\"조건 안 맞아\"(종합)"]),
    "fx": (["[외환] 원/달러 환율 3.1원 내린 1,347.5원(15:30 기준가)", "환율, 위험선호 회복에 하락…3.1원 내린 1,347.5원"],
           ["국고채 금리 일제히 상승…3년물 연 2.910%"]),
    "china": (["\"中 상하이 고위 관료 조사 착수\"…부패 연루 가능성", "中, 양자기술 표준화 TF 출범…첨단산업 주도권 경쟁"],
              ["대만 증시, AI 기대감에 5% 급등…TSMC 상한가(종합)"]),
    "geo": (["이스라엘, 가자지구 공습…하마스 지휘관 사망", "호르무즈 해협서 유조선 피격…해상 긴장 고조",
             "Implementing the Lindsey O. Graham Sanctioning Russia and Iran Act of 2026"],
            ["AI 해킹 우려에 사이버 보안업계 인수합병 활발"]),                     # '보안' ≠ '안보'
    "kr_econ": (["기업 체감경기 두달 연속 악화…내수기업 부진", "노동부·지자체, 지역 청년 일자리 창출 협력",
                 "South Korea inflation slows to 2.1% in October"],
                ["아르헨티나 경제, 두 분기 연속 역성장…경기침체 진입",             # 외국만 언급: 국내 경기가 아니다
                 "경기도, 도내 숲길 정비 사업 착수",                                 # '경기도'의 '경기'
                 "Shock as inflation soars to three-year high of 4.9 per cent"]),   # 한글 없음 + 한국 언급 없음: 그 나라 이야기
    "markets": (["[코스피] 41.20p(1.05%) 오른 3,962.18(장종료)", "뉴욕증시, 기술주 반락 속 혼조…나스닥 1.2%↓(종합)",
                 "Seoul shares open sharply lower on tech losses"],
                ["한 지방자치단체, 골목형 상점가 2곳 추가 지정"]),
    "general": (["유통업체 A사, 준법경영 국제표준 인증 갱신", "신설 한강 다리 이름 공모 결과 발표"],
                ["[코스피] 41.20p(1.05%) 오른 3,962.18(장종료)"]),
}


def top(title, desc=""):
    return analyze(title, desc)["categories"][0]["id"]


def test_categories():
    assert set(CATEGORY_CASES) == set(news.CATEGORIES) and set(news.CATEGORIES) == set(issues.CATEGORIES)
    for cat, (yes, no) in CATEGORY_CASES.items():
        assert len(yes) >= 2 and len(no) >= 1
        for t in yes:
            assert top(t) == cat, (cat, t, analyze(t)["categories"])
        for t in no:
            assert top(t) != cat, (cat, t, analyze(t)["categories"])


def test_scores_and_prior():
    """제목 2점, 설명에서만 1점(용어마다 한 번). 공식 출처는 출처 category에 PRIOR점."""
    a = analyze("환율, 위험선호 회복에 하락…3.1원 내린 1,347.5원")
    assert a["categories"] == [{"id": "fx", "score": 2}], a
    b = analyze("환율, 위험선호 회복에 하락…3.1원 내린 1,347.5원", "외환시장 마감 무렵 하락폭 확대")
    assert b["categories"] == [{"id": "fx", "score": 3}], b
    assert analyze("Monetary policy decisions")["categories"] == [{"id": "general", "score": 0}]
    assert analyze("Monetary policy decisions", prior="eu_mp")["categories"] == [{"id": "eu_mp", "score": news.PRIOR}]
    assert analyze("Holding the Twenty-fifth Round of the \"Bond Market Group\" Meetings", prior="jp_mp")["direction"] is None


def test_countries():
    """한국어 약칭(美·中·日·韓·北·러), 중앙은행 이름, 부분 일치 함정."""
    cases = [
        ("美 '철강 관세' 이르면 오늘 발표…외신 \"韓 15% 유지 예상\"(종합2보)", ["US", "KR"], "US"),
        ("中, 시진핑 방미 앞두고 대미 희토류 수출통제 유예 연장", ["CN"], "CN"),                # '방미'·'대미'는 미국이 아니다
        ("日증시, 반도체주 강세에 급등…닛케이지수 2.8%↑(종합)", ["JP"], "JP"),
        ("EU행 한국산 전기차 수출 연간 5만대로 제한", ["EU", "KR"], "EU"),
        ("한중일·아세안, 다음주 일본 오사카서 역내 금융협력 논의", ["JP", "KR", "CN"], "JP"),
        ("영국 재무부 \"北 제재회피 연루 법인 조사 중\"", ["GB", "KP"], "GB"),
        ("푸틴 \"러 원유 수출 어려워\"…우크라 공격에 보복 예고", ["RU", "UA"], "RU"),
        ("Federal Reserve issues FOMC statement", ["US"], "US"),
        ("ECB expands acceptance of DLT-based assets as eligible Eurosystem collateral", ["EU"], "EU"),
        ("Japanese Government Bonds Held by the Bank of Japan", ["JP"], "JP"),
        ("채권 전문가 과반 \"다음 금통위서 기준금리 인상 예상\"", ["KR"], "KR"),                # 한국 밖이 없으면 KR
        ("Notice of Action: Brazil's Acts, Policies, and Practices Related to Digital Trade", ["BR"], "BR"),
        ("North Korea test-fires missile as sanctions tighten", ["KP"], "KP"),                   # North Korea는 KR이 아니다
        ("Seoul shares open sharply lower on US tech losses", ["KR", "US"], "US"),
        ("유통업체 A사, 준법경영 국제표준 인증 갱신", [], None),                                  # 없음 → 출처 위치
    ]
    for title, want, pos in cases:
        got = countries(title)
        assert got == want, (title, got)
        assert position(got) == pos, (title, position(got))
    for trap in ("신한은행 예금 금리", "그것이란 무엇인가", "미분양 아파트", "핵심광물 공급망", "tell us more", "참가자 모집",
                 "中企 수출 지원"):
        assert countries(trap) == [], (trap, countries(trap))
    assert countries("U.S. tariffs") == ["US"] and countries("Fed holds") == ["US"]
    assert top("핵심광물 공급망") != "geo" and top("美 추가 제재에 이란 화폐 가치 급락…암시장 환율 치솟아") == "geo"


def test_direction_and_tone():
    cases = [   # (제목, prior, 방향, 낱말)
        ("채권 전문가 과반 \"다음 금통위서 기준금리 인상 예상\"", None, "up", "인상"),
        ("미국 연은 다수, 내달 회의서 금리인상 지지", None, "up", "인상"),
        ("※ 한은, 기준금리 연 2.50%로 동결", None, "hold", "동결"),
        ("※ Fed cuts interest rates by a quarter point", None, "down", "인하"),
        ("Federal Reserve issues FOMC statement", "us_mp", None, None),                       # 말하지 않으면 없음
        ("Imposing a Temporary Import Surcharge To Address Fundamental International Payments Problems", "trade", "up", "부과"),
        ("Imposing Additional Duties To Offset Canadian Discrimination Against the Commerce of the United States With "
         "Respect to Dairy", "trade", "up", "부과"),
        ("Ending Certain Tariff Actions", "trade", "down", "철회"),
        ("Temporary Suspension of Additional Duties To Offset Canadian Discrimination Against the Commerce of the "
         "United States With Respect to Alcoholic Beverages, Dairy, and Motor Vehicles", "trade", "down", "유예"),
        ("Suspending Duty-Free De Minimis Treatment for All Countries", "trade", None, None),     # 면세 중단 ≠ 관세 유예
        ("美 '철강 관세' 이르면 오늘 발표…외신 \"韓 15% 유지 예상\"(종합2보)", None, "hold", "유지"),
        ("US ready to slap tariffs on steel imports from 12 countries", None, "up", "부과"),
        ("※ OPEC+ announces surprise oil output cuts", None, "down", "감산"),
        ("※ OPEC+, 내달 하루 41만 배럴 증산 합의", None, "up", "증산"),
        ("[특징주] 전날 급등한 반도체주, 5% 급락…상승분 반납", None, "down", "급락"),           # 제목의 뒤쪽 서술어
        ("뉴욕증시, 기술주 급등 후 차익실현에 혼조…나스닥 1.5%↓", None, "down", "하락"),
        ("대만 증시, AI 기대감에 5% 급등…TSMC 상한가(종합)", None, "up", "급등"),
        ("환율, 위험선호 회복에 하락…3.1원 내린 1,347.5원", None, "down", "하락"),
        ("유통업체 A사, 준법경영 국제표준 인증 갱신", None, None, None),
    ]
    for title, prior, way, word in cases:
        a = analyze(title.lstrip("※ "), prior=prior)
        assert (a["direction"], a["direction_label"]) == (way, word), (title, a)
    assert analyze("미국 연은 다수, 내달 회의서 금리인상 지지")["tone"] == "hawkish"
    assert analyze("이창용 \"추가 인하 시사\"…완화 기조 유지")["tone"] == "dovish"                # ※
    assert analyze("Federal Reserve issues FOMC statement")["tone"] is None
    assert analyze("환율 급등에 긴축 우려")["tone"] is None                                       # 중앙은행 category가 아니면 어조 없음


def test_korea_and_importance():
    assert analyze("한국 수출, 3분기 연속 증가…반도체가 성장 견인")["korea"] == 2
    assert analyze("통화정책방향(2026.10.22)", prior="kr_mp", kind="decision")["korea"] == 2
    assert analyze("증권사 \"반도체 업황 회복, 삼성전자·SK하이닉스 저평가 해소 촉매\"")["korea"] == 1   # 수출 업종
    assert analyze("싱가포르, 첨단 반도체 우회 수출 단속 강화")["korea"] == 1
    assert analyze("뉴욕증시 혼조", "코스피 영향은 제한적이라는 분석")["korea"] == 1                    # 설명에만
    assert analyze("아르헨티나 경제, 두 분기 연속 역성장…경기침체 진입")["korea"] == 0
    # 영어 제목: South Korea·Seoul·the won은 한국, North Korea와 동사 won은 아니다
    assert analyze("South Korea's exports rise for third month")["korea"] == 2
    assert analyze("Korean won slides to two-week low against the dollar")["korea"] == 2
    assert analyze("Seoul shares open sharply lower on tech losses")["korea"] == 2
    assert analyze("North Korea test-fires missile as sanctions tighten")["korea"] == 0
    assert analyze("Labour won the vote on the budget plan")["korea"] == 0
    bok = analyze("통화정책방향(2026.10.22)", prior="kr_mp", kind="decision")["importance"]
    fx = analyze("[외환] 원/달러 환율 3.1원 내린 1,347.5원(15:30 기준가)")["importance"]
    plain = analyze("유통업체 A사, 준법경영 국제표준 인증 갱신")["importance"]
    assert bok == 75 and fx == 75 and plain == 5, (bok, fx, plain)
    assert analyze("[표] 코스피 지수선물 시세표")["importance"] <= 10                                  # 표·게시판은 10 이하
    assert analyze("[게시판] 지방은행 B사, 공공기관과 주거래 은행 협약")["importance"] <= 10
    for t in [t for yes, no in CATEGORY_CASES.values() for t in yes + no]:
        a = analyze(t, "설명: " + t, prior="kr_mp", kind="decision")
        assert 0 <= a["importance"] <= 100 and a["korea"] in (0, 1, 2) and len(a["matched"]) <= 5
        assert analyze(t) == analyze(t)                                                           # 결정적
    assert analyze("미국 연은 다수, 내달 회의서 금리인상 지지")["matched"] == ["연은", "인상"]


# 같은 이야기(지어낸 쌍, 실제로 본 형식): 고쳐 쓴 제목은 묶이고, 같은 주제의 다른 기사는 따로
SAME = [("\"美USTR, 이르면 다음주 '철강 관세' 조사 결과 발표\"(종합)",
         "[속보] \"美USTR, 다음주 '철강 관세' 조사결과 발표\" < WSJ>"),                         # 0.76
        ("중동 한 도시 고층 빌딩, 경보 없이 또 피격…부상자 발생(종합)",
         "중동 한 도시 고층 빌딩, 일주일 만에 또 피격…\"경보 안 울려\""),                         # 0.37
        ("환율, 위험선호 회복에 하락…3.1원 내린 1,347.5원", "[외환] 원/달러 환율 3.1원 내린 1,347.5원(15:30 기준가)"),  # 0.44
        ("내달부터 EU행 한국산 전기차 무관세 5만대로 제한(종합)", "EU행 한국산 전기차 수출 연간 5만대로 제한"),               # 0.50
        ("Thomas Smith indicted on federal fraud charges", "Thomas Smith, ex-bank chief, indicted on federal fraud charges")]
DIFFERENT = [("코스피, 3%대 급락에 매도 사이드카…반도체주 4%대 하락", "코스피 2%대 반등…외국인 '사자'에 상승폭 확대"),   # 0.06
             ("코스피, 3%대 급락에 매도 사이드카…반도체주 4%대 하락", "[속보] 코스피 3%대로 낙폭 확대…매도 사이드카 발동"),  # 0.31
             ("준법감시위 \"주주환원 결정, 준법 위반 아냐\"(종합)", "준법감시위원장 \"주주환원 이해상충 논란 신중히 검토\""),  # 0.24
             ("美 '철강 관세' 이르면 오늘 발표…외신 \"韓 15% 유지 예상\"(종합2보)",
              "\"美USTR, 이르면 다음주 '철강 관세' 조사 결과 발표\"(종합)"),                          # 0.18
             ("Fed holds rates steady as inflation cools", "Oil prices rise as supply concerns grow")]


def test_similarity_threshold():
    for a, b in SAME:
        assert jaccard(grams(a), grams(b)) >= news.SAME_STORY, (a, b, jaccard(grams(a), grams(b)))
    for a, b in DIFFERENT:
        assert jaccard(grams(a), grams(b)) < news.SAME_STORY, (a, b, jaccard(grams(a), grams(b)))
    assert grams("[속보] 코스피 급락(종합)") == grams("코스피 급락 < WSJ>") and grams("") == grams("!") == set()


def test_clusters():
    t0, later, far = "2026-11-24T01:00:00Z", "2026-11-24T05:00:00Z", "2026-11-27T05:00:00Z"
    a, b = SAME[1]
    c, d = DIFFERENT[0]
    got = clusters([("2", later, b), ("1", t0, a), ("3", later, c), ("4", later, d), ("5", far, a)], [])
    assert got == {"1": "1", "2": "1", "3": "3", "4": "4", "5": "5"}, got                       # 48시간 밖은 따로
    assert clusters([("9", later, SAME[0][1])], [("0", t0, SAME[0][0], "c0")]) == {"9": "c0"}     # 기존 묶음에 붙는다
    con = db()                                                                                     # DB: 묶음 id와 크기
    issues.store(con, "gdelt", gdelt_items([(a, 1, "2026-11-24T01:00:00Z"), (c, 3, "2026-11-24T05:00:00Z")]),
                 "2026-11-24T05:00:00Z")
    issues.store(con, "gdelt", gdelt_items([(b, 2, "2026-11-24T05:00:00Z")]), "2026-11-24T06:00:00Z")
    e = {x["title"]: x["analysis"] for x in issues.events(con)}
    assert e[a]["cluster"] == e[b]["cluster"] and e[a]["cluster_size"] == e[b]["cluster_size"] == 2
    assert e[c]["cluster"] != e[a]["cluster"] and e[c]["cluster_size"] == 1


def test_analyse_missing():
    """분석 전에 넣은 행: 제목으로 분석만 하고 event 열은 그대로 둔다. 두 번째 호출은 0."""
    con = db()
    rows = [("a" * 16, "fedreg", "trade", "other", "2026-11-01T00:00:00Z",
             "Implementing the Lindsey O. Graham Sanctioning Russia and Iran Act of 2026", "https://x.org/1", "US",
             38.9072, -77.0369, "2026-11-24T00:00:00Z", "approved"),
            ("b" * 16, "bok", "kr_mp", "decision", "2026-10-22T01:00:00Z", "통화정책방향(2026.10.22)", "https://x.org/2",
             "KR", 37.5665, 126.978, "2026-11-24T00:00:00Z", "auto")]
    con.executemany("INSERT INTO event VALUES (%s)" % ",".join("?" * 12), rows)
    assert issues.analyse_missing(con) == 2 and issues.analyse_missing(con) == 0
    assert con.execute("SELECT * FROM event ORDER BY id").fetchall() == rows
    e = {x["id"]: x for x in issues.events(con)}
    assert e["a" * 16]["category"] == "trade" and e["a" * 16]["analysis"]["categories"][0]["id"] == "geo"
    assert e["a" * 16]["analysis"]["countries"][0] == "RU"                                          # 언급 국가는 분석에 남는다
    assert e["b" * 16]["analysis"]["korea"] == 2 and e["b" * 16]["analysis"]["cluster"] == "b" * 16


def test_place_target_country():
    """연방관보: 미국 아닌 나라가 정확히 하나일 때만 그 나라, 아니면 소재지. 중앙은행은 늘 소재지, gdelt는 where."""
    us, kr = ("US", 38.9072, -77.0369), ("KR",) + tuple(news.GAZETTEER["KR"][:2])
    for countries, want in ((["US", "KR"], "KR"), (["US", "CA"], "CA"), (["CN"], "CN"), (["US", "MX", "CA"], "US"),
                            (["RU", "IR"], "US"), (["KR", "CN"], "US"), (["US"], "US"), ([], "US")):
        assert issues.place("fedreg", countries)[0] == want, countries
    assert issues.place("fedreg", ["US"]) == us and issues.place("fedreg", ["US", "KR"]) == kr
    assert issues.place("fed", ["KR", "CN"]) == us and issues.place("bok", ["US"])[0] == "KR"
    assert issues.place("gdelt", ["US"], ("JP", 35.0, 139.0)) == ("JP", 35.0, 139.0)


def test_place_rules_and_fix_places():
    """중앙은행은 다른 나라를 말해도 소재지, 연방관보는 상대국이 하나면 그 나라(미국이 먼저여도, 한국만이면 KR), 없거나 둘 이상이면 미국,
    gdelt는 항목의 위치. fix_places는 지금 규칙의 위치로 맞추고(분석 없는 연방관보·gdelt·RETIRED 행은 그대로) 두 번째는 0.
    수집 실행이 부른다."""
    con = db()
    pub = "2026-11-01T00:00:00Z"
    fr = lambda n, title: issues.store(con, "fedreg", [{"title": title, "url": "https://x.org/%d" % n, "published": pub,
                                                        "subtype": ""}], "2026-11-24T00:00:00Z")
    fr(1, "Section 301 Investigation of Vietnam's Acts, Policies, and Practices Related to Digital Trade")
    fr(2, "Fiscal Year 2027 Tariff-Rate Quota Allocations")                      # 나라 없음
    fr(3, "Adjusting Imports from the United States and Canada")                 # 미국이 먼저여도 상대국
    fr(4, "Notice on Korea Steel Imports")                                       # 한국만
    fr(6, "Implementing the U.S.-Korea Strategic Trade and Investment Deal")      # 한국도 상대국이 된다
    issues.store(con, "bok", [{"title": "미국 연준 통화정책 관련 통화정책방향(2026.11.26)", "url": "https://x.org/5",
                               "published": "2026-11-26T01:00:00Z", "subtype": ""}], "2026-11-26T00:00:00Z")
    issues.store(con, "gdelt", gdelt_items([("일본 증시가 급등했다", 2, "2026-11-24T05:00:00Z")], where=("JP", 35.0, 139.0)),
                 "2026-11-24T06:00:00Z")
    pos = lambda: {r[0]: r[1:] for r in con.execute("SELECT title, country, lat, lon FROM event")}
    got = pos()
    by = lambda start: next(v for k, v in got.items() if k.startswith(start))
    assert by("Section 301")[0] == "VN" and by("Section 301")[1:] == tuple(news.GAZETTEER["VN"][:2])
    assert by("Fiscal")[0] == "US" and by("Adjusting")[0] == "CA" and by("Notice on Korea")[0] == "KR"
    assert by("Implementing")[0] == "KR"
    assert by("미국 연준") == ("KR", 37.5665, 126.978)                                       # 중앙은행: 미국을 말해도 소재지
    assert by("일본 증시")[0] == "JP"
    assert "VN" in next(x for x in issues.events(con) if x["title"].startswith("Section"))["analysis"]["countries"]
    vn, us = by("Section 301"), (("US", 38.9072, -77.0369))
    with con:                                                                   # 옛 규칙·지난 수정으로 어긋난 행, RETIRED 행
        con.execute("UPDATE event SET country = 'US', lat = 38.9072, lon = -77.0369 WHERE title LIKE 'Section 301%'")   # (a)
        con.execute("UPDATE event SET country = 'US', lat = 38.9072, lon = -77.0369 WHERE source = 'bok'")               # (b)
        con.execute("UPDATE event SET lat = 0 WHERE title LIKE 'Fiscal%'")                                             # (c) 나라만 맞다
        con.execute("INSERT INTO event VALUES ('%s', 'yna', 'markets', 'news', '2026-11-02T00:00:00Z', '옛 행', "
                    "'https://old.example/1', 'US', 38.9072, -77.0369, '2026-11-24T00:00:00Z', 'auto')" % ("c" * 16))
        con.execute("INSERT INTO event VALUES ('%s', 'fedreg', 'trade', 'other', '2026-11-02T00:00:00Z', 'China 분석 전', "
                    "'https://x.org/9', 'CN', 39.9, 116.4, '2026-11-24T00:00:00Z', 'auto')" % ("d" * 16))   # 분석 없음, 소재지가 아닌 곳
    for n, bad in ((7, "{not json"), (8, '{"x": 1}'), (9, '{"countries": ["ZZ"]}')):   # 읽을 수 없는 분석: 그 행만 건너뛴다
        with con:
            con.execute("INSERT INTO event VALUES ('%s', 'fedreg', 'trade', 'other', '2026-11-02T00:00:00Z', 'bad%d', "
                        "'https://x.org/b%d', 'CN', 39.9, 116.4, '2026-11-24T00:00:00Z', 'auto')" % (str(n) * 16, n, n))
            con.execute("INSERT INTO event_analysis VALUES (?, ?, ?, '2026-11-24T00:00:00Z')", (str(n) * 16, str(n) * 16, bad))
    assert issues.fix_places(con) == 3 and issues.fix_places(con) == 0
    after = pos()
    assert after["옛 행"] == us and after["China 분석 전"] == ("CN", 39.9, 116.4)            # 분석 없는 행은 그대로
    assert [after["bad%d" % n] for n in (7, 8, 9)] == [("CN", 39.9, 116.4)] * 3
    assert {k: v for k, v in after.items() if k not in ("옛 행", "China 분석 전", "bad7", "bad8", "bad9")} == got
    with con:
        con.execute("UPDATE event SET country = 'CN', lat = 39.9, lon = 116.4 WHERE title LIKE 'Fiscal%'")
    called = []
    real = issues.fix_places
    issues.fix_places = lambda c: called.append(real(c)) or called[-1]
    try:
        issues.collect_once(con, lambda url: (_ for _ in ()).throw(OSError("offline")))   # 받기는 모두 실패해도 부른다
    finally:
        issues.fix_places = real
    fin = pos()                                                                 # 수집 실행이 분석을 채운 뒤 두 행을 고쳤다
    assert called == [2] and fin["China 분석 전"][0] == "CN" and fin["옛 행"] == us
    assert fin["Fiscal Year 2027 Tariff-Rate Quota Allocations"] == after["Fiscal Year 2027 Tariff-Rate Quota Allocations"]


# ---- 자동 수집(kedt.refresh): 대역으로 1회, 예외, 잠금, 끄기 ----
class Stubs:
    def __init__(self, fail=False):
        self.collects, self.markets, self.fail = 0, 0, fail

    def __enter__(self):
        self.saved = (issues.collect_once, refresh.connect, refresh.market)
        issues.collect_once = self.collect
        refresh.connect = lambda: sqlite3.connect(":memory:")
        refresh.market = self.market
        refresh.STATE.update(last=None, market_last=None, next=None)
        return self

    def __exit__(self, *a):
        issues.collect_once, refresh.connect, refresh.market = self.saved

    def collect(self, con, get):
        self.collects += 1
        if self.fail:
            raise sqlite3.OperationalError("database is locked")
        return []

    def market(self, con):
        self.markets += 1
        return []


def quiet(fn, *args):
    """stderr(예외 traceback)를 버리고 fn(*args)."""
    err, sys.stderr = sys.stderr, open(os.devnull, "w")
    try:
        return fn(*args)
    finally:
        sys.stderr.close()
        sys.stderr = err


def test_refresh_tick():
    lock = threading.Lock()
    with Stubs() as s:
        assert refresh.tick(lock, True) is True and (s.collects, s.markets) == (1, 1)
        st = refresh.status()
        assert st["last"] and st["market_last"] and issues.utc(st["last"]) == st["last"] and not lock.locked()
        assert refresh.tick(lock, False) is True and s.markets == 1                                   # 시장은 due일 때만
        lock.acquire()                                                                                # 수집 엔드포인트가 쥠
        try:
            assert refresh.tick(lock, False) is False and s.collects == 2                             # 겹치지 않고 건너뜀
        finally:
            lock.release()
    with Stubs(fail=True) as s:                                                                       # 예외는 삼킨다
        assert quiet(refresh.tick, lock, True) is False and s.collects == 1 and s.markets == 1
        assert refresh.STATE["last"] is None and not lock.locked()


def test_refresh_loop_survives():
    lock, stop = threading.Lock(), threading.Event()
    with Stubs(fail=True) as s:
        err, sys.stderr = sys.stderr, open(os.devnull, "w")
        try:
            t = threading.Thread(target=refresh.loop, args=(stop, lock, 0.01, 3600), daemon=True)
            t.start()
            deadline = time.time() + 10
            while s.collects < 3:
                assert time.time() < deadline and t.is_alive()
                time.sleep(0.01)
            stop.set()
            t.join(5)
        finally:
            sys.stderr.close()
            sys.stderr = err
        assert not t.is_alive() and s.markets == 1 and refresh.STATE["next"]                          # 시장은 한 시간에 1번


def test_refresh_start_disabled():
    saved = {k: os.environ.get(k) for k in ("KEDT_REFRESH_MIN", "KEDT_MARKET_REFRESH_MIN")}
    try:
        for v in ("0", "-5"):
            os.environ["KEDT_REFRESH_MIN"] = v
            n = threading.active_count()
            assert refresh.start(threading.Lock()) is None and threading.active_count() == n
            assert refresh.status() == {"enabled": False, "interval_min": 0, "last": None, "next": None,
                                        "market_last": None}
        del os.environ["KEDT_REFRESH_MIN"]
        assert refresh.minutes("KEDT_REFRESH_MIN", 10) == 10                                          # 기본값
        os.environ["KEDT_REFRESH_MIN"] = "x"
        raises(refresh.start, threading.Lock(), exc=ValueError)                                       # 잘못된 값은 시작에서 실패
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_market_optional():
    """kedt.ingest.refresh가 없으면(다른 작업이 아직 더하지 않음) 시장 갱신은 None, market_last는 그대로."""
    saved = ingest.__dict__.pop("refresh", None)
    try:
        assert refresh.market(None) is None
        ingest.refresh = lambda con: [{"id": "kr_fx_d", "fetched": 1, "new": 0, "last": "2026-11-24", "error": None}]
        assert refresh.market(None)[0]["id"] == "kr_fx_d"
    finally:
        ingest.__dict__.pop("refresh", None)
        if saved is not None:
            ingest.refresh = saved


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
