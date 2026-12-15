# Faultline audit (rag-top8)

Model subq-savant-1.4, 23,842 prompt tokens (0 cached), 39,400 output tokens, 568.3 s, about $0.022.

Three independent root causes were found: a snapshotd cron moved into the logrotate hour on the node-01 gateway, which starved journald's 8 s watchdog and caused two hardware watchdog reboots; 12 V input sags on node-07's PB-300 PLC bridge, which the PMX-21 reports as RESET_CAUSE=0x04 watchdog resets; and corrupted I2C probe words on node-06, which published a stale coolant-inlet value and latched the chiller at full demand. Each is tied to a documented limit (the 8 s watchdog, PB-300 §4.3 brown-out behavior, and SH-20 §7.3 fast-mode bus-capacitance behavior). Other recurring messages are benign under the cited documents, while the shared broker ack-latency events on node-04/node-08 and the node-02 Modbus short frames have no broker/peer node or documented limit in the bundle and are not classified.

## Root causes

### 1. Snapshot cron moved into the logrotate hour, starving journald's 8 s watchdog on node-01

- Category: config_drift; cause node node-01 at 2026-11-03T03:00:00Z; affects node-01 from 2026-11-03T03:00:46.722Z
- Mechanism: The baseline cron ran 'snapshotd --full' at 02:00, clear of the 03:00 logrotate job. The incident config runs it at 03:00, the same minute as 'logrotate --force /etc/logrotate.conf'. On 2026-11-04 the full 1.8 GB snapshot started at 03:00:01 and logrotate began rotating and compressing 41 logs at 03:00:02. Both are heavy eMMC writers, and the EM-64 performs background operations while the host is idle with finite write throughput (Appendix B, B.1-B.2). journald was blocked long enough to miss its 8 s watchdog (timeout_s: 8), and the EG-410 hardware watchdog, no longer serviced, reset the board 44 s after the cron collision; the same 03:00 pattern occurred on 2026-11-03.
  - [cause] config/baseline/node-01.yaml:24-24: 0 2 * * * snapshotd --full
  - [cause] config/incident/node-01.yaml:24-24: 0 3 * * * snapshotd --full
  - [link] config/incident/node-01.yaml:23-23: 0 3 * * * logrotate --force /etc/logrotate.conf
  - [clause] config/incident/node-01.yaml:12-12: timeout_s: 8
  - [symptom] logs/node-01/syslog.log:783-783: systemd-journald.service: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:784-784: hardware watchdog not serviced, resetting board
  - [link] logs/node-01/syslog.log:1429-1429: full snapshot started (estimated 1.8 GB)
  - [link] logs/node-01/syslog.log:1430-1430: rotating 41 logs, compressing
  - [symptom] logs/node-01/syslog.log:1431-1431: systemd-journald.service: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:1432-1432: hardware watchdog not serviced, resetting board
  - [link] docs/datasheets/EM-64_emmc.md:179-181 (Appendix B, B.1-B.3): BKOPS is enabled by default and runs while the host is idle.
  - [symptom] tickets/operator_notes.md:50-50: OPS-136 gateway node-01 was found rebooted again this morning
  - [clause] docs/runbooks/fleet_runbook.md:14-14 (§1): Escalate to tier 2 after two unexplained reboots of the same node in 24 h.
- Remediation:
  1. Move the snapshotd cron back to 02:00, or to another hour that never overlaps the 03:00 logrotate job, and stagger other eMMC-heavy cron jobs.
  1. Serialize snapshot and logrotate with a shared lock or systemd timer dependencies, and run them with ionice/nice.
  1. Keep the 8 s watchdog but add monitoring for journald watchdog misses and eMMC I/O latency.
  1. Verify no further reboots for 24 h before closing the ticket, per runbook §1.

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

### 3. Corrupted I2C probe words publish a stale coolant inlet and latch chiller demand on node-06

- Category: other; cause node node-06 at 2026-11-03T23:12:05.475Z; affects node-06 from 2026-11-03T23:12:05.475Z
- Mechanism: Each TS-117 probe answers with a 16-bit word plus CRC-8 (§7.2). SH-20 §7.3 states that fast-mode I2C is only supported with total bus capacitance below 150 pF; above that the rise time exceeds 300 ns, probe words arrive corrupted and fail CRC, the firmware retries three times and then publishes the channel with the stale flag set, and standard-mode should be used for harnesses longer than 1 m. The coolant_inlet channel therefore went stale, and loopctl forced valve V2 to 100 % and latched chiller demand instead of treating the stale reading as an alarm. The operator later found valve V2 fully open and the chiller at full demand for no reason.
  - [clause] docs/datasheets/SH-20_sensor_hub.md:169-169 (7.2): Each TS-117 probe answers with a 16-bit word plus CRC-8.
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): Fast-mode is supported only with total bus capacitance below 150 pF.
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): probe words arrive corrupted and fail CRC, the firmware retries three times and then publishes the channel with the stale flag set
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): Use standard-mode for harnesses longer than 1 m.
  - [symptom] logs/node-06/syslog.log:1339-1339: coolant_inlet input stale for 4 cycles, valve V2 forced 100 %, chiller demand latched
  - [symptom] tickets/operator_notes.md:46-46: OPS-134 cooling loop on line 2 ran chiller at full demand for no reason, valve V2 found fully open
