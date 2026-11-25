"""사건 계열 수집 점검 (네트워크 없음, 메모리 DB, xlsx·dta는 메모리에서 만든다).

실행: cd backend && .venv/bin/python -B tests/test_eventdata.py   (pytest도 가능)
"""
import contextlib
import io
import json
import math
import os
import sqlite3
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kedt import eventdata as ev  # noqa: E402
from kedt.ingest import SCHEMA, asof  # noqa: E402


def raises(exc, fn, *args):
    try:
        fn(*args)
    except exc as e:
        return str(e)
    raise AssertionError("%s가 나야 한다" % exc.__name__)


def test_parse_energy():
    daily = pd.DataFrame({"Date/Contract": pd.to_datetime(["1999-11-30", "2014-11-27", "2020-04-12", "2025-08-03"]),
                          "Front": [1.0, -10.8, 2.0, -1.6], "PC": [0.5, -9.806385, float("nan"), -0.512057]})
    buf = io.BytesIO()
    with pd.ExcelWriter(buf) as w:
        daily.assign(PC=99.0).to_excel(w, sheet_name="Daily (pre-Covid)", index=False)   # 다른 시트는 읽지 않는다
        daily.to_excel(w, sheet_name="Daily", index=False)
    # 2000 이전은 빼고, 빈 PC는 빼고, 주말 날짜(2025-08-03 일요일)는 그대로
    assert ev.parse_energy(buf.getvalue()) == {"2014-11-27": -9.806385, "2025-08-03": -0.512057}
    buf = io.BytesIO()
    pd.concat([daily, daily.iloc[[1]]]).to_excel(buf, sheet_name="Daily", index=False)
    assert "같은 기간" in raises(ValueError, ev.parse_energy, buf.getvalue())


def test_parse_jk():
    text = ("date,pc1,STOXX50,MP_pm,CBI_pm,MP_median,CBI_median\n"
            "1999-12-02,0.01,0.1,0.01,0,0.02,-0.01\n"
            "2008-10-08,-0.1,1.0,-0.1,0,-0.0512,-0.0488\n"
            "2008-11-06,0.02,0.1,0.02,0,,0.01\n"
            "2025-10-30,0.00127043,0.35,0,0.00127043,-0.01065112,0.01192155\n")
    assert ev.parse_jk(text) == {"2008-10-08": -0.0512, "2025-10-30": -0.01065112}
    assert "열이 예상과" in raises(ValueError, ev.parse_jk, "date,pc1\n2008-10-08,0.1\n")


def test_boj_dates():
    html = """<li><a href="/en/mopo/mpmdeci/state_2017/index.htm">2017</a></li>
    <td>Jan.&nbsp;29,&nbsp;2016</td><td><a href="/en/mopo/mpmdeci/mpr_2016/k160129a.pdf">Statement</a></td>
    <td><a href="/en/mopo/mpmdeci/mpr_2016/k160129b.pdf">Introduction of QQE with a Negative Interest Rate</a></td>
    <td><a href="/en/mopo/mpmdeci/state_2016/k160315a.htm">Statement</a></td>
    <td><a href="/en/mopo/mpmdeci/mpr_2015/k151218a.pdf">last year's</a></td>
    <td><a href="/en/about/press/koen_2016/ko160203a.htm">speech</a></td>"""
    assert ev.boj_dates(html, 2016) == {"2016-01-29", "2016-03-15"}
    old = '<a href="/en/mopo/mpmdeci/mpr_2000/k000811.htm">x</a><a href="/en/mopo/mpmdeci/mpr_2000/k000811b.htm">y</a>'
    assert ev.boj_dates(old, 2000) == {"2000-08-11"}


def test_bok_dates():
    html = """<th scope="col">회의일자</th>
    <tr><th scope="row">01월 10일(목)</th><td>...</td></tr>
    <tr><th scope="row">10월 27일(월)</th><td>한국은행 기준금리 인하(2008. 10. 27).hwp</td></tr>
    <tr><th scope="row"> 12월 11일(목)</th></tr>"""
    assert ev.bok_dates(html, 2008) == {"2008-01-10", "2008-10-27", "2008-12-11"}


def test_parse_mof():
    text = ("Interest Rate,,,,,(Unit : %)\n"
            "Date,1Y,2Y,10Y,15Y\n"
            "1974/9/24,10.327,9.362,-,-\n"
            "2016/1/28,-0.012,-0.011,0.221,0.55\n"
            "2016/1/29,-0.04,-0.06,0.096,0.5\n"
            ",,,,\n"
            "\"  ??If you cannot download the latest csv data, please clear the browser's cache\",,,,\n")
    assert ev.parse_mof(text) == {"2016-01-28": 0.221, "2016-01-29": 0.096}
    assert "머리 행" in raises(ValueError, ev.parse_mof, "2016/1/29,0.1\n")


