#!/usr/bin/env python3
"""Generate the exact static 240x180 scale240 leaf/merge fabric.

The committed source of truth is this deterministic generator plus its
manifest. The multi-megabyte generated SystemVerilog artifact is intentionally
not committed.
"""

from __future__ import annotations

import argparse
import hashlib
from collections import namedtuple
from pathlib import Path
import sys
from typing import Iterator, List


GENERATOR_VERSION = 1
SENSOR_WIDTH = 240
SENSOR_HEIGHT = 180
TILE_WIDTH = 4
TILE_HEIGHT = 4
TILE_COLUMNS = SENSOR_WIDTH // TILE_WIDTH
TILE_ROWS = SENSOR_HEIGHT // TILE_HEIGHT
LEAF_COUNT = TILE_COLUMNS * TILE_ROWS
PIXEL_COUNT = SENSOR_WIDTH * SENSOR_HEIGHT
LANES_PER_CHILD = 2
DEFAULT_FANIN = 8
MAX_MERGE_FANIN = 12
MODULE_NAME = "scale240_full_fabric_240x180"
ARTIFACT_NAME = MODULE_NAME + ".sv"

LevelPlan = namedtuple(
    "LevelPlan",
    [
        "level",
        "source_count",
        "node_count",
        "children_per_node",
        "fanin",
        "active_input_lanes",
        "padding_input_lanes",
    ],
)
PixelMapping = namedtuple(
    "PixelMapping",
    [
        "global_pixel",
        "global_x",
        "global_y",
        "tile_id",
        "tile_x",
        "tile_y",
        "local_source",
        "local_x",
        "local_y",
    ],
)
LaneConnection = namedtuple(
    "LaneConnection",
    [
        "destination_level",
        "destination_node",
        "destination_lane",
        "source_level",
        "source_index",
        "source_lane",
        "active",
    ],
)


def validate_fanin(fanin: int) -> None:
    if fanin < 4 or fanin > MAX_MERGE_FANIN or fanin % LANES_PER_CHILD != 0:
        raise ValueError("fanin must be an even integer in [4, 12]")


def build_topology(
    leaf_count: int = LEAF_COUNT, fanin: int = DEFAULT_FANIN
) -> List[LevelPlan]:
    """Return bottom-to-top merge levels for two-lane children."""

    if leaf_count < 2:
        raise ValueError("leaf_count must be at least two")
    validate_fanin(fanin)
    children_per_node = fanin // LANES_PER_CHILD
    levels: List[LevelPlan] = []
    source_count = leaf_count
    level = 0
    while source_count > 1:
        node_count = (source_count + children_per_node - 1) // children_per_node
        active_lanes = source_count * LANES_PER_CHILD
        padding_lanes = (node_count * fanin) - active_lanes
        levels.append(
            LevelPlan(
                level=level,
                source_count=source_count,
                node_count=node_count,
                children_per_node=children_per_node,
                fanin=fanin,
                active_input_lanes=active_lanes,
                padding_input_lanes=padding_lanes,
            )
        )
        source_count = node_count
        level += 1
    return levels


def iter_pixel_mappings() -> Iterator[PixelMapping]:
    """Yield every leaf-local source and its exact global row-major pixel."""

    for tile_y in range(TILE_ROWS):
        for tile_x in range(TILE_COLUMNS):
            tile_id = tile_y * TILE_COLUMNS + tile_x
            for local_y in range(TILE_HEIGHT):
                for local_x in range(TILE_WIDTH):
                    global_x = tile_x * TILE_WIDTH + local_x
                    global_y = tile_y * TILE_HEIGHT + local_y
                    global_pixel = global_y * SENSOR_WIDTH + global_x
                    local_source = local_y * TILE_WIDTH + local_x
                    yield PixelMapping(
                        global_pixel=global_pixel,
                        global_x=global_x,
                        global_y=global_y,
                        tile_id=tile_id,
                        tile_x=tile_x,
                        tile_y=tile_y,
                        local_source=local_source,
                        local_x=local_x,
                        local_y=local_y,
                    )


