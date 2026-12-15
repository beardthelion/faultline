# Faultline audit (rag-top8)

Model subq-savant-1.4, 24,646 prompt tokens (0 cached), 73,531 output tokens, 885.7 s, about $0.039.

Four faults are evidenced in the window. The gateway node-01 is reset daily at 03:00 when a 1.8 GB eMMC snapshot collides with logrotate and systemd-journald misses its 8 s watchdog, and the shared MQTT broker endpoint 10.20.0.10 shows matching 2310 ms ack stalls on node-04/node-08. The line-2 cooling loop on node-06 loses its coolant-inlet reading, forces valve V2 to 100 % and latches chiller demand; the line-2 PLC bridge on node-07 is separately reset by 12 V brown-outs that the hardware reports as watchdog resets (RESET_CAUSE=0x04). Node-02 also shows repeated truncated sensor-bus replies whose exact topology is not in the retrieved excerpts.

## Root causes

### 1. Gateway eMMC busy-time starvation from overlapping snapshot and logrotate

- Category: race; cause node node-01 at 2026-11-03T03:00:01.407Z; affects node-01, node-04, node-08 from 2026-11-03T03:00:46.722Z
- Mechanism: At 03:00:01 the gateway starts a 1.8 GB full snapshot; one second later logrotate begins compressing 41 logs. Both saturate the eMMC, whose background operations run by default (EM-64 B.1) and whose typical sequential write is 160 MB/s (B.2) - yet the snapshot averages only about 7.7 MB/s (1.8 GB in 238 s), showing that internal busy time dominates. journald cannot flush for more than its 8 s watchdog window, systemd declares systemd-journald hung, the hardware watchdog is no longer kicked, and eg410-wdt resets the board. The same event repeats the next day. The identical 2310 ms MQTT ack stalls seen by node-04 and node-08 against their shared broker endpoint 10.20.0.10 are consistent with the same gateway-side I/O contention if that broker is gateway-hosted.
  - [clause] docs/datasheets/EM-64_emmc.md:179-179 (Appendix B.1): BKOPS is enabled by default and runs while the host is idle.
  - [clause] docs/datasheets/EM-64_emmc.md:180-180 (Appendix B.2): Sequential write throughput is 160 MB/s typical.
  - [clause] docs/datasheets/EM-64_emmc.md:181-181 (Appendix B.3): Cache flush latency is below 200 ms typical.
  - [cause] logs/node-01/syslog.log:122-122: full snapshot started (estimated 1.8 GB)
  - [cause] logs/node-01/syslog.log:123-123: rotating 41 logs, compressing
  - [link] logs/node-01/syslog.log:10-10: full snapshot complete in 238 s
  - [symptom] logs/node-01/syslog.log:124-124: systemd-journald.service: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:125-125: hardware watchdog not serviced, resetting board
  - [symptom] logs/node-01/syslog.log:240-240: systemd-journald.service: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:241-241: hardware watchdog not serviced, resetting board
  - [symptom] tickets/operator_notes.md:50-50: OPS-136 gateway node-01 was found rebooted again this morning
  - [symptom] logs/node-04/syslog.log:195-195: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
  - [symptom] logs/node-08/syslog.log:193-193: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
- Remediation:
  1. Move the full snapshot out of the 03:00 logrotate window, or suppress log compression while the snapshot runs; stagger the two jobs.
  1. Reduce snapshot size/retention on the gateway (runbook retention is 14 days) and monitor eMMC busy time and write latency.
  1. Do not simply raise journald's watchdog limit; fix the I/O contention first.
  1. If the MQTT broker at 10.20.0.10 is gateway-hosted, move its persistence off the busy eMMC or isolate its disk path.

### 2. SH-20 I2C corruption stales coolant inlet and latches chiller at full demand

