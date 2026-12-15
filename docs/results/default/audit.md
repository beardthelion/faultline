# Faultline audit (full-context)

Model subq-savant-1.4, 561,081 prompt tokens (0 cached), 65,758 output tokens, 690.6 s, about $0.089.

The 72-hour window contains five independent root causes rather than one: PS-1200 channel B was pushed past its thermal derating and its foldback sags watchdog-reset the PB-300 PLC bridge; an SH-20 i2c fast-mode upgrade corrupted coolant probes and latched the chiller; node-01's 8 s watchdog was tripped by eMMC busy time during the 03:00 snapshot; a CX-7 rev C RS-485 DE pin conflict followed node-02's RMA; and node-10's lowered fan floor let the broker thermally throttle. Most other alarming lines are documented as benign, including node-09's low 12 V reading (rev A ADC offset), node-04's EDAC correctable errors, node-08's 6-hourly maintenance link bounces and the PSU fans reporting 0 RPM.

## Root causes

### 1. PS-1200 channel B past thermal derating after node-03 governor change; foldback sags reset PB-300 and stall line 2

- Category: power; cause node psu-b at 2026-11-02T04:10:00Z; affects node-07, node-04 from 2026-11-03T14:08:30Z
- Mechanism: CHG-2291 put node-03 (VX-2) on the performance governor at 04:10 on 11-02; its draw rose from ~22 W average to 42 W bursts, and psu-b channel current stepped from ~4.0 A to 5.5 A. psu-b feeds node-03, node-07 and node-08. In the 11-03 and 11-04 afternoons the shelf inlet reached 45-46 C, where the PS-1200's 72 W per-channel rating derates by 3 %/C above 40 C to about 59-60 W. The channel went into foldback and its output sagged to 10.91 V for up to 2 ms. The PB-300's PMX-21 asserts brown-out below 11.1 V for more than 40 us, which holds off the watchdog kick thread; the hardware watchdog then reset the board and the next boot reported RESET_CAUSE=0x04. The VX-2 modules on the same channel ride through because their UVLO is 8.8 V. node-04's line controller saw the plc/line2 feed go silent and held its outputs.
  - [link] config/topology.json:17-17: "feeds": ["node-03", "node-07", "node-08"]
  - [cause] tickets/change_log.md:26-26: switch cpufreq governor schedutil -> performance
  - [link] docs/datasheets/VX-2_vision_module.md:165-165 (5.2): With the performance governor the module draws up to 42 W during inference bursts; with schedutil it averages 22 W.
  - [clause] docs/datasheets/PS-1200_power_shelf.md:263-263 (C.2): A load step that takes a channel past its derated limit drives that channel into foldback and its output can sag to 10.9 V for up to 2 ms
  - [cause] logs/psu/psu-b.csv:288-288: 2026-11-03T14:07:30Z,B,10.91,5.42,59.1,45.5,3063
  - [cause] logs/psu/psu-b.csv:471-471: 2026-11-04T14:20:00Z,B,10.91,5.42,59.1,45.0,3003
  - [link] logs/node-07/power.csv:231-231: 2026-11-03T14:07:30Z,10.97,4.98,3.29,0.91
  - [clause] docs/datasheets/PB-300_plc_bridge.md:190-190 (4.3): Brief input sags below 11.1 V therefore appear as watchdog resets, not as power loss.
  - [symptom] logs/node-07/dmesg.log:8-8: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/node-07/syslog.log:181-181: boot complete, previous run ended with RESET_CAUSE=0x04, fieldbus resync started
  - [symptom] logs/node-04/syslog.log:176-176: plc/line2 feed silent for 95 s, holding outputs
- Remediation:
  1. Rebalance the shelf: move node-08 or node-03 off psu-b, or return node-03 to schedutil until channel headroom is verified.
  1. Alarm on PS-1200 inlet above 40 C and on channel power above the derated limit; size rack R4 for summer ambient.
  1. Give the PB-300 a feed or holdup that keeps its input above the 11.1 V brown-out threshold.

### 2. SH-20 i2c1 switched to 400 kHz fast-mode by BSP 4.2.1 on a 310 pF harness; coolant probes go stale and latch the chiller

