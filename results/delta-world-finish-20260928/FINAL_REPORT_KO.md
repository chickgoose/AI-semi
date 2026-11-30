# 전체 입력 world 경로·물리 구현 검증 결과

작성일: 2026-09-29. 9월 28일 시작한 개선 작업의 후속 결과다.
이 보고서는 기술 공유용이며, 개인 지원서·면담 자료를 포함하지 않는다.

**현재 결과(2026-09-29): 물리 후보010의 공학적 검사 PASS, 012의 boundary14·coefficient19 무지연/MAX/MIN 6개 기능 marker PASS, raw diagnostics와 SDF 최종 판정은 HOLD다.**
보정 없는 입력 핀 기준 slow/fast 양쪽 뷰에서 FF setup·hold가 각각
2,671/2,671개 통과했고, 최악 setup은 +23/+3,379ps, hold는 +6/+17ps다.
외부 입출력 assertion, 전기적 제한, 배치·DRC·antenna·연결 검사도 통과했다.
근거는 `root_architecture/physical_repair_010/REVIEW.md`와 실제 실행 receipt다.
이는 제조사 signoff나 새 netlist의 timed simulation 통과를 뜻하지 않는다.
010에 결속된 `root_gate/repair004_008`은14/19-event 기능 marker를410/547cycle로
통과했지만, 각 실행에서 환경 경고165개와 CUVWSP·NTCNTX 각1개가 남아
`FUNCTIONAL_PASS_DIAGNOSTICS_HOLD`다. 경고를 무시해 clean PASS로 바꾸지 않았다.
별도 `root_gate/repaired_gate_012`에서 010에 결속된 boundary14와
coefficient19의 routed-zero/MAX SDF/MIN SDF 6개가 각각 410/547cycle 기능
marker와 xrun exit0을 기록했다. 네 timed 실행 모두 실제 timing check·notifier를
활성화했고, 각 실행의 path delay 39,961/39,961 및 timing check
10,682/10,682, disabled0을 보고했다. 독립 `GATE012_ACTUAL_TIMED_REVIEW.md`는
네 건 각각의 named-cell·IOPATH·interconnect destination 동일성, 수치,
source-bound SDFNCAP 66개 목적지를 대조했다. timed 실행마다 DLCPTH 180개,
CUVWSP 1개, SDFNCAP 66개를 보존했고 실제 timing violation/error는 없었다.
zero 실행의 DLCPTH 165개와 CUVWSP는 동일 후보·fixture의 timed **시도만**
허용한 근거였다. 새 model-path probe는 39,961개 수와 model/export metadata를
확인했다. 독립 검토는 bounded-with-diagnostics 판정을 뒷받침하지만 root의
명시적 최종 판정이나 warning-free PASS를 대신하지 않는다. raw HOLD는 그대로다.
경고 억제나 검사 비활성화로 PASS를 만들지 않았다. warm013은 staging 중이다.
전체 affine RTL 검증은 그대로 PASS지만 장면 전체의 world 정합은 여전히 HOLD다.

### 보존된 과거 후보·실패 이력 — 현재010 결과와 구분

`root_gate/final_005`의 원래003 하드웨어 대상14-event 시험은
RTL·합성 netlist·배치배선 netlist 무지연에서 모두 410 cycle로 통과했다.
실제 MAX SDF에서는 reset 해제 경로의 enable setup 위반(요구 149 ps,
관찰 간격 129 ps) 뒤 timeout이 발생했다. MIN은 기능 marker를 통과했으나
도구/annotation 경고 때문에 아직 qualified PASS가 아니다. 기존 P&R의
양수 slack만으로 최종 타이밍 검증 완료를 주장할 수 없다.
CCOpt source latency 보정과 slow hold 검사 범위 문제를 후속 핀 기준 검증으로
확인했다. 아래 기존 P&R 수치는 당시 조건의 보고값이며 실패 이력을 보존한다.

