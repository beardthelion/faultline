# Faultline audit (full-context)

Model subq-savant-1.4, 3,081,410 prompt tokens (0 cached), 48,838 output tokens, 669.4 s, about $0.333.

Five independent root causes explain the fleet's misbehaviour over the 72-hour window: a PSU channel-B foldback at high inlet temperature reset the line-2 PLC bridge node-07, a CX-7 rev C swap left a GPIO17 heartbeat overlay that corrupts UART2 RS-485 on node-02, a BSP-induced i2c fast-mode change on node-05 produced stale coolant readings that latched the cooling loop, a lowered fan minimum on broker node-10 caused memory-controller thermal throttling and message latency, and a snapshotd/logrotate schedule collision tripped node-01's 8 s watchdog. Every cause is tied to a documented limit (PS-1200 C.2, PB-300 4.3, CX-7 C.3, SH-20 7.3, EG-410 6.4, EM-64 B.4). Alarming-looking lines that are normal per the vendor documents are listed under dismissed.

## Root causes

### 1. PSU-B channel foldback at 45+ C inlet resets PLC bridge node-07

- Category: power; cause node psu-b at 2026-11-03T14:07:30Z; affects node-07, node-04 from 2026-11-03T14:08:30Z
- Mechanism: PS-1200 channel B feeds node-03, node-07 and node-08. Each afternoon the shelf inlet rises to 45-46 C. Per PS-1200 C.2 a channel is rated 72 W only up to 40 C and derates 3 %/C (about 60 W at 45.5 C). Channel-B load bursts to 5.4-5.5 A (~66 W at 12 V), past the derated limit, so the channel enters foldback and the output sags to 10.91 V (documented sag to 10.9 V for up to 2 ms). node-07's PB-300 sees VIN below 11.1 V for more than 40 us; per PB-300 4.3 the PMX-21 asserts BOR, the watchdog kick thread is held off, and the hardware watchdog resets the board with RESET_CAUSE=0x04. The line-2 PLC feed to node-04 goes silent and linectl holds its outputs. The same chain repeats on 4 Nov at 45.0 C.
  - [cause] logs/psu/psu-b.csv:1808-1808: 2026-11-03T14:07:30Z,B,10.91,5.42,59.1,45.5,3063
  - [clause] docs/datasheets/PS-1200_power_shelf.md:263-263 (C.2): Above 40 C derate linearly by 3 % per degree C
  - [link] config/topology.json:17-17: "feeds": ["node-03", "node-07", "node-08"]
  - [link] logs/node-07/power.csv:1432-1432: 2026-11-03T14:07:30Z,10.97,4.98,3.29,0.91
  - [clause] docs/datasheets/PB-300_plc_bridge.md:190-190 (4.3): Brown-out: the PMX-21 asserts BOR when VIN falls below 11.1 V for more than 40 us
  - [symptom] logs/node-07/dmesg.log:15-15: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/node-07/syslog.log:1056-1056: boot complete, previous run ended with RESET_CAUSE=0x04, fieldbus resync started
  - [symptom] logs/node-04/syslog.log:1071-1071: plc/line2 feed silent for 95 s, holding outputs
  - [cause] logs/psu/psu-b.csv:2956-2956: 2026-11-04T14:20:00Z,B,10.91,5.42,59.1,45.0,3003
  - [link] logs/node-07/power.csv:2341-2341: 2026-11-04T14:20:00Z,10.96,4.98,3.29,0.91
  - [symptom] logs/node-07/dmesg.log:19-19: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
- Remediation:
  1. Keep PSU-B channel load under the derated limit: rebalance node-03/node-08 to another feed or cap node-03's inference burst power.
  1. Improve rack inlet cooling or airflow so the PS-1200 inlet stays below 40 C during the afternoon peak.
  1. Add input ride-through/hold-up on the PB-300 so a 2 ms 10.9 V sag does not assert BOR and kill the watchdog kick thread.
  1. Review the PB-300 watchdog kick interval against the PMX-21 BOR behaviour in 4.3.

### 2. CX-7 rev C swap kept the GPIO17 heartbeat overlay, corrupting UART2 RS-485 on node-02

