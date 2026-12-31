from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TOKEN_PATTERNS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{32,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)
MACHINE_PATH_PATTERN = re.compile(
    r"(?:[A-Za-z]:[\\/](?:Users|Home|Documents and Settings)[\\/]|"
    + "/" + "Users" + "/"
    + "|" + "/" + "home" + "/"
    + ")",
    re.IGNORECASE,
)
SENSITIVE_REFERENCE_PATTERN = re.compile(
    r"(?i)(?<![\w])(?P<path>\.env[\w.-]*|"
    r"(?:[^\s\"'`]+[/\\])?settings\.local\.json|"
    r"(?:[^\s\"'`]+[/\\])?mcp_config\.json|"
    r"(?:[^\s\"'`]+[/\\])?secrets\.yaml)(?![\w])"
)
PATCH_PATH_PATTERN = re.compile(
    r"^\*\*\* (?:Update|Add|Delete) File:\s*(.+?)\s*$", re.MULTILINE
)
PATH_KEYS = {
    "file",
    "filename",
    "file_name",
    "filepath",
    "file_path",
    "file_uri",
    "path",
    "relative_path",
    "relativepath",
    "target",
    "target_file",
}
COMMAND_KEYS = {"command", "cmd", "script", "shell"}


def _is_sensitive_path(value: str) -> bool:
    path = value.strip().strip("\"'`").replace("\\", "/")
    name = PurePosixPath(path).name.lower()
    return (
        (name.startswith(".env") and name != ".env.example")
        or name in {"settings.local.json", "mcp_config.json", "secrets.yaml"}
    )


def _sensitive_targets(value: Any, key: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for child_key, child in value.items():
            normalized_key = str(child_key).lower()
            if normalized_key in PATH_KEYS and isinstance(child, str):
                if _is_sensitive_path(child):
                    found.append(child)
            elif normalized_key in {"patch", "input"} and isinstance(child, str):
                for match in PATCH_PATH_PATTERN.finditer(child):
                    if _is_sensitive_path(match.group(1)):
                        found.append(match.group(1))
            elif normalized_key in COMMAND_KEYS and isinstance(child, str):
                for match in SENSITIVE_REFERENCE_PATTERN.finditer(child):
                    target = match.group("path")
                    if _is_sensitive_path(target):
                        found.append(target)
            else:
                found.extend(_sensitive_targets(child, normalized_key))
    elif isinstance(value, list):
        for child in value:
            found.extend(_sensitive_targets(child, key))
    elif isinstance(value, str) and key in {"patch", "input"}:
        for match in PATCH_PATH_PATTERN.finditer(value):
            if _is_sensitive_path(match.group(1)):
                found.append(match.group(1))
    return found


def _hook_guard() -> int:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        print(
            json.dumps(
                {
                    "permissionDecision": "deny",
                    "permissionDecisionReason": "Could not parse tool input; refusing the operation.",
                }
            )
        )
        return 0

    if not isinstance(event, dict):
        print(
            json.dumps(
                {
                    "permissionDecision": "deny",
                    "permissionDecisionReason": "Invalid tool event; refusing the operation.",
                }
            )
        )
        return 0

    tool_args = event.get("toolArgs", event.get("tool_input", {}))
    if isinstance(tool_args, str):
        try:
            tool_args = json.loads(tool_args)
        except json.JSONDecodeError:
            targets = [
                match.group("path")
                for match in SENSITIVE_REFERENCE_PATTERN.finditer(tool_args)
                if _is_sensitive_path(match.group("path"))
            ]
        else:
            targets = _sensitive_targets(tool_args)
    else:
        targets = _sensitive_targets(tool_args)
    targets = sorted(set(targets))
    if targets:
        print(
            json.dumps(
                {
                    "permissionDecision": "deny",
                    "permissionDecisionReason": (
                        "Repository hooks block direct access or edits to local/secret "
                        "configuration paths."
                    ),
                }
            )
        )
        return 0
    print("{}")
    return 0


def _tracked_paths() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE,
    )
    paths = [
        ROOT / item.decode("utf-8")
        for item in result.stdout.split(b"\0")
        if item
    ]
    return [path for path in paths if path.is_file()]


def _check_repository_patterns(quiet: bool = False) -> bool:
    failed = False
    for path in _tracked_paths():
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        relative_path = path.relative_to(ROOT).as_posix()
        if MACHINE_PATH_PATTERN.search(content):
            print(f"Machine-specific absolute path found in {relative_path}", file=sys.stderr)
            failed = True
        if any(pattern.search(content) for pattern in TOKEN_PATTERNS):
            print(f"Credential-like token pattern found in {relative_path}", file=sys.stderr)
            failed = True
    if not failed and not quiet:
        print("Secret/path pattern scan passed.")
    return not failed


