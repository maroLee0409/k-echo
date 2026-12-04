"""이슈 제목(+ 뉴스 RSS 설명) → 규칙 기반 분석. LLM 없음, 같은 입력이면 같은 결과. 사전은 이 파일 맨 위 한 곳에 둔다.

analyze(title, desc, prior, kind) → {categories, countries, direction, direction_label, tone, korea, importance, matched}
  categories: 사전 점수(제목에서 맞은 용어 2점, 설명에서만 맞은 용어 1점, 용어마다 한 번) 높은 순. 공식 출처는 출처의
              category에 PRIOR점을 더한다. 아무것도 안 맞으면 [general 0].
  countries:  GAZETTEER에 맞은 나라(제목 2점·설명 1점 × 맞은 횟수) 많은 순. 뉴스(GDELT)의 지도 위치는 position(countries).
  direction:  제목이 말하는 방향만(크기는 만들지 않는다). category에 따라 FAMILIES의 사전을 차례로 보고, 먼저 맞은 사전에서
              제목의 가장 뒤에 나온 낱말(한국어 제목은 서술어가 뒤에 온다). 방향의 대상은 그 낱말이 가리키는 양이다:
              금리(인상 up), 관세(부과·인상 up, 유예·철회 down), 산유량(감산 down, 증산 up), 가격(급등 up, 급락 down).
  tone:       중앙은행 category에서 제목의 매파·비둘기파 낱말 수가 많은 쪽, 같으면 None.
  korea:      KOREA_DIRECT가 제목에 있으면 2, 설명에만 있거나 KOREA_SECTOR가 어디든 있으면 1, 아니면 0. kr_mp는 2.
  importance: 0~100 = category 점수(최대 40) + 15 × korea + 방향·어조 10 + 출처(결정 20, 공식 기타 10, 뉴스 5).
              NOISE(표·게시판·인사 등)는 최대 10.
같은 이야기 묶음: clusters(새 항목, 기존 항목) — 48시간 안에서 정규화한 제목의 문자 바이그램 자카드가 SAME_STORY 이상인
가장 비슷한 항목의 묶음, 없으면 자기 id. 기사 본문은 받지 않는다. RSS 설명은 분석에만 쓰고 저장하지 않는다(kedt.issues).
"""
import datetime
import re

H = r"(?<![가-힣])"   # 앞이 한글 음절이 아닐 때만: '것이란'의 '이란', '신한은행'의 '한은' 같은 부분 일치를 막는다
KOREA_EN = r"(?<!North )\bKorea"   # Korea, Korean, South Korea. North Korea는 KP

