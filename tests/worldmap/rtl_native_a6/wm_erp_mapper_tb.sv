`timescale 1ns/1ps

`ifndef WM_WIDTH_LOG2
  `define WM_WIDTH_LOG2 9
`endif
`ifndef WM_HEIGHT_LOG2
  `define WM_HEIGHT_LOG2 8
`endif

module wm_erp_mapper_tb;
  localparam integer WIDTH_LOG2  = `WM_WIDTH_LOG2;
  localparam integer HEIGHT_LOG2 = `WM_HEIGHT_LOG2;
  localparam integer MAX_VECTORS = 6000;
  localparam integer NORMAL_LATENCY = WIDTH_LOG2 + HEIGHT_LOG2;

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  logic in_valid = 1'b0;
  logic in_ready;
  logic signed [23:0] in_x = 24'sd0;
  logic signed [23:0] in_y = 24'sd0;
  logic signed [23:0] in_z = 24'sd0;
  logic out_valid;
  logic out_ready = 1'b0;
  logic [31:0] out_addr;
  logic out_error;
  logic [104:0] vectors [0:MAX_VECTORS-1];
  integer vector_count;
  integer failures = 0;
  string vector_path;

  wm_erp_mapper #(
    .WIDTH_LOG2(WIDTH_LOG2),
    .HEIGHT_LOG2(HEIGHT_LOG2)
  ) dut (
    .clk(clk), .rst_n(rst_n),
    .in_valid(in_valid), .in_ready(in_ready),
    .in_x(in_x), .in_y(in_y), .in_z(in_z),
    .out_valid(out_valid), .out_ready(out_ready),
    .out_addr(out_addr), .out_error(out_error)
  );

  always #5 clk = ~clk;

  task automatic apply_reset;
    begin
      @(negedge clk);
      rst_n = 1'b0;
      in_valid = 1'b0;
      out_ready = 1'b0;
      repeat (2) @(posedge clk);
      @(negedge clk);
      rst_n = 1'b1;
      out_ready = 1'b1;
    end
  endtask

  task automatic run_vector(input logic [104:0] packed, input integer index);
    logic signed [23:0] tx, ty, tz;
    logic [31:0] expected_addr;
    logic expected_error;
    logic [31:0] held_addr;
    logic held_error;
    integer observed_latency;
    integer expected_latency;
    integer stalls;
    begin
      tx = packed[104:81];
      ty = packed[80:57];
      tz = packed[56:33];
      expected_addr = packed[32:1];
      expected_error = packed[0];

      @(negedge clk);
      while (!in_ready) @(negedge clk);
      in_x = tx;
      in_y = ty;
      in_z = tz;
      in_valid = 1'b1;
      @(posedge clk);
      @(negedge clk);
      in_valid = 1'b0;

      observed_latency = 0;
      while (!out_valid) begin
        out_ready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        observed_latency = observed_latency + 1;
      end

      expected_latency = ((tx == 0) && (ty == 0) && (tz == 0)) ||
                         ((tx == 0) && (tz == 0)) ? 1 : NORMAL_LATENCY;
      if (observed_latency != expected_latency) begin
        $display("FAIL latency i=%0d got=%0d expected=%0d ray=%0d,%0d,%0d",
                 index, observed_latency, expected_latency, tx, ty, tz);
        failures = failures + 1;
      end
      if ((out_addr !== expected_addr) || (out_error !== expected_error)) begin
        $display("FAIL data i=%0d ray=%0d,%0d,%0d got=%0d/%0b expected=%0d/%0b",
                 index, tx, ty, tz, out_addr, out_error,
                 expected_addr, expected_error);
        failures = failures + 1;
      end

      // Force 0..3 stall cycles and prove registered payload stability.
      held_addr = out_addr;
      held_error = out_error;
      stalls = (index * 5 + 1) & 3;
      repeat (stalls) begin
        out_ready = 1'b0;
        @(posedge clk);
        if (!out_valid || (out_addr !== held_addr) || (out_error !== held_error)) begin
          $display("FAIL stall stability i=%0d", index);
          failures = failures + 1;
        end
        @(negedge clk);
      end
      out_ready = 1'b1;
      @(posedge clk);
      @(negedge clk);
    end
  endtask

  task automatic reset_midflight;
    begin
      @(negedge clk);
      while (!in_ready) @(negedge clk);
      in_x = 24'sd4096;
      in_y = -24'sd8388608;
      in_z = 24'sd12345;
      in_valid = 1'b1;
      @(posedge clk);
      @(negedge clk);
      in_valid = 1'b0;
      repeat (2) @(posedge clk);
      @(negedge clk);
      rst_n = 1'b0;
      @(posedge clk);
      @(negedge clk);
      if (out_valid !== 1'b0) begin
        $display("FAIL reset did not clear out_valid");
        failures = failures + 1;
      end
      rst_n = 1'b1;
      out_ready = 1'b1;
    end
  endtask

  initial begin
    if (!$value$plusargs("VECTORS=%s", vector_path))
      $fatal(1, "missing +VECTORS=<path>");
    if (!$value$plusargs("COUNT=%d", vector_count))
      $fatal(1, "missing +COUNT=<n>");
    if ((vector_count < 1) || (vector_count > MAX_VECTORS))
      $fatal(1, "invalid vector count %0d", vector_count);
    $readmemh(vector_path, vectors);
    apply_reset();
    for (integer i = 0; i < vector_count; i = i + 1)
      run_vector(vectors[i], i);
    reset_midflight();
    if (failures != 0)
      $fatal(1, "wm_erp_mapper failures=%0d", failures);
    $display("PASS wm_erp_mapper WLOG=%0d HLOG=%0d vectors=%0d normal_latency=%0d",
             WIDTH_LOG2, HEIGHT_LOG2, vector_count, NORMAL_LATENCY);
    $finish;
  end

endmodule
