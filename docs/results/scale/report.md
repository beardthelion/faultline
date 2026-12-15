# Faultline evaluation

Bundle: 94 files, 3,040,884 tokens (o200k_base), seed 7, density 3.1239.

## Retrieval baseline (no model, TF-IDF over ~512-token chunks)

| top-k | query | evidence lines retrieved | faults fully evidenced | root-cause line retrieved |
|---|---|---|---|---|
| 4 | per fault query | 4/35 | 0/5 | 0/5 |
| 4 | generic query | 1/35 | 0/5 | 0/5 |
| 20 | per fault query | 8/35 | 0/5 | 1/5 |
| 20 | generic query | 4/35 | 0/5 | 0/5 |
| 50 | per fault query | 9/35 | 0/5 | 1/5 |
| 50 | generic query | 5/35 | 0/5 | 0/5 |

## Retrieval baseline (dense embeddings, BAAI/bge-small-en-v1.5 ONNX, same chunks)

| top-k | query | evidence lines retrieved | faults fully evidenced | root-cause line retrieved |
|---|---|---|---|---|
| 4 | per fault query | 2/35 | 0/5 | 0/5 |
| 4 | generic query | 0/35 | 0/5 | 0/5 |
| 20 | per fault query | 3/35 | 0/5 | 0/5 |
| 20 | generic query | 1/35 | 0/5 | 0/5 |
| 50 | per fault query | 3/35 | 0/5 | 0/5 |
| 50 | generic query | 1/35 | 0/5 | 0/5 |

## Savant, whole bundle in one prompt

| metric | value |
|---|---|
| faults found, originating change cited (recall) | 5/5 (100%) |
| partial: chain right, originating change not cited | 0  |
| findings reported / share tied to a planted fault | 5 / 100% |
| red herrings reported as faults | 0/6 |
| red herrings dismissed with a reason | 6/6 |
| ground-truth evidence lines cited | 24/35 |
| citations that resolve to real lines | 86/86 (100%) |
| quotes found at the cited lines | 63/63 |
| prompt / cached / output tokens | 3,081,410 / 3,081,344 / 53,185 |
| time to first token / total | 534.6 s / 623.7 s |
| cost at list price | $0.0574 |

| fault | finding | evidence cited | clause | cause | symptom |
|---|---|---|---|---|---|
| F1 | #1 PSU-B foldback under derated load resets the PB-300 PLC bridge | 5/8 | yes | yes | no |
| F2 | #2 BSP 4.2.1 ran SH-20 i2c1 at 400 kHz on a 310 pF harness, staling coolant readings and latching the chiller | 6/7 | yes | yes | yes |
| F3 | #3 node-01's 8 s watchdog is shorter than the EM-64 eMMC busy time during the 03:00 snapshot+logrotate burst | 4/6 | yes | yes | yes |
| F4 | #4 node-10 fan floor of 34 % is below the required 35 %, causing memory-controller thermal throttle and broker latency | 5/7 | yes | yes | yes |
| F5 | #5 CX-7 rev C swap kept the GPIO17 heartbeat overlay, toggling UART2 RS-485 DE and corrupting meter replies | 4/7 | yes | yes | yes |

## Savant fed only the TF-IDF RAG chunks

| metric | value |
|---|---|
| faults found, originating change cited (recall) | 1/5 (20%) |
| partial: chain right, originating change not cited | 0  |
| findings reported / share tied to a planted fault | 3 / 33% |
| red herrings reported as faults | 0/6 |
| red herrings dismissed with a reason | 0/6 |
| ground-truth evidence lines cited | 4/35 |
| citations that resolve to real lines | 60/60 (100%) |
| quotes found at the cited lines | 44/44 |
| prompt / cached / output tokens | 23,842 / 0 / 39,400 |
| time to first token / total | 448.6 s / 568.3 s |
| cost at list price | $0.0221 |

