from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

from pinbridge import __version__
from pinbridge.audit_engine import run_audit
from pinbridge.auto_heal import build_auto_heal_js, build_auto_heal_plan
from pinbridge.cli import validate_project_files
from pinbridge.datasheet_compiler import (
    compile_datasheet_to_rule_pack,
    evaluate_rule_pack,
    save_rule_pack,
)
from pinbridge.eda_scripts import (
    build_indicator_markers_js,
    build_pcb_drc_rules_js,
    build_sync_net_labels_js,
)
from pinbridge.eprj3_parser import load_eprj3_project, patch_esch2_net_labels
from pinbridge.jlc_stackup import analyze_jlc_dfm, apply_jlc_stackup_to_pcb_rules
from pinbridge.lceda_cli import LcedaCli, LcedaCliError
from pinbridge.mcu_parsers import load_mcu_config
from pinbridge.pin_solver import (
    build_apply_pin_remap_js,
    generate_firmware_c_header,
    patch_stm32_ioc_file,
    render_ratnest_comparison_svg,
    solve_optimal_pinmux,
)
from pinbridge.report import render_markdown_report

TOOLS = [
    {
        "name": "pinbridge_doctor",
        "description": "检测本机嘉立创EDA专业版 CLI（lceda-pro.exe）版本、桥接状态与当前运行模式（ONLINE/HALF_OFFLINE/OFFLINE）。",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "pinbridge_validate_eprj3",
        "description": "调用嘉立创EDA专业版官方 format validate 校验 .eprj3 工程中全部 .esch2 / .epcb2 文件的语法与引用完整性。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string", "description": ".eprj3 工程文件夹或索引文件路径"}
            },
            "required": ["project_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pinbridge_audit_mcu_project",
        "description": "对嘉立创EDA .eprj3 工程与 STM32CubeMX (.ioc) / TI SysConfig (.syscfg) 执行软硬引脚协同审计、8项硬件体检与 PCB NetClass/差分对规则推导。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string", "description": ".eprj3 工程目录或索引路径"},
                "mcu_config_path": {
                    "type": "string",
                    "description": "可选：.ioc / .syscfg / .json 固件引脚配置路径",
                },
                "include_markdown": {
                    "type": "boolean",
                    "description": "是否同时返回中文 Markdown 报告（默认 true）",
                },
            },
            "required": ["project_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pinbridge_sync_net_labels",
        "description": "根据固件配置安全同步 .esch2 中漂移的 MCU 引脚网络标签（默认输出到副本目录），并自动调用官方 format validate 与复审验证。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string", "description": "源 .eprj3 工程目录"},
                "mcu_config_path": {"type": "string", "description": ".ioc / .syscfg / .json 固件配置路径"},
                "out_dir": {"type": "string", "description": "输出修复后工程的目录路径"},
            },
            "required": ["project_path", "mcu_config_path", "out_dir"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pinbridge_generate_eda_scripts",
        "description": "为指定工程生成可直接通过 lceda-pro invoke 执行的画布可视化打标（IndicatorMarkers）、网络标签同步与 PCB DRC 规则下发 JS 脚本；可选 live_execute 直接在半离线/离线客户端执行。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string", "description": ".eprj3 工程目录"},
                "mcu_config_path": {"type": "string", "description": "可选：固件引脚配置路径"},
                "out_dir": {"type": "string", "description": "输出 JS 与报告目录"},
                "live_execute": {"type": "boolean", "description": "是否调用本机客户端实时执行（需半离线或全离线模式）"},
            },
            "required": ["project_path", "out_dir"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pinbridge_solve_pins",
        "description": "方向A：基于 PCB 封装焊盘真实物理坐标与 MCU 芯片 AF 复用矩阵，求解最优无交叉引脚重映射方案，双向输出飞线对比 SVG、pinbridge_pins.h、优化 .ioc 与 EasyEDA Pro 重映射脚本。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string", "description": ".eprj3 工程目录"},
                "mcu_config_path": {"type": "string", "description": "可选：.ioc / .syscfg 固件配置路径"},
                "out_dir": {"type": "string", "description": "可选：输出对比 SVG / C 头文件 / 优化固件补丁目录"},
            },
            "required": ["project_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pinbridge_auto_heal",
        "description": "方向B：根据硬件体检隐患（I2C缺上拉/BOOT0悬空/去耦不足/USB缺ESD）自动检索立创 SMT 基础库料号，核算换料费节省并生成/实机执行原理图放件连线自愈脚本。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string", "description": ".eprj3 工程目录"},
                "mcu_config_path": {"type": "string", "description": "可选：固件引脚配置路径"},
                "out_dir": {"type": "string", "description": "可选：输出补画方案与 JS 脚本目录"},
                "live_execute": {"type": "boolean", "description": "是否直接连接半离线客户端在原理图画布放件连线"},
            },
            "required": ["project_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pinbridge_jlc_stackup_dfm",
        "description": "方向C：结合嘉立创官方 2/4/6 层标准叠层（JLC02161H/JLC04161H-7628/3313）与 IPC-2152 载流计算，推导精确线宽/间距/90Ω与120Ω差分参数并输出免费打样与 SMT DFM 预检报告。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string", "description": ".eprj3 工程目录"},
                "mcu_config_path": {"type": "string", "description": "可选：固件引脚配置路径"},
                "stackup_id": {"type": "string", "description": "嘉立创叠层型号，默认 JLC04161H-7628"},
            },
            "required": ["project_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pinbridge_compile_datasheet",
        "description": "方向D：零依赖解析芯片数据手册 PDF/文本，自动抽取耐压、去耦、总线上下拉、ESD 与差分阻抗约束，编译为标准 PinBridge JSON 规则包并可立即对工程执行检查。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string", "description": "芯片数据手册 .pdf 或 .txt/.md 路径"},
                "chip_name": {"type": "string", "description": "可选：显式指定芯片型号"},
                "out_path": {"type": "string", "description": "可选：保存编译后规则包 JSON 路径"},
                "audit_project_path": {"type": "string", "description": "可选：编译后立即检查的目标 .eprj3 工程目录"},
            },
            "required": ["source_path"],
            "additionalProperties": False,
        },
    },
]


