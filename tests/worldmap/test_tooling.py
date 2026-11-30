"""Tests for the portable world-map RTL simulation/synthesis screen."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from worldmap.rtl_screen import (
    ABI, MapperSpec, generate_testbench, run_generic_synthesis, _load_geometry,
    run_simulation, validate_abi_json,
)
from worldmap.tooling import (
    CLAIM_BOUNDARY, ToolingError, canonical_json_bytes, load_tool_manifest,
    resolve_tools, write_json_exclusive,
)


TOOLS_MANIFEST = Path("/tmp/worldmap_tools_20260909.json")


GOOD_MAPPER = r"""
module fixture_mapper #(
  parameter integer WIDTH_LOG2=2, parameter integer HEIGHT_LOG2=2
) (
  input logic clk, input logic rst_n, input logic in_valid,
  output logic in_ready, input logic signed [23:0] in_x,
  input logic signed [23:0] in_y, input logic signed [23:0] in_z,
  output logic out_valid, input logic out_ready,
  output logic [31:0] out_addr, output logic out_error
);
  assign in_ready = !out_valid || out_ready;
  always_ff @(posedge clk) begin
    if (!rst_n) begin out_valid <= 0; out_addr <= 0; out_error <= 0; end
    else if (in_valid && in_ready) begin
      out_valid <= 1;
      out_error <= (in_x == 0 && in_y == 0 && in_z == 0);
      out_addr <= (in_x == 0 && in_y == 0 && in_z == 0) ? 0 : {28'd0,in_x[3:0]};
    end else if (out_valid && out_ready) out_valid <= 0;
  end
endmodule
"""


BAD_STALL_MAPPER = GOOD_MAPPER.replace(
    "end else if (out_valid && out_ready) out_valid <= 0;",
    "end else if (out_valid && out_ready) out_valid <= 0; "
    "else if (out_valid && !out_ready) out_addr <= out_addr + 1;",
)


GEOMETRY = """\
def project_fixed(ray, grid):
    return ray[0] & 15
"""


class ToolingUnitTests(unittest.TestCase):
    def test_oracle_relative_import_binds_selected_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'erp_constants.py').write_text('VALUE = 73\n')
            (path / 'geometry.py').write_text('from .erp_constants import VALUE\ndef project_fixed(ray, grid): return VALUE\n')
            self.assertEqual(_load_geometry(path / 'geometry.py').project_fixed((1,2,3), {}), 73)

    def test_canonical_and_exclusive_json(self) -> None:
        self.assertEqual(canonical_json_bytes({"z": 1, "a": "é"}),
                         '{"a":"é","z":1}\n'.encode())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.json"
            write_json_exclusive(path, {"b": 2, "a": 1})
            self.assertEqual(path.read_bytes(), b'{"a":1,"b":2}\n')
            with self.assertRaises(FileExistsError):
                write_json_exclusive(path, {})

    def test_malformed_manifest_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            path.write_text('{"schema":"wrong"}', encoding="utf-8")
            with self.assertRaises(ToolingError):
                load_tool_manifest(path)

    @unittest.skipUnless(TOOLS_MANIFEST.is_file(), "scoped tools not provisioned")
    def test_pinned_manifest_resolves_exact_tools(self) -> None:
        tools = resolve_tools(TOOLS_MANIFEST)
        self.assertEqual(str(tools["iverilog"].executable),
                         "/tmp/worldmap_tools_a9/root/usr/bin/iverilog")
        self.assertEqual(str(tools["vvp"].executable),
                         "/tmp/worldmap_tools_a9/root/usr/bin/vvp")
        self.assertEqual(str(tools["yosys"].executable),
                         "/tmp/worldmap_tools_a9/root/usr/bin/yosys")
        self.assertIn("-B", tools["iverilog"].prefix_args)
        self.assertIn("LD_LIBRARY_PATH", tools["yosys"].env())

    def test_abi_validation_exact_and_extra_port_rejected(self) -> None:
        module = {"ports": {name: {"direction": direction,
                                    "bits": list(range(width))}
                            for name, (direction, width) in ABI.items()}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "abi.json"
            path.write_text(json.dumps({"modules": {"fixture_mapper": module}}),
                            encoding="utf-8")
            observed = validate_abi_json(path, "fixture_mapper")
            self.assertEqual(observed["in_x"]["width"], 24)
            module["ports"]["debug"] = {"direction": "output", "bits": [1]}
            path.write_text(json.dumps({"modules": {"fixture_mapper": module}}),
                            encoding="utf-8")
            with self.assertRaises(ToolingError):
                validate_abi_json(path, "fixture_mapper")

    def test_generated_bench_contains_protocol_checks(self) -> None:
        spec = MapperSpec("oct", "fixture_mapper", "fixture.sv", 2, 2)
        bench = generate_testbench(spec, [
            {"ray": [0, 0, 0], "address": 0, "error": 1},
            {"ray": [1, 0, 0], "address": 1, "error": 0},
        ])
        for phrase in ("payload changed while stalled", "hidden output survived reset",
                       "output without accepted input", "WM_SCREEN_PASS", "ii_min"):
            self.assertIn(phrase, bench)


@unittest.skipUnless(TOOLS_MANIFEST.is_file(), "scoped tools not provisioned")
class RealToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tools = resolve_tools(TOOLS_MANIFEST)
        cls.spec = MapperSpec("oct", "fixture_mapper", "fixture.sv", 2, 2)

    def _fixture(self, directory: Path, rtl: str) -> tuple[Path, Path]:
        source = directory / "fixture.sv"
        geometry = directory / "geometry.py"
        source.write_text(rtl, encoding="utf-8")
        geometry.write_text(GEOMETRY, encoding="utf-8")
        return source, geometry

    def test_actual_icarus_reference_passes(self) -> None:
        with tempfile.TemporaryDirectory() as directory_name:
            directory = Path(directory_name)
            source, geometry = self._fixture(directory, GOOD_MAPPER)
            receipt = run_simulation(self.spec, source, directory, geometry,
                                     self.tools, directory, timeout_s=30)
            self.assertEqual(receipt["status"], "PASS")
            self.assertEqual(receipt["phases"]["protocol"]["retired"], 15)

    def test_actual_icarus_stall_payload_mutant_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory_name:
            directory = Path(directory_name)
            source, geometry = self._fixture(directory, BAD_STALL_MAPPER)
            with self.assertRaisesRegex(ToolingError, "simulation"):
                run_simulation(self.spec, source, directory, geometry,
                               self.tools, directory, timeout_s=30)

    def test_actual_serial_generic_synthesis_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as directory_name:
            directory = Path(directory_name)
            source, _ = self._fixture(directory, GOOD_MAPPER)
            receipt = run_generic_synthesis(self.spec, source, directory,
                                            self.tools, directory, timeout_s=60)
            self.assertEqual(receipt["classification"], CLAIM_BOUNDARY)
            self.assertEqual(receipt["status"], "PASS")
            self.assertGreater(receipt["generic_resources"]["num_cells"], 0)
            self.assertIn("no standard-cell library",
                          " ".join(receipt["limitations"]))


if __name__ == "__main__":
    unittest.main()
