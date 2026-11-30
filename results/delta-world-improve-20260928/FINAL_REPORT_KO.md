# 2026-09-28 world 경로 개선 결과

## 1. 결론부터

이번 대상은 최신960×720 센서/SDK 기록의 전역 정합 계수 생성 → affine 좌표 변환
RTL → banked world time-surface 기록 경로다. 예전4×4 AER나 UZH CAV 비교를 다시
최신 기준으로 삼은 작업이 아니다. 물리 코어는2048×1024 지도 설정이며, 셀의 논리
payload는 valid1+timestamp32+polarity-seen2=35bit다. 외부 지도 저장량8.75MiB는
논리량이고, 이 용량의 SRAM을 실제 칩에 배치했다는 뜻은 아니다.
여기서 world 출력은2D 지도 주소다. 현재 이미지 평면의 rigid/affine 근사는 보정된
구면 회전 투영이나 깊이가 있는3D 위치 복원과 같지 않다.

이번 작업에서 가장 확실한 개선은 **이벤트 처리·메모리 응답·reset의 연결을 바로잡은 RTL 안전성 개선**이다. 단순히 이벤트 개수가 맞는 것을 넘어, 과거 메모리 응답이 새 이벤트에 잘못 붙는 오류를 재현하고 수정했다. invalid pose와 잘못된 span도 조용히 건너뛰지 않고 명시적인 처리 결과를 반환하도록 했다.

반면 **전체 world 정합은 아직 완료가 아니다.** 여러 정합 모델과 해법에서 오차 대용 지표는 일부 줄었지만, Sep22 장거리 비교 17쌍의 개발 통과 조건은 여전히 0쌍이다. 낮아진 평균만으로 새 정합 모델을 최종안으로 승격하지 않았다.

기능 후보는 `candidate_v3`(FIFO 포함), `candidate_v3_no_fifo`(FIFO 제외)로 분리 보존했다. 두 후보 모두 같은 실제 입력 표본과 경계·reset 회귀를 통과했다. 이는 자동으로 모든 실제 입력·외부 메모리·물리 타이밍을 통과했다는 뜻이 아니다.

물리 결과의 최종 판정은 아래 5절에 기록했다. 물리 검증한 코어와 이번 안전 wrapper를 포함한 기능 검증 top은 서로 다르다.

## 2. 확인한 문제와 실제로 바꾼 동작

### A. 개수 보존으로 잡히지 않는 reset 오염

기존 경로의 실제 writer를 사용한 반례에서, ID120의 read가 남은 채 내부 reset 후 ID121을 받아들이면 과거 셀 timestamp999 응답이 새 이벤트의 응답으로 해석됐다. 새 이벤트를 잘못 stale 처리해도 accepted/terminal 개수는 맞을 수 있었다.

[수정 전 반례 기록](snapshot/final/root_integration/REPORT.md)은 의도적으로 실패
증거를 남긴 자료다. [수정 후 구조·경계 시험](snapshot/final/root_reset_fence/REPORT.md)과
혼동하지 않는다.

변경한 구조는 `RUN → DRAIN → RESET_CORE → WAIT_RELEASE` 순서로 동작한다.

- 시작 시 외부 메모리까지 정지된 `cold_reset`과 실행 중 `reset_request`를 구분한다.
- 실행 중 reset은 새 이벤트·설정·관측·pose-ready와 새로운 read 제시를 막는다.
- 이미 ready=0인 상태로 제시한 read는 valid/address를 유지한다. 제시한 요청을 철회하지 않는다.
- 이미 수락한 read의 응답, 필요한 write, 실제 writer 완료까지 기다린 뒤 내부를 reset한다.
- 완료 전달 전에 중단한 이벤트의 ordinal은 별도의 abort handshake가 끝날 때까지 보존한다.
- reset 요청 해제와 abort 전달이 모두 끝나야 재개한다.

실제 전체 frontend 반례 회귀에서 ID120을 명시적으로 abort하고, 다른 셀로 가는 ID121은 자신의 응답을 받아 timestamp200을 기록했다. 결과는 `accepted=2, terminal121=1, abort120=1, reads=2, writes=1`이다. 단순 개수뿐 아니라 새 주소2563과 기록 내용도 확인했다.

