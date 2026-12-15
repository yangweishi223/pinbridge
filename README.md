# PinBridge v0.2.0

**面向 MCU 开发的嘉立创EDA软硬件双向协同优化、立创基础库自愈与工艺联动 Agent**（嘉立创EDA「AI驱动硬件开发工具生态热身赛」AI Agent 赛道参赛项目）。

PinBridge 基于嘉立创EDA专业版 `v4.1.128` 官方 CLI（`lceda-pro`）与 `.eprj3` 文件夹化工程格式，构建了 **4 项高辨识度核心能力** + **9 个标准 MCP 工具**（纯 Python 3.10+ 标准库，零第三方依赖）：

1. **方向 A · PCB 飞线驱动的软硬双向引脚最优重映射求解器（`solve-pins` / `pinbridge_solve_pins`）**
   - 直接解析 `.epcb2` 封装焊盘真实物理坐标（与实机 `PCB_Document.getRatlines()` 亚 mil 级对齐），结合 **STM32F103 / TI MSPM0G3519 / STM32H743** 芯片外设复用矩阵（AF Table），用分支定界算法自动消除 PCB 飞线跨芯片大交叉；
   - **真正双向回写**：硬件侧一键改原理图引脚并同步 PCB，固件侧自动生成优化后的 `.ioc` 补丁、可直接编译的 C 头文件 `pinbridge_pins.h` 及前后对比矢量图 `ratnest_before_after.svg`。
2. **方向 B · 立创 SMT 基础库原理图缺件自动补画引擎（`auto-heal` / `pinbridge_auto_heal`）**
   - 检出 `I2C` 缺上拉、`BOOT0`/`NRST` 悬空、`VDD` 去耦电容不足、`USB` 缺 ESD 后，不再只画红圈提醒——自动按验证过的立创商城 **SMT 基础库** 料号（`C23162` 4.7kΩ、`C25804` 10kΩ、`C14663` 100nF，实时读 `JLCPCB Part Class` 核算换料费节省）与 `C7519`（USBLC6-2SC6），调用 `LIB_Device.getByLcscIds` + `SCH_PrimitiveComponent.create` + `SCH_PrimitiveWire.create` 在原理图空闲区自动放件、编位号、连线并经 `SCH_Drc` 复验。
3. **方向 C · 嘉立创标准叠层阻抗联动 + 完整 `PCB_Drc` 物理规则实写与 DFM 预检（`stackup-dfm` / `pinbridge_jlc_stackup_dfm`）**
   - 内置嘉立创官方 2/4/6 层标准叠层阻抗参数（`JLC02161H`、`JLC04161H-7628`、`JLC04161H-3313`、`JLC06161H-3313`）与 IPC-2152 载流线宽计算，不仅建 NetClass/差分对/等长组（`createEqualLengthNetGroup`），还直接写入 `PCB_Drc.overwriteCurrentRuleConfiguration()` 与 `overwriteNetRules()` 绑定真实 mm/mil 线宽与 90Ω/120Ω 差分宽度/间距，并执行 100×100mm 免费打样与立创 C 编号覆盖率预检。
4. **方向 D · 芯片数据手册 PDF → 可执行电路规则编译器（`compile-datasheet` / `pinbridge_compile_datasheet`）**
   - 零依赖解析任意芯片/传感器 PDF 数据手册（内置 `FlateDecode` 流解析），自动抽取耐压、去耦、总线上下拉、Strap 引脚、ESD 与差分阻抗约束并保留原文溯源摘录，编译为标准 JSON 规则包直接接入审计与自动补画流程。

---

## 嘉立创EDA专业版 `v4.1.128` 实机无头验证前后对比（PinBridge v2）

在立创系统库真实器件（`STM32F103C8T6 / C8734` + `C14663` + 3 颗 `PZ254V-11-02P / C492401` 外设排针）构建的实机示范板 `PinBridge_V2_LiveShowcase` 上，通过 `python scripts/run_v2_live_showcase.py` 全程无头跑通 **D → A → B → C** 全链路（完整日志见 [docs/evidence/](docs/evidence/)）：

### 1. 方向 A：PCB 飞线驱动软硬双向引脚求解（交叉数 `5 -> 0`，降幅 100%；总飞线长 `2626.5 -> 1077.5 mil`，缩短 59.0%）

| 优化前（初始引脚跨芯片大交叉） | 优化后（PinBridge AF 求解实时回写 PCB） |
| :---: | :---: |
| ![优化前PCB飞线](docs/evidence/v2_ratnest_before.png) | ![优化后PCB飞线](docs/evidence/v2_ratnest_after.png) |

> 同步产出的双向固件与可视化产物：[v2_ratnest_comparison.svg](docs/evidence/v2_ratnest_comparison.svg)、[v2_pinbridge_pins.h](docs/evidence/v2_pinbridge_pins.h)、[v2_firmware_optimized.ioc](docs/evidence/v2_firmware_optimized.ioc)（`UART1: PA9/10 -> PB6/7`、`I2C1: PB6/7 -> PB10/11`、`SPI1: PA5/7 -> PB13/15`）。

### 2. 方向 B & C & D：手册编译 + 立创基础库 7 颗器件实机自动补画 + 嘉立创叠层完整 `PCB_Drc` 物理规则实写

