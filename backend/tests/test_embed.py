"""발표문 임베딩·텍스트 기반 유사 사건(embed.py) 점검 (네트워크·실제 DB·sentence_transformers 없음, 수작업으로 만든 작은 벡터).

실행: cd backend && .venv/bin/python -B tests/test_embed.py
"""
import json
import os
import sqlite3
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import echo, embed  # noqa: E402

DDL = "CREATE TABLE doc (type TEXT, date TEXT, seq INTEGER, source TEXT, kind TEXT, url TEXT, title TEXT, text TEXT, fetched TEXT, PRIMARY KEY (type, date, seq))"
META = {"model": "m/x", "masked": False, "max_tokens": 4096, "dim": 2, "n": 0, "created": "2026-12-15"}


def make_db(folder, rows):
    con = sqlite3.connect(os.path.join(folder, "texts.sqlite"))
    con.execute(DDL)
    con.executemany("INSERT INTO doc VALUES (?,?,?,?,?,?,?,?,?)", [r + ("2026-12-15",) for r in rows])
    con.commit()
    con.close()


def test_mask():
    assert embed.mask("The Federal Reserve met on January 5, 2020 and raised rates 5-3/4 percent. Chair Powell said it may help.") == \
        "The X met on Month 0, 0 and raised rates 0 percent. Chair X said it may help."
    assert embed.mask("Inflation was 1,250.5 on Dec. 3.") == "Inflation was 0 on Month 0."
    assert embed.mask("The Fed said Monday.\nThe Board") == "The X said Day.\nThe X"
    assert embed.mask("Sept 2021 and Sep") == "Month 0 and Month"
    assert embed.mask("It ended in December. Then it rose.") == "It ended in Month. Then it rose."   # 문장 끝 마침표는 남는다
    assert embed.mask("hello world") == "hello world"


def test_body():
    ds = [{"title": "A", "text": "aa"}, {"title": "B", "text": "bb"}]
    assert embed.body(ds) == "A\naa\n\nB\nbb"
    assert embed.body(ds[:1]) == "A\naa"


def test_lead():
    assert embed._lead("a  b\nc") == "a b c"
    t = ("word " * 100).strip()
    r = embed._lead(t)
    assert r.endswith("…") and len(r) <= embed.LEAD + 1 and r[:-1].split() == ["word"] * len(r[:-1].split())
    assert embed._lead("x" * 500) == "x" * embed.LEAD + "…"


def V(*x):
    return np.array(x, dtype="float32")


def test_neighbors():
    ds = ["2020-01-01", "2020-02-01", "2020-03-01", "2020-03-20", "2020-04-01", "2020-06-01", "2020-07-01", "2020-12-01"]
    evs = [{"date": d} for d in ds]
    vecs = {"2020-01-01": V(1, 0), "2020-02-01": V(0, 1), "2020-03-01": V(1, 0), "2020-03-20": V(0, 1),
            "2020-04-01": V(1, 0), "2020-06-01": V(1, 0), "2020-12-01": V(0.6, 0.8)}   # 2020-07-01은 벡터가 없다
    nb = embed.neighbors(evs, vecs, 45)
    assert set(nb) == set(vecs)                              # 벡터가 없는 사건은 키가 없다
    assert nb["2020-01-01"] == {"n": 0, "nb": []}
    assert nb["2020-03-01"] == {"n": 1, "nb": [["2020-01-01", 1.0]]}   # 45일 안의 사건(02-01)은 후보가 아니다
    assert nb["2020-04-01"]["n"] == 2                       # 02-16 앞: 01-01, 02-01
    assert nb["2020-04-01"]["nb"] == [["2020-01-01", 1.0], ["2020-02-01", 0.0]]
    r = nb["2020-06-01"]                                     # 04-17 앞: 01-01, 02-01, 03-01, 03-20, 04-01
    assert r["n"] == 5 and [x[0] for x in r["nb"]] == ["2020-04-01", "2020-03-01", "2020-01-01", "2020-03-20", "2020-02-01"]   # 동률은 늦은 날짜 먼저
    assert [x[1] for x in r["nb"]] == [1.0, 1.0, 1.0, 0.0, 0.0]
    r = embed.neighbors(evs, vecs, 45, top=3)["2020-06-01"]
    assert r["n"] == 5 and [x[0] for x in r["nb"]] == ["2020-04-01", "2020-03-01", "2020-01-01"]
    r = nb["2020-12-01"]                                     # 후보 6개(07-01은 벡터 없음)
    assert r["n"] == 6 and [x[0] for x in r["nb"][:2]] == ["2020-03-20", "2020-02-01"]
    assert abs(r["nb"][0][1] - 0.8) < 1e-6 and abs(r["nb"][2][1] - 0.6) < 1e-6
    assert embed.neighbors([], {}, 45) == {}
    assert embed.neighbors(evs, {}, 45) == {}