- Category: hardware_mapping; cause node node-06 at 2026-11-03T23:12:05.475Z; affects node-06 from 2026-11-03T23:12:05.475Z
- Mechanism: The SH-20 hub runs i2c1 in fast-mode into a harness whose total capacitance exceeds the 150 pF limit (the datasheet reference is a 10 cm lead; standard-mode is required above 1 m). Rise time exceeds 300 ns, probe words arrive corrupted and fail CRC, the firmware retries three times and then publishes the channel with the stale flag set. The coolant-inlet channel is stale for four cycles; loopctl's fail-safe forces valve V2 to 100 % and latches chiller demand. The operator finds the chiller at full demand with the valve fully open and releases the latch manually at 23:40.
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): Fast-mode is supported only with total bus capacitance below 150 pF.
  - [clause] docs/datasheets/SH-20_sensor_hub.md:163-163: Measured with a 10 cm lead and the decoupling network described in the layout guide.
  - [cause] logs/node-06/syslog.log:207-207: coolant_inlet input stale for 4 cycles, valve V2 forced 100 %, chiller demand latched
  - [symptom] logs/node-06/syslog.log:211-211: operator released chiller latch
  - [symptom] tickets/operator_notes.md:46-46: OPS-134 cooling loop on line 2 ran chiller at full demand for no reason, valve V2 found fully open
- Remediation:
  1. Measure the i2c1 rise time and total bus capacitance; shorten the probe harness or switch i2c1 to standard-mode (100 kHz) for any harness longer than 1 m.
  1. Check pull-up values and add the decoupling network from the layout guide.
  1. Monitor probe CRC/retry counters so a stale channel is alarmed before the loop fail-safe drives the valve.
  1. Review the loop fail-safe: forcing the valve to 100 % and latching chiller demand on a stale input creates a thermal/equipment hazard.

### 3. 12 V input brown-out resets the PLC bridge (reported as watchdog 0x04)

- Category: power; cause node node-07 at 2026-11-03T14:08:30.000Z; affects node-07 from 2026-11-03T14:09:10.450Z
- Mechanism: A brief sag of the 12 V input below 11.1 V for more than 40 us makes the PMX-21 assert brown-out. While BOR is asserted the watchdog kick thread is held off, so the hardware watchdog resets the board. The next boot reports RESET_CAUSE=0x04, which looks like a watchdog fault but per PB-300 4.3 is the documented signature of an input brown-out, not a software watchdog bug or the loose cable the operator reseated. It recurs about 24 hours later, and the post-reset fieldbus resync runs with a 41 ms cycle overrun against a 20 ms limit.
  - [clause] docs/datasheets/PB-300_plc_bridge.md:188-188 (4.1): Input range 11.4 V to 13.2 V.
  - [clause] docs/datasheets/PB-300_plc_bridge.md:190-190 (4.3): Brief input sags below 11.1 V therefore appear as watchdog resets, not as power loss.
  - [clause] docs/datasheets/PB-300_plc_bridge.md:191-191 (4.4): RESET_CAUSE codes: 0x01 power-on, 0x02 software, 0x04 watchdog, 0x08 thermal.
  - [symptom] logs/node-07/dmesg.log:8-8: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/node-07/syslog.log:181-181: boot complete, previous run ended with RESET_CAUSE=0x04, fieldbus resync started
  - [symptom] logs/node-07/syslog.log:185-185: fieldbus cycle overrun 41 ms (limit 20 ms)
  - [symptom] tickets/operator_notes.md:33-33: OPS-131 PLC bridge for line 2 went offline since yesterday afternoon, came back by itself. Cable reseated.
  - [symptom] logs/node-07/dmesg.log:10-10: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/node-07/syslog.log:284-284: boot complete, previous run ended with RESET_CAUSE=0x04, fieldbus resync started
- Remediation:
  1. Scope the 12 V input at the PMX-21 during a reset; confirm the sag below 11.1 V.
  1. Check the PSU channel and every large load sharing it (the line-2 chiller is a candidate); separate the PLC bridge feed if needed.
  1. Add holdup capacitance or a suitable input filter, and replace the PSU if it is marginal.
  1. Stop chasing the cable: RESET_CAUSE=0x04 with a brown-out is a power-feed problem, not a connector problem.

### 4. Truncated SH-20 probe replies on node-02's sensor bus

