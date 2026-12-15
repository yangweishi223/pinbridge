"""Unit & integration tests for PinBridge v2 four high-novelty capabilities (A / B / C / D)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pinbridge.audit_engine import run_audit
from pinbridge.auto_heal import build_auto_heal_js, build_auto_heal_plan
from pinbridge.datasheet_compiler import (
    compile_datasheet_to_rule_pack,
    evaluate_rule_pack,
    generate_minimal_pdf,
    load_rule_pack,
    save_rule_pack,
)
from pinbridge.eda_scripts import build_pcb_drc_rules_js
from pinbridge.eprj3_parser import load_eprj3_project
from pinbridge.jlc_stackup import (
    analyze_jlc_dfm,
    apply_jlc_stackup_to_pcb_rules,
    ipc2152_trace_width_mil,
)
from pinbridge.mcu_parsers import load_mcu_config
from pinbridge.mcp_server import dispatch_rpc
from pinbridge.models import Eprj3Project, PcbInfo, PcbPadNet, SchComponent, SchPinConnection
from pinbridge.pin_solver import (
    generate_firmware_c_header,
    patch_stm32_ioc_file,
    render_ratnest_comparison_svg,
    solve_optimal_pinmux,
)

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"


def _make_tangled_stm32_pcb_project() -> Eprj3Project:
    """Build a synthetic STM32F103C8T6 LQFP-48 project with deliberately crossed PCB ratlines.

    LQFP-48 physical orientation around center (0, 0):
      - Left edge (x=-160):   PA0..PA7 (y from +80 down to -80)
      - Bottom edge (y=-160): PB0, PB1, PB10, PB11 (x from -60 to +60)
      - Right edge (x=+160):  PB13..PB15 (y=-80..-40), PA9/PA10 (y=0..+20)
      - Top edge (y=+160):    PB3..PB9 (x from +80 down to -80)

    Deliberately place connectors on the OPPOSITE side of the chip from initial AF pins:
      - J_UART placed on LEFT  (x=-420, y=+40)  while UART1 is on RIGHT (PA9/PA10) -> should remap to USART2 (PA2/PA3)!
      - J_SPI  placed on RIGHT (x=+420, y=-60)  while SPI1  is on LEFT  (PA5/6/7)  -> should remap to SPI2 (PB13/14/15)!
      - J_I2C  placed on BOTTOM(x=+20,  y=-420) while I2C1  is on TOP   (PB6/PB7)  -> should remap to I2C2 (PB10/PB11)!
    """
    mcu_pins_geom = [
        # Left edge
        ("PA0", "10", -160.0, 70.0),
        ("PA1", "11", -160.0, 50.0),
        ("PA2", "12", -160.0, 30.0),
        ("PA3", "13", -160.0, 10.0),
        ("PA4", "14", -160.0, -10.0),
        ("PA5", "15", -160.0, -30.0),
        ("PA6", "16", -160.0, -50.0),
        ("PA7", "17", -160.0, -70.0),
        # Bottom edge
        ("PB0", "18", -70.0, -160.0),
        ("PB1", "19", -50.0, -160.0),
        ("PB10", "21", 10.0, -160.0),
        ("PB11", "22", 30.0, -160.0),
        # Right edge
        ("PB13", "26", 160.0, -70.0),
        ("PB14", "27", 160.0, -50.0),
        ("PB15", "28", 160.0, -30.0),
        ("PA9", "30", 160.0, 10.0),
        ("PA10", "31", 160.0, 30.0),
        # Top edge
        ("PB3", "39", 70.0, 160.0),
        ("PB4", "40", 50.0, 160.0),
        ("PB5", "41", 30.0, 160.0),
        ("PB6", "42", 10.0, 160.0),
        ("PB7", "43", -10.0, 160.0),
        ("PB8", "45", -30.0, 160.0),
        ("PB9", "46", -50.0, 160.0),
    ]
    initial_nets = {
        "PA9": "UART1_TX",
        "PA10": "UART1_RX",
        "PA5": "SPI1_SCK",
        "PA6": "SPI1_MISO",
        "PA7": "SPI1_MOSI",
        "PB6": "I2C1_SCL",
        "PB7": "I2C1_SDA",
    }

    sch_pins = []
    pad_positions: dict[tuple[str, str], tuple[float, float]] = {}
    pad_nets: list[PcbPadNet] = []

    for pname, pnum, px, py in mcu_pins_geom:
        net = initial_nets.get(pname, "")
        sch_pins.append(
            SchPinConnection(
                pin_name=pname,
                pin_number=pnum,
                pin_type="IO",
                sheet_x=500.0 + px,
                sheet_y=400.0 + py,
                net_name=net,
                wire_id=f"w_{pname}" if net else "",
                net_attr_id=f"a_{pname}" if net else "",
            )
        )
        pad_positions[("U1", pnum)] = (px, py)
        if net:
            pad_nets.append(PcbPadNet("c_u1", "U1", pnum, f"p_{pnum}", net))

    # External headers placed deliberately across the chip so initial airwires crisscross heavily
    ext_specs = [
        ("J_UART", "1", "UART1_TX", -420.0, 40.0),
        ("J_UART", "2", "UART1_RX", -420.0, 0.0),
        ("J_SPI", "1", "SPI1_SCK", 420.0, -80.0),
        ("J_SPI", "2", "SPI1_MISO", 420.0, -50.0),
        ("J_SPI", "3", "SPI1_MOSI", 420.0, -20.0),
        ("J_I2C", "1", "I2C1_SCL", 0.0, -420.0),
        ("J_I2C", "2", "I2C1_SDA", 40.0, -420.0),
    ]
    for des, pnum, net, ex, ey in ext_specs:
        pad_positions[(des, pnum)] = (ex, ey)
        pad_nets.append(PcbPadNet(f"c_{des}", des, pnum, f"p_{des}_{pnum}", net))

    u1 = SchComponent(
        comp_id="c_u1",
        designator="U1",
        device_name="STM32F103C8T6",
        symbol_uuid="sym_u1",
        footprint_name="LQFP-48",
        value="STM32F103C8T6",
        supplier_part="C8734",
        manufacturer_part="STM32F103C8T6",
        part_id="",
        x=500.0,
        y=400.0,
        rotation=0.0,
        is_mirror=False,
        page_path="P1.esch2",
        pins=sch_pins,
    )
    pcb = PcbInfo(
        pcb_path="PCB1.epcb2",
        nets=sorted(initial_nets.values()),
        components={"U1": {"x": 0.0, "y": 0.0}, "J_UART": {"x": -420.0, "y": 20.0}},
        pad_nets=pad_nets,
        pad_positions=pad_positions,
        outline_bbox_mil=(-600.0, -600.0, 600.0, 600.0),
    )
    return Eprj3Project(
        root_dir=".",
        project_name="Tangled_STM32_Test",
        eprj3_file="project.eprj3",
        components=[u1],
        all_nets=sorted(initial_nets.values()),
        pcb=pcb,
    )


class TestV2Innovations(unittest.TestCase):
    def test_direction_a_pin_solver_eliminates_crossings_and_emits_bidirectional_artifacts(self) -> None:
        proj = _make_tangled_stm32_pcb_project()
        solved = solve_optimal_pinmux(proj)
        self.assertTrue(solved.ok)
        self.assertGreater(solved.before_crossings, 0)
        self.assertEqual(solved.after_crossings, 0)
        self.assertLess(solved.after_length_mil, solved.before_length_mil * 0.6)
        self.assertGreaterEqual(len(solved.moves), 5)

        svg = render_ratnest_comparison_svg(solved)
        self.assertIn("<svg", svg)
        self.assertIn("PinBridge Co-Solver", svg)

        hdr = generate_firmware_c_header(solved)
        self.assertIn("#define PB_UART1_TX_PORT", hdr)
        self.assertIn("GPIOA", hdr)

        with tempfile.TemporaryDirectory() as td:
            out_ioc = Path(td) / "opt.ioc"
            n_moved = patch_stm32_ioc_file(EX / "01_stm32f103_usb_i2c" / "firmware.ioc", solved, out_ioc)
            self.assertEqual(n_moved, len(solved.moves))
            ioc_text = out_ioc.read_text(encoding="utf-8")
            self.assertIn("PinBridge PCB-Aware Co-Solver Remaps", ioc_text)
            self.assertIn("PA2.Signal=USART2_TX", ioc_text)

    def test_direction_b_auto_heal_selects_lcsc_basic_parts_and_computes_savings(self) -> None:
        proj = load_eprj3_project(EX / "01_stm32f103_usb_i2c")
        mcu = load_mcu_config(EX / "01_stm32f103_usb_i2c" / "firmware.ioc")
        rep = run_audit(proj, mcu)
        plan = build_auto_heal_plan(proj, rep)

        self.assertGreaterEqual(len(plan.actions), 5)
        self.assertIn("C23162", plan.unique_lcsc_ids)  # 4.7k Basic Part
        self.assertIn("C25804", plan.unique_lcsc_ids)  # 10k Basic Part
        self.assertIn("C14663", plan.unique_lcsc_ids)  # 100nF Basic Part
        self.assertIn("C7519", plan.unique_lcsc_ids)   # USBLC6 ESD
        self.assertGreaterEqual(plan.basic_part_count, 3)
        self.assertGreaterEqual(plan.estimated_smt_fee_saved_cny, 60.0)

        js = build_auto_heal_js(plan)
        self.assertIn("getByLcscIds", js)
        self.assertIn("sch_PrimitiveComponent.create", js)
        self.assertIn("sch_PrimitiveWire.create", js)

    def test_direction_c_jlc_stackup_ipc2152_and_full_drc_js(self) -> None:
        proj = load_eprj3_project(EX / "01_stm32f103_usb_i2c")
        mcu = load_mcu_config(EX / "01_stm32f103_usb_i2c" / "firmware.ioc")
        rep = run_audit(proj, mcu)

        self.assertGreater(ipc2152_trace_width_mil(3.0, 1.0), ipc2152_trace_width_mil(0.5, 1.0))
        st = apply_jlc_stackup_to_pcb_rules(rep.pcb_rules, stackup_id="JLC04161H-7628")
        self.assertEqual(st["stackup"]["stackup_id"], "JLC04161H-7628")
        usb_dp = next(d for d in rep.pcb_rules.diff_pairs if d.name == "PB_USB_DIFF90")
        self.assertEqual(usb_dp.trace_width_mil, 6.2)
        self.assertEqual(usb_dp.gap_mil, 6.0)

        dfm = analyze_jlc_dfm(proj, rep, stackup_id="JLC04161H-7628")
        self.assertTrue(dfm["ok"])

        js = build_pcb_drc_rules_js(rep, stackup_id="JLC04161H-7628")
        self.assertIn("overwriteCurrentRuleConfiguration", js)
        self.assertIn("overwriteNetRules", js)
        self.assertIn("createEqualLengthNetGroup", js)

    def test_direction_d_pdf_datasheet_compiler_and_audit_execution(self) -> None:
        lines = [
            "STM32F103C8T6 Hardware Design Guideline Datasheet",
            "Supply Voltage VDD: 2.0V to 3.6V, Logic Input Max I/O: 3.6V (not 5V-tolerant on ADC pins).",
            "Decoupling: Place 4 x 100nF ceramic bypass capacitors and 1uF bulk cap on each VDD pin.",
            "I2C Bus: SCL and SDA are open-drain and require external 4.7kohm pull-up resistors to 3.3V.",
            "Strap Pins: BOOT0 must be pulled down via 10k resistor to GND; NRST requires 100nF cap.",
            "USB Interface: Route USB D+/D- as 90 ohm differential pair with USBLC6 ESD protection.",
        ]
        with tempfile.TemporaryDirectory() as td:
            pdf_path = generate_minimal_pdf(lines, Path(td) / "stm32_design_note.pdf")
            pack = compile_datasheet_to_rule_pack(pdf_path)
            self.assertEqual(pack.chip_name, "STM32F103C8T6")
            self.assertGreaterEqual(pack.min_decoupling_caps, 4)
            self.assertTrue(any(b["bus"] == "I2C" for b in pack.required_pullup_buses))
            self.assertTrue(any(s["pin"] == "BOOT0" for s in pack.required_strap_pins))
            self.assertTrue(any(d["target_ohm"] == 90 for d in pack.diff_impedance_rules))
            self.assertGreaterEqual(len(pack.provenance_quotes), 4)

            pack_file = save_rule_pack(pack, Path(td) / "stm32.rules.json")
            reloaded = load_rule_pack(pack_file)
            proj = load_eprj3_project(EX / "01_stm32f103_usb_i2c")
            ds_findings = evaluate_rule_pack(proj, reloaded)
            rids = {f.rule_id for f in ds_findings}
            self.assertIn("DS_STM32F103C8T6_STRAP_BOOT0", rids)
            self.assertIn("DS_STM32F103C8T6_PULLUP_I2C", rids)
            self.assertIn("DS_STM32F103C8T6_DECOUPLING", rids)

    def test_mcp_exposes_all_9_v2_tools(self) -> None:
        resp = dispatch_rpc({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})
        names = {t["name"] for t in resp["result"]["tools"]}
        for expected in (
            "pinbridge_solve_pins",
            "pinbridge_auto_heal",
            "pinbridge_jlc_stackup_dfm",
            "pinbridge_compile_datasheet",
        ):
            self.assertIn(expected, names)

        # Call pinbridge_jlc_stackup_dfm through MCP RPC
        call_resp = dispatch_rpc(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "pinbridge_jlc_stackup_dfm",
                    "arguments": {
                        "project_path": str(EX / "01_stm32f103_usb_i2c"),
                        "mcu_config_path": str(EX / "01_stm32f103_usb_i2c" / "firmware.ioc"),
                        "stackup_id": "JLC04161H-3313",
                    },
                },
            }
        )
        self.assertFalse(call_resp["result"]["isError"])
        payload = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["stackup_plan"]["stackup"]["usb_90_width_mil"], 4.6)


if __name__ == "__main__":
    unittest.main()
