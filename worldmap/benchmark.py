"""Candidate-neutral geometry campaign; selection is explicitly NOT physical PPA.

Run from repository root: python3 -m worldmap.benchmark --output DIR
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
import time

from .geometry import angular_error, cell_count, project, project_fixed, unproject
from .workloads import geometry_cases

SEEDS = (20260909, 20260910)
TARGET_DEGREES = 0.5
GRIDS = (
    *({'kind': 'erp', 'width': w, 'height': w // 2} for w in (512, 1024, 2048)),
    *({'kind': 'oct', 'width': w, 'height': w} for w in (256, 512, 1024)),
    *({'kind': 'cube', 'width': w, 'height': w} for w in (128, 256, 512)),
)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def fixed_ray(ray):
    if len(ray) != 3 or not all(math.isfinite(x) for x in ray):
        raise ValueError('finite 3-vector required')
    largest = max(map(abs, ray))
    if largest == 0:
        raise ValueError('zero ray')
    return tuple(round(x / largest * (1 << 22)) for x in ray)


def score_case(case, grid):
    errors, float_errors, changed, fixed_failures = [], [], 0, 0
    start = time.perf_counter()
    count = cell_count(grid)
    for ray in case['rays']:
        q = fixed_ray(ray)
        address = project_fixed(q, grid)
        if not isinstance(address, int) or not 0 <= address < count:
            raise AssertionError((grid, ray, address))
        reference_address = project(ray, grid, method='reference')
        representative = unproject(address, grid)
        errors.append(math.degrees(angular_error(ray, representative)))
        float_errors.append(math.degrees(angular_error(ray, unproject(reference_address, grid))))
        changed += address != reference_address
        fixed_failures += not math.isfinite(errors[-1])
    if not errors:
        raise ValueError('empty workload is not evidence')
    errors.sort()
    return {
        'name': case['name'], 'family': case['family'], 'events': len(errors),
        'max_degrees': max(errors),
        'rms_degrees': math.sqrt(sum(x*x for x in errors) / len(errors)),
        'p99_degrees': errors[min(len(errors)-1, math.ceil(.99*len(errors))-1)],
        'reference_max_degrees': max(float_errors),
        'fixed_vs_float_address_changes': changed,
        'nonfinite_errors': fixed_failures,
        'software_elapsed_seconds': time.perf_counter()-start,
        'input_sha256': digest(case),
    }


def choose(rows):
    eligible = [r for r in rows if r['sampled_quality_pass']]
    if not eligible:
        return {'status': 'NO_QUALIFIED_WINNER', 'winner': None}
    best = min(eligible, key=lambda r: (r['cells'], r['rms_degrees'], r['grid']['kind']))
    return {
        'status': 'SAMPLED_GEOMETRY_STORAGE_WINNER', 'winner': best['grid'],
        'cells': best['cells'], 'max_degrees': best['max_degrees'],
        'scope': 'smallest tested representation meeting shared sampled angular target; NOT PPA or global error proof',
    }


def provenance(root):
    paths = sorted((root/'worldmap').glob('*.py'))
    contract = root/'docs/research/worldmap_implementation_contract_20260909.md'
    if contract.exists():
        paths.append(contract)
    sources = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    git = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, text=True)
    return {'base_commit': git.stdout.strip() if git.returncode == 0 else None,
            'source_sha256': sources, 'python': sys.version, 'platform': platform.platform(),
            'command': sys.argv, 'source_identity': 'file SHA authoritative; base commit alone excludes uncommitted implementation'}


def run(output):
    root = Path(__file__).resolve().parents[1]
    cases = []
    for seed in SEEDS:
        for c in geometry_cases(seed=seed):
            c = dict(c)
            c['name'] = f'{seed}:{c["name"]}'
            c['seed'] = seed
            cases.append(c)
    rows = []
    for grid in GRIDS:
        stats = [score_case(c, grid) for c in cases]
        worst = max(s['max_degrees'] for s in stats)
        n = sum(s['events'] for s in stats)
        row = {'grid': grid, 'cells': cell_count(grid),
               'count_memory_bits_two_uint32': 64*cell_count(grid),
               'events_scored': n, 'max_degrees': worst,
               'rms_degrees': math.sqrt(sum(s['rms_degrees']**2*s['events'] for s in stats)/n),
               'sampled_quality_pass': worst <= TARGET_DEGREES,
               'cases': stats}
        rows.append(row)
        print(json.dumps({k: v for k, v in row.items() if k != 'cases'}), flush=True)
    result = {'schema_version': 1, 'seeds': SEEDS, 'target_degrees': TARGET_DEGREES,
              'cohort': 'same supplied world rays; nearest-cell mapping',
              'evidence': 'EXECUTED_PYTHON_NOT_RTL_OR_PPA',
              'metadata': provenance(root), 'rows': rows, 'selection': choose(rows),
              'limitations': ['finite sampled maximum is not full-sphere proof',
                              'memory bits exclude mapper ROM/control and physical macro costs',
                              'Python runtime is not hardware delay',
                              'pose estimation and AER transport are fixed/external to this cohort']}
    output.mkdir(parents=True, exist_ok=True)
    target = output/'geometry.json'
    if target.exists():
        raise FileExistsError(f'use a new result directory: {target}')
    target.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False)+'\n')
    (output/'geometry.sha256').write_text(hashlib.sha256(target.read_bytes()).hexdigest()+'  geometry.json\n')
    print(json.dumps(result['selection']), flush=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output)
