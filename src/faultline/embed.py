"""Dense-embedding retrieval baseline, run locally on CPU with fastembed (ONNX). Optional: pip install 'faultline[embed]'.

The model files are fetched once from Hugging Face at a pinned revision and cached; retrieval itself makes no network
calls. Chunk embeddings are cached per run directory, keyed by the model revision and the exact chunk texts.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

MODEL = "BAAI/bge-small-en-v1.5"
ONNX_REPO = "Qdrant/bge-small-en-v1.5-onnx-Q"
ONNX_REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"


class EmbedUnavailable(RuntimeError):
    """The optional embedding extra is not installed."""


def available() -> bool:
    try:
        import fastembed  # noqa: F401
        import numpy  # noqa: F401
    except ImportError:
        return False
    return True


def default_cache_dir() -> Path:
    return Path(os.environ.get("FAULTLINE_EMBED_CACHE") or Path.home() / ".cache" / "faultline" / "fastembed")


def load_model(cache_dir: Path | None = None):
    try:
        from fastembed import TextEmbedding
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise EmbedUnavailable("the embedding baseline needs the optional extra: pip install -e '.[embed]'") from exc
    cache = Path(cache_dir or default_cache_dir())
    path = snapshot_download(repo_id=ONNX_REPO, revision=ONNX_REVISION, cache_dir=str(cache))
    return TextEmbedding(MODEL, cache_dir=str(cache), specific_model_path=path)


def model_info() -> dict:
    info = {"model": MODEL, "onnx_repo": ONNX_REPO, "onnx_revision": ONNX_REVISION}
    try:
        import fastembed
        import onnxruntime

        info |= {"fastembed": fastembed.__version__, "onnxruntime": onnxruntime.__version__}
    except ImportError:
        pass
    return info


class EmbedRetriever:
    """Cosine similarity over normalised chunk embeddings. Chunks are embedded with their path, like the TF-IDF index.

    bge-small reads at most 512 of its own word-piece tokens per passage, so the tail of a long 512-o200k-token chunk
    can be truncated; the chunking is kept identical to TF-IDF so the comparison changes one thing only.
    """

    def __init__(self, chunks, model=None, cache_dir: Path | None = None) -> None:
        try:
            import numpy as np
        except ImportError as exc:
            raise EmbedUnavailable("the embedding baseline needs the optional extra: pip install -e '.[embed]'") from exc

        self.np = np
        self.chunks = chunks
        self.model = model if model is not None else load_model()
        texts = [f"{c.path}\n{c.text}" for c in chunks]
        h = hashlib.sha256((ONNX_REVISION + "\0").encode())
        for t in texts:
            h.update(t.encode())
            h.update(b"\0")
        cache_file = Path(cache_dir) / f"bge-small-{h.hexdigest()[:20]}.npy" if cache_dir else None
        if cache_file and cache_file.exists():
            vecs = np.load(cache_file)
        else:
            vecs = np.asarray(list(self.model.passage_embed(texts, batch_size=32)), dtype=np.float32)
            if cache_file:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                np.save(cache_file, vecs)
        self.vecs = vecs / np.maximum(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-12)

    def search(self, query: str, k: int) -> list[int]:
        np = self.np
        q = np.asarray(next(iter(self.model.query_embed([query]))), dtype=np.float32)
        q = q / max(float(np.linalg.norm(q)), 1e-12)
        scores = self.vecs @ q
        k = min(k, len(scores))
        top = np.argpartition(-scores, k - 1)[:k]
        return [int(i) for i in sorted(top, key=lambda i: (-scores[i], i))]
