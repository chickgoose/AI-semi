`timescale 1ns/1ps

// A3-owned, storage-free normalization of the exact owner K2 scheduler.
// This module contains no sequential logic, queue, arbitration, coalescing,
// duplicate suppression, or independent-lane drain behavior.
module a3_k2_zero_feature_wrapper #(
  parameter int NUM_SOURCES  = 16,
  parameter int ADDR_WIDTH   = 16,
  parameter int RETIRE_LANES = 2,
  parameter int SOURCE_WIDTH = 4
) (
  input  logic                         clk,
  input  logic                         rst_n,
  input  logic [NUM_SOURCES-1:0]       source_valid,
  input  logic [ADDR_WIDTH-1:0]        source_event [NUM_SOURCES],
  output logic [NUM_SOURCES-1:0]       source_ready,
  output logic [RETIRE_LANES-1:0]      retire_valid,
  input  logic [RETIRE_LANES-1:0]      retire_ready,
  output logic [ADDR_WIDTH-1:0]        retire_event [RETIRE_LANES],
  output logic [SOURCE_WIDTH-1:0]      retire_source [RETIRE_LANES]
);
  logic       owner_rst;
  logic [1:0] owner_count;
  logic [3:0] owner_addr0;
  logic [3:0] owner_addr1;
  logic       atomic_ready;
  logic [3:0] mapped_addr0;
  logic [3:0] mapped_addr1;
  integer lane;

  assign owner_rst = ~rst_n;

  // The common frozen TB drives every retire_ready bit together.  A count=2
  // offer commits only when both lanes are ready.  A count=1 offer uses lane0.
  always @* begin
    case (owner_count)
      2'd0: atomic_ready = 1'b1;
      2'd1: atomic_ready = retire_ready[0];
      2'd2: atomic_ready = &retire_ready;
      default: atomic_ready = 1'b0;
    endcase
  end

  a3_exact_scalar_prefix_k2 owner_dut (
    .clk            (clk),
    .rst            (owner_rst),
    .source_pending (source_valid),
    .grant_count    (owner_count),
    .lane0_addr     (owner_addr0),
    .lane1_addr     (owner_addr1),
    .bundle_ready   (atomic_ready)
  );

  always @* begin
    mapped_addr0 = owner_addr0;
    mapped_addr1 = owner_addr1;
`ifdef A3_K2_NORM_MUT_SWAP_ORDER
    if (owner_count == 2) begin
      mapped_addr0 = owner_addr1;
      mapped_addr1 = owner_addr0;
    end
`endif
`ifdef A3_K2_NORM_MUT_DUPLICATE
    if (owner_count == 2)
      mapped_addr1 = owner_addr0;
`endif

    source_ready = '0;
    retire_valid = '0;
    for (lane = 0; lane < RETIRE_LANES; lane = lane + 1) begin
      retire_event[lane] = '0;
      retire_source[lane] = '0;
    end

    // The registered owner offer remains visible while atomically stalled.
    // Logical acceptance and completion occur together on the bundle commit.
    if (rst_n) begin
      if (owner_count >= 1) begin
        retire_valid[0] = 1'b1;
        retire_event[0] = source_event[mapped_addr0];
        retire_source[0] = SOURCE_WIDTH'(mapped_addr0);
        if (atomic_ready)
          source_ready[owner_addr0] = 1'b1;
      end
      if (owner_count == 2) begin
        retire_valid[1] = 1'b1;
        retire_event[1] = source_event[mapped_addr1];
        retire_source[1] = SOURCE_WIDTH'(mapped_addr1);
`ifndef A3_K2_NORM_MUT_ACK_DROP
        if (atomic_ready)
          source_ready[owner_addr1] = 1'b1;
`endif
      end
    end

`ifdef A3_K2_NORM_MUT_RESET_LEAK
    if (!rst_n && owner_count != 0) begin
      retire_valid[0] = 1'b1;
      retire_event[0] = source_event[owner_addr0];
      retire_source[0] = SOURCE_WIDTH'(owner_addr0);
    end
`endif
  end

  initial begin
    if (NUM_SOURCES != 16)
      $fatal(1, "A3_K2_NORM requires NUM_SOURCES=16");
    if (ADDR_WIDTH != 16)
      $fatal(1, "A3_K2_NORM requires ADDR_WIDTH=16");
    if (RETIRE_LANES != 2)
      $fatal(1, "A3_K2_NORM requires RETIRE_LANES=2");
    if (SOURCE_WIDTH != 4)
      $fatal(1, "A3_K2_NORM requires SOURCE_WIDTH=4");
  end

`ifndef SYNTHESIS
  always @(posedge clk) begin
    if (rst_n) begin
      if (owner_count > 2)
        $fatal(1, "A3_K2_NORM illegal owner_count=%0d", owner_count);
      if ((owner_count == 2) && (retire_ready[0] !== retire_ready[1]))
        $fatal(1, "A3_K2_NORM asymmetric lane ready is outside atomic contract ready=%b",
               retire_ready);
      if (retire_valid == 2'b10)
        $fatal(1, "A3_K2_NORM lane hole");
      if ((owner_count == 2) && (owner_addr0 == owner_addr1))
        $fatal(1, "A3_K2_NORM duplicate owner addresses=%0d", owner_addr0);
      if ((|source_ready) && !atomic_ready)
        $fatal(1, "A3_K2_NORM source accepted without atomic readiness");
      if ((source_ready & ~source_valid) != 0)
        $fatal(1, "A3_K2_NORM accepted non-pending source mask=%h", source_ready);
    end
  end
`endif
endmodule
