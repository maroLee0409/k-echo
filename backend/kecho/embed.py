"""사건의 공식 발표문 임베딩과 텍스트 기반 유사 사건. 발표문(texts.py가 내려받은 doc 테이블)을 임베딩으로 바꾸고(embed),
같은 유형 안에서 텍스트가 가까운 과거 사건을 찾아(neighbors) echo 블록에 수록한다(attach). 임베딩 모델은 텍스트 유사도를 재는 데만 쓴다.

흐름: python -m kecho.texts → <텍스트 폴더>/texts.sqlite → python -m kecho.embed <모델> → <텍스트 폴더>/<슬러그>.npz → model.build가 attach.
모듈 맨 위는 표준 라이브러리와 numpy만 쓴다. echo(pandas·statsmodels를 끌어온다)·issues·sentence_transformers는 함수 안에서 늦게 가져온다.
echo·big은 이 모듈을 가져오지 않는다.

실행: cd backend && python -B -m kecho.embed <모델 id> [--mask] [--max-tokens N] [--batch N]
"""
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from datetime import date as Date
from pathlib import Path

import numpy as np

from kecho.ingest import ROOT

MAIN = "microsoft/harrier-oss-v1-0.6b"   # 아티팩트가 읽는 주 모델. 결과를 보기 전에 정했다
MAX_TOKENS = 4096                        # 발표문은 앞 MAX_TOKENS 토큰까지만 읽는다
TOP = 20                                 # 사건마다 수록하는 텍스트 기반 유사 사건 수(= max(echo.KS))
LEAD = 240                               # 화면에 표시하는 첫머리 글자 수
DOCS = 3                                 # 사건마다 화면에 표시하는 문서 수
LABEL = {"fed": "Federal Reserve Board", "ecb": "European Central Bank", "boj": "Bank of Japan", "fedreg": "Federal Register"}
LIMITS = [
    "텍스트가 비슷하다는 것은 임베딩 모델이 잰 유사도다. 내용을 이해해서 고른 것이 아니다.",
    "텍스트는 공식 발표문만 쓴다(연준 성명, ECB 결정문과 기자회견 모두발언, 일본은행 성명, 미국 연방관보의 포고문·행정명령). "
    "한국은행과 OPEC의 텍스트는 이용 조건 때문에 쓰지 않는다.",
    "발표문은 앞 %d토큰까지만 읽는다." % MAX_TOKENS,
    "임베딩 모델은 사건 후에 나온 텍스트로도 학습됐을 수 있다. 그래서 표본 외 검증이 실제보다 좋게 나올 수 있다.",
]

_FULL = "January|February|March|April|May|June|July|August|September|October|November|December"
_ABBR = "Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec"
_MONTH = "(?:%s|%s)" % (_FULL, _ABBR)
_DAY = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
_NAME = re.compile(_MONTH + "|" + _DAY)
_MON = re.compile(r"\b(?:%s)\b|\b(?:%s)\b\.?" % (_FULL, _ABBR))   # 줄임말 뒤의 마침표만 같이 지운다(문장 끝 마침표는 둔다)
_DOW = re.compile(r"\b" + _DAY + r"\b")
_NUM = re.compile(r"\d+(?:[.,]\d+)*(?:-\d+/\d+|/\d+)?")
_CAP = re.compile(r"\b[A-Z][A-Za-z]*\b")
_XS = re.compile(r"\bX(?:\s+X\b)+")


def folder():
    return os.environ.get("KECHO_TEXTS") or os.path.join(ROOT, "data", "texts")


def slug(model):
    return model.replace("/", "__")


def path(model=MAIN, masked=False):
    """모델의 임베딩 파일(마스킹한 텍스트면 .mask.npz)."""
    return os.path.join(folder(), slug(model) + (".mask" if masked else "") + ".npz")


def docs(db=None):
    """{(type, date): [{seq, source, kind, url, title, text}, …]}(seq 순). doc 테이블을 읽기 전용으로 연다. 파일이 없으면 {}."""
    db = db or os.path.join(folder(), "texts.sqlite")
    if not os.path.exists(db):
        return {}
    con = sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        out = {}
        for t, d, *r in con.execute("SELECT type, date, seq, source, kind, url, title, text FROM doc ORDER BY type, date, seq"):
            out.setdefault((t, d), []).append(dict(zip(("seq", "source", "kind", "url", "title", "text"), r)))
        return out
    finally:
        con.close()


