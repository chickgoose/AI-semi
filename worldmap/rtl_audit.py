"""Independent static and protocol audit for the frozen worldmap mapper ABI.

Static checks are deliberately reported separately from simulation.  A clean static
result is never promoted to a functional RTL PASS.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path


MODULES = ("wm_octa_mapper", "wm_cube_mapper", "wm_erp_mapper")
PORTS = (
    "clk", "rst_n", "in_valid", "in_ready", "in_x", "in_y", "in_z",
    "out_valid", "out_ready", "out_addr", "out_error",
)


@dataclass(frozen=True)
class Issue:
    code: str
    module: str
    message: str
    path: str | None = None


def _without_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def _module_block(text: str, module: str) -> str | None:
    clean = _without_comments(text)
    match = re.search(
        rf"\bmodule\s+{re.escape(module)}\b(?P<body>.*?)\bendmodule\b",
        clean,
        flags=re.S,
    )
    return None if match is None else match.group(0)


def audit_text(text: str, module: str, path: str | None = None) -> list[Issue]:
    """Check only declarations visible in source; do not infer behavior."""
    block = _module_block(text, module)
    if block is None:
        return [Issue("missing_module", module, "module declaration not found", path)]
    # The first declaration terminator closes the ANSI port list.  Signal uses in
    # the module body must not masquerade as ABI ports.
    header = block.split(");", 1)[0]
    issues: list[Issue] = []
    for port in PORTS:
        if re.search(rf"\b{re.escape(port)}\b", header) is None:
            issues.append(Issue("missing_port", module, f"missing ABI port {port}", path))
    for name in ("in_x", "in_y", "in_z"):
        declaration = re.search(
            rf"\binput\b\s*(?:wire|logic|reg)?\s*(?P<decl>signed\s+\[\s*23\s*:\s*0\s*\])\s*{re.escape(name)}\b",
            block,
            flags=re.S,
        )
        if declaration is None:
            issues.append(Issue("bad_xyz_width", module, f"{name} must be signed [23:0]", path))
    addr_decl = re.search(
        r"\boutput\b\s*(?:wire|logic|reg)?\s*\[\s*31\s*:\s*0\s*\]\s*out_addr\b",
        block,
        flags=re.S,
    )
    if addr_decl is None:
        issues.append(Issue("bad_addr_width", module, "out_addr must be [31:0]", path))
    for parameter in ("WIDTH_LOG2", "HEIGHT_LOG2"):
        if re.search(rf"\bparameter\b[^;#)]*\b{parameter}\b", block, flags=re.S) is None:
            issues.append(Issue("missing_parameter", module, f"missing parameter {parameter}", path))
    if re.search(r"(?:always_ff|always)\s*@\s*\(\s*posedge\s+clk\s*\)", block) is None:
        issues.append(Issue("missing_clocked_process", module, "no posedge clk process found", path))
    if re.search(r"\bif\s*\(\s*!\s*rst_n\s*\)", block) is None:
        issues.append(Issue("reset_not_visible", module, "synchronous active-low reset branch not visible", path))
    return issues


def discover_sources(rtl_root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for path in sorted(rtl_root.rglob("*.sv")) + sorted(rtl_root.rglob("*.v")):
        text = path.read_text(encoding="utf-8")
        for module in MODULES:
            if module not in found and _module_block(text, module) is not None:
                found[module] = path
    return found


def audit_tree(rtl_root: Path) -> dict:
    sources = discover_sources(rtl_root) if rtl_root.is_dir() else {}
    issues: list[Issue] = []
    for module in MODULES:
        path = sources.get(module)
        if path is None:
            issues.append(Issue("missing_module", module, "module not found below RTL root", None))
        else:
            issues.extend(audit_text(path.read_text(encoding="utf-8"), module, str(path)))
    return {
        "rtl_root": str(rtl_root),
        "modules": {name: str(path) for name, path in sorted(sources.items())},
        "static_status": "PASS" if not issues else "HOLD",
        "issues": [asdict(issue) for issue in issues],
        "scope": "declaration-level only; not functional proof",
    }


def run_protocol(rtl_root: Path, testbench: Path) -> dict:
    """Run one candidate-neutral protocol TB per mapper when Icarus is installed."""
    compiler_path, runtime_path = shutil.which("iverilog"), shutil.which("vvp")
    compiler_prefix: list[str] = []
    runtime_prefix: list[str] = []
    manifest_path = Path("/tmp/worldmap_tools_20260909.json")
    if (compiler_path is None or runtime_path is None) and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))["simulator"]
        compiler_path, runtime_path = manifest["compiler"], manifest["runtime"]
        compiler_prefix = list(manifest.get("required_compile_prefix_args", []))
        runtime_prefix = list(manifest.get("required_runtime_prefix_args", []))
    if compiler_path is None or runtime_path is None:
        return {"protocol_status": "NOT_RUN", "reason": "iverilog/vvp unavailable"}
    discovered = discover_sources(rtl_root)
    missing = [name for name in MODULES if name not in discovered]
    if missing:
        return {"protocol_status": "HOLD", "reason": f"missing RTL modules: {', '.join(missing)}"}
    all_sources = sorted({str(path) for path in discovered.values()})
    runs: dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix="worldmap_rtl_audit_") as tmp:
        for module in MODULES:
            cells = 96 if module == "wm_cube_mapper" else 16
            output = Path(tmp) / module
            command = [
                compiler_path, *compiler_prefix, "-g2012", "-I", str(rtl_root), f"-DDUT_MODULE={module}",
                "-s", "wm_mapper_protocol_tb",
                f"-Pwm_mapper_protocol_tb.CELL_COUNT={cells}",
                "-o", str(output), str(testbench), *all_sources,
            ]
            compiled = subprocess.run(command, text=True, capture_output=True, check=False)
            if compiled.returncode:
                runs[module] = {
                    "status": "FAIL_COMPILE", "command": command,
                    "stdout": compiled.stdout, "stderr": compiled.stderr,
                }
                continue
            simulated = subprocess.run(
                [runtime_path, *runtime_prefix, str(output)],
                text=True, capture_output=True, check=False,
            )
            runs[module] = {
                "status": "PASS" if simulated.returncode == 0 else "FAIL_PROTOCOL",
                "command": command, "stdout": simulated.stdout, "stderr": simulated.stderr,
            }
    return {
        "protocol_status": "PASS" if runs and all(run["status"] == "PASS" for run in runs.values()) else "HOLD",
        "runs": runs,
        "scope": "ready/valid stability, accepted/retired conservation, reset flush, zero/extreme inputs",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rtl-root", type=Path, default=Path("rtl/worldmap"))
    parser.add_argument("--run-protocol", action="store_true")
    parser.add_argument(
        "--testbench", type=Path,
        default=Path("tests/worldmap/rtl_audit/wm_mapper_protocol_tb.sv"),
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = audit_tree(args.rtl_root)
    if args.run_protocol:
        report.update(run_protocol(args.rtl_root, args.testbench))
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0 if report["static_status"] == "PASS" and report.get("protocol_status", "PASS") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
