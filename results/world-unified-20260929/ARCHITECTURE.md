# 공통 world 구조: prior-guided correction + checked publication

작성: 2026-09-30 KST. 사용자 요구는 Sep15/Sep22 공통 호환과 혁신적 개선이다.
아래 알고리즘·수치 게이트·RTL은 에이전트의 제안/구현이며 사용자가 직접
설계하거나 최종 채택한 것으로 소급하지 않는다. **전체 정합 완성 구조라는
뜻이 아니라, 실제 구현한 후보 및 안전한 채택 경계를 설명하는 문서다.**

## 1. 공통 데이터 흐름과 구현 경계

```text
저장된 DELTA 이벤트 / occurrence ordinal / SDK timestamp
  ├─ SW: 원본 영상·특징 → 기존 global-affine 추정값
  │                      → 추정값으로 초기화한 영상 정합(ECC)
  │                      → 양방향·겹침·TRAIN 일치 조건 검사
  │                      → 원래 공통 좌표계에서 graph 재최적화
  │                      → 공통 검증: 후보 채택 또는 기준선 유지
  │
  └─ coefficient export + valid + occurrence pose/map generation
       → RTL publication controller → regional selector / Q14 affine lane
       → 지도 writer (실제 완료 응답 필요)
       └→ unknown / stale / timeout / protocol-fault 진단 경로
```

SW 경로는 실제 코드와 두 기록의 실험 결과가 있다. 현재는 **오프라인**이며
미래 관측 없는 실시간 자세 추정기가 아니다. 두 날짜를 구분하는 전용
파라미터가 아니라 동일한 프로토콜을 사용하고 입력·계수만 달라진다.
계수 생성에 전체 TRAIN 기록을 쓰므로 작은 FIFO로 실시간화됐다고 할 수 없다.

RTL selector·lane·publication controller는 구현/단독 검증됐다. 전체 35 MiB
외부 SRAM과 새로운 SW 추정기를 모두 붙인 완제품은 아니다. 통합 harness의
범위와 결과는 `root_publication_v3/integration`에서 별도로 확인한다.

## 2. 해결하려는 실패를 분리

1. **기하 오류:** 같은 실제 지점이 다른 지도 좌표에 기록됨. 영상 정합과
   global graph가 다룬다. 버퍼나 주소 연산 정확성만으로 해결되지 않는다.
2. **지원 없는 구간:** 기준 좌표계와 연결되지 않는 구간을 identity로 메우면
   거짓 정합이다. valid=false와 원본 분모를 보존한다.
3. **잘못된 세대에 기록:** 늦게 전달된 이벤트에 새 pose/map을 붙이는 오류.
   발생 당시 tag, 큐 drain, writer 완료, generation 조건으로 방지한다.
4. **이미 쓴 지도의 수정:** coefficient만 교체해도 과거 셀은 이동하지 않는다.
   재생성/replay 또는 새 지도 generation이 필요하다. 이 전체 rebuild는 미구현이다.

## 3. 실제로 시험한 두 가지 보정

### A. 영상 피드백의 전역 통합

기존 affine은 검색 초기값이다. 영상 정합 결과와 역방향 정합이 일치하고,
같은 겹침 영역에서 영상 유사도가 개선되며, 해당 pair의 기존 TRAIN 전방 잔차 중앙값을 악화시키지
않는 제약만 추가한다. 영상 쌍 안에서 좋아졌다는 이유만으로 지도에 쓰지
않고 기존 anchor·원래 TRAIN 최적화 제약과 함께 다시 푼다.

한 영상 관계에서 만든 여러 grid 점의 가중치 합을 고정하여 같은 증거를
여러 독립 관측처럼 부풀리지 않는다. 현재 2개(Sep22), 3개(Sep15) 영상 관계가
지역 조건을 통과했으나, 전역 통합의 공통 검증은 통과하지 못했다.
이것은 새로운 수학 알고리즘 자체의 독창성 증명이 아니다.

### B. 전역 affine + 제한된 지역 잔차

960×720을 3×3 사각형/18 삼각형으로 나누고 공통 경계 정점을 공유하는
piecewise-affine 잔차를 붙였다. 전역 정합을 지역 패치 18개로 대체하는 것이
아니라 동일한 세계 좌표계의 작은 잔차만 허용한다. 접힘·외곽 불연속·역변환
다중해를 검사한다. Q14 양자화 후 경계 오차는 0이 아니므로 따로 측정했다.

하드웨어는 비교/뺄셈/시프트로 삼각형을 선택하고 18개 coefficient 중 하나를
기존 affine 산술부에 전달한다. 논리 coefficient 이중 bank는 540 B
(18×120 bit×2)로 global 30 B보다 크다. 실제 SRAM/면적/전력이 아니다.
지역 잔차의 약한 중앙값 개선에도 장거리 통과 pair 수는 늘지 않았고 일부 지표가
악화되어 기본 경로로 채택하지 않는다. 전체 pair 통과 수는 각각4개 늘었으므로
모든 구간에 개선이 전혀 없었다는 뜻은 아니다.

## 4. publication 계약

- accepted = known handoff + diagnostic handoff + controller pending.
  known handoff는 SRAM write 완료가 아니므로 writer-inflight도 추적해야 한다.
- 발생 시점 pose/version과 map generation을 보존한다. 전달 시점 tag 재부착 금지.
- reset 요청은 새 입력을 막되 기존 입력의 배출을 막으면 안 된다.
- active identity는 pending 동안 고정한다. 위반시 fault를 고정하고 신규 입력을
  막는다. 예전 generation의 forensic drain 출력은 새로운 지도에 쓰지 않는다.
- timeout은 '미해결 head의 판단 대기 사이클'이다. 출력이 무한정 막히면 전체
  event lifetime도 유한하다는 주장은 성립하지 않는다.
- reset 시 upstream 과거 backlog와 downstream write가 모두 비었음을 확인한다.
  source까지 purge할 수 없다면 별도 reset-incarnation 식별자가 필요하다.
- live map 교체는 coefficient 교체와 별개다. timestamp/polarity 셀만으로
  과거 모든 event 위치를 역복원할 수 없다. 이중 지도는 payload35→70MiB 비용이다.

## 5. 혁신성의 현실적 위치

생체 지각의 '예상 → 관측과 비교 → 일관성 있는 기억만 반영'은 설계 동기다.
생물학적 신경 회로를 재현했다는 검증은 없다. motion prediction, ECC,
deformation mesh, graph optimization, versioned publication 자체는 알려진 방법이다.
잠재적인 기여는 **정합 품질과 발생 시점/지도 세대를 연결하는 전체 시스템의
구체적인 제어·검증 방식**이다. 현재 기하 정확도 이득과 HW 비용 우위가 입증되지
않았으므로 '강한 혁신성과 전체 정합 문제 해결을 달성했다'고 선언하지 않는다.

## 6. 다음 결정에 필요한 증거

같은 자료로 임계값만 조절하는 대신, 실패한 장거리 영상 쌍의 물리적으로 같은
랜드마크를 독립적으로 식별해야 한다. 원본 event 시간 구간의 누적 길이와 반복
무늬 모호성을 확인한 뒤 관측 생성 개선 여부를 정한다. 여러 깊이와 회전축 offset
때문에 한 평면 모델이 부족하다는 가설은 가능하지만, 현 잔차만으로 확정하지 않는다.
독립 관측/기하 검증을 통과하기 전에는 full raw replay와 신규 PPA를 반복하지 않는다.
