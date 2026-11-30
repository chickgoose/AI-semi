# AI-semi 새 대화 세션 인수인계

## 최우선 2026-10-30: 비교 발표자료 제작·서버 보관

사용자가 중단된 발표 제작과 서버 업로드를 이 세션에서 이어서 완료하도록 요청했다.
현재 작업: `results/presentation-recovery-20261030/DELIVERY_PROGRESS.json`을 먼저 확인한다.
`delivery/`에 본문12장+부록4장 PPTX/PDF, 10분 대본, QA, a1–a9 비교근거가 있다.
a2–a9 tmux 검토 완료; 지적 반영은 `delivery/REVIEW_RESOLUTION.txt`.
저장 projection 재계산 PASS, PDF16장 렌더링 및 PPTX 텍스트/노트/경계 검사 PASS.
서버 보관 폴더 `/home/aiasic26911/REDRED_presentation_20261030_1411`.
기존 서버수집본26,597개/26,732,011,721byte를 별도 server_snapshot으로 복사 완료했다.
발표·비교근거1,263개를 포함한 총27,860개/26,997,131,501byte 원격SHA256 검증PASS.
최종 기록은 `delivery/DELIVERY_RECEIPT.json` / `delivery/SERVER_FINAL_VERIFY.json`.
초기 source-copy receipt의11개차이는 로컬고정본으로 보완 완료. 원본 팀 디렉터리는 무수정.
메인 회로 선택은 미확정, 최신 depth/Sep15 비교와 전체signoff 한계는 보존한다.
서버 보관과 대회 공식 접수는 별개다.

## 최우선 2026-09-30 후속: 2/17 탈락 원인 분석·아래 계층 재설계 제안

사용자: 탈락 이유를 분석하고 저수준부터 보완 구조를 고안하라.
`results/world-rebuild-20260930/REPORT.md`가 최신 종합. 8개 tmux 병렬 분석 완료.
기존 world-unified 후보 NOT_ADOPTED 유지; 새 winner/전체 world 완료 아님.
Sep22 기존17: invalid endpoint+reserved<12인9, valid지만오차실패6,통과2.
고정 평가 자료 자체가 부족해 자세만복구해도기존17진단은8/17상한.
분모/구자료유지, 새독립표식은별도버전으로만추가. 기존proxy는물리GT아님.
신규 root 고정LK 장거리250→340:초기200점 Sep22 0생존/Sep15 56생존;
짧은240→250/330→340 Sep22각188생존. 재검출없는특정추적기시험이지실제동일성증명아님.
Sep22 bin266에20미만. patch/cycle탈락원인은알고리즘gate이며가림/깊이원인확정불가.
64 SDK frame 복원cache정확일치; 무조건1frame화/4frame누적주범설은근거약함.
제안: 적응관측·윤곽그룹→겹친keyframe인계/최대3가설+unknown→취소가능관측graph
→확인된기준지도연결→원본보존/source-backed shadow map재생성.
기존35bit최종셀만으로늦은자세수정복구불가능한합성반례PASS.
새구조는아직미구현,새PPA없음. 우선250→340독립동일성표식/인계ablation으로검증.
evidence/a2–a9 및long_track결과/해시보존. REVIEW.md에독립비판·SDK시각한계.
개인기여는사용자의근본재설계요구와에이전트진단/제안을구분.사용자최종채택미기록.

## 최우선 2026-09-30: Sep15/Sep22 공통 구조 실제 구현·두 차례 비교

현재 사용자 요구는 두 기록 모두의 world 정합 개선 및 혁신 구조 구현이다.
새 캠페인 `results/world-unified-20260929`; 기존 물리010/전체 replay는 수정하지 않았다.
8개 tmux worker a2–a9에 독립 범위를 배정해 1·2차 실험을 수행했다.
가장 유망한 실제 결과: affine-prior 영상 ECC → 공통 global graph 재최적화.
far 통과 Sep22 0/17→2/17, Sep15 13/15→14/15. 그러나 Sep15 중앙값/p90 악화와
사전 내부 검증 탈락으로 NOT_ADOPTED. 전체 world 해결/새 최종 winner 아님.
정확한 결과: a4 `results/world-unified-20260929/round2/global_seeded/REPORT.md`.
A7 처음 rigid-seed 실행은 폐기 이력; 최종 소비한 것은 `seeded_affine`이다.
robust graph/지역mesh/추가cycle특징도 시험했으나 공통 승격 실패, 원본 모두 보존.
root `ARCHITECTURE.md`에 구현 구조/한계/혁신성 범위를 설명했다.
18삼각형 selector 1,048,576좌표 PASS, lane 실제계수+합성좌표119,596건 PASS.
publication v3 held-reset deadlock 및 stalled identity 오류 수정/단독 RTL PASS.
`root_publication_v3/integration` controller–lane bounded 통합 실제PASS:28합성event
=16mapwrite+8lanediag+4controllerdiag/68cycle, 별도quarantine16cycle/오류write0.
실제계수4epoch 사용, fullraw/외부SRAM 완료/PPA 증거는 아니다.
controller known handoff≠SRAM write 완료; fault old-generation 출력은 quarantine 필요.
추정기는 여전히 offline. 지역mesh/new controller는 기존 물리010 PPA를 상속하지 않는다.
이후 상태는 이 캠페인의 최신 보고서/receipt로 확인. 아래 물리 작업 기록은 역사다.

## 최우선 2026-09-29: 012 실제 MAX/MIN 검토 완료, warm014 준비

C=`results/delta-world-finish-20260928`.
물리010 engineering PASS 유지. gate012(servergate_repaired012.rNiV7L7t)
boundary14 MAX/MIN410cycle,coefficient19 MAX/MIN547cycle 실제기능통과,
타이밍위반없음,39,961경로/10,682check완전적용·disabled0.
root의 ROOT_GATE012_TIMED_DECISION.md는 REVIEWED_BOUNDED_WITH_DIAGNOSTICS이며
rawHOLD/strictqualifier보존(경고없는PASS아님). 원래003 MAX실패도보존.
warm013(servergate_warm013.9e2j6hGT)mappedzero 실제128cycle기능통과했으나
collector가mapped를physicalhash와비교하는오류로wrapper1. DUT실패아님.
warm_gate_prepare가NEWwarm014에서mode별해시선택만수정/재검증준비중.
root만SSH, gate_final_review독립검토, final_report_update는4종보고서담당.
현재전체world정합HOLD,외부SRAM/pads미포함. 최종봉인/Windows배포아직안함.

## 2026-09-29 GLS 환경 판정 후속(물리010은 그대로 고정)

