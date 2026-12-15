"""Direction B: LCSC SMT Basic Library Auto-Heal Schematic Engine.

Transforms PinBridge hardware findings (missing I2C pull-ups, floating BOOT0/NRST,
insufficient VDD decoupling capacitors, missing USB ESD protector) into a deterministic
Auto-Heal plan using verified JLCPCB SMT Basic Library C-codes, and generates live
EasyEDA Pro v4.1.128 JS that places real LCSC parts, wires every pin cleanly, runs
SCH_Drc, saves, and exports visual proof.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from pinbridge.audit_engine import GND_NET_RE, MCU_VDD_NET_RE, find_primary_mcu
from pinbridge.models import AuditReport, Eprj3Project


@dataclass(frozen=True)
class LcscHealPartSpec:
    lcsc_id: str
    part_name: str
    value: str
    footprint: str
    jlcpcb_class: str  # "Basic Part" | "Extended Part"
    feeder_fee_cny: float  # 0 for Basic Part, 20 for Extended Part


# All C-codes verified live against EasyEDA Pro v4.1.128 LIB_Device.getByLcscIds()
LCSC_HEAL_CATALOG: dict[str, LcscHealPartSpec] = {
    "R_4K7_0603": LcscHealPartSpec(
        lcsc_id="C23162",
        part_name="0603WAF4701T5E",
        value="4.7kΩ",
        footprint="0603",
        jlcpcb_class="Basic Part",
        feeder_fee_cny=0.0,
    ),
    "R_10K_0603": LcscHealPartSpec(
        lcsc_id="C25804",
        part_name="0603WAF1002T5E",
        value="10kΩ",
        footprint="0603",
        jlcpcb_class="Basic Part",
        feeder_fee_cny=0.0,
    ),
    "C_100N_0603": LcscHealPartSpec(
        lcsc_id="C14663",
        part_name="CC0603KRX7R9BB104",
        value="100nF",
        footprint="0603",
        jlcpcb_class="Basic Part",
        feeder_fee_cny=0.0,
    ),
    "ESD_USBLC6": LcscHealPartSpec(
        lcsc_id="C7519",
        part_name="USBLC6-2SC6",
        value="USBLC6-2SC6",
        footprint="SOT-23-6",
        jlcpcb_class="Extended Part",
        feeder_fee_cny=20.0,
    ),
}


@dataclass
class AutoHealAction:
    action_id: str
    finding_rule_id: str
    description: str
    designator: str
    lcsc_id: str
    part_name: str
    value: str
    footprint: str
    jlcpcb_class: str
    x: float
    y: float
    rotation: int
    pin_nets: dict[str, str]  # pin_number (or "1"/"2") -> target net name
    mcu_stub_pin: dict[str, Any] | None = None  # optional stub wire to attach on floating MCU pin

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AutoHealPlan:
    project_name: str
    actions: list[AutoHealAction] = field(default_factory=list)
    unique_lcsc_ids: list[str] = field(default_factory=list)
    basic_part_count: int = 0
    extended_part_count: int = 0
    basic_part_ratio_pct: float = 0.0
    estimated_smt_fee_saved_cny: float = 0.0
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_name": self.project_name,
            "action_count": len(self.actions),
            "unique_lcsc_ids": self.unique_lcsc_ids,
            "basic_part_count": self.basic_part_count,
            "extended_part_count": self.extended_part_count,
            "basic_part_ratio_pct": round(self.basic_part_ratio_pct, 1),
            "estimated_smt_fee_saved_cny": round(self.estimated_smt_fee_saved_cny, 2),
            "summary": self.summary,
            "actions": [a.to_dict() for a in self.actions],
        }


def _find_open_placement_origin(project: Eprj3Project) -> tuple[float, float]:
    """Find a collision-free schematic column to the right of existing components."""
    real_comps = [c for c in project.components if not c.is_net_flag]
    if not real_comps:
        return (760.0, 620.0)
    max_x = max(
        max([c.x] + [p.sheet_x for p in c.pins]) for c in real_comps
    )
    ys = [c.y for c in real_comps]
    top_y = max(ys) + 120.0
    # Snap to 10-unit grid with generous room for 2 columns (col0 + 210 = col1 <= 1020)
    ox = min(780.0, round((max_x + 150.0) / 10.0) * 10.0)
    oy = min(640.0, round(top_y / 10.0) * 10.0)
    return (ox, oy)


def _next_designator_counters(project: Eprj3Project) -> dict[str, int]:
    max_num: dict[str, int] = {"R": 0, "C": 0, "D": 0, "U": 0}
    for c in project.components:
        m = re.match(r"^([A-Z]+)(\d+)$", (c.designator or "").strip().upper())
        if m:
            pref, num = m.group(1), int(m.group(2))
            max_num[pref] = max(max_num.get(pref, 0), num)
    return max_num


def _pick_vdd_gnd_nets(project: Eprj3Project) -> tuple[str, str]:
    vdd = next((n for n in project.all_nets if MCU_VDD_NET_RE.match(n.upper())), "3V3")
    gnd = next((n for n in project.all_nets if GND_NET_RE.match(n.upper())), "GND")
    return vdd, gnd


def build_auto_heal_plan(project: Eprj3Project, report: AuditReport) -> AutoHealPlan:
    """Synthesize a deterministic, collision-free LCSC Basic-Library Auto-Heal plan."""
    ox, oy = _find_open_placement_origin(project)
    vdd_net, gnd_net = _pick_vdd_gnd_nets(project)
    mcu_comp = find_primary_mcu(project, None)
    des_counters = _next_designator_counters(project)

    def _alloc_des(prefix: str) -> str:
        des_counters[prefix] = des_counters.get(prefix, 0) + 1
        return f"{prefix}{des_counters[prefix]}"

    actions: list[AutoHealAction] = []
    slot_idx = 0

    def _next_xy(is_wide_ic: bool = False) -> tuple[float, float]:
        nonlocal slot_idx
        if is_wide_ic:
            # Place wide multi-pin ESD IC in column 1 with generous horizontal & vertical clearance
            return (round(ox + 210.0, 1), round(oy - 130.0, 1))
        col = slot_idx // 5
        row = slot_idx % 5
        slot_idx += 1
        return (round(ox + col * 210.0, 1), round(oy - row * 72.0, 1))

    # 1. Missing I2C pull-up resistors -> C23162 (4.7k 0603 Basic Part)
    handled_i2c: set[str] = set()
    for f in report.findings:
        if f.rule_id != "HW_I2C_NO_PULLUP" and "PULLUP_I2C" not in f.rule_id:
            continue
        inet = f.current_net
        if not inet or inet in handled_i2c:
            continue
        handled_i2c.add(inet)
        spec = LCSC_HEAL_CATALOG["R_4K7_0603"]
        px, py = _next_xy()
        actions.append(
            AutoHealAction(
                action_id=f"HEAL_I2C_PU_{inet}",
                finding_rule_id=f.rule_id,
                description=f"为 I2C 总线 `{inet}` 补画 4.7kΩ 上拉电阻至 `{vdd_net}`（立创基础库 {spec.lcsc_id}）",
                designator=_alloc_des("R"),
                lcsc_id=spec.lcsc_id,
                part_name=spec.part_name,
                value=spec.value,
                footprint=spec.footprint,
                jlcpcb_class=spec.jlcpcb_class,
                x=px,
                y=py,
                rotation=0,
                pin_nets={"1": vdd_net, "2": inet},
            )
        )

    # 2. Floating BOOT0 -> stub wire on MCU BOOT0 pin + C25804 (10k 0603 Basic Part) to GND
    boot_handled = False
    for f in report.findings:
        if f.rule_id not in ("HW_BOOT0_FLOATING", "HW_BOOT0_STRAP") and "STRAP_BOOT0" not in f.rule_id:
            continue
        if boot_handled:
            continue
        boot_handled = True
        spec = LCSC_HEAL_CATALOG["R_10K_0603"]
        px, py = _next_xy()
        stub = None
        if f.rule_id == "HW_BOOT0_FLOATING" and f.x is not None and f.y is not None:
            dx = 30.0 if (not mcu_comp or f.x >= mcu_comp.x) else -30.0
            stub = {"x1": f.x, "y1": f.y, "x2": round(f.x + dx, 1), "y2": f.y, "net": "BOOT0"}
        actions.append(
            AutoHealAction(
                action_id="HEAL_BOOT0_PULLDOWN",
                finding_rule_id=f.rule_id,
                description=f"为 BOOT0 引脚补画 10kΩ 下拉电阻至 `{gnd_net}`（立创基础库 {spec.lcsc_id}）",
                designator=_alloc_des("R"),
                lcsc_id=spec.lcsc_id,
                part_name=spec.part_name,
                value=spec.value,
                footprint=spec.footprint,
                jlcpcb_class=spec.jlcpcb_class,
                x=px,
                y=py,
                rotation=0,
                pin_nets={"1": "BOOT0", "2": gnd_net},
                mcu_stub_pin=stub,
            )
        )

    # 3. Floating NRST -> stub + 10k pull-up + 100nF filter cap (both Basic Parts!)
    nrst_handled = False
    for f in report.findings:
        if f.rule_id != "HW_NRST_FLOATING" and "STRAP_NRST" not in f.rule_id:
            continue
        if nrst_handled:
            continue
        nrst_handled = True
        r_spec = LCSC_HEAL_CATALOG["R_10K_0603"]
        c_spec = LCSC_HEAL_CATALOG["C_100N_0603"]
        stub = None
        if f.x is not None and f.y is not None:
            dx = 30.0 if (not mcu_comp or f.x >= mcu_comp.x) else -30.0
            stub = {"x1": f.x, "y1": f.y, "x2": round(f.x + dx, 1), "y2": f.y, "net": "NRST"}
        rx, ry = _next_xy()
        actions.append(
            AutoHealAction(
                action_id="HEAL_NRST_PULLUP",
                finding_rule_id=f.rule_id,
                description=f"为 NRST 引脚补画 10kΩ 上拉电阻至 `{vdd_net}`（立创基础库 {r_spec.lcsc_id}）",
                designator=_alloc_des("R"),
                lcsc_id=r_spec.lcsc_id,
                part_name=r_spec.part_name,
                value=r_spec.value,
                footprint=r_spec.footprint,
                jlcpcb_class=r_spec.jlcpcb_class,
                x=rx,
                y=ry,
                rotation=0,
                pin_nets={"1": vdd_net, "2": "NRST"},
                mcu_stub_pin=stub,
            )
        )
        cx, cy = _next_xy()
        actions.append(
            AutoHealAction(
                action_id="HEAL_NRST_CAP",
                finding_rule_id=f.rule_id,
                description=f"为 NRST 复位网络补画 100nF 滤波电容至 `{gnd_net}`（立创基础库 {c_spec.lcsc_id}）",
                designator=_alloc_des("C"),
                lcsc_id=c_spec.lcsc_id,
                part_name=c_spec.part_name,
                value=c_spec.value,
                footprint=c_spec.footprint,
                jlcpcb_class=c_spec.jlcpcb_class,
                x=cx,
                y=cy,
                rotation=0,
                pin_nets={"1": "NRST", "2": gnd_net},
            )
        )

    # 4. Insufficient VDD decoupling caps -> exact deficit count of C14663 (100nF 0603 Basic Part)
    decouple_handled = False
    for f in report.findings:
        if f.rule_id != "HW_DECOUPLING_INSUFFICIENT":
            continue
        if decouple_handled:
            continue
        decouple_handled = True
        deficit = 1
        m = re.search(r"检测到\s*(\d+)\s*颗\s*/\s*(\d+)\s*个", f.title)
        if m:
            deficit = max(1, int(m.group(2)) - int(m.group(1)))
        c_spec = LCSC_HEAL_CATALOG["C_100N_0603"]
        for i in range(deficit):
            cx, cy = _next_xy()
            actions.append(
                AutoHealAction(
                    action_id=f"HEAL_DECOUPLE_CAP_{i + 1}",
                    finding_rule_id=f.rule_id,
                    description=f"补画第 {i + 1}/{deficit} 颗 VDD 去耦电容 100nF（`{vdd_net}`-`{gnd_net}`，立创基础库 {c_spec.lcsc_id}）",
                    designator=_alloc_des("C"),
                    lcsc_id=c_spec.lcsc_id,
                    part_name=c_spec.part_name,
                    value=c_spec.value,
                    footprint=c_spec.footprint,
                    jlcpcb_class=c_spec.jlcpcb_class,
                    x=cx,
                    y=cy,
                    rotation=0,
                    pin_nets={"1": vdd_net, "2": gnd_net},
                )
            )

    # 5. Missing USB ESD protector -> C7519 (USBLC6-2SC6 SOT-23-6)
    esd_handled = False
    for f in report.findings:
        if f.rule_id != "HW_USB_NO_ESD":
            continue
        if esd_handled:
            continue
        esd_handled = True
        spec = LCSC_HEAL_CATALOG["ESD_USBLC6"]
        nets_in_proj = {n.upper(): n for n in project.all_nets}
        usb_dp = next((nets_in_proj[k] for k in ("USB_DP", "USB_D+", "USB_P") if k in nets_in_proj), "USB_DP")
        usb_dm = next((nets_in_proj[k] for k in ("USB_DM", "USB_D-", "USB_N") if k in nets_in_proj), "USB_DM")
        vbus = next((nets_in_proj[k] for k in ("VBUS", "VBUS_5V", "5V", "+5V") if k in nets_in_proj), vdd_net)
        ex, ey = _next_xy(is_wide_ic=True)
        actions.append(
            AutoHealAction(
                action_id="HEAL_USB_ESD",
                finding_rule_id=f.rule_id,
                description=f"为 `{usb_dp}`/`{usb_dm}` 补画 USBLC6-2SC6 静电保护芯片（立创料号 {spec.lcsc_id}）",
                designator=_alloc_des("D"),
                lcsc_id=spec.lcsc_id,
                part_name=spec.part_name,
                value=spec.value,
                footprint=spec.footprint,
                jlcpcb_class=spec.jlcpcb_class,
                x=ex,
                y=ey,
                rotation=0,
                pin_nets={
                    "1": usb_dm,
                    "2": gnd_net,
                    "3": usb_dp,
                    "4": usb_dp,
                    "5": vbus,
                    "6": usb_dm,
                },
            )
        )

    # Cost / SMT Basic Part accounting by unique BOM line items
    unique_by_cid: dict[str, str] = {}
    for a in actions:
        unique_by_cid[a.lcsc_id] = a.jlcpcb_class
    basic_cnt = sum(1 for v in unique_by_cid.values() if v == "Basic Part")
    ext_cnt = sum(1 for v in unique_by_cid.values() if v != "Basic Part")
    total_unique = len(unique_by_cid)
    ratio = (basic_cnt / total_unique * 100.0) if total_unique else 100.0
    # Every Basic Part avoids JLCPCB's ¥20 extended-part feeder change fee
    fee_saved = basic_cnt * 20.0
    summary = (
        f"计划自动补画 {len(actions)} 颗缺失外围器件（覆盖 {total_unique} 种料号），"
        f"其中立创 SMT 基础库 {basic_cnt}/{total_unique}（{ratio:.0f}%），预计节省换料费 ¥{fee_saved:.0f}。"
    )
    return AutoHealPlan(
        project_name=project.project_name,
        actions=actions,
        unique_lcsc_ids=sorted(unique_by_cid.keys()),
        basic_part_count=basic_cnt,
        extended_part_count=ext_cnt,
        basic_part_ratio_pct=ratio,
        estimated_smt_fee_saved_cny=fee_saved,
        summary=summary,
    )


def build_auto_heal_js(plan: AutoHealPlan, export_png_path: str = "") -> str:
    """Generate live EasyEDA Pro v4.1.128 JS that places real LCSC parts & wires them cleanly."""
    payload = {
        "actions": [a.to_dict() for a in plan.actions],
        "exportPngPath": export_png_path.replace("\\", "/"),
    }
    return f"""// Auto-generated by PinBridge LCSC Basic-Library Auto-Heal Engine (EasyEDA Pro v4.1.128)
