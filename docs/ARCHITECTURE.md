# PinBridge 架构与嘉立创EDA v4.1.128 API 映射

## 分层架构

```text
用户 / AI Agent (Antigravity / Claude Code / Codex)
        │  SKILL.md  /  MCP stdio (pinbridge/mcp_server.py)
        ▼
┌──────────────────────────────────────────────────────────┐
│ Layer 1: 确定性硬件解析与审计引擎 (纯 Python 3.10+ stdlib) │
│  - mcu_parsers.py   : STM32 .ioc / TI .syscfg / JSON     │
│  - eprj3_parser.py  : .esch2 几何网表 + .epcb2 PAD_NET    │
│  - audit_engine.py  : 引脚对齐 + 8大MCU硬件体检 + PCB规则  │
└──────────────────────────────────────────────────────────┘
        │  结构化 Finding / SyncAction / PcbRulePlan (JSON)
        ▼
┌──────────────────────────────────────────────────────────┐
│ Layer 2: 嘉立创EDA专业版 CLI 实操桥接 (lceda_cli.py)       │
│  - format validate  : 修改前后强门禁校验 (0 Error)         │
│  - open --headless  : 无头会话 + .eprj3 双向热同步         │
│  - invoke --code-file: 执行 eda_scripts.py 生成的 JS       │
└──────────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────────┐
│ Layer 3: EasyEDA Pro v4.1.128 扩展 API 闭环               │
│  - DMT_EditorControl.generateIndicatorMarkers (画布打标)  │
│  - SCH_SourcePrimitiveAttribute.add/updateNetLabel (同步) │
│  - SCH_SourceDocument.waitForPersistReady (落盘屏障)       │
│  - SCH_Document.waitForAllDocsConsistent (画布重建屏障)    │
│  - PCB_Drc.createNetClass / createDifferentialPair / check│
│  - SCH_Drc.check / getPngFile / getNetlistFile (证据导出)  │
└──────────────────────────────────────────────────────────┘
```

## 关键实现细节（基于 `v4.1.128` 实测）
1. **Windows 控制台捕获兼容**：`lceda-pro.exe` 在 PowerShell 直接变量赋值会丢失 stdout；`lceda_cli.py` 统一走 `subprocess.run(..., capture_output=True)` 管道捕获，稳定读取 JSON 信封。
2. **坐标单位严格分离**：调用 `DMT_EditorControl.generateIndicatorMarkers` 时，原理图坐标单位为 `10mil`（0.01 inch，Y 轴向上），PCB 坐标单位为 `mil`，脚本生成器按画布类型自动匹配半径与偏移。
3. **异步屏障不靠 `sleep`**：所有 `SCH_Source*` 写入后先等 `SCH_SourceDocument.waitForPersistReady()`（盘上文件落稳），做 DRC 或导出截图前先等 `SCH_Document.waitForAllDocsConsistent()`（画布重建完毕）。
4. **DRC 严格模式区分 Error 与 Warning**：`SCH_Drc.check(true, false, true)` 与 `PCB_Drc.check(true, false, true)` 始终以详细非交互模式执行，避免因刻意悬空引脚的 warning 被布尔门禁误判为致命错误。
