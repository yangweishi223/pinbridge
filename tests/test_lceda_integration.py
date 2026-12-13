from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pinbridge.cli import validate_project_files
from pinbridge.eprj3_parser import load_eprj3_project, patch_esch2_net_labels
from pinbridge.audit_engine import run_audit
from pinbridge.lceda_cli import LcedaCli, find_lceda_executable
from pinbridge.mcu_parsers import load_mcu_config

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"


class TestLcedaIntegration(unittest.TestCase):
    @unittest.skipUnless(find_lceda_executable(), "EasyEDA Pro CLI (lceda-pro) not installed")
    def test_lceda_doctor_and_validate_all_3_examples(self) -> None:
        cli = LcedaCli()
        doc = cli.doctor()
        self.assertTrue(doc.get("ok"), doc)

        for name in (
            "01_stm32f103_usb_i2c",
            "02_mspm0g3519_motor_ctrl",
            "03_stm32h7_power_can_board",
        ):
            res = validate_project_files(EX / name)
            self.assertTrue(res["ok"], f"{name} failed official format validate: {res}")
            self.assertEqual(res["checked_files"], 2)
            for item in res["results"]:
                self.assertEqual(item["errors"], 0, item)

    @unittest.skipUnless(find_lceda_executable(), "EasyEDA Pro CLI (lceda-pro) not installed")
    def test_synced_esch2_still_passes_official_format_validate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / "case01_sync"
            shutil.copytree(EX / "01_stm32f103_usb_i2c", work)
            mcu = load_mcu_config(work / "firmware.ioc")
            before = run_audit(load_eprj3_project(work), mcu)
            updates = {}
            for act in before.sync_actions:
                if act.action_type == "UPDATE_NET_LABEL" and act.net_attr_id:
                    updates.setdefault(act.page_path, {})[act.net_attr_id] = act.new_net
            for fp, mp in updates.items():
                patch_esch2_net_labels(fp, mp)

            res = validate_project_files(work)
            self.assertTrue(res["ok"], res)

    def test_mcp_stdio_handshake_and_audit_tool(self) -> None:
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "pinbridge_audit_mcu_project",
                    "arguments": {
                        "project_path": str(EX / "01_stm32f103_usb_i2c"),
                        "mcu_config_path": str(EX / "01_stm32f103_usb_i2c" / "firmware.ioc"),
                        "include_markdown": False,
                    },
                },
            },
        ]
        stdin_data = "\n".join(json.dumps(r) for r in reqs) + "\n"
        cp = subprocess.run(
            [sys.executable, "-m", "pinbridge", "mcp"],
            input=stdin_data,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=str(ROOT),
            timeout=20,
        )
        self.assertEqual(cp.returncode, 0, cp.stderr)
        resps = [json.loads(line) for line in cp.stdout.splitlines() if line.strip()]
        self.assertEqual(len(resps), 3)
        self.assertEqual(resps[0]["result"]["serverInfo"]["name"], "pinbridge")
        tool_names = {t["name"] for t in resps[1]["result"]["tools"]}
        self.assertIn("pinbridge_audit_mcu_project", tool_names)
        payload = json.loads(resps[2]["result"]["content"][0]["text"])
        self.assertEqual(payload["mcu_part"], "STM32F103C8T6")
        self.assertGreaterEqual(payload["stats"]["findings_total"], 5)


if __name__ == "__main__":
    unittest.main()