const cfg = {json.dumps(payload, ensure_ascii=False, indent=2)};

async function resolveFirstSchematicPage() {{
  for (let i = 0; i < 20; i++) {{
    await eda.dmt_Project.waitForReady().catch(() => false);
    const schs = (await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => [])) || [];
    for (const s of schs) {{
      if (s && Array.isArray(s.page) && s.page.length > 0) {{
        return {{ schematicName: s.name, pageName: s.page[0].name, pageUuid: s.page[0].uuid }};
      }}
    }}
    await new Promise((r) => setTimeout(r, 400));
  }}
  return null;
}}

async function getSystemLibUuid() {{
  for (let i = 0; i < 10; i++) {{
    try {{
      const u = await eda.lib_LibrariesList.getSystemLibraryUuid();
      if (u) return u;
    }} catch {{}}
    await new Promise((r) => setTimeout(r, 500));
  }}
  return null;
}}

function readPin(p) {{
  const x = typeof p.getState_X === 'function' ? p.getState_X() : Number(p.x ?? 0);
  const y = typeof p.getState_Y === 'function' ? p.getState_Y() : Number(p.y ?? 0);
  const num = String(
    typeof p.getState_PinNumber === 'function'
      ? p.getState_PinNumber()
      : (p.pinNumber ?? p.number ?? '')
  ).trim();
  const name = String(
    typeof p.getState_PinName === 'function'
      ? p.getState_PinName()
      : (p.pinName ?? p.name ?? '')
  ).trim();
  return {{ x, y, num, name }};
}}

