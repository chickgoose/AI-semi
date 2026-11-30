// Dense synchronous world count memory, serialized read-modify-write.
// Reset scrubs one entry per cycle; no uncharged combinational giant reset.
// Counts represent event activity, NOT brightness or object occupancy.
module wm_world_count_memory #(
    parameter integer ADDRESS_BITS=18,
    parameter integer COUNT_BITS=32
) (
    input wire clk, input wire rst_n,
    input wire in_valid, output wire in_ready,
    input wire [31:0] in_addr, input wire in_polarity, input wire in_error,
    output reg result_valid, input wire result_ready,
    output reg result_error,
    input wire [ADDRESS_BITS-1:0] probe_addr,
    output reg [COUNT_BITS-1:0] probe_on, probe_off,
    output wire initialized
);
    localparam integer DEPTH=1<<ADDRESS_BITS;
    reg [2*COUNT_BITS-1:0] memory [0:DEPTH-1];
    reg scrubbing, pending;
    reg [ADDRESS_BITS-1:0] scrub_addr, saved_addr;
    reg saved_polarity;
    reg [2*COUNT_BITS-1:0] saved_word;
    wire [COUNT_BITS-1:0] selected_count=saved_polarity ?
        saved_word[2*COUNT_BITS-1:COUNT_BITS] : saved_word[COUNT_BITS-1:0];
    assign initialized=!scrubbing;
    assign in_ready=!scrubbing&&!pending&&!result_valid;
    always @(posedge clk) begin
        if (!rst_n) begin
            scrubbing<=1; scrub_addr<=0; pending<=0;
            result_valid<=0; result_error<=0; probe_on<=0; probe_off<=0;
            saved_addr<=0; saved_polarity<=0; saved_word<=0;
        end else if (scrubbing) begin
            memory[scrub_addr]<=0;
            if (scrub_addr==DEPTH-1) scrubbing<=0;
            else scrub_addr<=scrub_addr+1'b1;
        end else begin
            // Diagnostic synchronous read; same-edge write sees previous content.
            {probe_on,probe_off}<=memory[probe_addr];
            if (result_valid&&result_ready) result_valid<=0;
            if (in_valid&&in_ready) begin
                if (in_error||(in_addr>=DEPTH)) begin
                    result_valid<=1; result_error<=1;
                end else begin
                    saved_addr<=in_addr[ADDRESS_BITS-1:0]; saved_polarity<=in_polarity;
                    saved_word<=memory[in_addr[ADDRESS_BITS-1:0]]; pending<=1;
                end
            end
            if (pending) begin
                pending<=0; result_valid<=1; result_error<=&selected_count;
                if (!(&selected_count)) begin
                    if (saved_polarity)
                        memory[saved_addr]<={selected_count+1'b1,saved_word[COUNT_BITS-1:0]};
                    else
                        memory[saved_addr]<={saved_word[2*COUNT_BITS-1:COUNT_BITS],selected_count+1'b1};
                end
            end
        end
    end
endmodule
