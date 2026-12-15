# Faultline audit (full-context)

Model subq-savant-1.4, 3,081,410 prompt tokens (3,081,344 cached), 57,914 output tokens, 690.4 s, about $0.060.

Five independent root causes explain the misbehaviour across the 72 h window: a VX-2 performance-governor change that pushed psu-b past its temperature-derated limit and brown-out-reset the PB-300; a CX-7 rev C swap that left a GPIO17 overlay driving RS-485 DE on node-02; a BSP upgrade that set SH-20 i2c1 to fast-mode over a 310 pF harness; a fan min_pwm reduction that let node-10 run above 85 C below the required 35 % duty; and a 03:00 snapshot/logrotate collision against an 8 s watchdog on node-01. Several alarming-looking readings (node-09's low 12 V rail, EDAC correctable errors, 6-hourly eth1 flaps, zero-RPM PSU fans) are benign per vendor documentation and are listed under dismissed.

## Root causes

### 1. VX-2 performance governor pushed psu-b past its derated limit, folding back and brown-out-resetting the PB-300

- Category: power; cause node node-03 at 2026-11-02T04:10:00Z; affects node-07 from 2026-11-03T14:07:30Z
- Mechanism: CHG-2291 switched node-03 from schedutil to performance at 2026-11-02T04:10Z; the VX-2 then draws up to 42 W in inference bursts instead of ~22 W (VX-2 5.2), and psu-b channel current stepped from ~4.2 A to ~4.9-5.5 A at 04:10:48. During the hot afternoons the PS-1200 inlet exceeded 40 C, where continuous output per channel derates 3 %/C from 72 W (about 60 W at 45.5 C, PS-1200 C.2). A transient load step past that derated limit drove channel B into foldback and the output sagged to 10.91 V. The sag pulled node-07's 12 V rail to 10.97 V, below the PMX-21 brown-out threshold of 11.1 V; while BOR was asserted the watchdog kick thread was held off, so the hardware watchdog reset the board and the next boot reported RESET_CAUSE=0x04 (PB-300 4.3). The same sequence repeated on 2026-11-04 at 14:20.
  - [cause] tickets/change_log.md:26-26: switch cpufreq governor schedutil -> performance
  - [cause] config/incident/node-03.yaml:14-14: governor: performance
  - [clause] docs/datasheets/VX-2_vision_module.md:165-165 (5.2): 5.2 With the performance governor the module draws up to 42 W during inference bursts; with schedutil it averages 22 W.
  - [link] logs/psu/psu-b.csv:200-200: 2026-11-02T04:10:48Z,B,12.08,4.91,59.2,30.0,0
  - [clause] docs/datasheets/PS-1200_power_shelf.md:263-263 (C.2): A load step that takes a channel past its derated limit drives that channel into foldback and its output can sag to 10.9 V
  - [symptom] logs/psu/psu-b.csv:1808-1808: 2026-11-03T14:07:30Z,B,10.91,5.42,59.1,45.5,3063
  - [symptom] logs/node-07/power.csv:1432-1432: 2026-11-03T14:07:30Z,10.97,4.98,3.29,0.91
  - [clause] docs/datasheets/PB-300_plc_bridge.md:190-190 (4.3): 4.3 Brown-out: the PMX-21 asserts BOR when VIN falls below 11.1 V for more than 40 us.
  - [symptom] logs/node-07/dmesg.log:15-15: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/psu/psu-b.csv:2956-2956: 2026-11-04T14:20:00Z,B,10.91,5.42,59.1,45.0,3003
  - [symptom] logs/node-07/dmesg.log:19-19: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
- Remediation:
  1. Revert node-03 to the schedutil governor or cap VX-2 power so psu-b stays below its derated limit.
  1. Move one of the psu-b loads (node-03, node-07 or node-08) to another channel or shelf.
  1. Alarm on PS-1200 inlet above 40 C and treat the 3 %/C derating as a hard limit.
  1. Verify PB-300 RESET_CAUSE handling per datasheet 4.3 once the rail is stable.

### 2. CX-7 rev C swap left the GPIO17 heartbeat-LED overlay driving RS-485 DE, corrupting node-02 meter traffic

- Category: hardware_mapping; cause node node-02 at 2026-11-02T14:20:00Z; affects node-02, node-09 from 2026-11-02T15:02:00Z
- Mechanism: RMA-0457 replaced node-02's failed CX-7 rev B carrier with a rev C board at 2026-11-02T14:20Z and restored the config snapshot, which still contains the gpio17 heartbeat_led overlay. On rev B, J5 pin 11/GPIO17 is a user GPIO, but on rev C it is the DE input of the UART2 RS-485 transceiver (CX-7 appendix C.3, pinout). Every heartbeat toggle therefore drives DE, corrupting the RS-485 meter traffic on uart2; meterd discards truncated replies and the historian loses feeder_kwh samples.
  - [cause] tickets/rma_history.md:22-22: Replaced with spare CX-7 rev C s/n CX7C-0021
  - [cause] config/incident/node-02.yaml:25-25: gpio17: heartbeat_led
  - [clause] docs/datasheets/CX-7_carrier.md:214-214 (C.3): C.3 Rev C pin change: J5 pin 11 (GPIO17), unused on rev B, drives the DE (driver enable) input of the UART2 RS-485 transceiver on rev C.
  - [link] docs/schematics/CX-7_pinout.md:15-15: | 11 | GPIO17 (user) | GPIO17 / RS485_DE (UART2) |
  - [link] logs/node-02/dmesg.log:13-13: leds-gpio: heartbeat_led bound to GPIO17 (trigger: heartbeat)
  - [symptom] logs/node-02/syslog.log:399-399: slave 0x11 reply discarded: short frame (5 of 9 bytes)
  - [symptom] logs/node-09/syslog.log:1700-1700: series feeder_kwh: 37 samples missing from source 10.20.0.2 in last hour
- Remediation:
  1. Remove the gpio17 heartbeat_led overlay from node-02 and from the config snapshot/template.
  1. Audit every CX-7 rev C node for GPIO17 users before deployment.
  1. Verify uart2 RS-485 error counters and meter poll success after the overlay is removed.

### 3. BSP 4.2.1 set SH-20 i2c1 to 400 kHz over a ~310 pF harness, corrupting coolant-inlet readings and latching the chiller

- Category: config_drift; cause node node-05 at 2026-11-02T09:31:04Z; affects node-05, node-06 from 2026-11-02T11:12:00Z
- Mechanism: CHG-2296 installed BSP 4.2.1 on node-05 at 2026-11-02T09:31Z. That BSP changes the SH-20 device tree so i2c1 defaults to 400 kHz fast-mode on upgrade. node-05's i2c1 harness H-3 is 2.4 m of shielded twisted pair with about 310 pF. Fast-mode is only supported below 150 pF total bus capacitance (SH-20 7.3); above that the rise time exceeds 300 ns, TS-117 words fail CRC, envd retries three times and publishes coolant_inlet with the stale flag. node-06's loop controller consumes env/coolant_inlet: after four stale cycles it forced valve V2 to 100 % and latched chiller demand (OPS-134).
  - [cause] docs/errata/BSP-4.2_release_notes.md:79-79: i2c1 clock-frequency now defaults to 400000 (fast-mode)
  - [cause] tickets/change_log.md:34-34: apply BSP 4.2.1 security update (November CVE batch), no functional change expected
  - [cause] logs/node-05/syslog.log:272-272: installed sh20-bsp 4.2.1, rebooting
  - [link] config/incident/node-05.yaml:20-20: bus_hz: 400000
  - [link] config/baseline/node-05.yaml:20-20: bus_hz: 100000
  - [link] docs/schematics/harness_table.md:25-25: about 310 pF
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): 7.3 Fast-mode is supported only with total bus capacitance below 150 pF.
  - [symptom] logs/node-05/syslog.log:327-327: ch1 coolant_inlet crc retry exhausted (3/3), publishing with stale flag
  - [link] config/topology.json:51-51: "topic": "env/coolant_inlet"
  - [symptom] logs/node-06/syslog.log:1339-1339: coolant_inlet input stale for 4 cycles, valve V2 forced 100 %, chiller demand latched
  - [symptom] tickets/operator_notes.md:46-46: OPS-134 cooling loop on line 2 ran chiller at full demand for no reason, valve V2 found fully open
