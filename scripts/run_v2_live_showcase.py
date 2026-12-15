"""PinBridge v2 Live Headless Showcase on Real EasyEDA Pro v4.1.128.

Creates a fresh real-LCSC-library project (STM32F103C8T6 C8734 + C14663 + 3x C492401 headers)
inside D:\\JLCProject\\projects\\PinBridge_V2_LiveShowcase and executes ALL FOUR high-novelty
v2 capabilities live headlessly:
  - Pillar D: Compile STM32F103_Peripheral_Design_Note.pdf -> JSON RulePack -> execute DS_* rules
  - Pillar A: PCB Ratnest-Driven Bidirectional Pin-Mux Co-Solver (crossings N -> 0) +
              live SCH remap + PCB importChanges + live getRatlines() verification +
              Before/After PCB screenshots + SVG comparison + pinbridge_pins.h + patched .ioc
  - Pillar B: LCSC SMT Basic-Library Auto-Heal (7 real LCSC parts placed & wired live on SCH) +
              SCH_Drc 0 Error + disk re-audit proving ALL 4 hardware flaw classes drop to 0
  - Pillar C: JLCPCB JLC04161H-7628 stackup impedance + full PCB_Drc physical Track/DiffPair
              rule config writeback + Equal-Length Net Group + NetRules binding + readback + DFM
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pinbridge.audit_engine import run_audit
from pinbridge.auto_heal import build_auto_heal_js, build_auto_heal_plan
from pinbridge.cli import validate_project_files
from pinbridge.datasheet_compiler import (
    compile_datasheet_to_rule_pack,
    save_rule_pack,
)
from pinbridge.eda_scripts import build_pcb_drc_rules_js
from pinbridge.eprj3_parser import load_eprj3_project
from pinbridge.jlc_stackup import analyze_jlc_dfm, apply_jlc_stackup_to_pcb_rules
from pinbridge.lceda_cli import LcedaCli
from pinbridge.mcu_parsers import load_mcu_config
from pinbridge.pin_solver import (
    build_apply_pin_remap_js,
    generate_firmware_c_header,
    patch_stm32_ioc_file,
    render_ratnest_comparison_svg,
    solve_optimal_pinmux,
)

PROJECT_NAME = "PinBridge_V2_LiveShowcase"
PROJECT_DIR = Path(r"D:\JLCProject\projects") / PROJECT_NAME
EV_DIR = ROOT / "docs" / "evidence"
MCU_IOC = ROOT / "examples" / "01_stm32f103_usb_i2c" / "firmware.ioc"
DATASHEET_PDF = ROOT / "examples" / "datasheets" / "STM32F103_Peripheral_Design_Note.pdf"


BUILD_SHOWCASE_BOARD_JS = f"""
// Build a fresh real-LCSC-library STM32F103 board with 3 external headers placed on opposite PCB sides
const projName = {json.dumps(PROJECT_NAME)};
let sysUuid = null;
for (let i = 0; i < 10; i++) {{
  try {{ sysUuid = await eda.lib_LibrariesList.getSystemLibraryUuid(); if (sysUuid) break; }} catch {{}}
  await new Promise((r) => setTimeout(r, 500));
}}
if (!sysUuid) return {{ ok: false, reason: 'NO_SYSTEM_LIBRARY' }};

async function fetchByCid(cid) {{
  for (let i = 0; i < 6; i++) {{
    try {{
      const res = await eda.lib_Device.getByLcscIds(cid, sysUuid);
      const d = Array.isArray(res) ? res[0] : res;
      if (d) return d;
    }} catch {{}}
    await new Promise((r) => setTimeout(r, 500));
  }}
  return null;
}}

const mcuDev = await fetchByCid('C8734');   // STM32F103C8T6 (LQFP-48)
const capDev = await fetchByCid('C14663');  // 100nF 0603 Basic Part
const hdrDev = await fetchByCid('C492401'); // PZ254V-11-02P 2-pin 2.54mm Header
if (!mcuDev || !capDev || !hdrDev) {{
  return {{ ok: false, reason: 'MISSING_LCSC_PART', got: {{ mcu: !!mcuDev, cap: !!capDev, hdr: !!hdrDev }} }};
}}

