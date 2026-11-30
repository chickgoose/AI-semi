import datetime,json,pathlib,subprocess
base=pathlib.Path(__file__).resolve().parent
cmd='date -Is; cd /home/aiasic26911/redred-faer; git log -1 --format="%H %ci %s"; git status --porcelain; find /home/aiasic26911/gf_mul56 /home/aiasic26911/gf_mul60 -maxdepth 3 -type f -printf "%TY-%Tm-%Td %TH:%TM:%TS %s %p\\n"; ps -u aiasic26911 -o pid,etime,comm'
p=subprocess.run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','aiasic26911@210.126.11.79',cmd],capture_output=True,text=True,timeout=120)
(base/'REMOTE_LATEST.txt').write_text(p.stdout+'\nSTDERR\n'+p.stderr)
print(p.stdout[:18000])
print('returncode',p.returncode)
