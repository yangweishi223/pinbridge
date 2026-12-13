from __future__ import annotations

from pinbridge.models import AuditReport


def render_markdown_report(report: AuditReport) -> str:
    s = report.stats
    sev = s.get("severity", {})
    lines: list[str] = [
        f"# PinBridge 软硬件协同审计报告 — `{report.project_name}`",
        "",
        "## 一、工程与芯片概览",
        f"- **工程目录**：`{report.project_dir}`",
        f"- **主控识别**：`{report.mcu_designator or '未识别'}` / `{report.mcu_part or '未知型号'}`",
        f"- **固件配置**：`{report.mcu_source or '未指定（仅做通用硬件体检）'}`",
        f"- **统计概览**：器件 `{s.get('total_components', 0)}` 个 · 网络 `{s.get('total_nets', 0)}` 条 · "
        f"固件引脚 `{s.get('mcu_configured_pins', 0)}` 个（已一致 `{s.get('mcu_matched_pins', 0)}` 个）",
        f"- **检出问题**：共 `{s.get('findings_total', 0)}` 项 "
        f"（**HIGH `{sev.get('HIGH', 0)}`** / **MEDIUM `{sev.get('MEDIUM', 0)}`** / LOW `{sev.get('LOW', 0)}`）",
        "",
        "## 二、审计发现明细",
    ]

    if not report.findings:
        lines.append("未发现软硬引脚漂移或硬件规则风险。")
    else:
        lines.append("| 级别 | 规则编号 | 位置 | 问题描述 | 修复建议 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for f in report.findings:
            loc = f"{f.component}.{f.pin}" if f.pin else (f.component or f.canvas)
            lines.append(
                f"| **{f.severity}** | `{f.rule_id}` | `{loc}` | {f.title}：{f.detail} | {f.suggestion} |"
            )

    lines.extend(["", "## 三、可自动执行的网络标签同步计划"])
    if not report.sync_actions:
        lines.append("无需自动同步网络标签。")
    else:
        lines.append("| 动作 | 引脚 | 原网络 | 目标网络（固件） | 坐标 (10mil) |")
        lines.append("| --- | --- | --- | --- | --- |")
        for a in report.sync_actions:
            lines.append(
                f"| `{a.action_type}` | `{a.component}.{a.pin}` | `{a.old_net or '<空>'}` | `{a.new_net}` | `({a.x}, {a.y})` |"
            )

    lines.extend(["", "## 四、自动推导的 PCB DRC 规则计划"])
    if not report.pcb_rules.net_classes and not report.pcb_rules.diff_pairs:
        lines.append("未推导出需额外建类的特殊网络。")
    else:
        if report.pcb_rules.net_classes:
            lines.append("### NetClass（网络类）")
            lines.append("| 网络类名 | 建议线宽 / 间距 (mil) | 包含网络 | 依据 |")
            lines.append("| --- | --- | --- | --- |")
            for nc in report.pcb_rules.net_classes:
                lines.append(
                    f"| `{nc.name}` | `{nc.track_width_mil}` / `{nc.clearance_mil}` | `{', '.join(nc.nets)}` | {nc.rationale} |"
                )
        if report.pcb_rules.diff_pairs:
            lines.append("")
            lines.append("### Differential Pairs（差分对）")
            lines.append("| 差分对名 | 正 / 负网络 | 目标阻抗 / 线宽 / 间距 | 依据 |")
            lines.append("| --- | --- | --- | --- |")
            for dp in report.pcb_rules.diff_pairs:
                lines.append(
                    f"| `{dp.name}` | `{dp.positive_net}` / `{dp.negative_net}` | `{dp.target_impedance_ohm}Ω` / `{dp.trace_width_mil}mil` / `{dp.gap_mil}mil` | {dp.rationale} |"
                )

    lines.append("")
    return "\n".join(lines)