읽기 전용 `root_architecture/sdf_failure_review/attempt_003`에서 보정 없는
pin_slow/pin_fast 뷰를 실제 실행했다. 같은 5 ns/입출력 0.25 ns/불확실성
0.1 ns에서 slow hold 1,008/2,671개 위반(최악 −0.507 ns), fast hold
37/2,671개 위반, slow 출력 cfg_ready −0.273 ns를 확인했다.
FF setup 2,671개 MET만으로 출력 assertion 통과를 추정해서도 안 된다.
원본003을 보존하고 별도 post-route 수정 후보004를 실행했다.
004는 실제 명령 실행을 완료했지만 slow hold 323개(최악 −0.512 ns),
fast hold 6개(−0.011 ns), cfg_ready setup −0.035 ns가 남아 승격하지 않았다.
처음 실패했던 reset-enable 경로는 +92/+141 ps로 수정됐지만 다른 경로는
남았다. 로그는 388개 hold net에서 합법적인 버퍼 배치 위치 부족을 보고했다.
셀 18,168개, 면적 47,263.032 µm², vectorless 3.22233288 mW로 비용이 늘었다.
005는 명시적인 hold 셀 임시 중첩 삽입 후 합법화와 cfg_ready 경로 셀 크기
조정을 적용했다. 실제 결과 setup 최악 +17 ps, fast hold +14 ps로 통과했지만
slow hold 66개(최악 −391 ps)가 남았다. 18,481셀/48,202.164 µm²/
3.27131262 mW(vectorless)다.
006v3에서는 실제 지연 셀66개를 배치·배선해 slow hold를2개까지 줄였지만,
slow FF setup1개·출력setup1개(최악−41ps)와 전이시간 위반이 남았다.
반올림−0.000ns인 hold2개도 통과로 취급하지 않는다. 18,547셀/
48,507.912µm²/3.30145463mW다. 007은 setup을 통과했지만 hold3개와
slew3개 net이 남았다. 008은 hold를 닫았으나 기존 NOR가 약126–141µm 이동해
setup·slew가 악화했다. 009는10µm 이동 제한하에서16개 중첩을 남겨 중단했다.
010은007 기준선의 세 NOR 크기 변경·세 지연 셀 추가를 유지하면서
sink 인접 seed와 국소 배치를 적용했다. 기존 셀24개만 최대7.73µm 이동했고
새 지연 셀3개는 요청한 seed 위치에 그대로 배치돼 현재 물리 검사를 통과했다.

추가 계수 시험 `root_gate/coefficient_006`도 실제 RTL·합성·배치배선 무지연에서
모두 통과했다: 19 event, 17 write, 2 unmapped, 4회 계수 발행, 13개 고유 SRAM
셀, 547 cycle. 부호/소수 계수와 이전 slot 유지, terminal backpressure를 검사했다.
이 결과는 timed gate 통과나 모든 계수 비트의 완전한 등가성 증명이 아니다.

`root_gate/warm_reset_009`의 독립 공개 인터페이스 시험은 local RTL에서
4accepted=3terminal+1abort,128cycle로 통과했다. 메모리 거래 중 warm reset,
drain 뒤 abort ID 유지, 입력 차단·재개, 옛 pose 거부, cold reset 복구를
검사했다. abort는 SRAM rollback이 아니며 write가 먼저 완료될 수 있다.
한 bank/address/cutpoint의 시험으로, 현재 gate/SDF 통과를 뜻하지 않는다.

과거 `root_gate/final_005`의 실제 SDF 통계는 path delay 38,309/38,309 및 timing check
10,682/10,682, disabled 0이다. 이 annotation 적용 결과는 MAX 동작 실패를
상쇄하지 않는다. 환경 경고 및 continuous-assign 관련 annotation 경고도 보존했다.

아래는 보존된 재부팅 중단 시점이며 최신 실행 결과가 아니다.