def body(ds):
    """임베딩에 넣는 텍스트: 문서마다 title + 줄바꿈 + text, 문서 사이는 빈 줄."""
    return "\n\n".join(d["title"] + "\n" + d["text"] for d in ds)


def mask(s):
    """날짜·숫자·고유명사를 마스킹한 텍스트. 정규식만 쓰는 거친 규칙이다.
    1. 달 이름(줄임 포함)은 Month, 요일은 Day. 2. 숫자 덩어리(소수, 5-3/4 같은 분수, 쉼표 든 수)는 0.
    3. 문장 처음이 아닌 곳의 대문자 낱말(약어 포함)은 X, 이어진 X는 하나로 합친다.
    기관 이름도 마스킹되지만 같은 유형의 텍스트에 공통이라 유사도에 영향이 작다. 문장 처음의 고유명사는 남는다(한계)."""
    def cap(m):
        w, i = m.group(), m.start() - 1
        while i >= 0 and s[i] in " \t":
            i -= 1
        if _NAME.fullmatch(w) or i < 0 or s[i] == "\n" or (s[i] in ".!?" and i < m.start() - 1):   # 달·요일 이름, 문장 처음은 둔다
            return w
        return "X"

    s = _XS.sub("X", _CAP.sub(cap, s))
    return _NUM.sub("0", _DOW.sub("Day", _MON.sub("Month", s)))


def _ver(pkg):
    from importlib.metadata import version
    try:
        return version(pkg)
    except Exception:
        return None


def embed(model, masked=False, max_tokens=MAX_TOKENS, batch=4, out=None):
    """doc 테이블의 사건마다 텍스트를 임베딩해 파일(npz: keys, emb, tokens, meta)로 쓰고 경로를 돌려준다. 문서로 넣고 정규화한다."""
    from sentence_transformers import SentenceTransformer
    t0, dd = time.time(), docs()
    keys = sorted(dd)
    if not keys:
        raise SystemExit("텍스트가 없다(%s)" % folder())
    raw = [body(dd[k]) for k in keys]
    m = SentenceTransformer(model, trust_remote_code=False)
    m.max_seq_length = max_tokens
    enc = getattr(m, "encode_document", m.encode)
    txt = [mask(x) for x in raw] if masked else raw
    emb = np.asarray(enc(txt, batch_size=batch, normalize_embeddings=True, show_progress_bar=True), dtype="float64")
    emb = (emb / np.linalg.norm(emb, axis=1, keepdims=True)).astype("float32")   # 모델이 bfloat16으로 정규화하면 길이가 ±0.4% 어긋난다. 다시 맞춘다
    assert np.isfinite(emb).all(), "임베딩에 NaN·inf가 있다"   # 0벡터도 여기서 걸린다(0으로 나눠 NaN)
    toks = np.array([len(i) for i in m.tokenizer(txt, add_special_tokens=False)["input_ids"]])   # 넣은 텍스트(마스킹했으면 마스킹한 텍스트)의 토큰 수
    out = out or path(model, masked)
    meta = {"model": model, "masked": masked, "max_tokens": max_tokens, "dim": int(emb.shape[1]), "n": len(keys), "created": Date.today().isoformat(),
            "versions": {p: _ver(p) for p in ("sentence_transformers", "transformers", "torch")},
            "texts_sha256": hashlib.sha256("".join(raw).encode()).hexdigest()}
    np.savez(out, keys=np.array(["%s|%s" % k for k in keys]), emb=emb, tokens=toks, meta=json.dumps(meta))
    print("사건 %d, 차원 %d, 잘린 텍스트 %d, %.0f초 → %s" % (len(keys), emb.shape[1], int((toks > max_tokens).sum()), time.time() - t0, out))
    return out


def load(p):
    """→ (meta dict, {(type, date): 벡터}). 파일이 없으면 (None, {})."""
    if not os.path.exists(p):
        return None, {}
    with np.load(p, allow_pickle=False) as z:
        return json.loads(str(z["meta"])), {tuple(str(k).split("|")): v for k, v in zip(z["keys"], z["emb"])}


