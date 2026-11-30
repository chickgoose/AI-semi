# World-coordinate 및 생체모사 공동설계 후보

작성일: 2026-09-08  
상태: **DESIGN-ONLY / NO IMPLEMENTATION / PRE-RTL / PRE-PPA / NOVELTY-NOT-CLEARED**

## 1. OT 문제 정의

### 1차

- Bio-mimic Neuron을 위한 AER 통신 방식을 설계한다.
- 전통적인 AER의 문제점을 도출하고 개선 방법과 개선된 AER 구조를 제시한다.

### 2차

- `n x m` 시각 신경의 이벤트를 더 큰 `N x M` world memory에 mapping한다.
- `pixel coordinate -> world coordinate` 변환 회로를 설계한다.
- `Size(n x m) << Size(N x M)`이다.
- 센서는 위치가 고정되고 방향만 바뀐다.

따라서 현재 필수 geometry는 translation/depth/parallax가 아니라 **rotation-only
world-direction mapping**이다. 3-D metric SLAM, grid/place-cell position map 및
depth 기반 parallax 보정은 장기 확장이지 현재 필수 범위가 아니다.

## 2. 현재 baseline과 과제의 대응

현재 개발 방향은 OT와 크게 다르지 않다.

1. 240x180 센서를 4x4 leaf로 나눈 계층형 AER는 1차 구조를 실제 센서 크기로
   확장하는 전단 후보다.
2. occurrence-time orientation을 사용하는 rotation CAV는 pixel ray를 world
   direction으로 변환하는 2차 기본 경로다.
3. 512x256 angular grid/event surface는 작은 sensor plane보다 큰 world memory의
   software baseline이다.
4. predictor, feedback 및 생체모사 구조는 위 기본 기능을 대체하지 않고 성능과
   안정성, 차별성을 높이는 조건부 후보다.

순수 회전의 기본식은 다음과 같다.

```text
r_C(x,y) = normalize(unproject_and_undistort(x,y,calibration))
r_W(t)   = R_WC(t) * r_C(x,y)
```

이 변환 자체, event warping, panorama 누적 및 spherical mapping은 이미 알려진
기술 영역이다. 혁신성은 변환식 하나가 아니라 **인과적 상태 관리, AER와 world
memory의 공동 제어, 정확한 fallback 및 완전한 비용 경계**에서 찾아야 한다.

## 3. 인간 지각에서 가져올 수 있는 원리

### 3.1 VOR-like rotation stabilization

머리 회전에 반대되는 눈 운동으로 retinal slip을 줄이는 VOR와 기능적으로
유사하게, supplied rotation으로 event ray를 안정된 world direction에 배치한다.
이는 현재 CAV/world transform의 가장 정직한 생체 기능 비유다. 다만 실제 눈을
움직이는 VOR와 digital coordinate transform은 같은 회로가 아니다.

### 3.2 Corollary discharge와 predictive remapping

실제 actuator에 발급된 motion command의 사본으로 motion 이전에 향후 sensory
footprint를 준비하고, 동일한 world token을 old/new sensor footprint 양쪽에서
일시적으로 참조한다. 실제 event가 prediction과 일치하는지 별도 metadata로
표현한다.

UZH pose는 이미 실현된 motion의 측정값이지 motor command가 아니다. 그러므로
현재 데이터로 가능한 것은 `pose-predictive remap shadow`이며, 이를 corollary
discharge 또는 efference-copy 검증이라고 부르지 않는다.

### 3.3 Prediction error

자기 운동으로 예상되는 입력과 실제 입력의 차이를 `expected`, `surprise`,
`unknown`으로 나눈다. 첫 단계에서는 모든 raw event를 그대로 보존한다.
`surprise` event에 우선권을 줄 수 있지만 absolute age escape를 두어 expected
event starvation을 막는다. 생물학적 suppression을 capacity drop의 정당화로
사용하지 않는다.

### 3.4 World-centered adaptation과 center-surround

sensor pixel이 아니라 world direction cell에 적응 상태나 angular
center-surround 상태를 둔다. 카메라 회전 때문에 하나의 정적 edge가 여러 sensor
pixel을 지나가도 world memory에서는 동일 방향 주변의 history로 묶을 수 있다.
이는 prediction/feedback과 구별되는 별도 derived-output 후보지만, raw AER의
정확한 대체물이 아니다.

## 4. 후보군과 현재 판정

