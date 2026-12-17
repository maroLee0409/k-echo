"""유형별 사건 연구의 사건 계열 9개와 미국 통화정책의 2년물 환산 배수(ev_us_mp_kappa) → SQLite observation (추가 전용).
DESIGN.md §9 단계 3, §10의 엔진에 넣는 사건 목록.

실행: cd backend && .venv/bin/python -B -m kecho.eventdata [시리즈 id ...]   (ev_kr_mp는 ECOS_API_KEY 필요)
id를 주면 그 시리즈만(예: ev_us_mp ev_us_mp_pure ev_us_mp_info ev_us_mp_kappa), 없으면 전부. 모르는 id는 종료 코드 2.
DB: 환경변수 KECHO_DB, 없으면 <저장소>/data/kecho.sqlite
기간 = 'YYYY-MM-DD'(출처 자체 달력의 사건 날짜, 주말 날짜도 그대로), 값 = 사건 크기(SOURCES의 unit).
내려받은 파일은 메모리에서만 읽고 디스크에 저장하지 않는다. 같은 사이트 요청 사이에는 GAP초를 둔다.
"""
import csv
import datetime
import io
import json
import math
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

from kecho.ingest import (ECOS_START, ECOS_URL, ROOT, SCHEMA, asof, by_period, ecos_rows, parse_ecos, parse_kappa,
                         store)
from kecho.issues import REPUBLISHED, classify

FROM = "2000-01-01"
TRADE_FROM = "2017-01-01"
GEO_SD_WINDOW = ("2000-01-01", "2019-12-31")   # ev_geo 표준화에 쓰는 고정 구간(양끝 포함)
# ponytail: ZERO_MISSING 밖의 모든 계열(ev_us_mp*, ev_eu_mp, ev_energy, ev_jp_mp, ev_kr_mp, ev_geo)은 출처에서 빠지거나
# 날짜가 바뀐 사건이 DB에 남는다(추가 전용).
# 개선: ZERO_MISSING에 넣어 0.0으로 덮는다(크기 0은 관측치라 사건 목록 대신 별도 표식이 필요하다).
ZERO_MISSING = ("ev_trade",)   # 이번에 내려받은 목록에 없는 저장된 날짜는 0.0(= 사건 아님)으로 덮는다(행은 지우지 않는다)
UA = "Mozilla/5.0 (compatible; data-fetch/1.0)"
TIMEOUT = 60
MAX_BYTES = 8 * 1024 * 1024   # 가장 큰 응답: 일본 재무성 CSV·GPR .dta 약 1.6MB, 한국은행 연도 페이지 약 1.1MB
GAP = 1.1                     # 같은 호스트 요청 간격(초)

KAENZIG_URL = "https://raw.githubusercontent.com/dkaenzig/oilsupplynews/master/oilSupplyNewsShocks_2025M12.xlsx"
JK_URL = "https://raw.githubusercontent.com/marekjarocinski/jkshocks_update_ecb/main/shocks_ecb_mpd_me_d.csv"
JKFED_URL = "https://raw.githubusercontent.com/marekjarocinski/jkshocks_update_fed/main/shocks_fed_jk_t.csv"
JKFED_SRC_URL = "https://raw.githubusercontent.com/marekjarocinski/jkshocks_update_fed/main/source_data/fomc_surprises_jk.csv"
FED_QUIET_END = "02:30"   # 미 동부 이 시각 이하의 발표는 한국 종가 윈도우 규칙(events.py next_day)이 성립하지 않는다
BOJ_URL = "https://www.boj.or.jp/en/mopo/mpmdeci/state_{year}/index.htm"
MOF_URLS = ["https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/historical/jgbcme_all.csv",
            "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv"]   # 뒤(이번 달)가 우선
BOK_URL = ("https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do"
           "?mtgSe=A&menuNo=200755&pYear={year}")
