// Supplied calibrated ray and occurrence-time pose -> world address.
// Metadata is transported unchanged and never changes the geometry/arbitration.
// MAP_KIND: 0 ERP, 1 cube, 2 oct. One transaction in flight; no hidden queue.
module wm_rotate_map #(
    parameter integer MAP_KIND=2,
    parameter integer WIDTH_LOG2=9,
    parameter integer HEIGHT_LOG2=9
) (
    input wire clk, input wire rst_n,
    input wire in_valid, output wire in_ready,
    input wire signed [23:0] in_x,in_y,in_z,
    input wire signed [17:0] r00,r01,r02,r10,r11,r12,r20,r21,r22,
    input wire [31:0] in_tag, input wire in_polarity,
    output wire out_valid, input wire out_ready,
    output wire [31:0] out_addr, output wire out_error,
    output reg [31:0] out_tag, output reg out_polarity
);
    reg busy, saved_error;
    wire rot_ready, rot_valid, map_ready, rot_error, map_error;
    wire signed [23:0] wx,wy,wz;
    assign in_ready=!busy&&rot_ready;
    assign out_error=map_error||saved_error;
    wm_rotate_ray rotation (
        .clk(clk),.rst_n(rst_n),.in_valid(in_valid&&!busy),.in_ready(rot_ready),
        .in_x(in_x),.in_y(in_y),.in_z(in_z),
        .r00(r00),.r01(r01),.r02(r02),.r10(r10),.r11(r11),.r12(r12),
        .r20(r20),.r21(r21),.r22(r22),
        .out_valid(rot_valid),.out_ready(map_ready),
        .out_x(wx),.out_y(wy),.out_z(wz),.out_error(rot_error)
    );
    generate
        if (MAP_KIND==0) begin: erp
            wm_erp_mapper #(.WIDTH_LOG2(WIDTH_LOG2),.HEIGHT_LOG2(HEIGHT_LOG2)) mapper (
                .clk(clk),.rst_n(rst_n),.in_valid(rot_valid),.in_ready(map_ready),
                .in_x(wx),.in_y(wy),.in_z(wz),.out_valid(out_valid),
                .out_ready(out_ready),.out_addr(out_addr),.out_error(map_error));
        end else if (MAP_KIND==1) begin: cube
            wm_cube_mapper #(.WIDTH_LOG2(WIDTH_LOG2),.HEIGHT_LOG2(HEIGHT_LOG2)) mapper (
                .clk(clk),.rst_n(rst_n),.in_valid(rot_valid),.in_ready(map_ready),
                .in_x(wx),.in_y(wy),.in_z(wz),.out_valid(out_valid),
                .out_ready(out_ready),.out_addr(out_addr),.out_error(map_error));
        end else begin: octa
            wm_octa_mapper #(.WIDTH_LOG2(WIDTH_LOG2),.HEIGHT_LOG2(HEIGHT_LOG2)) mapper (
                .clk(clk),.rst_n(rst_n),.in_valid(rot_valid),.in_ready(map_ready),
                .in_x(wx),.in_y(wy),.in_z(wz),.out_valid(out_valid),
                .out_ready(out_ready),.out_addr(out_addr),.out_error(map_error));
        end
    endgenerate
    always @(posedge clk) begin
        if (!rst_n) begin busy<=0; saved_error<=0; out_tag<=0; out_polarity<=0; end
        else begin
            if (in_valid&&in_ready) begin
                busy<=1; saved_error<=0; out_tag<=in_tag; out_polarity<=in_polarity;
            end
            if (rot_valid&&map_ready) saved_error<=rot_error;
            if (out_valid&&out_ready) busy<=0;
        end
    end
endmodule