# ---- 사전 (검토는 여기만) ----------------------------------------------------------------------------------------
# category: 정규식 목록(대소문자 무시, \b는 ASCII 기준이라 'EU행'·'美USTR'의 영문도 잡는다). 순서 = 동점일 때 우선순위.
CATEGORY_TERMS = {
    "us_mp": ["연준", "연방준비", "연은", r"\bFOMC\b", "Federal Reserve", r"\bFed\b", "파월", "Powell", "미국 기준금리"],
    "eu_mp": [r"\bECB\b", "유럽중앙은행", "라가르드", "Lagarde", "European Central Bank", "Eurosystem", "유로존 금리"],
    "jp_mp": ["일본은행", "日銀", r"\bBOJ\b", "Bank of Japan", "우에다", "Ueda", "일본 기준금리"],
    "kr_mp": ["한국은행", H + "한은(?!행)", "금통위", "금융통화위원회", "기준금리", "이창용", "통화정책방향",
              "Bank of Korea", r"\bBOK\b"],
    "energy": ["유가", "원유", "석유(?!화학)", r"\bOPEC", "오펙", "감산", "증산", "브렌트", r"\bWTI\b", "천연가스", r"\bLNG\b",
               "원자재", "정유", r"\boil\b", r"\bcrude\b", "natural gas"],
    "trade": ["관세", "무역", "통상", "수출", "수입", r"\bUSTR\b", "세이프가드", r"\bFTA\b", "덤핑", "tariff",
              r"\btrade\b", r"\bimports?\b", r"\bexports?\b", r"\bdut(y|ies)\b", r"\bsurcharge\b"],
    "fx": ["환율", "원/달러", "원·달러", "원달러", "외환", "외국환", "달러화", "엔화", "위안화", "유로화", "엔저", "강달러",
           "약달러", "exchange rate", r"\bcurrenc(y|ies)\b", r"\bFX\b"],
    "china": ["중국", "中(?!企)", "시진핑", "베이징", "상하이", "인민은행", r"\bChina\b", r"\bChinese\b", r"\bBeijing\b",
              r"\bPBOC\b"],
    "geo": ["전쟁", "군사", "미사일", "공습", "폭격", "피격", "테러", "제재", "북한", "北", "우크라", "러시아",
            H + "러(?![가-힣])", H + "이란", "이스라엘", "가자지구", "하마스", "후티", "호르무즈", "핵(?!심)", "안보", "휴전",
            "참전", r"\bwar\b", r"\bmilitary\b", r"\bmissiles?\b", r"\bsanction", r"\bUkrain", r"\bRussia", r"\bIran\b",
            r"\bIsrael\b", r"\bgeopolit"],
    "kr_econ": ["경기(?!도)", "물가", "고용", "실업", "취업자", "일자리", "성장률", r"\bGDP\b", "경상수지", "소비",
                "내수", "부동산", "집값", "아파트", "주택", "가계부채", "가계대출", "통계청", "기재부", "기획재정부",
                "추경", "예산", "세수", "역성장", r"\binflation\b", r"\bemployment\b", r"\bCPI\b"],
    "markets": ["코스피", "코스닥", "증시", "주가", "국고채", "국채", "채권", "회사채", "크레딧", "증권", "주식", "상장", "공모가",
                "공모주", r"\bIPO\b", "공매도", "사이드카", "특징주", "나스닥", "다우", r"S&P", "닛케이", r"\bETF",
                r"\bstocks?\b", r"\bshares\b", r"\bequit", r"\bbonds?\b", r"\byields?\b", r"\bNasdaq\b", r"\bKOSPI\b"],
}
GENERAL = "general"
PRIOR = 3                                   # 공식 출처의 category(연준 → us_mp 등)에 더하는 점수
MP = ("us_mp", "eu_mp", "jp_mp", "kr_mp")   # 중앙은행 category: 금리 방향과 어조를 본다
# 국내 경기 category는 외국만 언급하고 한국(KR)은 언급하지 않는 항목에서 0점(아르헨티나 경기침체, 미국 소비자신뢰지수 등).
# 한글이 없는 제목(해외 언론)은 한국을 언급할 때만 국내 경기다: 나라 없는 "inflation soars"는 그 언론사 나라의 이야기다.