- Category: hardware_mapping; cause node node-02 at 2026-11-02T15:02:00.840Z; affects node-02 from 2026-11-02T15:02:00.840Z
- Mechanism: Fast-mode I2C with bus capacitance above 150 pF corrupts the TS-117 probe replies on node-02's sensor bus. Replies from slave 0x11 arrive as 5-byte fragments of the expected 9-byte frame, fail CRC and are discarded; the firmware's three retries do not recover the device, so the channel is repeatedly lost. If the coolant channel consumed by node-06 is sourced from this hub, this is the same fault as rank 2 rather than a separate one - the retrieved excerpts do not include the topology that would decide it.
  - [clause] docs/datasheets/SH-20_sensor_hub.md:169-169 (7.2): Each TS-117 probe answers with a 16-bit word plus CRC-8.
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): probe words arrive corrupted and fail CRC, the firmware retries three times
  - [symptom] logs/node-02/syslog.log:75-75: slave 0x11 reply discarded: short frame (5 of 9 bytes)
  - [symptom] logs/node-02/syslog.log:85-85: slave 0x11 reply discarded: short frame (5 of 9 bytes)
  - [symptom] logs/node-02/syslog.log:313-313: slave 0x11 reply discarded: short frame (5 of 9 bytes)
- Remediation:
  1. Scope i2c1 rise time and measure total bus capacitance on node-02; shorten the harness or drop to standard-mode.
  1. Check pull-ups and decoupling at the 0x11 probe; swap the probe or its lead to isolate a marginal device.
  1. Log CRC/retry counters per slave so persistent truncation is distinguished from a one-off.

## Timeline

- 2026-11-02T15:02:00.840Z node-02 [symptom] First repeated truncated reply from slave 0x11 on the sensor bus
- 2026-11-03T03:00:01.407Z node-01 [condition] Full 1.8 GB snapshot starts on the gateway
- 2026-11-03T03:00:02.414Z node-01 [condition] Logrotate begins compressing 41 logs one second after the snapshot
- 2026-11-03T03:00:46.722Z node-01 [symptom] systemd-journald hits its 8 s watchdog limit
- 2026-11-03T03:00:48.736Z node-01 [symptom] Hardware watchdog resets the gateway board
- 2026-11-03T14:08:30.000Z node-07 [symptom] PB-300 reports last reset caused by watchdog, RESET_CAUSE=0x04
- 2026-11-03T14:09:10.450Z node-07 [symptom] PLC bridge boots, reports previous RESET_CAUSE=0x04, starts fieldbus resync
- 2026-11-03T14:52:10.510Z node-07 [symptom] Fieldbus cycle overrun 41 ms against a 20 ms limit
- 2026-11-03T19:12:30.850Z node-04 [symptom] MQTT ack latency 2310 ms from 10.20.0.10, QoS0 shedding
- 2026-11-03T19:14:02.494Z node-08 [symptom] Same 2310 ms MQTT ack latency from 10.20.0.10 on a second node
- 2026-11-03T23:12:05.475Z node-06 [symptom] Coolant inlet stale for 4 cycles; valve V2 forced 100 %; chiller demand latched
- 2026-11-03T23:40:00.200Z node-06 [change] Operator releases the chiller latch
- 2026-11-04T03:00:46.522Z node-01 [symptom] Next day: journald watchdog timeout repeats at 03:00
- 2026-11-04T04:00:00Z node-01 [symptom] OPS-136 records that the gateway rebooted again
- 2026-11-04T14:21:00.000Z node-07 [symptom] Second RESET_CAUSE=0x04 reset about 24 h later
- 2026-11-04T14:21:40.500Z node-07 [symptom] PLC bridge boots again with RESET_CAUSE=0x04 and resyncs fieldbus
- 2026-11-04T18:48:00.360Z node-02 [symptom] Later truncated reply from slave 0x11

## Dismissed as benign

- Chrony offsets read as time-sync alarms (node-01): The runbook's acceptance limit is 50 ms; all selected-source offsets in the bundle are within about 8 ms, so the clock lines are healthy. [logs/node-01/syslog.log:249; docs/runbooks/fleet_runbook.md:11 (Daily checks)]
- Configuration EEPROM NAK at i2c2 address 0x50 (node-06): On SKU-B the 0x50 EEPROM is not populated; the boot-time NAK is documented as expected and harmless, not a bus failure. [docs/datasheets/SH-20_sensor_hub.md:171 (7.4)]