물리010 engineering PASS 아래 수치 유지. gate008에서14/19event기능통과,
165DLCPTH+CUVWSP+NTCNTX로HOLD. gate010에서는 -nocsf/-ntcnotchks 적용해
14event410cycle 기능통과하나165DLCPTH+CUVWSP 남음. -nocsf가 경로문제를
해결했다는 주장은 틀림. actual generated cdsrun.lib의 installation SOFTINCLUDE
→cdsvhdl.lib15개 없는경로가 원인. SV/v 실제184unit/176셀master 바인딩확인.
기존 warning/HOLD를 보존하고 root_gate/repaired_gate_012에서 정확한설치설정/
소스/로그hash에 묶인 별도 검토로 timed ATTEMPT만 허용하도록 준비중이다.
008/010에는 certificate발행안됨; 아직 새MAX/MIN 실행전. warm011도미실행.
root만SSH, full_rtl_replay가012패키지, gate_resume가독립검토담당.
전체정합HOLD 원인/후속판단은 root_architecture/WORLD_REMAINING_DECISION.md.

## 2026-09-29 최우선: 물리010 engineering checks PASS, 신규 GLS 진행

`results/delta-world-finish-20260928/root_architecture/physical_repair_010/attempt_001`.
서버 `world_pin_repair010.D81E8c7X`, 실제 완료/101개 hash 검증.
두 corner setup/hold 각각2671개 모두통과; slow +23/+6ps, fast +3379/+17ps.
전기적 제약·배치·DRC·antenna·연결검사 통과.18589셀/48627.270um²/
3.31052949mW vectorless(외부SRAM/pads 제외). 독립검토 REVIEW.md.
009는합법배치실패로중단;010은동일논리를sink인접gap에배치,신규3셀seed이동0,
기존24셀최대7.73um이동. full world정합HOLD(0/17,13/15)는별도문제.
`root_gate/repair004_008/REPAIR_FREEZE.json`이010에고정됨; 신규zero/MAX/MIN
GLS 준비/실행중(root만SSH). warm_reset_009도같은freeze에연결후확인필요.
이하 RUNNING/미선정 상태는 과거기록. 실제최신receipt를확인한다.

## 2026-09-29 최신 실행: 물리009 위치 제한 보정

`results/delta-world-finish-20260928/root_architecture/physical_repair_009/attempt_001/receipt.json`
기준으로 재개한다. root만 서버 실행, 세션95977,
server `/home/aiasic26911/world_pin_repair009.n1DlGIcX`.
007 setup통과(+23ps)이나 hold3/전이시간6pin위반.008 hold전체통과(+6/+17ps)이나
게이트의126–141µm 이동으로 setup/전이시간 재악화.009는007복구, 같은 논리수정에
기존셀10µm이내 이동·fixed/CTS무이동·합법배치를 강제하고 결과를 비교한다.
물리통과 후보가 없어gate008/009는 아직미실행. 이전RUNNING표기는 역사다.
실제full162M RTL검증PASS, 실제world정합HOLD는 변함없다. 최종봉인/Windows배포전.

## 2026-09-29 최신:006v3 완료,007 전기적 제한 보정 준비

006/repair_attempt_003 실제 완료(server world_pin_repair006.JKRDuzwI).
66개 지연 셀 배치/배선 성공; slowhold66→2(반올림−0.000도 위반),
slowFFsetup1/출력setup1(최악−41ps), slow전이시간146pin/fast36pin 위반.
18547셀/48507.912um²/3.30145463mW. 따라서 승격 보류.
root_architecture/physical_repair_007에서 실제 약한 구동부·2hold분기 보정 준비.
008/009 gate는 여전히 미고정·미실행. 전체world정합HOLD도 유지한다.
아래 이전 RUNNING 표기는 역사적 기록이다. 각 receipt를 최종 확인한다.

## 2026-09-29 최신: 선택적 hold 보정006 실제 실행 중

`results/delta-world-finish-20260928`에서 root만 서버 실행한다.
005 실제 완료: setup+17ps/fast hold+14ps, slow hold66개/최악−391ps로 HOLD.
006은005 DB를 복구하여26입력분기+40FF-D에 사전 setup 여유 검사 후 지연 삽입.
006 attempt001은 핀 이름 인자 오류로 중단됐고 기록을 보존했다.
현재 v2 서버 `/home/aiasic26911/world_pin_repair006.RcadojiH`, root 세션29838.
한 번1200초/2CPU. 실제 완료 여부는006/repair_attempt_002/receipt.json 확인.
008 gate 패키지와009 warm-reset gate 패키지 준비 완료, 후보 고정/원격 실행 전.
009 local RTL 실제4event/128cycle PASS, gate PASS 아님.
8tmux final-followup 작업은 완료. 기존003의 보정된 slack은 최종 signoff 아님.
전체 world 정확도 HOLD는 여전하며 최종 증거 봉인/Windows 배포는 아직 안 함.

## 2026-09-29 계속 진행: 물리004 수정 후 아직 HOLD

root_architecture/physical_repair_004/attempt_001 실제 완료, 원본003 보존.
source0 양corner 검사: slowhold323/fast6, cfg_ready setup−35ps 남음.
18168셀/47263.032um²/3.22233288mW(vectorless). GLS008 아직 candidate 미선정.
physical_repair_005/attempt_001은004DB 읽기전용 잔여경로/합법배치 진단이다.
root만 SSH/EDA 실행.8tmux final-followup-20260929 별도검토중.
기존 source-latency +30/+13ps를 완료로 재인용 금지. 전체world정합도HOLD.

## 2026-09-29 재개 후 실제 SDF 실패 조사 (아래 옛 상태보다 우선)

`results/delta-world-finish-20260928`에서 계속한다. root가 유일한 서버 실행자다.
`root_gate/final_005`: 14-event RTL/mapped/routed zero PASS410cycle.
MAX SDF: reset→observed_any/E setup 20ps 부족, timeout. MIN 기능PASS이나 경고HOLD.
`root_gate/coefficient_006`: 별도19-event RTL/mapped/routed zero PASS547cycle.
P&R003의 +30/+13ps는 기존 보정된 clock 기준의 보고값일 뿐 최종 타이밍 완료 아님.
원인은 CTS가 만든 view별 음수 source latency와 누락된 slow hold 범위를 조사 중.
`root_architecture/sdf_failure_review/attempt_002`: 읽기전용 STA진단 실제PASS,
source−.692ns 확인. `attempt_003`은 같은 제약/회로에 보정 없는 NEWpin views 검사.
gate_resume는 독립 annotation 검토, astra_new_arch는 원인/진단 Tcl 담당이며
원본DB·RTL 수정/중복 서버 실행 금지. 환경 probe007은 별도 라이브러리 설정 검토.
최종 세계정합은 여전히HOLD(0/17,13/15); 전체162M RTL·최종셀/epoch 검증은 보존.
아직 snapshot/Windows 최종배포 안 함. 실행 결과는 각 실제 receipt를 확인한다.

## 재부팅 후 재개 — 2026-09-29

