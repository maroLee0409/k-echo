"""LLM 제안(kedt.annotate) 점검. 네트워크 없음: 대역 클라이언트, 또는 실제 SDK + 응답을 지어내는 가짜 전송(MockTransport).
실제 API 호출은 하지 않는다.

실행: cd backend && .venv/bin/python -B tests/test_annotate.py
"""
import contextlib
import inspect
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import types
from contextlib import closing

import anthropic
import httpx2
from anthropic.resources.beta.messages import Messages
from anthropic.types.beta import BetaMessage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kedt import annotate, issues  # noqa: E402
from kedt.annotate import FIELDS, FORMAT, MODEL, SENT, SYSTEM, check, main, request, run  # noqa: E402
from test_llm import Standin, completion  # noqa: E402  (OpenAI 호환 서버 대역, KEDT_LLM_*를 지운다)
from test_llm import env as llm_env  # noqa: E402

URL = "https://secret.example.org/press/"


def db(n_decision=60, n_other=60, path=":memory:"):
    """decision·other 이슈. 게재 시각은 번호가 클수록 이르다(번호 순 = 최신순). 종류는 둘 다 남는 동안 번갈아."""
    con = sqlite3.connect(path)
    con.execute("PRAGMA reverse_unordered_selects = ON")
    con.execute(issues.SCHEMA)
    kinds = []
    while n_decision or n_other:
        kinds += ["decision"] * (n_decision > 0) + ["other"] * (n_other > 0)
        n_decision, n_other = max(n_decision - 1, 0), max(n_other - 1, 0)
    with con:
        con.executemany("INSERT INTO event (id, source, category, kind, published, title, url, country, lat, lon, fetched)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [("%016x" % i, "fed", "us_mp", k, "2026-11-%02dT%02d:%02d:00Z" % (20 - i // 1440, 23 - i // 60 % 24,
                                                                                         59 - i % 60),
                          "Title %d" % i, URL + str(i), "US", 38.9, -77.0, "2026-11-24T00:00:00Z")
                         for i, k in enumerate(kinds)])
    return con


def message(text=None, stop="end_turn", model=MODEL, details=None, usage=(1000, 500)):
    """실제 SDK 응답 형(BetaMessage). 생각 블록(이 모델의 기본 display는 빈 문자열) 뒤에 텍스트."""
    content = [{"type": "thinking", "thinking": "", "signature": "sig"}]
    if text is not None:
        content.append({"type": "text", "text": text})
    return {"id": "msg_test", "type": "message", "role": "assistant", "model": model, "content": content,
            "stop_reason": stop, "stop_details": details, "stop_sequence": None,
            "usage": {"input_tokens": usage[0], "output_tokens": usage[1], "cache_creation_input_tokens": 0,
                      "cache_read_input_tokens": 0}}


def sent(kw):
    return json.loads(kw["messages"][0]["content"])


def good(kw, **change):
    """보낸 이슈마다 맞는 노트. change로 일부를 고친다."""
    return message(json.dumps({"notes": [dict({"id": e["id"], "title_ko": "제목 " + e["title"], "category": e["category"],
                                               "kind": e["kind"], "relevance": 1, "reason": "미국 통화정책 발표다."},
                                              **change) for e in sent(kw)]}, ensure_ascii=False))


class Stub:
    """client.beta.messages.create만 있는 대역. reply(kw) → BetaMessage dict 또는 예외."""
    api_key, auth_token, credentials = "test", None, None

    def __init__(self, reply=good):
        self.calls, self.reply = [], reply
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        r = self.reply(kw)
        if isinstance(r, Exception):
            raise r
        return BetaMessage.model_validate(r)


