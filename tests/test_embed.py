"""Embedding baseline tests. The plumbing runs with a fake model; the real model runs only when it is cached locally."""

import builtins
import json
import zlib

import pytest

np = pytest.importorskip("numpy")

from faultline import baseline, corpus_gen, embed  # noqa: E402


class FakeModel:
    """Hashed bag-of-words vectors: deterministic, no download, close enough to exercise ranking and caching."""

    def __init__(self):
        self.passage_calls = 0

    def _vec(self, text):
        v = np.zeros(256, dtype=np.float32)
        for w in baseline._tokenize(text):
            v[zlib.crc32(w.encode()) % 256] += 1.0
        return v

    def passage_embed(self, texts, batch_size=32):
        self.passage_calls += 1
        return [self._vec(t) for t in texts]

    def query_embed(self, texts):
        return [self._vec(t) for t in texts]


def _chunks():
    return [baseline.Chunk("logs/a.log", 1, 2, "1| fan speed nominal\n2| all good"),
            baseline.Chunk("docs/psu.md", 1, 1, "1| foldback sag when channel exceeds derated limit"),
            baseline.Chunk("tickets/chg.md", 1, 1, "1| CHG-2291 governor performance on node-03")]


def test_embed_retriever_ranks_and_caches(tmp_path):
    m = FakeModel()
    r = embed.EmbedRetriever(_chunks(), model=m, cache_dir=tmp_path)
    assert r.search("channel foldback sag derated", 1) == [1]
    assert r.search("governor performance node-03", 2)[0] == 2
    assert len(r.search("anything", 10)) == 3
    assert m.passage_calls == 1 and len(list(tmp_path.glob("*.npy"))) == 1
    m2 = FakeModel()
    embed.EmbedRetriever(_chunks(), model=m2, cache_dir=tmp_path)
    assert m2.passage_calls == 0
    changed = _chunks()
    changed[0] = baseline.Chunk("logs/a.log", 1, 2, "1| fan speed low")
    embed.EmbedRetriever(changed, model=m2, cache_dir=tmp_path)
    assert m2.passage_calls == 1


def test_embed_baseline_and_budgeted_rag_context(tmp_path):
    docs, truth = corpus_gen.build(7, 0.03)
    corpus_gen.write(tmp_path, docs, truth)
    from faultline import packer

    files = packer.read_bundle(tmp_path / "bundle")
    res = baseline.run(files, truth, retriever="embed", model=FakeModel(), cache_dir=tmp_path / "cache")
    assert res["retriever"] == "embed" and res["model"]["model"] == embed.MODEL
    assert res["model"]["onnx_revision"] == embed.ONNX_REVISION
    assert [(r["k"], r["mode"]) for r in res["runs"]] == [(k, m) for k in (4, 20, 50) for m in ("per_fault_query", "generic_query")]
    for r in res["runs"]:
        assert r["evidence_total"] == sum(len(f["evidence"]) for f in truth["faults"])
    tf_payload, _ = baseline.rag_context(files, truth, k=8)
    budget = packer.count_tokens(tf_payload)
    payload, n = baseline.rag_context(files, truth, retriever="embed", token_budget=budget, model=FakeModel())
    assert n > 0 and packer.count_tokens(payload) <= budget * 1.05
    assert corpus_gen.TRUTH_SENTINEL not in payload
    assert baseline.rag_context(files, truth, k=8) == (tf_payload, _)


def test_unknown_retriever_and_missing_extra(monkeypatch):
    with pytest.raises(ValueError):
        baseline.make_retriever("bm25", _chunks())
    real_import = builtins.__import__

    def no_fastembed(name, *a, **kw):
        if name.startswith("fastembed"):
            raise ImportError("no fastembed")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_fastembed)
    assert embed.available() is False
    with pytest.raises(embed.EmbedUnavailable):
        embed.load_model()


def _model_cached() -> bool:
    snap = embed.default_cache_dir() / ("models--" + embed.ONNX_REPO.replace("/", "--")) / "snapshots" / embed.ONNX_REVISION
    return embed.available() and snap.is_dir()


@pytest.mark.skipif(not _model_cached(), reason="fastembed extra or the pinned bge-small model is not available locally")
def test_real_model_finds_the_obvious_chunk(monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    r = embed.EmbedRetriever(_chunks())
    assert r.vecs.shape == (3, 384)
    assert r.search("power supply output sags when over its thermal derating", 1) == [1]