- Category: hardware_mapping; cause node node-02 at 2026-11-02T14:20:00Z; affects node-02, node-09 from 2026-11-02T15:02:00Z
- Mechanism: RMA-0457 replaced node-02's dead CX-7 rev B carrier with a rev C unit and restored the config snapshot. CX-7 Appendix C.3 states that on rev C, J5 pin 11 (GPIO17) drives the DE (driver enable) input of the UART2 RS-485 transceiver, so any GPIO17 overlay or LED trigger toggles DE and corrupts RS-485 traffic. The restored config still binds gpio17 to the heartbeat LED, and the kernel confirms 'heartbeat_led bound to GPIO17 (trigger: heartbeat)' after the swap. Every heartbeat toggles driver enable during meter polling, meterd discards short frames and retries, and the historian downstream loses feeder_kwh samples from 10.20.0.2.
  - [cause] tickets/rma_history.md:22-22: Replaced with spare CX-7 rev C s/n CX7C-0021, vendor confirms drop-in compatible.
  - [cause] config/incident/node-02.yaml:25-25: gpio17: heartbeat_led   # status LED on J5 pin 11
  - [link] config/incident/node-02.yaml:5-5: board_rev: C
  - [link] logs/node-02/dmesg.log:13-13: leds-gpio: heartbeat_led bound to GPIO17 (trigger: heartbeat)
  - [clause] docs/datasheets/CX-7_carrier.md:214-214 (C.3): drives the DE (driver enable) input of the UART2 RS-485 transceiver on rev C
  - [symptom] logs/node-02/syslog.log:399-399: slave 0x11 reply discarded: short frame (5 of 9 bytes)
  - [symptom] logs/node-09/syslog.log:1700-1700: series feeder_kwh: 37 samples missing from source 10.20.0.2 in last hour
- Remediation:
  1. Remove the gpio17 device-tree overlay / heartbeat LED trigger from node-02 (and any future CX-7 rev C board) per CX-7 C.3.
  1. Move the heartbeat indication to a pin that is not the UART2 RS-485 DE line.
  1. Re-check meterd for short frames after the overlay is removed and confirm the historian series is complete again.

### 3. BSP 4.2.1 moved SH-20 i2c1 to 400 kHz fast-mode; 310 pF harness corrupts probe data

- Category: config_drift; cause node node-05 at 2026-11-02T09:31:04Z; affects node-05, node-06 from 2026-11-02T11:12:00Z
- Mechanism: CHG-2296 applied BSP 4.2.1 to node-05. The release notes state the SH-20 device tree now defaults i2c1 to 400 kHz fast-mode, and the incident config shows bus_hz 400000 versus 100000 in the baseline. The TS-117 probe harness H-3 is 2.4 m with about 310 pF. SH-20 7.3 supports fast-mode only below 150 pF; above that rise time exceeds 300 ns, probe words arrive corrupted and fail CRC, the firmware retries three times and publishes the channel with the stale flag. node-06's cooling loop consumes env/coolant_inlet; after 4 stale cycles it forces valve V2 to 100 % and latches chiller demand (OPS-134).
  - [cause] logs/node-05/syslog.log:272-272: installed sh20-bsp 4.2.1, rebooting
  - [clause] docs/errata/BSP-4.2_release_notes.md:79-79 (4.2.1): i2c1 clock-frequency now defaults to 400000 (fast-mode)
  - [link] config/incident/node-05.yaml:20-20: bus_hz: 400000
  - [link] config/baseline/node-05.yaml:20-20: bus_hz: 100000
  - [link] docs/schematics/harness_table.md:25-25: 2.4 m shielded twisted pair | about 310 pF
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): Fast-mode is supported only with total bus capacitance below 150 pF.
  - [symptom] logs/node-05/syslog.log:327-327: ch1 coolant_inlet crc retry exhausted (3/3), publishing with stale flag
  - [symptom] logs/node-06/syslog.log:1339-1339: coolant_inlet input stale for 4 cycles, valve V2 forced 100 %, chiller demand latched
  - [symptom] tickets/operator_notes.md:46-46: OPS-134 cooling loop on line 2 ran chiller at full demand for no reason, valve V2 found fully open
- Remediation:
  1. Set i2c1 back to 100 kHz standard-mode on node-05 (or shorten the harness below 1 m / 150 pF).
  1. Pin the SH-20 i2c1 clock in the device tree so future BSP upgrades cannot silently re-enable fast-mode.
  1. Monitor envd CRC/stale counters and the howling chiller latch after the change.

### 4. node-10 fan min_pwm lowered to 20 for noise; junction >85 C throttles the message broker