- Category: config_drift; cause node node-05 at 2026-11-02T09:31:04Z; affects node-06 from 2026-11-02T11:12:00Z
- Mechanism: CHG-2296 installed BSP 4.2.1 on node-05. The 4.2.1 release notes change the SH-20 device tree so i2c1 defaults to 400 kHz fast-mode and existing installs inherit it. node-05's i2c1 harness H-3 is 2.4 m of shielded twisted pair with about 310 pF, well above the 150 pF fast-mode limit; rise time exceeds 300 ns, TS-117 probe words arrive corrupted and fail CRC. envd retries three times and then publishes the coolant_inlet channel with the stale flag. node-06's loop controller consumes env/coolant_inlet, sees stale for four cycles, forces valve V2 to 100 % and latches chiller demand until an operator releases it.
  - [cause] logs/node-05/syslog.log:41-41: installed sh20-bsp 4.2.1, rebooting
  - [cause] tickets/change_log.md:34-34: apply BSP 4.2.1 security update
  - [clause] docs/errata/BSP-4.2_release_notes.md:79-79 (4.2.1): i2c1 clock-frequency now defaults to 400000 (fast-mode)
  - [cause] config/incident/node-05.yaml:20-20: bus_hz: 400000
  - [link] config/baseline/node-05.yaml:20-20: bus_hz: 100000
  - [link] docs/schematics/harness_table.md:25-25: about 310 pF
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): Fast-mode is supported only with total bus capacitance below 150 pF.
  - [symptom] logs/node-05/syslog.log:45-45: ch1 coolant_inlet crc retry exhausted (3/3), publishing with stale flag
  - [link] config/topology.json:51-51: "topic": "env/coolant_inlet"
  - [symptom] logs/node-06/syslog.log:207-207: coolant_inlet input stale for 4 cycles, valve V2 forced 100 %, chiller demand latched
  - [symptom] tickets/operator_notes.md:46-46: OPS-134 cooling loop on line 2 ran chiller at full demand for no reason, valve V2 found fully open
- Remediation:
  1. Set node-05's i2c1 back to 100 kHz standard mode (pin bus_hz in the device tree) or shorten/upgrade the H-3 harness below 150 pF.
  1. Add alerts on the envd stale flag and on loopctl chiller latch.
  1. Audit other SH-20 installs that inherited the BSP 4.2.1 fast-mode default.

### 3. node-01 8 s watchdog tripped by eMMC foreground GC during 03:00 full snapshot plus logrotate

- Category: race; cause node node-01 at 2026-11-02T06:00:00Z; affects node-01 from 2026-11-03T03:00:37Z
- Mechanism: CHG-2302 moved the nightly full snapshot from 02:00 to 03:00 UTC, where the existing logrotate --force job also runs. The 1.8 GB snapshot plus log compression produces sustained writes above 400 MB/60 s, so the EM-64 eMMC can run foreground garbage collection and hold DAT0 busy for up to 9.5 s. node-01's watchdog timeout is 8 s, below the 10 s busy period the eMMC datasheet says hosts must tolerate. At 03:00:46 journald hit its 8 s watchdog limit and at 03:00:48 the eg410 hardware watchdog reset the board; the same cycle repeated on 11-04.
  - [cause] tickets/change_log.md:28-28: move nightly snapshotd run from 02:00 to 03:00 UTC
  - [cause] config/incident/node-01.yaml:12-12: timeout_s: 8
  - [cause] config/incident/node-01.yaml:23-23: 0 3 * * * logrotate --force
  - [cause] config/incident/node-01.yaml:24-24: 0 3 * * * snapshotd --full
  - [clause] docs/datasheets/EM-64_emmc.md:182-182 (B.4): Host watchdog or I/O timeouts below 10 s are not supported with this part.
  - [symptom] logs/node-01/dmesg.log:7-7: INFO: task snapshotd:2231 blocked for more than 8 seconds.
  - [symptom] logs/node-01/syslog.log:124-124: systemd-journald.service: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:125-125: hardware watchdog not serviced, resetting board
  - [symptom] logs/node-01/syslog.log:241-241: hardware watchdog not serviced, resetting board
  - [symptom] tickets/operator_notes.md:50-50: OPS-136 gateway node-01 was found rebooted again this morning
- Remediation:
  1. Raise node-01's watchdog timeout to at least 10 s (30 s like the other nodes) or lengthen journald's watchdog above the eMMC worst-case busy time.
  1. Move snapshotd out of the 03:00 logrotate slot, or throttle snapshot writes.
  1. Review every eMMC-backed host whose watchdog timeout is below 10 s.

