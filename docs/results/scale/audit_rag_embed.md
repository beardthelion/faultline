# Faultline audit (rag-embed-budget22697)

Model subq-savant-1.4, 22,990 prompt tokens (0 cached), 48,524 output tokens, 810.1 s, about $0.027.

Three evidence-backed root causes explain the window: node-04's CX-7 UART2 RS-485 configuration/segment integrity problem propagates as coolant-sensor CRC failures, loop-controller excursions and PB300 watchdog resets; node-01 resets because logrotate and snapshotd I/O starve the watchdog; and node-10's mosquitto broker shows 2.31 s ack latency that forces node-04 pubq to shed QoS0 frames. The VX-2 SoC temperature rise and the common kernel/rsyslog messages are consistent with the configured fan curve and benign defaults, so they are dismissed rather than treated as faults.

## Root causes

### 1. CX-7 UART2 RS-485 fieldbus misconfiguration on node-04

- Category: config_drift; cause node node-04 at 2026-11-01T22:00:00Z; affects node-05, node-06, node-07 from 2026-11-03T14:08:30.000Z
- Mechanism: node-04 is the line controller and the baseline exposes its RS-485 UART2 at 19200 baud. On that segment, node-05's ch1 coolant-inlet sensor exhausts its 3/3 CRC retries and publishes stale data, node-06's loop controller consumes implausible coolant values (for example 30.8 C) and swings valve V2, and node-07's plcbridge keeps entering fieldbus resync; when the PB300 watchdog is not serviced the board resets with RESET_CAUSE=0x04. The limits crossed are the sensor retry limit and the PB300 watchdog service interval.
  - [cause] config/baseline/node-04.yaml:20-20: mode: rs485
  - [cause] config/baseline/node-04.yaml:21-21: baud: 19200
  - [link] logs/node-07/syslog.log:1056-1056: boot complete, previous run ended with RESET_CAUSE=0x04, fieldbus resync started
  - [symptom] logs/node-05/syslog.log:1184-1184: ch1 coolant_inlet crc retry exhausted (3/3), publishing with stale flag
  - [symptom] logs/node-06/syslog.log:1655-1655: valve V2 46 %, coolant_inlet 30.8 C
  - [symptom] logs/node-07/dmesg.log:15-15: pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)
- Remediation:
  1. Validate UART2 RS-485 baud, parity, termination and cabling against the fieldbus device list; swap node-04 UART2 or the segment cable with a known-good controller.
  1. Repair or replace the ch1 coolant-inlet sensor and confirm node-06 receives valid coolant values.
  1. Keep node-07 out of the resync loop until bus errors stop, and verify the PB300 watchdog timeout against the worst-case fieldbus resync time.

### 2. Watchdog starvation during overlapping logrotate and snapshotd I/O on node-01

- Category: race; cause node node-01 at 2026-11-03T03:00:02.414Z; affects node-01 from 2026-11-03T03:00:46.722Z
- Mechanism: At 03:00 logrotate compresses 41 logs while snapshotd is doing an incremental snapshot. snapshotd blocks for more than 8 seconds, systemd-journald misses its 8 s watchdog, and the EG-410 hardware watchdog is not serviced, resetting the board. The same 03:00 pattern recurs the next day.
  - [cause] logs/node-01/syslog.log:782-782: rotating 41 logs, compressing
  - [clause] logs/node-01/syslog.log:783-783: systemd-journald.service: Watchdog timeout (limit 8s)!
  - [symptom] logs/node-01/syslog.log:784-784: eg410-wdt: hardware watchdog not serviced, resetting board
  - [link] logs/node-01/dmesg.log:24-24: INFO: task snapshotd:2231 blocked for more than 8 seconds.
- Remediation:
  1. Stagger logrotate and snapshotd, and add ionice/nice or reduce log compression pressure.
  1. Move snapshots and logs off the boot eMMC, or increase the watchdog margin where the EG-410 hardware permits it.
  1. Alert on snapshotd I/O latency and journald watchdog expirations before the hardware reset.

