"""Direction C: JLCPCB Standard Stackup Impedance & IPC-2152 + DFM Rule Engine.

Maps official JLCPCB 2/4/6-layer stackups (JLC02161H, JLC04161H-7628, JLC04161H-3313,
JLC06161H-3313) to real physical trace widths (mm/mil), differential widths/gaps (90Ω USB,
120Ω CAN, 50Ω single-ended), IPC-2152 power trace widths, and JLCPCB free-prototyping /
SMT Basic-Part DFM checks.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

from pinbridge.models import AuditReport, Eprj3Project, PcbRulePlan

MIL_TO_MM = 0.0254


@dataclass(frozen=True)
class JlcStackupProfile:
    stackup_id: str
    layers: int
    thickness_mm: float
    outer_copper_oz: float
    inner_copper_oz: float
    dielectric_er: float
    jlc_capability_preset: str
    usb_90_width_mil: float
    usb_90_gap_mil: float
    can_120_width_mil: float
    can_120_gap_mil: float
    se_50_width_mil: float
    min_track_mil: float
    min_clearance_mil: float
    min_via_drill_mm: float
    min_via_od_mm: float
    free_proto_eligible: bool
    notes: str


JLC_STACKUPS: dict[str, JlcStackupProfile] = {
    "JLC02161H": JlcStackupProfile(
        stackup_id="JLC02161H",
        layers=2,
        thickness_mm=1.6,
        outer_copper_oz=1.0,
        inner_copper_oz=0.0,
        dielectric_er=4.6,
        jlc_capability_preset="JLCPCB Capability(Two Layers Board)",
        usb_90_width_mil=12.0,
        usb_90_gap_mil=6.0,
        can_120_width_mil=8.0,
        can_120_gap_mil=8.0,
        se_50_width_mil=16.0,
        min_track_mil=5.0,
        min_clearance_mil=5.0,
        min_via_drill_mm=0.3,
        min_via_od_mm=0.5,
        free_proto_eligible=True,
        notes="嘉立创标准 2 层 1.6mm FR4（1oz），支持 100×100mm 免费打样；USB 建议短距紧耦合走线。",
    ),
    "JLC04161H-7628": JlcStackupProfile(
        stackup_id="JLC04161H-7628",
        layers=4,
        thickness_mm=1.6,
        outer_copper_oz=1.0,
        inner_copper_oz=0.5,
        dielectric_er=4.6,
        jlc_capability_preset="JLCPCB Capability(Multiple Layers Board)",
        usb_90_width_mil=6.2,
        usb_90_gap_mil=6.0,
        can_120_width_mil=5.0,
        can_120_gap_mil=10.0,
        se_50_width_mil=11.4,
        min_track_mil=3.5,
        min_clearance_mil=3.5,
        min_via_drill_mm=0.3,
        min_via_od_mm=0.45,
        free_proto_eligible=True,
        notes="嘉立创标准 4 层 7628 阻抗层压（1.6mm），高性价比，免费阻抗控制推荐默认层压。",
    ),
    "JLC04161H-3313": JlcStackupProfile(
        stackup_id="JLC04161H-3313",
        layers=4,
        thickness_mm=1.6,
        outer_copper_oz=1.0,
        inner_copper_oz=0.5,
        dielectric_er=4.1,
        jlc_capability_preset="JLCPCB Capability(Multiple Layers Board)",
        usb_90_width_mil=4.6,
        usb_90_gap_mil=5.5,
        can_120_width_mil=4.0,
        can_120_gap_mil=11.0,
        se_50_width_mil=7.4,
        min_track_mil=3.5,
        min_clearance_mil=3.5,
        min_via_drill_mm=0.3,
        min_via_od_mm=0.45,
        free_proto_eligible=True,
        notes="嘉立创标准 4 层 3313 细线阻抗层压（1.6mm），适合高密度 LQFP/BGA 扇出与高速差分线。",
    ),
    "JLC06161H-3313": JlcStackupProfile(
        stackup_id="JLC06161H-3313",
        layers=6,
        thickness_mm=1.6,
        outer_copper_oz=1.0,
        inner_copper_oz=0.5,
        dielectric_er=4.1,
        jlc_capability_preset="JLCPCB Capability(Multiple Layers Board)",
        usb_90_width_mil=4.5,
        usb_90_gap_mil=5.5,
        can_120_width_mil=4.0,
        can_120_gap_mil=10.5,
        se_50_width_mil=7.2,
        min_track_mil=3.5,
        min_clearance_mil=3.5,
        min_via_drill_mm=0.3,
        min_via_od_mm=0.45,
        free_proto_eligible=False,
        notes="嘉立创标准 6 层 3313 层压，适合 STM32H7/FPGA 高速多电源域设计。",
    ),
}


def ipc2152_trace_width_mil(
    current_a: float,
    copper_oz: float = 1.0,
    temp_rise_c: float = 10.0,
    external_layer: bool = True,
) -> float:
    """IPC-2221/2152 conservative outer/inner-layer trace width estimation in mils."""
    k = 0.048 if external_layer else 0.024
    b = 0.44
    c = 0.725
    area_mil2 = (max(0.1, current_a) / (k * (max(1.0, temp_rise_c) ** b))) ** (1.0 / c)
    thickness_mil = 1.378 * max(0.5, copper_oz)
    width_mil = area_mil2 / thickness_mil
    return round(max(6.0, width_mil), 1)


def apply_jlc_stackup_to_pcb_rules(
    pcb_rules: PcbRulePlan,
    stackup_id: str = "JLC04161H-7628",
    high_current_a: float = 2.5,
    logic_current_a: float = 0.8,
) -> dict[str, Any]:
    """Bind real JLCPCB stackup impedance & IPC-2152 physical parameters onto a PcbRulePlan."""
    prof = JLC_STACKUPS.get(stackup_id) or JLC_STACKUPS["JLC04161H-7628"]

    hi_w = max(25.0, ipc2152_trace_width_mil(high_current_a, prof.outer_copper_oz))
    lo_w = max(12.0, ipc2152_trace_width_mil(logic_current_a, prof.outer_copper_oz))

    for nc in pcb_rules.net_classes:
        if nc.name == "PB_POWER_HIGH_CURRENT":
            nc.track_width_mil = hi_w
            nc.clearance_mil = max(10.0, prof.min_clearance_mil * 2.0)
            nc.rationale = (
                f"[{prof.stackup_id} | {prof.outer_copper_oz}oz | IPC-2152 {high_current_a}A ΔT=10°C] "
                f"推荐线宽 {hi_w} mil ({hi_w * MIL_TO_MM:.3f} mm)，安全间距 {nc.clearance_mil} mil。"
            )
        elif nc.name == "PB_POWER_LOGIC":
            nc.track_width_mil = lo_w
            nc.clearance_mil = max(8.0, prof.min_clearance_mil * 1.5)
            nc.rationale = (
                f"[{prof.stackup_id} | {prof.outer_copper_oz}oz | IPC-2152 {logic_current_a}A] "
                f"推荐线宽 {lo_w} mil ({lo_w * MIL_TO_MM:.3f} mm)，降低 3.3V/GND 回路压降。"
            )
        elif nc.name == "PB_HIGH_SPEED_CLK":
            nc.track_width_mil = round(max(prof.min_track_mil, min(8.0, prof.se_50_width_mil)), 1)
            nc.clearance_mil = round(max(8.0, prof.min_clearance_mil * 2.0), 1)
            nc.rationale = (
                f"[{prof.stackup_id}] 高频时钟/SPI 信号线宽 {nc.track_width_mil} mil，保持 ≥{nc.clearance_mil} mil 抗串扰间距。"
            )
        elif nc.name == "PB_ANALOG_SENSE":
            nc.track_width_mil = 10.0
            nc.clearance_mil = 10.0
            nc.rationale = f"[{prof.stackup_id}] 模拟采样线宽 10.0 mil、间距 10.0 mil，远离数字噪声。"

    for dp in pcb_rules.diff_pairs:
        if dp.target_impedance_ohm == 90 or "USB" in dp.name.upper():
            dp.trace_width_mil = prof.usb_90_width_mil
            dp.gap_mil = prof.usb_90_gap_mil
            dp.rationale = (
                f"[{prof.stackup_id}] 嘉立创官方 90Ω USB 差分参数：线宽 {dp.trace_width_mil} mil "
                f"({dp.trace_width_mil * MIL_TO_MM:.3f} mm) / 线距 {dp.gap_mil} mil ({dp.gap_mil * MIL_TO_MM:.3f} mm)。"
            )
        elif dp.target_impedance_ohm == 120 or "CAN" in dp.name.upper():
            dp.trace_width_mil = prof.can_120_width_mil
            dp.gap_mil = prof.can_120_gap_mil
            dp.rationale = (
                f"[{prof.stackup_id}] 嘉立创官方 120Ω CAN 差分参数：线宽 {dp.trace_width_mil} mil / 线距 {dp.gap_mil} mil。"
            )

    return {
        "stackup": asdict(prof),
        "ipc2152": {
            "high_current_a": high_current_a,
            "high_current_width_mil": hi_w,
            "high_current_width_mm": round(hi_w * MIL_TO_MM, 3),
            "logic_current_a": logic_current_a,
            "logic_current_width_mil": lo_w,
            "logic_current_width_mm": round(lo_w * MIL_TO_MM, 3),
        },
        "net_classes": [nc.to_dict() for nc in pcb_rules.net_classes],
        "diff_pairs": [dp.to_dict() for dp in pcb_rules.diff_pairs],
    }


@dataclass
class DfmCheckItem:
    check_id: str
    status: str  # "PASS" | "WARN" | "FAIL"
    title: str
    detail: str


def analyze_jlc_dfm(
    project: Eprj3Project,
    report: AuditReport | None = None,
    stackup_id: str = "JLC04161H-7628",
) -> dict[str, Any]:
    """Run JLCPCB free-prototyping, impedance stackup & SMT readiness pre-check."""
    prof = JLC_STACKUPS.get(stackup_id) or JLC_STACKUPS["JLC04161H-7628"]
    checks: list[DfmCheckItem] = []

    # 1. Board outline vs JLCPCB 100x100mm free-prototyping boundary
    board_w_mm = None
    board_h_mm = None
    if project.pcb and project.pcb.outline_bbox_mil:
        x0, y0, x1, y1 = project.pcb.outline_bbox_mil
        board_w_mm = round(abs(x1 - x0) * MIL_TO_MM, 2)
        board_h_mm = round(abs(y1 - y0) * MIL_TO_MM, 2)
        within_free = board_w_mm <= 100.0 and board_h_mm <= 100.0 and prof.free_proto_eligible
        checks.append(
            DfmCheckItem(
                check_id="JLC_BOARD_SIZE",
                status="PASS" if within_free else "WARN",
                title=f"板框尺寸 {board_w_mm} × {board_h_mm} mm",
                detail=(
                    "满足嘉立创 100×100mm 免费打样尺寸上限。"
                    if within_free
                    else "超出 100×100mm 或所选层压不在免费打样范围内，请按标准计价下单。"
                ),
            )
        )
    else:
        checks.append(
            DfmCheckItem(
                check_id="JLC_BOARD_SIZE",
                status="WARN",
                title="未检测到封闭 PCB 板框（Layer 11）",
                detail="投板前需在 BoardOutline 层绘制封闭板框，建议控制在 100×100mm 内以享受嘉立创免费打样。",
            )
        )

    # 2. LCSC Supplier Part BOM coverage
    real_comps = [c for c in project.components if not c.is_net_flag and c.designator]
    with_lcsc = [c for c in real_comps if c.supplier_part.strip().upper().startswith("C")]
    lcsc_pct = (len(with_lcsc) / len(real_comps) * 100.0) if real_comps else 0.0
    checks.append(
        DfmCheckItem(
            check_id="JLC_LCSC_BOM_COVERAGE",
            status="PASS" if lcsc_pct >= 99.9 else "WARN",
            title=f"立创 C 编号覆盖率 {len(with_lcsc)}/{len(real_comps)} ({lcsc_pct:.0f}%)",
            detail=(
                "所有器件均携带立创商城 C 编号，可直接导出 BOM/CPL 一键 SMT 贴片。"
                if lcsc_pct >= 99.9
                else "存在缺少立创 C 编号的器件，可能导致 SMT 下单时无法自动匹配料号。"
            ),
        )
    )

    # 3. Controlled impedance feasibility vs stackup layers
    has_usb = any("USB_DP" in n.upper() or "USB_DM" in n.upper() for n in project.all_nets)
    if has_usb and prof.layers < 4:
        checks.append(
            DfmCheckItem(
                check_id="JLC_IMPEDANCE_STACKUP",
                status="WARN",
                title="2 层板走 USB 90Ω 差分阻抗控制精度受限",
                detail="2 层 1.6mm FR4 下 90Ω 差分线宽偏粗（约 12mil/6mil），建议切换至 JLC04161H-7628 四层板免费阻抗模板。",
            )
        )
    else:
        checks.append(
            DfmCheckItem(
                check_id="JLC_IMPEDANCE_STACKUP",
                status="PASS",
                title=f"叠层 {prof.stackup_id} ({prof.layers} 层) 匹配当前信号阻抗需求",
                detail=f"USB 90Ω: {prof.usb_90_width_mil}/{prof.usb_90_gap_mil} mil；CAN 120Ω: {prof.can_120_width_mil}/{prof.can_120_gap_mil} mil；最小过孔 {prof.min_via_drill_mm}/{prof.min_via_od_mm} mm。",
            )
        )

    # 4. DRC minimum capability sanity
    if report:
        narrowest = min((nc.track_width_mil for nc in report.pcb_rules.net_classes), default=prof.min_track_mil)
        ok_min = narrowest >= prof.min_track_mil
        checks.append(
            DfmCheckItem(
                check_id="JLC_MIN_TRACK_CAPABILITY",
                status="PASS" if ok_min else "FAIL",
                title=f"最细推导线宽 {narrowest} mil vs 工艺下限 {prof.min_track_mil} mil",
                detail="全部推导网络类线宽满足嘉立创工艺能力要求。" if ok_min else "存在低于嘉立创工艺下限的线宽设置。",
            )
        )

    return {
        "ok": all(c.status != "FAIL" for c in checks),
        "stackup_id": prof.stackup_id,
        "stackup": asdict(prof),
        "board_size_mm": {"width": board_w_mm, "height": board_h_mm},
        "checks": [asdict(c) for c in checks],
    }