재부팅 체크포인트: 사용자 요청으로 작업을 일시 중지했다. 마지막 새 5ns
fixture의 RTL 시험은 testbench의 동적 SDF 주석 호출에 대한 elaboration 오류로
xrun exit 1로 종료했다. stimulus 실행 전이므로 DUT 기능 실패는 아니다.
mapped003/routed003/SDF 시험은 시작하지 않았다.
앞서 완료한 전체 이벤트 RTL 및 P&R 결과는 그대로 보존돼 있다.
최종 배포 봉인본은 아직 만들지 않았다. 재개 지점은 `REBOOT_CHECKPOINT.md`다.

## 1. 결론과 완료 범위

**전체 원본 입력에 대한 최종 affine RTL/메모리 결과 검증은 통과했다.
기존003의 입력 핀 기준 타이밍 실패를 수정한 후보010은 같은5ns에서 실제
공학적 물리 검사를 통과했다. 새 netlist의 gate/SDF 최종 판정은 아직 보류이며,
실제 장면 전체의 world 정합 정확도는 아직
통과하지 못했다. 따라서 프로젝트 전체 완성 또는 모든 이벤트의 정합 성공으로
표현하면 안 된다.**

| 구분 | 최종 결과 | 뜻과 한계 |
|---|---|---|
| 원본 입력 처리 | 162,076,396개 전부 실제 RTL 실행 | 축소 표본이나 대체 수식만 실행한 결과가 아님 |
| 최종 지도 비교 | 두 기록의 모든 유효 셀·1,031개 epoch별 카운터 정확히 일치 | 중간 지도 1,031개 전체 snapshot 비교가 아님; 실제 공간 정답과의 일치도 아님 |
| 지도 범위 | 4096×2048, 범위 밖 이벤트 0 | canvas 잘림 해결; 위치 추정 실패까지 해결한 것은 아님 |
| 추정 불가 | 2,476,484개 이벤트를 invalid로 명시 | 숨겨서 버리거나 정상 정합으로 세지 않음 |
| 장거리 정합 기준 | Sep22 0/17, Sep15 13/15 | 기존 평가 기준 유지, 전체 정합 미완료 |
| 현재 물리 후보010 | 5ns, slow/fast setup +23/+3,379ps, hold +6/+17ps | 보정 없는 핀 기준 양쪽 뷰 공학적 검사 PASS; 좁은 margin과 모델 조건 명시 |
| 현재 물리 검사 | 010 전기적 제한·배치·DRC·antenna·연결 PASS | 교육용 PDK 검사이며 제조사 signoff 아님 |
| 새 gate/SDF | 012 boundary14·coefficient19 routed-zero/MAX/MIN 각각 410/547cycle 기능 marker PASS·raw diagnostics HOLD | 네 timed 독립 review 완료, root bounded 판정·warm013 대기; 과거003 MAX 실패 보존 |

## 2. 실제 동작 구조

이번 입력은 과거 UZH 240×180 또는 4×4 AER 데모가 아니라 **공식 SDK의
960×720 센서 기록 두 개**다. Sep22는 75,329,889개, Sep15는 86,746,507개다.

동작은 다음과 같다.

`원본 이벤트·epoch → 유효성/계수 준비 판정 → Q14 affine 좌표 변환
→ 4096×2048 주소 및 4-bank 선택 → timestamp/polarity 읽기-수정-쓰기
→ 완료 또는 invalid/outside/stale 사유 기록`

지도 셀은 **valid 1 + timestamp 32 + polarity_seen 2 = 35 bit**다.
밝기 영상, 이벤트 누적 개수, 깊이 또는 3차원 위치를 저장하는 지도가 아니다.
논리 저장량은 35 MiB이며 실제 SRAM macro 면적·전력은 이번 P&R에 포함하지 않았다.
이전 2048×1024의 8.75 MiB에서 **4배의 저장 비용**을 감수했다.

같은 timestamp에서는 극성을 OR하고, modulo-32-bit timestamp 차이로 새/과거
이벤트를 판정한다. SDK polarity 0=ON을 RTL p_on=1로 변환한다.
원본의 timestamp 역전도 정렬로 없애지 않고 그대로 처리했다.

