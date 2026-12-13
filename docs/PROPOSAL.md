# 嘉立创EDA「AI驱动硬件开发工具生态热身赛」报名立项申报表（草稿）

> 说明：以下内容按赛事立项要求整理，可直接复制粘贴至嘉立创微信报名页提交审核。

## 一、基本信息
- **参赛赛道**：AI Agent 赛道（重点推荐）
- **项目名称**：PinBridge —— 面向 MCU 开发的软硬件协同闭环与 PCB 规则自动化 Agent
- **开源协议**：MIT
- **GitHub 公开仓库**：`https://github.com/<你的GitHub用户名>/pinbridge`（创建公开仓库后替换为实际链接）
- **核心接入底座**：嘉立创EDA专业版 `v4.1.70+`（实测 `v4.1.128`）内置 CLI（`lceda-pro`）+ `.eprj3` 文件夹化工程格式（`.esch2` / `.epcb2`）

---

## 二、解决的真实硬件工程痛点
在 STM32、TI MSPM0 等嵌入式主控电路与电赛/工业控制板卡开发中，工程师最常遇到三类高成本返工问题：
1. **软硬引脚漂移**：固件侧在 STM32CubeMX（`.ioc`）或 TI SysConfig（`.syscfg`）中调整了 UART / SPI / I2C / PWM / CAN / ADC 引脚复用与用户标签，但原理图网络标签忘记同步，导致制板回板后被迫飞线。
2. **MCU 外围必踩坑漏检**：`BOOT0`/`NRST` 上下拉与复位滤波、`SWD` 调试口与普通 GPIO 复用冲突、`VDD`/`VDDA` 去耦电容遗漏、`I2C` 缺上拉电阻、`USB D+/D-` 或 `CAN_H/L` 缺保护器件、3.3V 与 5V 信号跨压直连等，传统电气规则（ERC）难以结合 MCU 语义自动发现。
3. **原理图到 PCB 规则断层**：原理图导入 PCB 后，工程师仍需手动逐条建立电源网络类（NetClass）、`USB`/`CAN` 差分对（Differential Pair）和高速/大电流间距线宽规则，耗时且容易遗漏。

---

## 三、项目方案与核心创新
**PinBridge** 采用「**确定性规则引擎 + 嘉立创EDA CLI 实操闭环 + 通用 AI Agent Skill / MCP**」三层架构：
1. **双源结构化解析层（纯文本确定性引擎）**
   - 直接解析嘉立创EDA `.eprj3`（`.esch2` 符号/引脚/导线/网络标签几何连通图 + `.epcb2` `PAD_NET` 焊盘网络表）与固件配置（STM32CubeMX `.ioc`、TI SysConfig `.syscfg` 及通用 JSON 引脚表），结合芯片外设语义输出零幻觉的差异与体检清单。
2. **嘉立创EDA CLI 闭环执行层**
   - **画布可视化打标**：调用 `DMT_EditorControl.generateIndicatorMarkers()` 与 `zoomToRegion()` / `getCurrentRenderedAreaImage()`，直接在原理图/PCB 画布上以红/橙/蓝颜色圈出冲突引脚与隐患器件，并导出前后对比图。
   - **安全改版与格式门禁**：支持经 `SCH_SourcePrimitiveAttribute`（在线/半离线会话）或 `.esch2` 安全文本改写批量同步网络标签，改动后必须通过官方 `lceda-pro format validate` 校验、`waitForPersistReady()` / `waitForAllDocsConsistent()` 等待与 `SCH_Drc.check()` 复验。
   - **PCB 规则自动下发**：根据 MCU 引脚功能与网络语义自动推导电源 NetClass、USB/CAN 差分对及线宽/间距建议，通过 `PCB_Drc.createNetClass()` / `createDifferentialPair()` / `overwriteNetRules()` 一键下发并执行 `PCB_Drc.check()` 验收。
3. **跨客户端 AI Agent 交互层**
   - 提供精简 `SKILL.md` 与标准 JSON-RPC 2.0 `stdio` MCP Server（零第三方依赖），原生兼容 Antigravity、Claude Code、Codex 等 AI 助手；由 AI 负责自然语言意图拆解、芯片手册约束权衡与多轮闭环汇报，所有工程读写与规则检验由确定性代码执行。

---

## 四、项目目标与验收标准（对应赛事目标验收表）
1. **格式与 CLI 真实接入**：全部测试工程均通过 `lceda-pro format validate` 校验（0 Error），并提供 `lceda-pro doctor` / 无头会话 `open --headless true` / `invoke` 实机运行日志证据。
2. **双芯片生态实测覆盖**：完整支持 STM32CubeMX `.ioc` 与 TI SysConfig `.syscfg` 解析，同时检测原理图↔固件引脚漂移、原理图↔PCB `PAD_NET` 漂移与 ≥8 类 MCU 硬件专项体检规则。
3. **≥3 个可一键复现的真实工程案例**：
   - 案例 1：`STM32F103C8T6` 工业采集板（`.ioc` ↔ `.eprj3` 引脚错位修复 + `I2C` 上拉 / `BOOT0` / `USB` ESD 体检 + USB 差分对规则推导）。
   - 案例 2：`TI MSPM0G3519` 电赛电机主控板（`.syscfg` ↔ `.eprj3` PWM/UART/ADC 同步 + CAN 差分对与电机电源 NetClass 推导）。
   - 案例 3：`STM32H743` 电源+CAN+SWD 综合板（原理图↔PCB 焊盘网络一致性审计 + 3.3V/5V 跨压检查 + 画布可视化打标脚本生成与执行）。
4. **工程化交付**：Python 3.10+ 零第三方依赖开箱即跑，附完整中文 README、目标验收表、自动化单元测试与真实实操演示视频。

---

## 五、分阶段开发计划（2026.12 — 2027.02）
- **阶段 1（12月中旬）**：完成嘉立创EDA `v4.1.128` CLI 能力摸底、仓库骨架、核心解析器（`.eprj3`/`.ioc`/`.syscfg`）、体检规则引擎、MCP Server、Skill 与 3 套基础测试工程。
- **阶段 2（12月下旬 — 1月上旬）**：在嘉立创EDA半离线模式下实机联调 `generateIndicatorMarkers` 画布打标、`SCH_Source*` 实时标签同步、`PCB_Drc` 规则写入与前后截图导出。
- **阶段 3（1月中旬 — 1月下旬）**：补充更多真实电赛/开发板案例（含多页原理图、多部件符号与复杂电源树）、多模型实测（Gemini / Claude / GPT）与 CLI 一键验收报告优化。
- **阶段 4（2月上旬，截止 2027.02.12 前）**：完善中文文档、录制全流程实机演示视频、补齐社区反馈修复并提交最终版本。