def test_decision_changes():
    obs = {"2000-02-01": 9.0, "2000-02-02": 9.1, "2000-02-07": 9.05}
    # 1월 6일: 그 전(그날 포함) 관측 없음. 2월 1일: 첫 관측이라 그 전 관측 없음. 2월 3일: 그날 관측 없음(휴일). 셋 다 빼고 센다.
    dates = {"2000-01-06", "2000-02-01", "2000-02-02", "2000-02-03", "2000-02-07"}
    out, dropped = ev.decision_changes(dates, obs)
    assert out == {"2000-02-02": 0.1, "2000-02-07": -0.05}, out   # 3일은 관측이 없으니 7일의 직전은 2일
    assert dropped == ["2000-01-06", "2000-02-01", "2000-02-03"]


def test_parse_tariffs():
    def doc(n, sub, title, signed):
        return {"document_number": n, "subtype": sub, "title": title, "signing_date": signed}
    rs = [doc("2018-04984", "Proclamation", "Adjusting Imports of Steel Into the United States", "2018-03-08"),
          doc("2018-04986", "Proclamation", "Adjusting Imports of Aluminum Into the United States", "2018-03-08"),
          doc("R1-2018-05000", "Proclamation", "Adjusting Imports of Steel Into the United States", "2018-03-20"),
          doc("C1-2025-01234", "Executive Order", "Imposing Duties To Address the Flow of Fentanyl", "2025-02-05"),
          doc("2025-02407", "Executive Order", "Imposing Duties To Address the Situation at Our Southern Border",
              "2025-02-01"),
          doc("2017-06968", "Executive Order", "Omnibus Report on Significant Trade Deficits", "2017-03-31"),
          doc("2016-31000", "Proclamation", "Adjusting Imports of Steel Into the United States", "2016-12-22"),
          doc("2019-00001", "Proclamation", "Adjusting Imports of Steel", None),
          doc("2017-14063", "Proclamation", "To Modify Duty-Free Treatment Under the Generalized System of Preferences "
                                            "and for Other Purposes", "2017-06-29"),
          doc("2021-28334", "Proclamation", "To Modify the Harmonized Tariff Schedule of the United States and for "
                                            "Other Purposes", "2021-12-23"),
          doc("2025-14897", "Executive Order", "Suspending Duty-Free De Minimis Treatment for All Countries",
              "2025-07-30")]
    obs, n = ev.parse_tariffs(json.dumps({"count": len(rs), "results": rs}))
    # 같은 날 2건 → 1.0 하나. 정정·재게재·관세 아닌 제목·2017년 전·서명일 없음·GSP·관세율표 정비는 빼고,
    # "Duty-Free"가 들어간 de minimis 면세 중단은 넣는다(issues.classify와 같은 규칙)
    assert obs == {"2018-03-08": 1.0, "2025-02-01": 1.0, "2025-07-30": 1.0} and n == 4, (obs, n)
    assert "페이지" in raises(ValueError, ev.parse_tariffs, json.dumps({"count": 1001, "results": rs}))


def test_gpr_innovation():
    days = pd.date_range("2000-01-01", periods=32, freq="D")
    level = pd.Series([10.0] * 30 + [13.0, 10.0], index=days)
    # 31일째: 13 − 앞 30일 평균 10 = 3.  32일째: 10 − (2~31일: 29×10 + 13)/30 = −0.1 (첫날은 창 밖, 당일은 창 밖).
    # 표준편차(ddof 1, 구간 = 31·32일째) = 3.1/√2. 1일째는 창이 비어 빠지고, 2~30일은 start(31일째) 전이라 빠진다.
    window = ("2000-01-31", "2000-02-01")
    z = ev.gpr_innovation(level, start="2000-01-31", sd_window=window)
    assert list(z) == ["2000-01-31", "2000-02-01"]
    assert abs(z["2000-01-31"] - 3 * math.sqrt(2) / 3.1) < 1e-6 and abs(z["2000-02-01"] + 0.1 * math.sqrt(2) / 3.1) < 1e-6
    # 새 날(구간 밖, 큰 값)이 붙어도 지난 날의 값은 그대로. 새 날 = (50 − (3~32일: 28×10 + 13 + 10)/30) / (3.1/√2)
    more = pd.concat([level, pd.Series([50.0], index=pd.DatetimeIndex(["2000-02-02"]))])
    z2 = ev.gpr_innovation(more, start="2000-01-31", sd_window=window)
    assert {d: z2[d] for d in z} == z and abs(z2["2000-02-02"] - (50 - 10.1) * math.sqrt(2) / 3.1) < 1e-5
    assert "구간" in raises(ValueError, ev.gpr_innovation, level, "2000-01-31", ("2001-01-01", "2001-12-31"))
    # .dta 경로: date·GPRD 열, 표준편차 표본은 FROM(2000-01-01) 이후
    df = pd.DataFrame({"date": pd.date_range("1999-12-01", periods=62, freq="D"),
                       "GPRD": [100.0] * 61 + [130.0], "N10D": 1})
    buf = io.BytesIO()
    df.to_stata(buf, write_index=False)
    z = ev.parse_gpr(buf.getvalue())
    assert min(z) == "2000-01-01" and len(z) == 31 and z["2000-01-31"] > 5 and z["2000-01-01"] == 0.0


