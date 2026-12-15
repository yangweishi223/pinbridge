from __future__ import annotations

import re

from pinbridge.mcu_parsers import normalize_mcu_pin_name
from pinbridge.models import (
    AuditFinding,
    AuditReport,
    DiffPairRule,
    Eprj3Project,
    McuConfig,
    NetClassRule,
    PcbRulePlan,
    SchComponent,
    SyncAction,
)

POWER_NETS = {
    "GND",
    "AGND",
    "DGND",
    "PGND",
    "GNDA",
    "3V3",
    "+3V3",
    "3.3V",
    "+3.3V",
    "VDD",
    "VDDA",
    "VCC",
    "VREF",
    "VREF+",
    "5V",
    "+5V",
    "VBUS",
    "VBAT",
    "12V",
    "+12V",
    "24V",
    "+24V",
    "VMOTOR",
}

HIGH_VOLTAGE_NET_RE = re.compile(r"^(\+?(?:5V|12V|24V|36V|48V)|VBUS|VMOTOR|VIN|PWR_IN)", re.I)
GND_NET_RE = re.compile(r"^(A|D|P)?GND[A0-9_]*$", re.I)
MCU_VDD_NET_RE = re.compile(r"^(\+?3V3|\+?3\.3V|VDD[A0-9_]*|VCC_3V3|VREF\+?)$", re.I)


