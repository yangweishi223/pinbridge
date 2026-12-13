"""Generate 3 realistic EasyEDA Pro .eprj3 + MCU (.ioc/.syscfg) test projects for PinBridge."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def hex16(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def rec_line(
    rec_type: str, ticket: int, body: dict[str, Any], rec_id: str | None = None
) -> str:
    shell: dict[str, Any] = {"type": rec_type, "ticket": ticket}
    if rec_id is not None:
        shell["id"] = rec_id
    return (
        json.dumps(shell, ensure_ascii=False, separators=(",", ":"))
        + "||"
        + json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        + "|"
    )


class Esch2Builder:
    """Minimal, schema-compliant EasyEDA Pro v4.1.128 .esch2 builder."""

    def __init__(self, page_title: str, page_uuid: str) -> None:
        self.page_title = page_title
        self.page_uuid = page_uuid
        self.symbols: list[list[str]] = []
        self.footprints: list[list[str]] = []
        self.devices: list[list[str]] = []
        self.page_records: list[str] = []
        self.ticket = 3
        self._sym_map: dict[str, tuple[str, str, str, str]] = {}  # key -> (sym_uuid, fp_uuid, dev_uuid, part_id)

    def _next_ticket(self) -> int:
        t = self.ticket
        self.ticket += 1
        return t

    @staticmethod
    def _sch_attr(
        ticket: int,
        attr_id: str,
        parent_id: str,
        key: str,
        value: str,
        x: float | None = None,
        y: float | None = None,
        z: int = 0,
        key_vis: bool = False,
        val_vis: bool = True,
    ) -> str:
        return rec_line(
            "ATTR",
            ticket,
            {
                "x": x,
                "y": y,
                "rotation": 0,
                "color": None,
                "fontFamily": None,
                "fontSize": None,
                "fontWeight": None,
                "italic": None,
                "underline": None,
                "align": "LEFT_BOTTOM",
                "value": value,
                "keyVisible": key_vis,
                "valueVisible": val_vis,
                "key": key,
                "fillColor": None,
                "parentId": parent_id,
                "zIndex": z,
                "yAxisDirection": "up",
            },
            rec_id=attr_id,
        )

    def register_device(
        self,
        key: str,
        device_name: str,
        footprint_name: str,
        pins: list[tuple[str, str, float, float, float]],  # (num, name, px, py, rot)
    ) -> tuple[str, str, str, str]:
        if key in self._sym_map:
            return self._sym_map[key]

        sym_uuid = hex16(f"sym:{key}")
        fp_uuid = hex16(f"fp:{key}")
        dev_uuid = hex16(f"dev:{key}")
        part_id = f"{device_name}.1"

        # SYMBOL document
        st = 1
        sym_lines = [
            rec_line("DOCHEAD", st, {"docType": "SYMBOL", "uuid": sym_uuid, "client": "4.1.128", "version": "2.0"}),
            rec_line("META", st + 1, {"title": device_name, "description": "", "tags": [], "source": "", "docType": 2}, rec_id="META"),
        ]
        st += 2
        sym_lines.append(
            rec_line("PART", st, {"title": device_name}, rec_id=part_id)
        )
        for pnum, pname, px, py, prot in pins:
            st += 1
            pid = hex16(f"pin:{key}:{pnum}")
            sym_lines.append(
                rec_line(
                    "PIN",
                    st,
                    {
                        "partId": part_id,
                        "locked": False,
                        "zIndex": 1,
                        "yAxisDirection": "up",
                        "display": True,
                        "x": px,
                        "y": py,
                        "length": 20,
                        "rotation": prot,
                        "color": None,
                        "pinShape": "NONE",
                    },
                    rec_id=pid,
                )
            )
            st += 1
            sym_lines.append(
                self._sch_attr(st, hex16(f"pa:name:{key}:{pnum}"), pid, "Pin Name", pname, px, py)
            )
            st += 1
            sym_lines.append(
                self._sch_attr(st, hex16(f"pa:num:{key}:{pnum}"), pid, "Pin Number", pnum, px, py)
            )
            st += 1
            sym_lines.append(
                self._sch_attr(st, hex16(f"pa:type:{key}:{pnum}"), pid, "Pin Type", "UNSPECIFIED", None, None, val_vis=False)
            )
        self.symbols.append(sym_lines)

        # FOOTPRINT document
        ft = 1
        fp_lines = [
            rec_line("DOCHEAD", ft, {"docType": "FOOTPRINT", "uuid": fp_uuid, "client": "4.1.128", "version": "2.0"}),
            rec_line("META", ft + 1, {"title": footprint_name, "description": "", "tags": [], "source": ""}, rec_id="META"),
        ]
        ft += 1
        for idx, (pnum, _, _, _, _) in enumerate(pins):
            ft += 1
            fp_lines.append(
                rec_line(
                    "PAD",
                    ft,
                    {
                        "partitionId": "",
                        "groupId": "",
                        "layerId": 1,
                        "locked": False,
                        "zIndex": 1,
                        "netName": "",
                        "num": pnum,
                        "centerX": float(idx * 50),
                        "centerY": 0.0,
                        "padAngle": 0,
                        "hole": {"holeType": "ROUND", "width": 0, "height": 0},
                        "defaultPad": {"padType": "ELLIPSE", "width": 24, "height": 24},
                        "specialPad": [],
                        "padOffsetX": 0,
                        "padOffsetY": 0,
                        "relativeAngle": 0,
                        "plated": True,
                        "padType": "NORMAL",
                        "topSolderExpansion": None,
                        "bottomSolderExpansion": None,
                        "topPasteExpansion": None,
                        "bottomPasteExpansion": None,
                        "connectMode": None,
                        "spokeSpace": None,
                        "spokeWidth": None,
                        "spokeAngle": None,
                        "padLen": 0,
                    },
                    rec_id=f"e{idx + 1}",
                )
            )
        self.footprints.append(fp_lines)

        # DEVICE document
        dev_lines = [
            rec_line("DOCHEAD", 1, {"docType": "DEVICE", "uuid": dev_uuid, "client": "4.1.128", "version": "2.0"}),
            rec_line(
                "META",
                2,
                {"title": device_name, "source": "", "tags": [], "images": [], "attributes": {"Symbol": sym_uuid, "Footprint": fp_uuid}},
                rec_id="META",
            ),
        ]
        self.devices.append(dev_lines)

        self._sym_map[key] = (sym_uuid, fp_uuid, dev_uuid, part_id)
        return self._sym_map[key]

    def place_component(
        self,
        comp_key: str,
        dev_key: str,
        designator: str,
        device_name: str,
        footprint_name: str,
        value: str,
        x: float,
        y: float,
        supplier_part: str = "",
        manufacturer_part: str = "",
        net_flag: str = "",
    ) -> str:
        sym_uuid, fp_uuid, dev_uuid, part_id = self._sym_map[dev_key]
        cid = hex16(f"comp:{comp_key}")
        self.page_records.append(
            rec_line(
                "COMPONENT",
                self._next_ticket(),
                {
                    "partId": part_id,
                    "x": x,
                    "y": y,
                    "rotation": 0,
                    "isMirror": False,
                    "attrs": {
                        "DeviceName": device_name,
                        "Devices": "[]",
                        "FootprintName": footprint_name,
                        "Footprints": "[]",
                        "SymbolName": device_name,
                        "Symbols": "[]",
                    },
                    "zIndex": 4,
                    "yAxisDirection": "up",
                },
                rec_id=cid,
            )
        )
        pairs: list[tuple[str, str, float | None, float | None]] = [
            ("Symbol", sym_uuid, None, None),
            ("Device", dev_uuid, None, None),
            ("Footprint", fp_uuid, None, None),
        ]
        if designator:
            pairs.append(("Designator", designator, x + 10, y + 10))
        if value:
            pairs.append(("Value", value, x + 10, y - 10))
        if manufacturer_part:
            pairs.append(("Manufacturer Part", manufacturer_part, None, None))
        if supplier_part:
            pairs.append(("Supplier Part", supplier_part, None, None))
        if net_flag:
            pairs.append(("NET", net_flag, x, y + 10))

        for k, v, ax, ay in pairs:
            self.page_records.append(
                self._sch_attr(
                    self._next_ticket(),
                    hex16(f"cattr:{comp_key}:{k}"),
                    cid,
                    k,
                    v,
                    ax,
                    ay,
                    val_vis=(ax is not None),
                )
            )
        return cid

    def add_wire(
        self,
        wire_key: str,
        segments: list[tuple[float, float, float, float]],
        net_label: str = "",
    ) -> str:
        wid = hex16(f"wire:{wire_key}")
        self.page_records.append(
            rec_line("WIRE", self._next_ticket(), {"zIndex": 10, "yAxisDirection": "up"}, rec_id=wid)
        )
        for idx, (x1, y1, x2, y2) in enumerate(segments):
            self.page_records.append(
                rec_line(
                    "LINE",
                    self._next_ticket(),
                    {
                        "lineGroup": wid,
                        "startX": x1,
                        "startY": y1,
                        "endX": x2,
                        "endY": y2,
                        "yAxisDirection": "up",
                        "strokeColor": None,
                        "strokeStyle": None,
                        "fillColor": None,
                        "strokeWidth": None,
                        "fillStyle": None,
                    },
                    rec_id=hex16(f"line:{wire_key}:{idx}"),
                )
            )
        if net_label and segments:
            sx, sy, ex, ey = segments[-1]
            lx, ly = round((sx + ex) / 2, 2), round((sy + ey) / 2, 2)
            self.page_records.append(
                self._sch_attr(
                    self._next_ticket(),
                    hex16(f"wattr:{wire_key}:NET"),
                    wid,
                    "NET",
                    net_label,
                    lx,
                    ly,
                    z=12,
                    val_vis=True,
                )
            )
        return wid

    def build(self) -> str:
        lines: list[str] = []
        for s in self.symbols:
            lines.extend(s)
        for f in self.footprints:
            lines.extend(f)
        for d in self.devices:
            lines.extend(d)
        lines.append(
            rec_line("DOCHEAD", 1, {"docType": "BLOB", "uuid": "BLOB", "client": "4.1.128", "version": "2.0"})
        )
        lines.append(
            rec_line(
                "DOCHEAD",
                1,
                {"docType": "SCH_PAGE", "uuid": self.page_uuid, "client": "4.1.128", "version": "2.0"},
            )
        )
        lines.append(
            rec_line(
                "META",
                2,
                {
                    "schematic": hex16(f"sch:{self.page_uuid}"),
                    "title": self.page_title,
                    "source": "",
                    "zIndex": 1,
                },
                rec_id="META",
            )
        )
        lines.extend(self.page_records)
        return "\n".join(lines) + "\n"


def build_epcb2(
    pcb_uuid: str,
    nets: list[str],
    mcu_designator: str,
    mcu_device: str,
    pad_nets: list[tuple[str, str]],  # (pad_num, net_name)
    board_w_mil: float = 2000.0,
    board_h_mil: float = 1400.0,
) -> str:
    fp_uuid = hex16(f"pcb_fp:{mcu_device}")
    dev_uuid = hex16(f"pcb_dev:{mcu_device}")
    cid = hex16(f"pcb_comp:{mcu_designator}")
    board_uuid = hex16(f"pcb_board:{pcb_uuid}")

    lines: list[str] = []
    # FOOTPRINT doc
    ft = 1
    lines.append(rec_line("DOCHEAD", ft, {"docType": "FOOTPRINT", "uuid": fp_uuid, "client": "4.1.128", "version": "2.0"}))
    ft += 1
    lines.append(rec_line("META", ft, {"title": mcu_device, "description": "", "tags": [], "source": ""}, rec_id="META"))
    for idx, (pnum, _) in enumerate(pad_nets):
        ft += 1
        lines.append(
            rec_line(
                "PAD",
                ft,
                {
                    "partitionId": "",
                    "groupId": "",
                    "layerId": 1,
                    "locked": False,
                    "zIndex": 1,
                    "netName": "",
                    "num": pnum,
                    "centerX": float(idx * 40),
                    "centerY": 0.0,
                    "padAngle": 0,
                    "hole": {"holeType": "ROUND", "width": 0, "height": 0},
                    "defaultPad": {"padType": "ELLIPSE", "width": 20, "height": 20},
                    "specialPad": [],
                    "padOffsetX": 0,
                    "padOffsetY": 0,
                    "relativeAngle": 0,
                    "plated": True,
                    "padType": "NORMAL",
                    "topSolderExpansion": None,
                    "bottomSolderExpansion": None,
                    "topPasteExpansion": None,
                    "bottomPasteExpansion": None,
                    "connectMode": None,
                    "spokeSpace": None,
                    "spokeWidth": None,
                    "spokeAngle": None,
                    "padLen": 0,
                },
                rec_id=f"e{idx + 1}",
            )
        )
    lines.append(rec_line("DOCHEAD", 1, {"docType": "DEVICE", "uuid": dev_uuid, "client": "4.1.128", "version": "2.0"}))
    lines.append(
        rec_line(
            "META",
            2,
            {"title": mcu_device, "source": "", "tags": [], "images": [], "attributes": {"Footprint": fp_uuid}},
            rec_id="META",
        )
    )
    lines.append(rec_line("DOCHEAD", 1, {"docType": "PCB", "uuid": pcb_uuid, "client": "4.1.128", "version": "2.0"}))
    lines.append(
        rec_line(
            "META",
            2,
            {"board": board_uuid, "parent": board_uuid, "title": "PCB1", "source": "", "zIndex": 1},
            rec_id="META",
        )
    )

    tk = 3
    for net in sorted(set(n for n in nets if n)):
        lines.append(
            rec_line(
                "NET",
                tk,
                {
                    "netType": None,
                    "specialColor": None,
                    "retLine": True,
                    "differentialName": None,
                    "isPositiveNet": False,
                    "equalLengthGroupName": None,
                },
                rec_id=json.dumps(["NET", net], separators=(",", ":")),
            )
        )
        tk += 1

    lines.append(
        rec_line(
            "COMPONENT",
            tk,
            {
                "partitionId": "",
                "groupId": "",
                "layerId": 1,
                "locked": False,
                "zIndex": -1,
                "x": 800.0,
                "y": -600.0,
                "angle": 0,
                "attrs": {
                    "DeviceName": json.dumps({"name": mcu_device, "source": "", "uuid": dev_uuid}, separators=(",", ":")),
                    "Devices": "[]",
                    "Footprints": "[]",
                },
                "footprintPrimitives": True,
            },
            rec_id=cid,
        )
    )
    tk += 1
    def _pcb_attr(ticket: int, aid: str, k: str, v: str, ax: float, ay: float, vis: bool) -> str:
        return rec_line(
            "ATTR",
            ticket,
            {
                "locked": False,
                "zIndex": 1,
                "layerId": 3,
                "partitionId": "",
                "groupId": "",
                "parentId": cid,
                "x": ax,
                "y": ay,
                "key": k,
                "value": v,
                "keyVisible": False,
                "valueVisible": vis,
                "fontFamily": None,
                "fontSize": 40,
                "strokeWidth": 6,
                "bold": False,
                "italic": False,
                "origin": "LEFT_BOTTOM",
                "angle": 0,
                "reverse": False,
                "expansion": 0,
                "mirror": False,
            },
            rec_id=aid,
        )

    lines.append(_pcb_attr(tk, f"{cid}e15", "Footprint", fp_uuid, 800.0, -600.0, False))
    tk += 1
    lines.append(_pcb_attr(tk, f"{cid}e16", "Designator", mcu_designator, 800.0, -520.0, True))
    tk += 1
    for idx, (pnum, net) in enumerate(pad_nets):
        lines.append(
            rec_line(
                "PAD_NET",
                tk,
                {"partitionId": "", "padNet": net, "padLen": 0, "propagationDelay": 0, "attrsMap": {}},
                rec_id=json.dumps(["PAD_NET", cid, pnum, f"e{idx + 1}"], separators=(",", ":")),
            )
        )
        tk += 1

    lines.append(
        rec_line(
            "POLY",
            tk,
            {
                "partitionId": "",
                "groupId": "",
                "layerId": 11,
                "locked": False,
                "zIndex": -1,
                "netName": "",
                "width": 10,
                "path": [0, 0, "L", board_w_mil, 0, board_w_mil, -board_h_mil, 0, -board_h_mil, 0, 0],
                "polyType": "BOARD_OUTLINE",
            },
            rec_id=hex16(f"outline:{pcb_uuid}"),
        )
    )
    return "\n".join(lines) + "\n"


def _write_eprj3_index(root: Path, proj_name: str, sch_rel: str, pcb_rel: str) -> None:
    idx = {
        "name": proj_name,
        "format": "eprj3",
        "version": "1.0",
        "schematics": [sch_rel],
        "pcbs": [pcb_rel],
    }
    (root / f"{proj_name}.eprj3").write_bytes(
        (json.dumps(idx, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )


def generate_case_01(base_dir: Path) -> None:
    """Case 01: STM32F103C8T6 Industrial Sensor Node (.ioc <-> .eprj3)."""
    root = base_dir / "01_stm32f103_usb_i2c"
    (root / "sch" / "Main").mkdir(parents=True, exist_ok=True)
    (root / "pcb").mkdir(parents=True, exist_ok=True)

    b = Esch2Builder("Sheet1", hex16("case01:page1"))
    mcu_pins = [
        ("1", "VDD", -100, 140, 0),
        ("2", "VDD", -100, 120, 0),
        ("3", "VSS", -100, 100, 0),
        ("7", "NRST", -100, 80, 0),
        ("10", "PA0", -100, 60, 0),
        ("15", "PA5", -100, 40, 0),
        ("30", "PA9", 100, 140, 180),
        ("31", "PA10", 100, 120, 180),
        ("32", "PA11", 100, 100, 180),
        ("33", "PA12", 100, 80, 180),
        ("34", "PA13", 100, 60, 180),
        ("37", "PA14", 100, 40, 180),
        ("42", "PB6", 100, 20, 180),
        ("43", "PB7", 100, 0, 180),
        ("44", "BOOT0", -100, 0, 0),
    ]
    b.register_device("STM32F103C8T6", "STM32F103C8T6", "LQFP-48_L7.0-W7.0-P0.50-LS9.0-BL", mcu_pins)
    b.register_device("C0603", "CL10B104KB8NNNC", "C0603", [("1", "1", 0, 20, 90), ("2", "2", 0, -20, 270)])
    b.register_device("R0603", "0603WAF1002T5E", "R0603", [("1", "1", 0, 20, 90), ("2", "2", 0, -20, 270)])

    ux, uy = 500.0, 400.0
    b.place_component("u1", "STM32F103C8T6", "U1", "STM32F103C8T6", "LQFP-48", "STM32F103C8T6", ux, uy, "C8734", "STM32F103C8T6")
    # Only 1 decoupling cap for 2 VDD pins (triggers HW_DECOUPLING_INSUFFICIENT)
    b.place_component("c1", "C0603", "C1", "CL10B104KB8NNNC", "C0603", "100nF", 240.0, 500.0, "C1591", "CL10B104KB8NNNC")
    b.add_wire("c1_vdd", [(240.0, 520.0, 240.0, 560.0)], "3V3")
    b.add_wire("c1_gnd", [(240.0, 480.0, 240.0, 440.0)], "GND")

    # NRST connected to NRST_SW
    b.add_wire("nrst", [(ux - 100, uy + 80, ux - 160, uy + 80)], "NRST")
    b.add_wire("vdd1", [(ux - 100, uy + 140, ux - 160, uy + 140)], "3V3")
    b.add_wire("vdd2", [(ux - 100, uy + 120, ux - 160, uy + 120)], "3V3")
    b.add_wire("vss", [(ux - 100, uy + 100, ux - 160, uy + 100)], "GND")
    b.add_wire("pa0", [(ux - 100, uy + 60, ux - 160, uy + 60)], "ADC_TEMP")
    b.add_wire("pa5", [(ux - 100, uy + 40, ux - 160, uy + 40)], "SPI1_SCK")
    # BOOT0 intentionally left floating!

    # Right side: PA9/PA10 deliberately swapped vs firmware.ioc!
    b.add_wire("pa9", [(ux + 100, uy + 140, ux + 180, uy + 140)], "UART1_RX")
    b.add_wire("pa10", [(ux + 100, uy + 120, ux + 180, uy + 120)], "UART1_TX")
    b.add_wire("pa11", [(ux + 100, uy + 100, ux + 180, uy + 100)], "USB_DM")
    b.add_wire("pa12", [(ux + 100, uy + 80, ux + 180, uy + 80)], "USB_DP")
    b.add_wire("pa13", [(ux + 100, uy + 60, ux + 180, uy + 60)], "SWDIO")
    b.add_wire("pa14", [(ux + 100, uy + 40, ux + 180, uy + 40)], "SWCLK")
    # I2C without pull-up resistors
    b.add_wire("pb6", [(ux + 100, uy + 20, ux + 180, uy + 20)], "I2C1_SCL")
    b.add_wire("pb7", [(ux + 100, uy + 0, ux + 180, uy + 0)], "I2C1_SDA")

    (root / "sch" / "Main" / "Sheet1.esch2").write_bytes(b.build().encode("utf-8"))

    pcb_pads = [
        ("1", "3V3"), ("2", "3V3"), ("3", "GND"), ("7", "NRST"),
        ("10", "ADC_TEMP"), ("15", "SPI1_SCK"), ("30", "UART1_RX"), ("31", "UART1_TX"),
        ("32", "USB_DM"), ("33", "USB_DP"), ("34", "SWDIO"), ("37", "SWCLK"),
        ("42", "I2C1_SCL"), ("43", "I2C1_SDA"),
    ]
    pcb_text = build_epcb2(
        hex16("case01:pcb1"),
        [n for _, n in pcb_pads] + ["VBUS"],
        "U1",
        "STM32F103C8T6",
        pcb_pads,
    )
    (root / "pcb" / "Main.epcb2").write_bytes(pcb_text.encode("utf-8"))
    _write_eprj3_index(root, "STM32F103_SensorNode", "sch/Main/Sheet1.esch2", "pcb/Main.epcb2")

    ioc = """#MicroXplorer Configuration settings - do not modify
