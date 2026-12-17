"""수집 저장 규칙 점검 (네트워크 없음, 메모리 DB, 실제 xlsx 없음).

실행: cd backend && python3 tests/test_ingest.py   (pytest도 가능. pandas가 없으면 test_parse_mps·kappa·fomc를 건너뛴다)
"""
import contextlib
import datetime
import io
import json
import os
import sqlite3
import sys
import traceback
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import ingest  # noqa: E402
from kecho.ingest import SCHEMA, asof, ecos_rows, parse_ecos, parse_fred, parse_mps, store  # noqa: E402
from kecho.series import SERIES  # noqa: E402


def db():
    con = sqlite3.connect(":memory:")
    con.execute("PRAGMA reverse_unordered_selects = ON")  # ORDER BY 없는 조회는 순서가 뒤집혀 테스트에 걸린다
    con.execute(SCHEMA)
    return con


def count(con):
    return con.execute("SELECT COUNT(*) FROM observation").fetchone()[0]


def raises(fn, *args):
    """ValueError 메시지를 돌려준다. 예외가 없으면 실패."""
    try:
        fn(*args)
    except ValueError as e:
        return str(e)
    raise AssertionError("ValueError가 나야 한다")


def rows(pairs):
    return [{"TIME": t, "DATA_VALUE": v} for t, v in pairs]


def ecos(pairs, total=None):
    return {"StatisticSearch": {"list_total_count": len(pairs) if total is None else total, "row": rows(pairs)}}


def daily(n):
    """2000-01-03부터 n일의 (YYYYMMDD, 값 문자열)."""
    return [((datetime.date(2000, 1, 3) + datetime.timedelta(i)).strftime("%Y%m%d"), str(i)) for i in range(n)]


def pager(pairs, total=None, short=None):
    """ecos_rows용 가짜 get(첫 행, 끝 행): pairs를 그 행 구간만 돌려준다. 요청한 구간은 seen에 쌓인다.
    total = list_total_count (기본 len(pairs), 함수면 첫 행 → 값), short = 이 첫 행의 페이지에서 끝 행 1개를 뺀다."""
    seen = []

    def get(first, last):
        seen.append((first, last))
        n = total(first) if callable(total) else total
        page = pairs[first - 1:last]
        return ecos(page[:-1] if first == short else page, len(pairs) if n is None else n)
    return get, seen


def test_store_append_only_and_asof():
    con = db()
    obs = {"2026-09": 2.0, "2026-08": 1.0}                      # 일부러 역순으로 넣는다
    assert store(con, "x", obs, "2026-10-01") == 2               # 첫 수집: 전부
    assert list(asof(con, "x")) == ["2026-08", "2026-09"]        # 기간순
    assert store(con, "x", obs, "2026-10-01") == 0               # 같은 날 재실행
    assert store(con, "x", obs, "2026-10-15") == 0               # 다른 날 재실행
    assert store(con, "x", {"2026-08": 1.0, "2026-09": 2.5}, "2026-11-01") == 1  # 개정 1건
    assert count(con) == 3                                       # 옛 행 유지
    assert con.execute("SELECT value FROM observation WHERE period = '2026-09'"
                       " AND vintage = '2026-10-01'").fetchone() == (2.0,)
    assert asof(con, "x", "2026-10-31") == {"2026-08": 1.0, "2026-09": 2.0}  # 개정 전
    assert asof(con, "x", "2026-11-01") == {"2026-08": 1.0, "2026-09": 2.5}  # 개정 당일부터
    assert asof(con, "x") == {"2026-08": 1.0, "2026-09": 2.5}
    assert asof(con, "x", "2026-09-30") == {}                   # 첫 수집 전
    assert asof(con, "y") == {}                                 # 다른 시리즈와 섞이지 않음