KR_RATE = "817Y002/D/010190000"   # 국고채(1년), 2000-02-01부터. 통안증권 91일(010400000)은 2006-09-25부터라 쓰지 않는다
FEDREG_URL = "https://www.federalregister.gov/api/v1/documents.json"
FEDREG_QUERY = [("conditions[type][]", "PRESDOCU"),
                ("conditions[presidential_document_type][]", "proclamation"),
                ("conditions[presidential_document_type][]", "executive_order"),
                ("conditions[term]", "tariff"), ("conditions[signing_date][gte]", TRADE_FROM),
                ("order", "oldest"), ("per_page", "1000")] + [
    ("fields[]", f) for f in ("title", "document_number", "signing_date", "subtype")]
GPR_URL = "https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.dta"

# 화면용(다른 모듈이 읽는다). licence = 출처에서 본 문구. "확인하지 않음"은 이용 조건 페이지를 보지 않았다는 뜻.
SOURCES = {
    "ev_energy": {
        "label": "OPEC 발표 유가 서프라이즈",
        "unit": "% (OPEC 발표일 WTI 선물가격 변화(100×로그) 1년 이내 만기 12개의 첫 주성분, 파일의 PC 열. "
                "개별 선물 변화와 같은 크기다)",
        "citation": "Känzig, Diego R. (2021). The Macroeconomic Effects of Oil Supply News: Evidence from OPEC "
                    "Announcements. American Economic Review 111(4): 1092-1125. https://doi.org/10.1257/aer.20190964",
        "url": KAENZIG_URL,
        "licence": "CC BY 4.0 (저장소 README: \"The data are licensed under the Creative Commons Attribution 4.0 "
                   "International License (CC BY 4.0)\")",
    },
    "ev_eu_mp": {
        "label": "유럽중앙은행 통화정책 충격",
        "unit": "%p (연율. 정책 서프라이즈(OIS 1개월~1년 변화의 첫 주성분, 1년물 OIS 변화와 같은 표준편차)의 "
                "순수 통화정책 성분, 파일의 MP_median 열)",
        "citation": "Jarociński, M. and Karadi, P. (2020). Deconstructing Monetary Policy Surprises - The Role of "
                    "Information Shocks. AEJ: Macroeconomics. https://doi.org/10.1257/mac.20180090",
        "url": JK_URL,
        "licence": "자료 CC BY 4.0, 코드 BSD 3-Clause (저장소 README)",
    },
    "ev_us_mp": {
        "label": "미국 통화정책(FOMC 서프라이즈)",
        "unit": "%p (연율. 발표 30분 윈도우 금리 선물 변화(MP1·FF4·ED2·ED3·ED4)의 첫 주성분, ED4 변화와 같은 표준편차. "
                "파일의 pc1 열. 같은 날 발표가 둘이면 더한다)",
        "citation": "Jarociński, M. and Karadi, P. (2020). Deconstructing Monetary Policy Surprises - The Role of "
                    "Information Shocks. AEJ: Macroeconomics. https://doi.org/10.1257/mac.20180090",
        "url": JKFED_URL,
        "licence": "자료 CC BY 4.0, 코드 BSD 3-Clause (저장소 README)",
    },
    "ev_us_mp_pure": {
        "label": "미국 통화정책 순수 통화정책 성분",
        "unit": "%p (연율. pc1의 순수 통화정책 성분, 파일의 MP_median 열. 같은 날 발표가 둘이면 더한다)",
        "citation": "Jarociński, M. and Karadi, P. (2020). Deconstructing Monetary Policy Surprises - The Role of "
                    "Information Shocks. AEJ: Macroeconomics. https://doi.org/10.1257/mac.20180090",
        "url": JKFED_URL,
        "licence": "자료 CC BY 4.0, 코드 BSD 3-Clause (저장소 README)",
    },
    "ev_us_mp_info": {
        "label": "미국 통화정책 중앙은행 정보 성분",
        "unit": "%p (연율. pc1의 중앙은행 정보 성분, 파일의 CBI_median 열. 같은 날 발표가 둘이면 더한다)",
        "citation": "Jarociński, M. and Karadi, P. (2020). Deconstructing Monetary Policy Surprises - The Role of "
                    "Information Shocks. AEJ: Macroeconomics. https://doi.org/10.1257/mac.20180090",
        "url": JKFED_URL,
        "licence": "자료 CC BY 4.0, 코드 BSD 3-Clause (저장소 README)",
    },
    "ev_jp_mp": {
        "label": "일본은행 정책결정일 국채 10년 금리 변화",
        "unit": "%p (결정일 10년물 국채 금리 − 그 전 마지막 관측일 금리)",
        "citation": "결정일: Bank of Japan, Statements on Monetary Policy. 금리: Ministry of Finance Japan, "
                    "Interest Rate (JGB), 10Y",
        "url": "%s | %s" % (BOJ_URL, " | ".join(MOF_URLS)),
        "licence": "확인하지 않음",
    },
    "ev_kr_mp": {
        "label": "한국은행 통화정책방향 회의일 국고채 1년 금리 변화",
        "unit": "%p (회의일 국고채 1년 금리 − 그 전 마지막 관측일 금리, ECOS 817Y002 010190000)",
        "citation": "회의일: 한국은행 통화정책방향 회의. 금리: 한국은행 경제통계시스템(ECOS) 시장금리(일별) 국고채(1년)",
        "url": "%s | https://ecos.bok.or.kr/api/StatisticSearch/(키)/json/kr/.../%s" % (BOK_URL, KR_RATE),
        "licence": "확인하지 않음",
    },
    "ev_trade": {
        "label": "미국 대통령 관세 조치",
        "unit": "1 = 그날 서명된 관세 조치 포고문·행정명령이 있음(같은 날 여러 건이어도 1). "
                "0 = 전에 사건으로 저장됐지만 지금 목록에서 빠진 날(사건 아님)",
        "citation": "Federal Register (federalregister.gov) API, Presidential Documents",
        "url": FEDREG_URL,
        "licence": "누구나 제한 없이 복제·재게재할 수 있다(1 CFR 2.6. 연방관보 누리집 About This Site의 Copyright 항목, 2026-12-14 확인)",
    },
    "ev_geo": {
        "label": "지정학 위험 지수 일별 충격",
        "unit": "표준편차 (일별 지정학 위험 지수 GPRD − 직전 30일 평균을 2000~2019년 그 차이의 표준편차로 나눔)",
        "citation": "Caldara, Dario and Matteo Iacoviello (2022), \"Measuring Geopolitical Risk,\" American Economic "
                    "Review, 112(4), pp.1194-1225. (웹사이트와 내려받은 날짜도 적기를 권한다)",
        "url": GPR_URL,
        "licence": "Creative Commons BY (https://www.matteoiacoviello.com/gpr.htm: \"completely open access under "
                   "the Creative Commons BY license\", 출처와 저자 표기 조건)",
    },
}