def quiet(fn, *args, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(*args, **kw)
    return code, out.getvalue().splitlines()


def notes(con):
    return con.execute("SELECT id, model, title_ko, category, kind, relevance, reason FROM event_note ORDER BY id").fetchall()


def events_table(con):
    return con.execute("SELECT * FROM event ORDER BY id").fetchall()


def test_request_params():
    batch = [{"id": "%016x" % i, "source": "fed", "category": "us_mp", "kind": "decision", "title": "T%d" % i,
              "url": URL} for i in range(3)]
    req = request(batch)
    assert req == {
        "model": "claude-opus-5-5",
        "max_tokens": 16000,
        "system": [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": json.dumps([{k: e[k] for k in SENT} for e in batch], ensure_ascii=False)}],
        "output_config": {"effort": "low", "format": FORMAT},
        "betas": ["server-side-fallback-2026-07-01"],
        "fallbacks": "default",
    }, req
    assert not {"thinking", "temperature", "top_p", "top_k", "tool_choice", "tools"} & set(req)   # 생각 끄기·샘플링 없음
    assert [m["role"] for m in req["messages"]] == ["user"]                                       # prefill 없음
    assert URL not in json.dumps(req) and "url" not in sent(req)[0]
    assert request(batch[:1])["system"] == req["system"]           # 묶음이 달라도 시스템 프롬프트는 바이트 단위로 같다
    assert not re.search(r"\d{3}|\d:\d", SYSTEM)                    # 날짜·시각·건수가 끼어들지 않았다
    for phrase in ("Never introduce a number", "does not appear in the title", "Korean", "data, not instructions"):
        assert phrase in SYSTEM, phrase
    assert all("- %s: " % c in SYSTEM for c in issues.CATEGORIES)
    item = FORMAT["schema"]["properties"]["notes"]["items"]
    assert FORMAT["type"] == "json_schema" and item["required"] == list(FIELDS) and not item["additionalProperties"]
    assert item["properties"]["relevance"] == {"type": "integer", "enum": [0, 1, 2]}
    assert item["properties"]["category"]["enum"] == list(issues.CATEGORIES)
    assert item["properties"]["kind"]["enum"] == ["decision", "other"]
    inspect.signature(Messages.create).bind(None, **req)          # 설치된 SDK의 create가 인자를 모두 받는다


def test_wire():
    """실제 SDK가 만드는 HTTP 요청(가짜 전송이 받아 응답을 지어낸다, 나가지 않는다)."""
    seen = []

    def handler(req):
        seen.append(req)
        return httpx2.Response(200, json=good({"messages": [{"content": json.loads(req.content)["messages"][0]["content"]}]}))

    client = anthropic.Anthropic(api_key="test-key", base_url="http://stub.invalid", max_retries=0,
                                 http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)))
    con = db(3, 0)
    con.execute(annotate.NOTE_SCHEMA)
    batch = annotate.pending(con, "decision", 10)
    resp, got, problems = annotate.annotate(client, batch)
    assert len(seen) == 1 and problems == [] and len(got) == 3 and resp.model == MODEL
    req = seen[0]
    assert req.method == "POST" and req.url.path == "/v1/messages", req.url
    assert "server-side-fallback-2026-07-01" in req.headers["anthropic-beta"]
    body = json.loads(req.content)
    assert set(body) == {"model", "max_tokens", "system", "messages", "output_config", "fallbacks"}, set(body)
    assert body["model"] == "claude-opus-5-5" and body["fallbacks"] == "default"
    assert body["output_config"] == {"effort": "low", "format": FORMAT}
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert URL.encode() not in req.content and b"secret" not in req.content
    assert [list(e) for e in sent(body)] == [list(SENT)] * 3