비용은 제어 상태84bit와 외부 read 제시 1cycle 추가다. 외부 메모리가 영원히 응답하지 않으면 reset도 종료되지 않는다. 가짜 ACK나 타임아웃 폐기로 성공 처리하지 않는다. abort는 **메모리 기록의 rollback이 아니며**, 이미 기록된 후 완료 전달만 중단된 이벤트도 있을 수 있다.

### B. invalid pose·잘못된 span의 묵시적 누락

설정 BEGIN에서 descriptor와120bit 계수를 함께 snapshot하고, 관측 watermark → 일치하는 pose-ready → 실제 계수 publication 이후에만 해당 span을 사용하도록 했다. 오래된 슬롯이 아직 resident라는 이유만으로 다른 span의 이벤트를 처리하지 않는다.

완료 결과는 정상 갱신/동일 timestamp, invalid pose, 비상주 pose, 범위 밖 좌표, stale, span 불일치를 구별한다. 주어진 1,030개 실제 표본에서 invalid266개, 갱신553개, 범위 밖211개가 모두 명시적인 terminal로 설명된다. invalid 이벤트를 world에 올바르게 등록했다는 뜻은 아니다.

이 wrapper는 **한 번에 한 이벤트를 처리하는 정확성 우선 구현**이다. 게이트와 snapshot의 구조적 상태는772bit이며 기존72bit보다 크다. 이것을 합성 면적 또는 처리량 이득으로 해석하지 않는다. 입력 ordinal·watermark의 진실성, 동일 span의 revision과 전체 generation 관리는 여전히 상위 계약에 의존한다.

### C. 길게 이어진 ready 경로

world 출력 downstream-ready에서 설정/계수 응답까지 이어지는 피드백 경로가 물리 타이밍에 불리했다. 이를 끊기 위해103bit payload용2-entry FIFO를 삽입했다. 입력 ready가 downstream-ready가 아닌 등록된 점유 상태에 의존하게 된다.

비용은210bit 상태와 추가 대기시간이다. 기존9,106event/453epoch 시험에서 payload·순서·완료태그·최종 메모리는 같았지만 중앙 처리 지연은18→26cycle, 최대31→51cycle로 증가했다. 타이밍 경로 개선과 이벤트 latency 개선은 다른 지표다.

## 3. 통합 기능 검증

| 시험 | 확인한 우려 | 실제 결과 | 결론의 범위 |
|---|---|---|---|
| Sep22 전515epoch에서 추출한 실제1,030표본 | invalid 누락, publication 순서, 좌표·기록 불일치 | FIFO/비FIFO 모두1,030수락=1,030terminal;764world출력,553read/write,552최종셀 | 동일 시험의 모든 순서 있는 비타이밍 출력·접근·셀 내용 일치 |
| 9개 adversarial 입력 | 오래된 슬롯/잘못된 ordinal-span 사용 | 양쪽 모두9terminal,5span reject,4world/read/write | 시험한 span 경계와 역압 동작 통과 |
| 전체 frontend reset 반례 | 이전 응답이 새 이벤트에 붙는 오류 | 양쪽 모두 ID120 abort,ID121 정상 기록 | 실제 frontend/FIFO 또는 bypass/writer의 해당 반례 수정 |
| reset component 경계 | stalled read 철회, write 완료 전 reset, abort 유실 | 10수락=1terminal+9abort;9read/8write;4bank 순차 시험 | exactly-once 메모리 계약하의 reset 단계 검증 |
| 독립 통합 리뷰 | 잘못된 소스 또는 비교기 사용 | 15RTL hash 및 실제/경계 ordered trace 재검사 | 독립 재검토이며 새로운 전체-record 실행은 아님 |

최종 root 재실행 결과는 [FIFO receipt](final_replay_fifo/receipt.json), [비FIFO receipt](final_replay_no_fifo/receipt.json)에 있다. 각 실행에 실제 testbench, runner 사본·hash, 명령, 출력 trace가 보존되어 있다.
기존 Sep22의75,329,889event와 Sep15의86,746,507event 전체 SW 분석은 재사용했다.
이 전체 이벤트 수를 이번 v3 RTL로 모두 실행했다는 뜻은 아니다.

