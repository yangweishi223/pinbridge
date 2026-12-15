"""Direction D: Chip Datasheet PDF / Text -> Executable PinBridge Rule Pack Compiler.

Zero external dependencies: includes a deterministic PDF FlateDecode stream & text-operator
extractor (plus plain text / markdown input) and compiles electrical & peripheral requirements
from any datasheet into a versioned JSON Rule Pack that executes directly inside PinBridge's
audit engine (and feeds Auto-Heal + EasyEDA Pro IndicatorMarkers).
"""
from __future__ import annotations

import json
import re
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pinbridge.models import AuditFinding, Eprj3Project, SchComponent


@dataclass
class DatasheetRulePack:
    schema_version: str = "1.0"
    chip_name: str = ""
    source_path: str = ""
    aliases: list[str] = field(default_factory=list)
    vdd_nominal_v: float = 3.3
    max_io_voltage_v: float = 3.6
    five_v_tolerant: bool = False
    min_decoupling_caps: int = 1
    decoupling_values: list[str] = field(default_factory=lambda: ["100nF"])
    required_pullup_buses: list[dict[str, Any]] = field(default_factory=list)
    required_strap_pins: list[dict[str, Any]] = field(default_factory=list)
    required_esd_buses: list[dict[str, Any]] = field(default_factory=list)
    diff_impedance_rules: list[dict[str, Any]] = field(default_factory=list)
    provenance_quotes: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DatasheetRulePack:
        return cls(
            schema_version=str(data.get("schema_version", "1.0")),
            chip_name=str(data.get("chip_name", "")),
            source_path=str(data.get("source_path", "")),
            aliases=list(data.get("aliases", [])),
            vdd_nominal_v=float(data.get("vdd_nominal_v", 3.3)),
            max_io_voltage_v=float(data.get("max_io_voltage_v", 3.6)),
            five_v_tolerant=bool(data.get("five_v_tolerant", False)),
            min_decoupling_caps=int(data.get("min_decoupling_caps", 1)),
            decoupling_values=list(data.get("decoupling_values", ["100nF"])),
            required_pullup_buses=list(data.get("required_pullup_buses", [])),
            required_strap_pins=list(data.get("required_strap_pins", [])),
            required_esd_buses=list(data.get("required_esd_buses", [])),
            diff_impedance_rules=list(data.get("diff_impedance_rules", [])),
            provenance_quotes=list(data.get("provenance_quotes", [])),
        )


def _unescape_pdf_literal(s: str) -> str:
    return (
        s.replace(r"\(", "(")
        .replace(r"\)", ")")
        .replace(r"\\", "\\")
        .replace(r"\n", "\n")
        .replace(r"\r", "\r")
        .replace(r"\t", "\t")
    )


def extract_text_from_pdf(pdf_path: str | Path) -> str:
    """Pure-stdlib PDF text extractor supporting uncompressed & FlateDecode text streams."""
    raw = Path(pdf_path).read_bytes()
    chunks: list[str] = []

    # Extract all stream ... endstream blocks
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        stream_data = m.group(1)
        decoded = None
        try:
            decoded = zlib.decompress(stream_data).decode("latin-1", errors="ignore")
        except Exception:
            decoded = stream_data.decode("latin-1", errors="ignore")

        # Extract Tj and TJ string literals
        for tj in re.finditer(r"\(((?:\\.|[^\\)])*)\)\s*Tj", decoded):
            chunks.append(_unescape_pdf_literal(tj.group(1)))
        for arr in re.finditer(r"\[(.*?)\]\s*TJ", decoded, re.S):
            parts = [_unescape_pdf_literal(x.group(1)) for x in re.finditer(r"\(((?:\\.|[^\\)])*)\)", arr.group(1))]
            if parts:
                chunks.append("".join(parts))

    if chunks:
        return "\n".join(chunks)

    # Fallback: readable ASCII runs if PDF uses non-standard encoding
    ascii_runs = re.findall(rb"[A-Za-z0-9_.,:;()/%+\-\s]{16,}", raw)
    return "\n".join(r.decode("ascii", errors="ignore").strip() for r in ascii_runs)


def load_datasheet_text(path: str | Path) -> str:
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        return extract_text_from_pdf(p)
    return p.read_text(encoding="utf-8", errors="replace")