def test_same_day_revision_replaces():
    con = db()
    store(con, "x", {"2026-09": 2.0}, "2026-10-01")
    store(con, "x", {"2026-09": 2.5}, "2026-11-01")
    assert store(con, "x", {"2026-09": 2.7}, "2026-11-01") == 1  # 실패하지 않고 그날 행 교체
    assert count(con) == 2
    assert asof(con, "x") == {"2026-09": 2.7}
    assert asof(con, "x", "2026-10-31") == {"2026-09": 2.0}


def test_parse_ecos():
    r = [("202609", "1390.12"), ("202609", ""), ("202610", ""), ("202611", None)]
    assert parse_ecos(rows(r), "M") == {"2026-09": 1390.12}                     # 빈 값은 건너뛰고 중복으로도 안 센다
    assert "같은 기간" in raises(parse_ecos, rows([("202609", "1"), ("202609", "2")]), "M")  # 항목 코드 누락
    assert "6자리" in raises(parse_ecos, rows([("2026Q3", "1")]), "M")                      # 월간 아님
    assert "6자리" in raises(parse_ecos, rows([("20260930", "1")]), "M")                    # 일별 TIME은 월간 주기에서 예외
    d = [("20260930", "1400.5"), ("20261002", "1401"), ("20261001", "")]
    assert parse_ecos(rows(d), "D") == {"2026-09-30": 1400.5, "2026-10-02": 1401.0}
    assert "8자리" in raises(parse_ecos, rows([("202609", "1")]), "D")                      # 월간 TIME은 일별 주기에서 예외
    assert "8자리" in raises(parse_ecos, rows([("2026-09-30", "1")]), "D")
    assert "같은 기간" in raises(parse_ecos, rows([("20260930", "1"), ("20260930", "2")]), "D")
    q = [("2026Q3", "100.5"), ("2026Q4", ""), ("2027Q1", None), ("2025Q4", "99")]
    assert parse_ecos(rows(q), "Q") == {"2026-Q3": 100.5, "2025-Q4": 99.0}              # 분기: YYYYQn → YYYY-Qn, 빈 값은 건너뜀
    for bad in ("202609", "20260930", "2026Q5", "2026Q0", "2026-Q3", "26Q3", "2026q3"):  # 월·일 TIME과 잘못된 분기는 분기 주기에서 예외
        assert "YYYYQn" in raises(parse_ecos, rows([(bad, "1")]), "Q"), bad
    assert "같은 기간" in raises(parse_ecos, rows([("2026Q3", "1"), ("2026Q3", "2")]), "Q")
    assert "6자리" in raises(parse_ecos, rows([("2026Q3", "1")]), "M") and "8자리" in raises(parse_ecos, rows([("2026Q3", "1")]), "D")
    assert all(c.split("/")[1] in ingest.ECOS_START for src, c, _ in SERIES.values() if src == "ecos")


