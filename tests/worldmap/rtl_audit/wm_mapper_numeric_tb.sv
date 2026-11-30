`timescale 1ns/1ps

`ifndef DUT_MODULE
`define DUT_MODULE wm_octa_mapper
`endif

module wm_mapper_numeric_tb;
  parameter integer CELL_COUNT = 16;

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
  integer accepted = 0;
  integer retired = 0;

  `DUT_MODULE #(.WIDTH_LOG2(2), .HEIGHT_LOG2(2)) dut (
    .clk(clk), .rst_n(rst_n),
    .in_valid(in_valid), .in_ready(in_ready),
    .in_x(in_x), .in_y(in_y), .in_z(in_z),
    .out_valid(out_valid), .out_ready(out_ready),
    .out_addr(out_addr), .out_error(out_error)
  );

  always #5 clk = ~clk;
  always @(posedge clk) begin
    if (!rst_n) begin
      accepted <= 0;
      retired <= 0;
    end else begin
      if (in_valid && in_ready) accepted <= accepted + 1;
      if (out_valid && out_ready) retired <= retired + 1;
    end
  end

  task automatic check_one;
    input integer seq_no;
    input signed [31:0] x;
    input signed [31:0] y;
    input signed [31:0] z;
    input [31:0] expected_addr;
    input expected_error;
    integer timeout;
    integer stall_cycles;
    reg [31:0] held_addr;
    reg held_error;
    begin
      @(negedge clk);
      in_x = x[23:0]; in_y = y[23:0]; in_z = z[23:0]; in_valid = 1'b1;
      timeout = 0;
      while (!in_ready) begin
        @(negedge clk);
        timeout = timeout + 1;
        if (timeout > 200) $fatal(1, "input timeout sequence=%0d", seq_no);
      end
      @(negedge clk);
      in_valid = 1'b0;

      timeout = 0;
      while (!out_valid) begin
        @(negedge clk);
        timeout = timeout + 1;
        if (timeout > 200) $fatal(1, "output timeout sequence=%0d", seq_no);
      end
      held_addr = out_addr;
      held_error = out_error;
      stall_cycles = seq_no % 4;
      repeat (stall_cycles) begin
        @(negedge clk);
        if (!out_valid || out_addr !== held_addr || out_error !== held_error)
          $fatal(1, "unstable stalled output sequence=%0d", seq_no);
      end
      if (out_error !== expected_error)
        $fatal(1, "error mismatch sequence=%0d expected=%0d actual=%0d", seq_no, expected_error, out_error);
      if (!expected_error && out_addr !== expected_addr)
        $fatal(1, "address mismatch sequence=%0d expected=%0d actual=%0d ray=(%0d,%0d,%0d)",
               seq_no, expected_addr, out_addr, x, y, z);
      if (!out_error && out_addr >= CELL_COUNT)
        $fatal(1, "out-of-range address sequence=%0d", seq_no);
      out_ready = 1'b1;
      @(negedge clk);
      out_ready = 1'b0;
    end
  endtask

  integer fd;
  integer scan;
  integer seq_no = 0;
  integer x_value, y_value, z_value;
  integer address_value, error_value;
  reg [1023:0] vector_path;

  initial begin
    if (!$value$plusargs("VECTORS=%s", vector_path))
      $fatal(1, "missing +VECTORS=<path>");
    fd = $fopen(vector_path, "r");
    if (fd == 0) $fatal(1, "cannot open vector file");
    repeat (3) @(negedge clk);
    rst_n = 1'b1;
    while (!$feof(fd)) begin
      scan = $fscanf(fd, "%d %d %d %d %d\n", x_value, y_value, z_value, address_value, error_value);
      if (scan == 5) begin
        check_one(seq_no, x_value, y_value, z_value, address_value[31:0], error_value[0]);
        seq_no = seq_no + 1;
      end else if (!$feof(fd)) begin
        $fatal(1, "malformed vector at sequence=%0d fields=%0d", seq_no, scan);
      end
    end
    $fclose(fd);
    repeat (2) @(negedge clk);
    if (accepted != seq_no || retired != seq_no)
      $fatal(1, "conservation accepted=%0d retired=%0d expected=%0d", accepted, retired, seq_no);
    $display("PASS numeric vectors=%0d", seq_no);
    $finish;
  end
endmodule
