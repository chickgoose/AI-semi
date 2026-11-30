module tb;
reg clk=0;always #5 clk=~clk;
reg rst_n=0,iv=0,orr=0;
reg signed[23:0] x=0,y=0,z=0;
reg signed[17:0] r[0:8];
wire ir,ov,oe;wire signed[23:0] ox,oy,oz;
wm_rotate_ray dut(clk,rst_n,iv,ir,x,y,z,r[0],r[1],r[2],r[3],r[4],r[5],r[6],r[7],r[8],ov,orr,ox,oy,oz,oe);
integer checked=0;
task automatic check(input reg signed[23:0] xx,yy,zz);
longint signed a,b,c,p[0:8],q[0:2];reg[23:0] ex,ey,ez;reg ee;integer j;
begin
a=xx;b=yy;c=zz;
for(j=0;j<9;j=j+1)begin case(j%3)0:p[j]=a*r[j];1:p[j]=b*r[j];2:p[j]=c*r[j];endcase end
for(j=0;j<3;j=j+1)q[j]=(p[3*j]+p[3*j+1]+p[3*j+2])>>>16;
ex=q[0];ey=q[1];ez=q[2];
ee=(q[0]==0&&q[1]==0&&q[2]==0);
for(j=0;j<3;j=j+1)if(q[j]>8388607||q[j]<-8388608)ee=1;
@(negedge clk);x=xx;y=yy;z=zz;iv=1;orr=0;if(!ir)$fatal(1,"not ready");
@(negedge clk);iv=0;if(!ov||ox!==ex||oy!==ey||oz!==ez||oe!==ee)$fatal(1,"rotation mismatch xyz=%0d,%0d,%0d got=%0d,%0d,%0d err%0b expected=%0d,%0d,%0d err%0b",xx,yy,zz,ox,oy,oz,oe,$signed(ex),$signed(ey),$signed(ez),ee);
for(j=0;j<3;j=j+1)begin x=~x;y=y+12345;z=z-23456;@(negedge clk);if(ir||!ov||ox!==ex||oy!==ey||oz!==ez||oe!==ee)$fatal(1,"rotation held output unstable");end
orr=1;@(negedge clk);orr=0;if(ov)$fatal(1,"rotation duplicate");checked=checked+1;
end
endtask
reg[31:0] rng=32'h6140926;
function automatic[31:0] next_random(input reg[31:0]old);reg[31:0]t;begin t=old^(old<<13);t=t^(t>>17);next_random=t^(t<<5);end endfunction
integer i,j;reg signed[23:0]a,b,c;
initial begin
for(j=0;j<9;j=j+1)r[j]=0;
repeat(2)@(negedge clk);rst_n=1;
r[0]=65536;r[4]=65536;r[8]=65536;
check(-8388608,8388607,-1);check(0,0,0);check(1,2,3);
r[0]=0;r[1]=-65536;r[3]=65536;r[4]=0;
check(-8388608,8388607,123456);check(8388607,-8388608,-123456);
for(j=0;j<9;j=j+1)r[j]=-131072;
check(-8388608,-8388608,-8388608);check(8388607,8388607,8388607);
for(i=0;i<1000;i=i+1)begin
for(j=0;j<9;j=j+1)begin rng=next_random(rng);r[j]=rng[17:0];end
rng=next_random(rng);a=rng[23:0];rng=next_random(rng);b=rng[23:0];rng=next_random(rng);c=rng[23:0];check(a,b,c);
end
@(negedge clk);iv=1;x=123;y=456;z=789;
@(negedge clk);iv=0;rst_n=0;
@(negedge clk);rst_n=1;if(ov)$fatal(1,"reset leaked held output");
$display("PASS rotation cases=%0d full24 xyz/full18 coefficients/signed floors/overflow/zero/stall/reset",checked);$finish;
end
endmodule