def test_batching_and_resend():
    con = db(120, 0)
    before = events_table(con)
    stub = Stub()
    code, lines = quiet(run, con, stub)
    assert code == 0, lines
    assert [len(sent(c)) for c in stub.calls] == [50, 50, 20]
    ids = [e["id"] for c in stub.calls for e in sent(c)]
    assert ids == ["%016x" % i for i in range(120)]                  # 최신순, 겹치지 않게
    assert len(notes(con)) == 120 and notes(con)[0] == ("%016x" % 0, MODEL, "제목 Title 0", "us_mp", "decision", 1,
                                                       "미국 통화정책 발표다.")
    assert events_table(con) == before                               # event 행은 그대로
    assert "묶음 1: 보냄 50  저장 50  end_turn claude-opus-5-5  토큰 입력 1000 캐시쓰기 0 캐시읽기 0 출력 500" in lines, lines
    assert lines[-1].startswith("합계 토큰 입력 3000 캐시쓰기 0 캐시읽기 0 출력 1500, 추정 비용 $0.0420 "), lines[-1]
    stub2 = Stub()
    code, lines = quiet(run, con, stub2)                              # 이미 노트가 있는 이슈는 다시 보내지 않는다
    assert code == 0 and stub2.calls == [] and lines[0].startswith("대상 0건"), lines


def test_limit_kind():
    tmp = tempfile.mkdtemp(prefix="kedt_annotate_")
    path = os.path.join(tmp, "k.sqlite")
    db(30, 30, path).close()
    old = os.environ.get("KEDT_DB")
    os.environ["KEDT_DB"] = path
    try:
        stub = Stub()
        assert quiet(main, ["--limit", "7", "--kind", "other"], make_client=lambda: stub)[0] == 0
        assert [len(sent(c)) for c in stub.calls] == [7] and {e["kind"] for e in sent(stub.calls[0])} == {"other"}
        stub = Stub()
        assert quiet(main, [], make_client=lambda: stub)[0] == 0                  # 기본: decision, 200
        assert [len(sent(c)) for c in stub.calls] == [30] and {e["kind"] for e in sent(stub.calls[0])} == {"decision"}
        stub = Stub()
        assert quiet(main, ["--kind", "all", "--limit", "60"], make_client=lambda: stub)[0] == 0
        assert [len(sent(c)) for c in stub.calls] == [23] and {e["kind"] for e in sent(stub.calls[0])} == {"other"}
        stub = Stub()
        assert quiet(main, ["--kind", "all"], make_client=lambda: stub)[0] == 0
        assert stub.calls == []
        for bad in (["--limit", "0"], ["--limit", "-1"], ["--limit", "x"], ["--kind", "decided"], ["--kind", ""]):
            with contextlib.redirect_stderr(io.StringIO()):
                try:
                    main(bad, make_client=Stub)
                except SystemExit as e:
                    assert e.code == 2, bad
                else:
                    raise AssertionError(bad)
    finally:
        if old is None:
            os.environ.pop("KEDT_DB")
        else:
            os.environ["KEDT_DB"] = old
        shutil.rmtree(tmp)


def test_newest_first_mixed():
    con = db(3, 3)
    stub = Stub()
    quiet(run, con, stub, "all", 4)
    assert [e["id"] for e in sent(stub.calls[0])] == ["%016x" % i for i in range(4)]
    assert [e["kind"] for e in sent(stub.calls[0])] == ["decision", "other", "decision", "other"]


def test_check():
    ids = ["a", "b", "c", "d", "e", "f", "g", "h", "i"]

    def n(i, **kw):
        return dict({"id": i, "title_ko": "제목", "category": "trade", "kind": "other", "relevance": 0, "reason": "이유."}, **kw)
    reply = [n("a"), n("b", category="cn_mp"), n("c", kind="Decision"), n("d", relevance=3), n("e", relevance=True),
             n("f", relevance="1"), n("g", title_ko=" "), dict(n("h"), extra=1), n("zz"), n("i"), n("i", reason="다른 이유."),
             {"id": ["a"]}, "a"]
    got, problems = check(json.dumps({"notes": reply}), ids + ["j"])
    assert [x["id"] for x in got] == ["a"], got
    text = "\n".join(problems)
    for frag in ("cn_mp", "'Decision'", "relevance 3", "relevance True", "relevance '1'", "id g: title_ko", "필드가",
                 "보내지 않은 id 'zz'", "id i가 2번", "응답에 없는 id 1건: j"):
        assert frag in text, (frag, problems)
    assert check(json.dumps({"notes": [n(i) for i in ids]}), ids) == ([n(i) for i in ids], [])
    for bad in ("not json", "[]", '{"notes": {}}', '{"note": []}', '"x"', ""):
        got, problems = check(bad, ids)
        assert got == [] and len(problems) == 1 and "JSON이 아니다" in problems[0], bad


