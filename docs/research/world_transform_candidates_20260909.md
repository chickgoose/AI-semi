# World-coordinate 새 구조와 기존 후보 비교

2026-09-09. 설계·문헌 검토만 수행. 새 모델/RTL/데이터 실험/PPA 실행 없음.
‘새 후보’는 이번 논의에서 새로 제안했다는 의미이며 학술적 최초성을 뜻하지 않는다.
이전 AER/cache 중심 검토: [world_aer_rethink_20260909.md](world_aer_rethink_20260909.md).

## 1. 결론

- 구현 현실성 우선: **world-cell 직접 판정기**. 경위도·cubemap·octahedral을 동등하게 최적화하여 비교할 가치가 있다. Octahedral을 winner로 확정하지 않는다.
- 생체 지각/지도 품질 연구 우선: **관측 근거에 따른 공간 해상도 적응**. 단순 보정보다 지도에 무엇을 얼마나 확실하게 기록하는지까지 다룬다. 추정기와 메모리 비용이 커서 아직 구현 우선순위로 승격하지 않는다.
- 재관측 잔상 문제: **임시/확정 지도 분리**를 독립 후보로 남긴다. 앞의 적응형 지도에 처음부터 모두 넣지 않는다.
- 자세 예측 오차가 지배적이면 기존 **CAV 개선·predictor/feedback**이 더 직접적인 대응이다. 새로운 투영이나 불확실성 표현만으로 평균 자세 오차를 제거할 수 없다.
- 반복 계산이 병목이면 기존 **경계 인증 lazy pixel cache**가 더 작은 변경일 수 있다. cache와 좌표변환기는 대체 관계가 아니다.

## 2. 모든 후보의 공통 물리와 출력 경계

고정된 카메라 중심에서 임의 pan/tilt/roll만 허용한다.

`pixel -> calibrated ray -> R(t_occurrence) * ray -> world representation -> N×M memory`

깊이·병진·metric 3-D 복원은 필수 범위가 아니다. 새 표현도 이 회전 관계를 바꾸지 않는다.
CAV는 자세를 시간에 따라 추정/예측하는 방법이고, 경위도/cubemap/octahedral은 world 방향을 주소로 표현하는 방법이다.
사건 발생 시각과 그때의 자세를 사용해야 하며, AER retire 시각을 무조건 대신 쓰지 않는다.
이벤트 count/time surface는 밝기나 물체 점유 지도가 아니다. 밝기/gradient 추정은 추가 모델과 상태가 필요하다.
적응형/분포형 지도는 보조 표현이며, 필수 event-to-world mapping 증거를 묵시적으로 대체하지 않는다.

## 3. 비교표: 무엇을 개선하는가

| 후보 | 주 개선 대상 | 더 나을 수 있는 조건 | 주요 한계/현재 판단 |
|---|---|---|---|
| 기존 CAV + 경위도 지도 | 자세 예측 + 기본 좌표 mapping | 기능을 명료하게 입증하고 기존 검증을 활용 | 기준선 유지. 가속/반전의 예측 오차와 지도 격자 오차를 분리 |
| 기존 predictor/feedback | 늦거나 불안정한 자세 추정 | 독립적인 새 관측과 안정적인 estimator가 있음 | 좌표 양자화·SRAM 비용 자체를 해결하지 않음 |
| 기존 PI-WTB/PEDV | 변환 재사용/전송 집적 | pose 구간 내 충분한 재사용·집적 | fill/metadata/변환 재계산 비용. 공간 정확도 개선책 아님 |
| 기존 경계 인증 pixel cache | 같은 주소의 재계산 생략 | pose 변화 후에도 cell 유지, source 재접근 많음 | 큰 움직임·미세 격자·낮은 재사용에서 hit 감소 가능 |
| 새 world-cell 직접 판정 | 주소 생성 연산 | 동일 각오차에서 comparator/ROM 경로가 기존 산술보다 유리 | 가장 현실적인 좌표변환 연구 후보. 실측 우위 없음 |
| 새 불확실성 분포 mapping | 경계 불안정/불확실성 표현 | pose/calibration 오차가 cell 크기와 비슷하고 후단이 분포를 활용 | 다중 write와 blur. 더 정확한 평균 방향을 자동 생성하지 않음 |
| 새 관측 근거 기반 해상도 적응 | 실제로 복원 가능한 공간 구조 | 다방향 스캔·재관측으로 정보가 추가됨 | 추정기·정보행렬·공간 상태 비용. 연구 전용 우선 후보 |
| 새 임시/확정 지도 | 불일치 재관측에 의한 잔상/잘못된 누적 | 동일 world 영역을 다시 관측하는 workload | 확정 지연·오래된 정보 고착 위험, 추가 상태 |
| 새 gain-field population 변환 | 분포형 좌표 표현 | 후단이 여러 방향의 confidence를 직접 사용 | 단일 주소로 즉시 압축하면 보통 과한 연산/가중치 저장 |
| 새 구면 삼각형 계층 | 방향별 다해상도 containment | 구면 이웃·uncertainty 영역 탐색까지 필요한 consumer | plane ROM·다단 dot product 비용이 큼. 단일 주소용은 후순위 |