최종 모델은 제한된 전역 2D affine chart다. 일반적인 yaw/pitch 구면 world atlas,
보정된 카메라 pose, depth/3D SLAM과 동일하지 않다. 계수 추정은 오프라인이다.
이번 물리 top에 전체 센서의 AER 중재 프런트엔드나 실시간 pose 추정기는 포함되지 않는다.

## 3. 해결한 실제 문제와 개선 근거

### A. invalid 구간 뒤 계수 bank를 잘못 재사용하던 전송 오류

원래 host가 epoch 번호의 짝/홀로 bank를 정했다. 그러나 invalid epoch에서는
계수를 publish하지 않으므로, 다음 유효 epoch가 아직 활성 상태인 bank를 덮으려 했다.
Sep15 epoch 61 및 Sep22 epoch 320에서 실제 전체 RTL 실행이 이 문제를 드러냈다.
DUT의 거부는 정상적인 보호 동작이었다.

수정은 **마지막으로 실제 승인된 PUBLISH의 반대 bank**를 선택하는 것이다.
BEGIN 거부·취소·ABORT·미승인 PUBLISH는 활성 bank를 바꾸지 않는다.
좌표 계수, 입력 순서, 원본 timestamp를 바꾸지 않았다.
6개 host 단위시험, 실제 RTL invalid-gap/의도적 덮어쓰기 시험 및 전체 두 기록으로
확인했다. 실패했던 최초 실행도 보존했다.

### B. 작은 canvas로 인한 범위 밖 처리

좁은 rigid 기준선에서 Sep15의 35,301,244개가 canvas 밖으로 판정됐다.
같은 rigid 계수를 사용하는 넓은 지도 단계에서 이를 0으로 만들고, 이후 최종
affine 계수에서도 0임을 확인했다. Sep22 역시 263,175개에서 0으로 바뀌었다.
단, 넓은 지도에서는 배치 원점도 (512,512)로 명시했으므로 크기만의 단독 효과로
보고하면 안 된다. 기하 추정 개선과 canvas 배치 개선은 별개다.

### C. 수치 해법 개선과 물리 플로 오류 수정

같은 대응점·목적함수를 유지하면서 sparse solver와 정지 조건을 점검했다.
독립 미분 구현이 최종 bounded-affine 수치 조건을 확인했다. Sep15는 원래 float64
정지 기준을 통과하지 못해 확장 정밀도를 사용했다. 이는 전역 최적성이나 실제
장면 정답을 입증하지 않는다.

물리 구현에서는 잘못 연결된 RC 기술 파일, 배치 site 높이가 맞지 않는 BUFX2,
실제 기능 입력으로 쓰인 scan cell에 대한 플로 충돌을 각각 원본 보고서로 확인했다.
활성 RC corner를 읽어 확인하고, 문제 셀은 재매핑했으며 기능성 SI를 임의로
상수화하지 않았다. 최종 netlist에는 BUFX2/SDFF가 없고 0 tool error다.
원래 5 ns를 늘리거나 false-path로 덮지 않았다.

## 4. 최종 affine 전체 RTL 수치

| 항목 | Sep22 | Sep15 |
|---|---:|---:|
| 원본 = 수락 = 최종 disposition | 75,329,889 | 86,746,507 |
| 성공 write | 73,570,444 | 85,962,496 |
| 같은 timestamp merge (write에 포함) | 2,196,014 | 256,390 |
| stale, write하지 않음 | 40,660 | 26,312 |
| pose invalid | 1,718,785 | 757,699 |
| canvas 밖 | 0 | 0 |
| 독립 비교한 최종 셀 | 1,148,812 | 1,837,784 |
| 비교 epoch | 515 | 516 |
| RTL 시뮬레이션 cycle | 882,742,832 | 1,026,625,210 |
| RTL 실행 호스트 시간 (초) | 425.491 | 540.719 |

각 기록에서 write + stale + invalid + outside = 원본 수다. equal merge를
별도로 더하면 중복 계산이다. 호스트 실행 시간은 칩 지연/처리량이 아니다.
전체 실행은 cold reset, 한 번에 하나의 outstanding source event 및 behavioral SRAM
조건이다. 실제 도착률을 모두 감당한다는 최대 처리량 시험으로 해석하지 않는다.