const projUuid = await eda.dmt_Project.createProject(projName, projName, 'PinBridge v2 Live Showcase');
await eda.dmt_Project.openProject(projUuid);

let pageUuid = null;
let pcbUuid = null;
for (let i = 0; i < 20; i++) {{
  await eda.dmt_Project.waitForReady().catch(() => false);
  const boards = (await eda.dmt_Board.getAllBoardsInfo().catch(() => [])) || [];
  const schs = (await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => [])) || [];
  const s = schs.find((x) => x && Array.isArray(x.page) && x.page.length > 0);
  if (boards.length && boards[0].pcb && s) {{
    pcbUuid = boards[0].pcb.uuid;
    pageUuid = s.page[0].uuid;
    break;
  }}
  await new Promise((r) => setTimeout(r, 400));
}}
if (!pageUuid || !pcbUuid) return {{ ok: false, reason: 'PROJECT_DOCS_NOT_CREATED' }};

const schTab = await eda.dmt_EditorControl.openDocument(pageUuid);
await eda.dmt_EditorControl.waitForDocumentReady(schTab);
await eda.dmt_EditorControl.activateDocument(schTab);

function readPin(p) {{
  const x = typeof p.getState_X === 'function' ? p.getState_X() : Number(p.x ?? 0);
  const y = typeof p.getState_Y === 'function' ? p.getState_Y() : Number(p.y ?? 0);
  const num = String(typeof p.getState_PinNumber === 'function' ? p.getState_PinNumber() : (p.pinNumber ?? p.number ?? '')).trim();
  const name = String(typeof p.getState_PinName === 'function' ? p.getState_PinName() : (p.pinName ?? p.name ?? '')).trim();
  return {{ x, y, num, name }};
}}

async function wireCompPins(comp, cx, cy, pinMapByNameOrNum) {{
  const cid = typeof comp.getState_PrimitiveId === 'function' ? comp.getState_PrimitiveId() : comp.primitiveId;
  const pins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid)) || [];
  let wired = 0;
  for (const rp of pins) {{
    const p = readPin(rp);
    const keyName = p.name.toUpperCase().split('/')[0];
    const net = pinMapByNameOrNum[keyName] || pinMapByNameOrNum[p.num];
    if (!net) continue;
    const dx = p.x - cx;
    const dy = p.y - cy;
    let x2 = p.x;
    let y2 = p.y;
    if (Math.abs(dx) >= Math.abs(dy)) x2 = p.x + (dx >= 0 ? 35 : -35);
    else y2 = p.y + (dy >= 0 ? 35 : -35);
    await eda.sch_PrimitiveWire.create([p.x, p.y, x2, y2], net);
    wired++;
  }}
  return wired;
}}

const mcuRef = {{ libraryUuid: mcuDev.libraryUuid || sysUuid, uuid: mcuDev.uuid }};
const capRef = {{ libraryUuid: capDev.libraryUuid || sysUuid, uuid: capDev.uuid }};
const hdrRef = {{ libraryUuid: hdrDev.libraryUuid || sysUuid, uuid: hdrDev.uuid }};

// Place U1 (STM32F103C8T6) at center (520, 420)
const u1 = await eda.sch_PrimitiveComponent.create(mcuRef, 520, 420, undefined, 0, false, true, true);
const u1Wired = u1 ? await wireCompPins(u1, 520, 420, {{
  'VBAT': '3V3', 'VDD_1': '3V3', 'VDD_2': '3V3', 'VDD_3': '3V3', 'VDDA': '3V3',
  'VSS_1': 'GND', 'VSS_2': 'GND', 'VSS_3': 'GND', 'VSSA': 'GND',
  'NRST': 'NRST',
  'PA0': 'ADC_TEMP',
  'PA5': 'SPI1_SCK',
  'PA7': 'SPI1_MOSI',
  'PA9': 'UART1_TX',
  'PA10': 'UART1_RX',
  'PA11': 'USB_DM',
  'PA12': 'USB_DP',
  'PA13': 'SWDIO',
  'PA14': 'SWCLK',
  'PB6': 'I2C1_SCL',
  'PB7': 'I2C1_SDA'
  // BOOT0 intentionally left floating; only 1 decoupling cap; no I2C pull-ups; no USB ESD!
}}) : -1;

