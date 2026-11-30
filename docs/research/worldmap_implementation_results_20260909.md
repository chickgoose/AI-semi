# World-coordinate 구현 및 후보 판정 — 2026-09-09

## 결론

이번 요청에 따라 아이디어 단계에서 실제 구현·공통 비교·독립 검증까지 진행했다.

- **좌표 표현의 저장 공간 winner: ERP 직접 주소 판정.** 미리 정한 표본 최대 오차 0.5°를 만족하는 최소 논리 cell 수 기준이다.
- **지각 추정 winner: 고정 해상도 baseline 유지.** 적응 해상도와 임시/확정 이중 지도는 실제 구현했지만 이번 held-out 평가에서 더 나빴다. 채택하지 않는다.
- **연산 회로 비용은 cube가 가장 작았다.** ERP가 모든 비용에서 우월하다는 뜻이 아니다. 전체 PPA winner는 아직 선언하지 않는다.
- ERP·octahedral·cubemap 세 방식 모두 회전→주소 변환→실제 count memory 기록의 RTL 시뮬레이션을 통과했다.

따라서 후속 통합의 기준 경로는 **supplied occurrence pose + ERP 직접 판정 + 고정형 지도**로 두되, cube/oct RTL도 비용 대안으로 보존한다. 큰 지도 동작 확인에는 ERP 1024×512를 사용했다. 이 크기는 아래 최소 저장 공간 winner인 512×256과 구분한다.

## 1. 실제로 무엇을 구현했나

| 구성 | 구현 상태 | 내용 |
|---|---|---|
| 회전 연산 | RTL | signed24 ray × Q16 signed18 회전 행렬. 9개 곱셈, widened sum, overflow/zero 검출 |
| ERP mapper | Python + RTL | atan2/asin 실행 대신 유한 Q30 경계 비교로 경위도 cell 직접 판정 |
| Octahedral mapper | Python + RTL | 방향을 팔면체 평면에 접고 반복 몫 계산으로 cell 판정 |
| Cubemap mapper | Python + RTL | 지배 축으로 6개 면 중 하나 선택, 면 내부 좌표의 반복 몫 계산 |
| Map storage | RTL | ON/OFF 각각 uint32 count, 직렬 초기화, read-modify-write, backpressure, 포화 오류 |
| Fixed perception | Python | 같은 관측으로 국소 contrast gradient를 인과적으로 추정하는 고정 해상도 baseline |
| Adaptive perception | Python | 방향별 관측 정보와 이후 재방문 오차를 확인한 뒤 해상도 세분화 |
| Dual perception | Python | stable/transient 상태, 변화 검출, 임시 readout과 재관측 후 승격 |

RTL 데이터 흐름:

```text
보정된 sensor ray + 해당 이벤트 발생 시각의 supplied pose
  → 고정소수점 회전
  → ERP / oct / cube world-cell 주소
  → ON/OFF world count memory
```

입력 경계는 이미 보정된 ray와 supplied pose다. **C0 AER 실제 wire, 240×180 pixel→ray ROM, pose 공급기까지 하나의 top으로 연결한 완제품은 아니다.** Count memory는 이벤트 활동 지도이며 밝기 복원 지도·물체 점유 지도가 아니다. Python perception은 count RTL 뒤에 이미 연결되어 있는 것이 아니라 별도 비교 계층이다.

## 2. 좌표 표현 비교 결과

기준은 주최측 수치가 아니라 이 실험 전에 고정한 engineering gate다. 공통 합성 ray 36,350개, dev/held-out 두 seed, uniform sphere·축·seam/fold/pole·pan/tilt/roll·반전 등을 사용했다. 각 방식의 사전 지정 크기 세 개를 모두 비교했다. 유한 표본의 최대 오차이며 전 방향의 수학적 최대 오차 증명은 아니다.

| 방식 | 각 family에서 최소 통과 크기 | 논리 cell 수 | 표본 최대 오차 | ON/OFF 논리 payload | mapper generic cells |
|---|---|---:|---:|---:|---:|
| ERP | 512×256 | 131,072 | 0.49718° | 1 MiB | 33,672 |
| Oct | 512×512 | 262,144 | 0.45413° | 2 MiB | 2,947 |
| Cube | 6×256×256 | 393,216 | 0.31651° | 3 MiB | 2,678 |