def handle_tool_call(name: str, arguments: dict[str, Any], lceda_exe: str | None = None) -> dict[str, Any]:
    if name == "pinbridge_doctor":
        try:
            cli = LcedaCli(lceda_exe)
            return {
                "ok": True,
                "executable": cli.executable,
                "version_header": cli.version_header(),
                "doctor": cli.doctor(),
                "mode": cli.mode_query(),
            }
        except LcedaCliError as exc:
            return {"ok": False, "error": str(exc)}

    if name == "pinbridge_validate_eprj3":
        return validate_project_files(arguments["project_path"], lceda_exe)

    if name == "pinbridge_audit_mcu_project":
        proj = load_eprj3_project(arguments["project_path"])
        mcu = load_mcu_config(arguments["mcu_config_path"]) if arguments.get("mcu_config_path") else None
        rep = run_audit(proj, mcu)
        out = rep.to_dict()
        if arguments.get("include_markdown", True):
            out["markdown"] = render_markdown_report(rep)
        return out

    if name == "pinbridge_sync_net_labels":
        src = Path(arguments["project_path"])
        if src.is_file():
            src = src.parent
        dst = Path(arguments["out_dir"])
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
        mcu = load_mcu_config(arguments["mcu_config_path"])
        before = run_audit(load_eprj3_project(dst), mcu)
        updates_by_file: dict[str, dict[str, str]] = {}
        for act in before.sync_actions:
            if act.action_type == "UPDATE_NET_LABEL" and act.net_attr_id and act.page_path:
                updates_by_file.setdefault(act.page_path, {})[act.net_attr_id] = act.new_net
        patched = sum(patch_esch2_net_labels(fp, mp) for fp, mp in updates_by_file.items())
        after = run_audit(load_eprj3_project(dst), mcu)
        val = validate_project_files(dst, lceda_exe)
        return {
            "ok": val["ok"],
            "out_dir": str(dst),
            "patched_labels": patched,
            "before_pin_mismatches": sum(1 for f in before.findings if f.rule_id == "PIN_NET_MISMATCH"),
            "after_pin_mismatches": sum(1 for f in after.findings if f.rule_id == "PIN_NET_MISMATCH"),
            "format_validate": val,
        }

    if name == "pinbridge_generate_eda_scripts":
        proj = load_eprj3_project(arguments["project_path"])
        mcu = load_mcu_config(arguments["mcu_config_path"]) if arguments.get("mcu_config_path") else None
        rep = run_audit(proj, mcu)
        out_dir = Path(arguments["out_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        markers_js = build_indicator_markers_js(rep)
        sync_js = build_sync_net_labels_js(rep)
        pcb_js = build_pcb_drc_rules_js(rep)
        (out_dir / "01_markers.js").write_text(markers_js, encoding="utf-8")
        (out_dir / "02_sync_labels.js").write_text(sync_js, encoding="utf-8")
        (out_dir / "03_pcb_rules.js").write_text(pcb_js, encoding="utf-8")
        (out_dir / "audit_report.json").write_text(
            json.dumps(rep.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        live = None
        if arguments.get("live_execute"):
            cli = LcedaCli(lceda_exe)
            mode = (cli.mode_query().get("value") or {}).get("mode", "")
            if mode == "ONLINE":
                live = {"ok": False, "reason": "CLIENT_IN_ONLINE_MODE"}
            else:
                op = cli.open_session(proj.eprj3_file, headless=True)
                if op.get("ok"):
                    sid = op["value"]["sessionId"]
                    try:
                        live = {
                            "ok": True,
                            "markers": cli.invoke_js(sid, markers_js),
                            "pcb_rules": cli.invoke_js(sid, pcb_js),
                        }
                    finally:
                        cli.close_session(sid, destroy=True)
                else:
                    live = {"ok": False, "detail": op}
        return {
            "ok": True if (live is None or live.get("ok")) else False,
            "out_dir": str(out_dir),
            "files": ["01_markers.js", "02_sync_labels.js", "03_pcb_rules.js", "audit_report.json"],
            "live_result": live,
        }

    if name == "pinbridge_solve_pins":
        proj = load_eprj3_project(arguments["project_path"])
        mcu = load_mcu_config(arguments["mcu_config_path"]) if arguments.get("mcu_config_path") else None
        solved = solve_optimal_pinmux(proj, mcu)
        out = solved.to_dict()
        if arguments.get("out_dir"):
            od = Path(arguments["out_dir"])
            od.mkdir(parents=True, exist_ok=True)
            (od / "pin_solve.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
            (od / "ratnest_before_after.svg").write_text(render_ratnest_comparison_svg(solved), encoding="utf-8")
            (od / "pinbridge_pins.h").write_text(generate_firmware_c_header(solved), encoding="utf-8")
            (od / "apply_pin_remap.js").write_text(build_apply_pin_remap_js(proj, solved), encoding="utf-8")
            if arguments.get("mcu_config_path") and Path(arguments["mcu_config_path"]).suffix.lower() == ".ioc":
                patch_stm32_ioc_file(arguments["mcu_config_path"], solved, od / "optimized.ioc")
            out["artifacts_dir"] = str(od)
        return out

    if name == "pinbridge_auto_heal":
        proj = load_eprj3_project(arguments["project_path"])
        mcu = load_mcu_config(arguments["mcu_config_path"]) if arguments.get("mcu_config_path") else None
        rep = run_audit(proj, mcu)
        plan = build_auto_heal_plan(proj, rep)
        js_code = build_auto_heal_js(plan)
        out = plan.to_dict()
        if arguments.get("out_dir"):
            od = Path(arguments["out_dir"])
            od.mkdir(parents=True, exist_ok=True)
            (od / "auto_heal_plan.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
            (od / "04_auto_heal.js").write_text(js_code, encoding="utf-8")
            out["artifacts_dir"] = str(od)
        if arguments.get("live_execute") and plan.actions:
            cli = LcedaCli(lceda_exe)
            op = cli.open_session(proj.eprj3_file, headless=True)
            if op.get("ok"):
                sid = op["value"]["sessionId"]
                try:
                    out["live_result"] = cli.invoke_js(sid, js_code, timeout_ms=90000)
                finally:
                    cli.close_session(sid, destroy=True)
            else:
                out["live_result"] = op
        return out

    if name == "pinbridge_jlc_stackup_dfm":
        proj = load_eprj3_project(arguments["project_path"])
        mcu = load_mcu_config(arguments["mcu_config_path"]) if arguments.get("mcu_config_path") else None
        rep = run_audit(proj, mcu)
        sid = arguments.get("stackup_id", "JLC04161H-7628")
        st_plan = apply_jlc_stackup_to_pcb_rules(rep.pcb_rules, stackup_id=sid)
        dfm = analyze_jlc_dfm(proj, rep, stackup_id=sid)
        return {"ok": dfm["ok"], "stackup_plan": st_plan, "dfm": dfm}

    if name == "pinbridge_compile_datasheet":
        pack = compile_datasheet_to_rule_pack(
            arguments["source_path"], chip_name=arguments.get("chip_name")
        )
        if arguments.get("out_path"):
            save_rule_pack(pack, arguments["out_path"])
        out: dict[str, Any] = {"ok": True, "rule_pack": pack.to_dict()}
        if arguments.get("audit_project_path"):
            proj = load_eprj3_project(arguments["audit_project_path"])
            findings = evaluate_rule_pack(proj, pack)
            out["audit_findings_count"] = len(findings)
            out["audit_findings"] = [f.to_dict() for f in findings]
        return out

    raise ValueError(f"Unknown tool: {name}")


def dispatch_rpc(msg: dict[str, Any], lceda_exe: str | None = None) -> dict[str, Any] | None:
    req_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "initialize":
        proto = params.get("protocolVersion", "2024-11-05")
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "pinbridge", "version": __version__},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        tname = params.get("name", "")
        targs = params.get("arguments") or {}
        try:
            data = handle_tool_call(tname, targs, lceda_exe=lceda_exe)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}
                    ],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            }
    if req_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def run_stdio_server(lceda_exe: str | None = None) -> None:
    """Run newline-delimited JSON-RPC 2.0 MCP stdio server."""
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = dispatch_rpc(msg, lceda_exe=lceda_exe)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