사용자가 체크포인트부터 재개를 명시했다. 아래 일시중지는 해제됐다.
`results/delta-world-finish-20260928/resume/PLAN.md`와
`root_gate/final_004` 상태를 우선한다. 8작업자 복구, 마지막 테스트벤치/SDF
보완 진행. 기존 전체RTL/P&R은 재사용하며 결과를 중복 생성하지 않는다.

## 사용자 요청으로 재부팅 전 일시 중지 — 2026-09-29

`results/delta-world-finish-20260928/REBOOT_CHECKPOINT.md`부터 읽는다.
완료된 전체RTL/P&R 결과와 파일은 저장돼 있다. 마지막 새5ns fixture 시험은
exit1로 끝났고 mapped003/routed003/SDF는 아직 실행하지 않았다.
로그 진단부터 재개하되, 사용자 복귀 전 새 실험을 시작하지 않는다.
최종 evidence snapshot 및 Windows 배포는 아직 미완료다.

## 최신 결과 — 2026-09-29 전체 입력 RTL·코어 물리검증

`docs/DELTA_WORLD_FINISH_HANDOFF_20260928.md`와
`results/delta-world-finish-20260928/FINAL_REPORT_KO.md`가 최신이다.
최종 affine 전체162,076,396이벤트 actualRTL과 독립SW 모든셀/epoch 일치,
4096×2048 canvas 밖0. fullsafetop P&R 원래5ns setup+30ps/hold+13ps,
16,937셀/43,017.102um²/3.01690156mW(vectorless), 물리 플로 검사 통과.
실제 전체 world정합은 far0/17·13/15 및 poseinvalid2,476,484로 미완료다.
최종 gate/SDF 별도 결과는 `root_gate/final_003`를 확인한다. 이전 캠페인의
HOLD를 최신 물리 결과로 오인하거나 이전 narrow/rigid만 재실행하지 않는다.
외부SRAM/패드 제외, offline추정, 제조사signoff아님. 사용자 코딩 성과로 소급금지.

## 진행 중인 후속 캠페인 — 2026-09-28 저녁

`docs/DELTA_WORLD_FINISH_HANDOFF_20260928.md`를 우선 읽는다.
사용자가 전체 world 정합·물리검증 완성을 다시 요청하여 새 실험을 진행 중이다.
아래 이전 개선 캠페인의 종료는 새 캠페인의 종료를 뜻하지 않는다.
`results/delta-world-finish-20260928`와 tmux `ai-semi-worldfinish-20260928`의
실제 실행 상태를 확인한 뒤 이어간다. 이전 HOLD 증거는 변경하지 않는다.

## 최신 개선 결과 — 2026-09-28 인터페이스 안전성·타이밍 후속

`docs/DELTA_WORLD_IMPROVEMENT_HANDOFF_20260928.md`와
`results/delta-world-improve-20260928/DECISIONS.md`를 먼저 읽는다.
후속 source bundle `candidate_v3`/`candidate_v3_no_fifo`는 invalid/span 처리,
실제 pose-ready 게시 barrier, 외부 메모리 drain 후 warm reset을 포함한다.
두 버전의 root1,030표본·9개경계입력·전체 frontend reset 반례 검증 PASS.
정합은 여러 후보가 개선됐어도 Sep22 장거리0/17·미수렴이 남아 HOLD다.
물리 수치를 안전 wrapper 전체에 확대하지 않는다. 최종 측정/동일 보강 control은
해당 캠페인 FINAL_REPORT_KO.md와 snapshot/final의 최종 physical receipt를 우선한다.
8작업자/독립 리뷰/물리 증거1,303파일373,618,842byte를 안정 복사·hash 검증했다.
FIFO 코어5.1ns setup/hold는 MET이나 slow transition 위반40term이 남아 물리 HOLD다.
이번 제한된 개선 캠페인의 실험은 종료했다. FULL world 완료나 과거 CAV/ERP winner로
잘못 읽거나 종료한 실험을 아직 background에서 돌리는 것으로 보고하지 않는다.

## 최신 진행 체크포인트 — 2026-09-28 전체 world 정합

`docs/DELTA_FULL_WORLD_HANDOFF_20260928.md`를 먼저 읽는다.
Sep22/Sep15 전체7533만/8675만 SDK행 accounting과 새 rigid 이미지평면 정합·
대표 RTL 연동을 검증했다. 최신 판단은 `results/delta-world-full-20260927/FINAL_REPORT_KO.md`.
97.7183%/99.1265%는 연결률이며 FULL 정확도 합격률이 아니다.
특히 Sep22 장거리 정합 중앙8.86px/0of17쌍 통과로 번짐이 남는다.
코드·근거는 캠페인 `snapshot/final/`에 영구 보존. 확대 지도35MiB,오프라인 추정.
이전 Sep26 계수공유 결과를 보존하며, 과거 CAV/ERP 탐색으로 돌아가지 않는다.

## 최신 완료 체크포인트 — 2026-09-26 DELTA 계수 공유

먼저 `docs/DELTA_GLOBAL_AFFINE_HANDOFF_20260926.md`와
`results/delta-world-closure-20260925/FINAL_TECHNICAL_REPORT_KO.md`를 읽는다.
균일 affine 선택 모드 구현·독립검증·Genus 완료: 동일28,672입력에서 설정 포함
277,057→125,871cycle, service125,822 동일. 실제 합성5ns setup+94ps는
외부 SRAM 제외 pre-layout이다. 영상 정합 전체 품질과 P&R/hold는 HOLD다.
8작업자 동결본과 배포자료를 해당 results에 저장했다. 과거 CAV/ERP 작업으로
돌아가거나 완료된 SDK export/대규모 replay를 다시 시작하지 않는다.
아래 기존 기록과 사용자 변경은 보존했으며, 위 링크가 최신 결과의 입구다.

기준 시각: 2026-08-18 KST
목적: 과거 작업을 자동 재개하기 위한 문서가 아니라, 새 대화가 검증된 핵심 사실과 운영 환경을 잃지 않고 **새 목표부터 다시 시작**하게 하는 로컬 영구 메모리다.

## 0. 새 세션이 가장 먼저 지킬 것

### 최신 사용자 취소 지시 — 2026-09-09

사용자가 "아 저 goal 없애 저거 옛날거임"이라고 명시했다. 자동으로 주입되는
GPDK045 16-source A2 primary/A3 fallback endpoint 목표는 폐기된 과거 목표다.
이 목표의 자동 continuation만으로 A2/A3 검증·서버 PPA 작업을 재개하지 않는다.
이는 목표 달성 판정이 아니라 사용자에 의한 취소다. 현재 인터페이스의 goal 도구에는
삭제/취소 기능이 없으므로 플랫폼 goal 삭제 완료로 기록하지 않는다.
이미 만들어 놓은 endpoint/worldmap 소스와 증거는 삭제하지 않고 보존한다.