| 순위/역할 | 후보 | 고유 기능 | 가능한 이득 | 현재 판정 |
| --- | --- | --- | --- | --- |
| 기반 1 | TWS: pose-epoch transactional world surface | immutable pose epoch, tentative/committed bank, exact RAW escape | 잘못된 pose/state가 world memory를 오염시키는 것을 fail-closed로 제한 | software/bit-true model GO, RTL HOLD |
| 공동제어 1 | WCDC: World-Coverage Debt Credits | 오래 실제 관측되지 않은 world cell의 debt를 향후 보이는 leaf/row credit으로 역투영 | contention에서 world coverage와 worst-cell freshness 개선 | shadow evaluation GO, enabled RTL HOLD |
| 생체모사 1 | PPR: pose-predictive remap shadow | causal past pose로 future footprint를 만들고 actual event를 expected/surprise/unknown으로 표시 | motion transition continuity, downstream selective work 가능성 | UZH data-only shadow GO |
| 장기 생체모사 | CRPE-H | true motor-command copy, pre-motion dual footprint, typed error service, next-epoch correction | command lead time과 mismatch tail latency 개선 가능성 | motor-command data 전까지 HOLD |
| 대체 생체모사 | WSCR: world-spherical center-surround | 구면 이웃의 center-minus-surround signed derived event | common-mode/flicker 제거 및 world-stable edge/onset 강조 가능성 | 독립 software ablation 후보 |
| capacity moonshot | exact predictive token/exception codec | synchronized model token과 exact residual/RAW exception으로 원 event 복원 | 같은 root bit budget에서 effective occurrence throughput 증가 가능성 | entropy/net-bit screen만 GO, 구현 HOLD |
| 조건부 | WAGA-RT | world-cell activity adaptation과 명시적 habituation suppression | hotspot output rate 억제 | lossy semantic branch로만 HOLD |
| 조건부 | WWMT-T | world-cell state transition/revisit token | 반복 회전의 persistent state 변화 표현 | 소비자/지표 정의 전 HOLD |
| 제거 | WSBF | surprise score로 flush/deadline 조절 | generic attention/QoS와 구별되지 않음 | PRUNE |

## 5. 가장 유망한 개발 프로그램

한 번에 거대한 `bio-inspired predictor + feedback + world mapper + new AER`를 만들지
않는다. 다음 세 가설을 분리한다.

### 단계 A: world memory substrate

- 512x256 equirectangular surface를 동결된 기준선으로 유지한다.
- pose epoch, tentative/committed state, world update collision, bank conflict 및
  exact raw passthrough를 분리한다.
- cubemap 또는 sparse directional tile은 같은 기능의 challenger이지 별개의
  발명 세 개로 세지 않는다.

### 단계 B: WCDC shadow

- 실제 retired event만 world observation으로 인정한다.
- world cell의 age/debt를 causal predicted visibility로 leaf/row credit으로 바꾼다.
- 처음에는 credit가 실제 AER winner를 바꾸지 않는 shadow trace만 만든다.
- credit가 존재한다는 것과 실제 coverage를 개선한다는 것을 구분한다.

### 단계 C: pose-predictive remapping shadow

- 같은 raw stream에서 ZOH와 past-two-pose CAV prediction을 비교한다.
- future pose를 predictor에 넣지 않고 scoring oracle로만 사용한다.
- expected/surprise/unknown label의 coverage, 오류 및 table pressure를 측정한다.
- UZH에서는 `PPR-SHADOW`만 주장한다. True CRPE-H는 motor-command trace가 생긴
  뒤 별도 후보로 승격한다.

### 단계 D: 독립 후보 down-select

- WCDC와 PPR이 각각 standalone 외부 지표를 개선한 뒤에만 조합을 검토한다.
- 초기 `CRPE-H + WCDC` 결합은 두 control loop의 효과가 분리되지 않는
  mega-architecture이므로 채택하지 않는다.
- WSCR은 prediction이나 service priority와 섞지 않고 별도 derived-stream
  후보로 평가한다.
- exact codec은 모든 header, tag residual, polarity, model update, ACK/resync,
  decoder 비용을 포함한 trace screen을 통과할 때만 RTL 후보가 된다.

## 6. AER 특화가 가능한 지점

World-side 실험이 먼저 이득을 보인 경우에만 전단 AER를 다음처럼 특화한다.

1. WCDC: leaf/row별 bounded credit와 absolute-age override를 중재기에 추가한다.
2. PPR/CRPE-H: mixed packet을 무조건 분할하지 않고 mismatch quota를 제한하여
   tail latency만 선택적으로 바꾼다.
3. Exact codec: pose/model epoch가 일치할 때만 token packet을 쓰고, 불일치나
   expansion이면 즉시 RAW로 보낸다.
4. 모든 후보는 existing root lane 수와 physical service ceiling을 그대로
   charge한다. Feedback가 data link를 쓰면 그 bandwidth도 공짜가 아니다.

WCDC나 prediction priority만으로 sustained overload를 해결할 수는 없다. 이들은
어떤 event를 먼저 살릴지를 바꿀 뿐 root의 총 처리율을 늘리지 않는다. 지속
과부하를 직접 줄일 가능성이 있는 후보는 exact/reversible packing 또는 실제
lane/clock 용량 증가뿐이다.