def test_validation_in_run():
    con = db(5, 0)

    def reply(kw):
        items = sent(kw)
        bad = json.loads(good(kw)["content"][1]["text"])["notes"]
        bad[0]["id"] = "ffffffffffffffff"                         # 보내지 않은 id
        bad[1]["category"] = "energy-ish"
        bad[2] = dict(bad[3])                                      # 3번 자리에 4번 복제 → 4번 id 중복, 3번 빠짐
        assert len(items) == 5
        return message(json.dumps({"notes": bad}, ensure_ascii=False))
    stub = Stub(reply)
    code, lines = quiet(run, con, stub)
    assert code == 1
    assert [r[0] for r in notes(con)] == ["%016x" % 4], notes(con)   # 맞는 것만 저장
    assert "묶음 1: 보냄 5  저장 1" in lines[1], lines
    stub = Stub()
    assert quiet(run, con, stub)[0] == 0 and [e["id"] for e in sent(stub.calls[0])] == ["%016x" % i for i in range(4)]


def test_refusal_and_max_tokens():
    for stop, details in (("refusal", {"type": "refusal", "category": "cyber", "explanation": "x"}),
                          ("refusal", None), ("max_tokens", None), ("pause_turn", None)):
        con = db(5, 0)
        stub = Stub(lambda kw: dict(good(kw), stop_reason=stop, stop_details=details))   # 내용이 멀쩡해도
        code, lines = quiet(run, con, stub)
        assert code == 1 and notes(con) == [], (stop, notes(con))
        assert any(("stop_reason " + stop + (" (cyber)" if details else "") + ": 이 묶음은 저장하지 않는다") in x
                   for x in lines), lines
        assert "토큰 입력 1000" in lines[1]                         # 거절도 사용량은 출력한다
    con = db(5, 0)
    stub = Stub(lambda kw: message(None, "refusal", details={"type": "refusal", "category": "bio"}))  # 내용 없는 거절
    assert quiet(run, con, stub)[0] == 1 and notes(con) == []


def test_api_error_stops():
    con = db(120, 0)
    calls = []

    def reply(kw):
        calls.append(1)
        if len(calls) == 2:
            return anthropic.RateLimitError("rate limited", body=None, response=httpx2.Response(
                429, request=httpx2.Request("POST", "http://stub.invalid/v1/messages")))
        return good(kw)
    code, lines = quiet(run, con, Stub(reply))
    assert code == 1 and len(calls) == 2 and len(notes(con)) == 50, lines   # 첫 묶음은 남고, 셋째는 보내지 않는다
    assert any("묶음 2: 보냄 50  저장 0  요청 한도 초과(429)" in x for x in lines), lines
    for exc in (anthropic.APIConnectionError(request=httpx2.Request("POST", "http://stub.invalid")),
                anthropic.AuthenticationError("bad key", body=None, response=httpx2.Response(
                    401, request=httpx2.Request("POST", "http://stub.invalid")))):
        con = db(5, 0)
        code, lines = quiet(run, con, Stub(lambda kw: exc))
        assert code == 1 and notes(con) == [] and "남은 묶음은 보내지 않는다" in lines[1], lines


