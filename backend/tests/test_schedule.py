"""정책 일정 점검(네트워크 없음): CSV 읽기 검사, at 계산(서머타임), 실제 schedule.csv.

실행: cd backend && .venv/bin/python -B tests/test_schedule.py
"""
import csv
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import schedule  # noqa: E402

GOOD = {"id": "fed-2026-12", "date": "2026-12-09", "time": "14:00", "institution": "fed", "title": "FOMC", "changed": "0", "note": "", "source_url": "https://x.org/a", "checked": "2026-11-25"}


def load(*rows, encoding="utf-8"):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "s.csv")
        with open(path, "w", encoding=encoding, newline="") as f:
            w = csv.DictWriter(f, schedule.COLUMNS)
            w.writeheader()
            w.writerows(rows)
        return schedule.load(path)


def bad(want, *rows):
    """ValueError가 나야 하고 줄 번호와 이유가 들어 있어야 한다. 메시지를 돌려준다."""
    try:
        load(*rows)
    except ValueError as e:
        assert want in str(e) and ".csv:" in str(e), (want, str(e))
        return str(e)
    raise AssertionError("ValueError가 나야 한다: %s" % want)


def test_load_ok():
    late = dict(GOOD, id="a", time="")
    early = dict(GOOD, id="b", time="09:00")
    out = load(late, GOOD, early)
    assert [e["id"] for e in out] == ["b", "fed-2026-12", "a"]          # 같은 날은 시각순, 시각 없음은 뒤
    assert out[2]["time"] is None and out[2]["at"] is None and out[1]["changed"] is False
    assert out[0]["tz"] == "America/New_York" and out[0]["type"] == "us_mp"                 # 기관이 정한다
    assert list(out[0]) == ["id", "date", "time", "tz", "at", "institution", "type", "title", "changed", "note",
                            "source_url", "checked"]


def test_load_bad():
    assert ".csv:3:" in bad("date 형식", GOOD, dict(GOOD, id="x", date="2026-1-09"))   # 헤더가 1줄, 둘째 데이터가 3줄
    bad("달력에 없다", dict(GOOD, date="2026-02-30"))
    bad("time 형식", dict(GOOD, time="2pm"))
    bad("모르는 institution", dict(GOOD, institution="pboc"))
    bad("id 중복", GOOD, GOOD)
    bad("https", dict(GOOD, source_url="http://x.org"))
    bad("checked 형식", dict(GOOD, checked="어제"))
    bad("id 형식", dict(GOOD, id="a b"))


def test_load_shape():
    text = ",".join(schedule.COLUMNS) + "\n"
    with tempfile.TemporaryDirectory() as d:
        def write(body, enc="utf-8"):
            path = os.path.join(d, "t.csv")
            with open(path, "w", encoding=enc, newline="") as f:
                f.write(body)
            return path
        row = ",".join(GOOD[c] if c != "note" else "" for c in schedule.COLUMNS)
        assert schedule.load(write(text + row + "\n", "utf-8-sig"))[0]["id"] == "fed-2026-12"   # Excel의 BOM
        for body, want in ((text + row.rsplit(",", 1)[0] + "\n", "열 수가 다르다"),        # 열 누락
                           (text + row + ",x\n", "열 수가 다르다"),                          # 열 초과
                           (text.replace("institution", "tz") + row + "\n", "헤더"),         # 헤더 불일치
                           ("id,date\n", "헤더")):
            try:
                schedule.load(write(body))
            except ValueError as e:
                assert want in str(e), (want, str(e))
            else:
                raise AssertionError(want)


def test_changed_needs_note():
    bad("note에", dict(GOOD, changed="1"))
    bad("note에", dict(GOOD, changed="1", note="  "))
    assert load(dict(GOOD, changed="1", note="2026-11-30 공식 일정에서 12월 9일로 바뀜"))[0]["changed"] is True


def test_at_dst():
    assert load(GOOD)[0]["at"] == "2026-12-09T19:00:00Z"                                 # 뉴욕 겨울 UTC-5
    assert load(dict(GOOD, date="2027-06-09"))[0]["at"] == "2027-06-09T18:00:00Z"       # 뉴욕 여름 UTC-4
    berlin = dict(GOOD, time="14:15", institution="ecb")
    assert load(dict(berlin, date="2027-03-18"))[0]["at"] == "2027-03-18T13:15:00Z"      # 베를린 겨울 UTC+1
    assert load(dict(berlin, date="2027-04-29"))[0]["at"] == "2027-04-29T12:15:00Z"      # 베를린 여름 UTC+2


def test_real_file():
    out = schedule.load()
    assert [e["date"] for e in out if e["institution"] == "ecb"][-1] == "2027-12-16"
    assert out and all(e["source_url"].startswith("https://") and e["checked"] for e in out)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
