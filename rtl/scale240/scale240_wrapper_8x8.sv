`timescale 1ns/1ps
`default_nettype none

// Stage-1 8x8 scale prototype: four 4x4 hybrid-overflow leaves feeding one
// bounded-fanin, two-output merge node.
//
// Pixel vectors are global row-major for this 8x8 window:
//   pixel_bit = (global_y * 8) + global_x.
// Leaf-local source vectors are row-major:
//   source_bit = (local_y * 4) + local_x.
// Leaves are ordered {top-left, top-right, bottom-left, bottom-right}, giving
// global 60x45 tile IDs {0, 1, 60, 61}.
//
// Opaque packet bit layout, least-significant field first:
//   [3:0]                                      polarity mask
//   [7:4]                                      column-valid mask
//   [9:8]                                      local row
//   [TILE_ID_W+9:10]                           global tile ID
//   [PACKET_WIDTH-1:TILE_ID_W+10]              per-column tags
// Tag for column c is packet[(TILE_ID_W+10)+(c*TAG_W) +: TAG_W]. This keeps
// the fixed-width row identity/masks in the low bits and widens the packet by
// adding tag metadata above them. Unselected columns have zero polarity/tag.
module scale240_wrapper_8x8 #(
  parameter integer TAG_W = 32,
  parameter integer OV_DEPTH = 4,
  parameter integer TILE_ID_W = 12
) (
  input  logic                                      clk_i,
  input  logic                                      rst_i,

  input  logic [63:0]                               arrival_i,
  input  logic [63:0]                               polarity_i,
  input  logic [TAG_W-1:0]                          occurrence_tag_i,
  output logic [63:0]                               accepted_o,
  output logic [63:0]                               overrun_o,
  output logic                                      idle_o,

  output logic [1:0]                                out_valid_o,
  input  logic [1:0]                                out_ready_i,
  output logic [1:0][(TILE_ID_W+(4*TAG_W)+10)-1:0]  out_payload_o
);
  localparam integer PACKET_WIDTH = TILE_ID_W + (4*TAG_W) + 10;

  logic [3:0][15:0] leaf_arrival;
  logic [3:0][15:0] leaf_polarity;
  logic [3:0][15:0] leaf_accepted;
  logic [3:0][15:0] leaf_overrun;
  logic [3:0]       leaf_idle;

  logic [3:0][1:0]                    leaf_lane_valid;
  logic [3:0][1:0]                    leaf_lane_ready;
  logic [3:0][1:0][TILE_ID_W-1:0]     leaf_lane_tile_id;
  logic [3:0][1:0][1:0]               leaf_lane_row;
  logic [3:0][1:0][3:0]               leaf_lane_col_mask;
  logic [3:0][1:0][3:0]               leaf_lane_polarity_mask;
  logic [3:0][1:0][(4*TAG_W)-1:0]     leaf_lane_tags;

  logic [7:0]                          merge_in_valid;
  logic [7:0]                          merge_in_ready;
  logic [7:0][PACKET_WIDTH-1:0]        merge_in_payload;

  genvar tile_y;
  genvar tile_x;
  genvar local_y;
  genvar local_x;
  generate
    for (tile_y = 0; tile_y < 2; tile_y = tile_y + 1) begin : gen_map_tile_y
      for (tile_x = 0; tile_x < 2; tile_x = tile_x + 1) begin : gen_map_tile_x
        for (local_y = 0; local_y < 4; local_y = local_y + 1) begin : gen_map_local_y
          for (local_x = 0; local_x < 4; local_x = local_x + 1) begin : gen_map_local_x
            localparam integer LEAF_INDEX = (tile_y * 2) + tile_x;
            localparam integer LOCAL_SOURCE = (local_y * 4) + local_x;
            localparam integer GLOBAL_PIXEL =
              (((tile_y * 4) + local_y) * 8) + (tile_x * 4) + local_x;

            assign leaf_arrival[LEAF_INDEX][LOCAL_SOURCE] =
              arrival_i[GLOBAL_PIXEL];
            assign leaf_polarity[LEAF_INDEX][LOCAL_SOURCE] =
              polarity_i[GLOBAL_PIXEL];
            assign accepted_o[GLOBAL_PIXEL] =
              leaf_accepted[LEAF_INDEX][LOCAL_SOURCE];
            assign overrun_o[GLOBAL_PIXEL] =
              leaf_overrun[LEAF_INDEX][LOCAL_SOURCE];
          end
        end
      end
    end
  endgenerate

  genvar leaf_index;
  generate
    for (leaf_index = 0; leaf_index < 4; leaf_index = leaf_index + 1) begin : gen_leaf
      localparam integer LEAF_TILE_X = leaf_index % 2;
      localparam integer LEAF_TILE_Y = leaf_index / 2;
      localparam integer LEAF_TILE_ID = (LEAF_TILE_Y * 60) + LEAF_TILE_X;

      scale240_hybrid_overflow_leaf_4x4 #(
        .TAG_W(TAG_W),
        .OV_DEPTH(OV_DEPTH),
        .TILE_ID_W(TILE_ID_W),
        .TILE_ID(LEAF_TILE_ID),
        .STAT_W(32),
        .ENABLE_STATS(0)
      ) leaf (
        .clk_i(clk_i),
        .rst_i(rst_i),
        .arrival_i(leaf_arrival[leaf_index]),
        .polarity_i(leaf_polarity[leaf_index]),
        .occurrence_tag_i(occurrence_tag_i),
        .accepted_o(leaf_accepted[leaf_index]),
        .primary_accept_o(),
        .overflow_accept_o(),
        .overrun_o(leaf_overrun[leaf_index]),

        .lane0_valid_o(leaf_lane_valid[leaf_index][0]),
        .lane0_ready_i(leaf_lane_ready[leaf_index][0]),
        .lane0_tile_id_o(leaf_lane_tile_id[leaf_index][0]),
        .lane0_row_o(leaf_lane_row[leaf_index][0]),
        .lane0_col_mask_o(leaf_lane_col_mask[leaf_index][0]),
        .lane0_polarity_mask_o(leaf_lane_polarity_mask[leaf_index][0]),
        .lane0_tags_o(leaf_lane_tags[leaf_index][0]),

        .lane1_valid_o(leaf_lane_valid[leaf_index][1]),
        .lane1_ready_i(leaf_lane_ready[leaf_index][1]),
        .lane1_tile_id_o(leaf_lane_tile_id[leaf_index][1]),
        .lane1_row_o(leaf_lane_row[leaf_index][1]),
        .lane1_col_mask_o(leaf_lane_col_mask[leaf_index][1]),
        .lane1_polarity_mask_o(leaf_lane_polarity_mask[leaf_index][1]),
        .lane1_tags_o(leaf_lane_tags[leaf_index][1]),

        .idle_o(leaf_idle[leaf_index]),
        .primary_level_o(),
        .overflow_level_o(),
        .overflow_pending_sources_o(),
        .drop_seen_o(),
        .accepted_count_o(),
        .retired_count_o(),
        .drop_count_o()
      );

      assign merge_in_valid[(2*leaf_index)+0] = leaf_lane_valid[leaf_index][0];
      assign merge_in_valid[(2*leaf_index)+1] = leaf_lane_valid[leaf_index][1];
      assign leaf_lane_ready[leaf_index][0] = merge_in_ready[(2*leaf_index)+0];
      assign leaf_lane_ready[leaf_index][1] = merge_in_ready[(2*leaf_index)+1];

      assign merge_in_payload[(2*leaf_index)+0] = {
        leaf_lane_tags[leaf_index][0],
        leaf_lane_tile_id[leaf_index][0],
        leaf_lane_row[leaf_index][0],
        leaf_lane_col_mask[leaf_index][0],
        leaf_lane_polarity_mask[leaf_index][0]
      };
      assign merge_in_payload[(2*leaf_index)+1] = {
        leaf_lane_tags[leaf_index][1],
        leaf_lane_tile_id[leaf_index][1],
        leaf_lane_row[leaf_index][1],
        leaf_lane_col_mask[leaf_index][1],
        leaf_lane_polarity_mask[leaf_index][1]
      };
    end
  endgenerate

  // A merge FIFO with resident work always asserts one of its output valids.
  // Combined with all four leaf idle indications this is a complete drain
  // indication, provided arrival_i is quiescent as required by leaf idle.
  assign idle_o = (&leaf_idle) && !(|out_valid_o);

  scale240_merge2 #(
    .INPUT_COUNT(8),
    .PAYLOAD_WIDTH(PACKET_WIDTH)
  ) merge (
    .clk_i(clk_i),
    .rst_i(rst_i),
    .in_valid_i(merge_in_valid),
    .in_ready_o(merge_in_ready),
    .in_payload_i(merge_in_payload),
    .out_valid_o(out_valid_o),
    .out_ready_i(out_ready_i),
    .out_payload_o(out_payload_o)
  );

`ifndef SYNTHESIS
  initial begin
    if (TAG_W < 1)
      $fatal(1, "scale240_wrapper_8x8 requires TAG_W >= 1");
    if (OV_DEPTH < 1)
      $fatal(1, "scale240_wrapper_8x8 requires OV_DEPTH >= 1");
    if (TILE_ID_W < 12)
      $fatal(1, "scale240_wrapper_8x8 requires TILE_ID_W >= 12");
  end

  always_ff @(posedge clk_i) begin
    if (!rst_i) begin
      assert ((accepted_o & overrun_o) == 64'b0)
        else $fatal(1, "wrapper accepted and overrun outcomes overlap");
      assert ((accepted_o | overrun_o) == arrival_i)
        else $fatal(1, "wrapper outcomes do not partition pixel arrivals");
    end
  end
`endif
endmodule

`default_nettype wire
