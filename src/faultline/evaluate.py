"""Scores an audit against the planted ground truth and checks every citation against the corpus."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .auditor import all_citations

# Tolerance when matching a citation to a ground-truth line. Log lines get a little slack because
# neighbouring lines describe the same event; document, config and ticket lines must be cited exactly,
# since the next line is usually a different clause or setting.
LOG_SLACK = 2


def _slack(file: str) -> int:
    return LOG_SLACK if file.startswith("logs/") else 0


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower()).strip()


def _cites(cits: list[dict], file: str, line: int) -> bool:
    k = _slack(file)
    return any(c and c["file_path"] == file and c["line_start"] - k <= line <= c["line_end"] + k for c in cits)


def _finding_cits(rc: dict) -> list[dict]:
    return rc["citations"] + [s["citation"] for s in rc["symptoms"] if s.get("citation")]


def _finding_text(rc: dict) -> str:
    parts = [rc["title"], rc["mechanism"], rc["cause_node"], " ".join(rc["affected_nodes"])]
    parts += [c["quote"] + " " + c["manual_clause"] for c in rc["citations"]]
    return _norm(" ".join(parts))


def _terms_hit(text: str, groups: list[list[str]]) -> bool:
    return all(any(t in text for t in g) for g in groups)


def check_citation(c: dict, corpus: dict[str, list[str]]) -> dict:
    lines = corpus.get(c["file_path"])
    res = {"file_exists": lines is not None, "range_ok": False, "quote_checked": bool(c.get("quote")), "quote_ok": False}
    if lines is None:
        return res | {"valid": False}
    res["range_ok"] = 1 <= c["line_start"] <= c["line_end"] <= len(lines)
    if res["quote_checked"]:
        lo, hi = max(0, c["line_start"] - 1 - 2), min(len(lines), c["line_end"] + 2)
        window = _norm(" ".join(lines[lo:hi]))
        q = _norm(c["quote"]).strip(".\u2026 ")
        pieces = [p for p in re.split(r"\.\.\.|\u2026", q) if p.strip()]
        res["quote_ok"] = bool(pieces) and all(_norm(p)[:80] in window for p in pieces)
    res["valid"] = res["range_ok"] and (res["quote_ok"] or not res["quote_checked"])
    return res


def score(audit_result: dict, truth: dict, corpus: dict[str, list[str]]) -> dict:
    a = audit_result.get("audit")
    if not a:
        return {"label": audit_result.get("label"), "parsed": False}
    findings = a["root_causes"]
    faults = truth["faults"]

    pairs = []
    for fi, rc in enumerate(findings):
        cits = _finding_cits(rc)
        text = _finding_text(rc)
        for gi, f in enumerate(faults):
            hits = [e for e in f["evidence"] if _cites(cits, e["file"], e["line"])]
            cause_hit = any(e["role"] == "cause" for e in hits)
            text_ok = _terms_hit(text, f["terms"]) and f["cause_node"] in text
            matched = (cause_hit and len(hits) >= 2) or (text_ok and len(hits) >= 1)
            if matched:
                pairs.append((len(hits) + 2 * text_ok, fi, gi, hits, text_ok))
    pairs.sort(key=lambda p: (-p[0], p[1], p[2]))
    used_f: set[int] = set()
    used_g: set[int] = set()
    matches: dict[int, dict] = {}
    for _s, fi, gi, hits, text_ok in pairs:
        if fi in used_f or gi in used_g:
            continue
        used_f.add(fi)
        used_g.add(gi)
        f = faults[gi]
        roles = {e["role"] for e in hits}
        matches[gi] = {"fault": f["id"], "finding_rank": findings[fi]["rank"], "finding_title": findings[fi]["title"],
                       "evidence_cited": len(hits), "evidence_total": len(f["evidence"]),
                       "evidence_marks": [e["mark"] for e in hits], "clause_cited": "clause" in roles,
                       "cause_cited": "cause" in roles, "symptom_cited": "symptom" in roles, "text_match": text_ok}

    rh_out = []
    dismiss_text = [(_norm(d["title"] + " " + d["why_benign"] + " " + d["node"]), d["citations"]) for d in a["dismissed"]]
    for r in truth["red_herrings"]:
        # Citing the benign-behaviour clause is not a false positive; reporting the alarming line as a fault is.
        ev = [e for e in r["evidence"] if e["role"] == "evidence"]
        ev_all = r["evidence"]
        flagged = []
        for fi, rc in enumerate(findings):
            if fi in used_f:
                continue
            cits = _finding_cits(rc)
            if any(_cites(cits, e["file"], e["line"]) for e in ev) or (_terms_hit(_finding_text(rc), r["terms"]) and r["node"] in _finding_text(rc)):
                flagged.append(rc["rank"])
        dismissed = any(any(_cites(cits, e["file"], e["line"]) for e in ev_all) or (_terms_hit(t, r["terms"]) and r["node"] in t)
                        for t, cits in dismiss_text)
        rh_out.append({"id": r["id"], "title": r["title"], "reported_as_fault": bool(flagged), "finding_ranks": flagged,
                       "dismissed_with_reason": dismissed})

    checks = [check_citation(c, corpus) for c in all_citations(a) if c]
    n_valid = sum(c["valid"] for c in checks)
    q_checked = sum(c["quote_checked"] for c in checks)
    q_ok = sum(c["quote_ok"] for c in checks)

    # A fault counts as found only when the finding cites the originating change or condition line.
    # A finding that explains the chain but blames a later condition is "partial": not a false positive,
    # not a full find either.
    tp = sum(m["cause_cited"] for m in matches.values())
    partial = len(matches) - tp
    precision = len(matches) / len(findings) if findings else 0.0
    recall = tp / len(faults)
    ev_total = sum(len(f["evidence"]) for f in faults)
    ev_cited = sum(m["evidence_cited"] for m in matches.values())
    return {
        "label": audit_result.get("label"),
        "parsed": True,
        "parse_notes": audit_result.get("parse_notes", []),
        "findings": len(findings),
        "faults_found": tp,
        "faults_partial": partial,
        "faults_partial_ids": [m["fault"] for m in matches.values() if not m["cause_cited"]],
        "faults_total": len(faults),
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(2 * precision * recall / (precision + recall), 3) if tp else 0.0,  # noqa: E501
        "matches": [matches[g] for g in sorted(matches)],
        "missed": [f["id"] for gi, f in enumerate(faults) if gi not in matches],  # not even partially
        "unmatched_findings": [rc["rank"] for fi, rc in enumerate(findings) if fi not in used_f],
        "ground_truth_evidence_cited": ev_cited,
        "ground_truth_evidence_total": ev_total,
        "red_herrings": rh_out,
        "red_herring_false_positives": sum(r["reported_as_fault"] for r in rh_out),
        "red_herring_fp_rate": round(sum(r["reported_as_fault"] for r in rh_out) / len(rh_out), 3),
        "red_herrings_dismissed": sum(r["dismissed_with_reason"] for r in rh_out),
        "citations_total": len(checks),
        "citations_valid": n_valid,
        "citation_accuracy": round(n_valid / len(checks), 3) if checks else 0.0,
        "quotes_checked": q_checked,
        "quotes_matched": q_ok,
        "prompt_tokens": audit_result.get("prompt_tokens"),
        "cached_tokens": audit_result.get("cached_tokens"),
        "completion_tokens": audit_result.get("completion_tokens"),
        "ttft_s": audit_result.get("ttft_s"),
        "total_s": audit_result.get("total_s"),
        "cost_usd": audit_result.get("cost_usd"),
        "calls": len(audit_result.get("calls", [])),
    }


def load_corpus(bundle_dir: Path) -> dict[str, list[str]]:
    return {p.relative_to(bundle_dir).as_posix(): p.read_text(encoding="utf-8").rstrip("\n").split("\n")
            for p in sorted(bundle_dir.rglob("*")) if p.is_file()}


REPEAT_KEYS = ("faults_found", "faults_partial", "faults_partial_ids", "findings", "red_herring_false_positives",
               "red_herrings_dismissed", "citations_valid", "citations_total", "quotes_matched", "quotes_checked",
               "ground_truth_evidence_cited", "ground_truth_evidence_total", "prompt_tokens", "cached_tokens",
               "completion_tokens", "ttft_s", "total_s", "cost_usd")


def fault_status(sc: dict, fault_ids: list[str]) -> dict[str, str]:
    """found (originating change cited), partial (chain matched without it) or missed, per planted fault."""
    by_id = {m["fault"]: m for m in sc.get("matches", [])}
    return {f: ("found" if by_id[f]["cause_cited"] else "partial") if f in by_id else "missed" for f in fault_ids}


def utc_stamp(ts: str | None) -> str | None:
    """Any ISO timestamp with an offset, as UTC with a Z suffix."""
    if not ts:
        return ts
    from datetime import datetime, timezone

    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            d = datetime.strptime(ts, fmt)
        except ValueError:
            continue
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ts


def repeat_entry(name: str, sc: dict, fault_ids: list[str], started: str | None = None) -> dict:
    e = {"file": name, **{k: sc[k] for k in REPEAT_KEYS}, "fault_status": fault_status(sc, fault_ids),
         "red_herrings_flagged_ids": [r["id"] for r in sc["red_herrings"] if r["reported_as_fault"]]}
    if started:
        e["started"] = utc_stamp(started)
    return e


def aggregate(repeats: list[dict], fault_ids: list[str]) -> dict:
    n = len(repeats)
    per_fault = {f: {s: sum(r["fault_status"][f] == s for r in repeats) for s in ("found", "partial", "missed")} for f in fault_ids}
    ttft = [r["ttft_s"] for r in repeats]
    total = [r["total_s"] for r in repeats]
    return {
        "runs": n,
        "per_fault": per_fault,
        "found_total": sum(r["faults_found"] for r in repeats),
        "partial_total": sum(r["faults_partial"] for r in repeats),
        "fault_slots": n * len(fault_ids),
        "runs_all_found": sum(r["faults_found"] == len(fault_ids) for r in repeats),
        "red_herring_false_positives": sum(r["red_herring_false_positives"] for r in repeats),
        "red_herring_slots": n * 6,
        "citations_valid": sum(r["citations_valid"] for r in repeats),
        "citations_total": sum(r["citations_total"] for r in repeats),
        "ttft_s": {"min": min(ttft), "median": sorted(ttft)[n // 2], "max": max(ttft)},
        "total_s": {"min": min(total), "median": sorted(total)[n // 2], "max": max(total)},
        "cache_hit_runs": sum((r["cached_tokens"] or 0) > 0 for r in repeats),
        "cost_usd": round(sum(r["cost_usd"] for r in repeats), 5),
    }


def report_markdown(ev: dict) -> str:
    ps = ev.get("pack", {})
    L = ["# Faultline evaluation", ""]
    L.append(f"Bundle: {ps.get('files')} files, {ps.get('total_tokens', 0):,} tokens (o200k_base), seed {ev['seed']}, density {ev['density']}.")
    L.append("")
    tables = [("Retrieval baseline (no model, TF-IDF over ~512-token chunks)", ev["baseline"])]
    if ev.get("baseline_embed"):
        m = ev["baseline_embed"].get("model", {})
        tables.append((f"Retrieval baseline (dense embeddings, {m.get('model')} ONNX, same chunks)", ev["baseline_embed"]))
    for title, base in tables:
        L.append(f"## {title}")
        L.append("")
        L.append("| top-k | query | evidence lines retrieved | faults fully evidenced | root-cause line retrieved |")
        L.append("|---|---|---|---|---|")
        for r in base["runs"]:
            L.append(f"| {r['k']} | {r['mode'].replace('_', ' ')} | {r['evidence_found']}/{r['evidence_total']} | {r['fully_evidenced']}/5 | {r['cause_found']}/5 |")
        L.append("")
    names = {"savant_full": "Savant, whole bundle in one prompt", "savant_rag": "Savant fed only the TF-IDF RAG chunks",
             "savant_rag_embed": "Savant fed only the embedding RAG chunks (same token budget)"}
    for key, name in names.items():
        s = ev.get(key)
        if not s:
            continue
        L.append(f"## {name}")
        L.append("")
        if not s.get("parsed"):
            L.append("Answer could not be parsed.")
            continue
        L.append("| metric | value |")
        L.append("|---|---|")
        L.append(f"| faults found, originating change cited (recall) | {s['faults_found']}/{s['faults_total']} ({s['recall']:.0%}) |")
        L.append(f"| partial: chain right, originating change not cited | {s['faults_partial']} {' '.join(s['faults_partial_ids'])} |")
        L.append(f"| findings reported / share tied to a planted fault | {s['findings']} / {s['precision']:.0%} |")
        L.append(f"| red herrings reported as faults | {s['red_herring_false_positives']}/6 |")
        L.append(f"| red herrings dismissed with a reason | {s['red_herrings_dismissed']}/6 |")
        L.append(f"| ground-truth evidence lines cited | {s['ground_truth_evidence_cited']}/{s['ground_truth_evidence_total']} |")
        L.append(f"| citations that resolve to real lines | {s['citations_valid']}/{s['citations_total']} ({s['citation_accuracy']:.0%}) |")
        L.append(f"| quotes found at the cited lines | {s['quotes_matched']}/{s['quotes_checked']} |")
        L.append(f"| prompt / cached / output tokens | {s['prompt_tokens']:,} / {s['cached_tokens']:,} / {s['completion_tokens']:,} |")
        L.append(f"| time to first token / total | {s['ttft_s']} s / {s['total_s']} s |")
        L.append(f"| cost at list price | \x24{s['cost_usd']:.4f} |")
        L.append("")
        if s["matches"]:
            L.append("| fault | finding | evidence cited | clause | cause | symptom |")
            L.append("|---|---|---|---|---|---|")
            for m in s["matches"]:
                L.append(f"| {m['fault']} | #{m['finding_rank']} {m['finding_title']} | {m['evidence_cited']}/{m['evidence_total']} | "
                         f"{'yes' if m['clause_cited'] else 'no'} | {'yes' if m['cause_cited'] else 'no'} | {'yes' if m['symptom_cited'] else 'no'} |")
            L.append("")
        if s["missed"]:
            L.append(f"Missed: {', '.join(s['missed'])}.")
            L.append("")
    if ev.get("repeat_runs"):
        L.append("## Repeated full-context runs (same bundle, same prompt)")
        reps = ev["repeat_runs"]
        fids = list(reps[0]["fault_status"]) if reps and "fault_status" in reps[0] else []
        if fids:
            L.append("")
            L.append("| file | started (UTC) | " + " | ".join(fids) + " | red herrings flagged |")
            L.append("|---|---|" + "---|" * len(fids) + "---|")
            for r in reps:
                L.append(f"| {r['file']} | {r.get('started', '-')} | " + " | ".join(r["fault_status"][f] for f in fids)
                         + f" | {', '.join(r['red_herrings_flagged_ids']) or 'none'} |")
        agg = ev.get("repeat_aggregate")
        if agg:
            L.append("")
            L.append(f"Aggregate over {agg['runs']} runs: {agg['found_total']}/{agg['fault_slots']} fault finds, "
                     f"{agg['partial_total']} partial, {agg['runs_all_found']} of {agg['runs']} runs found all five; "
                     f"red herrings reported as faults {agg['red_herring_false_positives']}/{agg['red_herring_slots']}; "
                     f"citations resolving {agg['citations_valid']}/{agg['citations_total']}; first token "
                     f"{agg['ttft_s']['min']} to {agg['ttft_s']['max']} s (median {agg['ttft_s']['median']}); total "
                     f"{agg['total_s']['min']} to {agg['total_s']['max']} s; {agg['cache_hit_runs']} of {agg['runs']} runs hit the prompt cache; "
                     f"cost \x24{agg['cost_usd']:.4f} for all runs.")
            L.append("")
            L.append("| fault | found | partial | missed |")
            L.append("|---|---|---|---|")
            for f, c in agg["per_fault"].items():
                L.append(f"| {f} | {c['found']}/{agg['runs']} | {c['partial']}/{agg['runs']} | {c['missed']}/{agg['runs']} |")
        L.append("")
        L.append("| file | found | partial | findings | red herrings flagged | citations resolve | evidence cited | prompt / cached / output | first token / total | cost |")
        L.append("|---|---|---|---|---|---|---|---|---|---|")
        for r in ev["repeat_runs"]:
            L.append(f"| {r['file']} | {r['faults_found']}/5 | {r['faults_partial']} {' '.join(r['faults_partial_ids'])} | {r['findings']} | "
                     f"{r['red_herring_false_positives']}/6 | {r['citations_valid']}/{r['citations_total']} | "
                     f"{r['ground_truth_evidence_cited']}/{r['ground_truth_evidence_total']} | {r['prompt_tokens']:,} / {r['cached_tokens']:,} / "
                     f"{r['completion_tokens']:,} | {r['ttft_s']} s / {r['total_s']} s | \x24{r['cost_usd']:.4f} |")
        L.append("")
    return "\n".join(L) + "\n"


def save(run_dir: Path, ev: dict) -> None:
    (run_dir / "eval.json").write_text(json.dumps(ev, indent=1) + "\n", encoding="utf-8")
    (run_dir / "report.md").write_text(report_markdown(ev), encoding="utf-8")
