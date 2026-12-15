"""Runs one Savant audit over a packed bundle and normalises the structured answer."""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import subq_client
from .jsonrepair import extract_json

SYSTEM = (
    "You are Faultline, a hardware reliability engineer auditing an edge fleet incident. You hold the whole incident "
    "bundle in context at once: multi-day logs and time series for every node, baseline and incident configuration "
    "snapshots, the site topology, vendor datasheets, manuals, errata and runbooks, and the change, RMA and operator "
    "tickets. Reason across files and across time. Every claim must cite file paths and line numbers exactly as they "
    "appear in the bundle's line prefixes."
)

QUESTION = """Audit the incident bundle above.

Several nodes misbehaved during the 72-hour window. Find every distinct ROOT CAUSE. A root cause is the earliest
change or condition that, combined with a documented hardware limit, produced the misbehaviour. Downstream symptoms
are not root causes: attach them to the root cause they come from. Causes and symptoms can sit on different nodes,
days apart, and use different vocabulary, so follow the topology, power feeds, data flows, IP addresses, board
revisions and config diffs. Only report a root cause when you can tie it to a specific clause in a datasheet,
manual, errata or runbook.

Some log lines look alarming but are normal per the vendor documentation. Do not report them as faults; list them
under "dismissed" with the clause that shows they are benign.

Answer with ONE JSON object and nothing else, using this schema:
{
  "summary": "two or three sentences",
  "root_causes": [
    {
      "rank": 1,
      "title": "short title",
      "category": "power | config_drift | race | thermal | hardware_mapping | other",
      "cause_node": "node-XX",
      "affected_nodes": ["node-YY"],
      "cause_time": "ISO timestamp of the originating change or condition",
      "first_symptom_time": "ISO timestamp",
      "mechanism": "the causal chain, step by step, naming the limit that was crossed",
      "confidence": 0.0,
      "citations": [
        {"file_path": "path as in the bundle", "line_start": 1, "line_end": 1, "timestamp": "ISO or empty",
         "manual_clause": "clause number when citing a document, else empty", "quote": "a short exact excerpt of the cited line",
         "role": "cause | link | clause | symptom"}
      ],
      "symptoms": [{"node": "node-YY", "timestamp": "ISO", "description": "...", "citation": {"file_path": "...", "line_start": 1, "line_end": 1, "quote": "..."}}],
      "remediation": ["concrete step"]
    }
  ],
  "timeline": [{"timestamp": "ISO", "node": "node-XX", "kind": "change | condition | symptom", "event": "...", "root_cause_rank": 1,
                "citation": {"file_path": "...", "line_start": 1, "line_end": 1}}],
  "dismissed": [{"title": "...", "node": "node-XX", "why_benign": "...", "citations": [{"file_path": "...", "line_start": 1, "line_end": 1, "manual_clause": "...", "quote": "..."}]}]
}

Rank root causes by operational impact. For each root cause cite the originating change or condition, every hop that
links it to the symptom node, the controlling document clause, and at least one symptom line. Use line numbers from
the "N| " prefixes. Quotes must be copied from the cited line."""


