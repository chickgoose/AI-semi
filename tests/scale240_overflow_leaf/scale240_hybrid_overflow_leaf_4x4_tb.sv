`timescale 1ns/1ps
`default_nettype none

module scale240_hybrid_overflow_leaf_4x4_tb;
  localparam integer TAG_W = 12;
  localparam integer OV_DEPTH = 2;
  localparam integer TILE_ID_W = 12;
  localparam [TILE_ID_W-1:0] TILE_ID = 12'd2699;
  localparam integer MAX_EXPECTED = 128;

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
  integer cycle_number;
  integer source_index;

  logic [15:0] sampled_accepted;
  logic [15:0] sampled_primary_accept;
  logic [15:0] sampled_overflow_accept;
  logic [15:0] sampled_overrun;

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

  task automatic clear_scoreboard;
    integer index;
    begin
      expected_total = 0;
      observed_total = 0;
      for (index = 0; index < 16; index = index + 1) begin
        expected_head[index] = 0;
        expected_tail[index] = 0;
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

    // Start the batch-overflow, partial-replay, and drop test from clean state.
    apply_reset();
    tick(16'hffff, 16'ha55a, 12'h010, 1'b0, 1'b0);
    tick(16'h0000, 16'h0000, 12'h000, 1'b0, 1'b0);
    tick(16'hffff, 16'h5aa5, 12'h011, 1'b0, 1'b0);

    // Rows 2/3 are full while rows 0/1 take a second primary entry.  Their
    // eight spill sources become the first shared batch.
    tick(16'hffff, 16'h0ff0, 12'h012, 1'b0, 1'b0);
    if (sampled_overflow_accept != 16'hff00 || overflow_level != 1)
      $fatal(1, "first spill batch mismatch mask=%h level=%0d",
        sampled_overflow_accept, overflow_level);

    // All primary FIFOs are now full, so all 16 simultaneous sources must be
    // accepted atomically as one second batch.
    tick(16'hffff, 16'h9696, 12'h013, 1'b0, 1'b0);
    if (sampled_overflow_accept != 16'hffff || sampled_overrun != 16'h0000 ||
        overflow_level != OV_DEPTH)
      $fatal(1, "simultaneous 16-source spill was not batch-atomic");

    // No primary pop and no shared slot: every spill is an explicit drop.
    tick(16'hffff, 16'hffff, 12'h014, 1'b0, 1'b0);
    if (sampled_overrun != 16'hffff || !drop_seen || drop_count != 16)
      $fatal(1, "full shared FIFO did not report 16-source drop");

    // Releasing only lane0 pops row 2 and replays only that half of the first
    // overflow batch.  The batch remains at the head.
    tick(16'h0000, 16'h0000, 12'h000, 1'b1, 1'b0);
    if (overflow_level != OV_DEPTH || primary_level != 32)
      $fatal(1, "partial head replay did not retain batch/occupancy");

    // Releasing lane1 then opens row 3, finishes the first batch, and advances
    // the shared FIFO to the all-source batch.
    tick(16'h0000, 16'h0000, 12'h000, 1'b0, 1'b1);
    if (overflow_level != 1)
      $fatal(1, "partial replay completion did not pop head batch");

    drain_all();
    if (accepted_count != 64 || retired_count != 64 || drop_count != 16)
      $fatal(1, "batch test statistics mismatch accepted=%0d retired=%0d drop=%0d",
        accepted_count, retired_count, drop_count);

    // Reset is a declared flush.  Verify a pending event and held output do not
    // survive it, then verify the leaf accepts and retires cleanly afterward.
    tick(16'h8001, 16'h8001, 12'h055, 1'b0, 1'b0);
    tick(16'h0000, 16'h0000, 12'h000, 1'b0, 1'b0);
    apply_reset();
    tick(16'h0003, 16'h0002, 12'h066, 1'b1, 1'b1);
    drain_all();
    if (accepted_count != 2 || retired_count != 2 || drop_count != 0)
      $fatal(1, "post-reset traffic mismatch");

    $display("SCALE240_HYBRID_OVERFLOW_LEAF_PASS cycles=%0d", cycle_number);
    $finish;
  end
endmodule

`default_nettype wire
