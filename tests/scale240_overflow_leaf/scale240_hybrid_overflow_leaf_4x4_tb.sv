`timescale 1ns/1ps
`default_nettype none

module scale240_hybrid_overflow_leaf_4x4_tb #(
  parameter integer OV_DEPTH = 2
);
  localparam integer TAG_W = 12;
  localparam integer TILE_ID_W = 12;
  localparam [TILE_ID_W-1:0] TILE_ID = 12'd2699;
  localparam integer MAX_EXPECTED = 512;
  localparam integer WRAP_ROUNDS = (2*OV_DEPTH) + 3;

  logic clk;
  logic rst;
  logic [15:0] arrival;
  logic [15:0] polarity;
  logic [TAG_W-1:0] occurrence_tag;
  logic [15:0] accepted;
  logic [15:0] primary_accept;
  logic [15:0] overflow_accept;
  logic [15:0] overrun;

  logic lane0_valid;
  logic lane0_ready;
  logic [TILE_ID_W-1:0] lane0_tile_id;
  logic [1:0] lane0_row;
  logic [3:0] lane0_cols;
  logic [3:0] lane0_pols;
  logic [(4*TAG_W)-1:0] lane0_tags;
  logic lane1_valid;
  logic lane1_ready;
  logic [TILE_ID_W-1:0] lane1_tile_id;
  logic [1:0] lane1_row;
  logic [3:0] lane1_cols;
  logic [3:0] lane1_pols;
  logic [(4*TAG_W)-1:0] lane1_tags;

  logic idle;
  logic [5:0] primary_level;
  logic [15:0] overflow_level;
  logic [15:0] overflow_pending_sources;
  logic drop_seen;
  logic [31:0] accepted_count;
  logic [31:0] retired_count;
  logic [31:0] drop_count;

  logic [TAG_W-1:0] expected_tag [0:15][0:MAX_EXPECTED-1];
  logic expected_pol [0:15][0:MAX_EXPECTED-1];
  integer expected_head [0:15];
  integer expected_tail [0:15];
  integer expected_total;
  integer observed_total;
  integer expected_drop_total;
  integer cycle_number;
  integer source_index;
  integer hardening_round;
  integer fill_index;
  logic [TAG_W-1:0] next_test_tag;
  logic [15:0] first_head_mask;
  logic [15:0] head_complement;
  logic [15:0] old_only_bit;
  logic [15:0] both_bit;
  logic [15:0] new_only_bit;
  logic [15:0] replacement_mask;
  logic [15:0] partial_arrival_mask;
  logic [15:0] expected_partial_replay;

  logic [15:0] oracle_ov_mask [0:OV_DEPTH-1];
  logic [15:0] oracle_ov_polarity [0:OV_DEPTH-1];
  logic [TAG_W-1:0] oracle_ov_tag [0:OV_DEPTH-1];
  integer oracle_ov_count;
  integer oracle_source_count [0:15];
  integer oracle_rd_wraps;
  integer oracle_wr_wraps;
  integer saved_rd_wraps;
  integer saved_wr_wraps;
  integer old_only_before;
  integer new_only_before;
  integer both_before;

  logic [15:0] sampled_accepted;
  logic [15:0] sampled_primary_accept;
  logic [15:0] sampled_overflow_accept;
  logic [15:0] sampled_overrun;
  logic [15:0] sampled_replay_mask;
  logic sampled_ov_head_pop;

  logic lane0_was_stalled;
  logic [1:0] lane0_stall_row;
  logic [3:0] lane0_stall_cols;
  logic [3:0] lane0_stall_pols;
  logic [(4*TAG_W)-1:0] lane0_stall_tags;
  logic lane1_was_stalled;
  logic [1:0] lane1_stall_row;
  logic [3:0] lane1_stall_cols;
  logic [3:0] lane1_stall_pols;
  logic [(4*TAG_W)-1:0] lane1_stall_tags;

  scale240_hybrid_overflow_leaf_4x4 #(
    .TAG_W(TAG_W),
    .OV_DEPTH(OV_DEPTH),
    .TILE_ID_W(TILE_ID_W),
    .TILE_ID(TILE_ID),
    .STAT_W(32),
    .ENABLE_STATS(1)
  ) dut (
    .clk_i(clk),
    .rst_i(rst),
    .arrival_i(arrival),
    .polarity_i(polarity),
    .occurrence_tag_i(occurrence_tag),
    .accepted_o(accepted),
    .primary_accept_o(primary_accept),
    .overflow_accept_o(overflow_accept),
    .overrun_o(overrun),
    .lane0_valid_o(lane0_valid),
    .lane0_ready_i(lane0_ready),
    .lane0_tile_id_o(lane0_tile_id),
    .lane0_row_o(lane0_row),
    .lane0_col_mask_o(lane0_cols),
    .lane0_polarity_mask_o(lane0_pols),
    .lane0_tags_o(lane0_tags),
    .lane1_valid_o(lane1_valid),
    .lane1_ready_i(lane1_ready),
    .lane1_tile_id_o(lane1_tile_id),
    .lane1_row_o(lane1_row),
    .lane1_col_mask_o(lane1_cols),
    .lane1_polarity_mask_o(lane1_pols),
    .lane1_tags_o(lane1_tags),
    .idle_o(idle),
    .primary_level_o(primary_level),
    .overflow_level_o(overflow_level),
    .overflow_pending_sources_o(overflow_pending_sources),
    .drop_seen_o(drop_seen),
    .accepted_count_o(accepted_count),
    .retired_count_o(retired_count),
    .drop_count_o(drop_count)
  );

  initial clk = 1'b0;
  always #5 clk = ~clk;

  function automatic [TAG_W-1:0] lane_tag(
    input logic [(4*TAG_W)-1:0] tags,
    input integer column
  );
    lane_tag = tags[(column*TAG_W) +: TAG_W];
  endfunction

  function automatic [4:0] popcount16(input logic [15:0] value);
    integer index;
    begin
      popcount16 = 5'd0;
      for (index = 0; index < 16; index = index + 1)
        popcount16 = popcount16 + value[index];
    end
  endfunction

  function automatic [15:0] lowest_onehot(input logic [15:0] value);
    begin
      lowest_onehot = value & (~value + 16'b1);
    end
  endfunction

  function automatic integer onehot_index(input logic [15:0] value);
    integer index;
    begin
      onehot_index = 0;
      for (index = 0; index < 16; index = index + 1)
        if (value[index])
          onehot_index = index;
    end
  endfunction

  task automatic clear_scoreboard;
    integer index;
    begin
      expected_total = 0;
      observed_total = 0;
      expected_drop_total = 0;
      oracle_ov_count = 0;
      oracle_rd_wraps = 0;
      oracle_wr_wraps = 0;
      for (index = 0; index < 16; index = index + 1) begin
        expected_head[index] = 0;
        expected_tail[index] = 0;
        oracle_source_count[index] = 0;
      end
      for (index = 0; index < OV_DEPTH; index = index + 1) begin
        oracle_ov_mask[index] = 16'b0;
        oracle_ov_polarity[index] = 16'b0;
        oracle_ov_tag[index] = {TAG_W{1'b0}};
      end
    end
  endtask

  task automatic enqueue_expected(
    input integer source,
    input logic expected_polarity,
    input logic [TAG_W-1:0] tag
  );
    begin
      if (expected_tail[source] >= MAX_EXPECTED)
        $fatal(1, "scoreboard overflow source=%0d", source);
      expected_pol[source][expected_tail[source]] = expected_polarity;
      expected_tag[source][expected_tail[source]] = tag;
      expected_tail[source] = expected_tail[source] + 1;
      expected_total = expected_total + 1;
    end
  endtask

  task automatic retire_lane(
    input logic lane_valid,
    input logic lane_ready_value,
    input logic [TILE_ID_W-1:0] tile_id,
    input logic [1:0] row,
    input logic [3:0] cols,
    input logic [3:0] pols,
    input logic [(4*TAG_W)-1:0] tags,
    input integer lane_number
  );
    integer column;
    integer source;
    begin
      if (lane_valid) begin
        if (tile_id !== TILE_ID)
          $fatal(1, "lane%0d tile identity mismatch", lane_number);
        if (cols == 4'b0)
          $fatal(1, "lane%0d valid with empty column mask", lane_number);
        if ((pols & ~cols) != 4'b0)
          $fatal(1, "lane%0d polarity outside column mask", lane_number);
      end
      if (lane_valid && lane_ready_value) begin
        for (column = 0; column < 4; column = column + 1) begin
          if (cols[column]) begin
            source = (row*4) + column;
            if (expected_head[source] >= expected_tail[source])
              $fatal(1, "phantom retirement lane=%0d source=%0d cycle=%0d",
                lane_number, source, cycle_number);
            if (pols[column] !== expected_pol[source][expected_head[source]])
              $fatal(1, "polarity reorder lane=%0d source=%0d cycle=%0d",
                lane_number, source, cycle_number);
            if (lane_tag(tags, column) !==
                expected_tag[source][expected_head[source]])
              $fatal(1,
                "tag reorder lane=%0d source=%0d expected=%0h got=%0h cycle=%0d",
                lane_number, source,
                expected_tag[source][expected_head[source]],
                lane_tag(tags, column), cycle_number);
            expected_head[source] = expected_head[source] + 1;
            observed_total = observed_total + 1;
          end
        end
      end
    end
  endtask

  // Independent logical FIFO/count oracle. The DUT's replay mask is treated as
  // the observed partial-head drain request; all batch residency, source counts,
  // head payload, and nonzero projection are reconstructed independently.
  task automatic sample_and_advance_overflow_oracle;
    logic [15:0] expected_projection;
    logic [15:0] replay;
    logic [15:0] remaining;
    logic expected_head_pop;
    integer index;
    integer source;
    begin
      expected_projection = 16'b0;
      for (source = 0; source < 16; source = source + 1)
        expected_projection[source] = (oracle_source_count[source] != 0);

      if (overflow_level !== 16'(oracle_ov_count))
        $fatal(1, "overflow level oracle mismatch depth=%0d cycle=%0d got=%0d expected=%0d",
          OV_DEPTH, cycle_number, overflow_level, oracle_ov_count);
      if (overflow_pending_sources !== expected_projection)
        $fatal(1, "overflow projection mismatch depth=%0d cycle=%0d got=%h expected=%h",
          OV_DEPTH, cycle_number, overflow_pending_sources, expected_projection);

      replay = dut.replay_mask;
      sampled_replay_mask = replay;
      sampled_ov_head_pop = dut.ov_head_pop;
      expected_head_pop = 1'b0;

      if (oracle_ov_count == 0) begin
        if (replay != 16'b0 || dut.ov_head_valid || dut.ov_head_pop)
          $fatal(1, "empty overflow oracle observed replay depth=%0d cycle=%0d",
            OV_DEPTH, cycle_number);
      end else begin
        if (!dut.ov_head_valid || dut.ov_head_sources !== oracle_ov_mask[0])
          $fatal(1, "overflow head-mask mismatch depth=%0d cycle=%0d got=%h expected=%h",
            OV_DEPTH, cycle_number, dut.ov_head_sources, oracle_ov_mask[0]);
        if ((dut.ov_head_polarities & oracle_ov_mask[0]) !==
            oracle_ov_polarity[0])
          $fatal(1, "overflow head-polarity mismatch depth=%0d cycle=%0d",
            OV_DEPTH, cycle_number);
        if (dut.ov_head_tag !== oracle_ov_tag[0])
          $fatal(1, "overflow head-tag mismatch depth=%0d cycle=%0d got=%h expected=%h",
            OV_DEPTH, cycle_number, dut.ov_head_tag, oracle_ov_tag[0]);
        if ((replay & ~oracle_ov_mask[0]) != 16'b0)
          $fatal(1, "overflow replay escaped head depth=%0d cycle=%0d", OV_DEPTH,
            cycle_number);
        remaining = oracle_ov_mask[0] & ~replay;
        expected_head_pop = (replay != 16'b0) && (remaining == 16'b0);
        if (dut.ov_head_pop !== expected_head_pop)
          $fatal(1, "overflow head-pop mismatch depth=%0d cycle=%0d", OV_DEPTH,
            cycle_number);
      end

      if (expected_head_pop &&
          ($unsigned(dut.ov_rd_ptr) == (OV_DEPTH - 1)))
        oracle_rd_wraps = oracle_rd_wraps + 1;
      if ((sampled_overflow_accept != 16'b0) &&
          ($unsigned(dut.ov_wr_ptr) == (OV_DEPTH - 1)))
        oracle_wr_wraps = oracle_wr_wraps + 1;

      for (source = 0; source < 16; source = source + 1) begin
        if (replay[source])
          oracle_source_count[source] = oracle_source_count[source] - 1;
        if (sampled_overflow_accept[source])
          oracle_source_count[source] = oracle_source_count[source] + 1;
        if (oracle_source_count[source] < 0 ||
            oracle_source_count[source] > OV_DEPTH)
          $fatal(1, "resident source-count bound failure depth=%0d source=%0d count=%0d",
            OV_DEPTH, source, oracle_source_count[source]);
      end

      if (expected_head_pop) begin
        for (index = 0; index < OV_DEPTH-1; index = index + 1) begin
          oracle_ov_mask[index] = oracle_ov_mask[index+1];
          oracle_ov_polarity[index] = oracle_ov_polarity[index+1];
          oracle_ov_tag[index] = oracle_ov_tag[index+1];
        end
        oracle_ov_count = oracle_ov_count - 1;
      end else if (replay != 16'b0) begin
        oracle_ov_mask[0] = oracle_ov_mask[0] & ~replay;
        oracle_ov_polarity[0] =
          oracle_ov_polarity[0] & oracle_ov_mask[0];
      end

      if (sampled_overflow_accept != 16'b0) begin
        if (oracle_ov_count >= OV_DEPTH)
          $fatal(1, "oracle push without batch capacity depth=%0d cycle=%0d",
            OV_DEPTH, cycle_number);
        oracle_ov_mask[oracle_ov_count] = sampled_overflow_accept;
        oracle_ov_polarity[oracle_ov_count] =
          polarity & sampled_overflow_accept;
        oracle_ov_tag[oracle_ov_count] = occurrence_tag;
        oracle_ov_count = oracle_ov_count + 1;
      end
    end
  endtask

  task automatic sample_edge_contract;
    integer index;
    begin
      if (lane0_was_stalled) begin
        if (!lane0_valid || lane0_row !== lane0_stall_row ||
            lane0_cols !== lane0_stall_cols || lane0_pols !== lane0_stall_pols ||
            lane0_tags !== lane0_stall_tags)
          $fatal(1, "lane0 payload changed under stall cycle=%0d", cycle_number);
      end
      if (lane1_was_stalled) begin
        if (!lane1_valid || lane1_row !== lane1_stall_row ||
            lane1_cols !== lane1_stall_cols || lane1_pols !== lane1_stall_pols ||
            lane1_tags !== lane1_stall_tags)
          $fatal(1, "lane1 payload changed under stall cycle=%0d", cycle_number);
      end

      if (lane0_valid && lane1_valid && lane0_row == lane1_row)
        $fatal(1, "lanes hold duplicate rows cycle=%0d", cycle_number);
      retire_lane(lane0_valid, lane0_ready, lane0_tile_id, lane0_row,
        lane0_cols, lane0_pols, lane0_tags, 0);
      retire_lane(lane1_valid, lane1_ready, lane1_tile_id, lane1_row,
        lane1_cols, lane1_pols, lane1_tags, 1);

      sampled_accepted = accepted;
      sampled_primary_accept = primary_accept;
      sampled_overflow_accept = overflow_accept;
      sampled_overrun = overrun;
      if ((sampled_accepted & sampled_overrun) != 16'b0)
        $fatal(1, "accepted and overrun overlap cycle=%0d", cycle_number);
      if ((sampled_accepted | sampled_overrun) !== arrival)
        $fatal(1, "arrival outcome partition mismatch cycle=%0d", cycle_number);
      if ((sampled_primary_accept | sampled_overflow_accept) !== sampled_accepted)
        $fatal(1, "acceptance-class partition mismatch cycle=%0d", cycle_number);
      if ((sampled_primary_accept & sampled_overflow_accept) != 16'b0)
        $fatal(1, "primary and overflow acceptance overlap cycle=%0d", cycle_number);

      for (index = 0; index < 16; index = index + 1) begin
        if (sampled_accepted[index])
          enqueue_expected(index, polarity[index], occurrence_tag);
      end
      expected_drop_total = expected_drop_total + popcount16(sampled_overrun);

      sample_and_advance_overflow_oracle();

      lane0_was_stalled = lane0_valid && !lane0_ready;
      lane0_stall_row = lane0_row;
      lane0_stall_cols = lane0_cols;
      lane0_stall_pols = lane0_pols;
      lane0_stall_tags = lane0_tags;
      lane1_was_stalled = lane1_valid && !lane1_ready;
      lane1_stall_row = lane1_row;
      lane1_stall_cols = lane1_cols;
      lane1_stall_pols = lane1_pols;
      lane1_stall_tags = lane1_tags;
    end
  endtask

  task automatic tick(
    input logic [15:0] next_arrival,
    input logic [15:0] next_polarity,
    input logic [TAG_W-1:0] next_tag,
    input logic next_ready0,
    input logic next_ready1
  );
    begin
      @(negedge clk);
      arrival = next_arrival;
      polarity = next_polarity & next_arrival;
      occurrence_tag = next_tag;
      lane0_ready = next_ready0;
      lane1_ready = next_ready1;
      #4;
      sample_edge_contract();
      @(posedge clk);
      #1;
      cycle_number = cycle_number + 1;
      if (accepted_count != expected_total || retired_count != observed_total ||
          drop_count != expected_drop_total)
        $fatal(1, "statistics/oracle mismatch depth=%0d cycle=%0d accepted=%0d/%0d retired=%0d/%0d drop=%0d/%0d",
          OV_DEPTH, cycle_number, accepted_count, expected_total,
          retired_count, observed_total, drop_count, expected_drop_total);
    end
  endtask

  task automatic drain_all;
    integer limit;
    begin
      limit = 0;
      while (!idle && limit < 200) begin
        tick(16'b0, 16'b0, {TAG_W{1'b0}}, 1'b1, 1'b1);
        limit = limit + 1;
      end
      if (!idle)
        $fatal(1, "drain timeout");
      for (source_index = 0; source_index < 16; source_index = source_index + 1)
        if (expected_head[source_index] != expected_tail[source_index])
          $fatal(1, "undrained expected source=%0d remaining=%0d",
            source_index,
            expected_tail[source_index]-expected_head[source_index]);
      if (observed_total != expected_total)
        $fatal(1, "conservation mismatch accepted=%0d retired=%0d",
          expected_total, observed_total);
    end
  endtask

  task automatic apply_reset;
    begin
      @(negedge clk);
      rst = 1'b1;
      arrival = 16'b0;
      polarity = 16'b0;
      occurrence_tag = {TAG_W{1'b0}};
      lane0_ready = 1'b0;
      lane1_ready = 1'b0;
      @(posedge clk);
      #1;
      clear_scoreboard();
      lane0_was_stalled = 1'b0;
      lane1_was_stalled = 1'b0;
      if (lane0_valid || lane1_valid || primary_level != 0 ||
          overflow_level != 0 || drop_seen || accepted_count != 0 ||
          retired_count != 0 || drop_count != 0)
        $fatal(1, "reset did not clear visible state");
      @(negedge clk);
      rst = 1'b0;
    end
  endtask

  initial begin
    rst = 1'b1;
    arrival = 16'b0;
    polarity = 16'b0;
    occurrence_tag = {TAG_W{1'b0}};
    lane0_ready = 1'b0;
    lane1_ready = 1'b0;
    cycle_number = 0;
    lane0_was_stalled = 1'b0;
    lane1_was_stalled = 1'b0;
    clear_scoreboard();

    repeat (3) @(posedge clk);
    #1;
    @(negedge clk);
    rst = 1'b0;

    // Full primary plus same-cycle output load/pop must admit the new event
    // directly, preserving tag/polarity order 1,2,3,4 for source 4.
    tick(16'h0010, 16'h0010, 12'h001, 1'b0, 1'b0);
    tick(16'h0000, 16'h0000, 12'h000, 1'b0, 1'b0);
    tick(16'h0010, 16'h0000, 12'h002, 1'b0, 1'b0);
    tick(16'h0010, 16'h0010, 12'h003, 1'b0, 1'b0);
    tick(16'h0010, 16'h0000, 12'h004, 1'b1, 1'b0);
    if (sampled_primary_accept != 16'h0010 ||
        sampled_overflow_accept != 16'h0000 || sampled_overrun != 16'h0000)
      $fatal(1, "full-plus-pop did not use primary capacity");
    drain_all();
    if (accepted_count != 4 || retired_count != 4 || drop_count != 0)
      $fatal(1, "full-plus-pop statistics mismatch");

    // Repeatedly fill and drain without reset. Each round advances both ring
    // pointers by OV_DEPTH+1 positions, forcing multiple wraps at every tested
    // depth while retaining a single per-source ordering scoreboard.
    apply_reset();
    next_test_tag = 12'h010;
    for (hardening_round = 0; hardening_round < WRAP_ROUNDS;
         hardening_round = hardening_round + 1) begin
      // Fill all primary FIFOs while the first selected row pair is held in the
      // two output lanes. The row pair not held becomes the first spill batch.
      tick(16'hffff, 16'ha55a ^ hardening_round, next_test_tag,
        1'b0, 1'b0);
      next_test_tag = next_test_tag + TAG_W'(1);
      tick(16'h0000, 16'h0000, 12'h000, 1'b0, 1'b0);
      tick(16'hffff, 16'h5aa5 ^ hardening_round, next_test_tag,
        1'b0, 1'b0);
      next_test_tag = next_test_tag + TAG_W'(1);
      tick(16'hffff, 16'h0ff0 ^ hardening_round, next_test_tag,
        1'b0, 1'b0);
      next_test_tag = next_test_tag + TAG_W'(1);

      first_head_mask = sampled_overflow_accept;
      if (popcount16(first_head_mask) != 5'd8 || overflow_level != 16'd1)
        $fatal(1, "first spill batch mismatch depth=%0d round=%0d mask=%h level=%0d",
          OV_DEPTH, hardening_round, first_head_mask, overflow_level);

      // Fill all remaining shared slots with all-source batches.
      for (fill_index = 1; fill_index < OV_DEPTH;
           fill_index = fill_index + 1) begin
        tick(16'hffff, 16'h9696 ^ fill_index ^ hardening_round,
          next_test_tag, 1'b0, 1'b0);
        next_test_tag = next_test_tag + TAG_W'(1);
        if (sampled_overflow_accept != 16'hffff ||
            sampled_overrun != 16'h0000)
          $fatal(1, "shared fill mismatch depth=%0d round=%0d slot=%0d",
            OV_DEPTH, hardening_round, fill_index);
      end
      if (overflow_level != 16'(OV_DEPTH))
        $fatal(1, "shared FIFO did not reach full depth=%0d round=%0d level=%0d",
          OV_DEPTH, hardening_round, overflow_level);

      // Construct the three source-count classes for a full+complete-pop+push:
      // old_only is removed, new_only is added, and both has net count zero.
      old_only_bit = lowest_onehot(first_head_mask);
      both_bit = lowest_onehot(first_head_mask & ~old_only_bit);
      head_complement = ~first_head_mask;
      new_only_bit = lowest_onehot(head_complement);
      replacement_mask = both_bit | new_only_bit;
      if ((old_only_bit == 16'b0) || (both_bit == 16'b0) ||
          (new_only_bit == 16'b0))
        $fatal(1, "could not form old/new/both source classes");

      old_only_before = oracle_source_count[onehot_index(old_only_bit)];
      new_only_before = oracle_source_count[onehot_index(new_only_bit)];
      both_before = oracle_source_count[onehot_index(both_bit)];

      tick(replacement_mask, new_only_bit, next_test_tag, 1'b1, 1'b1);
      next_test_tag = next_test_tag + TAG_W'(1);
      if (sampled_replay_mask != first_head_mask || !sampled_ov_head_pop ||
          sampled_overflow_accept != replacement_mask ||
          sampled_overrun != 16'b0 || overflow_level != 16'(OV_DEPTH))
        $fatal(1, "full pop/push mismatch depth=%0d round=%0d replay=%h push=%h overrun=%h level=%0d",
          OV_DEPTH, hardening_round, sampled_replay_mask,
          sampled_overflow_accept, sampled_overrun, overflow_level);
      if (oracle_source_count[onehot_index(old_only_bit)] != old_only_before - 1 ||
          oracle_source_count[onehot_index(new_only_bit)] != new_only_before + 1 ||
          oracle_source_count[onehot_index(both_bit)] != both_before)
        $fatal(1, "old/new/both resident-count delta mismatch depth=%0d round=%0d",
          OV_DEPTH, hardening_round);

      // The next lane replacement exposes only half of the next head. At full
      // occupancy this partial replay must not free a batch slot. A simultaneous
      // same-source arrival must overrun and must not overwrite the head/tail.
      if (OV_DEPTH == 1) begin
        expected_partial_replay = new_only_bit;
        partial_arrival_mask = both_bit;
      end else begin
        expected_partial_replay = head_complement;
        partial_arrival_mask = old_only_bit;
      end
      tick(partial_arrival_mask, partial_arrival_mask, next_test_tag,
        1'b1, 1'b1);
      next_test_tag = next_test_tag + TAG_W'(1);
      if (sampled_replay_mask != expected_partial_replay ||
          sampled_ov_head_pop || sampled_overflow_accept != 16'b0 ||
          sampled_overrun != partial_arrival_mask ||
          overflow_level != 16'(OV_DEPTH) || !drop_seen)
        $fatal(1, "partial-at-full overwrite/drop mismatch depth=%0d round=%0d replay=%h accept=%h overrun=%h",
          OV_DEPTH, hardening_round, sampled_replay_mask,
          sampled_overflow_accept, sampled_overrun);

      drain_all();
      if (oracle_ov_count != 0 || overflow_pending_sources != 16'b0)
        $fatal(1, "overflow oracle did not drain depth=%0d round=%0d",
          OV_DEPTH, hardening_round);
    end

    if (oracle_rd_wraps < 2 || oracle_wr_wraps < 2)
      $fatal(1, "insufficient pointer wraps depth=%0d rd=%0d wr=%0d",
        OV_DEPTH, oracle_rd_wraps, oracle_wr_wraps);
    if (expected_drop_total != WRAP_ROUNDS)
      $fatal(1, "partial-full drop accounting mismatch depth=%0d got=%0d expected=%0d",
        OV_DEPTH, expected_drop_total, WRAP_ROUNDS);
    saved_rd_wraps = oracle_rd_wraps;
    saved_wr_wraps = oracle_wr_wraps;

    // Reset is a declared flush.  Verify a pending event and held output do not
    // survive it, then verify the leaf accepts and retires cleanly afterward.
    tick(16'h8001, 16'h8001, 12'h055, 1'b0, 1'b0);
    tick(16'h0000, 16'h0000, 12'h000, 1'b0, 1'b0);
    apply_reset();
    tick(16'h0003, 16'h0002, 12'h066, 1'b1, 1'b1);
    drain_all();
    if (accepted_count != 2 || retired_count != 2 || drop_count != 0)
      $fatal(1, "post-reset traffic mismatch");

    $display("SCALE240_HYBRID_OVERFLOW_LEAF_PASS depth=%0d cycles=%0d rd_wraps=%0d wr_wraps=%0d",
      OV_DEPTH, cycle_number, saved_rd_wraps, saved_wr_wraps);
    $finish;
  end
endmodule

`default_nettype wire
