// Common supplied-pose rotation. Not a pose estimator or calibration ROM.
// Signed ray24 * signed Q2.16 coefficient18 -> three guarded44-bit sums.
// Arithmetic shift rounds toward negative infinity; overflow is explicit.
module wm_rotate_ray (
    input wire clk, input wire rst_n,
    input wire in_valid, output wire in_ready,
    input wire signed [23:0] in_x, in_y, in_z,
    input wire signed [17:0] r00, r01, r02, r10, r11, r12, r20, r21, r22,
    output reg out_valid, input wire out_ready,
    output reg signed [23:0] out_x, out_y, out_z,
    output reg out_error
);
    wire signed [41:0] p00=in_x*r00, p01=in_y*r01, p02=in_z*r02;
    wire signed [41:0] p10=in_x*r10, p11=in_y*r11, p12=in_z*r12;
    wire signed [41:0] p20=in_x*r20, p21=in_y*r21, p22=in_z*r22;
    wire signed [43:0] sx={{2{p00[41]}},p00}+{{2{p01[41]}},p01}+{{2{p02[41]}},p02};
    wire signed [43:0] sy={{2{p10[41]}},p10}+{{2{p11[41]}},p11}+{{2{p12[41]}},p12};
    wire signed [43:0] sz={{2{p20[41]}},p20}+{{2{p21[41]}},p21}+{{2{p22[41]}},p22};
    wire signed [43:0] qx=sx>>>16, qy=sy>>>16, qz=sz>>>16;
    wire overflow=(qx>44'sd8388607)||(qx< -44'sd8388608)||
                  (qy>44'sd8388607)||(qy< -44'sd8388608)||
                  (qz>44'sd8388607)||(qz< -44'sd8388608);
    assign in_ready=!out_valid||out_ready;
    always @(posedge clk) begin
        if (!rst_n) begin
            out_valid<=0; out_x<=0; out_y<=0; out_z<=0; out_error<=0;
        end else if (in_ready) begin
            out_valid<=in_valid;
            if (in_valid) begin
                out_x<=qx[23:0]; out_y<=qy[23:0]; out_z<=qz[23:0];
                out_error<=overflow||((qx==0)&&(qy==0)&&(qz==0));
            end
        end
    end
endmodule