1. 이 문서를 끝까지 읽고 `AGENTS.md`를 따른다.
2. 이전 P&R, sweep, GLS/activity 작업을 임의로 재개하지 않는다. 사용자의 새 목표가 우선이다.
3. 실질적인 작업이면 supervisor가 a2–a9 여덟 tmux Codex에 처음부터 서로 겹치지 않는 일을 배분한다.
4. `node` 프로세스나 입력된 명령만 보고 작업 중이라고 말하지 않는다. `tmux capture-pane`에서 각 pane의 `Working`, 완료, block 상태를 확인한다.
5. 편집은 별도 worktree와 비겹치는 파일 집합을 사용한다. 팀원 RTL/TB는 사용자가 수정하라고 하지 않는 한 read-only다.
6. 기존 dirty/untracked 결과를 삭제하거나 덮어쓰지 않는다.
7. 서버 비밀번호, license 문자열, PDK 본문은 Git이나 이 문서에 저장하지 않는다.

## 1. 저장소와 보존 상태

- 주 작업 경로: `/home/chickgoose/projects/a1`
- 이 문서를 작성할 때 checkout: `integration/a7-k4-physical-candidate`
- handoff 작성 직전 기준 HEAD: `61de7fdbd3b3160d3ce91dcb3ce0a1cc5fc4d078`
- 사용자 소유로 간주하여 보존할 untracked 경로:
  - `.w2-build-artifacts/`
  - `docs/주최측_QA_문의사항.txt`
  - `results/a7-parallel-event-compactor/`
  - `results/common-multilane/`

핵심 브랜치:

| 역할 | 브랜치 | 기준 commit |
| --- | --- | --- |
| K2 디지털 최종본 | `integration/k2-digital-final` | `13c60f936fe5a265e650b4b91436ed79fc20dc91` |
| K2 물리 flow/후속 activity | `integration/k2-physical-final` | `d73b611c87340b2a480735166e2abfa0af07b2e1` |
| 현재 설명/결과 문서 | `integration/a7-k4-physical-candidate` | `61de7fdbd3b3160d3ce91dcb3ce0a1cc5fc4d078` |
| core sweep 독립 구현 | `codex/core-sweep-profiles` | `7f33baff32b36894c7d035f3d63fe822dc218713` |

디지털 복구용 bundle 기록:

- Windows 경로: `C:\Users\박준영\AI-semi\AI-semi-k2-digital-final-20260813.bundle`
- SHA-256: `5a7e71f0c09af9debfc20315bbbe52b7cc94934da49ffc9ff44f3c146e1ff4ae`
- 상세: `docs/K2_최종코드_복구방법_20260813.txt`

복구 주의:

- shared Git directory는 `/home/chickgoose/projects/AI-semi/.git`이다.
- 감사 시 등록 worktree는 42개였고 그중 다수가 `/tmp` 삭제로 prunable 상태였다. `/home/chickgoose/projects/a1`~`a9` 영구 worktree는 존재했다.
- `refs/stash`는 `c7c306d2836a638a496c3389db30451a5f972f85`였다.
- 현재 문서 브랜치의 local history는 origin보다 크게 앞서 있었다. origin만으로 복구 가능하다고 가정하지 않는다.
- 위 Windows digital bundle과 아래 6.5 ns evidence archive는 감사 시 이 Linux 로컬 파일시스템에는 없었다.
- untracked result는 Git bundle에 들어가지 않는다. 별도 archive 전에 `git gc`, `git prune`, `git worktree prune`을 실행하지 않는다.
- WSL/PC 재부팅 뒤에는 등록된 `/tmp` worktree가 사라질 수 있다. `scripts/restore_registered_worktrees.sh`가 Git에 남은 branch/HEAD를 원래 경로에 복구하며, 표준 tmux bootstrap이 이 스크립트를 자동 실행한다. `/tmp`에만 있던 미커밋·untracked 파일은 Git으로 복구할 수 없다.

새 세션은 작업 전에 아래를 먼저 기록한다.

```bash
cd /home/chickgoose/projects/a1
git status --short --branch
git worktree list
git branch --show-current
git rev-parse HEAD
```

## 2. 보존할 설계 핵심

### Fovea

- scalar K1, 한 cycle에 최대 1 event.
- 중심 가중 `[1,5,5,1]` 선택 의미가 가장 명확하다.
- 좁고 작지만 1-event/cycle 병목과 source overrun이 크다.

### Cluster2

- 중심/주변 두 native lane과 row bitmap으로 최대 8 occurrence/cycle을 표현한다.
- 처리량과 손실 면에서 Fovea보다 유리하지만 Fovea의 scalar weight/round/prefer-center 의미를 그대로 보존하지 않는다.
- Fovea와의 **native core-only** 비교 대상이다.

### Fovea+A7 / R1

- Fovea selector는 유지하고 scalar 4-bit address를 2-bit DDR로 보낸다.
- K1 complete endpoint, physical link 3 wires.
- Fovea의 처리량/overrun 자체는 개선하지 않고 link 폭만 줄인다.

### A2 Batched-IWRR K2 + P6

- 성능 우선 K2 설계.
- `[1,5,5,1]` 장기 aggregate service 비율은 보존하지만 exact scalar-prefix는 아니다.
- P6 6-wire link, complete endpoint에서 charged 11-bit elastic buffer를 포함한다.
- 디지털 처리량은 가장 높지만 A3보다 물리 비용이 크다.

### A3 Exact Scalar-Prefix K2 + P6

- 의미 보존 우선 K2 설계.
- 현재 pending snapshot에 Fovea scalar 선택을 두 microstep 적용한다.
- exact scalar-prefix K2이며 A2보다 작고 얕지만 처리량은 낮다.

### A4

- aggregate-only K2 연구 후보다.
- 최종 디지털 Pareto에서 A2보다 성능/비용이 불리하여 발표 주후보에서 제외했다.
- 별도 연구 결과로만 보존한다.

핵심 해석:

- A2: `Fovea aggregate 의미 + Cluster2 이상급 처리량`의 성능형 hybrid.
- A3: `Fovea exact-prefix 의미 + Cluster2급 처리량`의 의미보존형 hybrid.
- “A2/A3가 모든 면에서 Fovea/Cluster2보다 우월하다”는 주장은 틀리다. A2/A3는 더 넓고 복잡한 K2 complete endpoint다.

## 3. 공용 workload/TB 계약

공용 TB와 workload는 candidate-neutral clean-slate 기준이다. 팀원 native RTL/TB와 섞어 수정하지 않는다.

주요 경로:

- `tb/clean/aer_clean_tb.sv`
- `tb/clean/aer_bench_if.sv`
- `tb/clean/aer_clean_assertions.sv`
- `benchmarks/clean_slate_aer/`
- `docs/TEAM_COMMON_WORKLOAD_GUIDE.md`
- `docs/팀원_공용_AER_워크로드_TB_안내.txt`

알려진 frozen SHA:

- `aer_clean_tb.sv`: `27d9437a...`
- `aer_bench_if.sv`: `fbca24e7...`
- assertions: `ab3bca49...`
- full50 official manifest: `9fe40060...`
- capacity22 official manifest: `99a8bbd3...`

