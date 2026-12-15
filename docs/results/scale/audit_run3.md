# Faultline audit (full-context)

Model subq-savant-1.4, 3,081,410 prompt tokens (0 cached), 64,824 output tokens, 810.1 s, about $0.341.

Five independent root causes explain the misbehaviour: a CX-7 rev C pin remap that put node-02's heartbeat LED on the RS-485 DE line, psu-b channel B foldback that browns node-07 into watchdog resets, an 8 s watchdog on node-01 colliding with eMMC garbage-collection busy time after the snapshot job moved to 03:00, the BSP 4.2.1 fast-mode i2c1 default over a 310 pF harness on node-05 that left the cooling loop running on stale coolant data, and a lowered fan floor on node-10 that kept it in thermal throttle. Each is tied to a vendor clause; several alarming-looking log lines are documented normal behaviour.

## Root causes

### 1. CX-7 rev C remaps GPIO17 to RS-485 DE, corrupting node-02 UART2 meter traffic

- Category: hardware_mapping; cause node node-02 at 2026-11-02T14:20:00Z; affects node-02, node-09 from 2026-11-02T15:02:00Z
- Mechanism: RMA-0457 replaced node-02's failed CX-7 rev B carrier with a CX-7 rev C board and restored the configuration from snapshot, so the gpio17: heartbeat_led overlay survived. On rev C, J5 pin 11 (GPIO17) is wired to the DE input of the UART2 RS-485 transceiver; the heartbeat LED trigger toggles DE asynchronously, truncating RS-485 replies (short frames, 5 of 9 bytes) and dropping meter data before it reaches node-09's historian (feeder_kwh samples missing from 10.20.0.2).
  - [cause] tickets/rma_history.md:22-22: Replaced with spare CX-7 rev C s/n CX7C-0021, vendor confirms drop-in compatible. Config restored from snapshot.
  - [cause] config/baseline/node-02.yaml:25-25: gpio17: heartbeat_led
  - [clause] docs/datasheets/CX-7_carrier.md:214-214 (Appendix C.3): Any device tree overlay or LED trigger that claims GPIO17 will toggle DE and corrupt RS-485 traffic on UART2.
  - [clause] docs/schematics/CX-7_pinout.md:15-15: GPIO17 / RS485_DE (UART2)
  - [link] logs/node-02/dmesg.log:13-13: heartbeat_led bound to GPIO17 (trigger: heartbeat)
  - [symptom] logs/node-02/syslog.log:399-399: slave 0x11 reply discarded: short frame (5 of 9 bytes)
  - [symptom] logs/node-09/syslog.log:1700-1700: series feeder_kwh: 37 samples missing from source 10.20.0.2 in last hour
- Remediation:
  1. Remove the gpio17 heartbeat_led overlay on node-02 (or move the status LED to a pin still free on rev C) and reboot
  1. Audit every CX-7 rev C install for overlays or LED triggers claiming GPIO17 before returning it to service
  1. Update the RMA drop-in-compatibility guidance to reference CX-7 Appendix C.3

### 2. psu-b channel B past thermal derating: foldback sag browns out node-07 into watchdog resets