const target = await resolveFirstSchematicPage();
if (!target) return {{ ok: false, reason: 'NO_SCHEMATIC_PAGES' }};
const sysUuid = await getSystemLibUuid();
if (!sysUuid) return {{ ok: false, reason: 'SYSTEM_LIBRARY_UNAVAILABLE' }};

const tabId = await eda.dmt_EditorControl.openDocument(target.pageUuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabId);
await eda.dmt_EditorControl.activateDocument(tabId);
await eda.dmt_EditorControl.removeIndicatorMarkers(tabId).catch(() => false);

const deviceCache = {{}};
const placed = [];

for (const act of cfg.actions) {{
  // 1. Optional stub wire on floating MCU pin (e.g. BOOT0 / NRST)
  let stubOk = null;
  if (act.mcu_stub_pin) {{
    const st = act.mcu_stub_pin;
    const sw = await eda.sch_PrimitiveWire.create([st.x1, st.y1, st.x2, st.y2], st.net);
    stubOk = Boolean(sw);
  }}

  // 2. Fetch real LCSC device by verified C-code
  if (!deviceCache[act.lcsc_id]) {{
    const found = await eda.lib_Device.getByLcscIds(act.lcsc_id, sysUuid);
    deviceCache[act.lcsc_id] = Array.isArray(found) ? found[0] : found;
  }}
  const dev = deviceCache[act.lcsc_id];
  if (!dev) {{
    placed.push({{ actionId: act.action_id, lcscId: act.lcsc_id, ok: false, reason: 'LCSC_NOT_FOUND' }});
    continue;
  }}
  const livePartClass = (dev.otherProperty && dev.otherProperty['JLCPCB Part Class']) || act.jlcpcb_class;

  // 3. Place component onto schematic canvas via clean DeviceRef {{ libraryUuid, uuid }} (addIntoBom=true, addIntoPcb=true)
  const devRef = {{ libraryUuid: dev.libraryUuid || sysUuid, uuid: dev.uuid }};
  const comp = await eda.sch_PrimitiveComponent.create(
    devRef,
    act.x,
    act.y,
    undefined,
    act.rotation || 0,
    false,
    true,
    true
  );
  if (!comp) {{
    placed.push({{ actionId: act.action_id, lcscId: act.lcsc_id, ok: false, reason: 'PLACE_FAILED' }});
    continue;
  }}
  const compId = typeof comp.getState_PrimitiveId === 'function' ? comp.getState_PrimitiveId() : comp.primitiveId;
  if (act.designator) {{
    await eda.sch_PrimitiveComponent.modify(compId, {{ designator: act.designator }}).catch(() => false);
  }}
  const designator = act.designator || (typeof comp.getState_Designator === 'function' ? comp.getState_Designator() : '');
  const rawPins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(compId)) || [];

  // 4. Wire every mapped pin orthogonally outward from component center with its net label
  const wiredPins = [];
  for (let idx = 0; idx < rawPins.length; idx++) {{
    const p = readPin(rawPins[idx]);
    const targetNet = act.pin_nets[p.num] || act.pin_nets[String(idx + 1)];
    if (!targetNet) continue;
    const dxRaw = p.x - act.x;
    const dyRaw = p.y - act.y;
    let x2 = p.x;
    let y2 = p.y;
    if (Math.abs(dxRaw) >= Math.abs(dyRaw)) {{
      x2 = p.x + (dxRaw >= 0 ? 25 : -25);
    }} else {{
      y2 = p.y + (dyRaw >= 0 ? 25 : -25);
    }}
    const w = await eda.sch_PrimitiveWire.create([p.x, p.y, x2, y2], targetNet);
    wiredPins.push({{ pinNum: p.num, net: targetNet, ok: Boolean(w) }});
  }}

  placed.push({{
    actionId: act.action_id,
    lcscId: act.lcsc_id,
    designator,
    livePartClass,
    stubOk,
    wiredPins,
    ok: wiredPins.length > 0 && wiredPins.every((w) => w.ok)
  }});
}}

