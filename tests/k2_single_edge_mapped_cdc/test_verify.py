#!/usr/bin/env python3
"""Adversarial tests for the mapped CDC/RDC gate draft."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
VERIFY_PATH = ROOT / "physical/k2_single_edge_mapped_cdc/verify.py"
SPEC = importlib.util.spec_from_file_location("mapped_cdc_gate", VERIFY_PATH)
gate = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(gate)


TOPS = {
    "a2_single_edge": "a2_batched_iwrr_single_edge_top",
    "a3_single_edge": "a3_exact_scalar_prefix_k2_single_edge_top",
}


def mapped_sdc() -> bytes:
    return b"""create_clock -name single_edge_clk -period 6.500 -waveform {0.000 3.250} [get_ports clk_i]
set_clock_uncertainty 0.250 [get_clocks single_edge_clk]
set nonclock_inputs [remove_from_collection [all_inputs] [get_ports clk_i]]
set_input_delay -clock single_edge_clk -min 0.100 $nonclock_inputs
set_input_delay -clock single_edge_clk -max 0.500 $nonclock_inputs
set_input_transition 0.050 $nonclock_inputs
set_output_delay -clock single_edge_clk -min 0.100 [all_outputs]
set_output_delay -clock single_edge_clk -max 0.500 [all_outputs]
set_load 0.010 [all_outputs]
set_min_pulse_width -high 0.500 [get_clocks single_edge_clk]
set_min_pulse_width -low 0.500 [get_clocks single_edge_clk]
"""


def mapped_netlist(top: str, *, clock: str = "clk_i", reset_cone: bool = True,
                   async_pin: bool = False) -> bytes:
    reset_input = ".S(rst_i)" if reset_cone else ".S(link_enable_i)"
    async_connection = ", .RN(rst_i)" if async_pin else ""
    return f"""module {top} (clk_i, rst_i, link_enable_i, source_pending_i,
  source_accept_o, accept_count_o, accept_addr0_o, accept_addr1_o,
  link_valid_o, link_addr0_o, link_addr1_o, retire_valid_o,
  retire_addr0_o, retire_addr1_o, protocol_error_o, drain_idle_o);