// Place C1 (100nF) at (220, 520)
const c1 = await eda.sch_PrimitiveComponent.create(capRef, 220, 520, undefined, 0, false, true, true);
await wireCompPins(c1, 220, 520, {{ '1': '3V3', '2': 'GND' }});

// Place 3 external 2-pin connectors H1 (UART), H2 (I2C), H3 (SPI) on schematic left side
const h1 = await eda.sch_PrimitiveComponent.create(hdrRef, 200, 400, undefined, 0, false, true, true);
await wireCompPins(h1, 200, 400, {{ '1': 'UART1_TX', '2': 'UART1_RX' }});
const h2 = await eda.sch_PrimitiveComponent.create(hdrRef, 200, 310, undefined, 0, false, true, true);
await wireCompPins(h2, 200, 310, {{ '1': 'I2C1_SCL', '2': 'I2C1_SDA' }});
const h3 = await eda.sch_PrimitiveComponent.create(hdrRef, 200, 220, undefined, 0, false, true, true);
await wireCompPins(h3, 200, 220, {{ '1': 'SPI1_SCK', '2': 'SPI1_MOSI' }});

await eda.sch_Document.save();
const projInfo = await eda.dmt_Project.getCurrentProjectInfo();
await eda.sch_SourceDocument.waitForPersistReady({{ projectId: projInfo.uuid, timeoutMs: 30000 }}).catch(() => null);
await eda.sch_Document.waitForAllDocsConsistent();
await new Promise((r) => setTimeout(r, 800));

// Open PCB, import changes, and place U1 at (336, -479) with H1/H2/H3 on OPPOSITE physical sides!
const pcbTab = await eda.dmt_EditorControl.openDocument(pcbUuid);
await eda.dmt_EditorControl.waitForDocumentReady(pcbTab);
await eda.dmt_EditorControl.activateDocument(pcbTab);
await eda.pcb_Document.importChanges(undefined, true);
await new Promise((r) => setTimeout(r, 600));

const pcbComps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const placedMap = {{}};
const targets = {{
  'U1': {{ x: 336, y: -479, rotation: 0 }},
  'C1': {{ x: 180, y: -260, rotation: 0 }},
  'H1': {{ x: 20,  y: -479, rotation: 0 }},   // UART header on LEFT (opposite PA9/PA10 on TOP -> remaps to PB6/PB7!)
  'H2': {{ x: 700, y: -420, rotation: 0 }},   // I2C header on RIGHT (opposite PB6/PB7 on LEFT -> remaps to PB10/PB11!)
  'H3': {{ x: 405, y: -120, rotation: 90 }},  // SPI header on TOP (opposite PA5/PA7 on RIGHT -> remaps to PB13/PB15!)
}};
for (const pc of pcbComps) {{
  const des = typeof pc.getState_Designator === 'function' ? pc.getState_Designator() : (pc.designator || '');
  const t = targets[des];
  if (t) {{
    await eda.pcb_PrimitiveComponent.modify(pc, {{ x: t.x, y: t.y, rotation: t.rotation }});
    placedMap[des] = t;
  }} else {{
    placedMap[des] = 'unmoved';
  }}
}}
await eda.pcb_Document.save();
await new Promise((r) => setTimeout(r, 500));