_last = {}  # 호스트 → 마지막 요청 시각(monotonic)


def fetch(url, opener=None):
    """GET 1번, 재시도 없음. 같은 호스트는 GAP초 간격. MAX_BYTES를 넘는 응답은 예외. opener가 있으면 urlopen 대신 opener.open."""
    host = urllib.parse.urlsplit(url).netloc
    wait = _last.get(host, 0) + GAP - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    try:
        with (opener.open if opener else urllib.request.urlopen)(
                urllib.request.Request(url, headers={"User-Agent": UA}), timeout=TIMEOUT) as r:
            data = r.read(MAX_BYTES + 1)
    finally:
        _last[host] = time.monotonic()
    if len(data) > MAX_BYTES:
        raise ValueError("응답이 %d바이트를 넘는다" % MAX_BYTES)
    return data


def day(t):
    return pd.Timestamp(t).strftime("%Y-%m-%d")


def parse_energy(data):
    """Känzig xlsx 바이트 → {발표일: PC}. 'Daily' 시트, FROM 이후, 빈 값은 뺀다. 같은 날짜 2번이면 예외."""
    df = pd.read_excel(io.BytesIO(data), sheet_name="Daily")
    obs = by_period((day(t), float(v)) for t, v in zip(df["Date/Contract"], df["PC"]) if day(t) >= FROM)
    return {p: v for p, v in obs.items() if v == v}