현재 직렬 wrapper에서는 여러 이벤트가 동시에 들어오지 않으므로2-entry FIFO의
모든 점유 상태를 이1,030표본 시험만으로 검증했다고 할 수 없다. FIFO 자체의
full/pop 등 상태 시험과9,106event 다중 흐름 시험은 별도 증거다. 처리율 확대 시에는
동시 completion을 하나로 OR하는 현 방식을 그대로 쓰지 말고 event identity별
수집·중재 구조를 추가 검증해야 한다.

같은1,030표본에서 v3 FIFO의 평균 terminal latency는7.7903cycle, 비FIFO는7.4922cycle였다. 최대는 각각17/18cycle다. 이 값은 특정 입력·메모리 stall 위상·직렬 wrapper 조건이며 실시간 최대 처리량을 뜻하지 않는다. FIFO를 넣었다고 모든 지연이 감소했다고 주장하지 않는다.

메모리 계약은 bank별 수락 read당 정확히 한 응답, 응답/기록의 ready-valid 안정성, write 수락 이후 read 가시성이다. 임의의 뒤늦은 중복 응답이 새 요청과 겹치거나 외부 controller가 독립 reset되는 상황까지 해결한 것은 아니다. 실제 SRAM macro/controller 통합은 별도다.

## 4. 정합 개선 시도와 채택하지 않은 이유

비교 기준은 같은 원래 TRAIN/evaluation 멤버십, native960×720 센서 공간의 대칭 전후방 오차, 고정 root, 미해결 표본을 포함한 분모다. 이 기준은 에이전트가 정한 개발 기준이지 공식 대회 기준이 아니다. 두 입력 기록은 이미 여러 번 검토했으므로 새 미관측 holdout이라고 부르지 않는다.

장거리 쌍 통과 조건은 대응 표본12개 이상, 중앙값4px 이하,4px 이내 표본50% 이상,
보정 전 중앙값의80% 이하를 함께 요구한다. `0/17`의17에는 표본 부족으로 판정에
충분하지 않은 쌍도 포함한다. 측정된 대응점 오차와 전체 실세계 정답 오차를 혼동하지 않는다.

| 방법 | Sep22 장거리 중앙값(px) | 장거리 통과 | 선택 판단 |
|---|---:|---:|---|
| 기존 corrected rigid | 8.8639 | 0/17 | 진단 기준선 유지 |
| 장거리 loop 가중치 보정 | 8.8877 | 0/17 | 가중치만으로 해결되지 않음 |
| SO3/shared-focal | 8.7401 | 0/17 | 미수렴·다른 기록 악화·보정 모호성 |
| symmetric affine80eval | 7.2669 | 0/17 | 잔차 감소하지만 미수렴 |
| 같은 목적함수400eval | 7.1214 | 0/17 | 반복 연장도 안정성 확보 못함 |
| 같은 목적함수 L-BFGS-B1000iter | 6.9683 | 0/17 | 약21.39% 잔차 감소, 여전히 미수렴·통과 실패 |

affine 비교에서는 world 좌표계를 축소하는 것만으로 점수가 좋아지는 허점을 피하려고 상대 센서 좌표 오차를 사용했다. 미분·역변환·양의 determinant·root 고정은 독립 검사했다. 그런데 더 유연한 모델과 별도 수치 해법으로도 장거리 조건을 만족하지 못했다. 반복 무늬의 오대응, 깊이 차이, 물체 움직임 등은 가능한 설명이지 확정된 물리 원인이 아니다.

독립 영상 에지 비교에서도 일부 개선은 보였으나, 반복 무늬에서는 잘못된 정합의 점수가 더 좋아지는 반례가 있었다. 영상이 그럴듯해 보이는 것만으로 정답이라고 판단하지 않았다.

