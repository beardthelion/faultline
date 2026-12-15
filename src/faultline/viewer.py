"""Single-file HTML report: scoreboard, fault graph, causal timeline and citations beside the cited lines."""

from __future__ import annotations

import html
import json
import math
from datetime import datetime
from pathlib import Path

from .corpus_gen import NODES, PSUS

CAT_COLORS = {"power": "#d9480f", "config_drift": "#1971c2", "race": "#7048e8", "thermal": "#c2255c",
              "hardware_mapping": "#2b8a3e", "other": "#495057"}
E = html.escape
_LINKS = False


def _corpus_href(path: str, line: int) -> str:
    from urllib.parse import quote
    return f"/corpus?path={quote(path)}&line={line}#L{line}"


def _hours(stamp: str, t0: datetime) -> float | None:
    try:
        t = datetime.fromisoformat(stamp.strip().replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=t0.tzinfo)
    return (t - t0).total_seconds() / 3600


def _graph(findings: list[dict], matched: dict[int, str]) -> str:
    names = list(NODES) + list(PSUS)
    W, Hh, cx, cy = 520, 400, 260, 200
    pos = {}
    for i, n in enumerate(NODES):
        a = 2 * math.pi * i / len(NODES) - math.pi / 2
        pos[n] = (cx + 170 * math.cos(a), cy + 160 * math.sin(a))
    for i, p in enumerate(PSUS):
        a = 2 * math.pi * i / len(PSUS) - math.pi / 2
        pos[p] = (cx + 62 * math.cos(a), cy + 58 * math.sin(a))
    out = [f'<svg viewBox="0 0 {W} {Hh}" class="graph" role="img" aria-label="fault graph">',
           '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
           '<path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>']
    for p, feeds in PSUS.items():
        for n in feeds:
            (x1, y1), (x2, y2) = pos[p], pos[n]
            out.append(f'<line x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2:.0f}" y2="{y2:.0f}" stroke="#dee2e6" stroke-width="1"/>')
    for i, rc in enumerate(findings):
        col = CAT_COLORS.get(rc["category"], "#495057")
        src = rc["cause_node"] if rc["cause_node"] in pos else None
        for dst in rc["affected_nodes"]:
            if not src or dst not in pos:
                continue
            (x1, y1), (x2, y2) = pos[src], pos[dst]
            dash = "" if i in matched else ' stroke-dasharray="5 4"'
            if src == dst:
                out.append(f'<circle cx="{x1:.0f}" cy="{y1 - 26:.0f}" r="12" fill="none" stroke="{col}" stroke-width="2.5"{dash}/>')
                continue
            mx, my = (x1 + x2) / 2 + (y2 - y1) * 0.15, (y1 + y2) / 2 - (x2 - x1) * 0.15
            out.append(f'<path d="M{x1:.0f},{y1:.0f} Q{mx:.0f},{my:.0f} {x2:.0f},{y2:.0f}" fill="none" stroke="{col}" stroke-width="2.5"{dash} marker-end="url(#arr)"/>')
            out.append(f'<text x="{mx:.0f}" y="{my:.0f}" class="elabel" fill="{col}">#{rc["rank"]}</text>')
    for n in names:
        x, y = pos[n]
        is_psu = n.startswith("psu")
        role = "PS-1200 channel " + n[-1].upper() if is_psu else NODES[n]["role"]
        out.append(f'<g><title>{E(n)}: {E(role)}</title><circle cx="{x:.0f}" cy="{y:.0f}" r="{16 if is_psu else 21}" '
                   f'fill="{"#f1f3f5" if is_psu else "#fff"}" stroke="#343a40" stroke-width="1.2"/>'
                   f'<text x="{x:.0f}" y="{y + 4:.0f}" class="nlabel">{E(n.replace("node-", "n").replace("psu-", "PSU "))}</text></g>')
    out.append("</svg>")
    return "".join(out)


