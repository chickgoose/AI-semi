import pathlib,subprocess,json
b=pathlib.Path(__file__).resolve().parent
items=['hyunsu_round2/job25','gf_mul56','gf_mul60','gf_holdeco8']
for item in items:
    dest=b/'priority'/item;dest.mkdir(parents=True,exist_ok=True)
    cmd=['rsync','-az','--safe-links','--include=*/','--include=*.rpt','--include=*.log','--include=*.out','--include=*.tcl','--include=*.sv','--include=*.csh','--include=*.sdc','--include=*.json','--include=*.txt','--include=*.summary.gz','--exclude=*','--stats','-e','ssh -o BatchMode=yes -o ConnectTimeout=15','aiasic26911@210.126.11.79:/home/aiasic26911/'+item+'/',str(dest)]
    p=subprocess.run(cmd,capture_output=True,text=True,timeout=600)
    (b/'logs'/('priority_'+item.replace('/','_')+'.log')).write_text(p.stdout+p.stderr)
    print(item,p.returncode,flush=True)
