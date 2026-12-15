# Faultline demo run

Measured 2026-12-15 (CT), seed 7, `subq-savant-1.4`. Commands, from a clean checkout with `SUBQ_API_KEY` set:

```bash
faultline gen --scale 3M --out runs/scale
faultline pack runs/scale
faultline baseline runs/scale
faultline audit runs/scale
faultline audit runs/scale --rag
faultline audit runs/scale --out-name audit_run3.json   # repeats 3 to 5, same prompt
faultline audit runs/scale --out-name audit_run4.json
faultline audit runs/scale --out-name audit_run5.json
faultline baseline runs/scale --retriever embed      # needs pip install -e ".[embed]"
faultline audit runs/scale --rag --retriever embed
faultline eval runs/scale
faultline view runs/scale
```

The full outputs are in `docs/results/scale/`: `audit_run1` to `audit_run5` (`audit.json` is run 2, the recorded one), `audit_rag_embed`, `baseline_embed.json`,
`audit_rag`, `eval.json`, `report.md` and `report.html`. The default-size run is in `docs/results/default/`.

## Scores (report.md)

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

## One finding as Savant wrote it (run 2, scale)

Citations are `path:start-end`, checked by the scorer against the corpus. Quotes are Savant's.

### 1. PSU-B foldback under derated load resets the PB-300 PLC bridge

- Category: power; cause node node-03 at 2026-11-02T04:10:12Z; affects node-07, node-04 from 2026-11-03T14:07:30Z
- Mechanism: CHG-2291 switched node-03 from schedutil to performance; VX-2 5.2 documents up to 42 W during inference bursts versus a 22 W schedutil average. node-03 shares PS-1200 channel B with node-07 and node-08. As inlet ambient rose to 45.5 C, PS-1200 C.2 derates channel B from 72 W to about 60 W (3 % per degree above 40 C). A 5.42 A load step at 14:07:30 took the channel past that derated limit, driving foldback and a 10.91 V sag (C.2 says output can sag to 10.9 V for up to 2 ms). The PB-300 PMX-21 asserts brown-out below 11.1 V for more than 40 us; BOR holds off the watchdog kick thread, so the hardware watchdog reset the board and the next boot reported RESET_CAUSE=0x04 (PB-300 4.3). node-04's linectl saw the line-2 PLC feed go silent and held its outputs.
  - [cause] tickets/change_log.md:26-26: switch cpufreq governor schedutil -> performance to reach 30 fps on line 2 inspection model
  - [cause] logs/node-03/syslog.log:117-117: Reloaded cpufreq-tune.service (governor=performance).
  - [clause] docs/datasheets/VX-2_vision_module.md:165-165 (5.2): With the performance governor the module draws up to 42 W during inference bursts; with schedutil it averages 22 W.
  - [clause] docs/datasheets/PS-1200_power_shelf.md:263-263 (C.2): A load step that takes a channel past its derated limit drives that channel into foldback and its output can sag to 10.9 V for up to 2 ms before it recovers.
  - [link] logs/psu/psu-b.csv:1808-1808: 2026-11-03T14:07:30Z,B,10.91,5.42,59.1,45.5,3063
  - [link] logs/node-07/power.csv:1432-1432: 2026-11-03T14:07:30Z,10.97,4.98,3.29,0.91
  - [clause] docs/datasheets/PB-300_plc_bridge.md:190-190 (4.3): If BOR overlaps a kick interval the hardware watchdog resets the board and the next boot reports RESET_CAUSE=0x04.
  - [symptom] logs/node-07/dmesg.log:15-15: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/node-04/syslog.log:1071-1071: plc/line2 feed silent for 95 s, holding outputs
- Remediation:
  1. Revert node-03 to schedutil, or cap its performance-governor bursts while the PSU inlet is above 40 C.
  1. Rebalance nodes across PSU channels so channel B stays well below its derated limit (72 W down to about 60 W at 45 C).
  1. Add inlet-temperature-based load shedding and alarms on PS-1200 channels.
  1. Add ride-through or a wider brown-out margin on the PB-300 12 V input so short sags do not trip its watchdog.

## Same model, retrieved chunks only (scale RAG run)

Asked the same question over the 46 chunks a TF-IDF retriever returns for the operators' symptom questions, Savant
explains the same reset from the PB-300 manual but has no chunk that names the governor change or the shared feed:

### 2. Input voltage sag on the PB-300 bridge trips the watchdog and reports RESET_CAUSE=0x04

- Category: power; cause node node-07 at 2026-11-03T14:08:30Z; affects node-07 from 2026-11-03T14:08:30Z
- Mechanism: The PB-300's recommended input range is 11.4 V to 13.2 V. §4.3 documents that the PMX-21 asserts BOR when VIN falls below 11.1 V for more than 40 us; while BOR is asserted the watchdog kick thread is held off, and if BOR overlaps a kick interval the hardware watchdog resets the board with RESET_CAUSE=0x04. Thus the reported 0x04 watchdog resets on node-07 are the documented signature of brief input sags, not a software hang. The resets occurred on 2026-11-03 and again 2026-11-04, each followed by a boot with fieldbus resync, and the operator noted the line 2 PLC bridge had gone offline and reseated the cable.
  - [clause] docs/datasheets/PB-300_plc_bridge.md:188-188 (4.1): Input range 11.4 V to 13.2 V.
  - [clause] docs/datasheets/PB-300_plc_bridge.md:190-190 (4.3): Brown-out: the PMX-21 asserts BOR when VIN falls below 11.1 V for more than 40 us.
  - [clause] docs/datasheets/PB-300_plc_bridge.md:191-191 (4.4): RESET_CAUSE codes: 0x01 power-on, 0x02 software, 0x04 watchdog, 0x08 thermal.
  - [symptom] logs/node-07/dmesg.log:15-15: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/node-07/dmesg.log:19-19: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/node-07/syslog.log:1056-1056: boot complete, previous run ended with RESET_CAUSE=0x04, fieldbus resync started
  - [symptom] logs/node-07/syslog.log:1779-1779: boot complete, previous run ended with RESET_CAUSE=0x04, fieldbus resync started
  - [symptom] tickets/operator_notes.md:33-33: OPS-131 PLC bridge for line 2 went offline since yesterday afternoon, came back by itself. Cable reseated.