input clk_i;
input rst_i;
input link_enable_i;
input [15:0] source_pending_i;
output [15:0] source_accept_o;
output [1:0] accept_count_o;
output [3:0] accept_addr0_o;
output [3:0] accept_addr1_o;
output link_valid_o;
output [3:0] link_addr0_o;
output [3:0] link_addr1_o;
output [1:0] retire_valid_o;
output [3:0] retire_addr0_o;
output [3:0] retire_addr1_o;
output protocol_error_o;
output drain_idle_o;
wire d_next;
wire state_q;
MUX2X1 u_reset_mux (.A(source_pending_i[0]), .B(1'b0), {reset_input}, .Y(d_next));
DFFX1 u_state (.D(d_next), .CK({clock}), .Q(state_q){async_connection});
assign source_accept_o = {{16{{state_q}}}};
assign accept_count_o = {{1'b0, state_q}};
assign accept_addr0_o = 4'b0;
assign accept_addr1_o = 4'b0;
assign link_valid_o = state_q;
assign link_addr0_o = 4'b0;
assign link_addr1_o = 4'b0;
assign retire_valid_o = {{1'b0, state_q}};
assign retire_addr0_o = 4'b0;
assign retire_addr1_o = 4'b0;
assign protocol_error_o = 1'b0;
assign drain_idle_o = ~state_q;
endmodule
""".encode()


def analysis_rows(*, async_pin: bool = False) -> list[dict]:
    mux = {
        "instance": "u_reset_mux", "cell": "MUX2X1", "kind": "combinational",
        "input_pins": ["A", "B", "S"], "output_pins": ["Y"],
    }
    ff_inputs = ["D", "CK"] + (["RN"] if async_pin else [])
    ff = {
        "instance": "u_state", "cell": "DFFX1", "kind": "sequential",
        "input_pins": ff_inputs, "output_pins": ["Q"], "clock_pin": "CK",
        "clock_edge": "posedge", "data_pins": ["D"],
        "async_control_pins": ["RN"] if async_pin else [],
        "synchronous_reset_pins": [], "reset_source": "rst_i",
    }
    return [mux, ff]


class Fixture:
    def __init__(self, candidate: str = "a2_single_edge"):
        self.temporary = tempfile.TemporaryDirectory(prefix="mapped-cdc-test-")
        self.root = Path(self.temporary.name)
        self.candidate = candidate
        self.top = TOPS[candidate]
        self.netlist_path = self.root / "work/mapped.v"
        self.sdc_path = self.root / "work/mapped.sdc"
        self.power_path = self.root / "work/power.rpt"
        self.netlist_path.parent.mkdir()
        self.netlist_path.write_bytes(mapped_netlist(self.top))
        self.sdc_path.write_bytes(mapped_sdc())
        self.power_path.write_bytes(b"vectorless power diagnostic\n")
        self.analysis_path = self.root / "mapped-cdc-analysis.json"
        self.receipt_path = self.root / "diagnostic-receipt.json"
        self.rewrite_receipt()
        self.analysis = self.make_analysis()
        self.rewrite_analysis()

    def close(self) -> None:
        self.temporary.cleanup()

    def artifacts(self) -> dict:
        rows = {}
        for role, path in (("mapped_netlist", self.netlist_path),
                           ("mapped_sdc", self.sdc_path),
                           ("report_power", self.power_path)):
            payload = path.read_bytes()
            rows[role] = {"path": path.relative_to(self.root).as_posix(),
                          "sha256": gate.sha256(payload), "size_bytes": len(payload)}
        return rows

    def rewrite_receipt(self) -> None:
        artifacts = self.artifacts()
        self.receipt = {
            "schema": "k2_single_edge_vectorless_diagnostic_receipt_v2",
            "status": "DIAGNOSTIC_COMPLETE_UNVERIFIED",
            "evidence_class":
                "GENUS_MAPPED_A2_A3_SINGLE_EDGE_DEFAULT_VECTORLESS_DIAGNOSTIC",
            "candidate": self.candidate,
            "top": self.top,
            "execution": {"exit_code": 0},
            "artifacts": artifacts,
            "complete_artifact_ledger_sha256": gate.sha256(gate.canonical(artifacts)),
        }
        self.receipt_path.write_bytes(gate.canonical(self.receipt))

    def make_analysis(self, rows: list[dict] | None = None) -> dict:
        receipt_payload = self.receipt_path.read_bytes()
        artifacts = self.receipt["artifacts"]
        return {
            "schema": "k2_single_edge_mapped_cdc_analysis_v1",
            "origin": "EXTERNAL_MAPPED_CELL_CLASSIFIER",
            "candidate": self.candidate,
            "top": self.top,
            "vectorless_receipt_sha256": gate.sha256(receipt_payload),
            "mapped_netlist_sha256": artifacts["mapped_netlist"]["sha256"],
            "mapped_sdc_sha256": artifacts["mapped_sdc"]["sha256"],
            "vectorless_power_report_sha256": artifacts["report_power"]["sha256"],
            "analyzer": {"name": "fixture-cell-classifier", "version": "1.0",
                         "sha256": "a" * 64},
            "clock": {
                "name": "single_edge_clk", "port": "clk_i", "edge": "posedge",
                "generated_clocks_allowed": False, "gated_clocks_allowed": False,
                "falling_clocks_allowed": False, "unknown_clocks_allowed": False,
            },
            "reset": {
                "port": "rst_i", "semantics": "SYNCHRONOUS_ACTIVE_HIGH",
                "latches_allowed": False, "asynchronous_controls_allowed": False,
                "data_cone_binding_required_without_dedicated_sync_pin": True,
            },
            "instances": copy.deepcopy(rows if rows is not None else analysis_rows()),
            "summary": {key: 0 for key in gate.SUMMARY_KEYS},
        }

    def rewrite_analysis(self) -> None:
        self.analysis_path.write_bytes(gate.canonical(self.analysis))

    def rebind(self, rows: list[dict] | None = None) -> None:
        self.rewrite_receipt()
        self.analysis = self.make_analysis(rows)
        self.rewrite_analysis()


class GateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = Fixture()

    def tearDown(self) -> None:
        self.fixture.close()

    def assert_fails(self, pattern: str) -> None:
        self.fixture.rewrite_analysis()
        with self.assertRaisesRegex(gate.GateError, pattern):
            gate.verify(self.fixture.root, Path("mapped-cdc-analysis.json"))

    def test_clean_vectorless_bound_mapped_design_passes_bounded_hold(self) -> None:
        result = gate.verify(self.fixture.root, Path("mapped-cdc-analysis.json"))
        self.assertEqual(result["status"], "PASS_BOUNDED_STRUCTURAL_MAPPED_CDC_RDC")
        self.assertEqual(result["top"], self.fixture.top)
        self.assertEqual(result["mapped_netlist_sha256"],
                         self.fixture.receipt["artifacts"]["mapped_netlist"]["sha256"])
        self.assertEqual(result["mapped_sdc_sha256"],
                         self.fixture.receipt["artifacts"]["mapped_sdc"]["sha256"])
        self.assertFalse(result["comparison_ready"])
        self.assertFalse(result["release_authority"])

    def test_a3_candidate_uses_its_exact_top(self) -> None:
        self.fixture.close()
        self.fixture = Fixture("a3_single_edge")
        result = gate.verify(self.fixture.root, Path("mapped-cdc-analysis.json"))
        self.assertEqual(result["candidate"], "a3_single_edge")
        self.assertEqual(result["top"], TOPS["a3_single_edge"])

    def test_ordered_top_abi_direction_and_width_are_exact(self) -> None:
        original = mapped_netlist(self.fixture.top)
        mutations = (
            (original.replace(
                b"clk_i, rst_i, link_enable_i",
                b"rst_i, clk_i, link_enable_i", 1),
             "ordered ABI differs"),
            (original.replace(b"input [15:0] source_pending_i;",
                              b"input [14:0] source_pending_i;"),
             "direction/width differs: source_pending_i"),
            (original.replace(b"output protocol_error_o;",
                              b"input protocol_error_o;"),
             "direction/width differs: protocol_error_o"),
        )
        for payload, pattern in mutations:
            self.fixture.netlist_path.write_bytes(payload)
            self.fixture.rebind()
            with self.subTest(pattern=pattern):
                self.assert_fails(pattern)

    def test_analysis_must_bind_vectorless_receipt_netlist_sdc_and_power(self) -> None:
        fields = ("vectorless_receipt_sha256", "mapped_netlist_sha256",
                  "mapped_sdc_sha256", "vectorless_power_report_sha256")
        for field in fields:
            original = self.fixture.analysis[field]
            self.fixture.analysis[field] = "0" * 64
            with self.subTest(field=field), self.assertRaisesRegex(
                    gate.GateError, "exact vectorless top/artifacts"):
                self.fixture.rewrite_analysis()
                gate.verify(self.fixture.root, Path("mapped-cdc-analysis.json"))
            self.fixture.analysis[field] = original

    def test_vectorless_artifact_mutation_and_top_swap_fail(self) -> None:
        self.fixture.netlist_path.write_bytes(
            self.fixture.netlist_path.read_bytes() + b"\n")
        self.assert_fails("bytes differ from receipt")
        self.fixture.netlist_path.write_bytes(mapped_netlist(self.fixture.top))
        self.fixture.receipt["top"] = TOPS["a3_single_edge"]
        self.fixture.receipt_path.write_bytes(gate.canonical(self.fixture.receipt))
        self.assert_fails("candidate/top/schema/status")

    def test_vectorless_execution_exit_code_is_exact_integer_zero(self) -> None:
        self.fixture.receipt["execution"]["exit_code"] = False
        self.fixture.receipt_path.write_bytes(gate.canonical(self.fixture.receipt))
        self.assert_fails("zero-exit execution")

    def test_unknown_clock_source_fails(self) -> None:
        self.fixture.netlist_path.write_bytes(mapped_netlist(self.fixture.top, clock="unknown_clk"))
        self.fixture.rebind()
        self.assert_fails("unknown clock source")

    def test_combinational_or_clock_gate_clock_fails(self) -> None:
        text = mapped_netlist(self.fixture.top).decode()
        text = text.replace("wire state_q;", "wire state_q;\nwire gated_clk;")
        text = text.replace("DFFX1 u_state", "AND2X1 u_gate (.A(clk_i), .B(link_enable_i), .Y(gated_clk));\nDFFX1 u_state")
        text = text.replace(".CK(clk_i)", ".CK(gated_clk)")
        self.fixture.netlist_path.write_text(text)
        gate_row = {"instance": "u_gate", "cell": "AND2X1", "kind": "combinational",
                    "input_pins": ["A", "B"], "output_pins": ["Y"]}
        self.fixture.rebind([analysis_rows()[0], gate_row, analysis_rows()[1]])
        self.assert_fails("generated or gated clock cell")
        self.fixture.analysis["instances"][1]["kind"] = "clock_gate"
        self.assert_fails("forbidden mapped instance kind clock_gate")

    def test_generated_clock_kind_fails(self) -> None:
        row = analysis_rows()[0]
        row["kind"] = "clock_generator"
        self.fixture.analysis["instances"][0] = row
        self.assert_fails("forbidden mapped instance kind clock_generator")

    def test_falling_clock_and_inverting_buffer_fail(self) -> None:
        self.fixture.analysis["instances"][1]["clock_edge"] = "negedge"
        self.assert_fails("falling or unknown sequential clock edge")
        text = mapped_netlist(self.fixture.top).decode()
        text = text.replace("wire state_q;", "wire state_q;\nwire buffered_clk;")
        text = text.replace("DFFX1 u_state", "CLKBUFX1 u_clkbuf (.A(clk_i), .Y(buffered_clk));\nDFFX1 u_state")
        text = text.replace(".CK(clk_i)", ".CK(buffered_clk)")
        self.fixture.netlist_path.write_text(text)
        buffer_row = {"instance": "u_clkbuf", "cell": "CLKBUFX1",
                      "kind": "clock_buffer", "input_pins": ["A"],
                      "output_pins": ["Y"], "clock_input_pin": "A",
                      "clock_output_pin": "Y", "inverting": True}
        self.fixture.rebind([analysis_rows()[0], buffer_row, analysis_rows()[1]])
        self.assert_fails("falling/inverted clock buffer")

    def test_noninverting_clock_buffer_is_traced_to_primary_clock(self) -> None:
        text = mapped_netlist(self.fixture.top).decode()
        text = text.replace("wire state_q;", "wire state_q;\nwire buffered_clk;")
        text = text.replace("DFFX1 u_state", "CLKBUFX1 u_clkbuf (.A(clk_i), .Y(buffered_clk));\nDFFX1 u_state")
        text = text.replace(".CK(clk_i)", ".CK(buffered_clk)")
        self.fixture.netlist_path.write_text(text)
        buffer_row = {"instance": "u_clkbuf", "cell": "CLKBUFX1",
                      "kind": "clock_buffer", "input_pins": ["A"],
                      "output_pins": ["Y"], "clock_input_pin": "A",
                      "clock_output_pin": "Y", "inverting": False}
        self.fixture.rebind([analysis_rows()[0], buffer_row, analysis_rows()[1]])
        result = gate.verify(self.fixture.root, Path("mapped-cdc-analysis.json"))
        self.assertEqual(result["structural_counts"]["clock_buffer_count"], 1)

    def test_latch_unknown_kind_and_missing_inventory_fail(self) -> None:
        for kind, pattern in (("latch", "forbidden mapped instance kind latch"),
                              ("unknown", "forbidden mapped instance kind unknown"),
                              ("invented", "unknown mapped instance kind invented")):
            self.fixture.analysis["instances"][1]["kind"] = kind
            with self.subTest(kind=kind):
                self.assert_fails(pattern)
        self.fixture.analysis = self.fixture.make_analysis([analysis_rows()[0]])
        self.assert_fails("mapped instance inventory differs")

    def test_async_reset_and_clock_pin_mismatch_fail(self) -> None:
        self.fixture.netlist_path.write_bytes(
            mapped_netlist(self.fixture.top, async_pin=True))
        self.fixture.rebind(analysis_rows(async_pin=True))
        self.assert_fails("asynchronous reset/control pins are forbidden")
        self.fixture.netlist_path.write_bytes(mapped_netlist(self.fixture.top))
        self.fixture.rebind()
        self.fixture.analysis["instances"][1]["clock_pin"] = "D"
        self.assert_fails("clock/reset/data pin classification mismatch")
        self.fixture.rebind()
        self.fixture.analysis["instances"][1]["input_pins"].append("CE")
        self.fixture.netlist_path.write_bytes(
            mapped_netlist(self.fixture.top).replace(b".D(d_next), .CK(clk_i)",
                                                      b".D(d_next), .CK(clk_i), .CE(link_enable_i)"))
        self.fixture.rebind(self.fixture.analysis["instances"])
        self.assert_fails("clock/reset/data pin classification mismatch")

    def test_top_clock_or_reset_input_cannot_be_internally_driven(self) -> None:
        for port in ("clk_i", "rst_i"):
            payload = mapped_netlist(self.fixture.top).replace(
                b"wire d_next;", f"wire d_next;\nassign {port} = link_enable_i;".encode())
            self.fixture.netlist_path.write_bytes(payload)
            self.fixture.rebind()
            with self.subTest(port=port):
                self.assert_fails("mapped top input is internally driven")

    def test_reset_source_and_data_cone_mismatch_fail(self) -> None:
        self.fixture.analysis["instances"][1]["reset_source"] = "link_enable_i"
        self.assert_fails("reset source mismatch")
        self.fixture.netlist_path.write_bytes(
            mapped_netlist(self.fixture.top, reset_cone=False))
        self.fixture.rebind()
        self.assert_fails("data cone is not reset-bound")

    def test_nonzero_analysis_summary_fails(self) -> None:
        for key in gate.SUMMARY_KEYS:
            self.fixture.analysis["summary"][key] = 1
            with self.subTest(key=key):
                self.assert_fails("nonzero or invalid")
            self.fixture.analysis["summary"][key] = 0

    def test_sdc_generated_falling_exception_wrong_target_and_second_clock_fail(self) -> None:
        mutations = (
            (b"create_generated_clock -name g [get_ports link_enable_i]\n",
             "generated/falling clock or CDC exception"),
            (b"set_false_path -from [get_ports rst_i]\n",
             "generated/falling clock or CDC exception"),
            (mapped_sdc().replace(b"[get_ports clk_i]", b"[get_ports link_enable_i]"),
             "name/target mismatch"),
            (mapped_sdc() + b"create_clock -name second [get_ports link_enable_i]\n",
             "exactly one primary clock"),
        )
        original = mapped_sdc()
        for payload, pattern in mutations:
            self.fixture.sdc_path.write_bytes(
                payload if payload.startswith(b"create_clock") else original + payload)
            self.fixture.rebind()
            with self.subTest(pattern=pattern):
                self.assert_fails(pattern)

    def test_sdc_hidden_second_command_and_load_change_fail(self) -> None:
        mutations = (
            (mapped_sdc().replace(
                b"[get_ports clk_i]\n",
                b"[get_ports clk_i]; create_clock -name hidden "
                b"[get_ports link_enable_i]\n", 1),
             "command set/order/value"),
            (mapped_sdc().replace(b"set_load 0.010", b"set_load 0.020"),
             "command set/order/value"),
        )
        for payload, pattern in mutations:
            self.fixture.sdc_path.write_bytes(payload)
            self.fixture.rebind()
            with self.subTest(pattern=pattern):
                self.assert_fails(pattern)

    def test_path_traversal_symlink_and_duplicate_json_fail(self) -> None:
        self.fixture.receipt["artifacts"]["mapped_netlist"]["path"] = "../escape.v"
        self.fixture.receipt["complete_artifact_ledger_sha256"] = gate.sha256(
            gate.canonical(self.fixture.receipt["artifacts"]))
        self.fixture.receipt_path.write_bytes(gate.canonical(self.fixture.receipt))
        self.assert_fails("unsafe mapped_netlist.path")
        self.fixture.rewrite_receipt()
        target = self.fixture.netlist_path
        copy_path = target.with_name("copy.v")
        copy_path.write_bytes(target.read_bytes())
        target.unlink()
        target.symlink_to(copy_path)
        self.assert_fails("symlinked path|regular single-link")
        target.unlink()
        target.write_bytes(copy_path.read_bytes())
        self.fixture.analysis_path.write_text('{"schema":"x","schema":"y"}\n')
        with self.assertRaisesRegex(gate.GateError, "duplicate JSON key"):
            gate.verify(self.fixture.root, Path("mapped-cdc-analysis.json"))

    def test_cli_writes_exclusively_and_reports_bounded_pass(self) -> None:
        output = self.fixture.root / "qualification.json"
        command = [sys.executable, "-B", str(VERIFY_PATH),
                   "--attempt-root", str(self.fixture.root),
                   "--analysis", "mapped-cdc-analysis.json",
                   "--output", str(output)]
        first = subprocess.run(command, cwd=ROOT, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               check=False)
        self.assertEqual(first.returncode, 0, first.stdout)
        self.assertIn("K2_SINGLE_EDGE_MAPPED_CDC_RDC_PASS", first.stdout)
        self.assertTrue(output.is_file())
        second = subprocess.run(command, cwd=ROOT, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                check=False)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("cannot create output exclusively", second.stdout)


if __name__ == "__main__":
    unittest.main()
