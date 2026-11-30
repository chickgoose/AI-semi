# Sep15·Sep22 공통 world 구조 — 실제 구현·비교 결과

2026-09-30 KST / 사용자 요청에 따른 신규 개선 작업. 기존 기록을 새 성과로 소급하지 않음.

## 결론

**두 기록을 같은 절차로 처리하는 소프트웨어 보정 경로와 공통 RTL 구성요소를
구현했다. 그러나 두 기록 전체의 world 정합을 해결한 최종 구조는 아직 아니다.**

가장 유망한 후보는 `기존 affine 추정 → 영상 정합 보정 → 전역 graph 통합`이다.
기존 장거리 재관측 진단 통과가 Sep22에서 0/17→2/17, Sep15에서 13/15→14/15로
늘었다. 하지만 Sep15의 장거리 유효행 오차 중앙값·p90이 증가하고 사전 내부 검증을
통과하지 못했으므로 **기존 배포 기준선 유지, 후보 채택 보류**로 판정했다.
이것은 에이전트의 기술 판정이며 사용자가 최종 채택한 것으로 기록하지 않는다.

## 무엇을 해결하려 했나

두 입력은 공식 DELTA 오프라인 `.dvs` 기록이며 UZH shapes/boxes가 아니다.
Sep15 86,746,507개, Sep22 75,329,889개 이벤트, 센서960×720이다.
기존 산술/메모리 경로의 전체 RTL replay 통과와 실제 공간 정합 실패는 별개였다.
지금 실패는 동일 지점의 관측들이 하나의 지도에서 충분히 일치하지 않는 것이다.
반복 무늬의 오대응, 기준 좌표계와 연결되지 않는 구간, 모델 한계를 분리해 보았다.

같은 두 기록에서 공통 규칙을 사용하고, 실패한 구간/이벤트를 분모에서 지우거나
연결되지 않은 지도를 identity로 붙이지 않았다. 새 공식 정확도 기준은 없으므로
모든 숫자 게이트는 에이전트가 정한 **개발 목표**다.

## 만든 구조

[ARCHITECTURE.md](ARCHITECTURE.md)에 전체 구조와 구현 경계를 설명한다.

1. **전역 추정값을 이용한 영상 보정:** 실제 원본 이벤트 누적 영상을 비교하고
   양방향 일치·겹침·영상 목적함수·TRAIN 잔차 조건을 통과한 관계만 추가한다.
2. **전역 일관성 확인:** 영상 쌍별 보정을 그대로 쓰지 않고 기존 anchor 및
   feature 제약과 함께 하나의 global affine graph를 다시 푼다.
3. **선택 가능한 지역 잔차 경로:** 18삼각형의 공유 정점 잔차 모델과 Q14
   변환 lane을 구현했다. 정확도 검증 탈락으로 이 경로도 기본으로 채택하지 않는다.
4. **발생 시점/지도 세대 제어:** 오래된 이벤트에 새 계수를 잘못 적용하지 않도록
   occurrence tag, bounded pending, unknown/timeout 진단, drain 후 publication을 둔다.
   reset을 유지하면 drain이 막히던 오류와 stalled 출력 분류가 바뀌던 오류를 고쳤다.

추정 SW는 **오프라인**이다. 미래 데이터 없이 작동하는 온라인 predictor를
완성한 것이 아니다. 지역 잔차와 영상 보정은 각각 시험했으며 둘의 효과를 합산하지 않는다.

## 실제 후보 비교

단위는 native sensor pixel. 아래는 반복 검토한 기존 장거리 진단으로,
새 독립 정답/공식 평가/실제 물리 좌표 오차가 아니다.

| 후보 | Sep22 중앙값 | Sep15 중앙값 | 장거리 통과 Sep22 / Sep15 | 판단 |
|---|---:|---:|---:|---|
| 기존 global affine | 6.969662 | 2.484860 | 0/17 / 13/15 | 배포 기준선 보존 |
| cycle-track robust graph | 7.989311 | 2.579921 | 0/17 / 13/15 | 악화, 탈락 |
| staged IRLS | 9.715184 | 2.530284 | 0/17 / 12/15 | 악화, 탈락 |
| 제한된 지역 mesh | 6.904482 | 2.445090 | 0/17 / 13/15 | 장거리 중앙값 소폭 개선, 4px 이내 비율·일부 tail 악화 |
| affine-prior 영상 보정 + global 통합 | **6.071774** | **2.491941** | **2/17 / 14/15** | 가장 유망하지만 공통 채택 조건 탈락 |

