`timescale 1ns/1ps

module scale240_shared_batch_overflow_tb #(
  parameter int OV_DEPTH = 3,
  parameter int EXHAUSTIVE = 0
);
  localparam int TAG_W = 32;
  localparam int OCC_W = $clog2(OV_DEPTH + 1);
  localparam int RANDOM_CYCLES = 12000;

  logic clk_i = 1'b0;
  always #5 clk_i = ~clk_i;

  logic rst_i;
  logic batch_valid_i;
  logic batch_ready_o;
  logic [15:0] batch_mask_i;
  logic [15:0] batch_polarity_i;
  logic [TAG_W-1:0] batch_tag_i;
  logic head_valid_o;
  logic head_ready_i;
  logic [15:0] head_drain_mask_i;
  logic [15:0] head_mask_o;
  logic [15:0] head_polarity_o;
  logic [TAG_W-1:0] head_tag_o;
  logic [15:0] drain_fire_mask_o;
  logic empty_o;
  logic full_o;
  logic [OCC_W-1:0] occupancy_o;
  logic enqueue_blocked_o;
  logic drain_protocol_error_o;

  logic [15:0] model_mask [0:OV_DEPTH-1];
  logic [15:0] model_polarity [0:OV_DEPTH-1];
  logic [TAG_W-1:0] model_tag [0:OV_DEPTH-1];
  integer model_count;
  logic model_protocol_error;
  logic last_batch_transfer;
  logic [15:0] expected_drain;
  logic expected_pop;
  logic expected_ready;
  logic expected_store;
  logic [15:0] last_seen_source;
  logic [TAG_W-1:0] last_source_tag [0:15];
  integer checked_cycles;
  integer full_replace_count;
  integer partial_drain_count;
  integer simultaneous_count;
  integer source_order_checks;

  integer index;
  integer source;
  integer mask_value;
  integer random_seed;
  integer random_value;
  logic [TAG_W-1:0] next_tag;

  scale240_shared_batch_overflow #(
    .TAG_W(TAG_W),
    .OV_DEPTH(OV_DEPTH)
  ) dut (
    .clk_i,
    .rst_i,
    .batch_valid_i,
    .batch_ready_o,
    .batch_mask_i,
    .batch_polarity_i,
    .batch_tag_i,
    .head_valid_o,
    .head_ready_i,
    .head_drain_mask_i,
    .head_mask_o,
    .head_polarity_o,
    .head_tag_o,
    .drain_fire_mask_o,
    .empty_o,
    .full_o,
    .occupancy_o,
    .enqueue_blocked_o,
    .drain_protocol_error_o
  );

  task automatic compare_observable_state;
    begin
      if (empty_o !== (model_count == 0))
        $fatal(1, "empty mismatch depth=%0d model_count=%0d", OV_DEPTH, model_count);
      if (full_o !== (model_count == OV_DEPTH))
        $fatal(1, "full mismatch depth=%0d model_count=%0d", OV_DEPTH, model_count);
      if (occupancy_o !== OCC_W'(model_count))
        $fatal(1, "occupancy mismatch depth=%0d got=%0d expected=%0d",
               OV_DEPTH, occupancy_o, model_count);
      if (head_valid_o !== (model_count != 0))
        $fatal(1, "head valid mismatch depth=%0d", OV_DEPTH);
      if (model_count == 0) begin
        if ((head_mask_o !== 16'b0) || (head_polarity_o !== 16'b0) ||
            (head_tag_o !== TAG_W'(0)))
          $fatal(1, "empty payload is not canonical zero depth=%0d", OV_DEPTH);
      end else begin
        if (head_mask_o !== model_mask[0])
          $fatal(1, "head mask mismatch depth=%0d got=%h expected=%h",
                 OV_DEPTH, head_mask_o, model_mask[0]);
        if (head_polarity_o !== model_polarity[0])
          $fatal(1, "head polarity mismatch depth=%0d got=%h expected=%h",
                 OV_DEPTH, head_polarity_o, model_polarity[0]);
        if (head_tag_o !== model_tag[0])
          $fatal(1, "head tag mismatch depth=%0d got=%h expected=%h",
                 OV_DEPTH, head_tag_o, model_tag[0]);
      end
      if (drain_protocol_error_o !== model_protocol_error)
        $fatal(1, "protocol error mismatch depth=%0d got=%b expected=%b",
               OV_DEPTH, drain_protocol_error_o, model_protocol_error);
    end
  endtask

  task automatic model_reset;
    begin
      model_count = 0;
      model_protocol_error = 1'b0;
      last_batch_transfer = 1'b0;
      last_seen_source = '0;
      for (index = 0; index < OV_DEPTH; index = index + 1) begin
        model_mask[index] = '0;
        model_polarity[index] = '0;
        model_tag[index] = '0;
      end
      for (index = 0; index < 16; index = index + 1)
        last_source_tag[index] = '0;
    end
  endtask

  task automatic apply_reset;
    begin
      rst_i = 1'b1;
      batch_valid_i = 1'b0;
      batch_mask_i = '0;
      batch_polarity_i = '0;
      batch_tag_i = '0;
      head_ready_i = 1'b0;
      head_drain_mask_i = '0;
      @(posedge clk_i);
      model_reset();
      #1 compare_observable_state();
      @(negedge clk_i);
      rst_i = 1'b0;
    end
  endtask

  task automatic step_and_check(input logic check_source_order);
    logic [15:0] previous_head_mask;
    logic [15:0] previous_head_polarity;
    logic [TAG_W-1:0] previous_head_tag;
    logic [TAG_W-1:0] drained_tag;
    logic [15:0] extra_drain;
    integer shift_index;
    begin
      #1;
      compare_observable_state();

      previous_head_mask = (model_count == 0) ? 16'b0 : model_mask[0];
      previous_head_polarity =
        (model_count == 0) ? 16'b0 : model_polarity[0];
      previous_head_tag = (model_count == 0) ? TAG_W'(0) : model_tag[0];
      drained_tag = previous_head_tag;

      expected_drain = ((model_count != 0) && head_ready_i) ?
                       (head_drain_mask_i & previous_head_mask) : 16'b0;
      expected_pop = (expected_drain != 16'b0) &&
                     (expected_drain == previous_head_mask);
      expected_ready = (model_count < OV_DEPTH) || expected_pop;
      expected_ready = expected_ready && !rst_i;
      expected_store = batch_valid_i && expected_ready &&
                       (batch_mask_i != 16'b0);
      last_batch_transfer = batch_valid_i && expected_ready;

      if (batch_ready_o !== expected_ready)
        $fatal(1, "batch ready mismatch depth=%0d count=%0d", OV_DEPTH, model_count);
      if (enqueue_blocked_o !==
          (!rst_i && batch_valid_i && !expected_ready))
        $fatal(1, "blocked mismatch depth=%0d", OV_DEPTH);
      if (drain_fire_mask_o !== expected_drain)
        $fatal(1, "drain mask mismatch depth=%0d got=%h expected=%h",
               OV_DEPTH, drain_fire_mask_o, expected_drain);

      if ((model_count == OV_DEPTH) && expected_pop && expected_store)
        full_replace_count = full_replace_count + 1;
      if ((expected_drain != 16'b0) && !expected_pop)
        partial_drain_count = partial_drain_count + 1;
      if ((expected_drain != 16'b0) && expected_store)
        simultaneous_count = simultaneous_count + 1;

      @(posedge clk_i);

      if ((model_count != 0) && head_ready_i) begin
        extra_drain = head_drain_mask_i & ~previous_head_mask;
        if ((expected_drain == 16'b0) || (extra_drain != 16'b0))
          model_protocol_error = 1'b1;
      end

      if (check_source_order) begin
        for (source = 0; source < 16; source = source + 1) begin
          if (expected_drain[source]) begin
            if (last_seen_source[source] &&
                (drained_tag <= last_source_tag[source]))
              $fatal(1, "source order violation depth=%0d source=%0d old=%0d new=%0d",
                     OV_DEPTH, source, last_source_tag[source], drained_tag);
            last_seen_source[source] = 1'b1;
            last_source_tag[source] = drained_tag;
            source_order_checks = source_order_checks + 1;
          end
        end
      end

      if (expected_pop) begin
        for (shift_index = 0; shift_index < OV_DEPTH-1;
             shift_index = shift_index + 1) begin
          model_mask[shift_index] = model_mask[shift_index+1];
          model_polarity[shift_index] = model_polarity[shift_index+1];
          model_tag[shift_index] = model_tag[shift_index+1];
        end
        model_count = model_count - 1;
      end else if (expected_drain != 16'b0) begin
        model_mask[0] = previous_head_mask & ~expected_drain;
        model_polarity[0] = previous_head_polarity & ~expected_drain;
      end

      if (expected_store) begin
        model_mask[model_count] = batch_mask_i;
        model_polarity[model_count] = batch_polarity_i & batch_mask_i;
        model_tag[model_count] = batch_tag_i;
        model_count = model_count + 1;
      end

      checked_cycles = checked_cycles + 1;
      #1 compare_observable_state();
      @(negedge clk_i);
    end
  endtask

  task automatic drive_idle;
    begin
      batch_valid_i = 1'b0;
      batch_mask_i = '0;
      batch_polarity_i = '0;
      batch_tag_i = '0;
      head_ready_i = 1'b0;
      head_drain_mask_i = '0;
    end
  endtask

  initial begin
    rst_i = 1'b1;
    drive_idle();
    model_reset();
    checked_cycles = 0;
    full_replace_count = 0;
    partial_drain_count = 0;
    simultaneous_count = 0;
    source_order_checks = 0;
    random_seed = 32'h2400_a7b7;
    next_tag = 32'd100000;

    apply_reset();

    // Every vector mask is exercised in the depth-1 configuration. Polarity
    // contains inactive ones to prove canonical masking at the stored head.
    if (EXHAUSTIVE != 0) begin
      for (mask_value = 0; mask_value < 65536; mask_value = mask_value + 1) begin
        batch_valid_i = 1'b1;
        batch_mask_i = 16'(mask_value);
        batch_polarity_i = 16'(mask_value) ^ 16'hA5A5;
        batch_tag_i = TAG_W'(mask_value + 1);
        head_ready_i = 1'b0;
        head_drain_mask_i = '0;
        step_and_check(1'b0);
        if (!last_batch_transfer)
          $fatal(1, "exhaustive enqueue unexpectedly blocked mask=%h", mask_value);

        if (mask_value != 0) begin
          batch_valid_i = 1'b0;
          head_ready_i = 1'b1;
          head_drain_mask_i = 16'(mask_value);
          step_and_check(1'b0);
        end
      end
      if (model_count != 0)
        $fatal(1, "exhaustive phase did not drain");
    end

    apply_reset();

    // Partial drain and containment of malformed requests.
    batch_valid_i = 1'b1;
    batch_mask_i = 16'h000f;
    batch_polarity_i = 16'hffff;
    batch_tag_i = 32'd90;
    head_ready_i = 1'b0;
    step_and_check(1'b0);

    batch_valid_i = 1'b0;
    head_ready_i = 1'b1;
    head_drain_mask_i = 16'h0010; // no overlap: diagnose, do not mutate
    step_and_check(1'b0);
    head_drain_mask_i = 16'h0005;
    step_and_check(1'b0);
    head_drain_mask_i = 16'h8002; // remove bit 1, diagnose absent bit 15
    step_and_check(1'b0);
    head_drain_mask_i = 16'h0008;
    step_and_check(1'b0);
    if (model_count != 0 || !model_protocol_error)
      $fatal(1, "directed partial/error phase failed depth=%0d", OV_DEPTH);

    apply_reset();

    // Fill every physical slot, hold a blocked enqueue stable, then replace the
    // complete head on the same edge without reducing occupancy.
    for (index = 0; index < OV_DEPTH; index = index + 1) begin
      batch_valid_i = 1'b1;
      batch_mask_i = 16'(1 << (index % 16));
      batch_polarity_i = ~batch_mask_i;
      batch_tag_i = TAG_W'(100 + index);
      head_ready_i = 1'b0;
      head_drain_mask_i = '0;
      step_and_check(1'b0);
    end
    if (!full_o)
      $fatal(1, "directed fill did not reach full depth=%0d", OV_DEPTH);

    batch_valid_i = 1'b1;
    batch_mask_i = 16'h8001;
    batch_polarity_i = 16'hffff;
    batch_tag_i = 32'd999;
    head_ready_i = 1'b0;
    repeat (3) begin
      step_and_check(1'b0);
      if (last_batch_transfer)
        $fatal(1, "full enqueue transferred without pop depth=%0d", OV_DEPTH);
    end

    head_ready_i = 1'b1;
    head_drain_mask_i = model_mask[0];
    step_and_check(1'b0);
    if (model_count != OV_DEPTH)
      $fatal(1, "full replacement changed occupancy depth=%0d", OV_DEPTH);

    batch_valid_i = 1'b0;
    while (model_count != 0) begin
      head_ready_i = 1'b1;
      head_drain_mask_i = model_mask[0];
      step_and_check(1'b0);
    end

    apply_reset();

    // Randomized cycle-accurate queue comparison. Input offers obey ready/valid
    // hold semantics; drain masks are legal subsets so tags can check temporal
    // order independently for all 16 sources.
    drive_idle();
    for (index = 0; index < RANDOM_CYCLES; index = index + 1) begin
      if (!batch_valid_i || last_batch_transfer) begin
        random_value = $urandom(random_seed);
        batch_valid_i = (random_value[3:0] < 12);
        batch_mask_i = $urandom(random_seed);
        if ((index % 37) == 0)
          batch_mask_i = 16'b0;
        batch_polarity_i = $urandom(random_seed);
        batch_tag_i = next_tag;
        if (batch_valid_i)
          next_tag = next_tag + TAG_W'(1);
      end

      random_value = $urandom(random_seed);
      head_ready_i = (random_value[3:0] < 11);
      if ((model_count != 0) && head_ready_i) begin
        head_drain_mask_i = $urandom(random_seed) & model_mask[0];
        if (head_drain_mask_i == 16'b0)
          head_drain_mask_i = model_mask[0] &
            (~model_mask[0] + 16'b1); // least-significant remaining bit
      end else begin
        head_drain_mask_i = $urandom(random_seed);
      end
      step_and_check(1'b1);
    end

    batch_valid_i = 1'b0;
    while (model_count != 0) begin
      head_ready_i = 1'b1;
      head_drain_mask_i = model_mask[0];
      step_and_check(1'b1);
    end

    if (full_replace_count == 0 || partial_drain_count == 0 ||
        simultaneous_count == 0 || source_order_checks == 0)
      $fatal(1, "coverage hole depth=%0d replace=%0d partial=%0d simultaneous=%0d order=%0d",
             OV_DEPTH, full_replace_count, partial_drain_count,
             simultaneous_count, source_order_checks);

    $display("SCALE240_BATCH_OVERFLOW_PASS depth=%0d exhaustive=%0d cycles=%0d full_replace=%0d partial=%0d simultaneous=%0d source_order=%0d",
             OV_DEPTH, EXHAUSTIVE, checked_cycles, full_replace_count,
             partial_drain_count, simultaneous_count, source_order_checks);
    $finish;
  end
endmodule