독립 SW는 원본 입력과 최종 A4 raw Q14 계수를 직접 읽으며 RTL 출력에서 답을
생성하지 않는다. 모든 셀의 주소·시간·극성과 모든 epoch별 결과를 비교했다.
A6가 결과 및 입력/계수/실행 파일 hash를 다시 독립 검사했다.
이전 narrow/wide rigid의 봉인된 264개 파일은 바뀌지 않았다.

## 5. 기하 정확도: 개선과 남은 실패

| 항목 (픽셀 단위 proxy) | Sep22 rigid → 최종 affine | Sep15 rigid → 최종 affine |
|---|---:|---:|
| 전체 median | 2.4671 → 2.2651 | 1.6726 → 1.6408 |
| 장거리 median | 8.8639 → 6.9697 | 2.6888 → 2.4849 |
| 장거리 통과 수 | 0/17 → 0/17 | 13/15 → 13/15 |

이는 이미 관찰한 대응점 평가이며 새로운 독립 실측 ground truth가 아니다.
근거리 일부는 악화했다. 따라서 모든 움직임·모든 구간에서 우월하다고 하지 않는다.
오래된 affine 400-iteration 결과와 최종 affine의 차이는 rigid 비교보다 작다.
추가 cycle-weight 후보는 통과 수를 악화시켜 탈락했다. 제한된 projective TRAIN
비교도 미리 둔 개선 조건을 충족하지 못했다. 대비 증강 시도는 invalid 구간을
복구하지 못했다. 이 실패를 숨기거나 평가 분모·기준을 낮추지 않았다.

Sep22의 17개 장거리 항목 중 7개는 보존된 reserved row가 0개이고 2개는
각각 1/8개로 모두 미해결이다. 이 9개는 현재 고정 row의 ≥12-root 지원 조건을
충족할 수 없으므로 같은 평가에서 17/17 PASS는 불가능하다. 나머지 8개 지원
항목도 residual 기준을 넘었다. 빈 row는 실제 장면 겹침이나 TRAIN 대응점 부재의
증명이 아니다. 새 label/row를 얻으면 별도 평가 버전과 사용자 결정이 필요하다.
반복 무늬의 오대응, 관측 공백,
단일 affine 모델의 한계를 현재 자료만으로 완전히 분리할 수 없다.

공식 Q&A 녹취 26:14–26:51은 센서가 자신의 중심이 아니라 축 주위를 이동했다고
설명한다. 따라서 초기 OT의 이상적인 고정 광학 중심 회전과 실제 촬영을 구분해야
한다. 현재 정확한 K/distortion·동기화된 pose GT·독립 static landmark 정답이 없다.
임의의 렌즈 값이나 깊이로 빈 구간을 메우지 않았다.

## 6. 물리 결과와 적용 범위

최종 대상은 `reset_safe_disposition_map_top_wide`, 정확히 고정한16개 RTL 소스다.
합성 기준은 `genus_wide_003`이며 현재 선택한 물리 후보는 별도 실행한
`root_architecture/physical_repair_010/attempt_001`이다. 원래 `pnr_wide_003`과
실패 후보004–009는 변경하지 않고 보존했다.010은007 데이터베이스에서
출발한 국소 수정이며, 실행/수집 exit0과101개 수집 산출물 hash를 독립 확인했다.

- Clock5ns(200MHz), uncertainty0.1ns, input/output delay0.25ns를 유지했다.
- 활성 pin_slow/pin_fast 양쪽에서 FF setup·hold 각각2,671개 MET, 위반0.
  최악 setup +0.023/+3.379ns, hold +0.006/+0.017ns. Source latency는0이며
  실제 CTS를 반영했다. +23ps는 최적화 목표30ps보다 작지만 실제 제한은 통과했다.
- 각 뷰의 외부 early/late 검사1,081개 MET,12개 constant 별도 처리, 위반0.
  Pulse width5,340개 MET. 적용 행이 없는 recovery/removal/gating을 통과로 꾸미지 않는다.