### 3. Message-broker backpressure on node-10

- Category: other; cause node node-10 at 2026-11-03T19:12:30.850Z; affects node-04 from 2026-11-03T19:12:30.850Z
- Mechanism: node-04 pubq publishes to 10.20.0.10:8883, the mosquitto broker on node-10. Broker ack latency reaches 2310 ms, exceeding pubq's QoS0 queue window, so pubq sheds QoS0 frames; the identical latency is logged again at 20:01. The broker is the earliest identified bottleneck, although node-10's own logs are not in the retrieved excerpts.
  - [cause] config/baseline/node-10.yaml:21-21: services: [chronyd, sshd, node-exporter, mosquitto]
  - [symptom] logs/node-04/syslog.log:1223-1223: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
  - [symptom] logs/node-04/syslog.log:1246-1246: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames
- Remediation:
  1. Inspect node-10 mosquitto CPU, disk, network and client queue depth, and reduce publish rate or raise QoS for critical frames.
  1. Add broker-side latency and queue metrics so the bottleneck can be distinguished from node-04 pubq starvation.

## Timeline

- 2026-11-01T22:00:00Z node-04 [condition] Baseline shows UART2 in RS-485 mode at 19200 baud.
- 2026-11-03T03:00:02.414Z node-01 [change] logrotate starts rotating and compressing 41 logs.
- 2026-11-03T03:00:46.722Z node-01 [symptom] systemd-journald watchdog expires at 8 s.
- 2026-11-03T03:00:48.736Z node-01 [symptom] EG-410 hardware watchdog resets the board.
- 2026-11-03T14:08:30.000Z node-07 [symptom] PB300 watchdog reset with RESET_CAUSE=0x04.
- 2026-11-03T17:55:00.300Z node-05 [symptom] Coolant-inlet ch1 CRC retries exhausted; stale value published.
- 2026-11-03T19:12:30.850Z node-04 [symptom] pubq reports 2310 ms broker ack latency and sheds QoS0 frames.
- 2026-11-04T03:00:37.000Z node-01 [symptom] Recurrence: snapshotd blocked for more than 8 s.
- 2026-11-04T10:53:50.035Z node-06 [symptom] Loop controller logs coolant-inlet value of 30.8 C.
- 2026-11-04T14:21:00.000Z node-07 [symptom] Second PB300 watchdog reset.

## Dismissed as benign

- VX-2 SoC temperature rise on node-02/node-08 (node-02): The fan PWM tracks the configured curve against board temperature: at board ~56 C the curve [[40,30],[60,50],[75,80],[85,100]] yields about 46-50% PWM, matching the observed 45-50%. SoC ~76 C remains below the curve's 85 C upper point, and no throttle or shutdown is logged. [config/baseline/node-08.yaml:16; logs/node-02/sensors.jsonl:1201; logs/node-08/sensors.jsonl:1217]
- nf_conntrack helper-assignment messages (node-01): This is the kernel's secure default notice, not an error, and it appears on many nodes. [logs/node-01/syslog.log:165]
- UFW blocks of UDP/5353 mDNS (node-01): mDNS multicast is expected on the edge network; the firewall is applying normal policy. [logs/node-01/syslog.log:792]
- rsyslog imjournal rate-limit drops (node-01): rsyslog rate limiting under bursty logging drops messages; it is a logging-visibility issue, not a hardware fault. [logs/node-01/syslog.log:161]
- chronyd source-selection offsets (node-01): Sub-10 ms offsets to the site NTP source are normal time-sync corrections. [logs/node-01/syslog.log:162]
- DHCP renewals on eth1 maintenance interface (node-01): eth1 is the 100 Mbit maintenance VLAN 99 interface, so DHCPACKs are expected. [logs/node-01/syslog.log:787; config/baseline/node-03.yaml:20]
- perf event sample-rate self-tuning (node-01): The kernel lowers perf_event_max_sample_rate when interrupts are slow; this is self-tuning information, not a hardware fault. [logs/node-01/dmesg.log:15]