## 4. 구현 현실성 후보: 각도 대신 world 주소 직접 판정

기본 접근은 `world ray -> 연속 각도/투영좌표 -> 정수 주소`이다.
제안은 최종 메모리에 필요한 경계 판정만 수행해 주소 비트를 직접 만든다.
이는 새로운 물리 공식이 아니라 불필요한 중간 정밀도를 줄이는 회로 설계 가설이다.

Octahedral 예시: 회전한 ray가 `(X,Y,Z)`, `s=|X|+|Y|+|Z|>0`일 때:

```text
Z >= 0: nu=X, nv=Y
Z < 0 : nu=sgn0(X)*(s-|Y|), nv=sgn0(Y)*(s-|X|)
i=min(N-1, floor(N*(nu+s)/(2*s)))
j=min(M-1, floor(M*(nv+s)/(2*s)))
```

`sgn0(0)=+1` 등 축·fold·outer edge의 소유 규칙을 고정한다.
N,M이 2의 거듭제곱이면 공유 분모 `D=2*s`에 대해 두 residual의 shift/compare/subtract로 필요한 주소 비트만 생성할 수 있다.
이것은 division에 해당하는 digit recurrence이며 ‘나눗셈 비용 0’이 아니다.
고정소수점 ray에 대한 정수 quantizer의 정확성과 실제 방향의 오차는 별도다.
회전 행렬 연산, overflow 방지, pipeline/queue, 메모리 RMW 비용도 남는다.

중요한 대조군:

- Cubemap 역시 dominant-axis 선택과 두 비율만 필요하며 같은 quotient engine을 쓸 수 있다.
- 경위도 지도도 azimuth 경계 평면과 elevation 임계값 비교로 runtime 삼각함수를 피할 수 있다. 대신 제곱·곱셈·상수 ROM·경계 정밀도 비용이 발생한다.
- 따라서 ‘atan2를 없앴다’만으로 승리를 주장하지 않는다.
- Octahedral은 하나의 사각 atlas로 구면을 표현하지만 equal-area가 아니며 fold/perimeter의 이웃 연결이 필요하다.
- HTM 구면 계층은 알려진 대안이나, depth 8의 한 구체적 18-bit separator 저장 설계만 해도 대칭 공유 후 약 432 KiB geometry ROM이 필요하다. 이는 구현 측정이 아닌 설계 산술 예다.

