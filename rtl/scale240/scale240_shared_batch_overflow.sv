`timescale 1ns/1ps

module scale240_shared_batch_overflow #(
  parameter int TAG_W = 32,
  parameter int OV_DEPTH = 4
) (
  input  logic                 clk_i,
  input  logic                 rst_i,

  input  logic                 batch_valid_i,
  output logic                 batch_ready_o,
  input  logic [15:0]          batch_mask_i,
  input  logic [15:0]          batch_polarity_i,
  input  logic [TAG_W-1:0]     batch_tag_i,

  output logic                 head_valid_o,
  input  logic                 head_ready_i,
  input  logic [15:0]          head_drain_mask_i,
  output logic [15:0]          head_mask_o,
  output logic [15:0]          head_polarity_o,
  output logic [TAG_W-1:0]     head_tag_o,
  output logic [15:0]          drain_fire_mask_o,

  output logic                 empty_o,
  output logic                 full_o,
  output logic [$clog2(OV_DEPTH+1)-1:0] occupancy_o,
  output logic                 enqueue_blocked_o,
  output logic                 drain_protocol_error_o
);
  localparam int PTR_W = (OV_DEPTH <= 1) ? 1 : $clog2(OV_DEPTH);
  localparam int OCC_W = $clog2(OV_DEPTH + 1);

  logic [15:0] mask_mem [0:OV_DEPTH-1];
  logic [15:0] polarity_mem [0:OV_DEPTH-1];
  logic [TAG_W-1:0] tag_mem [0:OV_DEPTH-1];

  logic [PTR_W-1:0] head_ptr_q;
  logic [PTR_W-1:0] tail_ptr_q;
  logic [OCC_W-1:0] occupancy_q;

  logic [15:0] drain_effective;
  logic head_transfer;
  logic head_pop;
  logic batch_transfer;
  logic batch_store;

  integer reset_index;

  function automatic logic [PTR_W-1:0] increment_ptr(
    input logic [PTR_W-1:0] ptr
  );
    begin
      if (ptr == PTR_W'(OV_DEPTH - 1))
        increment_ptr = '0;
      else
        increment_ptr = ptr + PTR_W'(1);
    end
  endfunction

  always_comb begin
    empty_o = (occupancy_q == OCC_W'(0));
    full_o = (occupancy_q == OCC_W'(OV_DEPTH));
    occupancy_o = occupancy_q;

    head_valid_o = !empty_o;
    head_mask_o = '0;
    head_polarity_o = '0;
    head_tag_o = '0;
    if (!empty_o) begin
      head_mask_o = mask_mem[head_ptr_q];
      head_polarity_o = polarity_mem[head_ptr_q];
      head_tag_o = tag_mem[head_ptr_q];
    end

    head_transfer = head_valid_o && head_ready_i;
    drain_effective = head_drain_mask_i & head_mask_o;
    drain_fire_mask_o = head_transfer ? drain_effective : 16'b0;
    head_pop = head_transfer && (drain_effective != 16'b0) &&
               (drain_effective == head_mask_o);

    // A complete head removal frees its physical slot on this same edge.
    batch_ready_o = !rst_i && (!full_o || head_pop);
    batch_transfer = batch_valid_i && batch_ready_o;
    // Empty vector batches are accepted no-ops and consume no FIFO entry.
    batch_store = batch_transfer && (batch_mask_i != 16'b0);
    enqueue_blocked_o = !rst_i && batch_valid_i && !batch_ready_o;
  end

  always_ff @(posedge clk_i) begin
    if (rst_i) begin
      head_ptr_q <= '0;
      tail_ptr_q <= '0;
      occupancy_q <= '0;
      drain_protocol_error_o <= 1'b0;
      for (reset_index = 0; reset_index < OV_DEPTH;
           reset_index = reset_index + 1) begin
        mask_mem[reset_index] <= '0;
        polarity_mem[reset_index] <= '0;
        tag_mem[reset_index] <= '0;
      end
    end else begin
      // The effective intersection is always the only state mutation. Extra or
      // empty requested bits are diagnosed and can never corrupt the head.
      if (head_transfer &&
          ((drain_effective == 16'b0) ||
           ((head_drain_mask_i & ~head_mask_o) != 16'b0)))
        drain_protocol_error_o <= 1'b1;

      if (head_transfer && (drain_effective != 16'b0) && !head_pop) begin
        mask_mem[head_ptr_q] <= head_mask_o & ~drain_effective;
        polarity_mem[head_ptr_q] <=
          head_polarity_o & ~drain_effective;
      end

      if (batch_store) begin
        mask_mem[tail_ptr_q] <= batch_mask_i;
        polarity_mem[tail_ptr_q] <= batch_polarity_i & batch_mask_i;
        tag_mem[tail_ptr_q] <= batch_tag_i;
      end

      // Clear a removed slot only if it is not simultaneously being replaced.
      if (head_pop && !batch_store) begin
        mask_mem[head_ptr_q] <= '0;
        polarity_mem[head_ptr_q] <= '0;
        tag_mem[head_ptr_q] <= '0;
      end

      if (head_pop)
        head_ptr_q <= increment_ptr(head_ptr_q);
      if (batch_store)
        tail_ptr_q <= increment_ptr(tail_ptr_q);

      case ({batch_store, head_pop})
        2'b10: occupancy_q <= occupancy_q + OCC_W'(1);
        2'b01: occupancy_q <= occupancy_q - OCC_W'(1);
        default: occupancy_q <= occupancy_q;
      endcase
    end
  end

  initial begin
    if (TAG_W < 1)
      $fatal(1, "scale240_shared_batch_overflow TAG_W must be at least 1");
    if (OV_DEPTH < 1)
      $fatal(1, "scale240_shared_batch_overflow OV_DEPTH must be at least 1");
  end
endmodule
