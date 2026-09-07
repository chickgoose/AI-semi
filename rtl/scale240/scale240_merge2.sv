`timescale 1ns/1ps
`default_nettype none

module scale240_merge2 #(
  parameter int INPUT_COUNT   = 8,
  parameter int PAYLOAD_WIDTH = 22
) (
  input  logic                                         clk_i,
  input  logic                                         rst_i,
  input  logic [INPUT_COUNT-1:0]                       in_valid_i,
  output logic [INPUT_COUNT-1:0]                       in_ready_o,
  input  logic [INPUT_COUNT-1:0][PAYLOAD_WIDTH-1:0]    in_payload_i,
  output logic [1:0]                                   out_valid_o,
  input  logic [1:0]                                   out_ready_i,
  output logic [1:0][PAYLOAD_WIDTH-1:0]                out_payload_o
);
  localparam int PTR_WIDTH = (INPUT_COUNT <= 1) ? 1 : $clog2(INPUT_COUNT);
  localparam int MAX_SUPPORTED_INPUTS = 12;

  // Each output lane is an independent depth-two FIFO.  Full FIFOs do not
  // advertise same-edge pop space, intentionally stopping a combinational
  // ready path from crossing a hierarchy of merge nodes.
  logic [PAYLOAD_WIDTH-1:0] fifo_mem_q [0:1][0:1];
  logic                     read_ptr_q [0:1];
  logic                     write_ptr_q [0:1];
  logic [1:0]               fifo_count_q [0:1];

  logic [PTR_WIDTH-1:0] rr_ptr_q;
  logic [PTR_WIDTH-1:0] rr_ptr_n;
  logic [1:0]           push_c;
  logic [1:0]           pop_c;
  logic [1:0][PAYLOAD_WIDTH-1:0] push_payload_c;

  logic [INPUT_COUNT-1:0] selected_c;
  integer lane_i;
  integer offset_i;
  integer scan_index;
  integer scan_start;
  integer selected_index;
  logic   found;

  always_comb begin
    for (int lane = 0; lane < 2; lane = lane + 1) begin
      out_valid_o[lane] = (fifo_count_q[lane] != 0);
      out_payload_o[lane] = fifo_mem_q[lane][read_ptr_q[lane]];
    end
  end

  assign pop_c = out_valid_o & out_ready_i;

  // Deterministic admission order:
  //   1. consider non-full output lanes in ascending lane order;
  //   2. scan inputs cyclically from rr_ptr_q;
  //   3. never select an input twice on one edge;
  //   4. advance to one past the last admitted input.
  // A producer transfers exactly when in_valid_i && in_ready_o is sampled.
  always_comb begin
    in_ready_o = '0;
    push_c = '0;
    push_payload_c = '0;
    selected_c = '0;
    rr_ptr_n = rr_ptr_q;
    scan_start = integer'(rr_ptr_q);
    scan_index = 0;
    selected_index = 0;
    found = 1'b0;

    if (!rst_i) begin
      for (lane_i = 0; lane_i < 2; lane_i = lane_i + 1) begin
        if (fifo_count_q[lane_i] < 2) begin
          found = 1'b0;
          selected_index = 0;
          for (offset_i = 0; offset_i < INPUT_COUNT; offset_i = offset_i + 1) begin
            scan_index = scan_start + offset_i;
            if (scan_index >= INPUT_COUNT)
              scan_index = scan_index - INPUT_COUNT;
            if (!found && in_valid_i[scan_index] && !selected_c[scan_index]) begin
              found = 1'b1;
              selected_index = scan_index;
            end
          end

          if (found) begin
            in_ready_o[selected_index] = 1'b1;
            selected_c[selected_index] = 1'b1;
            push_c[lane_i] = 1'b1;
            push_payload_c[lane_i] = in_payload_i[selected_index];
            if (selected_index == INPUT_COUNT-1)
              scan_start = 0;
            else
              scan_start = selected_index + 1;
            rr_ptr_n = PTR_WIDTH'(scan_start);
          end
        end
      end
    end
  end

  always_ff @(posedge clk_i) begin
    if (rst_i) begin
      rr_ptr_q <= '0;
      for (int lane = 0; lane < 2; lane = lane + 1) begin
        read_ptr_q[lane] <= 1'b0;
        write_ptr_q[lane] <= 1'b0;
        fifo_count_q[lane] <= 2'd0;
        fifo_mem_q[lane][0] <= '0;
        fifo_mem_q[lane][1] <= '0;
      end
    end else begin
      rr_ptr_q <= rr_ptr_n;
      for (int lane = 0; lane < 2; lane = lane + 1) begin
        case ({push_c[lane], pop_c[lane]})
          2'b10: begin
            fifo_mem_q[lane][write_ptr_q[lane]] <= push_payload_c[lane];
            write_ptr_q[lane] <= ~write_ptr_q[lane];
            fifo_count_q[lane] <= fifo_count_q[lane] + 2'd1;
          end
          2'b01: begin
            read_ptr_q[lane] <= ~read_ptr_q[lane];
            fifo_count_q[lane] <= fifo_count_q[lane] - 2'd1;
          end
          2'b11: begin
            fifo_mem_q[lane][write_ptr_q[lane]] <= push_payload_c[lane];
            write_ptr_q[lane] <= ~write_ptr_q[lane];
            read_ptr_q[lane] <= ~read_ptr_q[lane];
            fifo_count_q[lane] <= fifo_count_q[lane];
          end
          default: begin
            read_ptr_q[lane] <= read_ptr_q[lane];
            write_ptr_q[lane] <= write_ptr_q[lane];
            fifo_count_q[lane] <= fifo_count_q[lane];
          end
        endcase
      end
    end
  end

`ifndef SYNTHESIS
  logic [1:0]                        stalled_q;
  logic [1:0][PAYLOAD_WIDTH-1:0]    stalled_payload_q;

  initial begin
    if (INPUT_COUNT < 1)
      $fatal(1, "scale240_merge2 requires INPUT_COUNT >= 1");
    if (INPUT_COUNT > MAX_SUPPORTED_INPUTS)
      $fatal(1, "scale240_merge2 supports INPUT_COUNT <= 12");
    if (PAYLOAD_WIDTH < 1)
      $fatal(1, "scale240_merge2 requires PAYLOAD_WIDTH >= 1");
  end

  always_ff @(posedge clk_i) begin
    if (rst_i) begin
      stalled_q <= '0;
      stalled_payload_q <= '0;
    end else begin
      if ($countones(in_ready_o) > 2)
        $fatal(1, "more than two inputs admitted on one edge");
      if ((in_ready_o & ~in_valid_i) != '0)
        $fatal(1, "ready asserted for an invalid input");
      for (int lane = 0; lane < 2; lane = lane + 1) begin
        if (fifo_count_q[lane] > 2)
          $fatal(1, "output FIFO count exceeded two");
        if (stalled_q[lane]) begin
          if (!out_valid_o[lane])
            $fatal(1, "stalled output valid was dropped");
          if (out_payload_o[lane] !== stalled_payload_q[lane])
            $fatal(1, "stalled output payload changed");
        end
      end
      stalled_q <= out_valid_o & ~out_ready_i;
      stalled_payload_q <= out_payload_o;
    end
  end
`endif
endmodule

`default_nettype wire
