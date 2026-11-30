"""Verify the remote delivery without modifying original team directories."""
import hashlib,json,os,sys,time
from pathlib import Path

base=Path(sys.argv[1]).resolve()
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(4*1024*1024),b''):h.update(b)
    return h.hexdigest()
groups=[('presentation_and_evidence',base/'FILE_MANIFEST.json',base),
        ('server_snapshot',base/'SOURCE_SNAPSHOT_MANIFEST.json',base/'server_snapshot')]
checks={};bad=[];external=[]
for label,mp,root in groups:
    m=json.loads(mp.read_text());good=0;total_bytes=0
    for i,e in enumerate(m['files']):
        r=Path(e['path']);assert not r.is_absolute() and '..' not in r.parts
        p=root/r
        if not p.is_file() or p.is_symlink() or p.stat().st_size!=e['size'] or digest(p)!=e['sha256']:
            bad.append({'group':label,'path':e['path']});continue
        good+=1;total_bytes+=e['size']
    checks[label]={'expected_files':len(m['files']),'verified_files':good,'verified_bytes':total_bytes}
    print(label,checks[label],flush=True)
    for e in m.get('symlinks',[]):
        r=Path(e['path']);assert not r.is_absolute() and '..' not in r.parts
        p=root/r
        if not p.exists() and not p.is_symlink():
            p.parent.mkdir(parents=True,exist_ok=True);os.symlink(e['target'],str(p))
        external.append({'group':label,'path':e['path'],'target':e['target'],
                         'link_preserved':p.is_symlink() and os.readlink(str(p))==e['target'],
                         'target_exists':p.exists()})
receipt={'status':'PASS' if not bad else 'FAIL','remote_path':str(base),
         'timestamp_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
         'groups':checks,'hash_mismatches':bad,'external_library_links':external,
         'all_regular_files_sha256_verified':not bad,
         'scope':'Presentation/evidence plus exact collected source snapshot. External PDK/tool libraries are links, not bundled licensed tools. Not official contest submission.'}
(base/'SERVER_FINAL_VERIFY.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in receipt.items() if k!='external_library_links'},ensure_ascii=False))
sys.exit(0 if not bad else 1)
