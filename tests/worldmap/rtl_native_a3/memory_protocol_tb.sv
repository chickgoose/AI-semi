`timescale 1ns/1ps

module memory_protocol_tb;
  localparam integer ADDRESS_BITS = 3;
  localparam integer COUNT_BITS = 2;
  localparam integer DEPTH = 1 << ADDRESS_BITS;

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  logic in_valid = 1'b0;
  logic in_ready;
  logic [31:0] in_addr = 32'd0;
  logic in_polarity = 1'b0;
  logic in_error = 1'b0;
  logic result_valid;
  logic result_ready = 1'b1;
  logic result_error;
  logic [ADDRESS_BITS-1:0] probe_addr = '0;
  logic [COUNT_BITS-1:0] probe_on;
  logic [COUNT_BITS-1:0] probe_off;
  logic initialized;

  integer accepted = 0;
  integer retired = 0;
  integer tests_run = 0;

  always #5 clk = ~clk;

  wm_world_count_memory #(
    .ADDRESS_BITS(ADDRESS_BITS),
    .COUNT_BITS(COUNT_BITS)
  ) dut (
    .clk(clk), .rst_n(rst_n),
    .in_valid(in_valid), .in_ready(in_ready),
    .in_addr(in_addr), .in_polarity(in_polarity), .in_error(in_error),
    .result_valid(result_valid), .result_ready(result_ready),
    .result_error(result_error),
    .probe_addr(probe_addr), .probe_on(probe_on), .probe_off(probe_off),
    .initialized(initialized)
  );

  always @(posedge clk) begin
    if (rst_n) begin
      if (in_valid && in_ready)
        accepted = accepted + 1;
      if (result_valid && result_ready)
        retired = retired + 1;
    end
  end

  task automatic probe_expect(
    input integer address,
    input integer expected_on,
    input integer expected_off
  );
    begin
      @(negedge clk);
      probe_addr = address[ADDRESS_BITS-1:0];
      @(posedge clk); #1;
      if ((probe_on !== expected_on[COUNT_BITS-1:0]) ||
          (probe_off !== expected_off[COUNT_BITS-1:0]))
        $fatal(1, "probe addr=%0d on=%0d/%0d off=%0d/%0d",
               address, probe_on, expected_on, probe_off, expected_off);
    end
  endtask

  task automatic submit_expect(
    input logic [31:0] address,
    input bit polarity,
    input bit source_error,
    input bit expected_error,
    input integer stall_cycles,
    input bit challenge_stalled_input
  );
    logic held_error;
    integer latency;
    begin
      while (!in_ready) @(negedge clk);
      @(negedge clk);
      in_addr = address;
      in_polarity = polarity;
      in_error = source_error;
      result_ready = (stall_cycles == 0);
      in_valid = 1'b1;
      @(posedge clk); #1;
      if (in_ready)
        $fatal(1, "memory remained ready after accepting an input");
      @(negedge clk);
      in_valid = 1'b0;

      latency = 0;
      while (!result_valid) begin
        @(posedge clk); #1;
        latency = latency + 1;
        if (latency > 2)
          $fatal(1, "memory result timeout addr=%0d", address);
      end
      if (latency != ((source_error || (address >= DEPTH)) ? 0 : 1))
        $fatal(1, "memory latency addr=%0d got=%0d", address, latency);
      if (result_error !== expected_error)
        $fatal(1, "memory result_error addr=%0d got=%0b expected=%0b",
               address, result_error, expected_error);

      held_error = result_error;
      if (stall_cycles != 0) begin
        if (challenge_stalled_input) begin
          @(negedge clk);
          in_addr = 32'd4;
          in_polarity = 1'b1;
          in_error = 1'b0;
          in_valid = 1'b1;
        end
        repeat (stall_cycles) begin
          @(posedge clk); #1;
          if (!result_valid || (result_error !== held_error) || in_ready)
            $fatal(1, "stalled result changed or accepted overwrite");
        end
        @(negedge clk);
        in_valid = 1'b0;
        result_ready = 1'b1;
      end

      @(posedge clk); #1;
      if (result_valid)
        $fatal(1, "memory result did not retire exactly once");
      tests_run = tests_run + 1;
    end
  endtask

  task automatic scrub_and_check_all_zero;
    integer index;
    integer scrub_cycles;
    begin
      @(negedge clk);
      rst_n = 1'b0;
      @(posedge clk); #1;
      if (result_valid || initialized)
        $fatal(1, "reset did not enter scrub with result clear");
      @(negedge clk);
      rst_n = 1'b1;
      scrub_cycles = 0;
      while (!initialized) begin
        @(posedge clk); #1;
        scrub_cycles = scrub_cycles + 1;
        if (!initialized && in_ready)
          $fatal(1, "input ready asserted during scrub");
        if (scrub_cycles > DEPTH)
          $fatal(1, "scrub exceeded depth");
      end
      if (scrub_cycles != DEPTH)
        $fatal(1, "scrub cycles got=%0d expected=%0d", scrub_cycles, DEPTH);
      for (index = 0; index < DEPTH; index = index + 1)
        probe_expect(index, 0, 0);
    end
  endtask

  initial begin
    // Initial synchronous reset followed by one-address-per-cycle scrub.
    repeat (2) @(posedge clk);
    scrub_and_check_all_zero();

    // Same address: ON and OFF counters are independent and saturate at 3.
    submit_expect(32'd3, 1'b1, 1'b0, 1'b0, 0, 1'b0);
    submit_expect(32'd3, 1'b1, 1'b0, 1'b0, 0, 1'b0);
    submit_expect(32'd3, 1'b1, 1'b0, 1'b0, 3, 1'b1);
    probe_expect(3, 3, 0);
    probe_expect(4, 0, 0); // challenged while stalled, never accepted
    submit_expect(32'd3, 1'b1, 1'b0, 1'b1, 0, 1'b0);
    probe_expect(3, 3, 0); // overflow reported; no wrap

    submit_expect(32'd3, 1'b0, 1'b0, 1'b0, 0, 1'b0);
    submit_expect(32'd3, 1'b0, 1'b0, 1'b0, 0, 1'b0);
    submit_expect(32'd3, 1'b0, 1'b0, 1'b0, 0, 1'b0);
    submit_expect(32'd3, 1'b0, 1'b0, 1'b1, 2, 1'b0);
    probe_expect(3, 3, 3); // independent OFF overflow also did not wrap

    // Invalid address and upstream error each retire one error and write nothing.
    submit_expect(32'd8, 1'b1, 1'b0, 1'b1, 0, 1'b0);
    submit_expect(32'hffff_ffff, 1'b0, 1'b0, 1'b1, 1, 1'b0);
    submit_expect(32'd2, 1'b1, 1'b1, 1'b1, 0, 1'b0);
    probe_expect(2, 0, 0);
    probe_expect(3, 3, 3);

    // A second reset must scrub previously written state, not only clear ports.
    scrub_and_check_all_zero();

    if (accepted != retired)
      $fatal(1, "memory conservation accepted=%0d retired=%0d",
             accepted, retired);
    $display("PASS_WORLDMAP_MEMORY_PROTOCOL_A3 tests=%0d accepted=%0d retired=%0d scrub_cycles=%0d count_max=%0d",
             tests_run, accepted, retired, DEPTH, (1<<COUNT_BITS)-1);
    $finish;
  end

endmodule
