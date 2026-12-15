# Faultline audit (full-context)

Model subq-savant-1.4, 3,081,410 prompt tokens (3,081,344 cached), 57,720 output tokens, 626.1 s, about $0.060.

Five independent root causes explain the misbehaviour in the 72-hour window: a CX-7 rev C pin remap on node-02 that turned a heartbeat LED into an RS-485 driver-enable, an 8 s watchdog racing the eMMC busy time on node-01 after the full snapshot was moved into the logrotate hour, a BSP 4.2.1 fast-mode i2c1 default on node-05's 310 pF probe harness that made coolant_inlet stale and latched the line-2 chiller on node-06, PS-1200 channel B foldback (load-stepped by node-03's performance governor at ~45 C inlet) that brown-out watchdog-reset node-07's PB-300, and a fan-minimum reduction on node-10 that drove EG-410 memory-controller thermal throttling and broker ack latency. The remaining alarming lines (EDAC correctable errors, node-09's 12 V low alert, the 6-hourly eth1 flaps, zero-RPM PSU fans, the i2c2 0x50 NAK and the tsc clocksource warning) are documented benign behaviours and are listed under dismissed.

## Root causes

### 1. CX-7 rev C remaps GPIO17 to RS-485 DE while node-02 still drives it as a heartbeat LED

- Category: hardware_mapping; cause node node-02 at 2026-11-02T14:20:00Z; affects node-02, node-09 from 2026-11-02T15:02:00Z
- Mechanism: RMA-0457 replaced node-02's failed CX-7 rev B carrier with a rev C board at 14:20 on 11-02. On rev C, J5 pin 11 (GPIO17) is no longer a spare user pin: it drives the DE (driver enable) input of the UART2 RS-485 transceiver (CX-7 Appendix C.3). The node-02 config restored from snapshot still assigns GPIO17 to the heartbeat_led overlay, so the LED trigger toggles DE during every heartbeat while meterd polls the meter slaves on uart2. Slave replies arrive truncated (short frame, 5 of 9 bytes), and the meters/feeder_kwh flow to node-09 loses samples.
  - [cause] tickets/rma_history.md:22-22: Replaced with spare CX-7 rev C s/n CX7C-0021
  - [cause] config/incident/node-02.yaml:24-25: gpio17: heartbeat_led
  - [clause] docs/datasheets/CX-7_carrier.md:214-214 (C.3): Any device tree overlay or LED trigger that claims GPIO17 will toggle DE and corrupt RS-485 traffic on UART2.
  - [link] logs/node-02/dmesg.log:13-13: heartbeat_led bound to GPIO17
  - [symptom] logs/node-02/syslog.log:399-399: slave 0x11 reply discarded: short frame (5 of 9 bytes)
  - [symptom] logs/node-09/syslog.log:1700-1700: 37 samples missing from source 10.20.0.2 in last hour
- Remediation:
  1. Remove the gpio17 heartbeat_led overlay from node-02 or move the status LED to a pin that is not RS-485 DE on rev C
  1. Confirm UART2 RS-485 error counters stop incrementing after the overlay change
  1. Backfill and verify the meter data gap in the historian

### 2. PS-1200 channel B foldback from VX-2 performance-governor bursts at 45 C inlet brown-out resets the PB-300 on node-07

