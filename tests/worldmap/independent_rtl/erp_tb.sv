module tb;
parameter WL=9,HL=8;
`include "wm_erp_constants_q30.svh"
reg clk=0;always #5 clk=~clk;
reg rst_n=0,iv=0,orr=0;reg signed[23:0]x=0,y=0,z=0;
wire ir,ov,oe;wire[31:0]oa;
reg[30:0] audit_cos[0:512],audit_sin[0:512],audit_elev[0:1024];
wm_erp_mapper #(.WIDTH_LOG2(WL),.HEIGHT_LOG2(HL))dut(clk,rst_n,iv,ir,x,y,z,ov,orr,oa,oe);
function automatic[31:0]oracle(input reg signed[23:0]xx,yy,zz);
longint signed a,b,c,u,v,quad,ix,iy,localbins,j,index,w,h;
reg[127:0] sq,norm,lhs,rhs;reg south;
begin
a=xx;b=yy;c=zz;w=64'd1<<WL;h=64'd1<<HL;localbins=w/4;
if(a==0&&b==0&&c==0)oracle=0;
else if(a==0&&c==0)oracle=(b>0?0:h-1)*w;
else begin
// Azimuth atan2(a,c), explicit quadrant+linear boundary count (not binary search).
if(a<0)begin if(c<0)begin quad=0;u=-c;v=-a;end else begin quad=1;u=-a;v=c;end end
else if(c>0)begin quad=2;u=c;v=a;end
else if(a>0)begin quad=3;u=a;v=-c;end
else begin quad=0;u=-c;v=0;end
ix=quad*localbins;
for(j=1;j<localbins;j=j+1)begin index=j<<(11-WL);if(audit_cos[index]*v>=audit_sin[index]*u)ix=ix+1;end
sq=b*b;norm=a*a+b*b+c*c;lhs=sq<<30;iy=0;
for(j=1;j<h;j=j+1)begin
index=j<<(10-HL);rhs=audit_elev[index]*norm;
if(2*j<h)south=(b<=0)||(lhs<=rhs);
else if(2*j==h)south=(b<=0);
else south=(b<0)&&(lhs>=rhs);
if(south)iy=iy+1;
end
oracle=iy*w+ix;
end
end
endfunction
integer checked=0;
task automatic check(input reg signed[23:0]xx,yy,zz);
reg[31:0] expected;reg ee;integer age,j;
begin
expected=oracle(xx,yy,zz);ee=xx==0&&yy==0&&zz==0;
@(negedge clk);while(!ir)@(negedge clk);x=xx;y=yy;z=zz;iv=1;orr=0;
@(negedge clk);iv=0;x=24'hf13579;y=24'h765432;z=24'hbabcde;age=0;
while(!ov)begin @(negedge clk);age=age+1;if(age>100)$fatal(1,"timeout");end
if(oa!==expected||oe!==ee)$fatal(1,"ERP mismatch xyz=%0d,%0d,%0d got=%0d err%0b expected=%0d err%0b",xx,yy,zz,oa,oe,expected,ee);
for(j=0;j<3;j=j+1)begin @(negedge clk);x=~x;y=y+23456;z=z-34567;if(!ov||oa!==expected||oe!==ee)$fatal(1,"stall unstable");end
orr=1;@(negedge clk);orr=0;
repeat(2)begin @(negedge clk);if(ov)$fatal(1,"duplicate");end
checked=checked+1;
end
endtask
reg signed[23:0]vals[0:8],rx,ry,rz;
reg[31:0]rng=32'h8420926;integer i,j,k;
function automatic[31:0]next_random(input reg[31:0]old);reg[31:0]t;begin t=old^(old<<13);t=t^(t>>17);next_random=t^(t<<5);end endfunction
initial begin
for(i=0;i<=512;i=i+1)begin audit_cos[i]=wm_erp_az_cos(i);audit_sin[i]=wm_erp_az_sin(i);end
for(i=0;i<=1024;i=i+1)audit_elev[i]=wm_erp_elev_sin2(i);
repeat(2)@(negedge clk);rst_n=1;
vals[0]=-8388608;vals[1]=-8388607;vals[2]=-4096;vals[3]=-1;vals[4]=0;vals[5]=1;vals[6]=4096;vals[7]=8388606;vals[8]=8388607;
for(i=0;i<9;i=i+1)for(j=0;j<9;j=j+1)for(k=0;k<9;k=k+1)check(vals[i],vals[j],vals[k]);
for(i=0;i<1000;i=i+1)begin rng=next_random(rng);rx=rng[23:0];rng=next_random(rng);ry=rng[23:0];rng=next_random(rng);rz=rng[23:0];check(rx,ry,rz);end
@(negedge clk);while(!ir)@(negedge clk);iv=1;x=12345;y=-34567;z=78901;
@(negedge clk);iv=0;rst_n=0;
@(negedge clk);rst_n=1;
repeat(35)begin @(negedge clk);if(ov)$fatal(1,"pre-reset event leaked");end
check(1,2,3);
$display("PASS ERP WL=%0d HL=%0d cases=%0d independent linear finite-boundary oracle/full24/zero/stall/reset",WL,HL,checked);$finish;
end
endmodule
