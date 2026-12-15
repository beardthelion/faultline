import json
from pathlib import Path

import httpx
import pytest

from faultline import auditor, baseline, corpus_gen, evaluate, packer, subq_client
from faultline.jsonrepair import extract_json


def _files(docs):
    return [(d.path, "\n".join(d.lines) + "\n") for d in docs]


@pytest.fixture(scope="module")
def small():
    docs, truth = corpus_gen.build(7, 0.1)
    return docs, truth


def test_generator_is_deterministic():
    a, ta = corpus_gen.build(11, 0.1)
    b, tb = corpus_gen.build(11, 0.1)
    assert [(d.path, d.lines) for d in a] == [(d.path, d.lines) for d in b]
    assert ta == tb
    c, _ = corpus_gen.build(12, 0.1)
    assert [d.lines for d in a] != [d.lines for d in c]


def test_ground_truth_lines_point_at_the_planted_text(small):
    docs, truth = small
    by_path = {d.path: d.lines for d in docs}
    for item in truth["faults"] + truth["red_herrings"]:
        for e in item["evidence"]:
            assert by_path[e["file"]][e["line"] - 1] == e["text"]
    assert len(truth["faults"]) == 5


def test_every_fault_spans_three_files_a_clause_and_a_day(small):
    _, truth = small
    for f in truth["faults"]:
        files = {e["file"] for e in f["evidence"]}
        assert len(files) >= 3, f["id"]
        assert any(e["role"] == "clause" and e["file"].startswith("docs/") for e in f["evidence"]), f["id"]
        assert f["cause_time"] < f["symptom_time"]


def test_planted_faults_survive_scaling():
    _, t1 = corpus_gen.build(7, 0.1)
    _, t2 = corpus_gen.build(7, 0.3)
    texts = lambda t: [[e["text"] for e in f["evidence"]] for f in t["faults"]]
    assert texts(t1) == texts(t2)


def test_write_keeps_truth_outside_bundle(tmp_path, small):
    docs, truth = small
    bundle, tp = corpus_gen.write(tmp_path, docs, truth)
    assert not tp.resolve().is_relative_to(bundle.resolve())
    payload, _ = packer.pack_dir(bundle)
    assert corpus_gen.TRUTH_SENTINEL not in payload
    assert "operator_query" not in payload


def test_packer_refuses_ground_truth_in_bundle(tmp_path, small):
    docs, truth = small
    bundle, tp = corpus_gen.write(tmp_path, docs, truth)
    (bundle / "ground_truth.json").write_text(tp.read_text())
    with pytest.raises(packer.PackError):
        packer.pack_dir(bundle)
    (bundle / "ground_truth.json").unlink()
    (bundle / "notes.json").write_text(json.dumps({corpus_gen.TRUTH_SENTINEL: 1}))
    with pytest.raises(packer.PackError):
        packer.pack_dir(bundle)


def test_packer_accounting(small):
    docs, _ = small
    payload, stats = packer.pack_texts(_files(docs))
    assert stats.total_tokens == packer.count_tokens(payload)
    assert stats.files == len(docs)
    assert sum(e.tokens for e in stats.entries) < stats.total_tokens
    offsets = [e.token_offset for e in stats.entries]
    assert offsets == sorted(offsets)
    order = [packer.MODALITY_ORDER[e.modality] for e in stats.entries]
    assert order == sorted(order)
    # line prefixes let a citation be checked
    assert '<file path="config/topology.json"' in payload and "\n1| {" in payload
    again, s2 = packer.pack_texts(list(reversed(_files(docs))))
    assert again == payload and s2.sha256 == stats.sha256


def test_packer_budget(small):
    docs, _ = small
    with pytest.raises(packer.PackError, match="over the"):
        packer.pack_texts(_files(docs), max_tokens=1000)


def test_json_repair_variants():
    obj = {"root_causes": [{"title": "x"}], "dismissed": []}
    assert extract_json(json.dumps(obj))[0] == obj
    fenced = "Here you go:\n```json\n" + json.dumps(obj) + "\n```\nDone."
    assert extract_json(fenced)[0] == obj
    trailing = '{"root_causes": [{"title": "x",},], "dismissed": [],}'
    got, notes = extract_json(trailing)
    assert got == obj and "trailing commas" in notes
    cut = '{"summary": "s", "root_causes": [{"title": "x", "mechanism": "half a sent'
    got, notes = extract_json(cut)
    assert got["root_causes"][0]["title"] == "x" and "closed truncated JSON" in notes
    with pytest.raises(ValueError):
        extract_json("no json here")


def _perfect_audit(truth):
    rcs = []
    for i, f in enumerate(truth["faults"], 1):
        rcs.append({"rank": i, "title": f["title"], "category": f["category"], "cause_node": f["cause_node"],
                    "affected_nodes": f["symptom_nodes"], "mechanism": f["title"],
                    "citations": [{"file_path": e["file"], "line_start": e["line"], "line_end": e["line"], "quote": e["text"][:40], "role": e["role"]}
                                  for e in f["evidence"]]})
    dismissed = [{"title": r["title"], "node": r["node"], "why_benign": "per manual",
                  "citations": [{"file_path": e["file"], "line_start": e["line"]} for e in r["evidence"]]} for r in truth["red_herrings"]]
    return {"label": "t", "audit": auditor.normalise({"root_causes": rcs, "dismissed": dismissed})}