def test_ecos_paging():
    """ECOS_PAGE행씩 list_total_count까지 이어 내려받는다. 행 수가 맞지 않거나 전체 수가 바뀌면 예외."""
    assert ingest.ECOS_PAGE == 1000
    pairs = daily(2345)
    get, seen = pager(pairs)
    obs = parse_ecos(ecos_rows(get), "D")
    assert seen == [(1, 1000), (1001, 2000), (2001, 3000)]
    assert len(obs) == 2345 and list(obs)[:2] == ["2000-01-03", "2000-01-04"] and obs["2006-06-03"] == 2343.0
    for n, want in ((1, [(1, 1000)]), (1000, [(1, 1000)]), (1001, [(1, 1000), (1001, 2000)])):
        get, seen = pager(pairs[:n])
        assert len(ecos_rows(get)) == n and seen == want, n
    msg = raises(ecos_rows, pager(pairs, short=1001)[0])                        # 중간 페이지가 1행 모자람
    assert "불일치" in msg and "2344" in msg
    assert "불일치" in raises(ecos_rows, pager(pairs, short=2001)[0])            # 마지막 페이지가 모자람
    assert "불일치" in raises(ecos_rows, pager(pairs, total=2346)[0])            # 전체 수보다 적게 옴
    assert "불일치" in raises(ecos_rows, pager(pairs, total=1500)[0])            # 전체 수보다 많이 옴
    assert "페이지마다" in raises(ecos_rows, pager(pairs, total=lambda first: 2345 + (first > 1))[0])
    err = {"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}
    msg = raises(ecos_rows, lambda first, last: err)
    assert "INFO-200" in msg and "해당하는 데이터가 없습니다." in msg
    assert "INFO-200" in raises(ecos_rows, lambda first, last: ecos(pairs[:1000], 2345) if first == 1 else err)
    assert ecos_rows(lambda first, last: ecos([])) == []                          # 0행(호출부가 '관측치 0개'로 거른다)


def test_parse_fred():
    head = "observation_date,GS2\n"
    assert parse_fred(head + "2026-09-01,3.5\n2026-10-01,.\n2026-11-01,\n", "GS2") == {"2026-09": 3.5}
    assert "같은 기간" in raises(parse_fred, head + "2026-09-01,3.5\n2026-09-02,3.6\n", "GS2")  # 일간 계열
    day = "observation_date,DFF\n1999-12-31,5.0\n2000-01-01,5.5\n2000-01-03,.\n2026-11-19,3.87\n2026-11-20,3.88\n2026-11-23,\n"
    assert parse_fred(day, "DFF/D") == {"2000-01-01": 5.5, "2026-11-19": 3.87, "2026-11-20": 3.88}  # 날짜 그대로, 2000-01-01부터
    assert "같은 기간" in raises(parse_fred, day, "DFF")                         # 같은 데이터라도 월간 코드면 예외
    assert "같은 기간" in raises(parse_fred, day + "2026-11-20,3.9\n", "DFF/D")  # 같은 날 2행
    assert "형식" in raises(parse_fred, day, "DGS2/D")                           # 머리글 = 코드의 ID 부분
    assert all((c + "/M").split("/")[1] in ingest.FRED_CYCLE for src, c, _ in SERIES.values() if src == "fred")


def test_parse_mps():
    try:
        import pandas as pd
    except ImportError:
        raise unittest.SkipTest("pandas 없음")
    df = pd.DataFrame({"Year": [2023, 2023, 2023, 2024], "Month": [11, 12, 10, 1],  # 행 순서는 상관없다
                       "MPS": [9.0, 9.0, 9.0, 9.0], "MPS_ORTH": [0.0, -0.08, 0.01, 0.0]})
    assert parse_mps(df, "MPS_ORTH") == {"2023-10": 0.01, "2023-11": 0.0, "2023-12": -0.08, "2024-01": 0.0}  # 0도 관측치
    nan = df.copy()
    nan.loc[1, "MPS_ORTH"] = float("nan")
    assert "NaN" in raises(parse_mps, nan, "MPS_ORTH")
    assert "연속" in raises(parse_mps, df.drop(index=0), "MPS_ORTH")                       # 2023-11 빠짐
    assert "같은 기간" in raises(parse_mps, pd.concat([df, df.iloc[[2]]]), "MPS_ORTH")    # 2023-10 두 번


def test_parse_kappa():
    try:
        import pandas as pd
    except ImportError:
        raise unittest.SkipTest("pandas 없음")
    nan = float("nan")
    x = [0.1, -0.2, 0.05, 0.3, -0.1]
    df = pd.DataFrame({
        "Date": pd.to_datetime(["1999-12-21", "2000-02-02", "2000-03-21", "2010-06-23", "2015-09-17", "2023-11-01",
                                "2023-12-13", "2000-06-28"]),
        "MPS_ORTH": [1.0] + x + [9.0, nan],
        "TNOTE02": [-5.0] + [0.01 + 0.7 * v for v in x] + [nan, 3.0]})
    # 1999-12(날짜 밖), 2023-12·2000-06(한쪽 결측)은 빠지고, 나머지 5개에서 기울기 0.7, R² 1
    obs, n, r2 = ingest.parse_kappa(df, "TNOTE02", "MPS_ORTH", "2000-01-01")
    assert list(obs) == ["2023-11"] and abs(obs["2023-11"] - 0.7) < 1e-12, obs   # 달 = 마지막으로 쓴 발표
    assert n == 5 and abs(r2 - 1) < 1e-12, (n, r2)
    assert "1개" in raises(ingest.parse_kappa, df, "TNOTE02", "MPS_ORTH", "2020-01-01")
    # 오차가 있으면: x = 0,1,2,3, y = 0,1,1,3 → 기울기 4.5/5 = 0.9, R² = 4.5²/(5·4.75) = 81/95
    noisy = pd.DataFrame({"Date": pd.to_datetime(["2001-01-31", "2001-03-20", "2001-05-15", "2001-06-27"]),
                          "MPS_ORTH": [0.0, 1.0, 2.0, 3.0], "TNOTE02": [0.0, 1.0, 1.0, 3.0]})
    obs, n, r2 = ingest.parse_kappa(noisy, "TNOTE02", "MPS_ORTH", "2000-01-01")
    assert list(obs) == ["2001-06"] and abs(obs["2001-06"] - 0.9) < 1e-12, obs
    assert n == 4 and abs(r2 - 81 / 95) < 1e-12, (n, r2)


def test_ecos_error_hides_key():
    def boom(url, timeout):
        raise ValueError("unknown url type: %r" % url)  # urllib 예외가 URL을 담는 경우
    key = os.urandom(8).hex()  # 소스에 없는 값이어야 traceback 소스 줄과 헷갈리지 않는다
    real, ingest.urllib.request.urlopen = ingest.urllib.request.urlopen, boom
    try:
        ingest.fetch_ecos("901Y009/M/0", key)
    except RuntimeError as e:
        tb = "".join(traceback.format_exception(type(e), e, e.__traceback__))
        assert key not in tb, tb
    else:
        raise AssertionError("예외가 나야 한다")
    finally:
        ingest.urllib.request.urlopen = real


def test_ecos_fetch_pages():
    """fetch_ecos: 페이지마다 행 구간만 바꾼 URL(일별은 20000101~오늘, 월간은 199001~이번 달), 어느 페이지에서
    실패하든 오류·traceback에 키가 없다."""
    key = os.urandom(8).hex()
    pairs = daily(2345)
    urls, fail = [], {}

    def fake(url, timeout):
        urls.append(url)
        first, last = (int(x) for x in url.split("/json/kr/")[1].split("/")[:2])
        if first in fail:
            if fail[first] == "net":
                raise ValueError("unknown url type: %r" % url)
            return io.BytesIO(json.dumps({"RESULT": {"CODE": "ERROR-100", "MESSAGE": "인증키가 유효하지 않습니다."}}).encode())
        return io.BytesIO(json.dumps(ecos(pairs[first - 1:last], len(pairs))).encode())
    real, ingest.urllib.request.urlopen = ingest.urllib.request.urlopen, fake
    try:
        obs = ingest.fetch_ecos("731Y003/D/0000003", key)
        assert len(obs) == 2345 and obs["2000-01-03"] == 0.0
        today = datetime.date.today()
        base = "https://ecos.bok.or.kr/api/StatisticSearch/%s/json/kr/%%d/%%d/731Y003/D/20000101/%s/0000003" % (
            key, today.strftime("%Y%m%d"))
        assert urls == [base % (1, 1000), base % (1001, 2000), base % (2001, 3000)], urls
        del urls[:]
        pairs = [("2026%02d" % m, "1") for m in range(1, 10)]
        assert len(ingest.fetch_ecos("901Y009/M/0", key)) == 9
        assert urls == ["https://ecos.bok.or.kr/api/StatisticSearch/%s/json/kr/1/1000/901Y009/M/199001/%s/0" % (
            key, today.strftime("%Y%m"))], urls
        del urls[:]
        pairs = [("2026Q1", "1"), ("2026Q2", "2")]
        assert ingest.fetch_ecos("200Y104/Q/1400", key) == {"2026-Q1": 1.0, "2026-Q2": 2.0}   # 분기: 1990Q1 ~ 이번 분기
        assert urls == ["https://ecos.bok.or.kr/api/StatisticSearch/%s/json/kr/1/1000/200Y104/Q/1990Q1/%dQ%d/1400" % (
            key, today.year, {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 2, 7: 3, 8: 3, 9: 3, 10: 4, 11: 4, 12: 4}[today.month])], urls
        pairs = daily(2345)
        for page, kind, err in ((1001, "net", RuntimeError), (2001, "net", RuntimeError), (2001, "result", ValueError)):
            fail.clear()
            fail[page] = kind
            try:
                ingest.fetch_ecos("731Y003/D/0000003", key)
            except err as e:
                tb = "".join(traceback.format_exception(type(e), e, e.__traceback__))
                assert key not in tb and "http" not in tb, tb
                assert ("%d~%d행" % (page, page + 999) if kind == "net" else "ERROR-100") in str(e), e
            else:
                raise AssertionError("예외가 나야 한다")
    finally:
        ingest.urllib.request.urlopen = real


def test_main_args():
    """main: 모르는 id는 내려받기 전에 한 줄 오류와 종료 코드 2(DB를 만들지 않는다)."""
    import tempfile
    out, old = io.StringIO(), os.environ.get("KECHO_DB")
    real = ingest.refresh
    with tempfile.TemporaryDirectory() as d:
        os.environ["KECHO_DB"] = path = os.path.join(d, "x.sqlite")
        try:
            with contextlib.redirect_stdout(out):
                assert ingest.main(["kr_ccsi", "nope"]) == 2
            assert out.getvalue() == "알 수 없는 시리즈: nope\n", out.getvalue()
            assert not os.path.exists(path)                                             # 오류면 DB 파일을 만들지 않는다
            seen = []
            ingest.refresh = lambda con, ids, log=None: seen.append(ids) or [{"id": ids[0], "fetched": 0, "new": 0, "last": None, "error": None}]
            with contextlib.redirect_stdout(io.StringIO()):
                assert ingest.main(["kr_gdp", "kr_ccsi"]) == 0
            assert seen == [["kr_gdp"], ["kr_ccsi"]], seen                              # 준 id만, 준 순서대로
        finally:
            ingest.refresh = real
            if old is None:
                os.environ.pop("KECHO_DB", None)
            else:
                os.environ["KECHO_DB"] = old


def test_parse_fomc():
    try:
        import pandas as pd
    except ImportError:
        raise unittest.SkipTest("pandas 없음")
    nan = float("nan")
    df = pd.DataFrame({"Date": pd.to_datetime(["1999-12-21", "1999-12-21", "2000-02-02", "2001-09-17", "2023-12-13",
                                               "2000-03-21", "2000-01-01"]),
                       "MPS_ORTH": [1.0, 2.0, 0.05, nan, -0.02, 0.0, 0.3]})
    want = {"2000-01-01": 0.3, "2000-02-02": 0.05, "2000-03-21": 0.0, "2023-12-13": -0.02}
    # 2000-01-01 이전(같은 날 2번인 1999-12-21 포함)은 빠지고(시작일 당일은 포함), 빈 값은 빼고, 0은 관측치
    assert ingest.parse_fomc(df, "MPS_ORTH", "2000-01-01") == want
    assert "같은 기간" in raises(ingest.parse_fomc, pd.concat([df, df.iloc[[2]]]), "MPS_ORTH", "2000-01-01")
    assert "같은 기간" in raises(ingest.parse_fomc, pd.concat([df, df.iloc[[3]]]), "MPS_ORTH", "2000-01-01")  # 빈 값 행끼리도
    real = pd.read_excel
    try:                                                                         # fetch_mps: Date 열이 있으면 발표일별
        pd.read_excel = lambda f, sheet_name: df
        assert ingest.fetch_mps("FOMC (update 2023)/MPS_ORTH") == want
        monthly = pd.DataFrame({"Year": [2023, 2023], "Month": [11, 12], "MPS_ORTH": [0.0, -0.08]})
        pd.read_excel = lambda f, sheet_name: monthly
        assert ingest.fetch_mps("Monthly (update 2023)/MPS_ORTH") == {"2023-11": 0.0, "2023-12": -0.08}
    finally:
        pd.read_excel = real


def test_refresh():
    """refresh: 시리즈별 결과 dict, 한 시리즈 실패·키 없음·없는 id가 다른 시리즈를 막지 않고, 예외·출력 없음."""
    key = os.urandom(8).hex()
    csvs = {"DFF": "observation_date,DFF\n2026-11-20,3.88\n2026-11-21,3.88\n",
            "GS2": "observation_date,GS2\n2026-10-01,3.5\n"}
    urls = []

    def fake(url, timeout):
        urls.append(url)
        if url.startswith(ingest.FRED_URL):
            fid = url[len(ingest.FRED_URL):]
            if fid not in csvs:
                raise ValueError("HTTP Error 404")
            return io.BytesIO(csvs[fid].encode())
        return io.BytesIO(json.dumps(ecos([("20261120", "2.5"), ("20261123", "2.5")])).encode())
    ids = ["us_rate_d", "us_ffr_d", "nope", "kr_base_d", "us_rate"]
    real, ingest.urllib.request.urlopen = ingest.urllib.request.urlopen, fake
    old = os.environ.pop("ECOS_API_KEY", None)
    out = io.StringIO()
    try:
        con = db()
        with contextlib.redirect_stdout(out):
            res = ingest.refresh(con, ids)
        assert [r["id"] for r in res] == ids and all(set(r) == {"id", "fetched", "new", "last", "error"} for r in res)
        bad, ffr, nope, base, rate = res
        assert bad["error"].startswith("ValueError: HTTP Error 404") and bad["new"] == 0, bad  # DGS2 없음
        assert ffr == {"id": "us_ffr_d", "fetched": 2, "new": 2, "last": "2026-11-21", "error": None}, ffr
        assert nope["error"].startswith("KeyError"), nope
        assert base == {"id": "kr_base_d", "fetched": 0, "new": 0, "last": None, "error": "ECOS_API_KEY 미설정"}, base
        assert rate == {"id": "us_rate", "fetched": 1, "new": 1, "last": "2026-10", "error": None}, rate
        assert urls == [ingest.FRED_URL + "DGS2", ingest.FRED_URL + "DFF", ingest.FRED_URL + "GS2"], urls  # ECOS 요청 없음
        assert asof(con, "us_ffr_d") == {"2026-11-20": 3.88, "2026-11-21": 3.88} and asof(con, "us_rate_d") == {}
        os.environ["ECOS_API_KEY"] = key
        with contextlib.redirect_stdout(out):
            res = ingest.refresh(con, ["kr_base_d", "us_ffr_d"])
        assert [(r["new"], r["last"], r["error"]) for r in res] == [(2, "2026-11-23", None), (0, "2026-11-21", None)], res
        assert len(ingest.refresh(con)) == len(SERIES)                                 # 기본 = 전체
        real_ecos, ingest.fetch_ecos = ingest.fetch_ecos, lambda code, k: {}["no %s" % k]  # 키가 담긴 예외
        try:
            err = ingest.refresh(con, ["kr_base_d"])[0]["error"]
        finally:
            ingest.fetch_ecos = real_ecos
        assert key not in err and "<ECOS_API_KEY>" in err, err
        assert out.getvalue() == "", out.getvalue()
    finally:
        ingest.urllib.request.urlopen = real
        if old is None:
            os.environ.pop("ECOS_API_KEY", None)
        else:
            os.environ["ECOS_API_KEY"] = old


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
            except unittest.SkipTest as e:
                print("skip", name, "-", e)
                continue
            print("ok", name)
