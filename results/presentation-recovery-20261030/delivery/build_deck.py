"""Editable PPTX and vector PDF from one measured layout; no new experiments."""
from pathlib import Path
import json, math, shutil, sys, textwrap, os
sys.path.insert(0,'/tmp/a1-presentation-python')
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from PIL import Image

B=Path(__file__).resolve().parent; OUT=B if (B/'evidence').is_dir() else B/'delivery'; OUT.mkdir(exist_ok=True)
ASSET=OUT/'assets'; ASSET.mkdir(exist_ok=True)
FONT=os.environ.get('REDRED_FONT','/mnt/c/Windows/Fonts/malgun.ttf'); BOLD=os.environ.get('REDRED_FONT_BOLD','/mnt/c/Windows/Fonts/malgunbd.ttf')
pdfmetrics.registerFont(TTFont('Malgun',FONT));pdfmetrics.registerFont(TTFont('MalgunBold',BOLD))
W,H=960,540
NAVY='142A43'; INK='203449'; MUTED='52677B'; TEAL='087F8C'; CORAL='C95138'; LIGHT='F3F6F9'; LINE='DCE4EC'; WHITE='FFFFFF'; AMBER='946217'
slides=[]
def new(title,kicker,source='',seconds=0,note='',dark=False):
    s={'title':title,'kicker':kicker,'source':source,'seconds':seconds,'note':note,'dark':dark,'items':[]};slides.append(s)
    rect(s,0,0,W,H,NAVY if dark else WHITE)
    if not dark:
        text(s,kicker.upper(),40,24,850,18,10,TEAL,True)
        text(s,title,40,55,880,55,27,INK,True)
        rect(s,40,119,880,2,LINE)
    return s
def rect(s,x,y,w,h,color,radius=False):s['items'].append(dict(kind='rect',x=x,y=y,w=w,h=h,color=color,radius=radius))
def wrap(txt,width,size,bold=False):
    font='MalgunBold' if bold else 'Malgun';res=[]
    for para in txt.split('\n'):
        line=''
        for ch in para:
            if line and pdfmetrics.stringWidth(line+ch,font,size)>width:
                # Prefer a word boundary but support Korean without whitespace.
                ix=line.rfind(' ')
                if ix>len(line)*.5:
                    res.append(line[:ix]);line=line[ix+1:]+ch
                else:res.append(line);line=ch
            else:line+=ch
        res.append(line)
    return res
def text(s,txt,x,y,w,h,size=17,color=INK,bold=False):
    lines=wrap(txt,w,size,bold);height=len(lines)*size*1.35
    if height>h+1:raise ValueError((s['title'],txt,height,h))
    s['items'].append(dict(kind='text',text=txt,lines=lines,x=x,y=y,w=w,h=h,size=size,color=color,bold=bold))
def picture(s,path,x,y,w,h):
    p=Path(path);a,b=Image.open(p).size;scale=min(w/a,h/b);ww=a*scale;hh=b*scale
    s['items'].append(dict(kind='image',path=str(p),x=x+(w-ww)/2,y=y+(h-hh)/2,w=ww,h=hh))
def card(s,x,y,w,h,label,body,color=TEAL):
    rect(s,x,y,w,h,LIGHT,True);rect(s,x,y,4,h,color)
    text(s,label,x+18,y+16,w-36,52,18,color,True)
    text(s,body,x+18,y+75,w-36,h-87,15,INK)
def band(s,txt,y=442,color=TEAL):
    rect(s,40,y,880,45,LIGHT,True);text(s,txt,55,y+11,850,30,14,color,True)
def table(s,headers,rows,x=40,y=150,widths=None,row_h=45,size=16):
    widths=widths or [880/len(headers)]*len(headers)
    xx=x
    for j,h in enumerate(headers):
        rect(s,xx,y,widths[j],40,NAVY);text(s,h,xx+12,y+10,widths[j]-24,28,13,WHITE,True);xx+=widths[j]
    for i,row in enumerate(rows):
        xx=x;yy=y+40+i*row_h
        for j,val in enumerate(row):
            rect(s,xx,yy,widths[j],row_h,WHITE if i%2 else LIGHT)
            text(s,str(val),xx+12,yy+11,widths[j]-24,row_h-14,size,TEAL if '현수' in headers[j] else CORAL if '강희' in headers[j] else INK,j>0);xx+=widths[j]
def footer(s,i):
    col='AFC1D2' if s['dark'] else MUTED
    text(s,'REDRED  /  AI-SEMI 2026  /  검증 기준: 2026.10.29',40,510,700,18,9,col)
    text(s,f'{i:02d}',890,507,35,20,12,col,True)
    if s['source']:text(s,'근거  '+s['source'],40,490,875,17,8,MUTED)

quality=json.loads((OUT/'evidence/a1/QUALITY_FINAL_VERIFIED.json').read_text())