별도 추가 cycle 대응점 후보는 Sep22에서 기준을 통과한 새 관계가 없었고,
Sep15 내부 검증 점수도3.4913208→3.4921302로 나빠져 채택하지 않았다.
전역 prior 없이 phase-correlation으로 초기화한 직접 영상 정합은 반복 패턴/회전 조건에서 안정적이지 않았다.
후속 affine-prior 실험으로 전환한 이유이며, 실패 결과를 지우지 않았다.

### 가장 유망한 후보의 대가

| 지표 | Sep22 기존 → 후보 | Sep15 기존 → 후보 |
|---|---:|---:|
| 장거리 진단 p90 | 31.668591 → 31.105012 px | 6.722926 → 6.860022 px |
| 장거리 예정 pair 수 | 17 → 17 | 15 → 15 |
| 장거리 유효 오차 행 / 전체 행 | 269/278 → 269/278 | 981/981 → 981/981 |
| 내부 검증 median | 2.021733818 → 2.021542590 px | 1.625662139 → 1.625674865 px |
| 내부 검증 p90 | 4.593473233 → 4.590032053 px | 4.005265504 → 4.005689450 px |
| 내부 검증 판정 | 통과 | 미통과 |

내부 검증 두 행의 비교 대상은 'feature-only control → image-augmented update'이며,
장거리 진단 행의 '고정 기준선 → full-TRAIN 후보'와 다르다.

Sep15의 내부 악화는 매우 작다. 이를 통계적으로 큰 악화라고 주장하지 않는다.
그러나 결과를 보기 전에 정한 '악화 없음' 조건을 바꾸지 않았고, 별도의 장거리
진단 p90 악화도 있어 두 기록 공통 최종안으로 승격시키지 않았다.
기존 장거리 통과 pair를 잃지는 않았으며 Sep22 2개, Sep15 1개가 추가 통과했다.
반면 비장거리 pair에서는 Sep22 2개, Sep15 1개가 탈락했다. 전체 pair 통과 수는
Sep22 582/1095→582/1095, Sep15 846/1096→847/1096이다. '장거리 개선'을
모든 구간의 일관된 개선으로 확대하지 않는다. Sep15 전체 행 중앙값은 오히려
1.640774866→1.639514141px로 소폭 감소하므로 오차 범위 구분이 중요하다.
coverage와 invalid 구간도 그대로다. Sep22의 나머지15/17 문제가 해결된 것은 아니다.

## 검증이 입증하는 것과 입증하지 않는 것

- global 통합: 모든6회 control/validation/full-TRAIN solver가 ftol 종료 성공을 보고했고
  이는 전역 최적해 증명은 아니다. 동일좌표계·anchor·
  valid 구간·계수 export 일치 검사 통과. 원래 기준선 및 초기 영상 gate가 TRAIN을
  이미 사용했으므로 update-validation은 완전히 독립된 unseen holdout이 아니다.
- mesh 독립 검증:27종 잘못된 schema/방향/접힘/연결 변조 거부, forward/inverse
  독립 계산 오차 약1e-13px. 알려진 합성 정답으로 계산을 검증한 것이지 실제 촬영 정답은 아니다.
- triangle selector: 10bit 입력1,048,576조합 전수검사(센서 내부691,200) 통과.
- regional lane: 실제 두 기록의1,031개 epoch 계수와 **합성 좌표119,596건**을
  Icarus RTL에서 검증. Q14 정수 oracle, 경계, invalid, 출력 backpressure 검사 통과.
  이것을 실제 raw event119,596개나 full162M replay로 부르면 안 된다.
- publication v3: held reset 및 illegal identity 변경의 focused RTL 검사 통과.
  fault 후 예전 generation 출력을 drain하더라도 새 지도에 쓰면 안 된다.
- controller–lane 연결 검증: 두 기록의 연속 epoch 각2개에 실제 fitted coefficient를
  적용한 합성 입력28건이16회 지도 쓰기+8회 lane 진단+4회 controller 진단으로
  정확히 종료했다(68cycle). 반복 좌표4회와 backpressure를 포함한다.
  별도 identity 변경/복원 및 world 범위 밖 입력 검사16cycle에서 잘못된 쓰기0회.
  상세/명령/해시는 `root_publication_v3/integration/REPORT.md`, `RESULT.json`.
  지도는 즉시 완료하는 TB scoreboard이며 실제 SRAM writer 완료/지속성 증거가 아니다.

기존 전체162,076,396-event replay와 물리010 결과는 **원래 경로**의 증거다.
새 lane/controller의 합성·P&R·타이밍·전력 결과로 재사용하지 않는다.
새 전체맵 full replay와 PPA는 이번에 실행하지 않았다.

