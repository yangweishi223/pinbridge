---
name: pinbridge
description: 嘉立创EDA专业版（.eprj3 + CLI）MCU 软硬件双向协同求解、立创基础库自动补画、嘉立创叠层 DRC 实写与数据手册规则编译技能。
---

# PinBridge v0.2.0 — 嘉立创EDA软硬件双向协同与自愈 Skill

当你帮助用户审查、优化布局引脚、自动补全外围电路或配置嘉立创制板规则时，优先调用 PinBridge 确定性 CLI / MCP 工具，不凭空手算坐标或臆测复用表。

## 可用 9 项 MCP 工具 / CLI 命令
1. `pinbridge_doctor` / `python -m pinbridge doctor`：检测本机 `lceda-pro.exe` 版本与运行模式。
2. `pinbridge_validate_eprj3` / `python -m pinbridge validate <project> [--lenient]`：调用官方 `lceda-pro format validate` 做格式门禁。
3. `pinbridge_audit_mcu_project` / `python -m pinbridge audit <project> --mcu <cfg> [--rule-pack <json>]`：执行软硬引脚协同审计、8 项硬件体检与手册规则包检查。
4. `pinbridge_sync_net_labels` / `python -m pinbridge sync <project> --mcu <cfg> --out-dir <out>`：安全同步漂移网络标签并复验。
5. `pinbridge_generate_eda_scripts` / `python -m pinbridge eda-script <project> --out-dir <out> [--live]`：生成并可选执行画布彩色 `IndicatorMarkers` 打标与完整 `PCB_Drc` 物理规则写入脚本。
6. `pinbridge_solve_pins` / `python -m pinbridge solve-pins <project> [--mcu <cfg>] [--out-dir <out>]`：**方向 A**，基于 `.epcb2` 焊盘坐标与 AF 复用矩阵消除 PCB 飞线交叉，双向输出对比 SVG、`pinbridge_pins.h`、优化 `.ioc` 与实机重映射 JS。
7. `pinbridge_auto_heal` / `python -m pinbridge auto-heal <project> [--mcu <cfg>] [--out-dir <out>] [--live]`：**方向 B**，按立创 SMT 基础库 C 编号核算换料费节省并实机放件、编位号、连线自愈原理图。
8. `pinbridge_jlc_stackup_dfm` / `python -m pinbridge stackup-dfm <project> [--stackup JLC04161H-7628]`：**方向 C**，结合嘉立创 2/4/6 层标准叠层与 IPC-2152 载流计算输出精确线宽/阻抗与 DFM 预检。
9. `pinbridge_compile_datasheet` / `python -m pinbridge compile-datasheet <pdf|txt> [--out <json>] [--audit-project <dir>]`：**方向 D**，零依赖从芯片 PDF 手册编译可执行 JSON 规则包并立即检验工程。

## 协作安全守则
- 修改 `.eprj3` 或调用 `--live` / `live_execute: true` 前，先向用户明确目标工程路径与改动范围；优先在副本目录验证。
- 每次修改完成后必须经官方 `format validate` 与 `SCH_Drc` / `PCB_Drc` 实测复验，汇报时明确区分「已实测验证」与「需人工硬件权衡」项。