def _timeline(findings: list[dict], matched: dict[int, str], t0: datetime, events: list[dict]) -> str:
    rows = len(findings)
    W, left, right = 900, 150, 20
    Hh = 40 + 34 * rows
    span = W - left - right
    X = lambda h: left + span * max(0.0, min(72.0, h)) / 72
    out = [f'<svg viewBox="0 0 {W} {Hh}" class="timeline" role="img" aria-label="causal timeline">']
    for h in range(0, 73, 12):
        out.append(f'<line x1="{X(h):.0f}" y1="22" x2="{X(h):.0f}" y2="{Hh - 6}" stroke="#e9ecef"/>'
                   f'<text x="{X(h):.0f}" y="15" class="tick">T+{h}h</text>')
    for i, rc in enumerate(findings):
        y = 40 + 34 * i
        col = CAT_COLORS.get(rc["category"], "#495057")
        tag = f" [{matched[i]}]" if i in matched else ""
        out.append(f'<text x="6" y="{y + 4}" class="rlabel">#{rc["rank"]} {E(rc["cause_node"])}{E(tag)}</text>')
        pts = []
        for c in rc["citations"] + [s["citation"] for s in rc["symptoms"] if s.get("citation")]:
            h = _hours(c.get("timestamp", ""), t0)
            if h is not None and 0 <= h <= 72:
                pts.append((h, c.get("role") or "symptom", c))
        for s in rc["symptoms"]:
            h = _hours(s["timestamp"], t0)
            if h is not None and 0 <= h <= 72:
                pts.append((h, "symptom", s))
        for ev in events:
            if ev.get("root_cause_rank") == rc["rank"]:
                h = _hours(ev["timestamp"], t0)
                if h is not None and 0 <= h <= 72:
                    pts.append((h, {"change": "cause", "symptom": "symptom"}.get(ev["kind"], "link"), ev))
        ch, sh = _hours(rc["cause_time"], t0), _hours(rc["first_symptom_time"], t0)
        if ch is not None:
            pts.append((ch, "cause", None))
        if sh is not None:
            pts.append((sh, "symptom", None))
        if ch is not None and sh is not None:
            out.append(f'<line x1="{X(ch):.0f}" y1="{y}" x2="{X(sh):.0f}" y2="{y}" stroke="{col}" stroke-width="3" opacity="0.35"/>')
        seen = set()
        for h, role, _c in sorted(pts, key=lambda p: p[0]):
            key = (round(h, 1), role)
            if key in seen:
                continue
            seen.add(key)
            x = X(h)
            label = f"T+{h:.1f}h {role}" + (f": {_c.get('event') or _c.get('description') or ''}" if isinstance(_c, dict) else "")
            if role == "cause":
                out.append(f'<circle cx="{x:.1f}" cy="{y}" r="7" fill="{col}"><title>{E(label)}</title></circle>')
            elif role == "symptom":
                out.append(f'<path d="M{x - 7:.1f},{y + 6} L{x + 7:.1f},{y + 6} L{x:.1f},{y - 7} z" fill="#fff" stroke="{col}" stroke-width="2"><title>{E(label)}</title></path>')
            else:
                out.append(f'<rect x="{x - 5:.1f}" y="{y - 5}" width="10" height="10" transform="rotate(45 {x:.1f} {y})" fill="{col}" opacity="0.6"><title>{E(label)}</title></rect>')
    out.append("</svg>")
    return "".join(out)


def _cite_rows(cits: list[dict], corpus: dict[str, list[str]], checks) -> str:
    rows = []
    for c in cits:
        lines = corpus.get(c["file_path"])
        chk = checks(c)
        badge = '<span class="ok">resolves</span>' if chk["valid"] else '<span class="bad">does not resolve</span>'
        if lines:
            lo, hi = max(1, c["line_start"] - 1), min(len(lines), c["line_end"] + 1, c["line_start"] + 6)
            def num(n: int) -> str:
                return f'<a href="{_corpus_href(c["file_path"], n)}" target="_blank">{n:>6}</a>' if _LINKS else f"{n:>6}"
            snippet = "\n".join(
                f'<span class="{"hit" if c["line_start"] <= n <= c["line_end"] else "ctx"}">{num(n)}| {E(lines[n - 1][:400])}</span>'
                for n in range(lo, hi + 1))
        else:
            snippet = "<em>file not in bundle</em>"
        clause = f'<div class="clause">{E(c["manual_clause"])}</div>' if c["manual_clause"] else ""
        ref = f'{E(c["file_path"])}:{c["line_start"]}'
        if _LINKS and lines:
            ref = f'<a href="{_corpus_href(c["file_path"], c["line_start"])}" target="_blank">{ref}</a>'
        rows.append(f'<tr><td class="ref"><div><b>{E(c["role"] or "cite")}</b> {badge}</div><code>{ref}'
                    f'{"-" + str(c["line_end"]) if c["line_end"] != c["line_start"] else ""}</code>{clause}'
                    f'<div class="quote">{E(c["quote"])}</div></td><td><pre>{snippet}</pre></td></tr>')
    return '<table class="cites"><tr><th>Savant cites</th><th>Corpus at that line</th></tr>' + "".join(rows) + "</table>"