Mcu.Family=STM32F1
Mcu.Name=STM32F103C(8-B)Tx
Mcu.Package=LQFP48
Mcu.UserName=STM32F103C8T6
PA0.Signal=ADC1_IN0
PA0.GPIO_Label=ADC_TEMP
PA5.Signal=SPI1_SCK
PA5.GPIO_Label=SPI1_SCK
PA9.Mode=Asynchronous
PA9.Signal=USART1_TX
PA9.GPIO_Label=UART1_TX
PA10.Mode=Asynchronous
PA10.Signal=USART1_RX
PA10.GPIO_Label=UART1_RX
PA11.Signal=USB_DM
PA11.GPIO_Label=USB_DM
PA12.Signal=USB_DP
PA12.GPIO_Label=USB_DP
PA13.Signal=SYS_JTMS-SWDIO
PA13.GPIO_Label=SWDIO
PA14.Signal=SYS_JTCK-SWCLK
PA14.GPIO_Label=SWCLK
PB6.Signal=I2C1_SCL
PB6.GPIO_Label=I2C1_SCL
PB7.Signal=I2C1_SDA
PB7.GPIO_Label=I2C1_SDA
"""
    (root / "firmware.ioc").write_text(ioc, encoding="utf-8")


def generate_case_02(base_dir: Path) -> None:
    """Case 02: TI MSPM0G3519 Motor Control Board (.syscfg <-> .eprj3)."""
    root = base_dir / "02_mspm0g3519_motor_ctrl"
    (root / "sch" / "MotorMain").mkdir(parents=True, exist_ok=True)
    (root / "pcb").mkdir(parents=True, exist_ok=True)

    b = Esch2Builder("Main", hex16("case02:page1"))
    mcu_pins = [
        ("1", "VDD", -100, 120, 0),
        ("2", "VSS", -100, 100, 0),
        ("3", "NRST", -100, 80, 0),
        ("20", "PA8", 100, 120, 180),
        ("21", "PA9", 100, 100, 180),
        ("22", "PA10", 100, 80, 180),
        ("23", "PA11", 100, 60, 180),
        ("24", "PA12", 100, 40, 180),
        ("25", "PA13", 100, 20, 180),
        ("40", "PA27", -100, 40, 0),
        ("52", "PB12", -100, 20, 0),
        ("54", "PB14", -100, 0, 0),
    ]
    b.register_device("MSPM0G3519", "MSPM0G3519IPZR", "LQFP-100", mcu_pins)
    b.register_device(
        "TJA1051T",
        "TJA1051T/3",
        "SOIC-8",
        [("1", "TXD", -60, 20, 0), ("4", "RXD", -60, 0, 0), ("6", "CANL", 60, 0, 180), ("7", "CANH", 60, 20, 180)],
    )
    b.register_device("C0603", "CL10B104KB8NNNC", "C0603", [("1", "1", 0, 20, 90), ("2", "2", 0, -20, 270)])

    ux, uy = 500.0, 400.0
    b.place_component("u1", "MSPM0G3519", "U1", "MSPM0G3519IPZR", "LQFP-100", "MSPM0G3519", ux, uy, "C22400112", "MSPM0G3519IPZR")
    b.place_component("u2", "TJA1051T", "U2", "TJA1051T/3", "SOIC-8", "TJA1051T/3", 860.0, 420.0, "C38695", "TJA1051T/3")
    b.place_component("c1", "C0603", "C1", "CL10B104KB8NNNC", "C0603", "100nF", 220.0, 500.0, "C1591", "CL10B104KB8NNNC")
    b.add_wire("c1_v", [(220.0, 520.0, 220.0, 560.0)], "3V3")
    b.add_wire("c1_g", [(220.0, 480.0, 220.0, 440.0)], "GND")

    b.add_wire("vdd", [(ux - 100, uy + 120, ux - 160, uy + 120)], "3V3")
    b.add_wire("vss", [(ux - 100, uy + 100, ux - 160, uy + 100)], "GND")
    # NRST intentionally floating!
    b.add_wire("pa27", [(ux - 100, uy + 40, ux - 160, uy + 40)], "ADC_CURR_ADCPIN0")
    # PB12 (KEY_START) intentionally unconnected!
    b.add_wire("pb14", [(ux - 100, uy + 0, ux - 160, uy + 0)], "LED_RUN")

    # PA8/PA9 drifted old PWM names vs motor_ctrl.syscfg
    b.add_wire("pa8", [(ux + 100, uy + 120, ux + 180, uy + 120)], "MOTOR_PWM_OLD_A")
    b.add_wire("pa9", [(ux + 100, uy + 100, ux + 180, uy + 100)], "MOTOR_PWM_OLD_B")
    b.add_wire("pa10", [(ux + 100, uy + 80, ux + 180, uy + 80)], "UART_DEBUG_TX")
    b.add_wire("pa11", [(ux + 100, uy + 60, ux + 180, uy + 60)], "UART_DEBUG_RX")
    b.add_wire("pa12", [(ux + 100, uy + 40, ux + 180, uy + 40)], "CAN_BUS_TX")
    b.add_wire("pa13", [(ux + 100, uy + 20, ux + 180, uy + 20)], "CAN_BUS_RX")

    # CAN transceiver bus nets
    b.add_wire("can_tx", [(800.0, 440.0, 740.0, 440.0)], "CAN_BUS_TX")
    b.add_wire("can_rx", [(800.0, 420.0, 740.0, 420.0)], "CAN_BUS_RX")
    b.add_wire("canh", [(920.0, 440.0, 980.0, 440.0)], "CANH")
    b.add_wire("canl", [(920.0, 420.0, 980.0, 420.0)], "CANL")

    (root / "sch" / "MotorMain" / "Main.esch2").write_bytes(b.build().encode("utf-8"))

    pcb_pads = [
        ("1", "3V3"), ("2", "GND"), ("20", "MOTOR_PWM_OLD_A"), ("21", "MOTOR_PWM_OLD_B"),
        ("22", "UART_DEBUG_TX"), ("23", "UART_DEBUG_RX"), ("24", "CAN_BUS_TX"), ("25", "CAN_BUS_RX"),
        ("40", "ADC_CURR_ADCPIN0"), ("54", "LED_RUN"),
    ]
    pcb_text = build_epcb2(
        hex16("case02:pcb1"),
        [n for _, n in pcb_pads] + ["CANH", "CANL", "VMOTOR_24V", "PGND"],
        "U1",
        "MSPM0G3519IPZR",
        pcb_pads,
        board_w_mil=2800.0,
        board_h_mil=2000.0,
    )
    (root / "pcb" / "MotorMain.epcb2").write_bytes(pcb_text.encode("utf-8"))
    _write_eprj3_index(root, "MSPM0_MotorCtrl", "sch/MotorMain/Main.esch2", "pcb/MotorMain.epcb2")

    syscfg = """/**
 * These arguments were used when this file was generated.
 * @cliArgs --device "MSPM0G3519" --package "LQFP-100(PZ)" --part "Default"
 */
