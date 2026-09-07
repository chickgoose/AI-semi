`timescale 1ns/1ps
`default_nettype none

module scale240_wrapper_8x8_tb;
  localparam integer TAG_W = 12;
  localparam integer OV_DEPTH = 2;
  localparam integer TILE_ID_W = 12;
  localparam integer PACKET_WIDTH = TILE_ID_W + (4*TAG_W) + 10;
  localparam integer MAX_EVENTS = 2048;

  logic clk_i;
  logic rst_i;
  logic [63:0] arrival_i;
  logic [63:0] polarity_i;
  logic [TAG_W-1:0] occurrence_tag_i;
  logic [63:0] accepted_o;
  logic [63:0] overrun_o;
  logic idle_o;
  logic [1:0] out_valid_o;
  logic [1:0] out_ready_i;
  logic [1:0][PACKET_WIDTH-1:0] out_payload_o;

  integer accepted_event_id [0:MAX_EVENTS-1];
  logic accepted_event_polarity [0:MAX_EVENTS-1];
  bit delivered_event [0:MAX_EVENTS-1];
  integer accepted_count;
  integer retired_count;
  integer overrun_count;
  integer generated_count;
  integer packet_count;
  integer lane_retired_packets [0:1];
  integer tile_packet_count [0:3];
  logic [63:0] pixel_coverage;
  logic mixed_tag_packet_seen;

  logic [1:0] previous_output_stall;
  logic [1:0][PACKET_WIDTH-1:0] previous_output_payload;

  scale240_wrapper_8x8 #(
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

  task automatic pulse_pixels(
    input logic [63:0] pixels,
    input logic [63:0] polarities,
    input logic [TAG_W-1:0] tag
  );
    begin
      @(negedge clk_i);
      arrival_i = pixels;
      polarity_i = polarities;
      occurrence_tag_i = tag;
      @(negedge clk_i);
      arrival_i = 64'b0;
      polarity_i = 64'b0;
      occurrence_tag_i = {TAG_W{1'b0}};
    end
  endtask

  task automatic sampled_reset;
    begin
      @(negedge clk_i);
      arrival_i = 64'b0;
      polarity_i = 64'b0;
      occurrence_tag_i = {TAG_W{1'b0}};
      out_ready_i = 2'b00;
      rst_i = 1'b1;
      repeat (2) @(posedge clk_i);
      @(negedge clk_i);
      #1;
      if ((accepted_o !== 64'b0) || (overrun_o !== 64'b0) ||
          (out_valid_o !== 2'b00) || (idle_o !== 1'b1))
        $fatal(1, "synchronous reset failed to flush/hold wrapper interfaces");
      rst_i = 1'b0;
    end
  endtask

  task automatic drain_and_check(input integer watchdog_limit);
    integer watchdog;
    integer record_index;
    begin
      @(negedge clk_i);
      arrival_i = 64'b0;
      polarity_i = 64'b0;
      occurrence_tag_i = {TAG_W{1'b0}};
      out_ready_i = 2'b11;
      watchdog = 0;
      while (((retired_count != accepted_count) || (out_valid_o != 2'b00) ||
              !idle_o) &&
             (watchdog < watchdog_limit)) begin
        @(negedge clk_i);
        watchdog = watchdog + 1;
      end
      if ((retired_count != accepted_count) || (out_valid_o != 2'b00) ||
          !idle_o)
        $fatal(1, "drain timeout accepted=%0d retired=%0d valid=%b idle=%b",
               accepted_count, retired_count, out_valid_o, idle_o);
      for (record_index = 0; record_index < accepted_count;
           record_index = record_index + 1)
        if (!delivered_event[record_index])
          $fatal(1, "accepted event was not delivered record=%0d id=%0d",
                 record_index, accepted_event_id[record_index]);
    end
  endtask

  // One unordered event-set scoreboard is required because the independently
  // ready root lanes may reorder packets, including packets from one leaf.
  always @(posedge clk_i) begin : score_wrapper
    integer pixel_index;
    integer lane_index;
    integer column_index;
    integer record_index;
    integer current_id;
    integer match_index;
    integer tile_id_value;
    integer tile_x;
    integer tile_y;
    integer global_x;
    integer global_y;
    integer global_pixel;
    integer tile_slot;
    logic [3:0] columns;
    logic [3:0] polarities;
    logic [1:0] local_row;
    logic [TAG_W-1:0] tag_value;
    logic [TAG_W-1:0] first_tag;
    logic first_tag_valid;

    if (rst_i) begin
      accepted_count = 0;
      retired_count = 0;
      overrun_count = 0;
      generated_count = 0;
      packet_count = 0;
      lane_retired_packets[0] = 0;
      lane_retired_packets[1] = 0;
      for (tile_slot = 0; tile_slot < 4; tile_slot = tile_slot + 1)
        tile_packet_count[tile_slot] = 0;
      pixel_coverage = 64'b0;
      mixed_tag_packet_seen = 1'b0;
      previous_output_stall = 2'b00;
      previous_output_payload = '0;
      for (record_index = 0; record_index < MAX_EVENTS;
           record_index = record_index + 1)
        delivered_event[record_index] = 1'b0;
    end else begin
      if ((accepted_o & overrun_o) != 64'b0)
        $fatal(1, "accepted and overrun overlap");
      if ((accepted_o | overrun_o) != arrival_i)
        $fatal(1, "per-pixel outcomes do not partition arrivals");

      for (pixel_index = 0; pixel_index < 64; pixel_index = pixel_index + 1) begin
        if (arrival_i[pixel_index])
          generated_count = generated_count + 1;
        if (accepted_o[pixel_index]) begin
          if (accepted_count >= MAX_EVENTS)
            $fatal(1, "accepted-event scoreboard overflow");
          current_id = (integer'(occurrence_tag_i) * 64) + pixel_index;
          for (record_index = 0; record_index < accepted_count;
               record_index = record_index + 1)
            if (accepted_event_id[record_index] == current_id)
              $fatal(1, "test generated duplicate event identity id=%0d",
                     current_id);
          accepted_event_id[accepted_count] = current_id;
          accepted_event_polarity[accepted_count] = polarity_i[pixel_index];
          delivered_event[accepted_count] = 1'b0;
          accepted_count = accepted_count + 1;
        end
        if (overrun_o[pixel_index])
          overrun_count = overrun_count + 1;
      end

      if ((accepted_count + overrun_count) != generated_count)
        $fatal(1, "outcome accounting mismatch generated=%0d accepted=%0d overrun=%0d",
               generated_count, accepted_count, overrun_count);

      for (lane_index = 0; lane_index < 2; lane_index = lane_index + 1) begin
        if (previous_output_stall[lane_index]) begin
          if (!out_valid_o[lane_index])
            $fatal(1, "output lane %0d dropped valid while stalled", lane_index);
          if (out_payload_o[lane_index] !== previous_output_payload[lane_index])
            $fatal(1, "output lane %0d changed payload while stalled", lane_index);
        end

        if (out_valid_o[lane_index]) begin
          columns = packet_columns(out_payload_o[lane_index]);
          polarities = packet_polarity(out_payload_o[lane_index]);
          if (columns == 4'b0)
            $fatal(1, "valid output lane %0d has empty column mask", lane_index);
          if ((polarities & ~columns) != 4'b0)
            $fatal(1, "output lane %0d has polarity outside mask", lane_index);
          for (column_index = 0; column_index < 4;
               column_index = column_index + 1)
            if (!columns[column_index] &&
                (packet_tag(out_payload_o[lane_index], column_index) !=
                 {TAG_W{1'b0}}))
              $fatal(1, "output lane %0d has tag outside mask column=%0d",
                     lane_index, column_index);
        end

        if (out_valid_o[lane_index] && out_ready_i[lane_index]) begin
          columns = packet_columns(out_payload_o[lane_index]);
          polarities = packet_polarity(out_payload_o[lane_index]);
          local_row = packet_row(out_payload_o[lane_index]);
          tile_id_value = integer'(packet_tile_id(out_payload_o[lane_index]));
          case (tile_id_value)
            0: begin tile_x = 0; tile_y = 0; tile_slot = 0; end
            1: begin tile_x = 1; tile_y = 0; tile_slot = 1; end
            60: begin tile_x = 0; tile_y = 1; tile_slot = 2; end
            61: begin tile_x = 1; tile_y = 1; tile_slot = 3; end
            default: $fatal(1, "illegal prototype tile ID %0d", tile_id_value);
          endcase
          packet_count = packet_count + 1;
          lane_retired_packets[lane_index] =
            lane_retired_packets[lane_index] + 1;
          tile_packet_count[tile_slot] = tile_packet_count[tile_slot] + 1;
          first_tag = {TAG_W{1'b0}};
          first_tag_valid = 1'b0;

          for (column_index = 0; column_index < 4;
               column_index = column_index + 1) begin
            if (columns[column_index]) begin
              global_x = (tile_x * 4) + column_index;
              global_y = (tile_y * 4) + integer'(local_row);
              global_pixel = (global_y * 8) + global_x;
              if ((global_pixel < 0) || (global_pixel >= 64))
                $fatal(1, "decoded pixel is out of range: %0d", global_pixel);
              tag_value = packet_tag(out_payload_o[lane_index], column_index);
              if (!first_tag_valid) begin
                first_tag = tag_value;
                first_tag_valid = 1'b1;
              end else if (tag_value != first_tag) begin
                mixed_tag_packet_seen = 1'b1;
              end
              current_id = (integer'(tag_value) * 64) + global_pixel;
              match_index = -1;
              for (record_index = 0; record_index < accepted_count;
                   record_index = record_index + 1)
                if ((accepted_event_id[record_index] == current_id) &&
                    !delivered_event[record_index] && (match_index < 0))
                  match_index = record_index;
              if (match_index < 0)
                $fatal(1, "phantom or duplicate output id=%0d lane=%0d",
                       current_id, lane_index);
              if (polarities[column_index] !==
                  accepted_event_polarity[match_index])
                $fatal(1, "polarity mismatch id=%0d", current_id);
              delivered_event[match_index] = 1'b1;
              retired_count = retired_count + 1;
              pixel_coverage[global_pixel] = 1'b1;
            end
          end
        end
      end

      previous_output_stall = out_valid_o & ~out_ready_i;
      previous_output_payload = out_payload_o;
    end
  end

  initial begin : run_test
    integer pixel_index;
    integer burst_index;
    integer lane0_base;
    integer lane1_base;

    rst_i = 1'b1;
    arrival_i = 64'b0;
    polarity_i = 64'b0;
    occurrence_tag_i = {TAG_W{1'b0}};
    out_ready_i = 2'b00;

    repeat (3) @(posedge clk_i);
    @(negedge clk_i);
    #1;
    if ((accepted_o !== 64'b0) || (overrun_o !== 64'b0) ||
        (out_valid_o !== 2'b00) || (idle_o !== 1'b1))
      $fatal(1, "initial synchronous reset state is not empty");
    rst_i = 1'b0;

    // Exhaustive singleton sweep: every global pixel must return through its
    // exact tile/row/column with its own tag and polarity.
    out_ready_i = 2'b11;
    for (pixel_index = 0; pixel_index < 64; pixel_index = pixel_index + 1)
      pulse_pixels(64'b1 << pixel_index,
                   (pixel_index[0] ? (64'b1 << pixel_index) : 64'b0),
                   TAG_W'(pixel_index + 1));
    drain_and_check(512);
    if ((accepted_count != 64) || (retired_count != 64) ||
        (overrun_count != 0) || (pixel_coverage != {64{1'b1}}))
      $fatal(1, "64-pixel mapping sweep failed accepted=%0d retired=%0d overrun=%0d coverage=%h",
             accepted_count, retired_count, overrun_count, pixel_coverage);

    sampled_reset();

    // One dense sensor edge exercises all four leaves simultaneously. Empty
    // leaves must accept every pixel and emit exactly four row packets each.
    out_ready_i = 2'b11;
    pulse_pixels({64{1'b1}}, 64'hA5A5_5A5A_F0F0_0F0F, TAG_W'(12'h180));
    if ((accepted_count != 64) || (overrun_count != 0))
      $fatal(1, "clean dense edge was not wholly accepted");
    drain_and_check(256);
    if ((packet_count != 16) || (retired_count != 64) ||
        (pixel_coverage != {64{1'b1}}))
      $fatal(1, "dense packetization mismatch packets=%0d retired=%0d coverage=%h",
             packet_count, retired_count, pixel_coverage);
    for (pixel_index = 0; pixel_index < 4; pixel_index = pixel_index + 1)
      if (tile_packet_count[pixel_index] != 4)
        $fatal(1, "tile slot %0d emitted %0d packets instead of four",
               pixel_index, tile_packet_count[pixel_index]);

    sampled_reset();

    // Block leaf 0 behind a full root, then accept two columns of its local
    // row 0 on different sensor edges. They must later coalesce into one row
    // packet while retaining distinct per-column tags.
    out_ready_i = 2'b00;
    pulse_pixels({64{1'b1}}, 64'h0, TAG_W'(12'h190));
    repeat (6) @(posedge clk_i);
    pulse_pixels(64'h1, 64'h1, TAG_W'(12'h191));
    pulse_pixels(64'h2, 64'h0, TAG_W'(12'h192));
    drain_and_check(512);
    if (!mixed_tag_packet_seen)
      $fatal(1, "no multi-column packet preserved distinct per-column tags");

    sampled_reset();

    // Prove sampled reset cancels resident accepted work. Conservation below
    // starts in a fresh epoch after this deliberate flush.
    out_ready_i = 2'b00;
    pulse_pixels({64{1'b1}}, 64'h0123_4567_89AB_CDEF, TAG_W'(12'h200));
    repeat (4) @(posedge clk_i);
    @(negedge clk_i);
    if ((accepted_count != 64) || (out_valid_o == 2'b00))
      $fatal(1, "reset-flush setup failed accepted=%0d valid=%b",
             accepted_count, out_valid_o);
    sampled_reset();

    // Dense repeated sensor edges create simultaneous four-leaf traffic,
    // sustained root stalls, and explicit leaf overruns.
    out_ready_i = 2'b00;
    for (burst_index = 0; burst_index < 12; burst_index = burst_index + 1) begin
      @(negedge clk_i);
      arrival_i = {64{1'b1}};
      polarity_i = (burst_index[0] ?
                    64'hAAAA_AAAA_AAAA_AAAA : 64'h5555_5555_5555_5555);
      occurrence_tag_i = TAG_W'(12'h300 + burst_index);
    end
    @(negedge clk_i);
    arrival_i = 64'b0;
    polarity_i = 64'b0;
    occurrence_tag_i = {TAG_W{1'b0}};
    if (accepted_count < 64)
      $fatal(1, "fresh dense epoch failed to accept its first 64 pixels");
    if (overrun_count == 0)
      $fatal(1, "dense stalled traffic failed to exercise overrun outcomes");

    // Hold both roots stalled long enough for the scoreboard's independent
    // stable-valid/payload checks to exercise each occupied output lane.
    repeat (10) @(posedge clk_i);

    @(negedge clk_i);
    lane0_base = lane_retired_packets[0];
    lane1_base = lane_retired_packets[1];
    out_ready_i = 2'b01;
    repeat (12) @(posedge clk_i);
    @(negedge clk_i);
    if (((lane_retired_packets[0] - lane0_base) != 12) ||
        (lane_retired_packets[1] != lane1_base))
      $fatal(1, "lane0-only progress failed lane0=%0d lane1=%0d",
             lane_retired_packets[0] - lane0_base,
             lane_retired_packets[1] - lane1_base);

    lane0_base = lane_retired_packets[0];
    lane1_base = lane_retired_packets[1];
    out_ready_i = 2'b10;
    repeat (12) @(posedge clk_i);
    @(negedge clk_i);
    if (((lane_retired_packets[1] - lane1_base) != 12) ||
        (lane_retired_packets[0] != lane0_base))
      $fatal(1, "lane1-only progress failed lane0=%0d lane1=%0d",
             lane_retired_packets[0] - lane0_base,
             lane_retired_packets[1] - lane1_base);

    // Deterministic independent-ready pattern, followed by complete drain.
    repeat (32) begin
      @(negedge clk_i);
      out_ready_i = out_ready_i + 2'b01;
    end
    drain_and_check(2048);
    if (accepted_count == 0 || overrun_count == 0)
      $fatal(1, "stress epoch missed accepted or overrun outcomes");
    if ((accepted_count + overrun_count) != generated_count)
      $fatal(1, "final ingress accounting mismatch");
    if (retired_count != accepted_count)
      $fatal(1, "final conservation mismatch accepted=%0d retired=%0d",
             accepted_count, retired_count);
    if (pixel_coverage != {64{1'b1}})
      $fatal(1, "stress epoch did not retire all pixel mappings: %h",
             pixel_coverage);

    $display("SCALE240_WRAPPER_8X8_PASS generated=%0d accepted=%0d overrun=%0d retired=%0d packets=%0d",
             generated_count, accepted_count, overrun_count, retired_count,
             packet_count);
    $finish;
  end
endmodule

`default_nettype wire
