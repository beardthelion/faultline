# Faultline audit (rag-embed-budget23444)

Model subq-savant-1.4, 23,946 prompt tokens (0 cached), 30,586 output tokens, 416.5 s, about $0.018.

The dominant incident is a node-05 BSP 4.2.1 update that left coolant-inlet reads stale, destabilizing node-06's cooling loop and driving node-10's broker into thermal throttling with 2310 ms pubq acks. Two separate watchdog incidents reset node-07 (silencing plc/line2 to node-04) and node-01 (nightly snapshot/logrotate overlap). No datasheet, manual, errata or runbook excerpts were retrieved, so manual_clause fields are empty; limits are quoted from the log lines that state them.

## Root causes

### 1. SH-20 BSP 4.2.1 update leaves coolant-inlet reads stale, destabilizing cooling and throttling the broker

- Category: config_drift; cause node node-05 at 2026-11-02T09:31:04.848Z; affects node-06, node-10, node-04, node-08 from 2026-11-02T11:12:00.240Z
- Mechanism: node-05 was running the baseline BSP 4.1.7; at 09:31 it installed sh20-bsp 4.2.1 and rebooted. On the SH-20 i2c1 coolant-inlet sensor bus, envd then exhausted 3/3 CRC retries and published stale values. Topology routes env/coolant_inlet to node-06's cooling-loop controller; its valve V2/coolant_inlet logs swing from 30.6 C to 14.5 C, consistent with the loop tracking bad inlet data. With the loop mis-tracking, node-10's EG-410 reached the logged thermal limit tj 86 C and engaged memc throttle level 2, slowing the 10.20.0.10:8883 broker; node-08 and node-04 pubq clients then saw 2310 ms acks and shed QoS0 frames.
  - [cause] config/baseline/node-05.yaml:9-9: bsp_version: 4.1.7
  - [cause] logs/node-05/syslog.log:41-41: installed sh20-bsp 4.2.1, rebooting
  - [link] config/baseline/node-05.yaml:21-21: devices: [ts117@0x48, ts117@0x49, ts117@0x4a, ts117@0x4b]
  - [symptom] logs/node-05/syslog.log:45-45: ch1 coolant_inlet crc retry exhausted (3/3), publishing with stale flag
  - [link] config/topology.json:49-49: "from": "node-05",
  - [link] config/topology.json:51-51: "topic": "env/coolant_inlet"
  - [link] logs/node-06/syslog.log:101-101: valve V2 52 %, coolant_inlet 30.6 C
  - [link] logs/node-06/syslog.log:106-106: valve V2 19 %, coolant_inlet 14.5 C
  - [clause] logs/node-10/dmesg.log:9-9: eg410-thermal: tj 86 C, memc throttle level 2 engaged
  - [link] config/topology.json:44-44: "10.20.0.10": "node-10"
  - [symptom] logs/node-08/syslog.log:193-193: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
  - [symptom] logs/node-04/syslog.log:202-202: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
- Remediation:
  1. Roll node-05 back to sh20-bsp 4.1.7 or a fixed BSP and validate i2c1 CRC on the ts117 coolant-inlet sensors.
  1. Add a stale-value fail-safe for coolant_inlet so node-06 holds a safe valve position instead of tracking stale data.
  1. Recheck node-06 loop tuning and node-10 thermal headroom after the sensor path is restored.

### 2. PB-300 watchdog reset from fieldbus timing overrun silences PLC feed to line controller A

- Category: race; cause node node-07 at 2026-11-03T14:08:30.000Z; affects node-04 from 2026-11-03T14:09:15.485Z
- Mechanism: node-07's plcbridge stopped servicing the PB-300 hardware watchdog; dmesg records the last reset as watchdog-driven RESET_CAUSE=0x04 at 14:08:30, and plcbridge came back at 14:09:10 with a fieldbus resync. node-07 is the plc/line2 source for node-04, whose linectl saw the feed silent for 95 s and held outputs. The node later logged a fieldbus cycle overrun of 41 ms against a 20 ms limit, supporting a fieldbus timing trigger for the hang.
  - [cause] logs/node-07/dmesg.log:8-8: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [link] logs/node-07/syslog.log:181-181: boot complete, previous run ended with RESET_CAUSE=0x04, fieldbus resync started
  - [link] config/topology.json:69-69: "from": "node-07",
  - [link] config/topology.json:71-71: "topic": "plc/line2"
  - [symptom] logs/node-04/syslog.log:176-176: plc/line2 feed silent for 95 s, holding outputs
  - [link] logs/node-07/syslog.log:180-180: fieldbus cycle ok (175 ms)
  - [clause] logs/node-07/syslog.log:185-185: fieldbus cycle overrun 41 ms (limit 20 ms)
  - [symptom] logs/node-07/dmesg.log:10-10: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
- Remediation:
  1. Inspect node-07 PB-300 fieldbus timing and plcbridge logs around 14:06-14:08; update or replace plcbridge if the overrun repeats.
  1. Give node-04 a heartbeat-loss fail-safe that records the last good plc/line2 frame and alarms on hold-output events.
  1. Replace node-07 if watchdog RESET_CAUSE=0x04 recurs after fieldbus timing is corrected.