# 나라: ISO 코드(EU는 유럽연합) → (위도, 경도, 정규식 목록). 좌표는 수도(EU는 브뤼셀). 중앙은행 이름도 그 나라로.
GAZETTEER = {
    "KR": (37.5665, 126.9780, ["한국", "韓", "국내", "원화", "코스피", "코스닥", "서울", "한(?=[미중일])", "한국은행",
                               H + "한은(?!행)", "금통위", KOREA_EN, r"\bSeoul\b", r"\bKOSPI\b", r"\bBOK\b"]),
    "US": (38.9072, -77.0369, ["미국", "美", H + "미(?=[ ·,])", "연준", "연은", r"\bFOMC\b", "Federal Reserve", r"\bFed\b",
                               "백악관", "트럼프", "워싱턴", "뉴욕", "월가", "나스닥", r"\bUSTR\b", "United States",
                               r"(?-i:\bU\.?S\.?(?![A-Za-z]))", r"\bAmerica", "Wall Street", "Trump"]),
    "CN": (39.9042, 116.4074, ["중국", "中(?!企)", "시진핑", "베이징", "상하이", "인민은행", "위안화", "한중일", r"\bChina\b",
                               r"\bChinese\b", r"\bBeijing\b", r"\bPBOC\b"]),
    "JP": (35.6895, 139.6917, ["일본", "日", "도쿄", "일본은행", "닛케이", "엔화", "다카이치", "한중일", r"\bJapan",
                               r"\bTokyo\b", r"\bBOJ\b"]),
    "EU": (50.8503, 4.3517, ["유럽", r"\bEU\b", "유로존", "유로화", r"\bECB\b", "유럽중앙은행", "브뤼셀", r"\bEurope",
                             r"\beuro area\b", r"\bEurosystem\b"]),
    "DE": (52.5200, 13.4050, ["독일", "獨", "베를린", r"\bGerman"]),
    "FR": (48.8566, 2.3522, ["프랑스", "佛", r"\bFrance\b", r"\bFrench\b"]),
    "GB": (51.5074, -0.1278, ["영국", "英", "영란은행", "런던", r"\bBritain\b", r"\bBritish\b", r"(?-i:\bUK\b)",
                              "Bank of England"]),
    "RU": (55.7558, 37.6173, ["러시아", H + "러(?![가-힣])", "露", "푸틴", "모스크바", r"\bRussia", r"\bKremlin\b"]),
    "UA": (50.4501, 30.5234, ["우크라", "젤렌스키", "키이우", r"\bUkrain"]),
    "IR": (35.6892, 51.3890, [H + "이란", "테헤란", r"\bIran\b"]),
    "IL": (31.7683, 35.2137, ["이스라엘", "가자지구", r"\bIsrael\b", r"\bGaza\b"]),
    "SA": (24.7136, 46.6753, ["사우디", "리야드", r"\bSaudi\b"]),
    "TW": (25.0330, 121.5654, ["대만", "타이완", r"\bTaiwan\b"]),
    "KP": (39.0392, 125.7625, ["북한", "北", "평양", "김정은", "김주애", "North Korea"]),
    "IN": (28.6139, 77.2090, ["뉴델리", r"\bIndia\b"]),
    "BR": (-15.7975, -47.8919, ["브라질", r"\bBrazil"]),
    "MX": (19.4326, -99.1332, ["멕시코", r"\bMexic"]),
    "CA": (45.4215, -75.6972, ["캐나다", r"\bCanad"]),
    "VN": (21.0278, 105.8342, ["베트남", r"\bViet ?nam"]),
    "TR": (39.9334, 32.8597, ["튀르키예", r"\bTurkey\b", r"\bT[uü]rkiye\b"]),
    "IQ": (33.3152, 44.3661, ["이라크", r"\bIraq"]),
    "YE": (15.3694, 44.1910, ["예멘", "후티", r"\bYemen"]),
    "AR": (-34.6037, -58.3816, ["아르헨티나", r"\bArgentin"]),
    "VE": (10.4806, -66.9036, ["베네수엘라", r"\bVenezuel"]),
    "SG": (1.3521, 103.8198, ["싱가포르", r"\bSingapore"]),
    "CH": (46.9480, 7.4474, ["스위스", r"\bSwiss\b", r"\bSwitzerland\b"]),
    "AU": (-35.2809, 149.1300, ["호주", r"\bAustralia"]),
    "CO": (4.7110, -74.0721, ["콜롬비아", r"\bColombia"]),
}

# 방향 사전: (정규식, 방향, 화면 낱말). FAMILIES = category별로 볼 사전 순서(기본 DEFAULT_FAMILIES).
DIRECTIONS = {
    "policy": [(r"인상|\bhikes?\b|\braise[sd]?\b", "up", "인상"), (r"인하|\bcuts?\b|\blower(s|ed)?\b", "down", "인하"),
               (r"동결|\bholds?\b|\bunchanged\b|\bkeeps?\b", "hold", "동결")],
    "tariff": [(r"부과|\bimpos(e|es|ing)\b|\bslap(s|ped|ping)?\b", "up", "부과"), (r"인상|\braise[sd]?\b|\bincreas", "up", "인상"),
               (r"유예|\bsuspen(ds?|ded|ding|sion of)( the)?( additional)? (duties|tariffs)|\bpause", "down", "유예"),
               (r"철회|폐지|면제|\blift(s|ed)?\b|\bending\b|\bexempt", "down", "철회"),
               (r"유지|\bmaintain", "hold", "유지")],
    "opec": [(r"감산|\b(output|production) cuts?\b", "down", "감산"), (r"증산|\b(output|production) (hike|increase)", "up", "증산")],
    "price": [(r"급등|폭등|급반등|치솟|\bsurg|\bsoar|\bjump", "up", "급등"), (r"급락|폭락|급반락|\bplung|\bslump|\btumbl", "down", "급락"),
              ("↑", "up", "상승"), ("↓", "down", "하락")],
    "price_weak": [(r"상승|오른|반등|강세|\bris(e|es|en)\b|\brose\b|\bgains?\b", "up", "상승"),
                   (r"하락|내린|반락|약세|\bfall(s|en)?\b|\bfell\b|\bdrops?\b|\bdeclin", "down", "하락")],
}
FAMILIES = dict({c: ["policy"] for c in MP}, trade=["tariff"], energy=["opec", "price", "price_weak"])
DEFAULT_FAMILIES = ["price", "price_weak"]
TONE = {"hawkish": r"매파|긴축|\bhawkish\b|\btighten|인상\s*(지지|시사|기대)|추가\s*인상",
        "dovish": r"비둘기|완화|\bdovish\b|\beas(e|ing)\b|인하\s*(지지|시사|기대)|추가\s*인하"}

