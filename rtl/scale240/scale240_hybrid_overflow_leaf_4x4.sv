`timescale 1ns/1ps
`default_nettype none

// 4x4 scale240 hybrid AER leaf.
//
// Input semantics:
//   Each arrival_i bit is one new occurrence on this rising edge.  It is not a
//   held-valid request.  All asserted bits share occurrence_tag_i; polarity_i
//   is source indexed.  An occurrence is accepted exactly when accepted_o is
//   asserted for that source.  overrun_o marks an explicit, non-retried drop.
//
// Storage:
//   Every source has a two-entry FIFO containing {tag, polarity}.  A source
//   that cannot enter its primary FIFO spills into one shared batch.  One
//   overflow batch records all spill sources from an edge, one polarity mask,
//   and their common tag.  The head batch may replay partially.  Per-source
//   overflow counts prevent a newer direct occurrence from bypassing an older
//   occurrence still resident in the shared FIFO.
//
// Output semantics:
//   Each lane is one atomic row bitmap.  Tags are packed per column:
//   laneN_tags_o[col*TAG_W +: TAG_W].  Payload is stable while valid && !ready.
//   A lane may remain valid on consecutive cycles; every ready/valid edge is a
//   separate atomic transfer.  TILE_ID is a static wrapper seam: a 60x45
//   wrapper should set TILE_ID = tile_y*60 + tile_x.
module scale240_hybrid_overflow_leaf_4x4 #(
  parameter integer TAG_W = 32,
  parameter integer OV_DEPTH = 4, // Legal range: 1..65535 shared batches.
  parameter integer TILE_ID_W = 12,
  parameter [TILE_ID_W-1:0] TILE_ID = {TILE_ID_W{1'b0}},
  parameter integer STAT_W = 32,
  parameter integer ENABLE_STATS = 0
) (
  input  logic                         clk_i,
  input  logic                         rst_i,

  input  logic [15:0]                  arrival_i,
  input  logic [15:0]                  polarity_i,
  input  logic [TAG_W-1:0]             occurrence_tag_i,
  output logic [15:0]                  accepted_o,
  output logic [15:0]                  primary_accept_o,
  output logic [15:0]                  overflow_accept_o,
  output logic [15:0]                  overrun_o,

  output logic                         lane0_valid_o,
  input  logic                         lane0_ready_i,
  output logic [TILE_ID_W-1:0]         lane0_tile_id_o,
  output logic [1:0]                   lane0_row_o,
  output logic [3:0]                   lane0_col_mask_o,
  output logic [3:0]                   lane0_polarity_mask_o,
  output logic [(4*TAG_W)-1:0]         lane0_tags_o,

  output logic                         lane1_valid_o,
  input  logic                         lane1_ready_i,
  output logic [TILE_ID_W-1:0]         lane1_tile_id_o,
  output logic [1:0]                   lane1_row_o,
  output logic [3:0]                   lane1_col_mask_o,
  output logic [3:0]                   lane1_polarity_mask_o,
  output logic [(4*TAG_W)-1:0]         lane1_tags_o,

  output logic                         idle_o,
  output logic [5:0]                   primary_level_o,
  output logic [15:0]                  overflow_level_o,
  output logic [15:0]                  overflow_pending_sources_o,
  output logic                         drop_seen_o,
  output logic [STAT_W-1:0]            accepted_count_o,
  output logic [STAT_W-1:0]            retired_count_o,
  output logic [STAT_W-1:0]            drop_count_o
);
  localparam integer OV_PTR_W = (OV_DEPTH <= 1) ? 1 : $clog2(OV_DEPTH);
  localparam integer OV_COUNT_W = (OV_DEPTH <= 1) ? 1 : $clog2(OV_DEPTH + 1);
  localparam integer OV_SRC_COUNT_W =
    (OV_DEPTH <= 1) ? 1 : $clog2(OV_DEPTH + 1);

  logic [1:0]       primary_count [0:15];
  logic             primary_pol0 [0:15];
  logic             primary_pol1 [0:15];
  logic [TAG_W-1:0] primary_tag0 [0:15];
  logic [TAG_W-1:0] primary_tag1 [0:15];

  logic [15:0]      ov_source_mem [0:OV_DEPTH-1];
  logic [15:0]      ov_polarity_mem [0:OV_DEPTH-1];
  logic [TAG_W-1:0] ov_tag_mem [0:OV_DEPTH-1];
  logic [OV_PTR_W-1:0] ov_rd_ptr;
  logic [OV_PTR_W-1:0] ov_wr_ptr;
  logic [OV_COUNT_W-1:0] ov_count;
  logic [OV_SRC_COUNT_W-1:0] ov_source_count [0:15];

  logic center_last_row; // 0: row 1, 1: row 2
  logic periph_last_row; // 0: row 0, 1: row 3

  logic [15:0] primary_pending;
  logic [15:0] primary_pop;
  logic [15:0] primary_can_push;
  logic [15:0] primary_push;
  logic [15:0] primary_push_pol;
  logic [TAG_W-1:0] primary_push_tag [0:15];

  logic [15:0] ov_head_sources;
  logic [15:0] ov_head_polarities;
  logic [TAG_W-1:0] ov_head_tag;
  logic ov_head_valid;
  logic [15:0] replay_mask;
  logic [15:0] ov_head_remaining;
  logic ov_head_pop;
  logic ov_can_push;
  logic ov_push;
  logic [15:0] spill_mask;

  logic [3:0] row_cols [0:3];
  logic [3:0] row_pols [0:3];
  logic [(4*TAG_W)-1:0] row_tags [0:3];
  logic [3:0] row_req;
  logic [3:0] blocked_rows;
  logic center_idle;
  logic periph_idle;
  logic steal_to_center;
  logic steal_to_periph;
  logic [1:0] center_pick_row;
  logic [1:0] periph_pick_row;

  logic lane0_open;
  logic lane1_open;
  logic lane0_candidate_valid;
  logic [1:0] lane0_candidate_row;
  logic [3:0] lane0_candidate_cols;
  logic [3:0] lane0_candidate_pols;
  logic [(4*TAG_W)-1:0] lane0_candidate_tags;
  logic lane0_load;

  logic lane1_candidate_valid;
  logic [1:0] lane1_candidate_row;
  logic [3:0] lane1_candidate_cols;
  logic [3:0] lane1_candidate_pols;
  logic [(4*TAG_W)-1:0] lane1_candidate_tags;
  logic lane1_load;

  logic [4:0] accepted_increment;
  logic [4:0] retired_increment;
  logic [4:0] drop_increment;
  logic [5:0] primary_level_comb;

  integer comb_i;
  integer comb_row;
  integer comb_col;
  integer seq_i;
  integer assert_i;

  function automatic [OV_PTR_W-1:0] ov_next_ptr(
    input [OV_PTR_W-1:0] ptr
  );
    begin
      if (ptr == OV_PTR_W'(OV_DEPTH - 1))
        ov_next_ptr = {OV_PTR_W{1'b0}};
      else
        ov_next_ptr = ptr + OV_PTR_W'(1);
    end
  endfunction

  function automatic [4:0] popcount16(input logic [15:0] value);
    integer index;
    begin
      popcount16 = 5'd0;
      for (index = 0; index < 16; index = index + 1)
        popcount16 = popcount16 + value[index];
    end
  endfunction

  function automatic [2:0] popcount4(input logic [3:0] value);
    integer index;
    begin
      popcount4 = 3'd0;
      for (index = 0; index < 4; index = index + 1)
        popcount4 = popcount4 + value[index];
    end
  endfunction

  function automatic [STAT_W-1:0] sat_add(
    input logic [STAT_W-1:0] base,
    input logic [4:0] increment
  );
    logic [STAT_W:0] extended_sum;
    begin
      extended_sum = {1'b0, base} + increment;
      if (extended_sum[STAT_W])
        sat_add = {STAT_W{1'b1}};
      else
        sat_add = extended_sum[STAT_W-1:0];
    end
  endfunction

  assign lane0_tile_id_o = TILE_ID;
  assign lane1_tile_id_o = TILE_ID;

  always_comb begin
    primary_pending = 16'b0;
    overflow_pending_sources_o = 16'b0;
    primary_level_comb = 6'd0;
    for (comb_i = 0; comb_i < 16; comb_i = comb_i + 1) begin
      primary_pending[comb_i] = (primary_count[comb_i] != 2'd0);
      overflow_pending_sources_o[comb_i] =
        (ov_source_count[comb_i] != {OV_SRC_COUNT_W{1'b0}});
      primary_level_comb = primary_level_comb + primary_count[comb_i];
    end
    primary_level_o = primary_level_comb;

    ov_head_valid = (ov_count != {OV_COUNT_W{1'b0}});
    ov_head_sources = 16'b0;
    ov_head_polarities = 16'b0;
    ov_head_tag = {TAG_W{1'b0}};
    if (ov_head_valid) begin
      ov_head_sources = ov_source_mem[ov_rd_ptr];
      ov_head_polarities = ov_polarity_mem[ov_rd_ptr];
      ov_head_tag = ov_tag_mem[ov_rd_ptr];
    end
    overflow_level_o = 16'(ov_count);

    for (comb_row = 0; comb_row < 4; comb_row = comb_row + 1) begin
      row_cols[comb_row] = 4'b0;
      row_pols[comb_row] = 4'b0;
      row_tags[comb_row] = {(4*TAG_W){1'b0}};
      for (comb_col = 0; comb_col < 4; comb_col = comb_col + 1) begin
        row_cols[comb_row][comb_col] =
          primary_pending[(comb_row*4)+comb_col];
        if (primary_pending[(comb_row*4)+comb_col]) begin
          row_pols[comb_row][comb_col] =
            primary_pol0[(comb_row*4)+comb_col];
          row_tags[comb_row][(comb_col*TAG_W) +: TAG_W] =
            primary_tag0[(comb_row*4)+comb_col];
        end
      end
    end

    lane0_open = !lane0_valid_o || lane0_ready_i;
    lane1_open = !lane1_valid_o || lane1_ready_i;

    // A stalled lane owns its row until its atomic bundle is accepted.  This
    // prevents a later occurrence from the same row/source bypassing it on the
    // other lane.  A ready lane is not blocked because its old payload leaves
    // on this edge before the replacement becomes externally visible.
    blocked_rows = 4'b0;
    if (lane0_valid_o && !lane0_ready_i)
      blocked_rows[lane0_row_o] = 1'b1;
    if (lane1_valid_o && !lane1_ready_i)
      blocked_rows[lane1_row_o] = 1'b1;

    for (comb_row = 0; comb_row < 4; comb_row = comb_row + 1)
      row_req[comb_row] = (|row_cols[comb_row]) && !blocked_rows[comb_row];

    center_idle = !(row_req[1] || row_req[2]);
    periph_idle = !(row_req[0] || row_req[3]);
    steal_to_periph = center_idle && row_req[0] && row_req[3];
    steal_to_center = periph_idle && row_req[1] && row_req[2];

    if (row_req[1] && row_req[2])
      center_pick_row = center_last_row ? 2'd1 : 2'd2;
    else if (row_req[1])
      center_pick_row = 2'd1;
    else
      center_pick_row = 2'd2;

    if (row_req[0] && row_req[3])
      periph_pick_row = periph_last_row ? 2'd0 : 2'd3;
    else if (row_req[0])
      periph_pick_row = 2'd0;
    else
      periph_pick_row = 2'd3;

    lane0_candidate_valid = 1'b0;
    lane0_candidate_row = 2'd0;
    if (steal_to_center) begin
      lane0_candidate_valid = 1'b1;
      lane0_candidate_row = 2'd1;
    end else if (!center_idle) begin
      lane0_candidate_valid = 1'b1;
      lane0_candidate_row = center_pick_row;
    end else if (steal_to_periph) begin
      lane0_candidate_valid = 1'b1;
      lane0_candidate_row = 2'd0;
    end

    lane1_candidate_valid = 1'b0;
    lane1_candidate_row = 2'd0;
    if (steal_to_periph) begin
      lane1_candidate_valid = 1'b1;
      lane1_candidate_row = 2'd3;
    end else if (!periph_idle) begin
      lane1_candidate_valid = 1'b1;
      lane1_candidate_row = periph_pick_row;
    end else if (steal_to_center) begin
      lane1_candidate_valid = 1'b1;
      lane1_candidate_row = 2'd2;
    end

    lane0_candidate_cols = 4'b0;
    lane0_candidate_pols = 4'b0;
    lane0_candidate_tags = {(4*TAG_W){1'b0}};
    if (lane0_candidate_valid) begin
      lane0_candidate_cols = row_cols[lane0_candidate_row];
      lane0_candidate_pols =
        row_pols[lane0_candidate_row] & row_cols[lane0_candidate_row];
      lane0_candidate_tags = row_tags[lane0_candidate_row];
    end

    lane1_candidate_cols = 4'b0;
    lane1_candidate_pols = 4'b0;
    lane1_candidate_tags = {(4*TAG_W){1'b0}};
    if (lane1_candidate_valid) begin
      lane1_candidate_cols = row_cols[lane1_candidate_row];
      lane1_candidate_pols =
        row_pols[lane1_candidate_row] & row_cols[lane1_candidate_row];
      lane1_candidate_tags = row_tags[lane1_candidate_row];
    end

    lane0_load = lane0_open && lane0_candidate_valid;
    lane1_load = lane1_open && lane1_candidate_valid;

    // Explicit width-safe row decode for the primary pops.
    primary_pop = 16'b0;
    if (lane0_load) begin
      case (lane0_candidate_row)
        2'd0: primary_pop[3:0] = lane0_candidate_cols;
        2'd1: primary_pop[7:4] = lane0_candidate_cols;
        2'd2: primary_pop[11:8] = lane0_candidate_cols;
        2'd3: primary_pop[15:12] = lane0_candidate_cols;
      endcase
    end
    if (lane1_load) begin
      case (lane1_candidate_row)
        2'd0: primary_pop[3:0] = primary_pop[3:0] | lane1_candidate_cols;
        2'd1: primary_pop[7:4] = primary_pop[7:4] | lane1_candidate_cols;
        2'd2: primary_pop[11:8] = primary_pop[11:8] | lane1_candidate_cols;
        2'd3: primary_pop[15:12] = primary_pop[15:12] | lane1_candidate_cols;
      endcase
    end

    for (comb_i = 0; comb_i < 16; comb_i = comb_i + 1)
      primary_can_push[comb_i] =
        (primary_count[comb_i] != 2'd2) || primary_pop[comb_i];

    // Replay has priority over current direct input.  Only the head batch may
    // replay, but every source in that batch with capacity replays together.
    replay_mask = 16'b0;
    if (ov_head_valid)
      replay_mask = ov_head_sources & primary_can_push;
    ov_head_remaining = ov_head_sources & ~replay_mask;
    ov_head_pop = ov_head_valid && (ov_head_remaining == 16'b0);

    primary_accept_o = 16'b0;
    if (!rst_i) begin
      for (comb_i = 0; comb_i < 16; comb_i = comb_i + 1) begin
        primary_accept_o[comb_i] = arrival_i[comb_i] &&
          !overflow_pending_sources_o[comb_i] &&
          !replay_mask[comb_i] && primary_can_push[comb_i];
      end
    end

    spill_mask = rst_i ? 16'b0 : (arrival_i & ~primary_accept_o);
    ov_can_push = (ov_count < OV_COUNT_W'(OV_DEPTH)) || ov_head_pop;
    ov_push = (spill_mask != 16'b0) && ov_can_push;
    overflow_accept_o = ov_push ? spill_mask : 16'b0;
    overrun_o = ((spill_mask != 16'b0) && !ov_can_push) ? spill_mask : 16'b0;
    accepted_o = primary_accept_o | overflow_accept_o;

    primary_push = replay_mask | primary_accept_o;
    primary_push_pol = 16'b0;
    for (comb_i = 0; comb_i < 16; comb_i = comb_i + 1) begin
      if (replay_mask[comb_i]) begin
        primary_push_pol[comb_i] = ov_head_polarities[comb_i];
        primary_push_tag[comb_i] = ov_head_tag;
      end else begin
        primary_push_pol[comb_i] = polarity_i[comb_i];
        primary_push_tag[comb_i] = occurrence_tag_i;
      end
    end

    accepted_increment = popcount16(accepted_o);
    drop_increment = popcount16(overrun_o);
    retired_increment =
      ((lane0_valid_o && lane0_ready_i) ?
        {2'b00, popcount4(lane0_col_mask_o)} : 5'd0) +
      ((lane1_valid_o && lane1_ready_i) ?
        {2'b00, popcount4(lane1_col_mask_o)} : 5'd0);

    idle_o = (arrival_i == 16'b0) &&
      (primary_level_o == 6'd0) &&
      (ov_count == {OV_COUNT_W{1'b0}}) &&
      !lane0_valid_o && !lane1_valid_o;
  end

  always_ff @(posedge clk_i) begin
    if (rst_i) begin
      for (seq_i = 0; seq_i < 16; seq_i = seq_i + 1) begin
        primary_count[seq_i] <= 2'd0;
        ov_source_count[seq_i] <= {OV_SRC_COUNT_W{1'b0}};
      end
      ov_rd_ptr <= {OV_PTR_W{1'b0}};
      ov_wr_ptr <= {OV_PTR_W{1'b0}};
      ov_count <= {OV_COUNT_W{1'b0}};
      center_last_row <= 1'b1;
      periph_last_row <= 1'b1;

      lane0_valid_o <= 1'b0;
      lane0_row_o <= 2'd0;
      lane0_col_mask_o <= 4'b0;
      lane0_polarity_mask_o <= 4'b0;
      lane0_tags_o <= {(4*TAG_W){1'b0}};
      lane1_valid_o <= 1'b0;
      lane1_row_o <= 2'd0;
      lane1_col_mask_o <= 4'b0;
      lane1_polarity_mask_o <= 4'b0;
      lane1_tags_o <= {(4*TAG_W){1'b0}};
      drop_seen_o <= 1'b0;
    end else begin
      for (seq_i = 0; seq_i < 16; seq_i = seq_i + 1) begin
        case ({primary_push[seq_i], primary_pop[seq_i]})
          2'b10: begin
            if (primary_count[seq_i] == 2'd0) begin
              primary_count[seq_i] <= 2'd1;
              primary_pol0[seq_i] <= primary_push_pol[seq_i];
              primary_tag0[seq_i] <= primary_push_tag[seq_i];
            end else begin
              primary_count[seq_i] <= 2'd2;
              primary_pol1[seq_i] <= primary_push_pol[seq_i];
              primary_tag1[seq_i] <= primary_push_tag[seq_i];
            end
          end
          2'b01: begin
            if (primary_count[seq_i] == 2'd2) begin
              primary_count[seq_i] <= 2'd1;
              primary_pol0[seq_i] <= primary_pol1[seq_i];
              primary_tag0[seq_i] <= primary_tag1[seq_i];
            end else begin
              primary_count[seq_i] <= 2'd0;
            end
          end
          2'b11: begin
            if (primary_count[seq_i] == 2'd2) begin
              // Full plus same-cycle pop: retain the old back at the front and
              // append the newly accepted occurrence at the back.
              primary_count[seq_i] <= 2'd2;
              primary_pol0[seq_i] <= primary_pol1[seq_i];
              primary_tag0[seq_i] <= primary_tag1[seq_i];
              primary_pol1[seq_i] <= primary_push_pol[seq_i];
              primary_tag1[seq_i] <= primary_push_tag[seq_i];
            end else begin
              // Depth one plus pop/push replaces the consumed front.
              primary_count[seq_i] <= 2'd1;
              primary_pol0[seq_i] <= primary_push_pol[seq_i];
              primary_tag0[seq_i] <= primary_push_tag[seq_i];
            end
          end
          default: begin
            primary_count[seq_i] <= primary_count[seq_i];
          end
        endcase

        case ({ov_push && spill_mask[seq_i], replay_mask[seq_i]})
          2'b10: ov_source_count[seq_i] <=
            ov_source_count[seq_i] + OV_SRC_COUNT_W'(1);
          2'b01: ov_source_count[seq_i] <=
            ov_source_count[seq_i] - OV_SRC_COUNT_W'(1);
          default: ov_source_count[seq_i] <= ov_source_count[seq_i];
        endcase
      end

      if (ov_head_valid && (replay_mask != 16'b0) && !ov_head_pop) begin
        ov_source_mem[ov_rd_ptr] <= ov_head_remaining;
        // Keep residual payload canonical after a partial replay.
        ov_polarity_mem[ov_rd_ptr] <= ov_head_polarities & ov_head_remaining;
      end

      if (ov_push) begin
        ov_source_mem[ov_wr_ptr] <= spill_mask;
        ov_polarity_mem[ov_wr_ptr] <= polarity_i & spill_mask;
        ov_tag_mem[ov_wr_ptr] <= occurrence_tag_i;
        ov_wr_ptr <= ov_next_ptr(ov_wr_ptr);
      end
      if (ov_head_pop)
        ov_rd_ptr <= ov_next_ptr(ov_rd_ptr);

      case ({ov_push, ov_head_pop})
        2'b10: ov_count <= ov_count + OV_COUNT_W'(1);
        2'b01: ov_count <= ov_count - OV_COUNT_W'(1);
        default: ov_count <= ov_count;
      endcase

      if (lane0_open) begin
        if (lane0_candidate_valid) begin
          lane0_valid_o <= 1'b1;
          lane0_row_o <= lane0_candidate_row;
          lane0_col_mask_o <= lane0_candidate_cols;
          lane0_polarity_mask_o <= lane0_candidate_pols;
          lane0_tags_o <= lane0_candidate_tags;
        end else begin
          lane0_valid_o <= 1'b0;
          lane0_row_o <= 2'd0;
          lane0_col_mask_o <= 4'b0;
          lane0_polarity_mask_o <= 4'b0;
          lane0_tags_o <= {(4*TAG_W){1'b0}};
        end
      end

      if (lane1_open) begin
        if (lane1_candidate_valid) begin
          lane1_valid_o <= 1'b1;
          lane1_row_o <= lane1_candidate_row;
          lane1_col_mask_o <= lane1_candidate_cols;
          lane1_polarity_mask_o <= lane1_candidate_pols;
          lane1_tags_o <= lane1_candidate_tags;
        end else begin
          lane1_valid_o <= 1'b0;
          lane1_row_o <= 2'd0;
          lane1_col_mask_o <= 4'b0;
          lane1_polarity_mask_o <= 4'b0;
          lane1_tags_o <= {(4*TAG_W){1'b0}};
        end
      end

      if ((lane0_load && (lane0_candidate_row == 2'd2)) ||
          (lane1_load && (lane1_candidate_row == 2'd2)))
        center_last_row <= 1'b1;
      else if ((lane0_load && (lane0_candidate_row == 2'd1)) ||
               (lane1_load && (lane1_candidate_row == 2'd1)))
        center_last_row <= 1'b0;

      if ((lane0_load && (lane0_candidate_row == 2'd3)) ||
          (lane1_load && (lane1_candidate_row == 2'd3)))
        periph_last_row <= 1'b1;
      else if ((lane0_load && (lane0_candidate_row == 2'd0)) ||
               (lane1_load && (lane1_candidate_row == 2'd0)))
        periph_last_row <= 1'b0;

      if (overrun_o != 16'b0)
        drop_seen_o <= 1'b1;
    end
  end

  generate
    if (ENABLE_STATS != 0) begin : gen_stats
      always_ff @(posedge clk_i) begin
        if (rst_i) begin
          accepted_count_o <= {STAT_W{1'b0}};
          retired_count_o <= {STAT_W{1'b0}};
          drop_count_o <= {STAT_W{1'b0}};
        end else begin
          accepted_count_o <= sat_add(accepted_count_o, accepted_increment);
          retired_count_o <= sat_add(retired_count_o, retired_increment);
          drop_count_o <= sat_add(drop_count_o, drop_increment);
        end
      end
    end else begin : gen_no_stats
      always_comb begin
        accepted_count_o = {STAT_W{1'b0}};
        retired_count_o = {STAT_W{1'b0}};
        drop_count_o = {STAT_W{1'b0}};
      end
    end
  endgenerate

`ifndef SYNTHESIS
  initial begin
    if (TAG_W < 1)
      $fatal(1, "TAG_W must be at least one");
    if (OV_DEPTH < 1 || OV_DEPTH > 65535)
      $fatal(1, "OV_DEPTH must be in [1,65535]");
    if (TILE_ID_W < 1)
      $fatal(1, "TILE_ID_W must be at least one");
    if (STAT_W < 5)
      $fatal(1, "STAT_W must be at least five");
  end

  always_ff @(posedge clk_i) begin
    if (!rst_i) begin
      assert (ov_count <= OV_COUNT_W'(OV_DEPTH))
        else $fatal(1, "overflow batch count exceeded depth");
      assert ((accepted_o & overrun_o) == 16'b0)
        else $fatal(1, "accepted and overrun overlap");
      assert ((accepted_o | overrun_o) == arrival_i)
        else $fatal(1, "arrival admission outcomes do not partition input");
      assert ((primary_accept_o & overflow_accept_o) == 16'b0)
        else $fatal(1, "primary and overflow acceptance overlap");
      for (assert_i = 0; assert_i < 16; assert_i = assert_i + 1) begin
        assert (primary_count[assert_i] <= 2)
          else $fatal(1, "primary count entered illegal state source=%0d", assert_i);
        assert (ov_source_count[assert_i] <= OV_SRC_COUNT_W'(OV_DEPTH))
          else $fatal(1, "overflow source count exceeded depth source=%0d", assert_i);
      end
      assert ((primary_pop & ~primary_pending) == 16'b0)
        else $fatal(1, "primary pop selected an empty source");
      if (ov_head_valid)
        assert ((ov_head_polarities & ~ov_head_sources) == 16'b0)
          else $fatal(1, "overflow head polarity is noncanonical");
      assert ((lane0_polarity_mask_o & ~lane0_col_mask_o) == 4'b0)
        else $fatal(1, "lane0 polarity is not column-qualified");
      assert ((lane1_polarity_mask_o & ~lane1_col_mask_o) == 4'b0)
        else $fatal(1, "lane1 polarity is not column-qualified");
      if (lane0_valid_o && lane1_valid_o)
        assert (lane0_row_o != lane1_row_o)
          else $fatal(1, "two output lanes hold the same row");
    end
  end

  property lane0_stable_when_stalled;
    @(posedge clk_i) disable iff (rst_i)
      lane0_valid_o && !lane0_ready_i |=>
        lane0_valid_o && $stable({lane0_row_o, lane0_col_mask_o,
          lane0_polarity_mask_o, lane0_tags_o});
  endproperty
  assert property (lane0_stable_when_stalled);

  property lane1_stable_when_stalled;
    @(posedge clk_i) disable iff (rst_i)
      lane1_valid_o && !lane1_ready_i |=>
        lane1_valid_o && $stable({lane1_row_o, lane1_col_mask_o,
          lane1_polarity_mask_o, lane1_tags_o});
  endproperty
  assert property (lane1_stable_when_stalled);
`endif
endmodule

`default_nettype wire