주변2bin 연결과 최대8bin 누적 영상의 두 제한된 빈 구간 복구 시도는 채택 가능한 복구0개였다. 기존 전체-record의 미연결 이벤트 Sep221,718,785개와 Sep15757,699개를 identity로 채우거나 분모에서 숨기지 않았다.

Sep22 연결률97.7183%, Sep15 연결률99.1265%는 **좌표를 계산할 수 있는 연결 범위**이지 정확도 합격률이 아니다. 서로 다른 기준 좌표를 사용한 두 기록을 하나의 물리 지도에 정합한 것도 아니다. 현재 자세/정합 추정기는 offline SW이고, RTL은 공급된 계수로 좌표 변환과 지도 기록을 수행한다.

세부 대조와 두 기록의 모든 수치는 [정합 판정](GEOMETRY_DECISION_KO.md)에 있다.

## 5. 합성·배치배선: 범위를 분리한 최종 판정

### 검증 대상과 고정 조건

`closure_global_target`,2048×1024 **코어만** Genus23.14/Innovus23.14에서 시험했다.
기본5ns clock,0.1ns uncertainty,0.25ns IO delay,0.010pF output load를 유지했다.
배치배선은 기존과 같은0.1ns input transition을 사용했다. v2/v3 안전 wrapper,
외부 SRAM macro, pad,4096×2048 지도 전체는 이 결과에 포함되지 않는다.
slow/fast library view와 기존 RC 설정 범위의 결과이며 전체 칩 signoff가 아니다.

### 합성과 실제 구현 session 결과

| 지표 | 기존 코어 | FIFO 코어 | 해석 |
|---|---:|---:|---|
| 합성 setup slack | +94ps | +290ps | 같은5ns 목표에서+196ps |
| 합성 library cell area | 22,052.912 | 23,875.157 | +8.263%, 메모리 제외 |
| 합성 sequential cells | 1,596 | 1,806 | FIFO 상태210bit와 일치 |
| vectorless 합성 power | 1.02680mW | 1.14628mW | 실제 workload 전력 측정 아님 |

합성 조건은 같은 저노력 설정/clock gating 미사용이지만 기존8thread·신규2thread
차이는 있다. 합성 slack을 배선 후 slack으로 쓰지 않는다.

아래는 각 구현 session에서 바로 생성한 역사적 결과다.5.1ns 재측정 변화가 단순
100ps보다 커서 복원·재추출 영향을 의심했지만, 같은-harness5.0ns 확인에서 원래
위반값이 재현됐다. 클럭별 결과는 다음의 같은-harness 실측을 함께 제시한다.

| 구현 session,5ns | setup / 위반 수 | hold / 위반 수 | 표준셀 면적(µm²) |
|---|---:|---:|---:|
| 이전 원래 코어 | −94ps /26 | −17ps /32 | 28,147.626 |
| FIFO 첫 P&R | −3ps /1 | −8ps /27 | 30,217.410 |
| FIFO legal tie+1회 postroute opt | +7ps /0 | −1ps /3 | 32,159.286 |
| 같은 보강을 원래 코어에 적용한 control | −238ps /2 | −20ps /4 | 30,178.422 |
| FIFO의3개 sink 한정 hold ECO 추가 | −3ps /1 | 반올림0ps MET /0 | 32,168.520 |

동일 보강 control도 실패했다고 비FIFO가 원리적으로 불가능하다는 뜻은 아니다.
초기 배치/CTS 이력도 다르다. 마지막FIFO는3개 delay cell이라는 추가 작업을 했으므로
같은 보강 control과 완전히 같은 최적화 횟수라고 부르지 않는다. control 대비 면적은
약6.59% 크다. 기본 activity의 해당 두 구현 power는2.64101/2.85919mW였으며,
전력 절감이나 실측 에너지 개선을 주장할 수 없다.

hold ECO의3개 지정 sink 이외 fanout 연결은 유지했다. 정확히3개DLY1X1 추가와
3개기존 pin 연결 변경을 구조적으로 확인했고, 면적은9.234µm² 늘었다.
배치 이동 때문에 다른 setup 경로가 나빠져 전역 STA를 다시 검사했다. 구조 비교는
formal equivalence나 gate-level simulation을 대신하지 않는다.