RMS 오차는 각각 0.27610°, 0.17275°, 0.15392°다. Oct 256²와 cube 6×128²는 0.5° 기준에 미달했다. 두 seed를 각각 확인해도 ERP의 최소 저장 공간 판정은 같았다.

**해석:** ERP는 표본 품질을 만족하면서 memory가 가장 작지만 mapper 논리는 훨씬 크다. Cube는 mapper가 작고 여기서는 반복 계산도 짧지만 논리 memory가 ERP의 3배다. Oct는 중간 절충이다. SRAM bit와 generic cell을 임의 가중합해 종합 winner를 만들지 않았다.

Mapper만의 no-output-stall 시험에서 관측한 latency/입력 간격은 다음과 같다. zero/axis 특수 입력 때문에 최소값이 짧다. 1 event/cycle 처리 회로가 아니다.

| 방식 | 관측 latency (cycle) | 관측 initiation interval (cycle) |
|---|---:|---:|
| ERP | 2–18 | 2–18 |
| Oct | 1–10 | 2–11 |
| Cube | 1–9 | 2–10 |

Generic cell은 Yosys 0.52의 기술 비종속 합성 결과다. **45nm 면적 단위, 전력, Fmax가 아니며 공통 회전기와 world memory를 포함하지 않는다.** ERP 경계 상수의 구현도 이 synthesis 설정의 논리 회로 비용으로 들어간다.

## 3. 원본 sensor보다 큰 memory RTL 확인

Sensor 240×180은 43,200 pixels다. 최소 표본 통과 ERP 512×256은 약 3.03배에 불과하므로 이를 곧바로 과제의 `n×m << N×M` 충분조건이라고 부르지 않았다. 별도 큰 지도 profile을 실제 RTL로 실행했다.

| 방식 | 논리 world 크기 | 논리 cell 수 | 실제 RTL 할당 cell 수 | ON/OFF 할당 payload |
|---|---|---:|---:|---:|
| ERP | 1024×512 | 524,288 | 524,288 | 4 MiB |
| Oct | 1024×1024 | 1,048,576 | 1,048,576 | 8 MiB |
| Cube | 6×512×512 | 1,572,864 | 2,097,152 | 16 MiB |

Cube memory는 현재 2의 거듭제곱 depth이므로 6개 면에 8개 면 분량을 할당한다. 위 표에서 이 padding 비용을 숨기지 않았다. 작은 비교 크기에서도 cube의 논리 3 MiB와 현재 단순 RAM 할당 4 MiB는 다르다.

각 후보 160개 입력 → 정상 commit 158개 + 의도적으로 넣은 zero/overflow 오류 2개. 세 후보 총 480개 입력이 계수와 일치했다. 모든 할당 memory 주소를 expected ON/OFF count와 대조했다. 독립 memory 시험은 동일 주소 재기록, 초기화, count 포화, invalid 주소, output stall도 확인했다.

이는 **큰 배열의 RTL 기능 시뮬레이션**이다. 실제 SRAM macro 연결·물리 배치가 아니다. 진단용 probe는 별도 실제 동기 read port이므로 단일 포트 SRAM 구현 비용으로 속여 계산할 수 없다.

## 4. 생체 지각 후보 판정

세 모델에 같은 이상적 contrast-link 관측을 넣고, 현재 관측으로 갱신하기 **전**의 예측 오차를 측정했다. 관측 정지·한 방향 운동·다방향 LOW/MID/HIGH·반전·pose bias·영구 변화·일시 방해물의 10개 family를 동일 가중으로 평가했다. Held-out 점수에 사용한 관측은 모델마다 동일한 2,160개다.

| 후보 | Held-out 평균 MSE | Fixed 대비 | 판정 |
|---|---:|---:|---|
| Fixed | 0.000357851238 | 기준 | 유지 |
| Adaptive | 0.000399376462 | 오차 +11.60% | 승격 기각 |
| Dual | 0.000385606380 | 오차 +7.76% | 승격 기각 |

미리 고정한 승격 조건은 평균 오차 5% 이상 감소와 모든 family 악화 2% 이내였다. 두 새 후보 모두 통과하지 못했다. Adaptive는 실제로 세분화했고 dual도 변화에 반응했으므로 단순 미구현 후보의 실패가 아니다. 현재 측정치에 맞춰 threshold를 다시 조정하지 않았다.

인과성·현재 target 누설·truth key 유입·scoring mask를 별도 검사했다. 세 모델의 validation PASS는 **평가가 성립했다는 뜻**이지 모두 성능 향상이라는 뜻이 아니다.

