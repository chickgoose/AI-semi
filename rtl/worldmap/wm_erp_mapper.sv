// Finite, non-trigonometric equirectangular direction classifier.
// Exactness is relative to wm_erp_constants_q30.svh and its integer boundary
// comparisons, not to ideal real-valued atan2 at arbitrarily close boundaries.
// Non-pole latency to out_valid is WIDTH_LOG2+HEIGHT_LOG2 cycles; minimum
// non-pole initiation interval is one cycle longer with an always-ready sink.
// Zero/pole latency is one cycle and minimum initiation interval is two cycles.
// The datapath contains three effective 24x24 squares, two reused 31x24
// azimuth products, and one reused 31x50 elevation-threshold product.
module wm_erp_mapper #(
  parameter integer WIDTH_LOG2  = 9,
  parameter integer HEIGHT_LOG2 = 8
) (
  input  logic               clk,
  input  logic               rst_n,
  input  logic               in_valid,
  output logic               in_ready,
  input  logic signed [23:0] in_x,
  input  logic signed [23:0] in_y,
  input  logic signed [23:0] in_z,
  output logic               out_valid,
  input  logic               out_ready,
  output logic [31:0]        out_addr,
  output logic               out_error
);

  `include "wm_erp_constants_q30.svh"

  localparam integer WIDTH       = 1 << WIDTH_LOG2;
  localparam integer HEIGHT      = 1 << HEIGHT_LOG2;
  localparam integer LOCAL_BINS  = 1 << (WIDTH_LOG2 - 2);
  localparam integer AZ_STEPS    = WIDTH_LOG2 - 2;

  localparam logic [2:0] ST_IDLE = 3'd0;
  localparam logic [2:0] ST_PREP = 3'd1;
  localparam logic [2:0] ST_AZ   = 3'd2;
  localparam logic [2:0] ST_EL   = 3'd3;
  localparam logic [2:0] ST_PACK = 3'd4;

  logic [2:0] state;
  logic signed [23:0] x_reg, y_reg, z_reg;
  logic [23:0] az_u, az_v;
  logic [1:0] quadrant;
  logic [47:0] x_sq, y_sq, z_sq;
  logic [49:0] norm_sq;
  logic [9:0] az_low, az_high, az_mid;
  logic [3:0] az_iter;
  logic [10:0] el_low, el_high, el_mid;
  logic [3:0] el_iter;
  logic [10:0] az_column;
  logic [9:0] el_row;

  always_comb begin
    az_mid = (az_low + az_high) >> 1;
    el_mid = (el_low + el_high) >> 1;
  end
  wire [9:0] az_const_index = az_mid <<
      (WM_ERP_MAX_WIDTH_LOG2 - WIDTH_LOG2);
  wire [10:0] el_const_index = el_mid <<
      (WM_ERP_MAX_HEIGHT_LOG2 - HEIGHT_LOG2);

  wire [WM_ERP_CONST_FRAC:0] az_sin_coeff =
      wm_erp_az_sin(az_const_index);
  wire [WM_ERP_CONST_FRAC:0] az_cos_coeff =
      wm_erp_az_cos(az_const_index);
  wire [54:0] az_sin_coeff_wide = {24'b0, az_sin_coeff};
  wire [54:0] az_cos_coeff_wide = {24'b0, az_cos_coeff};
  // One operand is widened to the complete product width.  This prevents LRM
  // self-determined multiplication truncation without describing a 55x55
  // mathematical multiplier; active operand widths are 31x24.
  wire [54:0] az_sin_product = az_sin_coeff_wide * az_u;
  wire [54:0] az_cos_product = az_cos_coeff_wide * az_v;
  wire az_at_or_above = az_cos_product >= az_sin_product;

  wire [WM_ERP_CONST_FRAC:0] el_sin2_coeff =
      wm_erp_elev_sin2(el_const_index);
  wire [80:0] norm_sq_wide = {31'b0, norm_sq};
  wire [80:0] el_rhs = norm_sq_wide * el_sin2_coeff;
  wire [80:0] el_lhs = {3'b000, y_sq, {WM_ERP_CONST_FRAC{1'b0}}};
  logic el_south_or_equal;

  function automatic logic [23:0] abs24(input logic signed [23:0] value);
    begin
      abs24 = value[23] ? (~value + 24'd1) : value;
    end
  endfunction

  // Do not rely on expression-context sizing for 24x24 multiplication.  The
  // explicit 48-bit zero-extension makes the multiply result 48 bits, which
  // contains the complete square for every signed-24 input including -2^23.
  wire [47:0] in_x_magnitude_wide = {24'b0, abs24(in_x)};
  wire [47:0] in_y_magnitude_wide = {24'b0, abs24(in_y)};
  wire [47:0] in_z_magnitude_wide = {24'b0, abs24(in_z)};
  wire [47:0] in_x_square_exact = in_x_magnitude_wide * abs24(in_x);
  wire [47:0] in_y_square_exact = in_y_magnitude_wide * abs24(in_y);
  wire [47:0] in_z_square_exact = in_z_magnitude_wide * abs24(in_z);

  always_comb begin
    if (el_mid < (HEIGHT >> 1)) begin
      el_south_or_equal = y_reg[23] || (y_reg == 24'sd0) ||
                          (el_lhs <= el_rhs);
    end else if (el_mid == (HEIGHT >> 1)) begin
      el_south_or_equal = y_reg[23] || (y_reg == 24'sd0);
    end else begin
      el_south_or_equal = y_reg[23] && (el_lhs >= el_rhs);
    end
  end

  // The output register is the only queue.  A consumed result may be replaced
  // by a new input on the same edge, but transform execution is single-flight.
  always_comb begin
    in_ready = (state == ST_IDLE) && (!out_valid || out_ready);
  end

  always_ff @(posedge clk) begin
    if (!rst_n) begin
      state      <= ST_IDLE;
      out_valid  <= 1'b0;
      out_addr   <= 32'b0;
      out_error  <= 1'b0;
      x_reg      <= 24'sd0;
      y_reg      <= 24'sd0;
      z_reg      <= 24'sd0;
      az_u       <= 24'd0;
      az_v       <= 24'd0;
      quadrant   <= 2'd0;
      x_sq       <= 48'd0;
      y_sq       <= 48'd0;
      z_sq       <= 48'd0;
      norm_sq    <= 50'd0;
      az_low     <= 10'd0;
      az_high    <= 10'd0;
      az_iter    <= 4'd0;
      el_low     <= 11'd0;
      el_high    <= 11'd0;
      el_iter    <= 4'd0;
      az_column  <= 11'd0;
      el_row     <= 10'd0;
    end else begin
      if (out_valid && out_ready)
        out_valid <= 1'b0;

      case (state)
        ST_IDLE: begin
          if (in_valid && in_ready) begin
            // Simultaneous old-output retirement and new input ownership is legal.
            out_valid <= 1'b0;
            x_reg <= in_x;
            y_reg <= in_y;
            z_reg <= in_z;
            x_sq <= in_x_square_exact;
            y_sq <= in_y_square_exact;
            z_sq <= in_z_square_exact;

            // Camera/world convention: longitude=atan2(+X,+Z).  Treat Z as
            // the quadrant-start/cosine component and X as the sine component.
            if (in_x[23]) begin
              if (in_z[23]) begin
                quadrant <= 2'd0;
                az_u <= abs24(in_z);
                az_v <= abs24(in_x);
              end else begin
                quadrant <= 2'd1;
                az_u <= abs24(in_x);
                az_v <= abs24(in_z);
              end
            end else if (!in_z[23] && (in_z != 24'sd0)) begin
              quadrant <= 2'd2;
              az_u <= abs24(in_z);
              az_v <= abs24(in_x);
            end else if (in_x != 24'sd0) begin
              quadrant <= 2'd3;
              az_u <= abs24(in_x);
              az_v <= abs24(in_z);
            end else begin
              quadrant <= 2'd0;
              az_u <= abs24(in_z);
              az_v <= 24'd0;
            end
            state <= ST_PREP;
          end
        end

        ST_PREP: begin
          if ((x_reg == 24'sd0) && (y_reg == 24'sd0) &&
              (z_reg == 24'sd0)) begin
            out_addr  <= 32'd0;
            out_error <= 1'b1;
            out_valid <= 1'b1;
            state     <= ST_IDLE;
          end else if ((x_reg == 24'sd0) && (z_reg == 24'sd0)) begin
            out_addr  <= y_reg[23] ? ((HEIGHT-1) << WIDTH_LOG2) : 0;
            out_error <= 1'b0;
            out_valid <= 1'b1;
            state     <= ST_IDLE;
          end else begin
            norm_sq <= {2'b00, x_sq} + {2'b00, y_sq} + {2'b00, z_sq};
            az_low  <= 10'd0;
            az_high <= LOCAL_BINS;
            az_iter <= 4'd0;
            el_low  <= 11'd0;
            el_high <= HEIGHT;
            el_iter <= 4'd0;
            if (AZ_STEPS == 0) begin
              az_column <= {9'd0, quadrant};
              state <= ST_EL;
            end else begin
              state <= ST_AZ;
            end
          end
        end

        ST_AZ: begin
          if (az_at_or_above)
            az_low <= az_mid;
          else
            az_high <= az_mid;
          if (az_iter == (AZ_STEPS-1)) begin
            az_column <= ({9'd0, quadrant} << (WIDTH_LOG2-2)) +
                         (az_at_or_above ? az_mid : az_low);
            state <= ST_EL;
          end else begin
            az_iter <= az_iter + 1;
          end
        end

        ST_EL: begin
          if (el_south_or_equal)
            el_low <= el_mid;
          else
            el_high <= el_mid;
          if (el_iter == (HEIGHT_LOG2-1)) begin
            el_row <= el_south_or_equal ? el_mid : el_low;
            state <= ST_PACK;
          end else begin
            el_iter <= el_iter + 1;
          end
        end

        ST_PACK: begin
          out_addr  <= ({22'b0, el_row} << WIDTH_LOG2) |
                       {21'b0, az_column};
          out_error <= 1'b0;
          out_valid <= 1'b1;
          state     <= ST_IDLE;
        end

        default: begin
          state     <= ST_IDLE;
          out_valid <= 1'b0;
          out_addr  <= 32'b0;
          out_error <= 1'b0;
        end
      endcase
    end
  end

`ifndef SYNTHESIS
  initial begin
    if ((WIDTH_LOG2 < 2) || (WIDTH_LOG2 > WM_ERP_MAX_WIDTH_LOG2))
      $fatal(1, "wm_erp_mapper WIDTH_LOG2 must be in 2..11");
    if ((HEIGHT_LOG2 < 1) || (HEIGHT_LOG2 > WM_ERP_MAX_HEIGHT_LOG2))
      $fatal(1, "wm_erp_mapper HEIGHT_LOG2 must be in 1..10");
    if ((WIDTH_LOG2 + HEIGHT_LOG2) > 31)
      $fatal(1, "wm_erp_mapper address must fit 32 bits");
  end
`endif

endmodule
