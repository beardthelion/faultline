"""faultline gen | pack | baseline | audit | eval | view | demo"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import auditor, baseline, corpus_gen, evaluate, packer, viewer
from .embed import EmbedUnavailable
from .subq_client import SubqError

DEFAULT_DENSITY = 0.5


def _say(msg: str) -> None:
    print(msg, flush=True)


def density_for(target_tokens: int, seed: int) -> float:
    """Token count is linear in density, so two small builds give the density for a target size."""
    pts = []
    for d in (0.25, 0.75):
        docs, _ = corpus_gen.build(seed, d)
        _, st = packer.pack_texts([(x.path, "\n".join(x.lines) + "\n") for x in docs], max_tokens=10**9)
        pts.append((d, st.total_tokens))
    (d1, t1), (d2, t2) = pts
    slope = (t2 - t1) / (d2 - d1)
    return round(max(0.05, d1 + (target_tokens - t1) / slope), 4)


def cmd_gen(args) -> Path:
    out = Path(args.out)
    density = args.density
    if args.scale:
        target = corpus_gen_parse(args.scale)
        density = density_for(target, args.seed)
        _say(f"--scale {args.scale}: density {density} for about {target:,} tokens")
    t = time.perf_counter()
    docs, truth = corpus_gen.build(args.seed, density)
    bundle, tp = corpus_gen.write(out, docs, truth)
    _say(f"wrote {len(docs)} files to {bundle} and the ground truth to {tp} ({time.perf_counter() - t:.1f}s, seed {args.seed}, density {density})")
    return out


def corpus_gen_parse(value: str) -> int:
    v = value.strip().lower().replace(",", "").replace("_", "")
    mult = 1
    if v.endswith("m"):
        mult, v = 1_000_000, v[:-1]
    elif v.endswith("k"):
        mult, v = 1_000, v[:-1]
    return int(float(v) * mult)


def cmd_pack(args) -> tuple[str, packer.PackStats]:
    run = Path(args.run)
    t = time.perf_counter()
    payload, stats = packer.pack_dir(run / "bundle", max_tokens=args.max_tokens)
    packer.save(run, payload, stats)
    by_mod: dict[str, int] = {}
    for e in stats.entries:
        by_mod[e.modality] = by_mod.get(e.modality, 0) + e.tokens
    _say(f"packed {stats.files} files: {stats.total_tokens:,} tokens (o200k_base), budget {stats.max_tokens:,}, "
         f"{time.perf_counter() - t:.1f}s, sha256 {stats.sha256[:16]}")
    _say("  " + ", ".join(f"{k} {v:,}" for k, v in sorted(by_mod.items(), key=lambda x: -x[1])))
    return payload, stats


def _truth(run: Path) -> dict:
    return json.loads((run / "truth" / "ground_truth.json").read_text())


def cmd_baseline(args) -> dict:
    run = Path(args.run)
    files = packer.read_bundle(run / "bundle")
    t = time.perf_counter()
    kind = getattr(args, "retriever", "tfidf")
    res = baseline.run(files, _truth(run), retriever=kind, cache_dir=run / "embed_cache")
    name = "baseline.json" if kind == "tfidf" else f"baseline_{kind}.json"
    (run / name).write_text(json.dumps(res, indent=1) + "\n")
    label = "TF-IDF" if kind == "tfidf" else f"Embedding ({res['model']['model']})"
    _say(f"{label} baseline over {res['chunks']:,} chunks ({time.perf_counter() - t:.1f}s), wrote {run / name}:")
    for r in res["runs"]:
        _say(f"  top-{r['k']:<2} {r['mode']:<16} evidence lines {r['evidence_found']:>2}/{r['evidence_total']}, "
             f"faults fully evidenced {r['fully_evidenced']}/5, root-cause line retrieved {r['cause_found']}/5")
    return res


def cmd_audit(args) -> dict:
    run = Path(args.run)
    if not os.environ.get("SUBQ_API_KEY"):
        raise SubqError("SUBQ_API_KEY is not set (use 'faultline demo --dry-run' to run everything else without it)")
    if args.rag and args.retriever == "embed":
        files = packer.read_bundle(run / "bundle")
        tf_payload, tf_n = baseline.rag_context(files, _truth(run), k=args.k)
        budget = packer.count_tokens(tf_payload)
        payload, n = baseline.rag_context(files, _truth(run), retriever="embed", token_budget=budget, cache_dir=run / "embed_cache")
        _say(f"embedding RAG comparison: {n} chunks ({packer.count_tokens(payload):,} tokens), budget matched to TF-IDF top-{args.k} "
             f"({tf_n} chunks, {budget:,} tokens)")
        out, label = run / "audit_rag_embed.json", f"rag-embed-budget{budget}"
    elif args.rag:
        files = packer.read_bundle(run / "bundle")
        payload, n = baseline.rag_context(files, _truth(run), k=args.k)
        _say(f"RAG comparison: {n} retrieved chunks ({packer.count_tokens(payload):,} tokens) instead of the whole bundle")
        out, label = run / "audit_rag.json", f"rag-top{args.k}"
    else:
        payload, stats = packer.load(run)
        _say(f"sending {stats.total_tokens:,} tokens to Savant in one prompt")
        out, label = run / (args.out_name or "audit.json"), "full-context"
    res = auditor.run(payload, out, label=label)
    a = res["audit"]
    _say(f"  {len(a['root_causes']) if a else 0} root causes, {res['prompt_tokens']:,} prompt tokens ({res['cached_tokens']:,} cached), "
         f"{res['completion_tokens']:,} out, first token {res['ttft_s']}s, total {res['total_s']}s, \x24{res['cost_usd']:.4f}")
    if a:
        for rc in a["root_causes"]:
            _say(f"  #{rc['rank']} [{rc['category']}] {rc['title']}")
    _say(f"  wrote {out} and {out.with_suffix('.md')}")
    return res


def cmd_eval(args) -> dict:
    run = Path(args.run)
    truth = _truth(run)
    corpus = evaluate.load_corpus(run / "bundle")
    stats = json.loads((run / "pack_stats.json").read_text()) if (run / "pack_stats.json").exists() else {}
    if (run / "baseline.json").exists():
        base = json.loads((run / "baseline.json").read_text())
    else:
        args.retriever = "tfidf"
        base = cmd_baseline(args)
    ev = {"seed": truth["seed"], "density": truth["density"],
          "pack": {k: stats.get(k) for k in ("files", "total_tokens", "max_tokens", "sha256")}, "baseline": base}
    if (run / "baseline_embed.json").exists():
        ev["baseline_embed"] = json.loads((run / "baseline_embed.json").read_text())
    for key, name in (("savant_full", "audit.json"), ("savant_rag", "audit_rag.json"), ("savant_rag_embed", "audit_rag_embed.json")):
        p = run / name
        if p.exists():
            ev[key] = evaluate.score(json.loads(p.read_text()), truth, corpus)
    fault_ids = [f["id"] for f in truth["faults"]]
    repeats = []
    for p in sorted(run.glob("audit_run*.json")):
        res = json.loads(p.read_text())
        sc = evaluate.score(res, truth, corpus)
        if sc.get("parsed"):
            repeats.append(evaluate.repeat_entry(p.name, sc, fault_ids, res.get("started") or (res.get("calls") or [{}])[0].get("started")))
    if repeats:
        ev["repeat_runs"] = repeats
        ev["repeat_aggregate"] = evaluate.aggregate(repeats, fault_ids)
    evaluate.save(run, ev)
    for key in ("savant_full", "savant_rag"):
        s = ev.get(key)
        if s and s.get("parsed"):
            _say(f"{key}: {s['faults_found']}/5 faults found, {s['faults_partial']} partial, precision {s['precision']:.0%}, red herrings flagged {s['red_herring_false_positives']}/6, "
                 f"dismissed {s['red_herrings_dismissed']}/6, citations {s['citations_valid']}/{s['citations_total']} resolve, "
                 f"evidence {s['ground_truth_evidence_cited']}/{s['ground_truth_evidence_total']}, \x24{s['cost_usd']:.4f}, {s['total_s']}s")
    _say(f"wrote {run / 'eval.json'} and {run / 'report.md'}")
    return ev


def cmd_view(args) -> Path:
    out = viewer.render(Path(args.run))
    _say(f"report: {out.resolve()}")
    return out


def cmd_demo(args) -> None:
    args.run = args.out
    cmd_gen(args)
    cmd_pack(args)
    cmd_baseline(args)
    if args.live and not args.dry_run:
        cmd_audit(args)
        if not args.no_rag:
            args.rag = True
            cmd_audit(args)
    else:
        _say("dry run: no API call (add --live to send the bundle to Savant)")
    cmd_eval(args)
    cmd_view(args)


def cmd_ui(args) -> None:
    from . import ui

    run = Path(args.run)
    if args.demo or args.scale:
        dash = ui.Dashboard(run, args.port, args.max_tokens)
        dash.demo(args.scale, args.seed)
        while dash.job["state"] == "running":
            time.sleep(0.2)
        if dash.job["state"] == "error":
            raise packer.PackError(dash.job["error"])
        _say(f"demo bundle ready in {run / 'bundle'}")
    ui.serve(run, args.port, args.max_tokens)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="faultline", description="Long-context hardware fleet fault correlator for SubQ Savant.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def gen_opts(sp):
        sp.add_argument("--seed", type=int, default=7)
        sp.add_argument("--density", type=float, default=DEFAULT_DENSITY, help="noise density (default %(default)s, about 500k tokens)")
        sp.add_argument("--scale", help="target bundle size in tokens, e.g. 3M or 1.5M (overrides --density)")

    def pack_opts(sp):
        sp.add_argument("--max-tokens", type=int, default=packer.DEFAULT_MAX_TOKENS)

    sp = sub.add_parser("gen", help="generate a seeded incident bundle and its separate ground truth")
    sp.add_argument("--out", default="runs/default")
    gen_opts(sp)
    sp.set_defaults(fn=cmd_gen)
    sp = sub.add_parser("pack", help="pack RUN/bundle into one line-numbered prompt prefix")
    sp.add_argument("run")
    pack_opts(sp)
    sp.set_defaults(fn=cmd_pack)
    sp = sub.add_parser("baseline", help="score a chunk retrieval baseline (no API key)")
    sp.add_argument("run")
    sp.add_argument("--retriever", choices=baseline.RETRIEVERS, default="tfidf",
                    help="tfidf (default) or embed (needs the optional extra: pip install -e '.[embed]')")
    sp.set_defaults(fn=cmd_baseline)
    sp = sub.add_parser("audit", help="one live Savant call over the packed bundle")
    sp.add_argument("run")
    sp.add_argument("--rag", action="store_true", help="send only the TF-IDF chunks instead (small-context comparison)")
    sp.add_argument("--k", type=int, default=8, help="chunks per question for --rag")
    sp.add_argument("--retriever", choices=baseline.RETRIEVERS, default="tfidf",
                    help="with --rag: embed sends embedding-retrieved chunks at the TF-IDF top-k token budget")
    sp.add_argument("--out-name", help="write the full-context audit under another name (repeat runs)")
    sp.set_defaults(fn=cmd_audit)
    sp = sub.add_parser("eval", help="score audits and baseline against the ground truth")
    sp.add_argument("run")
    sp.set_defaults(fn=cmd_eval)
    sp = sub.add_parser("view", help="write RUN/report.html")
    sp.add_argument("run")
    sp.set_defaults(fn=cmd_view)
    sp = sub.add_parser("demo", help="gen, pack, baseline, (audit), eval, view")
    sp.add_argument("--out", default="runs/demo")
    gen_opts(sp)
    pack_opts(sp)
    sp.add_argument("--live", action="store_true", help="also run the Savant audits (needs SUBQ_API_KEY, costs money)")
    sp.add_argument("--dry-run", action="store_true", help="never call the API (the default unless --live)")
    sp.add_argument("--no-rag", action="store_true", help="skip the RAG-chunks comparison call")
    sp.add_argument("--k", type=int, default=8)
    sp.set_defaults(fn=cmd_demo, rag=False, out_name=None, retriever="tfidf")
    sp = sub.add_parser("ui", help="local dashboard on 127.0.0.1: build a bundle, audit it live, ask questions")
    sp.add_argument("--run", default="runs/ui", help="run directory the dashboard works in (default %(default)s)")
    sp.add_argument("--port", type=int, default=8787)
    sp.add_argument("--demo", action="store_true", help="generate the demo bundle into --run before serving")
    sp.add_argument("--scale", help="with --demo: target size such as 1M or 3M (implies --demo)")
    sp.add_argument("--seed", type=int, default=7)
    pack_opts(sp)
    sp.set_defaults(fn=cmd_ui)
    args = p.parse_args(argv)
    try:
        args.fn(args)
    except (packer.PackError, SubqError, FileNotFoundError, EmbedUnavailable) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
