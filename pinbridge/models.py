from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class McuPinAssignment:
    pin_name: str
    signal: str
    user_label: str = ""
    mode: str = ""
    peripheral: str = ""
    bus_type: str = "GPIO"
    source_line: int = 0
    voltage_tolerant_5v: bool = False

    @property
    def expected_net(self) -> str:
        return (self.user_label or self.signal).strip()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["expected_net"] = self.expected_net
        return d


@dataclass
class McuConfig:
    source_path: str
    source_format: str  # "stm32_ioc" | "ti_syscfg" | "json"
    part_name: str
    family: str = ""
    package: str = ""
    vdd_nominal_v: float = 3.3
    pins: dict[str, McuPinAssignment] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "source_format": self.source_format,
            "part_name": self.part_name,
            "family": self.family,
            "package": self.package,
            "vdd_nominal_v": self.vdd_nominal_v,
            "pin_count": len(self.pins),
            "pins": {k: v.to_dict() for k, v in self.pins.items()},
        }


@dataclass
class SymbolPinDef:
    pin_id: str
    name: str
    number: str
    pin_type: str
    x: float
    y: float
    length: float
    rotation: float
    part_id: str = ""


@dataclass
class SchPinConnection:
    pin_name: str
    pin_number: str
    pin_type: str
    sheet_x: float
    sheet_y: float
    net_name: str = ""
    wire_id: str = ""
    net_attr_id: str = ""
    net_attr_x: float | None = None
    net_attr_y: float | None = None
    page_path: str = ""


@dataclass
class SchComponent:
    comp_id: str
    designator: str
    device_name: str
    symbol_uuid: str
    footprint_name: str
    value: str
    supplier_part: str
    manufacturer_part: str
    part_id: str
    x: float
    y: float
    rotation: float
    is_mirror: bool
    page_path: str
    attrs: dict[str, str] = field(default_factory=dict)
    pins: list[SchPinConnection] = field(default_factory=list)
    is_net_flag: bool = False


@dataclass
class PcbPadNet:
    component_id: str
    designator: str
    pad_num: str
    pad_id: str
    net_name: str


@dataclass
class PcbInfo:
    pcb_path: str
    nets: list[str] = field(default_factory=list)
    components: dict[str, dict[str, Any]] = field(default_factory=dict)
    pad_nets: list[PcbPadNet] = field(default_factory=list)
    pad_positions: dict[tuple[str, str], tuple[float, float]] = field(default_factory=dict)
    outline_bbox_mil: tuple[float, float, float, float] | None = None


@dataclass
class Eprj3Project:
    root_dir: str
    project_name: str
    eprj3_file: str
    sch_files: list[str] = field(default_factory=list)
    pcb_files: list[str] = field(default_factory=list)
    components: list[SchComponent] = field(default_factory=list)
    net_to_pins: dict[str, list[tuple[str, str, str]]] = field(default_factory=dict)
    all_nets: list[str] = field(default_factory=list)
    pcb: PcbInfo | None = None


@dataclass
class AuditFinding:
    rule_id: str
    severity: str  # "HIGH" | "MEDIUM" | "LOW"
    category: str  # "PIN_SYNC" | "SCH_PCB" | "HARDWARE_CHECK" | "BOM"
    title: str
    detail: str
    suggestion: str
    component: str = ""
    pin: str = ""
    current_net: str = ""
    expected_net: str = ""
    canvas: str = "SCH"  # "SCH" | "PCB"
    x: float | None = None
    y: float | None = None
    page_path: str = ""
    wire_id: str = ""
    net_attr_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SyncAction:
    action_type: str  # "UPDATE_NET_LABEL" | "ADD_NET_LABEL"
    component: str
    pin: str
    old_net: str
    new_net: str
    page_path: str
    wire_id: str = ""
    net_attr_id: str = ""
    x: float = 0.0
    y: float = 0.0
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class NetClassRule:
    name: str
    nets: list[str]
    track_width_mil: float
    clearance_mil: float
    color: dict[str, Any]
    rationale: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DiffPairRule:
    name: str
    positive_net: str
    negative_net: str
    target_impedance_ohm: int
    trace_width_mil: float
    gap_mil: float
    rationale: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PcbRulePlan:
    net_classes: list[NetClassRule] = field(default_factory=list)
    diff_pairs: list[DiffPairRule] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "net_classes": [nc.to_dict() for nc in self.net_classes],
            "diff_pairs": [dp.to_dict() for dp in self.diff_pairs],
        }


@dataclass
class AuditReport:
    project_name: str
    project_dir: str
    mcu_designator: str
    mcu_part: str
    mcu_source: str
    findings: list[AuditFinding] = field(default_factory=list)
    sync_actions: list[SyncAction] = field(default_factory=list)
    pcb_rules: PcbRulePlan = field(default_factory=PcbRulePlan)
    stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_name": self.project_name,
            "project_dir": self.project_dir,
            "mcu_designator": self.mcu_designator,
            "mcu_part": self.mcu_part,
            "mcu_source": self.mcu_source,
            "stats": self.stats,
            "findings": [f.to_dict() for f in self.findings],
            "sync_actions": [a.to_dict() for a in self.sync_actions],
            "pcb_rules": self.pcb_rules.to_dict(),
        }