- Remediation:
  1. Set i2c1 back to 100 kHz standard-mode on node-05 (or shorten/shield the harness below 150 pF).
  1. Pin the i2c1 clock in local configuration so BSP upgrades cannot silently change it.
  1. Confirm coolant_inlet readings are fresh and release the chiller latch.

### 4. Fan min_pwm lowered to 20 left node-10 below the 35 % duty required above 85 C, throttling the broker

- Category: thermal; cause node node-10 at 2026-11-02T02:40:00Z; affects node-10, node-04, node-08 from 2026-11-03T18:51:00Z
- Mechanism: CHG-2305 lowered node-10's fan min_pwm from 40 to 20 after OPS-118. The fan curve is driven by board temperature, so duty settled around 34 % even while the SoC junction climbed above 85 C (peaks around 90 C). EG-410 6.4 requires a minimum fan duty of 35 % for sustained operation above 85 C and states that above 85 C the memory controller throttles (DRAM bandwidth capped at 60 %) and network packet processing latency rises sharply. The node-10 broker throttled from 18:51 on 2026-11-03, and pubq clients on node-04 and node-08 logged 2310 ms ack latency and shed QoS0 frames.
  - [cause] tickets/change_log.md:24-24: lower fan min_pwm 40 -> 20 after noise complaint OPS-118
  - [cause] tickets/operator_notes.md:5-5: OPS-118 line office reports rack R4 fan noise is loud, asks for quieter setting
  - [cause] config/incident/node-10.yaml:17-17: min_pwm: 20
  - [link] config/baseline/node-10.yaml:17-17: min_pwm: 40
  - [clause] docs/datasheets/EG-410_gateway.md:202-202 (6.4): 6.4 Above 85 C junction the memory controller enters thermal throttle
  - [link] logs/node-10/sensors.jsonl:51-51: "fan_pwm": 34
  - [symptom] logs/node-10/dmesg.log:14-14: eg410-thermal: tj 86 C, memc throttle level 2 engaged
  - [link] config/topology.json:31-31: "host": "10.20.0.10"
  - [symptom] logs/node-04/syslog.log:1223-1223: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
  - [symptom] logs/node-08/syslog.log:1233-1233: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
