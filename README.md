# Faultline

Long-context fault correlation for hardware and edge fleets, built on SubQ Savant 1.4 for SubQ ContextMax.

Faultline packs a whole incident bundle into one prompt: 72 hours of syslog, dmesg, power and thermal series and link
events from ten nodes, baseline and incident config snapshots, the site topology, vendor datasheets, errata, runbooks,
harness and pinout tables, and the change, RMA and operator tickets. Savant reads all of it at once and returns ranked
root causes, each tied to the originating change, every linking hop, the datasheet clause that was violated, and the
symptom, with file and line citations that the scorer checks against the corpus.

![Terminal recording: generate a 3M-token bundle, pack it, run the retrieval baseline, one Savant call, score it](docs/media/scale.gif)

A real session recorded 2026-12-15 with asciinema and rendered with agg ([scale.mp4](docs/media/scale.mp4) is the same
recording, [scale.cast](docs/media/scale.cast) the raw cast). Idle time is cut to 2 s; the Savant call took 623.7 s, as
its summary line shows.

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
| Savant on the retrieved chunks (top 8 per question, 46 chunks, 23,842 prompt tokens) | 1 of 5 | 3 findings, 4 of 35 evidence lines cited, $0.022, 568.3 s |
| Savant on the whole bundle, run 1 | 4 of 5, plus F1 partial | 5 findings, 0 of 6 red herrings flagged, 6 of 6 dismissed with the clause, 91 of 91 citations resolve, 0 cached, 566.0 s to first token, 669.4 s total, $0.333 |
| Savant on the whole bundle, run 2 (recorded above) | 5 of 5 | 5 findings, 0 of 6 red herrings flagged, 6 of 6 dismissed, 86 of 86 citations resolve, 63 of 63 quotes found at the cited lines, 3,081,344 of 3,081,410 prompt tokens cached, 534.6 s to first token, 623.7 s total, $0.057 |

Run 1's F1 is scored partial on purpose: Savant traced the PSU channel B foldback, cited the derating clause, the
brown-out clause, the shared feed and the reset, but blamed afternoon heat alone and never cited node-03's governor
change. Run 2, same prompt, cited CHG-2291 as the origin. One partial in two runs at 3M tokens is the honest variance
figure; two runs are not enough to call it a rate.

**Default bundle, 552,783 tokens** (561,081 as counted by SubQ).

| Approach | Faults found | Notes |
|---|---|---|
| TF-IDF retrieval, top 4 / 20 / 50 | 0 / 0 / 0 of 5 fully evidenced | 4, 6 and 11 of 35 evidence lines; root-cause line for 0, 0 and 1 faults |
| Savant on the retrieved chunks (47 chunks, 24,646 prompt tokens) | 0 of 5, F3 partial | 4 findings, 1 of 35 evidence lines cited, $0.039, 885.7 s |
| Savant on the whole bundle | 5 of 5 | 5 findings, 0 red herrings flagged, 6 of 6 dismissed, 96 of 96 citations resolve, 78 of 78 quotes match, 29 of 35 evidence lines cited, 610.3 s to first token, 690.6 s total, $0.089 |

What the RAG-fed runs got wrong is the point. Given the chunks a retriever returns for "node-07 rebooted with
RESET_CAUSE=0x04", Savant correctly explains a brown-out from the PB-300 manual, then stops: the chunks hold no
governor change and no shared power feed. Given the chunks for the stale coolant input, it explains I2C fast-mode
capacitance from the SH-20 datasheet but cannot name the BSP upgrade that switched the bus speed. The reasoning is
the same model; the missing input is the long context.

Latency is dominated by reasoning, not by prompt size: a 24k-token RAG prompt took 885.7 s and the 3M-token prompt
623.7 s. Treat every timing above as one observation.

![Faultline HTML report for the scale run](docs/media/report.png)

`faultline view RUN` writes a single self-contained `report.html` (no scripts, no CDN): the scoreboard, the three-way
comparison, a fault graph (cause node to affected nodes, with PSU feeds), a 72-hour causal timeline, and every citation
side by side with the corpus lines it points at, marked as resolving or not. The scale and default reports are in
`docs/results/*/report.html`.

## Quickstart

```bash
python -m venv .venv && . .venv/bin/activate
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
faultline eval runs/scale
faultline view runs/scale                       # runs/scale/report.html

# Or all of it in a browser on 127.0.0.1 (see Dashboard below):
faultline ui --demo
```

tiktoken downloads the `o200k_base` encoding the first time it counts tokens, so the first run needs network access.
`SUBQ_BASE_URL` and `SUBQ_MODEL` override the endpoint and model; a non-https base URL is refused unless it is localhost.
The same seed and size give the same bundle: the 3M bundle above packs to SHA-256 `8e3dca5c4b6cfdff...` on every run.

## Dashboard

`faultline ui` serves a local dashboard on 127.0.0.1 that does the whole loop in a browser: build or upload a bundle,
see what it costs in tokens, run the live audit, ask your own questions, and read the results with every citation one
click from the corpus line.

![Faultline dashboard: bundle ledger, audit with live progress, scores against ground truth](docs/media/ui.png)

[ui.mp4](docs/media/ui.mp4) is a real session recorded 2026-12-15 with headless Chrome against the default bundle: the
ledger, a typed question, the live call's progress panel, the answer beside the keyword baseline, a citation opened in
the corpus, and the report. The waiting part is sped up 3x; a title card gives the measured numbers for that call.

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
  finds, red herrings flagged, citations that resolve, next to the retrieval baseline. Results from before a bundle
  change are marked stale.

Measured in the dashboard on 2026-12-15 (CT), default bundle (552,783 o200k tokens), two live questions:

| Question | First token | Total | Prompt tokens (cached) | Cost | Citations that resolve |
|---|---|---|---|---|---|
| Which nodes on psu-b reset, what change came before the resets, and which document clause says that change is unsafe? | 77.0 s | 84.4 s | 560,582 (0) | $0.063 | 13 of 15 |
| Why are the node-02 meter frames corrupted after the RMA, and what in the bundle proves it? | 28.5 s | 38.7 s | 560,578 (560,512) | $0.007 | 7 of 7 |

Both answers trace the planted cause (F1, the node-03 governor change overloading psu-b channel B; F5, the rev C
carrier's GPIO17 driving RS-485 DE). The two citations that do not resolve point at the right lines but copy one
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
  evaluate.py     matches findings to planted faults, red-herring checks, citation and quote verification, report.md
  viewer.py       single-file HTML report with inline SVG
  ui.py           faultline ui: local dashboard server, request guard, upload paths, jobs, corpus viewer
  ui_page.py      the dashboard page (plain HTML, CSS and JS, no external assets)
  cli.py          faultline gen | pack | baseline | audit | eval | view | demo | ui
tests/            59 pytest tests, no network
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
- Two full-context runs at scale and one at default size. That shows the method works; it does not give a reliable
  per-fault hit rate.
- The retrieval baseline is TF-IDF, not a dense embedding retriever. The live RAG comparison uses the same Savant model
  on about 24k tokens of retrieved chunks, which is the fairer small-context comparison.
- The dashboard runs one job at a time and keeps job state in memory; restarting the server forgets a running call.
  It reads uploads as UTF-8 text, so binary captures (pcap, compressed logs) must be converted first.
- How long SubQ keeps a 3M-token prefix cached was not measured beyond the roughly 17 minutes between the starts of the two scale runs.

## License

MIT
