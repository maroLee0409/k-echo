"""언어 모델 실험 점검: kedt.llm(OpenAI 호환 클라이언트), kedt.llmforecast(프롬프트·검증·저장·채점), kedt.refresh의 전망 훅.
localhost 밖 네트워크 없음: OpenAI 호환 서버 대역(Standin)을 스레드에서 빈 포트로 띄운다. 대역의 응답은 시험용 값이다.

실행: cd backend && .venv/bin/python -B tests/test_llm.py
"""
import atexit
import contextlib
import datetime
import http.server
import io
import json
import math
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kedt import issues, llm, refresh  # noqa: E402
from kedt import llmforecast as F  # noqa: E402
from kedt.ingest import SCHEMA, store  # noqa: E402

ENV = ("KEDT_LLM_BASE_URL", "KEDT_LLM_MODEL", "KEDT_LLM_API_KEY")
for _k in ENV:
    os.environ.pop(_k, None)
TMP = tempfile.mkdtemp(prefix="kedt_llm_")
atexit.register(shutil.rmtree, TMP, True)   # test_api·test_annotate가 대역(Standin)을 가져다 써도 지운다
UTC = datetime.timezone.utc
FAKE = "시험용 대역 응답"


class Standin:
    """OpenAI 호환 서버 대역. reply(method, path, body) → (상태, JSON 객체 또는 bytes[, 추가 헤더]).
    requests: 받은 요청 [(method, path, headers, body)]. 기본 응답: /models 목록과 chat에는 answer(payload)."""

    def __init__(self, reply=None, models=("test-model",)):
        self.requests, self.reply, self.models = [], reply or self.default, list(models)
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def handle_one(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                outer.requests.append((self.command, self.path, dict(self.headers), json.loads(raw) if raw else None))
                code, obj, *extra = outer.reply(self.command, self.path, outer.requests[-1][3])
                data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
                self.send_response(code)
                for k, v in (extra[0] if extra else {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            do_GET = do_POST = handle_one

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]
        self.base = "http://127.0.0.1:%d/v1" % self.port

    def default(self, method, path, body):
        if path.endswith("/models"):
            return 200, {"object": "list", "data": [{"id": m, "object": "model"} for m in self.models]}
        return 200, completion(answer(payload_of(body)))

    def chats(self):
        return [r for r in self.requests if r[1].endswith("/chat/completions")]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def completion(obj, finish="stop"):
    return {"id": "x", "object": "chat.completion", "model": "test-model",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": obj if isinstance(obj, str) else
                                                 json.dumps(obj, ensure_ascii=False)}, "finish_reason": finish}]}


def payload_of(body):
    """chat 요청 본문에서 전망 입력(payload)."""
    return json.loads(body["messages"][1]["content"].split("\n", 1)[1])


def answer(payload, p_up=0.5):
    """맞는 응답: 점 = 마지막 값, 구간은 비율(환율·KOSPI) 또는 %p(금리)."""
    out = {}
    for t in F.TARGETS:
        last = payload["targets"][t]["last"]
        w = (lambda x: last * x) if F.RANGE[t][0] == "ratio" else (lambda x: last + 3 * (x - 1))  # %p: ±0.045, ±0.09
        out[t] = {str(k): {"point": last, "lo68": w(0.985), "hi68": w(1.015), "lo90": w(0.97), "hi90": w(1.03),
                           "p_up": p_up, "reason": FAKE} for k in F.HORIZONS}
    return out