- Category: power; cause node node-03 at 2026-11-02T04:10:00Z; affects node-07, node-04 from 2026-11-03T14:07:30Z
- Mechanism: CHG-2291 switched node-03 (VX-2) to the performance governor, where it draws up to 42 W in bursts instead of the ~22 W schedutil average, adding roughly 13 W to psu-b channel B (which also feeds node-07 and node-08). Channel B then ran at about 59-67 W while the shelf inlet rose above 40 C in the afternoons. PS-1200 derating is 72 W up to 40 C and 3 %/C less above it (about 59 W at 46 C); load peaks past the derated limit drove channel B into foldback and the output sagged to 10.91 V for up to 2 ms. node-07 sits on psu-b: the PMX-21 asserts brown-out below 11.1 V, holds off the watchdog kick thread, and the hardware watchdog resets the board with RESET_CAUSE=0x04. It recurred the next afternoon.
  - [cause] tickets/change_log.md:26-26: switch cpufreq governor schedutil -> performance
  - [link] config/topology.json:14-17: "feeds": ["node-03", "node-07", "node-08"]
  - [clause] docs/datasheets/VX-2_vision_module.md:165-165 (5.2): With the performance governor the module draws up to 42 W during inference bursts; with schedutil it averages 22 W.
  - [clause] docs/datasheets/PS-1200_power_shelf.md:263-263 (Appendix C.2): A load step that takes a channel past its derated limit drives that channel into foldback and its output can sag to 10.9 V for up to 2 ms before it recovers.
  - [clause] docs/datasheets/PB-300_plc_bridge.md:190-190 (4.3): Brief input sags below 11.1 V therefore appear as watchdog resets, not as power loss.
  - [symptom] logs/psu/psu-b.csv:1808-1808: 10.91,5.42,59.1,45.5
  - [symptom] logs/psu/psu-b.csv:2956-2956: 10.91,5.42,59.1,45.0
  - [symptom] logs/node-07/dmesg.log:15-15: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/node-07/dmesg.log:19-19: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/node-04/syslog.log:1071-1071: plc/line2 feed silent for 95 s, holding outputs
- Remediation:
  1. Move one VX-2 node off psu-b, or revert node-03 to the schedutil governor
  1. Keep psu-b channel B below its derated limit (about 59 W at 46 C inlet) or keep rack inlet below 40 C
  1. Treat node-07 RESET_CAUSE=0x04 as a supply-sag symptom when diagnosing the PLC bridge

### 3. 8 s watchdog vs 9.5 s eMMC busy time: 03:00 snapshot/logrotate collision reboots node-01

- Category: race; cause node node-01 at 2026-11-02T06:00:00Z; affects node-01 from 2026-11-03T03:00:46Z
- Mechanism: CHG-2302 moved node-01's nightly full snapshotd run from 02:00 to 03:00 UTC, the same hour as the daily logrotate --force cron. The 1.8 GB full snapshot generates sustained eMMC writes beyond 400 MB/60 s, so the EM-64 runs foreground garbage collection and can hold DAT0 busy for up to 9.5 s; its datasheet says hosts must tolerate a 10 s busy period and that host watchdogs below 10 s are not supported. node-01's watchdog timeout is 8 s, so systemd-journald missed its watchdog window (snapshotd blocked more than 8 s) and the eg410 watchdog reset the board at 03:00:48 on 11-03 and again on 11-04. The 02:00 snapshot on 11-02 completed in 238 s with no collision and no reboot.
  - [cause] tickets/change_log.md:28-28: move nightly snapshotd run from 02:00 to 03:00 UTC to align with maintenance window MW-3
  - [cause] config/baseline/node-01.yaml:23-23: 0 3 * * * logrotate --force /etc/logrotate.conf
  - [clause] config/baseline/node-01.yaml:12-12: timeout_s: 8
  - [clause] docs/datasheets/EM-64_emmc.md:182-182 (Appendix B.4): Hosts must tolerate a 10 s busy period. Host watchdog or I/O timeouts below 10 s are not supported with this part.
  - [link] logs/node-01/syslog.log:781-781: full snapshot started (estimated 1.8 GB)
  - [link] logs/node-01/syslog.log:782-782: rotating 41 logs, compressing
  - [symptom] logs/node-01/syslog.log:783-784: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:1431-1432: hardware watchdog not serviced, resetting board
  - [symptom] logs/node-01/dmesg.log:12-12: INFO: task snapshotd:2231 blocked for more than 8 seconds.
- Remediation:
  1. Move snapshotd back to 02:00 or away from the 03:00 logrotate hour
  1. Raise node-01's watchdog timeout to at least 10 s (30 s matches the rest of the fleet)
  1. Stagger logrotate and the full snapshot so sustained eMMC writes do not overlap

### 4. BSP 4.2.1 flips SH-20 i2c1 to 400 kHz fast-mode over a 310 pF harness; coolant_inlet stale, chiller demand latched

