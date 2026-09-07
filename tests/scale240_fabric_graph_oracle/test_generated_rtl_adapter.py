from __future__ import annotations

import unittest

from benchmarks.redred_cluster2_scale240.topology import (
    TopologyParameters,
    build_manifest,
)
from rtl.scale240.generate_scale240_full_fabric import render_full_fabric
from tests.scale240_fabric_graph_oracle.generated_rtl_adapter import (
    parse_generated_fabric_rtl,
)
from tests.scale240_fabric_graph_oracle.oracle import validate_fabric_graph


EXPECTED = {
    8: {
        "sha256": "34331fda7fe68560e68c3ce676aa53fd59bb1f626a54d4ab7d6e0e103202cfd7",
        "nodes": [675, 169, 43, 11, 3, 1],
        "active": [5_400, 1_350, 338, 86, 22, 6],
        "inactive": [0, 2, 6, 2, 2, 2],
        "merges": 902,
    },
    12: {
        "sha256": "ee7c5273db9f4665061f3ad53590a8031ded1971f3de4879c19137f33a372c80",
        "nodes": [450, 75, 13, 3, 1],
        "active": [5_400, 900, 150, 26, 6],
        "inactive": [0, 0, 6, 10, 6],
        "merges": 542,
    },
}


def _replace_once(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise AssertionError(f"mutation target occurs {source.count(old)} times: {old!r}")
    return source.replace(old, new, 1)


class GeneratedRtlPositiveTest(unittest.TestCase):
    def test_actual_fanin8_and_fanin12_rtl_pass_existing_oracle(self) -> None:
        for fanin in (8, 12):
            with self.subTest(fanin=fanin):
                source = render_full_fabric(fanin)
                graph = parse_generated_fabric_rtl(source)
                plan = build_manifest(
                    TopologyParameters(merge_input_count=fanin, payload_width=150)
                )
                report = validate_fabric_graph(graph, plan)
                expected = EXPECTED[fanin]

                self.assertEqual(
                    graph["provenance"]["kind"],
                    "GENERATED_SYSTEMVERILOG_STATIC_CONNECTIVITY_PARSE",
                )
                self.assertFalse(graph["provenance"]["actual_sv_elaboration"])
                self.assertEqual(graph["provenance"]["source_sha256"], expected["sha256"])
                self.assertEqual(graph["parameters"]["payload_width"], 150)
                self.assertEqual(report["stage_node_counts"], expected["nodes"])
                self.assertEqual(report["stage_active_channel_counts"], expected["active"])
                self.assertEqual(report["stage_inactive_port_counts"], expected["inactive"])
                self.assertEqual(report["merge_node_count"], expected["merges"])
                self.assertEqual(report["verified_leaf_lane_path_count"], 5_400)
                self.assertEqual(report["root_merge_count"], 1)
                self.assertEqual(report["root_export_count"], 2)

    def test_tokens_and_order_are_deterministic_and_come_from_parsed_rtl(self) -> None:
        source = render_full_fabric(12)
        left = parse_generated_fabric_rtl(source)
        right = parse_generated_fabric_rtl(source)
        self.assertEqual(left, right)

        # These fields are reconstructed from actual instance/port and pixel
        # scatter tokens, rather than copied from the topology manifest.
        self.assertEqual(left["leaves"][0]["instance_id"], "u_leaf_0000")
        self.assertEqual(left["leaves"][0]["pixel_ids"], [
            0, 1, 2, 3, 240, 241, 242, 243,
            480, 481, 482, 483, 720, 721, 722, 723,
        ])
        self.assertEqual(left["merges"][0]["instance_id"], "u_merge_l0_n0000")
        self.assertEqual(left["merges"][-1]["instance_id"], "u_merge_l4_n0000")
        leaf_lane = left["leaves"][0]["output_lanes"][0]
        merge_port = right["merges"][0]["input_ports"][0]
        for signal in ("valid", "payload", "ready"):
            self.assertEqual(leaf_lane[signal]["bits"], merge_port[signal]["bits"])


class GeneratedRtlFailClosedMutationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = render_full_fabric(8)

    def assertRejected(self, source: str) -> None:  # noqa: N802 - unittest convention
        with self.assertRaisesRegex(ValueError, ".+"):
            parse_generated_fabric_rtl(source)

    def test_rejects_arbitrary_text_and_prefix_module_match(self) -> None:
        self.assertRejected(self.source + "this_is_not_systemverilog\n")
        self.assertRejected(
            _replace_once(
                self.source,
                "  scale240_merge2 #(\n    .INPUT_COUNT(MERGE_FANIN),\n"
                "    .PAYLOAD_WIDTH(PACKET_WIDTH)\n  ) u_merge_l0_n0000 (",
                "  evil_scale240_merge2 #(\n    .INPUT_COUNT(MERGE_FANIN),\n"
                "    .PAYLOAD_WIDTH(PACKET_WIDTH)\n  ) u_merge_l0_n0000 (",
            )
        )

    def test_rejects_trailing_junk_and_arbitrary_port_expression(self) -> None:
        self.assertRejected(
            _replace_once(
                self.source,
                "assign level_0_in_valid[0][0] = leaf_lane_valid[0][0];",
                "assign level_0_in_valid[0][0] = leaf_lane_valid[0][0] || rogue;",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                ".in_valid_i(level_0_in_valid[0]),",
                ".in_valid_i(level_0_in_valid[0] || rogue),",
            )
        )

    def test_rejects_missing_duplicate_and_unknown_named_ports(self) -> None:
        self.assertRejected(
            _replace_once(
                self.source,
                "    .in_valid_i(level_0_in_valid[0]),\n",
                "",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                "  ) u_leaf_0000 (\n    .clk_i(clk_i), .rst_i(rst_i),\n",
                "  ) u_leaf_0000 (\n"
                "    .clk_i(clk_i), .clk_i(clk_i), .rst_i(rst_i),\n",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                "    .in_valid_i(level_0_in_valid[0]),\n",
                "    .unknown_i(level_0_in_valid[0]),\n",
            )
        )

    def test_rejects_valid_payload_and_ready_cross_wiring(self) -> None:
        self.assertRejected(
            _replace_once(
                self.source,
                "assign level_0_in_valid[0][0] = leaf_lane_valid[0][0];",
                "assign level_0_in_valid[0][0] = leaf_lane_valid[1][0];",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                "assign level_0_in_payload[0][0] = leaf_lane_payload[0][0];",
                "assign level_0_in_payload[0][0] = leaf_lane_payload[0][1];",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                "assign leaf_lane_ready[0][0] = level_0_in_ready[0][0];",
                "assign leaf_lane_ready[0][1] = level_0_in_ready[0][0];",
            )
        )

    def test_rejects_nonzero_padding_and_padding_ready_alias(self) -> None:
        self.assertRejected(
            _replace_once(
                self.source,
                "assign level_1_in_valid[168][6] = 1'b0;",
                "assign level_1_in_valid[168][6] = 1'b1;",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                "assign level_1_in_payload[168][6] = {PACKET_WIDTH{1'b0}};",
                "assign level_1_in_payload[168][6] = {PACKET_WIDTH{1'bx}};",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                "  scale240_merge2 #(\n    .INPUT_COUNT(MERGE_FANIN),\n    .PAYLOAD_WIDTH(PACKET_WIDTH)\n  ) u_merge_l1_n0168 (",
                "  assign leaf_lane_ready[0][0] = level_1_in_ready[168][6];\n"
                "  scale240_merge2 #(\n    .INPUT_COUNT(MERGE_FANIN),\n    .PAYLOAD_WIDTH(PACKET_WIDTH)\n  ) u_merge_l1_n0168 (",
            )
        )

    def test_rejects_root_leaf_parameter_and_payload_mutations(self) -> None:
        self.assertRejected(
            _replace_once(
                self.source,
                "assign out_valid_o = level_5_valid[0];",
                "assign out_valid_o = level_4_valid[0];",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                "    .TILE_ID(0),\n",
                "    .TILE_ID(1),\n",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                "    leaf_lane_row[0][0],\n    leaf_lane_col_mask[0][0],",
                "    leaf_lane_col_mask[0][0],\n    leaf_lane_row[0][0],",
            )
        )

    def test_rejects_pixel_duplicates_arithmetic_indices_and_width_changes(self) -> None:
        self.assertRejected(
            _replace_once(
                self.source,
                "arrival_i[0]};",
                "arrival_i[1]};",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                "leaf_lane_valid[0][0];",
                "leaf_lane_valid[0+0][0];",
            )
        )
        self.assertRejected(
            _replace_once(
                self.source,
                "logic [674:0][MERGE_FANIN-1:0] level_0_in_valid;",
                "logic [675:0][MERGE_FANIN-1:0] level_0_in_valid;",
            )
        )

    def test_comments_cannot_replace_a_real_edge(self) -> None:
        actual = "  assign level_0_in_valid[0][0] = leaf_lane_valid[0][0];"
        fake = "  // assign level_0_in_valid[0][0] = leaf_lane_valid[0][0];"
        self.assertRejected(_replace_once(self.source, actual, fake))


if __name__ == "__main__":
    unittest.main()