새 증거를 만들 때는 줄임표가 아닌 전체 SHA를 실제 파일/manifest에서 다시 읽어 기록한다.

필수 의미:

```text
generated = source_overrun + accepted
accepted = delivered          # hard-correct run
```

- source마다 pending latch는 정확히 1개다.
- pending 중 같은 source가 재발화하면 무제한 TB queue에 넣지 않고 `source_overrun`이다.
- `source_overrun`은 capacity/performance 결과이지 hard correctness 오류가 아니다.
- phantom, duplicate, corrupt, reorder, accepted-missing, illegal/X output, drain timeout은 hard failure다.
- TB-only binding은 FIFO, retry, arbitration, serializer, storage, 새로운 기능을 추가하면 안 된다.
- 없는 기능은 `SKIP_UNSUPPORTED`로 표시한다.
- `capacity22`는 full50의 exact 22-trace subset이다. 50+22를 72개의 독립 표본으로 합산하지 않는다.
- native unit tests, common workload evidence, physical PPA evidence는 서로 별도 증거다.

## 4. 디지털 결과의 현재 기준

상세 원문: `docs/K2_디지털개발_최종현황_20260813.txt`
주요 receipt는 `integration/k2-digital-final` 브랜치의 `tests/a23_full_p6_replay/result.json`, `audits/a7_k2_cost_closure/result.json`, `audits/k2_final_selection/result.json`이다. 현재 checkout에 없으면 파일이 사라진 것이 아니라 브랜치가 다른 것이다.

```bash
git show integration/k2-digital-final:tests/a23_full_p6_replay/result.json
git show integration/k2-digital-final:audits/k2_final_selection/result.json
```

| 후보 | full50 accepted=retired | overrun | fixed-window EPC | capacity22 accepted | capacity22 EPC |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fovea | 78,229 | 28,187 | 0.673901421 | 42,163 | 0.757866503 |
| Cluster2 | 94,157 | 12,259 | 0.811620447 | 57,802 | 1.040124568 |
| A2+P6 | 104,046 | 2,370 | 0.896281733 | 63,246 | 1.137384793 |
| A3+P6 | 93,645 | 12,771 | 0.806670806 | 57,280 | 1.030061924 |

A2/A3 actual-P6 replay는 full50 150회, reset/drain 3회, actual-RTL mutant 15개 kill, 두 캠페인 byte-identical까지 확보했다. A2 accept→retire는 고정 3 cycle, A3는 고정 2 cycle이다.

중요한 증거 경계:

- Fovea/Cluster2 회수 Xcelium 결과와 A2/A3 actual-P6 replay는 같은 frozen 수요를 사용했지만 하나의 동일 official attempt는 아니다.
- 따라서 위 표는 설계 판단에 유용하지만 단일 canonical receipt의 완전한 head-to-head로 과장하지 않는다.
- 디지털 최종 선택은 A2 primary, A3 semantic fallback이다.

## 5. 물리 비교 경계

모든 다섯 설계를 한 PPA 표에서 순위화하지 않는다.

1. **native core-only cohort**: Fovea core vs Cluster2 core.
2. **complete-endpoint cohort**: Fovea+A7/R1 vs A2+P6 vs A3+P6.

complete endpoint의 정규화 외부 역할은 ref/sample clocks, reset, 16-source pending/accept, retire lanes/addresses, drain/error다. scheduler debug 출력은 top I/O에서 숨기되 내부 실제 logic/state 비용은 포함한다. Fovea는 K1/3-wire, A2/A3는 K2/6-wire이므로 raw PPA만으로 동등 서비스 승자를 선언하지 않는다.

## 6. 실서버 물리 결과

상세 원문: `docs/k2_endpoint_physical_results_20260814.txt`

### Complete endpoint, clean 6.5 ns point

- nominal 153.846 MHz.
- source commit: `b5888526ae8edfab04b768ca5c7b00a920bcad19`
- final verifier commit: `bc61c470d75dee6adb236ca6761f32e77a250cb0`
- server result root: `/tmp/k2-pnr-b588852-6p5-final2`
- evidence archive SHA-256: `5112c2a447725532f628d5eb4dba9df0f7bd36e52040261a0582128fe3a63645`

| Candidate | Inst | Area raw | Setup WNS ns | Hold WNS ns | Routed um | Vias | I/O bits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fovea+A7/R1 | 374 | 1264.374 | +0.00955343 | +0.00382453 | 6273 | 2293 | 50 |
| A2+P6 | 992 | 2766.780 | +0.00004911 | +0.00553125 | 12070 | 6449 | 53 |
| A3+P6 | 742 | 2055.078 | +0.0142229 | +0.00657797 | 9493 | 4711 | 53 |

세 후보 모두 setup/hold/recovery/removal/gating/pulse/half-cycle timing clean, TNS 0, DRC 0, antenna 0, regular/PG connectivity 0, placement violation 0이다.

Area report에는 단위가 명시되지 않는다. 해당 Innovus/library 관례상 um²로 해석하지만 발표에는 `area raw` 또는 이 caveat를 붙인다.

한 common trace의 diagnostic power:

| Candidate | Total mW | Direct VCD coverage |
| --- | ---: | ---: |
| Fovea+A7/R1 | 0.06442312 | 12.5313% |
| A2+P6 | 0.17939317 | 6.35386% |
| A3+P6 | 0.13864122 | 8.27943% |

이 전력값은 low/unequal direct coverage와 propagated/default activity를 사용한 **provisional diagnostic**이다. signoff power, full50 평균, 정밀 power ranking이 아니다.

### Complete endpoint timing 관측

- 6.5 ns: 세 후보 모두 clean PASS.
- 대화 중 수행한 5.7 ns fresh P&R에서는 세 후보 모두 setup recovery가 닫히지 않아 FAIL로 관측됐다.
  - Fovea setup WNS `-0.0845961 ns`
  - A2 setup WNS `-0.100518 ns`
  - A3 setup WNS `-0.075951 ns`
- 그러나 이 5.7 ns 결과의 immutable local archive/receipt는 현재 checkout에서 확인되지 않았다. 따라서 새 세션은 6.5 ns를 clean qualified operating point로만 유지하고, 5.7 ns bytes를 회수·검증하기 전에는 정식 Fmax bracket으로 발표하지 않는다.

### Core-only same-flow reference

5.0 ns clean reference:

| Core | Area raw | Setup WNS ns | Hold WNS ns | Power |
| --- | ---: | ---: | ---: | --- |
| Fovea | 310.536 | +0.943599 | +0.00124423 | 0.01796521 mW, vectorless |
| Cluster2 | 191.520 | +3.01774 | +0.00452548 | 0.01269190 mW, vectorless |