- Category: thermal; cause node node-10 at 2026-11-02T02:40:00Z; affects node-10, node-04, node-08 from 2026-11-03T18:51:00Z
- Mechanism: CHG-2305 lowered fan min_pwm from 40 to 20 after a noise complaint from the line office; the fan then runs around 34 % duty. EG-410 6.4 says above 85 C junction the memory controller enters thermal throttle (refresh doubles, DRAM bandwidth capped at 60 %, network packet processing latency rises sharply) and sustained operation above 85 C requires a minimum fan duty of 35 %. On 3 Nov the junction reached 86 C and throttle level 2 engaged until 21:40. During that window publishers node-04 and node-08 saw 2310 ms broker ack latency and shed QoS0 frames.
  - [cause] tickets/change_log.md:24-24: lower fan min_pwm 40 -> 20 after noise complaint OPS-118 from line office
  - [cause] config/incident/node-10.yaml:17-17: min_pwm: 20
  - [link] logs/node-10/sensors.jsonl:51-51: "fan_pwm": 34
  - [clause] docs/datasheets/EG-410_gateway.md:202-202 (6.4): Sustained operation above 85 C requires a minimum fan duty of 35 %.
  - [symptom] logs/node-10/dmesg.log:14-14: eg410-thermal: tj 86 C, memc throttle level 2 engaged
  - [symptom] logs/node-10/dmesg.log:16-16: eg410-thermal: tj 79 C, memc throttle released
  - [symptom] logs/node-04/syslog.log:1223-1223: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
  - [symptom] logs/node-08/syslog.log:1233-1233: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
- Remediation:
  1. Restore min_pwm to at least 35 (or a noise-optimised curve that still guarantees 35 % duty above 85 C) on node-10.
  1. Monitor tj/thermal_zone0 and throttle events on the broker node.
  1. If noise remains an issue, address it with ducting or quieter fan hardware rather than lowering minimum duty below the vendor limit.

### 5. snapshotd full backup moved onto logrotate's 03:00 slot trips node-01's 8 s watchdog

- Category: race; cause node node-01 at 2026-11-02T06:00:00Z; affects node-01 from 2026-11-03T03:00:37Z
- Mechanism: CHG-2302 moved the nightly full snapshotd run from 02:00 to 03:00 UTC, the same minute as the forced logrotate. Both jobs hammer the EM-64 eMMC together (1.8 GB snapshot plus 41 compressed logs). EM-64 B.4 says that after more than 400 MB of sustained writes in 60 s the device may run foreground garbage collection and hold DAT0 busy for up to 9.5 s, hosts must tolerate a 10 s busy period, and host watchdog or I/O timeouts below 10 s are not supported. node-01's EG-410 watchdog is configured to 8 s, so journald could not be serviced, the hardware watchdog fired and the gateway rebooted on 3 Nov and again on 4 Nov.
  - [cause] tickets/change_log.md:28-28: move nightly snapshotd run from 02:00 to 03:00 UTC to align with maintenance window MW-3
  - [cause] config/incident/node-01.yaml:24-24: 0 3 * * * snapshotd --full
  - [link] config/incident/node-01.yaml:23-23: 0 3 * * * logrotate --force /etc/logrotate.conf
  - [link] config/baseline/node-01.yaml:24-24: 0 2 * * * snapshotd --full
  - [link] config/incident/node-01.yaml:12-12: timeout_s: 8
  - [clause] docs/datasheets/EM-64_emmc.md:182-182 (B.4): Host watchdog or I/O timeouts below 10 s are not supported with this part.
  - [symptom] logs/node-01/syslog.log:781-781: full snapshot started (estimated 1.8 GB)
  - [symptom] logs/node-01/syslog.log:782-782: rotating 41 logs, compressing
  - [symptom] logs/node-01/syslog.log:783-783: systemd-journald.service: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:784-784: hardware watchdog not serviced, resetting board
  - [symptom] logs/node-01/dmesg.log:12-12: INFO: task snapshotd:2231 blocked for more than 8 seconds.
  - [symptom] tickets/operator_notes.md:50-50: OPS-136 gateway node-01 was found rebooted again this morning
- Remediation:
  1. Separate the full snapshot and the forced logrotate onto different times (or different days).
  1. Raise the EG-410 watchdog timeout above the EM-64 10 s worst-case busy period (e.g. 15-30 s like the other nodes).
  1. Consider throttling snapshot write rate or using a different storage for snapshots so eMMC foreground GC is not triggered.

## Timeline