### 3. Overlapping nightly snapshot and logrotate starve journald, tripping the EG-410 hardware watchdog

- Category: race; cause node node-01 at 2026-11-03T03:00:01.407Z; affects node-01 from 2026-11-03T03:00:37.000Z
- Mechanism: At 03:00 snapshotd starts a full 1.8 GB snapshot and logrotate begins rotating and compressing 41 logs. The resulting I/O/CPU contention blocks snapshotd for more than 8 s; systemd-journald hits its 8 s watchdog limit and the eg410 hardware watchdog is not serviced, resetting the board at 03:00:48. The same overlap recurs at 03:00 on 2026-11-04.
  - [cause] logs/node-01/syslog.log:122-122: full snapshot started (estimated 1.8 GB)
  - [cause] logs/node-01/syslog.log:123-123: rotating 41 logs, compressing
  - [symptom] logs/node-01/dmesg.log:7-7: INFO: task snapshotd:2231 blocked for more than 8 seconds.
  - [clause] logs/node-01/syslog.log:124-124: systemd-journald.service: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:125-125: hardware watchdog not serviced, resetting board
  - [symptom] logs/node-01/dmesg.log:8-8: Booting Linux on physical CPU 0x0
  - [symptom] logs/node-01/syslog.log:241-241: hardware watchdog not serviced, resetting board
- Remediation:
  1. Move logrotate off the 03:00 snapshot window or serialize the two jobs.
  1. Cap snapshot I/O with ionice or a cgroup and raise the journald watchdog above the worst-case snapshot stall.
  1. Ensure the hardware watchdog is kicked by a critical-path service or use a longer timeout that covers full snapshots.

## Timeline

- 2026-11-02T09:31:04.848Z node-05 [change] sh20-bsp 4.2.1 installed; node reboots
- 2026-11-02T11:12:00.240Z node-05 [symptom] coolant_inlet CRC retries exhausted; stale values published
- 2026-11-03T02:01:43.095Z node-06 [symptom] cooling loop logs coolant_inlet 30.6 C
- 2026-11-03T03:00:01.407Z node-01 [change] full snapshot starts
- 2026-11-03T03:00:02.414Z node-01 [change] logrotate begins rotating and compressing 41 logs
- 2026-11-03T03:00:37.000Z node-01 [symptom] snapshotd blocked for more than 8 seconds
- 2026-11-03T03:00:46.722Z node-01 [symptom] journald watchdog timeout against 8 s limit
- 2026-11-03T03:00:48.736Z node-01 [symptom] hardware watchdog resets board
- 2026-11-03T04:12:00.799Z node-06 [symptom] cooling loop logs coolant_inlet 14.5 C
- 2026-11-03T14:06:23.957Z node-07 [condition] fieldbus cycle logged at 175 ms
- 2026-11-03T14:08:30.000Z node-07 [condition] PB-300 watchdog reset, RESET_CAUSE=0x04
- 2026-11-03T14:09:15.485Z node-04 [symptom] plc/line2 feed silent 95 s; outputs held
- 2026-11-03T14:52:10.510Z node-07 [condition] fieldbus cycle overrun 41 ms against 20 ms limit
- 2026-11-03T18:51:00.000Z node-10 [symptom] tj 86 C; memc throttle level 2 engaged
- 2026-11-03T19:14:02.494Z node-08 [symptom] pubq ack latency 2310 ms; QoS0 frames shed
- 2026-11-03T20:01:00.220Z node-04 [symptom] pubq ack latency 2310 ms; QoS0 frames shed
- 2026-11-03T21:40:00.000Z node-10 [condition] thermal throttle released at tj 79 C
- 2026-11-04T03:00:48.536Z node-01 [symptom] hardware watchdog reset repeats
- 2026-11-04T14:21:00.000Z node-07 [condition] PB-300 watchdog reset repeats
- 2026-11-04T15:12:00.640Z node-05 [symptom] coolant_inlet CRC stale publish repeats

## Dismissed as benign

- nf_conntrack helper-assignment notice (node-05): Informational kernel security default; automatic conntrack helper assignment being off is not a fault. [logs/node-05/syslog.log:30]
- Blocked mDNS traffic on UDP 5353 (node-08): UFW policy drop for multicast DNS; expected firewall noise rather than a node failure. [logs/node-08/syslog.log:204]
- imjournal rate-limit message loss (node-06): Log-shipping backpressure; messages are lost in journald, not in the control path. [logs/node-06/syslog.log:93]
- perf sample-rate auto-tuning (node-01): Kernel lowers perf sampling rate after a long interrupt; this is self-tuning, not a hardware fault. [logs/node-01/dmesg.log:10]
- EXT4 maximal mount count warning (node-07): Routine fsck recommendation; it appears after the watchdog reset and is not its cause. [logs/node-07/syslog.log:184]
- SSH key-exchange connection closed (node-06): Remote peer closed during key exchange; common transient or scan noise, not a node fault. [logs/node-06/syslog.log:263]
- chronyd forward time jump (node-05): Clock step after time-source correction; not tied to the sensor CRC failures. [logs/node-05/syslog.log:36]
- USB descriptor read error -71 (node-08): Isolated USB enumeration error with no subsequent camingest failure in the retrieved lines; not tied to a root cause. [logs/node-08/syslog.log:280]
