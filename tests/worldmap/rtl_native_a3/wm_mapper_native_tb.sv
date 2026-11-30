`timescale 1ns/1ps

module wm_mapper_native_tb;
  localparam integer WLOG = 3;
  localparam integer HLOG = 2;
  localparam integer W = 1 << WLOG;
  localparam integer H = 1 << HLOG;
  localparam integer DIV_CYCLES = (WLOG > HLOG) ? WLOG : HLOG;

  logic clk = 1'b0;
  logic rst_n = 1'b0;

  logic oct_in_valid;
  logic oct_in_ready;
  logic signed [23:0] oct_x, oct_y, oct_z;
  logic oct_out_valid;
  logic oct_out_ready;
  logic [31:0] oct_out_addr;
  logic oct_out_error;

  logic cube_in_valid;
  logic cube_in_ready;
  logic signed [23:0] cube_x, cube_y, cube_z;
  logic cube_out_valid;
  logic cube_out_ready;
  logic [31:0] cube_out_addr;
  logic cube_out_error;

  integer oct_accepted = 0;
  integer oct_retired = 0;
  integer oct_canceled = 0;
  integer cube_accepted = 0;
  integer cube_retired = 0;
  integer tests_run = 0;
  integer lcg;
  integer rx, ry, rz;

  always #5 clk = ~clk;

  wm_octa_mapper #(
    .WIDTH_LOG2(WLOG),
    .HEIGHT_LOG2(HLOG)
  ) u_oct (
    .clk(clk), .rst_n(rst_n),
    .in_valid(oct_in_valid), .in_ready(oct_in_ready),
    .in_x(oct_x), .in_y(oct_y), .in_z(oct_z),
    .out_valid(oct_out_valid), .out_ready(oct_out_ready),
    .out_addr(oct_out_addr), .out_error(oct_out_error)
  );

  wm_cube_mapper #(
    .WIDTH_LOG2(WLOG),
    .HEIGHT_LOG2(HLOG)
  ) u_cube (
    .clk(clk), .rst_n(rst_n),
    .in_valid(cube_in_valid), .in_ready(cube_in_ready),
    .in_x(cube_x), .in_y(cube_y), .in_z(cube_z),
    .out_valid(cube_out_valid), .out_ready(cube_out_ready),
    .out_addr(cube_out_addr), .out_error(cube_out_error)
  );

  always @(posedge clk) begin
    if (rst_n) begin
      if (oct_in_valid && oct_in_ready)
        oct_accepted = oct_accepted + 1;
      if (oct_out_valid && oct_out_ready)
        oct_retired = oct_retired + 1;
      if (cube_in_valid && cube_in_ready)
        cube_accepted = cube_accepted + 1;
      if (cube_out_valid && cube_out_ready)
        cube_retired = cube_retired + 1;
    end
  end

  function automatic longint signed abs_ref(input longint signed value);
    abs_ref = (value < 0) ? -value : value;
  endfunction

  function automatic longint unsigned oct_ref(
    input longint signed x,
    input longint signed y,
    input longint signed z
  );
    longint signed ax, ay, az, s, nu, nv;
    longint signed ix, iy;
    begin
      ax = abs_ref(x);
      ay = abs_ref(y);
      az = abs_ref(z);
      s = ax + ay + az;
      if (z >= 0) begin
        nu = x;
        nv = y;
      end else begin
        nu = (x < 0) ? -(s-ay) : (s-ay);
        nv = (y < 0) ? -(s-ax) : (s-ax);
      end
      ix = ((nu+s) * W) / (2*s);
      iy = ((s-nv) * H) / (2*s);
      if (ix >= W) ix = W-1;
      if (iy >= H) iy = H-1;
      oct_ref = iy*W + ix;
    end
  endfunction

  function automatic longint unsigned cube_ref(
    input longint signed x,
    input longint signed y,
    input longint signed z
  );
    longint signed ax, ay, az, d, nu, nv;
    longint signed ix, iy, face;
    begin
      ax = abs_ref(x);
      ay = abs_ref(y);
      az = abs_ref(z);
      d = 0;
      nu = 0;
      nv = 0;
      face = 0;
      if ((ax >= ay) && (ax >= az)) begin
        d = ax;
        nv = y;
        if (x > 0) begin face = 0; nu = -z; end
        else       begin face = 1; nu =  z; end
      end else if (ay >= az) begin
        d = ay;
        nu = x;
        if (y > 0) begin face = 2; nv = -z; end
        else       begin face = 3; nv =  z; end
      end else begin
        d = az;
        nv = y;
        if (z > 0) begin face = 4; nu =  x; end
        else       begin face = 5; nu = -x; end
      end
      ix = ((nu+d) * W) / (2*d);
      iy = ((d-nv) * H) / (2*d);
      if (ix >= W) ix = W-1;
      if (iy >= H) iy = H-1;
      cube_ref = face*W*H + iy*W + ix;
    end
  endfunction

  task automatic check_oct(
    input integer signed x,
    input integer signed y,
    input integer signed z,
    input bit stall_output
  );
    longint unsigned expected;
    logic [31:0] held_addr;
    logic held_error;
    integer latency;
    bit zero;
    begin
      zero = ((x == 0) && (y == 0) && (z == 0));
      expected = zero ? 0 : oct_ref(x, y, z);
      while (!oct_in_ready) @(negedge clk);
      oct_x = x;
      oct_y = y;
      oct_z = z;
      oct_out_ready = !stall_output;
      oct_in_valid = 1'b1;
      @(posedge clk); #1;
      @(negedge clk);
      oct_in_valid = 1'b0;

      latency = 0;
      while (!oct_out_valid) begin
        @(posedge clk); #1;
        latency = latency + 1;
        if (latency > DIV_CYCLES+1)
          $fatal(1, "oct timeout x=%0d y=%0d z=%0d", x, y, z);
      end
      if (latency != (zero ? 0 : DIV_CYCLES))
        $fatal(1, "oct latency got=%0d expected=%0d", latency,
               zero ? 0 : DIV_CYCLES);
      if (oct_out_error !== zero)
        $fatal(1, "oct error mismatch x=%0d y=%0d z=%0d", x, y, z);
      if (oct_out_addr !== expected[31:0])
        $fatal(1, "oct address got=%0d expected=%0d x=%0d y=%0d z=%0d",
               oct_out_addr, expected, x, y, z);

      if (stall_output) begin
        held_addr = oct_out_addr;
        held_error = oct_out_error;
        repeat (3) begin
          @(posedge clk); #1;
          if (!oct_out_valid || (oct_out_addr !== held_addr) ||
              (oct_out_error !== held_error) || oct_in_ready)
            $fatal(1, "oct output changed under stall");
        end
        @(negedge clk);
        oct_out_ready = 1'b1;
      end
      @(posedge clk); #1;
      if (oct_out_valid)
        $fatal(1, "oct output did not retire exactly once");
      tests_run = tests_run + 1;
    end
  endtask

  task automatic check_cube(
    input integer signed x,
    input integer signed y,
    input integer signed z,
    input bit stall_output
  );
    longint unsigned expected;
    logic [31:0] held_addr;
    logic held_error;
    integer latency;
    bit zero;
    begin
      zero = ((x == 0) && (y == 0) && (z == 0));
      expected = zero ? 0 : cube_ref(x, y, z);
      while (!cube_in_ready) @(negedge clk);
      cube_x = x;
      cube_y = y;
      cube_z = z;
      cube_out_ready = !stall_output;
      cube_in_valid = 1'b1;
      @(posedge clk); #1;
      @(negedge clk);
      cube_in_valid = 1'b0;

      latency = 0;
      while (!cube_out_valid) begin
        @(posedge clk); #1;
        latency = latency + 1;
        if (latency > DIV_CYCLES+1)
          $fatal(1, "cube timeout x=%0d y=%0d z=%0d", x, y, z);
      end
      if (latency != (zero ? 0 : DIV_CYCLES))
        $fatal(1, "cube latency got=%0d expected=%0d", latency,
               zero ? 0 : DIV_CYCLES);
      if (cube_out_error !== zero)
        $fatal(1, "cube error mismatch x=%0d y=%0d z=%0d", x, y, z);
      if (cube_out_addr !== expected[31:0])
        $fatal(1, "cube address got=%0d expected=%0d x=%0d y=%0d z=%0d",
               cube_out_addr, expected, x, y, z);

      if (stall_output) begin
        held_addr = cube_out_addr;
        held_error = cube_out_error;
        repeat (3) begin
          @(posedge clk); #1;
          if (!cube_out_valid || (cube_out_addr !== held_addr) ||
              (cube_out_error !== held_error) || cube_in_ready)
            $fatal(1, "cube output changed under stall");
        end
        @(negedge clk);
        cube_out_ready = 1'b1;
      end
      @(posedge clk); #1;
      if (cube_out_valid)
        $fatal(1, "cube output did not retire exactly once");
      tests_run = tests_run + 1;
    end
  endtask

  task automatic reset_mid_oct_divide;
    begin
      while (!oct_in_ready) @(negedge clk);
      @(negedge clk);
      oct_x = 24'sd17;
      oct_y = -24'sd9;
      oct_z = 24'sd5;
      oct_in_valid = 1'b1;
      @(posedge clk); #1;
      @(negedge clk);
      oct_in_valid = 1'b0;
      @(posedge clk); #1;
      @(negedge clk);
      rst_n = 1'b0;
      @(posedge clk); #1;
      oct_canceled = oct_canceled + 1;
      if (oct_out_valid || cube_out_valid)
        $fatal(1, "reset did not clear output valid");
      @(negedge clk);
      rst_n = 1'b1;
      repeat (DIV_CYCLES+2) begin
        @(posedge clk); #1;
        if (oct_out_valid)
          $fatal(1, "reset-canceled oct input escaped later");
      end
    end
  endtask

  initial begin
    oct_in_valid = 1'b0;
    oct_x = '0;
    oct_y = '0;
    oct_z = '0;
    oct_out_ready = 1'b1;
    cube_in_valid = 1'b0;
    cube_x = '0;
    cube_y = '0;
    cube_z = '0;
    cube_out_ready = 1'b1;

    repeat (3) @(posedge clk);
    @(negedge clk);
    rst_n = 1'b1;

    check_oct(0, 0, 0, 1'b1);
    check_oct(1, 0, 0, 1'b0);
    check_oct(-1, 0, 0, 1'b0);
    check_oct(0, 1, 0, 1'b0);
    check_oct(0, -1, 0, 1'b0);
    check_oct(0, 0, 1, 1'b1);
    check_oct(0, 0, -1, 1'b0);
    check_oct(8388607, 8388607, 8388607, 1'b0);
    check_oct(-8388608, -8388608, -8388608, 1'b1);
    check_oct(-8388608, 8388607, -1, 1'b0);
    check_oct(8388607, -8388608, 1, 1'b0);

    check_cube(0, 0, 0, 1'b1);
    check_cube(1, 0, 0, 1'b0);
    check_cube(-1, 0, 0, 1'b0);
    check_cube(0, 1, 0, 1'b0);
    check_cube(0, -1, 0, 1'b0);
    check_cube(0, 0, 1, 1'b1);
    check_cube(0, 0, -1, 1'b0);
    check_cube(1, 1, 1, 1'b0);       // X tie owner
    check_cube(0, -7, -7, 1'b0);     // Y tie owner
    check_cube(8388607, 8388607, 8388607, 1'b0);
    check_cube(-8388608, -8388608, -8388608, 1'b1);
    check_cube(-8388608, 8388607, -1, 1'b0);

    lcg = 32'h5a17c9e3;
    repeat (40) begin
      lcg = lcg * 1664525 + 1013904223;
      rx = $signed(lcg[23:0]);
      lcg = lcg * 1664525 + 1013904223;
      ry = $signed(lcg[23:0]);
      lcg = lcg * 1664525 + 1013904223;
      rz = $signed(lcg[23:0]);
      check_oct(rx, ry, rz, (tests_run % 9) == 0);
      check_cube(rx, ry, rz, (tests_run % 11) == 0);
    end

    reset_mid_oct_divide();
    check_oct(31, -19, 7, 1'b0);
    check_cube(31, -19, 7, 1'b0);

    if (oct_accepted != oct_retired + oct_canceled)
      $fatal(1, "oct conservation accepted=%0d retired=%0d canceled=%0d",
             oct_accepted, oct_retired, oct_canceled);
    if (cube_accepted != cube_retired)
      $fatal(1, "cube conservation accepted=%0d retired=%0d",
             cube_accepted, cube_retired);

    $display("PASS_WORLDMAP_NATIVE_A3 tests=%0d div_cycles=%0d nonzero_retire_latency=%0d conservative_accept_interval=%0d",
             tests_run, DIV_CYCLES, DIV_CYCLES+1, DIV_CYCLES+2);
    $finish;
  end

endmodule
