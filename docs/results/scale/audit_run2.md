# Faultline audit (full-context)

Model subq-savant-1.4, 3,081,410 prompt tokens (3,081,344 cached), 53,185 output tokens, 623.7 s, about $0.057.

Five independent causal chains explain the misbehaviour in this 72-hour window: a PSU-B channel foldback (load raised by node-03's performance governor, derated at 45 C inlet) reset the PB-300 PLC bridge and made node-04 hold line outputs; BSP 4.2.1 pushed SH-20 i2c1 to 400 kHz on a 310 pF harness and produced stale coolant readings that latched node-06's chiller; node-01's 8 s watchdog is shorter than the EM-64's 9.5 s eMMC busy time during the 03:00 snapshot+logrotate burst; node-10's lowered fan floor left it below the required 35 % duty and thermally throttled the MQTT broker; and a CX-7 rev C swap kept a GPIO17 heartbeat overlay that toggles the RS-485 DE line on node-02. Other alarming lines are documented normal behaviour: the EG-410 rev A 12 V ADC offset on node-09, the SH-20 SKU-B EEPROM NAK, the switch's 6-hour maintenance-port power save, CX-7 correctable ECC counts, the EG-410 tsc clocksource switch and PS-1200 zero-RPM fan mode.

## Root causes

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

### 2. BSP 4.2.1 ran SH-20 i2c1 at 400 kHz on a 310 pF harness, staling coolant readings and latching the chiller

- Category: config_drift; cause node node-05 at 2026-11-02T09:31:04Z; affects node-05, node-06 from 2026-11-02T11:12:00Z
- Mechanism: BSP 4.2.1 was installed on node-05 at 09:31; its release notes state that the SH-20 device tree now defaults i2c1 to 400 kHz fast-mode on upgrade. The node-05 probe harness H-3 is 2.4 m with about 310 pF, far above the 150 pF fast-mode limit in SH-20 7.3, so rise time exceeded 300 ns, TS-117 probe words failed CRC, envd exhausted its three retries and published coolant_inlet with the stale flag. node-06's loop controller consumed the stale coolant inlet; after four stale cycles it forced valve V2 to 100 % and latched chiller demand (OPS-134).
  - [cause] tickets/change_log.md:34-34: apply BSP 4.2.1 security update (November CVE batch), no functional change expected
  - [cause] logs/node-05/syslog.log:272-272: installed sh20-bsp 4.2.1, rebooting
  - [clause] docs/errata/BSP-4.2_release_notes.md:79-79 (4.2.1): device tree (SH-20): i2c1 clock-frequency now defaults to 400000 (fast-mode) to shorten the probe poll cycle. Existing installs inherit the new default on upgrade.
  - [link] config/incident/node-05.yaml:20-20: bus_hz: 400000
  - [link] docs/schematics/harness_table.md:25-25: | node-05 | i2c1 | H-3 | 2.4 m shielded twisted pair | about 310 pF | TS-117 probes x4: coolant_inlet, coolant_outlet, cabinet_air, ambient |
  - [clause] docs/datasheets/SH-20_sensor_hub.md:170-170 (7.3): Fast-mode is supported only with total bus capacitance below 150 pF. Above that the rise time exceeds 300 ns, probe words arrive corrupted and fail CRC, the firmware retries three times and then publishes the channel with the stale flag set.
  - [symptom] logs/node-05/syslog.log:327-327: ch1 coolant_inlet crc retry exhausted (3/3), publishing with stale flag
  - [symptom] logs/node-06/syslog.log:1339-1339: coolant_inlet input stale for 4 cycles, valve V2 forced 100 %, chiller demand latched
  - [symptom] tickets/operator_notes.md:46-46: OPS-134 cooling loop on line 2 ran chiller at full demand for no reason, valve V2 found fully open
- Remediation:
  1. Set node-05 i2c1 back to 100 kHz standard mode in the device tree, or shorten/shield the harness below 150 pF.
  1. Override the BSP 4.2.1 SH-20 i2c1 default in node-05's configuration.
  1. Make loopctl reject the stale coolant_inlet value and hold the last good value instead of forcing 100 % valve.

### 3. node-01's 8 s watchdog is shorter than the EM-64 eMMC busy time during the 03:00 snapshot+logrotate burst

- Category: config_drift; cause node node-01 at 2026-11-02T06:00:00Z; affects node-01 from 2026-11-03T03:00:37Z
- Mechanism: node-01 runs an 8 s hardware watchdog, shorter than the 10 s busy period the EM-64 eMMC requires. EM-64 B.4 says sustained writes over 400 MB in 60 s can trigger foreground garbage collection and hold DAT0 busy for up to 9.5 s, and that host watchdog or I/O timeouts below 10 s are not supported with this part. CHG-2302 moved the 1.8 GB full snapshotd from 02:00 to 03:00, where it now collides with logrotate --force. The combined write burst drove eMMC GC, snapshotd blocked for more than 8 s, systemd-journald hit its 8 s watchdog limit, and the EG-410 hardware watchdog reset the board. The same cycle repeated the next night.
  - [cause] tickets/change_log.md:28-28: move nightly snapshotd run from 02:00 to 03:00 UTC to align with maintenance window MW-3
  - [cause] config/baseline/node-01.yaml:12-12: timeout_s: 8
  - [link] config/incident/node-01.yaml:24-24: 0 3 * * * snapshotd --full
  - [clause] docs/datasheets/EM-64_emmc.md:182-182 (B.4): Hosts must tolerate a 10 s busy period. Host watchdog or I/O timeouts below 10 s are not supported with this part.
  - [link] logs/node-01/syslog.log:781-781: full snapshot started (estimated 1.8 GB)
  - [link] logs/node-01/syslog.log:782-782: rotating 41 logs, compressing
  - [symptom] logs/node-01/syslog.log:783-783: systemd-journald.service: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:784-784: hardware watchdog not serviced, resetting board
  - [symptom] logs/node-01/dmesg.log:12-12: INFO: task snapshotd:2231 blocked for more than 8 seconds.
  - [symptom] logs/node-01/dmesg.log:13-13: Booting Linux on physical CPU 0x0
  - [symptom] logs/node-01/syslog.log:1432-1432: hardware watchdog not serviced, resetting board
- Remediation:
  1. Raise node-01's watchdog timeout to at least 10 s (15-30 s recommended).
  1. Separate the snapshotd and logrotate schedules as in the baseline (snapshot at 02:00, logrotate at 03:00).
  1. Throttle or serialize the full-snapshot write burst and align it with eMMC BKOPS idle time.

### 4. node-10 fan floor of 34 % is below the required 35 %, causing memory-controller thermal throttle and broker latency

- Category: thermal; cause node node-10 at 2026-11-02T02:40:00Z; affects node-10, node-04, node-08 from 2026-11-03T18:51:00Z
- Mechanism: CHG-2305 lowered node-10's fan min_pwm from 40 to 20 after a noise complaint. From 02:40 the fan ran at about 34 % duty. EG-410 6.4 documents that above 85 C junction the memory controller throttles (DRAM bandwidth capped at 60 % and network packet processing latency sharply higher) and that sustained operation above 85 C requires a minimum fan duty of 35 %. At 18:51 the junction reached 86 C and memc throttle level 2 engaged; while throttled, the MQTT broker on 10.20.0.10:8883 showed 2310 ms ack latency and QoS0 shedding on node-04 and node-08.
  - [cause] tickets/change_log.md:24-24: lower fan min_pwm 40 -> 20 after noise complaint OPS-118 from line office
  - [cause] config/incident/node-10.yaml:17-17: min_pwm: 20
  - [clause] docs/datasheets/EG-410_gateway.md:202-202 (6.4): Sustained operation above 85 C requires a minimum fan duty of 35 %.
  - [link] logs/node-10/sensors.jsonl:51-51: "fan_pwm": 34
  - [symptom] logs/node-10/dmesg.log:14-14: eg410-thermal: tj 86 C, memc throttle level 2 engaged
  - [symptom] logs/node-04/syslog.log:1223-1223: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
  - [symptom] logs/node-08/syslog.log:1233-1233: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
- Remediation:
  1. Restore node-10 min_pwm to at least 35, or enforce a 35 % floor above 80 C while addressing the noise complaint by other means.
  1. Investigate why the fan stayed near 34 % even at 90 C junction - the curve/PID may not be driving it.
  1. Move broker workload or improve cabinet cooling if node-10 must run above 85 C.

### 5. CX-7 rev C swap kept the GPIO17 heartbeat overlay, toggling UART2 RS-485 DE and corrupting meter replies

- Category: hardware_mapping; cause node node-02 at 2026-11-02T14:20:00Z; affects node-02, node-09 from 2026-11-02T15:02:00Z
- Mechanism: RMA-0457 replaced node-02's failed CX-7 rev B with a rev C board and restored the snapshot configuration. The configuration still assigns GPIO17 to the heartbeat LED. On rev C, J5 pin 11/GPIO17 drives the DE input of the UART2 RS-485 transceiver (CX-7 C.3); the heartbeat trigger toggles DE, so meter replies on UART2 are corrupted as short frames. node-09's historian later reports missing feeder_kwh samples from 10.20.0.2.
  - [cause] tickets/rma_history.md:22-22: Replaced with spare CX-7 rev C s/n CX7C-0021, vendor confirms drop-in compatible. Config restored from snapshot.
  - [cause] config/incident/node-02.yaml:25-25: gpio17: heartbeat_led   # status LED on J5 pin 11
  - [clause] docs/datasheets/CX-7_carrier.md:214-214 (C.3): Any device tree overlay or LED trigger that claims GPIO17 will toggle DE and corrupt RS-485 traffic on UART2. Remove such overlays before installing a rev C board.
  - [link] logs/node-02/dmesg.log:12-12: Machine model: CX-7 rev C
  - [link] logs/node-02/dmesg.log:13-13: leds-gpio: heartbeat_led bound to GPIO17 (trigger: heartbeat)
  - [symptom] logs/node-02/syslog.log:399-399: slave 0x11 reply discarded: short frame (5 of 9 bytes)
  - [symptom] logs/node-09/syslog.log:1700-1700: series feeder_kwh: 37 samples missing from source 10.20.0.2 in last hour
- Remediation:
  1. Remove or reassign the GPIO17 heartbeat LED overlay on node-02 now that it carries a rev C CX-7.
  1. Audit all CX-7 rev C nodes for GPIO17 overlays or LED triggers.
  1. Re-verify UART2 RS-485 meter replies after the change.

## Timeline

- 2026-11-01T22:00:00Z node-01 [condition] baseline watchdog timeout is 8 s
- 2026-11-02T02:20:00Z node-10 [change] CHG-2305 opened to lower fan min_pwm 40 -> 20
- 2026-11-02T03:55:00Z node-03 [change] CHG-2291 opened: cpufreq schedutil -> performance
- 2026-11-02T04:10:12Z node-03 [change] cpufreq-tune reloaded with governor=performance
- 2026-11-02T05:30:00Z node-01 [change] CHG-2302 opened to move full snapshotd from 02:00 to 03:00
- 2026-11-02T09:31:04Z node-05 [change] BSP 4.2.1 installed on the SH-20 sensor hub
- 2026-11-02T11:12:00Z node-05 [symptom] coolant_inlet CRC retries exhausted, channel published stale
- 2026-11-02T14:20:00Z node-02 [change] CX-7 rev C installed under RMA-0457, config restored from snapshot
- 2026-11-02T14:31:02Z node-02 [symptom] heartbeat_led bound to GPIO17 on the rev C board
- 2026-11-02T15:02:00Z node-02 [symptom] first short-frame meter reply on UART2
- 2026-11-03T03:00:37Z node-01 [symptom] snapshotd blocked more than 8 s
- 2026-11-03T03:00:48Z node-01 [symptom] hardware watchdog reset the gateway
- 2026-11-03T14:07:30Z psu-b [symptom] channel B sags to 10.91 V at 45.5 C inlet and 5.42 A
- 2026-11-03T14:08:30Z node-07 [symptom] PB-300 watchdog reset, RESET_CAUSE=0x04
- 2026-11-03T14:09:15Z node-04 [symptom] line-2 PLC feed silent 95 s, line controller held outputs
- 2026-11-03T18:51:00Z node-10 [symptom] memory-controller thermal throttle level 2 at tj 86 C
- 2026-11-03T19:12:30Z node-04 [symptom] broker ack latency 2310 ms, QoS0 frames shed
- 2026-11-03T23:12:05Z node-06 [symptom] chiller demand latched after 4 stale coolant_inlet cycles
- 2026-11-04T03:00:48Z node-01 [symptom] second hardware watchdog reset
- 2026-11-04T12:40:00Z node-09 [symptom] 37 feeder_kwh samples missing from node-02
- 2026-11-04T14:20:00Z psu-b [symptom] second channel B sag to 10.91 V
- 2026-11-04T14:21:00Z node-07 [symptom] second PB-300 watchdog reset
- 2026-11-04T14:21:45Z node-04 [symptom] second PLC-feed hold

## Dismissed as benign

- node-05 i2c2 EEPROM NAK at 0x50 (node-05): SKU-B units do not populate the configuration EEPROM on i2c2; the kernel NAK at boot is expected and harmless. [logs/node-05/dmesg.log:6 (7.4)]
- node-09 12 V rail low alert (node-09): node-09 is an EG-410 rev A, whose 12 V input-sense ADC reads 0.6 V low. The 11.44 V reading is really about 12.04 V and matches PSU-A output; no action should be taken on the raw reading. [logs/node-09/syslog.log:354 (9.2)]
- node-08 eth1 link down/up every 6 hours (node-08): eth1 is the maintenance VLAN port with no LLDP neighbour; the switch's port power-save scheduler power-cycles it every 6 hours and the host sees a 3 s link bounce. This is expected. [logs/node-08/links.jsonl:6 (8.2)]
- node-04 correctable ECC errors (node-04): The CX-7's ECC DRAM may log up to 20 correctable errors per day per board without action; node-04 logged only a handful over 72 hours and no uncorrectable error. [logs/node-04/dmesg.log:7 (8.2)]
- node-01 clocksource tsc marked unstable (node-01): On every boot the EG-410 kernel marks tsc unstable and switches to arch_sys_counter; this is expected on this SoC and has no effect on timekeeping. [logs/node-01/dmesg.log:14 (9.1)]
- PSU fans report 0 RPM at low inlet temperature (psu-a): Below 35 C inlet ambient the power shelf runs its fans in zero-RPM mode; 0 RPM is normal and only FAN_FAULT in STATUS_WORD indicates a fan failure. [logs/psu/psu-a.csv:2 (5.3)]
