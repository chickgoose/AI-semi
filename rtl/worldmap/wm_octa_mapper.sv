// Bounded, one-in-flight octahedral direction quantizer.
//
// Coordinate rule:
//   d = |x| + |y| + |z|
//   z >= 0: u_num=x,                    v_num=y
//   z <  0: u_num=sign(x)*(d-|y|),      v_num=sign(y)*(d-|x|)
//   u=floor((u_num+d)*2**WIDTH_LOG2 /(2*d)), clamped at W-1
//   v=floor((d-v_num)*2**HEIGHT_LOG2/(2*d)), clamped at H-1
//   address=v*W+u
// Zero is represented as one error result.  Nonzero accepted inputs first
// assert out_valid DIV_CYCLES cycles later; with out_ready continuously high,
// retirement is DIV_CYCLES+1 rising edges after acceptance.  This conservative
// one-in-flight implementation accepts the next input on the following edge.
module wm_octa_mapper #(
  parameter integer WIDTH_LOG2  = 9,
  parameter integer HEIGHT_LOG2 = 9
) (
  input  logic                     clk,
  input  logic                     rst_n,
  input  logic                     in_valid,
  output logic                     in_ready,
  input  logic signed [23:0]       in_x,
  input  logic signed [23:0]       in_y,
  input  logic signed [23:0]       in_z,
  output logic                     out_valid,
  input  logic                     out_ready,
  output logic [31:0]              out_addr,
  output logic                     out_error
);

  localparam integer MAX_LOG =
      (WIDTH_LOG2 > HEIGHT_LOG2) ? WIDTH_LOG2 : HEIGHT_LOG2;
  localparam integer DIV_CYCLES = (MAX_LOG < 1) ? 1 : MAX_LOG;
  localparam integer ITER_W = (DIV_CYCLES <= 1) ? 1 : $clog2(DIV_CYCLES);
  localparam logic [31:0] WIDTH_VALUE  = 32'd1 << WIDTH_LOG2;
  localparam logic [31:0] HEIGHT_VALUE = 32'd1 << HEIGHT_LOG2;

  typedef enum logic [1:0] {ST_IDLE, ST_DIVIDE, ST_OUTPUT} state_t;
  state_t state_q;

  logic [23:0] abs_x_c;
  logic [23:0] abs_y_c;
  logic [23:0] abs_z_c;
  logic [24:0] denominator_mag_c;
  logic [25:0] denominator_twice_c;
  logic [24:0] fold_u_mag_c;
  logic [24:0] fold_v_mag_c;
  logic signed [25:0] numerator_u_c;
  logic signed [25:0] numerator_v_c;
  logic [25:0] offset_u_c;
  logic [25:0] offset_v_c;

  logic [25:0] denominator_q;
  logic [25:0] residual_u_q;
  logic [25:0] residual_v_q;
  logic [31:0] quotient_u_q;
  logic [31:0] quotient_v_q;
  logic        endpoint_u_q;
  logic        endpoint_v_q;
  logic [ITER_W-1:0] iteration_q;

  logic [26:0] doubled_residual_u_c;
  logic [26:0] doubled_residual_v_c;
  logic        quotient_bit_u_c;
  logic        quotient_bit_v_c;
  logic [25:0] residual_u_step_c;
  logic [25:0] residual_v_step_c;
  logic [31:0] quotient_u_step_c;
  logic [31:0] quotient_v_step_c;
  logic [31:0] coordinate_u_c;
  logic [31:0] coordinate_v_c;

  function automatic logic [23:0] magnitude24(
    input logic signed [23:0] value
  );
    begin
      // The unsigned result intentionally represents abs(-2^23)=2^23.
      magnitude24 = value[23] ? (~value + 24'd1) : value;
    end
  endfunction

  always_comb begin
    abs_x_c = magnitude24(in_x);
    abs_y_c = magnitude24(in_y);
    abs_z_c = magnitude24(in_z);
    denominator_mag_c = {1'b0, abs_x_c} +
                        {1'b0, abs_y_c} +
                        {1'b0, abs_z_c};
    denominator_twice_c = {denominator_mag_c, 1'b0};

    fold_u_mag_c = denominator_mag_c - {1'b0, abs_y_c};
    fold_v_mag_c = denominator_mag_c - {1'b0, abs_x_c};
    if (in_z[23]) begin
      numerator_u_c = in_x[23] ? -$signed({1'b0, fold_u_mag_c})
                                :  $signed({1'b0, fold_u_mag_c});
      numerator_v_c = in_y[23] ? -$signed({1'b0, fold_v_mag_c})
                                :  $signed({1'b0, fold_v_mag_c});
    end else begin
      numerator_u_c = $signed({{2{in_x[23]}}, in_x});
      numerator_v_c = $signed({{2{in_y[23]}}, in_y});
    end

    // The result fits unsigned 26 bits, but the intermediate needs signed 27:
    // max(s+nu)=2*s=50,331,648 exceeds signed-26 positive range.
    offset_u_c = $unsigned(
        $signed({2'b00, denominator_mag_c}) +
        $signed({numerator_u_c[25], numerator_u_c}));
    offset_v_c = $unsigned(
        $signed({2'b00, denominator_mag_c}) -
        $signed({numerator_v_c[25], numerator_v_c}));
  end

  always_comb begin
    // Keep the 26-bit residual, but widen before doubling and comparing.
    doubled_residual_u_c = {1'b0, residual_u_q} << 1;
    doubled_residual_v_c = {1'b0, residual_v_q} << 1;
    quotient_bit_u_c =
        doubled_residual_u_c >= {1'b0, denominator_q};
    quotient_bit_v_c =
        doubled_residual_v_c >= {1'b0, denominator_q};
    residual_u_step_c = quotient_bit_u_c
        ? doubled_residual_u_c - {1'b0, denominator_q}
        : doubled_residual_u_c[25:0];
    residual_v_step_c = quotient_bit_v_c
        ? doubled_residual_v_c - {1'b0, denominator_q}
        : doubled_residual_v_c[25:0];

    quotient_u_step_c = quotient_u_q;
    quotient_v_step_c = quotient_v_q;
    if (iteration_q < WIDTH_LOG2)
      quotient_u_step_c = {quotient_u_q[30:0], quotient_bit_u_c};
    if (iteration_q < HEIGHT_LOG2)
      quotient_v_step_c = {quotient_v_q[30:0], quotient_bit_v_c};

    coordinate_u_c = endpoint_u_q ? (WIDTH_VALUE - 32'd1)
                                   : quotient_u_step_c;
    coordinate_v_c = endpoint_v_q ? (HEIGHT_VALUE - 32'd1)
                                   : quotient_v_step_c;
  end

  always_comb begin
    in_ready = (state_q == ST_IDLE);
  end

  always_ff @(posedge clk) begin
    if (!rst_n) begin
      state_q       <= ST_IDLE;
      out_valid     <= 1'b0;
      out_addr      <= 32'd0;
      out_error     <= 1'b0;
      denominator_q <= 26'd0;
      residual_u_q  <= 26'd0;
      residual_v_q  <= 26'd0;
      quotient_u_q  <= 32'd0;
      quotient_v_q  <= 32'd0;
      endpoint_u_q  <= 1'b0;
      endpoint_v_q  <= 1'b0;
      iteration_q   <= '0;
    end else begin
      case (state_q)
        ST_IDLE: begin
          out_valid <= 1'b0;
          out_error <= 1'b0;
          if (in_valid) begin
            if (denominator_mag_c == 25'd0) begin
              out_addr  <= 32'd0;
              out_error <= 1'b1;
              out_valid <= 1'b1;
              state_q   <= ST_OUTPUT;
            end else begin
              denominator_q <= denominator_twice_c;
              residual_u_q  <= (offset_u_c == denominator_twice_c)
                               ? 26'd0 : offset_u_c;
              residual_v_q  <= (offset_v_c == denominator_twice_c)
                               ? 26'd0 : offset_v_c;
              endpoint_u_q  <= (offset_u_c == denominator_twice_c);
              endpoint_v_q  <= (offset_v_c == denominator_twice_c);
              quotient_u_q  <= 32'd0;
              quotient_v_q  <= 32'd0;
              iteration_q   <= '0;
              state_q       <= ST_DIVIDE;
            end
          end
        end

        ST_DIVIDE: begin
          residual_u_q <= residual_u_step_c;
          residual_v_q <= residual_v_step_c;
          quotient_u_q <= quotient_u_step_c;
          quotient_v_q <= quotient_v_step_c;
          if (iteration_q == DIV_CYCLES-1) begin
            out_addr  <= (coordinate_v_c << WIDTH_LOG2) + coordinate_u_c;
            out_error <= 1'b0;
            out_valid <= 1'b1;
            state_q   <= ST_OUTPUT;
          end else begin
            iteration_q <= iteration_q + 1'b1;
          end
        end

        default: begin // ST_OUTPUT
          if (out_valid && out_ready) begin
            out_valid <= 1'b0;
            state_q   <= ST_IDLE;
          end
        end
      endcase
    end
  end

endmodule