def test_eval_scores_a_perfect_audit(tmp_path, small):
    docs, truth = small
    bundle, _ = corpus_gen.write(tmp_path, docs, truth)
    corpus = evaluate.load_corpus(bundle)
    s = evaluate.score(_perfect_audit(truth), truth, corpus)
    assert s["faults_found"] == 5 and s["precision"] == 1.0
    assert s["red_herring_false_positives"] == 0 and s["red_herrings_dismissed"] == 6
    assert s["citation_accuracy"] == 1.0
    assert s["ground_truth_evidence_cited"] == s["ground_truth_evidence_total"]


def test_eval_penalises_wrong_citations_and_red_herrings(tmp_path, small):
    docs, truth = small
    bundle, _ = corpus_gen.write(tmp_path, docs, truth)
    corpus = evaluate.load_corpus(bundle)
    rh = truth["red_herrings"][0]
    e = rh["evidence"][0]
    audit = {"label": "t", "audit": auditor.normalise({"root_causes": [
        {"rank": 1, "title": "ECC errors on node-04", "cause_node": rh["node"], "affected_nodes": [rh["node"]], "mechanism": "edac ecc",
         "citations": [{"file_path": e["file"], "line_start": e["line"], "quote": e["text"][:30]},
                       {"file_path": "logs/node-99/syslog.log", "line_start": 3},
                       {"file_path": e["file"], "line_start": e["line"], "quote": "text that is not there"}]}]})}
    s = evaluate.score(audit, truth, corpus)
    assert s["faults_found"] == 0 and s["precision"] == 0.0
    assert s["red_herring_false_positives"] == 1
    assert s["citations_valid"] == 1 and s["citations_total"] == 3


def test_baseline_uses_only_operator_queries(small):
    docs, truth = small
    res = baseline.run(_files(docs), truth, ks=(4,))
    assert {r["mode"] for r in res["runs"]} == {"per_fault_query", "generic_query"}
    ctx, n = baseline.rag_context(_files(docs), truth, k=4)
    assert n > 0 and corpus_gen.TRUTH_SENTINEL not in ctx


def _sse(events):
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


def test_client_streams_and_accounts(monkeypatch):
    monkeypatch.setenv("SUBQ_API_KEY", "test-key")
    seen = {}

    def handler(req):
        seen["auth"] = req.headers["authorization"]
        return _sse([{"choices": [{"delta": {"content": "{\"a\":"}}]}, {"choices": [{"delta": {"content": " 1}"}, "finish_reason": "stop"}]},
                     {"choices": [], "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 1000, "prompt_tokens_details": {"cached_tokens": 400_000}}}])

    text, tel = subq_client.chat("s", "u", progress=False, transport=httpx.MockTransport(handler))
    assert text == '{"a": 1}' and seen["auth"] == "Bearer test-key"
    assert tel.cached_tokens == 400_000
    assert tel.cost_usd == pytest.approx((600_000 * 0.10 + 400_000 * 0.01 + 1000 * 0.50) / 1e6)


def test_client_refuses_plain_http(monkeypatch):
    monkeypatch.setenv("SUBQ_API_KEY", "k")
    monkeypatch.setenv("SUBQ_BASE_URL", "http://example.com/v1")
    with pytest.raises(subq_client.SubqError):
        subq_client.chat("s", "u", progress=False)


def test_client_retries_server_errors(monkeypatch):
    monkeypatch.setenv("SUBQ_API_KEY", "k")
    monkeypatch.setattr(subq_client.time, "sleep", lambda s: None)
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, text="busy")
        return _sse([{"choices": [{"delta": {"content": "ok"}}]}])

    text, tel = subq_client.chat("s", "u", progress=False, transport=httpx.MockTransport(handler))
    assert text == "ok" and tel.attempts == 2


def test_auditor_retries_unparseable_answer(monkeypatch, tmp_path):
    answers = iter(["not json at all", json.dumps({"root_causes": [{"title": "t"}]})])
    monkeypatch.setattr(auditor.subq_client, "chat", lambda s, u, progress=True: (next(answers), subq_client.Telemetry(model="m", prompt_tokens=10)))
    res = auditor.run("payload", tmp_path / "audit.json", progress=False)
    assert len(res["calls"]) == 2 and res["audit"]["root_causes"][0]["title"] == "t"
    assert (tmp_path / "audit.md").exists()

def test_eval_counts_chain_without_originating_change_as_partial(tmp_path, small):
    docs, truth = small
    bundle, _ = corpus_gen.write(tmp_path, docs, truth)
    corpus = evaluate.load_corpus(bundle)
    f = truth["faults"][0]
    cits = [{"file_path": e["file"], "line_start": e["line"], "quote": e["text"][:30]} for e in f["evidence"] if e["role"] != "cause"]
    audit = {"label": "t", "audit": auditor.normalise({"root_causes": [
        {"rank": 1, "title": f["title"], "cause_node": "psu-b", "affected_nodes": f["symptom_nodes"], "mechanism": f["title"], "citations": cits}]})}
    s = evaluate.score(audit, truth, corpus)
    assert s["faults_found"] == 0 and s["faults_partial"] == 1 and s["faults_partial_ids"] == [f["id"]]
    assert s["precision"] == 1.0

def test_viewer_writes_self_contained_report(tmp_path, small):
    from faultline import viewer

    docs, truth = small
    bundle, _ = corpus_gen.write(tmp_path, docs, truth)
    corpus = evaluate.load_corpus(bundle)
    audit = _perfect_audit(truth) | {"model": "m", "prompt_tokens": 1, "cached_tokens": 0, "completion_tokens": 1,
                                      "cost_usd": 0.0, "total_s": 1.0, "ttft_s": 1.0, "calls": []}
    (tmp_path / "audit.json").write_text(json.dumps(audit))
    ev = {"seed": 7, "density": 0.1, "pack": {"files": len(docs), "total_tokens": 1000},
          "baseline": baseline.run(_files(docs), truth, ks=(4,)), "savant_full": evaluate.score(audit, truth, corpus)}
    (tmp_path / "eval.json").write_text(json.dumps(ev))
    page = viewer.render(tmp_path).read_text()
    assert page.count("<svg") == 2 and "<script" not in page and "http://" not in page and "https://" not in page
    assert truth["faults"][0]["evidence"][0]["text"][:30] in page.replace("&gt;", ">").replace("&#x27;", "'")


def test_client_progress_reports_without_key(monkeypatch):
    monkeypatch.setenv("SUBQ_API_KEY", "secret-key-xyz")
    events = []

    def handler(req):
        return _sse([{"choices": [{"delta": {"reasoning": "think"}}]}, {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]},
                     {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 2, "prompt_tokens_details": {"cached_tokens": 8}}}])

    text, tel = subq_client.chat("s", "u", progress=False, transport=httpx.MockTransport(handler), on_progress=events.append)
    phases = [e["phase"] for e in events]
    assert text == "ok" and phases[0] == "sending" and "streaming" in phases and phases[-1] == "done"
    assert events[-1]["cached_tokens"] == 8 and events[-1]["reasoning_chars"] == 5
    assert "secret-key-xyz" not in json.dumps(events)