s=new('이벤트를 넓은 공간의 지도로','DESIGN / EVIDENCE / COMPARISON',seconds=25,dark=True,
note='안녕하세요. AI-SEMI 경진대회 팀 REDRED입니다. 저희는 제한된 센서 시야에서 들어오는 이벤트를 공간 좌표로 옮겨 더 넓은 지도로 누적하는 구조를 다뤘습니다. 오늘은 두 구현의 설계 범위와 실제 검증 결과를 비교하겠습니다. 소프트웨어 지도, RTL 처리, 물리 구현은 서로 다른 증거이므로 구분해서 설명하겠습니다.')
rect(s,40,50,48,5,'32B6BC');text(s,'TEAM REDRED',40,78,800,35,18,'61D1D5',True)
text(s,'이벤트를\n넓은 공간의 지도로',40,145,830,150,43,WHITE,True)
text(s,'좌표변환 · 저장 구조 · 실제 구현 비교',43,315,830,40,23,'CBD9E6')
text(s,'현수 C/K8 · final3  |  강희 B1 · v1_rg · mul1024',43,385,850,30,16,'CBD9E6')
text(s,'10분 발표  ·  비교 결과 기반  ·  2026.10.30',43,445,850,24,13,'AFC1D2')

s=new('좁은 센서 시야를 공간 메모리로 확장한다','01  설계 목표','evidence/a1/FINAL_COMPARISON_KO.txt §6–7',50,
'입력 이벤트는 센서 좌표와 극성을 가집니다. 센서가 고정된 위치에서 방향만 바꾸면 같은 물체도 다른 센서 좌표에 나타나므로 자세 정보를 이용해 공간 좌표로 변환하고 누적해야 합니다. 현수 구현은 센서 입력부터 내부 자세 추정과 메모리까지 연결한 통합 범위가 강점입니다. 강희 v1_rg는 작은 입력에서 더 많은 독립 저장 셀로 확장하는 회로를 보여줍니다. 넓은 공간을 표현하는 것과 독립 저장 셀 수가 늘어나는 것은 다른 조건입니다. 이 차이를 과제 대응에서 명확히 밝힙니다.')
for x,label,body in [(40,'이벤트 입력','센서 좌표 · 극성\n시간 순서'),(270,'자세 / 좌표변환','고정 위치의 회전 반영\n공간 주소 생성'),(500,'저장 / 갱신','충돌 · 버퍼 처리\n메모리 상태 누적'),(730,'지도 출력','넓은 공간 표현\n독립 셀 수 확인')]:
    card(s,x,163,190,186,label,body)
for x in (238,468,698):text(s,'→',x,238,26,35,23,MUTED,True)
text(s,'구현의 핵심 질문',40,380,250,30,18,INK,True)
text(s,'얼마나 정확하게 옮기는가?  ·  얼마나 받아들이는가?  ·  무엇을 실제로 저장하는가?',40,415,880,50,18,INK)

s=new('비교에 사용한 버전을 먼저 고정했다','02  후보와 검증 경계','evidence/a1/FINAL_COMPARISON_KO.txt §2',45,
'이름이 비슷해도 동일한 결과물은 아닙니다. 소프트웨어의 현수 C/K8은 저장된 자세를 전체 입력에 적용한 파생 재생이며, 강희 B1은 깊이 보정이 없는 경로입니다. 공통 RTL 시험은 양쪽에 알려진 자세를 주입해 변환 이후 경로를 비교했습니다. 물리 결과는 현수 final3와 강희 v1_rg ECO8을 별도로 봅니다. 강희 mul1024는 다른 회로이고 외부 저장 배열이 포함되지 않습니다. 뒤에서 보여드리는 소프트웨어 그림을 특정 칩의 출력처럼 연결하지 않았습니다.')
table(s,['증거 층','현수','강희'],[
['SW 정합','C/K8 파생 전체 재생','document_current_B1'],
['공통 RTL','chip_s_core 변환·writer','mul1024 외부 write 포트'],
['물리 구현','final3 / 내부 추정·메모리','v1_rg ECO8 / 작은 world'],
['별도 정성 데모','이번 정량표와 구분','최종 보정 SW 지도']
],widths=[155,350,375],row_h=56,size=16)
band(s,'SW 수치, RTL 처리량, 물리판의 결과를 하나의 칩 성능으로 합산하지 않았다.',y=432)