| 原理图自动补画后（`R1..R3`/`C2..C4`/`D1`，硬件隐患 `5 -> 0`、手册隐患 `4 -> 0`、`SCH_Drc` 0 Error） | 嘉立创 `JLC04161H-7628` 完整 `PCB_Drc` 物理规则实写与回读 |
| :---: | :---: |
| ![自动补画后原理图](docs/evidence/v2_after_auto_heal.png) | ![完整PCB规则与DRC](docs/evidence/v2_pcb_full_drc.png) |

- **实机验证关键数据**：
  - 方向 D（PDF 规则编译）：从 [STM32F103_Peripheral_Design_Note.pdf](examples/datasheets/STM32F103_Peripheral_Design_Note.pdf) 抽取 8 条原文约束，编译 [v2_compiled_rulepack.json](docs/evidence/v2_compiled_rulepack.json)，检出 4 项 `DS_*` 隐患并在补画后降至 0。
  - 方向 B（立创基础库自愈）：实机放置并连线 7 颗真实器件（`C23162`×2、`C25804`×1、`C14663`×3、`C7519`×1），基础库料号占比 **3/4（75%）**，预计节省 SMT 换料费 **¥60**，`P1.esch2` 通过严格 `lceda-pro format validate`（0 Error）。
  - 方向 C（嘉立创叠层 DRC 实写）：`overwriteCurrentRuleConfiguration` 与 `overwriteNetRules` 均返回 `true`，实时回读确认 `PB_POWER_LOGIC -> PB_POWER_LOGIC_TRK (0.3048mm)`、`PB_HIGH_SPEED_CLK -> PB_HIGH_SPEED_CLK_TRK (0.2032mm)`、`PB_USB_DIFF90_JLC04161H-7628 (0.1575mm / 0.1524mm)` 与等长组 `PB_USB_DIFF90_EQLEN` 已持久化生效。

### 3. 基础闭环：画布彩色打标 + 源数据标签同步对比（`run_live_e2e.py`）

| 同步前原理图画布打标 | 同步后原理图（标定清除 + `PA9/PA10` 修正） | PCB 规则下发与实时 DRC |
| :---: | :---: | :---: |
| ![同步前画布打标](docs/evidence/before_markers.png) | ![同步后原理图](docs/evidence/after_sync.png) | ![PCB规则与DRC](docs/evidence/pcb_rules.png) |

---

## 快速开始

```powershell
# 1. 检测本机嘉立创EDA专业版 CLI 与运行模式
python -m pinbridge doctor

# 2. 官方 format validate 校验全部 3 套测试工程
python -m pinbridge validate examples/01_stm32f103_usb_i2c
python -m pinbridge validate examples/02_mspm0g3519_motor_ctrl
python -m pinbridge validate examples/03_stm32h7_power_can_board

# 3. 方向 D：编译芯片数据手册 PDF 为可执行规则包，并联合审计工程
python -m pinbridge compile-datasheet examples/datasheets/STM32F103_Peripheral_Design_Note.pdf --out .pinbridge-artifacts/stm32.rules.json --audit-project examples/01_stm32f103_usb_i2c

# 4. 方向 A：PCB 飞线驱动的软硬双向引脚最优重映射求解（输出 SVG + pinbridge_pins.h + 优化 .ioc + 重映射 JS）
python -m pinbridge solve-pins D:\JLCProject\projects\PinBridge_V2_LiveShowcase --mcu examples/01_stm32f103_usb_i2c/firmware.ioc --out-dir .pinbridge-artifacts/solve_out

# 5. 方向 B：生成/执行立创基础库原理图缺件自动补画（加 --live 在半离线客户端实机放件连线）
python -m pinbridge auto-heal examples/01_stm32f103_usb_i2c --mcu examples/01_stm32f103_usb_i2c/firmware.ioc --out-dir .pinbridge-artifacts/heal_out

# 6. 方向 C：嘉立创标准叠层阻抗联动 + IPC-2152 载流计算 + DFM 预检
python -m pinbridge stackup-dfm examples/01_stm32f103_usb_i2c --mcu examples/01_stm32f103_usb_i2c/firmware.ioc --stackup JLC04161H-7628

# 7. 启动标准 MCP stdio 服务（暴露 9 个工具，供 Antigravity / Claude Code / Codex 调用）
python -m pinbridge mcp

# 8. 运行全量 15 项自动化单元测试与 CLI/MCP 集成测试
python -m unittest discover -s tests -v

# 9. 在嘉立创EDA专业版半离线模式下无头复现 v2 四大能力全链路实机演示
python scripts/run_v2_live_showcase.py
```

## 目录说明
- `pinbridge/`：核心解析器（`eprj3_parser`、`mcu_parsers`）、体检引擎（`audit_engine`）、**AF 复用矩阵与飞线重映射求解器（`af_tables`、`pin_solver`）**、**立创基础库自愈引擎（`auto_heal`）**、**嘉立创叠层与 DFM 引擎（`jlc_stackup`）**、**PDF 手册规则编译器（`datasheet_compiler`）**、CLI 桥接、JS 生成器与 9 工具 MCP Server。
- `examples/`：3 套完整 `.eprj3` 工程 + 可复现示例芯片数据手册 PDF（`examples/datasheets/`）。
- `scripts/`：`run_live_e2e.py`（基础闭环）与 `run_v2_live_showcase.py`（v2 四大核心能力无头全链路实机演示）。
- `docs/`：[立项申报稿](docs/PROPOSAL.md)、[目标验收表](docs/ACCEPTANCE.md)、[架构说明](docs/ARCHITECTURE.md) 与 [实机证据目录](docs/evidence/)。
- `SKILL.md`：AI Agent 通用技能说明。