def _badge(i: int, matched: dict[int, str], s: dict) -> str:
    if i not in matched:
        return " <span class=bad>no planted match</span>"
    if matched[i] in s.get("faults_partial_ids", []):
        return f" <span class=part>{matched[i]} partial: originating change not cited</span>"
    return f" <span class=ok>{matched[i]}</span>"


def _compare(ev: dict) -> str:
    """One bar per approach: how many of the five planted faults it could answer."""
    rows: list[tuple[str, int, int, str, bool]] = []
    for label, base in (("TF-IDF", ev["baseline"]), ("Embedding", ev.get("baseline_embed") or {"runs": []})):
        for r in base["runs"]:
            if r["mode"] == "per_fault_query":
                rows.append((f"{label} retrieval, top {r['k']} chunks per question", r["fully_evidenced"], 0,
                             f"{r['evidence_found']}/{r['evidence_total']} evidence lines retrieved; root-cause line in {r['cause_found']}/5", False))
    for key, name, win in (("savant_rag", "Savant on the TF-IDF chunks", False), ("savant_rag_embed", "Savant on the embedding chunks", False),
                           ("savant_full", "Savant on the whole bundle", True)):
        x = ev.get(key) or {}
        if x.get("parsed"):
            part = f", {x['faults_partial']} partial ({' '.join(x['faults_partial_ids'])})" if x["faults_partial"] else ""
            rows.append((f"{name} ({x['prompt_tokens']:,} tokens)", x["faults_found"], x["faults_partial"],
                         f"{x['findings']} findings{part}; {x['ground_truth_evidence_cited']}/{x['ground_truth_evidence_total']} evidence lines cited", win))
    bars = "".join(
        f'<div class="bar"><div class="blab">{E(name)}</div><div class="btrack">'
        f'<div class="bfill{" win" if win else ""}" style="width:{max(2, 20 * n)}%"></div>'
        + (f'<div class="bpart" style="left:{20 * n}%;width:{20 * p}%"></div>' if p else "")
        + f'<span class="bnum">{n}/5{f" + {p} partial" if p else ""}</span></div><div class="bsub">{E(sub)}</div></div>'
        for name, n, p, sub, win in rows)
    return ('<section><h2>Same five faults, every approach</h2><p class="hint">Retrieval rows: faults whose cause, linking, clause and '
            'symptom lines all came back in the top chunks. Savant rows: faults the scorer matched against the hidden ground truth '
            'with the originating change cited; partial means the chain and clause were right but the originating change was not cited.</p>'
            + bars + "</section>")


def _repeats(ev: dict) -> str:
    reps = ev.get("repeat_runs") or []
    if not reps:
        return ""
    rows = "".join(
        f"<tr><td>{E(r['file'])}</td><td>{r['faults_found']}/5</td><td>{r['faults_partial']} {E(' '.join(r['faults_partial_ids']))}</td>"
        f"<td>{r['red_herring_false_positives']}/6</td><td>{r['citations_valid']}/{r['citations_total']}</td>"
        f"<td>{r['prompt_tokens']:,} / {r['cached_tokens']:,}</td><td>{r['ttft_s']} s / {r['total_s']} s</td><td>\x24{r['cost_usd']:.3f}</td></tr>" for r in reps)
    agg = ev.get("repeat_aggregate")
    summary = ""
    if agg:
        per = ", ".join(f"{f} {c['found']}/{agg['runs']}" + (f" (+{c['partial']} partial)" if c["partial"] else "") for f, c in agg["per_fault"].items())
        summary = (f"<p>{agg['found_total']} of {agg['fault_slots']} fault finds over {agg['runs']} runs ({per}); "
                   f"{agg['red_herring_false_positives']} of {agg['red_herring_slots']} red herrings reported as faults; "
                   f"{agg['citations_valid']} of {agg['citations_total']} citations resolve; {agg['cache_hit_runs']} of {agg['runs']} runs hit the prompt cache.</p>")
    return ('<section><h2>Repeated runs</h2><p class="hint">Same bundle, same prompt. Cached tokens show which calls hit SubQ\'s prompt cache.</p>'
            + summary + '<table class="base"><tr><th>Run</th><th>Found</th><th>Partial</th><th>Red herrings flagged</th><th>Citations resolve</th>'
            '<th>Prompt / cached tokens</th><th>First token / total</th><th>Cost</th></tr>' + rows + "</table></section>")