### 물리 상수 출력과 전기적 제한

DB 확인으로12개 상수 출력에 실제 신호 driver가 없는 상태를 찾았다. 합법적인
TIEHI/TIELO를 삽입해12개 각각의 올바른 단일 driver를 확인했고 floating top port는
4→0이 됐다. 최종 배선 DRC0·antenna0·connectivity 검사 통과를 확인했다.

그러나 **배선 DRC0과 전기적 DRV 통과는 다르다.** FIFO에서 slow max-transition
40term 위반, 최악−328ps가 남았다. control은80term,최악−650ps였다. 예를 들어
FIFO 일부 net의 허용 transition0.280ns에 실제0.608ns가 나왔다. slack 숫자만
통과해도 이런 상태는 완전한 물리 검증 완료가 아니다.
명시적인 fast/MAX transition·capacitance·fanout 검사는 두 후보의5.0/5.1ns 모두
위반0이다. slow max-capacitance/fanout도0이지만, slow transition 실패를 대신하지 않는다.

### 같은-harness 고정설계 STA

| 고정 배치배선, 동일 STA 절차 | 5.0ns setup / hold | 5.1ns setup / hold | 판단 |
|---|---:|---:|---|
| FIFO+3cell ECO | −3ps /0ps MET | +107ps /0ps MET | 5.1ns에서 setup/hold 검사 통과, DRV 잔존 |
| 비FIFO matched control | −238ps /−20ps | +62ps /−20ps | 5.1ns에서도 hold 실패, DRV 잔존 |

5.1ns FIFO setup·hold는 각각2,288/2,288검사가 MET다. control setup은2,076/2,076,
hold는4위반이 남았다.0ps는 표시 반올림이며 충분한 hold 여유를 확보했다는 뜻이 아니다.
같은 절차의5.0ns 결과는 원래 위반값을 재현했다. control의 한 gate arc가
0.470→0.269ns로 변한 것을 확인했지만, 정확한 원인은 입증하지 못했다.
단순히 clock100ps를 slack에 더한 추정도 아니고, 복원 차이만의 효과라고 확정한
결과도 아니다. 관측된 paired STA 수치와 미확인 원인을 함께 보존한다.

별도5.1ns는 에이전트가 제안한 개발 동작점이며 공식 요구나 사용자가 정한 기준이
아니다.200→196.078MHz 변경 비용은1.96%이며 전체 event 처리율 측정값이 아니다.
RTL·셀·배치·배선은 바꾸지 않고 clock period와50% duty만 변경했다.
이 결과로5ns 통과, 전체 시스템 통과, v3 안전 wrapper 물리 통과를 주장하지 않는다.

late/early IO는 각각851검사 MET,12상수 출력은 untested로 구분했다. Pulse 검사는
FIFO3,612/3,612,control3,192/3,192 MET다. clock gate는 없지만 별도 gating-check
분모는 보고되지 않았다. 배선/전기적 제한과 이 범위를 모두 포함한 최종 판정은
**두 후보 모두 전체 물리 승인 보류**다. FIFO가 timing 연구 후보로 유망하다는
근거는 얻었지만, 직렬 v3에서는 latency 비용도 있으므로 무조건 최종안으로 고르지 않았다.

권위 있는 최종 물리 기록은 [FINAL_PHYSICAL_REPORT](snapshot/final/root_physical/FINAL_PHYSICAL_REPORT.md)와
[FINAL_PHYSICAL_RECEIPT](snapshot/final/root_physical/FINAL_PHYSICAL_RECEIPT.json)다.
중간 보고서의 당시 pending/미실행 문구보다 이 최종 기록을 우선한다.

## 6. 남은 핵심 문제와 다음 작업의 조건