| fault | finding | evidence cited | clause | cause | symptom |
|---|---|---|---|---|---|
| F3 | #1 Snapshot cron moved into the logrotate hour, starving journald's 8 s watchdog on node-01 | 4/6 | no | yes | yes |

Missed: F1, F2, F4, F5.

## Savant fed only the embedding RAG chunks (same token budget)

| metric | value |
|---|---|
| faults found, originating change cited (recall) | 0/5 (0%) |
| partial: chain right, originating change not cited | 1 F3 |
| findings reported / share tied to a planted fault | 3 / 33% |
| red herrings reported as faults | 0/6 |
| red herrings dismissed with a reason | 1/6 |
| ground-truth evidence lines cited | 1/35 |
| citations that resolve to real lines | 42/42 (100%) |
| quotes found at the cited lines | 32/32 |
| prompt / cached / output tokens | 22,990 / 0 / 48,524 |
| time to first token / total | 760.3 s / 810.1 s |
| cost at list price | $0.0266 |

| fault | finding | evidence cited | clause | cause | symptom |
|---|---|---|---|---|---|
| F3 | #2 Watchdog starvation during overlapping logrotate and snapshotd I/O on node-01 | 1/6 | no | no | yes |

Missed: F1, F2, F4, F5.

## Repeated full-context runs (same bundle, same prompt)

| file | started (UTC) | F1 | F2 | F3 | F4 | F5 | red herrings flagged |
|---|---|---|---|---|---|---|---|
| audit_run1.json | 2026-12-15T18:20:24Z | partial | found | found | found | found | none |
| audit_run2.json | 2026-12-15T18:37:43Z | found | found | found | found | found | none |
| audit_run3.json | 2026-12-15T20:06:49Z | found | found | found | found | found | none |
| audit_run4.json | 2026-12-15T20:20:19Z | found | found | found | found | found | none |
| audit_run5.json | 2026-12-15T20:30:46Z | found | found | found | found | found | none |

Aggregate over 5 runs: 24/25 fault finds, 1 partial, 4 of 5 runs found all five; red herrings reported as faults 0/30; citations resolving 432/432; first token 534.6 to 731.9 s (median 566.0); total 623.7 to 810.1 s; 3 of 5 runs hit the prompt cache; cost $0.8500 for all runs.

| fault | found | partial | missed |
|---|---|---|---|
| F1 | 4/5 | 1/5 | 0/5 |
| F2 | 5/5 | 0/5 | 0/5 |
| F3 | 5/5 | 0/5 | 0/5 |
| F4 | 5/5 | 0/5 | 0/5 |
| F5 | 5/5 | 0/5 | 0/5 |

| file | found | partial | findings | red herrings flagged | citations resolve | evidence cited | prompt / cached / output | first token / total | cost |
|---|---|---|---|---|---|---|---|---|---|
| audit_run1.json | 4/5 | 1 F1 | 5 | 0/6 | 91/91 | 27/35 | 3,081,410 / 0 / 48,838 | 566.0 s / 669.4 s | $0.3326 |
| audit_run2.json | 5/5 | 0  | 5 | 0/6 | 86/86 | 24/35 | 3,081,410 / 3,081,344 / 53,185 | 534.6 s / 623.7 s | $0.0574 |
| audit_run3.json | 5/5 | 0  | 5 | 0/6 | 82/82 | 23/35 | 3,081,410 / 0 / 64,824 | 731.9 s / 810.1 s | $0.3406 |
| audit_run4.json | 5/5 | 0  | 5 | 0/6 | 79/79 | 27/35 | 3,081,410 / 3,081,344 / 57,720 | 544.5 s / 626.1 s | $0.0597 |
| audit_run5.json | 5/5 | 0  | 5 | 0/6 | 94/94 | 27/35 | 3,081,410 / 3,081,344 / 57,914 | 608.0 s / 690.4 s | $0.0598 |