def compile_datasheet_to_rule_pack(
    source_path: str | Path, chip_name: str | None = None
) -> DatasheetRulePack:
    """Parse electrical/interface constraints from a datasheet PDF or text file into a JSON rule pack."""
    p = Path(source_path)
    text = load_datasheet_text(p)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    joined = "\n".join(lines)

    # 1. Detect chip part number & aliases
    detected_chip = chip_name or ""
    if not detected_chip:
        m = re.search(
            r"\b(STM32[A-Z0-9]{4,10}|MSPM0[A-Z0-9]{4,8}|MPU[- ]?6050|MPU[- ]?6500|ICM[- ]?\d{5}|"
            r"BME280|BMP280|INA226|ADS1115|W25Q\d{2,3}[A-Z]*|TJA105\d[A-Z]*|ESP32[-A-Z0-9]*|CH340[A-Z]?)\b",
            joined,
            re.I,
        )
        detected_chip = m.group(1).upper().replace(" ", "") if m else p.stem.upper()

    aliases = sorted({detected_chip, detected_chip.replace("-", "")})
    pack = DatasheetRulePack(
        chip_name=detected_chip,
        source_path=str(p.resolve()),
        aliases=aliases,
    )

    def _quote(rule_key: str, pattern: str) -> str:
        for ln in lines:
            if re.search(pattern, ln, re.I):
                pack.provenance_quotes.append({"rule": rule_key, "quote": ln[:180]})
                return ln
        return ""

    # 2. Supply & IO voltage limits
    vdd_m = re.search(r"(?:VDD|Supply\s+Voltage)[^\n]{0,40}?(\d\.\d)\s*V(?:\s*(?:to|~|-)\s*(\d\.\d)\s*V)?", joined, re.I)
    if vdd_m:
        v1 = float(vdd_m.group(1))
        v2 = float(vdd_m.group(2)) if vdd_m.group(2) else v1
        pack.vdd_nominal_v = 3.3 if (v1 <= 3.3 <= v2) else round((v1 + v2) / 2.0, 2)
        pack.max_io_voltage_v = round(v2 + 0.3, 2)
        _quote("VOLTAGE_RANGE", r"(?:VDD|Supply\s+Voltage)")

    abs_m = re.search(r"(?:Max(?:imum)?\s+I/?O|Absolute\s+Max|VI\s+max|Logic\s+Input)[^\n]{0,40}?(\d\.\d)\s*V", joined, re.I)
    if abs_m:
        pack.max_io_voltage_v = float(abs_m.group(1))
        _quote("MAX_IO_VOLTAGE", r"(?:Max(?:imum)?\s+I/?O|Absolute\s+Max|Logic\s+Input)")

    if re.search(r"5\s*V[- ]?tolerant", joined, re.I) and not re.search(r"not\s+5\s*V[- ]?tolerant", joined, re.I):
        pack.five_v_tolerant = True

    # 3. Decoupling capacitor requirements
    cap_vals = re.findall(r"\b(\d+(?:\.\d+)?\s*(?:nF|uF|µF|pF))\b", joined, re.I)
    decouple_line = _quote("DECOUPLING", r"(?:decoupl|bypass|去耦|退耦)")
    if decouple_line or cap_vals:
        uniq_vals = []
        for cv in cap_vals:
            norm_cv = cv.replace(" ", "").replace("µF", "uF")
            if norm_cv not in uniq_vals and any(u in norm_cv.lower() for u in ("nf", "uf")):
                uniq_vals.append(norm_cv)
        if uniq_vals:
            pack.decoupling_values = uniq_vals[:4]
        cnt_m = re.search(r"(?:each|every|per)\s+(?:VDD|power\s+pin)|(\d+)\s*(?:x|pcs|颗)?\s*(?:100nF|0\.1uF)", joined, re.I)
        if cnt_m and cnt_m.group(1):
            pack.min_decoupling_caps = max(1, int(cnt_m.group(1)))
        elif re.search(r"(?:100nF|0\.1uF).{0,30}(?:1uF|2\.2uF|4\.7uF|10uF)", joined, re.I):
            pack.min_decoupling_caps = 2

    # 4. Bus pull-up requirements (I2C, open-drain INT, SWD, etc.)
    if re.search(r"\bI2C\b|SCL.*SDA|open[- ]drain", joined, re.I):
        res_m = re.search(r"(\d+(?:\.\d+)?\s*k(?:ohm|Ω)?)\s*(?:pull[- ]?up|上拉)", joined, re.I)
        if not res_m:
            res_m = re.search(r"(?:pull[- ]?up|上拉)[^\n]{0,30}?(\d+(?:\.\d+)?\s*k(?:ohm|Ω)?)", joined, re.I)
        val_str = res_m.group(1).replace(" ", "") if res_m else "4.7k"
        pack.required_pullup_buses.append(
            {
                "bus": "I2C",
                "net_patterns": ["SCL", "SDA", "I2C"],
                "recommended_value": val_str,
                "lcsc_basic_part": "C23162",
            }
        )
        _quote("I2C_PULLUP", r"(?:I2C|pull[- ]?up|上拉)")

    # 5. Required strap / enable / reset pins (BOOT0, NRST, AD0, EN, CS)
    for pin_key, default_mode, default_res, lcsc_id in (
        ("BOOT0", "pulldown", "10k", "C25804"),
        ("NRST", "pullup_rc", "10k+100nF", "C25804"),
        ("AD0", "strap_gnd_or_vdd", "10k", "C25804"),
        ("FSYNC", "gnd_if_unused", "0R/GND", "C25804"),
    ):
        if re.search(rf"\b{pin_key}\b", joined, re.I):
            pack.required_strap_pins.append(
                {
                    "pin": pin_key,
                    "mode": default_mode,
                    "recommended_value": default_res,
                    "lcsc_basic_part": lcsc_id,
                }
            )
            _quote(f"STRAP_{pin_key}", rf"\b{pin_key}\b")

    # 6. ESD & Differential impedance requirements
    if re.search(r"\bUSB\b.*(?:90\s*(?:ohm|Ω)|ESD|TVS)|(?:90\s*(?:ohm|Ω)).*\bUSB\b", joined, re.I):
        pack.required_esd_buses.append(
            {"bus": "USB", "net_patterns": ["USB_DP", "USB_DM", "USB_D+", "USB_D-"], "recommended_part": "USBLC6-2SC6 (C7519)"}
        )
        pack.diff_impedance_rules.append({"bus": "USB", "target_ohm": 90})
        _quote("USB_ESD_DIFF90", r"\bUSB\b")

    if re.search(r"\bCAN\b.*(?:120\s*(?:ohm|Ω)|termination|transceiver)|(?:120\s*(?:ohm|Ω)).*\bCAN\b", joined, re.I):
        pack.diff_impedance_rules.append({"bus": "CAN", "target_ohm": 120})
        _quote("CAN_DIFF120", r"\bCAN\b")

    return pack


