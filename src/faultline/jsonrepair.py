"""Pulls a JSON object out of model text and repairs the usual damage."""

from __future__ import annotations

import json
import re

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def _strip_trailing_commas(s: str) -> str:
    return re.sub(r",(\s*[}\]])", r"\1", s)


def _close_open(s: str) -> str:
    """Closes an object cut off mid-stream: ends an open string, drops a dangling key, closes brackets."""
    stack: list[str] = []
    in_str = esc = False
    for ch in s:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and stack:
            stack.pop()
    out = s + ('"' if in_str else "")
    out = re.sub(r",\s*$", "", out.rstrip())
    out = re.sub(r',\s*"[^"]*"\s*:?\s*$', "", out)
    out = re.sub(r":\s*$", ": null", out)
    return out + "".join(reversed(stack))


def _candidates(text: str) -> list[str]:
    cands = [m.group(1) for m in _FENCE.finditer(text)]
    start = text.find("{")
    if start >= 0:
        end = text.rfind("}")
        cands.append(text[start:end + 1] if end > start else text[start:])
        cands.append(text[start:])
    return cands


def extract_json(text: str) -> tuple[dict, list[str]]:
    """Returns (object, notes). notes says which repairs were needed. Raises ValueError if hopeless."""
    notes: list[str] = []
    cleaned = text.replace("\u201c", '"').replace("\u201d", '"').replace("\ufeff", "")
    if cleaned != text:
        notes.append("replaced smart quotes")
    for cand in sorted(_candidates(cleaned), key=len, reverse=True):
        for label, fix in (("none", lambda s: s), ("trailing commas", _strip_trailing_commas),
                           ("closed truncated JSON", lambda s: _close_open(_strip_trailing_commas(s)))):
            try:
                obj = json.loads(fix(cand.strip()))
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                if label != "none":
                    notes.append(label)
                return obj, notes
    raise ValueError("no JSON object found in model output")