같은 flow에서 4.0, 3.5, 2.2 ns도 둘 다 PASS했다. 1.8 ns는 사용자가 중단시켜 증거가 아니다. 그러므로 둘 다 454.5 MHz 이상의 passing point만 있고 first-fail bracket은 없다.

사용자가 별도로 전달한 강희 결과(예: Fovea 714–769 MHz, Cluster2 1053–1111 MHz)는 다른 workload/flow 가능성이 있는 외부 자료다. same-flow 표에 섞지 않는다.

## 7. 미완료/재개 금지 항목

아래는 “다음에 반드시 해야 할 일”이 아니다. 새 목표가 요구할 때만 재개한다.

- Post-route SDF GLS activity producer는 `integration/k2-physical-final`의 `ef23641`, `ebe0544`, `80b9d03`, `d73b611`에 구현돼 있다. 현재 checkout에 경로가 없으면 `git show integration/k2-physical-final:physical/k2_postroute_activity/run_postroute_activity.py`로 확인한다.
- endpoint SDF GLS의 common-TB 기능/path-delay annotation은 진전이 있었지만 strict SAIF unknown-state/duration/log gate까지 완전한 authoritative power receipt는 발행하지 못했다.
- full50/capacity22 전체 activity/power는 없다.
- exact Fmax, silicon signoff, CDC/RDC, mid-flight reset abort/flush는 미검증이다.
- 서버 `/tmp`와 로컬 `/tmp` 결과는 재부팅/정리로 사라질 수 있다. 존재를 가정하지 말고 먼저 확인한다.
- 과거 실패 P&R, stale runner, false-pass fixture, 21-pane 감독 체계를 그대로 되살리지 않는다.

## 8. 서버 접근 메모리

실제로 접근한 endpoint:

- account: `aiasic26911`
- IP: `210.126.11.79`
- remote shell: `/bin/csh`
- home: `/home/aiasic26911`
- environment: `~/control_digi.cshrc`

`snu.polaris.09`는 서버 내부 hostname으로 기록돼 있지만 로컬 DNS에서 해석되지 않았던 적이 있다. 새 세션은 IP를 기본으로 사용한다.

새 연결:

```bash
ssh aiasic26911@210.126.11.79
```

비밀번호는 사용자가 허용한 대화/입력에서만 사용하고 저장하지 않는다. 기존 ControlMaster socket은 재사용 가능할 때만 쓴다.

```bash
test -S /tmp/k2-pnr-ssh3.sock
ssh -F /dev/null -S /tmp/k2-pnr-ssh3.sock -o BatchMode=yes \
  aiasic26911@210.126.11.79 'hostname; pwd'
```

socket이 없거나 죽었으면 새 인증이 필요하다. 권한 창을 피하려고 보안을 우회하지 않는다.

원격 초기화(csh):

```csh
setenv TERM xterm
source ~/control_digi.cshrc
rehash
```

확인된 도구:

- Xcelium `23.09-s013`
- Genus `23.14-s090_1`
- Innovus `23.14-s088_1`
- Tempus/Voltus `23.14-s089_1`
- GPDK045, slow Liberty header는 0.9 V / 125 C (`PVT_0P9V_125C`)

주의:

- login shell이 csh라 bash용 loop/redirection을 직접 붙이면 깨질 수 있다. 복잡한 작업은 검토된 script를 전송하거나 명시적으로 bash를 사용한다.
- 서버 공용 repo의 과거 위치는 `~/AI-semi/integration`이다. live bytes와 commit/hash를 먼저 확인하고 “최신”이라고 가정하지 않는다.
- PDK/license 설정은 Git에 복사하지 않는다.

## 9. 표준 tmux 구조

현재 표준은 **supervisor 1개 + a2–a9 8개 worker**다. 21-pane 파일은 과거 레이아웃 기록일 뿐 기본값이 아니다.

생성:

```bash
cd /home/chickgoose/projects/a1
scripts/bootstrap_codex_team_tmux.sh
```

기본 session 이름은 `ai-semi`; 변경하려면 첫 인자로 준다.

```bash
scripts/bootstrap_codex_team_tmux.sh my-session
```

worker Codex까지 대기 상태로 실행하려면 다음을 사용한다.

```bash
scripts/bootstrap_codex_team_tmux.sh ai-semi --launch-workers
```

이 명령은 tmux를 만들기 전에 등록됐지만 재부팅으로 사라진 `/tmp` worktree를 자동 복구한다. worktree만 별도로 복구하려면 다음을 사용한다.

```bash
scripts/restore_registered_worktrees.sh
```

구성:

- window 0 `supervisor`: head Codex/통합/최종 판단.
- window 1 `agents`: a2–a9, tiled 8 panes.
- 기본 script는 안전하게 shell pane만 만들며 각 pane의 cwd를 `/home/chickgoose/projects/a2`~`a9`로 분리한다. `--launch-workers`를 명시하면 각 독립 worktree에서 interactive Codex를 시작하지만, 과거 task는 자동 재개하지 않는다.

점검:

```bash
tmux list-windows -t ai-semi
tmux list-panes -t ai-semi:agents -F '#{pane_index}|#{pane_title}|#{pane_current_command}'
tmux capture-pane -p -t ai-semi:agents.0 -S -80
```

attach:

```bash
tmux attach-session -t ai-semi
```

두 터미널에서 창을 독립적으로 보고 싶으면 grouped session을 먼저 만든다. 원 session에 `:window`를 붙여 직접 attach해 다른 client의 active window를 바꾸지 않는다.

```bash
tmux new-session -d -t ai-semi -s ai-semi-supervisor
tmux select-window -t ai-semi-supervisor:supervisor
tmux new-session -d -t ai-semi -s ai-semi-agents
tmux select-window -t ai-semi-agents:agents
```

작업 배분 원칙:

- a2–a9 모두에게 같은 “검증”을 복제하지 않는다.
- 목표 자체를 독립 산출물로 쪼갠다: architecture, RTL, common TB binding, receipt, physical boundary, server execution, evidence audit, adversarial integration처럼 겹치지 않게 한다.
- 구현자는 자기 worktree만 편집하고 다른 pane은 read-only review를 한다.
- supervisor만 통합/merge/최종 GO-HOLD를 결정한다.
- 유용한 병렬 일이 8개보다 적으면 억지 일을 만들지 않는다. 다만 독립 분해 가능한 실질 작업에서는 a2–a9를 기본으로 사용한다.

## 10. 과거에 반복된 실패를 피하는 규칙