def _t0(truth: dict | None, run_dir: Path) -> datetime:
    """Time zero: the ground truth's when there is one, else the earliest timestamp in the packed bundle."""
    if truth:
        return datetime.fromisoformat(truth["t0"].replace("Z", "+00:00"))
    stamps = []
    stats = run_dir / "pack_stats.json"
    if stats.exists():
        stamps = [e["first_ts"] for e in json.loads(stats.read_text())["entries"] if e.get("first_ts")]
    try:
        return datetime.fromisoformat(min(stamps).replace("Z", "+00:00"))
    except ValueError:
        return datetime.fromisoformat("2026-11-02T00:00:00+00:00")


def render(run_dir: Path, corpus_links: bool = False) -> Path:
    out = run_dir / "report.html"
    out.write_text(render_html(run_dir, corpus_links), encoding="utf-8")
    return out


def render_html(run_dir: Path, corpus_links: bool = False) -> str:
    """corpus_links: make every citation and cited line a link to /corpus (only meaningful under faultline ui)."""
    from .evaluate import check_citation, load_corpus

    global _LINKS
    _LINKS = corpus_links
    evp = run_dir / "eval.json"
    tp = run_dir / "truth" / "ground_truth.json"
    truth = json.loads(tp.read_text()) if tp.exists() else None
    if evp.exists():
        ev = json.loads(evp.read_text())
    else:
        stats = json.loads((run_dir / "pack_stats.json").read_text()) if (run_dir / "pack_stats.json").exists() else {}
        ev = {"seed": "-", "density": "-", "pack": {k: stats.get(k) for k in ("files", "total_tokens")}, "baseline": {"runs": []}}
    corpus = load_corpus(run_dir / "bundle") if (run_dir / "bundle").is_dir() else {}
    t0 = _t0(truth, run_dir)
    audit_path = run_dir / "audit.json"
    result = json.loads(audit_path.read_text()) if audit_path.exists() else None
    a = (result or {}).get("audit")
    s = ev.get("savant_full") or {}
    rag = ev.get("savant_rag") or {}
    base = next((r for r in ev["baseline"]["runs"] if r["k"] == 4 and r["mode"] == "per_fault_query"), None)
    base20 = next((r for r in ev["baseline"]["runs"] if r["k"] == 20 and r["mode"] == "per_fault_query"), None)
    pack = ev.get("pack", {})

    matched: dict[int, str] = {}
    if a and s.get("parsed"):
        rank_to_idx = {rc["rank"]: i for i, rc in enumerate(a["root_causes"])}
        for m in s["matches"]:
            if m["finding_rank"] in rank_to_idx:
                matched[rank_to_idx[m["finding_rank"]]] = m["fault"]

    def card(label: str, value: str, sub: str, cls: str = "") -> str:
        return f'<div class="card {cls}"><div class="lab">{E(label)}</div><div class="val">{value}</div><div class="sub">{sub}</div></div>'

    cards = [card("Bundle", f"{pack.get('total_tokens', 0) / 1e6:.2f}M", f"tokens (o200k), {pack.get('files', 0)} files, one prompt")]
    if s.get("parsed"):
        part = f", {s['faults_partial']} partial ({' '.join(s['faults_partial_ids'])})" if s.get("faults_partial") else ""
        cards.append(card("Savant, whole bundle", f"{s['faults_found']}/{s['faults_total']}",
                          f"root causes traced to the originating change{part}; {s['red_herring_false_positives']} red herrings flagged", "good"))
        cards.append(card("Citations", f"{s['citations_valid']}/{s['citations_total']}", "resolve to the quoted corpus line"))
        cards.append(card("Cost and time", f"\x24{s['cost_usd']:.3f}", f"{s['total_s']} s, {s['prompt_tokens']:,} prompt tokens, {s['cached_tokens']:,} cached"))
    if rag.get("parsed"):
        cards.append(card("Savant on RAG chunks", f"{rag['faults_found']}/{rag['faults_total']}", f"faults found from {rag['prompt_tokens']:,} tokens of retrieved chunks", "warn"))
    if base:
        cards.append(card("TF-IDF top-4", f"{base['fully_evidenced']}/5", f"faults with all evidence retrieved, {base['evidence_found']}/{base['evidence_total']} lines", "warn"))

    what = f"Synthetic 10-node edge fleet, 72 h, seed {ev['seed']}." if truth else "Your bundle; no ground truth, so nothing is scored."
    body = [f'<header><h1>Faultline incident report</h1><p>{E(what)} '
            f'Model {E((result or {}).get("model", "not run"))}. Generated from <code>{E(run_dir.name)}</code>.</p></header>',
            '<section class="cards">' + "".join(cards) + "</section>", _compare(ev) if ev["baseline"]["runs"] else "", _repeats(ev)]
    if a:
        body.append(f'<section><h2>Summary</h2><p>{E(a["summary"])}</p></section>')
        body.append('<section class="two"><div><h2>Fault graph</h2><p class="hint">Arrows run from cause node to affected node, '
                    'coloured by category. Grey lines are PSU feeds. Dashed = not matched to a planted fault.</p>'
                    + _graph(a["root_causes"], matched) + '</div><div><h2>Root causes</h2><ol class="rclist">'
                    + "".join(f'<li><span class="dot" style="background:{CAT_COLORS.get(rc["category"], "#495057")}"></span>'
                              f'<b>{E(rc["title"])}</b> <span class="tag">{E(rc["category"])}</span>'
                              f'{_badge(i, matched, s)}</li>'
                              for i, rc in enumerate(a["root_causes"])) + "</ol></div></section>")
        body.append('<section><h2>Causal timeline</h2><p class="hint">Filled circle = originating change or condition, diamond = linking '
                    'evidence, open triangle = symptom. Hover for times.</p>' + _timeline(a["root_causes"], matched, t0, a["timeline"]) + "</section>")
        for i, rc in enumerate(a["root_causes"]):
            col = CAT_COLORS.get(rc["category"], "#495057")
            rem = "".join(f"<li>{E(r)}</li>" for r in rc["remediation"])
            cits = rc["citations"] + [x["citation"] for x in rc["symptoms"] if x.get("citation")]
            body.append(f'<section class="finding" style="border-left-color:{col}"><h3>#{rc["rank"]} {E(rc["title"])} '
                        f'{_badge(i, matched, s)}</h3>'
                        f'<p class="meta">{E(rc["cause_node"])} at {E(rc["cause_time"])} &rarr; {E(", ".join(rc["affected_nodes"]))} from {E(rc["first_symptom_time"])}</p>'
                        f'<p>{E(rc["mechanism"])}</p><details open><summary>Citations ({len(cits)})</summary>'
                        + _cite_rows(cits, corpus, lambda c: check_citation(c, corpus)) + "</details>"
                        + (f"<h4>Remediation</h4><ol>{rem}</ol>" if rem else "") + "</section>")
        rh = {r["id"]: r for r in s.get("red_herrings", [])}
        body.append("<section><h2>Dismissed as benign</h2>")
        for d in a["dismissed"]:
            body.append(f'<div class="dismiss"><b>{E(d["title"])}</b> ({E(d["node"])}): {E(d["why_benign"])}'
                        + _cite_rows(d["citations"], corpus, lambda c: check_citation(c, corpus)) + "</div>")
        if rh:
            body.append('<p class="hint">Planted red herrings: ' + ", ".join(
                f'{E(k)} {"dismissed" if v["dismissed_with_reason"] else "not mentioned"}{" but reported as a fault" if v["reported_as_fault"] else ""}'
                for k, v in rh.items()) + ".</p>")
        body.append("</section>")
    else:
        body.append('<section><h2>No Savant audit yet</h2><p>This run was a dry run. Set SUBQ_API_KEY and run <code>faultline audit RUN</code>.</p></section>')

    if base:
        rows = "".join(f'<tr><td>{f["id"]}</td><td>{E(f["query"])}</td><td>{f["evidence_found"]}/{f["evidence_total"]}</td>'
                       f'<td>{"yes" if f["cause_found"] else "no"}</td><td>{"yes" if f["clause_found"] else "no"}</td></tr>' for f in base["faults"])
        extra = f' At top-20: {base20["evidence_found"]}/{base20["evidence_total"]} lines, {base20["fully_evidenced"]}/5 faults fully evidenced.' if base20 else ""
        body.append('<section><h2>Retrieval baseline</h2><p class="hint">TF-IDF over ~512-token chunks, top 4 per operator symptom question. '
                    f'This is what a chunked RAG pipeline hands a small-context model.{extra}</p>'
                    '<table class="base"><tr><th>Fault</th><th>Operator question</th><th>Evidence lines</th><th>Root cause line</th><th>Datasheet clause</th></tr>'
                    + rows + "</table></section>")
    if truth:
        body.append('<section><details><summary>Planted ground truth (spoilers)</summary><ul>' + "".join(
            f'<li><b>{f["id"]}</b> ({f["difficulty"]}, {f["cause_tplus"]} to {f["symptom_tplus"]}): {E(f["title"])}</li>' for f in truth["faults"])
            + "".join(f'<li><b>{r["id"]}</b> red herring: {E(r["title"])}</li>' for r in truth["red_herrings"]) + "</ul></details></section>")

    css = """
body{font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;margin:0;background:#f8f9fa;color:#212529}
header,section{max-width:1180px;margin:0 auto;padding:10px 24px}
h1{margin:18px 0 4px;font-size:26px}h2{font-size:18px;margin:18px 0 6px}h3{font-size:16px;margin:4px 0}
.cards{display:flex;flex-wrap:wrap;gap:10px}.card{background:#fff;border:1px solid #dee2e6;border-radius:8px;padding:10px 14px;min-width:150px;flex:1}
.card .lab{font-size:12px;color:#868e96;text-transform:uppercase;letter-spacing:.04em}.card .val{font-size:28px;font-weight:700}
.card .sub{font-size:12px;color:#495057}.card.good .val{color:#2b8a3e}.card.warn .val{color:#c92a2a}
.two{display:grid;grid-template-columns:1fr 1fr;gap:18px}.graph{width:100%;background:#fff;border:1px solid #dee2e6;border-radius:8px}
.timeline{width:100%;background:#fff;border:1px solid #dee2e6;border-radius:8px}
.nlabel{font-size:11px;text-anchor:middle;font-weight:600}.elabel{font-size:11px;font-weight:700}.tick{font-size:11px;text-anchor:middle;fill:#868e96}
.rlabel{font-size:12px;font-weight:600}.hint{color:#868e96;font-size:12px}
.rclist li{margin:4px 0}.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px}
.tag{font-size:11px;background:#e9ecef;border-radius:4px;padding:1px 5px}
.ok{font-size:11px;background:#d3f9d8;color:#2b8a3e;border-radius:4px;padding:1px 6px;font-weight:600}
.part{font-size:11px;background:#fff3bf;color:#e67700;border-radius:4px;padding:1px 6px;font-weight:600}
.bad{font-size:11px;background:#ffe3e3;color:#c92a2a;border-radius:4px;padding:1px 6px;font-weight:600}
.finding{background:#fff;border:1px solid #dee2e6;border-left:6px solid;border-radius:8px;margin:12px auto}
.meta{color:#495057;font-size:13px}
table{border-collapse:collapse;width:100%;background:#fff}td,th{border:1px solid #e9ecef;padding:5px 7px;vertical-align:top;text-align:left}
.cites td.ref{width:34%}.cites pre{margin:0;font-size:12px;white-space:pre-wrap;word-break:break-all}
.hit{background:#fff3bf;display:block}.cites a{color:inherit}.ctx{color:#868e96;display:block}.clause{font-size:12px;color:#1971c2}.quote{font-size:12px;color:#495057;font-style:italic}
.dismiss{background:#fff;border:1px solid #dee2e6;border-radius:8px;padding:8px;margin:8px 0}
.bar{display:grid;grid-template-columns:330px 1fr;gap:2px 12px;margin:6px 0}.blab{font-weight:600}
.btrack{background:#e9ecef;border-radius:5px;height:22px;position:relative}.bfill{background:#fa5252;height:100%;border-radius:5px}
.bfill.win{background:#2b8a3e}.bpart{position:absolute;top:0;height:100%;background:#fcc419;border-radius:0 5px 5px 0}.bnum{position:absolute;left:8px;top:2px;font-weight:700;font-size:13px}.bsub{grid-column:2;font-size:12px;color:#868e96}
@media(max-width:900px){.two{grid-template-columns:1fr}}
"""
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Faultline report</title><style>{css}</style></head><body>{"".join(body)}</body></html>\n'
