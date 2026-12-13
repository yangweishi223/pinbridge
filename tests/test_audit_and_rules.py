from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from pinbridge.audit_engine import run_audit
from pinbridge.eda_scripts import (
    build_indicator_markers_js,
    build_pcb_drc_rules_js,
    build_sync_net_labels_js,
)
from pinbridge.eprj3_parser import load_eprj3_project, patch_esch2_net_labels
from pinbridge.mcu_parsers import load_mcu_config
from pinbridge.report import render_markdown_report

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"


class TestAuditAndRules(unittest.TestCase):
    def test_case01_stm32f103_audit_and_sync_closure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / "case01"
            shutil.copytree(EX / "01_stm32f103_usb_i2c", work)
            mcu = load_mcu_config(work / "firmware.ioc")

            before = run_audit(load_eprj3_project(work), mcu)
            rule_ids = {f.rule_id for f in before.findings}
            self.assertIn("PIN_NET_MISMATCH", rule_ids)
            self.assertIn("HW_BOOT0_FLOATING", rule_ids)
            self.assertIn("HW_I2C_NO_PULLUP", rule_ids)
            self.assertIn("HW_USB_NO_ESD", rule_ids)
            self.assertIn("HW_DECOUPLING_INSUFFICIENT", rule_ids)

            # Derived USB diff pair + power net classes
            dp_names = {dp.name for dp in before.pcb_rules.diff_pairs}
            nc_names = {nc.name for nc in before.pcb_rules.net_classes}
            self.assertIn("PB_USB_DIFF90", dp_names)
            self.assertIn("PB_POWER_LOGIC", nc_names)
            self.assertIn("PB_HIGH_SPEED_CLK", nc_names)

            # Apply deterministic label sync on copy
            updates: dict[str, dict[str, str]] = {}
            for act in before.sync_actions:
                if act.action_type == "UPDATE_NET_LABEL" and act.net_attr_id:
                    updates.setdefault(act.page_path, {})[act.net_attr_id] = act.new_net
            patched = sum(patch_esch2_net_labels(fp, m) for fp, m in updates.items())
            self.assertEqual(patched, 2)

            after = run_audit(load_eprj3_project(work), mcu)
            self.assertEqual(
                sum(1 for f in after.findings if f.rule_id == "PIN_NET_MISMATCH"), 0
            )
            self.assertEqual(after.stats["mcu_matched_pins"], 10)

            # Verify JS script & markdown generation
            md = render_markdown_report(before)
            self.assertIn("PIN_NET_MISMATCH", md)
            self.assertIn("PB_USB_DIFF90", md)
            self.assertIn("generateIndicatorMarkers", build_indicator_markers_js(before))
            self.assertIn("updateNetLabel", build_sync_net_labels_js(before))
            self.assertIn("createDifferentialPair", build_pcb_drc_rules_js(before))

    def test_case02_mspm0g3519_syscfg_audit(self) -> None:
        proj = load_eprj3_project(EX / "02_mspm0g3519_motor_ctrl")
        mcu = load_mcu_config(EX / "02_mspm0g3519_motor_ctrl" / "motor_ctrl.syscfg")
        rep = run_audit(proj, mcu)
        rule_ids = {f.rule_id for f in rep.findings}
        self.assertIn("PIN_NET_MISMATCH", rule_ids)
        self.assertIn("PIN_UNCONNECTED", rule_ids)
        self.assertIn("HW_NRST_FLOATING", rule_ids)
        self.assertNotIn("HW_CAN_NO_TRANSCEIVER", rule_ids)  # TJA1051T present
        self.assertIn("PB_CAN_DIFF120", {dp.name for dp in rep.pcb_rules.diff_pairs})
        self.assertIn("PB_POWER_HIGH_CURRENT", {nc.name for nc in rep.pcb_rules.net_classes})

    def test_case03_stm32h7_sch_pcb_drift_and_5v_hazard(self) -> None:
        proj = load_eprj3_project(EX / "03_stm32h7_power_can_board")
        mcu = load_mcu_config(EX / "03_stm32h7_power_can_board" / "h7_main.ioc")
        rep = run_audit(proj, mcu)
        rule_ids = {f.rule_id for f in rep.findings}
        self.assertIn("SCH_PCB_PAD_DRIFT", rule_ids)
        self.assertIn("HW_CROSS_VOLTAGE_HAZARD", rule_ids)
        self.assertIn("HW_SWD_CONFLICT", rule_ids)
        self.assertIn("HW_CAN_NO_TRANSCEIVER", rule_ids)
        self.assertIn("BOM_MISSING_ATTR", rule_ids)


if __name__ == "__main__":
    unittest.main()
