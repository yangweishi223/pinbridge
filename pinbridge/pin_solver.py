"""Direction A: PCB Ratnest-Driven Bidirectional MCU Pin-Mux Co-Solver.

Reads exact PCB pad coordinates (from .epcb2 or live EasyEDA Pro getRatlines()),
solves the optimal conflict-free MCU Alternate Function (AF) pin assignment that
minimizes 2D ratnest crossings + total airwire length, and emits bidirectional
updates for BOTH:
  - Hardware side: EasyEDA Pro schematic net-label remap JS + offline .esch2 patcher
  - Firmware side: Patched STM32CubeMX .ioc / TI .syscfg + ready-to-compile C header
  - Visual proof : Before/After 2D ratnest comparison SVG
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pinbridge.af_tables import McuPinMuxSpec, PeripheralOption, lookup_mcu_pinmux
from pinbridge.audit_engine import GND_NET_RE, MCU_VDD_NET_RE, POWER_NETS, find_primary_mcu
from pinbridge.mcu_parsers import normalize_mcu_pin_name
from pinbridge.models import Eprj3Project, McuConfig, SchComponent, SchPinConnection


@dataclass
class RatlineSegment:
    net: str
    mcu_pin: str
    mcu_pad_num: str
    target_designator: str
    target_pad_num: str
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def euclidean_mil(self) -> float:
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)

    @property
    def manhattan_mil(self) -> float:
        return abs(self.x2 - self.x1) + abs(self.y2 - self.y1)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["euclidean_mil"] = round(self.euclidean_mil, 2)
        d["manhattan_mil"] = round(self.manhattan_mil, 2)
        return d


@dataclass
class PinRemapMove:
    net: str
    group_name: str
    bus_type: str
    old_pin: str
    old_pad_num: str
    new_pin: str
    new_pad_num: str
    new_signal: str
    remap_note: str
    old_length_mil: float
    new_length_mil: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PinSolveResult:
    ok: bool
    mcu_designator: str
    mcu_part: str
    mcu_family_spec: str
    before_crossings: int
    after_crossings: int
    before_length_mil: float
    after_length_mil: float
    before_manhattan_mil: float
    after_manhattan_mil: float
    crossing_reduction_pct: float
    length_reduction_pct: float
    moves: list[PinRemapMove] = field(default_factory=list)
    before_segments: list[RatlineSegment] = field(default_factory=list)
    after_segments: list[RatlineSegment] = field(default_factory=list)
    locked_nets: list[str] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "mcu_designator": self.mcu_designator,
            "mcu_part": self.mcu_part,
            "mcu_family_spec": self.mcu_family_spec,
            "before_crossings": self.before_crossings,
            "after_crossings": self.after_crossings,
            "before_length_mil": round(self.before_length_mil, 2),
            "after_length_mil": round(self.after_length_mil, 2),
            "before_manhattan_mil": round(self.before_manhattan_mil, 2),
            "after_manhattan_mil": round(self.after_manhattan_mil, 2),
            "crossing_reduction_pct": round(self.crossing_reduction_pct, 1),
            "length_reduction_pct": round(self.length_reduction_pct, 1),
            "moves": [m.to_dict() for m in self.moves],
            "before_segments": [s.to_dict() for s in self.before_segments],
            "after_segments": [s.to_dict() for s in self.after_segments],
            "locked_nets": self.locked_nets,
            "summary": self.summary,
        }


def _ccw(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def segments_strictly_cross(a: RatlineSegment, b: RatlineSegment, eps: float = 1e-3) -> bool:
    """Return True if two 2D airwire segments properly intersect in their interiors."""
    # Segments sharing an endpoint do not count as a crossing.
    if (
        math.hypot(a.x1 - b.x1, a.y1 - b.y1) <= eps
        or math.hypot(a.x1 - b.x2, a.y1 - b.y2) <= eps
        or math.hypot(a.x2 - b.x1, a.y2 - b.y1) <= eps
        or math.hypot(a.x2 - b.x2, a.y2 - b.y2) <= eps
    ):
        return False
    d1 = _ccw(a.x1, a.y1, a.x2, a.y2, b.x1, b.y1)
    d2 = _ccw(a.x1, a.y1, a.x2, a.y2, b.x2, b.y2)
    d3 = _ccw(b.x1, b.y1, b.x2, b.y2, a.x1, a.y1)
    d4 = _ccw(b.x1, b.y1, b.x2, b.y2, a.x2, a.y2)
    return ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and (
        (d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)
    )


def count_ratline_crossings(segments: list[RatlineSegment]) -> int:
    c = 0
    n = len(segments)
    for i in range(n):
        for j in range(i + 1, n):
            if segments_strictly_cross(segments[i], segments[j]):
                c += 1
    return c


def _is_power_or_locked_net(net: str) -> bool:
    up = net.upper()
    if up in POWER_NETS or GND_NET_RE.match(up) or MCU_VDD_NET_RE.match(up):
        return True
    if any(k in up for k in ("USB_DP", "USB_DM", "USB_D+", "USB_D-", "SWDIO", "SWCLK", "NRST", "BOOT0", "OSC")):
        return True
    return False


def _infer_bus_role(net: str) -> tuple[str, str] | None:
    """Classify a signal net into (bus_type, role) such as ('UART', 'TX') or ('I2C', 'SCL')."""
    up = net.upper()
    if "UART" in up or "USART" in up:
        if up.endswith("TX") or "_TX" in up:
            return ("UART", "TX")
        if up.endswith("RX") or "_RX" in up:
            return ("UART", "RX")
    if "I2C" in up or up.endswith("_SCL") or up.endswith("_SDA"):
        if "SCL" in up:
            return ("I2C", "SCL")
        if "SDA" in up:
            return ("I2C", "SDA")
    if "SPI" in up:
        if "SCK" in up or "SCLK" in up or "CLK" in up:
            return ("SPI", "SCK")
        if "MISO" in up or "POCI" in up:
            return ("SPI", "MISO")
        if "MOSI" in up or "PICO" in up:
            return ("SPI", "MOSI")
    if "ADC" in up or "AIN" in up or "SENS" in up or "TEMP" in up:
        return ("ADC", "CH")
    if "PWM" in up:
        return ("PWM", "CH")
    return ("GPIO", "IO")


def _extract_signal_targets(
    project: Eprj3Project, mcu_comp: SchComponent
) -> tuple[dict[str, tuple[str, float, float]], dict[str, list[tuple[str, str, float, float]]]]:
    """Return:
      - mcu_pin_xy: normalized_pin_name -> (pad_num, pcb_x, pcb_y)
      - net_targets: net_name -> list of (target_designator, target_pad_num, x, y) for non-MCU pads
    """
    pcb = project.pcb
    if not pcb:
        return {}, {}

    mcu_pin_xy: dict[str, tuple[str, float, float]] = {}
    for sp in mcu_comp.pins:
        norm = normalize_mcu_pin_name(sp.pin_name)
        pos = pcb.pad_positions.get((mcu_comp.designator, sp.pin_number))
        if pos:
            mcu_pin_xy[norm] = (sp.pin_number, pos[0], pos[1])

    net_targets: dict[str, list[tuple[str, str, float, float]]] = {}
    for pn in pcb.pad_nets:
        if not pn.net_name or pn.designator == mcu_comp.designator:
            continue
        pos = pcb.pad_positions.get((pn.designator, pn.pad_num))
        if not pos:
            cmeta = pcb.components.get(pn.designator)
            if cmeta:
                pos = (float(cmeta.get("x", 0.0)), float(cmeta.get("y", 0.0)))
        if pos:
            net_targets.setdefault(pn.net_name, []).append((pn.designator, pn.pad_num, pos[0], pos[1]))

    return mcu_pin_xy, net_targets


def _build_segments_for_mapping(
    net_to_pin: dict[str, str],
    mcu_pin_xy: dict[str, tuple[str, float, float]],
    net_targets: dict[str, list[tuple[str, str, float, float]]],
) -> list[RatlineSegment]:
    segs: list[RatlineSegment] = []
    for net, pin in sorted(net_to_pin.items()):
        if pin not in mcu_pin_xy or net not in net_targets:
            continue
        pad_num, mx, my = mcu_pin_xy[pin]
        # Connect to nearest external pad on this net (standard MST ratline behavior)
        tx_des, tx_pad, tx, ty = min(
            net_targets[net], key=lambda t: math.hypot(t[2] - mx, t[3] - my)
        )
        segs.append(
            RatlineSegment(
                net=net,
                mcu_pin=pin,
                mcu_pad_num=pad_num,
                target_designator=tx_des,
                target_pad_num=tx_pad,
                x1=mx,
                y1=my,
                x2=tx,
                y2=ty,
            )
        )
    return segs


@dataclass
class _SolverGroup:
    group_name: str
    bus_type: str
    role_to_net: dict[str, str]
    current_role_to_pin: dict[str, str]
    candidates: list[PeripheralOption]


def solve_optimal_pinmux(
    project: Eprj3Project,
    mcu: McuConfig | None = None,
    crossing_weight: float = 1200.0,
) -> PinSolveResult:
    """Solve optimal MCU pin-mux assignment minimizing PCB ratline crossings & wirelength."""
    mcu_comp = find_primary_mcu(project, mcu)
    if not mcu_comp:
        return PinSolveResult(
            ok=False,
            mcu_designator="",
            mcu_part="",
            mcu_family_spec="",
            before_crossings=0,
            after_crossings=0,
            before_length_mil=0.0,
            after_length_mil=0.0,
            before_manhattan_mil=0.0,
            after_manhattan_mil=0.0,
            crossing_reduction_pct=0.0,
            length_reduction_pct=0.0,
            summary="未在工程中找到主控 MCU。",
        )

    part_name = mcu.part_name if mcu else (mcu_comp.device_name or mcu_comp.value)
    spec = lookup_mcu_pinmux(part_name)
    if not spec or not project.pcb:
        return PinSolveResult(
            ok=False,
            mcu_designator=mcu_comp.designator,
            mcu_part=part_name,
            mcu_family_spec=spec.family_key if spec else "",
            before_crossings=0,
            after_crossings=0,
            before_length_mil=0.0,
            after_length_mil=0.0,
            before_manhattan_mil=0.0,
            after_manhattan_mil=0.0,
            crossing_reduction_pct=0.0,
            length_reduction_pct=0.0,
            summary="缺少 PCB 封装坐标信息或当前芯片未录入 AF 复用表。",
        )

    mcu_pin_xy, net_targets = _extract_signal_targets(project, mcu_comp)
    # Build current net -> MCU pin mapping for signal nets that actually connect to an external PCB pad
    current_net_to_pin: dict[str, str] = {}
    locked_net_to_pin: dict[str, str] = {}
    locked_pins: set[str] = set(spec.locked_pins)

    for sp in mcu_comp.pins:
        if not sp.net_name:
            continue
        norm = normalize_mcu_pin_name(sp.pin_name)
        if norm not in mcu_pin_xy:
            continue
        if _is_power_or_locked_net(sp.net_name) or norm in spec.locked_pins:
            locked_pins.add(norm)
            if sp.net_name in net_targets and not (
                sp.net_name.upper() in POWER_NETS
                or GND_NET_RE.match(sp.net_name.upper())
                or MCU_VDD_NET_RE.match(sp.net_name.upper())
            ):
                locked_net_to_pin[sp.net_name] = norm
            continue
        if sp.net_name in net_targets:
            current_net_to_pin[sp.net_name] = norm

    # Group movable nets by bus (UART / I2C / SPI / ADC / GPIO)
    bus_buckets: dict[str, dict[str, tuple[str, str]]] = {}  # bus_type -> {role: (net, cur_pin)}
    single_adc_nets: list[tuple[str, str]] = []
    single_gpio_nets: list[tuple[str, str]] = []

    for net, cur_pin in sorted(current_net_to_pin.items()):
        inferred = _infer_bus_role(net)
        if not inferred:
            continue
        btype, role = inferred
        if btype in spec.bus_options:
            bus_buckets.setdefault(btype, {})[role] = (net, cur_pin)
        elif btype == "ADC":
            single_adc_nets.append((net, cur_pin))
        else:
            single_gpio_nets.append((net, cur_pin))

    groups: list[_SolverGroup] = []
    # Multi-pin peripheral groups (UART, I2C, SPI, PWM)
    for btype, role_map in sorted(bus_buckets.items()):
        roles_needed = set(role_map.keys())
        role_to_net = {r: v[0] for r, v in role_map.items()}
        cur_role_to_pin = {r: v[1] for r, v in role_map.items()}
        valid_opts: list[PeripheralOption] = []
        for opt in spec.bus_options.get(btype, []):
            if not roles_needed.issubset(opt.role_to_pin.keys()):
                continue
            pins_needed = [opt.role_to_pin[r] for r in roles_needed]
            if all(p in mcu_pin_xy and p not in locked_pins for p in pins_needed):
                valid_opts.append(opt)
        # Always include current assignment as baseline candidate so solver never degrades
        cur_opt = PeripheralOption(
            option_id=f"{btype}_CURRENT",
            peripheral=btype,
            role_to_pin=cur_role_to_pin,
            role_to_signal={r: role_to_net[r] for r in roles_needed},
            remap_note="保持原引脚分配",
        )
        if not any(
            all(o.role_to_pin.get(r) == cur_role_to_pin[r] for r in roles_needed)
            for o in valid_opts
        ):
            valid_opts.insert(0, cur_opt)
        groups.append(
            _SolverGroup(
                group_name=btype,
                bus_type=btype,
                role_to_net=role_to_net,
                current_role_to_pin=cur_role_to_pin,
                candidates=valid_opts,
            )
        )

    # Single-pin ADC nets: can map to any free ADC-capable pin on this MCU
    avail_adc = [p for p in spec.adc_pins if p in mcu_pin_xy and p not in locked_pins]
    for net, cur_pin in single_adc_nets:
        tx_list = net_targets[net]
        cx = sum(t[2] for t in tx_list) / len(tx_list)
        cy = sum(t[3] for t in tx_list) / len(tx_list)
        ranked = sorted(
            avail_adc, key=lambda p: math.hypot(mcu_pin_xy[p][1] - cx, mcu_pin_xy[p][2] - cy)
        )[:6]
        if cur_pin not in ranked:
            ranked.append(cur_pin)
        opts = [
            PeripheralOption(
                option_id=f"ADC_{p}",
                peripheral="ADC1",
                role_to_pin={"CH": p},
                role_to_signal={"CH": f"ADC1_IN({p})"},
                remap_note=f"ADC 采样通道重映射至 {p}" if p != cur_pin else "保持原引脚分配",
            )
            for p in ranked
        ]
        groups.append(
            _SolverGroup(
                group_name=f"ADC:{net}",
                bus_type="ADC",
                role_to_net={"CH": net},
                current_role_to_pin={"CH": cur_pin},
                candidates=opts,
            )
        )

    # Single-pin GPIO nets: can map to nearest free GPIO pins
    avail_gpio = [p for p in spec.gpio_pins if p in mcu_pin_xy and p not in locked_pins]
    for net, cur_pin in single_gpio_nets:
        tx_list = net_targets[net]
        cx = sum(t[2] for t in tx_list) / len(tx_list)
        cy = sum(t[3] for t in tx_list) / len(tx_list)
        ranked = sorted(
            avail_gpio, key=lambda p: math.hypot(mcu_pin_xy[p][1] - cx, mcu_pin_xy[p][2] - cy)
        )[:5]
        if cur_pin not in ranked:
            ranked.append(cur_pin)
        opts = [
            PeripheralOption(
                option_id=f"GPIO_{p}",
                peripheral="GPIO",
                role_to_pin={"IO": p},
                role_to_signal={"IO": "GPIO_Output"},
                remap_note=f"GPIO 重映射至 {p}" if p != cur_pin else "保持原引脚分配",
            )
            for p in ranked
        ]
        groups.append(
            _SolverGroup(
                group_name=f"GPIO:{net}",
                bus_type="GPIO",
                role_to_net={"IO": net},
                current_role_to_pin={"IO": cur_pin},
                candidates=opts,
            )
        )

    baseline_map = {**locked_net_to_pin, **current_net_to_pin}
    before_segs = _build_segments_for_mapping(baseline_map, mcu_pin_xy, net_targets)
    before_cross = count_ratline_crossings(before_segs)
    before_len = sum(s.euclidean_mil for s in before_segs)
    before_manh = sum(s.manhattan_mil for s in before_segs)

    # Exact branch-and-bound search over all conflict-free candidate combinations
    best_score = crossing_weight * before_cross + before_len
    best_choices: list[PeripheralOption | None] = [None] * len(groups)
    best_map = dict(baseline_map)

    cur_choices: list[PeripheralOption | None] = [None] * len(groups)
    used_pins: set[str] = set(locked_pins)

    # Pre-compute minimum possible length for each group for pruning
    def _opt_length(grp: _SolverGroup, opt: PeripheralOption) -> float:
        total = 0.0
        for role, net in grp.role_to_net.items():
            p = opt.role_to_pin[role]
            _, mx, my = mcu_pin_xy[p]
            total += min(math.hypot(t[2] - mx, t[3] - my) for t in net_targets[net])
        return total

    min_rem_len = [0.0] * (len(groups) + 1)
    for idx in range(len(groups) - 1, -1, -1):
        grp = groups[idx]
        min_rem_len[idx] = min_rem_len[idx + 1] + min(_opt_length(grp, o) for o in grp.candidates)

    # Order candidates by shortest local wirelength first for fast pruning
    for grp in groups:
        grp.candidates.sort(key=lambda o: _opt_length(grp, o))

    eval_budget = [60000]

    def _dfs(idx: int, acc_len: float, partial_map: dict[str, str]) -> None:
        nonlocal best_score, best_choices, best_map
        if eval_budget[0] <= 0:
            return
        if acc_len + min_rem_len[idx] > best_score:
            return
        if idx == len(groups):
            eval_budget[0] -= 1
            segs = _build_segments_for_mapping(partial_map, mcu_pin_xy, net_targets)
            cross = count_ratline_crossings(segs)
            length = sum(s.euclidean_mil for s in segs)
            # Tiny tie-breaker penalty (5 mil per changed pin) to avoid unnecessary swaps
            move_pen = sum(
                5.0
                for g, ch in zip(groups, cur_choices)
                if ch is not None
                for r in g.role_to_net
                if ch.role_to_pin[r] != g.current_role_to_pin[r]
            )
            score = crossing_weight * cross + length + move_pen
            if score < best_score - 1e-6:
                best_score = score
                best_choices = list(cur_choices)
                best_map = dict(partial_map)
            return

        grp = groups[idx]
        for opt in grp.candidates:
            pins_needed = [opt.role_to_pin[r] for r in grp.role_to_net]
            if any(p in used_pins for p in pins_needed):
                continue
            for p in pins_needed:
                used_pins.add(p)
            for r, net in grp.role_to_net.items():
                partial_map[net] = opt.role_to_pin[r]
            cur_choices[idx] = opt
            _dfs(idx + 1, acc_len + _opt_length(grp, opt), partial_map)
            for p in pins_needed:
                used_pins.remove(p)

    _dfs(0, 0.0, dict(locked_net_to_pin))

    after_segs = _build_segments_for_mapping(best_map, mcu_pin_xy, net_targets)
    after_cross = count_ratline_crossings(after_segs)
    after_len = sum(s.euclidean_mil for s in after_segs)
    after_manh = sum(s.manhattan_mil for s in after_segs)

    before_len_by_net = {s.net: s.euclidean_mil for s in before_segs}
    after_len_by_net = {s.net: s.euclidean_mil for s in after_segs}

    moves: list[PinRemapMove] = []
    for grp, opt in zip(groups, best_choices):
        if opt is None:
            continue
        for role, net in grp.role_to_net.items():
            old_p = grp.current_role_to_pin[role]
            new_p = opt.role_to_pin[role]
            if old_p != new_p:
                moves.append(
                    PinRemapMove(
                        net=net,
                        group_name=grp.group_name,
                        bus_type=grp.bus_type,
                        old_pin=old_p,
                        old_pad_num=mcu_pin_xy[old_p][0],
                        new_pin=new_p,
                        new_pad_num=mcu_pin_xy[new_p][0],
                        new_signal=opt.role_to_signal.get(role, net),
                        remap_note=opt.remap_note,
                        old_length_mil=round(before_len_by_net.get(net, 0.0), 2),
                        new_length_mil=round(after_len_by_net.get(net, 0.0), 2),
                    )
                )

    cross_pct = ((before_cross - after_cross) / before_cross * 100.0) if before_cross > 0 else 0.0
    len_pct = ((before_len - after_len) / before_len * 100.0) if before_len > 0 else 0.0
    summary = (
        f"共优化 {len(moves)} 个引脚映射：PCB 飞线交叉数 {before_cross} -> {after_cross}（降幅 {cross_pct:.1f}%），"
        f"总飞线长度 {before_len:.1f} -> {after_len:.1f} mil（缩短 {len_pct:.1f}%）。"
    )
    return PinSolveResult(
        ok=True,
        mcu_designator=mcu_comp.designator,
        mcu_part=part_name,
        mcu_family_spec=spec.family_key,
        before_crossings=before_cross,
        after_crossings=after_cross,
        before_length_mil=before_len,
        after_length_mil=after_len,
        before_manhattan_mil=before_manh,
        after_manhattan_mil=after_manh,
        crossing_reduction_pct=cross_pct,
        length_reduction_pct=len_pct,
        moves=moves,
        before_segments=before_segs,
        after_segments=after_segs,
        locked_nets=sorted(locked_net_to_pin.keys()),
        summary=summary,
    )


def render_ratnest_comparison_svg(result: PinSolveResult, title: str = "") -> str:
    """Render a side-by-side Before vs After PCB ratnest vector SVG with crossing highlights."""
    all_pts: list[tuple[float, float]] = []
    for s in result.before_segments + result.after_segments:
        all_pts.append((s.x1, s.y1))
        all_pts.append((s.x2, s.y2))
    if not all_pts:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="200"><text x="20" y="40">No ratline segments</text></svg>'

    min_x = min(p[0] for p in all_pts) - 80
    max_x = max(p[0] for p in all_pts) + 80
    min_y = min(p[1] for p in all_pts) - 80
    max_y = max(p[1] for p in all_pts) + 80
    span_x = max(1.0, max_x - min_x)
    span_y = max(1.0, max_y - min_y)

    panel_w, panel_h = 480, 420
    pad_box = 45
    scale = min((panel_w - 2 * pad_box) / span_x, (panel_h - 2 * pad_box) / span_y)

    def _map_pt(x: float, y: float, ox: float) -> tuple[float, float]:
        sx = ox + pad_box + (x - min_x) * scale
        # Flip Y so screen-up matches EasyEDA Pro canvas orientation
        sy = 78 + pad_box + (max_y - y) * scale
        return round(sx, 1), round(sy, 1)

    def _draw_panel(segs: list[RatlineSegment], ox: float, label: str, cross_cnt: int, length_mil: float, accent: str) -> str:
        crossing_idx: set[int] = set()
        for i in range(len(segs)):
            for j in range(i + 1, len(segs)):
                if segments_strictly_cross(segs[i], segs[j]):
                    crossing_idx.add(i)
                    crossing_idx.add(j)

        parts = [
            f'<rect x="{ox}" y="68" width="{panel_w}" height="{panel_h}" rx="10" fill="#0f172a" stroke="#334155" stroke-width="1.5"/>',
            f'<text x="{ox + 16}" y="94" fill="#f8fafc" font-size="14" font-weight="700">{label}</text>',
            f'<text x="{ox + 16}" y="114" fill="{accent}" font-size="12" font-weight="600">交叉数: {cross_cnt} | 总飞线长: {length_mil:.1f} mil</text>',
        ]
        # Draw MCU bounding box from mcu pin endpoints
        mxs = [s.x1 for s in segs]
        mys = [s.y1 for s in segs]
        if mxs and mys:
            p_tl = _map_pt(min(mxs) - 18, max(mys) + 18, ox)
            p_br = _map_pt(max(mxs) + 18, min(mys) - 18, ox)
            parts.append(
                f'<rect x="{p_tl[0]}" y="{p_tl[1]}" width="{max(20, p_br[0]-p_tl[0]):.1f}" '
                f'height="{max(20, p_br[1]-p_tl[1]):.1f}" rx="4" fill="#1e293b" stroke="#eab308" stroke-width="1.5"/>'
            )
            parts.append(
                f'<text x="{(p_tl[0]+p_br[0])/2:.1f}" y="{(p_tl[1]+p_br[1])/2 + 4:.1f}" '
                f'text-anchor="middle" fill="#fde047" font-size="12" font-weight="700">{result.mcu_designator}</text>'
            )

        for idx, s in enumerate(segs):
            p1 = _map_pt(s.x1, s.y1, ox)
            p2 = _map_pt(s.x2, s.y2, ox)
            is_cross = idx in crossing_idx
            stroke = "#ef4444" if is_cross else "#22c55e"
            sw = "2.4" if is_cross else "2.0"
            parts.append(
                f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" stroke="{stroke}" stroke-width="{sw}" stroke-opacity="0.9"/>'
            )
            parts.append(f'<circle cx="{p1[0]}" cy="{p1[1]}" r="3.5" fill="#38bdf8"/>')
            parts.append(f'<circle cx="{p2[0]}" cy="{p2[1]}" r="4.5" fill="#f59e0b"/>')
            mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
            parts.append(
                f'<text x="{p2[0] + 6:.1f}" y="{p2[1] + 3:.1f}" fill="#cbd5e1" font-size="10">{s.target_designator}:{s.net}</text>'
            )
            parts.append(
                f'<text x="{mx:.1f}" y="{my - 3:.1f}" fill="#94a3b8" font-size="9">{s.mcu_pin}</text>'
            )
        return "\n".join(parts)

    hdr = title or f"PinBridge Co-Solver: {result.mcu_part} 软硬双向引脚重映射前后 PCB 飞线对比"
    left = _draw_panel(
        result.before_segments,
        20,
        "优化前（初始固件引脚分配）",
        result.before_crossings,
        result.before_length_mil,
        "#f87171",
    )
    right = _draw_panel(
        result.after_segments,
        520,
        "优化后（PinBridge AF 约束求解）",
        result.after_crossings,
        result.after_length_mil,
        "#4ade80",
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1020" height="530" viewBox="0 0 1020 530" font-family="Segoe UI, Microsoft YaHei, sans-serif">
<rect width="1020" height="530" fill="#020617"/>
<text x="20" y="32" fill="#f8fafc" font-size="17" font-weight="700">{hdr}</text>
<text x="20" y="54" fill="#94a3b8" font-size="12">{result.summary}</text>
{left}
{right}
<text x="20" y="514" fill="#64748b" font-size="11">红线 = 存在几何交叉的飞线 | 绿线 = 无交叉直连飞线 | 蓝点 = MCU 焊盘 | 橙点 = 外设连接器焊盘</text>
</svg>
"""


