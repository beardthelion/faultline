# Faultline evaluation

Bundle: 94 files, 552,783 tokens (o200k_base), seed 7, density 0.5.

## Retrieval baseline (no model, TF-IDF over ~512-token chunks)

| top-k | query | evidence lines retrieved | faults fully evidenced | root-cause line retrieved |
|---|---|---|---|---|
| 4 | per fault query | 4/35 | 0/5 | 0/5 |
| 4 | generic query | 1/35 | 0/5 | 0/5 |
| 20 | per fault query | 6/35 | 0/5 | 0/5 |
| 20 | generic query | 4/35 | 0/5 | 0/5 |
| 50 | per fault query | 11/35 | 0/5 | 1/5 |
| 50 | generic query | 6/35 | 0/5 | 0/5 |

## Retrieval baseline (dense embeddings, BAAI/bge-small-en-v1.5 ONNX, same chunks)

| top-k | query | evidence lines retrieved | faults fully evidenced | root-cause line retrieved |
|---|---|---|---|---|
| 4 | per fault query | 2/35 | 0/5 | 0/5 |
| 4 | generic query | 0/35 | 0/5 | 0/5 |
| 20 | per fault query | 5/35 | 0/5 | 0/5 |
| 20 | generic query | 1/35 | 0/5 | 0/5 |
| 50 | per fault query | 7/35 | 0/5 | 0/5 |
| 50 | generic query | 3/35 | 0/5 | 0/5 |

## Savant, whole bundle in one prompt

| metric | value |
|---|---|
| faults found, originating change cited (recall) | 5/5 (100%) |
| partial: chain right, originating change not cited | 0  |
| findings reported / share tied to a planted fault | 5 / 100% |
| red herrings reported as faults | 0/6 |
| red herrings dismissed with a reason | 6/6 |
| ground-truth evidence lines cited | 29/35 |
| citations that resolve to real lines | 96/96 (100%) |
| quotes found at the cited lines | 78/78 |
| prompt / cached / output tokens | 561,081 / 0 / 65,758 |
| time to first token / total | 610.3 s / 690.6 s |
| cost at list price | $0.0890 |

| fault | finding | evidence cited | clause | cause | symptom |
|---|---|---|---|---|---|
| F1 | #1 PS-1200 channel B past thermal derating after node-03 governor change; foldback sags reset PB-300 and stall line 2 | 7/8 | yes | yes | yes |
| F2 | #2 SH-20 i2c1 switched to 400 kHz fast-mode by BSP 4.2.1 on a 310 pF harness; coolant probes go stale and latch the chiller | 6/7 | yes | yes | yes |
| F3 | #3 node-01 8 s watchdog tripped by eMMC foreground GC during 03:00 full snapshot plus logrotate | 6/6 | yes | yes | yes |
| F4 | #5 node-10 fan floor cut to 20 % leaves 34 % duty above 85 C; broker memory controller throttles | 5/7 | yes | yes | yes |
| F5 | #4 CX-7 rev C J5 pin 11 (GPIO17) still driven by heartbeat LED overlay after node-02 RMA, corrupting UART2 RS-485 | 5/7 | yes | yes | yes |

## Savant fed only the TF-IDF RAG chunks

| metric | value |
|---|---|
| faults found, originating change cited (recall) | 0/5 (0%) |
| partial: chain right, originating change not cited | 1 F3 |
| findings reported / share tied to a planted fault | 4 / 25% |
| red herrings reported as faults | 0/6 |
| red herrings dismissed with a reason | 1/6 |
| ground-truth evidence lines cited | 1/35 |
| citations that resolve to real lines | 68/68 (100%) |
| quotes found at the cited lines | 51/51 |
| prompt / cached / output tokens | 24,646 / 0 / 73,531 |
| time to first token / total | 830.9 s / 885.7 s |
| cost at list price | $0.0392 |

| fault | finding | evidence cited | clause | cause | symptom |
|---|---|---|---|---|---|
| F3 | #1 Gateway eMMC busy-time starvation from overlapping snapshot and logrotate | 1/6 | no | no | yes |

Missed: F1, F2, F4, F5.

## Savant fed only the embedding RAG chunks (same token budget)

| metric | value |
|---|---|
| faults found, originating change cited (recall) | 0/5 (0%) |
| partial: chain right, originating change not cited | 2 F4 F3 |
| findings reported / share tied to a planted fault | 3 / 67% |
| red herrings reported as faults | 0/6 |
| red herrings dismissed with a reason | 1/6 |
| ground-truth evidence lines cited | 3/35 |
| citations that resolve to real lines | 64/64 (100%) |
| quotes found at the cited lines | 44/44 |
| prompt / cached / output tokens | 23,946 / 0 / 30,586 |
| time to first token / total | 354.5 s / 416.5 s |
| cost at list price | $0.0177 |

| fault | finding | evidence cited | clause | cause | symptom |
|---|---|---|---|---|---|
| F3 | #3 Overlapping nightly snapshot and logrotate starve journald, tripping the EG-410 hardware watchdog | 1/6 | no | no | yes |
| F4 | #1 SH-20 BSP 4.2.1 update leaves coolant-inlet reads stale, destabilizing cooling and throttling the broker | 2/7 | no | no | no |

Missed: F1, F2, F5.