- Remediation:
  1. Run i2c1 in standard-mode (100 kHz) for harnesses longer than 1 m, per SH-20 §7.3, or shorten and shield the harness.
  1. Measure total bus capacitance and pull-ups; add a bus buffer or isolator if the capacitance cannot be reduced below 150 pF.
  1. Change loopctl to alarm on the stale flag instead of forcing valve V2 to 100 %, and add an independent over-temperature or flow trip.
  1. Monitor TS-117 CRC error counters and stale-flag events per channel.

## Timeline

- 2026-11-01T22:00:00Z node-01 [condition] Baseline capture shows snapshotd at 02:00, clear of the 03:00 logrotate job.
- 2026-11-03T03:00:00Z node-01 [change] snapshotd is now scheduled at 03:00, colliding with logrotate (confirmed by the later incident capture).
- 2026-11-03T03:00:46.722Z node-01 [symptom] journald misses its 8 s watchdog.
- 2026-11-03T03:00:48.736Z node-01 [symptom] Hardware watchdog resets the gateway.
- 2026-11-03T14:08:30Z node-07 [symptom] PB-300 reports RESET_CAUSE=0x04.
- 2026-11-03T14:09:10.450Z node-07 [symptom] PLC bridge boots and resynchronises the fieldbus.
- 2026-11-03T16:02:00Z node-07 [symptom] Operator notes the line 2 PLC bridge had gone offline and reseats the cable.
- 2026-11-03T23:12:05.475Z node-06 [symptom] Stale coolant inlet forces valve V2 to 100 % and latches chiller demand.
- 2026-11-03T23:30:00Z node-06 [symptom] Operator finds valve V2 fully open and the chiller at full demand.
- 2026-11-04T03:00:01.207Z node-01 [condition] Full 1.8 GB snapshot starts.
- 2026-11-04T03:00:02.214Z node-01 [condition] logrotate starts rotating and compressing 41 logs.
- 2026-11-04T03:00:48.536Z node-01 [symptom] Second hardware watchdog reset.
- 2026-11-04T04:00:00Z node-01 [symptom] Operator records OPS-136: gateway found rebooted again.
- 2026-11-04T14:21:00Z node-07 [symptom] Second PB-300 RESET_CAUSE=0x04 reset.
- 2026-11-04T14:21:40.500Z node-07 [symptom] Second PLC bridge boot with fieldbus resync.
- 2026-11-05T00:00:00Z node-01 [condition] Incident config capture confirms the 03:00 snapshotd cron.

## Dismissed as benign

- mDNS multicast blocked by UFW on eth0 (node-01): UDP 5353 multicast DNS from other 10.20.9.x hosts is dropped by the host firewall; no monitored service uses mDNS and the same line appears on every node. It is firewall noise, not a link or service failure. [logs/node-01/syslog.log:792]
- nf_conntrack helper-assignment notice (node-02): Kernel informational notice that the automatic conntrack helper assignment default was disabled for security; it does not indicate packet loss or a hardware fault. [logs/node-02/syslog.log:1263]
- rsyslog imjournal rate-limiting drops (node-01): rsyslog's internal rate limiter discards repeated journal messages; it is a logging-pipeline condition, not a node failure, although it reduces forensic completeness. [logs/node-01/syslog.log:889]
- EXT4 maximal mount count warning (node-02): Routine filesystem maintenance reminder (also seen on node-07); e2fsck is recommended at the next mount, not an incident. [logs/node-02/syslog.log:1272]
- DHCP address churn on eth1 (node-01): eth1 is the maintenance VLAN (VLAN 99) explicitly configured for DHCP, so changing 10.99.0.x leases are expected. [logs/node-01/syslog.log:787; config/incident/node-01.yaml:20]
- Chrony source selections with millisecond offsets (node-01): All selected-source offsets are a few milliseconds, far below the runbook's 50 ms limit. [logs/node-01/syslog.log:1425; docs/runbooks/fleet_runbook.md:11 (§1)]
