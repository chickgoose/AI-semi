`timescale 1ns/1ps

module a3_k2_normalized_direct_tb;
  logic clk = 1'b0;
  always #5 clk = ~clk;

  logic rst_n;
  logic [15:0] source_valid;
  logic [15:0] source_event [16];
  wire [15:0] source_ready;
  wire [1:0] retire_valid;
  logic [1:0] retire_ready;
  wire [15:0] retire_event [2];
  wire [3:0] retire_source [2];

  integer accepted_count;
  integer delivered_count;
  integer generated_count;
  integer accepted_live [16];
  logic [15:0] accepted_event [16];
  integer source;
  integer lane;
  integer cycle;
  integer consecutive_k2;
  integer previous_count;

  a3_k2_zero_feature_wrapper dut (
    .clk(clk), .rst_n(rst_n),
    .source_valid(source_valid), .source_event(source_event),
    .source_ready(source_ready),
    .retire_valid(retire_valid), .retire_ready(retire_ready),
    .retire_event(retire_event), .retire_source(retire_source)
  );

  task automatic fail(input string reason);
    begin
      $display("A3_K2_PROMOTION_FAIL cycle=%0d reason=%s", cycle, reason);
      $fatal(1, "A3_K2_PROMOTION_FAIL %s", reason);
    end
  endtask

  task automatic offer(input integer address, input logic [15:0] event_value);
    begin
      if (source_valid[address] || accepted_live[address])
        fail($sformatf("test offered occupied source=%0d", address));
      source_event[address] = event_value;
      source_valid[address] = 1'b1;
      generated_count = generated_count + 1;
    end
  endtask

  task automatic expect_count(input logic [1:0] expected);
    begin
      if (retire_valid !== ((expected == 0) ? 2'b00 :
                            (expected == 1) ? 2'b01 : 2'b11))
        fail($sformatf("count mismatch expected=%0d retire_valid=%b owner=%0d",
                       expected, retire_valid, dut.owner_count));
      if (dut.owner_count !== expected)
        fail($sformatf("owner count mismatch expected=%0d actual=%0d",
                       expected, dut.owner_count));
      if ((expected >= 1) &&
          (retire_source[0] !== dut.owner_addr0 ||
           retire_event[0] !== source_event[dut.owner_addr0]))
        fail("lane0 is not exact owner g0 mapping");
      if ((expected == 2) &&
          (retire_source[1] !== dut.owner_addr1 ||
           retire_event[1] !== source_event[dut.owner_addr1]))
        fail("lane1 is not exact ordered owner g1 mapping");
    end
  endtask

  task automatic wait_for_count(input logic [1:0] expected);
    integer timeout;
    begin
      timeout = 0;
      while ((dut.owner_count !== expected) && timeout < 16) begin
        @(negedge clk);
        timeout = timeout + 1;
      end
      if (timeout >= 16)
        fail($sformatf("timeout waiting for count=%0d", expected));
      expect_count(expected);
    end
  endtask

  task automatic wait_for_quiet;
    integer timeout;
    begin
      timeout = 0;
      while (((source_valid != 0) || (retire_valid != 0)) && timeout < 64) begin
        @(negedge clk);
        timeout = timeout + 1;
      end
      if (timeout >= 64)
        fail("drain timeout");
      expect_count(0);
      for (source = 0; source < 16; source = source + 1)
        if (accepted_live[source] != 0)
          fail($sformatf("accepted event not drained source=%0d", source));
    end
  endtask

  // Same-edge accept then completion ordering matches the unchanged common TB.
  always @(posedge clk) begin
    cycle = cycle + 1;
    if (rst_n) begin
      if (retire_valid == 2'b10)
        fail("retire lane hole");
      if (retire_valid == 2'b11 && retire_source[0] == retire_source[1])
        fail("duplicate source in K2 completion");
      if ((source_ready & ~source_valid) != 0)
        fail("source_ready acknowledged a non-pending source");

      for (source = 0; source < 16; source = source + 1) begin
        if (source_valid[source] && source_ready[source]) begin
          if (accepted_live[source] != 0)
            fail($sformatf("duplicate acceptance source=%0d", source));
          accepted_live[source] = 1;
          accepted_event[source] = source_event[source];
          accepted_count = accepted_count + 1;
          source_valid[source] <= 1'b0;
        end
      end

      for (lane = 0; lane < 2; lane = lane + 1) begin
        if (retire_valid[lane] && retire_ready[lane]) begin
          source = retire_source[lane];
          if (accepted_live[source] == 0)
            fail($sformatf("phantom or duplicate completion lane=%0d source=%0d",
                           lane, source));
          if (retire_event[lane] !== accepted_event[source])
            fail($sformatf("event corruption lane=%0d source=%0d", lane, source));
          accepted_live[source] = 0;
          delivered_count = delivered_count + 1;
        end
      end

      if (retire_valid == 2'b11 && retire_ready == 2'b11) begin
        if (previous_count == 2)
          consecutive_k2 = consecutive_k2 + 1;
        previous_count = 2;
      end else if (retire_valid != 0) begin
        previous_count = 1;
      end else begin
        previous_count = 0;
      end
    end
  end

  initial begin
    rst_n = 1'b0;
    source_valid = '0;
    retire_ready = 2'b00;
    accepted_count = 0;
    delivered_count = 0;
    generated_count = 0;
    cycle = 0;
    consecutive_k2 = 0;
    previous_count = 0;
    for (source = 0; source < 16; source = source + 1) begin
      source_event[source] = '0;
      accepted_live[source] = 0;
      accepted_event[source] = '0;
    end

    repeat (3) @(posedge clk);
    #1;
    if (retire_valid != 0 || source_ready != 0)
      fail("reset did not suppress normalized handshakes");
    @(negedge clk);
    rst_n = 1'b1;
    retire_ready = 2'b00;
    @(posedge clk);
    @(negedge clk);
    expect_count(0);
    $display("A3_K2_PROMOTION_COUNT0_PASS");

    // Count=1 and held-valid/payload stability under an atomic 00 stall.
    offer(5, 16'h5101);
    @(posedge clk);
    @(negedge clk);
    expect_count(1);
    if (source_ready != 0)
      fail("count1 accepted during stall");
    repeat (2) begin
      logic [15:0] held_event;
      logic [3:0] held_source;
      held_event = retire_event[0];
      held_source = retire_source[0];
      @(posedge clk);
      @(negedge clk);
      expect_count(1);
      if (retire_event[0] !== held_event || retire_source[0] !== held_source)
        fail("count1 held offer changed");
    end
    retire_ready = 2'b11;
    @(posedge clk);
    @(negedge clk);
    expect_count(0);
    if (accepted_count != 1 || delivered_count != 1)
      fail("count1 accept/delivery mismatch");
    $display("A3_K2_PROMOTION_COUNT1_HELD_PASS");

    // Count=2 ordered mapping and atomic stall/commit.
    retire_ready = 2'b00;
    offer(0, 16'h0002);
    offer(12, 16'hc002);
    @(posedge clk);
    @(negedge clk);
    expect_count(2);
    if (source_ready != 0)
      fail("count2 partially accepted during stall");
    @(posedge clk);
    @(negedge clk);
    expect_count(2);
    retire_ready = 2'b11;
    @(posedge clk);
    @(negedge clk);
    expect_count(0);
    if (accepted_count != 3 || delivered_count != 3)
      fail("count2 atomic conservation mismatch");
    $display("A3_K2_PROMOTION_COUNT2_ORDER_ATOMIC_PASS");

    // Persistent cohort proves registered back-to-back K2 completions with no
    // intermediate binding storage or bubble.
    for (source = 0; source < 16; source = source + 1)
      offer(source, 16'h8000 + source);
    retire_ready = 2'b11;
    wait_for_quiet();
    if (consecutive_k2 < 7)
      fail($sformatf("insufficient back-to-back K2 completions=%0d", consecutive_k2));
    if (accepted_count != 19 || delivered_count != 19)
      fail("persistent cohort conservation mismatch");
    $display("A3_K2_PROMOTION_BACK_TO_BACK_PASS");

    // Hold a live K2 offer, assert reset before commit, then release and drain
    // the still-held source latches.  No reset-cycle completion is permitted.
    retire_ready = 2'b00;
    offer(1, 16'h1003);
    offer(14, 16'he003);
    @(posedge clk);
    @(negedge clk);
    expect_count(2);
    rst_n = 1'b0;
    #1;
    if (retire_valid != 0 || source_ready != 0)
      fail("held offer leaked through reset");
    @(posedge clk);
    @(negedge clk);
    if (retire_valid != 0 || source_ready != 0)
      fail("reset edge did not clear owner offer");
    rst_n = 1'b1;
    @(posedge clk);
    @(negedge clk);
    expect_count(2);
    retire_ready = 2'b11;
    wait_for_quiet();
    if (accepted_count != generated_count || delivered_count != generated_count)
      fail($sformatf("final conservation generated=%0d accepted=%0d delivered=%0d",
                     generated_count, accepted_count, delivered_count));
    $display("A3_K2_PROMOTION_RESET_DRAIN_PASS");

    repeat (4) @(posedge clk);
    #1;
    if (retire_valid != 0 || source_ready != 0)
      fail("quiet guard observed stale completion");
    $display("A3_K2_ZERO_FEATURE_PROMOTION_DIRECT_PASS generated=%0d", generated_count);
    $finish;
  end
endmodule
