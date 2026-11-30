"""Portable bounded regression runner; preserves exact commands and sources.

Run from the repository root. No synthesis/PPA claims are made by this suite.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import tempfile
from .tooling import resolve_tools, run_bounded, sha256_file, write_json_exclusive

ROOT = Path(__file__).resolve().parents[1]

def run(tools_path=None):
    tools = resolve_tools(tools_path)
    sources = {str(p.relative_to(ROOT)): sha256_file(p)
               for directory in ('worldmap', 'rtl/worldmap', 'tests/worldmap')
               for p in sorted((ROOT / directory).rglob('*'))
               if p.is_file() and p.suffix in ('.py', '.sv', '.svh', '.json', '.sh', '.f')}
    records = []
    for directory in ('tests/worldmap', 'tests/worldmap/rtl_audit'):
        rec = run_bounded([sys.executable, '-m', 'unittest', 'discover', '-s', directory,
                           '-p', 'test_*.py', '-v'], cwd=ROOT, timeout_s=90)
        rec['name'] = directory
        rec['status'] = 'PASS' if rec['returncode'] == 0 else 'FAIL'
        rec['skips_present'] = 'skipped' in rec['stderr_tail'].lower()
        records.append(rec)
    rtl = ROOT / 'rtl/worldmap'
    benches = ROOT / 'tests/worldmap/independent_rtl'
    specs = []
    for kind in (0, 1):
        for wl, hl in ((9,8), (0,0), (11,10), (9,9) if kind==0 else (8,8)):
            specs.append((f'rational_{kind}_{wl}_{hl}', benches/'mapper_tb.sv', 'tb',
                          [rtl/'wm_octa_mapper.sv', rtl/'wm_cube_mapper.sv'],
                          [f'-Ptb.KIND={kind}', f'-Ptb.WL={wl}', f'-Ptb.HL={hl}'], 'PASS kind='))
    for wl, hl in ((2,1), (9,8), (11,10)):
        specs.append((f'erp_{wl}_{hl}', benches/'erp_tb.sv', 'tb',
                      [rtl/'wm_erp_mapper.sv'], [f'-Ptb.WL={wl}', f'-Ptb.HL={hl}'], 'PASS ERP'))
    specs.append(('rotation', benches/'rotation_tb.sv', 'tb',
                  [rtl/'wm_rotate_ray.sv'], [], 'PASS rotation'))
    specs.append(('memory_protocol', ROOT/'tests/worldmap/rtl_native_a3/memory_protocol_tb.sv',
                  'memory_protocol_tb', [rtl/'wm_world_count_memory.sv'], [],
                  'PASS_WORLDMAP_MEMORY_PROTOCOL_A3'))
    for name, bench, top, modules, parameters, marker in specs:
        with tempfile.TemporaryDirectory(prefix='worldmap_verify_') as directory:
            image = str(Path(directory)/'sim.vvp')
            compile_rec = run_bounded(tools['iverilog'].command(
                '-g2012', '-I', str(rtl), '-s', top, *parameters,
                '-o', image, str(bench), *map(str, modules)), cwd=ROOT,
                env=tools['iverilog'].env(), timeout_s=90)
            sim = None
            if compile_rec['returncode'] == 0:
                sim = run_bounded(tools['vvp'].command(image), cwd=ROOT,
                                  env=tools['vvp'].env(), timeout_s=90)
            passed = sim and sim['returncode'] == 0 and marker in sim['stdout_tail']
            records.append({'name':name, 'status':'PASS' if passed else 'FAIL',
                            'compile':compile_rec, 'simulation':sim})
    unchanged = all(sha256_file(ROOT/p)==digest for p,digest in sources.items())
    return {'schema':'worldmap_final_regression/v1',
            'status':'PASS' if unchanged and all(r['status']=='PASS' for r in records) else 'FAIL',
            'source_unchanged':unchanged, 'sources':sources, 'checks':records,
            'claim':'Bounded independent regressions, not exhaustive formal proof or PPA'}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=run(args.tools)
    write_json_exclusive(args.output,result)
    print(json.dumps({'status':result['status'], 'checks':len(result['checks'])}))
    return 0 if result['status']=='PASS' else 1

if __name__=='__main__':
    raise SystemExit(main())