- Category: config_drift; cause node node-05 at 2026-11-02T09:30:00Z; affects node-05, node-06 from 2026-11-02T11:12:00Z
- Mechanism: CHG-2296 installed BSP 4.2.1 on node-05; the release notes say the SH-20 device tree now defaults i2c1 to 400 kHz fast-mode and that existing installs inherit it on upgrade. node-05's TS-117 probe harness is 2.4 m of shielded twisted pair at about 310 pF, well above the 150 pF fast-mode limit, so rise time exceeds 300 ns, probe words fail CRC, envd retries three times and publishes coolant_inlet with the stale flag. node-06's cooling loop consumes env/coolant_inlet: on 11-03 it saw the value stale for 4 cycles, forced valve V2 to 100 % and latched chiller demand until an operator released it.
  - [cause] tickets/change_log.md:34-34: apply BSP 4.2.1 security update (November CVE batch), no functional change expected
  - [cause] docs/errata/BSP-4.2_release_notes.md:79-79: device tree (SH-20): i2c1 clock-frequency now defaults to 400000 (fast-mode)
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): Fast-mode is supported only with total bus capacitance below 150 pF.
  - [link] docs/schematics/harness_table.md:25-25: 2.4 m shielded twisted pair
  - [cause] config/baseline/node-05.yaml:20-20: bus_hz: 100000
  - [cause] config/incident/node-05.yaml:20-20: bus_hz: 400000
  - [symptom] logs/node-05/syslog.log:327-327: ch1 coolant_inlet crc retry exhausted (3/3), publishing with stale flag
  - [symptom] logs/node-06/syslog.log:1339-1339: coolant_inlet input stale for 4 cycles, valve V2 forced 100 %, chiller demand latched
  - [symptom] tickets/operator_notes.md:46-46: cooling loop on line 2 ran chiller at full demand for no reason, valve V2 found fully open
- Remediation:
  1. Set node-05 i2c1 back to standard-mode (100 kHz), or shorten/reduce the capacitance of harness H-3 below 150 pF
  1. Revert or override the BSP 4.2.1 SH-20 i2c1 device-tree default on long-harness installs
  1. Release the chiller latch and re-check valve V2 after the coolant channel is healthy again

### 5. Fan floor cut to 20 leaves node-10 below the 35 % duty required above 85 C: sustained thermal throttle

- Category: thermal; cause node node-10 at 2026-11-02T02:40:00Z; affects node-10, node-04, node-08 from 2026-11-03T18:51:00Z
- Mechanism: CHG-2305 lowered node-10's fan min_pwm from 40 to 20 after a noise complaint. Effective fan duty fell to about 34 %, below the 35 % minimum the EG-410 requires for sustained operation above 85 C junction. The junction then ran at 86-91 C through 11-03; the memory controller entered thermal throttle at 18:51 (refresh doubled, DRAM bandwidth capped at 60 %, network latency sharply higher) and released only at 21:40. Broker ack latency hit 2310 ms, so node-04 and node-08 publishers shed QoS0 frames.
  - [cause] tickets/change_log.md:24-24: lower fan min_pwm 40 -> 20 after noise complaint OPS-118 from line office
  - [cause] tickets/operator_notes.md:5-5: OPS-118 line office reports rack R4 fan noise is loud, asks for quieter setting
  - [cause] config/baseline/node-10.yaml:17-17: min_pwm: 40
  - [cause] config/incident/node-10.yaml:17-17: min_pwm: 20
  - [link] logs/node-10/sensors.jsonl:51-51: "fan_pwm": 34
  - [clause] docs/datasheets/EG-410_gateway.md:202-202 (6.4): Sustained operation above 85 C requires a minimum fan duty of 35 %.
  - [symptom] logs/node-10/dmesg.log:14-14: eg410-thermal: tj 86 C, memc throttle level 2 engaged
  - [symptom] logs/node-10/dmesg.log:16-16: eg410-thermal: tj 79 C, memc throttle released
  - [symptom] logs/node-04/syslog.log:1223-1223: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
- Remediation:
  1. Restore node-10 fan min_pwm to at least 35-40 % (the EG-410 requires 35 % above 85 C)
  1. Re-check junction temperature after the change and confirm the memory throttle no longer engages
  1. Resolve the noise complaint with acoustic treatment or a relocated rack rather than a fan floor that risks throttling