def _norm_net_token(net: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", net.upper())


def _nets_semantically_equivalent(actual: str, expected: str, signal: str) -> bool:
    if not actual or not expected:
        return False
    a = _norm_net_token(actual)
    e = _norm_net_token(expected)
    s = _norm_net_token(signal)
    if a == e or a == s:
        return True
    # Common alias: USART1_TX <-> UART1_TX, SYS_SWDIO <-> SWDIO
    a_alias = a.replace("USART", "UART").replace("SYS", "").replace("FDCAN", "CAN").replace("MCAN", "CAN")
    e_alias = e.replace("USART", "UART").replace("SYS", "").replace("FDCAN", "CAN").replace("MCAN", "CAN")
    s_alias = s.replace("USART", "UART").replace("SYS", "").replace("FDCAN", "CAN").replace("MCAN", "CAN")
    return a_alias == e_alias or a_alias == s_alias


def find_primary_mcu(project: Eprj3Project, mcu: McuConfig | None) -> SchComponent | None:
    candidates = [c for c in project.components if not c.is_net_flag]
    if not candidates:
        return None
    if mcu:
        target = mcu.part_name.upper()
        fam = mcu.family.upper()
        for c in candidates:
            blob = f"{c.device_name} {c.value} {c.manufacturer_part}".upper()
            if target and target[:8] in blob:
                return c
        for c in candidates:
            blob = f"{c.device_name} {c.value} {c.manufacturer_part}".upper()
            if fam and fam in blob and len(c.pins) >= 8:
                return c
    u_comps = [c for c in candidates if c.designator.upper().startswith("U")]
    if u_comps:
        return max(u_comps, key=lambda c: len(c.pins))
    return max(candidates, key=lambda c: len(c.pins))


def _derive_pcb_rules(project: Eprj3Project, mcu: McuConfig | None) -> PcbRulePlan:
    all_nets = set(project.all_nets)
    if project.pcb:
        all_nets.update(project.pcb.nets)
        all_nets.update(pn.net_name for pn in project.pcb.pad_nets if pn.net_name)

    high_curr_power: list[str] = []
    logic_power: list[str] = []
    high_speed: list[str] = []
    analog_nets: list[str] = []

    for net in sorted(all_nets):
        up = net.upper()
        if any(k in up for k in ("VMOTOR", "24V", "12V", "VIN", "VBUS", "5V", "PGND", "MOTOR_")):
            high_curr_power.append(net)
        elif MCU_VDD_NET_RE.match(up) or GND_NET_RE.match(up):
            logic_power.append(net)
        elif any(k in up for k in ("SPI", "QSPI", "CLK", "HSE", "OSC", "SWCLK", "SWDIO")):
            high_speed.append(net)
        elif any(k in up for k in ("ADC", "VDDA", "VREF", "AGND", "AIN", "VSENSE", "ISENSE")):
            analog_nets.append(net)

    # Also include high-speed / analog nets declared in MCU config (keep NetClasses mutually exclusive)
    claimed = set(high_curr_power) | set(logic_power) | set(high_speed) | set(analog_nets)
    if mcu:
        for assign in mcu.pins.values():
            net = assign.expected_net
            if net not in all_nets or net in claimed:
                continue
            if assign.bus_type in ("SPI", "CLOCK"):
                high_speed.append(net)
                claimed.add(net)
            elif assign.bus_type == "ADC":
                analog_nets.append(net)
                claimed.add(net)

    net_classes: list[NetClassRule] = []
    if high_curr_power:
        net_classes.append(
            NetClassRule(
                name="PB_POWER_HIGH_CURRENT",
                nets=sorted(set(high_curr_power)),
                track_width_mil=30.0,
                clearance_mil=10.0,
                color={"r": 220, "g": 38, "b": 38, "alpha": 1},
                rationale="大电流输入/电机/5V+ 电源与功率地，需更宽线宽与更大安全间距。",
            )
        )
    if logic_power:
        net_classes.append(
            NetClassRule(
                name="PB_POWER_LOGIC",
                nets=sorted(set(logic_power)),
                track_width_mil=15.0,
                clearance_mil=8.0,
                color={"r": 234, "g": 88, "b": 12, "alpha": 1},
                rationale="MCU 3.3V 逻辑电源与参考地，降低电源阻抗与压降。",
            )
        )
    if high_speed:
        net_classes.append(
            NetClassRule(
                name="PB_HIGH_SPEED_CLK",
                nets=sorted(set(high_speed)),
                track_width_mil=8.0,
                clearance_mil=8.0,
                color={"r": 37, "g": 99, "b": 235, "alpha": 1},
                rationale="晶振/SPI/调试时钟等高频敏感信号，保持 3W 间距约束。",
            )
        )
    if analog_nets:
        net_classes.append(
            NetClassRule(
                name="PB_ANALOG_SENSE",
                nets=sorted(set(analog_nets)),
                track_width_mil=10.0,
                clearance_mil=10.0,
                color={"r": 22, "g": 163, "b": 74, "alpha": 1},
                rationale="ADC/采样与模拟基准网络，远离开关电源与高频数字线。",
            )
        )

    diff_pairs: list[DiffPairRule] = []
    upper_map = {n.upper(): n for n in all_nets}

    def _find_pair(pos_keys: tuple[str, ...], neg_keys: tuple[str, ...]) -> tuple[str, str] | None:
        p_net = next((upper_map[k] for k in pos_keys if k in upper_map), None)
        n_net = next((upper_map[k] for k in neg_keys if k in upper_map), None)
        if p_net and n_net:
            return p_net, n_net
        # Fuzzy suffix match
        for up, orig in upper_map.items():
            if any(up.endswith(k) for k in pos_keys):
                for nk in neg_keys:
                    cand = up[: -len(next(k for k in pos_keys if up.endswith(k)))] + nk
                    if cand in upper_map:
                        return orig, upper_map[cand]
        return None

    if usb := _find_pair(("USB_DP", "USB_D+", "USB_P", "D+"), ("USB_DM", "USB_D-", "USB_N", "D-")):
        diff_pairs.append(
            DiffPairRule(
                name="PB_USB_DIFF90",
                positive_net=usb[0],
                negative_net=usb[1],
                target_impedance_ohm=90,
                trace_width_mil=6.5,
                gap_mil=6.0,
                rationale="USB Full-Speed/High-Speed 差分对，需 90 Ohm 差分阻抗与等长控制。",
            )
        )
    if can := _find_pair(("CANH", "CAN_H", "CAN1_H", "FDCAN_H"), ("CANL", "CAN_L", "CAN1_L", "FDCAN_L")):
        diff_pairs.append(
            DiffPairRule(
                name="PB_CAN_DIFF120",
                positive_net=can[0],
                negative_net=can[1],
                target_impedance_ohm=120,
                trace_width_mil=8.0,
                gap_mil=8.0,
                rationale="CAN 总线差分对，建议按 120 Ohm 差分阻抗紧耦合走线。",
            )
        )

    return PcbRulePlan(net_classes=net_classes, diff_pairs=diff_pairs)


def run_audit(
    project: Eprj3Project,
    mcu: McuConfig | None = None,
    rule_packs: list[Any] | None = None,
) -> AuditReport:
    mcu_comp = find_primary_mcu(project, mcu)
    findings: list[AuditFinding] = []
    sync_actions: list[SyncAction] = []

    comp_by_des = {c.designator: c for c in project.components if c.designator}

    # Build lookup of MCU schematic pins by normalized pin name
    sch_pin_map = {}
    if mcu_comp:
        for p in mcu_comp.pins:
            norm = normalize_mcu_pin_name(p.pin_name)
            sch_pin_map[norm] = p

    # ------------------------------------------------------------------
    # Suite 1: MCU firmware (.ioc / .syscfg) <-> Schematic Pin Co-Audit
    # ------------------------------------------------------------------
    matched_pins = 0
    if mcu and mcu_comp:
        net_to_mcu_pins: dict[str, list[str]] = {}
        for pin_name, assign in mcu.pins.items():
            sp = sch_pin_map.get(pin_name)
            if sp is None:
                findings.append(
                    AuditFinding(
                        rule_id="PIN_NOT_IN_SYMBOL",
                        severity="MEDIUM",
                        category="PIN_SYNC",
                        title=f"原理图符号未找到固件配置引脚 {pin_name}",
                        detail=f"固件 {mcu.part_name} 配置了 {pin_name} ({assign.expected_net})，但原理图 {mcu_comp.designator} 符号中未找到该引脚。",
                        suggestion=f"核对 {mcu_comp.designator} 选用的芯片封装（当前固件封装：{mcu.package or '未知'}）是否与原理图符号一致。",
                        component=mcu_comp.designator,
                        pin=pin_name,
                        expected_net=assign.expected_net,
                        x=mcu_comp.x,
                        y=mcu_comp.y,
                        page_path=mcu_comp.page_path,
                    )
                )
                continue

            if not sp.net_name:
                findings.append(
                    AuditFinding(
                        rule_id="PIN_UNCONNECTED",
                        severity="HIGH",
                        category="PIN_SYNC",
                        title=f"固件已启用引脚 {pin_name} 在原理图中悬空",
                        detail=f"固件将 {pin_name} 分配给 {assign.expected_net}（信号 {assign.signal}），但原理图 {mcu_comp.designator}.{sp.pin_number} 未连接任何有效网络。",
                        suggestion=f"在原理图 {mcu_comp.designator} 的 {pin_name} 引脚处引线并添加网络标签 {assign.expected_net}。",
                        component=mcu_comp.designator,
                        pin=pin_name,
                        current_net="<UNCONNECTED>",
                        expected_net=assign.expected_net,
                        x=sp.sheet_x,
                        y=sp.sheet_y,
                        page_path=sp.page_path,
                        wire_id=sp.wire_id,
                    )
                )
                sync_actions.append(
                    SyncAction(
                        action_type="ADD_NET_LABEL",
                        component=mcu_comp.designator,
                        pin=pin_name,
                        old_net="",
                        new_net=assign.expected_net,
                        page_path=sp.page_path,
                        wire_id=sp.wire_id,
                        x=sp.sheet_x,
                        y=sp.sheet_y,
                        reason=f"固件配置 {assign.signal} 未在原理图标注网络",
                    )
                )
                continue

            net_to_mcu_pins.setdefault(sp.net_name, []).append(pin_name)

            if _nets_semantically_equivalent(sp.net_name, assign.expected_net, assign.signal):
                matched_pins += 1
            else:
                findings.append(
                    AuditFinding(
                        rule_id="PIN_NET_MISMATCH",
                        severity="HIGH",
                        category="PIN_SYNC",
                        title=f"软硬引脚漂移：{pin_name} 网络不一致",
                        detail=(
                            f"{mcu_comp.designator} 引脚 {pin_name}（第 {sp.pin_number} 脚）在原理图连到 "
                            f"`{sp.net_name}`，但固件 {mcu.source_format} 配置为 `{assign.expected_net}`（信号 `{assign.signal}`）。"
                        ),
                        suggestion=f"核对软硬件分配；若以固件为准，可将网络标签由 `{sp.net_name}` 同步改为 `{assign.expected_net}`。",
                        component=mcu_comp.designator,
                        pin=pin_name,
                        current_net=sp.net_name,
                        expected_net=assign.expected_net,
                        x=sp.net_attr_x if sp.net_attr_x is not None else sp.sheet_x,
                        y=sp.net_attr_y if sp.net_attr_y is not None else sp.sheet_y,
                        page_path=sp.page_path,
                        wire_id=sp.wire_id,
                        net_attr_id=sp.net_attr_id,
                    )
                )
                if sp.net_attr_id:
                    sync_actions.append(
                        SyncAction(
                            action_type="UPDATE_NET_LABEL",
                            component=mcu_comp.designator,
                            pin=pin_name,
                            old_net=sp.net_name,
                            new_net=assign.expected_net,
                            page_path=sp.page_path,
                            wire_id=sp.wire_id,
                            net_attr_id=sp.net_attr_id,
                            x=sp.net_attr_x if sp.net_attr_x is not None else sp.sheet_x,
                            y=sp.net_attr_y if sp.net_attr_y is not None else sp.sheet_y,
                            reason=f"同步固件 {mcu.part_name} {pin_name} 分配 ({assign.signal})",
                        )
                    )

        # Duplicate non-power net tied to multiple MCU signal pins
        for net, plist in net_to_mcu_pins.items():
            if len(plist) > 1 and net.upper() not in POWER_NETS:
                sp0 = sch_pin_map[plist[0]]
                findings.append(
                    AuditFinding(
                        rule_id="PIN_DUPLICATE_NET",
                        severity="HIGH",
                        category="PIN_SYNC",
                        title=f"多个 MCU 信号脚误连同一网络 `{net}`",
                        detail=f"{mcu_comp.designator} 的引脚 {', '.join(plist)} 同时连接到了非电源网络 `{net}`，疑似复制网络标签遗漏修改导致短路。",
                        suggestion=f"检查 {', '.join(plist)} 对应外设信号并拆分网络标签。",
                        component=mcu_comp.designator,
                        pin=",".join(plist),
                        current_net=net,
                        x=sp0.sheet_x,
                        y=sp0.sheet_y,
                        page_path=sp0.page_path,
                    )
                )

    # ------------------------------------------------------------------
    # Suite 2: Schematic <-> PCB (.epcb2 PAD_NET) Drift Audit
    # ------------------------------------------------------------------
    if project.pcb and mcu_comp:
        pcb_mcu_pads = {
            pn.pad_num: pn.net_name
            for pn in project.pcb.pad_nets
            if pn.designator == mcu_comp.designator
        }
        pcb_meta = project.pcb.components.get(mcu_comp.designator, {})
        for sp in mcu_comp.pins:
            if not sp.pin_number or sp.pin_number not in pcb_mcu_pads:
                continue
            pcb_net = pcb_mcu_pads[sp.pin_number]
            if sp.net_name and pcb_net and sp.net_name != pcb_net:
                findings.append(
                    AuditFinding(
                        rule_id="SCH_PCB_PAD_DRIFT",
                        severity="HIGH",
                        category="SCH_PCB",
                        title=f"原理图与 PCB 焊盘网络不同步：{mcu_comp.designator}.{sp.pin_number} ({sp.pin_name})",
                        detail=(
                            f"原理图 {mcu_comp.designator}.{sp.pin_number}（{sp.pin_name}）当前网络为 `{sp.net_name}`，"
                            f"但 PCB `.epcb2` 中 PAD_NET 仍为 `{pcb_net}`。"
                        ),
                        suggestion="在嘉立创EDA PCB 端执行「更新/转换原理图到 PCB」（`PCB_Document.importChanges()`）同步网表后再重跑 PCB DRC。",
                        component=mcu_comp.designator,
                        pin=sp.pin_name,
                        current_net=pcb_net,
                        expected_net=sp.net_name,
                        canvas="PCB",
                        x=float(pcb_meta.get("x", 0.0)),
                        y=float(pcb_meta.get("y", 0.0)),
                        page_path=project.pcb.pcb_path,
                    )
                )

    # ------------------------------------------------------------------
    # Suite 3: 8 Deterministic MCU Hardware Health Checks
    # ------------------------------------------------------------------
    if mcu_comp:
        # Helper: components attached to a given net (preserve un-annotated duplicate designators like R?)
        def comps_on_net(net: str) -> list[SchComponent]:
            return [
                c
                for c in project.components
                if not c.is_net_flag and any(p.net_name == net for p in c.pins)
            ]

        # 3.1 BOOT0 / NRST strap check
        for special_pin, kind in (("BOOT0", "pulldown"), ("NRST", "reset")):
            sp = sch_pin_map.get(special_pin)
            if not sp:
                continue
            if not sp.net_name:
                findings.append(
                    AuditFinding(
                        rule_id=f"HW_{special_pin}_FLOATING",
                        severity="HIGH",
                        category="HARDWARE_CHECK",
                        title=f"{mcu_comp.designator} 的 {special_pin} 引脚悬空",
                        detail=f"{special_pin} 引脚未接入网络，上电可能进入异常启动模式或随机复位。",
                        suggestion=(
                            "为 BOOT0 增加 10kΩ 下拉电阻到 GND（如需 ISP 下载可配拨码/按键上拉）。"
                            if kind == "pulldown"
                            else "为 NRST 增加 100nF 对地滤波电容及 10kΩ 上拉（按芯片手册确认内部上拉）。"
                        ),
                        component=mcu_comp.designator,
                        pin=special_pin,
                        x=sp.sheet_x,
                        y=sp.sheet_y,
                        page_path=sp.page_path,
                    )
                )
            elif kind == "pulldown":
                attached = comps_on_net(sp.net_name)
                has_res = any(c.designator.upper().startswith("R") for c in attached)
                if MCU_VDD_NET_RE.match(sp.net_name.upper()) or (not has_res and not GND_NET_RE.match(sp.net_name.upper())):
                    findings.append(
                        AuditFinding(
                            rule_id="HW_BOOT0_STRAP",
                            severity="MEDIUM",
                            category="HARDWARE_CHECK",
                            title=f"{mcu_comp.designator} BOOT0 缺少明确下拉电阻约束",
                            detail=f"BOOT0 当前连接到 `{sp.net_name}`，未检测到下拉电阻（R*）。",
                            suggestion="建议经 10kΩ 下拉电阻接 GND，避免悬空或直连 3V3 导致无法从 Flash 正常启动。",
                            component=mcu_comp.designator,
                            pin="BOOT0",
                            current_net=sp.net_name,
                            x=sp.sheet_x,
                            y=sp.sheet_y,
                            page_path=sp.page_path,
                        )
                    )

        # 3.2 SWD Debug pin reuse conflict
        swd_pins = ("PA13", "PA14") if "STM32" in (mcu.part_name.upper() if mcu else mcu_comp.device_name.upper()) else ("PA19", "PA20")
        if mcu:
            for swp in swd_pins:
                assign = mcu.pins.get(swp)
                if assign and assign.bus_type != "SWD":
                    sp = sch_pin_map.get(swp)
                    findings.append(
                        AuditFinding(
                            rule_id="HW_SWD_CONFLICT",
                            severity="MEDIUM",
                            category="HARDWARE_CHECK",
                            title=f"调试接口引脚 {swp} 被复用为 {assign.expected_net}",
                            detail=f"默认 SWD 烧录引脚 {swp} 在固件中被分配给 `{assign.expected_net}`（{assign.bus_type}），可能导致后续无法在线烧录调试。",
                            suggestion="除非确需关闭 SWD 复用，否则建议避开默认 SWDIO/SWCLK 引脚并保留 4-pin SWD 调试排针。",
                            component=mcu_comp.designator,
                            pin=swp,
                            current_net=sp.net_name if sp else "",
                            expected_net=assign.expected_net,
                            x=sp.sheet_x if sp else mcu_comp.x,
                            y=sp.sheet_y if sp else mcu_comp.y,
                            page_path=mcu_comp.page_path,
                        )
                    )

        # 3.3 Decoupling capacitor coverage check for VDD / VDDA pins
        vdd_pins = [p for p in mcu_comp.pins if re.match(r"^VDD", p.pin_name.upper())]
        decouple_caps = []
        for c in project.components:
            if not c.designator.upper().startswith("C"):
                continue
            pin_nets = {p.net_name.upper() for p in c.pins if p.net_name}
            has_vdd = any(MCU_VDD_NET_RE.match(n) for n in pin_nets)
            has_gnd = any(GND_NET_RE.match(n) for n in pin_nets)
            if has_vdd and has_gnd:
                decouple_caps.append(c)
        if vdd_pins and len(decouple_caps) < max(1, len(vdd_pins)):
            findings.append(
                AuditFinding(
                    rule_id="HW_DECOUPLING_INSUFFICIENT",
                    severity="MEDIUM",
                    category="HARDWARE_CHECK",
                    title=f"MCU 电源去耦电容数量偏少（检测到 {len(decouple_caps)} 颗 / {len(vdd_pins)} 个 VDD 引脚）",
                    detail=f"{mcu_comp.designator} 有 {len(vdd_pins)} 个 VDD/VDDA 电源引脚，当前仅识别到 {len(decouple_caps)} 颗 3.3V-GND 去耦电容。",
                    suggestion="建议每组 VDD/VSS 就近放置 1 颗 100nF (0402/0603) 陶瓷去耦电容，VDDA 单独加 100nF + 1uF 滤波。",
                    component=mcu_comp.designator,
                    x=mcu_comp.x,
                    y=mcu_comp.y,
                    page_path=mcu_comp.page_path,
                )
            )

        # 3.4 I2C pull-up check
        i2c_nets = [
            p.net_name
            for p in mcu_comp.pins
            if p.net_name and ("I2C" in p.net_name.upper() or p.net_name.upper().endswith(("_SCL", "_SDA")))
        ]
        for inet in sorted(set(i2c_nets)):
            has_pullup = False
            for c in comps_on_net(inet):
                if not c.designator.upper().startswith("R"):
                    continue
                other_nets = {p.net_name.upper() for p in c.pins if p.net_name and p.net_name != inet}
                if any(MCU_VDD_NET_RE.match(n) or n in ("5V", "+5V", "VCC") for n in other_nets):
                    has_pullup = True
                    break
            if not has_pullup:
                sp_ref = next((p for p in mcu_comp.pins if p.net_name == inet), None)
                findings.append(
                    AuditFinding(
                        rule_id="HW_I2C_NO_PULLUP",
                        severity="HIGH",
                        category="HARDWARE_CHECK",
                        title=f"I2C 总线 `{inet}` 缺少外部上拉电阻",
                        detail=f"在 `{inet}` 网络上未检测到连接到 3V3/VDD 的上拉电阻（R*），开漏总线将无法拉高通信。",
                        suggestion=f"在 `{inet}` 与 3V3 之间增加 4.7kΩ（或 2.2kΩ 高速）上拉电阻。",
                        component=mcu_comp.designator,
                        pin=sp_ref.pin_name if sp_ref else "",
                        current_net=inet,
                        x=sp_ref.sheet_x if sp_ref else mcu_comp.x,
                        y=sp_ref.sheet_y if sp_ref else mcu_comp.y,
                        page_path=mcu_comp.page_path,
                    )
                )

        # 3.5 USB ESD / protection check
        usb_nets = [
            p.net_name
            for p in mcu_comp.pins
            if p.net_name and any(k in p.net_name.upper() for k in ("USB_DP", "USB_DM", "USB_D+", "USB_D-"))
        ]
        if usb_nets:
            has_esd = False
            for unet in usb_nets:
                for c in comps_on_net(unet):
                    blob = f"{c.designator} {c.device_name} {c.value}".upper()
                    if any(k in blob for k in ("USBLC6", "ESD", "TVS", "SR05", "SRV05", "PRTR5V")):
                        has_esd = True
                        break
            if not has_esd:
                sp_ref = next((p for p in mcu_comp.pins if p.net_name in usb_nets), None)
                findings.append(
                    AuditFinding(
                        rule_id="HW_USB_NO_ESD",
                        severity="MEDIUM",
                        category="HARDWARE_CHECK",
                        title="USB 差分线缺少 ESD 静电保护器件",
                        detail=f"检测到 USB 信号网络 {', '.join(sorted(set(usb_nets)))}，未发现 USBLC6/SRV05 等 TVS/ESD 保护芯片。",
                        suggestion="建议在 USB 接口靠近座子处增加低结电容 ESD 保护器件（如 USBLC6-2SC6）并按 90Ω 差分走线。",
                        component=mcu_comp.designator,
                        pin=sp_ref.pin_name if sp_ref else "",
                        current_net=",".join(sorted(set(usb_nets))),
                        x=sp_ref.sheet_x if sp_ref else mcu_comp.x,
                        y=sp_ref.sheet_y if sp_ref else mcu_comp.y,
                        page_path=mcu_comp.page_path,
                    )
                )

        # 3.6 CAN transceiver / 120R check
        can_mcu_nets = [
            p.net_name
            for p in mcu_comp.pins
            if p.net_name and any(k in p.net_name.upper() for k in ("CAN_TX", "CAN_RX", "FDCAN", "MCAN"))
        ]
        if can_mcu_nets:
            all_blob = " ".join(
                f"{c.device_name} {c.value} {c.manufacturer_part}".upper() for c in project.components
            )
            has_can_phy = any(
                k in all_blob for k in ("TJA105", "SN65HVD", "SIT105", "TCAN", "MCP2551", "VP230", "CAN_PHY")
            )
            if not has_can_phy:
                sp_ref = next((p for p in mcu_comp.pins if p.net_name in can_mcu_nets), None)
                findings.append(
                    AuditFinding(
                        rule_id="HW_CAN_NO_TRANSCEIVER",
                        severity="MEDIUM",
                        category="HARDWARE_CHECK",
                        title="检测到 CAN 逻辑信号但未识别到 CAN 收发器",
                        detail=f"MCU 使用了 CAN 信号 {', '.join(sorted(set(can_mcu_nets)))}，但原理图未识别到 TJA1050/SN65HVD230/SIT1051 等收发器芯片。",
                        suggestion="确认是否通过外接模块接入；若为板载 CAN 接口，需补全 CAN 收发器及 120Ω 终端电阻。",
                        component=mcu_comp.designator,
                        pin=sp_ref.pin_name if sp_ref else "",
                        x=sp_ref.sheet_x if sp_ref else mcu_comp.x,
                        y=sp_ref.sheet_y if sp_ref else mcu_comp.y,
                        page_path=mcu_comp.page_path,
                    )
                )

        # 3.7 Cross-voltage hazard check (5V/12V/24V directly on 3.3V MCU signal pin)
        if not mcu or mcu.vdd_nominal_v <= 3.6:
            for sp in mcu_comp.pins:
                if not sp.net_name:
                    continue
                if re.match(r"^(VDD|VSS|GND|VBAT)", sp.pin_name.upper()):
                    continue
                if HIGH_VOLTAGE_NET_RE.match(sp.net_name.strip()):
                    findings.append(
                        AuditFinding(
                            rule_id="HW_CROSS_VOLTAGE_HAZARD",
                            severity="HIGH",
                            category="HARDWARE_CHECK",
                            title=f"高压电源网络 `{sp.net_name}` 直连 3.3V MCU 引脚 {sp.pin_name}",
                            detail=f"{mcu_comp.designator} 信号引脚 {sp.pin_name} 直接连接到疑似高压网络 `{sp.net_name}`，存在烧毁 IO / ADC 风险。",
                            suggestion="请加入电阻分压、电平转换或光耦隔离，严禁将 5V+/12V/24V 电源直接接入 3.3V ADC 或非耐压 IO。",
                            component=mcu_comp.designator,
                            pin=sp.pin_name,
                            current_net=sp.net_name,
                            x=sp.sheet_x,
                            y=sp.sheet_y,
                            page_path=sp.page_path,
                        )
                    )

    # 3.8 BOM / LCSC SMT readiness check
    for c in project.components:
        if c.is_net_flag or not c.designator:
            continue
        missing = []
        if not c.footprint_name:
            missing.append("Footprint")
        if not c.supplier_part and not c.manufacturer_part:
            missing.append("Supplier/Manufacturer Part")
        if missing:
            findings.append(
                AuditFinding(
                    rule_id="BOM_MISSING_ATTR",
                    severity="LOW",
                    category="BOM",
                    title=f"器件 {c.designator} 缺少制造属性（{', '.join(missing)}）",
                    detail=f"器件 {c.designator} ({c.device_name or c.value}) 缺少 {', '.join(missing)}，可能影响立创 SMT 贴片自动匹配。",
                    suggestion="在嘉立创EDA器件属性中补齐封装名与立创商城编号（Supplier Part，如 Cxxxx）。",
                    component=c.designator,
                    x=c.x,
                    y=c.y,
                    page_path=c.page_path,
                )
            )

    # Suite 4: Dynamic Compiled Datasheet Rule Packs (Direction D)
    if rule_packs:
        from pinbridge.datasheet_compiler import evaluate_rule_pack

        for pack in rule_packs:
            findings.extend(evaluate_rule_pack(project, pack))

    pcb_rules = _derive_pcb_rules(project, mcu)
    sev_counts = {
        "HIGH": sum(1 for f in findings if f.severity == "HIGH"),
        "MEDIUM": sum(1 for f in findings if f.severity == "MEDIUM"),
        "LOW": sum(1 for f in findings if f.severity == "LOW"),
    }
    stats = {
        "total_components": sum(1 for c in project.components if not c.is_net_flag),
        "total_nets": len(project.all_nets),
        "mcu_configured_pins": len(mcu.pins) if mcu else 0,
        "mcu_matched_pins": matched_pins,
        "findings_total": len(findings),
        "severity": sev_counts,
        "sync_actions_count": len(sync_actions),
        "derived_net_classes": len(pcb_rules.net_classes),
        "derived_diff_pairs": len(pcb_rules.diff_pairs),
    }

    return AuditReport(
        project_name=project.project_name,
        project_dir=project.root_dir,
        mcu_designator=mcu_comp.designator if mcu_comp else "",
        mcu_part=mcu.part_name if mcu else (mcu_comp.device_name if mcu_comp else ""),
        mcu_source=mcu.source_path if mcu else "",
        findings=findings,
        sync_actions=sync_actions,
        pcb_rules=pcb_rules,
        stats=stats,
    )