s=new('동일 조건을 만들 수 있는 범위에서 비교했다','03  공통 평가 기준','evidence/a1/PROTOCOL_KO.txt; evidence/a1/FINAL_COMPARISON_KO.txt',40,
'정합은 같은 특징 대응점에 대한 중앙값, 큰 오차를 보는 p95, 4픽셀 이내 비율로 나눴습니다. 4픽셀은 이번 개발용 기준이며 공식 합격선은 아닙니다. RTL은 같은 클록과 제공 이벤트를 사용하고 수락 수, 처리 수, 지연을 따로 세었습니다. 좌표변환은 동일 원호와 1픽셀 출력 격자에서 원본 RTL 수식을 재현했습니다. 자원은 같은 저장 비트만 직접 비교했습니다. 서로 다른 조건의 전체 면적과 전력으로 우승자를 만들지 않았습니다.')
card(s,40,153,425,126,'정합 일관성','같은 대응점 · median / p95 · 4px 이내')
card(s,495,153,425,126,'RTL 처리','8ns 클록 · 제공 / 수락 / 출력 · 지연',CORAL)
card(s,40,302,425,126,'좌표변환','동일 원호 · 1px 격자 · RTL 수식 재현')
card(s,495,302,425,126,'자원과 물리','동일 8,192bit 저장 FF · 나머지 범위 분리',CORAL)
band(s,'공통 비교와 각 회로의 native 시험은 별도의 증거로 보존했다.',y=442)

s=new('일반적인 잔차와 큰 잔차에서 우열이 갈린다','04  Sep22 소프트웨어 정합','evidence/a1/QUALITY_FINAL_VERIFIED.json; reviews/a5/DELIVERY_REVIEW.txt',65,
'Sep22의 같은 대응점 7만763쌍을 비교했습니다. 강희 B1의 중앙값은 약 2.579픽셀로 현수의 2.798픽셀보다 작고, 4픽셀 이내 비율도 높았습니다. 반면 p95는 현수 약 15.207픽셀, 강희 약 17.680픽셀로 현수가 큰 잔차를 더 억제했습니다. 따라서 한쪽이 모든 정합 성능에서 우수하다고 말할 수 없습니다. 전체 고정 표본 7만1097쌍 중 시간 대응이 불명확한 334쌍은 양쪽 공통 비교에서 제외했습니다. 이것은 회로의 이벤트 손실이 아닙니다. 이 지표는 물리 정답 오차가 아닌 특징 정합의 일관성입니다.')
metrics=[('중앙값 잔차 ↓','median_px',4,'px'),('p95 잔차 ↓','p95_px',20,'px'),('4px 이내 비율 ↑','within4_fraction',100,'%')]
for i,(label,key,limit,unit) in enumerate(metrics):
    x=40+i*300;rect(s,x,155,280,220,LIGHT,True);text(s,label,x+18,172,245,32,18,INK,True)
    for j,(name,col) in enumerate([('H_C',TEAL),('G_B1',CORAL)]):
        v=quality['results'][name][key]*(100 if unit=='%' else 1);yy=230+j*62
        text(s,'현수' if j==0 else '강희',x+18,yy-14,45,24,12,col,True)
        rect(s,x+70,yy+8,170,10,LINE);rect(s,x+70,yy+8,170*v/limit,10,col)
        text(s,f'{v:.3f} {unit}',x+70,yy-16,190,26,17,col,True)
text(s,'같은 70,763쌍  /  고정 71,097쌍 중 334쌍 UNKNOWN',40,393,880,30,18,INK,True)
band(s,'특징 정합의 대리지표 · 물리 GT 오차 아님 · 최종 depth 지도 비교는 미완료',y=440)

s=new('공통 최대부하에서 수락 수 차이는 2건이었다','05  실제 RTL 시뮬레이션','evidence/a1/RTL_COMPARISON.json; evidence/a1/throughput/package/runs02/',65,
'공통 RTL 시험은 8나노초 클록에서 4096클록 동안 같은 픽셀을 반복 입력했습니다. 입력 간격이 8클록과 2클록일 때 양쪽 수락 수는 같았습니다. 매 클록 입력에서는 현수가 4094건, 강희가 4096건을 수락했습니다. 현수의 2건은 ready가 낮을 때 입력이 재시도되지 않아 수락되지 않은 것으로, 수락한 뒤 잃어버린 이벤트는 아닙니다. 현수의 측정 종점은 writer 캐시 수락이고 강희는 외부 write 포트입니다. 현수는 프레임 종료 flush를 확인했고 강희의 외부 저장 배열은 구현하지 않았습니다. 이 시험으로 전체 시스템 처리량이나 큰 배수 차이를 주장할 수는 없습니다.')
table(s,['입력 간격','제공','현수 수락 / 처리','강희 수락 / 출력'],[
['8 cycles','512','512 / 512','512 / 512'],['2 cycles','2,048','2,048 / 2,048','2,048 / 2,048'],['1 cycle','4,096','4,094 / 4,094','4,096 / 4,096']
],widths=[140,120,310,310],row_h=48,size=18)
text(s,'최대부하 지연',40,353,200,28,17,INK,True)
text(s,'현수 평균 4.002 / 최대 6 cycles     강희 평균 4 / 최대 4 cycles',40,387,880,31,18,INK)
band(s,'8ns · 알려진 자세 · 동일 픽셀 · 종점 차이 있음 · 시스템 처리량 / Fmax 시험 아님',y=441)

