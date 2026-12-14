# PinBridge 目标验收表

| 编号 | 验收目标 | 验证命令 / 方式 | 预期通过标准 | 当前状态 |
| --- | --- | --- | --- | --- |
| A1 | 真实接入嘉立创EDA专业版 CLI | `python -m pinbridge doctor` | 识别本机 `lceda-pro.exe`（`v4.1.70+`），返回 `ok: true` 及版本/桥接状态 | 已实测通过（`v4.1.128.eafc08c8`） |
| A2 | 全部 3 个案例通过官方 `.eprj3` 格式校验 | `python -m pinbridge validate examples/01_stm32f103_usb_i2c`（及案例 02、03） | 调用官方 `lceda-pro format validate`，全部 `.esch2` / `.epcb2` 返回 `value.ok == true` 且 `error == 0` | 已实测通过（6/6 文件 0 Error） |
| A3 | 案例 1（STM32F103 `.ioc`）软硬差异检出与离线/CLI 同步闭环 | `python -m pinbridge sync examples/01_stm32f103_usb_i2c --mcu examples/01_stm32f103_usb_i2c/firmware.ioc --out-dir .pinbridge-artifacts/fixed_01` | 精准检出引脚漂移与 4 类硬件隐患，同步后漂移 `2 -> 0`、匹配引脚 `8 -> 10` 且再次通过 `format validate` | 已实测通过 |
| A4 | 案例 2（TI MSPM0G3519 `.syscfg`）引脚漂移检出与 CAN/电源 PCB 规则推导 | `python -m pinbridge audit examples/02_mspm0g3519_motor_ctrl --mcu examples/02_mspm0g3519_motor_ctrl/motor_ctrl.syscfg` | 检出 PWM 漂移、PB12 悬空、NRST 悬空，自动推导 `PB_CAN_DIFF120` 差分对与 `PB_POWER_HIGH_CURRENT` NetClass | 已实测通过 |
| A5 | 案例 3（STM32H743 综合板）原理图↔PCB 一致性与跨压检查 | `python -m pinbridge audit examples/03_stm32h7_power_can_board --mcu examples/03_stm32h7_power_can_board/h7_main.ioc` | 检出原理图与 `.epcb2` `PAD_NET` 不一致、5V/3.3V 跨压、SWD 冲突、缺 CAN 收发器并生成画布/PCB 规则 JS | 已实测通过 |
| A6 | AI Agent 语义接入（Skill + MCP） | `python -m unittest discover -s tests -v` | 标准 MCP `initialize` / `tools/list` / `tools/call` 全通过；`SKILL.md` 已接入 | 已实测通过（10/10 OK） |
| A7 | 半离线实机画布打标、标签同步与 `PCB_Drc` 下发闭环 | 嘉立创EDA半离线模式无头运行 `python scripts/run_live_e2e.py`（基于立创官方器件库 `STM32F103C8T6 C8734` + `C1591` 实机工程） | 编辑器画布渲染彩色 `IndicatorMarkers`、经 `SCH_SourcePrimitiveAttribute.updateNetLabel` 实时同步并清标、经 `PCB_Document.importChanges` 与 `PCB_Drc` 建 NetClass/差分对并读回验证、导出前后三张对比截图与 DRC 报告 | 已实测通过（[同步前打标图](evidence/before_markers.png)、[同步后原理图](evidence/after_sync.png)、[PCB规则与DRC图](evidence/pcb_rules.png)；引脚漂移 `2 -> 0`、匹配引脚 `8 -> 10`、`SCH_Drc` 0 Error、3 组 NetClass + `PB_USB_DIFF90` 读回一致；`P1.esch2` 严格 `format validate` 0 Error，编辑器原生保存的 `PCB1.epcb2` 在 `--lenient` 下 0 Error） |