## 7. 데이터 검증 경계

향후 구현 전 평가를 수행한다면 `shapes_rotation`에서 기준과 parameter를 동결하고
`boxes_rotation`에서는 변경 없이 확인한다.

최소 arm:

```text
U0  future-bracket pose: scoring oracle only
U1  causal last-pose ZOH shadow
U2  causal past-two-pose CAV/PPR shadow
U3  U2 + WCDC credit shadow, AER decision unchanged
```

현재 UZH로 확인할 수 있는 것:

- rotation-only world-direction geometry;
- causal pose predictor와 fallback;
- future footprint 및 expected/surprise/unknown label의 비퇴화성;
- WCDC debt/credit가 causal하고 재현 가능한지;
- raw event identity와 occurrence time 보존.

현재 UZH로 확인할 수 없는 것:

- genuine motor-command/efference-copy advantage;
- command cancel, actuator lag, overshoot 및 external disturbance;
- enabled feedback에 의한 AER loss/latency 개선;
- closed-loop stability;
- translation/depth/parallax;
- RTL/PPA/P&R.

## 8. 필수 correctness 경계

```text
generated = accepted + explicit_overrun
accepted  = retired after bounded drain
classified = expected + surprise + unknown
```

- Geometry에는 retire time이 아니라 immutable occurrence time을 쓴다.
- Prediction은 real observation으로 계상하지 않는다.
- Event suppression, capacity drop 및 reversible reconstruction을 서로 다른
  disposition으로 기록한다.
- Same-edge/future pose, 결과를 본 뒤 정한 ROI/threshold 및 숨은 denominator
  변경을 금지한다.
- World quantization collision, memory-port conflict, surface coalescing 및 sensor
  ingress loss를 하나의 `collision`으로 합치지 않는다.
- Shadow mode의 transport output은 neutral baseline과 bit/cycle-exact해야 한다.

## 9. 혁신성 경계

안전한 연구 가설:

> Rotation-only event-camera system에서 exact raw-event transport와 별도의
> pose-versioned world-memory state를 유지하고, 실제 관측으로 계산한 world
> coverage debt 또는 causal prediction discrepancy가 bounded future AER service에
> 어떤 가치를 주는지 검증한다.

아직 안전하지 않은 주장:

- 최초의 event-to-world 또는 motion-compensated AER;
- 인간 시각 회로를 구현했다;
- UZH pose로 corollary discharge를 검증했다;
- world mapping이 본질적으로 event를 압축한다;
- feedback만으로 root throughput 또는 sustained-overload loss를 개선한다;
- software geometry가 RTL/PPA 가능성을 증명한다;
- exhaustive prior-art 또는 특허 FTO가 완료됐다.

## 10. 현재 최종 판단

- **기본 구조:** rotation CAV + larger angular world memory는 OT와 직접 부합한다.
- **가장 현실적인 공동설계 후보:** TWS를 substrate로 두고 WCDC를 독립 shadow로
  검증한다.
- **가장 강한 인간 지각형 장기 후보:** CRPE-H이지만, 현재는 PPR shadow까지만
  가능하다.
- **prediction/feedback과 다른 생체모사 후보:** WSCR이 가장 명확하다.
- **현재 하지 않을 것:** C1/C2 구현, 새 후보 RTL, PPA/P&R, CRPE-H+WCDC 통합.
- **별도 진행:** C0의 `boxes_rotation` 전체 trace 실험은 후보 구상과 독립적으로
  계속 실행한다.

## 11. 참고 문헌

- M. A. Sommer and R. H. Wurtz, “Influence of the thalamus on spatial visual
  processing in frontal cortex,” *Nature* 444, 374–377 (2006),
  <https://doi.org/10.1038/nature05279>.
- J.-R. Duhamel, C. L. Colby, and M. E. Goldberg, “The Updating of the
  Representation of Visual Space in Parietal Cortex by Intended Eye Movements,”
  *Science* 255, 90–92 (1992), <https://doi.org/10.1126/science.1553535>.
- M. Rolfs et al., “Predictive remapping of attention across eye movements,”
  *Nature Neuroscience* 14, 252–256 (2011),
  <https://doi.org/10.1038/nn.2711>.
- G. B. Keller, T. Bonhoeffer, and M. Hübener, “Sensorimotor Mismatch Signals in
  Primary Visual Cortex of the Behaving Mouse,” *Neuron* 74, 809–815 (2012),
  <https://doi.org/10.1016/j.neuron.2012.03.040>.
- R. P. N. Rao and D. H. Ballard, “Predictive coding in the visual cortex,”
  *Nature Neuroscience* 2, 79–87 (1999), <https://doi.org/10.1038/4580>.

이 문서는 구현 결정을 내리기 위한 후보 정리다. 어느 후보도 아직 RTL, 성능,
PPA 또는 신규성 PASS가 아니다.