Octahedral 및 방향 encoding 비교는 [Cigolle et al., JCGT 2014](https://jcgt.org/published/0003/02/01/)를, 구면 계층은 [HTM 원 보고서](https://arxiv.org/abs/cs/0701164)를 참고한다. 이 표현 자체를 발명했다고 주장하지 않는다.

## 5. 지각 연구 후보: 관측할 수 있는 만큼만 세밀한 지도

직관: 자세가 불확실하거나 한 방향으로만 스캔했다면 세밀한 구조를 확정하지 않는다. 다른 방향의 스캔과 재관측이 실제 근거를 추가할 때 더 미세한 공간 구조를 추정한다.
단순 event count가 아니라 world contrast/gradient와 그 불확실성·지원 해상도를 보유하는 별도 표현이다.

출발 관측 모델은 동일 source의 연속된 유효 이벤트에 대해 대략:

`p*C ≈ L(world_ray_now) - L(world_ray_previous)`

이는 정적인 world 밝기, contrast threshold 모델, 누락되지 않은 source 이력 등의 가정이 필요하다.
기존 event panorama/photometric 연구에서 이미 다룬 모델이다. [EPBA 원 논문](https://arxiv.org/abs/2412.14111), [공식 구현](https://github.com/tub-rip/epba).
첫 이벤트·중간 loss·변동 조명·알 수 없는 threshold·공통 pose bias를 정상적인 독립 관측처럼 처리하지 않는다.

새로 검토할 결합은 공간 해상도 증가에 세 조건을 동시에 두는 것이다:

1. pose/calibration 불확실성이 더 미세한 cell을 지지하는가?
2. 다방향 스캔이 들어와 해당 방향의 공간 구조를 구분할 정보가 생겼는가?
3. 이후의 인과적인 재관측에서 더 미세한 모델이 실제 예측 오차를 낮추는가?

예: 수평으로만 반복 스캔한 관측 수가 많아도 수직 방향의 gradient가 충분히 식별된다고 간주하지 않는다.
단순 basis 회전은 정보행렬 rank/eigenvalue를 개선하지 않는다. 제안의 이득은 좌표축 변경이 아니라 새 관측 활용과 제한된 표현 자원 배분에 있어야 한다.
coarse 상태를 fine으로 쪼갤 때 과거에 없던 세부 정보를 만들어내지 않는다. 과거 통계 이동·신규 관측·unknown 표시 규칙이 필요하다.
공간 basis·solver·cross-tile 정보·공분산·출력 rasterization 비용을 포함해야 하므로 단순 mapper보다 상당히 무거울 수 있다.

영장류 V1의 contrast에 따른 공간 summation 적응은 [Sceniak et al. 1999](https://www.nature.com/articles/nn0899_733)에 근거가 있다. 하지만 위 세 조건의 디지털 구현이 실제 인간 뇌의 알고리즘이라는 증거는 아니다.
새 연구 질문으로서의 가능성은 있지만 선행기술 차별성·회로 타당성·효과 모두 미검증이다.

## 6. 별도 후보: 임시 지도와 확정 지도

- 현재 관측으로 빠르게 바뀌는 임시 contrast/gradient 지도를 둔다.
- 충분히 독립적인 재관측이 기존 구조와 일치할 때 확정 지도로 반영한다.
- 서로 다른 위치의 edge가 관측되면 바로 평균내어 영구 잔상으로 만들지 않고 미해결 변화를 표시한다.
- 오래된 지도를 무조건 참으로 취급하지 않으며 진짜 장면 변화의 반영 지연을 평가한다.
- event 부재만으로 정적 물체나 빈 공간을 추론하지 않는다.

Predictor는 다음 자세를 예측한다. Feedback은 관측 residual로 상태/모델을 보정한다. 이 후보는 관측된 공간 증거를 장기 기억에 반영하는 정책이다.
따라서 다른 기능이며 결합은 가능하지만 이 후보 단독으로 자세 예측 성능 향상을 주장하지 않는다.
단일 robust filter, 동일 메모리의 두 시정수 filter보다 유리해야 채택할 근거가 있다.

## 7. 생체 좌표변환을 더 직접 모방하는 대안

Retinal position과 eye position을 결합하는 gain-field/basis-function 모델은 [Pouget & Sejnowski 1997](https://pubmed.ncbi.nlm.nih.gov/23962013/)에 선행연구가 있다.
sensor 위치와 카메라 자세의 basis를 조합하여 여러 world 방향의 activation/weight를 내보내는 후보를 생각할 수 있다.
분포를 후단이 실제 활용하면 의미가 있지만, 즉시 최대 activation 한 개를 주소로 선택한다면 회전 행렬+quantizer보다 비싼 우회로일 수 있다.
uncertainty sample을 단순 회전시켜 분포를 만드는 기준선도 반드시 포함해야 한다.
현재는 생체 연관성이 있다는 이유만으로 우선 채택하지 않는다.

## 8. 기존보다 낫다고 판정할 기준

- 동일 occurrence-time pose, calibration, 전체 angular coverage를 사용한다.
- 같은 최대 각오차에서 필요한 전체 memory/ROM/연산/latency를 비교한다. 같은 총 메모리에서의 오차 비교는 별도 축이다.
- 지도 모양이 다르면 동일 N×M만으로 공정한 해상도 비교가 아니다. pole/fold/seam과 미방문 영역도 포함한다.
- 오류를 pose 추정 / 수치 연산 / cell 양자화 / 지도 추정으로 분해한다. 투영 변경이 CAV 오차를 고쳤다고 해석하지 않는다.
- weighted splat은 weight 합을 1로 보존하고 ON/OFF 및 논리적 event 수를 별도 추적한다. 여러 cell에 full count를 복제하지 않는다.
- 단순 blur, coarse resolution, 늦은 변화 반영만으로 개선된 지도로 판정하지 않는다.
- C0의 always-ready no-loss 결과는 mapper와 다중 write backpressure를 붙인 시스템에 자동으로 적용되지 않는다.
- 정확한 fixed-center 검증과 실제 UZH stress를 분리한다. 실제 trace의 residual translation까지 해결했다고 주장하지 않는다.

현재 선택: 좌표변환 비용 연구는 직접 주소 판정 비교, 지각 품질 연구는 관측 근거 기반 공간 적응을 각각 우선 후보로 둔다. 기존 CAV·cache를 폐기하거나 모든 후보를 합친 RTL을 시작하지 않는다.
