"""Dashboard tests: request guard, upload path safety, ground-truth isolation, key hygiene, and the job flow."""

import http.client
import json
import os
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from faultline import auditor, corpus_gen, subq_client, ui

SECRET = "sk-test-never-leaks-9f3a"


@pytest.mark.parametrize("host,origin,ok", [
    ("127.0.0.1:7777", None, True),
    ("localhost:7777", None, True),
    ("[::1]:7777", None, True),
    ("LOCALHOST:7777", "http://LocalHost:7777", True),
    ("127.0.0.1:7777", "http://127.0.0.1:7777", True),
    (None, None, False),
    ("evil.example:7777", None, False),
    ("127.0.0.1", None, False),
    ("127.0.0.1:7778", None, False),
    ("127.0.0.1:7777", "https://127.0.0.1:7777", False),
    ("127.0.0.1:7777", "null", False),
    ("127.0.0.1:7777", "http://evil.example", False),
    ("127.0.0.1:7777", "http://127.0.0.1:7778", False),
    ("127.0.0.1:7777", "http://127.0.0.1", False),
    ("127.0.0.1:7777", "http://127.0.0.1:7777.evil.example", False),
])
def test_request_guard(host, origin, ok):
    assert ui.request_is_local(host, origin, 7777) is ok


@pytest.mark.parametrize("name,modality,want", [
    ("app.log", "auto", "logs/uploads/app.log"),
    ("node.yaml", "auto", "config/uploads/node.yaml"),
    ("notes.txt", "tickets", "tickets/uploads/notes.txt"),
    ("logs/node-01/syslog.log", "auto", "logs/node-01/syslog.log"),
    ("site/b.yaml", "auto", "config/site/b.yaml"),
    ("/etc/passwd", "auto", "docs/etc/passwd"),
    ("dir\\sub\\x.log", "auto", "logs/dir/sub/x.log"),
])
def test_safe_rel_maps_inside_bundle(name, modality, want):
    assert ui.safe_rel(name, modality) == want


@pytest.mark.parametrize("name", ["", "../x.log", "logs/../../x", "..\\x", ".env", "logs/.hidden/x", "C:\\x.log",
                                  "ground_truth.json", "logs/Ground_Truth_v2.json", "a/b/c/d/e/f/g.log", "x\x00.log"])
def test_safe_rel_rejects(name):
    with pytest.raises(ValueError):
        ui.safe_rel(name)


def test_write_upload_refuses_truth_binary_and_symlinks(tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    with pytest.raises(ValueError):
        ui.write_upload(bundle, "docs/a.txt", '{"' + corpus_gen.TRUTH_SENTINEL + '": 1}')
    with pytest.raises(ValueError):
        ui.write_upload(bundle, "docs/b.txt", "a\x00b")
    outside = tmp_path / "outside"
    outside.mkdir()
    (bundle / "logs").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        ui.write_upload(bundle, "logs/x.log", "hi")
    assert not any(outside.iterdir())


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("SUBQ_API_KEY", SECRET)
    run = tmp_path / "run"
    dash = ui.Dashboard(run, 0)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), ui.make_handler(dash))
    dash.port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield dash
    httpd.shutdown()
    httpd.server_close()


def req(dash, method, path, body=None, host=None, origin=None, ctype="application/json"):
    c = http.client.HTTPConnection("127.0.0.1", dash.port, timeout=30)
    headers = {"Host": host or f"127.0.0.1:{dash.port}"}
    if origin:
        headers["Origin"] = origin
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers["Content-Type"] = ctype
    c.request(method, path, body=data, headers=headers)
    r = c.getresponse()
    out = r.status, r.read().decode()
    c.close()
    return out


def wait_job(dash):
    for _ in range(600):
        if dash.job and dash.job["state"] != "running":
            return dash.job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_server_guard_and_json_only(server):
    assert req(server, "GET", "/", host="evil.example")[0] == 403
    assert req(server, "GET", "/api/state", host=f"attacker.test:{server.port}")[0] == 403
    st, body = req(server, "POST", "/api/reset", {}, origin="http://evil.example")
    assert st == 403 and json.loads(body) == {"error": "forbidden"}
    assert req(server, "POST", "/api/reset", b"x=1", ctype="application/x-www-form-urlencoded")[0] == 415
    assert req(server, "POST", "/api/reset", b"x=1", ctype="text/plain")[0] == 415
    assert req(server, "POST", "/api/upload", {"files": ["not-an-object"]})[0] == 400
    assert req(server, "POST", "/api/upload", {"files": [{"name": ["x"], "text": "y"}]})[0] == 400
    st, page = req(server, "GET", "/")
    assert st == 200 and "Faultline" in page and SECRET not in page
    assert page.count("<script>") == 1 and page.rstrip().endswith("</" + "script></body></html>")