const PWM   = scripting.addModule("/ti/driverlib/PWM", {}, false);
const PWM1  = PWM.addInstance();
const UART  = scripting.addModule("/ti/driverlib/UART", {}, false);
const UART1 = UART.addInstance();
const MCAN  = scripting.addModule("/ti/driverlib/MCAN", {}, false);
const MCAN1 = MCAN.addInstance();
const ADC12 = scripting.addModule("/ti/driverlib/ADC12", {}, false);
const ADC1  = ADC12.addInstance();
const GPIO  = scripting.addModule("/ti/driverlib/GPIO", {}, false);
const GPIO1 = GPIO.addInstance();

PWM1.$name = "PWM_MOTOR";
PWM1.peripheral.$assign = "TIMA0";
PWM1.peripheral.ccp0Pin.$assign = "PA8";
PWM1.peripheral.ccp1Pin.$assign = "PA9";

UART1.$name = "UART_DEBUG";
UART1.peripheral.$assign = "UART0";
UART1.peripheral.txPin.$assign = "PA10";
UART1.peripheral.rxPin.$assign = "PA11";

MCAN1.$name = "CAN_BUS";
MCAN1.peripheral.$assign = "CANFD0";
MCAN1.peripheral.txPin.$assign = "PA12";
MCAN1.peripheral.rxPin.$assign = "PA13";