def generate_firmware_c_header(result: PinSolveResult) -> str:
    """Emit a ready-to-compile C header reflecting the co-solved MCU pin mapping."""
    lines = [
        "/* Auto-generated by PinBridge PCB-Aware Pin-Mux Co-Solver */",
        f"/* Target MCU: {result.mcu_part} ({result.mcu_designator}) */",
        f"/* Ratnest Crossings: {result.before_crossings} -> {result.after_crossings} | "
        f"Length: {result.before_length_mil:.1f} -> {result.after_length_mil:.1f} mil */",
        "#ifndef PINBRIDGE_PINS_H",
        "#define PINBRIDGE_PINS_H",
        "",
    ]
    for seg in sorted(result.after_segments, key=lambda s: s.net):
        macro = re.sub(r"[^A-Z0-9]+", "_", seg.net.upper()).strip("_")
        m = re.match(r"^P([A-K])(\d+)$", seg.mcu_pin.upper())
        if m:
            port, num = m.group(1), m.group(2)
            lines.append(f"#define PB_{macro}_PORT   GPIO{port}")
            lines.append(f"#define PB_{macro}_PIN    GPIO_PIN_{num}  /* {seg.mcu_pin} (Pad {seg.mcu_pad_num}) */")
        else:
            lines.append(f"/* {macro}: {seg.mcu_pin} (Pad {seg.mcu_pad_num}) */")
    if result.moves:
        lines.append("")
        lines.append("/* Required AF / Remap Notes:")
        for mv in result.moves:
            lines.append(f" *  - {mv.net}: {mv.old_pin} -> {mv.new_pin} ({mv.new_signal}) | {mv.remap_note}")
        lines.append(" */")
    lines.append("")
    lines.append("#endif /* PINBRIDGE_PINS_H */")
    lines.append("")
    return "\n".join(lines)