- Remediation:
  1. Restore fan min_pwm to at least 35 (preferably 40) on node-10 per EG-410 6.4.
  1. Re-check the fan curve input: a board-temperature-driven curve keeps duty low while junction is hot.
  1. Address the noise complaint acoustically rather than by reducing minimum fan duty.

### 5. 03:00 full snapshot plus logrotate collided with an 8 s watchdog shorter than the eMMC's 10 s busy period

- Category: race; cause node node-01 at 2026-11-02T06:00:00Z; affects node-01 from 2026-11-03T03:00:46Z
- Mechanism: CHG-2302 moved node-01's nightly full snapshot from 02:00 to 03:00 UTC at 2026-11-02T06:00Z, the same minute as the forced logrotate. The 1.8 GB snapshot plus compression of 41 logs is exactly the sustained-write pattern in which the EM-64 eMMC may run foreground garbage collection and hold DAT0 busy for up to 9.5 s; the EM-64 datasheet requires hosts to tolerate a 10 s busy period and explicitly does not support watchdog timeouts below 10 s. node-01's watchdog timeout is 8 s, so journald's 8 s watchdog expired while snapshotd was blocked and eg410-wdt reset the board on 2026-11-03 and 2026-11-04.
  - [cause] tickets/change_log.md:28-28: move nightly snapshotd run from 02:00 to 03:00 UTC
  - [cause] config/incident/node-01.yaml:24-24: 0 3 * * * snapshotd --full
  - [link] config/baseline/node-01.yaml:24-24: 0 2 * * * snapshotd --full
  - [cause] config/incident/node-01.yaml:12-12: timeout_s: 8
  - [clause] docs/datasheets/EM-64_emmc.md:182-182 (B.4): Hosts must tolerate a 10 s busy period. Host watchdog or I/O timeouts below 10 s are not supported with this part.
  - [link] logs/node-01/syslog.log:781-781: full snapshot started (estimated 1.8 GB)
  - [link] logs/node-01/syslog.log:782-782: rotating 41 logs, compressing
  - [symptom] logs/node-01/syslog.log:783-783: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:784-784: hardware watchdog not serviced, resetting board
  - [symptom] logs/node-01/dmesg.log:12-12: task snapshotd:2231 blocked for more than 8 seconds
  - [symptom] tickets/operator_notes.md:50-50: OPS-136 gateway node-01 was found rebooted again this morning
- Remediation:
  1. Raise node-01's watchdog timeout to at least 10 s (EM-64 B.4).
  1. Stagger snapshotd and logrotate, or move the snapshot back to 02:00.
  1. Throttle or reduce the snapshot write burst so the eMMC busy period stays short.

## Timeline