- 양쪽 뷰의 max/min transition·capacitance·fanout6종 검사 모두 위반0.
  배치·DRC·antenna·connectivity 및 PG 검사 통과. 경고가 전혀 없다는 뜻은 아니다.
- 표준셀18,589개, 면적48,627.270µm², 배치 밀도72.97%, 미배치0.
- Vectorless 총3.31052949mW, 활동도 기본값0.2, 실제 VCD/워크로드 전력 아님.
- 95개 포트/1,896bit와 기존 fixed/CTS 셀의 위치·방향을 유지했다.
  불필요한 기능 포트 상수화, RTL 변경, SDC 완화는 하지 않았다.
- 실제 slow 라이브러리0.9V/125°C, fast1.1V/0°C이며 RC는 별도25°C다.
  최종 medium post-route 추출은 coupled RC와 SI-aware 분석을 사용했다.

010의 netlist SHA256은
`b2a0a62201e2f6031d62a705ceda322dd0c4bd39d006a584563d7a3d43be29ea`,
SDF gzip SHA256은
`48f02500ddf9c4403ccbc215a580c9d380d27e30d1ff530fe4408f872f611f58`다.
이 새 산출물에 결속된 012 boundary14·coefficient19 무지연·MAX·MIN 6개는
기능 marker를 통과했다. 네 MAX/MIN 실행의 39,961/39,961 path delay와
10,682/10,682 timing check, disabled0은 실제 012 로그의 집계다.
DLCPTH·CUVWSP 및 timed SDFNCAP의 raw diagnostics는 HOLD로 남는다.
독립 SDF 검토는 완료됐지만 root의 별도 bounded 판정이 아직 없고, strict
warning-free timed gate PASS는 아니다.
008·010의 환경 HOLD와 이전003 MAX 실패도 보존하며 그 결과를 012에 전용하지 않는다.

비교용 과거003 보고값은16,937셀/43,017.102µm²/3.01690156mW,
보정 뷰 setup+30ps/hold+13ps였다. 해당 값은 입력 핀 기준 재검증에서 실패한
이력이며 현재010 수치가 아니다. 수정으로 증가한 면적·전력 비용도 숨기지 않는다.

외부 SRAM macro/controller, pad, 실제 driving-cell, DFT, IR/EM, LVS,
독립 foundry SI signoff가 포함된 전체 칩 결과는 아니다. 12개 constant output은
tie-cell 연결로 별도 확인했다. Vectorless 추정치를 실측 에너지 절감으로 쓰지 않는다.
수정 전후 RC 조건이 다른 수치를 공정한 성능 개선율로 나누지 않는다.

## 7. 다음에 실제로 필요한 것

물리적으로 맞는 좌표 연산기와, 장면의 올바른 좌표를 추정하는 것은 별개의 문제다.
지금 남은 핵심은 solver 반복 횟수나 canvas 크기가 아니다.

1. 완료된 012 네 건의 독립 SDF review를 토대로 root가 raw HOLD를 보존한
   별도 bounded 판정을 명시한다. 별도 warm013 gate도 실제로 완료·검토한다.
   준비·STA나 기능 marker만으로 대체하지 않는다.
2. 원본 촬영의 calibration/축·광학 중심 관계 또는 독립적으로 식별한 static
   reference를 확보해 오대응과 모델 오류를 분리한다. 현재 없는 값을 만들어 쓰지 않는다.
3. 동일한 정답에서 전역 affine으로 가능한 구간과 parallax/관측 공백 구간을 판정한다.
   단일 모델이 부족하면 검증 가능한 지역/깊이 모델 및 추가 메모리·제어 비용을 평가한다.
4. 오프라인 계수 공급을 실시간 추정기로 바꾸고 실제 source 도착률에서 처리량·버퍼를
   검사한다. 현재 full replay만으로 실시간 시스템 완료를 주장할 수 없다.
5. 실제 SRAM·I/O 구현과 해당 공정/보드 조건을 정한 뒤 전체 시스템 물리 검증을 한다.

## 8. 수행 주체와 근거 위치

