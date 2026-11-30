`timescale 1ns/1ps

// Replaceable candidate cell for the unchanged frozen common TB.  All
// behavior is in the charged owner+wrapper hierarchy; this interface shell
// adds no storage or policy.
module aer_ganghee_native_binding #(
  parameter int NUM_SOURCES  = 16,
  parameter int ADDR_WIDTH   = 16,
  parameter int RETIRE_LANES = 2,
  parameter int FIFO_DEPTH   = 0,
  parameter int SOURCE_WIDTH = (NUM_SOURCES <= 1) ? 1 : $clog2(NUM_SOURCES)
) (aer_bench_if bench);
  a3_k2_zero_feature_wrapper #(
    .NUM_SOURCES  (NUM_SOURCES),
    .ADDR_WIDTH   (ADDR_WIDTH),
    .RETIRE_LANES (RETIRE_LANES),
    .SOURCE_WIDTH (SOURCE_WIDTH)
  ) normalized (
    .clk           (bench.clk),
    .rst_n         (bench.rst_n),
    .source_valid  (bench.source_valid),
    .source_event  (bench.source_event),
    .source_ready  (bench.source_ready),
    .retire_valid  (bench.retire_valid),
    .retire_ready  (bench.retire_ready),
    .retire_event  (bench.retire_event),
    .retire_source (bench.retire_source)
  );

  initial begin
    if (NUM_SOURCES != 16 || ADDR_WIDTH != 16 || RETIRE_LANES != 2 ||
        SOURCE_WIDTH != 4)
      $fatal(1, "A3_K2_BINDING frozen parameters are N16/A16/K2/S4");
    if (FIFO_DEPTH < 0)
      $fatal(1, "A3_K2_BINDING FIFO_DEPTH is compatibility-only");
  end
endmodule
