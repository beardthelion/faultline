"""Chunked keyword retrieval baseline: what a RAG pipeline would hand a small-context model."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass


def _tokenize(text: str) -> list[str]:
    return [t.lower() for t in re.findall(r"[A-Za-z0-9_.-]{2,}", text)]


@dataclass
class Chunk:
    path: str
    start: int
    end: int
    text: str


def chunk_files(files: list[tuple[str, str]], chunk_tokens: int = 512) -> list[Chunk]:
    """About chunk_tokens o200k tokens per chunk, never crossing a file boundary, keeping original line numbers."""
    from .packer import _encoder

    enc = _encoder()
    chunks: list[Chunk] = []
    for path, text in files:
        lines = text.rstrip("\n").split("\n")
        numbered = [f"{i}| {line}" for i, line in enumerate(lines, 1)]
        sizes = [len(t) + 1 for t in enc.encode_ordinary_batch(numbered)]
        buf: list[str] = []
        start = 1
        size = 0
        for i, (line, n) in enumerate(zip(numbered, sizes), 1):
            if buf and size + n > chunk_tokens:
                chunks.append(Chunk(path, start, i - 1, "\n".join(buf)))
                buf, size, start = [], 0, i
            buf.append(line)
            size += n
        if buf:
            chunks.append(Chunk(path, start, len(lines), "\n".join(buf)))
    return chunks


class TfidfRetriever:
    """TF-IDF cosine over chunks. The file path is indexed with the text, so node names in paths count."""

    def __init__(self, chunks: list[Chunk]) -> None:
        self.chunks = chunks
        counts = [Counter(_tokenize(c.path + " " + c.text)) for c in chunks]
        df: Counter[str] = Counter()
        for c in counts:
            df.update(c.keys())
        n = len(chunks)
        self.idf = {t: math.log((n + 1) / (d + 1)) + 1.0 for t, d in df.items()}
        self.vecs = []
        for c in counts:
            vec = {t: tf * self.idf[t] for t, tf in c.items()}
            self.vecs.append((vec, math.sqrt(sum(v * v for v in vec.values())) or 1.0))

    def search(self, query: str, k: int) -> list[int]:
        q = {t: tf * self.idf[t] for t, tf in Counter(_tokenize(query)).items() if t in self.idf}
        qn = math.sqrt(sum(v * v for v in q.values())) or 1.0
        scored = []
        for i, (vec, norm) in enumerate(self.vecs):
            dot = sum(w * vec.get(t, 0.0) for t, w in q.items())
            if dot > 0:
                scored.append((-dot / (qn * norm), i))
        return [i for _, i in sorted(scored)[:k]]


GENERIC_QUERY = "root cause of node reboots resets timeouts errors stale data and latency across the fleet"


RETRIEVERS = ("tfidf", "embed")


def make_retriever(name: str, chunks: list[Chunk], cache_dir=None, model=None):
    if name == "tfidf":
        return TfidfRetriever(chunks)
    if name == "embed":
        from .embed import EmbedRetriever

        return EmbedRetriever(chunks, model=model, cache_dir=cache_dir)
    raise ValueError(f"unknown retriever {name!r}; choose from {', '.join(RETRIEVERS)}")


def run(files: list[tuple[str, str]], truth: dict, ks: tuple[int, ...] = (4, 20, 50), retriever: str = "tfidf",
        cache_dir=None, model=None) -> dict:
    """Retrieval-only scoring: did the top-k chunks contain each fault's evidence lines?"""
    chunks = chunk_files(files)
    retr = make_retriever(retriever, chunks, cache_dir, model)
    out: dict = {"chunks": len(chunks), "chunk_tokens": 512, "runs": []}
    if retriever != "tfidf":
        from .embed import model_info

        out = {"retriever": retriever, "model": model_info(), **out}
    for k in ks:
        for mode in ("per_fault_query", "generic_query"):
            faults = []
            for f in truth["faults"]:
                query = f["operator_query"] if mode == "per_fault_query" else GENERIC_QUERY
                hits = [chunks[i] for i in retr.search(query, k)]
                found = [any(c.path == e["file"] and c.start <= e["line"] <= c.end for c in hits) for e in f["evidence"]]
                roles = {e["role"] for e in f["evidence"]}
                roles_hit = {e["role"] for e, ok in zip(f["evidence"], found) if ok}
                faults.append({"id": f["id"], "query": query, "evidence_found": sum(found), "evidence_total": len(found),
                               "roles_found": sorted(roles_hit), "fully_evidenced": roles_hit == roles,
                               "cause_found": "cause" in roles_hit, "clause_found": "clause" in roles_hit,
                               "retrieved": [f"{c.path}:{c.start}-{c.end}" for c in hits]})
            out["runs"].append({"k": k, "mode": mode, "faults": faults,
                                "evidence_found": sum(x["evidence_found"] for x in faults),
                                "evidence_total": sum(x["evidence_total"] for x in faults),
                                "fully_evidenced": sum(x["fully_evidenced"] for x in faults),
                                "cause_found": sum(x["cause_found"] for x in faults)})
    return out


def rag_context(files: list[tuple[str, str]], truth: dict, k: int = 8, retriever: str = "tfidf",
                token_budget: int | None = None, cache_dir=None, model=None) -> tuple[str, int]:
    """The chunks a RAG pipeline retrieves for the operators' symptom questions, as a small prompt prefix.

    Uses only the operator_query strings (symptom descriptions an operator would type), never the evidence.
    Without token_budget: the top k chunks per question. With token_budget: chunks are taken round-robin by rank
    across the questions until the next one would pass the budget, so two retrievers can be compared at equal size.
    """
    from .packer import count_tokens

    chunks = chunk_files(files)
    retr = make_retriever(retriever, chunks, cache_dir, model)
    queries = [f["operator_query"] for f in truth["faults"]] + [GENERIC_QUERY]
    picked: set[int] = set()
    if token_budget is None:
        for q in queries:
            picked.update(retr.search(q, k))
    else:
        ranked = [retr.search(q, 50) for q in queries]
        used = 0
        for rank in range(50):
            for lst in ranked:
                if rank >= len(lst) or lst[rank] in picked:
                    continue
                n = count_tokens(chunks[lst[rank]].text) + 40
                if used + n > token_budget:
                    continue
                picked.add(lst[rank])
                used += n
    sel = sorted(picked, key=lambda i: (chunks[i].path, chunks[i].start))
    parts = ['<faultline_bundle version="1" mode="retrieved_chunks">',
             "Only retrieved excerpts of the bundle are shown. Each line keeps its original 1-based line number."]
    for i in sel:
        c = chunks[i]
        parts.append(f'<file path="{c.path}" lines="{c.start}-{c.end}">\n{c.text}\n</file>')
    parts.append("</faultline_bundle>")
    return "\n".join(parts) + "\n", len(sel)