def normalise(obj: dict) -> dict:
    """Fills defaults so downstream code never has to guess at the shape."""
    def cit(c) -> dict | None:
        if not isinstance(c, dict):
            return None
        fp = str(c.get("file_path") or c.get("file") or "").strip()
        for prefix in ("bundle/", "./", "/"):
            if fp.startswith(prefix):
                fp = fp[len(prefix):]
        try:
            ls = int(c.get("line_start") or c.get("line") or 0)
        except (TypeError, ValueError):
            ls = 0
        try:
            le = int(c.get("line_end") or ls)
        except (TypeError, ValueError):
            le = ls
        return {"file_path": fp, "line_start": ls, "line_end": max(ls, le), "timestamp": str(c.get("timestamp") or ""),
                "manual_clause": str(c.get("manual_clause") or ""), "quote": str(c.get("quote") or ""), "role": str(c.get("role") or "")}

    out = {"summary": str(obj.get("summary") or ""), "root_causes": [], "timeline": [], "dismissed": []}
    for i, rc in enumerate(obj.get("root_causes") or [], 1):
        if not isinstance(rc, dict):
            continue
        out["root_causes"].append({
            "rank": rc.get("rank") or i, "title": str(rc.get("title") or ""), "category": str(rc.get("category") or "other"),
            "cause_node": str(rc.get("cause_node") or ""), "affected_nodes": [str(n) for n in rc.get("affected_nodes") or []],
            "cause_time": str(rc.get("cause_time") or ""), "first_symptom_time": str(rc.get("first_symptom_time") or ""),
            "mechanism": str(rc.get("mechanism") or ""), "confidence": rc.get("confidence"),
            "citations": [c for c in (cit(x) for x in rc.get("citations") or []) if c],
            "symptoms": [{"node": str(s.get("node") or ""), "timestamp": str(s.get("timestamp") or ""), "description": str(s.get("description") or ""),
                          "citation": cit(s.get("citation"))} for s in rc.get("symptoms") or [] if isinstance(s, dict)],
            "remediation": [str(r) for r in rc.get("remediation") or []],
        })
    for t in obj.get("timeline") or []:
        if isinstance(t, dict):
            out["timeline"].append({"timestamp": str(t.get("timestamp") or ""), "node": str(t.get("node") or ""), "kind": str(t.get("kind") or ""),
                                    "event": str(t.get("event") or ""), "root_cause_rank": t.get("root_cause_rank"), "citation": cit(t.get("citation"))})
    for d in obj.get("dismissed") or []:
        if isinstance(d, dict):
            out["dismissed"].append({"title": str(d.get("title") or ""), "node": str(d.get("node") or ""), "why_benign": str(d.get("why_benign") or ""),
                                     "citations": [c for c in (cit(x) for x in d.get("citations") or []) if c]})
    return out


def all_citations(audit: dict) -> list[dict]:
    cits: list[dict] = []
    for rc in audit["root_causes"]:
        cits.extend(rc["citations"])
        cits.extend(s["citation"] for s in rc["symptoms"] if s.get("citation"))
    cits.extend(t["citation"] for t in audit["timeline"] if t.get("citation"))
    for d in audit["dismissed"]:
        cits.extend(d["citations"])
    return cits


def run(payload: str, out_path: Path, label: str = "full-context", progress: bool = True, on_progress=None,
        bundle_sha256: str | None = None) -> dict:
    """One Savant call over the payload. Retries once (same prefix, so it can hit the cache) if the JSON is unusable."""
    user = f"{payload}\n\n<audit_request>\n{QUESTION}\n</audit_request>"
    calls = []
    parsed = None
    notes: list[str] = []
    raw = ""
    for _attempt in range(2):
        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        raw, tel = subq_client.chat(SYSTEM, user, progress=progress, **({"on_progress": on_progress} if on_progress else {}))
        calls.append({"started": started, **tel.to_dict()})
        try:
            obj, notes = extract_json(raw)
            parsed = normalise(obj)
            if parsed["root_causes"]:
                break
            notes.append("no root_causes in answer")
        except ValueError as exc:
            notes = [str(exc)]
        if progress:
            print(f"  answer unusable ({'; '.join(notes)}), retrying once", flush=True)
    result = {
        "label": label,
        "bundle_sha256": bundle_sha256,
        "model": calls[-1]["model"],
        "calls": calls,
        "prompt_tokens": sum(c["prompt_tokens"] for c in calls),
        "cached_tokens": sum(c["cached_tokens"] for c in calls),
        "completion_tokens": sum(c["completion_tokens"] for c in calls),
        "cost_usd": round(sum(c["cost_usd"] for c in calls), 5),
        "ttft_s": calls[-1]["ttft_s"],
        "total_s": round(sum(c["total_s"] for c in calls), 1),
        "parse_notes": notes,
        "raw_answer": raw,
        "audit": parsed,
    }
    out_path.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    out_path.with_suffix(".md").write_text(render_markdown(result), encoding="utf-8")
    return result


