from __future__ import annotations

import unittest
from pathlib import Path

from pinbridge.eprj3_parser import load_eprj3_project
from pinbridge.mcu_parsers import load_mcu_config, normalize_mcu_pin_name

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"


class TestParsers(unittest.TestCase):
    def test_normalize_pin_names(self) -> None:
        self.assertEqual(normalize_mcu_pin_name(r"PB3\ (JTDO/TRACESWO)"), "PB3")
        self.assertEqual(normalize_mcu_pin_name("PC14-OSC32_IN"), "PC14")
        self.assertEqual(normalize_mcu_pin_name("pa9/USART1_TX"), "PA9")
        self.assertEqual(normalize_mcu_pin_name("BOOT0"), "BOOT0")

    def test_parse_stm32_ioc(self) -> None:
        cfg = load_mcu_config(EX / "01_stm32f103_usb_i2c" / "firmware.ioc")
        self.assertEqual(cfg.source_format, "stm32_ioc")
        self.assertEqual(cfg.part_name, "STM32F103C8T6")
        self.assertIn("PA9", cfg.pins)
        self.assertEqual(cfg.pins["PA9"].expected_net, "UART1_TX")
        self.assertEqual(cfg.pins["PA12"].bus_type, "USB")
        self.assertEqual(cfg.pins["PB6"].bus_type, "I2C")

    def test_parse_ti_syscfg(self) -> None:
        cfg = load_mcu_config(EX / "02_mspm0g3519_motor_ctrl" / "motor_ctrl.syscfg")
        self.assertEqual(cfg.source_format, "ti_syscfg")
        self.assertEqual(cfg.part_name, "MSPM0G3519")
        self.assertEqual(cfg.pins["PA8"].expected_net, "PWM_MOTOR_CCP0")
        self.assertEqual(cfg.pins["PA12"].bus_type, "CAN")
        self.assertEqual(cfg.pins["PB12"].expected_net, "KEY_START")
        self.assertEqual(cfg.pins["PB14"].expected_net, "LED_RUN")

    def test_parse_eprj3_connectivity(self) -> None:
        proj = load_eprj3_project(EX / "01_stm32f103_usb_i2c")
        self.assertEqual(proj.project_name, "STM32F103_SensorNode")
        u1 = next(c for c in proj.components if c.designator == "U1")
        pin_nets = {p.pin_name: p.net_name for p in u1.pins}
        self.assertEqual(pin_nets["PA9"], "UART1_RX")
        self.assertEqual(pin_nets["PA10"], "UART1_TX")
        self.assertEqual(pin_nets["USB_DP"] if "USB_DP" in pin_nets else pin_nets["PA12"], "USB_DP")
        self.assertEqual(pin_nets["BOOT0"], "")
        self.assertIsNotNone(proj.pcb)
        assert proj.pcb is not None
        self.assertIn("USB_DP", proj.pcb.nets)
        self.assertEqual(proj.pcb.outline_bbox_mil, (0.0, -1400.0, 2000.0, 0.0))


if __name__ == "__main__":
    unittest.main()