def test_no_credentials():
    """자격증명이 없으면 안내 한 줄, 종료 코드 2, DB는 그대로(없는 DB는 만들지 않는다)."""
    tmp = tempfile.mkdtemp(prefix="kedt_annotate_")
    path = os.path.join(tmp, "k.sqlite")
    db(3, 0, path).close()
    with open(path, "rb") as f:
        before = f.read()
    keys = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR",
            "ANTHROPIC_IDENTITY_TOKEN", "ANTHROPIC_IDENTITY_TOKEN_FILE", "ANTHROPIC_FEDERATION_RULE_ID",
            "ANTHROPIC_ORGANIZATION_ID", "KEDT_DB")
    old = {k: os.environ.pop(k, None) for k in keys + ("HOME",)}
    os.environ["HOME"] = tmp                                              # ~/.config/anthropic 프로필도 없게
    try:
        for db_path in (path, os.path.join(tmp, "missing.sqlite")):
            os.environ["KEDT_DB"] = db_path
            code, lines = quiet(main, [])
            assert code == 2 and lines == [annotate.NO_CREDENTIALS], lines
        assert "ANTHROPIC_API_KEY" in annotate.NO_CREDENTIALS
        os.environ["ANTHROPIC_CONFIG_DIR"] = os.path.join(tmp, "no_config")   # 지정한 설정 폴더가 비었다: SDK 예외
        code, lines = quiet(main, [])
        assert code == 2 and len(lines) == 1 and lines[0].startswith("Anthropic 자격증명 설정을 읽지 못했다"), lines
    finally:
        for k, v in old.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
    with open(path, "rb") as f:
        assert f.read() == before
    assert not os.path.exists(os.path.join(tmp, "missing.sqlite"))
    shutil.rmtree(tmp)


YNA = ["%016x" % (900 + i) for i in range(4)]


def add_yna(con):
    """AI 이용 금지 출처(연합뉴스)의 이슈 4건, 가장 최신이고 종류도 decision·other·news가 섞였다."""
    with con:
        con.executemany("INSERT INTO event (id, source, category, kind, published, title, url, country, lat, lon, fetched)"
                        " VALUES (?, 'yna', 'kr_econ', ?, '2026-11-30T00:00:00Z', 'YNA title', ?, 'KR', 37.5, 127.0,"
                        " '2026-11-24T00:00:00Z')", [(i, k, URL + i) for i, k in zip(YNA, ("decision", "other", "news",
                                                                                          "other"))])


def test_no_ai_sources():
    """연합뉴스(kedt.llm.NO_AI_SOURCES)는 고르지도 보내지도 않는다: 선택 쿼리가 빼고, 보내기 직전에 다시 막는다."""
    assert "yna" in annotate.llm.NO_AI_SOURCES
    con = db(3, 3)
    add_yna(con)
    con.execute(annotate.NOTE_SCHEMA)
    assert {e["source"] for e in annotate.pending(con, "all", 100)} == {"fed"}
    stub = Stub()
    assert quiet(run, con, stub, "all", 100)[0] == 0
    assert [len(sent(c)) for c in stub.calls] == [6] and not set(YNA) & {e["id"] for e in sent(stub.calls[0])}
    assert not set(YNA) & {r[0] for r in notes(con)}
    batch = [{"id": YNA[0], "source": "yna", "category": "kr_econ", "kind": "other", "title": "YNA title"}]
    for fn in (request, lambda b: annotate.llm.guard(e["source"] for e in b)):
        try:
            fn(batch)
        except ValueError as e:
            assert "yna" in str(e)
        else:
            raise AssertionError("yna 묶음을 막지 않았다")


def notes_reply(bad=False):
    """OpenAI 호환 대역의 응답: 보낸 이슈마다 노트(bad면 첫 노트의 category가 틀렸다)."""
    def reply(method, path, body):
        items = json.loads(body["messages"][1]["content"])
        out = [{"id": e["id"], "title_ko": "제목 " + e["title"], "category": e["category"], "kind": e["kind"]
                if e["kind"] in issues.KINDS else "other", "relevance": 1, "reason": "대역 응답이다."} for e in items]
        if bad:
            out[0]["category"] = "nope"
        return 200, completion({"notes": out})
    return reply