def test_upload_remove_reset_and_ground_truth_refused(server):
    st, body = req(server, "POST", "/api/upload", {"files": [
        {"name": "edge-07.log", "text": "2026-01-01T00:00:00Z node-07 kernel: reset\n2026-01-01T00:01:00Z node-07 ok\n"},
        {"name": "site.yaml", "text": "psu: b\n"}]})
    assert st == 200, body
    state = json.loads(req(server, "GET", "/api/state")[1])
    paths = {f["path"] for f in state["files"]}
    assert paths == {"logs/uploads/edge-07.log", "config/uploads/site.yaml"}
    assert state["total_tokens"] > 0 and set(state["by_modality"]) == {"telemetry", "config"}
    assert state["key_present"] is True and SECRET not in json.dumps(state)

    for bad in ("ground_truth.json", "../escape.log", "notes.txt"):
        text = '{"faultline_ground_truth": true}' if bad == "notes.txt" else "x"
        st, body = req(server, "POST", "/api/upload", {"files": [{"name": bad, "text": text}]})
        assert st == 400, bad
    assert not (server.run / "escape.log").exists() and not (server.run.parent / "escape.log").exists()
    assert not list(server.bundle.rglob("ground_truth*"))
    assert "faultline_ground_truth" not in (server.run / "packed.txt").read_text()

    st, page = req(server, "GET", "/corpus?path=logs/uploads/edge-07.log&line=2")
    assert st == 200 and 'id="L2" class="hit"' in page
    assert req(server, "GET", "/corpus?path=../pack_stats.json&line=1")[0] == 400
    assert req(server, "GET", "/corpus?path=logs/../../../etc/passwd&line=1")[0] == 400

    assert req(server, "POST", "/api/remove", {"path": "config/uploads/site.yaml"})[0] == 200
    assert {f["path"] for f in json.loads(req(server, "GET", "/api/state")[1])["files"]} == {"logs/uploads/edge-07.log"}
    assert req(server, "POST", "/api/remove", {"path": "../packed.txt"})[0] == 400
    assert (server.run / "packed.txt").exists()
    assert req(server, "POST", "/api/reset", {})[0] == 200
    state = json.loads(req(server, "GET", "/api/state")[1])
    assert state["files"] == [] and state["total_tokens"] == 0


def _small_demo(dash):
    docs, truth = corpus_gen.build(7, 0.03)
    corpus_gen.write(dash.run, docs, truth)
    dash.repack()


def test_ask_and_audit_jobs_with_mocked_model(server, monkeypatch):
    _small_demo(server)
    first = sorted((server.bundle / "config").rglob("*.yaml"))[0]
    rel = first.relative_to(server.bundle).as_posix()
    line1 = first.read_text().split("\n")[0]
    seen = []

    def fake_chat(system, user, progress=True, on_progress=None, **kw):
        seen.append(user)
        assert corpus_gen.TRUTH_SENTINEL not in user and SECRET not in user
        if on_progress:
            on_progress({"phase": "waiting", "elapsed_s": 1.0})
            on_progress({"phase": "streaming", "ttft_s": 1.5, "output_chars": 10})
        if "Question:" in user:
            ans = {"answer": "The config says so [1].", "confidence": "high",
                   "citations": [{"file_path": rel, "line_start": 1, "line_end": 1, "quote": line1[:40]}]}
        else:
            ans = {"summary": "nothing found", "root_causes": [], "timeline": [], "dismissed": []}
        tel = subq_client.Telemetry(model="m", prompt_tokens=1000, cached_tokens=900, completion_tokens=50, cost_usd=0.0002, ttft_s=1.5)
        return json.dumps(ans), tel

    monkeypatch.setattr(auditor.subq_client, "chat", fake_chat)
    st, body = req(server, "POST", "/api/ask", {"question": "What does node-03 run on?"})
    assert st == 202, body
    job = wait_job(server)
    assert job["state"] == "done", job["error"]
    assert job["progress"]["ttft_s"] == 1.5
    state = json.loads(req(server, "GET", "/api/state")[1])
    a = state["asks"][0]
    assert a["citations"][0]["valid"] is True and a["keyword_baseline"]
    assert a["bundle_sha256"] == state["sha256"]

    st, body = req(server, "POST", "/api/audit", {"rag": False})
    assert st == 202, body
    assert wait_job(server)["state"] == "done"
    state = json.loads(req(server, "GET", "/api/state")[1])
    assert state["truth"] and state["audits"]["full"]["stale"] is False
    assert state["score"]["savant_full"]["faults_found"] == 0
    st, report = req(server, "GET", "/report")
    assert st == 200 and "</html>" in report
    assert SECRET not in json.dumps(state) and len(seen) >= 2

    req(server, "POST", "/api/upload", {"files": [{"name": "extra.log", "text": "2026-01-01T00:00:00Z x\n"}]})
    state = json.loads(req(server, "GET", "/api/state")[1])
    assert state["audits"]["full"]["stale"] is True


def test_live_calls_refused_without_key(server, monkeypatch):
    _small_demo(server)
    monkeypatch.delenv("SUBQ_API_KEY")
    st, body = req(server, "POST", "/api/audit", {"rag": False})
    assert st == 409 and "SUBQ_API_KEY" in body
    st, body = req(server, "POST", "/api/ask", {"question": "x"})
    assert st == 409


def test_demo_scale_is_bounded(server):
    st, body = req(server, "POST", "/api/demo", {"scale": "100M"})
    assert st == 202
    job = wait_job(server)
    assert job["state"] == "error" and "scale must be" in job["error"]
    assert not any(server.bundle.rglob("*"))