- Category: power; cause node node-03 at 2026-11-02T04:10:00Z; affects node-07, psu-b from 2026-11-03T14:08:30Z
- Mechanism: CHG-2291 switched node-03 from schedutil to performance at 04:10 on 11-02; the VX-2 then draws up to 42 W (about 3.5 A at 12 V) in inference bursts instead of ~22 W average (VX-2 5.2). node-03 shares PS-1200 channel B with node-07 and node-08 (topology). PS-1200 channel B is rated 72 W up to 40 C inlet and derates 3 %/C above 40 C, i.e. only ~60 W at 45.5 C. The burst load takes the channel past that derated limit, so it enters foldback and its output sags to 10.9 V for up to 2 ms (PS-1200 C.2); telemetry captured 10.91 V at 45.5 C. The PB-300's PMX-21 asserts brown-out when VIN is below 11.1 V for more than 40 us, and while BOR is asserted the watchdog kick thread is held off, so the hardware watchdog resets the board and the next boot reports RESET_CAUSE=0x04 (PB-300 4.3). The VX-2 rides through sags to 9 V (VX-2 5.1), so only the PB-300 resets. The same sag/reset recurred around 14:20 on 11-04.
  - [cause] tickets/change_log.md:26-26: switch cpufreq governor schedutil -> performance
  - [clause] docs/datasheets/VX-2_vision_module.md:165-165 (5.2): With the performance governor the module draws up to 42 W during inference bursts; with schedutil it averages 22 W.
  - [link] config/topology.json:14-18: "feeds": ["node-03", "node-07", "node-08"]
  - [link] logs/psu/psu-b.csv:1808-1808: 10.91,5.42,59.1,45.5
  - [clause] docs/datasheets/PS-1200_power_shelf.md:263-263 (C.2): A load step that takes a channel past its derated limit drives that channel into foldback and its output can sag to 10.9 V for up to 2 ms before it recovers.
  - [clause] docs/datasheets/PB-300_plc_bridge.md:190-190 (4.3): Brief input sags below 11.1 V therefore appear as watchdog resets, not as power loss.
  - [symptom] logs/node-07/dmesg.log:15-15: last reset caused by watchdog (RESET_CAUSE=0x04)
  - [symptom] logs/node-07/syslog.log:1056-1056: previous run ended with RESET_CAUSE=0x04
  - [symptom] logs/node-07/dmesg.log:19-19: last reset caused by watchdog (RESET_CAUSE=0x04)
- Remediation:
  1. Restore schedutil on node-03 (or cap VX-2 burst power) so channel B stays under its derated limit
  1. Improve rack inlet temperature or move node-07 to a less loaded PSU channel
  1. Verify PB-300 RESET_CAUSE clears after the load step is removed

### 3. BSP 4.2.1 defaults SH-20 i2c1 to 400 kHz fast-mode on a 310 pF harness, making coolant_inlet stale and latching the chiller

- Category: config_drift; cause node node-05 at 2026-11-02T09:30:00Z; affects node-05, node-06 from 2026-11-02T11:12:00Z
- Mechanism: CHG-2296 applied BSP 4.2.1 to node-05 (installed 09:31, reboot). The 4.2.1 release notes change the SH-20 device tree so i2c1 clock-frequency defaults to 400000 (fast-mode) and existing installs inherit it on upgrade. The TS-117 probe harness H-3 is 2.4 m of shielded twisted pair with about 310 pF. SH-20 7.3 supports fast-mode only below 150 pF; above that the rise time exceeds 300 ns, probe words arrive corrupted and fail CRC, envd retries three times and publishes the channel with the stale flag. node-06 consumes env/coolant_inlet; after 4 stale cycles loopctl forced valve V2 to 100 % and latched chiller demand, which an operator had to release.
  - [cause] tickets/change_log.md:34-34: apply BSP 4.2.1 security update
  - [cause] config/incident/node-05.yaml:20-20: bus_hz: 400000
  - [clause] docs/errata/BSP-4.2_release_notes.md:79-79 (4.2.1): device tree (SH-20): i2c1 clock-frequency now defaults to 400000 (fast-mode)
  - [link] docs/schematics/harness_table.md:25-25: about 310 pF
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): Fast-mode is supported only with total bus capacitance below 150 pF.
  - [link] logs/node-05/syslog.log:272-272: installed sh20-bsp 4.2.1, rebooting
  - [symptom] logs/node-05/syslog.log:327-327: ch1 coolant_inlet crc retry exhausted (3/3), publishing with stale flag
  - [symptom] logs/node-06/syslog.log:1339-1339: coolant_inlet input stale for 4 cycles, valve V2 forced 100 %, chiller demand latched
  - [symptom] tickets/operator_notes.md:46-46: ran chiller at full demand for no reason
- Remediation:
  1. Set node-05 i2c1 back to 100 kHz standard-mode (or shorten the harness so capacitance is below 150 pF)
  1. Roll back the SH-20 i2c1 device-tree default in the BSP
  1. Confirm coolant_inlet is no longer published stale before re-enabling chiller latch logic