def test_docs_and_load():
    with tempfile.TemporaryDirectory() as f:
        assert embed.docs(os.path.join(f, "texts.sqlite")) == {}
        make_db(f, [("us_mp", "2020-01-01", 1, "fed", "statement", "u2", "T2", "second"),
                    ("us_mp", "2020-01-01", 0, "fed", "statement", "u1", "T1", "first"),
                    ("eu_mp", "2020-02-01", 0, "ecb", "decision", "u3", "T3", "third")])
        d = embed.docs(os.path.join(f, "texts.sqlite"))
        assert set(d) == {("us_mp", "2020-01-01"), ("eu_mp", "2020-02-01")}
        assert [x["seq"] for x in d[("us_mp", "2020-01-01")]] == [0, 1]
        assert d[("us_mp", "2020-01-01")][0] == {"seq": 0, "source": "fed", "kind": "statement", "url": "u1", "title": "T1", "text": "first"}
        p = os.path.join(f, "m.npz")
        assert embed.load(p) == (None, {})
        np.savez(p, keys=np.array(["us_mp|2020-01-01", "eu_mp|2020-02-01"]), emb=np.array([[1, 0], [0, 1]], dtype="float32"),
                 tokens=np.array([5, 7]), meta=json.dumps(META))
        meta, v = embed.load(p)
        assert meta == META and set(v) == {("us_mp", "2020-01-01"), ("eu_mp", "2020-02-01")}
        assert v[("eu_mp", "2020-02-01")].tolist() == [0.0, 1.0]


def blk():
    return {"types": {"us_mp": {"events": [{"date": "2020-01-01", "size": 1}, {"date": "2020-06-01", "size": 2}, {"date": "2020-07-01", "size": 3}]},
                      "kr_mp": {"events": [{"date": "2020-01-01", "size": 1}]}}}