def iter_lane_connections(
    levels: List[LevelPlan],
) -> Iterator[LaneConnection]:
    """Yield every merge input, including explicitly inactive padding lanes.

    source_level == -1 denotes a leaf; otherwise it denotes a merge level.
    An inactive connection uses source_index/source_lane == -1.
    """

    for plan in levels:
        for node in range(plan.node_count):
            for destination_lane in range(plan.fanin):
                source_index = (
                    node * plan.children_per_node
                    + destination_lane // LANES_PER_CHILD
                )
                source_lane = destination_lane % LANES_PER_CHILD
                active = source_index < plan.source_count
                yield LaneConnection(
                    destination_level=plan.level,
                    destination_node=node,
                    destination_lane=destination_lane,
                    source_level=plan.level - 1,
                    source_index=source_index if active else -1,
                    source_lane=source_lane if active else -1,
                    active=active,
                )


def _mapping_by_tile() -> List[List[PixelMapping]]:
    mappings: List[List[PixelMapping]] = [[] for _ in range(LEAF_COUNT)]
    for mapping in iter_pixel_mappings():
        mappings[mapping.tile_id].append(mapping)
    for tile_mappings in mappings:
        tile_mappings.sort(key=lambda item: item.local_source)
    return mappings


def _source_prefix(level: int) -> str:
    return "leaf_lane" if level == 0 else "level_%d" % (level - 1)