def patch_stm32_ioc_file(ioc_path: str | Path, result: PinSolveResult, out_path: str | Path) -> int:
    """Write a bidirectional patched STM32CubeMX .ioc file applying solved pin remaps."""
    lines = Path(ioc_path).read_text(encoding="utf-8", errors="replace").splitlines()
    old_pins = {m.old_pin for m in result.moves}
    out_lines: list[str] = []
    # Keep non-moved pin directives and non-pin lines; strip old moved pin lines
    for line in lines:
        s = line.strip()
        m = re.match(r"^(P[A-K]\d+)\.(Signal|GPIO_Label|Mode)=", s)
        if m and m.group(1) in old_pins:
            continue
        out_lines.append(line)

    out_lines.append("# --- PinBridge PCB-Aware Co-Solver Remaps ---")
    for mv in result.moves:
        out_lines.append(f"{mv.new_pin}.Signal={mv.new_signal}")
        out_lines.append(f"{mv.new_pin}.GPIO_Label={mv.net}")
        out_lines.append(f"# RemapNote.{mv.new_pin}={mv.remap_note}")

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return len(result.moves)


def build_apply_pin_remap_js(
    project: Eprj3Project,
    result: PinSolveResult,
    before_pcb_png: str = "",
    after_pcb_png: str = "",
) -> str:
    """Generate live EasyEDA Pro v4.1.128 JS that executes the solved pin remap on SCH + imports into PCB.

    - Reads live PCB ratlines BEFORE remap & optionally captures before_pcb_png
    - Removes old net labels from old_pin wires and re-wires / attaches net labels to new_pin on SCH
      via SCH_PrimitiveWire + SCH_SourcePrimitiveAttribute
    - Calls PCB_Document.importChanges(undefined, true)
    - Reads live PCB ratlines AFTER remap & optionally captures after_pcb_png
    """
    mcu_comp = find_primary_mcu(project, None)
    pin_info: dict[str, dict[str, Any]] = {}
    if mcu_comp:
        for sp in mcu_comp.pins:
            norm = normalize_mcu_pin_name(sp.pin_name)
            pin_info[norm] = {
                "pin_number": sp.pin_number,
                "sheet_x": sp.sheet_x,
                "sheet_y": sp.sheet_y,
                "wire_id": sp.wire_id,
                "net_attr_id": sp.net_attr_id,
                "current_net": sp.net_name,
            }

    # For each move, pass net + oldPin + newPin + oldWireId; JS looks up live MCU pin tip coordinates directly
    move_ops = []
    for mv in result.moves:
        old_meta = pin_info.get(mv.old_pin, {})
        move_ops.append(
            {
                "net": mv.net,
                "oldPin": mv.old_pin,
                "oldWireId": old_meta.get("wire_id", ""),
                "newPin": mv.new_pin,
                "newPadNum": mv.new_pad_num,
            }
        )

    payload = {
        "mcuDesignator": result.mcu_designator or "U1",
        "moves": move_ops,
        "beforePcbPng": before_pcb_png.replace("\\", "/"),
        "afterPcbPng": after_pcb_png.replace("\\", "/"),
    }
    return f"""// Auto-generated by PinBridge PCB-Aware Pin-Mux Co-Solver for EasyEDA Pro v4.1.128
const cfg = {json.dumps(payload, ensure_ascii=False, indent=2)};

async function resolveBoardDocs() {{
  for (let i = 0; i < 20; i++) {{
    await eda.dmt_Project.waitForReady().catch(() => false);
    const boards = (await eda.dmt_Board.getAllBoardsInfo().catch(() => [])) || [];
    const schs = (await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => [])) || [];
    const pcbUuid = boards[0] && boards[0].pcb && boards[0].pcb.uuid;
    const s = schs.find((x) => x && Array.isArray(x.page) && x.page.length > 0);
    if (pcbUuid && s) {{
      return {{ pcbUuid, schematicName: s.name, pageName: s.page[0].name, pageUuid: s.page[0].uuid }};
    }}
    await new Promise((r) => setTimeout(r, 400));
  }}
  return null;
}}

async function capturePng(tabId, outPath) {{
  if (!outPath) return null;
  await eda.dmt_EditorControl.zoomToAllPrimitives(tabId).catch(() => false);
  let img = null;
  for (let i = 0; i < 8; i++) {{
    await new Promise((r) => setTimeout(r, i === 0 ? 1200 : 500));
    const c = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId);
    if (c) {{ img = c; if (c.size > 18000) break; }}
  }}
  if (img) {{
    await eda.sys_FileSystem.saveFileToFileSystem(outPath, img);
    return {{ path: outPath, bytes: img.size }};
  }}
  return null;
}}

function readPin(p) {{
  const x = typeof p.getState_X === 'function' ? p.getState_X() : Number(p.x ?? 0);
  const y = typeof p.getState_Y === 'function' ? p.getState_Y() : Number(p.y ?? 0);
  const num = String(typeof p.getState_PinNumber === 'function' ? p.getState_PinNumber() : (p.pinNumber ?? p.number ?? '')).trim();
  const name = String(typeof p.getState_PinName === 'function' ? p.getState_PinName() : (p.pinName ?? p.name ?? '')).trim();
  return {{ x, y, num, name }};
}}

const docs = await resolveBoardDocs();
if (!docs) return {{ ok: false, reason: 'BOARD_DOCS_NOT_READY' }};

// 1. Open PCB and capture BEFORE ratlines + screenshot
const pcbTabId = await eda.dmt_EditorControl.openDocument(docs.pcbUuid);
await eda.dmt_EditorControl.waitForDocumentReady(pcbTabId);
await eda.dmt_EditorControl.activateDocument(pcbTabId);
const beforeRatlines = await eda.pcb_Document.getRatlines({{ limit: 200 }});
const beforePng = await capturePng(pcbTabId, cfg.beforePcbPng);

// 2. Open Schematic and apply solved pin-mux remaps using live MCU pin coordinates
const schTabId = await eda.dmt_EditorControl.openDocument(docs.pageUuid);
await eda.dmt_EditorControl.waitForDocumentReady(schTabId);
await eda.dmt_EditorControl.activateDocument(schTabId);

const projInfo = await eda.dmt_Project.getCurrentProjectInfo();
const allComps = (await eda.sch_PrimitiveComponent.getAll()) || [];
let mcuComp = null;
for (const c of allComps) {{
  const des = typeof c.getState_Designator === 'function' ? c.getState_Designator() : (c.designator || '');
  if (des === cfg.mcuDesignator) {{ mcuComp = c; break; }}
}}
if (!mcuComp) return {{ ok: false, reason: 'MCU_NOT_FOUND_ON_SCH' }};
const mcuId = typeof mcuComp.getState_PrimitiveId === 'function' ? mcuComp.getState_PrimitiveId() : mcuComp.primitiveId;
const mcuCx = typeof mcuComp.getState_X === 'function' ? mcuComp.getState_X() : Number(mcuComp.x ?? 560);
const rawPins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(mcuId)) || [];
const pinByNum = {{}};
const pinByName = {{}};
for (const rp of rawPins) {{
  const pi = readPin(rp);
  pinByNum[pi.num] = pi;
  pinByName[pi.name.toUpperCase().split('/')[0]] = pi;
}}

// Delete all old wires on moved MCU pins first so cyclic swaps never collide
const oldWireIds = new Set(cfg.moves.map((m) => m.oldWireId).filter(Boolean));
for (const wid of oldWireIds) {{
  await eda.sch_PrimitiveWire.delete(wid).catch(() => false);
}}
await eda.sch_Document.save();
await eda.sch_Document.waitForAllDocsConsistent();

// Create clean stub wires on each solved target pin
const applied = [];
for (const mv of cfg.moves) {{
  const pi = pinByNum[mv.newPadNum] || pinByName[mv.newPin.toUpperCase()];
  if (!pi) {{
    applied.push({{ net: mv.net, oldPin: mv.oldPin, newPin: mv.newPin, wireOk: false, reason: 'PIN_NOT_FOUND' }});
    continue;
  }}
  const dx = pi.x >= mcuCx ? 40 : -40;
  const wire = await eda.sch_PrimitiveWire.create([pi.x, pi.y, pi.x + dx, pi.y], mv.net);
  applied.push({{ net: mv.net, oldPin: mv.oldPin, newPin: mv.newPin, x: pi.x, y: pi.y, wireOk: Boolean(wire) }});
}}
await eda.sch_Document.save();
await eda.sch_SourceDocument.waitForPersistReady({{ projectId: projInfo.uuid, timeoutMs: 30000 }}).catch(() => null);
await eda.sch_Document.waitForAllDocsConsistent();
await new Promise((r) => setTimeout(r, 1000));

// 3. Re-import schematic changes into PCB & capture AFTER ratlines + screenshot
await eda.dmt_EditorControl.activateDocument(pcbTabId);
await eda.pcb_Document.importChanges(undefined, true);
await eda.pcb_Document.save();
await new Promise((r) => setTimeout(r, 800));
const afterRatlines = await eda.pcb_Document.getRatlines({{ limit: 200 }});
const afterPng = await capturePng(pcbTabId, cfg.afterPcbPng);

return {{
  ok: applied.length > 0 && applied.every((a) => a.wireOk),
  appliedCount: applied.length,
  applied,
  beforeRatlineTotal: beforeRatlines && beforeRatlines.total,
  afterRatlineTotal: afterRatlines && afterRatlines.total,
  beforeRatlines: (beforeRatlines && beforeRatlines.items) || [],
  afterRatlines: (afterRatlines && afterRatlines.items) || [],
  beforePng,
  afterPng
}};
"""
