from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from pinbridge.audit_engine import run_audit
from pinbridge.auto_heal import build_auto_heal_js, build_auto_heal_plan
from pinbridge.datasheet_compiler import (
    compile_datasheet_to_rule_pack,
    evaluate_rule_pack,
    load_rule_pack,
    save_rule_pack,
)
from pinbridge.eda_scripts import (
    build_indicator_markers_js,
    build_pcb_drc_rules_js,
    build_sync_net_labels_js,
)
from pinbridge.eprj3_parser import load_eprj3_project, patch_esch2_net_labels
from pinbridge.jlc_stackup import JLC_STACKUPS, analyze_jlc_dfm, apply_jlc_stackup_to_pcb_rules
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


def validate_project_files(
    project_dir: str | Path, lceda_exe: str | None = None, lenient: bool = False
) -> dict[str, Any]:
    cli = LcedaCli(lceda_exe)
    root = Path(project_dir)
    if root.is_file():
        root = root.parent
    files = sorted(
        list(root.rglob("*.esch2")) + list(root.rglob("*.epcb2")) + list(root.rglob("*.epan2"))
    )
    results = []
    all_ok = bool(files)
    for f in files:
        res = cli.format_validate(f, lenient=lenient)
        val = res.get("value", {}) if isinstance(res.get("value"), dict) else {}
        summary = val.get("summary", {}) if isinstance(val.get("summary"), dict) else {}
        file_ok = bool(res.get("ok")) and bool(val.get("ok", False))
        if not file_ok:
            all_ok = False
        results.append(
            {
                "file": str(f),
                "ok": file_ok,
                "errors": summary.get("error", summary.get("errors", 0 if file_ok else -1)),
                "warnings": summary.get("warning", summary.get("warnings", 0)),
                "problems": val.get("problems", [])[:10],
            }
        )
    return {
        "ok": all_ok,
        "lenient": lenient,
        "lceda_exe": cli.executable,
        "checked_files": len(files),
        "results": results,
    }