def parse_jk(text):
    """Jarociński–Karadi CSV → {회의일: MP_median}. FROM 이후, 빈 값은 뺀다."""
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or not {"date", "MP_median"} <= set(rows[0]):
        raise ValueError("JK CSV 열이 예상과 다르다: %r" % (list(rows[0]) if rows else None))
    return by_period((r["date"], float(r["MP_median"])) for r in rows if r["date"] >= FROM and r["MP_median"] != "")


def jk_fed_rows(text, *cols):
    """JK 연준 충격 CSV(열 start와 cols) → 행 목록. 모든 행의 start가 'YYYY-MM-DD HH:MM'(미 동부)이고 시각이 02:30보다
    늦어야 한다(events.py의 윈도우 규칙 전제). 어긋나는 행이 하나라도 있으면 예외."""
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or not {"start", *cols} <= set(rows[0]):
        raise ValueError("JK 연준 CSV 열이 예상과 다르다: %r" % (list(rows[0]) if rows else None))
    for r in rows:
        t = r["start"]
        try:
            if not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", t):
                raise ValueError
            datetime.datetime.strptime(t, "%Y-%m-%d %H:%M")
        except ValueError:
            raise ValueError("JK 연준 CSV 발표 시각 형식이 예상과 다르다: %r" % t) from None
        if t[11:] <= FED_QUIET_END:
            raise ValueError("발표 %s(미 동부)가 %s 이하라 한국 종가 윈도우 규칙이 성립하지 않는다" % (t, FED_QUIET_END))
    return rows


def parse_jk_fed(text, col):
    """JK 연준 충격 CSV → {발표일(start의 날짜): col 값}. FROM 이후, 빈 값은 뺀다. 같은 날 발표가 둘이면 더한다.
    성분 열(pc1 아닌 것)은 미국 주가 반응(SP500)이 없는 발표를 뺀다: 파일이 성분을 나누지 못하고 0으로 적은 행이다."""
    out = {}
    for r in jk_fed_rows(text, col, *(() if col == "pc1" else ("SP500",))):
        d = r["start"][:10]
        if col != "pc1" and (r["SP500"] == "" or not math.isfinite(float(r["SP500"]))):
            continue   # 숫자가 아닌 값(NA, - 등)은 float()가 예외를 내 수집이 실패한다
        if d >= FROM and r[col] != "":
            out[d] = out.get(d, 0.0) + float(r[col])
    return out


def parse_jk_kappa(shocks, source):
    """충격 CSV(pc1)와 발표 30분 윈도우 변화 CSV(TFUT02, start는 초까지)를 start 앞 16자로 맞붙여, FROM 이후 발표 단위로
    TFUT02를 상수와 pc1에 회귀 → ({마지막 발표의 달: 기울기}, n, R²). ingest.parse_kappa와 같다."""
    rows = jk_fed_rows(shocks, "pc1")
    src = list(csv.DictReader(io.StringIO(source)))
    if not src or not {"start", "TFUT02"} <= set(src[0]):
        raise ValueError("JK 발표 윈도우 CSV 열이 예상과 다르다: %r" % (list(src[0]) if src else None))
    tf = by_period((r["start"][:16], float(r["TFUT02"])) for r in src if r["TFUT02"] != "")
    pairs = [(r["start"], float(r["pc1"]), tf[r["start"]]) for r in rows
             if r["pc1"] != "" and r["start"] in tf]
    df = pd.DataFrame(pairs, columns=["Date", "pc1", "TFUT02"])
    df["Date"] = pd.to_datetime(df["Date"])
    return parse_kappa(df, "TFUT02", "pc1", FROM)


