# Faultline

Long-context fault correlation for hardware and edge fleets, built on SubQ Savant 1.4 for SubQ ContextMax (`#BuiltWithSavant`).

Faultline packs a whole incident bundle into one prompt: 72 hours of syslog, dmesg, power and thermal series and link
events from ten nodes, baseline and incident config snapshots, the site topology, vendor datasheets, errata, runbooks,
harness and pinout tables, and the change, RMA and operator tickets. Savant reads all of it at once and returns ranked
root causes, each tied to the originating change, every linking hop, the datasheet clause that was violated, and the
symptom, with file and line citations that the scorer checks against the corpus.

**Result at 3,040,884 tokens, 5 runs:** Savant on the whole bundle found 24 of 25 planted faults (1 partial), flagged 0 of 30 red herrings, and 432 of 432 citations resolve. TF-IDF and embedding retrieval never brought back a full fault chain, and Savant given only retrieved chunks found 0 to 1 of 5.

![Faultline dashboard: the bundle ledger, Savant scores beside the TF-IDF and embedding retrieval baselines, a live question, the cited answer, a cited corpus line, and the report's comparison](docs/media/ui.gif)

The dashboard (`faultline ui`, below) in a real recorded session on the default 553k-token bundle: the bundle
ledger; the scores for Savant on the whole bundle, on TF-IDF chunks and on embedding chunks, above both retrieval
baselines; a typed question and the live call's progress; the answer with checked citations beside the keyword
baseline; a cited line opened in the corpus; and the report's every-approach comparison. Sped-up parts are labelled
with their speed; the full recording is [ui.mp4](docs/media/ui.mp4). The call shown took 51.9 s (first token 47.5 s),
none of its 560,583 prompt tokens came from cache, 9 of 9 citations resolve, and it cost $0.059.

## Five-minute tour

1. `pytest` needs no key, then `faultline demo --dry-run --out runs/demo` does everything but the API call.
2. `faultline ui --demo` and open http://127.0.0.1:8787.
3. The one number that matters: at 3.04M tokens Savant on the whole bundle found 24 of 25 planted faults with 432 of 432 citations resolving, while TF-IDF and embedding retrieval never returned a full fault chain.

## Why this needs a long context

In a fleet, the symptom and the cause rarely share a node, a day, or a vocabulary. In this bundle a PLC bridge resets
with `RESET_CAUSE=0x04` at T+38h. Nothing in that log line mentions the vision box that switched its CPU governor at
T+04h, the power shelf channel the two boards share, the shelf's thermal derating table in Appendix C, or the bridge
PMIC's brown-out threshold in section 4.3. A retriever that starts from the symptom pulls back the symptom and maybe
the clause. It does not pull back the change ticket, because no word in the question points at it.

Every planted fault here is built the same way: the cause sits in a ticket or config diff hours or days before the
symptom, on a different node or in different words, and only a datasheet clause makes the two connect. ContextMax's
rules say a project that would work as well on a small-context model will not win, so the repo measures that directly:
the same five faults, scored the same way, for keyword retrieval, for Savant fed only the retrieved chunks, and for
Savant fed the whole bundle.

## Results

Measured 2026-12-15 (CT), seed 7, model `subq-savant-1.4`. Every number below is in `docs/results/`.

**Scale bundle, 3,040,884 tokens** (o200k_base; 3,081,410 as counted by SubQ, including the system prompt and question).

| Approach | Faults found | Notes |
|---|---|---|
| TF-IDF retrieval, top 4 / 20 / 50 chunks per symptom question | 0 / 0 / 0 of 5 fully evidenced | 4, 8 and 9 of 35 evidence lines retrieved; the root-cause line came back for 0, 1 and 1 faults |
| Embedding retrieval (bge-small-en-v1.5), top 4 / 20 / 50 | 0 / 0 / 0 of 5 fully evidenced | 2, 3 and 3 of 35 evidence lines retrieved; the root-cause line came back for 0, 0 and 0 faults |
| Savant on the TF-IDF chunks (top 8 per question, 46 chunks, 23,842 prompt tokens) | 1 of 5 | 3 findings, 4 of 35 evidence lines cited, $0.022, 568.3 s |
| Savant on the embedding chunks (44 chunks at the same token budget, 22,990 prompt tokens) | 0 of 5, F3 partial | 3 findings, 1 of 35 evidence lines cited, 42 of 42 citations resolve, $0.027, 810.1 s |
| Savant on the whole bundle, 5 runs | 24 of 25 fault finds, 1 partial | 4 of 5 runs found all five; 0 of 30 red herrings flagged; 432 of 432 citations resolve; $0.850 for all five |

The five whole-bundle runs, identical prompt, bundle and scorer:

| Run | Started (UTC) | F1 | F2 | F3 | F4 | F5 | Red herrings flagged | Citations resolve | Quotes match | Evidence cited | Prompt / cached / output tokens | First token / total | Cost |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 18:20:24 | partial | found | found | found | found | 0/6 | 91/91 | 72/72 | 27/35 | 3,081,410 / 0 / 48,838 | 566.0 s / 669.4 s | $0.333 |
| 2 | 18:37:43 | found | found | found | found | found | 0/6 | 86/86 | 63/63 | 24/35 | 3,081,410 / 3,081,344 / 53,185 | 534.6 s / 623.7 s | $0.057 |
| 3 | 20:06:49 | found | found | found | found | found | 0/6 | 82/82 | 68/68 | 23/35 | 3,081,410 / 0 / 64,824 | 731.9 s / 810.1 s | $0.341 |
| 4 | 20:20:19 | found | found | found | found | found | 0/6 | 79/79 | 62/62 | 27/35 | 3,081,410 / 3,081,344 / 57,720 | 544.5 s / 626.1 s | $0.060 |
| 5 | 20:30:46 | found | found | found | found | found | 0/6 | 94/94 | 75/75 | 27/35 | 3,081,410 / 3,081,344 / 57,914 | 608.0 s / 690.4 s | $0.060 |

Per fault over 5 runs: F1 found 4, partial 1; F2, F3, F4 and F5 found 5 of 5. No fault was missed outright and no run
reported a red herring as a fault. Evidence lines cited ranged from 23 to 27 of 35; the rest are supporting symptom
lines, not the chain. First token took 534.6 to 731.9 s (median 566.0), total 623.7 to 810.1 s (median 669.4).

Run 1's F1 is scored partial on purpose: Savant traced the PSU channel B foldback, cited the derating clause, the
brown-out clause, the shared feed and the reset, but blamed afternoon heat alone and never cited node-03's governor
change. Runs 2 to 5 cited CHG-2291 as the origin. Five runs is still a small sample: 24 of 25 is an observation, not
a measured error rate.

Prompt cache: runs 2, 4 and 5 were served 3,081,344 of 3,081,410 prompt tokens from cache, at about a sixth of the
uncached cost. Run 2 started 17 minutes after run 1 started (about 6 minutes after it finished). Run 3 started 89
minutes after run 2 started, about 78 minutes after it finished, and missed the cache completely. Runs 4 and 5 each
started as the previous one finished, about 13.5 and 10.5 minutes after the previous start, and hit. So the 3M-token
prefix stayed cached for at least about 6 minutes after a call ended and was gone by about 78 minutes; the expiry in
between was not measured.

**Default bundle, 552,783 tokens** (561,081 as counted by SubQ).

| Approach | Faults found | Notes |
|---|---|---|
| TF-IDF retrieval, top 4 / 20 / 50 | 0 / 0 / 0 of 5 fully evidenced | 4, 6 and 11 of 35 evidence lines; root-cause line for 0, 0 and 1 faults |
| Embedding retrieval (bge-small-en-v1.5), top 4 / 20 / 50 | 0 / 0 / 0 of 5 fully evidenced | 2, 5 and 7 of 35 evidence lines; root-cause line for 0, 0 and 0 faults |
| Savant on the TF-IDF chunks (47 chunks, 24,646 prompt tokens) | 0 of 5, F3 partial | 4 findings, 1 of 35 evidence lines cited, $0.039, 885.7 s |
| Savant on the embedding chunks (47 chunks at the same token budget, 23,946 prompt tokens) | 0 of 5, F3 and F4 partial | 3 findings, 3 of 35 evidence lines cited, 64 of 64 citations resolve, $0.018, 416.5 s |
| Savant on the whole bundle | 5 of 5 | 5 findings, 0 red herrings flagged, 6 of 6 dismissed, 96 of 96 citations resolve, 78 of 78 quotes match, 29 of 35 evidence lines cited, 610.3 s to first token, 690.6 s total, $0.089 |

**Embedding baseline.** The dense retriever is `BAAI/bge-small-en-v1.5` as the quantized ONNX build
`Qdrant/bge-small-en-v1.5-onnx-Q` at revision `aa8f8b060edb00e03bfdd08813a2949946c8ba55`, run on CPU with fastembed
0.10.0 and onnxruntime 1.32.0. It uses the same 512-token chunks (file path included) and the same per-fault operator
questions as TF-IDF; the Savant comparison fills the same token budget as the TF-IDF top-8 run, taking chunks
round-robin by rank across the questions. It did worse than TF-IDF on evidence coverage at both sizes. One likely
reason, not tested: bge-small reads at most 512 of its own word-piece tokens per chunk, so long log chunks are
truncated, and the symptom questions share exact tokens (node names, `RESET_CAUSE=0x04`, part numbers) with the logs
that a keyword index matches directly. Either way, neither retriever brought back a full chain for any fault. Savant on
the embedding chunks found none of the five at either size; on the TF-IDF chunks it found 1 at scale and 0 at default.

What the RAG-fed runs got wrong is the point. Given the chunks a retriever returns for "node-07 rebooted with
RESET_CAUSE=0x04", Savant correctly explains a brown-out from the PB-300 manual, then stops: the chunks hold no
governor change and no shared power feed. Given the chunks for the stale coolant input, it explains I2C fast-mode
capacitance from the SH-20 datasheet but cannot name the BSP upgrade that switched the bus speed. The reasoning is
the same model; the missing input is the long context.

Latency is dominated by reasoning, not by prompt size: the 24k-token RAG prompts took 416.5 to 885.7 s and the
3M-token prompt 623.7 to 810.1 s.

![Terminal recording: generate a 3M-token bundle, pack it, run the retrieval baseline, one Savant call, score it](docs/media/scale.gif)

The 3M command-line flow, recorded 2026-12-15 with asciinema and rendered with agg ([scale.mp4](docs/media/scale.mp4)
is the same recording, [scale.cast](docs/media/scale.cast) the raw cast). Idle time is cut to 2 s; the Savant call
took 623.7 s (run 2 above), as its summary line shows.

![Faultline HTML report for the scale run](docs/media/report.png)

`faultline view RUN` writes a single self-contained `report.html` (no scripts, no CDN): the scoreboard, the three-way
comparison, a fault graph (cause node to affected nodes, with PSU feeds), a 72-hour causal timeline, and every citation
side by side with the corpus lines it points at, marked as resolving or not. The scale and default reports are in
`docs/results/*/report.html`.

## Quickstart

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest

# Everything except the API call: generate, pack, count tokens, retrieval baseline, scorer, HTML report.
faultline demo --dry-run --out runs/demo

# Live, default size (about 553k tokens, about $0.09 uncached at list price):
export SUBQ_API_KEY=...
faultline demo --live --out runs/default        # whole-bundle audit, then the RAG-chunks comparison

# Live at scale, step by step (about $0.33 uncached, much less when the prefix is cached):
faultline gen --scale 3M --out runs/scale
faultline pack runs/scale
faultline baseline runs/scale
faultline audit runs/scale                      # one Savant call over the whole bundle
faultline audit runs/scale --rag                # optional: Savant on retrieved chunks only
faultline audit runs/scale --rag --retriever embed   # optional: Savant on embedding-retrieved chunks, same token budget
faultline eval runs/scale
faultline view runs/scale                       # runs/scale/report.html

# Or all of it in a browser on 127.0.0.1 (see Dashboard below):
faultline ui --demo

# Optional dense-embedding baseline (local CPU, ONNX; downloads the pinned model once, about 67 MB):
pip install -e ".[embed]"
faultline baseline runs/scale --retriever embed     # writes runs/scale/baseline_embed.json
```

tiktoken downloads the `o200k_base` encoding the first time it counts tokens, so the first run needs network access.
`SUBQ_BASE_URL` and `SUBQ_MODEL` override the endpoint and model; a non-https base URL is refused unless it is localhost.
The same seed and size give the same bundle: the 3M bundle above packs to SHA-256 `8e3dca5c4b6cfdff...` on every run.

## Dashboard

`faultline ui` serves a local dashboard on 127.0.0.1 that does the whole loop in a browser: build or upload a bundle,
see what it costs in tokens, run the live audit, ask your own questions, and read the results with every citation one
click from the corpus line.

![Faultline dashboard: bundle ledger, audit with live progress, scores against ground truth](docs/media/ui.png)

[ui.mp4](docs/media/ui.mp4) is a real session recorded 2026-12-15 with headless Chrome against a copy of the default
run with its cached audits and both baselines loaded: the ledger, the score panel with the TF-IDF and embedding
baselines, a typed question, the live call's progress panel, the answer beside the keyword baseline, a citation
opened in the corpus, and the report's comparison bars. The wait for the model is sped up 4x and labelled; a title
card gives the measured numbers for that call. The only live call in it is the question.

```bash
export SUBQ_API_KEY=...                                  # read by the server process only, never sent to the page
faultline ui                                             # empty run dir runs/ui, http://127.0.0.1:8787
faultline ui --demo                                      # generate the default demo bundle first (about 553k tokens)
faultline ui --demo --scale 3M --run runs/ui3m           # or a 3M-token one
faultline ui --run runs/default --port 8790              # open a run dir that already has audits
```

What it does:

- **Bundle ledger.** Files grouped by modality (reference docs, config, tickets, telemetry) with o200k token counts,
  a bar against the 3,420,000-token budget, and a per-file table where each file opens in the corpus viewer and can be
  removed. "Remove all and start over" clears the run dir.
- **Demo or your own files.** "Load demo bundle" generates the seeded bundle at about 0.5M, 1M, 2M or 3M tokens and
  keeps its ground truth outside the bundle. Drop files or whole folders, or pick them; they are written under the run
  dir's `bundle/` and repacked locally. Loose files go to `logs/`, `config/`, `docs/` or `tickets/` by name or by the
  modality you choose.
- **Live audit.** One button sends the whole bundle to Savant. The panel shows phase, elapsed time, time to first
  token, prompt tokens, cache hits, output size, stream events, retry attempt and cost as they arrive, plus a cost
  estimate before you click. A second button runs the RAG comparison (Savant on the top-8 retrieved chunks) when the
  bundle has a ground truth.
- **Ask.** A free-form question is answered from the whole bundle with numbered citations. Each citation is checked
  against the corpus (file exists, line in range, quote found at that line) and marked as resolving or not. Beside it
  are the top 5 TF-IDF chunks for the same question, so you can see what keyword retrieval would have handed a
  small-context model.
- **Results.** The existing report (timeline, fault graph, root causes, side-by-side citations) loads inside the page,
  with every citation and snippet line linked to the corpus viewer at that line.
- **Scoring.** With a ground truth (the demo), audits are scored as soon as they finish: faults found, partial
  finds, red herrings flagged, citations that resolve, next to the retrieval baseline (and the embedding baseline when
  `baseline_embed.json` exists in the run dir). Results from before a bundle change are marked stale.

Measured in the dashboard on 2026-12-15 (CT), default bundle (552,783 o200k tokens), three live questions:

| Question | First token | Total | Prompt tokens (cached) | Cost | Citations that resolve |
|---|---|---|---|---|---|
| Which nodes on psu-b reset, what change came before the resets, and which document clause says that change is unsafe? | 77.0 s | 84.4 s | 560,582 (0) | $0.063 | 13 of 15 |
| Why are the node-02 meter frames corrupted after the RMA, and what in the bundle proves it? | 28.5 s | 38.7 s | 560,578 (560,512) | $0.007 | 7 of 7 |
| What changed on node-10 before the broker latency on node-04 and node-08, and which document clause does it violate? (recorded in ui.mp4) | 47.5 s | 51.9 s | 560,583 (0) | $0.059 | 9 of 9 |

All three answers trace the planted cause (F1, the node-03 governor change overloading psu-b channel B; F5, the rev
C carrier's GPIO17 driving RS-485 DE; F4, node-10's fan floor lowered below the EG-410's 35 % minimum above 85 C). The two citations that do not resolve point at the right lines but copy one
number wrong (5.03 quoted as 5.01, 12.05 as 12.07). The keyword baseline's top 5 chunks for the first question were
datasheet tables, none of them about psu-b. Full answers are in `docs/results/ui/`.

**Security.** The server binds 127.0.0.1 only. Every request must carry a Host of `127.0.0.1`, `localhost` or
`[::1]` on the bound port, and an Origin, when sent, must be `http://` plus one of those; anything else gets 403. That
blocks DNS rebinding and cross-site requests. POST bodies must be
`application/json`. Upload names are reduced to safe segments inside `bundle/`: no `..`, no hidden files, no drive
letters, no symlinked directories, at most 6 levels. Files named `ground_truth*` or containing the truth sentinel are
refused at upload and again by the packer. The API key is read from the server's environment by the SubQ client; the
page only learns whether it is set.

## Architecture

```
src/faultline/
  corpus_gen.py   seeded generator: 10 nodes, 3 PSU channels, 72 h; plants faults and red herrings; writes the truth separately
  packer.py       line-numbered <file> blocks, manifest, 6-hour timestamp index, o200k token counts, budget, truth refusal
  subq_client.py  streaming OpenAI-style client for SubQ: retries 429/5xx and transport errors, usage, cache hits, cost
  auditor.py      the audit prompt and JSON schema, JSON extraction and repair, one retry on an unusable answer, Markdown
  jsonrepair.py   fenced or bare JSON, trailing commas, truncated output closed safely
  baseline.py     512-token chunks with original line numbers, TF-IDF retrieval, RAG context for the small-prompt comparison
  embed.py        optional dense retriever: bge-small-en-v1.5 ONNX via fastembed at a pinned revision, cached chunk vectors
  evaluate.py     matches findings to planted faults, red-herring checks, citation and quote verification, report.md
  viewer.py       single-file HTML report with inline SVG
  ui.py           faultline ui: local dashboard server, request guard, upload paths, jobs, corpus viewer
  ui_page.py      the dashboard page (plain HTML, CSS and JS, no external assets)
  cli.py          faultline gen | pack | baseline | audit | eval | view | demo | ui
tests/            64 pytest tests, no network (4 need the embed extra; the real-model test runs only when the pinned model is cached)
docs/results/     measured runs: audits, scores, baseline, pack stats, HTML reports, the ground truth they were scored against
docs/media/       recordings and screenshots
```

**Generator.** Ten nodes on five board types (EG-410 gateways, CX-7 carriers, VX-2 vision modules, a PB-300 PLC bridge,
an SH-20 sensor hub) on three channels of a PS-1200 shelf. Per node: syslog, dmesg, `power.csv`, `sensors.jsonl` and
`links.jsonl`; per PSU channel a CSV. Eight vendor documents with long filler tables and the relevant clauses in late
sections and appendices, BSP release notes, harness and pinout tables, a runbook, register map dumps, baseline and
incident YAML snapshots, a topology JSON, and change, RMA, operator and workaround logs. Benign drift and decoy tickets
share vocabulary with the real causes (a fan floor raised on another node, BSP 4.2.1 on a board it does not affect,
retention and PID tuning changes), so a config diff alone does not find the faults. `--scale` fits a density to a
token target; the planted lines and their wording do not change with size, only the noise around them.

**Packer.** Files are ordered reference docs, config, tickets, telemetry, each wrapped as
`<file path=... modality=... node=... lines=... first_ts=... last_ts=...>` with `N| ` line prefixes, so a citation
is a path and a line number that can be checked. The header carries a manifest and the first line at each 6-hour mark
per file. Token counts are exact o200k_base counts of the payload; the default budget is 3,420,000 (95% of Savant's
3.6M context, since SubQ's tokenizer counted 1.3% above o200k here). Any file named `ground_truth*` or containing the
truth sentinel makes the packer refuse the whole bundle.

**Auditor.** The bundle is the prompt prefix and the question comes last, so repeat audits hit SubQ's prompt cache
(run 2 above: 99.998% cached). The question asks for root causes separate from symptoms, a clause for each, every
linking hop, a timeline, dismissals with the clause that makes a line benign, and remediation, as one JSON object.
The question never names a node, fault or file.

**Scorer.** A finding matches a planted fault when it cites at least two of that fault's evidence lines including the
originating change, or when its text names the fault's mechanism and cause node and it cites at least one evidence
line. A fault counts as found only if the originating change line is cited; otherwise it is partial. Log citations get
2 lines of slack; document, config and ticket citations must hit the exact line. A red herring is a false positive
when an unmatched finding cites its alarming log line or describes it. Every citation in the answer is checked: the
file exists, the range is inside it, and the quote appears at those lines. The retrieval baseline is scored from the
operators' symptom questions only (`operator_query` in the truth file), never from the evidence.

## The planted faults

<details>
<summary>Spoilers: five faults and six red herrings</summary>

| ID | Cause, time | Symptom, time | Hops |
|---|---|---|---|
| F1 power (hard) | CHG-2291: node-03 cpufreq governor schedutil to performance, T+04:10 | node-07 boots with RESET_CAUSE=0x04, T+38:08 and T+62:21 | change log, node-03 incident config, topology (PSU channel B feeds node-03, 07, 08), PSU-B CSV sag on a 46 C afternoon, node-07 power CSV, PS-1200 Appendix C.2 derating, PB-300 4.3 brown-out, node-07 syslog |
| F2 config drift (medium) | CHG-2296: BSP 4.2.1 "security update" on node-05, T+09:30; the release notes switch SH-20 i2c1 to 400 kHz | node-06 forces valve V2 open and latches the chiller on a stale coolant input, T+47:12 | change log, node-05 config diff, BSP release notes, harness table (2.4 m, about 310 pF), SH-20 7.3 (fast-mode under 150 pF), node-05 and node-06 syslog |
| F3 race (medium) | CHG-2302: node-01 snapshotd moved from 02:00 to 03:00, onto logrotate, T+06:00 | journald watchdog timeout and board reset at 03:00 on days 2 and 3, T+27:00 | change log, cron and 8 s watchdog in node-01 config, EM-64 Appendix B.4 (busy up to 9.5 s, timeouts under 10 s unsupported), node-01 syslog |
| F4 thermal (medium) | CHG-2305: node-10 fan min_pwm 40 to 20 after a noise complaint, T+02:40 | node-04 and node-08 see 2310 ms acks from 10.20.0.10 and shed frames, T+43:12 | change log, node-10 config, node-10 sensors and dmesg, topology (10.20.0.10 is node-10), EG-410 6.4 (throttle above 85 C, 35% minimum duty) |
| F5 hardware mapping (hard) | RMA-0457: node-02 carrier swapped from CX-7 rev B to rev C, "drop-in compatible", T+14:20; the GPIO17 heartbeat LED overlay stays | node-02 meterd discards short frames from T+15:02; node-09 historian misses feeder_kwh samples at T+60:40 | RMA history, node-02 config (rev C, gpio17 overlay, no diff on the overlay itself), CX-7 pinout table, CX-7 Appendix C.3 (rev C GPIO17 drives RS-485 DE), node-02 and node-09 syslog |

| ID | Looks like | Why it is benign |
|---|---|---|
| RH1 | EDAC correctable ECC errors on node-04 | CX-7 8.2: up to 20 CE per day is in spec; 3 in 72 h |
| RH2 | PSU channel A fan tach reads 0 RPM | PS-1200 5.3: zero-RPM mode below 35 C |
| RH3 | node-08 eth1 link down and up every 6 h | SW-24P 8.2: maintenance-port power save |
| RH4 | node-09 12 V rail alert at 11.44 V | EG-410 9.2: rev A ADC reads 0.6 V low, and node-09 is rev A |
| RH5 | tsc marked unstable at boot on node-01 | EG-410 9.1: expected on this SoC |
| RH6 | i2c-2 NAK from 0x50 at boot on node-05 | SH-20 7.4: EEPROM not fitted on SKU-B (a different bus from F2's i2c1) |

</details>

## Limits

- The corpus is synthetic. It is built to be realistic in shape, not drawn from a real fleet, and the five faults were
  designed by the same author as the scorer. The ground truth was fixed before any live run and not changed afterwards;
  the scorer was tightened once (exact line matching for documents, originating change required for a full find),
  which lowered scores rather than raised them.
- Five full-context runs at scale and one at default size. That is enough to see the method work repeatedly, not to
  give a reliable per-fault hit rate.
- The retrieval baselines are TF-IDF and one small dense model (bge-small-en-v1.5). A larger embedding model, a
  reranker or hybrid search could do better; none was tried. The live RAG comparisons use the same Savant model on
  about 23k to 25k tokens of retrieved chunks, which is the fairer small-context comparison.
- The dashboard runs one job at a time and keeps job state in memory; restarting the server forgets a running call.
  It reads uploads as UTF-8 text, so binary captures (pcap, compressed logs) must be converted first.
- SubQ's cache expiry was bracketed, not measured: a 3M-token prefix was still cached about 6 minutes after a call
  ended and gone about 78 minutes after.

## License

MIT
