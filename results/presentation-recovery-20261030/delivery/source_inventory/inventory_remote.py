"""Read-only metadata and selected source/evidence hashes; runs on remote stdin."""
import os,sys,json,hashlib,datetime,base64,stat
root='/home/aiasic26911'
names=json.loads(base64.b64decode(sys.argv[1]).decode('utf-8'))
exts={'.v','.sv','.vh','.tcl','.md','.txt','.json','.csv','.rpt','.png','.pptx','.pdf','.docx','.sdc','.sh','.csh'}
print(json.dumps({'record':'start','utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}))
for name in names:
    top=os.path.join(root,name)
    entries=[top] if os.path.isfile(top) else (os.path.join(d,f) for d,ds,fs in os.walk(top,followlinks=False) for f in fs)
    for p in entries:
        try:
            st=os.lstat(p);r={'path':os.path.relpath(p,root),'size':st.st_size,'mtime_ns':st.st_mtime_ns}
            if os.path.islink(p):r['link']=os.readlink(p)
            elif not stat.S_ISREG(st.st_mode):r['special_mode']=stat.S_IFMT(st.st_mode)
            elif os.path.splitext(p)[1].lower() in exts and st.st_size<=32*1024*1024:
                h=hashlib.sha256()
                with open(p,'rb') as f:
                    for buf in iter(lambda:f.read(1024*1024),b''):h.update(buf)
                r['sha256']=h.hexdigest()
                r['changed_while_hashing']=os.stat(p).st_mtime_ns!=st.st_mtime_ns
            print(json.dumps(r,ensure_ascii=False))
        except OSError as e:print(json.dumps({'path':os.path.relpath(p,root),'error':str(e)}))
print(json.dumps({'record':'end','utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}))