def render_markdown(result: dict) -> str:
    a = result.get("audit")
    if not a:
        return f"# Faultline audit ({result.get('label')})\n\nThe model answer could not be parsed: {result.get('parse_notes')}\n"
    L = [f"# Faultline audit ({result['label']})", "",
         f"Model {result['model']}, {result['prompt_tokens']:,} prompt tokens ({result['cached_tokens']:,} cached), "
         f"{result['completion_tokens']:,} output tokens, {result['total_s']} s, about \x24{result['cost_usd']:.3f}.", "",
         a["summary"], "", "## Root causes", ""]
    for rc in a["root_causes"]:
        L.append(f"### {rc['rank']}. {rc['title']}")
        L.append("")
        L.append(f"- Category: {rc['category']}; cause node {rc['cause_node']} at {rc['cause_time']}; affects {', '.join(rc['affected_nodes'])} from {rc['first_symptom_time']}")
        L.append(f"- Mechanism: {rc['mechanism']}")
        for c in rc["citations"]:
            clause = f" ({c['manual_clause']})" if c["manual_clause"] else ""
            L.append(f"  - [{c['role'] or 'cite'}] {c['file_path']}:{c['line_start']}-{c['line_end']}{clause}: {c['quote']}")
        if rc["remediation"]:
            L.append("- Remediation:")
            L.extend(f"  1. {r}" for r in rc["remediation"])
        L.append("")
    L += ["## Timeline", ""]
    for t in sorted(a["timeline"], key=lambda t: t["timestamp"]):
        L.append(f"- {t['timestamp']} {t['node']} [{t['kind']}] {t['event']}")
    L += ["", "## Dismissed as benign", ""]
    for d in a["dismissed"]:
        cites = "; ".join(f"{c['file_path']}:{c['line_start']}" + (f" ({c['manual_clause']})" if c["manual_clause"] else "") for c in d["citations"])
        L.append(f"- {d['title']} ({d['node']}): {d['why_benign']} [{cites}]")
    return "\n".join(L) + "\n"


ASK = """Answer the operator's question below from the incident bundle above. Trace causes across nodes, files and
time, and name the datasheet, manual or errata clause that applies. Say plainly when the bundle does not support an
answer. Answer with ONE JSON object and nothing else:
{"answer": "a few short paragraphs; refer to citations as [1], [2] in order",
 "citations": [{"file_path": "path as in the bundle", "line_start": 1, "line_end": 1, "manual_clause": "", "quote": "short exact excerpt"}],
 "confidence": 0.0}
Use line numbers from the "N| " prefixes. Quotes must be copied from the cited line."""


def ask(payload: str, question: str, on_progress=None, bundle_sha256: str | None = None) -> dict:
    """A free-form question over the same bundle prefix as the audit, so a warm prompt cache can serve it."""
    user = f"{payload}\n\n<audit_request>\n{ASK}\n\nQuestion: {question.strip()}\n</audit_request>"
    raw, tel = subq_client.chat(SYSTEM, user, progress=False, **({"on_progress": on_progress} if on_progress else {}))
    notes: list[str] = []
    try:
        obj, notes = extract_json(raw)
    except ValueError as exc:
        obj, notes = {"answer": raw.strip(), "citations": []}, [str(exc)]
    cits = []
    for c in obj.get("citations") or []:
        n = normalise({"dismissed": [{"citations": [c]}]})["dismissed"][0]["citations"]
        cits.extend(n)
    return {"question": question.strip(), "answer": str(obj.get("answer") or ""), "citations": cits,
            "confidence": obj.get("confidence"), "parse_notes": notes, "bundle_sha256": bundle_sha256,
            "telemetry": tel.to_dict(), "asked": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
