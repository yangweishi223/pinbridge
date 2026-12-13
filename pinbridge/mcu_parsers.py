from __future__ import annotations

import json
import re
from pathlib import Path

from pinbridge.models import McuConfig, McuPinAssignment


def normalize_mcu_pin_name(raw: str) -> str:
    """Normalize MCU pin names like 'PB3\\ (JTDO/TRACESWO)' or 'PC14-OSC32_IN' -> 'PB3' / 'PC14'."""
    s = raw.replace("\\ ", " ").strip()
    m = re.match(r"^(P[A-K]\d+)(?:[\s/\-(].*)?$", s, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    m2 = re.match(r"^(GPIO\d+)(?:[\s/\-(].*)?$", s, re.IGNORECASE)
    if m2:
        return m2.group(1).upper()
    return s.split()[0].split("/")[0].upper()


def classify_bus_type(signal: str, label: str = "", mode: str = "") -> str:
    blob = f"{signal} {label} {mode}".upper()
    if any(k in blob for k in ("USB_D", "USB_DM", "USB_DP", "USB_OTG", "USB")):
        return "USB"
    if any(k in blob for k in ("FDCAN", "MCAN", "CAN1", "CAN2", "CAN_TX", "CAN_RX", "CANH", "CANL")):
        return "CAN"
    if "I2C" in blob or "_SCL" in blob or "_SDA" in blob:
        return "I2C"
    if "SPI" in blob or "QSPI" in blob:
        return "SPI"
    if "UART" in blob or "USART" in blob or "LPUART" in blob:
        return "UART"
    if any(k in blob for k in ("SWDIO", "SWCLK", "JTMS", "JTCK", "SWD", "JTAG")):
        return "SWD"
    if any(k in blob for k in ("TIM", "PWM", "CCP")):
        return "PWM"
    if "ADC" in blob or "DAC" in blob:
        return "ADC"
    if any(k in blob for k in ("RCC_OSC", "OSC_IN", "OSC_OUT", "HFXIN", "HFXOUT", "LFX")):
        return "CLOCK"
    return "GPIO"


def _extract_peripheral(signal: str) -> str:
    s = signal.strip()
    if "_" in s:
        return s.split("_", 1)[0].upper()
    return s.upper()


def parse_ioc(path: str | Path) -> McuConfig:
    """Parse an STM32CubeMX .ioc configuration file."""
    p = Path(path)
    raw_lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    kv: dict[str, tuple[str, int]] = {}
    for lineno, line in enumerate(raw_lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        kv[k.strip()] = (v.strip(), lineno)

    part_name = (
        kv.get("Mcu.UserName", ("", 0))[0]
        or kv.get("Mcu.Name", ("", 0))[0]
        or "STM32"
    )
    family = kv.get("Mcu.Family", ("STM32", 0))[0]
    package = kv.get("Mcu.Package", ("", 0))[0]

    pin_props: dict[str, dict[str, tuple[str, int]]] = {}
    pin_key_re = re.compile(r"^(.+?)\.(Signal|GPIO_Label|Mode|GPIO_ModeDefaultGPIO)$")
    for key, (val, lineno) in kv.items():
        if key.startswith(("Mcu.", "ProjectManager.", "PCC.", "NVIC.", "RCC.", "SH.", "VP_")):
            continue
        m = pin_key_re.match(key)
        if not m:
            continue
        raw_pin, prop = m.group(1), m.group(2)
        if not re.match(r"^(P[A-K]\d+|NRST|BOOT\d)", raw_pin.replace("\\ ", " "), re.IGNORECASE):
            continue
        norm = normalize_mcu_pin_name(raw_pin)
        pin_props.setdefault(norm, {})[prop] = (val, lineno)

    pins: dict[str, McuPinAssignment] = {}
    for pin_name, props in sorted(pin_props.items()):
        signal, lineno = props.get("Signal", ("", 0))
        label = props.get("GPIO_Label", ("", 0))[0]
        mode = props.get("Mode", ("", 0))[0] or props.get("GPIO_ModeDefaultGPIO", ("", 0))[0]
        if not signal and not label:
            continue
        pins[pin_name] = McuPinAssignment(
            pin_name=pin_name,
            signal=signal or label,
            user_label=label,
            mode=mode,
            peripheral=_extract_peripheral(signal or label),
            bus_type=classify_bus_type(signal, label, mode),
            source_line=lineno,
        )

    return McuConfig(
        source_path=str(p),
        source_format="stm32_ioc",
        part_name=part_name,
        family=family,
        package=package,
        vdd_nominal_v=3.3,
        pins=pins,
    )


def parse_syscfg(path: str | Path) -> McuConfig:
    """Parse a TI SysConfig .syscfg file (e.g. MSPM0G3519 / MSPM0G3507)."""
    p = Path(path)
    text = p.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    dev_m = re.search(r'--device\s+"([^"]+)"', text)
    pkg_m = re.search(r'--package\s+"([^"]+)"', text)
    part_name = dev_m.group(1) if dev_m else "MSPM0"
    package = pkg_m.group(1) if pkg_m else ""
    family = "MSPM0" if "MSPM0" in part_name.upper() else "TI_MCU"

    # Track module types & friendly instance names
    inst_module: dict[str, str] = {}
    inst_name: dict[str, str] = {}
    inst_periph: dict[str, str] = {}
    gpio_pin_names: dict[tuple[str, str], str] = {}
    gpio_pin_ports: dict[tuple[str, str], str] = {}
    gpio_pin_nums: dict[tuple[str, str], str] = {}
    gpio_pin_lines: dict[tuple[str, str], int] = {}

    pins: dict[str, McuPinAssignment] = {}

    mod_var_re = re.compile(r'const\s+(\w+)\s*=\s*scripting\.addModule\("([^"]+)"\)')
    inst_add_re = re.compile(r"const\s+(\w+)\s*=\s*(\w+)\.addInstance\(\)")
    name_re = re.compile(r'^(\w+)\.\$name\s*=\s*"([^"]+)"')
    periph_re = re.compile(r'^(\w+)\.peripheral\.\$assign\s*=\s*"([^"]+)"')
    periph_pin_re = re.compile(r'^(\w+)\.peripheral\.(\w+)\.\$assign\s*=\s*"([^"]+)"')
    assoc_name_re = re.compile(r'^(\w+)\.associatedPins\[(\d+)\]\.\$name\s*=\s*"([^"]+)"')
    assoc_pin_assign_re = re.compile(r'^(\w+)\.associatedPins\[(\d+)\]\.pin\.\$assign\s*=\s*"([^"]+)"')
    assoc_port_re = re.compile(r'^(\w+)\.associatedPins\[(\d+)\]\.assignedPort\s*=\s*"([^"]+)"')
    assoc_pin_num_re = re.compile(r'^(\w+)\.associatedPins\[(\d+)\]\.assignedPin\s*=\s*"([^"]+)"')

    var_to_module_path: dict[str, str] = {}
    periph_assignments: list[tuple[str, str, str, int]] = []
    assoc_direct_pins: dict[tuple[str, str], tuple[str, int]] = {}

    for lineno, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if m := mod_var_re.search(line):
            var_to_module_path[m.group(1)] = m.group(2)
        elif m := inst_add_re.search(line):
            inst_module[m.group(1)] = var_to_module_path.get(m.group(2), m.group(2))
        elif m := name_re.match(line):
            inst_name[m.group(1)] = m.group(2)
        elif m := periph_re.match(line):
            inst_periph[m.group(1)] = m.group(2)
        elif m := periph_pin_re.match(line):
            periph_assignments.append((m.group(1), m.group(2), m.group(3), lineno))
        elif m := assoc_name_re.match(line):
            gpio_pin_names[(m.group(1), m.group(2))] = m.group(3)
            gpio_pin_lines[(m.group(1), m.group(2))] = lineno
        elif m := assoc_pin_assign_re.match(line):
            assoc_direct_pins[(m.group(1), m.group(2))] = (m.group(3), lineno)
        elif m := assoc_port_re.match(line):
            gpio_pin_ports[(m.group(1), m.group(2))] = m.group(3)
        elif m := assoc_pin_num_re.match(line):
            gpio_pin_nums[(m.group(1), m.group(2))] = m.group(3)
            gpio_pin_lines.setdefault((m.group(1), m.group(2)), lineno)

    for inst, sig_pin, raw_pin, lineno in periph_assignments:
        norm_pin = normalize_mcu_pin_name(raw_pin)
        friendly = inst_name.get(inst, inst)
        periph = inst_periph.get(inst, friendly)
        mod_path = inst_module.get(inst, "")
        sig_short = re.sub(r"Pin$", "", sig_pin).upper()
        signal = f"{periph}_{sig_short}".upper()
        user_label = f"{friendly}_{sig_short}".upper() if friendly != periph else signal
        pins[norm_pin] = McuPinAssignment(
            pin_name=norm_pin,
            signal=signal,
            user_label=user_label,
            mode=mod_path.rsplit("/", 1)[-1] if "/" in mod_path else mod_path,
            peripheral=periph.upper(),
            bus_type=classify_bus_type(signal, user_label, mod_path),
            source_line=lineno,
        )

    for key, label in gpio_pin_names.items():
        if key in assoc_direct_pins:
            raw_pin, lineno = assoc_direct_pins[key]
            norm_pin = normalize_mcu_pin_name(raw_pin)
        elif key in gpio_pin_ports and key in gpio_pin_nums:
            port = gpio_pin_ports[key].upper().replace("PORT", "P")
            norm_pin = f"{port}{gpio_pin_nums[key]}"
            lineno = gpio_pin_lines.get(key, 0)
        else:
            continue
        pins[norm_pin] = McuPinAssignment(
            pin_name=norm_pin,
            signal=f"GPIO_{label}".upper(),
            user_label=label,
            mode="GPIO",
            peripheral="GPIO",
            bus_type=classify_bus_type(label, label, "GPIO"),
            source_line=lineno,
        )

    return McuConfig(
        source_path=str(p),
        source_format="ti_syscfg",
        part_name=part_name,
        family=family,
        package=package,
        vdd_nominal_v=3.3,
        pins=pins,
    )


def parse_mcu_json(path: str | Path) -> McuConfig:
    """Parse generic JSON MCU pin specification."""
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    pins: dict[str, McuPinAssignment] = {}
    for idx, item in enumerate(data.get("pins", []), 1):
        norm = normalize_mcu_pin_name(item["pin"])
        sig = item.get("signal", item.get("label", ""))
        lbl = item.get("label", "")
        mode = item.get("mode", "")
        pins[norm] = McuPinAssignment(
            pin_name=norm,
            signal=sig,
            user_label=lbl,
            mode=mode,
            peripheral=_extract_peripheral(sig or lbl),
            bus_type=item.get("bus_type") or classify_bus_type(sig, lbl, mode),
            source_line=idx,
            voltage_tolerant_5v=bool(item.get("voltage_tolerant_5v", False)),
        )
    return McuConfig(
        source_path=str(p),
        source_format="json",
        part_name=data.get("part_name", "MCU"),
        family=data.get("family", ""),
        package=data.get("package", ""),
        vdd_nominal_v=float(data.get("vdd_nominal_v", 3.3)),
        pins=pins,
    )


def load_mcu_config(path: str | Path) -> McuConfig:
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".ioc":
        return parse_ioc(p)
    if ext == ".syscfg":
        return parse_syscfg(p)
    if ext == ".json":
        return parse_mcu_json(p)
    raise ValueError(f"Unsupported MCU config format: {p.suffix} (supported: .ioc, .syscfg, .json)")
