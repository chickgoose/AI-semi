"""Actual RTL supplied-pose rotation -> mapper -> count-memory integration assay.

This boundary begins at calibrated ray, not a physical AER wire or pixel-ray ROM.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import re
import subprocess

from .benchmark import fixed_ray
from .geometry import cell_count, project_fixed


def rotation(ax, ay, az):
    cx,sx,cy,sy,cz,sz=math.cos(ax),math.sin(ax),math.cos(ay),math.sin(ay),math.cos(az),math.sin(az)
    return ((cz*cy,cz*sy*sx-sz*cx,cz*sy*cx+sz*sx),
            (sz*cy,sz*sy*sx+cz*cx,sz*sy*cx-cz*sx),(-sy,cy*sx,cy*cx))


def vectors(grid, seed=20260910, count=160):
    rng=random.Random(seed)
    records=[]
    for tag in range(count):
        ray=fixed_ray(tuple(rng.uniform(-1,1) for _ in range(3)))
        angles=tuple(rng.uniform(-math.pi,math.pi) for _ in range(3))
        coeff=tuple(round(x*65536) for row in rotation(*angles) for x in row)
        if tag==0: ray=(0,0,0)
        if tag==1: ray=(8388607,8388607,8388607); coeff=(65536,)*9
        rotated=tuple(sum(ray[j]*coeff[i*3+j] for j in range(3))>>16 for i in range(3))
        error=int(not any(rotated) or any(not -(1<<23)<=x<(1<<23) for x in rotated))
        address=0 if error else project_fixed(rotated,grid)
        records.append((*ray,*coeff,address,error,tag,tag%2))
    return records


TB = r'''
module tb;
localparam integer AB=@AB@;
localparam integer DEPTH=1<<AB;
reg clk=0; always #5 clk=~clk;
reg rst_n=0, in_valid=0, polarity=0;
wire in_ready, map_valid, map_ready, map_error, map_polarity;
reg signed [23:0] x=0,y=0,z=0;
reg signed [17:0] r00=0,r01=0,r02=0,r10=0,r11=0,r12=0,r20=0,r21=0,r22=0;
reg [31:0] tag=0;
wire [31:0] map_addr,map_tag;
reg result_ready=0;
wire result_valid,result_error,initialized;
reg [AB-1:0] probe_addr=0;
wire [31:0] probe_on,probe_off;
integer expected_on[0:DEPTH-1],expected_off[0:DEPTH-1];
integer cycles=0,accepted=0,mapped=0,committed=0,errors=0,complete=0;
integer fd,n,i,k,expected_addr,expected_error,expected_tag,expected_polarity;
integer before_complete,start_cycle,latency_min=1000000,latency_max=0;
reg was_stalled=0;
reg [31:0] held_addr,held_tag;
reg held_error,held_polarity;
wm_rotate_map #(.MAP_KIND(@KIND@),.WIDTH_LOG2(@WL@),.HEIGHT_LOG2(@HL@)) dut (
.clk(clk),.rst_n(rst_n),.in_valid(in_valid),.in_ready(in_ready),.in_x(x),.in_y(y),.in_z(z),
.r00(r00),.r01(r01),.r02(r02),.r10(r10),.r11(r11),.r12(r12),.r20(r20),.r21(r21),.r22(r22),
.in_tag(tag),.in_polarity(polarity),.out_valid(map_valid),.out_ready(map_ready),
.out_addr(map_addr),.out_error(map_error),.out_tag(map_tag),.out_polarity(map_polarity));
wm_world_count_memory #(.ADDRESS_BITS(AB)) mem (
.clk(clk),.rst_n(rst_n),.in_valid(map_valid),.in_ready(map_ready),
.in_addr(map_addr),.in_polarity(map_polarity),.in_error(map_error),
.result_valid(result_valid),.result_ready(result_ready),.result_error(result_error),
.probe_addr(probe_addr),.probe_on(probe_on),.probe_off(probe_off),.initialized(initialized));
always @(negedge clk) result_ready=(cycles%5!=0)&&(cycles%7!=0);
always @(posedge clk) begin
cycles=cycles+1;
if(cycles>3*DEPTH+100000) $fatal(1,"WATCHDOG");
if(rst_n) begin
 if(in_valid&&in_ready) begin accepted=accepted+1; start_cycle=cycles; end
 if(was_stalled && (!map_valid||map_addr!==held_addr||map_tag!==held_tag||
    map_error!==held_error||map_polarity!==held_polarity)) $fatal(1,"UNSTABLE_MAP");
 was_stalled=map_valid&&!map_ready;
 held_addr=map_addr;held_tag=map_tag;held_error=map_error;held_polarity=map_polarity;
 if(map_valid&&map_ready) begin
   mapped=mapped+1;
   if(map_tag!==expected_tag||map_polarity!==expected_polarity[0]||map_error!==expected_error[0])
      $fatal(1,"METADATA_OR_ERROR tag=%d expected=%d",map_tag,expected_tag);
   if(!expected_error) begin
     if(map_addr!==expected_addr) $fatal(1,"ADDRESS tag=%d got=%d expected=%d",map_tag,map_addr,expected_addr);
     if(map_polarity) expected_on[map_addr]=expected_on[map_addr]+1;
     else expected_off[map_addr]=expected_off[map_addr]+1;
   end
 end
 if(result_valid&&result_ready) begin
   complete=complete+1;
   if(result_error!==expected_error[0]) $fatal(1,"COMMIT_ERROR");
   if(result_error) errors=errors+1; else committed=committed+1;
   if(cycles-start_cycle<latency_min) latency_min=cycles-start_cycle;
   if(cycles-start_cycle>latency_max) latency_max=cycles-start_cycle;
 end
end else was_stalled=0;
end
initial begin
for(i=0;i<DEPTH;i=i+1) begin expected_on[i]=0;expected_off[i]=0;end
repeat(3) @(negedge clk); rst_n=1;
wait(initialized); @(negedge clk);
fd=$fopen("vectors.hex","r");if(fd==0)$fatal(1,"NO_VECTORS");
while(!$feof(fd)) begin
n=$fscanf(fd,"%h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h\n",
x,y,z,r00,r01,r02,r10,r11,r12,r20,r21,r22,expected_addr,expected_error,expected_tag,expected_polarity);
if(n==16) begin
tag=expected_tag;polarity=expected_polarity;before_complete=complete;in_valid=1;
@(posedge clk);while(!in_ready)@(posedge clk);
@(negedge clk);in_valid=0;
wait(complete>before_complete);@(negedge clk);
end else if(n!=-1)$fatal(1,"BAD_VECTOR");
end
$fclose(fd);
repeat(5)@(negedge clk);
if(accepted!=mapped||accepted!=committed+errors)$fatal(1,"CONSERVATION");
for(i=0;i<DEPTH;i=i+1)begin
probe_addr=i;@(posedge clk);#1;
if(probe_on!==expected_on[i]||probe_off!==expected_off[i])
 $fatal(1,"MEMORY addr=%d on=%d/%d off=%d/%d",i,probe_on,expected_on[i],probe_off,expected_off[i]);
@(negedge clk);
end
$display("PIPELINE_PASS accepted=%0d committed=%0d errors=%0d latency_min=%0d latency_max=%0d",accepted,committed,errors,latency_min,latency_max);
$finish;
end
endmodule
'''


def run(output, tool_manifest, profile='small'):
    root=Path(__file__).resolve().parents[1]
    tools=json.loads(tool_manifest.read_text())['simulator']
    output.mkdir(parents=True, exist_ok=True)
    summaries=[]
    for kind,number in [('erp',0),('cube',1),('oct',2)]:
        dimensions = {'erp':(1024,512),'cube':(512,512),'oct':(1024,1024)} if profile=='large' else {k:(8,8) for k in ('erp','cube','oct')}
        width,height=dimensions[kind]
        grid={'kind':kind,'width':width,'height':height}
        records=vectors(grid)
        path=output/kind
        path.mkdir(exist_ok=False)
        (path/'vectors.hex').write_text(''.join(' '.join(f'{v & ((1<<w)-1):x}' for v,w in zip(r,[24]*3+[18]*9+[32]*4))+'\n' for r in records))
        ab=math.ceil(math.log2(cell_count(grid)))
        (path/'tb.sv').write_text(TB.replace('@AB@',str(ab)).replace('@KIND@',str(number)).replace('@WL@',str(width.bit_length()-1)).replace('@HL@',str(height.bit_length()-1)))
        mapper={'erp':'wm_erp_mapper.sv','cube':'wm_cube_mapper.sv','oct':'wm_octa_mapper.sv'}[kind]
        files=[root/'rtl/worldmap'/name for name in ['wm_rotate_ray.sv','wm_rotate_map.sv','wm_world_count_memory.sv',mapper]]
        compile_cmd=[tools['compiler'],*tools.get('required_compile_prefix_args',[]),
                     '-I',str(root/'rtl/worldmap'),'-I',str(root/'worldmap/generated'),
                     '-s','tb','-o','sim.vvp','tb.sv',*map(str,files)]
        compile_run=subprocess.run(compile_cmd,cwd=path,capture_output=True,text=True,timeout=60)
        (path/'compile.log').write_text(compile_run.stdout+compile_run.stderr)
        if compile_run.returncode:
            raise RuntimeError(f'compile failed: {path}/compile.log')
        simulation=subprocess.run([tools['runtime'],*tools.get('required_runtime_prefix_args',[]),'sim.vvp'],
                                  cwd=path,capture_output=True,text=True,timeout=180)
        (path/'simulation.log').write_text(simulation.stdout+simulation.stderr)
        match=re.search(r'PIPELINE_PASS accepted=(\d+) committed=(\d+) errors=(\d+) latency_min=(\d+) latency_max=(\d+)',simulation.stdout)
        if simulation.returncode or not match:
            raise RuntimeError(f'simulation failed: {path}/simulation.log')
        metrics=dict(zip(['accepted','committed','errors','latency_min_cycles','latency_max_cycles'],map(int,match.groups())))
        summaries.append({'grid':grid,'status':'ACTUAL_RTL_PIPELINE_PASS',**metrics,
                          'input_sha256':hashlib.sha256((path/'vectors.hex').read_bytes()).hexdigest(),
                          'sources':{str(f.relative_to(root)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files+list((root/'rtl/worldmap').glob('*.svh'))},
                          'compile_command':compile_cmd})
    result={'cohort':'calibrated ray + supplied occurrence pose -> address -> actual dense count memory',
            'summaries':summaries,'profile':profile,'tool_manifest_sha256':hashlib.sha256(tool_manifest.read_bytes()).hexdigest(),
            'limitations':['parameterized RTL memory simulation; not technology-mapped SRAM physical implementation',
                           'no C0 RTL transport/pixel-ray ROM/pose-estimator included',
                           'memory diagnostic probe is an additional real synchronous read port',
                           'latency includes this specified backpressure pattern; not Fmax'],
            'evidence':'ACTUAL_IVERILOG_RTL_NOT_PPA'}
    (output/'pipeline.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result),flush=True)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--tools',type=Path,required=True)
    p.add_argument('--profile',choices=('small','large'),default='small')
    args=p.parse_args();run(args.output,args.tools,args.profile)