- 2026-11-02T02:40:00Z node-10 [change] Fan min_pwm lowered 40 -> 20 after noise complaint OPS-118 (CHG-2305)
- 2026-11-02T06:00:00Z node-01 [change] snapshotd --full moved from 02:00 to 03:00 UTC, colliding with logrotate (CHG-2302)
- 2026-11-02T09:31:04Z node-05 [change] BSP 4.2.1 installed; SH-20 i2c1 now defaults to 400 kHz fast-mode
- 2026-11-02T11:12:00Z node-05 [symptom] First coolant_inlet CRC retry exhaustion, channel published with stale flag
- 2026-11-02T14:20:00Z node-02 [change] CX-7 rev C carrier installed under RMA-0457, config restored from snapshot
- 2026-11-02T14:31:02Z node-02 [condition] heartbeat LED bound to GPIO17, which is the UART2 RS-485 DE line on rev C
- 2026-11-02T15:02:00Z node-02 [symptom] meterd discards short RS-485 frame from slave 0x11
- 2026-11-03T03:00:37Z node-01 [symptom] snapshotd blocked >8 s during full snapshot + logrotate
- 2026-11-03T03:00:48Z node-01 [symptom] Hardware watchdog resets the gateway
- 2026-11-03T14:07:30Z psu-b [condition] Channel B foldback: output sags to 10.91 V at 45.5 C inlet, 59.1 W
- 2026-11-03T14:08:30Z node-07 [symptom] PB-300 reports watchdog reset RESET_CAUSE=0x04
- 2026-11-03T14:09:15Z node-04 [symptom] plc/line2 feed silent, linectl holds outputs
- 2026-11-03T18:51:00Z node-10 [symptom] Junction 86 C, memory-controller thermal throttle level 2 engaged
- 2026-11-03T19:12:30Z node-04 [symptom] pubq ack latency 2310 ms from broker, sheds QoS0 frames
- 2026-11-03T23:12:05Z node-06 [symptom] Coolant inlet stale, valve V2 forced 100 %, chiller demand latched
- 2026-11-04T03:00:48Z node-01 [symptom] Second nightly watchdog reset of the gateway
- 2026-11-04T12:40:00Z node-09 [symptom] Historian loses feeder_kwh samples from 10.20.0.2
- 2026-11-04T14:20:00Z psu-b [condition] Second channel-B foldback sag to 10.91 V at 45.0 C inlet
- 2026-11-04T14:21:00Z node-07 [symptom] PB-300 watchdog reset again, RESET_CAUSE=0x04

## Dismissed as benign

- PSU fans reporting 0 RPM (psu-a): Zero-RPM mode: below 35 C inlet the shelf fans stop and the tachometer reports 0 RPM; this is normal operation and not a fan failure. A real fan fault would appear as FAN_FAULT in STATUS_WORD. [logs/psu/psu-a.csv:2; docs/datasheets/PS-1200_power_shelf.md:245 (5.3)]
- node-01 clocksource tsc marked unstable (node-01): Expected on this SoC on every boot; the kernel switches to arch_sys_counter with no effect on timekeeping. [logs/node-01/dmesg.log:14; docs/datasheets/EG-410_gateway.md:207 (9.1)]
- node-05 i2c2 NAK from 0x50 at boot (node-05): SKU-B units do not populate the configuration EEPROM at 0x50; the kernel probe NAK is expected and harmless. [logs/node-05/dmesg.log:6; docs/datasheets/SH-20_sensor_hub.md:171 (7.4)]
- node-08 eth1 link down/up every 6 hours (node-08): eth1 is the maintenance VLAN with no LLDP neighbour; the switch power-save scheduler cycles it every 6 hours and the host sees ~3 s link down/up. Expected, no action. [logs/node-08/links.jsonl:1; docs/manuals/SW-24P_switch.md:184 (8.2)]
- node-04 EDAC correctable memory errors (node-04): Up to 20 correctable errors per day per board is within specification; only a UE or >20 CE in 24 h requires module replacement. Three CE appear over three days. [logs/node-04/dmesg.log:7; docs/datasheets/CX-7_carrier.md:207 (8.2)]
- node-09 rail_12v_low alert at 11.44 V (node-09): node-09 is an EG-410 rev A, whose 12 V sense ADC reads 0.6 V low; the true rail is about 12.05 V and matches the PSU-A output. Do not act on rev A 12 V readings without the offset. [logs/node-09/syslog.log:354; logs/node-09/power.csv:2; docs/datasheets/EG-410_gateway.md:208 (9.2)]