s=new('같은 1px 격자에서 강희 변환 오차가 작았다','06  공통 좌표변환 정확도','evidence/a2/geometry/summary.json; evidence/a2/geometry/PROTOCOL.txt',45,
'좌표변환은 1024개 각도와 16개 좌표, 총 16384개 조건을 사용했습니다. 중심 512, 반경 504의 공통 원호에서 출력 격자를 1픽셀로 맞췄습니다. RTL 수식을 Python으로 재현했을 때 현수 Q10 CORDIC의 RMSE는 약 0.470픽셀, 강희 Q14 ROM은 약 0.414픽셀이었습니다. 이 조건에서는 강희가 유리합니다. 다만 현수에 별도의 고정밀 외부 이동값을 주면 격자화 전 우열이 달라집니다. 이번 결과는 실제 추정기 성능이나 전체 시스템의 일반적인 정확도 순위가 아닙니다.')
table(s,['공통 1px 출력','현수 Q10 CORDIC','강희 Q14 ROM'],[
['RMSE','0.469552 px','0.413754 px'],['최대 오차','1.000431 px','0.707107 px']
],widths=[220,330,330],row_h=60,size=23)
text(s,'16,384 조건',40,350,300,40,25,TEAL,True)
text(s,'1,024 각도 × 16 좌표  |  원호 중심 512 / 반경 504',40,398,880,30,18,INK)
band(s,'RTL 수식의 Python 재현 · 실제 RTL 실행 정확도 및 내부 자세 추정 성능과 구분',y=441)

s=new('면적 차이의 대부분은 저장 범위와 통합 범위다','07  메모리와 자원','evidence/a1/reviews/physical_common_scope.json; evidence/a1/FINAL_COMPARISON_KO.txt §6',50,
'메모리 상태와 용량이 다르므로 전체 면적을 바로 비교하면 오해가 생깁니다. 동일한 8192비트 저장 플립플롭만 분리하면 두 구현의 면적은 모두 약 44827 제곱마이크로미터로 같습니다. 현수 world는 32768셀에 4비트 log-count를 저장하고 셀 하나가 8곱하기8픽셀 구간을 표현합니다. 강희 v1_rg는 4096셀에 valid와 polarity 두 비트를 저장합니다. mul1024는 1024곱하기1024 주소의 외부 포트이며 배열 자체는 물리 구현에 없습니다. 현수 전체 면적에는 내부 추정기와 메모리가 포함돼 있습니다.')
text(s,'동일 8,192bit 저장 FF',40,149,600,34,20,INK,True)
text(s,'44,826.624 μm²  =  44,826.624 μm²',40,198,880,48,31,TEAL,True)
text(s,'셀당 저장 의미, mux·decoder·제어·배치 비용은 별도',40,254,880,28,15,MUTED)
table(s,['구현','저장 구성','경계'],[
['현수 world','32,768 × 4bit','8×8px 구간 log-count'],['강희 v1_rg','4,096 × 2bit','valid / polarity'],['강희 mul1024','1,024×1,024 주소 · 각 2bit','외부 배열 P&R 미포함']
],y=300,widths=[180,315,385],row_h=44,size=16)

s=new('타이밍 여유와 남은 물리 문제를 함께 공개한다','08  물리 구현 검증','evidence/a1/reviews/physical_comparison.txt; reviews/a7/DELIVERY_REVIEW.txt',65,
'현수 final3는 8나노초 제약에서 setup과 hold 여유가 각각 양수입니다. 강희 v1_rg ECO8도 5.2나노초 제약에서 양수입니다. 하지만 이것만으로 모든 검증이 끝난 것은 아닙니다. 현수는 DRC 10개와 transition 위반, glitch가 남고 gate 시험은 메모리 행동모델을 사용했습니다. 강희 v1_rg는 DRC가 0이지만 transition과 glitch, gate timing violation 24개가 남습니다. 또한 최신 mul1024는 확인된 물리 실행에 setup 또는 hold 위반이 남아 있습니다. 서로 다른 클록과 통합 범위, 빠진 메모리 전력 모델 때문에 전력 우승자를 정하지 않았습니다.')
table(s,['항목','현수 final3','강희 v1_rg ECO8'],[
['클록 제약','8ns','5.2ns'],['setup / hold','+2.406 / +0.007ns','+0.028 / +0.003ns'],['DRC','10','0'],['transition / glitch','321 nets / 7','68 nets / 2'],['gate 검증 제한','메모리 행동모델','timing violation 24']
],y=143,widths=[230,325,325],row_h=43,size=16)
band(s,'두 후보 모두 전체 signoff 완료로 표현할 수 없음 · mul1024 물리판은 별도',y=440,color=AMBER)

source=B.parents[1]/'results/team-sync-20261029/server/redred-faer/results_delta'
for n in ['FINAL_comparison.png','PAN_FINAL_worldmap.png']:
    if not (ASSET/n).exists():shutil.copy2(source/n,ASSET/n)