# 한국 관련도: 직접(한국·원화·코스피 …)과 수출 업종(간접).
KOREA_DIRECT = ["한국", "韓", "국내", "원화", "원/달러", "원·달러", "원달러", "코스피", "코스닥", "한국은행", H + "한은(?!행)",
                "금통위", "국고채", "한(?=[미중일])", KOREA_EN, r"\bSeoul\b", r"\bKOSPI\b",
                r"\b(the|Korean) won\b|\bwon[-/]dollar\b"]   # 'won'만으로는 동사 win의 과거형과 섞인다
KOREA_SECTOR = ["반도체", "자동차", "완성차", "조선", "철강", "석유화학", "배터리", "이차전지", "디스플레이", "수출", "삼성",
                "하이닉스", "현대차", r"\bsemiconductor", r"\bchips?\b", r"\bshipbuild", r"\bsteel\b", r"\bbatter(y|ies)\b"]
# 일상 표·알림 기사: 중요도 최대 10.
NOISE = r"^\s*\[(표|게시판|인사|부고|동정|포토|영상|쇼츠)\]|세계의 날씨|이 시각 헤드라인|외국환시세"
SOURCE_SCORE = {"decision": 20, "other": 10, "news": 5}

# 같은 이야기: 제목에서 [속보]·(종합)·< WSJ> 같은 꼬리표와 기호·공백을 지운 문자열의 바이그램 자카드.
# 0.35: 2026-11-24~25 국내 경제 뉴스 제목 304건의 모든 쌍에서 같은 기사를 고쳐 쓴 제목은 0.37~1.00([속보]·(종합)만
# 다르면 1.00), 같은 주제의 다른 기사는 0.26 이하였다. 크게 고쳐 쓴 같은 기사(0.31)는 묶지 않는다: 다른 기사를 묶는 것보다
# 덜 나쁘다. 틀이 같은 제목([표] 시세표 등)은 다른 기사여도 묶인다. 영어(GDELT 2026-11-25 01:30 파일의 제목 885건):
# 같은 기사의 다른 제목은 0.40~0.81, 0.35 이상인 다른 기사는 주로 같은 사이트 꼬리(" | 방송사 이름")나 틀이 같은 제목.
# 예시 쌍(지어낸 제목)은 tests/test_news.py.
SAME_STORY = 0.35
WINDOW_HOURS = 48
TAGS = r"\[[^\]]*\]|\([^)]*\)|<[^>]*>"
# ---------------------------------------------------------------------------------------------------------------


def _compile(terms):
    return [re.compile(t, re.I | re.A) for t in terms]


_CAT = {c: _compile(ts) for c, ts in CATEGORY_TERMS.items()}
_GEO = {c: _compile(v[2]) for c, v in GAZETTEER.items()}
_DIR = {f: [(re.compile(r, re.I | re.A), d, w) for r, d, w in rules] for f, rules in DIRECTIONS.items()}
_TONE = {k: re.compile(r, re.I | re.A) for k, r in TONE.items()}
_DIRECT, _SECTOR = _compile(KOREA_DIRECT), _compile(KOREA_SECTOR)
CATEGORIES = tuple(CATEGORY_TERMS) + (GENERAL,)


def clean(desc):
    """RSS 설명 → 태그를 뺀 한 줄(메모리에서만 쓴다)."""
    return " ".join(re.sub(r"<[^>]+>", " ", desc or "").split())


def hits(patterns, text):
    """맞은 패턴마다 (첫 위치, 맞은 문자열)."""
    return [(m.start(), m.group(0)) for m in (p.search(text) for p in patterns) if m]


def countries(title, desc=""):
    """[ISO 코드] 언급 많은 순(제목 2점·설명 1점 × 맞은 횟수, 동점이면 제목에서 먼저 나온 것)."""
    score = {}
    for c, ps in _GEO.items():
        n = sum(2 * len(p.findall(title)) + len(p.findall(desc)) for p in ps)
        if n:
            first = min((m.start() for p in ps for m in [p.search(title)] if m), default=len(title))
            score[c] = (-n, first)
    return sorted(score, key=score.get)