### 4. CX-7 rev C J5 pin 11 (GPIO17) still driven by heartbeat LED overlay after node-02 RMA, corrupting UART2 RS-485

- Category: hardware_mapping; cause node node-02 at 2026-11-02T14:31:02Z; affects node-02, node-09 from 2026-11-02T15:02:00Z
- Mechanism: RMA-0457 replaced node-02's dead CX-7 rev B carrier with a rev C spare. On rev C, J5 pin 11 / GPIO17 is the DE (driver enable) input of the UART2 RS-485 transceiver. The node-02 config still binds GPIO17 to the heartbeat LED trigger, so after the 14:31 boot the heartbeat toggles DE and corrupts RS-485 meter traffic. meterd discards short frames, and node-09's historian loses feeder_kwh samples from 10.20.0.2. The vendor's 'drop-in compatible' statement in the RMA ticket missed the rev C pin-change errata.
  - [cause] tickets/rma_history.md:22-22: Replaced with spare CX-7 rev C s/n CX7C-0021, vendor confirms drop-in compatible.
  - [cause] config/incident/node-02.yaml:25-25: gpio17: heartbeat_led
  - [clause] docs/datasheets/CX-7_carrier.md:214-214 (C.3): Any device tree overlay or LED trigger that claims GPIO17 will toggle DE and corrupt RS-485 traffic on UART2.
  - [link] docs/schematics/CX-7_pinout.md:15-15: GPIO17 / RS485_DE (UART2)
  - [link] logs/node-02/dmesg.log:7-7: heartbeat_led bound to GPIO17 (trigger: heartbeat)
  - [symptom] logs/node-02/syslog.log:75-75: slave 0x11 reply discarded: short frame (5 of 9 bytes)
  - [symptom] logs/node-09/syslog.log:282-282: series feeder_kwh: 37 samples missing from source 10.20.0.2 in last hour
- Remediation:
  1. Remove the gpio17 heartbeat overlay from node-02 and move the status LED to an unused GPIO.
  1. Audit every CX-7 rev C install for GPIO17 users.
  1. Re-run meter polling and verify no short frames.

### 5. node-10 fan floor cut to 20 % leaves 34 % duty above 85 C; broker memory controller throttles

- Category: thermal; cause node node-10 at 2026-11-02T02:40:00Z; affects node-10, node-04, node-08 from 2026-11-03T12:20:00Z
- Mechanism: OPS-118's noise complaint led to CHG-2305, which lowered node-10's fan min_pwm from 40 to 20. The fan then ran at 34 %, just below the 35 % minimum duty the EG-410 requires for sustained operation above 85 C junction. On 11-03 and 11-04 afternoons the junction reached 85-92 C; the memory controller entered thermal throttle at 86 C, capping DRAM bandwidth at 60 % and sharply raising network packet latency. pubq clients on node-04 and node-08 logged 2310 ms ack latency and shed QoS0 frames.
  - [cause] tickets/operator_notes.md:5-5: OPS-118 line office reports rack R4 fan noise is loud
  - [cause] tickets/change_log.md:24-24: lower fan min_pwm 40 -> 20 after noise complaint OPS-118
  - [cause] config/incident/node-10.yaml:17-17: min_pwm: 20
  - [clause] docs/datasheets/EG-410_gateway.md:202-202 (6.4): Sustained operation above 85 C requires a minimum fan duty of 35 %.
  - [link] logs/node-10/sensors.jsonl:9-9: "fan_pwm": 34
  - [symptom] logs/node-10/sensors.jsonl:110-110: "soc_c": 85.4
  - [symptom] logs/node-10/sensors.jsonl:118-118: "soc_c": 91.1
  - [symptom] logs/node-10/dmesg.log:9-9: eg410-thermal: tj 86 C, memc throttle level 2 engaged
  - [symptom] logs/node-04/syslog.log:195-195: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
  - [symptom] logs/node-08/syslog.log:193-193: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
- Remediation:
  1. Restore node-10's fan min_pwm to at least 35 % (40 % as before) and address noise with a curve change rather than a lower floor.
  1. Alarm on junction above 85 C while fan duty is below 35 %.
  1. Improve rack R4 airflow or relocate the broker to reduce sustained junction temperature.

## Timeline