이 시험은 국소 gradient/prediction 모델의 합성 관측 시험이다. UZH 원본 threshold event에서 밝기 panorama를 완성한 증거도, 생물학적 뇌 회로를 재현한 증거도 아니다. Dual의 최초 detection/readout/promotion 숫자는 서로 다른 cell의 milestone일 수 있어 하나의 변화 사건에 대한 일렬 지연으로 해석하지 않는다.

## 5. 실제 UZH와 검증 범위

- `shapes_rotation`의 0.1–0.2초 1,018개, `boxes_rotation`의 같은 구간 7,731개: 합계 8,749개 이벤트를 별도 supporting geometry assay로 평가했다.
- Calibration, occurrence timestamp, pose interpolation, ray 변환과 선택 구간 해시를 기록했다. 입력 payload 변조 검증도 수행했다.
- 이 실행에서 수 GB 원본 event 파일 전체를 재해시한 것은 아니다. pinned 전체 파일 정보와 선택 원본 행·calibration·pose의 검증을 구분했다.
- GT bracket SLERP는 offline supplied-pose 평가다. causal predictor 성능 증거가 아니다. UZH의 잔여 병진을 없앤 실제 고정 광학 중심 실험이라고 주장하지 않는다.
- C0 boxes 전체 trace 테스트의 기존 결과와 이번 100ms worldmap supporting 시험을 혼합하지 않는다. 이번 작업에서 C1/C2 또는 강희 RTL을 수정하지 않았다.

## 6. 최종 증거와 재현

모두 저장소 기준 상대 경로다. 실행 방법은 `worldmap/README.md`에 있다.

- 최종 좌표 비교: `results/worldmap/geometry-final-v2/geometry.json`
- 최종 mapper simulation/generic synthesis: `results/worldmap/rtl-screen-final-v3.json`
- 큰 memory pipeline: `results/worldmap/pipeline-large-final-v1/pipeline.json`
- 지각 판정: `results/worldmap/perception-final-v3.json`
- UZH supporting 시험: `results/worldmap/real-geometry-final-v1.json`
- 독립 회귀: `results/worldmap/regression-final-v2.json`
- ABI/stall/reset: `results/worldmap/protocol-final-v1.json`
- 별도 폴더 재실행: `results/worldmap/fresh-source-replay.json`
- 입력·source·결과 파일 seal: `results/worldmap/evidence-manifest.json`

회귀 suite에는 Python/native 단위 테스트, 별도 numeric oracle, full signed24 극값, RTL stall/reset, 독립 회전 oracle, memory 포화 검사가 포함된다. 초기 ERP 축/finite 경계·곱셈 width·oct 행 방향·큰 float 정규화의 오류는 재현 사례를 확인하고 수정했다. 통합 도중의 file-relative import 실패도 새 regression을 추가해 수정했다. 과거 FAIL receipt는 삭제하지 않고 보존했으며 `final`이라고 이름 붙은 파일 모두가 최신 PASS는 아니다. **위 목록이 최종 authority다.**

최종 단위 테스트는 72개 + 별도 RTL audit 8개 모두 PASS, skip 0이다. 별도 독립 RTL oracle의 mapper/rotation 시험은 16,949건이며 memory protocol은 추가 11건을 통과했다. 소스 snapshot을 Git 없는 다른 폴더에 풀고 같은 도구 환경에서 재실행하여 geometry 수치(실행시간 제외), perception 점수·선택, 큰 memory RTL 결과가 일치했다. 다른 PC에 도구 설치까지 자동 검증했다는 뜻은 아니다.

## 7. 아직 하지 않은 것

1. C0 AER 출력→pixel/ray calibration→발생 시각 pose 공급→worldmap의 전체 경로 결합.
2. 실제 offered load에서 후단 backpressure가 AER 손실률에 미치는 영향과 최종 처리율 검증.
3. SRAM macro를 포함하는 45nm Genus/Innovus, setup/hold, 전력, DRC 검증.
4. 원본 센서 모델 기반 밝기 panorama 품질과 perception RTL. 이번 탈락 후보를 그대로 RTL화하지 않는다.

이번 결론은 새 표현이면 무조건 기존 CAV보다 낫다는 것이 아니다. CAV의 pose 추정/예측, world 좌표 양자화, 지도 추정, AER scheduling은 서로 다른 개선 축이다. 확인된 결과를 기준으로 다음 통합 범위를 정하면 된다.
