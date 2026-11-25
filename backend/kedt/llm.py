"""OpenAI 호환 chat 클라이언트(vLLM 위의 Qwen3 등). 표준 라이브러리 urllib만 쓴다. kedt.llmforecast·kedt.annotate가 쓴다.

설정(환경변수, 서버 주소는 세션마다 바뀐다):
  KEDT_LLM_BASE_URL  예: https://<host>/v1 (끝의 /는 무시)   KEDT_LLM_MODEL  예: Qwen/Qwen3-32B
  KEDT_LLM_API_KEY   선택. 있으면 Authorization: Bearer로만 보낸다.
키는 출력·오류·로그 어디에도 넣지 않는다. 오류는 호스트, 상태 코드, 짧은 이유만 담는다(주소의 경로·쿼리, 응답 본문은 빼는데
경로에 세션 토큰이 들어 있는 서버가 있기 때문이다). 리다이렉트는 따라가지 않는다(Authorization이 다른 호스트로 새지 않게).
보내는 것: 공개 시장 자료와 공식 발표 제목뿐. AI 이용을 금지한 출처(NO_AI_SOURCES)는 부르는 쪽이 빼고, guard로 다시 막는다.
"""
import datetime
import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    from kedt.issues import NO_AI_SOURCES
except ImportError:   # issues.py에 아직 없을 때. 값은 그쪽과 같다(연합뉴스 RSS 이용 조건)
    NO_AI_SOURCES = frozenset({"yna"})

SEED = 0
MAX_BYTES = 4 * 1024 * 1024
STATUS_TTL = 60          # status() 캐시(초)
PROBE_TIMEOUT = 5        # GET /models
STATE = {"key": None, "at": None, "value": None, "error": None}   # status 캐시와 마지막 chat 오류


class LLMError(Exception):
    """호스트·상태·짧은 이유만 담는다(키·경로·본문 없음)."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kw):
        return None   # 3xx는 HTTPError로 끝난다


OPEN = urllib.request.build_opener(NoRedirect).open


def config():
    """(base_url 또는 None, model 또는 None, key 또는 None)."""
    base, model, key = (os.environ.get(k, "").strip() for k in ("KEDT_LLM_BASE_URL", "KEDT_LLM_MODEL", "KEDT_LLM_API_KEY"))
    return base.rstrip("/") or None, model or None, key or None


def configured():
    base, model, _ = config()
    return bool(base and model)


def host(base):
    """주소의 호스트[:포트]만(사용자 정보·경로·쿼리 없음)."""
    p = urllib.parse.urlsplit(base or "")
    try:
        port = p.port
    except ValueError:
        port = None
    return (p.hostname or "?") + (":%d" % port if port else "")


def guard(sources):
    """보내려는 항목의 출처 중 NO_AI_SOURCES가 있으면 ValueError. 선택 쿼리가 이미 빼지만 보내기 직전에 한 번 더."""
    bad = sorted(set(sources) & set(NO_AI_SOURCES))
    if bad:
        raise ValueError("AI 이용이 금지된 출처는 보내지 않는다: %s" % ", ".join(bad))


def call(method, path, body=None, timeout=120):
    """base_url + path를 부른다 → 응답 JSON. 실패는 LLMError(host, 상태, 짧은 이유)."""
    base, _, key = config()
    if not base:
        raise LLMError("KEDT_LLM_BASE_URL이 설정되지 않았다")
    h = host(base)
    if urllib.parse.urlsplit(base).scheme not in ("http", "https"):
        raise LLMError("KEDT_LLM_BASE_URL이 http(s) 주소가 아니다")
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), headers, method=method)
    try:
        with OPEN(req, timeout=timeout) as r:
            data = r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        raise LLMError("%s: HTTP %d %s" % (h, e.code, str(e.reason)[:60])) from None
    except (OSError, http.client.HTTPException) as e:   # URLError, 시간 초과, 연결 끊김, 잘못된 상태 줄
        why = getattr(e, "reason", e)
        raise LLMError("%s: 연결 실패 (%s)" % (h, why if isinstance(why, str) else type(why).__name__)) from None
    if len(data) > MAX_BYTES:
        raise LLMError("%s: 응답이 %d바이트를 넘는다" % (h, MAX_BYTES))
    try:
        return json.loads(data)
    except ValueError:
        raise LLMError("%s: 응답이 JSON이 아니다" % h) from None


def request(messages, schema, name="answer"):
    """POST /chat/completions 본문. 온도 0, 고정 시드, 구조화 출력(strict), Qwen3의 생각 끄기."""
    return {"model": config()[1], "messages": messages, "temperature": 0, "seed": SEED,
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}},
            "chat_template_kwargs": {"enable_thinking": False}}


def chat(messages, schema, *, timeout=180, name="answer"):
    """→ 응답 content를 읽은 JSON. 실패(연결, HTTP, 잘린 응답, JSON 아님)는 LLMError, 마지막 오류는 status()에 남는다."""
    try:
        r = call("POST", "/chat/completions", request(messages, schema, name), timeout)
        try:
            choice = r["choices"][0]
            text = choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("%s: chat 응답 형식이 아니다" % host(config()[0])) from None
        if choice.get("finish_reason") not in (None, "stop"):
            raise LLMError("%s: finish_reason %s (응답이 끝나지 않았다)" % (host(config()[0]), choice.get("finish_reason")))
        try:
            out = json.loads(text)
        except (TypeError, ValueError):
            raise LLMError("%s: 응답 내용이 JSON이 아니다" % host(config()[0])) from None
    except LLMError as e:
        STATE["error"] = str(e)
        raise
    STATE["error"] = None
    return out


def status(clock=time.monotonic):
    """{configured, host, model, reachable, models, checked, error}. 설정이 있으면 GET /models(짧은 시간 제한)로 확인하고
    STATUS_TTL초 캐시한다(설정이 바뀌면 다시 확인). error = 확인 오류, 서버 목록에 없는 모델, 또는 마지막 chat 오류."""
    base, model, key = config()
    out = {"configured": bool(base and model), "host": host(base) if base else None, "model": model, "reachable": None,
           "models": [], "checked": None, "error": None}
    if not out["configured"]:
        return out
    k = (base, model, bool(key))
    if STATE["key"] != k or STATE["at"] is None or clock() - STATE["at"] >= STATUS_TTL:
        v = {"reachable": False, "models": [], "error": None,
             "checked": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        try:
            v["models"] = sorted(str(m["id"]) for m in call("GET", "/models", timeout=PROBE_TIMEOUT)["data"])
            v["reachable"] = True
            if model not in v["models"]:
                v["error"] = "모델 %s가 서버 목록에 없다" % model
        except LLMError as e:
            v["error"] = str(e)
        except (KeyError, TypeError):
            v["reachable"], v["error"] = True, "%s: /models 응답 형식이 아니다" % host(base)
        STATE.update(key=k, at=clock(), value=v)
    out.update(STATE["value"])
    out["error"] = out["error"] or STATE["error"]
    return out