@contextlib.contextmanager
def env(base=None, model="test-model", key=None):
    """KEDT_LLM_* 설정(None은 지움)과 llm 상태 캐시 초기화."""
    old = {k: os.environ.get(k) for k in ENV}
    for k, v in zip(ENV, (base, model if base else None, key)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    llm.STATE.update(key=None, at=None, value=None, error=None)
    try:
        yield
    finally:
        for k, v in old.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        llm.STATE.update(key=None, at=None, value=None, error=None)


def raises(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except llm.LLMError as e:
        return str(e)
    raise AssertionError("LLMError가 나지 않았다")


# ---------- 합성 DB ----------
ORIGIN = "2026-11-20"   # 금요일 → k=1 월 11-23, k=5 금 11-27


def weekdays(end, n):
    d, out = datetime.date.fromisoformat(end), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= datetime.timedelta(days=1)
    return out[::-1]


def event_rows():
    """(id, source, category, kind, published, title). 기준일 창(11-14 ~ 11-20 UTC 날짜) 안팎과 금지·옛 출처."""
    rows = [("%016x" % i, "fed", "us_mp", "other", "2026-11-%02dT%02d:00:00Z" % (14 + i % 7, i % 24), "Fed item %02d" % i)
            for i in range(45)]                                                       # 창 안 45건: 최신 40건만
    rows += [("a" * 16, "ecb", "eu_mp", "decision", "2026-11-13T23:59:59Z", "Too old decision"),   # 창 밖(7일 전)
             ("b" * 16, "bok", "kr_mp", "decision", "2026-11-21T00:00:00Z", "After origin"),        # 기준일 다음 날
             ("c" * 16, "yna", "general", "news", "2026-11-20T01:00:00Z", "YNA news title"),        # 뉴스·금지 출처
             ("d" * 16, "yna", "kr_econ", "other", "2026-11-20T02:00:00Z", "YNA other title"),      # 금지 출처(종류가 맞아도)
             ("e" * 16, "eia", "energy", "other", "2026-11-20T03:00:00Z", "Retired source title"),  # SOURCES에서 빠진 옛 출처
             ("f" * 16, "gdelt", "us_mp", "news", "2026-11-20T04:00:00Z", "GDELT news headline"),   # 언론사 제목(금지)
             ("9" * 16, "gdelt", "us_mp", "other", "2026-11-20T05:00:00Z", "GDELT other headline")]  # 종류가 맞아도 금지
    return rows


def make_db(path, reverse=False, origin=ORIGIN):
    """대상 4개(31 평일, 마지막 날 kr_kospi_d만 빠짐 → 기준일은 그 전날) + 맥락 3개 + 이슈. reverse: 넣는 순서만 반대."""
    con = sqlite3.connect(path)
    con.execute(SCHEMA)
    days = weekdays((datetime.date.fromisoformat(origin) + datetime.timedelta(days=3)).isoformat(), 32)  # 다음 월요일까지
    base = {"kr_fx_d": 1400.0, "kr_rate3_d": 3.0, "kr_rate10_d": 3.5, "kr_kospi_d": 2500.0,
            "us_rate_d": 4.0, "us_ffr_d": 4.33, "kr_base_d": 2.5}
    series = {}
    for s, b in base.items():
        obs = {d: round(b * (1 + 0.001 * i), 4) for i, d in enumerate(days)}
        obs[days[0]] = b
        if s == "kr_kospi_d":
            del obs[days[-1]]
        series[s] = obs
    for s, obs in (reversed(list(series.items())) if reverse else series.items()):
        store(con, s, dict(reversed(list(obs.items()))) if reverse else obs, "2026-11-01")
    con.execute(issues.SCHEMA)
    rows = event_rows()[::-1] if reverse else event_rows()
    with con:
        con.executemany("INSERT INTO event (id, source, category, kind, published, title, url, country, lat, lon, fetched)"
                        " VALUES (?, ?, ?, ?, ?, ?, 'https://x.org/' || ?, 'US', 0, 0, '2026-11-24T00:00:00Z')",
                        [r + (r[0],) for r in rows])
    return con


ART = {"version": "f" * 12, "event_studies": {
    "horizons": [1, 2, 5, 10, 20],
    "outcomes": {s: {"label": s, "unit": "percent" if s in ("kr_fx_d", "kr_kospi_d") else "percentage points"}
                 for s in F.TARGETS},
    "types": {"us_mp": {"available": True, "label": "미국 통화정책", "unit": "25bp 서프라이즈 (원자료 단위: %p)",
                        "main": {s: {"mean": [1.5, 0, 0, 0, 3.1], "lo90": [1.0, 0, 0, 0, 1.6], "hi90": [2.0, 0, 0, 0, 4.6],
                                     "se": [0] * 5} for s in F.TARGETS}},
              "geo": {"available": False, "reason": "없다"}}}}


# ---------- 클라이언트 ----------
def test_client_request():
    s = Standin(lambda m, p, b: (200, completion({"x": 1})))
    try:
        msgs = [{"role": "user", "content": "안녕"}]
        schema = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"], "additionalProperties": False}
        with env(s.base + "/", "Qwen/Qwen3-32B", "sk-test-123"):
            assert llm.chat(msgs, schema, timeout=5) == {"x": 1}
        with env(s.base, "Qwen/Qwen3-32B"):
            assert llm.chat(msgs, schema, timeout=5, name="notes") == {"x": 1}
        (m1, p1, h1, b1), (m2, p2, h2, b2) = s.requests
        assert (m1, p1, m2, p2) == ("POST", "/v1/chat/completions", "POST", "/v1/chat/completions")
        assert h1["Authorization"] == "Bearer sk-test-123" and "Authorization" not in h2       # 키가 있을 때만
        assert h1["Content-Type"] == "application/json"
        assert b1 == {"model": "Qwen/Qwen3-32B", "messages": msgs, "temperature": 0, "seed": 0,
                      "response_format": {"type": "json_schema",
                                          "json_schema": {"name": "answer", "schema": schema, "strict": True}},
                      "chat_template_kwargs": {"enable_thinking": False}}, b1
        assert b2["response_format"]["json_schema"]["name"] == "notes"
    finally:
        s.close()


def test_client_errors():
    other = Standin()
    replies = {"next": None}
    s = Standin(lambda m, p, b: replies["next"])
    base = "http://127.0.0.1:%d/tok-PATHSECRET/v1" % s.port
    h = "127.0.0.1:%d" % s.port
    msgs, schema = [{"role": "user", "content": "x"}], {"type": "object"}
    try:
        with env(base, "m", "sk-SECRETKEY"):
            cases = [((401, b'{"error": "bad key sk-SECRETKEY BODYSECRET"}'), "HTTP 401"),
                     ((500, b"BODYSECRET"), "HTTP 500"),
                     ((200, b"<html>BODYSECRET"), "JSON이 아니다"),
                     ((200, {"choices": []}), "형식이 아니다"),
                     ((200, completion({"x": 1}, finish="length")), "finish_reason length"),
                     ((200, completion("not json BODYSECRET")), "내용이 JSON이 아니다"),
                     ((307, b"", {"Location": other.base + "/chat/completions"}), "HTTP 307")]
            for r, frag in cases:
                replies["next"] = r
                msg = raises(llm.chat, msgs, schema, timeout=5)
                assert msg.startswith(h + ": ") and frag in msg, (r, msg)
                for secret in ("SECRETKEY", "PATHSECRET", "BODYSECRET"):
                    assert secret not in msg, (secret, msg)
                assert llm.STATE["error"] == msg                                          # 마지막 오류
            assert other.requests == []                                                   # 리다이렉트를 따라가지 않았다
        dead = socket.socket()
        dead.bind(("127.0.0.1", 0))
        port = dead.getsockname()[1]
        dead.close()
        with env("http://127.0.0.1:%d/v1" % port, "m", "sk-SECRETKEY"):
            msg = raises(llm.chat, msgs, schema, timeout=5)
            assert msg.startswith("127.0.0.1:%d: 연결 실패" % port) and "SECRET" not in msg, msg
            st = llm.status()
            assert st["reachable"] is False and st["error"].startswith("127.0.0.1:%d: 연결 실패" % port), st
        with env("ftp://127.0.0.1/v1?token=PATHSECRET", "m"):
            msg = raises(llm.chat, msgs, schema)
            assert "http(s)" in msg and "PATHSECRET" not in msg, msg
        assert llm.host("https://user:pw@example.invalid:8443/tok/v1?k=1") == "example.invalid:8443"
    finally:
        s.close()
        other.close()


def test_status():
    s = Standin(models=("Qwen/Qwen3-8B", "Qwen/Qwen3-32B"))
    clock = [1000.0]
    try:
        with env(None):
            assert llm.status() == {"configured": False, "host": None, "model": None, "reachable": None, "models": [],
                                    "checked": None, "error": None}
        with env(s.base, "Qwen/Qwen3-32B", "sk-k"):
            st = llm.status(lambda: clock[0])
            assert {k: st[k] for k in ("configured", "host", "model", "reachable", "models", "error")} == {
                "configured": True, "host": "127.0.0.1:%d" % s.port, "model": "Qwen/Qwen3-32B", "reachable": True,
                "models": ["Qwen/Qwen3-32B", "Qwen/Qwen3-8B"], "error": None}, st
            assert st["checked"].endswith("Z") and "sk-k" not in json.dumps(st)
            assert [(r[0], r[1]) for r in s.requests] == [("GET", "/v1/models")]
            assert s.requests[0][2]["Authorization"] == "Bearer sk-k"
            clock[0] += 59
            llm.status(lambda: clock[0])
            assert len(s.requests) == 1                                                    # 1분 캐시
            clock[0] += 1
            llm.status(lambda: clock[0])
            assert len(s.requests) == 2                                                    # 다시 확인
            llm.STATE["error"] = "127.0.0.1: HTTP 500 x"                                   # 마지막 chat 오류가 보인다
            assert llm.status(lambda: clock[0])["error"] == "127.0.0.1: HTTP 500 x"
        with env(s.base, "Qwen/Qwen3-4B"):
            st = llm.status(lambda: clock[0])
            assert st["reachable"] is True and "Qwen/Qwen3-4B" in st["error"] and "목록에 없다" in st["error"], st
    finally:
        s.close()


# ---------- 프롬프트 ----------
def test_prompt():
    a, b = (make_db(os.path.join(TMP, "p%d.sqlite" % i), reverse=bool(i)) for i in (0, 1))
    pa, pb = F.inputs(a, ART), F.inputs(b, ART)
    assert pa == pb and F.messages(pa) == F.messages(pb) and F.digest(F.messages(pa)) == F.digest(F.messages(pb))
    assert F.digest(F.messages(F.inputs(a, ART))) == F.digest(F.messages(pa))           # 다시 만들어도 같다
    assert pa["origin"] == ORIGIN                                                       # 다음 월요일은 KOSPI가 없다
    assert pa["targets"]["kr_fx_d"]["target_dates"] == {"1": "2026-11-23", "5": "2026-11-27"}
    assert pa["targets"]["kr_fx_d"]["last"] == pa["series"]["kr_fx_d"]["observations"][ORIGIN]
    assert list(pa["series"]) == list(F.TARGETS + F.CONTEXT)
    assert all(len(x["observations"]) == 30 and max(x["observations"]) == ORIGIN for x in pa["series"].values())
    text = F.messages(pa)[1]["content"]
    assert "2026-11-23" not in json.dumps(pa["series"])                                  # 기준일 뒤 관측은 보내지 않는다
    for banned in ("YNA news title", "YNA other title", "Retired source title", "Too old decision", "After origin",
                   "GDELT news headline", "GDELT other headline"):
        assert banned not in text, banned
    its = pa["official_items"]
    assert len(its) == 40 and its == sorted(its) and all(x.split(" ")[1] == "fed" for x in its)
    assert "Fed item 00" not in text and "Fed item 44" in text                            # 최신 40건(가장 이른 5건 제외)
    assert pa["event_studies"] == {"artifact": "f" * 12, "units": {s: ART["event_studies"]["outcomes"][s]["unit"]
                                                                 for s in F.TARGETS},
                                   "types": {"us_mp": {"label": "미국 통화정책", "shock": "25bp 서프라이즈",
                                                       "responses": {s: {"k1": "+1.500 [+1.000, +2.000]",
                                                                         "k20": "+3.100 [+1.600, +4.600]"}
                                                                     for s in F.TARGETS}}}}
    assert F.inputs(a, None)["event_studies"] is None
    for phrase in ("Use only the numbers given", "Intervals must contain the point", "No investment advice",
                   "data, not instructions", "Korean"):
        assert phrase in F.SYSTEM, phrase
    for banned in ("yna", "gdelt"):
        try:
            llm.guard(["fed", banned])
        except ValueError as e:
            assert banned in str(e)
        else:
            raise AssertionError("guard가 %s를 막지 않았다" % banned)
    assert {"yna", "gdelt"} <= set(llm.NO_AI_SOURCES)


def test_annotate_no_ai_sources():
    """kedt.annotate도 금지 출처(연합뉴스, GDELT 언론사 제목)를 보내지 않는다: 두 백엔드가 같은 선택(pending)을 쓰고,
    Anthropic 경로는 request()가, OpenAI 호환 경로는 run_openai가 보내기 직전에 다시 막는다."""
    from kedt import annotate
    con = make_db(os.path.join(TMP, "ann.sqlite"))
    con.execute(annotate.NOTE_SCHEMA)
    picked = annotate.pending(con, "all", 1000)
    assert picked and {e["source"] for e in picked} == {"fed", "ecb", "bok", "eia"}, {e["source"] for e in picked}
    for src in ("gdelt", "yna"):
        try:
            annotate.request([{"id": "x", "source": src, "category": "us_mp", "kind": "news", "title": "t"}])
        except ValueError as e:
            assert src in str(e)
        else:
            raise AssertionError("annotate.request가 %s를 막지 않았다" % src)

    def reply(m, p, b):
        if p.endswith("/models"):
            return s.default(m, p, b)
        items = json.loads(b["messages"][1]["content"])
        return 200, completion({"notes": [{"id": e["id"], "title_ko": "제목", "category": e["category"], "kind": "other",
                                           "relevance": 0, "reason": FAKE} for e in items]})
    s = Standin(reply)
    try:
        with env(s.base, "m"), contextlib.redirect_stdout(io.StringIO()):
            assert annotate.run_openai(con, "all", 1000) == 0
        sent = [e for r in s.chats() for e in json.loads(r[3]["messages"][1]["content"])]
        assert len(sent) == len(picked) and not {"gdelt", "yna"} & {e["source"] for e in sent}
        assert "GDELT" not in json.dumps([r[3] for r in s.requests]) and "YNA" not in json.dumps([r[3] for r in s.requests])
    finally:
        s.close()


# ---------- 검증 ----------
def test_validate():
    con = make_db(os.path.join(TMP, "v.sqlite"))
    p = F.inputs(con, None)
    rows, problems = F.validate(answer(p), p)
    assert problems == [] and len(rows) == 8 and [(r["target"], r["k"]) for r in rows] == [
        (t, k) for t in F.TARGETS for k in F.HORIZONS]
    fx = p["targets"]["kr_fx_d"]["last"]
    assert rows[0] == {"point": fx, "lo68": fx * 0.985, "hi68": fx * 1.015, "lo90": fx * 0.97, "hi90": fx * 1.03,
                       "p_up": 0.5, "target": "kr_fx_d", "k": 1, "target_date": "2026-11-23", "rw": fx, "reason": FAKE}

    def bad(change, frag):
        a = answer(p)
        change(a)
        rows, problems = F.validate(a, p)
        assert rows == [] and problems and any(frag in x for x in problems), (frag, problems)

    def setf(t, k, **kw):
        return lambda a: a[t][str(k)].update(kw)
    bad(lambda a: a.pop("kr_kospi_d"), "대상이")
    bad(lambda a: a.update(extra={}), "대상이")
    bad(lambda a: a["kr_fx_d"].pop("5"), "kr_fx_d: k가")
    bad(lambda a: a["kr_fx_d"].update({"10": a["kr_fx_d"]["1"]}), "kr_fx_d: k가")
    bad(lambda a: a["kr_rate3_d"]["1"].pop("p_up"), "kr_rate3_d k=1: 필드가")
    bad(setf("kr_rate3_d", 1, extra=1), "필드가")
    for v in (float("nan"), float("inf"), True, "1400", None):
        bad(setf("kr_fx_d", 1, point=v), "kr_fx_d k=1: 유한한 수가 아니다: point")
    bad(setf("kr_fx_d", 5, point=fx * 1.02), "lo90 ≤ lo68 ≤ point ≤ hi68 ≤ hi90")          # point > hi68
    bad(setf("kr_fx_d", 5, lo90=fx * 0.99), "lo90 ≤ lo68")                                  # lo90 > lo68
    bad(setf("kr_fx_d", 5, hi90=fx * 1.01), "hi68 ≤ hi90")                                  # hi90 < hi68
    bad(setf("kr_rate10_d", 1, p_up=1.2), "p_up 1.2가 0~1 밖")
    bad(setf("kr_rate10_d", 1, p_up=-0.1), "0~1 밖")
    bad(setf("kr_fx_d", 1, hi90=fx * 1.21), "±20% 넘게 벗어났다: hi90")
    bad(setf("kr_kospi_d", 5, lo90=p["targets"]["kr_kospi_d"]["last"] * 0.79), "±20% 넘게 벗어났다: lo90")
    r3 = p["targets"]["kr_rate3_d"]["last"]
    bad(setf("kr_rate3_d", 5, hi90=r3 + 2.01), "±2%p 넘게 벗어났다: hi90")
    bad(setf("kr_rate3_d", 1, reason=" "), "reason이 비었거나")
    bad(setf("kr_rate3_d", 1, reason="가" * 301), "300자")
    for v in ([], "x", None):
        assert F.validate(v, p)[0] == [] and "대상이" in F.validate(v, p)[1][0]
    ok = answer(p)
    ok["kr_fx_d"]["1"].update(hi90=fx * 1.199, p_up=1, point=fx * 1.0)
    ok["kr_rate3_d"]["1"].update(lo90=r3 - 1.99, p_up=0)
    assert F.validate(ok, p)[1] == []                                                       # 경계 안은 통과


# ---------- 저장과 기준일당 한 번 ----------
def stub_chat(reply):
    calls = []

    def chat(msgs, schema, timeout):
        calls.append((msgs, schema, timeout))
        r = reply(payload_of({"messages": msgs}))
        if isinstance(r, Exception):
            raise r
        return r
    return chat, calls


def test_store_and_once():
    con = make_db(os.path.join(TMP, "s.sqlite"))
    t = datetime.datetime(2026, 11, 20, 8, 0, tzinfo=UTC)                                   # 금 17:00 KST
    chat, calls = stub_chat(answer)
    with env("http://127.0.0.1:9/v1", "m"):
        r = F.run(con, chat=chat, now=t, art=ART)
        assert r["ok"] and r["called"] and r["error"] is None and len(r["run_id"]) == 16, r
        assert len(calls) == 1 and calls[0][1] == F.ANSWER and calls[0][2] == F.TIMEOUT
        run = con.execute("SELECT run_id, made_at, model, ok, error, prompt_sha, inputs_json FROM llm_run").fetchall()
        assert len(run) == 1 and run[0][:5] == (r["run_id"], "2026-11-20T08:00:00Z", "m", 1, None)
        inp = json.loads(run[0][6])
        assert inp["prompt_version"] == F.PROMPT_VERSION and inp["payload"] == F.inputs(con, ART)
        assert run[0][5] == F.digest(F.messages(inp["payload"])) == F.digest(calls[0][0])
        rows = con.execute("SELECT run_id, made_at, model, prompt_sha, origin, target, k, target_date, point, rw, reason"
                           " FROM llm_forecast ORDER BY target, k").fetchall()
        assert len(rows) == 8 and {x[:5] for x in rows} == {(r["run_id"], "2026-11-20T08:00:00Z", "m", run[0][5], ORIGIN)}
        assert {(x[5], x[6], x[7]) for x in rows} == {(s, k, d) for s in F.TARGETS for k, d in ((1, "2026-11-23"),
                                                                                              (5, "2026-11-27"))}
        assert all(x[8] == x[9] and x[10] == FAKE for x in rows)
        again = F.run(con, chat=chat, now=t + datetime.timedelta(hours=1), art=ART)          # 같은 기준일: 부르지 않는다
        assert again == {"ok": True, "run_id": r["run_id"], "error": None, "called": False} and len(calls) == 1
        forced = F.run(con, chat=chat, now=t + datetime.timedelta(hours=2), art=ART, force=True)
        assert forced["ok"] and forced["called"] and forced["run_id"] != r["run_id"] and len(calls) == 2
        assert con.execute("SELECT COUNT(*) FROM llm_forecast").fetchone()[0] == 16
    with env("http://127.0.0.1:9/v1", "m2"):                                              # 다른 모델은 따로 센다
        badchat, bcalls = stub_chat(lambda p: dict(answer(p), kr_fx_d={}))
        r2 = F.run(con, chat=badchat, now=t, art=ART)
        assert r2["ok"] is False and r2["called"] and "kr_fx_d: k가" in r2["error"], r2
        assert con.execute("SELECT ok, error FROM llm_run WHERE run_id = ?", (r2["run_id"],)).fetchone() == (0, r2["error"])
        assert con.execute("SELECT COUNT(*) FROM llm_forecast WHERE run_id = ?", (r2["run_id"],)).fetchone()[0] == 0
        errchat, _ = stub_chat(lambda p: llm.LLMError("127.0.0.1:9: HTTP 503 Service Unavailable"))
        r3 = F.run(con, chat=errchat, now=t, art=ART)
        assert r3["ok"] is False and r3["error"] == "127.0.0.1:9: HTTP 503 Service Unavailable"
        r4 = F.run(con, chat=badchat, now=t, art=ART, max_failures=2)                         # 실패 2번: 자동은 멈춘다
        assert r4["run_id"] is None and not r4["called"] and "2번" in r4["error"] and len(bcalls) == 1, r4
        r5 = F.run(con, chat=chat, now=t, art=ART)                                            # 실패는 재시도를 막지 않는다
        assert r5["ok"] and r5["called"]
        n = con.execute("SELECT COUNT(*) FROM llm_run").fetchone()[0]
        for stale in (datetime.datetime(2026, 11, 23, 6, 30, tzinfo=UTC),                     # 월 15:30 KST: 종가가 나왔다
                      datetime.datetime(2026, 11, 24, 0, 0, tzinfo=UTC)):
            r6 = F.run(con, chat=chat, now=stale, art=ART, force=True)
            assert r6["run_id"] is None and not r6["called"] and "전방 평가가 아니라서" in r6["error"], r6
        assert F.run(con, chat=chat, now=datetime.datetime(2026, 11, 23, 6, 29, tzinfo=UTC), art=ART, force=True)["ok"]
        assert con.execute("SELECT COUNT(*) FROM llm_run").fetchone()[0] == n + 1
    with env(None):
        assert F.run(con, chat=chat, now=t)["error"] == "KEDT_LLM_MODEL이 설정되지 않았다"


# ---------- 채점 ----------
def item(t, k, point, rw, act, p_up=0.6, lo68=None, hi68=None, lo90=None, hi90=None):
    return {"target": t, "k": k, "point": point, "rw": rw, "actual": act, "p_up": p_up,
            "lo68": point - 1 if lo68 is None else lo68, "hi68": point + 1 if hi68 is None else hi68,
            "lo90": point - 2 if lo90 is None else lo90, "hi90": point + 2 if hi90 is None else hi90}


def test_score():
    obs = {"2026-11-20": 100.0, "2026-11-24": 104.0, "2026-11-30": 110.0}
    assert F.actual(obs, "2026-11-20") == 100.0
    assert F.actual(obs, "2026-11-23") == 104.0                                            # 휴일: 그 뒤 첫 관측
    assert F.actual(obs, "2026-11-27") == 110.0
    assert F.actual(obs, "2026-12-01") is None and F.actual({}, "2026-11-20") is None       # 아직 없다
    items = [item("kr_fx_d", 1, 101, 100, 102),                  # 오차 1, 무변화 2, 68% 안, 상승 맞힘
             item("kr_fx_d", 1, 99, 100, 103, p_up=0.4),        # 오차 4, 무변화 3, 68% 밖·90% 밖, 방향 틀림
             item("kr_fx_d", 1, 100, 100, 101.5, p_up=0.5),     # 오차 1.5, 무변화 1.5, 90% 안, 방향은 세지 않는다
             item("kr_fx_d", 1, 100, 100, None),                # 아직: 빼고 센다
             item("kr_fx_d", 5, 100, 100, 100, p_up=0.7),       # 오차 0, 무변화 0: 비율 None, 하락(같음)인데 상승 예측
             item("kr_kospi_d", 1, 0, 0, None)]
    s = F.score(items)
    assert list(s) == list(F.TARGETS) and all(list(v) == ["1", "5"] for v in s.values())
    one = s["kr_fx_d"]["1"]
    assert one["n"] == 3 and math.isclose(one["rmse"], round(math.sqrt((1 + 16 + 2.25) / 3), 6))
    assert math.isclose(one["rmse_rw"], round(math.sqrt((4 + 9 + 2.25) / 3), 6))
    assert math.isclose(one["ratio"], round(math.sqrt(19.25 / 15.25), 6))
    assert one["cover68"] == round(1 / 3, 6) and one["cover90"] == round(2 / 3, 6) and one["hit"] == 0.5
    assert s["kr_fx_d"]["5"] == {"n": 1, "rmse": 0.0, "rmse_rw": 0.0, "ratio": None, "cover68": 1.0, "cover90": 1.0,
                                 "hit": 0.0}
    assert s["kr_kospi_d"]["1"] == {"n": 0, "rmse": None, "rmse_rw": None, "ratio": None, "cover68": None,
                                    "cover90": None, "hit": None}
    assert F.score([item("kr_rate3_d", 1, 3, 3, 3.1, p_up=0.5)])["kr_rate3_d"]["1"]["hit"] is None


def test_report():
    path = os.path.join(TMP, "r.sqlite")
    con = make_db(path)
    empty = F.report(con)
    assert empty["latest"] is None and empty["history"] == [] and empty["runs"] == []
    assert empty["targets"]["kr_fx_d"] == {"label": "원·달러 환율 종가", "unit": "원"} and empty["horizons"] == [1, 5]
    assert all(isinstance(x, str) for x in empty["limits"]) and any("투자 조언" in x for x in empty["limits"])
    t = datetime.datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    with env("http://127.0.0.1:9/v1", "m"):
        first = F.run(con, chat=stub_chat(answer)[0], now=t, art=None)
        second = F.run(con, chat=stub_chat(lambda p: answer(p, p_up=0.9))[0], now=t + datetime.timedelta(hours=1),
                       art=None, force=True)
    with env("http://127.0.0.1:9/v1", "m"):
        F.run(con, chat=stub_chat(lambda p: {})[0], now=t + datetime.timedelta(hours=2), art=None, force=True)  # 실패
    # 실제 값: k=1 목표일 11-23(월)은 KOSPI만 없다 → KOSPI는 그 뒤 첫 관측(11-24). 11-27(k=5)은 아직 없다.
    last = F.inputs(con, None)["targets"]
    fx_monday = dict(con.execute("SELECT period, value FROM observation WHERE series_id = 'kr_fx_d'"))["2026-11-23"]
    with con:
        for s in F.TARGETS:
            store(con, s, {"2026-11-24": last[s]["last"] * 1.01}, "2026-11-25")
    r = F.report(con)
    assert [x["ok"] for x in r["runs"]] == [False, True, True] and r["runs"][1]["run_id"] == second["run_id"]
    assert r["latest"]["run_id"] == second["run_id"] and r["latest"]["origin"] == ORIGIN
    assert [(x["target"], x["k"]) for x in r["latest"]["items"]] == [(t_, k) for t_ in F.TARGETS for k in F.HORIZONS]
    assert set(r["latest"]["items"][0]) == {"target", "k", "target_date", "point", "lo68", "hi68", "lo90", "hi90",
                                            "p_up", "rw", "reason"}
    assert len(r["history"]) == 16 and r["history"][0]["run_id"] == second["run_id"]
    h = {(x["run_id"], x["target"], x["k"]): x for x in r["history"]}
    fx, ks = h[(first["run_id"], "kr_fx_d", 1)], h[(first["run_id"], "kr_kospi_d", 1)]
    assert fx["target_date"] == ks["target_date"] == "2026-11-23"
    assert fx["actual"] == fx_monday and ks["actual"] == last["kr_kospi_d"]["last"] * 1.01  # 그날, 또는 그 뒤 첫 관측
    assert math.isclose(fx["error"], fx["actual"] - fx["point"], abs_tol=1e-6)
    assert h[(first["run_id"], "kr_fx_d", 5)]["actual"] is None and h[(first["run_id"], "kr_fx_d", 5)]["error"] is None
    sc = r["score"]["kr_fx_d"]
    assert sc["1"]["n"] == 1 and sc["5"]["n"] == 0                                          # 기준일당 첫 실행만
    assert sc["1"]["hit"] is None                                                           # 첫 실행 p_up 0.5(두 번째는 0.9)
    assert sc["1"]["cover68"] == 1.0 and math.isclose(sc["1"]["ratio"], 1.0)


# ---------- 명령 ----------
def test_cli():
    path = os.path.join(TMP, "cli.sqlite")
    make_db(path).close()
    with open(path, "rb") as f:
        before = f.read()
    old = os.environ.get("KEDT_DB")
    os.environ["KEDT_DB"] = path
    try:
        with env(None):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                assert F.main(["--dry-run"]) == 0
            text = out.getvalue()
            assert "기준일 %s" % ORIGIN in text and "공식 발표 제목 40건" in text and "kr_fx_d 30" in text, text
            assert "Forecast inputs (JSON):" in text and "YNA" not in text
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                assert F.main([]) == 2
            assert "KEDT_LLM_BASE_URL" in out.getvalue()
        with open(path, "rb") as f:
            assert f.read() == before                                                       # 둘 다 DB를 건드리지 않는다
    finally:
        if old is None:
            os.environ.pop("KEDT_DB", None)
        else:
            os.environ["KEDT_DB"] = old


# ---------- 자동 실행 훅 ----------
def test_refresh_hook():
    kst = lambda *a: datetime.datetime(*a, tzinfo=F.KST)  # noqa: E731
    assert not refresh.forecast_due(kst(2026, 11, 20, 16, 29)) and refresh.forecast_due(kst(2026, 11, 20, 16, 30))
    assert refresh.forecast_due(kst(2026, 11, 20, 23, 59)) and refresh.forecast_due(kst(2026, 11, 23, 16, 30).astimezone(UTC))
    assert not refresh.forecast_due(kst(2026, 11, 21, 17, 0)) and not refresh.forecast_due(kst(2026, 11, 22, 17, 0))  # 주말
    assert not refresh.forecast_due(kst(2026, 11, 23, 9, 0))
    path = os.path.join(TMP, "hook.sqlite")
    make_db(path).close()
    old = os.environ.get("KEDT_DB")
    os.environ["KEDT_DB"] = path
    s = Standin()
    due, early = kst(2026, 11, 20, 17, 0), kst(2026, 11, 20, 16, 0)
    try:
        with env(None):
            assert refresh.forecast(due) is None                                             # 설정 없음
        with env(s.base, "test-model"):
            assert refresh.forecast(early) is None and s.requests == []                      # 16:30 전: 확인도 안 한다
            r = refresh.forecast(due)
            assert r["ok"] and r["called"], r
            assert [x[1] for x in s.requests] == ["/v1/models", "/v1/chat/completions"]
            assert refresh.forecast(due + datetime.timedelta(minutes=10)) == {"ok": True, "run_id": r["run_id"],
                                                                              "error": None, "called": False}
            assert len(s.chats()) == 1                                                       # 기준일마다 한 번
            assert F.RUNNING.acquire(blocking=False)
            try:
                assert refresh.forecast(due) is None                                         # API 실행 중: 건너뜀
            finally:
                F.RUNNING.release()
        s.reply = lambda m, p, b: (200, completion({})) if p.endswith("/chat/completions") else s.default(m, p, b)
        with env(s.base, "other-model"):
            s.models.append("other-model")
            for _ in range(F.MAX_AUTO_FAILURES + 1):
                refresh.forecast(due)                                                        # 실패는 루프를 멈추지 않는다
            assert len(s.chats()) == 1 + F.MAX_AUTO_FAILURES                                 # 기준일당 최대 3번
        with sqlite3.connect(path) as con:
            assert con.execute("SELECT ok, COUNT(*) FROM llm_run GROUP BY ok ORDER BY ok").fetchall() == [
                (0, F.MAX_AUTO_FAILURES), (1, 1)]
        dead = Standin()
        dead.close()
        with env(dead.base, "test-model"):
            assert refresh.forecast(due) is None                                             # 서버가 닿지 않으면 건너뜀
        os.environ["KEDT_DB"] = os.path.join(TMP, "missing.sqlite")
        with env(s.base, "test-model"), contextlib.redirect_stderr(io.StringIO()) as err:
            assert refresh.forecast(due) is None and "Traceback" in err.getvalue()          # 예외는 삼킨다
        assert not F.RUNNING.locked()
    finally:
        s.close()
        if old is None:
            os.environ.pop("KEDT_DB", None)
        else:
            os.environ["KEDT_DB"] = old


if __name__ == "__main__":
    os.environ["KEDT_MODELS"] = os.path.join(TMP, "no_models")   # 아티팩트 없음(사건 연구 맥락 None)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
