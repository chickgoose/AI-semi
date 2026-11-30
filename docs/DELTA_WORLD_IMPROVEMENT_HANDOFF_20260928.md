# 2026-09-28 world 개선 캠페인 인계

최신 사용자 요청: “개선 진행, 핵심 문제 해결”. 기존 CAV/ERP 또는8월 목표로
돌아가지 않는다. 이 캠페인은 전체 world 정합을 모두 해결했다고 판정하지 않았다.

진입점: `results/delta-world-improve-20260928/`.
이전 불변 기준선은 `results/delta-world-full-20260927/snapshot/final/`.
이전 Windows 전체-input 묶음과 사용자 dirty/untracked 자료를 지우지 않았다.

## 완료된 기능 개선

- 두-entry world-payload FIFO: 긴 downstream-ready 피드백 경로 차단.
  9,106event/453epoch 기존 시험에서 payload/완료태그/최종 셀 동일.
- v2 disposition: invalid pose, nonresident, 범위 초과, stale, ordinal/span 불일치
  각각 명시적 terminal. BEGIN에서120bit 계수+descriptor snapshot,
  관측 watermark→pose-ready→실제 publish 순서. 한 개 outstanding으로 처리율 비용 존재.
- v3 warm-reset fence: cold_reset과 runtime reset_request 분리. 이미 제시한
  stalled read를 철회하지 않고, accepted read/response/write를 실제 writer 완료까지
  drain한 뒤 내부 reset. abort ordinal을 upstream이 받을 때까지 유지.
- unfenced reset의 old-response/new-event 오염 반례를 실제 writer로 재현한 뒤,
  전체 frontend에서 ID120/121 회귀 통과. count 보존만으로 데이터 정확도를 보장할
  수 없다는 반례 자체도 보존했다.
- root 통합: `candidate_v3`(FIFO), `candidate_v3_no_fifo` 둘 다 실제1,030표본,
  9개 adversarial 입력, 전체 frontend reset 반례 PASS. 모든 비타이밍 ordered
  출력/메모리 접근/terminal/최종 셀은 v2 기준과 정확히 같다.
  replay script와 testbench는 캠페인 폴더에서 재사용 가능하다.

## 정합 판정

`GEOMETRY_DECISION_KO.md`를 읽는다. Loop 균형,SO3, bounded symmetric affine,
고정 목적함수 반복 연장, 수치 해법 변경을 테스트했지만 전체 정합 winner는 없다.
Sep22 장거리 median8.8639→최저진단6.9683px이나 개발용17쌍 중통과0,
수치 미수렴도 남아 기존 corrected rigid를 진단 기준선으로 유지한다.
L-BFGS-B 진단은 안정성 gate 미달로 native deployable producer를 내지 않았다.
미정합 Sep221,718,785 / Sep15757,699 이벤트를 제거하거나 identity로 채우지 않았다.
두 기록의 연결률97.7183%/99.1265%는 정확도 통과율이 아니다.
실제 온라인 feature/match/TRAIN 소유권은 아직 검증되지 않았다. A7의 synthetic
prefix tests나 계수 게시 barrier를 전체 online causal 추정기로 부르지 않는다.

## 물리 검증 범위와 최종 판정

물리 수치는 `closure_global_target`2048×1024 FIFO 코어만의 결과다.
v2/v3 안전 wrapper, 외부 SRAM macro, pads,4096×2048 지도는 포함하지 않는다.
원래5ns,0.1ns uncertainty,0.25ns IO delay,0.010pF load를 유지했다.
상수 출력12개 무구동을 실제 DB에서 확인해 legal tie driver를 넣었다.
Genus120개 undriven hierarchical input은 실제 사용하지 않는 loader 입력으로
이름별 구조 분석했다. 물리 출력 무구동과 혼동하지 않는다.
캠페인 `FINAL_REPORT_KO.md`의 paired STA와 동결 physical 최종 보고를 우선한다.
같은-harness5ns: FIFO3cell ECO setup−3ps/hold0ps MET,원래control−238/−20ps.
5.1ns: FIFO+107/0ps MET,control+62/−20ps. 동일5ns 재측정이 원래값을 재현해
복원 차이만으로5.1ns 변화가 생겼다는 가설은 확인되지 않았다. 한 control arc의
0.470→0.269ns 변화 원인은 미확인이다. 단순100ps 덧셈 성과로 쓰지 않는다.
slow transition 위반FIFO40term/control80term이 남아 둘 다 전체 물리 승인은 보류한다.
5.1ns setup/hold 통과를 v3 wrapper나 전체 시스템 closure로 확대하지 않는다.

## 보존·재현·기여

`DECISIONS.md`, `INTEGRATION_CONTRACT.md`, `CANDIDATE_SCOPE.md`,
`final_replay_fifo/receipt.json`, `final_replay_no_fifo/receipt.json`에 근거가 있다.
`freeze_evidence.py`는 worker 자료를 새 snapshot 이름으로만 복사하고
원본→사본→원본재검사 SHA를 비교한다. 이전 결과는 삭제/덮어쓰기하지 않는다.
완료한 동결본은 `snapshot/final`:1,303파일373,618,842byte,
manifest UTC2026-09-28T03:07:14.468295+00:00이다. 물리 작업자는 모든 EDA 종료와
추가 쓰기 없음으로 seal했다. 남은 문제는 별도 다음 캠페인이지 숨은 실행 중 작업이 아니다.
Windows AI-semi 하위 `2026-09-28_world_개선_검증`에 보고서·README·증거압축본·
SHA256을 별도로 복사했다. 압축본102,508,122byte,전체 tar 읽기와 Windows checksum
검증 통과. 보존 영수증은 `results/delta-world-improve-20260928-delivery.json`.
압축을 풀면 캠페인 폴더 안에서 보고서의 상대 링크를 따라갈 수 있다.

사용자는 핵심 문제 해결과 자율 개선을 승인했다. 구체적인 가설·수치 기준·코드·
실행·임시 선택은 에이전트가 수행했다. 과거 사용자 직접 구현/선정으로 소급하지 않는다.
개인 면담·자소서 내용은 팀 기술 문서에 추가하지 않았다. Git push/제출/외부 전송 없음.

## 실제 남은 조건

정적 장거리 대응의 독립 기준과 카메라 보정/운동 조건, 실제 streaming feature
생성과 input arrival/부하, 안전 wrapper 포함 물리 검증, 외부 memory 연동이 필요하다.
실제 controller는 accepted read마다 response exactly-once 및 accepted write의
후속 read 가시성을 보장해야 한다. 임의 duplicate response/독립 controller reset은
지원하지 않는다. Warm reset은 외부 서비스가 멈추면 끝나지 않는 것이 정상 fail-safe다.