- 2026-11-02T02:40:00Z node-10 [change] fan min_pwm lowered 40 -> 20 after noise complaint (CHG-2305)
- 2026-11-02T04:10:00Z node-03 [change] cpufreq governor switched schedutil -> performance (CHG-2291)
- 2026-11-02T04:10:48Z psu-b [condition] channel B current steps from ~4.2 A to ~4.9 A after the node-03 governor change
- 2026-11-02T06:00:00Z node-01 [change] nightly full snapshot moved from 02:00 to 03:00 (CHG-2302)
- 2026-11-02T09:31:04Z node-05 [change] BSP 4.2.1 installed; i2c1 defaults to 400 kHz fast-mode
- 2026-11-02T11:12:00Z node-05 [symptom] coolant_inlet CRC retries exhausted, published with stale flag
- 2026-11-02T14:20:00Z node-02 [change] CX-7 rev B replaced by rev C, config restored from snapshot (RMA-0457)
- 2026-11-02T14:31:02Z node-02 [condition] heartbeat_led overlay binds GPIO17, now the UART2 RS-485 DE on rev C
- 2026-11-02T15:02:00Z node-02 [symptom] meter slave reply discarded as a short frame
- 2026-11-03T03:00:46Z node-01 [symptom] journald watchdog timeout (8 s), eg410-wdt resets the gateway
- 2026-11-03T14:07:30Z psu-b [symptom] channel B foldback, output sags to 10.91 V at 45.5 C inlet
- 2026-11-03T14:08:30Z node-07 [symptom] PB-300 reports watchdog reset RESET_CAUSE=0x04
- 2026-11-03T18:51:00Z node-10 [symptom] junction 86 C, memory-controller throttle level 2 engaged
- 2026-11-03T19:12:30Z node-04 [symptom] pubq ack latency 2310 ms from broker 10.20.0.10:8883, QoS0 shedding
- 2026-11-03T23:12:05Z node-06 [symptom] stale coolant_inlet forces valve V2 100 %, chiller demand latched
- 2026-11-04T03:00:46Z node-01 [symptom] second journald watchdog timeout and reset
- 2026-11-04T12:40:00Z node-09 [symptom] historian feeder_kwh series missing 37 samples from node-02
- 2026-11-04T14:20:00Z psu-b [symptom] second channel B foldback (10.91 V)
- 2026-11-04T14:21:00Z node-07 [symptom] second PB-300 watchdog reset

## Dismissed as benign

- node-09 12 V rail reads ~11.4 V (node-09): EG-410 rev A boards read the 12 V input sense 0.6 V low on ADC channel 3; 11.44 V + 0.6 V is a normal ~12.0 V rail. The errata says not to act on rev A 12 V readings without the offset. [logs/node-09/power.csv:2; logs/node-09/syslog.log:354; docs/datasheets/EG-410_gateway.md:208 (9.2)]
- node-04 EDAC correctable memory errors (node-04): Three single-bit correctable errors over 72 h are far below the CX-7 specification of 20 CE per day per board; only an uncorrectable error or more than 20 CE in 24 h warrants replacement. [logs/node-04/dmesg.log:7; docs/datasheets/CX-7_carrier.md:207 (8.2)]
- node-08 eth1 link down/up every 6 hours (node-08): The SW-24P port power-save scheduler power-cycles maintenance-VLAN ports with no LLDP neighbour every 6 h; the host seeing link down and link up within ~3 s is expected and needs no action. [logs/node-08/links.jsonl:1; docs/manuals/SW-24P_switch.md:184 (8.2)]
- PSU fans report 0 RPM at low inlet temperature (psu-a): Zero-RPM mode below 35 C inlet is normal operation, not a fan failure; a real fan fault is only indicated by FAN_FAULT in STATUS_WORD. [logs/psu/psu-a.csv:2; docs/datasheets/PS-1200_power_shelf.md:245 (5.3)]
- node-05 i2c2 NAK from address 0x50 at boot (node-05): SKU-B SH-20 units do not populate the configuration EEPROM at 0x50; the kernel probe NAK is expected and harmless. [logs/node-05/dmesg.log:6; docs/datasheets/SH-20_sensor_hub.md:171 (7.4)]
- node-01 clocksource tsc marked unstable at boot (node-01): EG-410 errata 9.1 says the kernel marks tsc unstable on every boot and switches to arch_sys_counter; this is expected on the SoC and has no effect on timekeeping. [logs/node-01/dmesg.log:14; docs/datasheets/EG-410_gateway.md:207 (9.1)]
