"""Portable numeric replay using packaged projections (numpy required)."""
from pathlib import Path
import hashlib,json,sys
import numpy as np

base=Path(__file__).resolve().parent
ref=json.loads((base/'evidence/a1/QUALITY_FINAL_VERIFIED.json').read_text())
paths={'G_B1':base/'evidence/a3/followup/sep22_G_B1_projection.npz',
       'H_C':base/'evidence/a4/sep22_H_C_a5_snapshot_projection.npz'}
err={};hashes={}
for name,p in paths.items():
    hashes[name]=hashlib.sha256(p.read_bytes()).hexdigest()
    assert hashes[name] in ref['source_sha256'].values(),name
    with np.load(p) as data:
        xy=data['xy'].copy();xy[~data['valid']]=np.nan
    diff=xy[::2]-xy[1::2];err[name]=np.hypot(diff[:,0],diff[:,1])
mask=np.isfinite(err['G_B1']) & np.isfinite(err['H_C'])
assert len(mask)==ref['rows'] and int(mask.sum())==ref['common_rows']
results={}
for name,values in err.items():
    e=values[mask];results[name]={'median_px':float(np.median(e)),
        'p95_px':float(np.percentile(e,95)),'within4_fraction':float(np.mean(e<=4))}
    for k,v in results[name].items():assert np.isclose(v,ref['results'][name][k],rtol=1e-12), (name,k)
out={'status':'PASS','common_rows':int(mask.sum()),'excluded_rows':int((~mask).sum()),
     'projection_sha256':hashes,'results':results,
     'scope':'Replay of saved Sep22 SW projections only; no new estimator, RTL or EDA experiment.'}
(base/'QUALITY_REPLAY_CHECK.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(out,ensure_ascii=False))