def cmd_doctor(args: argparse.Namespace) -> int:
    try:
        cli = LcedaCli(args.lceda_exe)
    except LcedaCliError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    out = {
        "ok": True,
        "executable": cli.executable,
        "version_header": cli.version_header(),
        "doctor": cli.doctor(),
        "mode": cli.mode_query(),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    res = validate_project_files(args.project, args.lceda_exe, lenient=bool(args.lenient))
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


def cmd_audit(args: argparse.Namespace) -> int:
    project = load_eprj3_project(args.project)
    mcu = load_mcu_config(args.mcu) if args.mcu else None
    packs = [load_rule_pack(rp) for rp in (args.rule_pack or [])]
    report = run_audit(project, mcu, rule_packs=packs or None)
    md = render_markdown_report(report)

    if args.json_out:
        p = Path(args.json_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    if args.md_out:
        p = Path(args.md_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(md, encoding="utf-8")

    if args.format == "json":
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(md)
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    src_root = Path(args.project)
    if src_root.is_file():
        src_root = src_root.parent

    if args.out_dir:
        target_root = Path(args.out_dir)
        if target_root.exists():
            shutil.rmtree(target_root)
        shutil.copytree(src_root, target_root)
    elif args.in_place:
        target_root = src_root
    else:
        raise SystemExit("请指定 --out-dir <输出副本目录> 或显式传入 --in-place。")

    project_before = load_eprj3_project(target_root)
    mcu = load_mcu_config(args.mcu)
    before_report = run_audit(project_before, mcu)

    updates_by_file: dict[str, dict[str, str]] = {}
    for act in before_report.sync_actions:
        if act.action_type == "UPDATE_NET_LABEL" and act.net_attr_id and act.page_path:
            updates_by_file.setdefault(act.page_path, {})[act.net_attr_id] = act.new_net

    patched_total = 0
    for fpath, attr_map in updates_by_file.items():
        patched_total += patch_esch2_net_labels(fpath, attr_map)

    project_after = load_eprj3_project(target_root)
    after_report = run_audit(project_after, mcu)

    val_res = None
    if not args.skip_validate:
        val_res = validate_project_files(target_root, args.lceda_exe)

    summary = {
        "ok": True if (val_res is None or val_res["ok"]) else False,
        "target_dir": str(target_root),
        "patched_labels": patched_total,
        "before_pin_mismatches": sum(
            1 for f in before_report.findings if f.rule_id == "PIN_NET_MISMATCH"
        ),
        "after_pin_mismatches": sum(
            1 for f in after_report.findings if f.rule_id == "PIN_NET_MISMATCH"
        ),
        "before_matched_pins": before_report.stats["mcu_matched_pins"],
        "after_matched_pins": after_report.stats["mcu_matched_pins"],
        "format_validate": val_res,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["ok"] else 1


def cmd_eda_script(args: argparse.Namespace) -> int:
    project = load_eprj3_project(args.project)
    mcu = load_mcu_config(args.mcu) if args.mcu else None
    report = run_audit(project, mcu)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    markers_js = build_indicator_markers_js(report)
    sync_js = build_sync_net_labels_js(report)
    pcb_js = build_pcb_drc_rules_js(report)

    files = {
        "01_markers.js": markers_js,
        "02_sync_labels.js": sync_js,
        "03_pcb_rules.js": pcb_js,
        "audit_report.json": json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
        "audit_report.md": render_markdown_report(report),
    }
    for name, content in files.items():
        (out_dir / name).write_text(content, encoding="utf-8")

    live_result = None
    if args.live:
        cli = LcedaCli(args.lceda_exe)
        mode_res = cli.mode_query()
        cur_mode = (mode_res.get("value") or {}).get("mode", "")
        if cur_mode == "ONLINE":
            live_result = {
                "ok": False,
                "reason": "CLIENT_IN_ONLINE_MODE",
                "hint": "当前嘉立创EDA客户端处于 ONLINE 模式，请先在客户端登录后切至「半离线模式」再运行 --live。",
            }
        else:
            open_res = cli.open_session(project.eprj3_file, headless=args.headless)
            if not open_res.get("ok"):
                live_result = {"ok": False, "step": "open", "detail": open_res}
            else:
                sid = open_res["value"]["sessionId"]
                try:
                    m_res = cli.invoke_js(sid, markers_js)
                    p_res = cli.invoke_js(sid, pcb_js)
                    live_result = {"ok": True, "sessionId": sid, "markers": m_res, "pcb_rules": p_res}
                finally:
                    cli.close_session(sid, destroy=True)

    result = {
        "ok": True if (live_result is None or live_result.get("ok")) else False,
        "out_dir": str(out_dir),
        "generated_files": list(files.keys()),
        "live_result": live_result,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


def cmd_solve_pins(args: argparse.Namespace) -> int:
    project = load_eprj3_project(args.project)
    mcu = load_mcu_config(args.mcu) if args.mcu else None
    solved = solve_optimal_pinmux(project, mcu)
    out: dict[str, Any] = solved.to_dict()
    if args.out_dir:
        od = Path(args.out_dir)
        od.mkdir(parents=True, exist_ok=True)
        (od / "pin_solve.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        (od / "ratnest_before_after.svg").write_text(render_ratnest_comparison_svg(solved), encoding="utf-8")
        (od / "pinbridge_pins.h").write_text(generate_firmware_c_header(solved), encoding="utf-8")
        (od / "apply_pin_remap.js").write_text(build_apply_pin_remap_js(project, solved), encoding="utf-8")
        if args.mcu and Path(args.mcu).suffix.lower() == ".ioc":
            patch_stm32_ioc_file(args.mcu, solved, od / f"{Path(args.mcu).stem}_optimized.ioc")
        out["artifacts_dir"] = str(od)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if solved.ok else 1


def cmd_auto_heal(args: argparse.Namespace) -> int:
    project = load_eprj3_project(args.project)
    mcu = load_mcu_config(args.mcu) if args.mcu else None
    report = run_audit(project, mcu)
    plan = build_auto_heal_plan(project, report)
    js_code = build_auto_heal_js(plan)
    out: dict[str, Any] = plan.to_dict()
    if args.out_dir:
        od = Path(args.out_dir)
        od.mkdir(parents=True, exist_ok=True)
        (od / "auto_heal_plan.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        (od / "04_auto_heal.js").write_text(js_code, encoding="utf-8")
        out["artifacts_dir"] = str(od)
    if args.live and plan.actions:
        cli = LcedaCli(args.lceda_exe)
        op = cli.open_session(project.eprj3_file, headless=True)
        if op.get("ok"):
            sid = op["value"]["sessionId"]
            try:
                out["live_result"] = cli.invoke_js(sid, js_code, timeout_ms=90000)
            finally:
                cli.close_session(sid, destroy=True)
        else:
            out["live_result"] = op
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_stackup_dfm(args: argparse.Namespace) -> int:
    project = load_eprj3_project(args.project)
    mcu = load_mcu_config(args.mcu) if args.mcu else None
    report = run_audit(project, mcu)
    stackup_plan = apply_jlc_stackup_to_pcb_rules(
        report.pcb_rules,
        stackup_id=args.stackup,
        high_current_a=args.high_current_a,
        logic_current_a=args.logic_current_a,
    )
    dfm = analyze_jlc_dfm(project, report, stackup_id=args.stackup)
    out = {"ok": dfm["ok"], "stackup_plan": stackup_plan, "dfm": dfm}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if dfm["ok"] else 1


def cmd_compile_datasheet(args: argparse.Namespace) -> int:
    pack = compile_datasheet_to_rule_pack(args.source, chip_name=args.chip)
    if args.out:
        save_rule_pack(pack, args.out)
    out: dict[str, Any] = {"ok": True, "rule_pack": pack.to_dict()}
    if args.audit_project:
        proj = load_eprj3_project(args.audit_project)
        ds_findings = evaluate_rule_pack(proj, pack)
        out["audit_findings_count"] = len(ds_findings)
        out["audit_findings"] = [f.to_dict() for f in ds_findings]
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from pinbridge.mcp_server import run_stdio_server

    run_stdio_server(lceda_exe=args.lceda_exe)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pinbridge",
        description="PinBridge: 面向 MCU 开发的嘉立创EDA软硬件协同闭环 Agent 与规则引擎",
    )
    p.add_argument("--lceda-exe", default=None, help="显式指定 lceda-pro.exe 路径")
    sub = p.add_subparsers(dest="command", required=True)

    sp_doc = sub.add_parser("doctor", help="检查嘉立创EDA专业版 CLI 与运行模式")
    sp_doc.set_defaults(func=cmd_doctor)

    sp_val = sub.add_parser("validate", help="调用官方 lceda-pro format validate 校验 .eprj3 工程")
    sp_val.add_argument("project", help=".eprj3 工程目录或索引文件路径")
    sp_val.add_argument("--lenient", action="store_true", help="启用宽松校验（兼容编辑器原生保存模板字段）")
    sp_val.set_defaults(func=cmd_validate)

    sp_aud = sub.add_parser("audit", help="执行软硬引脚协同审计 + 硬件体检 + PCB 规则推导")
    sp_aud.add_argument("project", help=".eprj3 工程目录或索引文件路径")
    sp_aud.add_argument("--mcu", default=None, help="固件引脚配置文件 (.ioc / .syscfg / .json)")
    sp_aud.add_argument("--rule-pack", action="append", default=None, help="附加由数据手册编译的 JSON 规则包（可多次指定）")
    sp_aud.add_argument("--format", choices=["md", "json"], default="md", help="终端输出格式")
    sp_aud.add_argument("--json-out", default=None, help="保存 JSON 报告路径")
    sp_aud.add_argument("--md-out", default=None, help="保存 Markdown 报告路径")
    sp_aud.set_defaults(func=cmd_audit)

    sp_sync = sub.add_parser("sync", help="安全同步 .esch2 漂移网络标签并用官方 format validate 复验")
    sp_sync.add_argument("project", help=".eprj3 工程目录")
    sp_sync.add_argument("--mcu", required=True, help="固件引脚配置文件 (.ioc / .syscfg / .json)")
    sp_sync.add_argument("--out-dir", default=None, help="输出到副本目录（推荐，不破坏原工程）")
    sp_sync.add_argument("--in-place", action="store_true", help="原地修改原工程")
    sp_sync.add_argument("--skip-validate", action="store_true", help="跳过官方 format validate")
    sp_sync.set_defaults(func=cmd_sync)

    sp_js = sub.add_parser("eda-script", help="生成 EasyEDA Pro v4.1.128 画布打标与 PCB 规则下发 JS 脚本")
    sp_js.add_argument("project", help=".eprj3 工程目录")
    sp_js.add_argument("--mcu", default=None, help="固件引脚配置文件 (.ioc / .syscfg / .json)")
    sp_js.add_argument("--out-dir", required=True, help="输出脚本与报告目录")
    sp_js.add_argument("--live", action="store_true", help="同时连接本机半离线/离线客户端直接执行")
    sp_js.add_argument("--headless", action="store_true", help="--live 时采用无头模式打开会话")
    sp_js.set_defaults(func=cmd_eda_script)

    sp_solve = sub.add_parser("solve-pins", help="方向A：PCB 飞线驱动的软硬双向 MCU 引脚最优重映射求解")
    sp_solve.add_argument("project", help=".eprj3 工程目录")
    sp_solve.add_argument("--mcu", default=None, help="固件引脚配置文件 (.ioc / .syscfg)")
    sp_solve.add_argument("--out-dir", default=None, help="输出飞线对比 SVG、pinbridge_pins.h、优化 .ioc 与重映射 JS")
    sp_solve.set_defaults(func=cmd_solve_pins)

    sp_heal = sub.add_parser("auto-heal", help="方向B：按立创 SMT 基础库生成/执行原理图缺件自动补画")
    sp_heal.add_argument("project", help=".eprj3 工程目录")
    sp_heal.add_argument("--mcu", default=None, help="固件引脚配置文件 (.ioc / .syscfg)")
    sp_heal.add_argument("--out-dir", default=None, help="输出补画方案与 04_auto_heal.js")
    sp_heal.add_argument("--live", action="store_true", help="直接连接本机半离线客户端在原理图画布放件连线")
    sp_heal.set_defaults(func=cmd_auto_heal)

    sp_dfm = sub.add_parser("stackup-dfm", help="方向C：嘉立创标准叠层阻抗联动、IPC-2152 载流计算与 DFM 预检")
    sp_dfm.add_argument("project", help=".eprj3 工程目录")
    sp_dfm.add_argument("--mcu", default=None, help="固件引脚配置文件 (.ioc / .syscfg)")
    sp_dfm.add_argument("--stackup", choices=sorted(JLC_STACKUPS.keys()), default="JLC04161H-7628", help="嘉立创叠层型号")
    sp_dfm.add_argument("--high-current-a", type=float, default=2.5, help="大电流电源网络估算电流(A)")
    sp_dfm.add_argument("--logic-current-a", type=float, default=0.8, help="逻辑电源网络估算电流(A)")
    sp_dfm.set_defaults(func=cmd_stackup_dfm)

    sp_ds = sub.add_parser("compile-datasheet", help="方向D：从芯片数据手册 PDF/文本自动编译可执行规则包")
    sp_ds.add_argument("source", help="芯片数据手册 .pdf 或 .txt/.md 路径")
    sp_ds.add_argument("--chip", default=None, help="显式指定芯片型号")
    sp_ds.add_argument("--out", default=None, help="输出规则包 JSON 路径")
    sp_ds.add_argument("--audit-project", default=None, help="编译后立即在指定 .eprj3 工程上执行检验")
    sp_ds.set_defaults(func=cmd_compile_datasheet)

    sp_mcp = sub.add_parser("mcp", help="启动标准 JSON-RPC 2.0 stdio MCP 服务器")
    sp_mcp.set_defaults(func=cmd_mcp)

    return p


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