def render_full_fabric(fanin: int = DEFAULT_FANIN) -> str:
    """Render deterministic synthesizable SystemVerilog for the full fabric."""

    levels = build_topology(fanin=fanin)
    if levels[-1].node_count != 1:
        raise AssertionError("topology did not converge to one root")

    lines: List[str] = []
    append = lines.append
    append("`default_nettype none")
    append("")
    append("// GENERATED FILE -- DO NOT EDIT.")
    append("// Generator: rtl/scale240/generate_scale240_full_fabric.py")
    append("// Generator version: %d" % GENERATOR_VERSION)
    append("// Geometry: 240x180 pixels, 60x45 4x4 leaves, 2700 leaves")
    append("// Merge fan-in: %d packet lanes (%d two-lane children)" % (
        fanin, fanin // LANES_PER_CHILD
    ))
    append("// Merge nodes by level: %s (total %d)" % (
        ",".join(str(plan.node_count) for plan in levels),
        sum(plan.node_count for plan in levels),
    ))
    append("// Synchronous active-high reset; all leaves use ENABLE_STATS=0.")
    append("// Pixel p=(y*240)+x maps to tile=(y/4)*60+(x/4), source=(y%4)*4+(x%4).")
    append("// Payload, low to high: polarity[3:0], columns[7:4], row[9:8],")
    append("// tile_id[TILE_ID_W+9:10], per-column tags above TILE_ID_W+10.")
    append("")
    append("module %s #(" % MODULE_NAME)
    append("  parameter integer TAG_W = 32,")
    append("  parameter integer OV_DEPTH = 4,")
    append("  parameter integer TILE_ID_W = 12")
    append(") (")
    append("  input  logic                                      clk_i,")
    append("  input  logic                                      rst_i,")
    append("")
    append("  input  logic [%d:0]                               arrival_i," % (PIXEL_COUNT - 1))
    append("  input  logic [%d:0]                               polarity_i," % (PIXEL_COUNT - 1))
    append("  input  logic [TAG_W-1:0]                          occurrence_tag_i,")
    append("  output logic [%d:0]                               accepted_o," % (PIXEL_COUNT - 1))
    append("  output logic [%d:0]                               overrun_o," % (PIXEL_COUNT - 1))
    append("  output logic                                      idle_o,")
    append("")
    append("  output logic [1:0]                                out_valid_o,")
    append("  input  logic [1:0]                                out_ready_i,")
    append("  output logic [1:0][(TILE_ID_W+(4*TAG_W)+10)-1:0]  out_payload_o")
    append(");")
    append("  localparam integer PACKET_WIDTH = TILE_ID_W + (4*TAG_W) + 10;")
    append("  localparam integer LEAF_COUNT = %d;" % LEAF_COUNT)
    append("  localparam integer MERGE_FANIN = %d;" % fanin)
    append("")
    append("  logic [LEAF_COUNT-1:0][15:0] leaf_arrival;")
    append("  logic [LEAF_COUNT-1:0][15:0] leaf_polarity;")
    append("  logic [LEAF_COUNT-1:0][15:0] leaf_accepted;")
    append("  logic [LEAF_COUNT-1:0][15:0] leaf_overrun;")
    append("  logic [LEAF_COUNT-1:0]       leaf_idle;")
    append("  logic [LEAF_COUNT-1:0][1:0] leaf_lane_valid;")
    append("  logic [LEAF_COUNT-1:0][1:0] leaf_lane_ready;")
    append("  logic [LEAF_COUNT-1:0][1:0][TILE_ID_W-1:0] leaf_lane_tile_id;")
    append("  logic [LEAF_COUNT-1:0][1:0][1:0] leaf_lane_row;")
    append("  logic [LEAF_COUNT-1:0][1:0][3:0] leaf_lane_col_mask;")
    append("  logic [LEAF_COUNT-1:0][1:0][3:0] leaf_lane_polarity_mask;")
    append("  logic [LEAF_COUNT-1:0][1:0][(4*TAG_W)-1:0] leaf_lane_tags;")
    append("  logic [LEAF_COUNT-1:0][1:0][PACKET_WIDTH-1:0] leaf_lane_payload;")
    append("")

    for plan in levels:
        prefix = "level_%d" % plan.level
        append("  // Level %d: %d sources -> %d merge nodes; %d inactive input lanes." % (
            plan.level,
            plan.source_count,
            plan.node_count,
            plan.padding_input_lanes,
        ))
        append("  logic [%d:0][MERGE_FANIN-1:0] %s_in_valid;" % (
            plan.node_count - 1, prefix
        ))
        append("  logic [%d:0][MERGE_FANIN-1:0] %s_in_ready;" % (
            plan.node_count - 1, prefix
        ))
        append("  logic [%d:0][MERGE_FANIN-1:0][PACKET_WIDTH-1:0] %s_in_payload;" % (
            plan.node_count - 1, prefix
        ))
        append("  logic [%d:0][1:0] %s_valid;" % (plan.node_count - 1, prefix))
        append("  logic [%d:0][1:0] %s_ready;" % (plan.node_count - 1, prefix))
        append("  logic [%d:0][1:0][PACKET_WIDTH-1:0] %s_payload;" % (
            plan.node_count - 1, prefix
        ))
        append("")

    append("  // Exact global-row-major pixel scatter/gather and leaf instances.")
    for tile_id, tile_mappings in enumerate(_mapping_by_tile()):
        if len(tile_mappings) != 16:
            raise AssertionError("tile mapping does not contain 16 sources")
        reverse_pixels = [item.global_pixel for item in reversed(tile_mappings)]
        arrival_terms = ", ".join("arrival_i[%d]" % pixel for pixel in reverse_pixels)
        polarity_terms = ", ".join("polarity_i[%d]" % pixel for pixel in reverse_pixels)
        accepted_terms = ", ".join("accepted_o[%d]" % pixel for pixel in reverse_pixels)
        overrun_terms = ", ".join("overrun_o[%d]" % pixel for pixel in reverse_pixels)
        append("")
        append("  // tile_id=%d tile_x=%d tile_y=%d" % (
            tile_id, tile_id % TILE_COLUMNS, tile_id // TILE_COLUMNS
        ))
        append("  assign leaf_arrival[%d] = {%s};" % (tile_id, arrival_terms))
        append("  assign leaf_polarity[%d] = {%s};" % (tile_id, polarity_terms))
        append("  assign {%s} = leaf_accepted[%d];" % (accepted_terms, tile_id))
        append("  assign {%s} = leaf_overrun[%d];" % (overrun_terms, tile_id))
        for lane in range(LANES_PER_CHILD):
            append("  assign leaf_lane_payload[%d][%d] = {" % (tile_id, lane))
            append("    leaf_lane_tags[%d][%d]," % (tile_id, lane))
            append("    leaf_lane_tile_id[%d][%d]," % (tile_id, lane))
            append("    leaf_lane_row[%d][%d]," % (tile_id, lane))
            append("    leaf_lane_col_mask[%d][%d]," % (tile_id, lane))
            append("    leaf_lane_polarity_mask[%d][%d]" % (tile_id, lane))
            append("  };")
        append("")
        append("  scale240_hybrid_overflow_leaf_4x4 #(")
        append("    .TAG_W(TAG_W),")
        append("    .OV_DEPTH(OV_DEPTH),")
        append("    .TILE_ID_W(TILE_ID_W),")
        append("    .TILE_ID(%d)," % tile_id)
        append("    .STAT_W(32),")
        append("    .ENABLE_STATS(0)")
        append("  ) u_leaf_%04d (" % tile_id)
        append("    .clk_i(clk_i), .rst_i(rst_i),")
        append("    .arrival_i(leaf_arrival[%d])," % tile_id)
        append("    .polarity_i(leaf_polarity[%d])," % tile_id)
        append("    .occurrence_tag_i(occurrence_tag_i),")
        append("    .accepted_o(leaf_accepted[%d])," % tile_id)
        append("    .primary_accept_o(), .overflow_accept_o(),")
        append("    .overrun_o(leaf_overrun[%d])," % tile_id)
        append("    .lane0_valid_o(leaf_lane_valid[%d][0])," % tile_id)
        append("    .lane0_ready_i(leaf_lane_ready[%d][0])," % tile_id)
        append("    .lane0_tile_id_o(leaf_lane_tile_id[%d][0])," % tile_id)
        append("    .lane0_row_o(leaf_lane_row[%d][0])," % tile_id)
        append("    .lane0_col_mask_o(leaf_lane_col_mask[%d][0])," % tile_id)
        append("    .lane0_polarity_mask_o(leaf_lane_polarity_mask[%d][0])," % tile_id)
        append("    .lane0_tags_o(leaf_lane_tags[%d][0])," % tile_id)
        append("    .lane1_valid_o(leaf_lane_valid[%d][1])," % tile_id)
        append("    .lane1_ready_i(leaf_lane_ready[%d][1])," % tile_id)
        append("    .lane1_tile_id_o(leaf_lane_tile_id[%d][1])," % tile_id)
        append("    .lane1_row_o(leaf_lane_row[%d][1])," % tile_id)
        append("    .lane1_col_mask_o(leaf_lane_col_mask[%d][1])," % tile_id)
        append("    .lane1_polarity_mask_o(leaf_lane_polarity_mask[%d][1])," % tile_id)
        append("    .lane1_tags_o(leaf_lane_tags[%d][1])," % tile_id)
        append("    .idle_o(leaf_idle[%d])," % tile_id)
        append("    .primary_level_o(), .overflow_level_o(),")
        append("    .overflow_pending_sources_o(), .drop_seen_o(),")
        append("    .accepted_count_o(), .retired_count_o(), .drop_count_o()")
        append("  );")

    append("")
    append("  // Exact two-lane child-to-parent tree. Padding never asserts valid.")
    connections = list(iter_lane_connections(levels))
    connections_by_level = {}
    for connection in connections:
        connections_by_level.setdefault(connection.destination_level, []).append(connection)

    for plan in levels:
        prefix = "level_%d" % plan.level
        source_prefix = _source_prefix(plan.level)
        append("")
        append("  // Merge level %d." % plan.level)
        level_connections = connections_by_level[plan.level]
        by_node = {}
        for connection in level_connections:
            by_node.setdefault(connection.destination_node, []).append(connection)
        for node in range(plan.node_count):
            append("")
            append("  // %s node %d" % (prefix, node))
            for connection in by_node[node]:
                lane = connection.destination_lane
                if connection.active:
                    source = connection.source_index
                    source_lane = connection.source_lane
                    append("  assign %s_in_valid[%d][%d] = %s_valid[%d][%d];" % (
                        prefix, node, lane, source_prefix, source, source_lane
                    ))
                    append("  assign %s_ready[%d][%d] = %s_in_ready[%d][%d];" % (
                        source_prefix, source, source_lane, prefix, node, lane
                    ))
                    append("  assign %s_in_payload[%d][%d] = %s_payload[%d][%d];" % (
                        prefix, node, lane, source_prefix, source, source_lane
                    ))
                else:
                    append("  // inactive padding lane")
                    append("  assign %s_in_valid[%d][%d] = 1'b0;" % (
                        prefix, node, lane
                    ))
                    append("  assign %s_in_payload[%d][%d] = {PACKET_WIDTH{1'b0}};" % (
                        prefix, node, lane
                    ))
            append("  scale240_merge2 #(")
            append("    .INPUT_COUNT(MERGE_FANIN),")
            append("    .PAYLOAD_WIDTH(PACKET_WIDTH)")
            append("  ) u_merge_l%d_n%04d (" % (plan.level, node))
            append("    .clk_i(clk_i), .rst_i(rst_i),")
            append("    .in_valid_i(%s_in_valid[%d])," % (prefix, node))
            append("    .in_ready_o(%s_in_ready[%d])," % (prefix, node))
            append("    .in_payload_i(%s_in_payload[%d])," % (prefix, node))
            append("    .out_valid_o(%s_valid[%d])," % (prefix, node))
            append("    .out_ready_i(%s_ready[%d])," % (prefix, node))
            append("    .out_payload_o(%s_payload[%d])" % (prefix, node))
            append("  );")

    root_level = levels[-1].level
    append("")
    append("  // The only external ready path terminates at the registered root merge.")
    append("  assign out_valid_o = level_%d_valid[0];" % root_level)
    append("  assign level_%d_ready[0] = out_ready_i;" % root_level)
    append("  assign out_payload_o = level_%d_payload[0];" % root_level)
    idle_terms = ["(&leaf_idle)"] + [
        "!(|level_%d_valid)" % plan.level for plan in levels
    ]
    append("  assign idle_o = %s;" % " && ".join(idle_terms))
    append("")
    append("`ifndef SYNTHESIS")
    append("  initial begin")
    append("    if (TAG_W < 1)")
    append("      $fatal(1, \"%s requires TAG_W >= 1\");" % MODULE_NAME)
    append("    if (OV_DEPTH < 1)")
    append("      $fatal(1, \"%s requires OV_DEPTH >= 1\");" % MODULE_NAME)
    append("    if (TILE_ID_W < 12)")
    append("      $fatal(1, \"%s requires TILE_ID_W >= 12\");" % MODULE_NAME)
    append("  end")
    append("")
    append("  always_ff @(posedge clk_i) begin")
    append("    if (!rst_i) begin")
    append("      assert ((accepted_o & overrun_o) == {%d{1'b0}})" % PIXEL_COUNT)
    append("        else $fatal(1, \"full fabric accepted/overrun overlap\");")
    append("      assert ((accepted_o | overrun_o) == arrival_i)")
    append("        else $fatal(1, \"full fabric outcomes do not partition arrivals\");")
    append("    end")
    append("  end")
    append("`endif")
    append("endmodule")
    append("")
    append("`default_nettype wire")
    append("")
    return "\n".join(lines)


def artifact_sha256(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def main(argv: List[str] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fanin",
        type=int,
        default=DEFAULT_FANIN,
        help="merge input packet lanes; even integer 4..12 (default: 8)",
    )
    parser.add_argument(
        "--output",
        default="-",
        help="generated SystemVerilog path, or - for stdout (default: -)",
    )
    parser.add_argument(
        "--print-sha256",
        action="store_true",
        help="print generated-byte SHA-256 to stderr",
    )
    args = parser.parse_args(argv)

    try:
        source = render_full_fabric(fanin=args.fanin)
    except ValueError as error:
        parser.error(str(error))
    encoded = source.encode("utf-8")
    if args.output == "-":
        sys.stdout.buffer.write(encoded)
    else:
        Path(args.output).write_bytes(encoded)
    if args.print_sha256:
        print(artifact_sha256(source), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
