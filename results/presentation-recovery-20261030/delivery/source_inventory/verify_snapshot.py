import pathlib,subprocess,json,shlex,hashlib,datetime,sys,base64,stat
b=pathlib.Path(__file__).resolve().parent
target_file=b/'targets.json'
if (b/'RECOVERY_CURRENT.json').exists():
    target_file=b/json.loads((b/'RECOVERY_CURRENT.json').read_text())['directory']/'targets.json'
names=json.loads(target_file.read_text())['names']
remote_cmd='python3 - '+base64.b64encode(json.dumps(names).encode()).decode()
remote_exit=0
if '--local' not in sys.argv:
    with (b/'REMOTE_INVENTORY.jsonl').open('w') as out,(b/'logs/inventory.log').open('w') as err:
        p=subprocess.run(['ssh','-o','BatchMode=yes','aiasic26911@210.126.11.79',remote_cmd],input=(b/'inventory_remote.py').read_text(),text=True,stdout=out,stderr=err,timeout=600)
    remote_exit=p.returncode
    (b/'inventory_receipt.json').write_text(json.dumps({'returncode':remote_exit,'captured_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}))
    if '--capture-only' in sys.argv:
        print('inventory remote exit',remote_exit);raise SystemExit(remote_exit)
else:
    remote_exit=json.loads((b/'inventory_receipt.json').read_text())['returncode']
issues=[];n=0;hashed=0;size=0;links=[];special=[];ended=False
for line in (b/'REMOTE_INVENTORY.jsonl').open():
    r=json.loads(line)
    if 'record' in r:
        if r['record']=='end':ended=True
        continue
    if 'error' in r:issues.append(r);continue
    q=b/'server'/r['path']
    if 'link' in r:
        links.append({'path':r['path'],'target':r['link'],'copied':q.is_symlink()});continue
    if 'special_mode' in r:
        special.append({'path':r['path'],'mode':r['special_mode'],'local_same_type':q.exists() and stat.S_IFMT(q.lstat().st_mode)==r['special_mode']});continue
    n+=1;size+=r['size']
    if not q.is_file():issues.append({'path':r['path'],'issue':'missing'});continue
    st=q.stat()
    if st.st_size!=r['size']:issues.append({'path':r['path'],'issue':'size_mismatch'});continue
    if int(st.st_mtime)!=r['mtime_ns']//1000000000:issues.append({'path':r['path'],'issue':'mtime_mismatch'})
    if 'sha256' in r:
        h=hashlib.sha256()
        with q.open('rb') as f:
            for buf in iter(lambda:f.read(1024*1024),b''):h.update(buf)
        hashed+=1
        if h.hexdigest()!=r['sha256']:issues.append({'path':r['path'],'issue':'sha256_mismatch'})
        if r.get('changed_while_hashing'):issues.append({'path':r['path'],'issue':'remote_changed_during_hash'})
result={'verified_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'remote_exit':remote_exit,'inventory_end_seen':ended,'regular_files':n,'bytes':size,'sha256_checked_files':hashed,'issues':issues,'symlinks':links,'special_entries':special,'complete_regular_files':remote_exit==0 and ended and n>0 and not issues}
(b/'VERIFY_RESULT.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='symlinks'},ensure_ascii=False))