def position(codes):
    """뉴스(GDELT) 전용 지도 위치 나라: 한국 밖에서 가장 많이 언급된 나라, 없으면 KR(언급했으면), 없으면 None.
    None일 때의 순서(한국어 제목이면 KR, 그래도 없으면 GDELT 기사 위치)는
    kedt.issues.collect_gdelt가 정한다. 공식 출처는 쓰지 않는다: 중앙은행은 늘 소재지, 연방관보는
    미국 아닌 나라가 하나일 때 그 나라(kedt.issues.place)."""
    return next((c for c in codes if c != "KR"), "KR" if "KR" in codes else None)


def direction(title, category):
    """(방향, 낱말) 또는 (None, None). category의 사전을 차례로 보고 처음 맞은 사전에서 제목의 가장 뒤 낱말."""
    for fam in FAMILIES.get(category, DEFAULT_FAMILIES):
        found = [(m.start(), d, w) for p, d, w in _DIR[fam] for m in p.finditer(title)]
        if found:
            return max(found)[1:]
    return None, None


def analyze(title, desc="", prior=None, kind="news"):
    """제목·설명 → 분석 dict(위 모듈 설명). prior = 공식 출처의 category, kind = decision | other | news."""
    desc = clean(desc)
    codes = countries(title, desc)
    foreign_only = "KR" not in codes and bool(codes or not re.search("[가-힣]", title + desc))
    scores, matched = {}, {}
    for c, ps in _CAT.items():
        t, d = hits(ps, title), hits(ps, desc)
        s = 2 * len(t) + len({w for _, w in d} - {w for _, w in t}) + (PRIOR if c == prior else 0)
        if c == "kr_econ" and foreign_only:
            s = 0
        if s:
            scores[c] = s
            matched[c] = [w for _, w in sorted(t)] + [w for _, w in sorted(d)]
    order = sorted(scores, key=lambda c: (-scores[c], CATEGORIES.index(c)))
    cats = [{"id": c, "score": scores[c]} for c in order] or [{"id": GENERAL, "score": 0}]
    top = cats[0]["id"]
    way, label = direction(title, top)
    tone = None
    if top in MP:
        n = {k: len(p.findall(title)) for k, p in _TONE.items()}
        tone = None if n["hawkish"] == n["dovish"] else max(n, key=n.get)
    korea = (2 if hits(_DIRECT, title) or top == "kr_mp" else
             1 if hits(_DIRECT, desc) or hits(_SECTOR, title + " " + desc) else 0)
    importance = min(cats[0]["score"], 8) * 5 + 15 * korea + (10 if way or tone else 0) + SOURCE_SCORE[kind]
    if re.search(NOISE, title):
        importance = min(importance, 10)
    terms = list(dict.fromkeys(w for c in order for w in matched[c]))
    return {"categories": cats, "countries": codes, "direction": way, "direction_label": label, "tone": tone,
            "korea": korea, "importance": importance, "matched": (terms + ([label] if label else []))[:5]}


def grams(title):
    """같은 이야기 비교용 문자 바이그램 집합: 꼬리표([속보]·(종합)·<WSJ>)와 기호·공백을 지우고 소문자로."""
    s = re.sub(r"[\W_]+", "", re.sub(TAGS, " ", title)).lower()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def jaccard(a, b):
    return len(a & b) / len(a | b) if a and b else 0.0


def when(iso):
    return datetime.datetime.fromisoformat(iso)


def clusters(new, pool, threshold=SAME_STORY, hours=WINDOW_HOURS):
    """new [(id, published, title)], pool [(id, published, title, cluster)] → {new id: cluster}.
    게재 순서대로: 앞뒤 hours시간 안(pool과 앞서 묶은 new)에서 가장 비슷한 제목이 threshold 이상이면 그 묶음, 아니면 자기 id."""
    # ponytail: 새 항목 × 창 안의 항목 전부 비교(O(n·m)). 한 번에 수백 건이라 충분하다. 수만 건이면 바이그램 역색인으로.
    span = datetime.timedelta(hours=hours)
    seen = [(when(p), grams(t), c) for _, p, t, c in pool]
    out = {}
    for id_, p, title in sorted(new, key=lambda r: (r[1], r[0])):
        g, w = grams(title), when(p)
        score, c = max(((jaccard(g, h), c) for t, h, c in seen if abs(t - w) <= span), default=(0.0, None))
        out[id_] = c if score >= threshold else id_
        seen.append((w, g, out[id_]))
    return out