사용자는 전체 world 정합·물리 검증 완성과 자율적인 개선 탐색을 요청했다.
이번 세부 알고리즘·수치 기준·코드 수정·실행·잠정 공학적 판정은 에이전트가
수행했다. 사용자가 수치나 코드를 직접 설계했다거나 이 결과를 이미 채택했다고
기록하지 않는다. 새로운 결과를 과거 9월 9일 성과로 소급하지 않는다.

현재 캠페인 폴더 기준 핵심 근거:

- `full_rtl_affine/FINAL_REPORT.md`, `FINAL_RECEIPT.json`: 최종 모델 전체 RTL.
- `full_rtl_wide/FINAL_REPORT.md`: 같은 rigid 모델의 넓은 canvas 분리 비교.
- `full_rtl_replay/FINAL_REPORT.md`: 최초 실패와 host 수정, 좁은 지도 전체 실행.
- `root_architecture/physical_repair_010/REVIEW.md`, `attempt_001/receipt.json`: 현재010 물리 검사·실제 산출물 hash.
- `physical/REPORT.md`, `FINAL_RECEIPT.json`: 과거 최초003 물리 조건·보고서 hash; 현재010 판정 아님.
- `physical_report_review.md`: 봉인된 물리 보고서의 SI 설정 설명 정정. 원본은 보존.
- `root_gate/repair004_008/`: 실제010 대상14/19-event 기능 marker PASS·환경 경고HOLD 보존.
- `root_gate/repaired_gate_010/`: 같은010·fixture/model 환경 수정 시험의 raw HOLD 보존.
- `root_gate/repaired_gate_012/`, `root_gate/annotation_review/repair004/GATE012_ACTUAL_TIMED_REVIEW.md`: 6개 기능 marker PASS, raw diagnostics HOLD, 네 timed 실행 독립 검토 완료; root bounded 판정 대기.
- `root_gate/warm_reset_009/`, `warm_gate_011/`: 별도4-event local RTL PASS와 환경 수정 gate 준비; timed 완료 아님.
- `root_gate/final_005/`, `coefficient_006/`: 과거003 하드웨어의 기능 결과와 timed 실패/HOLD.
- `root_gate/final_004/`: 과거 harness/옵션 조사; 현재010 검증 아님.
- `root_gate/final_003/`: 이전 테스트벤치 elaboration 실패 보존본.
- `root_architecture/CONTRACT_FINDINGS.md`: Q&A·SDK의 실제 요구와 모델 경계.
- `root_architecture/physical_review/`: 독립 물리·라이브러리 검토.

봉인본에서는 위 경로 앞에 `root/`가 붙는다. 아래 근거는 봉인본의 상대경로다.

- `workers/a4/extended/`: 최종 추정기·계수·목적함수.
- `workers/a6/final_delta/`, `workers/a6/affine_replay_audit/`: 독립 수치·전체 결과 검증.
- `workers/a7/publication_slots/`: 승인된 publish 기준 bank 할당기와 6개 시험.
- `workers/a2/affine_world_views/`: 최종 RTL 셀과 일치하는 전체 지도 4개 이미지.
- `workers/a8/final_visual/`: 실패를 포함한 고정 ROI 비교.

짧은 사례 요약: 전체 입력에서 드러난 계수 bank 재사용 오류와 지도 범위 잘림을
서로 다른 원인으로 분리하고, 승인 기반 bank 할당 및 넓은 canvas를 적용했다.
최종 affine 계수를 실제 RTL에 연결해 1억 6,207만 이벤트의 모든 최종 지도 셀을
독립 SW와 대조했다. 같은 코어의 5 ns 배치·배선 보고서를 추가 SDF로 검증하는
과정에서 실제 입력 핀 기준 타이밍 결함을 발견했고 후보010에서 공학적 물리
검사를 통과했다. 새 gate/SDF 최종 판정은 아직 보류다. 저장 공간은
4배 증가했으며, 기하 정합 실패와 외부 SRAM·실시간 추정기의 미완료 범위는 남겼다.
