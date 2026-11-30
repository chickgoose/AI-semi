`timescale 1ns/1ps

module aer_ganghee_cluster2_real_direct_tb;
  logic clk = 1'b0;
  logic rst;
  logic [15:0] source_valid;
  wire [15:0] req;
  wire valid0;
  wire [1:0] row0;
  wire [3:0] col_mask0;
  wire valid1;
  wire [1:0] row1;
  wire [3:0] col_mask1;
  logic [15:0] decoded;
  logic [15:0] seen;
  logic [15:0] first_pulse_result;
  integer errors = 0;
  integer held_cycles;

  always #5 clk = ~clk;

  assign req = source_valid;

  aer_tx16_trad_rowcol_fovea_cluster2 dut (
    .clk(clk),
    .rst(rst),
    .req(req),
    .valid0(valid0),
    .row0(row0),
    .col_mask0(col_mask0),
    .valid1(valid1),
    .row1(row1),
    .col_mask1(col_mask1)
  );

  always_comb begin
    decoded = 16'b0;
    if (valid0)
      decoded[(integer'(row0) * 4) +: 4] |= col_mask0;
    if (valid1)
      decoded[(integer'(row1) * 4) +: 4] |= col_mask1;
  end

  task automatic expect_decoded(input logic [15:0] expected,
                                input string label_text);
    begin
      if (decoded !== expected) begin
        errors = errors + 1;
        $error("%s expected=%h actual=%h v0=%b r0=%0d m0=%h v1=%b r1=%0d m1=%h",
               label_text, expected, decoded,
               valid0, row0, col_mask0, valid1, row1, col_mask1);
      end
    end
  endtask

  initial begin
    rst = 1'b1;
    source_valid = 16'b0;
    repeat (2) @(posedge clk);
    #1;
    expect_decoded(16'h0000, "reset");

    @(negedge clk);
    rst = 1'b0;
    source_valid = 16'ha050;
    @(posedge clk);
    #1;
    expect_decoded(16'ha050, "one center row plus one peripheral row");

    @(negedge clk);
    source_valid = 16'h0000;
    @(posedge clk);
    #1;
    expect_decoded(16'h0000, "idle after direct deassertion");

    // One bit in every row remains asserted. The two native lanes must expose
    // every asserted bit over bounded repeated samples, without test-side choice.
    @(negedge clk);
    source_valid = 16'h1111;
    seen = 16'h0000;
    for (held_cycles = 0; held_cycles < 4; held_cycles = held_cycles + 1) begin
      @(posedge clk);
      #1;
      if ((decoded & ~source_valid) != 16'h0000) begin
        errors = errors + 1;
        $error("output not contained in direct request req=%h decoded=%h",
               source_valid, decoded);
      end
      $display("held_cycle=%0d req=%h decoded=%h v0=%b r0=%0d m0=%h v1=%b r1=%0d m1=%h",
               held_cycles, source_valid, decoded,
               valid0, row0, col_mask0, valid1, row1, col_mask1);
      seen |= decoded;
    end
    if (seen !== 16'h1111) begin
      errors = errors + 1;
      $error("held level did not expose all rows seen=%h", seen);
    end

    // A one-cycle collision between the two center rows has no hidden storage:
    // exactly one row is exposed, and the unexposed bit does not appear later.
    @(negedge clk);
    source_valid = 16'h0110;
    @(posedge clk);
    #1;
    first_pulse_result = decoded;
    $display("one_cycle_center req=%h decoded=%h", source_valid, decoded);
    if (!((first_pulse_result == 16'h0010) ||
          (first_pulse_result == 16'h0100))) begin
      errors = errors + 1;
      $error("unexpected one-cycle center result=%h", first_pulse_result);
    end
    @(negedge clk);
    source_valid = 16'h0000;
    @(posedge clk);
    #1;
    expect_decoded(16'h0000, "unselected pulse is not retained");

    if (errors == 0)
      $display("GANGHEE_CLUSTER2_REAL_DIRECT_PASS held_seen=%h pulse_seen=%h",
               seen, first_pulse_result);
    else
      $fatal(1, "GANGHEE_CLUSTER2_REAL_DIRECT_FAIL errors=%0d", errors);
    $finish;
  end
endmodule
