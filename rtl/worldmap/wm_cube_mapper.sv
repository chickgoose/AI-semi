// Bounded, one-in-flight cubemap direction quantizer.
// Face order/bases and X-then-Y-then-Z dominant-axis ties follow
// /tmp/worldmap_geometry_schema_20260909.md (v1, 2026-09-09).
// Row zero is chart v=+1, so the v quotient uses (denominator-v_num).
// Nonzero accepted inputs first assert out_valid DIV_CYCLES cycles later; with
// out_ready continuously high, retirement is DIV_CYCLES+1 rising edges after
// acceptance.  Zero produces one error result.
module wm_cube_mapper #(
  parameter integer WIDTH_LOG2  = 8,
  parameter integer HEIGHT_LOG2 = 8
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
  logic signed [25:0] signed_x_c;
  logic signed [25:0] signed_y_c;
  logic signed [25:0] signed_z_c;
  logic [24:0] denominator_mag_c;
  logic [25:0] denominator_twice_c;
  logic signed [25:0] numerator_u_c;
  logic signed [25:0] numerator_v_c;
  logic [25:0] offset_u_c;
  logic [25:0] offset_v_c;
  logic [2:0]  face_c;

  logic [25:0] denominator_q;
  logic [25:0] residual_u_q;
  logic [25:0] residual_v_q;
  logic [31:0] quotient_u_q;
  logic [31:0] quotient_v_q;
  logic        endpoint_u_q;
  logic        endpoint_v_q;
  logic [2:0]  face_q;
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
  logic [31:0] face_base_c;

  function automatic logic [23:0] magnitude24(
    input logic signed [23:0] value
  );
    begin
      // Unsigned magnitude retains abs(-2^23)=2^23.
      magnitude24 = value[23] ? (~value + 24'd1) : value;
    end
  endfunction

  always_comb begin
    abs_x_c = magnitude24(in_x);
    abs_y_c = magnitude24(in_y);
    abs_z_c = magnitude24(in_z);
    signed_x_c = $signed({{2{in_x[23]}}, in_x});
    signed_y_c = $signed({{2{in_y[23]}}, in_y});
    signed_z_c = $signed({{2{in_z[23]}}, in_z});

    denominator_mag_c = 25'd0;
    numerator_u_c = 26'sd0;
    numerator_v_c = 26'sd0;
    face_c = 3'd0;

    // Equal magnitudes select X, then Y, then Z.
    if ((abs_x_c >= abs_y_c) && (abs_x_c >= abs_z_c)) begin
      denominator_mag_c = {1'b0, abs_x_c};
      numerator_v_c = signed_y_c;
      if (in_x > 0) begin
        face_c = 3'd0;              // +X: u=-z, v=+y
        numerator_u_c = -signed_z_c;
      end else begin
        face_c = 3'd1;              // -X: u=+z, v=+y
        numerator_u_c = signed_z_c;
      end
    end else if (abs_y_c >= abs_z_c) begin
      denominator_mag_c = {1'b0, abs_y_c};
      numerator_u_c = signed_x_c;
      if (in_y > 0) begin
        face_c = 3'd2;              // +Y: u=+x, v=-z
        numerator_v_c = -signed_z_c;
      end else begin
        face_c = 3'd3;              // -Y: u=+x, v=+z
        numerator_v_c = signed_z_c;
      end
    end else begin
      denominator_mag_c = {1'b0, abs_z_c};
      numerator_v_c = signed_y_c;
      if (in_z > 0) begin
        face_c = 3'd4;              // +Z: u=+x, v=+y
        numerator_u_c = signed_x_c;
      end else begin
        face_c = 3'd5;              // -Z: u=-x, v=+y
        numerator_u_c = -signed_x_c;
      end
    end

    denominator_twice_c = {denominator_mag_c, 1'b0};
    offset_u_c = $unsigned(
        $signed({2'b00, denominator_mag_c}) +
        $signed({numerator_u_c[25], numerator_u_c}));
    offset_v_c = $unsigned(
        $signed({2'b00, denominator_mag_c}) -
        $signed({numerator_v_c[25], numerator_v_c}));
  end

  always_comb begin
    // Two restoring quotient streams share denominator_q.  The explicit
    // 27-bit doubled residual prevents overflow on signed-24 extremes.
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
    face_base_c = {29'd0, face_q} << (WIDTH_LOG2 + HEIGHT_LOG2);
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
      face_q        <= 3'd0;
      iteration_q   <= '0;
    end else begin
      case (state_q)
        ST_IDLE: begin
          out_valid <= 1'b0;
          out_error <= 1'b0;
          if (in_valid) begin
            if ((abs_x_c == 24'd0) &&
                (abs_y_c == 24'd0) &&
                (abs_z_c == 24'd0)) begin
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
              face_q        <= face_c;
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
            out_addr  <= face_base_c +
                         (coordinate_v_c << WIDTH_LOG2) + coordinate_u_c;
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