### 4. 8 s watchdog is shorter than the eMMC worst-case busy time; moving the full snapshot into the 03:00 logrotate hour triggers nightly node-01 resets

- Category: race; cause node node-01 at 2026-11-02T06:00:00Z; affects node-01 from 2026-11-03T03:00:37Z
- Mechanism: CHG-2302 moved the nightly full snapshotd run from 02:00 to 03:00, the same hour as logrotate. The full snapshot is about 1.8 GB and logrotate compresses 41 logs, creating sustained eMMC writes. The EM-64 can hold DAT0 busy for up to 9.5 s under sustained writes and explicitly does not support host watchdog or I/O timeouts below 10 s (EM-64 B.4). node-01's EG-410 watchdog timeout is 8 s, so journald missed its 8 s watchdog while snapshotd was blocked for more than 8 s, and eg410-wdt reset the board at 03:00:48. The same sequence repeated at 03:00 on 11-04.
  - [cause] tickets/change_log.md:28-28: move nightly snapshotd run from 02:00 to 03:00 UTC
  - [cause] config/incident/node-01.yaml:23-24: 0 3 * * * snapshotd --full
  - [cause] config/incident/node-01.yaml:12-12: timeout_s: 8
  - [clause] docs/datasheets/EM-64_emmc.md:182-182 (B.4): Hosts must tolerate a 10 s busy period. Host watchdog or I/O timeouts below 10 s are not supported with this part.
  - [link] logs/node-01/syslog.log:781-782: full snapshot started (estimated 1.8 GB)
  - [symptom] logs/node-01/dmesg.log:12-13: INFO: task snapshotd:2231 blocked for more than 8 seconds.
  - [symptom] logs/node-01/syslog.log:783-783: Watchdog timeout (limit 8s)
  - [symptom] logs/node-01/syslog.log:784-784: hardware watchdog not serviced, resetting board
  - [symptom] logs/node-01/syslog.log:1431-1432: hardware watchdog not serviced, resetting board
- Remediation:
  1. Move the full snapshot back out of the logrotate hour, or stagger the two jobs
  1. Raise the node-01 watchdog timeout above the 10 s eMMC busy-period requirement (or move snapshot storage off the eMMC)
  1. Re-check that no reboot occurs for 24 h after the schedule change

### 5. Fan min_pwm lowered below the 35 % floor, driving EG-410 memory-controller thermal throttle and MQTT broker latency on node-10

- Category: thermal; cause node node-10 at 2026-11-02T02:40:00Z; affects node-10, node-04 from 2026-11-03T18:51:00Z
- Mechanism: CHG-2305 lowered node-10's fan min_pwm from 40 to 20 after a noise complaint (OPS-118); the observed fan duty fell from 40 to 34 %, below the 35 % minimum the EG-410 requires for sustained operation above 85 C junction (EG-410 6.4). Junction temperature climbed into the high 80s/low 90s, the memory controller entered thermal throttle at 86 C (refresh doubled, DRAM bandwidth capped at 60 %, packet latency sharply higher), and MQTT broker ack latency reached 2310 ms, causing node-04's publisher to shed QoS0 frames. The throttle released at 79 C on 11-03 21:40.
  - [cause] tickets/change_log.md:24-24: lower fan min_pwm 40 -> 20 after noise complaint
  - [cause] config/incident/node-10.yaml:17-17: min_pwm: 20
  - [link] logs/node-10/sensors.jsonl:51-51: "fan_pwm": 34
  - [clause] docs/datasheets/EG-410_gateway.md:202-202 (6.4): Sustained operation above 85 C requires a minimum fan duty of 35 %.
  - [symptom] logs/node-10/dmesg.log:14-14: tj 86 C, memc throttle level 2 engaged
  - [symptom] logs/node-04/syslog.log:1223-1223: ack latency 2310 ms from 10.20.0.10:8883
- Remediation:
  1. Restore node-10 fan min_pwm to at least 35 % (or the datasheet-required floor)
  1. Address the noise complaint with ducting/mounting instead of lowering fan duty
  1. Watch junction temperature and throttle counters for 24 h after the change

