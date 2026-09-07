`timescale 1ns/1ps

module scale240_merge2_tb;
  localparam int INPUT_COUNT = 8;
  localparam int PAYLOAD_WIDTH = 32;
  localparam int PACKETS_PER_INPUT = 40;
  localparam int ID_STRIDE = 64;
  localparam int MAX_ID = INPUT_COUNT * ID_STRIDE;

  logic clk_i;
  logic rst_i;
  logic [INPUT_COUNT-1:0] in_valid_i;
  logic [INPUT_COUNT-1:0] in_ready_o;
  logic [INPUT_COUNT-1:0][PAYLOAD_WIDTH-1:0] in_payload_i;
  logic [1:0] out_valid_o;
  logic [1:0] out_ready_i;
  logic [1:0][PAYLOAD_WIDTH-1:0] out_payload_o;

  logic [INPUT_COUNT-1:0] accepted_pulse;
  logic [INPUT_COUNT-1:0] previous_input_stall;
  logic [INPUT_COUNT-1:0][PAYLOAD_WIDTH-1:0] previous_input_payload;
  logic [1:0] previous_output_stall;
  logic [1:0][PAYLOAD_WIDTH-1:0] previous_output_payload;

  integer remaining [0:INPUT_COUNT-1];
  integer next_sequence [0:INPUT_COUNT-1];
  integer service_count [0:INPUT_COUNT-1];
  bit accepted_seen [0:MAX_ID];
  bit delivered_seen [0:MAX_ID];
  integer accepted_count;
  integer delivered_count;
  integer lane_delivery_count [0:1];
  integer fairness_cycle;
  logic fairness_enable;
  logic [31:0] ready_lfsr;
  logic random_ready_check;
  logic [3:0] ready_state_seen;

  // Elaboration smoke instances exercise legal parameter corners in the same
  // RTL compile as the behavioral N=8 instance.
  scale240_merge2 #(.INPUT_COUNT(1), .PAYLOAD_WIDTH(1)) smoke_n1 (
    .clk_i(clk_i), .rst_i(rst_i), .in_valid_i('0), .in_ready_o(),
    .in_payload_i('0), .out_valid_o(), .out_ready_i('0), .out_payload_o()
  );
  scale240_merge2 #(.INPUT_COUNT(3), .PAYLOAD_WIDTH(7)) smoke_n3 (
    .clk_i(clk_i), .rst_i(rst_i), .in_valid_i('0), .in_ready_o(),
    .in_payload_i('0), .out_valid_o(), .out_ready_i('0), .out_payload_o()
  );
  scale240_merge2 #(.INPUT_COUNT(5), .PAYLOAD_WIDTH(13)) smoke_n5 (
    .clk_i(clk_i), .rst_i(rst_i), .in_valid_i('0), .in_ready_o(),
    .in_payload_i('0), .out_valid_o(), .out_ready_i('0), .out_payload_o()
  );
  scale240_merge2 #(.INPUT_COUNT(12), .PAYLOAD_WIDTH(22)) smoke_n12 (
    .clk_i(clk_i), .rst_i(rst_i), .in_valid_i('0), .in_ready_o(),
    .in_payload_i('0), .out_valid_o(), .out_ready_i('0), .out_payload_o()
  );

  scale240_merge2 #(
    .INPUT_COUNT(INPUT_COUNT),
    .PAYLOAD_WIDTH(PAYLOAD_WIDTH)
  ) dut (
    .clk_i(clk_i),
    .rst_i(rst_i),
    .in_valid_i(in_valid_i),
    .in_ready_o(in_ready_o),
    .in_payload_i(in_payload_i),
    .out_valid_o(out_valid_o),
    .out_ready_i(out_ready_i),
    .out_payload_o(out_payload_o)
  );

  always #5 clk_i = ~clk_i;

  function automatic logic [PAYLOAD_WIDTH-1:0] packet_id(
    input integer source,
    input integer sequence_index
  );
    packet_id = PAYLOAD_WIDTH'(source * ID_STRIDE + sequence_index + 1);
  endfunction

  // Sticky producers: payload and valid change only after a handshake.
  always @(negedge clk_i) begin
    if (rst_i) begin
      in_valid_i = '0;
      in_payload_i = '0;
      for (int source = 0; source < INPUT_COUNT; source = source + 1) begin
        remaining[source] = 0;
        next_sequence[source] = 0;
      end
    end else begin
      for (int source = 0; source < INPUT_COUNT; source = source + 1) begin
        if (accepted_pulse[source]) begin
          if (remaining[source] <= 0)
            $fatal(1, "source %0d handshake without remaining packet", source);
          remaining[source] = remaining[source] - 1;
          next_sequence[source] = next_sequence[source] + 1;
          if (remaining[source] == 0) begin
            in_valid_i[source] = 1'b0;
            in_payload_i[source] = '0;
          end else begin
            in_valid_i[source] = 1'b1;
            in_payload_i[source] = packet_id(source, next_sequence[source]);
          end
        end
      end
    end
  end

  // Score accepted and retired opaque IDs as sets. Independent output stalls
  // are allowed to reorder packets across lanes.
  always @(posedge clk_i) begin
    integer id;
    logic [INPUT_COUNT-1:0] expected_ready;
    if (rst_i) begin
      accepted_pulse = '0;
      accepted_count = 0;
      delivered_count = 0;
      lane_delivery_count[0] = 0;
      lane_delivery_count[1] = 0;
      fairness_cycle = 0;
      ready_state_seen = '0;
      previous_input_stall = '0;
      previous_input_payload = '0;
      previous_output_stall = '0;
      previous_output_payload = '0;
      for (int source = 0; source < INPUT_COUNT; source = source + 1)
        service_count[source] = 0;
      for (int item = 0; item <= MAX_ID; item = item + 1) begin
        accepted_seen[item] = 1'b0;
        delivered_seen[item] = 1'b0;
      end
    end else begin
      accepted_pulse = '0;

      for (int source = 0; source < INPUT_COUNT; source = source + 1) begin
        if (previous_input_stall[source]) begin
          if (!in_valid_i[source])
            $fatal(1, "input %0d dropped valid while stalled", source);
          if (in_payload_i[source] !== previous_input_payload[source])
            $fatal(1, "input %0d changed payload while stalled", source);
        end
        if (in_valid_i[source] && in_ready_o[source]) begin
          id = integer'(in_payload_i[source]);
          if ((id < 1) || (id > MAX_ID))
            $fatal(1, "input packet ID out of range: %0d", id);
          if (accepted_seen[id])
            $fatal(1, "input packet accepted twice: %0d", id);
          accepted_seen[id] = 1'b1;
          accepted_count = accepted_count + 1;
          accepted_pulse[source] = 1'b1;
          service_count[source] = service_count[source] + 1;
        end
      end

      if ($countones(accepted_pulse) > 2)
        $fatal(1, "more than two input handshakes in a cycle");

      for (int lane = 0; lane < 2; lane = lane + 1) begin
        if (previous_output_stall[lane]) begin
          if (!out_valid_o[lane])
            $fatal(1, "output lane %0d dropped valid while stalled", lane);
          if (out_payload_o[lane] !== previous_output_payload[lane])
            $fatal(1, "output lane %0d changed payload while stalled", lane);
        end
        if (out_valid_o[lane] && out_ready_i[lane]) begin
          id = integer'(out_payload_o[lane]);
          if ((id < 1) || (id > MAX_ID))
            $fatal(1, "output packet ID out of range: %0d", id);
          if (!accepted_seen[id])
            $fatal(1, "packet retired before acceptance: %0d", id);
          if (delivered_seen[id])
            $fatal(1, "packet retired twice: %0d", id);
          delivered_seen[id] = 1'b1;
          delivered_count = delivered_count + 1;
          lane_delivery_count[lane] = lane_delivery_count[lane] + 1;
        end
      end

      if (fairness_enable) begin
        expected_ready = 8'h03 << (2 * (fairness_cycle % 4));
        if (in_ready_o !== expected_ready)
          $fatal(1, "RR order mismatch cycle=%0d expected=%h actual=%h",
                 fairness_cycle, expected_ready, in_ready_o);
        fairness_cycle = fairness_cycle + 1;
      end
      if (random_ready_check)
        ready_state_seen[out_ready_i] = 1'b1;

      previous_input_stall = in_valid_i & ~in_ready_o;
      previous_input_payload = in_payload_i;
      previous_output_stall = out_valid_o & ~out_ready_i;
      previous_output_payload = out_payload_o;
    end
  end

  initial begin
    integer watchdog;
    integer min_service;
    integer max_service;
    integer phase_accepted_base;
    integer phase_lane0_base;
    integer phase_lane1_base;
    integer phase_service_base [0:INPUT_COUNT-1];
    integer phase_service_total;
    integer phase_service_delta;

    clk_i = 1'b0;
    rst_i = 1'b1;
    out_ready_i = 2'b00;
    fairness_enable = 1'b0;
    random_ready_check = 1'b0;
    ready_lfsr = 32'h4a17c0de;

    repeat (3) @(posedge clk_i);
    @(negedge clk_i);
    #1;
    if ((in_ready_o !== '0) || (out_valid_o !== '0))
      $fatal(1, "synchronous active-high reset did not flush/hold interfaces");
    rst_i = 1'b0;

    // Sparse circular scan: from reset cursor 0, lane order selects 0 and 3,
    // then skips to the remaining input 6 on the following edge.
    #1;
    for (int source = 0; source < INPUT_COUNT; source = source + 1) begin
      remaining[source] = 0;
      next_sequence[source] = 50;
      in_valid_i[source] = 1'b0;
      in_payload_i[source] = '0;
    end
    for (int source = 0; source < INPUT_COUNT; source = source + 3) begin
      remaining[source] = 1;
      in_valid_i[source] = 1'b1;
      in_payload_i[source] = packet_id(source, 50);
    end
    out_ready_i = 2'b11;
    #1;
    if (in_ready_o !== 8'h09)
      $fatal(1, "sparse first selection expected 0,3 actual=%h", in_ready_o);
    @(posedge clk_i);
    @(negedge clk_i);
    #1;
    if (in_ready_o !== 8'h40)
      $fatal(1, "sparse wrapped selection expected 6 actual=%h", in_ready_o);
    @(posedge clk_i);
    @(negedge clk_i);
    #1;
    watchdog = 0;
    while ((|out_valid_o) && (watchdog < 8)) begin
      @(posedge clk_i);
      watchdog = watchdog + 1;
    end
    if (|out_valid_o)
      $fatal(1, "sparse phase drain timeout");

    // Assert synchronous active-high reset only after drain so the main
    // fairness phase starts at cursor zero without canceling accepted work.
    @(negedge clk_i);
    rst_i = 1'b1;
    repeat (2) @(posedge clk_i);
    @(negedge clk_i);
    rst_i = 1'b0;

    // Launch a long sticky stream from all eight leaf packet lanes.
    #1;
    for (int source = 0; source < INPUT_COUNT; source = source + 1) begin
      remaining[source] = PACKETS_PER_INPUT;
      next_sequence[source] = 0;
      in_valid_i[source] = 1'b1;
      in_payload_i[source] = packet_id(source, 0);
    end
    out_ready_i = 2'b11;
    fairness_enable = 1'b1;

    // With both lanes flowing, reset pointer zero produces 01,23,45,67.
    repeat (16) @(posedge clk_i);
    @(negedge clk_i);
    #1 fairness_enable = 1'b0;
    min_service = service_count[0];
    max_service = service_count[0];
    for (int source = 1; source < INPUT_COUNT; source = source + 1) begin
      if (service_count[source] < min_service)
        min_service = service_count[source];
      if (service_count[source] > max_service)
        max_service = service_count[source];
    end
    if ((min_service != 4) || (max_service != 4))
      $fatal(1, "saturated fairness mismatch min=%0d max=%0d",
             min_service, max_service);

    // Fill both depth-two FIFOs, then verify a prolonged full stall.
    out_ready_i = 2'b00;
    repeat (10) @(posedge clk_i);

    // Lane 0 remains frozen while lane 1 drains and refills independently.
    @(negedge clk_i);
    #1;
    phase_accepted_base = accepted_count;
    phase_lane0_base = lane_delivery_count[0];
    phase_lane1_base = lane_delivery_count[1];
    for (int source = 0; source < INPUT_COUNT; source = source + 1)
      phase_service_base[source] = service_count[source];
    out_ready_i = 2'b10;
    repeat (18) @(posedge clk_i);
    @(negedge clk_i);
    #1;
    if ((lane_delivery_count[0] - phase_lane0_base) != 0)
      $fatal(1, "stalled lane 0 retired a packet");
    if ((lane_delivery_count[1] - phase_lane1_base) != 18)
      $fatal(1, "ready lane 1 failed independent progress");
    if ((accepted_count - phase_accepted_base) != 17)
      $fatal(1, "single-ready recovery/admission count mismatch");
    min_service = PACKETS_PER_INPUT;
    max_service = 0;
    phase_service_total = 0;
    for (int source = 0; source < INPUT_COUNT; source = source + 1) begin
      phase_service_delta = service_count[source] - phase_service_base[source];
      phase_service_total = phase_service_total + phase_service_delta;
      if (phase_service_delta < min_service)
        min_service = phase_service_delta;
      if (phase_service_delta > max_service)
        max_service = phase_service_delta;
    end
    if ((phase_service_total != 17) || ((max_service - min_service) > 1))
      $fatal(1, "single-lane RR fairness mismatch total=%0d min=%0d max=%0d",
             phase_service_total, min_service, max_service);

    // Refill lane 1 to full while both sinks stall, then swap the independently
    // stalled lane so both directions start from the same full-FIFO state.
    out_ready_i = 2'b00;
    @(posedge clk_i);
    @(negedge clk_i);
    #1;
    phase_accepted_base = accepted_count;
    phase_lane0_base = lane_delivery_count[0];
    phase_lane1_base = lane_delivery_count[1];
    for (int source = 0; source < INPUT_COUNT; source = source + 1)
      phase_service_base[source] = service_count[source];
    out_ready_i = 2'b01;
    repeat (18) @(posedge clk_i);
    @(negedge clk_i);
    #1;
    if ((lane_delivery_count[0] - phase_lane0_base) != 18)
      $fatal(1, "ready lane 0 failed independent progress");
    if ((lane_delivery_count[1] - phase_lane1_base) != 0)
      $fatal(1, "stalled lane 1 retired a packet");
    if ((accepted_count - phase_accepted_base) != 17)
      $fatal(1, "swapped single-ready recovery/admission count mismatch");
    min_service = PACKETS_PER_INPUT;
    max_service = 0;
    phase_service_total = 0;
    for (int source = 0; source < INPUT_COUNT; source = source + 1) begin
      phase_service_delta = service_count[source] - phase_service_base[source];
      phase_service_total = phase_service_total + phase_service_delta;
      if (phase_service_delta < min_service)
        min_service = phase_service_delta;
      if (phase_service_delta > max_service)
        max_service = phase_service_delta;
    end
    if ((phase_service_total != 17) || ((max_service - min_service) > 1))
      $fatal(1, "swapped single-lane RR mismatch total=%0d min=%0d max=%0d",
             phase_service_total, min_service, max_service);

    // Random independent output pressure, including 00/01/10/11 states.
    random_ready_check = 1'b1;
    repeat (160) begin
      @(negedge clk_i);
      ready_lfsr = {ready_lfsr[30:0],
                    ready_lfsr[31] ^ ready_lfsr[21] ^
                    ready_lfsr[1] ^ ready_lfsr[0]};
      #1 out_ready_i = ready_lfsr[1:0];
      @(posedge clk_i);
    end

    // Admit every remaining producer packet, then drain all FIFO state.
    @(negedge clk_i);
    #1;
    random_ready_check = 1'b0;
    if (ready_state_seen != 4'hf)
      $fatal(1, "random ready coverage incomplete: %h", ready_state_seen);
    out_ready_i = 2'b11;
    watchdog = 0;
    while ((|in_valid_i) && (watchdog < 2000)) begin
      @(posedge clk_i);
      watchdog = watchdog + 1;
    end
    if (|in_valid_i)
      $fatal(1, "input drain timeout");

    watchdog = 0;
    while ((|out_valid_o) && (watchdog < 32)) begin
      @(posedge clk_i);
      watchdog = watchdog + 1;
    end
    if (|out_valid_o)
      $fatal(1, "output drain timeout");

    if (accepted_count != INPUT_COUNT * PACKETS_PER_INPUT)
      $fatal(1, "accepted count mismatch expected=%0d actual=%0d",
             INPUT_COUNT * PACKETS_PER_INPUT, accepted_count);
    if (delivered_count != accepted_count)
      $fatal(1, "conservation mismatch accepted=%0d delivered=%0d",
             accepted_count, delivered_count);
    for (int id = 1; id <= MAX_ID; id = id + 1)
      if (accepted_seen[id] != delivered_seen[id])
        $fatal(1, "accepted/delivered set mismatch ID=%0d", id);

    $display("SCALE240_MERGE2_PASS accepted=%0d delivered=%0d",
             accepted_count, delivered_count);
    $finish;
  end
endmodule