await eda.sch_Document.save();
const projInfo = await eda.dmt_Project.getCurrentProjectInfo();
await eda.sch_SourceDocument.waitForPersistReady({{ projectId: projInfo.uuid, timeoutMs: 30000 }}).catch(() => null);
await eda.sch_Document.waitForAllDocsConsistent();
await new Promise((r) => setTimeout(r, 1000));

const drcDetails = await eda.sch_Drc.check(true, false, true);
const schDrcErrors = Array.isArray(drcDetails)
  ? drcDetails.filter((e) => e && (e.type === 'error' || e.type === 'fatalError'))
  : [];

let exportedPng = null;
if (cfg.exportPngPath) {{
  await eda.dmt_EditorControl.zoomToAllPrimitives(tabId).catch(() => false);
  let img = null;
  for (let i = 0; i < 8; i++) {{
    await new Promise((r) => setTimeout(r, i === 0 ? 1200 : 500));
    const c = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId);
    if (c) {{ img = c; if (c.size > 20000) break; }}
  }}
  if (img) {{
    await eda.sys_FileSystem.saveFileToFileSystem(cfg.exportPngPath, img);
    exportedPng = {{ path: cfg.exportPngPath, bytes: img.size }};
  }}
}}

return {{
  ok: placed.length > 0 && placed.every((p) => p.ok),
  placedCount: placed.length,
  placed,
  schDrcErrorCount: schDrcErrors.length,
  schDrcTotalCount: Array.isArray(drcDetails) ? drcDetails.length : 0,
  exportedPng
}};
"""
