"""Datasheet-accurate MCU Alternate Function (AF) Pin-Mux tables for PinBridge Co-Solver."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PeripheralOption:
    """One valid MCU pin-mux assignment for a peripheral bus group."""

    option_id: str
    peripheral: str  # e.g. "USART1", "USART2", "I2C1", "SPI1", "ADC1", "TIM2"
    role_to_pin: dict[str, str]  # e.g. {"TX": "PA9", "RX": "PA10"}
    role_to_signal: dict[str, str]  # e.g. {"TX": "USART1_TX", "RX": "USART1_RX"}
    remap_note: str = ""  # e.g. "AFIO_MAPR.USART1_REMAP=1"


@dataclass(frozen=True)
class McuPinMuxSpec:
    family_key: str
    match_tokens: tuple[str, ...]
    package: str
    locked_pins: frozenset[str]
    swd_pins: frozenset[str]
    bus_options: dict[str, list[PeripheralOption]] = field(default_factory=dict)
    adc_pins: tuple[str, ...] = ()
    gpio_pins: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# 1. STM32F103C8T6 / STM32F103CBT6 (LQFP-48) — ST DS5319 Table 5 Pin Definitions
# ---------------------------------------------------------------------------
STM32F103_LQFP48 = McuPinMuxSpec(
    family_key="STM32F103_LQFP48",
    match_tokens=("STM32F103C8", "STM32F103CB", "STM32F103C6", "STM32F103"),
    package="LQFP48",
    locked_pins=frozenset(
        {
            "VBAT",
            "PC13",
            "PC14",
            "PC15",
            "PD0",
            "PD1",
            "NRST",
            "VSSA",
            "VDDA",
            "VSS_1",
            "VDD_1",
            "VSS_2",
            "VDD_2",
            "VSS_3",
            "VDD_3",
            "BOOT0",
            "PA11",  # USB_DM (fixed)
            "PA12",  # USB_DP (fixed)
            "PA13",  # SWDIO
            "PA14",  # SWCLK
        }
    ),
    swd_pins=frozenset({"PA13", "PA14"}),
    bus_options={
        "UART": [
            PeripheralOption(
                option_id="USART1_DEFAULT",
                peripheral="USART1",
                role_to_pin={"TX": "PA9", "RX": "PA10"},
                role_to_signal={"TX": "USART1_TX", "RX": "USART1_RX"},
                remap_note="USART1 默认映射 (PA9/PA10)",
            ),
            PeripheralOption(
                option_id="USART1_REMAP",
                peripheral="USART1",
                role_to_pin={"TX": "PB6", "RX": "PB7"},
                role_to_signal={"TX": "USART1_TX", "RX": "USART1_RX"},
                remap_note="开启 AFIO_MAPR.USART1_REMAP=1 (PB6/PB7)",
            ),
            PeripheralOption(
                option_id="USART2_DEFAULT",
                peripheral="USART2",
                role_to_pin={"TX": "PA2", "RX": "PA3"},
                role_to_signal={"TX": "USART2_TX", "RX": "USART2_RX"},
                remap_note="切换至 USART2 (PA2/PA3，芯片左侧)",
            ),
            PeripheralOption(
                option_id="USART3_DEFAULT",
                peripheral="USART3",
                role_to_pin={"TX": "PB10", "RX": "PB11"},
                role_to_signal={"TX": "USART3_TX", "RX": "USART3_RX"},
                remap_note="切换至 USART3 (PB10/PB11，芯片底侧)",
            ),
        ],
        "I2C": [
            PeripheralOption(
                option_id="I2C1_DEFAULT",
                peripheral="I2C1",
                role_to_pin={"SCL": "PB6", "SDA": "PB7"},
                role_to_signal={"SCL": "I2C1_SCL", "SDA": "I2C1_SDA"},
                remap_note="I2C1 默认映射 (PB6/PB7，芯片右侧上方)",
            ),
            PeripheralOption(
                option_id="I2C1_REMAP",
                peripheral="I2C1",
                role_to_pin={"SCL": "PB8", "SDA": "PB9"},
                role_to_signal={"SCL": "I2C1_SCL", "SDA": "I2C1_SDA"},
                remap_note="开启 AFIO_MAPR.I2C1_REMAP=1 (PB8/PB9，芯片顶侧)",
            ),
            PeripheralOption(
                option_id="I2C2_DEFAULT",
                peripheral="I2C2",
                role_to_pin={"SCL": "PB10", "SDA": "PB11"},
                role_to_signal={"SCL": "I2C2_SCL", "SDA": "I2C2_SDA"},
                remap_note="切换至 I2C2 (PB10/PB11，芯片底侧)",
            ),
        ],
        "SPI": [
            PeripheralOption(
                option_id="SPI1_DEFAULT",
                peripheral="SPI1",
                role_to_pin={"SCK": "PA5", "MISO": "PA6", "MOSI": "PA7"},
                role_to_signal={"SCK": "SPI1_SCK", "MISO": "SPI1_MISO", "MOSI": "SPI1_MOSI"},
                remap_note="SPI1 默认映射 (PA5/PA6/PA7，芯片左侧)",
            ),
            PeripheralOption(
                option_id="SPI1_REMAP",
                peripheral="SPI1",
                role_to_pin={"SCK": "PB3", "MISO": "PB4", "MOSI": "PB5"},
                role_to_signal={"SCK": "SPI1_SCK", "MISO": "SPI1_MISO", "MOSI": "SPI1_MOSI"},
                remap_note="开启 AFIO_MAPR.SPI1_REMAP=1 (PB3/PB4/PB5，芯片顶侧)",
            ),
            PeripheralOption(
                option_id="SPI2_DEFAULT",
                peripheral="SPI2",
                role_to_pin={"SCK": "PB13", "MISO": "PB14", "MOSI": "PB15"},
                role_to_signal={"SCK": "SPI2_SCK", "MISO": "SPI2_MISO", "MOSI": "SPI2_MOSI"},
                remap_note="切换至 SPI2 (PB13/PB14/PB15，芯片右侧下方)",
            ),
        ],
    },
    adc_pins=("PA0", "PA1", "PA2", "PA3", "PA4", "PA5", "PA6", "PA7", "PB0", "PB1"),
    gpio_pins=(
        "PA0",
        "PA1",
        "PA2",
        "PA3",
        "PA4",
        "PA5",
        "PA6",
        "PA7",
        "PA8",
        "PA9",
        "PA10",
        "PA15",
        "PB0",
        "PB1",
        "PB3",
        "PB4",
        "PB5",
        "PB6",
        "PB7",
        "PB8",
        "PB9",
        "PB10",
        "PB11",
        "PB12",
        "PB13",
        "PB14",
        "PB15",
    ),
)


# ---------------------------------------------------------------------------
# 2. TI MSPM0G3519 / MSPM0G3507 (LQFP-64/100) — TI SLAS** Pin Attributes
# ---------------------------------------------------------------------------
MSPM0G3519_SPEC = McuPinMuxSpec(
    family_key="MSPM0G3519",
    match_tokens=("MSPM0G3519", "MSPM0G3507", "MSPM0G"),
    package="LQFP64",
    locked_pins=frozenset({"NRST", "VDD", "VSS", "VDDA", "VSSA", "PA19", "PA20"}),
    swd_pins=frozenset({"PA19", "PA20"}),
    bus_options={
        "UART": [
            PeripheralOption(
                option_id="UART0_PA10_PA11",
                peripheral="UART0",
                role_to_pin={"TX": "PA10", "RX": "PA11"},
                role_to_signal={"TX": "UART0_TX", "RX": "UART0_RX"},
                remap_note="MSPM0 UART0 IOMUX (PA10/PA11)",
            ),
            PeripheralOption(
                option_id="UART1_PA8_PA9",
                peripheral="UART1",
                role_to_pin={"TX": "PA8", "RX": "PA9"},
                role_to_signal={"TX": "UART1_TX", "RX": "UART1_RX"},
                remap_note="MSPM0 UART1 IOMUX (PA8/PA9)",
            ),
            PeripheralOption(
                option_id="UART2_PB15_PB16",
                peripheral="UART2",
                role_to_pin={"TX": "PB15", "RX": "PB16"},
                role_to_signal={"TX": "UART2_TX", "RX": "UART2_RX"},
                remap_note="MSPM0 UART2 IOMUX (PB15/PB16)",
            ),
        ],
        "I2C": [
            PeripheralOption(
                option_id="I2C0_PA0_PA1",
                peripheral="I2C0",
                role_to_pin={"SDA": "PA0", "SCL": "PA1"},
                role_to_signal={"SDA": "I2C0_SDA", "SCL": "I2C0_SCL"},
                remap_note="MSPM0 I2C0 (PA0/PA1，5V容忍开漏)",
            ),
            PeripheralOption(
                option_id="I2C1_PB2_PB3",
                peripheral="I2C1",
                role_to_pin={"SCL": "PB2", "SDA": "PB3"},
                role_to_signal={"SCL": "I2C1_SCL", "SDA": "I2C1_SDA"},
                remap_note="MSPM0 I2C1 (PB2/PB3)",
            ),
        ],
        "SPI": [
            PeripheralOption(
                option_id="SPI0_PA12_PA13_PA14",
                peripheral="SPI0",
                role_to_pin={"SCK": "PA12", "MISO": "PA13", "MOSI": "PA14"},
                role_to_signal={"SCK": "SPI0_SCLK", "MISO": "SPI0_POCI", "MOSI": "SPI0_PICO"},
                remap_note="MSPM0 SPI0 (PA12/PA13/PA14)",
            ),
            PeripheralOption(
                option_id="SPI1_PB9_PB7_PB8",
                peripheral="SPI1",
                role_to_pin={"SCK": "PB9", "MISO": "PB7", "MOSI": "PB8"},
                role_to_signal={"SCK": "SPI1_SCLK", "MISO": "SPI1_POCI", "MOSI": "SPI1_PICO"},
                remap_note="MSPM0 SPI1 (PB9/PB7/PB8)",
            ),
        ],
        "PWM": [
            PeripheralOption(
                option_id="TIMA0_PA0_PA1",
                peripheral="TIMA0",
                role_to_pin={"CH0": "PA0", "CH1": "PA1"},
                role_to_signal={"CH0": "TIMA0_C0", "CH1": "TIMA0_C1"},
                remap_note="MSPM0 TIMA0 PWM (PA0/PA1)",
            ),
            PeripheralOption(
                option_id="TIMA0_PB8_PB12",
                peripheral="TIMA0",
                role_to_pin={"CH0": "PB8", "CH1": "PB12"},
                role_to_signal={"CH0": "TIMA0_C0", "CH1": "TIMA0_C1"},
                remap_note="MSPM0 TIMA0 PWM (PB8/PB12)",
            ),
        ],
    },
    adc_pins=("PA27", "PA26", "PA25", "PA24", "PB24", "PB25", "PA15", "PA16"),
    gpio_pins=(
        "PA0",
        "PA1",
        "PA8",
        "PA9",
        "PA10",
        "PA11",
        "PA12",
        "PA13",
        "PA14",
        "PA15",
        "PA16",
        "PA24",
        "PA25",
        "PA26",
        "PA27",
        "PB2",
        "PB3",
        "PB7",
        "PB8",
        "PB9",
        "PB12",
        "PB15",
        "PB16",
        "PB24",
        "PB25",
    ),
)


# ---------------------------------------------------------------------------
# 3. STM32H743 (LQFP-100 / LQFP-144) subset
# ---------------------------------------------------------------------------
STM32H743_SPEC = McuPinMuxSpec(
    family_key="STM32H743",
    match_tokens=("STM32H743", "STM32H750", "STM32H7"),
    package="LQFP100",
    locked_pins=frozenset({"NRST", "BOOT0", "PA11", "PA12", "PA13", "PA14"}),
    swd_pins=frozenset({"PA13", "PA14"}),
    bus_options={
        "UART": [
            PeripheralOption(
                option_id="USART1_PA9_PA10",
                peripheral="USART1",
                role_to_pin={"TX": "PA9", "RX": "PA10"},
                role_to_signal={"TX": "USART1_TX", "RX": "USART1_RX"},
                remap_note="USART1 AF7 (PA9/PA10)",
            ),
            PeripheralOption(
                option_id="USART1_PB6_PB7",
                peripheral="USART1",
                role_to_pin={"TX": "PB6", "RX": "PB7"},
                role_to_signal={"TX": "USART1_TX", "RX": "USART1_RX"},
                remap_note="USART1 AF7 (PB6/PB7)",
            ),
            PeripheralOption(
                option_id="USART2_PD5_PD6",
                peripheral="USART2",
                role_to_pin={"TX": "PD5", "RX": "PD6"},
                role_to_signal={"TX": "USART2_TX", "RX": "USART2_RX"},
                remap_note="USART2 AF7 (PD5/PD6)",
            ),
        ],
        "I2C": [
            PeripheralOption(
                option_id="I2C1_PB6_PB7",
                peripheral="I2C1",
                role_to_pin={"SCL": "PB6", "SDA": "PB7"},
                role_to_signal={"SCL": "I2C1_SCL", "SDA": "I2C1_SDA"},
                remap_note="I2C1 AF4 (PB6/PB7)",
            ),
            PeripheralOption(
                option_id="I2C1_PB8_PB9",
                peripheral="I2C1",
                role_to_pin={"SCL": "PB8", "SDA": "PB9"},
                role_to_signal={"SCL": "I2C1_SCL", "SDA": "I2C1_SDA"},
                remap_note="I2C1 AF4 (PB8/PB9)",
            ),
        ],
        "SPI": [
            PeripheralOption(
                option_id="SPI1_PA5_PA6_PA7",
                peripheral="SPI1",
                role_to_pin={"SCK": "PA5", "MISO": "PA6", "MOSI": "PA7"},
                role_to_signal={"SCK": "SPI1_SCK", "MISO": "SPI1_MISO", "MOSI": "SPI1_MOSI"},
                remap_note="SPI1 AF5 (PA5/PA6/PA7)",
            ),
            PeripheralOption(
                option_id="SPI2_PB13_PB14_PB15",
                peripheral="SPI2",
                role_to_pin={"SCK": "PB13", "MISO": "PB14", "MOSI": "PB15"},
                role_to_signal={"SCK": "SPI2_SCK", "MISO": "SPI2_MISO", "MOSI": "SPI2_MOSI"},
                remap_note="SPI2 AF5 (PB13/PB14/PB15)",
            ),
        ],
    },
    adc_pins=("PA0", "PA1", "PA2", "PA3", "PA4", "PA5", "PA6", "PA7", "PB0", "PB1", "PC0", "PC1"),
    gpio_pins=("PA0", "PA1", "PA2", "PA3", "PA4", "PA5", "PA6", "PA7", "PA8", "PA9", "PA10", "PB6", "PB7", "PB8", "PB9"),
)

ALL_MCU_SPECS: tuple[McuPinMuxSpec, ...] = (
    STM32F103_LQFP48,
    MSPM0G3519_SPEC,
    STM32H743_SPEC,
)


def lookup_mcu_pinmux(part_name: str) -> McuPinMuxSpec | None:
    up = (part_name or "").upper()
    for spec in ALL_MCU_SPECS:
        if any(tok in up for tok in spec.match_tokens):
            return spec
    return None