- “서버에서 돌아감”과 “qualified PASS”를 구분한다.
- Genus area/power는 post-route PPA/Fmax가 아니다.
- fixed-netlist period 변경은 최종 Fmax 비교가 아니다. 최종 비교는 period별 fresh synthesis+P&R이 필요하다.
- output/TB wrapper가 storage/arbitration을 추가하면 candidate 비용/의미가 바뀐다.
- 동일 외부 역할과 load가 아닌 top들의 raw PPA를 순위화하지 않는다.
- ready/valid는 synchronous edge에서 판정한다. off-edge combinational ready를 accept로 세지 않는다.
- NBA 이후 값을 같은 edge의 synchronous consumer가 본 것처럼 세지 않는다.
- phase 종료 시 pending request를 강제로 0으로 지워 source withdrawal을 만들지 않는다.
- `capacity22`를 22개 추가 독립 표본처럼 합산하지 않는다.
- simulator/tool가 정상 종료해도 timing/DRC/connectivity/activity coverage가 실패하면 HOLD다.
- low/unequal direct VCD coverage의 propagated/default power를 signoff ranking으로 부르지 않는다.
- tmux pane에 명령이 보이거나 `node`가 떠 있는 것만으로 일하고 있다고 말하지 않는다.
- audit가 implementation을 계속 재설계해 서버 실행을 무기한 늦추지 않도록, 시작 전에 최소 성공 정의와 stop rule을 고정한다.

## 11. 새 세션 시작 프롬프트

복사용 파일은 `docs/NEW_SESSION_START_PROMPT.txt`다. 새 대화에 그 파일의 내용을 그대로 붙여 넣거나 아래를 사용한다.

```text
/home/chickgoose/projects/a1/AGENTS.md와
/home/chickgoose/projects/a1/docs/NEW_SESSION_HANDOFF_20260818.md를 먼저 끝까지 읽어.

이전 P&R/sweep/activity 작업을 자동으로 재개하지 말고, handoff의 검증된 사실과
GO/HOLD 경계만 로컬 메모리로 유지해. 기존 dirty/untracked 파일과 팀원 RTL/TB는
건드리지 마. 비밀번호나 license 정보도 저장하지 마.

tmux 기본 운영은 supervisor 1개 + a2~a9 여덟 worker다. substantial task이면
처음부터 목표 자체를 서로 겹치지 않는 8개 작업으로 분해하고, 편집은 별도
worktree로 격리해. 각 pane은 capture-pane으로 실제 Working 여부를 확인하고
supervisor만 통합과 최종 판단을 해. 21-pane 레이아웃은 과거 기록이지 기본값이 아니다.

먼저 현재 Git branch/HEAD/status/worktree, tmux session, SSH ControlMaster socket과
서버 접근 가능 여부를 읽기 전용으로 확인해. 그 다음 handoff에서 기억한 핵심을
짧게 요약하되, 과거 작업을 시작하지 말고 내가 이번 새 세션에서 제시하는 목표를
기준으로 계획을 세워.
```

그 뒤 같은 메시지 아래에 새 목표를 적는다.

예:

```text
이번 새 목표: [여기에 새 목표를 한 문장으로 작성]
```

## 12. 참고 문서 우선순위

1. `docs/NEW_SESSION_HANDOFF_20260818.md` — 현재 진입점.
2. `docs/NEW_SESSION_START_PROMPT.txt` — 새 대화에 붙여 넣을 시작문.
3. `AGENTS.md` — 1+8 운영과 안전 규칙.
4. `docs/K2_디지털개발_최종현황_20260813.txt` — 디지털 상세.
5. `docs/k2_endpoint_physical_results_20260814.txt` — clean endpoint physical 결과.
6. `docs/K2_최종코드_복구방법_20260813.txt` — 디지털 bundle 복구.
7. `docs/팀원_공용_AER_워크로드_TB_안내.txt` — common TB 의미.
8. `docs/server-audit-a1.md` — 서버/도구 기록.
9. `docs/tmux-workflow.md` — tmux 운용 상세.

`docs/K2_물리검증_실서버_결과_20260813.txt`와 `docs/tmux_all_agents_layout_20260814.txt`는 중간/과거 기록이다. 현재 최종 판정보다 우선하지 않는다.

## 13. 2026-08-25 종료 전 최신 진입점

이전 절의 A2/A3 내용은 역사적 작업 기록이다. 현재 1차 발표 진입점은 다음
public authority다.

- repository: `https://github.com/chickgoose/AI-semi.git`
- branch: `integration/cluster2-steal-buf-cav-bridge`
- shutdown-handoff commit:
  `41e2999b55235ad9ccd0a0b13bfdc7642ef5b20b`
- first-round evidence-package commit:
  `f5109974236d297b5b60b0f1c18aecc4c1d184e6`
- team status:
  `docs/REDRED_CLUSTER2_CAV_1ST_ROUND_STATUS_20260824.txt`
- presentation briefing:
  `docs/presentation/cluster2_cav_first_round_briefing.md`
- claim/evidence matrix:
  `docs/presentation/cluster2_cav_evidence_matrix_20260824.md`

현재 1차 중심 결과는 강희의 pinned `cluster2_steal_buf` AER이다. Causal-CAV와
512x256 world grid는 official UZH event를 이용한 보조 software
functional-extension feasibility다. Predictor, online feedback,
depth/translation/parallax, wire-complete CAV/world RTL과 그 PPA는 HOLD이며
자동 재개하지 않는다.

Public fresh clone에서 bridge suite 153개 중 150 PASS, environment-gated 3
SKIP였고, 공식 UZH source와 accepted LF cyclemask를 켠 8,503-event exact
golden replay도 PASS했다. 발표에서는 확장성 보장, wire-level CAV 호환,
CAV RTL/PPA 완료 또는 AER에 의한 CAV 정확도 개선을 주장하지 않는다.

Pinned 원본 AER의 Genus screening과 별도 polarity-extended top의 Innovus
관측치를 합치지 않는다. Native PPA release authority와 CAV/world RTL·PPA는
계속 HOLD다.

전원 종료 전 tmux `ai-semi:3` agents window는 a2~a9 여덟 pane의 4-column ×
2-row layout이고 모든 worker가 완료 후 prompt에서 idle이었다. 재부팅하면
`scripts/restore_registered_worktrees.sh`로 사라진 `/tmp` registered worktree를
복구한 뒤 `scripts/bootstrap_codex_team_tmux.sh ai-semi --launch-workers`로
tmux를 재생성한다. 두 script는 종료 전 `bash -n`을 통과했다.

## 14. 경진대회 OT 과제 원문 기준 (2026-09-08 재확인)

아래 범위를 새 설계 판단의 최상위 문제 정의로 유지한다.

### 1차

- Bio-mimic Neuron을 위한 AER 통신 방식 설계.
- 전통적인 AER 정보 전달 체계를 분석해 문제점을 도출하고, 개선 방법과
  개선된 AER 설계 방향을 제시한다.

### 2차

- `n x m` 시각 신경이 발생시키는 시각 정보를 `N x M` memory로 mapping하는
  반도체 회로를 설계한다.
- 시각 센서가 움직이면 센서 출력 정보를 `N x M` world memory로 mapping한다.
- `pixel coordinate -> world coordinate` 변환 기능을 구현한다.
- `Size(n x m) << Size(N x M)`이다.
- 센서는 **고정된 위치에서 방향만 바꾼다**.

