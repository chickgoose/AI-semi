`timescale 1ns/1ps

`ifndef DUT_MODULE
`define DUT_MODULE wm_octa_mapper
`endif

module wm_mapper_protocol_tb;
  parameter integer CELL_COUNT = 16;
  localparam integer QDEPTH = 64;

  reg clk = 1'b0;
  reg rst_n = 1'b0;
  reg in_valid = 1'b0;
  wire in_ready;
  reg signed [23:0] in_x = 24'sd0;
  reg signed [23:0] in_y = 24'sd0;
  reg signed [23:0] in_z = 24'sd0;
  wire out_valid;
  reg out_ready = 1'b0;
  wire [31:0] out_addr;
  wire out_error;

  reg expected_error [0:QDEPTH-1];
  integer q_head = 0;
  integer q_tail = 0;
  integer q_count = 0;
  integer epoch_accepted = 0;
  integer epoch_retired = 0;
  reg was_stalled = 1'b0;
  reg [31:0] stalled_addr = 32'd0;
  reg stalled_error = 1'b0;

  `DUT_MODULE #(
    .WIDTH_LOG2(2),
    .HEIGHT_LOG2(2)
  ) dut (
    .clk(clk), .rst_n(rst_n),
    .in_valid(in_valid), .in_ready(in_ready),
    .in_x(in_x), .in_y(in_y), .in_z(in_z),
    .out_valid(out_valid), .out_ready(out_ready),
    .out_addr(out_addr), .out_error(out_error)
  );

  always #5 clk = ~clk;

  always @(posedge clk) begin
    if (!rst_n) begin
      q_head <= 0;
      q_tail <= 0;
      q_count <= 0;
      epoch_accepted <= 0;
      epoch_retired <= 0;
      was_stalled <= 1'b0;
    end else begin
      if (was_stalled) begin
        if (!out_valid) $fatal(1, "out_valid dropped under backpressure");
        if (out_addr !== stalled_addr || out_error !== stalled_error)
          $fatal(1, "output payload changed under backpressure");
      end
      was_stalled <= out_valid && !out_ready;
      if (out_valid && !out_ready) begin
        stalled_addr <= out_addr;
        stalled_error <= out_error;
      end

      case ({in_valid && in_ready, out_valid && out_ready})
        2'b10: q_count <= q_count + 1;
        2'b01: q_count <= q_count - 1;
        default: q_count <= q_count;
      endcase

      if (in_valid && in_ready) begin
        if (q_count >= QDEPTH) $fatal(1, "scoreboard overflow");
        expected_error[q_tail] <= (in_x == 0 && in_y == 0 && in_z == 0);
        q_tail <= (q_tail + 1) % QDEPTH;
        epoch_accepted <= epoch_accepted + 1;
      end

      if (out_valid && out_ready) begin
        if (q_count <= 0) $fatal(1, "output without accepted input");
        if (out_error !== expected_error[q_head])
          $fatal(1, "out_error mismatch expected=%0d actual=%0d", expected_error[q_head], out_error);
        if (!out_error && out_addr >= CELL_COUNT)
          $fatal(1, "legal input produced out-of-range address %0d >= %0d", out_addr, CELL_COUNT);
        q_head <= (q_head + 1) % QDEPTH;
        epoch_retired <= epoch_retired + 1;
      end
    end
  end

  task automatic offer;
    input signed [23:0] x;
    input signed [23:0] y;
    input signed [23:0] z;
    begin
      @(negedge clk);
      in_x = x;
      in_y = y;
      in_z = z;
      in_valid = 1'b1;
      while (!in_ready) @(negedge clk);
      @(negedge clk);
      in_valid = 1'b0;
    end
  endtask

  task automatic drain;
    integer timeout;
    begin
      timeout = 0;
      while (q_count != 0 || out_valid) begin
        @(negedge clk);
        timeout = timeout + 1;
        if (timeout > 200) $fatal(1, "drain timeout count=%0d", q_count);
      end
      if (epoch_accepted != epoch_retired)
        $fatal(1, "conservation mismatch accepted=%0d retired=%0d", epoch_accepted, epoch_retired);
    end
  endtask

  initial begin
    repeat (3) @(negedge clk);
    rst_n = 1'b1;
    out_ready = 1'b1;

    offer(24'sd1, 24'sd0, 24'sd0);
    offer(-24'sd1, 24'sd0, 24'sd0);
    offer(24'sd0, 24'sd1, 24'sd0);
    offer(24'sd0, -24'sd1, 24'sd0);
    offer(24'sd0, 24'sd0, 24'sd1);
    offer(24'sd0, 24'sd0, -24'sd1);
    offer(24'sh7fffff, 24'sh7fffff, 24'sh7fffff);
    offer(24'sh800000, 24'sh7fffff, 24'sd1);
    offer(24'sh800000, 24'sh800000, 24'sh800000);
    offer(24'sd0, 24'sd0, 24'sd0);
    drain();

    // Force a held result and check stable payload for several cycles.
    out_ready = 1'b0;
    offer(24'sd7, -24'sd5, 24'sd3);
    while (!out_valid) @(negedge clk);
    repeat (5) @(negedge clk);
    out_ready = 1'b1;
    drain();

    // Reset must flush a valid result that has not retired.
    out_ready = 1'b0;
    offer(-24'sd7, 24'sd5, -24'sd3);
    while (!out_valid) @(negedge clk);
    rst_n = 1'b0;
    @(negedge clk);
    if (out_valid !== 1'b0) $fatal(1, "out_valid not cleared by synchronous reset");
    rst_n = 1'b1;
    out_ready = 1'b1;
    offer(24'sd13, 24'sd11, -24'sd17);
    offer(24'sd0, 24'sd0, 24'sd0);
    drain();

    $display("PASS %m accepted=%0d retired=%0d", epoch_accepted, epoch_retired);
    $finish;
  end
endmodule
