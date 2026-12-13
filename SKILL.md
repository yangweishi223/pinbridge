---
name: pinbridge
description: 嘉立创EDA专业版（.eprj3 + CLI）MCU 软硬件协同闭环技能。用于比对 STM32CubeMX (.ioc) / TI SysConfig (.syscfg) 与 .eprj3 原理图/PCB 网表，自动检出引脚漂移与硬件必踩坑、安全同步网络标签、生成画布彩色指示标记与 PCB 差分/电源 DRC 规则。
---

# PinBridge — MCU 软硬件协同闭环 Skill

当你帮助用户审查、改版或从固件配置同步嘉立创EDA专业版（`.eprj3`）工程时，严格按以下确定性闭环执行，不要凭空臆测引脚映射或手算坐标。

## 前置核对
1. 先执行 `python -m pinbridge doctor`（或调用 MCP 工具 `pinbridge_doctor`）确认本机嘉立创EDA专业版 `v4.1.70+` CLI 可用及当前模式（`ONLINE` / `HALF_OFFLINE` / `OFFLINE`）。
2. 如需修改 `.eprj3` 或在画布实机执行，先确认目标工程路径与固件配置（`.ioc` / `.syscfg` / `.json`）路径。

## 标准五步工作流
1. **格式门禁（修改前）**
   - 运行 `python -m pinbridge validate <project_dir>`（或 `pinbridge_validate_eprj3`），调用官方 `lceda-pro format validate` 确认原工程记录流完整。
2. **确定性软硬审计与规则推导**
   - 运行 `python -m pinbridge audit <project_dir> --mcu <firmware.ioc|syscfg>`（或 `pinbridge_audit_mcu_project`）。
   - 向用户汇总三类结果：
     - **HIGH / MEDIUM 软硬引脚漂移**（`PIN_NET_MISMATCH`、`PIN_UNCONNECTED`、`PIN_DUPLICATE_NET`、`SCH_PCB_PAD_DRIFT`）；
     - **MCU 硬件必踩坑体检**（`BOOT0`/`NRST`、SWD 复用冲突、去耦电容、I2C 上拉、USB ESD、CAN 收发器、3.3V/5V 跨压危险、BOM 制造属性）；
     - **自动推导的 PCB 规则计划**（电源 NetClass、USB/CAN 差分对与线宽间距建议）。
3. **先征询用户再同步修改**
   - 不要擅自原地覆写用户原始工程；优先输出到副本目录验证：
     `python -m pinbridge sync <project_dir> --mcu <cfg> --out-dir .pinbridge-artifacts/fixed`
   - 同步后必须复核 `format_validate.ok == true` 且 `after_pin_mismatches < before_pin_mismatches`。
4. **生成/注入画布可视化打标与 PCB DRC 规则**
   - 运行 `python -m pinbridge eda-script <project_dir> --mcu <cfg> --out-dir <out>` 生成 `01_markers.js`、`02_sync_labels.js`、`03_pcb_rules.js`。
   - 当客户端处于 `HALF_OFFLINE` 或 `OFFLINE` 模式且用户授权实机执行时，附带 `--live`（或 MCP `live_execute: true`）通过 `lceda-pro invoke` 在画布渲染彩色指示标记、下发 NetClass/差分对并执行非交互 `SCH_Drc.check` / `PCB_Drc.check`。
5. **证据留存与汇报**
   - 汇报时明确区分「已通过 `format validate` / CLI 实测验证」与「需人工原理图决策」的项目；保留生成的 JSON/Markdown 审计报告路径供溯源。