## Timeline

- 2026-11-02T02:40:00Z node-10 [change] fan min_pwm lowered 40 -> 20 (CHG-2305); observed fan_pwm drops to 34
- 2026-11-02T04:10:00Z node-03 [change] cpufreq governor switched schedutil -> performance (CHG-2291)
- 2026-11-02T06:00:00Z node-01 [change] snapshotd moved from 02:00 to 03:00 (CHG-2302)
- 2026-11-02T09:31:04Z node-05 [change] BSP 4.2.1 installed and rebooted (CHG-2296)
- 2026-11-02T11:12:00Z node-05 [symptom] coolant_inlet CRC retries exhausted, published stale
- 2026-11-02T14:20:00Z node-02 [change] CX-7 rev C carrier installed (RMA-0457)
- 2026-11-02T14:31:02Z node-02 [condition] heartbeat_led bound to GPIO17 (RS-485 DE on rev C)
- 2026-11-02T15:02:00Z node-02 [symptom] meter slave reply truncated (short frame 5 of 9 bytes)
- 2026-11-03T03:00:48Z node-01 [symptom] hardware watchdog reset during full snapshot + logrotate
- 2026-11-03T14:07:30Z psu-b [condition] channel B output sags to 10.91 V at 45.5 C inlet
- 2026-11-03T14:08:30Z node-07 [symptom] PB-300 watchdog reset, RESET_CAUSE=0x04
- 2026-11-03T18:51:00Z node-10 [symptom] memory-controller thermal throttle engaged at 86 C
- 2026-11-03T19:12:30Z node-04 [symptom] MQTT ack latency 2310 ms, QoS0 frames shed
- 2026-11-03T23:12:05Z node-06 [symptom] chiller demand latched from stale coolant_inlet
- 2026-11-04T03:00:48Z node-01 [symptom] second hardware watchdog reset
- 2026-11-04T12:40:00Z node-09 [symptom] feeder_kwh samples missing from node-02
- 2026-11-04T14:21:00Z node-07 [symptom] second PB-300 watchdog reset, RESET_CAUSE=0x04

## Dismissed as benign

- CX-7 EDAC correctable errors on node-04 (node-04): The CX-7 datasheet allows up to 20 correctable errors per day per board with no action; node-04 logged 3 CE over 3 days and no uncorrectable errors. [logs/node-04/dmesg.log:7; docs/datasheets/CX-7_carrier.md:207 (8.2)]
- rail_12v_low alert on node-09 (node-09): node-09 is an EG-410 rev A; its 12 V sense ADC reads 0.6 V low. 11.44 V + 0.6 V = 12.04 V, matching the healthy psu-a output. [logs/node-09/syslog.log:354; docs/datasheets/EG-410_gateway.md:208 (9.2); config/baseline/node-09.yaml:5]
- eth1 link down/up every 6 hours on node-08 (node-08): The SW-24P port power-save scheduler power-cycles maintenance-VLAN ports with no LLDP neighbour every 6 hours; the host sees a ~3 s link bounce, which is expected. [logs/node-08/links.jsonl:1; docs/manuals/SW-24P_switch.md:184 (8.2)]
- PSU fans reporting 0 RPM (psu-a): Below 35 C inlet ambient the PS-1200 runs zero-RPM mode; a stopped fan with 0 tach is normal and only FAN_FAULT in STATUS_WORD indicates failure. [logs/psu/psu-a.csv:2; docs/datasheets/PS-1200_power_shelf.md:245 (5.3)]
- i2c-2 NAK from 0x50 on node-05 (node-05): SKU-B SH-20 units do not populate the i2c2 configuration EEPROM; the boot-time NAK is expected and harmless. [logs/node-05/dmesg.log:6; docs/datasheets/SH-20_sensor_hub.md:171 (7.4)]
- tsc clocksource marked unstable on EG-410 nodes (node-01): The EG-410 errata states the kernel always marks tsc unstable at boot and switches to arch_sys_counter; timekeeping is unaffected. [logs/node-01/dmesg.log:14; docs/datasheets/EG-410_gateway.md:207 (9.1)]