s=new('실제 센서 지도는 정성 사례로 별도 제시한다','09  강희 SW 데모','assets/FINAL_comparison.png; reviews/a3/DELIVERY_REVIEW.txt',40,
'이 그림은 강희 소프트웨어의 실제 센서 지도 정성 사례입니다. 회전 보정의 초기 결과, 균형형과 정제형 보정, 참조 프레임이 나란히 있습니다. 번짐이 줄어드는 모습을 볼 수 있지만, 선명함만으로 정확도나 이벤트 보존을 증명할 수는 없습니다. 이 그림의 정확한 생성 명령·궤적·depth 구성과 B1 평가 결과의 연결은 미확인입니다. B1 정량 점수를 이 그림의 점수로 해석하지 않습니다. 현수 칩이나 강희 RTL에서 나온 지도라고 주장하지 않으며 최종 depth 지도와 물리 정답을 연결한 정량 평가는 남아 있습니다.')
picture(s,ASSET/'FINAL_comparison.png',40,157,880,240)
text(s,'초기 회전 보정 → 최종 보정 사례 → 참조 프레임',40,402,880,28,18,INK,True)
band(s,'정성 SW 사례 · B1 평가와 생성 구성 연결 미확인 · 현수 / 강희 칩 출력 증거 아님',y=441,color=AMBER)

s=new('어떤 목표를 우선하는지에 따라 선택이 달라진다','10  비교 결과와 설계 판단','evidence/a1/FINAL_COMPARISON_KO.txt §7',60,
'종합하면 강희는 이번 B1 소프트웨어 비교에서 정합 중앙값과 4픽셀 이내 비율이 유리했습니다. 별도로 공통 원호 조건의 변환 수식 재현과 mul1024의 동일 한 픽셀 최대부하 RTL 시험에서도 각각 변환 정확도와 수락 수가 유리했습니다. 현수는 정합 p95와 센서부터 내부 자세 추정, 메모리까지 연결한 통합 범위가 강점입니다. 실제 큰 센서 입력과 통합 구현을 중심에 두면 현수 final3가 메인 후보입니다. 하지만 과제의 n곱하기m보다 N곱하기M이 훨씬 크다는 조건을 독립 저장 셀 수로 엄격하게 해석하면, 4곱하기4에서 64곱하기64로 확장한 강희 v1_rg가 직접 대응합니다. 따라서 하나의 성능 점수로 선택을 정당화하지 않았으며 최종 메인 선택은 팀의 판단 사항으로 남겨 둡니다.')
card(s,40,154,425,250,'통합 구현을 우선하면','현수 final3\n큰 센서 입력 → 내부 자세 추정 → 메모리\n\n별도 C/K8 SW: 정합 p95에 강점\n물리 검증 잔여 항목 공개',TEAL)
card(s,495,154,425,250,'독립 저장 셀 확장을 우선하면','강희 v1_rg\n4×4 입력 → 64×64 저장 셀\n\n작은 회로의 직접 명세 대응\n최신 mul1024와 구분',CORAL)
band(s,'조건부 추천이며 팀의 최종 메인 선택은 미확정이다.',y=441)

s=new('결과와 원시 근거를 함께 전달한다','11  전달물과 남은 검증','FINAL_COMPARISON_KO.txt; SOURCE_SNAPSHOT_MANIFEST.json; evidence/a1/',50,
'이번 전달물에는 발표자료와 대본뿐 아니라 비교 프로토콜, 원시 로그, 저장된 투영 데이터, 수식 재현 코드, 팀별 검토 기록을 함께 묶었습니다. 서버 보관 대상은 발표 묶음과 기존 수집본의 전체 일반 파일이며, 실제 전달 완료 여부와 원격 해시 확인 결과는 전달 기록으로 별도 명시합니다. 남은 검증은 최종 깊이 보정 지도와 Sep15의 공통 비교, 공간적으로 흩어진 이벤트 부하, 양쪽의 동일한 메모리 종점, 그리고 DRC와 timing violation 해소입니다. 오늘 발표의 핵심은 제한된 실제 비교에서 확인한 장점과 아직 검증되지 않은 범위를 동시에 제시하는 것입니다. 감사합니다.')
card(s,40,154,425,242,'제공 자료','편집 가능한 PPTX · PDF\n10분 발표 대본 · 예상 Q&A\n비교 코드 · 원시 로그 · 수치 JSON\n원본 수집본 · 해시 목록\n작업자 8명의 근거 검토',TEAL)
card(s,495,154,425,242,'남은 검증','최종 depth · Sep15 공통 비교\n서로 다른 픽셀의 지속 입력\n같은 메모리 종점의 시스템 시험\nDRC / timing violation 해소\n동일 조건의 energy/event',CORAL)
band(s,'이 자료는 검증 결과 전달용이며 대회 공식 제출 완료를 의미하지 않는다.',y=441)

