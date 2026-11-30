"""Reproducible simulator and generic-synthesis screen for world-map mappers.

The screen checks the frozen ready/valid ABI against an independent Python
integer oracle.  Its synthesis figures are technology-independent structural
screens and MUST NOT be represented as 45 nm PPA.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import types
import hashlib
import tempfile
import time
from typing import Any, Mapping, Sequence

try:
    from .tooling import (
        CLAIM_BOUNDARY, Tool, ToolingError, command_ok, environment_receipt,
        resolve_tools, run_bounded, sha256_file, tool_receipt,
        write_json_exclusive,
    )
except ImportError:  # Direct execution: python worldmap/rtl_screen.py
    from tooling import (  # type: ignore
        CLAIM_BOUNDARY, Tool, ToolingError, command_ok, environment_receipt,
        resolve_tools, run_bounded, sha256_file, tool_receipt,
        write_json_exclusive,
    )


ABI = {
    "clk": ("input", 1), "rst_n": ("input", 1),
    "in_valid": ("input", 1), "in_ready": ("output", 1),
    "in_x": ("input", 24), "in_y": ("input", 24), "in_z": ("input", 24),
    "out_valid": ("output", 1), "out_ready": ("input", 1),
    "out_addr": ("output", 32), "out_error": ("output", 1),
}


@dataclass(frozen=True)
class MapperSpec:
    kind: str
    module: str
    filename: str
    width_log2: int
    height_log2: int
    dependencies: tuple[str, ...] = ()

    @property
    def grid(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "width": 1 << self.width_log2,
            "height": 1 << self.height_log2,
        }


# Frozen minimum 0.5-degree sampled configurations supplied by the campaign.
DEFAULT_SPECS = {
    "erp": MapperSpec("erp", "wm_erp_mapper", "wm_erp_mapper.sv", 9, 8,
                      ("wm_erp_constants_q30.svh",)),
    "oct": MapperSpec("oct", "wm_octa_mapper", "wm_octa_mapper.sv", 9, 9),
    "cube": MapperSpec("cube", "wm_cube_mapper", "wm_cube_mapper.sv", 8, 8),
}


TEST_RAYS: tuple[tuple[int, int, int], ...] = (
    (0, 0, 0),
    (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0),
    (0, 0, 1), (0, 0, -1),
    (8_388_607, 8_388_607, 8_388_607),
    (-8_388_608, -8_388_608, -8_388_608),
    (-8_388_608, 8_388_607, 1),
    (1, -8_388_608, 8_388_607),
    (123_457, -765_431, 3_333_331),
    (-4_194_304, 2_097_153, -1_048_577),
    (7, 7, -7), (-17, 29, 31),
)


def _load_geometry(path: Path) -> Any:
    # Bind relative imports to the selected oracle's directory, never another
    # worktree's worldmap package already present in sys.modules.
    package_name = '_worldmap_screen_' + hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16]
    package = types.ModuleType(package_name)
    package.__path__ = [str(path.resolve().parent)]
    sys.modules[package_name] = package
    spec = importlib.util.spec_from_file_location(package_name + '.geometry', path)
    if spec is None or spec.loader is None:
        raise ToolingError(f"cannot import geometry oracle {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "project_fixed", None)):
        raise ToolingError("geometry oracle lacks project_fixed")
    return module


def expected_vectors(spec: MapperSpec, geometry_path: Path,
                     rays: Sequence[tuple[int, int, int]] = TEST_RAYS
                     ) -> list[dict[str, Any]]:
    geometry = _load_geometry(geometry_path)
    result = []
    for ray in rays:
        if ray == (0, 0, 0):
            address, error = 0, 1
        else:
            address, error = int(geometry.project_fixed(ray, spec.grid)), 0
        cells = (6 if spec.kind == "cube" else 1) << (
            spec.width_log2 + spec.height_log2)
        if not error and not 0 <= address < cells:
            raise ToolingError(f"oracle emitted illegal {spec.kind} address {address}")
        result.append({"ray": list(ray), "address": address, "error": error})
    return result


def generate_testbench(spec: MapperSpec, vectors: Sequence[Mapping[str, Any]]) -> str:
    """Generate a self-checking protocol, stall, conservation and II bench."""
    assignments: list[str] = []
    for index, item in enumerate(vectors):
        x, y, z = item["ray"]
        assignments.extend((
            f"    xs[{index}] = {int(x)}; ys[{index}] = {int(y)}; zs[{index}] = {int(z)};",
            f"    exp_addr[{index}] = 32'd{int(item['address'])}; exp_err[{index}] = 1'b{int(item['error'])};",
        ))
    init = "\n".join(assignments)
    return f"""`timescale 1ns/1ps
module tb;
  localparam integer N = {len(vectors)};
  logic clk = 0, rst_n = 0, in_valid = 0, out_ready = 0;
  logic in_ready, out_valid, out_error;
  logic signed [23:0] in_x = 0, in_y = 0, in_z = 0;
  logic [31:0] out_addr;
  integer signed xs [0:N-1], ys [0:N-1], zs [0:N-1];
  logic [31:0] exp_addr [0:N-1];
  logic exp_err [0:N-1];
  integer cycle, accepted, retired, accept_cycle [0:N-1];
  integer latency_min, latency_max, gap_min, gap_max, last_accept;
  integer i, snap_addr, snap_error;

  {spec.module} #(.WIDTH_LOG2({spec.width_log2}), .HEIGHT_LOG2({spec.height_log2})) dut (
    .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_ready(in_ready),
    .in_x(in_x), .in_y(in_y), .in_z(in_z), .out_valid(out_valid),
    .out_ready(out_ready), .out_addr(out_addr), .out_error(out_error));
  always #5 clk = ~clk;

  always @(posedge clk) begin
    cycle = cycle + 1;
    if (!rst_n) begin
      accepted = 0; retired = 0; latency_min = 1000000; latency_max = -1;
      gap_min = 1000000; gap_max = -1; last_accept = -1;
    end else begin
      if (in_valid && in_ready) begin
        if (accepted >= N) $fatal(1, "duplicate acceptance");
        accept_cycle[accepted] = cycle;
        if (last_accept >= 0) begin
          if ((cycle-last_accept) < gap_min) gap_min = cycle-last_accept;
          if ((cycle-last_accept) > gap_max) gap_max = cycle-last_accept;
        end
        last_accept = cycle; accepted = accepted + 1;
      end
      if (out_valid && out_ready) begin
        if (retired >= accepted) $fatal(1, "output without accepted input");
        if (out_addr !== exp_addr[retired] || out_error !== exp_err[retired])
          $fatal(1, "payload mismatch idx=%0d got=%0d/%0d expected=%0d/%0d",
                 retired, out_addr, out_error, exp_addr[retired], exp_err[retired]);
        if ((cycle-accept_cycle[retired]) < latency_min)
          latency_min = cycle-accept_cycle[retired];
        if ((cycle-accept_cycle[retired]) > latency_max)
          latency_max = cycle-accept_cycle[retired];
        retired = retired + 1;
      end
    end
  end

  task automatic reset_dut;
    begin
      @(negedge clk); rst_n = 0; in_valid = 0; out_ready = 0;
      repeat (3) @(posedge clk);
      @(negedge clk); rst_n = 1;
      @(posedge clk);
      if (!in_ready) $fatal(1, "in_ready not restored after reset");
      if (out_valid) $fatal(1, "hidden output survived reset");
    end
  endtask

  task automatic offer(input integer index);
    begin
      @(negedge clk);
      in_x = xs[index]; in_y = ys[index]; in_z = zs[index]; in_valid = 1;
      while (!in_ready) @(negedge clk);
      @(posedge clk); #1; in_valid = 0;
    end
  endtask

  initial begin
    cycle = 0;
{init}
    // Phase 1: every result is stalled for three full edges.  Payload and
    // valid must remain stable, including the zero/error response.
    reset_dut();
    for (i = 0; i < N; i = i + 1) begin
      offer(i);
      while (!out_valid) @(negedge clk);
      snap_addr = out_addr; snap_error = out_error;
      repeat (3) begin
        @(posedge clk); #1;
        if (!out_valid) $fatal(1, "valid dropped while stalled idx=%0d", i);
        if (out_addr !== snap_addr || out_error !== snap_error)
          $fatal(1, "payload changed while stalled idx=%0d", i);
      end
      @(negedge clk); out_ready = 1;
      @(posedge clk); #1; out_ready = 0;
      while (retired != i+1) @(posedge clk);
    end
    repeat (2) @(posedge clk);
    if (out_valid || accepted != N || retired != N)
      $fatal(1, "protocol conservation failure accepted=%0d retired=%0d", accepted, retired);
    $display("WM_RESULT phase=protocol accepted=%0d retired=%0d latency_min=%0d latency_max=%0d",
             accepted, retired, latency_min, latency_max);

    // Phase 2: always-ready sink and earliest legal source presentation.
    reset_dut();
    out_ready = 1;
    fork
      begin
        for (i = 0; i < N; i = i + 1) offer(i);
      end
      begin
        while (retired != N) @(posedge clk);
      end
    join
    in_valid = 0;
    repeat (2) @(posedge clk);
    if (out_valid || accepted != N || retired != N)
      $fatal(1, "throughput conservation failure accepted=%0d retired=%0d", accepted, retired);
    $display("WM_RESULT phase=throughput accepted=%0d retired=%0d latency_min=%0d latency_max=%0d ii_min=%0d ii_max=%0d",
             accepted, retired, latency_min, latency_max, gap_min, gap_max);
    $display("WM_SCREEN_PASS");
    $finish;
  end
endmodule
"""


_RESULT_RE = re.compile(r"WM_RESULT\s+(.+)")


def _parse_key_values(text: str) -> dict[str, dict[str, int]]:
    phases: dict[str, dict[str, int]] = {}
    for match in _RESULT_RE.finditer(text):
        fields: dict[str, str] = {}
        for token in match.group(1).split():
            key, value = token.split("=", 1)
            fields[key] = value
        phase = fields.pop("phase")
        phases[phase] = {key: int(value) for key, value in fields.items()}
    return phases


def _timed_command(command: list[str], resource_path: Path) -> list[str]:
    timer = Path("/usr/bin/time")
    if timer.is_file():
        return [str(timer), "-v", "-o", str(resource_path), *command]
    return command


def _parse_peak_rss(path: Path) -> int | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", text)
    return int(match.group(1)) if match else None


def run_simulation(spec: MapperSpec, source: Path, include_dir: Path,
                   geometry_path: Path, tools: Mapping[str, Tool], work: Path,
                   timeout_s: float = 180.0) -> dict[str, Any]:
    vectors = expected_vectors(spec, geometry_path)
    bench = work / f"tb_{spec.kind}.sv"
    bench.write_text(generate_testbench(spec, vectors), encoding="utf-8")
    image = work / f"sim_{spec.kind}.vvp"
    compile_command = tools["iverilog"].command(
        "-I", str(include_dir), "-s", "tb", "-o", str(image),
        str(source), str(bench),
    )
    compile_resource = work / f"compile_{spec.kind}.resource.txt"
    compile_receipt = run_bounded(
        _timed_command(compile_command, compile_resource), cwd=work,
        env=tools["iverilog"].env(), timeout_s=timeout_s,
    )
    command_ok(compile_receipt, f"{spec.kind} compile")
    run_command = tools["vvp"].command(str(image))
    run_resource = work / f"simulate_{spec.kind}.resource.txt"
    run_receipt = run_bounded(
        _timed_command(run_command, run_resource), cwd=work,
        env=tools["vvp"].env(), timeout_s=timeout_s,
    )
    command_ok(run_receipt, f"{spec.kind} simulation")
    phases = _parse_key_values(run_receipt["stdout_tail"])
    if "WM_SCREEN_PASS" not in run_receipt["stdout_tail"] or set(phases) != {
        "protocol", "throughput"
    }:
        raise ToolingError(f"{spec.kind} simulation lacks complete PASS receipt")
    return {
        "status": "PASS", "vector_count": len(vectors), "vectors": vectors,
        "testbench_sha256": sha256_file(bench), "phases": phases,
        "compile": compile_receipt, "run": run_receipt,
        "compile_peak_rss_kib": _parse_peak_rss(compile_resource),
        "run_peak_rss_kib": _parse_peak_rss(run_resource),
        "checks": ["abi_compile", "synchronous_reset", "zero_error",
                   "oracle_exact_address", "legal_address", "conservation",
                   "stalled_valid_and_payload_stability", "latency", "initiation_interval"],
    }


def _yosys_quote(path: Path) -> str:
    # Yosys quoted-string syntax accepts forward slashes and backslash escapes.
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def validate_abi_json(path: Path, module: str) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    modules = data.get("modules", {})
    if module not in modules:
        raise ToolingError(f"Yosys JSON lacks top module {module}")
    ports = modules[module].get("ports", {})
    observed = {name: (info.get("direction"), len(info.get("bits", [])))
                for name, info in ports.items()}
    if observed != ABI:
        raise ToolingError(f"frozen ABI mismatch: expected={ABI}, observed={observed}")
    return {name: {"direction": direction, "width": width}
            for name, (direction, width) in observed.items()}


def _extract_json_object(text: str) -> dict[str, Any]:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise ToolingError("Yosys stat output lacks JSON object")
    return json.loads(text[start:end + 1])


def _module_stats(stat: Mapping[str, Any], module: str) -> Mapping[str, Any]:
    modules = stat.get("modules", {})
    for key in (module, "\\" + module):
        if key in modules:
            return modules[key]
    if len(modules) == 1:
        return next(iter(modules.values()))
    raise ToolingError(f"generic stat lacks module {module}")


def run_generic_synthesis(spec: MapperSpec, source: Path, include_dir: Path,
                          tools: Mapping[str, Tool], work: Path,
                          timeout_s: float = 900.0) -> dict[str, Any]:
    abi_path = work / f"{spec.kind}_abi.json"
    netlist_path = work / f"{spec.kind}_generic_netlist.json"
    script_path = work / f"{spec.kind}_synth.ys"
    script = "\n".join((
        f"read_verilog -sv -I{_yosys_quote(include_dir)} {_yosys_quote(source)}",
        f"chparam -set WIDTH_LOG2 {spec.width_log2} -set HEIGHT_LOG2 {spec.height_log2} {spec.module}",
        f"hierarchy -check -top {spec.module}",
        "proc",
        "opt_clean",
        f"write_json {_yosys_quote(abi_path)}",
        f"synth -top {spec.module}",
        "check",
        f"write_json {_yosys_quote(netlist_path)}",
        "stat -width",
        "ltp -noff",
        "",
    ))
    script_path.write_text(script, encoding="utf-8")
    command = tools["yosys"].command("-q", "-s", str(script_path))
    resource_path = work / f"synth_{spec.kind}.resource.txt"
    receipt = run_bounded(
        _timed_command(command, resource_path), cwd=work,
        env=tools["yosys"].env(), timeout_s=timeout_s,
    )
    command_ok(receipt, f"{spec.kind} generic synthesis")
    abi = validate_abi_json(abi_path, spec.module)
    netlist = json.loads(netlist_path.read_text(encoding="utf-8"))
    module_data = netlist.get("modules", {}).get(spec.module)
    if not isinstance(module_data, dict):
        raise ToolingError(f"generic netlist lacks module {spec.module}")
    cell_objects = module_data.get("cells", {})
    cells: dict[str, int] = {}
    for cell in cell_objects.values():
        cell_type = str(cell.get("type", "<unknown>"))
        cells[cell_type] = cells.get(cell_type, 0) + 1
    netnames = module_data.get("netnames", {})
    memories = module_data.get("memories", {})
    memory_bits = sum(int(item.get("width", 0)) * int(item.get("size", 0))
                      for item in memories.values())
    sequential_cells = sum(int(count) for name, count in cells.items()
                           if any(mark in name.upper() for mark in
                                  ("DFF", "LATCH", "SDFF", "ADFF")))
    ltp_match = re.search(r"Longest topological path[^\n]*length\s+(\d+)",
                          receipt["stdout_tail"] + receipt["stderr_tail"], re.I)
    return {
        "status": "PASS", "classification": CLAIM_BOUNDARY,
        "abi": abi, "script_sha256": sha256_file(script_path),
        "command": receipt,
        "peak_rss_kib": _parse_peak_rss(resource_path),
        "generic_resources": {
            "num_wires_netlist": len(netnames),
            "num_wire_bits_netlist_sum": sum(len(item.get("bits", []))
                                                for item in netnames.values()),
            "num_memories": len(memories),
            "num_memory_bits": memory_bits,
            "num_cells": len(cell_objects),
            "num_cells_by_type": cells,
            "sequential_cell_count_heuristic": sequential_cells,
            "topological_path_length_if_reported": int(ltp_match.group(1)) if ltp_match else None,
        },
        "limitations": [
            "technology-independent generic cell counts only",
            "no standard-cell library, timing constraint, place/route, power, or 45nm PPA",
            "cell-type counts are not cross-tool area units",
        ],
    }


def screen_candidate(spec: MapperSpec, rtl_dir: Path, geometry_path: Path,
                     tools: Mapping[str, Tool], work: Path,
                     simulation_timeout_s: float, synthesis_timeout_s: float
                     ) -> dict[str, Any]:
    source = (rtl_dir / spec.filename).resolve()
    if not source.is_file():
        raise ToolingError(f"missing RTL source {source}")
    files = [source, *((rtl_dir / name).resolve() for name in spec.dependencies)]
    for item in files:
        if not item.is_file():
            raise ToolingError(f"missing RTL dependency {item}")
    started = time.time()
    simulation = run_simulation(spec, source, rtl_dir, geometry_path, tools, work,
                                simulation_timeout_s)
    # This call is deliberately synchronous: candidates are synthesized serially.
    synthesis = run_generic_synthesis(spec, source, rtl_dir, tools, work,
                                      synthesis_timeout_s)
    return {
        "status": "PASS", "kind": spec.kind, "module": spec.module,
        "parameters": {"WIDTH_LOG2": spec.width_log2,
                       "HEIGHT_LOG2": spec.height_log2},
        "grid": spec.grid,
        "source_files": [{"path": str(path), "bytes": path.stat().st_size,
                          "sha256": sha256_file(path)} for path in files],
        "simulation": simulation, "generic_synthesis": synthesis,
        "wall_seconds": round(time.time() - started, 6),
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl-dir", type=Path, required=True)
    parser.add_argument("--geometry", type=Path, required=True)
    parser.add_argument("--tools", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate", choices=tuple(DEFAULT_SPECS), action="append")
    parser.add_argument("--simulation-timeout", type=float, default=180.0)
    parser.add_argument("--synthesis-timeout", type=float, default=900.0)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    tools = resolve_tools(args.tools)
    selected = args.candidate or ["erp", "oct", "cube"]
    if len(set(selected)) != len(selected):
        raise SystemExit("duplicate --candidate")
    started = time.time()
    result: dict[str, Any] = {
        "schema": "worldmap_rtl_screen_v1",
        "classification": CLAIM_BOUNDARY,
        "serial_synthesis": True,
        "quality_configuration_authority": "frozen sampled <=0.5 degree campaign",
        "geometry_oracle": {"path": str(args.geometry.resolve()),
                            "sha256": sha256_file(args.geometry)},
        "geometry_dependencies": {
            str(path): sha256_file(path)
            for path in (args.geometry.resolve().parent / 'erp_constants.py',
                         args.geometry.resolve().parent / 'generated/erp_constants_q30.json')
            if path.is_file()
        },
        "rtl_directory": str(args.rtl_dir.resolve()),
        "environment": environment_receipt(),
        "tools": {name: tool_receipt(tool) for name, tool in tools.items()},
        "candidates": [],
    }
    with tempfile.TemporaryDirectory(prefix="worldmap_rtl_screen_") as directory:
        work = Path(directory)
        for name in selected:  # Intentionally serial under the 5.5 GiB limit.
            try:
                item = screen_candidate(
                    DEFAULT_SPECS[name], args.rtl_dir.resolve(),
                    args.geometry.resolve(), tools, work,
                    args.simulation_timeout, args.synthesis_timeout,
                )
            except Exception as exc:
                item = {"status": "FAIL", "kind": name,
                        "error_type": type(exc).__name__, "error": str(exc)}
            result["candidates"].append(item)
    result["wall_seconds"] = round(time.time() - started, 6)
    result["status"] = "PASS" if all(
        item.get("status") == "PASS" for item in result["candidates"]
    ) else "FAIL"
    write_json_exclusive(args.output, result)
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = (
    "ABI", "DEFAULT_SPECS", "MapperSpec", "TEST_RAYS", "expected_vectors",
    "generate_testbench", "main", "run_generic_synthesis", "run_simulation",
    "screen_candidate", "validate_abi_json",
)
