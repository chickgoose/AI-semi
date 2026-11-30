from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from worldmap.rtl_audit import MODULES, audit_text, audit_tree


GOOD = r"""
module {module} #(
  parameter integer WIDTH_LOG2 = 2,
  parameter integer HEIGHT_LOG2 = 2
) (
  input wire clk, input wire rst_n,
  input wire in_valid, output wire in_ready,
  input wire signed [23:0] in_x,
  input wire signed [23:0] in_y,
  input wire signed [23:0] in_z,
  output reg out_valid, input wire out_ready,
  output reg [31:0] out_addr, output reg out_error
);
always @(posedge clk) begin
  if (!rst_n) begin out_valid <= 0; out_addr <= 0; out_error <= 0; end
  else if (out_ready) out_valid <= in_valid;
end
assign in_ready = out_ready;
endmodule
"""


class StaticAuditUnitTests(unittest.TestCase):
    def test_good_frozen_abi_is_accepted(self) -> None:
        for module in MODULES:
            self.assertEqual([], audit_text(GOOD.format(module=module), module))

    def test_signed_width_and_address_width_are_enforced(self) -> None:
        source = GOOD.format(module="wm_octa_mapper")
        source = source.replace("signed [23:0] in_y", "[22:0] in_y")
        source = source.replace("[31:0] out_addr", "[30:0] out_addr")
        codes = {issue.code for issue in audit_text(source, "wm_octa_mapper")}
        self.assertIn("bad_xyz_width", codes)
        self.assertIn("bad_addr_width", codes)

    def test_missing_port_parameter_and_reset_are_fail_closed(self) -> None:
        source = GOOD.format(module="wm_cube_mapper")
        source = source.replace("input wire out_ready,", "")
        source = source.replace("parameter integer HEIGHT_LOG2 = 2", "parameter integer OTHER = 2")
        source = source.replace("if (!rst_n)", "if (in_valid)")
        codes = {issue.code for issue in audit_text(source, "wm_cube_mapper")}
        self.assertTrue({"missing_port", "missing_parameter", "reset_not_visible"} <= codes)

    def test_tree_requires_all_three_distinct_modules(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "one.sv").write_text(GOOD.format(module="wm_octa_mapper"), encoding="utf-8")
            report = audit_tree(root)
        self.assertEqual("HOLD", report["static_status"])
        missing = {issue["module"] for issue in report["issues"] if issue["code"] == "missing_module"}
        self.assertEqual({"wm_cube_mapper", "wm_erp_mapper"}, missing)


if __name__ == "__main__":
    unittest.main()