s=new('시간축 대응과 UNKNOWN을 숨기지 않았다','APPENDIX A  데이터 대응','reviews/a5/DELIVERY_REVIEW.txt; evidence/a1/reviews/QUALITY_FINAL_SOURCE.json',note='질문이 있을 때만 설명합니다. 334는 이벤트 수가 아니라 제외된 특징 대응점 쌍 수입니다. SDK와 H5의 75,329,889개 이벤트는 순서·좌표·정규화 극성이 일치했습니다. raw 프레임은 중복을 유지한 좌표·정규화 극성의 multiset과 검증된 SDK 구간으로 대응시켰습니다. 시간 offset이나 비율 피팅은 하지 않았습니다.')
table(s,['단계','확인 결과'],[
['SDK↔H5 이벤트 동일성','75,329,889개 순서·좌표·정규화 극성 일치'],['raw 프레임 대응','2,063 중 2,049 확정 / 14 UNKNOWN'],['고정 특징 대응점','71,097 중 공통 70,763 / 제외 334'],['제외의 의미','시간 대응 불확실성 · 회로 손실 아님'],['정보 접근 차이','G: 다음 pose 보간 / H: 프레임 단위 인과 적용']
],widths=[240,640],row_h=49,size=16)
band(s,'실제 정답 좌표 아님 · 통계적으로 독립인 70,763개 실험 아님',y=442,color=AMBER)

s=new('native 과부하 시험의 PASS는 무손실이 아니다','APPENDIX B  공통시험과 분리','evidence/a1/throughput/package/runs02/{native_rotate,native_burst}/console.log',note='강희 native 16소스 동시 발화 시험은 공통 비교 순위에 사용하지 않았습니다. 카운터 보존식 PASS와 무손실은 다릅니다.')
table(s,['강희 native 조건','수락 / 출력','입력 overrun(미수락)'],[
['매 클록 1소스 순환','4,096 / 4,096','0'],['16소스 매 클록 동시','4,376 / 4,376','61,160 / 65,536 제공']
],widths=[330,240,310],row_h=66,size=17)
text(s,'93.3228%',40,354,450,50,34,CORAL,True)
text(s,'동시 지속 과부하의 입력 overrun 비율  |  최대 지연 295 cycles',40,412,880,30,17,INK)
band(s,'보존식 PASS · 현수와의 성능 순위에 사용하지 않음',y=449,color=AMBER)

s=new('전체 면적과 전력은 동일 기능의 비교가 아니다','APPENDIX C  PPA 범위','evidence/a1/FINAL_COMPARISON_KO.txt §6; reviews/a7/DELIVERY_REVIEW.txt',note='전체 면적의 차이는 메모리 용량과 추정기 포함 여부의 영향을 받습니다. 현수 전력에는 macro 내부 동적 및 누설 모델이 빠져 있어 강희와 같은 기능의 에너지 비교를 할 수 없습니다.')
table(s,['항목','현수 final3','강희 v1_rg ECO8'],[
['셀·매크로 면적 (μm²)','4,521,228.334','160,681.518'],['추정기','포함','미포함'],['world','131,072bit / log-count','8,192bit / valid·polarity'],['보고 전력','13.02496mW','5.75276mW'],['전력 비교 제한','macro 내부 모델 누락','클록·활동도·범위 다름']
],widths=[230,325,325],row_h=46,size=16)
band(s,'동일 메모리 모델 · 동일 기능 · 동일 활동도의 energy/event가 없어 전력 순위 미판정',y=442,color=AMBER)

s=new('질문에는 측정 조건까지 함께 답한다','APPENDIX D  예상 Q&A','QA_KO.txt; evidence/a1/FINAL_COMPARISON_KO.txt',note='상세 답변은 QA_KO.txt에 있습니다. 짧게 결론을 답한 뒤 측정 조건과 아직 확인하지 못한 범위를 덧붙입니다.')
table(s,['질문','핵심 답변'],[
['강희가 더 정확한가?','이번 B1 중앙값은 유리 / p95는 현수 유리'],['현수가 더 완성됐는가?','통합 범위는 넓음 / 전체 signoff 완료 아님'],['최종 지도도 비교했는가?','최신 depth 지도 공통 정량 비교는 미완료'],['강희는 무손실인가?','공통 시험 통과 / native 과부하 overrun 존재'],['어느 회로를 제출할 것인가?','통합 범위와 독립 셀 확장 중 우선 목표로 결정']
],widths=[260,620],row_h=53,size=16)

for i,s in enumerate(slides,1):footer(s,i)
assert sum(s['seconds'] for s in slides)==600
(OUT/'SLIDE_CONTENT.json').write_text(json.dumps(slides,ensure_ascii=False,indent=2)+'\n')