def boj_dates(html, year):
    """일본은행 연도별 결정문 목록 HTML → 그 해 날짜 집합. 파일 이름 kYYMMDD[a-z].(pdf|htm)의 날짜."""
    return {"%d-%s-%s" % (year, m, d) for yy, m, d in re.findall(r"/k(\d\d)(\d\d)(\d\d)[a-z]?\.(?:pdf|htm)", html)
            if int(yy) == year % 100}


def bok_dates(html, year):
    """한국은행 통화정책방향 회의 연도 페이지 HTML → 회의일 집합. 표의 행 머리 '01월 10일(목)'."""
    return {"%d-%02d-%02d" % (year, int(m), int(d))
            for m, d in re.findall(r'<th scope="row">\s*(\d{1,2})월\s*(\d{1,2})일', html)}


def parse_mof(text):
    """일본 재무성 국채 금리 CSV → {날짜: 10년물 %}. 'Date,'로 시작하는 머리 행의 10Y 열. '-'·빈 값은 뺀다."""
    col, pairs = None, []
    for line in text.splitlines():
        f = line.split(",")
        if f[0] == "Date":
            col = f.index("10Y")
        elif col is not None and re.fullmatch(r"\d{4}/\d{1,2}/\d{1,2}", f[0]) and f[col] not in ("", "-"):
            pairs.append(("%04d-%02d-%02d" % tuple(map(int, f[0].split("/"))), float(f[col])))
    if col is None:
        raise ValueError("재무성 CSV에 'Date,...,10Y' 머리 행이 없다")
    return by_period(pairs)


def decision_changes(dates, obs):
    """결정일마다 그날 값 − 그 전 마지막 관측값 → ({결정일: 변화}, [뺀 결정일]).
    그날 관측이 없거나 그 전 관측이 없는 결정일은 뺀다."""
    # ponytail: 발표 시각은 모른다. 그날 금리 마감(일본 15:00 기준가, 한국 장 마감) 후에 나온 결정은 반응이
    # 다음 날로 밀려 여기서 놓친다. 개선: 발표 시각을 모아 마감 후 발표는 다음 관측일 변화를 쓴다.
    days = sorted(obs)
    pos = {d: i for i, d in enumerate(days)}
    out, dropped = {}, []
    for d in sorted(dates):
        i = pos.get(d)
        if not i:   # 그날 관측 없음(None) 또는 첫 관측(0)
            dropped.append(d)
        else:
            out[d] = round(obs[d] - obs[days[i - 1]], 6)
    return out, dropped


def parse_tariffs(data):
    """연방관보 documents.json → ({서명일: 1.0}, 쓴 문서 수). issues.classify('fedreg')가 decision인 문서만,
    정정·재게재(REPUBLISHED)와 서명일 없는 문서는 뺀다. 응답이 잘렸으면(count > 내려받은 수) 예외."""
    p = json.loads(data)
    rs = p["results"]
    if p["count"] > len(rs):
        raise ValueError("연방관보: 전체 %d건 중 %d건만 내려받았다(페이지를 나눠야 한다)" % (p["count"], len(rs)))
    days = [r["signing_date"] for r in rs
            if not re.match(REPUBLISHED, r.get("document_number") or "") and (r.get("signing_date") or "") >= TRADE_FROM
            and classify("fedreg", {"subtype": r.get("subtype") or "", "title": r.get("title") or ""}) == "decision"]
    return {d: 1.0 for d in days}, len(days)


