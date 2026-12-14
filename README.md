# PinBridge

**面向 MCU 开发的嘉立创EDA软硬件协同闭环 Agent 与规则引擎**（嘉立创EDA「AI驱动硬件开发工具生态热身赛」参赛项目）。

PinBridge 将固件引脚配置（STM32CubeMX `.ioc` / TI SysConfig `.syscfg`）与嘉立创EDA专业版新工程格式（`.eprj3`）及官方 CLI（`lceda-pro`）打通，实现：
1. **软硬引脚双向审计与安全同步**：自动检出 MCU 引脚复用漂移、网络标签错位、悬空脚与原理图↔PCB 焊盘网络不一致，并支持离线 `.esch2` 安全修补（经 `lceda-pro format validate` 强门禁校验）或在线 `SCH_Source*` CLI 同步。
2. **确定性 MCU 硬件体检规则库**：结合外设语义自动核查 `BOOT0`/`NRST`、SWD 调试口、电源去耦电容、`I2C` 上拉电阻、`USB`/`CAN` ESD 保护与 3.3V/5V 跨压直连风险。
3. **画布可视化打标与 PCB DRC 规则自动下发**：生成并调用 EasyEDA Pro `v4.1.128` 扩展 API 脚本，通过 `DMT_EditorControl.generateIndicatorMarkers()` 在画布上直接标出问题器件与引脚，并通过 `PCB_Drc` 自动创建电源 NetClass、USB/CAN 差分对与规则配置。
4. **零依赖跨客户端 AI 接入**：自带 `SKILL.md` 与标准 JSON-RPC 2.0 `stdio` MCP Server，兼容 Antigravity、Claude Code、Codex，纯 Python 3.10+ 标准库即可运行。

## 快速开始

```powershell
# 1. 检测本机嘉立创EDA专业版 CLI
python -m pinbridge doctor

# 2. 用官方 format validate 校验全部 3 套测试工程
python -m pinbridge validate examples/01_stm32f103_usb_i2c
python -m pinbridge validate examples/02_mspm0g3519_motor_ctrl
python -m pinbridge validate examples/03_stm32h7_power_can_board

# 3. 执行软硬协同审计 + PCB 规则推导（输出 Markdown 报告与 JSON）
python -m pinbridge audit examples/01_stm32f103_usb_i2c --mcu examples/01_stm32f103_usb_i2c/firmware.ioc
python -m pinbridge audit examples/02_mspm0g3519_motor_ctrl --mcu examples/02_mspm0g3519_motor_ctrl/motor_ctrl.syscfg
python -m pinbridge audit examples/03_stm32h7_power_can_board --mcu examples/03_stm32h7_power_can_board/h7_main.ioc

# 4. 生成同步补丁并在副本上验证闭环（同步后自动走官方 format validate 校验）
python -m pinbridge sync examples/01_stm32f103_usb_i2c --mcu examples/01_stm32f103_usb_i2c/firmware.ioc --out-dir .pinbridge-artifacts/fixed_01

# 5. 生成 EasyEDA Pro 画布打标 + PCB 规则下发 JS 脚本（半离线模式可直接 --live 注入执行）
python -m pinbridge eda-script examples/01_stm32f103_usb_i2c --mcu examples/01_stm32f103_usb_i2c/firmware.ioc --out-dir .pinbridge-artifacts/scripts_01

# 6. 启动标准 MCP stdio 服务（供 Antigravity / Claude Code / Codex 调用）
python -m pinbridge mcp

# 7. 运行全量自动化单元测试与 CLI 集成测试
python -m unittest discover -s tests -v

# 8. 在嘉立创EDA专业版半离线模式下运行无头端到端实机验证（导出前后对比截图与日志）
python scripts/run_live_e2e.py
```

## 嘉立创EDA专业版 `v4.1.128` 实机无头验证证据

在立创系统库真实器件（`STM32F103C8T6 / C8734` + `CL10B104KB8NNNC / C1591`）构建的 `.eprj3` 工程上，通过 `lceda-pro open --headless true` 与 `invoke` 完成全链路实测（日志见 `docs/evidence/`）：

1. **审计与画布打标（`DMT_EditorControl.generateIndicatorMarkers`）**：自动在原理图上以红/橙色圆圈标出 `PA9`/`PA10` 漂移、`BOOT0` 悬空、`I2C1` 缺上拉、`USB` 缺 ESD 与去耦不足（5 个 HIGH + 2 个 MEDIUM）。
2. **源数据标签同步与 `SCH_Drc` 复验（`SCH_SourcePrimitiveAttribute.updateNetLabel` + `waitForPersistReady`）**：将 `PA10` (`UART1_TX -> UART1_RX`)、`PA9` (`UART1_RX -> UART1_TX`) 实时落盘，清除旧标注，`SCH_Drc` 返回 0 Error，磁盘复审确认引脚漂移 `2 -> 0`（`10/10` 匹配），`P1.esch2` 通过严格 `lceda-pro format validate`（0 Error）。
3. **PCB 规则下发与 `PCB_Drc` 复验（`PCB_Document.importChanges` + `PCB_Drc`）**：非交互导入 13 条网络，幂等创建并读回验证 `PB_POWER_LOGIC`、`PB_HIGH_SPEED_CLK`、`PB_ANALOG_SENSE` 三个 NetClass 及 `PB_USB_DIFF90` 差分对，执行 `PCB_Drc.check()` 并在画布渲染未布线 DRC 标记（注：编辑器原生保存的 `PCB1.epcb2` 含 `PREFERENCE`/`PRIMITIVE` 默认模板空字段，使用官方 `format validate --lenient true` 校验为 0 Error）。

| 1. 同步前原理图画布打标 | 2. 同步后原理图（标定清除 + 引脚修正） | 3. PCB 规则下发与实时 DRC |
| :---: | :---: | :---: |
| ![同步前画布打标](docs/evidence/before_markers.png) | ![同步后原理图](docs/evidence/after_sync.png) | ![PCB规则与DRC](docs/evidence/pcb_rules.png) |

## 目录说明
- `pinbridge/`：核心解析器、体检引擎、CLI 桥接、JS 生成器与 MCP Server。
- `examples/`：3 套覆盖 STM32F103、TI MSPM0G3519、STM32H743 的完整可运行测试工程。
- `scripts/`：端到端无头实机验证脚本（`run_live_e2e.py`）。
- `docs/`：[立项申报稿](docs/PROPOSAL.md)、[目标验收表](docs/ACCEPTANCE.md)、[架构说明](docs/ARCHITECTURE.md) 与 [实机证据目录](docs/evidence/)。
- `SKILL.md`：AI Agent 通用技能说明。
