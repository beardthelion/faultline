"""Packs an incident bundle directory into one line-numbered, token-counted prompt prefix."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .corpus_gen import TRUTH_SENTINEL

# subq-savant-1.4 takes about 3.6M tokens. SubQ's tokenizer is unpublished and counts slightly
# above o200k_base, and the system prompt and question ride on top, so keep 5 % headroom.
CONTEXT_TOKENS = 3_600_000
DEFAULT_MAX_TOKENS = int(CONTEXT_TOKENS * 0.95)
MODALITY_ORDER = {"reference": 0, "config": 1, "tickets": 2, "telemetry": 3, "other": 4}
TS_RE = re.compile(r"(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})")


class PackError(RuntimeError):
    """The bundle cannot be packed."""


@dataclass
class FileEntry:
    path: str
    modality: str
    node: str
    lines: int
    tokens: int
    token_offset: int
    first_ts: str = ""
    last_ts: str = ""


@dataclass
class PackStats:
    files: int
    total_tokens: int
    max_tokens: int
    sha256: str
    entries: list[FileEntry] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "PackStats":
        return cls(**{**d, "entries": [FileEntry(**e) for e in d["entries"]]})


_ENC = None


def _encoder():
    global _ENC
    if _ENC is None:
        import tiktoken

        _ENC = tiktoken.get_encoding("o200k_base")
    return _ENC


def count_tokens(text: str) -> int:
    return len(_encoder().encode_ordinary(text))


def modality(path: str) -> str:
    top = path.split("/", 1)[0]
    return {"docs": "reference", "config": "config", "tickets": "tickets", "logs": "telemetry"}.get(top, "other")


def node_of(path: str) -> str:
    m = re.search(r"(node-\d+|psu-[a-z])", path)
    return m.group(1) if m else "fleet"


def is_truth(path: str, text: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    return name.startswith("ground_truth") or TRUTH_SENTINEL in text


def read_bundle(bundle_dir: Path) -> list[tuple[str, str]]:
    """(relative path, text) for every file. Refuses a directory that contains the ground truth."""
    if not bundle_dir.is_dir():
        raise PackError(f"bundle directory not found: {bundle_dir}")
    out: list[tuple[str, str]] = []
    for p in sorted(bundle_dir.rglob("*")):
        if not p.is_file() or p.name.startswith("."):
            continue
        rel = p.relative_to(bundle_dir).as_posix()
        text = p.read_text(encoding="utf-8", errors="replace")
        if is_truth(rel, text):
            raise PackError(f"refusing to pack {rel}: it is ground truth and must never reach the model")
        out.append((rel, text))
    if not out:
        raise PackError(f"no files in {bundle_dir}")
    return out


def _ts_index(lines: list[str]) -> tuple[str, str, list[tuple[str, int]]]:
    first = last = ""
    marks: list[tuple[str, int]] = []
    seen: set[str] = set()
    for i, line in enumerate(lines, 1):
        m = TS_RE.search(line)
        if not m:
            continue
        stamp = m.group(0) + "Z"
        first = first or stamp
        last = stamp
        bucket = f"{m.group(1)}T{int(m.group(2)) // 6 * 6:02d}"
        if bucket not in seen:
            seen.add(bucket)
            marks.append((bucket + ":00Z", i))
    return first, last, marks


def render_file(path: str, text: str) -> tuple[str, int, str, str, list[tuple[str, int]]]:
    lines = text.rstrip("\n").split("\n")
    first, last, marks = _ts_index(lines)
    attrs = f'path="{path}" modality="{modality(path)}" node="{node_of(path)}" lines="{len(lines)}"'
    if first:
        attrs += f' first_ts="{first}" last_ts="{last}"'
    body = "\n".join(f"{i}| {line}" for i, line in enumerate(lines, 1))
    return f"<file {attrs}>\n{body}\n</file>\n", len(lines), first, last, marks


def pack_texts(files: list[tuple[str, str]], max_tokens: int = DEFAULT_MAX_TOKENS) -> tuple[str, PackStats]:
    for path, text in files:
        if is_truth(path, text):
            raise PackError(f"refusing to pack {path}: it is ground truth and must never reach the model")
    ordered = sorted(files, key=lambda f: (MODALITY_ORDER[modality(f[0])], f[0]))
    blocks: list[str] = []
    entries: list[FileEntry] = []
    index_lines: list[str] = []
    for path, text in ordered:
        block, n, first, last, marks = render_file(path, text)
        blocks.append(block)
        entries.append(FileEntry(path=path, modality=modality(path), node=node_of(path), lines=n, tokens=count_tokens(block),
                                 token_offset=0, first_ts=first, last_ts=last))
        if len(marks) > 1:
            index_lines.append(f"{path}: " + ", ".join(f"{b} L{ln}" for b, ln in marks))
    manifest = ["path | modality | node | lines | first_ts | last_ts"] + [
        f"{e.path} | {e.modality} | {e.node} | {e.lines} | {e.first_ts or '-'} | {e.last_ts or '-'}" for e in entries]
    head = (
        f'<faultline_bundle version="1" files="{len(entries)}">\n'
        "Every file below is wrapped in <file> tags. Each line is prefixed with its 1-based line number and '| '. "
        "Cite files by path and line number exactly as shown.\n"
        "<manifest>\n" + "\n".join(manifest) + "\n</manifest>\n"
        "<timestamp_index>\nFirst line number at or after each 6-hour mark, per time-stamped file.\n"
        + "\n".join(index_lines) + "\n</timestamp_index>\n"
    )
    offset = count_tokens(head)
    for e in entries:
        e.token_offset = offset
        offset += e.tokens
    payload = head + "".join(blocks) + "</faultline_bundle>\n"
    total = count_tokens(payload)
    if total > max_tokens:
        biggest = sorted(entries, key=lambda e: -e.tokens)[:5]
        raise PackError(f"bundle is {total:,} tokens, over the {max_tokens:,} budget. Largest files: "
                        + ", ".join(f"{e.path} ({e.tokens:,})" for e in biggest))
    stats = PackStats(files=len(entries), total_tokens=total, max_tokens=max_tokens,
                      sha256=hashlib.sha256(payload.encode()).hexdigest(), entries=entries)
    return payload, stats


def pack_dir(bundle_dir: Path, max_tokens: int = DEFAULT_MAX_TOKENS) -> tuple[str, PackStats]:
    return pack_texts(read_bundle(bundle_dir), max_tokens)


def save(run_dir: Path, payload: str, stats: PackStats) -> None:
    (run_dir / "packed.txt").write_text(payload, encoding="utf-8")
    (run_dir / "pack_stats.json").write_text(json.dumps(stats.to_dict(), indent=1) + "\n", encoding="utf-8")


def load(run_dir: Path) -> tuple[str, PackStats]:
    try:
        payload = (run_dir / "packed.txt").read_text(encoding="utf-8")
        stats = PackStats.from_dict(json.loads((run_dir / "pack_stats.json").read_text(encoding="utf-8")))
    except FileNotFoundError:
        raise PackError(f"no packed bundle in {run_dir} (run 'faultline pack {run_dir}' first)") from None
    if TRUTH_SENTINEL in payload:
        raise PackError("packed payload contains the ground-truth sentinel; refusing")
    return payload, stats