ADC1.$name = "ADC_CURR";
ADC1.peripheral.$assign = "ADC0";
ADC1.peripheral.adcPin0.$assign = "PA27";

GPIO1.$name = "GPIO_CTRL";
GPIO1.associatedPins[0].$name = "KEY_START";
GPIO1.associatedPins[0].assignedPort = "PORTB";
GPIO1.associatedPins[0].assignedPin = "12";
GPIO1.associatedPins[1].$name = "LED_RUN";
GPIO1.associatedPins[1].pin.$assign = "PB14";
"""
    (root / "motor_ctrl.syscfg").write_text(syscfg, encoding="utf-8")


def generate_case_03(base_dir: Path) -> None:
    """Case 03: STM32H743 Power + CAN + SWD Board (SCH<->PCB drift + 5V hazard + SWD reuse)."""
    root = base_dir / "03_stm32h7_power_can_board"
    (root / "sch" / "PowerCAN").mkdir(parents=True, exist_ok=True)
    (root / "pcb").mkdir(parents=True, exist_ok=True)

    b = Esch2Builder("Core", hex16("case03:page1"))
    mcu_pins = [
        ("1", "VDD", -100, 120, 0),
        ("2", "VSS", -100, 100, 0),
        ("11", "PA1", -100, 60, 0),
        ("34", "PA13", 100, 100, 180),
        ("37", "PA14", 100, 80, 180),
        ("61", "PD0", 100, 40, 180),
        ("62", "PD1", 100, 20, 180),
        ("94", "BOOT0", -100, 0, 0),
    ]
    b.register_device("STM32H743VIT6", "STM32H743VIT6", "LQFP-100", mcu_pins)
    b.register_device("C0603", "CL10B104KB8NNNC", "C0603", [("1", "1", 0, 20, 90), ("2", "2", 0, -20, 270)])
    b.register_device("R0603", "0603WAF1002T5E", "R0603", [("1", "1", 0, 20, 90), ("2", "2", 0, -20, 270)])

    ux, uy = 500.0, 400.0
    b.place_component("u1", "STM32H743VIT6", "U1", "STM32H743VIT6", "LQFP-100", "STM32H743VIT6", ux, uy, "C132568", "STM32H743VIT6")
    b.place_component("c1", "C0603", "C1", "CL10B104KB8NNNC", "C0603", "100nF", 220.0, 500.0, "C1591", "CL10B104KB8NNNC")
    # R1 intentionally omits Supplier Part & Manufacturer Part (BOM_MISSING_ATTR)
    b.place_component("r1", "R0603", "R1", "R_10K", "R0603", "10k", 260.0, 380.0)
    b.add_wire("c1_v", [(220.0, 520.0, 220.0, 560.0)], "3V3")
    b.add_wire("c1_g", [(220.0, 480.0, 220.0, 440.0)], "GND")
    b.add_wire("r1_a", [(260.0, 400.0, 400.0, 400.0)], "BOOT0_NET")
    b.add_wire("r1_b", [(260.0, 360.0, 260.0, 320.0)], "GND")

    b.add_wire("vdd", [(ux - 100, uy + 120, ux - 160, uy + 120)], "3V3")
    b.add_wire("vss", [(ux - 100, uy + 100, ux - 160, uy + 100)], "GND")
    # 5V rail wired straight into 3.3V ADC pin PA1 (triggers HW_CROSS_VOLTAGE_HAZARD!)
    b.add_wire("pa1", [(ux - 100, uy + 60, ux - 160, uy + 60)], "VBUS_5V")
    b.add_wire("pa13", [(ux + 100, uy + 100, ux + 180, uy + 100)], "LED_ERR")
    b.add_wire("pa14", [(ux + 100, uy + 80, ux + 180, uy + 80)], "SWCLK")
    b.add_wire("pd0", [(ux + 100, uy + 40, ux + 180, uy + 40)], "FDCAN1_RX")
    b.add_wire("pd1", [(ux + 100, uy + 20, ux + 180, uy + 20)], "FDCAN1_TX")

    (root / "sch" / "PowerCAN" / "Core.esch2").write_bytes(b.build().encode("utf-8"))

    # PCB PAD_NET deliberately holds stale CAN net names (triggers SCH_PCB_PAD_DRIFT!)
    pcb_pads = [
        ("1", "3V3"), ("2", "GND"), ("11", "VBUS_5V"), ("34", "LED_ERR"),
        ("37", "SWCLK"), ("61", "CAN_OLD_RX"), ("62", "CAN_OLD_TX"), ("94", "BOOT0_NET"),
    ]
    pcb_text = build_epcb2(
        hex16("case03:pcb1"),
        [n for _, n in pcb_pads] + ["12V_IN"],
        "U1",
        "STM32H743VIT6",
        pcb_pads,
        board_w_mil=2400.0,
        board_h_mil=1800.0,
    )
    (root / "pcb" / "PowerCAN.epcb2").write_bytes(pcb_text.encode("utf-8"))
    _write_eprj3_index(root, "STM32H7_PowerCAN", "sch/PowerCAN/Core.esch2", "pcb/PowerCAN.epcb2")

    ioc = """#MicroXplorer Configuration settings
Mcu.Family=STM32H7
Mcu.Name=STM32H743VITx
Mcu.Package=LQFP100
Mcu.UserName=STM32H743VIT6
PA1.Signal=ADC1_INP17
PA1.GPIO_Label=VBUS_5V
PA13.Signal=GPIO_Output
PA13.GPIO_Label=LED_ERR
PA14.Signal=SYS_JTCK-SWCLK
PA14.GPIO_Label=SWCLK
PD0.Signal=FDCAN1_RX
PD0.GPIO_Label=FDCAN1_RX
PD1.Signal=FDCAN1_TX
PD1.GPIO_Label=FDCAN1_TX
"""
    (root / "h7_main.ioc").write_text(ioc, encoding="utf-8")


def main() -> None:
    base = Path(__file__).resolve().parent
    generate_case_01(base)
    generate_case_02(base)
    generate_case_03(base)
    print("Generated 3 example .eprj3 projects under", base)


if __name__ == "__main__":
    main()