def gpr_innovation(level, start=FROM, sd_window=GEO_SD_WINDOW):
    """일별 지수 pd.Series(DatetimeIndex) → {start 이후 날짜: (값 − 직전 30일(달력) 평균) / 고정 구간의 표준편차}.
    평균 윈도우는 [t−30일, t), 그 안의 관측만. 표준편차(ddof 1)는 sd_window(양끝 포함) 안의 차이에서만 구하므로
    새 날이 붙어도 지난 날의 값은 바뀌지 않는다(출처가 과거 지수를 고치지 않는 한)."""
    # ponytail: 구간 밖(2020년 이후)의 변동성 변화는 반영하지 않는다. 구간을 바꾸면 모든 값이 새 vintage로 저장된다.
    s = level.sort_index().astype(float)
    diff = (s - s.rolling("30D", closed="left").mean())[s.index >= start].dropna()
    sd = diff[(diff.index >= sd_window[0]) & (diff.index <= sd_window[1])].std()
    if not sd > 0:
        raise ValueError("표준편차 구간 %s ~ %s에 쓸 수 있는 값이 없다" % sd_window)
    return {day(t): round(float(v), 6) for t, v in (diff / sd).items()}


def parse_gpr(data):
    """Caldara–Iacoviello 일별 .dta 바이트 → gpr_innovation(GPRD)."""
    df = pd.read_stata(io.BytesIO(data))
    if df["date"].duplicated().any():
        raise ValueError("GPR 파일에 같은 날짜가 2번 이상")
    return gpr_innovation(pd.Series(df["GPRD"].to_numpy(), index=pd.DatetimeIndex(df["date"])).dropna())


def ecos_rates(key, get=fetch):
    """ECOS KR_RATE 일별 → {날짜: %}. ingest와 같은 페이지 나누기. 실패 메시지에 키(URL)를 남기지 않는다."""
    stat, cycle, item = KR_RATE.split("/")
    end = datetime.date.today().strftime("%Y%m%d")

    def page(first, last):
        url = ECOS_URL.format(key=key, first=first, last=last, stat=stat, cycle=cycle,
                              start=ECOS_START[cycle], end=end, items=item)
        try:
            return json.loads(get(url))
        except Exception as e:
            raise RuntimeError("ECOS 요청 실패(%d~%d행): %s %s" % (first, last, type(e).__name__,
                                                               getattr(e, "code", ""))) from None
    return parse_ecos(ecos_rows(page), cycle)


def meeting_dates(get, url, parse):
    """2000년부터 올해까지 연도 페이지에서 회의일을 모은다. 지난 해 페이지에 날짜가 없으면 형식이 바뀐 것으로 보고 예외.
    올해 페이지만 404를 허용한다(1월 첫 회의 전에는 일본은행 올해 페이지가 아직 없다)."""
    today = datetime.date.today()
    out = set()
    for y in range(2000, today.year + 1):
        try:
            found = parse(get(url.format(year=y)).decode("utf-8", "replace"), y)
        except urllib.error.HTTPError as e:
            if e.code == 404 and y == today.year:
                continue
            raise
        if not found and y < today.year:
            raise ValueError("%d년 페이지에서 회의일을 찾지 못했다" % y)
        out |= found
    return {d for d in out if FROM <= d <= today.isoformat()}  # 일정에 올라온 앞으로의 회의는 뺀다


def build_jp(get, key):
    dates = meeting_dates(get, BOJ_URL, boj_dates)
    yields = {}
    for u in MOF_URLS:
        yields.update(parse_mof(get(u).decode("ascii", "replace")))
    obs, dropped = decision_changes(dates, yields)
    return obs, len(dates), dropped


def build_kr(get, key):
    if not key:
        raise ValueError("ECOS_API_KEY 미설정")
    dates = meeting_dates(get, BOK_URL, bok_dates)
    obs, dropped = decision_changes(dates, ecos_rates(key, get))
    return obs, len(dates), dropped


def build_trade(get, key):
    obs, n = parse_tariffs(get(FEDREG_URL + "?" + urllib.parse.urlencode(FEDREG_QUERY)))
    return obs, n, []


def whole(obs):
    return obs, len(obs), []


