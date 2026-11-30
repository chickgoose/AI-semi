# 재부팅용 체크포인트 — 2026-09-29

사용자가 컴퓨터 재부팅을 위해 명시적으로 일시 중지 요청했다. 새 시험 금지.
다음 세션에서 사용자가 재개하면 이 파일과 `FINAL_REPORT_KO.md`부터 읽는다.

## 완료되어 디스크에 있는 결과

- 최종 extended-affine 두 원본 기록 총162,076,396개 actualRTL 완료.
  모든 최종셀/epoch별 카운터 독립SW일치. `full_rtl_affine/FINAL_RECEIPT.json`.
- 넓은지도4096x2048, 범위밖0, invalid2,476,484. 기하정합 far0/17,13/15로 미완료.
- 최종5ns P&R003 setup+30ps hold+13ps,16937셀43017.102um²,
  vectorless3.01690156mW. `physical/FINAL_RECEIPT.json`.
- `physical_report_review.md` 중요 정정: 최종coupledRC/SI-aware는 ON이다.
  봉인된 원보고서의 OFF 설명은 초기단계header 오독이다. 원본은 변경하지 않았다.
- a2–a9 tmux 작업자 결과는 각 worktree results/world-finish-20260928에 저장.
  완료 상태이며 새 작업을 시키지 않았다. tmux 프로세스는 PC 재부팅으로 사라질
  수 있지만 코드·로그·문서는 일반 파일로 저장돼 있다.

## 정확한 중단 위치

`root_gate/final_003`: 최종003 소스/SDC/netlist/SDF hash 고정 및 서버 staging 완료.
서버 stage `/home/aiasic26911/gate_sim_final003.0GxUWrrJ`.
현재시도 `/home/aiasic26911/gate_sim_final003.0GxUWrrJ/attempt_rtl.wWqgrayr`.
새5nsfixture RTL 시험은 2026-09-28T15:31:17Z에 xrun exit1로 종료.
gate owner가 7개 로그/receipt를 `root_gate/final_003/returned_rtl`에 수집했고
PAUSED 상태를 저장했다. 원인은 boundary_5ns.sv의 동적 SDF 주석 호출에 대한
elaboration 오류 CFOOMR/NOTPAR/CUSIKT/CUSCER다. stimulus 실행 전이므로 DUT
실패는 아니다. installed cdsvhdl.lib DLCPTH 경고도 재개 시 확인한다.
자세한 명령/오류는 root_gate/final_003/REBOOT_CHECKPOINT.md를 따른다.
mapped003/routed003/SDF는 실행하지 않았으며 신규EDA 작업도 없다.

재개 후 순서:

1. final_003/STATUS.md 및 재부팅/실패 기록과 실제 xrun log를 읽는다.
   정적/command-file 방식의 합법적인 SDF 호출을 새 fixture 버전으로 보완한다.
   기존 실패 흔적 보존. 전체 이벤트 RTL 결과를 다시 돌릴 이유는 없다.
2. 실제 Xcelium help상 `-neg_tchk` 옵션이 없다. `-noneg_tchk`는 음수 검사
   비활성화 옵션이다. 이전 패키지 가정을 수정하되 timing check를 끄지 않는다.
3. 같은 5ns 조건 RTL → mapped003 zero → routed003 zero → SDF min/max로
   검증한다. 기존mapped002의10nszero-delayPASS를 대신 사용하지 않는다.
4. independent physical review 최종 파일 확인; 숫자와 한계 보고서 반영.
5. 모든 소유자가 멈춘 뒤 freeze_evidence.py로 **새** snapshot을 만들고
   verify_snapshot.py로 재확인한다. 지금은 final snapshot/Windows 배포 미완료다.

## 보존과 권한

현재 branch integration/a7-k4-physical-candidate,
HEAD2042d731a029c9877489e1eb219cfe3ce1e281d7. 사용자 dirty/untracked 변경 유지.
새commit/push/제출/삭제/전원조작은 하지 않았다. 개인지원서 내용 팀자료에 넣지 않음.
이번 중단 전 source 및 각 완료 run의 자체hash receipt는 저장돼 있다.
다음 세션에서 이미 끝난1.62억event replay나P&R을 무조건 다시 돌리지 않는다.
작업모델·역할·재현범위는 COORDINATION.md/REPRODUCE.md를 따른다.