def test_attach():
    long = ("word " * 100).strip()
    dd = {("us_mp", "2020-01-01"): [{"seq": 0, "source": "fed", "kind": "statement", "url": "u1", "title": "T1", "text": "short text"}],
          ("us_mp", "2020-06-01"): [{"seq": i, "source": "fed", "kind": "statement", "url": "u%d" % i, "title": "T%d" % i, "text": long} for i in range(4)],
          ("us_mp", "2019-01-01"): [{"seq": 0, "source": "fed", "kind": "statement", "url": "ux", "title": "TX", "text": "old"}]}
    vecs = {("us_mp", "2020-01-01"): V(1, 0), ("us_mp", "2020-06-01"): V(0.6, 0.8), ("us_mp", "2018-01-01"): V(1, 0)}   # 마지막은 블록에 없는 사건
    b = embed.attach(blk(), (dict(META, dim=2), vecs), dd)
    e0, e1, e2 = b["types"]["us_mp"]["events"]
    assert e0["size"] == 1 and e0["tx"] == {"n": 0, "nb": []}
    assert e1["tx"] == {"n": 1, "nb": [["2020-01-01", 0.6]]}
    assert e2["tx"] is None and e2["doc"] is None and e2["lead"] is None
    assert e0["doc"] == [{"source": "fed", "kind": "statement", "title": "T1", "url": "u1"}] and e0["lead"] == "short text"
    assert len(e1["doc"]) == embed.DOCS and e1["doc"][2]["title"] == "T2" and e1["lead"].endswith("…")
    k = b["types"]["kr_mp"]["events"][0]
    assert k["tx"] is None and k["doc"] is None and k["lead"] is None
    t = b["text"]
    assert t["model"] == "m/x" and t["dim"] == 2 and t["max_tokens"] == 4096 and t["masked"] is False
    assert t["top"] == embed.TOP and t["gap"] == 45 and t["created"] == "2026-12-15"
    assert t["types"] == {"us_mp": {"n": 3, "with_text": 2, "source": "fed"}, "kr_mp": {"n": 1, "with_text": 0, "source": None}}
    assert list(t["sources"]) == ["fed"] and t["sources"]["fed"]["label"] == "Federal Reserve Board" and t["sources"]["fed"]["note"]
    assert t["limits"] == embed.LIMITS and len(t["limits"]) == 4
    for emb in ((None, {}), (META, {})):
        b = embed.attach(blk(), emb, {})
        assert b["text"] is None
        assert all(e["tx"] is None and e["doc"] is None and e["lead"] is None for ty in b["types"].values() for e in ty["events"])
        assert all(e["size"] for ty in b["types"].values() for e in ty["events"])


def test_attach_default_folder():
    old = os.environ.get("KECHO_TEXTS")
    try:
        with tempfile.TemporaryDirectory() as f:
            os.environ["KECHO_TEXTS"] = f
            assert embed.attach(blk())["text"] is None       # 폴더가 비어 있으면 텍스트 기준만 꺼진다
            make_db(f, [("us_mp", "2020-01-01", 0, "fed", "statement", "u1", "T1", "first")])
            np.savez(embed.path(), keys=np.array(["us_mp|2020-01-01"]), emb=np.array([[1, 0]], dtype="float32"), tokens=np.array([3]), meta=json.dumps(META))
            b = embed.attach(blk())
            assert b["text"]["types"]["us_mp"]["with_text"] == 1 and b["types"]["us_mp"]["events"][0]["doc"][0]["title"] == "T1"
    finally:
        if old is None:
            os.environ.pop("KECHO_TEXTS", None)
        else:
            os.environ["KECHO_TEXTS"] = old


def test_digest():
    old = os.environ.get("KECHO_TEXTS")
    try:
        with tempfile.TemporaryDirectory() as f:
            os.environ["KECHO_TEXTS"] = f
            assert embed.digest() is None
            make_db(f, [("us_mp", "2020-01-01", 0, "fed", "statement", "u1", "T1", "first")])
            np.savez(embed.path(), keys=np.array(["us_mp|2020-01-01"]), emb=np.array([[1, 0]], dtype="float32"), tokens=np.array([3]), meta=json.dumps(META))
            d = embed.digest()
            assert len(d) == 64 and d == embed.digest()
            con = sqlite3.connect(os.path.join(f, "texts.sqlite"))
            con.execute("UPDATE doc SET text = 'changed'")
            con.commit()
            con.close()
            assert embed.digest() != d
    finally:
        if old is None:
            os.environ.pop("KECHO_TEXTS", None)
        else:
            os.environ["KECHO_TEXTS"] = old


def test_paths():
    assert embed.slug("a/b") == "a__b"
    assert embed.TOP >= max(echo.KS)   # 화면이 고를 수 있는 k만큼은 텍스트 기반 유사 사건을 남긴다
    old = os.environ.get("KECHO_TEXTS")
    os.environ["KECHO_TEXTS"] = "/x"
    try:
        assert embed.folder() == "/x" and embed.path("a/b") == "/x/a__b.npz" and embed.path("a/b", True) == "/x/a__b.mask.npz"
    finally:
        if old is None:
            os.environ.pop("KECHO_TEXTS", None)
        else:
            os.environ["KECHO_TEXTS"] = old


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