- 2026-11-02T02:40:00Z node-10 [change] CHG-2305 lowers fan min_pwm 40 -> 20 after the OPS-118 noise complaint; fan settles at 34 %
- 2026-11-02T04:10:00Z node-03 [change] CHG-2291 switches node-03 to the performance governor; psu-b current steps to 5.5 A bursts
- 2026-11-02T06:00:00Z node-01 [change] CHG-2302 moves the full snapshot from 02:00 to 03:00, colliding with logrotate
- 2026-11-02T09:31:04Z node-05 [change] BSP 4.2.1 installed; SH-20 i2c1 inherits the 400 kHz fast-mode default
- 2026-11-02T11:12:00Z node-05 [symptom] First ch1 coolant_inlet CRC retry exhaustion; stale flag published
- 2026-11-02T14:20:00Z node-02 [change] RMA-0457 swaps node-02 from CX-7 rev B to rev C
- 2026-11-02T14:31:02Z node-02 [condition] heartbeat_led binds to GPIO17 on rev C, where it is the RS-485 DE pin
- 2026-11-02T15:02:00Z node-02 [symptom] meterd discards short RS-485 frames
- 2026-11-03T03:00:48Z node-01 [symptom] journald watchdog timeout (8 s) leads to a hardware watchdog reset
- 2026-11-03T14:07:30Z psu-b [condition] psu-b channel folds back to 10.91 V at 45.5 C inlet
- 2026-11-03T14:08:30Z node-07 [symptom] PB-300 reports watchdog reset RESET_CAUSE=0x04
- 2026-11-03T14:09:15Z node-04 [symptom] linectl reports plc/line2 feed silent for 95 s and holds outputs
- 2026-11-03T18:51:00Z node-10 [symptom] Junction 86 C; memory-controller thermal throttle engaged at 34 % fan duty
- 2026-11-03T23:12:05Z node-06 [symptom] Stale coolant_inlet forces valve V2 to 100 % and latches chiller demand
- 2026-11-04T03:00:48Z node-01 [symptom] Second 03:00 watchdog reset of the gateway
- 2026-11-04T12:40:00Z node-09 [symptom] Historian loses 37 feeder_kwh samples from node-02
- 2026-11-04T14:20:00Z psu-b [condition] Second psu-b foldback (10.91 V, 45.0 C inlet)
- 2026-11-04T14:21:00Z node-07 [symptom] Second PB-300 watchdog reset

## Dismissed as benign

- node-09 12 V rail low alert (node-09): node-09 is an EG-410 rev A, whose 12 V ADC reads 0.6 V low; the reported 11.44 V is about 12.04 V actual and is normal. [logs/node-09/syslog.log:51 (9.2); docs/datasheets/EG-410_gateway.md:208 (9.2)]
- node-04 EDAC correctable memory errors (node-04): Three CE events over 72 h are far below the 20 CE/day threshold; only an uncorrectable error or more than 20 CE in 24 h requires module replacement. [logs/node-04/dmesg.log:6 (8.2); docs/datasheets/CX-7_carrier.md:207 (8.2)]
- node-01 'tsc unstable' clocksource message (node-01): Documented SoC behaviour with no timekeeping impact. [logs/node-01/dmesg.log:9 (9.1); docs/datasheets/EG-410_gateway.md:207 (9.1)]
- node-08 eth1 link bouncing every six hours (node-08): eth1 is on the maintenance VLAN; the switch power-saves unconnected maintenance ports every 6 h, causing a ~3 s link down/up. [logs/node-08/links.jsonl:1 (8.2); docs/manuals/SW-24P_switch.md:184 (8.2)]
- node-05 i2c2 NAK from address 0x50 (node-05): SKU-B units omit the configuration EEPROM at 0x50; the boot-time NAK is expected and harmless there. [logs/node-05/dmesg.log:6 (7.4); docs/datasheets/SH-20_sensor_hub.md:171 (7.4)]
- PS-1200 fans reporting 0 RPM (psu-a): Zero-RPM mode below 35 C inlet is normal; the fans restart above 35 C and a real fault would show FAN_FAULT in STATUS_WORD. [logs/psu/psu-a.csv:2 (5.3); logs/psu/psu-a.csv:89 (5.3); docs/datasheets/PS-1200_power_shelf.md:245 (5.3)]
- Single psu-a load step at 2026-11-03T02:00:30Z (psu-a): 56.8 W at 31.2 C inlet is well inside the 72 W continuous rating and the output stayed at 12.05 V; no foldback occurred. [logs/psu/psu-a.csv:198 (C.2); docs/datasheets/PS-1200_power_shelf.md:263 (C.2)]