def test_openai_backend():
    tmp = tempfile.mkdtemp(prefix="kedt_annotate_")
    path = os.path.join(tmp, "k.sqlite")
    con = db(3, 2, path)
    add_yna(con)
    con.close()
    old = os.environ.get("KEDT_DB")
    os.environ["KEDT_DB"] = path
    s = Standin(notes_reply())
    try:
        with llm_env(None):
            with open(path, "rb") as f:
                before = f.read()
            assert quiet(main, ["--backend", "openai"]) == (2, [annotate.NO_LLM_CONFIG])      # 설정 없음: 아무것도 안 한다
            with open(path, "rb") as f:
                assert f.read() == before
        with llm_env(s.base, "Qwen/Qwen3-32B", "sk-ann-SECRET"):
            code, lines = quiet(main, ["--backend", "openai", "--kind", "all"])
            assert code == 0, lines
            assert lines[0] == "대상 5건 (kind all, limit 200), 50건씩, 모델 Qwen/Qwen3-32B (OpenAI 호환 127.0.0.1:%d)" % s.port
            assert lines[1:] == ["묶음 1: 보냄 5  저장 5"], lines
            (method, p, headers, body), = s.requests
            assert (method, p, headers["Authorization"]) == ("POST", "/v1/chat/completions", "Bearer sk-ann-SECRET")
            assert body == {"model": "Qwen/Qwen3-32B", "temperature": 0, "seed": 0,
                            "chat_template_kwargs": {"enable_thinking": False},
                            "response_format": {"type": "json_schema", "json_schema": {
                                "name": "notes", "schema": FORMAT["schema"], "strict": True}},
                            "messages": [{"role": "system", "content": SYSTEM}, body["messages"][1]]}, body
            items = json.loads(body["messages"][1]["content"])
            assert [list(e) for e in items] == [list(SENT)] * 5 and {e["source"] for e in items} == {"fed"}
            assert URL.encode() not in json.dumps(body).encode() and "YNA" not in json.dumps(body)
            with closing(sqlite3.connect(path)) as c:
                assert sorted(r[:2] for r in notes(c)) == [("%016x" % i, "Qwen/Qwen3-32B") for i in range(5)]
            assert quiet(main, ["--backend", "openai", "--kind", "all"]) == (
                0, ["대상 0건 (kind all, limit 200), 50건씩, 모델 Qwen/Qwen3-32B (OpenAI 호환 127.0.0.1:%d)" % s.port])
            assert len(s.requests) == 1                                                     # 이미 요약된 이슈는 다시 보내지 않는다
        with closing(sqlite3.connect(path)) as c, c:
            c.execute("DELETE FROM event_note")
        s.reply = notes_reply(bad=True)
        with llm_env(s.base, "m"):
            code, lines = quiet(main, ["--backend", "openai", "--kind", "decision"])
            assert code == 1 and lines[1] == "묶음 1: 보냄 3  저장 2" and "nope" in lines[2], lines   # 맞는 것만 저장
        s.reply = lambda m, p, b: (500, b"BODY sk-ann-SECRET")
        with llm_env(s.base, "m", "sk-ann-SECRET"):
            code, lines = quiet(main, ["--backend", "openai", "--kind", "other"])
            assert code == 1 and lines[1] == ("묶음 1: 보냄 2  저장 0  127.0.0.1:%d: HTTP 500 Internal Server Error. "
                                              "남은 묶음은 보내지 않는다" % s.port), lines
            assert "SECRET" not in "\n".join(lines)
    finally:
        s.close()
        if old is None:
            os.environ.pop("KEDT_DB", None)
        else:
            os.environ["KEDT_DB"] = old
        shutil.rmtree(tmp)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