해석 경계:

- 현재 2차의 필수 geometry는 rotation-only world-direction mapping이다.
- translation, depth, parallax, metric 3-D SLAM은 이 OT 범위의 필수 기능이
  아니며 별도 장기 확장으로만 둔다.
- 240x180 AER, rotation CAV, 더 큰 angular world memory는 이 범위와 직접
  부합한다. predictor, feedback, predictive remapping 및 인간 지각 모방은
  기본 기능을 대체하지 않고 성능·안정성·차별성을 높이는 조건부 후보다.
- 소프트웨어 기능 검증, end-to-end RTL, PPA/P&R 증거는 서로 구분하여
  주장한다.

## 15. 2026-09-09 world-AER 아이디어 재검토

최신 통합 판단: `docs/research/world_aer_rethink_20260909.md`.
사용자 요청에 따라 Astra 3개와 기존 tmux Sol high 8개로 새 구조/생체 지각/
비용/선행기술을 검토했다. 코드·새 모델·RTL·PPA 실행은 하지 않았다.

- PI-WTB/PEDV의 기존 잠정 1순위는 성능 우위로 유지하지 않는다.
- 우선 연구 후보: 경계 인증 lazy pixel 주소 cache, 선택적 연결-token AER.
- yaw 위상 AER는 tilt/roll residual이 유지되는 조건부 별도 후보다.
- 생체 지각 장기 방향: motion 조건을 고려한 gradient/특징 기억 및 revisit update AER.
- 과제의 arbitrary pan/tilt/roll을 yaw-only로 축소하거나 의미가 없는 event-count map을
  밝기/물체 지도로 주장하지 않는다.
- C0 boxes full Python 결과는 185,688,947 events, 180,971,996 packets,
  손실/잔류/OV4 사용 0을 기록했다. Always-ready reference 관측이며,
  원 receipt의 full-file 계수와 NOT_RUN claim 문자열 모순은 미해결이다.
- 새 후보 구현이나 C1/C2 재개는 이 아이디어 검토 완료로 자동 승인되지 않는다.
- tmux a2–a9는 이번 검토 보고서 작성 완료 후 idle임을 capture-pane으로 확인했다.

### 후속: world-coordinate 변환 자체와 기존 후보 비교

최신 비교: `docs/research/world_transform_candidates_20260909.md`.
Astra 3개와 tmux a2–a9가 geometry/perception/cost/prior-art를 분담했고,
보고서 완료 후 여덟 pane의 idle 상태를 다시 capture-pane으로 확인했다.
새 실험·모델·RTL 구현은 하지 않았다.

- 현실적인 좌표변환 후보는 world-cell 직접 판정. Octahedral뿐 아니라
  경위도·cubemap도 non-trig 구현을 비교해야 하며 winner 미선정.
- 생체 지각 연구 후보는 uncertainty·스캔 방향 정보·인과적인 재관측에 따른
  공간 해상도 적응. 임시/확정 contrast 지도는 별도 후보이며 초기부터 결합하지 않는다.
- contrast-link/밝기 panorama 자체는 EPBA 등 선행연구가 존재하므로 새 발명으로 주장하지 않는다.
- 새 지도 표현은 CAV pose 오차를 자동 보정하지 않는다. Predictor/feedback,
  주소 cache, 투영, 지도 추정은 서로 다른 개선 축이다.

## 16. 2026-09-09 worldmap 실제 구현·비교·판정 완료

최신 사용자 요청은 "이제 해야될것들 진행해. 실제 구현까지 하고 winner 판정까지 해서 가져와줘. 난 자러가볼게"였다. 앞의 아이디어 전용 제한은 이 worldmap 구현 범위에서 해제됐다. C1/C2·팀원 RTL·개인 면담 문서는 변경하지 않았다.

최종 보고서: `docs/research/worldmap_implementation_results_20260909.md`.
재실행 안내: `worldmap/README.md`. 모든 안내 경로는 저장소 상대 경로.

- 구현: ERP/oct/cube Python+RTL, supplied-pose rotation RTL, ON/OFF count memory RTL, fixed/adaptive/dual perception Python 모델, 독립 평가기/RTL oracle.
- ERP512×256이 사전 고정 표본 최대0.5° 조건에서 논리 저장 공간 winner. 131072 cells, max0.49718294°. 전 방향 formal/PPA winner가 아님.
- 최종 generic mapper cells: ERP33672 / oct2947 / cube2678. Cube가 mapper logic 최소지만 world memory는 더 큼. 종합45nm PPA winner는 HOLD.
- 큰 RTL profile: ERP1024×512 / oct1024² / cube6×512². 각160입력=158정상commit+2의도오류, 모든할당RAM주소검사PASS. Cube는padding으로 실제2097152cell/16MiB 할당.
- Perception held-out: fixed MSE0.00035785123837055866 유지. adaptive0.000399376461806951(+11.60%), dual0.0003856063800886506(+7.76%)로 승격기각. 결과후 threshold튜닝없음. 원본UZH panorama/RTL지각구현은아님.
- UZH supporting: shapes1018+boxes7731=8749events,0.1–0.2초. supplied GT bracketSLERP, causalCAV나fullC0transport아님.
- 최종 회귀72+8tests PASS/no skips; independentRTLmapper+rotation16949건, 별도memory11건PASS.
- 별도Git없는폴더에서 같은명시적도구로 source replay PASS. Geometry실행시간외수치/perception점수선택/큰RTLpipeline동일.
- eight tmux a2-a9를 각자 worktree로 분담했고 Astra3reviewer사용. 마지막capture에서8worker완료/idle확인. 완료작업을계속실행중이라고보고하지말것.

최신 결과 authority:
`results/worldmap/geometry-final-v2/geometry.json`, `rtl-screen-final-v3.json`,
`pipeline-large-final-v1/pipeline.json`, `perception-final-v3.json`,
`regression-final-v2.json`, `real-geometry-final-v1.json`, `protocol-final-v1.json`,
`fresh-source-replay.json` (모두 `results/worldmap/` 아래).
`rtl-screen-final-v1.json`은실제importFAIL보존본이지최종결과아님.
ERPsharedconstants중복authority와file-relativeimport를수정후재실행함.

코드/증거는 a1 worktree 로컬에 저장되어 있으며 이번작업의새파일은아직Gituntracked상태다. commit/push하지않았으므로 원격에올라갔다고말하지말것. 로컬archive/manifest는 `results/worldmap/worldmap-source-evidence-20260909.tar.gz`, `evidence-manifest.json`.

다음단계미완료: 실제C0→pixel-ray ROM/calibration→발생시각pose공급→worldmap결합, offeredload/backpressure에따른AER손실/throughput, SRAMmacro포함Genus/InnovusPPA/P&R, 원본sensor기반밝기panorama. 이번탈락perception을그대로RTL화하거나새임계값으로winner를만들지말것.
