"""Portable, dependency-free tooling helpers for world-map RTL screens.

This module intentionally describes generic simulation/synthesis only.  It is
not a standard-cell, timing, power, or physical-design flow.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import time
from typing import Any, Mapping, Sequence


CLAIM_BOUNDARY = "GENERIC_SYNTHESIS_SCREEN_ONLY_NOT_45NM_PPA"


class ToolingError(RuntimeError):
    """Raised when a tool manifest or bounded command is unusable."""


@dataclass(frozen=True)
class Tool:
    name: str
    executable: Path
    prefix_args: tuple[str, ...] = ()
    environment: tuple[tuple[str, str], ...] = ()

    def command(self, *args: str) -> list[str]:
        return [str(self.executable), *self.prefix_args, *args]

    def env(self) -> dict[str, str]:
        result = os.environ.copy()
        result.update(dict(self.environment))
        return result


def sha256_file(path: os.PathLike[str] | str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_json_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False) + "\n").encode("utf-8")


def write_json_exclusive(path: os.PathLike[str] | str, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(target, flags, 0o644)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(canonical_json_bytes(value))
    except BaseException:
        try:
            target.unlink()
        except FileNotFoundError:
            pass
        raise


def _list_of_strings(value: Any, field: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ToolingError(f"{field} must be a list of strings")
    return tuple(value)


def _executable(path: Any, field: str) -> Path:
    if not isinstance(path, str) or not path:
        raise ToolingError(f"{field} must be a nonempty path")
    result = Path(path).resolve()
    if not result.is_file() or not os.access(result, os.X_OK):
        raise ToolingError(f"{field} is not executable: {result}")
    return result


def load_tool_manifest(path: os.PathLike[str] | str) -> dict[str, Any]:
    try:
        manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ToolingError(f"cannot load tool manifest {path}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ToolingError("tool manifest root must be an object")
    if manifest.get("schema") != "worldmap_tool_availability_v1":
        raise ToolingError("unsupported tool manifest schema")
    for key in ("simulator", "generic_synthesis"):
        if not isinstance(manifest.get(key), dict):
            raise ToolingError(f"tool manifest lacks {key}")
    return manifest


def resolve_tools(manifest_path: os.PathLike[str] | str | None = None) -> dict[str, Tool]:
    """Resolve tools from the pinned manifest, environment, or PATH.

    The manifest is preferred because scoped packages may require nonstandard
    library/search prefixes.  Environment/PATH fallback supports normal hosts.
    """
    if manifest_path is not None:
        data = load_tool_manifest(manifest_path)
        sim = data["simulator"]
        syn = data["generic_synthesis"]
        environment = syn.get("required_environment", {})
        if not isinstance(environment, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in environment.items()
        ):
            raise ToolingError("generic_synthesis.required_environment must be strings")
        return {
            "iverilog": Tool(
                "iverilog", _executable(sim.get("compiler"), "simulator.compiler"),
                _list_of_strings(sim.get("required_compile_prefix_args"),
                                 "simulator.required_compile_prefix_args"),
            ),
            "vvp": Tool(
                "vvp", _executable(sim.get("runtime"), "simulator.runtime"),
                _list_of_strings(sim.get("required_runtime_prefix_args"),
                                 "simulator.required_runtime_prefix_args"),
            ),
            "yosys": Tool(
                "yosys", _executable(syn.get("executable"),
                                      "generic_synthesis.executable"),
                (), tuple(sorted(environment.items())),
            ),
        }

    resolved: dict[str, Tool] = {}
    for name, env_name in (("iverilog", "WORLDMAP_IVERILOG"),
                           ("vvp", "WORLDMAP_VVP"),
                           ("yosys", "WORLDMAP_YOSYS")):
        candidate = os.environ.get(env_name) or shutil.which(name)
        if not candidate:
            raise ToolingError(f"{name} unavailable; pass --tools")
        resolved[name] = Tool(name, _executable(candidate, name))
    return resolved


def quote_command(command: Sequence[str]) -> str:
    return shlex.join(command)


def run_bounded(
    command: Sequence[str], *, cwd: os.PathLike[str] | str | None = None,
    env: Mapping[str, str] | None = None, timeout_s: float = 120.0,
) -> dict[str, Any]:
    """Run a command with a timeout and return a reproducibility receipt."""
    if timeout_s <= 0:
        raise ValueError("timeout_s must be positive")
    started = time.monotonic()
    try:
        process = subprocess.run(
            list(command), cwd=cwd, env=None if env is None else dict(env),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_s,
            check=False,
        )
        timed_out = False
        stdout, stderr = process.stdout, process.stderr
        returncode: int | None = process.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = exc.stdout or b""
        stderr = exc.stderr or b""
        returncode = None
    wall = time.monotonic() - started
    limit = 8192
    return {
        "command": [str(x) for x in command],
        "command_shell_quoted": quote_command(command),
        "cwd": str(Path(cwd or os.getcwd()).resolve()),
        "timeout_s": timeout_s,
        "timed_out": timed_out,
        "returncode": returncode,
        "wall_seconds": round(wall, 6),
        "stdout_sha256": hashlib.sha256(stdout).hexdigest(),
        "stderr_sha256": hashlib.sha256(stderr).hexdigest(),
        "stdout_tail": stdout[-limit:].decode("utf-8", "replace"),
        "stderr_tail": stderr[-limit:].decode("utf-8", "replace"),
    }


def command_ok(receipt: Mapping[str, Any], label: str) -> None:
    if receipt.get("timed_out") or receipt.get("returncode") != 0:
        raise ToolingError(
            f"{label} failed (returncode={receipt.get('returncode')}, "
            f"timed_out={receipt.get('timed_out')}):\n"
            f"{receipt.get('stderr_tail', '')}\n{receipt.get('stdout_tail', '')}"
        )


def tool_receipt(tool: Tool) -> dict[str, Any]:
    version_args = ("-V",) if tool.name in {"iverilog", "vvp"} else ("--version",)
    version = run_bounded(tool.command(*version_args), env=tool.env(), timeout_s=10)
    # Icarus writes part of its version to stderr; preserving both hashes/tails
    # is more honest than normalising tool-specific output.
    return {
        "path": str(tool.executable),
        "sha256": sha256_file(tool.executable),
        "prefix_args": list(tool.prefix_args),
        "environment": dict(tool.environment),
        "version_probe": version,
    }


def environment_receipt() -> dict[str, Any]:
    memory: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            key, value = line.split(":", 1)
            if key in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                memory[key + "_kib"] = int(value.strip().split()[0])
    except (OSError, ValueError, IndexError):
        pass
    return {
        "python_executable": os.path.realpath(os.sys.executable),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor_count": os.cpu_count(),
        "memory_snapshot": memory,
    }


__all__ = (
    "CLAIM_BOUNDARY", "Tool", "ToolingError", "canonical_json_bytes",
    "command_ok", "environment_receipt", "load_tool_manifest", "quote_command",
    "resolve_tools", "run_bounded", "sha256_file", "tool_receipt",
    "write_json_exclusive",
)
