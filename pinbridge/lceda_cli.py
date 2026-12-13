from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


class LcedaCliError(RuntimeError):
    pass


def find_lceda_executable(explicit: str | None = None) -> str | None:
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env_exe = os.environ.get("PINBRIDGE_LCEDA_EXE")
    if env_exe:
        candidates.append(env_exe)
    for name in ("lceda-pro", "easyeda-pro"):
        which = shutil.which(name)
        if which:
            candidates.append(which)
    candidates.extend(
        [
            r"D:\lceda-pro\lceda-pro.exe",
            r"C:\Program Files\lceda-pro\lceda-pro.exe",
            r"C:\Program Files\easyeda-pro\easyeda-pro.exe",
        ]
    )
    for c in candidates:
        if c and Path(c).is_file():
            return str(Path(c))
    return None


class LcedaCli:
    """Thin, deterministic bridge over EasyEDA Pro v4.1.70+ built-in CLI."""

    def __init__(self, executable: str | None = None) -> None:
        self.executable = find_lceda_executable(executable)
        if not self.executable:
            raise LcedaCliError(
                "未找到嘉立创EDA专业版可执行文件 (lceda-pro.exe)。"
                "请安装 v4.1.70+ 并通过 PINBRIDGE_LCEDA_EXE 指定路径。"
            )

    def run_raw(self, args: list[str], timeout: int = 60) -> tuple[int, str, str]:
        # Using subprocess pipes avoids Windows PowerShell stdout-capture quirks on GUI PE binaries.
        cp = subprocess.run(
            [self.executable, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return cp.returncode, cp.stdout.strip(), cp.stderr.strip()

    def run_json(self, args: list[str], timeout: int = 60) -> dict[str, Any]:
        rc, out, err = self.run_raw(args, timeout=timeout)
        if not out:
            return {
                "ok": False,
                "error": {"code": "EMPTY_OUTPUT", "message": err or f"exit code {rc}"},
            }
        # CLI occasionally prefixes blank lines; locate first JSON object
        idx = out.find("{")
        payload = out[idx:] if idx >= 0 else out
        try:
            return json.loads(payload)
        except json.JSONDecodeError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "INVALID_JSON",
                    "message": f"{exc}: {out[:300]}",
                },
            }

    def version_header(self) -> str:
        _, out, _ = self.run_raw(["--help"], timeout=15)
        for line in out.splitlines():
            if line.strip():
                return line.strip()
        return ""

    def doctor(self) -> dict[str, Any]:
        return self.run_json(["doctor"], timeout=15)

    def mode_query(self) -> dict[str, Any]:
        return self.run_json(["mode", "query"], timeout=15)

    def format_validate(
        self, file_path: str | Path, lenient: bool = False, max_problems: int = 30
    ) -> dict[str, Any]:
        args = [
            "format",
            "validate",
            "--file",
            str(Path(file_path).resolve()).replace("\\", "/"),
            "--max-problems",
            str(max_problems),
        ]
        if lenient:
            args.extend(["--lenient", "true"])
        return self.run_json(args, timeout=30)

    def open_session(
        self, project_path: str | Path | None = None, headless: bool = True
    ) -> dict[str, Any]:
        args = ["open", "--headless", "true" if headless else "false"]
        if project_path:
            args.extend(["--path", str(Path(project_path).resolve()).replace("\\", "/")])
        return self.run_json(args, timeout=45)

    def close_session(self, session_id: str, destroy: bool = True) -> dict[str, Any]:
        args = ["session", "close", "--session", str(session_id)]
        if destroy:
            args.append("--destroy")
        return self.run_json(args, timeout=20)

    def stop_server(self) -> dict[str, Any]:
        return self.run_json(["stop"], timeout=15)

    def invoke_js(
        self,
        session_id: str,
        js_code: str,
        call_args: dict[str, Any] | None = None,
        timeout_ms: int = 30000,
    ) -> dict[str, Any]:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".js", encoding="utf-8", delete=False
        ) as tf:
            tf.write(js_code)
            code_file = tf.name
        try:
            args = [
                "invoke",
                "--session",
                str(session_id),
                "--code-file",
                code_file.replace("\\", "/"),
                "--timeout",
                str(timeout_ms),
            ]
            if call_args is not None:
                args.extend(["--args", json.dumps(call_args, ensure_ascii=False)])
            return self.run_json(args, timeout=max(30, timeout_ms // 1000 + 15))
        finally:
            try:
                Path(code_file).unlink(missing_ok=True)
            except OSError:
                pass
