"""Score bounded, source-bound real UZH world rays without retuning candidates."""
import argparse
import hashlib
import json
from pathlib import Path

from .benchmark import GRIDS, TARGET_DEGREES, provenance, score_case


def run(paths, output):
    root=Path(__file__).resolve().parents[1]
    cases=[]
    for path in paths:
        envelope=json.loads(path.read_text())
        from .uzh_workload import UZH_WORKLOAD_SCHEMA
        if envelope.get('schema')!=UZH_WORKLOAD_SCHEMA:
            raise ValueError('unsupported UZH envelope')
        case=envelope['case']
        metadata=case['metadata']
        expected=metadata['metadata_sha256']
        body={k:v for k,v in metadata.items() if k!='metadata_sha256'}
        # Match adapter canonical JSON, never trust an unbound path as authority.
        from .uzh_workload import _canonical_json_bytes
        if hashlib.sha256(_canonical_json_bytes(body)).hexdigest()!=expected:
            raise ValueError('mutated UZH metadata')
        if len(case['rays'])!=metadata['event_count']:
            raise ValueError('event/ray count mismatch')
        provenance_rows=metadata['sample_provenance']
        if len(provenance_rows)!=len(case['rays']):
            raise ValueError('provenance/ray count mismatch')
        ray_hash=hashlib.sha256()
        for entry,ray in zip(provenance_rows,case['rays']):
            if len(entry)!=9 or len(ray)!=3:
                raise ValueError('malformed provenance or ray')
            line='|'.join([*(str(x) for x in entry),*(float(x).hex() for x in ray)])+'\n'
            ray_hash.update(line.encode('ascii'))
        if ray_hash.hexdigest()!=metadata['world_rays_binary64_sha256']:
            raise ValueError('mutated world rays or provenance')
        cases.append(case)
    rows=[]
    for grid in GRIDS:
        stats=[score_case(case,grid) for case in cases]
        rows.append({'grid':grid,'cases':stats,
                     'sampled_quality_pass':all(c['max_degrees']<=TARGET_DEGREES for c in stats)})
    result={'evidence':'BOUNDED_REAL_UZH_OFFLINE_SUPPLIED_POSE_GEOMETRY',
            'source_inputs':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
            'metadata':provenance(root),'rows':rows,
            'events_per_candidate':sum(len(c['rays']) for c in cases),
            'limitations':['not C0 RTL replay', 'offline bracket pose interpolation, not causal CAV',
                           'not exact fixed-center physical truth',
                           'selected lines and small files freshly hashed; full event files not rehashed here',
                           'these short windows do not establish full-dataset or high-motion generalization']}
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as stream:
        json.dump(result,stream,indent=2,allow_nan=False);stream.write('\n')
    print(json.dumps({'status':'BOUNDED_REAL_GEOMETRY_PASS','events_per_candidate':result['events_per_candidate'],
                      'qualified_configs':[r['grid'] for r in rows if r['sampled_quality_pass']]}))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case',type=Path,action='append',required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();run(a.case,a.output)