- Remediation:
  1. Measure VIN at the PB-300 input under load and confirm it stays within 11.4 V to 13.2 V and never sags below 11.1 V.
  1. Inspect and reseat the 12 V feed and connector; replace a marginal PSU or cable and add bulk capacitance or a UPS if load steps cause the sag.
  1. Do not power-cycle the PSU channel without notifying the line lead, per runbook §2.
  1. After repair, confirm dmesg no longer reports RESET_CAUSE=0x04 across at least one full duty cycle.

## Red herrings, as dismissed in run 2

## Dismissed as benign

- node-05 i2c2 EEPROM NAK at 0x50 (node-05): SKU-B units do not populate the configuration EEPROM on i2c2; the kernel NAK at boot is expected and harmless. [logs/node-05/dmesg.log:6 (7.4)]
- node-09 12 V rail low alert (node-09): node-09 is an EG-410 rev A, whose 12 V input-sense ADC reads 0.6 V low. The 11.44 V reading is really about 12.04 V and matches PSU-A output; no action should be taken on the raw reading. [logs/node-09/syslog.log:354 (9.2)]
- node-08 eth1 link down/up every 6 hours (node-08): eth1 is the maintenance VLAN port with no LLDP neighbour; the switch's port power-save scheduler power-cycles it every 6 hours and the host sees a 3 s link bounce. This is expected. [logs/node-08/links.jsonl:6 (8.2)]
- node-04 correctable ECC errors (node-04): The CX-7's ECC DRAM may log up to 20 correctable errors per day per board without action; node-04 logged only a handful over 72 hours and no uncorrectable error. [logs/node-04/dmesg.log:7 (8.2)]
- node-01 clocksource tsc marked unstable (node-01): On every boot the EG-410 kernel marks tsc unstable and switches to arch_sys_counter; this is expected on this SoC and has no effect on timekeeping. [logs/node-01/dmesg.log:14 (9.1)]
- PSU fans report 0 RPM at low inlet temperature (psu-a): Below 35 C inlet ambient the power shelf runs its fans in zero-RPM mode; 0 RPM is normal and only FAN_FAULT in STATUS_WORD indicates a fan failure. [logs/psu/psu-a.csv:2 (5.3)]

## Dashboard session (faultline ui)

Recorded 2026-12-15 (CT) on a copy of the default run (552,783 o200k tokens, 94 files), with the earlier audits and
scores loaded. Command:

```bash
faultline ui --run runs/ui-demo --port 8787     # first two questions
faultline ui --run runs/ui-demo2 --port 8787    # third question, recorded in docs/media/ui.mp4 and ui.gif
```

Three questions typed into the Ask box, each a live call over the whole bundle. The third was asked on a fresh copy of
the default run that also had the embedding baseline loaded, for the current recording. Answers with citations and the keyword
baseline's top chunks are in `docs/results/ui/`.

| Question | First token | Total | Prompt tokens (cached) | Output tokens | Cost | Citations that resolve |
|---|---|---|---|---|---|---|
| Which nodes on psu-b reset, what change came before the resets, and which document clause says that change is unsafe? | 77.0 s | 84.4 s | 560,582 (0) | 13,534 | $0.063 | 13 of 15 |
| Why are the node-02 meter frames corrupted after the RMA, and what in the bundle proves it? | 28.5 s | 38.7 s | 560,578 (560,512) | 2,774 | $0.007 | 7 of 7 |
| What changed on node-10 before the broker latency on node-04 and node-08, and which document clause does it violate? | 47.5 s | 51.9 s | 560,583 (0) | 4,969 | $0.059 | 9 of 9 |

The first answer names node-07 as the psu-b node that resets, ties it to CHG-2291 (node-03 governor to performance),
the node-03 and psu-b current rise, the 10.91 V foldback sags a minute before each watchdog reset, PB-300 section 4.3
and PS-1200 Appendix C.2. The two unresolved citations quote a real line with one digit wrong. The second answer names
the rev C carrier from the RMA, the CX-7 errata on J5 pin 11 driving RS-485 DE, the pinout change and the GPIO17
heartbeat overlay left in node-02's incident config.
The third names CHG-2305 lowering node-10's fan floor from min_pwm 40 to 20, the baseline and incident snapshots,
the fans settling at PWM 34, EG-410 section 6.4 (35 % minimum duty above 85 C), node-10 reaching 91.4 C with memory
throttle, and the ack latency on node-04 and node-08. The dashboard shows 53.4 s elapsed for that job; 51.9 s of it
is the SubQ call, the rest is the keyword search and citation checks.

One attempt at the second question before the recorded one ended with the stream closing after 66 s with no answer,
no usage block and no `[DONE]`. SubQ reported nothing for it, so its cost is unknown; the recorded attempt's prefix was
almost fully cached, which suggests the first one was processed. The client now retries that case once after 30 s.