## Timeline

- 2026-11-02T02:40:00Z node-10 [change] CHG-2305 lowered fan min_pwm 40 -> 20
- 2026-11-02T04:10:00Z node-03 [change] CHG-2291 switched node-03 to the performance governor, raising psu-b load
- 2026-11-02T06:00:00Z node-01 [change] CHG-2302 moved the nightly full snapshotd run to 03:00 UTC
- 2026-11-02T09:30:00Z node-05 [change] CHG-2296 applied BSP 4.2.1 (SH-20 i2c1 now defaults to 400 kHz fast-mode)
- 2026-11-02T11:12:00Z node-05 [symptom] first coolant_inlet CRC retry exhausted, published stale
- 2026-11-02T14:20:00Z node-02 [change] RMA-0457 installed CX-7 rev C carrier, config restored from snapshot
- 2026-11-02T14:31:02Z node-02 [condition] heartbeat_led bound to GPIO17, which drives RS-485 DE on rev C
- 2026-11-02T15:02:00Z node-02 [symptom] first UART2 short frame discarded from meter slave
- 2026-11-03T03:00:48Z node-01 [symptom] hardware watchdog reset after 8 s journald timeout during snapshot + logrotate
- 2026-11-03T14:08:30Z node-07 [symptom] watchdog reset RESET_CAUSE=0x04 after psu-b foldback sag
- 2026-11-03T18:51:00Z node-10 [symptom] thermal throttle level 2 engaged at tj 86 C
- 2026-11-03T23:12:05Z node-06 [symptom] chiller demand latched because coolant_inlet was stale
- 2026-11-04T03:00:48Z node-01 [symptom] second hardware watchdog reset at 03:00
- 2026-11-04T14:21:00Z node-07 [symptom] second watchdog reset RESET_CAUSE=0x04

## Dismissed as benign

- node-04 EDAC correctable memory errors (node-04): CX-7 8.2 allows up to 20 correctable errors per day per board and only calls for replacement on an uncorrectable error or more than 20 CE in 24 h; node-04 logged 3 CE over 72 h. [logs/node-04/dmesg.log:7 (8.2); docs/datasheets/CX-7_carrier.md:207 (8.2)]
- node-05 i2c2 NAK from address 0x50 (node-05): SH-20 7.4: SKU-B units do not populate the configuration EEPROM at 0x50; the NAK at boot is expected and harmless. [logs/node-05/dmesg.log:6 (7.4); docs/datasheets/SH-20_sensor_hub.md:171 (7.4)]
- node-08 eth1 link down/up every 6 hours (node-08): SW-24P 8.2: ports in the maintenance VLAN with no LLDP neighbour are power-cycled every 6 h by the port power-save scheduler; the host sees link down and up within about 3 s. eth1 is the maintenance port. [logs/node-08/links.jsonl:1 (8.2); docs/manuals/SW-24P_switch.md:184 (8.2)]
- node-09 12 V rail low alert (node-09): EG-410 9.2: rev A boards read the 12 V input sense 0.6 V low. node-09 is rev A, so 11.44 V + 0.6 V = 12.04 V, a normal rail. [logs/node-09/syslog.log:354 (9.2); config/baseline/node-09.yaml:5; docs/datasheets/EG-410_gateway.md:208 (9.2)]
- node-01 tsc clocksource marked unstable at boot (node-01): EG-410 9.1: the kernel marks tsc unstable and switches to arch_sys_counter on every boot of this SoC; it has no effect on timekeeping. [logs/node-01/dmesg.log:14 (9.1); docs/datasheets/EG-410_gateway.md:207 (9.1)]
- PS-1200 fan tachometers reading 0 RPM (psu-a): PS-1200 5.3: below 35 C inlet ambient the fans stop and the tachometer reports 0 RPM; a fan fault is only indicated by FAN_FAULT in STATUS_WORD. [logs/psu/psu-a.csv:2 (5.3); docs/datasheets/PS-1200_power_shelf.md:245 (5.3)]
