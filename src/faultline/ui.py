"""faultline ui: a local dashboard on 127.0.0.1 for building, auditing and questioning one incident bundle.

Standard library HTTP server, no extra dependencies. Every request must carry a Host header naming this server
(127.0.0.1, localhost or [::1] on the bound port) and, when present, a matching http Origin; anything else gets 403.
That blocks DNS rebinding and cross-site requests. POST bodies must be JSON, which a cross-site form cannot send
without a preflight. The API key is read from the environment by the SubQ client and never leaves this process.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import threading
import time
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import auditor, baseline, corpus_gen, evaluate, packer, viewer
from .ui_page import PAGE

MAX_BODY = 64 * 1024 * 1024
MAX_FILE = 24 * 1024 * 1024
TOPS = {"logs", "config", "docs", "tickets"}
SAFE_SEG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ +-]{0,120}")
E = html.escape


# ------------------------------------------------------------------------------------------------
# Request guard: Host and Origin must name this server
# ------------------------------------------------------------------------------------------------

def request_is_local(host: str | None, origin: str | None, port: int) -> bool:
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
    if not host or host.lower() not in allowed:
        return False
    if origin is None:
        return True
    return origin.startswith("http://") and origin[len("http://"):].lower() in allowed


# ------------------------------------------------------------------------------------------------
# Upload paths
# ------------------------------------------------------------------------------------------------

def guess_top(name: str) -> str:
    low = name.lower()
    if any(k in low for k in ("ticket", "chg", "rma", "change_log", "changelog", "operator", "workaround", "incident_notes")):
        return "tickets"
    if low.endswith((".log", ".csv", ".jsonl", ".ndjson")) or "dmesg" in low or "syslog" in low:
        return "logs"
    if low.endswith((".yaml", ".yml", ".json", ".toml", ".conf", ".cfg", ".ini", ".dts")):
        return "config"
    return "docs"


def safe_rel(name: str, modality: str = "auto") -> str:
    """Maps an uploaded name to a path inside the bundle, or raises ValueError. Never returns '..' or absolute paths."""
    parts = [p for p in re.split(r"[\\/]+", name.strip()) if p not in ("", ".")]
    if not parts or len(parts) > 6:
        raise ValueError(f"unusable file name: {name!r}")
    for p in parts:
        if p == ".." or p.startswith(".") or not SAFE_SEG.fullmatch(p):
            raise ValueError(f"unsafe path segment {p!r} in {name!r}")
    if parts[0] not in TOPS:
        top = modality if modality in TOPS else guess_top(parts[-1])
        parts = [top, "uploads", *parts] if len(parts) == 1 else [top, *parts]
    if parts[-1].lower().startswith("ground_truth"):
        raise ValueError("ground truth files are never part of a bundle")
    return "/".join(parts)


def write_upload(bundle: Path, rel: str, text: str) -> Path:
    if "\x00" in text:
        raise ValueError(f"{rel}: binary files are not supported; upload text logs, configs and docs")
    if len(text.encode("utf-8")) > MAX_FILE:
        raise ValueError(f"{rel}: larger than {MAX_FILE // (1024 * 1024)} MB")
    if corpus_gen.TRUTH_SENTINEL in text:
        raise ValueError(f"{rel}: looks like a Faultline ground-truth file; refusing")
    root = bundle.resolve()
    target = bundle / rel
    probe = bundle
    for part in rel.split("/"):
        probe = probe / part
        if probe.is_symlink():
            raise ValueError(f"{rel}: path goes through a symlink")
    if not target.resolve().is_relative_to(root):
        raise ValueError(f"{rel}: escapes the bundle")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


# ------------------------------------------------------------------------------------------------
# Dashboard state and jobs
# ------------------------------------------------------------------------------------------------

class Dashboard:
    def __init__(self, run_dir: Path, port: int, max_tokens: int = packer.DEFAULT_MAX_TOKENS) -> None:
        self.run = run_dir
        self.port = port
        self.max_tokens = max_tokens
        self.lock = threading.Lock()
        self.job: dict | None = None
        self.pack_error: str | None = None
        self._retr: tuple[str, baseline.TfidfRetriever] | None = None
        (self.run / "bundle").mkdir(parents=True, exist_ok=True)

    # -- paths
    @property
    def bundle(self) -> Path:
        return self.run / "bundle"

    @property
    def truth_path(self) -> Path:
        return self.run / "truth" / "ground_truth.json"

    def _json(self, name: str) -> dict | None:
        p = self.run / name
        try:
            return json.loads(p.read_text()) if p.exists() else None
        except (json.JSONDecodeError, OSError):
            return None

    def stats(self) -> dict | None:
        return self._json("pack_stats.json")

    # -- bundle operations
    def repack(self) -> None:
        self.pack_error = None
        files = [p for p in self.bundle.rglob("*") if p.is_file()]
        if not files:
            for name in ("packed.txt", "pack_stats.json"):
                (self.run / name).unlink(missing_ok=True)
            return
        try:
            payload, stats = packer.pack_dir(self.bundle, max_tokens=self.max_tokens)
        except packer.PackError as exc:
            self.pack_error = str(exc)
            for name in ("packed.txt", "pack_stats.json"):
                (self.run / name).unlink(missing_ok=True)
            return
        packer.save(self.run, payload, stats)
        if self.truth_path.exists():
            files_txt = packer.read_bundle(self.bundle)
            (self.run / "baseline.json").write_text(json.dumps(baseline.run(files_txt, self._truth()), indent=1) + "\n")
            self._score()

    def _truth(self) -> dict:
        return json.loads(self.truth_path.read_text())

    def _clear_results(self) -> None:
        for name in ("audit.json", "audit.md", "audit_rag.json", "audit_rag.md", "eval.json", "report.md", "report.html", "baseline.json"):
            (self.run / name).unlink(missing_ok=True)
        shutil.rmtree(self.run / "asks", ignore_errors=True)

    def reset(self) -> None:
        shutil.rmtree(self.bundle, ignore_errors=True)
        shutil.rmtree(self.run / "truth", ignore_errors=True)
        for name in ("packed.txt", "pack_stats.json"):
            (self.run / name).unlink(missing_ok=True)
        self._clear_results()
        self.bundle.mkdir(parents=True, exist_ok=True)
        self.pack_error = None

    def remove(self, rel: str) -> None:
        rel = safe_rel(rel)
        target = self.bundle / rel
        if not target.resolve().is_relative_to(self.bundle.resolve()) or not target.is_file():
            raise ValueError(f"not in the bundle: {rel}")
        target.unlink()
        parent = target.parent
        while parent != self.bundle and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent
        self.repack()

    def upload(self, files: list[dict], modality: str) -> list[str]:
        written = []
        for f in files:
            if not isinstance(f, dict):
                raise ValueError("each file must be an object with name and text")
            rel = safe_rel(str(f.get("name") or ""), modality)
            write_upload(self.bundle, rel, str(f.get("text") or ""))
            written.append(rel)
        self.repack()
        return written

    def _score(self) -> None:
        if not self.truth_path.exists():
            return
        truth = self._truth()
        corpus = evaluate.load_corpus(self.bundle)
        stats = self.stats() or {}
        base = self._json("baseline.json") or baseline.run(packer.read_bundle(self.bundle), truth)
        ev = {"seed": truth["seed"], "density": truth["density"],
              "pack": {k: stats.get(k) for k in ("files", "total_tokens", "max_tokens", "sha256")}, "baseline": base}
        if self._json("baseline_embed.json"):
            ev["baseline_embed"] = self._json("baseline_embed.json")
        for key, name in (("savant_full", "audit.json"), ("savant_rag", "audit_rag.json"), ("savant_rag_embed", "audit_rag_embed.json")):
            res = self._json(name)
            if res and res.get("bundle_sha256") in (None, stats.get("sha256")):
                ev[key] = evaluate.score(res, truth, corpus)
        evaluate.save(self.run, ev)

    # -- jobs
    def start(self, kind: str, label: str, fn) -> dict:
        with self.lock:
            if self.job and self.job["state"] == "running":
                raise RuntimeError(f"busy: {self.job['label']}")
            job = {"id": int(time.time() * 1000), "kind": kind, "label": label, "state": "running", "started": time.time(),
                   "progress": {"phase": "starting"}, "error": None, "result": None}
            self.job = job

        def runner() -> None:
            try:
                job["result"] = fn(job)
                job["state"] = "done"
            except Exception as exc:  # surfaced to the page, never with the key: the client never puts it in messages
                job["state"] = "error"
                job["error"] = f"{exc.__class__.__name__}: {exc}"
                traceback.print_exc()
            job["finished"] = time.time()

        threading.Thread(target=runner, daemon=True).start()
        return self.job_view()

    def job_view(self) -> dict | None:
        j = self.job
        if not j:
            return None
        out = {k: v for k, v in j.items() if k != "result"}
        out["elapsed_s"] = round((j.get("finished") or time.time()) - j["started"], 1)
        if isinstance(j.get("result"), dict):
            out["result"] = j["result"]
        return out

    def demo(self, scale: str | None, seed: int) -> dict:
        def work(job: dict) -> dict:
            from .cli import corpus_gen_parse, density_for
            job["progress"] = {"phase": "generating"}
            density = 0.5
            if scale:
                target = corpus_gen_parse(scale)
                if not 50_000 <= target <= self.max_tokens:
                    raise ValueError(f"scale must be between 50k and {self.max_tokens:,} tokens")
                density = density_for(target, seed)
            docs, truth = corpus_gen.build(seed, density)
            self.reset()
            corpus_gen.write(self.run, docs, truth)
            job["progress"] = {"phase": "packing and scoring the retrieval baseline"}
            self.repack()
            st = self.stats() or {}
            return {"files": st.get("files"), "tokens": st.get("total_tokens"), "density": density}
        return self.start("demo", f"generate demo bundle{' at ' + scale if scale else ''}", work)

    def _payload(self) -> tuple[str, packer.PackStats]:
        if self.pack_error:
            raise packer.PackError(self.pack_error)
        return packer.load(self.run)

    def audit(self, rag: bool) -> dict:
        if not os.environ.get("SUBQ_API_KEY"):
            raise RuntimeError("SUBQ_API_KEY is not set in the environment that started faultline ui")
        if rag and not self.truth_path.exists():
            raise RuntimeError("the RAG comparison uses the demo's operator questions; use the question box for your own bundle")

        def work(job: dict) -> dict:
            payload, stats = self._payload()
            if rag:
                payload, n = baseline.rag_context(packer.read_bundle(self.bundle), self._truth())
                out, label = self.run / "audit_rag.json", "rag-top8"
            else:
                out, label = self.run / "audit.json", "full-context"
            job["progress"] = {"phase": "sending", "prompt_tokens_o200k": packer.count_tokens(payload) if rag else stats.total_tokens}

            def prog(p: dict) -> None:
                job["progress"] = {**job["progress"], **p}

            res = auditor.run(payload, out, label=label, progress=False, on_progress=prog, bundle_sha256=stats.sha256)
            self._score()
            a = res.get("audit") or {}
            return {k: res[k] for k in ("prompt_tokens", "cached_tokens", "completion_tokens", "cost_usd", "ttft_s", "total_s")} | {
                "root_causes": len(a.get("root_causes") or [])}
        return self.start("audit", "Savant on retrieved chunks only" if rag else "Savant audit of the whole bundle", work)

    def ask(self, question: str) -> dict:
        question = question.strip()
        if not question or len(question) > 2000:
            raise ValueError("ask a question of 1 to 2000 characters")
        if not os.environ.get("SUBQ_API_KEY"):
            raise RuntimeError("SUBQ_API_KEY is not set in the environment that started faultline ui")

        def work(job: dict) -> dict:
            payload, stats = self._payload()
            job["progress"] = {"phase": "sending", "prompt_tokens_o200k": stats.total_tokens}
            hits = self.search(question, 5)

            def prog(p: dict) -> None:
                job["progress"] = {**job["progress"], **p}

            res = auditor.ask(payload, question, on_progress=prog, bundle_sha256=stats.sha256)
            corpus = evaluate.load_corpus(self.bundle)
            for c in res["citations"]:
                c["valid"] = evaluate.check_citation(c, corpus)["valid"]
            res["keyword_baseline"] = hits
            d = self.run / "asks"
            d.mkdir(exist_ok=True)
            (d / f"{job['id']}.json").write_text(json.dumps(res, indent=1) + "\n")
            return {"ask": job["id"]}
        return self.start("ask", f"question: {question[:80]}", work)

    def search(self, query: str, k: int = 5) -> list[dict]:
        st = self.stats()
        if not st:
            return []
        if not self._retr or self._retr[0] != st["sha256"]:
            self._retr = (st["sha256"], baseline.TfidfRetriever(baseline.chunk_files(packer.read_bundle(self.bundle))))
        retr = self._retr[1]
        out = []
        for i in retr.search(query, k):
            c = retr.chunks[i]
            out.append({"path": c.path, "start": c.start, "end": c.end, "text": "\n".join(c.text.split("\n")[:14])})
        return out

    def asks(self) -> list[dict]:
        d = self.run / "asks"
        if not d.is_dir():
            return []
        return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"), reverse=True)[:5]]

    def state(self) -> dict:
        st = self.stats()
        files: list[dict] = []
        by_mod: dict[str, dict] = {}
        if st:
            for e in st["entries"]:
                files.append({k: e[k] for k in ("path", "modality", "node", "lines", "tokens")})
                m = by_mod.setdefault(e["modality"], {"files": 0, "tokens": 0})
                m["files"] += 1
                m["tokens"] += e["tokens"]
        else:
            for p in sorted(self.bundle.rglob("*")):
                if p.is_file():
                    rel = p.relative_to(self.bundle).as_posix()
                    files.append({"path": rel, "modality": packer.modality(rel), "node": packer.node_of(rel), "lines": None, "tokens": None})
        audits = {}
        for key, name in (("full", "audit.json"), ("rag", "audit_rag.json")):
            res = self._json(name)
            if res:
                audits[key] = {k: res.get(k) for k in ("prompt_tokens", "cached_tokens", "completion_tokens", "cost_usd", "ttft_s", "total_s")}
                audits[key]["root_causes"] = len((res.get("audit") or {}).get("root_causes") or [])
                audits[key]["stale"] = bool(st and res.get("bundle_sha256") and res["bundle_sha256"] != st["sha256"])
        ev = self._json("eval.json") or {}
        score = {}
        for key in ("savant_full", "savant_rag", "savant_rag_embed"):
            s = ev.get(key)
            if s and s.get("parsed"):
                score[key] = {k: s[k] for k in ("faults_found", "faults_partial", "findings", "red_herring_false_positives",
                                                "red_herrings_dismissed", "citations_valid", "citations_total")}
        def rows(b):
            return [{"k": r["k"], "fully_evidenced": r["fully_evidenced"], "evidence_found": r["evidence_found"],
                     "evidence_total": r["evidence_total"], "cause_found": r["cause_found"]}
                    for r in (b or {}).get("runs", []) if r["mode"] == "per_fault_query"]
        return {
            "run": str(self.run),
            "key_present": bool(os.environ.get("SUBQ_API_KEY")),
            "files": files,
            "by_modality": by_mod,
            "total_tokens": st["total_tokens"] if st else 0,
            "budget": self.max_tokens,
            "sha256": st["sha256"] if st else None,
            "pack_error": self.pack_error,
            "truth": self.truth_path.exists(),
            "audits": audits,
            "score": score,
            "baseline": rows(ev.get("baseline")),
            "baseline_embed": rows(ev.get("baseline_embed")),
            "embed_model": ((ev.get("baseline_embed") or {}).get("model") or {}).get("model"),
            "asks": self.asks(),
            "job": self.job_view(),
        }

    def corpus_page(self, rel: str, line: int, span: int = 120) -> str:
        rel = safe_rel(rel)
        target = self.bundle / rel
        if not target.resolve().is_relative_to(self.bundle.resolve()) or not target.is_file():
            raise ValueError("not in the bundle")
        lines = target.read_text(encoding="utf-8", errors="replace").rstrip("\n").split("\n")
        line = max(1, min(line, len(lines)))
        lo, hi = max(1, line - span), min(len(lines), line + span)
        rows = "".join(f'<div id="L{n}" class="{"hit" if n == line else ""}"><a href="#L{n}">{n:>7}</a>| {E(lines[n - 1])}</div>'
                       for n in range(lo, hi + 1))
        from urllib.parse import quote
        nav = []
        if lo > 1:
            nav.append(f'<a href="/corpus?path={quote(rel)}&line={max(1, lo - span)}#L{max(1, lo - span)}">earlier lines</a>')
        if hi < len(lines):
            nav.append(f'<a href="/corpus?path={quote(rel)}&line={min(len(lines), hi + span)}#L{min(len(lines), hi + span)}">later lines</a>')
        return (f'<!doctype html><html><head><meta charset="utf-8"><title>{E(rel)}:{line}</title><style>'
                "body{font:13px/1.45 ui-monospace,Menlo,monospace;margin:0;background:#fff;color:#212529}"
                "header{position:sticky;top:0;background:#f1f3f5;padding:8px 14px;border-bottom:1px solid #dee2e6;font-family:system-ui}"
                "main{padding:6px 0;white-space:pre-wrap;word-break:break-all}main div{scroll-margin-top:35vh}main div{padding:0 14px}main a{color:#adb5bd;text-decoration:none}"
                ".hit{background:#fff3bf}header a{margin-left:12px}</style></head><body>"
                f"<header><b>{E(rel)}</b> line {line} of {len(lines)}{''.join(nav)}</header><main>{rows}</main></body></html>")


# ------------------------------------------------------------------------------------------------
# HTTP
# ------------------------------------------------------------------------------------------------

def make_handler(dash: Dashboard):
    class Handler(BaseHTTPRequestHandler):
        server_version = "faultline"
        sys_version = ""

        def log_message(self, fmt, *args) -> None:  # quiet
            return

        def _guard(self) -> bool:
            if request_is_local(self.headers.get("Host"), self.headers.get("Origin"), dash.port):
                return True
            self._send(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return False

        def _send(self, status: int, body, ctype: str = "application/json") -> None:
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if ctype == "text/html":
                self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                 "script-src 'self' 'unsafe-inline'; frame-ancestors 'self'; img-src 'self' data:")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if not self._guard():
                return
            url = urlparse(self.path)
            q = parse_qs(url.query)
            try:
                if url.path == "/":
                    self._send(200, PAGE, "text/html")
                elif url.path == "/favicon.ico":
                    self.send_response(204)
                    self.end_headers()
                elif url.path == "/api/state":
                    self._send(200, dash.state())
                elif url.path == "/api/search":
                    self._send(200, {"hits": dash.search(q.get("q", [""])[0][:2000], max(1, min(20, int(q.get("k", ["5"])[0]))))})
                elif url.path == "/report":
                    if (dash.run / "audit.json").exists() or (dash.run / "eval.json").exists():
                        self._send(200, viewer.render_html(dash.run, corpus_links=True), "text/html")
                    else:
                        self._send(200, '<p style="font-family:system-ui;color:#868e96">No audit yet. Load a bundle and run an audit.</p>', "text/html")
                elif url.path == "/corpus":
                    self._send(200, dash.corpus_page(q.get("path", [""])[0], int(q.get("line", ["1"])[0])), "text/html")
                else:
                    self._send(404, {"error": "not found"})
            except (ValueError, OSError) as exc:
                self._send(400, {"error": str(exc)})

        def do_POST(self) -> None:
            if not self._guard():
                return
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                self._send(415, {"error": "JSON only"})
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_BODY:
                self._send(413, {"error": "upload too large"})
                return
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                self._send(400, {"error": "bad JSON"})
                return
            path = urlparse(self.path).path
            try:
                if path == "/api/demo":
                    scale = body.get("scale") or None
                    self._send(202, dash.demo(str(scale) if scale else None, int(body.get("seed") or 7)))
                    return
                if path == "/api/audit":
                    self._send(202, dash.audit(bool(body.get("rag"))))
                    return
                if path == "/api/ask":
                    self._send(202, dash.ask(str(body.get("question") or "")))
                    return
                if dash.job and dash.job["state"] == "running":
                    self._send(409, {"error": f"busy: {dash.job['label']}"})
                    return
                if path == "/api/upload":
                    written = dash.upload(list(body.get("files") or []), str(body.get("modality") or "auto"))
                    self._send(200, {"written": written, "pack_error": dash.pack_error})
                elif path == "/api/remove":
                    dash.remove(str(body.get("path") or ""))
                    self._send(200, {"ok": True})
                elif path == "/api/reset":
                    dash.reset()
                    self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "not found"})
            except RuntimeError as exc:
                self._send(409, {"error": str(exc)})
            except (ValueError, TypeError, AttributeError, OSError, packer.PackError) as exc:
                self._send(400, {"error": str(exc)})

    return Handler


def serve(run_dir: Path, port: int, max_tokens: int = packer.DEFAULT_MAX_TOKENS) -> None:
    dash = Dashboard(run_dir, port, max_tokens)
    if any(dash.bundle.rglob("*")) and not dash.stats():
        dash.repack()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(dash))
    print(f"faultline ui on http://127.0.0.1:{port}  (run dir {run_dir}, Ctrl-C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