def _run(
    command: list[str],
    env: dict[str, str] | None = None,
    hook_output: bool = False,
) -> bool:
    output_stream = sys.stderr if hook_output else None
    print(
        "+ " + subprocess.list2cmdline(command),
        file=output_stream,
        flush=True,
    )
    return (
        subprocess.run(
            command,
            cwd=ROOT,
            env=env,
            stdout=output_stream,
            stderr=output_stream,
            check=False,
        ).returncode
        == 0
    )


def _verification_commands(
    quick: bool,
    include_locust_smoke: bool = True,
) -> list[list[str]]:
    python = sys.executable
    commands = [
        [
            python,
            "-m",
            "ruff",
            "check",
            "gateway",
            "baseline",
            "benchmarks",
            "monitoring/gpu",
            "rag",
            "scripts",
        ],
    ]
    if quick:
        return commands
    commands.extend(
        [
            [
                python,
                "-m",
                "mypy",
                "--no-incremental",
                "gateway/app",
                "rag/app",
                "scripts/plot_benchmark.py",
                "scripts/verify.py",
            ],
            [
                python,
                "-m",
                "pytest",
                "scripts/test_verify.py",
                "gateway/tests",
                "rag/tests",
                "rag/eval",
                "baseline/tests",
                "monitoring/gpu/test_nvidia_smi_exporter.py",
                "benchmarks/test_plot_benchmark.py",
            ],
        ]
    )
    if include_locust_smoke:
        commands.append(
            [
                python,
                "-c",
                "import runpy; runpy.run_path('benchmarks/locustfile.py')",
            ]
        )
    return commands


def _run_verification(quick: bool, hook_output: bool = False) -> bool:
    if not _check_repository_patterns(quiet=hook_output):
        return False

    include_locust_smoke = not quick and importlib.util.find_spec("locust") is not None
    if not quick and not include_locust_smoke:
        print(
            "Skipping Locust import smoke; install benchmarks/requirements.txt to enable it.",
            file=sys.stderr if hook_output else sys.stdout,
        )

    environment = os.environ.copy()
    python_paths = ("gateway", "baseline", "monitoring/gpu", ".")
    environment["PYTHONPATH"] = os.pathsep.join(
        str(ROOT / entry) for entry in python_paths
    )
    passed = True
    for command in _verification_commands(quick, include_locust_smoke):
        if hook_output:
            result = subprocess.run(
                command,
                cwd=ROOT,
                env=environment,
                check=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            if result.stdout:
                print(result.stdout, file=sys.stderr, end="")
            command_passed = result.returncode == 0
        else:
            command_passed = _run(command, environment)
        passed = command_passed and passed
        if not command_passed:
            break

    if not quick and passed:
        if os.name == "nt":
            print(
                "Skipping bash syntax check on Windows; Ubuntu CI runs it.",
                file=sys.stderr if hook_output else sys.stdout,
            )
        elif shutil.which("bash"):
            passed = _run(
                ["bash", "-n", "benchmarks/run_sweep.sh"],
                environment,
                hook_output=hook_output,
            )
        else:
            print("bash is required for the benchmark shell syntax check.", file=sys.stderr)
            passed = False
        if passed:
            passed = _run(
                [sys.executable, "benchmarks/plot_results.py", "--help"],
                environment,
                hook_output=hook_output,
            )
        if passed:
            passed = _run(
                [sys.executable, "scripts/plot_benchmark.py", "--help"],
                environment,
                hook_output=hook_output,
            )
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description="Run OmniServe's shared verification gate.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--quick", action="store_true", help="Run path/secret scan and Ruff.")
    modes.add_argument(
        "--pre-tool-hook",
        action="store_true",
        help="Read a Copilot preToolUse JSON event from stdin and block sensitive paths.",
    )
    modes.add_argument(
        "--stop-hook",
        action="store_true",
        help="Run the full gate and emit a Copilot agentStop decision.",
    )
    args = parser.parse_args()

    if args.pre_tool_hook:
        return _hook_guard()
    if args.stop_hook:
        passed = _run_verification(quick=False, hook_output=True)
        output = (
            {"decision": "allow"}
            if passed
            else {
                "decision": "block",
                "reason": "Shared verification failed. Fix the reported check and try again.",
            }
        )
        print(json.dumps(output))
        return 0

    return 0 if _run_verification(quick=args.quick) else 1


if __name__ == "__main__":
    raise SystemExit(main())