def build_us_kappa(get, key):
    obs, n, r2 = parse_jk_kappa(get(JKFED_URL).decode("utf-8-sig"), get(JKFED_SRC_URL).decode("utf-8-sig"))
    return obs, n, [], "R² %.3f" % r2


BUILDERS = {   # 시리즈 → build(get, key) → ({날짜: 값}, 수집한 사건 수, [값을 못 만든 사건 날짜][, 출력에 덧붙일 설명])
    "ev_energy": lambda get, key: whole(parse_energy(get(KAENZIG_URL))),
    "ev_eu_mp": lambda get, key: whole(parse_jk(get(JK_URL).decode("utf-8-sig"))),
    "ev_us_mp": lambda get, key: whole(parse_jk_fed(get(JKFED_URL).decode("utf-8-sig"), "pc1")),
    "ev_us_mp_pure": lambda get, key: whole(parse_jk_fed(get(JKFED_URL).decode("utf-8-sig"), "MP_median")),
    "ev_us_mp_info": lambda get, key: whole(parse_jk_fed(get(JKFED_URL).decode("utf-8-sig"), "CBI_median")),
    "ev_us_mp_kappa": build_us_kappa,   # {마지막 발표 달: 발표 30분 윈도우 2년물 변화(TFUT02) ~ pc1 기울기}, 사건 수 자리 = 회귀 n
    "ev_jp_mp": build_jp,
    "ev_kr_mp": build_kr,
    "ev_trade": build_trade,
    "ev_geo": lambda get, key: whole(parse_gpr(get(GPR_URL))),
}


def run(con, builders=BUILDERS, key=None, get=fetch):
    """시리즈마다 내려받아 저장하고 한 줄 출력. 실패는 그 시리즈만 건너뛴다. 하나라도 실패하면 1, 아니면 0."""
    con.execute(SCHEMA)
    vintage = datetime.date.today().isoformat()
    cache, fetch_get = {}, get
    get = lambda url: cache[url] if url in cache else cache.setdefault(url, fetch_get(url))   # noqa: E731 한 번 실행 동안 주소별 1번
    ok = True
    for sid, build in builders.items():
        try:
            obs, n, dropped, *info = build(get, key)
            if not obs:
                raise ValueError("값 0개")
            # 이번 목록에서 빠진 저장 날짜(규칙이 좁아졌거나 출처가 뺐다)는 0.0으로 덮어 사건에서 빠지게 한다
            zeroed = sorted(p for p in asof(con, sid) if p not in obs) if sid in ZERO_MISSING else []
            new = store(con, sid, {**obs, **dict.fromkeys(zeroed, 0.0)}, vintage)
        except Exception as e:
            msg = " ".join(str(e).split())
            if key:
                msg = msg.replace(key, "***")   # 이중 안전장치: ECOS 오류는 이미 URL을 버린다
            print("%-9s 실패: %s: %s" % (sid, type(e).__name__, msg[:300]))
            ok = False
            continue
        note = "  제외 %d (%s%s)" % (len(dropped), ", ".join(dropped[:5]), ", ..." if len(dropped) > 5 else "") \
            if dropped else ""
        note += "  0으로 %d" % len(zeroed) if zeroed else ""
        note += "  " + info[0] if info else ""
        print("%-9s 사건 %5d  값 %5d  신규 %5d  %s ~ %s%s" % (sid, n, len(obs), new, min(obs), max(obs), note))
    return 0 if ok else 1


def main(ids=None):
    ids = sys.argv[1:] if ids is None else ids
    unknown = [i for i in ids if i not in BUILDERS]
    if unknown:
        print("모르는 시리즈: %s (가능: %s)" % (", ".join(unknown), ", ".join(BUILDERS)), file=sys.stderr)
        return 2
    path = os.environ.get("KECHO_DB") or os.path.join(ROOT, "data", "kecho.sqlite")
    con = sqlite3.connect(path)
    try:
        return run(con, {i: BUILDERS[i] for i in ids} if ids else BUILDERS, key=os.environ.get("ECOS_API_KEY"))
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