def test_client_retries_stream_closed_early(monkeypatch):
    monkeypatch.setenv("SUBQ_API_KEY", "k")
    monkeypatch.setattr(subq_client.time, "sleep", lambda s: None)
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(200, text="data: " + json.dumps({"choices": [{"delta": {}}]}) + "\n\n", headers={"content-type": "text/event-stream"})
        return _sse([{"choices": [{"delta": {"content": "fine"}, "finish_reason": "stop"}]},
                     {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 1}}])

    text, tel = subq_client.chat("s", "u", progress=False, transport=httpx.MockTransport(handler))
    assert text == "fine" and len(calls) == 2 and tel.attempts == 2


def test_repeat_aggregate_counts_found_partial_missed():
    from faultline import evaluate

    ids = ["F1", "F2"]

    def sc(found, partial, fp, cached):
        m = [{"fault": "F1", "cause_cited": True}] if found else []
        if partial:
            m.append({"fault": "F2", "cause_cited": False})
        return {"matches": m, "faults_found": int(found), "faults_partial": int(partial), "faults_partial_ids": ["F2"] if partial else [],
                "findings": 2, "red_herring_false_positives": fp, "red_herrings_dismissed": 6 - fp, "citations_valid": 9,
                "citations_total": 10, "quotes_matched": 9, "quotes_checked": 10, "ground_truth_evidence_cited": 5,
                "ground_truth_evidence_total": 10, "prompt_tokens": 100, "cached_tokens": cached, "completion_tokens": 5,
                "ttft_s": 10.0, "total_s": 12.0, "cost_usd": 0.01,
                "red_herrings": [{"id": "R1", "reported_as_fault": fp > 0}]}

    reps = [evaluate.repeat_entry("a", sc(True, True, 0, 0), ids, "2026-12-15T12:20:24-0600"),
            evaluate.repeat_entry("b", sc(False, False, 1, 90), ids)]
    assert reps[0]["started"] == "2026-12-15T18:20:24Z"
    assert reps[0]["fault_status"] == {"F1": "found", "F2": "partial"}
    assert reps[1]["fault_status"] == {"F1": "missed", "F2": "missed"} and reps[1]["red_herrings_flagged_ids"] == ["R1"]
    agg = evaluate.aggregate(reps, ids)
    assert agg["per_fault"]["F1"] == {"found": 1, "partial": 0, "missed": 1}
    assert agg["found_total"] == 1 and agg["fault_slots"] == 4 and agg["cache_hit_runs"] == 1
    assert agg["red_herring_false_positives"] == 1 and agg["citations_valid"] == 18