return {{ ok: true, projUuid, u1Wired, placedMap }};
"""


def main() -> int:
    EV_DIR.mkdir(parents=True, exist_ok=True)
    if PROJECT_DIR.exists():
        shutil.rmtree(PROJECT_DIR)

    cli = LcedaCli()
    mode = (cli.mode_query().get("value") or {}).get("mode", "")
    print(f"LCEDA={cli.executable} | MODE={mode}")
    if mode == "ONLINE":
        print("ERROR: Switch EasyEDA Pro to HALF_OFFLINE or OFFLINE mode first.")
        return 2

    # ------------------------------------------------------------------
    # Step 0: Create fresh real-LCSC-library showcase board headlessly
    # ------------------------------------------------------------------
    op0 = cli.open_session(headless=True)
    if not op0.get("ok"):
        print("OPEN0_FAILED:", op0)
        return 1
    sid0 = op0["value"]["sessionId"]
    try:
        b_res = cli.invoke_js(sid0, BUILD_SHOWCASE_BOARD_JS, timeout_ms=90000)
        print("STEP0_BUILD_BOARD:", json.dumps(b_res, ensure_ascii=False))
        if not (b_res.get("ok") and (b_res.get("value") or {}).get("ok")):
            return 1
    finally:
        cli.close_session(sid0, destroy=True)

    # ------------------------------------------------------------------
    # Pillar D: Compile Datasheet PDF -> JSON RulePack -> Run Audit
    # ------------------------------------------------------------------
    pack = compile_datasheet_to_rule_pack(DATASHEET_PDF)
    save_rule_pack(pack, EV_DIR / "v2_compiled_rulepack.json")
    proj0 = load_eprj3_project(PROJECT_DIR)
    mcu = load_mcu_config(MCU_IOC)
    rep0 = run_audit(proj0, mcu, rule_packs=[pack])
    ds_findings = [f for f in rep0.findings if f.category == "DATASHEET_RULE"]
    hw_before = [f for f in rep0.findings if f.category == "HARDWARE_CHECK"]
    print(
        f"PILLAR_D_DATASHEET: chip={pack.chip_name} quotes={len(pack.provenance_quotes)} "
        f"ds_findings={len(ds_findings)} hw_findings_before={len(hw_before)}"
    )

    # ------------------------------------------------------------------
    # Pillar A: Solve PCB Ratnest Pin-Mux Co-Optimization + Bidirectional Writeback
    # ------------------------------------------------------------------
    solved = solve_optimal_pinmux(proj0, mcu)
    (EV_DIR / "v2_pin_solve.json").write_text(
        json.dumps(solved.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (EV_DIR / "v2_ratnest_comparison.svg").write_text(
        render_ratnest_comparison_svg(solved), encoding="utf-8"
    )
    (EV_DIR / "v2_pinbridge_pins.h").write_text(
        generate_firmware_c_header(solved), encoding="utf-8"
    )
    patch_stm32_ioc_file(MCU_IOC, solved, EV_DIR / "v2_firmware_optimized.ioc")
    print(
        f"PILLAR_A_SOLVE: ok={solved.ok} moves={len(solved.moves)} "
        f"crossings={solved.before_crossings}->{solved.after_crossings} (-{solved.crossing_reduction_pct:.1f}%) "
        f"length={solved.before_length_mil:.1f}->{solved.after_length_mil:.1f} mil (-{solved.length_reduction_pct:.1f}%)"
    )

    # ------------------------------------------------------------------
    # Pillar B + C Plans
    # ------------------------------------------------------------------
    heal_plan = build_auto_heal_plan(proj0, rep0)
    (EV_DIR / "v2_auto_heal_plan.json").write_text(
        json.dumps(heal_plan.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"PILLAR_B_PLAN: actions={len(heal_plan.actions)} basic={heal_plan.basic_part_count}/{len(heal_plan.unique_lcsc_ids)} "
        f"fee_saved=¥{heal_plan.estimated_smt_fee_saved_cny:.0f}"
    )

    stackup_meta = apply_jlc_stackup_to_pcb_rules(rep0.pcb_rules, stackup_id="JLC04161H-7628")
    dfm_before = analyze_jlc_dfm(proj0, rep0, stackup_id="JLC04161H-7628")
    (EV_DIR / "v2_jlc_stackup_dfm.json").write_text(
        json.dumps({"stackup_plan": stackup_meta, "dfm": dfm_before}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # ------------------------------------------------------------------
    # Live Headless EasyEDA Pro Execution: Pillar A -> Pillar B -> Pillar C
    # ------------------------------------------------------------------
    before_rat_png = str(PROJECT_DIR / "v2_ratnest_before.png").replace("\\", "/")
    after_rat_png = str(PROJECT_DIR / "v2_ratnest_after.png").replace("\\", "/")
    after_heal_png = str(PROJECT_DIR / "v2_after_auto_heal.png").replace("\\", "/")
    pcb_drc_png = str(PROJECT_DIR / "v2_pcb_full_drc.png").replace("\\", "/")

    remap_js = build_apply_pin_remap_js(
        proj0, solved, before_pcb_png=before_rat_png, after_pcb_png=after_rat_png
    )
    heal_js = build_auto_heal_js(heal_plan, export_png_path=after_heal_png)
    pcb_js = build_pcb_drc_rules_js(rep0, export_png_path=pcb_drc_png, stackup_id="JLC04161H-7628")

    op1 = cli.open_session(proj0.eprj3_file, headless=True)
    if not op1.get("ok"):
        print("OPEN1_FAILED:", op1)
        return 1
    sid1 = op1["value"]["sessionId"]
    try:
        ra = cli.invoke_js(sid1, remap_js, timeout_ms=90000)
        (EV_DIR / "v2_live_a_remap.json").write_text(json.dumps(ra, ensure_ascii=False, indent=2), encoding="utf-8")
        print("LIVE_PILLAR_A:", json.dumps({k: v for k, v in (ra.get("value") or {}).items() if k not in ("beforeRatlines", "afterRatlines")}, ensure_ascii=False))

        rb = cli.invoke_js(sid1, heal_js, timeout_ms=120000)
        (EV_DIR / "v2_live_b_auto_heal.json").write_text(json.dumps(rb, ensure_ascii=False, indent=2), encoding="utf-8")
        print("LIVE_PILLAR_B:", json.dumps(rb.get("value") or rb, ensure_ascii=False))

        rc = cli.invoke_js(sid1, pcb_js, timeout_ms=90000)
        (EV_DIR / "v2_live_c_pcb_drc.json").write_text(json.dumps(rc, ensure_ascii=False, indent=2), encoding="utf-8")
        print("LIVE_PILLAR_C:", json.dumps(rc.get("value") or rc, ensure_ascii=False))
    finally:
        cli.close_session(sid1, destroy=True)

    # Copy exported PNGs into docs/evidence/
    for fname in (
        "v2_ratnest_before.png",
        "v2_ratnest_after.png",
        "v2_after_auto_heal.png",
        "v2_pcb_full_drc.png",
    ):
        sp = PROJECT_DIR / fname
        dp = EV_DIR / fname
        if sp.is_file():
            shutil.copy2(sp, dp)
            print(f"EXPORTED_PNG: {dp} ({dp.stat().st_size} bytes)")
        else:
            print(f"MISSING_PNG: {sp}")

    # Disk re-audit AFTER Pillar A + B + C to prove hardware findings dropped cleanly!
    proj_after = load_eprj3_project(PROJECT_DIR)
    mcu_opt = load_mcu_config(EV_DIR / "v2_firmware_optimized.ioc")
    rep_after = run_audit(proj_after, mcu_opt, rule_packs=[pack])
    hw_after = [f for f in rep_after.findings if f.category == "HARDWARE_CHECK"]
    ds_after = [f for f in rep_after.findings if f.category == "DATASHEET_RULE"]
    (EV_DIR / "v2_post_all_audit.json").write_text(
        json.dumps(rep_after.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )

    val_strict = validate_project_files(PROJECT_DIR, lenient=False)
    val_lenient = validate_project_files(PROJECT_DIR, lenient=True)
    sch_strict_ok = all(r["ok"] for r in val_strict["results"] if r["file"].lower().endswith(".esch2"))
    (EV_DIR / "v2_format_validate.json").write_text(
        json.dumps(
            {
                "sch_strict_ok": sch_strict_ok,
                "all_lenient_ok": val_lenient["ok"],
                "strict": val_strict,
                "lenient": val_lenient,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print(
        f"POST_ALL_AUDIT: components={rep_after.stats['total_components']} "
        f"hw_findings={len(hw_before)}->{len(hw_after)} "
        f"ds_findings={len(ds_findings)}->{len(ds_after)} "
        f"sch_strict_ok={sch_strict_ok} all_lenient_ok={val_lenient['ok']}"
    )
    ok_all = (
        solved.ok
        and solved.after_crossings < solved.before_crossings
        and bool((ra.get("value") or {}).get("ok"))
        and bool((rb.get("value") or {}).get("ok"))
        and bool((rc.get("value") or {}).get("ok"))
        and len(hw_after) == 0
        and sch_strict_ok
        and val_lenient["ok"]
    )
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
