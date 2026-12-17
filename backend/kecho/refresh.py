"""API 프로세스 안의 자동 수집: 데몬 스레드가 KECHO_REFRESH_MIN분(기본 10, 0이면 끔)마다 공식 출처를 1번씩
수집하고(kecho.issues.collect_once, 출처별 결과·오류는 event_run에), KECHO_MARKET_REFRESH_MIN분(기본 60, 0이면 끔)마다
kecho.ingest.refresh(일별 시리즈, 없으면 건너뜀)를 부른다. 시작은 API의 lifespan(start)이 한다. 시험은 환경변수로 끈다.

POST /api/events/collect와 같은 잠금을 쓴다: 수집 중이면 이번 차례는 건너뛴다(그 반대는 409). DB 연결은 실행마다 따로
열고(busy timeout 30초) 없는 파일은 만들지 않는다. 어떤 예외도 스레드를 멈추지 않는다(stderr에 남긴다).
status()는 GET /api/events의 collected.auto.
"""
import datetime
import os
import sqlite3
import sys
import threading
import traceback
from contextlib import closing

from kecho import issues

STATE = {"enabled": False, "interval_min": 0, "last": None, "next": None, "market_last": None}


def minutes(name, default):
    """환경변수의 분(정수). 비었으면 default, 음수는 0(끔)."""
    v = os.environ.get(name, "").strip()
    return max(int(v), 0) if v else default


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def connect():
    path = os.environ.get("KECHO_DB") or os.path.join(issues.ROOT, "data", "kecho.sqlite")
    return sqlite3.connect("file:%s?mode=rw" % path, uri=True, timeout=30)


def market(con):
    """kecho.ingest.refresh(con)의 결과, 그 함수가 없으면 None. 순환 import를 피해 늦게 찾는다."""
    from kecho import ingest
    f = getattr(ingest, "refresh", None)
    return None if f is None else f(con)


def tick(lock, market_due):
    """1회: 잠금을 바로 잡으면 이슈 수집, market_due면 시장 데이터 갱신. 예외는 삼킨다.
    → 이슈 수집을 했는가."""
    ran, started = False, now()
    if lock.acquire(blocking=False):
        try:
            with closing(connect()) as con:
                issues.collect_once(con, issues.fetch)
            STATE["last"], ran = iso(started), True
        except Exception:
            traceback.print_exc(file=sys.stderr)
        finally:
            lock.release()
    if market_due:
        started = now()
        try:
            with closing(connect()) as con:
                if market(con) is not None:
                    STATE["market_last"] = iso(started)
        except Exception:
            traceback.print_exc(file=sys.stderr)
    return ran


def loop(stop, lock, every, market_every):
    """stop이 설정될 때까지 tick, every초 쉬고 반복. 시장 갱신은 market_every초(0이면 안 함)마다, 첫 tick에서 시작."""
    market_at = None
    while not stop.is_set():
        due = market_every > 0 and (market_at is None or (now() - market_at).total_seconds() >= market_every)
        if due:
            market_at = now()
        try:
            tick(lock, due)
        except Exception:   # tick이 이미 삼키지만, 상태 갱신 등 무엇이든 스레드를 죽이지 않게
            traceback.print_exc(file=sys.stderr)
        STATE["next"] = iso(now() + datetime.timedelta(seconds=every))
        stop.wait(every)


def start(lock):
    """환경변수를 읽어 loop를 데몬 스레드로 시작. → 멈출 때 set할 Event, 꺼져 있으면 None."""
    every, market_every = minutes("KECHO_REFRESH_MIN", 10), minutes("KECHO_MARKET_REFRESH_MIN", 60)
    STATE.update(enabled=every > 0, interval_min=every, last=None, market_last=None,
                 next=iso(now()) if every else None)
    if not every:
        return None
    stop = threading.Event()
    threading.Thread(target=loop, args=(stop, lock, every * 60, market_every * 60), daemon=True,
                     name="kecho-refresh").start()
    return stop


def status():
    return dict(STATE)
