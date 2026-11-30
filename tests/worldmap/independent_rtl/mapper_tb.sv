module tb;
parameter KIND=0, WL=9, HL=8;
reg clk=0; always #5 clk=~clk;
reg rst_n=0,iv=0,orr=0;
reg signed [23:0] x=0,y=0,z=0;
wire ir,ov,oe; wire[31:0] oa;
generate if(KIND==0) begin
wm_octa_mapper #(.WIDTH_LOG2(WL),.HEIGHT_LOG2(HL)) dut(clk,rst_n,iv,ir,x,y,z,ov,orr,oa,oe);
end else begin
wm_cube_mapper #(.WIDTH_LOG2(WL),.HEIGHT_LOG2(HL)) dut(clk,rst_n,iv,ir,x,y,z,ov,orr,oa,oe);
end endgenerate
function automatic [31:0] oracle(input reg signed[23:0] xx,yy,zz);
longint signed a,b,c,aa,bb,cc,d,u,v,f,ix,iy,w,h;
begin
a=xx;b=yy;c=zz;aa=a<0?-a:a;bb=b<0?-b:b;cc=c<0?-c:c;
w=64'd1<<WL;h=64'd1<<HL;f=0;
if(KIND==0) begin
d=aa+bb+cc;
if(c<0) begin u=(a<0?-1:1)*(d-bb);v=(b<0?-1:1)*(d-aa);end
else begin u=a;v=b;end
end else begin
if(aa>=bb && aa>=cc) begin d=aa;v=b;if(a>0)begin f=0;u=-c;end else begin f=1;u=c;end end
else if(bb>=cc)begin d=bb;u=a;if(b>0)begin f=2;v=-c;end else begin f=3;v=c;end end
else begin d=cc;v=b;if(c>0)begin f=4;u=a;end else begin f=5;u=-a;end end
end
if(d==0) oracle=0;
else begin ix=w*(u+d)/(2*d);iy=h*(d-v)/(2*d);if(ix==w)ix=w-1;if(iy==h)iy=h-1;oracle=f*w*h+iy*w+ix;end
end
endfunction
integer checked=0;
task automatic check(input reg signed[23:0] xx,yy,zz);
reg[31:0] expected,held;reg expected_error;integer age,j;
begin
expected=oracle(xx,yy,zz);expected_error=(xx==0&&yy==0&&zz==0);
@(negedge clk);while(!ir)@(negedge clk);
x=xx;y=yy;z=zz;iv=1;orr=0;
@(negedge clk);iv=0;x=24'h13579b;y=24'hfedcba;z=24'h812345;age=0;
while(!ov)begin @(negedge clk);age=age+1;if(age>100)$fatal(1,"timeout");end
if(oa!==expected||oe!==expected_error)$fatal(1,"MISMATCH kind=%0d xyz=%0d,%0d,%0d got=%0d,%0b expected=%0d,%0b",KIND,xx,yy,zz,oa,oe,expected,expected_error);
held=oa;
for(j=0;j<3;j=j+1)begin @(negedge clk);x=x+123;y=y-765;z=~z;if(!ov||oa!==held||oe!==expected_error)$fatal(1,"stall unstable");end
orr=1;@(negedge clk);orr=0;
repeat(2)begin @(negedge clk);if(ov)$fatal(1,"duplicate");end
checked=checked+1;
end
endtask
reg signed[23:0] vals[0:6];integer i,j,k;reg[31:0] rng=32'h9182026;
function automatic [31:0] next_random(input reg[31:0] old);
reg[31:0] t;begin t=old^(old<<13);t=t^(t>>17);next_random=t^(t<<5);end endfunction
reg signed[23:0] rx,ry,rz;
initial begin
repeat(2)@(negedge clk);rst_n=1;
vals[0]=-8388608;vals[1]=-8388607;vals[2]=-1;vals[3]=0;vals[4]=1;vals[5]=8388606;vals[6]=8388607;
for(i=0;i<7;i=i+1)for(j=0;j<7;j=j+1)for(k=0;k<7;k=k+1)check(vals[i],vals[j],vals[k]);
for(i=0;i<1000;i=i+1)begin rng=next_random(rng);rx=rng[23:0];rng=next_random(rng);ry=rng[23:0];rng=next_random(rng);rz=rng[23:0];check(rx,ry,rz);end
// Reset discards one already accepted transaction, including held output.
@(negedge clk);while(!ir)@(negedge clk);iv=1;x=12345;y=-34567;z=78901;
@(negedge clk);iv=0;rst_n=0;
@(negedge clk);rst_n=1;
repeat(30)begin @(negedge clk);if(ov)$fatal(1,"pre-reset event leaked");end
check(1,2,3);
$display("PASS kind=%0d WL=%0d HL=%0d cases=%0d full24 extremes/random/zero/stall/reset",KIND,WL,HL,checked);$finish;
end
endmodule
