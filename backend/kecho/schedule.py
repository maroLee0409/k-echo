"""앞으로의 통화정책 회의 일정: 손으로 관리하는 schedule.csv를 검사해 읽는다(표준 라이브러리 calendar와 이름이 겹치지 않게 schedule).
일정은 각 기관의 공식 일정 페이지에서 사람이 옮긴다. 고치려면 schedule.csv에 한 줄을 더하거나 바꾼다(열 설명은 row의 검사가 곧 규칙).
date·time은 기관 현지 기준이다. 시간대와 사건 연구 유형은 기관이 정하므로(INSTITUTIONS) 파일에 없다.
시각이 있으면 zoneinfo로 UTC ISO(at)를 계산한다(서머타임을 손으로 세지 않는다). 시각은 공식 페이지에 적혀 있을 때만 채운다.
changed=1인 줄은 note에 무엇이 언제 바뀌었는지 적어야 한다(비면 ValueError)."""
import csv
import datetime
import os
import re
from zoneinfo import ZoneInfo

from kecho.events import TYPES

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schedule.csv")
COLUMNS = ["id", "date", "time", "institution", "title", "changed", "note", "source_url", "checked"]
# 기관 id: (화면 이름, 사건 연구 유형 id, IANA 시간대)
INSTITUTIONS = {"fed": ("미국 연방준비제도", "us_mp", "America/New_York"), "ecb": ("유럽중앙은행", "eu_mp", "Europe/Berlin"),
                "boj": ("일본은행", "jp_mp", "Asia/Tokyo"), "bok": ("한국은행", "kr_mp", "Asia/Seoul")}
assert all(v[1] in TYPES for v in INSTITUTIONS.values())
NOTICE = "손으로 관리하는 일정이다. 기관이 일정을 바꿀 수 있으니 공식 페이지를 확인한다. 투자 조언이 아니다."


def row(r):
    """CSV 한 줄(dict)을 검사해 API 모양 dict로. 틀리면 ValueError(줄 번호는 load가 붙인다)."""
    if not re.fullmatch(r"[\w-]{1,40}", r["id"]):
        raise ValueError("id 형식: %r" % r["id"])
    for col, pat in (("date", r"\d{4}-\d{2}-\d{2}"), ("checked", r"\d{4}-\d{2}-\d{2}"), ("time", r"(\d{2}:\d{2})?")):
        if not re.fullmatch(pat, r[col]):
            raise ValueError("%s 형식: %r" % (col, r[col]))
    try:
        day = datetime.date.fromisoformat(r["date"])
        datetime.date.fromisoformat(r["checked"])
        clock = datetime.time.fromisoformat(r["time"]) if r["time"] else None
    except ValueError as e:
        raise ValueError("날짜·시각이 달력에 없다: %s" % e)
    if r["institution"] not in INSTITUTIONS:
        raise ValueError("모르는 institution: %r" % r["institution"])
    if not r["title"] or r["changed"] not in ("0", "1"):
        raise ValueError("title이 비었거나 changed가 0/1이 아니다")
    if r["changed"] == "1" and not r["note"].strip():
        raise ValueError("changed=1이면 note에 무엇이 언제 바뀌었는지 적어야 한다")
    if not r["source_url"].startswith("https://"):
        raise ValueError("source_url은 https여야 한다: %r" % r["source_url"])
    _, typ, tz = INSTITUTIONS[r["institution"]]
    at = None
    if clock:
        at = datetime.datetime.combine(day, clock, ZoneInfo(tz)).astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": r["id"], "date": r["date"], "time": r["time"] or None, "tz": tz, "at": at,
            "institution": r["institution"], "type": typ, "title": r["title"], "changed": r["changed"] == "1",
            "note": r["note"], "source_url": r["source_url"], "checked": r["checked"]}


def load(path=PATH):
    """schedule.csv 전부를 날짜순(같은 날은 시각, 없으면 뒤)으로. 틀린 줄이 있으면 'path:줄 번호: 이유'의 ValueError."""
    with open(path, encoding="utf-8-sig", newline="") as f:   # utf-8-sig: Excel이 붙이는 BOM을 받아 준다
        rd = csv.DictReader(f)
        if rd.fieldnames != COLUMNS:
            raise ValueError("%s: 헤더가 %s이어야 한다" % (path, ",".join(COLUMNS)))
        out, seen = [], set()
        for r in rd:
            where = "%s:%d" % (path, rd.line_num)
            if None in r or None in r.values():   # 열이 많거나 모자란 줄
                raise ValueError("%s: 열 수가 다르다" % where)
            try:
                e = row(r)
                if e["id"] in seen:
                    raise ValueError("id 중복: %r" % e["id"])
            except ValueError as ex:
                raise ValueError("%s: %s" % (where, ex)) from None
            seen.add(e["id"])
            out.append(e)
    return sorted(out, key=lambda e: (e["date"], e["at"] is None, e["at"] or "", e["id"]))
