# PinBridge 软硬件协同审计报告 — `PinBridge_STM32_LiveDemo`

## 一、工程与芯片概览
- **工程目录**：`D:\JLCProject\projects\PinBridge_STM32_LiveDemo`
- **主控识别**：`U1` / `STM32F103C8T6`
- **固件配置**：`D:\pinbridge\examples\01_stm32f103_usb_i2c\firmware.ioc`
- **统计概览**：器件 `3` 个 · 网络 `13` 条 · 固件引脚 `10` 个（已一致 `8` 个）
- **检出问题**：共 `9` 项 （**HIGH `7`** / **MEDIUM `2`** / LOW `0`）

## 二、审计发现明细
| 级别 | 规则编号 | 位置 | 问题描述 | 修复建议 |
| --- | --- | --- | --- | --- |
| **HIGH** | `PIN_NET_MISMATCH` | `U1.PA10` | 软硬引脚漂移：PA10 网络不一致：U1 引脚 PA10（第 31 脚）在原理图连到 `UART1_TX`，但固件 stm32_ioc 配置为 `UART1_RX`（信号 `USART1_RX`）。 | 核对软硬件分配；若以固件为准，可将网络标签由 `UART1_TX` 同步改为 `UART1_RX`。 |
| **HIGH** | `PIN_NET_MISMATCH` | `U1.PA9` | 软硬引脚漂移：PA9 网络不一致：U1 引脚 PA9（第 30 脚）在原理图连到 `UART1_RX`，但固件 stm32_ioc 配置为 `UART1_TX`（信号 `USART1_TX`）。 | 核对软硬件分配；若以固件为准，可将网络标签由 `UART1_RX` 同步改为 `UART1_TX`。 |
| **HIGH** | `SCH_PCB_PAD_DRIFT` | `U1.PA9` | 原理图与 PCB 焊盘网络不同步：U1.30 (PA9)：原理图 U1.30（PA9）当前网络为 `UART1_RX`，但 PCB `.epcb2` 中 PAD_NET 仍为 `UART1_TX`。 | 在嘉立创EDA PCB 端执行「更新/转换原理图到 PCB」（`PCB_Document.importChanges()`）同步网表后再重跑 PCB DRC。 |
| **HIGH** | `SCH_PCB_PAD_DRIFT` | `U1.PA10` | 原理图与 PCB 焊盘网络不同步：U1.31 (PA10)：原理图 U1.31（PA10）当前网络为 `UART1_TX`，但 PCB `.epcb2` 中 PAD_NET 仍为 `UART1_RX`。 | 在嘉立创EDA PCB 端执行「更新/转换原理图到 PCB」（`PCB_Document.importChanges()`）同步网表后再重跑 PCB DRC。 |
| **HIGH** | `HW_BOOT0_FLOATING` | `U1.BOOT0` | U1 的 BOOT0 引脚悬空：BOOT0 引脚未接入网络，上电可能进入异常启动模式或随机复位。 | 为 BOOT0 增加 10kΩ 下拉电阻到 GND（如需 ISP 下载可配拨码/按键上拉）。 |
| **MEDIUM** | `HW_DECOUPLING_INSUFFICIENT` | `U1` | MCU 电源去耦电容数量偏少（检测到 1 颗 / 4 个 VDD 引脚）：U1 有 4 个 VDD/VDDA 电源引脚，当前仅识别到 1 颗 3.3V-GND 去耦电容。 | 建议每组 VDD/VSS 就近放置 1 颗 100nF (0402/0603) 陶瓷去耦电容，VDDA 单独加 100nF + 1uF 滤波。 |
| **HIGH** | `HW_I2C_NO_PULLUP` | `U1.PB6` | I2C 总线 `I2C1_SCL` 缺少外部上拉电阻：在 `I2C1_SCL` 网络上未检测到连接到 3V3/VDD 的上拉电阻（R*），开漏总线将无法拉高通信。 | 在 `I2C1_SCL` 与 3V3 之间增加 4.7kΩ（或 2.2kΩ 高速）上拉电阻。 |
| **HIGH** | `HW_I2C_NO_PULLUP` | `U1.PB7` | I2C 总线 `I2C1_SDA` 缺少外部上拉电阻：在 `I2C1_SDA` 网络上未检测到连接到 3V3/VDD 的上拉电阻（R*），开漏总线将无法拉高通信。 | 在 `I2C1_SDA` 与 3V3 之间增加 4.7kΩ（或 2.2kΩ 高速）上拉电阻。 |
| **MEDIUM** | `HW_USB_NO_ESD` | `U1.PA11` | USB 差分线缺少 ESD 静电保护器件：检测到 USB 信号网络 USB_DM, USB_DP，未发现 USBLC6/SRV05 等 TVS/ESD 保护芯片。 | 建议在 USB 接口靠近座子处增加低结电容 ESD 保护器件（如 USBLC6-2SC6）并按 90Ω 差分走线。 |

## 三、可自动执行的网络标签同步计划
| 动作 | 引脚 | 原网络 | 目标网络（固件） | 坐标 (10mil) |
| --- | --- | --- | --- | --- |
| `UPDATE_NET_LABEL` | `U1.PA10` | `UART1_TX` | `UART1_RX` | `(670.0, 365.0)` |
| `UPDATE_NET_LABEL` | `U1.PA9` | `UART1_RX` | `UART1_TX` | `(670.0, 355.0)` |

## 四、自动推导的 PCB DRC 规则计划
### NetClass（网络类）
| 网络类名 | 建议线宽 / 间距 (mil) | 包含网络 | 依据 |
| --- | --- | --- | --- |
| `PB_POWER_LOGIC` | `15.0` / `8.0` | `3V3, GND` | MCU 3.3V 逻辑电源与参考地，降低电源阻抗与压降。 |
| `PB_HIGH_SPEED_CLK` | `8.0` / `8.0` | `SPI1_SCK, SWCLK, SWDIO` | 晶振/SPI/调试时钟等高频敏感信号，保持 3W 间距约束。 |
| `PB_ANALOG_SENSE` | `10.0` / `10.0` | `ADC_TEMP` | ADC/采样与模拟基准网络，远离开关电源与高频数字线。 |

### Differential Pairs（差分对）
| 差分对名 | 正 / 负网络 | 目标阻抗 / 线宽 / 间距 | 依据 |
| --- | --- | --- | --- |
| `PB_USB_DIFF90` | `USB_DP` / `USB_DM` | `90Ω` / `6.5mil` / `6.0mil` | USB Full-Speed/High-Speed 差分对，需 90 Ohm 差分阻抗与等长控制。 |
