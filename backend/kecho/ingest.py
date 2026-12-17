"""FRED·ECOS·SF 연준 로컬 파일 수집 → SQLite observation (추가 전용).

실행: cd backend && python3 -m kecho.ingest [시리즈 id ...]   (id가 없으면 전체. us_mps*는 pandas·openpyxl 필요, 없으면 그 줄만 실패)
백그라운드 작업: refresh(con, ids) (출력·예외 없이 시리즈별 결과 dict)
DB: 환경변수 KECHO_DB, 없으면 <저장소>/data/kecho.sqlite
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
import urllib.request

from kecho.series import SERIES

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MPS_FILE = os.path.join(ROOT, "data", "external", "frbsf_mps", "monetary-policy-surprises-data.xlsx")
FOMC_FROM = "2000-01-01"  # kappa 회귀와 발표별 서프라이즈에 쓰는 첫 발표일 (VAR 표본 시작과 맞춤)

SCHEMA = """
CREATE TABLE IF NOT EXISTS observation (
  series_id TEXT NOT NULL,
  period    TEXT NOT NULL,   -- 관측 기간 'YYYY-MM'(월간), 'YYYY-Qn'(분기) 또는 'YYYY-MM-DD'(일별, 발표일)
  value     REAL NOT NULL,
  vintage   TEXT NOT NULL,   -- 이 값을 처음 확인한 날짜 'YYYY-MM-DD'
  PRIMARY KEY (series_id, period, vintage)
)"""

# ponytail: 키 없는 CSV 엔드포인트. 막히거나(rate limit) ALFRED 빈티지가 필요해지면
# 공식 api.stlouisfed.org + FRED_API_KEY로 바꾼다.
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
FRED_CYCLE = {"M": (7, ""), "D": (10, "2000-01-01")}  # 코드 'ID[/주기]'의 주기(없으면 M) → (기간 자릿수, 첫 날짜)

# ponytail: 매번 처음부터 ECOS_PAGE행씩 순서대로 전부 다시 내려받는다(일별 시리즈 하나에 약 7회 요청).
# 느려지거나 요청 한도에 걸리면 DB의 마지막 기간 이후만 내려받도록 바꾼다.
ECOS_URL = ("https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/{first}/{last}/"
            "{stat}/{cycle}/{start}/{end}/{items}")
ECOS_PAGE = 1000                                  # 요청 1회의 최대 행 수
ECOS_START = {"M": "199001", "D": "20000101", "Q": "1990Q1"}   # 주기별 요청 시작. TIME 꼴도 이와 같다(6자리, 8자리, YYYYQn)


def asof(con, series_id, when="9999-12-31"):
    """when 시점에 알 수 있던 값 {기간: 값}. 기간별로 vintage <= when 중 최신 행. 미래정보 누출 방지의 전부."""
    return dict(con.execute(
        "SELECT period, value FROM observation o WHERE series_id = ? AND vintage = ("
        " SELECT MAX(vintage) FROM observation"
        " WHERE series_id = o.series_id AND period = o.period AND vintage <= ?)"
        " ORDER BY period",
        (series_id, when)))


def store(con, series_id, obs, vintage):
    """새 기간이거나 값이 바뀐 기간만 추가하고 넣은 행 수를 돌려준다. 같은 날 다시 바뀌면 그날 행만 교체."""
    known = asof(con, series_id, vintage)
    rows = [(series_id, p, v, vintage) for p, v in obs.items() if known.get(p) != v]
    with con:
        con.executemany("INSERT OR REPLACE INTO observation (series_id, period, value, vintage)"
                        " VALUES (?, ?, ?, ?)", rows)
    return len(rows)


def by_period(pairs):
    """(기간, 값) → dict. 같은 기간이 또 나오면 조용히 덮어쓰지 않고 예외."""
    out = {}
    for p, v in pairs:
        if p in out:
            raise ValueError("같은 기간이 2번 이상(%s): 항목 코드 누락 또는 주기가 다른 계열" % p)
        out[p] = v
    return out


def parse_fred(text, code):
    """FRED CSV → 월간 코드('GS2')면 {'YYYY-MM': 값}, 일별 코드('DFF/D')면 2000-01-01부터 {'YYYY-MM-DD': 값}.
    결측('', '.')은 건너뛴다. 같은 기간이 2번이면(월간 코드에 일별 계열, 일별 코드에 같은 날 2행) 예외."""
    fid, _, cycle = code.partition("/")
    n, start = FRED_CYCLE[cycle or "M"]
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or rows[0] != ["observation_date", fid]:
        raise ValueError("FRED 응답 형식이 예상과 다르다: %r" % (rows[0][:2] if rows else None))
    return by_period((d[:n], float(v)) for d, v in rows[1:] if v not in ("", ".") and d >= start)


def fetch_fred(code):
    with urllib.request.urlopen(FRED_URL + code.partition("/")[0], timeout=60) as r:
        return parse_fred(r.read().decode("utf-8-sig"), code)


def ecos_rows(get):
    """get(첫 행, 끝 행) → StatisticSearch 응답. ECOS_PAGE행씩 list_total_count까지 내려받아 행 목록으로 잇는다.
    RESULT 응답(오류·데이터 없음), 페이지마다 다른 전체 행 수, 이어 붙인 행 수 ≠ 전체 행 수는 예외."""
    rows, total, first = [], None, 1
    while total is None or first <= total:
        payload = get(first, first + ECOS_PAGE - 1)
        if "RESULT" in payload:
            r = payload["RESULT"]
            raise ValueError("ECOS %s: %s" % (r.get("CODE"), r.get("MESSAGE")))
        body = payload["StatisticSearch"]
        n = int(body["list_total_count"])
        if total not in (None, n):
            raise ValueError("ECOS 전체 행 수가 페이지마다 다르다: %d, %d" % (total, n))
        total = n
        rows += body["row"]
        first += ECOS_PAGE
    if len(rows) != total:
        raise ValueError("ECOS 행 수 불일치: 전체 %d행, 내려받은 행 %d" % (total, len(rows)))
    return rows


def parse_ecos(rows, cycle):
    """StatisticSearch 행 → {기간: 값}. 주기 M: TIME YYYYMM → 'YYYY-MM', D: YYYYMMDD → 'YYYY-MM-DD',
    Q: YYYYQn(n = 1~4) → 'YYYY-Qn'. 꼴이 주기와 다른 TIME은 예외. 빈 값은 건너뛴다."""
    n = len(ECOS_START[cycle])
    form, what = ("[0-9]{4}Q[1-4]", "YYYYQn 꼴이") if cycle == "Q" else ("[0-9]{%d}" % n, "%d자리 숫자가" % n)
    for x in rows:
        if not re.fullmatch(form, x["TIME"]):
            raise ValueError("ECOS TIME이 주기 %s의 %s 아니다: %r" % (cycle, what, x["TIME"]))
    return by_period((x["TIME"][:4] + "-" + x["TIME"][4:6] + ("-" + x["TIME"][6:] if n == 8 else ""),
                      float(x["DATA_VALUE"])) for x in rows if x.get("DATA_VALUE") not in (None, ""))


def fetch_ecos(code, key):
    stat, cycle, items = code.split("/", 2)
    start = ECOS_START[cycle]
    today = datetime.date.today()
    end = "%dQ%d" % (today.year, (today.month - 1) // 3 + 1) if cycle == "Q" else today.strftime("%Y%m%d")[:len(start)]

    def get(first, last):
        url = ECOS_URL.format(key=key, first=first, last=last, stat=stat, cycle=cycle, start=start, end=end, items=items)
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.load(r)
        except Exception as e:
            # 키가 URL 경로에 있다. 원래 예외(메시지·속성에 URL이 담길 수 있음)는 버리고 형식·상태코드만 남긴다.
            raise RuntimeError("ECOS 요청 실패(%d~%d행): %s %s" % (first, last, type(e).__name__, getattr(e, "code", ""))) from None
    return parse_ecos(ecos_rows(get), cycle)


def parse_mps(df, col):
    """SF 연준 Monetary Policy Surprises의 Monthly 시트(열 Year, Month, col) → {'YYYY-MM': 값}.
    FOMC 발표가 없는 달은 원자료에서 0이고 그대로 관측치로 둔다. 빈 값(NaN)·중복 달·빠진 달은 예외."""
    if df[col].isna().any():
        raise ValueError("%s에 빈 값(NaN)이 %d개 있다" % (col, df[col].isna().sum()))
    obs = by_period(("%04d-%02d" % (y, m), float(v)) for y, m, v in zip(df["Year"], df["Month"], df[col]))
    n = [int(p[:4]) * 12 + int(p[5:]) for p in sorted(obs)]
    if n and n[-1] - n[0] + 1 != len(n):
        raise ValueError("달이 연속되지 않는다: %s ~ %s에 %d개월뿐" % (min(obs), max(obs), len(n)))
    return obs


def parse_kappa(df, y, x, start):
    """FOMC 발표 단위 시트(열 Date, y, x) → ({마지막으로 쓴 발표의 달: 기울기}, n, R²).
    start('YYYY-MM-DD') 이후 발표 중 y와 x가 둘 다 있는 행에서 y를 상수와 x에 회귀한 기울기. 3행 미만이면 예외."""
    d = df.loc[df["Date"] >= start, ["Date", y, x]].dropna()
    if len(d) < 3:
        raise ValueError("%s ~ %s: %s 이후 쓸 수 있는 발표가 %d개뿐" % (y, x, start, len(d)))
    kappa = d[x].cov(d[y]) / d[x].var()
    return {d["Date"].max().strftime("%Y-%m"): float(kappa)}, len(d), float(d[x].corr(d[y]) ** 2)


def parse_fomc(df, col, start):
    """FOMC 발표 단위 시트(열 Date, col) → {'YYYY-MM-DD': 값}. start('YYYY-MM-DD') 이후 발표만, 빈 값(NaN)은 뺀다.
    같은 날짜가 2번이면(빈 값 행 포함) 예외."""
    d = df[df["Date"] >= start]
    obs = by_period((t.strftime("%Y-%m-%d"), float(v)) for t, v in zip(d["Date"], d[col]))
    return {p: v for p, v in obs.items() if not math.isnan(v)}


def fetch_mps(code, log=None):
    """로컬 파일 MPS_FILE에서 읽는다. 네트워크를 쓰지 않는다. pandas·openpyxl 필요.
    '시트/열' → Year·Month 시트면 {'YYYY-MM': 값}(parse_mps), Date 시트면 {'YYYY-MM-DD': 값}(parse_fomc).
    '시트/y열~x열' → {마지막 발표 달: 기울기}(parse_kappa, log가 있으면 n·R²를 log로).

    갱신: https://www.frbsf.org/research-and-insights/data-and-indicators/monetary-policy-surprises/ 에서
    새 파일을 내려받아 MPS_FILE 자리의 파일을 바꿔 넣고, series.py의 us_mps·us_mps_kappa·us_mps_fomc 코드에서 시트 이름
    ('Monthly (update 2023)', 'FOMC (update 2023)')을 새 파일의 시트 이름으로 바꾼 뒤 수집을 돌린다.
    달라진 값·새 달만 새 vintage로 저장되고 옛 값은 남는다.
    """
    import pandas as pd  # 여기서만: FRED·ECOS 수집은 pandas 없는 Python에서도 돈다
    sheet, col = code.rsplit("/", 1)
    df = pd.read_excel(MPS_FILE, sheet_name=sheet)
    if "~" not in col:
        return parse_fomc(df, col, FOMC_FROM) if "Date" in df else parse_mps(df, col)
    y, x = col.split("~")
    obs, n, r2 = parse_kappa(df, y, x, FOMC_FROM)
    if log:
        log("%s ~ %s 회귀(%s 이후 발표): n %d  R² %.4f  기울기 %.6f" % (y, x, FOMC_FROM, n, r2, next(iter(obs.values()))))
    return obs


NO_KEY = "ECOS_API_KEY 미설정"


def refresh(con, ids=None, log=None):
    """ids(기본: SERIES 전체)를 내려받아 저장하고 시리즈마다 {"id", "fetched"(내려받은 관측 수), "new"(새로 넣은 행 수),
    "last"(내려받은 최신 기간), "error"(성공이면 None)}를 ids 순서로 돌려준다. 한 시리즈의 실패(키 없음 = NO_KEY,
    없는 id 포함)는 그 dict의 error에만 남고 예외를 올리지 않는다. error엔 URL·키가 없다. 출력하지 않는다
    (log를 주면 kappa 회귀 요약만 log로)."""
    con.execute(SCHEMA)
    key = os.environ.get("ECOS_API_KEY")
    vintage = datetime.date.today().isoformat()
    out = []
    for sid in SERIES if ids is None else ids:
        r = {"id": sid, "fetched": 0, "new": 0, "last": None, "error": None}
        out.append(r)
        try:
            source, code, _ = SERIES[sid]
            if source == "ecos" and not key:
                r["error"] = NO_KEY
                continue
            if source == "fred":
                obs = fetch_fred(code)
            elif source == "frbsf":
                obs = fetch_mps(code, log)
            else:
                obs = fetch_ecos(code, key)
            if not obs:
                raise ValueError("관측치 0개")
            r.update(fetched=len(obs), new=store(con, sid, obs, vintage), last=max(obs))
        except Exception as e:
            # ECOS 메시지엔 줄바꿈이 있다. KeyError 등은 형식명이 없으면 뜻을 알 수 없다.
            # fetch_ecos가 URL을 버리지만, 어디서 오든 키는 한 번 더 가린다.
            msg = "%s: %s" % (type(e).__name__, " ".join(str(e).split()))
            r["error"] = msg.replace(key, "<ECOS_API_KEY>") if key else msg
    return out


def main(argv=()):
    ids = list(argv) or list(SERIES)
    bad = [s for s in ids if s not in SERIES]
    if bad:
        print("알 수 없는 시리즈: %s" % ", ".join(bad))
        return 2
    path = os.environ.get("KECHO_DB") or os.path.join(ROOT, "data", "kecho.sqlite")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = sqlite3.connect(path)
    ok = True
    for sid in ids:  # 한 시리즈씩: 내려받는 대로 한 줄 출력
        r = refresh(con, [sid], print)[0]
        if r["error"] == NO_KEY:
            print("%-12s 건너뜀: %s" % (sid, NO_KEY))
        elif r["error"]:
            print("%-12s 실패: %s" % (sid, r["error"]))
        else:
            print("%-12s 관측 %5d  신규 %5d  최신 %s" % (sid, r["fetched"], r["new"], r["last"]))
        ok = ok and not r["error"]
    con.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