def save_rule_pack(pack: DatasheetRulePack, out_path: str | Path) -> Path:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(pack.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def load_rule_pack(path: str | Path) -> DatasheetRulePack:
    return DatasheetRulePack.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def evaluate_rule_pack(project: Eprj3Project, pack: DatasheetRulePack) -> list[AuditFinding]:
    """Execute a compiled DatasheetRulePack deterministically against an .eprj3 project."""
    findings: list[AuditFinding] = []
    comp_by_des = {c.designator: c for c in project.components if c.designator}

    def _comps_on_net(net: str) -> list[SchComponent]:
        return [
            c
            for c in project.components
            if not c.is_net_flag and any(p.net_name == net for p in c.pins)
        ]

    # Match target component(s) in project by chip alias (or fallback to primary IC)
    targets = [
        c
        for c in project.components
        if not c.is_net_flag
        and any(
            al.upper() in f"{c.device_name} {c.value} {c.manufacturer_part}".upper()
            for al in pack.aliases
        )
    ]
    if not targets:
        u_list = [c for c in project.components if not c.is_net_flag and c.designator.upper().startswith("U")]
        if u_list:
            targets = [max(u_list, key=lambda c: len(c.pins))]

    for comp in targets:
        # 1. Strap pin checks from datasheet
        pin_map = {p.pin_name.upper(): p for p in comp.pins}
        for strap in pack.required_strap_pins:
            pkey = str(strap["pin"]).upper()
            sp = pin_map.get(pkey)
            if sp and not sp.net_name:
                findings.append(
                    AuditFinding(
                        rule_id=f"DS_{pack.chip_name}_STRAP_{pkey}",
                        severity="HIGH",
                        category="DATASHEET_RULE",
                        title=f"[手册规则 {pack.chip_name}] {comp.designator} 的 {pkey} 引脚悬空",
                        detail=f"根据编译自 `{Path(pack.source_path).name}` 的规则包，{pkey} 必须满足 `{strap['mode']}`（建议 {strap['recommended_value']}）。",
                        suggestion=f"按数据手册为 {comp.designator}.{pkey} 补全 {strap['recommended_value']} 偏置/滤波电路（推荐立创基础库 {strap.get('lcsc_basic_part', '')}）。",
                        component=comp.designator,
                        pin=pkey,
                        x=sp.sheet_x,
                        y=sp.sheet_y,
                        page_path=sp.page_path,
                    )
                )

        # 2. Bus pull-up checks from datasheet
        for bus_req in pack.required_pullup_buses:
            pats = [s.upper() for s in bus_req.get("net_patterns", [])]
            matched_nets = sorted(
                {
                    p.net_name
                    for p in comp.pins
                    if p.net_name and any(pt in p.net_name.upper() for pt in pats)
                }
            )
            for net in matched_nets:
                has_r = any(c.designator.upper().startswith("R") for c in _comps_on_net(net))
                if not has_r:
                    sp_ref = next((p for p in comp.pins if p.net_name == net), None)
                    findings.append(
                        AuditFinding(
                            rule_id=f"DS_{pack.chip_name}_PULLUP_{bus_req['bus']}",
                            severity="HIGH",
                            category="DATASHEET_RULE",
                            title=f"[手册规则 {pack.chip_name}] 总线 `{net}` 缺少手册要求的上拉电阻",
                            detail=f"数据手册要求 {bus_req['bus']} 总线外接 {bus_req.get('recommended_value', '4.7k')} 上拉电阻，当前 `{net}` 未检测到 R*。",
                            suggestion=f"在 `{net}` 与 3V3 间补画 {bus_req.get('recommended_value', '4.7k')} 上拉电阻（推荐基础库 {bus_req.get('lcsc_basic_part', 'C23162')}）。",
                            component=comp.designator,
                            pin=sp_ref.pin_name if sp_ref else "",
                            current_net=net,
                            x=sp_ref.sheet_x if sp_ref else comp.x,
                            y=sp_ref.sheet_y if sp_ref else comp.y,
                            page_path=comp.page_path,
                        )
                    )

        # 3. Decoupling cap minimum from datasheet
        decouple_caps = [
            c
            for c in project.components
            if c.designator.upper().startswith("C")
            and any("3V3" in p.net_name.upper() or "VDD" in p.net_name.upper() for p in c.pins if p.net_name)
            and any("GND" in p.net_name.upper() for p in c.pins if p.net_name)
        ]
        if len(decouple_caps) < pack.min_decoupling_caps:
            findings.append(
                AuditFinding(
                    rule_id=f"DS_{pack.chip_name}_DECOUPLING",
                    severity="MEDIUM",
                    category="DATASHEET_RULE",
                    title=f"[手册规则 {pack.chip_name}] 去耦电容不足（当前 {len(decouple_caps)} / 手册要求 ≥{pack.min_decoupling_caps}）",
                    detail=f"数据手册推荐去耦组合：{', '.join(pack.decoupling_values)}。",
                    suggestion=f"按数据手册在 {comp.designator} 电源脚就近补全 {', '.join(pack.decoupling_values)} 去耦电容。",
                    component=comp.designator,
                    x=comp.x,
                    y=comp.y,
                    page_path=comp.page_path,
                )
            )

    return findings


def generate_minimal_pdf(text_lines: list[str], out_path: str | Path) -> Path:
    """Create a valid, standard PDF 1.4 document with FlateDecode stream (stdlib only, for reproducible tests/demos)."""
    stream_cmds = ["BT", "/F1 11 Tf", "50 760 Td", "15 TL"]
    for idx, line in enumerate(text_lines):
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx == 0:
            stream_cmds.append(f"({escaped}) Tj")
        else:
            stream_cmds.append(f"T* ({escaped}) Tj")
    stream_cmds.append("ET")
    raw_stream = "\n".join(stream_cmds).encode("latin-1", errors="replace")
    compressed = zlib.compress(raw_stream)

    objs: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
        + compressed
        + b"\nendstream\nendobj\n",
    ]

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(bytes(buf))
    return p