## 비용과 혁신성

18영역 coefficient 이중 bank의 논리 payload는540 B로 기존 global30 B보다
크다. 영역 선택/mux 비용도 추가된다. 물리 비용이나 처리율 변화는 미측정이다.
후보가 실제로 필요한지 확인되기 전에 '지역화하면 더 좋다'며 배포하지 않았다.

기존 global affine 형식으로 export하는 영상-feedback 후보는 새로운 지역 lane이
필수는 아니다. 하지만 오프라인 ECC/graph 계산 비용과 지도 재생성 비용은 추가된다.
좌표 계수를 바꿔도 과거 기록이 자동 수정되지 않아 replay/rebuild가 필요하다.
기존 timestamp/polarity world payload35 MiB를 이중화하면70 MiB이며 이는
실제 RAM 합성치가 아니라 payload 계산이다.

새로운 아이디어의 중심은 '예측에 해당하는 prior → 관측 오차 보정 → 전체 일관성
확인 → 발생 시점과 지도 버전이 맞는 기록만 반영'을 SW/HW 계약으로 연결하는 것이다.
생체 지각은 동기이며, 알고리즘 재료 자체는 선행연구가 있다. **강한 학술적
혁신성이나 성능 우위가 확정되었다고 말할 단계는 아니다.**

## 다음 단계의 정확한 병목

더 큰 수식/더 많은 파라미터보다 잘못된 반복무늬 대응과 지원 없는 구간을
판별할 독립 관측이 필요하다. 유망 후보도 새 image edge는2개/3개뿐이었다.
독립적으로 식별 가능한 같은 물체 지점, camera calibration/실제운동 정보,
원본 event 누적 시간 구간의 영향을 확인해야 한다. 현 코드만으로 모델 한계와
관측 오대응을 완전히 분리했다고 할 수 없다. invalid 사건2,476,484개도 남는다.

추가 시간 구간 점검에서는 날짜별32개 bin의 native/half count 합계와2×2 pooling을
확인했다. 두 기록 모두 기본적으로 SDK frame4개를 묶으며 선택 구간의 SDK 시각
범위는 대체로2.327ms였다. 'Sep22만 더 긴 시간 동안 누적되어 실패했다'는 설명은
이 표본에서 지지되지 않는다. frame 내부 timestamp가 같다는 것은 SDK 표현이지
순간 촬영이라는 뜻이 아니다. 기존 canonical 이벤트의 ordinal slice로 frame별
영상을 추출하면 누적 중 움직임 가설을 더 확인할 수 있으나 아직 그 비교는 안 했다.

## 근거 위치

아래 aN 경로는 프로젝트 worktree들 기준이다. 원본은 보존하고 root snapshot에
선별 복사한다. snapshot은 원본 DELTA/cache/toolchain을 포함하는 배포판은 아니다.

- a4 `results/world-unified-20260929/round2/global_seeded/REPORT.md`, `RESULT.json`,
  `FREEZE.json`, `PREPARATION_AFFINE.json`: 최종 비교·고정 기준·seed 수정 이력.
- a7 `results/world-unified-20260929/round2/seeded_affine/constraints.json`, `RESULT.json`:
  공통 영상 gate, 원본 seed SHA, 탈락 pair 포함 모든32개 처분.
- a3 `results/world-unified-20260929/round2/correspondence_global_v1/SELECTION_FREEZE.json`:
  추가 대응점 후보 탈락. round1 각 `REPORT.md`에 초기 후보 결과.
- a6 `results/world-unified-20260929/round2/independent_review/strict_mesh_checks.json`:
  독립 경계/변조 검사. 기존 baseline parity는 round1 결과.
- root `rtl/selector_test_v3/receipt.json`, `rtl/lane_test_v1/receipt.json`.
- root `root_publication_v3/REPORT.md`, `RESULT.json`: 제어 오류 수정/단독 검증.
- root `root_publication_v3/integration/REPORT.md`, `RESULT.json`: 최소 연결 경로 검증.
- a8 `results/world-unified-20260929/round2`: 시간 구간/원본 영상 추가 점검.
- a9 `results/world-unified-20260929/LITERATURE.md`: 실제 열람한1차 문헌과 혁신 주장 한계.

사용자는 해결해야 할 문제, 두 기록 공통 호환, 혁신 탐색과 구현 권한을 제시했다.
알고리즘/게이트 설계, RTL 작성, 실행, 탈락 판정은 에이전트가 수행했다.
사용자의 최종 채택 판단은 아직 없다.