def rgb(h):return RGBColor.from_string(h)
prs=Presentation();prs.slide_width=Inches(13.333333);prs.slide_height=Inches(7.5)
pdf=canvas.Canvas(str(OUT/'REDRED_비교발표_20261030.pdf'),pagesize=(W,H))
pdf.setTitle('REDRED 이벤트 공간 지도 — 구현 비교와 검증');pdf.setAuthor('Team REDRED')
for i,s in enumerate(slides,1):
    ps=prs.slides.add_slide(prs.slide_layouts[6])
    ps.notes_slide.notes_text_frame.text=f"{i:02d}. {s['title']}\n예상 {s['seconds']}초\n\n{s['note']}\n\n근거: {s['source']}"
    for e in s['items']:
        x,y,w,h=[e[k] for k in ['x','y','w','h']]
        if e['kind']=='rect':
            sh=ps.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if e['radius'] else MSO_SHAPE.RECTANGLE,Pt(x),Pt(y),Pt(w),Pt(h))
            if e['radius']:sh.adjustments[0]=.08
            sh.fill.solid();sh.fill.fore_color.rgb=rgb(e['color']);sh.line.fill.background()
            pdf.setFillColor('#'+e['color'])
            if e['radius']:pdf.roundRect(x,H-y-h,w,h,6,stroke=0,fill=1)
            else:pdf.rect(x,H-y-h,w,h,stroke=0,fill=1)
        elif e['kind']=='image':
            ps.shapes.add_picture(e['path'],Pt(x),Pt(y),Pt(w),Pt(h))
            pdf.drawImage(e['path'],x,H-y-h,w,h,mask='auto')
        else:
            box=ps.shapes.add_textbox(Pt(x),Pt(y),Pt(w),Pt(h));tf=box.text_frame
            tf.clear();tf.word_wrap=False;tf.margin_left=tf.margin_right=tf.margin_top=tf.margin_bottom=0
            tf.vertical_anchor=MSO_ANCHOR.TOP
            for n,line in enumerate(e['lines']):
                p=tf.paragraphs[0] if n==0 else tf.add_paragraph();p.text=line
                p.font.name='Malgun Gothic';p.font.size=Pt(e['size']);p.font.bold=e['bold'];p.font.color.rgb=rgb(e['color'])
                p.space_before=Pt(0);p.space_after=Pt(0);p.line_spacing=Pt(e['size']*1.35)
                # East Asian and complex-script font choice is explicit in the package.
                from pptx.oxml.xmlchemy import OxmlElement
                for run in p.runs:
                    rpr=run._r.get_or_add_rPr()
                    for tag in ['a:ea','a:cs']:
                        a=OxmlElement(tag);a.set('typeface','Malgun Gothic');rpr.append(a)
            pdf.setFont('MalgunBold' if e['bold'] else 'Malgun',e['size']);pdf.setFillColor('#'+e['color'])
            for n,line in enumerate(e['lines']):pdf.drawString(x,H-y-e['size']-n*e['size']*1.35,line)
    pdf.showPage()
pdf.save();prs.save(OUT/'REDRED_비교발표_20261030.pptx')

script=['REDRED 구현 비교 발표 대본 — 본문 12장 / 10분','2026-10-29 검증 결과 기준. 뒤의 4장은 질의응답용 부록.','']
elapsed=0
for i,s in enumerate(slides,1):
    if s['seconds']:
        end=elapsed+s['seconds'];span=f'{elapsed//60:02d}:{elapsed%60:02d}–{end//60:02d}:{end%60:02d}';elapsed=end
    else:span='부록 / 필요 시'
    script.extend([f"{i:02d}. {s['title']} [{span}]",s['note'],'근거: '+s['source'],''])