1. **장거리 정합의 독립 정답/정적 대응:** 카메라 내부 보정·왜곡·실제 회전 조건, 식별 가능한 정적 기준이 필요하다. 현재 자료만 반복 최적화해 숫자를 더 낮추는 것은 완전 정합의 증거가 아니다.
2. **실제 온라인 추정:** prefix 입력만 쓴 현 추정기의 연결률은3.26%/7.40%다. 전체 graph 기반 특징/TRAIN 소유권은 미래 영향을 받을 수 있다. 계수 게시 barrier나 synthetic trace는 온라인 특징 생성까지 검증하지 않는다.
3. **안전 wrapper까지 포함한 물리 구현:** 아래 코어 물리 수치는 v3 wrapper, 외부 SRAM, pad를 포함하지 않는다. 실제 입력 arrival과 메모리 응답을 반영한 처리율·버퍼 수요도 아직 필요하다.
4. **하드웨어 연동 계약:** 실제 controller의 exactly-once 응답, write 가시성, reset 정책을 맞춰야 한다. 증거 없는 cold reset이나 timeout ACK로 우회하면 안 된다.

따라서 이번에는 새 정합 모델의 배포를 보류하고, 오류가 재현되고 수정된 안전 경로를 별도 후보로 보존했다. 해결되지 않은 문제를 완료로 바꾸지 않았다.

## 7. 소스·재현·역할

- [기능 FIFO 후보](candidate_v3/SOURCES.f), [기능 비FIFO 후보](candidate_v3_no_fifo/SOURCES.f): 원본을 덮어쓰지 않은15개RTL 묶음과 source manifest.
- [재실행 도구](replay_reset_safe.py): 후보 hash 검사 후 실제/경계/reset 시험. `IVL_ROOT`로 Icarus 설치 위치 지정 가능. `--run`에는 존재하지 않는 새 결과 이름을 준다.
- [결정 기록](DECISIONS.md), [인터페이스 계약](INTEGRATION_CONTRACT.md), [범위](CANDIDATE_SCOPE.md).
- `snapshot/final/`: 완료한8개tmux 작업자와 root/독립 리뷰/물리 작업자의 코드·보고·실패 반례·실행 결과. `MANIFEST.json`과 `SHA256SUMS`로 동결한다. 이전 대용량 baseline은 복제하지 않는다.

동결 결과는1,303파일,373,618,842byte이며 원본 사전hash→사본hash→원본 재검사가
일치했다. 이 캠페인의 실험은 종료했고, 실행 중인 원격 EDA 작업은 없다.

새 RTL 회귀는 포함된 소스·testbench·expected trace로 실행한다. 전체 SW 정합 실험의
재실행에는 기존 `delta-world-full-20260927/snapshot/final` 캐시·입력도 필요하다.
이미 전달한 이전 전체-input 묶음을 삭제하거나 이번 개선 묶음으로 대체하지 않는다.

예시 재실행(저장소 root에서):

```sh
IVL_ROOT=/path/to/iverilog-prefix python3 results/delta-world-improve-20260928/replay_reset_safe.py --variant fifo --run replay_user_fifo
IVL_ROOT=/path/to/iverilog-prefix python3 results/delta-world-improve-20260928/replay_reset_safe.py --variant no_fifo --run replay_user_no_fifo
```

사용자는 전체 world 경로의 핵심 문제 해결과 자율 개선을 요청·승인했다. 이번 구체적인 수치 기준, 가설, RTL 구현, 시험 실행, 물리 보강과 후보 보류 판단은 에이전트가 수행했다. 사용자 직접 작성·과거 채택으로 소급하지 않는다. 최종 사용자의 채택 여부는 아직 별개다. Git push, 대회 제출, 개인 면담 자료의 팀 문서 반영은 하지 않았다.

## 짧은 사례 요약

이벤트 보존식이 맞아도 reset 전후 메모리 응답이 섞여 새 이벤트를 잘못 처리할 수 있다는 반례를 찾았다. 기존 경로를 보존한 채 read 제시·수락·응답·write 완료를 추적하는 drain/reset 구조와 명시적 abort를 구현했다. 전체 frontend 반례 및 실제1,030표본·경계 입력을 FIFO/비FIFO 두 구조로 재검증해 내용과 순서의 동일성을 확인했다. 그 대신 추가 상태와 read 제시1cycle, 외부 메모리 정지를 기다리는 비용을 받아들였다. 전체 world 정합과 전체 시스템 물리 완료는 이 기능 개선과 구분해 보류했다.
