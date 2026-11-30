#!/usr/bin/env python3
"""Read-only remote snapshot, never deletes/overwrites existing project sources."""
import concurrent.futures, datetime, json, pathlib, subprocess, time, fcntl
BASE = pathlib.Path(__file__).resolve().parent
REMOTE = 'aiasic26911@210.126.11.79'
HOME = '/home/aiasic26911/'
def stamp(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def run_one(name):
    receipt_path=BASE/'receipts'/(name+'.json')
    if receipt_path.exists():
        previous=json.loads(receipt_path.read_text())
        if previous.get('returncode')==0:
            print('REUSE_COMPLETED '+name,flush=True)
            return previous
    out = BASE/'server'/name
    out.parent.mkdir(parents=True, exist_ok=True)
    log = BASE/'logs'/(name+'.log')
    src = HOME+name
    if name != 'TEAM_PROGRESS.md':
        out.mkdir(exist_ok=True)
        src += '/'
    cmd=['rsync','-az','--safe-links','--stats','--partial','--timeout=180','-e',
         'ssh -o BatchMode=yes -o ConnectTimeout=15',REMOTE+':'+src,str(out)]
    begin=stamp()
    with log.open('a') as f:
        f.write('\nRESUME '+begin+'\n');f.flush()
        p=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT)
    receipt={'name':name,'source':REMOTE+':'+src,'destination':str(out),
             'started_utc':begin,'ended_utc':stamp(),'returncode':p.returncode,'command':cmd}
    (BASE/'receipts'/(name+'.json')).write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps(receipt),flush=True)
    return receipt
if __name__=='__main__':
    lock=(BASE/'fetch.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    for d in ['logs','receipts','server']: (BASE/d).mkdir(exist_ok=True)
    listing=subprocess.check_output(['ssh','-o','BatchMode=yes',REMOTE,
        'find /home/aiasic26911 -maxdepth 1 -type d -name "gf_*" -printf "%f\\n"'],text=True)
    names=['TEAM_PROGRESS.md','ganghee_final','redred-faer','hyunsu_round2']+sorted(listing.splitlines())
    (BASE/'targets.json').write_text(json.dumps({'started_utc':stamp(),'names':names},indent=2)+'\n')
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(run_one,names))
    (BASE/'FETCH_RESULT.json').write_text(json.dumps(results,indent=2)+'\n')
    raise SystemExit(0 if all(r['returncode']==0 for r in results) else 1)