(OUT/'발표대본_10분_KO.txt').write_text('\n'.join(script)+'\n')
qa=[
('강희가 성능 자체도 더 좋은가?','지표별로 다릅니다. 공통 B1 정합 중앙값과 4px 이내 비율, 제한된 좌표변환, 같은 픽셀 최대부하 수락 수는 강희가 유리합니다. p95와 큰 센서·내부 추정·메모리의 통합 범위는 현수가 유리합니다. 전체 시스템 성능 순위로 일반화하지 않습니다.'),
('왜 334쌍을 제외했는가?','전체 71,097 특징 대응점 쌍 중 강희 시간 연결이 불명확한 334쌍을 양쪽 공통 비교에서 제외했습니다. 70,763쌍을 같은 분모로 사용했습니다. 해당 제외는 raw frame 1896과 연결됩니다. 이벤트 손실이 아닙니다. 전체 분모의 비율과 coverage는 QUALITY_FINAL_SOURCE.json에 보존했습니다.'),
('4px는 공식 기준인가?','이번 개발용 비교 문턱입니다. 공식 합격선이 아니며 측정 후 후보별로 조정하지 않았습니다.'),
('이 수치는 물리 정답과의 오차인가?','아닙니다. 고정 특징 대응점의 정합 일관성 대리지표입니다. 물리 GT 검증, 퇴화 mapping 방어의 완전한 검증, 독립 표본 기반 유의성 검정은 이 표로 입증하지 않았습니다.'),
('실시간 조건도 같은가?','같지 않습니다. G B1은 4ms 창과 다음 pose를 이용한 보간을 포함합니다. H 비교물은 프레임 단위 인과적 적용 기록에서 만든 파생 결과입니다. 같은 정보 접근 비용의 실시간 추정기 순위가 아닙니다.'),
('강희 최종 depth가 더 좋은 것 아닌가?','이번 공통 정량 비교에는 depth 없는 B1을 사용했습니다. FINAL_comparison.png는 기존 최종 보정 갤러리의 정성 사례입니다. 정확한 생성 명령·궤적·depth/layer 구성과 B1 평가 결과의 연결은 미확인입니다. B1 정량 점수를 이 그림의 점수로 해석하지 않습니다. 최종 depth와 Sep15 전체 경로의 공통 정량 비교는 미완료입니다.'),
('현수 2건은 수락 후 유실인가?','아닙니다. ready가 낮을 때 소스가 재시도하지 않아 미수락한 2건입니다. 공통 최대부하에서 현수 수락·처리는 4,094/4,094이고 강희는 4,096/4,096입니다.'),
('강희는 매 클록 무손실인가?','공통 한 픽셀 시험과 native 1소스 순환에서는 해당 결과가 확인됐습니다. native 16소스 동시 지속 입력은 65,536 중 61,160 overrun이 발생했습니다. 보존식 PASS와 무손실은 다릅니다.'),
('RTL 종점은 완전히 동일한가?','현수는 writer cache admission이고 강희는 외부 write 포트입니다. 현수는 frame-end flush를 완료했고 TB 행동 메모리 모델의 read/write가 각각 1회 관찰됐습니다. 강희 외부 배열은 구현하지 않았습니다. 물리 SRAM 검증이나 동일한 시스템 메모리 완료 처리량으로 해석하지 않습니다.'),
('왜 현수 면적이 큰가?','현수 final3는 내부 추정기와 큰 메모리를 포함합니다. 전체 4,521,228.334 μm² 중 world macro 1,458,829.125, 추정기 내부 macro 2,735,304.609, 추정기 비macro 215,590.977, writer 70,923.618, 나머지 40,580.005입니다. 강희 v1_rg는 추정기가 없고 world가 작습니다.'),
('전력은 누가 더 좋은가?','보고값은 H 13.02496mW와 G v1_rg 5.75276mW이나, 클록·활동도·기능이 다르고 H macro 내부 동적/누설 모델이 누락돼 직접 순위를 만들 수 없습니다. 동일 조건의 energy/event는 확보하지 않았습니다.'),
('setup/hold 양수면 검증이 완료됐는가?','아닙니다. H DRC10, transition/glitch 및 행동 메모리 모델 한계가 남습니다. G v1_rg에는 timing violation24가 있습니다. G mul1024의 별도 물리 결과도 setup/hold 위반이 남습니다.'),
('n×m << N×M 조건을 만족하는가?','독립 저장 셀 수의 조건이면 G v1_rg의 4×4→64×64가 직접 대응합니다. H는 960×720 센서보다 독립 저장 셀이 적고 8px 셀로 더 넓은 영역을 표현합니다. 넓은 영역과 더 많은 독립 셀은 구분해야 합니다.'),
('최종 메인 회로는 무엇인가?','통합 구현을 우선하면 H final3, 독립 저장 셀 확장을 우선하면 G v1_rg를 조건부 추천합니다. 사용자가 최종 선택했다고 기록하지 않았습니다. 최신 mul1024를 저장 배열까지 포함한 최종 시스템으로 제출하지 않습니다.'),
('발표자료와 원시 근거는 재현 가능한가?','원본 검증 코드는 a3/a4 절대경로에 의존합니다. 함께 제공하는 verify_delivery.py는 패키지 상대경로에서 저장된 projection의 핵심 정합 수치를 재계산하며, 재검증 결과를 QUALITY_REPLAY_CHECK.json에 기록합니다. 원시 로그와 소스의 해시도 보존합니다. 전체 RTL/EDA 재실행에는 원본 데이터, EDA 도구와 라이브러리 등 외부 의존성이 필요하며 이것까지 독립 실행 가능한 패키지라고 주장하지 않습니다.')]
(OUT/'QA_KO.txt').write_text('\n\n'.join(f'{i}. {q}\n{a}' for i,(q,a) in enumerate(qa,1))+'\n')
if Path(__file__).resolve()!=OUT/'build_deck.py':shutil.copy2(__file__,OUT/'build_deck.py')
print(json.dumps({'slides':len(slides),'main_seconds':elapsed,'pptx':str(OUT/'REDRED_비교발표_20261030.pptx')},ensure_ascii=False))