def neighbors(evs, vecs, gap_days, top=TOP):
    """한 유형의 사건 목록 evs(날짜순, "date" 키)와 {날짜: 벡터} → {날짜: {"n": 후보 수, "nb": [[유사 사건 날짜, 유사도], …]}}.
    벡터가 있는 사건만 키로 나온다. 후보 = 벡터가 있고 echo._cands 규칙으로 기준일보다 gap_days 넘게 앞선 사건.
    유사도 = 내적(벡터는 정규화돼 있다), 큰 순, 동률은 날짜가 늦은 쪽 먼저, 6자리 반올림, 앞 top개."""
    from kecho import echo
    out = {}
    for e in evs:
        q = vecs.get(e["date"])
        if q is None:
            continue
        ds = [c["date"] for c in echo._cands(evs, e["date"], gap_days) if c["date"] in vecs][::-1]   # 뒤집고 안정 정렬하면 동률은 늦은 날짜 먼저
        if not ds:
            out[e["date"]] = {"n": 0, "nb": []}
            continue
        s = np.round(np.array([vecs[d] for d in ds], dtype=float) @ np.asarray(q, dtype=float), 6)
        order = sorted(range(len(ds)), key=lambda i: -s[i])[:top]
        out[e["date"]] = {"n": len(ds), "nb": [[ds[i], float(s[i])] for i in order]}
    return out


def _lead(text):
    """text의 앞 LEAD자(공백은 하나로, 낱말 경계에서 자르고 잘랐으면 …)."""
    t = " ".join(text.split())
    if len(t) <= LEAD:
        return t
    cut = t[:LEAD] if t[LEAD] == " " else t[:LEAD].rpartition(" ")[0] or t[:LEAD]
    return cut.rstrip() + "…"


def attach(blk, emb=None, dd=None):
    """echo 블록 blk의 사건마다 tx(텍스트 기반 유사 사건)·doc·lead를, 블록에 text를 적고 blk를 돌려준다.
    emb = load의 결과(없으면 주 모델 파일), dd = docs의 결과(없으면 읽는다). 임베딩이 없거나 비었으면 text와 사건의 세 키는 None."""
    from kecho import echo, issues
    meta, vecs = emb if emb is not None else load(path())
    if not vecs:
        blk["text"] = None
        for ty in blk["types"].values():
            for e in ty["events"]:
                e["tx"] = e["doc"] = e["lead"] = None
        return blk
    dd = docs() if dd is None else dd
    types = {}
    for t, ty in blk["types"].items():
        nb = neighbors(ty["events"], {d: v for (tt, d), v in vecs.items() if tt == t}, echo.GAP["daily"])
        src = next((x[0]["source"] for (tt, _), x in dd.items() if tt == t and x), None)
        for e in ty["events"]:
            ds = dd.get((t, e["date"]))
            e["tx"] = nb.get(e["date"])
            e["doc"] = [{k: d[k] for k in ("source", "kind", "title", "url")} for d in ds[:DOCS]] if ds else None
            e["lead"] = _lead(ds[0]["text"]) if ds else None
        types[t] = {"n": len(ty["events"]), "with_text": len(nb), "source": src}
    used = sorted({x["source"] for x in types.values() if x["source"]})
    blk["text"] = {"model": meta["model"], "dim": meta["dim"], "max_tokens": meta["max_tokens"], "masked": meta["masked"], "top": TOP,
                   "gap": echo.GAP["daily"], "created": meta["created"], "types": types,
                   "sources": {s: {"label": LABEL[s], "note": issues.LABELS["source_note"][s]} for s in used}, "limits": list(LIMITS)}
    return blk


def digest(p=None):
    """주 모델 임베딩 파일과 같은 폴더 doc 테이블 내용(type, date, seq, url, title, 본문 sha256)을 합친 sha256. 파일이 없으면 None."""
    p = p or path()
    if not os.path.exists(p):
        return None
    h = hashlib.sha256(Path(p).read_bytes())
    for (t, d), ds in sorted(docs(os.path.join(os.path.dirname(p), "texts.sqlite")).items()):
        for x in ds:
            h.update(repr((t, d, x["seq"], x["url"], x["title"], hashlib.sha256(x["text"].encode()).hexdigest())).encode())
    return h.hexdigest()


def main(argv=None):
    import argparse
    a = argparse.ArgumentParser(description="발표문 임베딩 파일을 만든다")
    a.add_argument("model")
    a.add_argument("--mask", action="store_true")
    a.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    a.add_argument("--batch", type=int, default=4)
    x = a.parse_args(argv)
    embed(x.model, x.mask, x.max_tokens, x.batch)


if __name__ == "__main__":
    sys.exit(main())
