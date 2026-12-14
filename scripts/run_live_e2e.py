"""Run full live headless EasyEDA Pro v4.1.128 verification for PinBridge.

Executes on a real LCSC-library .eprj3 project inside EasyEDA Pro (HALF_OFFLINE / OFFLINE):
  1. Audit -> generateIndicatorMarkers + export before_markers.png
  2. SCH_SourcePrimitiveAttribute.updateNetLabel + waitForPersistReady + SCH_Drc.check + after_sync.png
  3. PCB_Document.importChanges + PCB_Drc.createNetClass + createDifferentialPair + readback + PCB_Drc.check + pcb_rules.png
  4. Disk re-audit (verify 0 pin mismatches) + official format validate
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pinbridge.audit_engine import run_audit
from pinbridge.cli import validate_project_files
from pinbridge.eda_scripts import (
    build_indicator_markers_js,
    build_pcb_drc_rules_js,
    build_sync_net_labels_js,
)
from pinbridge.eprj3_parser import load_eprj3_project
from pinbridge.lceda_cli import LcedaCli
from pinbridge.mcu_parsers import load_mcu_config
from pinbridge.report import render_markdown_report


def main() -> int:
    parser = argparse.ArgumentParser(description="PinBridge live headless EasyEDA Pro E2E runner")
    parser.add_argument(
        "--project",
        default=r"D:\JLCProject\projects\PinBridge_STM32_LiveDemo",
        help="Target .eprj3 project directory (must reside inside APP_PROJECT_DIR for file exports)",
    )
    parser.add_argument(
        "--mcu",
        default=str(ROOT / "examples" / "01_stm32f103_usb_i2c" / "firmware.ioc"),
        help="MCU firmware pin config (.ioc / .syscfg)",
    )
    parser.add_argument(
        "--evidence-dir",
        default=str(ROOT / "docs" / "evidence"),
        help="Directory to save JSON logs and PNG screenshots",
    )
    args = parser.parse_args()

    proj_dir = Path(args.project).resolve()
    ev_dir = Path(args.evidence_dir).resolve()
    ev_dir.mkdir(parents=True, exist_ok=True)

    cli = LcedaCli()
    mode_res = cli.mode_query()
    mode = (mode_res.get("value") or {}).get("mode", "")
    print(f"LCEDA_EXE={cli.executable} | MODE={mode}")
    if mode == "ONLINE":
        print("ERROR: EasyEDA Pro is in ONLINE mode. Switch to HALF_OFFLINE or OFFLINE first.")
        return 2

    proj_before = load_eprj3_project(proj_dir)
    mcu = load_mcu_config(args.mcu)
    rep_before = run_audit(proj_before, mcu)
    (ev_dir / "live_pre_sync_audit.json").write_text(
        json.dumps(rep_before.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (ev_dir / "live_pre_sync_report.md").write_text(
        render_markdown_report(rep_before), encoding="utf-8"
    )
    print("PRE_SYNC_STATS:", json.dumps(rep_before.stats, ensure_ascii=False))

    before_png_proj = str(proj_dir / "pinbridge_before_markers.png").replace("\\", "/")
    after_png_proj = str(proj_dir / "pinbridge_after_sync.png").replace("\\", "/")
    pcb_png_proj = str(proj_dir / "pinbridge_pcb_rules.png").replace("\\", "/")

    markers_js = build_indicator_markers_js(rep_before, export_png_path=before_png_proj)
    sync_js = build_sync_net_labels_js(rep_before, export_png_path=after_png_proj)
    pcb_js = build_pcb_drc_rules_js(rep_before, export_png_path=pcb_png_proj)

    op = cli.open_session(proj_before.eprj3_file, headless=True)
    if not op.get("ok"):
        print("OPEN_FAILED:", json.dumps(op, ensure_ascii=False))
        return 1
    sid = op["value"]["sessionId"]
    print(f"OPENED_HEADLESS_SESSION={sid}")

    try:
        r1 = cli.invoke_js(sid, markers_js, timeout_ms=45000)
        (ev_dir / "live_01_markers.json").write_text(json.dumps(r1, ensure_ascii=False, indent=2), encoding="utf-8")
        print("STEP1_MARKERS:", json.dumps(r1, ensure_ascii=False))

        r2 = cli.invoke_js(sid, sync_js, timeout_ms=45000)
        (ev_dir / "live_02_sync.json").write_text(json.dumps(r2, ensure_ascii=False, indent=2), encoding="utf-8")
        print("STEP2_SYNC:", json.dumps(r2, ensure_ascii=False))

        r3 = cli.invoke_js(sid, pcb_js, timeout_ms=60000)
        (ev_dir / "live_03_pcb_rules.json").write_text(json.dumps(r3, ensure_ascii=False, indent=2), encoding="utf-8")
        print("STEP3_PCB_RULES:", json.dumps(r3, ensure_ascii=False))
    finally:
        cl = cli.close_session(sid, destroy=True)
        print("CLOSED_SESSION:", json.dumps(cl, ensure_ascii=False))

    for src_name, dst_name in [
        ("pinbridge_before_markers.png", "before_markers.png"),
        ("pinbridge_after_sync.png", "after_sync.png"),
        ("pinbridge_pcb_rules.png", "pcb_rules.png"),
    ]:
        sp = proj_dir / src_name
        dp = ev_dir / dst_name
        if sp.is_file():
            shutil.copy2(sp, dp)
            print(f"EXPORTED_PNG: {dp} ({dp.stat().st_size} bytes)")
        else:
            print(f"PNG_NOT_FOUND: {sp}")

    proj_after = load_eprj3_project(proj_dir)
    rep_after = run_audit(proj_after, mcu)
    (ev_dir / "live_post_sync_audit.json").write_text(
        json.dumps(rep_after.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    mismatches_after = sum(1 for f in rep_after.findings if f.rule_id == "PIN_NET_MISMATCH")
    print("POST_SYNC_STATS:", json.dumps(rep_after.stats, ensure_ascii=False))
    print(f"POST_SYNC_PIN_MISMATCHES={mismatches_after}")

    val_strict = validate_project_files(proj_dir, lenient=False)
    val_lenient = validate_project_files(proj_dir, lenient=True)
    val_combined = {
        "strict": val_strict,
        "lenient": val_lenient,
        "sch_strict_ok": all(
            r["ok"] for r in val_strict["results"] if r["file"].lower().endswith(".esch2")
        ),
        "all_lenient_ok": val_lenient["ok"],
    }
    (ev_dir / "live_format_validate.json").write_text(
        json.dumps(val_combined, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"POST_SYNC_FORMAT_VALIDATE: SCH_STRICT_OK={val_combined['sch_strict_ok']} "
        f"ALL_STRICT_OK={val_strict['ok']} ALL_LENIENT_OK={val_lenient['ok']} "
        f"CHECKED={val_strict['checked_files']}"
    )
    steps_ok = all(
        bool(r.get("ok")) and bool((r.get("value") or {}).get("ok"))
        for r in (r1, r2, r3)
    )
    return 0 if (steps_ok and val_combined["sch_strict_ok"] and val_combined["all_lenient_ok"] and mismatches_after == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
