`timescale 1ns/1ps
`default_nettype none

module scale240_full_fabric_sparse_tb;
  localparam integer SENSOR_WIDTH = 240;
  localparam integer SENSOR_HEIGHT = 180;
  localparam integer PIXEL_COUNT = SENSOR_WIDTH * SENSOR_HEIGHT;
  localparam integer TILE_COLUMNS = 60;
  localparam integer TILE_COUNT = 2700;
  localparam integer TAG_W = 16;
  localparam integer TILE_ID_W = 12;
  localparam integer OV_DEPTH = 2;
  localparam integer PACKET_WIDTH = TILE_ID_W + (4*TAG_W) + 10;
  localparam integer MAX_EVENTS = 256;
  localparam logic [TAG_W-1:0] SAME_ROW_TAG = 16'h0101;

  logic clk_i;
  logic rst_i;
  logic [PIXEL_COUNT-1:0] arrival_i;
  logic [PIXEL_COUNT-1:0] polarity_i;
  logic [TAG_W-1:0] occurrence_tag_i;
  logic [PIXEL_COUNT-1:0] accepted_o;
  logic [PIXEL_COUNT-1:0] overrun_o;
  logic idle_o;
  logic [1:0] out_valid_o;
  logic [1:0] out_ready_i;
  logic [1:0][PACKET_WIDTH-1:0] out_payload_o;

  integer accepted_pixel [0:MAX_EVENTS-1];
  integer accepted_epoch [0:MAX_EVENTS-1];
  logic [TAG_W-1:0] accepted_tag [0:MAX_EVENTS-1];
  logic accepted_polarity [0:MAX_EVENTS-1];
  // event_state: 0=live, 1=retired at root, 2=flushed by reset.
  integer event_state [0:MAX_EVENTS-1];
  longint unsigned accepted_count;
  longint unsigned overrun_count;
  longint unsigned generated_count;
  longint unsigned retired_count;
  longint unsigned reset_flushed_count;
  longint unsigned reset_ignored_arrivals;
  longint unsigned packet_count;
  longint unsigned lane_packet_count [0:1];
  longint unsigned identity_alias_count;
  longint unsigned wire_alias_count;
  integer epoch;
  logic scoreboard_initialized;
  logic reset_active_q;

  integer drive_count;
  integer drive_pixel [0:3];
  logic [1:0] previous_output_stall;
  logic [1:0][PACKET_WIDTH-1:0] previous_output_payload;

  logic tile_zero_seen;
  logic distant_tile_seen;
  logic tail_padding_path_seen;
  logic same_row_bitmap_seen;
  logic lane0_stall_lane1_progress_seen;
  logic lane1_stall_lane0_progress_seen;
  integer lane_stall_cycles [0:1];
  integer padding_monitor_cycles;

  scale240_full_fabric_240x180 #(
    .TAG_W(TAG_W),
    .OV_DEPTH(OV_DEPTH),
    .TILE_ID_W(TILE_ID_W)
  ) dut (
    .clk_i(clk_i),
    .rst_i(rst_i),
    .arrival_i(arrival_i),
    .polarity_i(polarity_i),
    .occurrence_tag_i(occurrence_tag_i),
    .accepted_o(accepted_o),
    .overrun_o(overrun_o),
    .idle_o(idle_o),
    .out_valid_o(out_valid_o),
    .out_ready_i(out_ready_i),
    .out_payload_o(out_payload_o)
  );

  initial clk_i = 1'b0;
  always #5 clk_i = ~clk_i;

  function automatic integer pixel_from_tile(
    input integer tile_id,
    input integer local_row,
    input integer local_column
  );
    integer tile_x;
    integer tile_y;
    begin
      tile_x = tile_id % TILE_COLUMNS;
      tile_y = tile_id / TILE_COLUMNS;
      pixel_from_tile = (((tile_y * 4) + local_row) * SENSOR_WIDTH) +
                        (tile_x * 4) + local_column;
    end
  endfunction

  function automatic logic [TAG_W-1:0] packet_tag(
    input logic [PACKET_WIDTH-1:0] packet,
    input integer column
  );
    packet_tag = packet[(TILE_ID_W+10)+(column*TAG_W) +: TAG_W];
  endfunction

  function automatic logic [3:0] packet_polarity(
    input logic [PACKET_WIDTH-1:0] packet
  );
    packet_polarity = packet[3:0];
  endfunction

  function automatic logic [3:0] packet_columns(
    input logic [PACKET_WIDTH-1:0] packet
  );
    packet_columns = packet[7:4];
  endfunction

  function automatic logic [1:0] packet_row(
    input logic [PACKET_WIDTH-1:0] packet
  );
    packet_row = packet[9:8];
  endfunction

  function automatic logic [TILE_ID_W-1:0] packet_tile_id(
    input logic [PACKET_WIDTH-1:0] packet
  );
    packet_tile_id = packet[10 +: TILE_ID_W];
  endfunction

  function automatic integer live_expected_count;
    integer record_index;
    begin
      live_expected_count = 0;
      for (record_index = 0; record_index < accepted_count;
           record_index = record_index + 1)
        if (event_state[record_index] == 0)
          live_expected_count = live_expected_count + 1;
    end
  endfunction

  // Drive at most four selected pixels for exactly one sampled sensor edge.
  // This deliberately avoids a 43,200-entry randomized loop on every cycle.
  task automatic pulse_sparse(
    input integer count,
    input integer pixel0,
    input integer pixel1,
    input integer pixel2,
    input integer pixel3,
    input logic [3:0] polarities,
    input logic [TAG_W-1:0] tag
  );
    integer index;
    integer compare_index;
    begin
      if ((count < 1) || (count > 4))
        $fatal(1, "pulse_sparse count out of range: %0d", count);
      @(negedge clk_i);
      arrival_i = '0;
      polarity_i = '0;
      occurrence_tag_i = tag;
      drive_count = count;
      drive_pixel[0] = pixel0;
      drive_pixel[1] = pixel1;
      drive_pixel[2] = pixel2;
      drive_pixel[3] = pixel3;
      for (index = 0; index < count; index = index + 1) begin
        if ((drive_pixel[index] < 0) || (drive_pixel[index] >= PIXEL_COUNT))
          $fatal(1, "directed pixel out of range: %0d", drive_pixel[index]);
        for (compare_index = 0; compare_index < index;
             compare_index = compare_index + 1)
          if (drive_pixel[index] == drive_pixel[compare_index])
            $fatal(1, "duplicate pixel in one directed pulse: %0d",
                   drive_pixel[index]);
        arrival_i[drive_pixel[index]] = 1'b1;
        polarity_i[drive_pixel[index]] = polarities[index];
      end
      @(negedge clk_i);
      arrival_i = '0;
      polarity_i = '0;
      occurrence_tag_i = '0;
      drive_count = 0;
    end
  endtask

  task automatic wait_for_both_root_lanes(input integer watchdog_limit);
    integer watchdog;
    begin
      watchdog = 0;
      while ((out_valid_o !== 2'b11) && (watchdog < watchdog_limit)) begin
        @(negedge clk_i);
        watchdog = watchdog + 1;
      end
      if (out_valid_o !== 2'b11)
        $fatal(1, "root lanes did not both become valid within %0d cycles",
               watchdog_limit);
    end
  endtask

  task automatic drain_and_check(input integer watchdog_limit);
    integer watchdog;
    integer record_index;
    begin
      @(negedge clk_i);
      arrival_i = '0;
      polarity_i = '0;
      occurrence_tag_i = '0;
      drive_count = 0;
      out_ready_i = 2'b11;
      watchdog = 0;
      while (((live_expected_count() != 0) ||
              (out_valid_o != 2'b00) || !idle_o) &&
             (watchdog < watchdog_limit)) begin
        @(negedge clk_i);
        watchdog = watchdog + 1;
      end
      if ((live_expected_count() != 0) ||
          (out_valid_o != 2'b00) || !idle_o)
        $fatal(1,
          "drain timeout live=%0d accepted=%0d retired=%0d flushed=%0d valid=%b idle=%b",
          live_expected_count(), accepted_count, retired_count,
          reset_flushed_count, out_valid_o, idle_o);
      for (record_index = 0; record_index < accepted_count;
           record_index = record_index + 1)
        if (event_state[record_index] == 0)
          $fatal(1,
            "accepted occurrence remains live record=%0d pixel=%0d tag=%0h",
            record_index, accepted_pixel[record_index],
            accepted_tag[record_index]);
      repeat (4) begin
        @(posedge clk_i);
        if ((out_valid_o != 2'b00) || !idle_o ||
            (live_expected_count() != 0))
          $fatal(1, "late packet or idle glitch after drain");
      end
    end
  endtask

  task automatic sampled_reset_and_quarantine(
    input integer hostile_reset_pixel
  );
    begin
      @(negedge clk_i);
      arrival_i = '0;
      polarity_i = '0;
      occurrence_tag_i = '0;
      drive_count = 0;
      if (hostile_reset_pixel >= 0) begin
        if (hostile_reset_pixel >= PIXEL_COUNT)
          $fatal(1, "hostile reset pixel out of range");
        arrival_i[hostile_reset_pixel] = 1'b1;
      end
      rst_i = 1'b1;
      @(posedge clk_i);
      @(negedge clk_i);
      arrival_i = '0;
      @(posedge clk_i);
      @(negedge clk_i);
      #1;
      if ((accepted_o !== '0) || (overrun_o !== '0) ||
          (out_valid_o !== 2'b00) || (idle_o !== 1'b1))
        $fatal(1, "sampled reset did not flush full-fabric interfaces");
      rst_i = 1'b0;
      out_ready_i = 2'b11;
      repeat (4) begin
        @(posedge clk_i);
        if ((out_valid_o != 2'b00) || !idle_o)
          $fatal(1, "post-reset quarantine observed an old-epoch ghost");
      end
    end
  endtask

  task automatic check_padding_lane(
    input logic valid_value,
    input logic [PACKET_WIDTH-1:0] payload_value,
    input integer level_number,
    input integer node_number,
    input integer lane_number
  );
    begin
      if (valid_value !== 1'b0)
        $fatal(1, "padding valid asserted level=%0d node=%0d lane=%0d",
               level_number, node_number, lane_number);
      if (payload_value !== '0)
        $fatal(1, "padding payload nonzero level=%0d node=%0d lane=%0d",
               level_number, node_number, lane_number);
    end
  endtask

  // Unordered observable-multiset scoreboard. Root events from both lanes are
  // collected and matched as one pre-edge bag before same-edge admissions are
  // added. This prevents a new aliased input from hiding an old phantom root
  // event and preserves identical-signature multiplicity without lane order.
  always @(posedge clk_i) begin : score_full_fabric
    integer drive_index;
    integer lane_index;
    integer column_index;
    integer record_index;
    integer compare_index;
    integer match_index;
    integer prior_match_index;
    integer observed_count;
    integer observed_pixel [0:7];
    logic [TAG_W-1:0] observed_tag [0:7];
    logic observed_polarity [0:7];
    integer matched_record [0:7];
    integer live_count;
    logic identity_collision;
    logic wire_collision;
    integer tile_id_value;
    integer tile_x;
    integer tile_y;
    integer global_x;
    integer global_y;
    integer global_pixel;
    logic [3:0] columns;
    logic [3:0] polarities;
    logic [1:0] local_row;
    logic [TAG_W-1:0] tag_value;

    // Directly monitor all 14 inactive fan-in lanes on every sampled edge,
    // including reset. The tail traffic below separately proves that the
    // adjacent real path drains through each partial hierarchy group.
    for (column_index = 6; column_index < 8; column_index = column_index + 1)
      check_padding_lane(dut.level_1_in_valid[168][column_index],
        dut.level_1_in_payload[168][column_index], 1, 168, column_index);
    for (column_index = 2; column_index < 8; column_index = column_index + 1)
      check_padding_lane(dut.level_2_in_valid[42][column_index],
        dut.level_2_in_payload[42][column_index], 2, 42, column_index);
    for (column_index = 6; column_index < 8; column_index = column_index + 1) begin
      check_padding_lane(dut.level_3_in_valid[10][column_index],
        dut.level_3_in_payload[10][column_index], 3, 10, column_index);
      check_padding_lane(dut.level_4_in_valid[2][column_index],
        dut.level_4_in_payload[2][column_index], 4, 2, column_index);
      check_padding_lane(dut.level_5_in_valid[0][column_index],
        dut.level_5_in_payload[0][column_index], 5, 0, column_index);
    end
    if (scoreboard_initialized)
      padding_monitor_cycles = padding_monitor_cycles + 1;

    if (rst_i) begin
      if (!scoreboard_initialized) begin
        accepted_count = 0;
        overrun_count = 0;
        generated_count = 0;
        retired_count = 0;
        reset_flushed_count = 0;
        reset_ignored_arrivals = 0;
        packet_count = 0;
        lane_packet_count[0] = 0;
        lane_packet_count[1] = 0;
        identity_alias_count = 0;
        wire_alias_count = 0;
        epoch = 1;
        tile_zero_seen = 1'b0;
        distant_tile_seen = 1'b0;
        tail_padding_path_seen = 1'b0;
        same_row_bitmap_seen = 1'b0;
        lane0_stall_lane1_progress_seen = 1'b0;
        lane1_stall_lane0_progress_seen = 1'b0;
        lane_stall_cycles[0] = 0;
        lane_stall_cycles[1] = 0;
        padding_monitor_cycles = 0;
        for (record_index = 0; record_index < MAX_EVENTS;
             record_index = record_index + 1)
          event_state[record_index] = 2;
        scoreboard_initialized = 1'b1;
      end else if (!reset_active_q) begin
        for (record_index = 0; record_index < accepted_count;
             record_index = record_index + 1) begin
          if (event_state[record_index] == 0) begin
            event_state[record_index] = 2;
            reset_flushed_count = reset_flushed_count + 1;
          end
        end
        epoch = epoch + 1;
      end
      if ((accepted_o !== '0) || (overrun_o !== '0))
        $fatal(1, "reset edge produced accepted/overrun outcomes");
      reset_ignored_arrivals = reset_ignored_arrivals + $countones(arrival_i);
      reset_active_q = 1'b1;
      previous_output_stall = 2'b00;
      previous_output_payload = '0;
    end else begin
      if (!scoreboard_initialized)
        $fatal(1, "scoreboard left reset before initialization");
      reset_active_q = 1'b0;

      // Admission outcomes are checked globally on every non-reset edge, but
      // recorded only for the one-to-four pixels in the directed drive list.
      if ((accepted_o & overrun_o) !== '0)
        $fatal(1, "accepted and overrun overlap");
      if ((accepted_o | overrun_o) !== arrival_i)
        $fatal(1, "accepted/overrun outcomes do not partition arrival");
      if ($countones(arrival_i) != drive_count)
        $fatal(1, "drive list does not match sparse arrival vector");

      observed_count = 0;
      for (prior_match_index = 0; prior_match_index < 8;
           prior_match_index = prior_match_index + 1)
        matched_record[prior_match_index] = -1;

      // Phase 1: decode both root lanes into one observed pre-edge bag.
      for (lane_index = 0; lane_index < 2; lane_index = lane_index + 1) begin
        if (previous_output_stall[lane_index]) begin
          if (!out_valid_o[lane_index])
            $fatal(1, "root lane %0d dropped valid while stalled", lane_index);
          if (out_payload_o[lane_index] !== previous_output_payload[lane_index])
            $fatal(1, "root lane %0d changed payload while stalled", lane_index);
        end

        if (out_valid_o[lane_index] && !out_ready_i[lane_index])
          lane_stall_cycles[lane_index] = lane_stall_cycles[lane_index] + 1;

        if (out_valid_o[lane_index]) begin
          columns = packet_columns(out_payload_o[lane_index]);
          polarities = packet_polarity(out_payload_o[lane_index]);
          if (columns == 4'b0000)
            $fatal(1, "valid root packet has an empty column mask");
          if ((polarities & ~columns) != 4'b0000)
            $fatal(1, "root packet has polarity outside its column mask");
          for (column_index = 0; column_index < 4;
               column_index = column_index + 1)
            if (!columns[column_index] &&
                (packet_tag(out_payload_o[lane_index], column_index) != '0))
              $fatal(1, "root packet has tag outside mask column=%0d",
                     column_index);
        end

        if (out_valid_o[lane_index] && out_ready_i[lane_index]) begin
          columns = packet_columns(out_payload_o[lane_index]);
          polarities = packet_polarity(out_payload_o[lane_index]);
          local_row = packet_row(out_payload_o[lane_index]);
          tile_id_value = integer'(packet_tile_id(out_payload_o[lane_index]));
          if ((tile_id_value < 0) || (tile_id_value >= TILE_COUNT))
            $fatal(1, "root packet tile ID out of range: %0d", tile_id_value);
          tile_x = tile_id_value % TILE_COLUMNS;
          tile_y = tile_id_value / TILE_COLUMNS;
          packet_count = packet_count + 1;
          lane_packet_count[lane_index] = lane_packet_count[lane_index] + 1;

          if (tile_id_value == 0)
            tile_zero_seen = 1'b1;
          if ((tile_id_value > 1000) && (tile_id_value < 2000))
            distant_tile_seen = 1'b1;
          // Leaves 2696..2699 feed L1 node 674, whose path traverses every
          // partial final group and the zero-valid padding above it.
          if (tile_id_value >= 2696)
            tail_padding_path_seen = 1'b1;
          if ((tile_id_value == 2699) && (local_row == 2'd3) &&
              (columns == 4'b1101) && (polarities == 4'b1001) &&
              (packet_tag(out_payload_o[lane_index], 0) == SAME_ROW_TAG) &&
              (packet_tag(out_payload_o[lane_index], 2) == SAME_ROW_TAG) &&
              (packet_tag(out_payload_o[lane_index], 3) == SAME_ROW_TAG))
            same_row_bitmap_seen = 1'b1;

          for (column_index = 0; column_index < 4;
               column_index = column_index + 1) begin
            if (columns[column_index]) begin
              global_x = (tile_x * 4) + column_index;
              global_y = (tile_y * 4) + integer'(local_row);
              global_pixel = (global_y * SENSOR_WIDTH) + global_x;
              tag_value = packet_tag(out_payload_o[lane_index], column_index);
              if (observed_count >= 8)
                $fatal(1, "dual-root observed bag overflow");
              observed_pixel[observed_count] = global_pixel;
              observed_tag[observed_count] = tag_value;
              observed_polarity[observed_count] = polarities[column_index];
              observed_count = observed_count + 1;
            end
          end

          if ((lane_index == 1) && out_valid_o[0] && !out_ready_i[0])
            lane0_stall_lane1_progress_seen = 1'b1;
          if ((lane_index == 0) && out_valid_o[1] && !out_ready_i[1])
            lane1_stall_lane0_progress_seen = 1'b1;
        end
      end

      // Phase 2: match the complete observed bag against only the pre-edge
      // live multiset. Do not expose same-edge accepted occurrences yet.
      for (drive_index = 0; drive_index < observed_count;
           drive_index = drive_index + 1) begin
        match_index = -1;
        for (record_index = 0; record_index < accepted_count;
             record_index = record_index + 1) begin
          identity_collision = 1'b0;
          for (prior_match_index = 0; prior_match_index < drive_index;
               prior_match_index = prior_match_index + 1)
            if (matched_record[prior_match_index] == record_index)
              identity_collision = 1'b1;
          if ((event_state[record_index] == 0) && !identity_collision &&
              (accepted_epoch[record_index] == epoch) &&
              (accepted_pixel[record_index] == observed_pixel[drive_index]) &&
              (accepted_tag[record_index] == observed_tag[drive_index]) &&
              (accepted_polarity[record_index] ==
               observed_polarity[drive_index]) && (match_index < 0))
            match_index = record_index;
        end
        if (match_index < 0)
          $fatal(1,
            "root observed bag exceeds pre-edge multiplicity pixel=%0d tag=%0h pol=%b",
            observed_pixel[drive_index], observed_tag[drive_index],
            observed_polarity[drive_index]);
        matched_record[drive_index] = match_index;
      end
      for (drive_index = 0; drive_index < observed_count;
           drive_index = drive_index + 1) begin
        event_state[matched_record[drive_index]] = 1;
        retired_count = retired_count + 1;
      end

      // Phase 3: only after old root ownership has been resolved, add this
      // edge's newly accepted occurrences and record live identity aliases.
      generated_count = generated_count + drive_count;
      for (drive_index = 0; drive_index < drive_count;
           drive_index = drive_index + 1) begin
        case ({accepted_o[drive_pixel[drive_index]],
               overrun_o[drive_pixel[drive_index]]})
          2'b10: begin
            if (accepted_count >= MAX_EVENTS)
              $fatal(1, "accepted occurrence scoreboard overflow");
            identity_collision = 1'b0;
            wire_collision = 1'b0;
            for (compare_index = 0; compare_index < accepted_count;
                 compare_index = compare_index + 1) begin
              if ((event_state[compare_index] == 0) &&
                  (accepted_pixel[compare_index] == drive_pixel[drive_index]) &&
                  (accepted_tag[compare_index] == occurrence_tag_i)) begin
                identity_collision = 1'b1;
                if (accepted_polarity[compare_index] ==
                    polarity_i[drive_pixel[drive_index]])
                  wire_collision = 1'b1;
              end
            end
            if (identity_collision)
              identity_alias_count = identity_alias_count + 1;
            if (wire_collision)
              wire_alias_count = wire_alias_count + 1;
            accepted_pixel[accepted_count] = drive_pixel[drive_index];
            accepted_epoch[accepted_count] = epoch;
            accepted_tag[accepted_count] = occurrence_tag_i;
            accepted_polarity[accepted_count] =
              polarity_i[drive_pixel[drive_index]];
            event_state[accepted_count] = 0;
            accepted_count = accepted_count + 1;
          end
          2'b01: overrun_count = overrun_count + 1;
          default: $fatal(1,
            "occurrence lacks one-hot outcome pixel=%0d accepted=%b overrun=%b",
            drive_pixel[drive_index],
            accepted_o[drive_pixel[drive_index]],
            overrun_o[drive_pixel[drive_index]]);
        endcase
      end

      live_count = live_expected_count();
      if (generated_count != (accepted_count + overrun_count))
        $fatal(1,
          "offered partition mismatch offered=%0d accepted=%0d overrun=%0d",
          generated_count, accepted_count, overrun_count);
      if (accepted_count !=
          (retired_count + reset_flushed_count + live_count))
        $fatal(1,
          "ledger conservation mismatch accepted=%0d retired=%0d flushed=%0d live=%0d",
          accepted_count, retired_count, reset_flushed_count, live_count);

      previous_output_stall = out_valid_o & ~out_ready_i;
      previous_output_payload = out_payload_o;
    end
  end

  initial begin : run_sparse_directed_trace
    integer burst_index;
    integer first_epoch_packets;
    integer pre_reset_live;
    longint unsigned flushed_before;

    rst_i = 1'b1;
    arrival_i = '0;
    polarity_i = '0;
    occurrence_tag_i = '0;
    out_ready_i = 2'b00;
    drive_count = 0;
    drive_pixel[0] = 0;
    drive_pixel[1] = 0;
    drive_pixel[2] = 0;
    drive_pixel[3] = 0;
    scoreboard_initialized = 1'b0;
    reset_active_q = 1'b0;

    if (pixel_from_tile(0, 0, 0) != 0)
      $fatal(1, "tile 0 mapping helper is incorrect");
    if (pixel_from_tile(2699, 3, 3) != 43199)
      $fatal(1, "tail tile mapping helper is incorrect");

    repeat (4) @(posedge clk_i);
    @(negedge clk_i);
    #1;
    if ((accepted_o !== '0) || (overrun_o !== '0) ||
        (out_valid_o !== 2'b00) || (idle_o !== 1'b1))
      $fatal(1, "synchronous reset did not leave the full fabric empty");
    rst_i = 1'b0;

    // Sparse mapping and payload phase. The three tail pixels must become one
    // row packet with mask 1101, while tile 0 and tile 1350 prove long-distance
    // routing. Tile 2699 follows the padded last-child path at every level.
    out_ready_i = 2'b11;
    pulse_sparse(3,
      pixel_from_tile(2699, 3, 0),
      pixel_from_tile(2699, 3, 2),
      pixel_from_tile(2699, 3, 3), 0,
      4'b0101, SAME_ROW_TAG);
    pulse_sparse(1, pixel_from_tile(0, 0, 0), 0, 0, 0,
                 4'b0001, TAG_W'(16'h0102));
    pulse_sparse(1, pixel_from_tile(1350, 2, 1), 0, 0, 0,
                 4'b0000, TAG_W'(16'h0103));
    drain_and_check(1024);
    first_epoch_packets = packet_count;
    if ((accepted_count != 5) || (overrun_count != 0) ||
        (retired_count != 5) || (first_epoch_packets != 3))
      $fatal(1,
        "sparse payload phase mismatch accepted=%0d overrun=%0d retired=%0d packets=%0d",
        accepted_count, overrun_count, retired_count, first_epoch_packets);
    if (!tile_zero_seen || !distant_tile_seen || !tail_padding_path_seen ||
        !same_row_bitmap_seen)
      $fatal(1,
        "sparse coverage missing tile0=%b distant=%b tail=%b bitmap=%b",
        tile_zero_seen, distant_tile_seen, tail_padding_path_seen,
        same_row_bitmap_seen);

    // Intentional same-epoch alias: both accepted occurrences have the same
    // complete observable signature and remain unresolved together. The
    // scoreboard must conserve multiplicity but cannot claim hidden identity.
    @(negedge clk_i);
    out_ready_i = 2'b00;
    pulse_sparse(1, pixel_from_tile(42, 1, 2), 0, 0, 0,
                 4'b0001, TAG_W'(16'h0180));
    pulse_sparse(1, pixel_from_tile(42, 1, 2), 0, 0, 0,
                 4'b0001, TAG_W'(16'h0180));
    if ((identity_alias_count == 0) || (wire_alias_count == 0))
      $fatal(1, "intentional identical-signature alias was not recorded");
    drain_and_check(1024);

    // A graceful reset after drain must flush nothing and must not produce a
    // late packet during the post-reset quarantine window.
    flushed_before = reset_flushed_count;
    sampled_reset_and_quarantine(-1);
    if (reset_flushed_count != flushed_before)
      $fatal(1, "graceful reset incorrectly counted flushed ownership");

    // A separate destructive reset explicitly accounts resident ownership as
    // flushed, not retired or overrun. Root backpressure ensures live work.
    @(negedge clk_i);
    out_ready_i = 2'b00;
    pulse_sparse(4,
      pixel_from_tile(100, 0, 0), pixel_from_tile(900, 1, 1),
      pixel_from_tile(1800, 2, 2), pixel_from_tile(2699, 3, 3),
      4'b1010, TAG_W'(16'h0300));
    pulse_sparse(4,
      pixel_from_tile(101, 3, 0), pixel_from_tile(901, 2, 1),
      pixel_from_tile(1801, 1, 2), pixel_from_tile(2698, 0, 3),
      4'b0101, TAG_W'(16'h0301));
    wait_for_both_root_lanes(1024);
    pre_reset_live = live_expected_count();
    if (pre_reset_live == 0)
      $fatal(1, "destructive reset setup has no live ownership");
    flushed_before = reset_flushed_count;
    // The first reset edge also presents one hostile arrival. It is neither
    // accepted nor overrun and is accounted only as reset-ignored stimulus.
    sampled_reset_and_quarantine(pixel_from_tile(2699, 3, 3));
    if ((reset_flushed_count - flushed_before) != pre_reset_live)
      $fatal(1,
        "destructive reset flush mismatch expected=%0d observed=%0d",
        pre_reset_live, reset_flushed_count - flushed_before);

    // Fill the root from four spatially separated leaves per sensor edge,
    // then apply a bounded one-pixel overload on the padded tail path. This
    // keeps the trace sparse while forcing both accepted and overrun outcomes.
    @(negedge clk_i);
    out_ready_i = 2'b00;
    pulse_sparse(4,
      pixel_from_tile(0, 1, 0), pixel_from_tile(674, 0, 1),
      pixel_from_tile(1688, 2, 2), pixel_from_tile(2699, 0, 3),
      4'b1010, TAG_W'(16'h0201));
    pulse_sparse(4,
      pixel_from_tile(3, 2, 1), pixel_from_tile(675, 1, 2),
      pixel_from_tile(1700, 3, 0), pixel_from_tile(2696, 2, 3),
      4'b0101, TAG_W'(16'h0202));
    pulse_sparse(4,
      pixel_from_tile(4, 3, 2), pixel_from_tile(843, 2, 0),
      pixel_from_tile(2048, 1, 3), pixel_from_tile(2697, 1, 1),
      4'b1100, TAG_W'(16'h0203));
    pulse_sparse(4,
      pixel_from_tile(15, 0, 3), pixel_from_tile(844, 3, 1),
      pixel_from_tile(2200, 0, 2), pixel_from_tile(2698, 2, 0),
      4'b0011, TAG_W'(16'h0204));

    for (burst_index = 0; burst_index < 48; burst_index = burst_index + 1)
      pulse_sparse(1, pixel_from_tile(2699, 1, 1), 0, 0, 0,
        burst_index[0] ? 4'b0001 : 4'b0000,
        TAG_W'(16'h0400 + burst_index));
    if (overrun_count == 0)
      $fatal(1, "bounded sparse overload did not exercise overrun");

    // Hold both valid root lanes, then independently release each lane while
    // the other remains stalled. The monitor checks stable valid/payload.
    wait_for_both_root_lanes(1024);
    repeat (4) @(posedge clk_i);

    @(negedge clk_i);
    out_ready_i = 2'b10;
    repeat (8) @(posedge clk_i);
    @(negedge clk_i);
    if (!lane0_stall_lane1_progress_seen)
      $fatal(1, "lane 1 made no progress while lane 0 was stalled");

    out_ready_i = 2'b00;
    wait_for_both_root_lanes(1024);
    @(negedge clk_i);
    out_ready_i = 2'b01;
    repeat (8) @(posedge clk_i);
    @(negedge clk_i);
    if (!lane1_stall_lane0_progress_seen)
      $fatal(1, "lane 0 made no progress while lane 1 was stalled");

    drain_and_check(4096);
    if (generated_count != 79)
      $fatal(1, "directed trace occurrence count changed: %0d",
             generated_count);
    if ((accepted_count + overrun_count) != generated_count)
      $fatal(1, "final ingress conservation failed");
    if (accepted_count != (retired_count + reset_flushed_count))
      $fatal(1, "final accepted/root/reset conservation failed");
    if (packet_count != (retired_count - 2))
      $fatal(1,
        "packetization count mismatch packets=%0d retired=%0d",
        packet_count, retired_count);
    if ((lane_packet_count[0] == 0) || (lane_packet_count[1] == 0))
      $fatal(1, "both root lanes were not exercised");
    if ((lane_stall_cycles[0] == 0) || (lane_stall_cycles[1] == 0))
      $fatal(1, "both root lanes were not stalled");
    if ((identity_alias_count == 0) || (wire_alias_count == 0))
      $fatal(1, "alias suite did not retain its unprovable-identity verdict");
    if ((reset_flushed_count == 0) || (reset_ignored_arrivals != 1) ||
        (epoch != 3))
      $fatal(1,
        "reset accounting mismatch flushed=%0d ignored=%0d epoch=%0d",
        reset_flushed_count, reset_ignored_arrivals, epoch);
    if (!tail_padding_path_seen || (padding_monitor_cycles == 0))
      $fatal(1, "padding constants or adjacent tail path were not covered");

    $display(
      "SCALE240_FULL_FABRIC_OBSERVABLE_MULTISET_PASS EXACT_IDENTITY_UNPROVABLE SCOPE_SPARSE_NO_CYCLE_MODEL generated=%0d accepted=%0d overrun=%0d retired=%0d flushed=%0d aliases=%0d wire_aliases=%0d packets=%0d lane0=%0d lane1=%0d",
      generated_count, accepted_count, overrun_count, retired_count,
      reset_flushed_count, identity_alias_count, wire_alias_count,
      packet_count, lane_packet_count[0], lane_packet_count[1]);
    $finish;
  end
endmodule

`default_nettype wire
