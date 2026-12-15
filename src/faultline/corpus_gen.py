"""Deterministic synthetic incident bundle for a 10-node edge fleet over 72 hours.

Everything is derived from one seed. Five multi-hop faults and six red herrings are planted at
fixed times; the noise around them grows with the density factor. The ground truth is written
to a separate directory and is never part of the bundle.
"""

from __future__ import annotations

import json
import math
import random
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

T0 = datetime(2026, 11, 2, 0, 0, 0, tzinfo=timezone.utc)
HOURS = 72
DURATION = HOURS * 3600
TRUTH_SENTINEL = "faultline_ground_truth"


def H(h: float, m: float = 0, s: float = 0) -> int:
    return int(h * 3600 + m * 60 + s)


def ts(sec: int, ms: int = 0) -> str:
    return (T0 + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S") + f".{ms:03d}Z"


def tshort(sec: int) -> str:
    return (T0 + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")


def tplus(sec: int) -> str:
    h, rem = divmod(sec, 3600)
    return f"T+{h:02d}:{rem // 60:02d}"


NODES: dict[str, dict] = {
    "node-01": dict(role="site gateway", board="EG-410", rev="B", psu="psu-a", ip="10.20.0.1"),
    "node-02": dict(role="meter concentrator", board="CX-7", rev="C", psu="psu-a", ip="10.20.0.2"),
    "node-03": dict(role="vision inference", board="VX-2", rev="A", psu="psu-b", ip="10.20.0.3"),
    "node-04": dict(role="line controller A", board="CX-7", rev="B", psu="psu-a", ip="10.20.0.4"),
    "node-05": dict(role="environment sensor hub", board="SH-20", rev="A", psu="psu-c", ip="10.20.0.5"),
    "node-06": dict(role="cooling loop controller", board="CX-7", rev="B", psu="psu-c", ip="10.20.0.6"),
    "node-07": dict(role="PLC bridge", board="PB-300", rev="D", psu="psu-b", ip="10.20.0.7"),
    "node-08": dict(role="camera ingest", board="VX-2", rev="A", psu="psu-b", ip="10.20.0.8"),
    "node-09": dict(role="historian", board="EG-410", rev="A", psu="psu-a", ip="10.20.0.9"),
    "node-10": dict(role="message broker", board="EG-410", rev="B", psu="psu-c", ip="10.20.0.10"),
}
PSUS = {"psu-a": ["node-01", "node-02", "node-04", "node-09"], "psu-b": ["node-03", "node-07", "node-08"],
        "psu-c": ["node-05", "node-06", "node-10"]}


@dataclass
class Doc:
    """A file under construction. Lines can carry a mark so the ground truth knows their number."""

    path: str
    lines: list[str] = field(default_factory=list)
    marks: dict[str, int] = field(default_factory=dict)

    def add(self, line: str, mark: str | None = None) -> None:
        self.lines.append(line)
        if mark:
            if mark in self.marks:
                raise ValueError(f"duplicate mark {mark}")
            self.marks[mark] = len(self.lines)


class TimedDoc:
    """A log or time series: events are collected out of order and sorted by time on render."""

    def __init__(self, path: str, header: list[str] | None = None) -> None:
        self.path = path
        self.header = header or []
        self.events: list[tuple[int, int, str, str | None]] = []
        self._seq = 0

    def at(self, sec: int, line: str, mark: str | None = None) -> None:
        self._seq += 1
        self.events.append((sec, self._seq, line, mark))

    def render(self) -> Doc:
        doc = Doc(self.path)
        for h in self.header:
            doc.add(h)
        for _sec, _seq, line, mark in sorted(self.events, key=lambda e: (e[0], e[1])):
            doc.add(line, mark)
        return doc


# --------------------------------------------------------------------------------------------
# Reference documents (datasheets, manuals, errata, runbooks, schematics)
# --------------------------------------------------------------------------------------------

FILLER_TOPICS = [
    ("Absolute maximum ratings", ["Parameter", "Min", "Typ", "Max", "Unit"]),
    ("Recommended operating conditions", ["Parameter", "Min", "Typ", "Max", "Unit"]),
    ("Electrical characteristics", ["Symbol", "Condition", "Min", "Max", "Unit"]),
    ("Timing characteristics", ["Symbol", "Description", "Min", "Max", "Unit"]),
    ("Register summary", ["Offset", "Name", "Reset", "Access", "Description"]),
    ("Connector reference", ["Ref", "Pin", "Signal", "Dir", "Note"]),
]
PARAMS = ["VIN", "VDD_IO", "VDD_CORE", "VREF", "IIN", "IQ", "TJ", "TA", "fCLK", "tSU", "tHD", "tPD", "tRISE",
          "tFALL", "VOH", "VOL", "VIH", "VIL", "ILEAK", "CIN", "RPU", "RPD", "PDISS", "fSW", "tSTART", "tRST"]
REGS = ["CTRL", "STATUS", "IRQ_EN", "IRQ_STAT", "CLK_DIV", "PWR_CFG", "GPIO_DIR", "GPIO_OUT", "GPIO_IN",
        "SPI_CFG", "UART_BAUD", "WDT_CFG", "WDT_KICK", "ADC_CFG", "ADC_DATA", "TEMP_LIM", "FAN_CFG", "BOOT_CFG",
        "SCRATCH", "VERSION", "ECC_CFG", "ECC_CNT", "LINK_CFG", "LINK_STAT", "PHY_CTRL", "PHY_STAT"]
UNITS = ["V", "mV", "mA", "uA", "C", "MHz", "kHz", "ns", "us", "ms", "pF", "kOhm", "W"]
NOTE_SENTENCES = [
    "Values apply across the full operating temperature range unless noted.",
    "Characterised on the reference design with the recommended layout; not production tested.",
    "Exceeding these limits for extended periods may affect reliability.",
    "Guaranteed by design and characterisation.",
    "Measured with a 10 cm lead and the decoupling network described in the layout guide.",
    "The reset value is loaded on power-on reset and on watchdog reset, but not on soft reset.",
    "Reserved bits read as zero and must be written as zero.",
    "Timing measured at 50 % of the supply swing with a 15 pF load.",
    "Typical values are at 25 C and nominal supply.",
    "Production units are screened at 85 C; values at other temperatures are characterised.",
]


def _filler_section(rng: random.Random, doc: Doc, num: str, title: str, cols: list[str], rows: int) -> None:
    doc.add(f"## {num} {title}")
    doc.add("")
    doc.add("| " + " | ".join(cols) + " |")
    doc.add("|" + "---|" * len(cols))
    for _ in range(rows):
        if cols[0] == "Offset":
            cells = [f"0x{rng.randrange(0, 0x400, 4):03X}", rng.choice(REGS), f"0x{rng.randrange(0, 0xFFFF):04X}",
                     rng.choice(["RW", "RO", "W1C", "WO"]), rng.choice(["control bits", "status flags", "counter",
                     "divider", "threshold", "mask", "latched event", "reserved"])]
        elif cols[0] == "Ref":
            cells = [f"J{rng.randint(1, 9)}", str(rng.randint(1, 40)), rng.choice(["GND", "3V3", "5V", "SDA", "SCL",
                     "TXD", "RXD", "MOSI", "MISO", "SCK", "CS0", "GPIO", "NC", "PWM", "TACH"]),
                     rng.choice(["in", "out", "io", "pwr"]), rng.choice(["-", "ESD protected", "5V tolerant", "open drain"])]
        elif cols[0] == "Parameter":
            base = rng.uniform(0.5, 120)
            cells = [rng.choice(PARAMS), f"{base:.2f}", f"{base * 1.1:.2f}", f"{base * 1.3:.2f}", rng.choice(UNITS)]
        else:
            base = rng.uniform(0.5, 120)
            cells = [rng.choice(PARAMS), rng.choice(["-", "TA=25C", "full range", "VIN=12V", "no load", "1 kHz"]),
                     f"{base:.2f}", f"{base * rng.uniform(1.05, 1.6):.2f}", rng.choice(UNITS)]
        doc.add("| " + " | ".join(cells) + " |")
    doc.add("")
    for _ in range(rng.randint(1, 3)):
        doc.add(" ".join(rng.sample(NOTE_SENTENCES, 2)))
    doc.add("")


def _datasheet(rng: random.Random, path: str, title: str, intro: list[str],
               planted: list[tuple[str, list[tuple[str, str | None]]]], filler_sections: int) -> Doc:
    """planted: (section heading, [(line, mark)]) placed after the filler sections, like late chapters and appendices."""
    doc = Doc(path)
    doc.add(f"# {title}")
    doc.add("")
    for line in intro:
        doc.add(line)
    doc.add("")
    for i in range(filler_sections):
        t, cols = FILLER_TOPICS[i % len(FILLER_TOPICS)]
        _filler_section(rng, doc, f"{i + 1}.", t, cols, rng.randint(10, 18))
    for heading, lines in planted:
        doc.add(f"## {heading}")
        doc.add("")
        for line, mark in lines:
            doc.add(line, mark)
        doc.add("")
    doc.add("Document revision history is maintained by the vendor portal. This copy was exported for site use.")
    return doc


def reference_docs(rng: random.Random) -> list[Doc]:
    docs: list[Doc] = []
    docs.append(_datasheet(rng, "docs/datasheets/PS-1200_power_shelf.md", "PS-1200 Power Shelf, Datasheet rev 7",
        ["Three-channel 12 V DC shelf for edge racks. Each channel (A, B, C) is independently regulated and monitored.",
         "Telemetry: output voltage, current, power, inlet ambient and fan tachometer per channel over PMBus."],
        [("5. Fan and acoustics", [
            ("5.1 Fans run under closed-loop control from the inlet ambient sensor.", None),
            ("5.2 Fan speed is reported in RPM on the TACH register per channel.", None),
            ("5.3 Zero-RPM mode: below 35 C inlet ambient the fans stop and the tachometer reports 0 RPM. This is normal operation and is not a fan failure; a fan fault is only indicated by FAN_FAULT in STATUS_WORD.", "RH2_clause"),
            ("5.4 Above 35 C the fans restart within 2 s.", None)]),
         ("Appendix A. PMBus command list", [(f"A.{i} {c}: see PMBus 1.3 part II.", None) for i, c in enumerate(
            ["VOUT_MODE", "VOUT_COMMAND", "IOUT_OC_FAULT_LIMIT", "OT_WARN_LIMIT", "STATUS_WORD", "READ_VIN", "READ_IOUT",
             "READ_TEMPERATURE_1", "READ_FAN_SPEED_1"], 1)]),
         ("Appendix C. Derating and transient behaviour", [
            ("C.1 Ratings in section 2 assume 40 C inlet ambient or below and continuous load.", None),
            ("C.2 Thermal derating: continuous output per channel is 72 W up to 40 C inlet ambient. Above 40 C derate linearly by 3 % per degree C (for example 59 W at 46 C). A load step that takes a channel past its derated limit drives that channel into foldback and its output can sag to 10.9 V for up to 2 ms before it recovers. Downstream loads must tolerate this sag or the channel must be kept below its derated limit.", "F1_clause_psu"),
            ("C.3 Channels are independent: foldback on one channel does not affect the other two.", None),
            ("C.4 Hold-up time at full load is 12 ms.", None)])],
        filler_sections=10))
    docs.append(_datasheet(rng, "docs/datasheets/PB-300_plc_bridge.md", "PB-300 PLC Bridge Board, Hardware Manual rev D",
        ["Fieldbus-to-Ethernet bridge for line PLCs. Single 12 V input, PMX-21 PMIC, hardware watchdog."],
        [("4. Power supervision", [
            ("4.1 Input range 11.4 V to 13.2 V. The PMX-21 PMIC generates all on-board rails.", None),
            ("4.2 Input reverse polarity protection to -16 V.", None),
            ("4.3 Brown-out: the PMX-21 asserts BOR when VIN falls below 11.1 V for more than 40 us. While BOR is asserted the watchdog kick thread is held off. If BOR overlaps a kick interval the hardware watchdog resets the board and the next boot reports RESET_CAUSE=0x04. Brief input sags below 11.1 V therefore appear as watchdog resets, not as power loss.", "F1_clause_pb300"),
            ("4.4 RESET_CAUSE codes: 0x01 power-on, 0x02 software, 0x04 watchdog, 0x08 thermal.", None)])],
        filler_sections=8))
    docs.append(_datasheet(rng, "docs/datasheets/EM-64_emmc.md", "EM-64 eMMC 5.1 Module, Datasheet rev 3",
        ["64 GB eMMC 5.1 module used on EG-410 gateways. HS200, 8-bit bus."],
        [("Appendix B. Background operations and busy time", [
            ("B.1 BKOPS is enabled by default and runs while the host is idle.", None),
            ("B.2 Sequential write throughput is 160 MB/s typical.", None),
            ("B.3 Cache flush latency is below 200 ms typical.", None),
            ("B.4 When sustained writes exceed 400 MB within 60 s, the device may run foreground garbage collection and hold DAT0 busy for up to 9.5 s. Hosts must tolerate a 10 s busy period. Host watchdog or I/O timeouts below 10 s are not supported with this part.", "F3_clause"),
            ("B.5 Power loss during BKOPS is safe; the mapping table is journaled.", None)])],
        filler_sections=8))
    docs.append(_datasheet(rng, "docs/datasheets/EG-410_gateway.md", "EG-410 Edge Gateway, Hardware Reference rev B",
        ["Quad-core gateway SoC board with 8 GB LPDDR4, EM-64 eMMC, two GbE ports and a hardware watchdog."],
        [("6. Thermal", [
            ("6.1 Junction temperature is reported by thermal_zone0.", None),
            ("6.2 The fan controller follows the curve in /etc/fan.conf, bounded below by min_pwm.", None),
            ("6.3 Maximum junction temperature 105 C; critical shutdown at 103 C.", None),
            ("6.4 Above 85 C junction the memory controller enters thermal throttle: refresh rate doubles and DRAM bandwidth is capped at 60 %. Network packet processing latency rises sharply under throttle. Sustained operation above 85 C requires a minimum fan duty of 35 %.", "F4_clause"),
            ("6.5 Thermal throttle releases below 80 C.", None)]),
         ("9. Errata and known behaviours", [
            ("9.1 On every boot the kernel marks clocksource tsc as unstable and switches to arch_sys_counter. This is expected on this SoC and has no effect on timekeeping.", "RH5_clause"),
            ("9.2 Board rev A only: ADC channel 3 (12 V input sense) reads 0.6 V low. True input voltage = reading + 0.6 V. Fixed on rev B. Do not act on 12 V readings from rev A boards without applying the offset.", "RH4_clause"),
            ("9.3 USB port 2 may enumerate at full speed with some hubs.", None)])],
        filler_sections=9))
    docs.append(_datasheet(rng, "docs/datasheets/SH-20_sensor_hub.md", "SH-20 Environmental Sensor Hub, Datasheet rev 4",
        ["Sensor hub for TS-117 digital temperature probes. Two I2C buses: i2c1 (probe harness) and i2c2 (on-board EEPROM and RTC)."],
        [("7. I2C interface", [
            ("7.1 i2c1 supports standard-mode (100 kHz) and fast-mode (400 kHz).", None),
            ("7.2 Each TS-117 probe answers with a 16-bit word plus CRC-8.", None),
            ("7.3 Fast-mode is supported only with total bus capacitance below 150 pF. Above that the rise time exceeds 300 ns, probe words arrive corrupted and fail CRC, the firmware retries three times and then publishes the channel with the stale flag set. Use standard-mode for harnesses longer than 1 m.", "F2_clause"),
            ("7.4 SKU-B units do not populate the configuration EEPROM at 0x50 on i2c2. The kernel probe reports a NAK from 0x50 at boot; this is expected and harmless on SKU-B.", "RH6_clause")])],
        filler_sections=7))
    docs.append(_datasheet(rng, "docs/datasheets/CX-7_carrier.md", "CX-7 Carrier Board, Hardware Manual rev C",
        ["Industrial carrier for controller modules. ECC DRAM, two RS-485 ports, 40-pin user header J5."],
        [("8. Memory", [
            ("8.1 DRAM is ECC protected (SECDED).", None),
            ("8.2 Correctable errors (CE) are logged by EDAC. Up to 20 CE per day per board is within specification and needs no action. Replace the module only on any uncorrectable error (UE) or more than 20 CE in 24 h.", "RH1_clause"),
            ("8.3 Scrubbing interval is 24 h.", None)]),
         ("Appendix C. Revision differences", [
            ("C.1 Rev C adds a second temperature sensor near the PMIC.", None),
            ("C.2 Rev C moves the RTC battery to the board edge.", None),
            ("C.3 Rev C pin change: J5 pin 11 (GPIO17), unused on rev B, drives the DE (driver enable) input of the UART2 RS-485 transceiver on rev C. Any device tree overlay or LED trigger that claims GPIO17 will toggle DE and corrupt RS-485 traffic on UART2. Remove such overlays before installing a rev C board.", "F5_clause"),
            ("C.4 Rev C is otherwise mechanically and electrically compatible with rev B.", None)])],
        filler_sections=9))
    docs.append(_datasheet(rng, "docs/datasheets/VX-2_vision_module.md", "VX-2 Vision Module, Datasheet rev 2",
        ["Vision inference module with NPU. 12 V input, wide range 9 V to 14 V, UVLO at 8.8 V.",
         "Power draw 12 W to 40 W depending on cpufreq governor and NPU load."],
        [("5. Power", [
            ("5.1 Input range 9 V to 14 V; the module rides through sags to 9 V.", None),
            ("5.2 With the performance governor the module draws up to 42 W during inference bursts; with schedutil it averages 22 W.", None)])],
        filler_sections=7))
    docs.append(_datasheet(rng, "docs/manuals/SW-24P_switch.md", "SW-24P Managed PoE Switch, User Manual rev 5",
        ["24-port managed switch with 4 SFP uplinks, LACP, LLDP and PoE budget management."],
        [("8. Port power saving", [
            ("8.1 Energy Efficient Ethernet is enabled by default on copper ports.", None),
            ("8.2 Ports in the maintenance VLAN with no LLDP neighbour are power-cycled every 6 hours by the port power-save scheduler. The attached host sees link down and link up within about 3 s. This is expected and needs no action.", "RH3_clause"),
            ("8.3 Power saving can be disabled per port with 'no power-save'.", None)])],
        filler_sections=8))

    rn = Doc("docs/errata/BSP-4.2_release_notes.md")
    rn.add("# Board Support Package 4.2.x Release Notes")
    rn.add("")
    comps = ["kernel", "u-boot", "openssl", "busybox", "systemd", "mosquitto", "chrony", "dropbear", "libmodbus", "iptables"]
    for ver in ["4.2.0", "4.2.1", "4.2.2"]:
        rn.add(f"## {ver}")
        rn.add("")
        for i in range(rng.randint(40, 60)):
            c = rng.choice(comps)
            rn.add(f"- {c}: " + rng.choice([f"update to upstream {rng.randint(1, 9)}.{rng.randint(0, 30)}.{rng.randint(0, 9)}",
                    f"backport fix for CVE-2026-{rng.randint(10000, 49999)}", "fix memory leak on reconnect",
                    "reduce boot time", "harden default configuration", "rebuild with new toolchain",
                    "fix log spam at debug level", "correct manpage"]))
            if ver == "4.2.1" and i == 23:
                rn.add("- device tree (SH-20): i2c1 clock-frequency now defaults to 400000 (fast-mode) to shorten the probe poll cycle. Existing installs inherit the new default on upgrade.", "F2_bsp")
        rn.add("")
    docs.append(rn)

    hx = Doc("docs/schematics/harness_table.md")
    hx.add("# Site harness and cable table")
    hx.add("")
    hx.add("| Node | Bus | Harness | Length | Est. capacitance | Devices |")
    hx.add("|---|---|---|---|---|---|")
    for n in NODES:
        for bus in ["eth0", "eth1", "uart2", "can0"]:
            hx.add(f"| {n} | {bus} | H-{rng.randint(10, 99)} | {rng.uniform(0.3, 8):.1f} m | - | {rng.choice(['switch port', 'PLC', 'meter chain', 'spare', 'console'])} |")
        if n == "node-05":
            hx.add("| node-05 | i2c1 | H-3 | 2.4 m shielded twisted pair | about 310 pF | TS-117 probes x4: coolant_inlet, coolant_outlet, cabinet_air, ambient |", "F2_harness")
    docs.append(hx)

    px = Doc("docs/schematics/CX-7_pinout.md")
    px.add("# CX-7 J5 user header pinout")
    px.add("")
    px.add("| Pin | Rev B | Rev C |")
    px.add("|---|---|---|")
    for pin in range(1, 41):
        if pin == 11:
            px.add("| 11 | GPIO17 (user) | GPIO17 / RS485_DE (UART2) |", "F5_pinout")
        else:
            sig = rng.choice(["GND", "3V3", "5V", f"GPIO{rng.randint(2, 27)}", "SDA1", "SCL1", "TXD0", "RXD0", "PWM0", "NC"])
            px.add(f"| {pin} | {sig} | {sig} |")
    docs.append(px)

    rb = Doc("docs/runbooks/fleet_runbook.md")
    rb.add("# Edge fleet operations runbook")
    rb.add("")
    for sec, name in enumerate(["Scope", "Escalation", "Daily checks", "Normal ranges", "Change control", "Reboots", "Backups", "Contacts"], 1):
        rb.add(f"## {sec}. {name}")
        rb.add("")
        for _ in range(rng.randint(12, 20)):
            rb.add("- " + rng.choice([
                "Check the dashboard for red tiles at shift start.",
                "Escalate to tier 2 after two unexplained reboots of the same node in 24 h.",
                "Record every manual intervention in the workaround log with the node and time.",
                "Do not power-cycle a PSU channel without notifying the line lead.",
                "Changes outside MW-3 need a CHG ticket approved by the site lead.",
                "Verify chrony offset below 50 ms on all nodes.",
                "Snapshot retention is 14 days on the gateway.",
                "Broker queue depth above 10k for 5 min pages the on-call.",
                "Use the vendor manual as the source of truth for thresholds; dashboard defaults are generic.",
                "Close the ticket only after 24 h without recurrence."]))
        rb.add("")
    docs.append(rb)
    return docs


# --------------------------------------------------------------------------------------------
# Configuration snapshots
# --------------------------------------------------------------------------------------------

BENIGN_DRIFT = {
    "node-04": ("logging.level", "debug"),
    "node-06": ("tuning.pid_kp", "0.90"),
    "node-08": ("tuning.jpeg_quality", "85"),
    "node-09": ("tuning.retention_days", "21"),
    "node-02": ("tuning.poll_ms", "250"),
}

SERVICES = {"node-01": "snapshotd", "node-02": "meterd", "node-03": "visiond", "node-04": "linectl, pubq", "node-05": "envd",
            "node-06": "loopctl", "node-07": "plcbridge", "node-08": "camingest, pubq", "node-09": "historian", "node-10": "mosquitto"}


def node_config(name: str, incident: bool) -> Doc:
    n = NODES[name]
    state = "incident" if incident else "baseline"
    when = "2026-11-05T00:00:00Z" if incident else "2026-11-01T22:00:00Z"
    doc = Doc(f"config/{state}/{name}.yaml")
    rev = "B" if (name == "node-02" and not incident) else n["rev"]
    doc.add(f"# {state} snapshot captured {when} by cfg-collector")
    doc.add(f"node: {name}")
    doc.add(f"role: {n['role']}")
    doc.add(f"board: {n['board']}")
    mark = None
    if incident and name == "node-02":
        mark = "F5_rev"
    elif incident and name == "node-09":
        mark = "RH4_rev"
    doc.add(f"board_rev: {rev}", mark)
    serial = ("CX7C-0021" if incident else "CX7B-0193") if name == "node-02" else f"{n['board'].replace('-', '')}{rev}-{int(name[-2:]) * 37:04d}"
    doc.add(f"serial: {serial}")
    doc.add(f"ip: {n['ip']}")
    doc.add(f"power_feed: {n['psu']}")
    doc.add("bsp_version: " + ("4.2.1" if (incident and name in ("node-05", "node-09")) else "4.1.7"))
    doc.add("watchdog:")
    doc.add("  enabled: true")
    doc.add("  timeout_s: 8" if name == "node-01" else "  timeout_s: 30", "F3_wdt" if (name == "node-01" and incident) else None)
    doc.add("cpufreq:")
    gov = "performance" if (incident and name == "node-03") else "schedutil"
    doc.add(f"  governor: {gov}", "F1_gov" if (incident and name == "node-03") else None)
    doc.add("fan:")
    doc.add("  curve: [[40, 30], [60, 50], [75, 80], [85, 100]]")
    pwm = 20 if (incident and name == "node-10") else (45 if (incident and name == "node-04") else 40)
    doc.add(f"  min_pwm: {pwm}", "F4_pwm" if (incident and name == "node-10") else None)
    doc.add("buses:")
    if name == "node-05":
        doc.add("  i2c1:")
        doc.add("    bus_hz: " + ("400000" if incident else "100000"), "F2_cfg" if incident else None)
        doc.add("    devices: [ts117@0x48, ts117@0x49, ts117@0x4a, ts117@0x4b]")
        doc.add("  i2c2:")
        doc.add("    bus_hz: 100000")
        doc.add("    devices: [rtc@0x68]")
    if n["board"] == "CX-7" or name == "node-07":
        doc.add("  uart2:")
        doc.add("    mode: rs485")
        doc.add("    baud: 19200")
    doc.add("  eth0: {speed: 1000, vlan: 20}")
    doc.add("  eth1: {speed: 100, vlan: 99, note: maintenance}")
    if name == "node-02":
        doc.add("gpio_overlays:")
        doc.add("  gpio17: heartbeat_led   # status LED on J5 pin 11", "F5_cfg" if incident else None)
    if name == "node-01":
        doc.add("cron:")
        doc.add('  - "*/5 * * * * healthcheck --push"')
        doc.add('  - "0 3 * * * logrotate --force /etc/logrotate.conf"', "F3_logrotate" if incident else None)
        doc.add('  - "0 3 * * * snapshotd --full"' if incident else '  - "0 2 * * * snapshotd --full"', "F3_cron" if incident else None)
        doc.add('  - "30 4 * * 0 fstrim -a"')
    doc.add(f"services: [chronyd, sshd, node-exporter, {SERVICES[name]}]")
    # Benign drift between the snapshots, each backed by a routine change ticket. A diff alone does not find the fault.
    drift = BENIGN_DRIFT.get(name)
    doc.add("logging:")
    doc.add("  level: " + (drift[1] if (incident and drift and drift[0] == "logging.level") else "info"))
    doc.add("  remote: 10.20.0.9:514")
    doc.add("tuning:")
    for key, base_val in (("retention_days", "14"), ("jpeg_quality", "80"), ("pid_kp", "0.80"), ("poll_ms", "500")):
        val = drift[1] if (incident and drift and drift[0] == f"tuning.{key}") else base_val
        doc.add(f"  {key}: {val}")
    return doc


def topology() -> Doc:
    data = {
        "site": "plant-2 edge rack R4",
        "power": {psu: {"shelf": "PS-1200 S/N PS12-0447", "channel": psu[-1].upper(), "feeds": feeds} for psu, feeds in PSUS.items()},
        "network": {"broker": {"host": "10.20.0.10", "port": 8883},
                    "hosts": {n["ip"]: name for name, n in NODES.items()}},
        "data_flows": [
            {"from": "node-05", "to": "node-06", "topic": "env/coolant_inlet"},
            {"from": "node-02", "to": "node-09", "topic": "meters/feeder_kwh"},
            {"from": "node-04", "to": "node-10", "topic": "line/a/state"},
            {"from": "node-08", "to": "node-10", "topic": "cam/frames"},
            {"from": "node-07", "to": "node-04", "topic": "plc/line2"},
        ],
    }
    doc = Doc("config/topology.json")
    text = json.dumps(data, indent=2)
    text = text.replace('"feeds": [\n        "node-03",\n        "node-07",\n        "node-08"\n      ]', '"feeds": ["node-03", "node-07", "node-08"]')
    for line in text.splitlines():
        mark = None
        if '"feeds"' in line and "node-03" in line:
            mark = "F1_topo"
        if '"10.20.0.10": "node-10"' in line:
            mark = "F4_topo"
        doc.add(line, mark)
    return doc


def register_map(rng: random.Random, board: str) -> Doc:
    doc = Doc(f"config/register_maps/{board}_regmap.md")
    doc.add(f"# {board} register map dump (baseline)")
    doc.add("")
    doc.add("| Offset | Name | Value |")
    doc.add("|---|---|---|")
    for off in range(0, 0x200, 4):
        doc.add(f"| 0x{off:03X} | {rng.choice(REGS)}_{off // 4} | 0x{rng.randrange(0, 1 << 32):08X} |")
    return doc


# --------------------------------------------------------------------------------------------
# Tickets
# --------------------------------------------------------------------------------------------

ROUTINE_CHANGES = [
    "rotate TLS client certificate for {n}", "bump node-exporter to 1.8.{k} on {n}", "add firewall rule for vendor VPN on {n}",
    "replace label on cabinet door near {n}", "update chrony pool list on {n}", "enable persistent journal on {n}",
    "tune mosquitto max_inflight on {n}", "clean up stale ssh keys on {n}", "add disk usage alert for {n}",
    "replace patch cable on {n} eth0 (cosmetic damage)", "move {n} dashboard tile to row 2", "update ntp server ACL on {n}",
]


def tickets(rng: random.Random) -> list[Doc]:
    ch = TimedDoc("tickets/change_log.md", ["# Change log (CHG), plant-2 edge rack R4", "",
                                           "Format: id | opened | implemented | node | summary | requester", ""])
    num = 2200
    for k in range(70):
        sec = rng.randrange(-H(30), DURATION)
        n = rng.choice(list(NODES))
        num += 1
        ch.at(sec, f"- CHG-{num} | {tshort(sec)} | {tshort(sec + rng.randint(600, 7200))} | {n} | "
              + rng.choice(ROUTINE_CHANGES).format(n=n, k=k) + f" | ops-{rng.randint(1, 9)}")
    ch.at(H(2, 40), f"- CHG-2305 | {tshort(H(2, 20))} | {tshort(H(2, 40))} | node-10 | lower fan min_pwm 40 -> 20 after noise complaint OPS-118 from line office | ops-3", "F4_chg")
    ch.at(H(4, 10), f"- CHG-2291 | {tshort(H(3, 55))} | {tshort(H(4, 10))} | node-03 | switch cpufreq governor schedutil -> performance to reach 30 fps on line 2 inspection model | vision-team", "F1_chg")
    ch.at(H(6), f"- CHG-2302 | {tshort(H(5, 30))} | {tshort(H(6))} | node-01 | move nightly snapshotd run from 02:00 to 03:00 UTC to align with maintenance window MW-3 | ops-2", "F3_chg")
    ch.at(H(9, 30), f"- CHG-2296 | {tshort(H(9, 5))} | {tshort(H(9, 30))} | node-05 | apply BSP 4.2.1 security update (November CVE batch), no functional change expected | sec-ops", "F2_chg")
    decoys = [
        (H(1, 15), "CHG-2289", "node-04", "raise fan min_pwm 40 -> 45 after cabinet temperature review", "ops-3"),
        (H(5, 20), "CHG-2293", "node-04", "set logging level to debug for linectl tracing (revert after 7 days)", "controls"),
        (H(8, 5), "CHG-2295", "node-09", "apply BSP 4.2.1 security update (November CVE batch), no functional change expected", "sec-ops"),
        (H(12, 45), "CHG-2298", "node-06", "loop tuning: pid_kp 0.80 -> 0.90 per controls engineer", "controls"),
        (H(20, 10), "CHG-2300", "node-08", "camingest jpeg_quality 80 -> 85 for defect review", "vision-team"),
        (H(29, 40), "CHG-2304", "node-09", "historian retention_days 14 -> 21", "ops-2"),
        (H(33, 15), "CHG-2306", "node-07", "update plcbridge fieldbus map for line 2 recipe v3 (no timing change)", "controls"),
    ]
    for sec, cid, n, text, who in decoys:
        ch.at(sec, f"- {cid} | {tshort(sec - 1200)} | {tshort(sec)} | {n} | {text} | {who}")
    out = [ch.render()]

    rma = Doc("tickets/rma_history.md")
    rma.add("# RMA history")
    rma.add("")
    for i in range(18):
        n = rng.choice(list(NODES))
        d = (T0 - timedelta(days=rng.randint(20, 700))).strftime("%Y-%m-%d")
        rma.add(f"- RMA-{400 + i:04d} | {d} | {n} | " + rng.choice(["fan replaced", "SFP module swapped", "eMMC replaced after wear-out alarm",
                "PSU channel fuse replaced", "returned unit tested NFF", "camera lens cleaned and refocused"]))
    rma.add(f"- RMA-0452 | {(T0 - timedelta(days=9)).strftime('%Y-%m-%d')} | node-06 | CX-7 carrier rev B s/n CX7B-0170 RS-485 port 1 dead. Replaced with CX-7 rev B s/n CX7B-0201 from stock. | ops-4")
    rma.add(f"- RMA-0457 | {tshort(H(14, 20))} | node-02 | CX-7 carrier rev B s/n CX7B-0193 failed (no boot). Replaced with spare CX-7 rev C s/n CX7C-0021, vendor confirms drop-in compatible. Config restored from snapshot. | ops-4", "F5_rma")
    out.append(rma)

    ops = TimedDoc("tickets/operator_notes.md", ["# Operator notes and incidents (OPS)", ""])
    for _ in range(60):
        sec = rng.randrange(0, DURATION)
        ops.at(sec, f"- {tshort(sec)} | " + rng.choice([
            "shift handover, no open issues", "line 1 stopped 10 min for material change", "dashboard slow to load, recovered",
            "cabinet R4 door left open by contractor, closed", "camera 3 view obstructed by forklift, cleared",
            "visitor tour, no impact", "chiller alarm test by facilities (scheduled)", "PLC line 1 recipe change by process team"]))
    ops.at(H(2, 10), f"- {tshort(H(2, 10))} | OPS-118 line office reports rack R4 fan noise is loud, asks for quieter setting")
    ops.at(H(40, 2), f"- {tshort(H(40, 2))} | OPS-131 PLC bridge for line 2 went offline since yesterday afternoon, came back by itself. Cable reseated.")
    ops.at(H(47, 30), f"- {tshort(H(47, 30))} | OPS-134 cooling loop on line 2 ran chiller at full demand for no reason, valve V2 found fully open")
    ops.at(H(52), f"- {tshort(H(52))} | OPS-136 gateway node-01 was found rebooted again this morning")
    out.append(ops.render())

    wa = Doc("tickets/workaround_log.md")
    wa.add("# Workaround log")
    wa.add("")
    for i in range(25):
        n = rng.choice(list(NODES))
        d = (T0 - timedelta(days=rng.randint(5, 400))).strftime("%Y-%m-%d")
        wa.add(f"- WA-{i + 1:02d} | {d} | {n} | " + rng.choice([
            "restarted service after config push", "cleared broker retained messages", "reseated SFP", "reset PLC comms by power-cycling bridge",
            "increased log level temporarily", "manually rotated logs to free space", "pinned chrony to local server"]))
    out.append(wa)
    return out


# --------------------------------------------------------------------------------------------
# Telemetry
# --------------------------------------------------------------------------------------------

def ambient_c(sec: int) -> float:
    """Rack inlet ambient: diurnal, peaking mid-afternoon, days 2 and 3 hotter."""
    day = min(sec // 86400, 2)
    hour = (sec % 86400) / 3600
    peak = [41.0, 46.2, 45.4][day]
    x = math.cos((hour - 15.0) / 24.0 * 2 * math.pi)
    return 30.0 + (peak - 30.0) * max(0.0, x) ** 1.6


def node03_amps(sec: int, rng: random.Random) -> float:
    perf = sec >= H(4, 10)
    burst = 0.6 if rng.random() < 0.25 else 0.0
    return (2.9 if perf else 1.85) + burst * (1.0 if perf else 0.5) + rng.uniform(-0.05, 0.05)


SYSLOG_COMMON = [
    "CRON[{pid}]: (root) CMD (healthcheck --push)",
    "chronyd[{pid}]: Selected source 10.20.0.1 (offset {off} ms)",
    "sshd[{pid}]: Accepted publickey for ops from 10.20.9.{k} port {port}",
    "sshd[{pid}]: pam_unix(sshd:session): session closed for user ops",
    "systemd[1]: Started Session {k} of User ops.",
    "systemd[1]: logrotate.timer: Succeeded.",
    "node-exporter[{pid}]: scrape ok in {ms} ms",
    "kernel: [UFW BLOCK] IN=eth0 SRC=10.20.9.{k} DST={ip} PROTO=UDP DPT=5353",
    "systemd[1]: Starting Cleanup of Temporary Directories...",
    "dhclient[{pid}]: DHCPACK on eth1 to 10.99.0.{k}",
    "rsyslogd[{pid}]: imjournal: {k} messages lost due to rate-limiting",
    "kernel: nf_conntrack: default automatic helper assignment has been turned off for security reasons",
]
SYSLOG_ROLE = {
    "node-01": ["snapshotd[{pid}]: incremental snapshot ok ({k} MB)", "healthcheck[{pid}]: pushed {k} metrics"],
    "node-02": ["meterd[{pid}]: poll cycle ok ({k} slaves, {ms} ms)", "meterd[{pid}]: slave 0x{sl} reply ok"],
    "node-03": ["visiond[{pid}]: batch {k} inferred in {ms} ms", "visiond[{pid}]: model line2-insp v14 fps={fps}"],
    "node-04": ["linectl[{pid}]: cycle {k} ok", "pubq[{pid}]: published {k} msgs, ack p50 {ms} ms"],
    "node-05": ["envd[{pid}]: ch{ch} sample ok {temp} C", "envd[{pid}]: published env batch {k}"],
    "node-06": ["loopctl[{pid}]: valve V2 {pct} %, coolant_inlet {temp} C", "loopctl[{pid}]: PID step ok"],
    "node-07": ["plcbridge[{pid}]: fieldbus cycle ok ({ms} ms)", "plcbridge[{pid}]: forwarded {k} frames to node-04"],
    "node-08": ["camingest[{pid}]: frame batch {k} stored", "pubq[{pid}]: published {k} msgs, ack p50 {ms} ms"],
    "node-09": ["historian[{pid}]: compaction pass ok ({k} series)", "historian[{pid}]: ingest ok {k} points"],
    "node-10": ["mosquitto[{pid}]: {k} clients, {ms} msg/s", "mosquitto[{pid}]: retained store sync ok"],
}
BENIGN_SCARY = [
    "kernel: usb 1-1: device descriptor read/64, error -71",
    "systemd[1]: Failed to start Daily apt download activities.",
    "sshd[{pid}]: error: kex_exchange_identification: Connection closed by remote host",
    "kernel: EXT4-fs (mmcblk0p3): warning: maximal mount count reached, running e2fsck is recommended",
    "chronyd[{pid}]: Forward time jump detected!",
]


def _fmt(t: str, rng: random.Random, ip: str) -> str:
    return t.format(pid=rng.randint(300, 32000), off=f"{rng.uniform(-8, 8):.2f}", k=rng.randint(1, 250), port=rng.randint(30000, 65000),
                    ms=rng.randint(2, 180), ip=ip, sl=f"{rng.choice([0x11, 0x12, 0x13, 0x14]):02X}", fps=rng.randint(28, 31),
                    ch=rng.randint(1, 4), temp=f"{rng.uniform(14, 31):.1f}", pct=rng.randint(10, 60))


def telemetry(rng: random.Random, density: float) -> list[Doc]:
    syslog_per_hour = 9.0 * density
    power_step = max(5, int(300 / density))
    sensor_step = max(10, int(600 / density))
    psu_step = max(5, int(240 / density))

    sys_docs = {n: TimedDoc(f"logs/{n}/syslog.log") for n in NODES}
    dmesg_docs = {n: TimedDoc(f"logs/{n}/dmesg.log") for n in NODES}
    link_docs = {n: TimedDoc(f"logs/{n}/links.jsonl") for n in NODES}
    power_docs = {n: TimedDoc(f"logs/{n}/power.csv", ["ts,rail_12v_v,rail_5v_v,rail_3v3_v,in_current_a"]) for n in NODES}
    sensor_docs = {n: TimedDoc(f"logs/{n}/sensors.jsonl") for n in NODES}
    psu_docs = {p: TimedDoc(f"logs/psu/{p}.csv", ["ts,channel,out_v,out_a,out_w,inlet_c,fan_rpm"]) for p in PSUS}

    for n, meta in NODES.items():
        s = sys_docs[n]
        pool = SYSLOG_ROLE[n] * 3 + SYSLOG_COMMON
        for _ in range(int(syslog_per_hour * HOURS)):
            sec = rng.randrange(0, DURATION)
            tmpl = rng.choice(BENIGN_SCARY) if rng.random() < 0.01 else rng.choice(pool)
            s.at(sec, f"{ts(sec, rng.randint(0, 999))} {n} {_fmt(tmpl, rng, meta['ip'])}")
        d = dmesg_docs[n]
        for j, line in enumerate(["Booting Linux on physical CPU 0x0", f"Machine model: {meta['board']} rev {'B' if n == 'node-02' else meta['rev']}",
                                  "Memory: 8061440K/8388608K available", "random: crng init done",
                                  "EXT4-fs (mmcblk0p3): mounted filesystem with ordered data mode"]):
            d.at(j, f"[{ts(j)}] {line}")
        for _ in range(int(6 * density)):
            sec = rng.randrange(0, DURATION)
            d.at(sec, f"[{ts(sec)}] " + rng.choice(["eth0: Link is Up - 1Gbps/Full - flow control rx/tx", 'audit: type=1400 apparmor="STATUS"',
                    "IPv6: ADDRCONF(NETDEV_CHANGE): eth0: link becomes ready",
                    f"perf: interrupt took too long ({rng.randint(2500, 9000)} > 2500), lowering kernel.perf_event_max_sample_rate"]))
        for _ in range(int(10 * density)):
            sec = rng.randrange(0, DURATION)
            link_docs[n].at(sec, json.dumps({"ts": tshort(sec), "node": n, "iface": rng.choice(["eth0", "can0", "uart2"]),
                                             "event": rng.choice(["stats", "stats", "renegotiated", "err_counter"]),
                                             "rx_err": rng.randint(0, 3), "tx_err": 0}))
        for sec in range(0, DURATION, power_step):
            v12 = 12.05 + rng.uniform(-0.06, 0.06) - (0.6 if n == "node-09" else 0.0)
            amps = node03_amps(sec, rng) if n == "node-03" else {"node-07": 0.9, "node-08": 1.0}.get(n, 1.3) + rng.uniform(-0.05, 0.05)
            power_docs[n].at(sec, f"{tshort(sec)},{v12:.2f},{5.0 + rng.uniform(-0.03, 0.03):.2f},{3.3 + rng.uniform(-0.02, 0.02):.2f},{amps:.2f}")
        for sec in range(0, DURATION, sensor_step):
            amb = ambient_c(sec)
            load = 0.5 + 0.4 * rng.random()
            soc = amb + 22 + 12 * load
            pwm = max(40, min(100, int((soc - 40) * 1.4)))
            if n == "node-10" and sec >= H(2, 40):
                soc += 6 + min(8.0, (sec - H(2, 40)) / 3600 * 0.18)
                pwm = max(20, min(int((soc - 40) * 1.4), 34))
            if n == "node-10" and soc > 85.5 and sec < H(36):
                soc = 85.0 - rng.uniform(0, 1.5)
            sensor_docs[n].at(sec, json.dumps({"ts": tshort(sec), "node": n, "soc_c": round(soc, 1), "board_c": round(amb + 9 + 4 * load, 1),
                                                "fan_pwm": pwm, "fan_rpm": pwm * 52 + rng.randint(-40, 40)}))

    for sec in range(0, DURATION, psu_step):
        amb = ambient_c(sec)
        for p, feeds in PSUS.items():
            amps = sum(node03_amps(sec, rng) if f == "node-03" else 1.0 for f in feeds)
            fan = 0 if amb < 35 else int(1800 + (amb - 35) * 120)
            psu_docs[p].at(sec, f"{tshort(sec)},{p[-1].upper()},{12.06 + rng.uniform(-0.03, 0.03):.2f},{amps:.2f},{amps * 12.06:.1f},{amb:.1f},{fan}")

    _plant(sys_docs, dmesg_docs, link_docs, psu_docs, power_docs, sensor_docs)
    out: list[Doc] = []
    for group in (sys_docs, dmesg_docs, link_docs, power_docs, sensor_docs, psu_docs):
        out.extend(d.render() for d in group.values())
    return out


def _plant(sys_docs, dmesg_docs, link_docs, psu_docs, power_docs, sensor_docs) -> None:
    def S(n: str, sec: int, text: str, mark: str | None = None) -> None:
        sys_docs[n].at(sec, f"{ts(sec, (sec * 7) % 1000)} {n} {text}", mark)

    def D(n: str, sec: int, text: str, mark: str | None = None) -> None:
        dmesg_docs[n].at(sec, f"[{ts(sec)}] {text}", mark)

    # F1: node-03 governor change loads PSU channel B; on hot afternoons the derated channel folds back and node-07 resets.
    S("node-03", H(4, 10, 12), "systemd[1]: Reloaded cpufreq-tune.service (governor=performance).")
    for i, (sec, v) in enumerate([(H(38, 7, 30), 10.97), (H(62, 20, 0), 10.96)]):
        amb = ambient_c(sec)
        psu_docs["psu-b"].at(sec, f"{tshort(sec)},B,10.91,5.42,59.1,{amb:.1f},{int(1800 + (amb - 35) * 120)}", "F1_psu_sag" if i == 0 else None)
        power_docs["node-07"].at(sec, f"{tshort(sec)},{v:.2f},4.98,3.29,0.91", "F1_node07_v" if i == 0 else None)
        boot = sec + 60
        D("node-07", boot, "pb300-wdt: last reset caused by watchdog (RESET_CAUSE=0x04)")
        S("node-07", boot + 40, "plcbridge[812]: boot complete, previous run ended with RESET_CAUSE=0x04, fieldbus resync started",
          "F1_symptom" if i == 0 else None)
        S("node-04", boot + 45, "linectl[1022]: plc/line2 feed silent for 95 s, holding outputs")
    S("node-07", H(38, 52, 10), "plcbridge[812]: fieldbus cycle overrun 41 ms (limit 20 ms)")

    # F2: BSP 4.2.1 on node-05 moves i2c1 to 400 kHz on a long harness; corrupted probe words; node-06 latches the chiller.
    S("node-05", H(9, 31, 4), "bsp-update[1440]: installed sh20-bsp 4.2.1, rebooting")
    for k, sec in enumerate([H(11, 12), H(19, 3), H(26, 41), H(33, 7), H(41, 55), H(45, 2), H(46, 20), H(46, 58), H(47, 9),
                             H(47, 11), H(55, 30), H(63, 12)]):
        S("node-05", sec, "envd[733]: ch1 coolant_inlet crc retry exhausted (3/3), publishing with stale flag", "F2_node05" if k == 7 else None)
    S("node-06", H(47, 12, 5), "loopctl[640]: coolant_inlet input stale for 4 cycles, valve V2 forced 100 %, chiller demand latched", "F2_symptom")
    S("node-06", H(47, 40), "loopctl[640]: operator released chiller latch")

    # F3: snapshotd moved onto logrotate's 03:00 slot on node-01; eMMC busy time outlasts the 8 s watchdog.
    S("node-01", H(2) + 1, "snapshotd[2101]: full snapshot started (estimated 1.8 GB)")
    S("node-01", H(2, 4), "snapshotd[2101]: full snapshot complete in 238 s")
    for i, day in enumerate([1, 2]):
        base = H(24 * day + 3)
        S("node-01", base + 1, "snapshotd[2231]: full snapshot started (estimated 1.8 GB)")
        S("node-01", base + 2, "logrotate[2232]: rotating 41 logs, compressing")
        D("node-01", base + 37, "INFO: task snapshotd:2231 blocked for more than 8 seconds.")
        S("node-01", base + 46, "systemd[1]: systemd-journald.service: Watchdog timeout (limit 8s)!", "F3_symptom" if i == 0 else None)
        S("node-01", base + 48, "eg410-wdt: hardware watchdog not serviced, resetting board")
        D("node-01", base + 95, "Booting Linux on physical CPU 0x0")
        D("node-01", base + 96, "clocksource: timekeeping watchdog on CPU1: Marking clocksource 'tsc' as unstable because the skew is too large",
          "RH5_evidence" if i == 0 else None)

    # F4: node-10 fan floor lowered; SoC creeps past 85 C on day 2; publishers see broker ack latency.
    hot = H(43, 10)
    sensor_docs["node-10"].at(hot, json.dumps({"ts": tshort(hot), "node": "node-10", "soc_c": 88.4, "board_c": 57.2, "fan_pwm": 34,
                                               "fan_rpm": 1772}), "F4_temp")
    D("node-10", H(42, 51), "eg410-thermal: tj 86 C, memc throttle level 2 engaged", "F4_dmesg")
    D("node-10", H(45, 40), "eg410-thermal: tj 79 C, memc throttle released")
    for n, sec in [("node-04", H(43, 12, 30)), ("node-08", H(43, 14, 2)), ("node-04", H(44, 1)), ("node-08", H(44, 30))]:
        S(n, sec, "pubq[1188]: ack latency 2310 ms from 10.20.0.10:8883, shedding QoS0 frames",
          "F4_symptom" if (n == "node-04" and sec == H(43, 12, 30)) else None)

    # F5: a rev C carrier goes into node-02 while the GPIO17 heartbeat overlay stays active.
    D("node-02", H(14, 31), "Machine model: CX-7 rev C")
    D("node-02", H(14, 31, 2), "leds-gpio: heartbeat_led bound to GPIO17 (trigger: heartbeat)")
    for k, sec in enumerate([H(15, 2), H(17, 44), H(22, 9), H(29, 51), H(36, 20), H(44, 13), H(51, 7), H(57, 33), H(60, 5), H(66, 48)]):
        S("node-02", sec, "meterd[905]: slave 0x11 reply discarded: short frame (5 of 9 bytes)", "F5_symptom" if k == 8 else None)
    S("node-09", H(60, 40), "historian[3011]: series feeder_kwh: 37 samples missing from source 10.20.0.2 in last hour", "F5_historian")

    # Red herrings: alarming in isolation, benign per the manuals.
    for k, sec in enumerate([H(6, 14), H(29, 3), H(50, 47)]):
        D("node-04", sec, "EDAC MC0: 1 CE memory read error on DIMM0 (channel 0 page 0x3f2a1 offset 0x80 grain 32)", "RH1_evidence" if k == 0 else None)
    psu_docs["psu-a"].at(H(26, 0, 30), f"{tshort(H(26, 0, 30))},A,12.05,4.71,56.8,31.2,0", "RH2_evidence")
    for k, sec in enumerate(range(H(1), DURATION, H(6))):
        link_docs["node-08"].at(sec, json.dumps({"ts": tshort(sec), "node": "node-08", "iface": "eth1", "event": "link_down"}),
                                "RH3_evidence" if k == 3 else None)
        link_docs["node-08"].at(sec + 3, json.dumps({"ts": tshort(sec + 3), "node": "node-08", "iface": "eth1", "event": "link_up"}))
    S("node-09", H(12, 0, 5), "node-exporter[455]: alert rail_12v_low: 11.44 V below 11.5 V threshold", "RH4_evidence")
    D("node-05", 6, "i2c i2c-2: NAK from addr 0x50 during probe, no EEPROM", "RH6_evidence")


# --------------------------------------------------------------------------------------------
# Ground truth
# --------------------------------------------------------------------------------------------

FAULTS = [
    dict(id="F1", difficulty="hard", category="power",
         title="node-03 performance governor overloads PSU channel B; hot-afternoon foldback sags trip node-07's brown-out watchdog",
         cause_node="node-03", symptom_nodes=["node-07"], cause_time=H(4, 10), symptom_time=H(38, 8, 30),
         marks={"cause": ["F1_chg", "F1_gov"], "link": ["F1_topo", "F1_psu_sag", "F1_node07_v"],
                "clause": ["F1_clause_psu", "F1_clause_pb300"], "symptom": ["F1_symptom"]},
         terms=[["node-03", "governor", "performance", "chg-2291"], ["psu-b", "psu b", "channel b", "derat", "foldback", "brown", "bor", "sag"]],
         operator_query="node-07 PLC bridge went offline and rebooted, boot reports RESET_CAUSE=0x04, line 2 feed silent"),
    dict(id="F2", difficulty="medium", category="config_drift",
         title="BSP 4.2.1 silently moved node-05 i2c1 to 400 kHz on a 310 pF harness; corrupted probe reads make node-06 latch the chiller",
         cause_node="node-05", symptom_nodes=["node-05", "node-06"], cause_time=H(9, 30), symptom_time=H(47, 12),
         marks={"cause": ["F2_chg", "F2_cfg"], "link": ["F2_bsp", "F2_harness"], "clause": ["F2_clause"], "symptom": ["F2_node05", "F2_symptom"]},
         terms=[["400", "fast-mode", "fast mode", "i2c1", "bus_hz", "4.2.1"], ["capacitance", "harness", "310", "rise time", "crc"]],
         operator_query="node-06 cooling loop forced valve V2 to 100 % and latched chiller demand, coolant_inlet input stale"),
    dict(id="F3", difficulty="medium", category="race",
         title="snapshotd moved onto logrotate's 03:00 slot on node-01; eMMC busy time (up to 9.5 s) outlasts the 8 s watchdog",
         cause_node="node-01", symptom_nodes=["node-01"], cause_time=H(6), symptom_time=H(27, 0, 46),
         marks={"cause": ["F3_chg", "F3_cron"], "link": ["F3_logrotate", "F3_wdt"], "clause": ["F3_clause"], "symptom": ["F3_symptom"]},
         terms=[["snapshot", "chg-2302", "03:00", "logrotate"], ["emmc", "em-64", "busy", "9.5", "bkops", "garbage", "timeout_s", "8 s", "8s"]],
         operator_query="node-01 gateway rebooted overnight, systemd-journald watchdog timeout then board reset"),
    dict(id="F4", difficulty="medium", category="thermal",
         title="node-10 fan floor lowered to 20 %; broker SoC creeps past 85 C and memory throttle stalls MQTT acks for node-04 and node-08",
         cause_node="node-10", symptom_nodes=["node-04", "node-08"], cause_time=H(2, 40), symptom_time=H(43, 12, 30),
         marks={"cause": ["F4_chg", "F4_pwm"], "link": ["F4_temp", "F4_dmesg", "F4_topo"], "clause": ["F4_clause"], "symptom": ["F4_symptom"]},
         terms=[["node-10", "broker", "10.20.0.10", "mosquitto"], ["min_pwm", "fan", "chg-2305", "throttl", "85"]],
         operator_query="node-04 and node-08 pubq ack latency 2310 ms, shedding QoS0 frames"),
    dict(id="F5", difficulty="hard", category="hardware_mapping",
         title="RMA put a CX-7 rev C carrier in node-02; the kept GPIO17 heartbeat LED overlay toggles RS-485 driver enable and corrupts meter frames",
         cause_node="node-02", symptom_nodes=["node-02", "node-09"], cause_time=H(14, 20), symptom_time=H(60, 5),
         marks={"cause": ["F5_rma", "F5_cfg"], "link": ["F5_rev", "F5_pinout"], "clause": ["F5_clause"], "symptom": ["F5_symptom", "F5_historian"]},
         terms=[["gpio17", "gpio 17", "heartbeat", "rev c", "rma-0457"], ["rs-485", "rs485", "driver enable", "uart2", "pin 11"]],
         operator_query="node-02 meterd discarding short frames from slave 0x11, historian feeder_kwh samples missing"),
]
RED_HERRINGS = [
    dict(id="RH1", node="node-04", title="EDAC correctable ECC errors on node-04 (3 in 72 h; the manual allows 20 per day)",
         marks={"evidence": ["RH1_evidence"], "clause": ["RH1_clause"]}, terms=[["edac", "ecc", "correctable"]]),
    dict(id="RH2", node="psu-a", title="PSU channel A fan tachometer reads 0 RPM (zero-RPM mode below 35 C)",
         marks={"evidence": ["RH2_evidence"], "clause": ["RH2_clause"]}, terms=[["0 rpm", "zero-rpm", "zero rpm", "tach", "fan_rpm"]]),
    dict(id="RH3", node="node-08", title="node-08 eth1 link down and up every 6 h (switch maintenance-port power save)",
         marks={"evidence": ["RH3_evidence"], "clause": ["RH3_clause"]}, terms=[["eth1", "link_down", "link down", "flap"]]),
    dict(id="RH4", node="node-09", title="node-09 12 V rail alert at 11.44 V (rev A ADC reads 0.6 V low)",
         marks={"evidence": ["RH4_evidence", "RH4_rev"], "clause": ["RH4_clause"]}, terms=[["11.4", "rail_12v", "12 v", "12v", "adc"]]),
    dict(id="RH5", node="node-01", title="tsc marked unstable at boot on node-01 (expected on EG-410)",
         marks={"evidence": ["RH5_evidence"], "clause": ["RH5_clause"]}, terms=[["tsc", "clocksource"]]),
    dict(id="RH6", node="node-05", title="i2c-2 NAK from 0x50 at boot on node-05 (EEPROM not fitted on SKU-B)",
         marks={"evidence": ["RH6_evidence"], "clause": ["RH6_clause"]}, terms=[["0x50", "eeprom", "i2c-2", "i2c2"]]),
]


def build(seed: int = 7, density: float = 1.0) -> tuple[list[Doc], dict]:
    """Returns the bundle documents and the ground truth. Same seed and density, same bytes."""
    rng = random.Random(seed)
    docs: list[Doc] = []
    docs.extend(reference_docs(random.Random(rng.randrange(1 << 30))))
    cfg_rng = random.Random(rng.randrange(1 << 30))
    docs.append(topology())
    for n in NODES:
        docs.append(node_config(n, incident=False))
        docs.append(node_config(n, incident=True))
    for board in ["EG-410", "CX-7", "PB-300", "SH-20"]:
        docs.append(register_map(cfg_rng, board))
    docs.extend(tickets(random.Random(rng.randrange(1 << 30))))
    docs.extend(telemetry(random.Random(rng.randrange(1 << 30)), density))
    docs.sort(key=lambda d: d.path)

    where: dict[str, tuple[str, int, str]] = {}
    for d in docs:
        for mark, line in d.marks.items():
            where[mark] = (d.path, line, d.lines[line - 1])
    missing = [m for f in FAULTS + RED_HERRINGS for ms in f["marks"].values() for m in ms if m not in where]
    if missing:
        raise RuntimeError(f"unplaced marks: {missing}")

    def ev(marks: dict[str, list[str]]) -> list[dict]:
        return [{"role": role, "mark": m, "file": where[m][0], "line": where[m][1], "text": where[m][2]}
                for role, names in marks.items() for m in names]

    truth = {
        TRUTH_SENTINEL: 1,
        "seed": seed,
        "density": density,
        "t0": tshort(0),
        "faults": [{k: v for k, v in f.items() if k != "marks"} | {
            "cause_time": tshort(f["cause_time"]), "cause_tplus": tplus(f["cause_time"]),
            "symptom_time": tshort(f["symptom_time"]), "symptom_tplus": tplus(f["symptom_time"]),
            "evidence": ev(f["marks"])} for f in FAULTS],
        "red_herrings": [{k: v for k, v in r.items() if k != "marks"} | {"evidence": ev(r["marks"])} for r in RED_HERRINGS],
    }
    return docs, truth


def write(out_dir: Path, docs: list[Doc], truth: dict) -> tuple[Path, Path]:
    """Writes <out>/bundle/** and <out>/truth/ground_truth.json, outside the bundle."""
    bundle = out_dir / "bundle"
    if bundle.exists():
        shutil.rmtree(bundle)
    for d in docs:
        p = bundle / d.path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(d.lines) + "\n", encoding="utf-8")
    truth_dir = out_dir / "truth"
    truth_dir.mkdir(parents=True, exist_ok=True)
    tp = truth_dir / "ground_truth.json"
    tp.write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8")
    return bundle, tp