def test_ecos_key_hidden():
    key = "SECRETKEY123"

    def boom(url):
        assert key in url
        raise OSError("failed to open " + url)
    msg = raises(RuntimeError, ev.ecos_rates, key, boom)
    assert key not in msg and "ECOS 요청 실패" in msg

    def ok(url):
        rows = [{"TIME": "20000201", "DATA_VALUE": "9.08"}, {"TIME": "20000202", "DATA_VALUE": "9.1"}]
        return json.dumps({"StatisticSearch": {"list_total_count": 2, "row": rows}}).encode()
    assert ev.ecos_rates(key, ok) == {"2000-02-01": 9.08, "2000-02-02": 9.1}


def run_quiet(*args, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = ev.run(*args, **kw)
    return code, out.getvalue().splitlines()


def test_run_isolation_and_exit_code():
    con = sqlite3.connect(":memory:")
    con.execute(SCHEMA)
    key = "SECRETKEY123"

    def bad(get, k):
        raise ValueError("boom https://ecos.bok.or.kr/api/%s/json" % k)
    good = {"ev_good": lambda get, k: ({"2008-10-27": 0.25, "2008-10-09": -0.1}, 3, ["2000-01-06"])}
    builders = {"ev_bad": bad, **good, "ev_empty": lambda get, k: ({}, 0, [])}
    code, lines = run_quiet(con, builders, key=key, get=None)
    assert code == 1, lines
    assert lines[0].startswith("ev_bad    실패: ValueError: boom") and key not in "\n".join(lines), lines
    assert lines[1] == "ev_good   사건     3  값     2  신규     2  2008-10-09 ~ 2008-10-27  제외 1 (2000-01-06)", lines
    assert lines[2].startswith("ev_empty  실패: ValueError: 값 0개"), lines
    assert asof(con, "ev_good") == {"2008-10-09": -0.1, "2008-10-27": 0.25}
    code, lines = run_quiet(con, good, key=key, get=None)   # 다시 돌리면 새 행 없음
    assert code == 0 and "신규     0" in lines[0], lines
    assert con.execute("SELECT COUNT(*) FROM observation").fetchone() == (2,)


def test_run_zeroes_dropped_trade_dates():
    con = sqlite3.connect(":memory:")
    con.execute(SCHEMA)
    con.execute("INSERT INTO observation VALUES ('ev_trade', '2017-06-29', 1.0, '2026-11-01')")   # 지난 vintage
    old = {"ev_trade": lambda get, k: ({"2017-06-29": 1.0, "2018-03-08": 1.0, "2021-12-23": 1.0}, 3, [])}
    new = {"ev_trade": lambda get, k: ({"2018-03-08": 1.0}, 1, [])}   # 규칙이 좁아져 두 날짜가 빠졌다
    assert run_quiet(con, old)[0] == 0                       # 오늘 vintage에 1.0 세 날짜(2017-06-29는 값이 같아 그대로)
    code, lines = run_quiet(con, new)
    assert code == 0 and lines == ["ev_trade  사건     1  값     1  신규     2  2018-03-08 ~ 2018-03-08  0으로 2"], lines
    assert asof(con, "ev_trade") == {"2017-06-29": 0.0, "2018-03-08": 1.0, "2021-12-23": 0.0}
    assert asof(con, "ev_trade", "2026-11-01") == {"2017-06-29": 1.0}   # 지난 vintage는 남는다(행을 지우지 않는다)
    # 오늘 넣은 2021-12-23의 1.0은 같은 날 행이라 0.0으로 바뀌고, 2017-06-29는 오늘 vintage 0.0이 새로 붙는다
    assert con.execute("SELECT COUNT(*) FROM observation").fetchone() == (4,)
    code, lines = run_quiet(con, new)   # 다시 돌리면 새 행 없음
    assert code == 0 and "신규     0" in lines[0] and con.execute("SELECT COUNT(*) FROM observation").fetchone() == (4,)
    con.execute("INSERT INTO observation VALUES ('ev_other', '2001-01-01', 1.0, '2026-11-01')")
    assert run_quiet(con, {"ev_other": lambda get, k: ({"2002-01-01": 1.0}, 1, [])})[0] == 0
    assert asof(con, "ev_other")["2001-01-01"] == 1.0   # ZERO_MISSING 밖의 시리즈는 그대로 둔다


def test_sources_cover_builders():
    assert set(ev.SOURCES) == set(ev.BUILDERS) == {"ev_energy", "ev_eu_mp", "ev_jp_mp", "ev_kr_mp", "ev_trade", "ev_geo"}
    assert all(set(s) == {"label", "unit", "citation", "url", "licence"} for s in ev.SOURCES.values())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
