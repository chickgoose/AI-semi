#!/usr/bin/env python3
"""Checksum-based recovery of our download only; server is read-only."""
import concurrent.futures,datetime,fcntl,json,os,pathlib,subprocess
B=pathlib.Path(__file__).resolve().parent
R='aiasic26911@210.126.11.79'
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def save(path,value):
    tmp=path.with_suffix(path.suffix+'.tmp')
    with tmp.open('w') as f:
        json.dump(value,f,indent=2,ensure_ascii=False);f.write('\n');f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
    fd=os.open(str(path.parent),os.O_DIRECTORY);os.fsync(fd);os.close(fd)
def one(name):
    dest=B/'server'/name
    src='/home/aiasic26911/'+name
    if name!='TEAM_PROGRESS.md':dest.mkdir(exist_ok=True);src+='/'
    cmd=['rsync','-azc','--safe-links','--partial','--timeout=180','--stats','-e',
         'ssh -o BatchMode=yes -o ConnectTimeout=15',R+':'+src,str(dest)]
    rec={'name':name,'source':R+':'+src,'started_utc':now(),'command':cmd}
    with (D/(name+'.log')).open('w') as f:
        p=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT)
    rec.update(returncode=p.returncode,ended_utc=now())
    save(D/(name+'.json'),rec)
    print(json.dumps(rec),flush=True);return rec
if __name__=='__main__':
    lock=(B/'fetch.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    tag=datetime.datetime.now().strftime('%Y%m%dT%H%M%S')
    D=B/('recovery_'+tag);D.mkdir()
    names=json.loads((B/'targets.json').read_text())['names']
    extra=subprocess.check_output(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=15',R,
      'find /home/aiasic26911 -maxdepth 1 -type d -name "gf_*" -printf "%f\\n"'],text=True,timeout=120).splitlines()
    names=list(dict.fromkeys(names+sorted(extra)))
    save(D/'targets.json',{'names':names,'started_utc':now()})
    save(B/'RECOVERY_CURRENT.json',{'directory':D.name,'started_utc':now()})
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        result=list(pool.map(one,names))
    save(D/'RESULT.json',result)
    save(B/'RECOVERY_RESULT.json',{'directory':D.name,'ended_utc':now(),'complete':all(x['returncode']==0 for x in result),'results':result})
    raise SystemExit(0 if all(x['returncode']==0 for x in result) else 1)
