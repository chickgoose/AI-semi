# World 변환·생체 지각·AER 공동설계 재검토

작성: 2026-09-09. 상태: **아이디어/문헌/기존 증거 분석 완료, 새 모델·RTL·PPA 미실행**.
이 문서는 2026-09-08 후보 메모와 이후 PI-WTB/PEDV 잠정 순위의 재검토 결과다.
기존 구현을 바꾸거나 새 후보를 채택한 기록이 아니다.

## 1. 이번 판단

가장 현실적인 새 연구 후보는 **world 셀 경계 인증을 이용한 주소 재사용**이다.
그 위에 선택적으로 **sensor→world 연결 번호를 보내는 AER**를 붙일 수 있다.
이는 기하·통신 공동설계이며 새로운 신경 알고리즘이라고 주장하지 않는다.

생체 지각에 더 가까운 후보는 **회전에 따른 입력 변화와 장면 자체의 특징을 구분해
world 기억을 갱신하는 구조**다. 재방문 때 특징의 변화만 보내는 AER로 발전할 수 있으나,
먼저 의미 있는 특징 추정기가 필요해 구현 부담이 훨씬 크다.

PI-WTB/PEDV의 기존 '가장 유망' 판정은 성능 우위로 유지하지 않는다.
현재 데이터에서 world 재패킹·전체 tile fill·다수 bank가 필요하다는 증거가 부족하다.
단순한 scalar mapper와 비교해야 한다. 어떤 새 후보도 성능 승자로 확정되지 않았다.

## 2. 과제와 현재 증거

- 1차: 기존 AER 분석과 개선된 통신 회로.
- 2차: 고정 위치에서 방향만 바꾸는 `240×180` 센서의 이벤트를 더 큰 `N×M` memory에 mapping.
- 필수 기하는 arbitrary pan/tilt/roll의 회전이다. 병진·depth·metric 3D는 필수가 아니다.
- world-direction event surface는 물체 occupancy나 밝기 영상과 다르다.
- UZH의 rotation 실측에는 잔여 병진이 있으므로 고정 광학 중심의 물리적 정답을 보증하지 않는다.

기존 C0는 2,700개 4×4 leaf, source depth-2와 leaf OV4, 902 merge node,
6단 계층, 독립적인 두 root lane을 사용한다. TAG32 설정의 row packet은 150bit,
1–4개 이벤트를 표현한다. TAG32 자체는 정확한 timestamp로 정의되어 있지 않다.

완료된 boxes 전체 Python reference 결과의 계수:

| 항목 | 관측/산술 |
| --- | ---: |
| source/accepted/root events | 각각 185,688,947 |
| root packets | 180,971,996 |
| 손실/표현 충돌/종료 잔류 | 모두 0 |
| OV4 사용 이벤트 | 0 |
| event/packet | 1.026064535 |
| singleton packet 비율의 하한 | 97.3935465% |
| 150bit 고정 payload의 bits/event | 146.189635 |

singleton 하한은 `2P−E`개 packet이 적어도 singleton이라는 산술이며 실제 histogram이 아니다.
평균 입력률은 약 3.105 Mevent/s이다. 결과는 10ns model clock, root always-ready 조건이다.
후단 mapper가 backpressure를 주는 통합 회로의 무손실이나 100MHz timing을 증명하지 않는다.

원 결과에 `STREAMING_FULL_FILE`/전체 계수와 `HOLD_SUPERVISOR_DECISION_NOT_RUN`이
공존하는 metadata 모순도 확인했다. 이 문서에서는 계수 관측만 인용하며 production PASS로
승격하지 않는다. 원 receipt는 수정하지 않았다.

재현 식별자:

- C0 architecture commit: `ebf2dab55052cb4163d43047cc616a2a45652867`
- 실행용 optimized reference commit: `619cc2606e6a86442dfed7d5c47582d3ad440d83`
- dataset SHA256: `808d8a3bbb02d9b1945bf1283e400b91b1ab0919c97fbfc32e742e9de2a160dd`
- 결과 내부 canonical digest: `e50461cf82e3536c139f05caa604d74dfaefb82dbe690509256207e8440810a9`
- digest 범위: `result_sha256` 필드를 제외한 canonical JSON.

## 3. 기존 추천에서 고칠 부분

1. **8-event peak와 8개 좌표변환기의 필요성은 다르다.** 100MHz에서 1-event/cycle
   engine의 평균 부하는 약 3.1%다. initiation interval 8인 engine도 평균 service는
   12.5 Mevent/s다. 짧은 burst와 finite queue는 따로 검증해야 한다.
2. **pose epoch 고정은 시각 오차를 없애지 않는다.** `Q(R_epoch ray)`는 고정된 pose
   모델에 대해 정확할 수 있지만 `Q(R(t_event) ray)`와 같다는 뜻은 아니다.
3. **16-pixel fill은 공짜가 아니다.** 총 fill 수 F, 별도 fallback/추가 transform 수 R이면
   적어도 `16F+R<E`여야 per-event transform보다 연산 수가 작다. 모든 43,200 pixel을
   11,964 pose마다 갱신하는 계산은 약 5.168억 회로 boxes 이벤트 수의 2.783배다.
4. **scalar payload를 대조군에 넣어야 한다.** source16+pol1+opaque tag32는 49bit다.
   이는 정확한 timestamp·framing을 포함한 완성 프로토콜이 아니다. timestamp64를
   쓰면 같은 기본형은 81bit이며 후보와 대조군에 동일 비용을 부과한다.
5. **RAW fallback만 내보내면 world mapping은 미완료다.** 유효한 입력은 느린 mapper로
   실제 변환해 memory까지 전달해야 한다. 지원 불가 pose는 별도 미해결 항목이다.
6. **last timestamp도 단순 write-only가 아닐 수 있다.** root의 시간순서가 보장되지 않아
   max(read, new time) 또는 별도 순서 보장이 필요하다. RMW port·hazard를 포함한다.

## 4. 1순위 연구 후보: 경계 인증 주소 재사용 + 선택적 연결-token AER

### 주소 재사용의 동작

같은 sensor pixel이 다음 이벤트를 발생시켰을 때, 카메라가 조금 돌았어도 최종
world memory 주소는 그대로일 수 있다. 이때 완전한 좌표변환을 생략한다.

```text
event(pixel, occurrence time, polarity)
  → 해당 pixel의 cached world 주소와 회전 허용 범위 조회
  → 허용 범위 안: 기존 주소 사용
  → 범위 밖/불명확: 정상 mapper로 변환 후 결과·허용 범위 갱신
  → 모든 이벤트의 world update 수행
```

이전에 계산한 ray가 world 셀 경계에서 최소 각거리 `m`만큼 떨어져 있고,
기준 pose부터 이벤트 pose까지의 회전 각도 상한이 `D`이면 다음 충분조건을 쓴다.

`D + 수치 오차 여유 < m`

회전각은 모든 단위 ray의 이동각 상한이므로 pan/tilt/roll 모두에 적용할 수 있다.
경계에 가깝거나 등호·overflow·불확실성이 있으면 정상 mapper를 실행한다.
픽셀별로 필요한 entry만 채우는 lazy cache를 우선한다. row 4개나 tile 16개를 모두
계산하는 정책은 반복 접근으로 비용이 회수되는지 확인한 뒤의 별도 후보다.

cheap bound 후보는 pose 기록에 누적 회전거리 상한 S를 두는 것이다.
`abs(S_event−S_anchor)`로 D를 보수적으로 구한다. 반전·왕복은 bound를 느슨하게 해
hit를 줄일 수 있지만, 유효한 전체 경로 상한이라면 거짓 hit를 만들지 않는다.
보간/prediction으로 만든 이벤트 시점 pose에는 그 모델의 경로·오차 상한도 필요하다.
오래 지연된 이벤트를 현재 pose와 비교해서는 안 된다.

equirectangular grid의 latitude 경계는 small circle이며 pole 근처에서는 longitude
셀의 실제 각폭이 좁아진다. Cubemap의 plane 경계 공식을 그대로 적용하지 않는다.
같은 calibration·pose law·quantizer에 대한 디지털 동등성과 실제 장면의 기하 정답은
별개다. 새 pose가 도착할 때마다 임의로 입력을 ZOH로 바꾸어 hit율을 높이지 않는다.

### AER 자체를 바꾸는 선택적 확장

캐시만 사용하면 mapper 최적화다. 실제 AER 확장은 송수신부가 작은 연결 사전을 공유한다.

```text
INSTALL(slot, generation, source pixel, world cell, configuration)
EVENT(slot, generation, occurrence time, polarity)
FULL(source pixel, world cell, occurrence time, polarity)
```

예: '연결 7번 = sensor pixel 125 → world cell 8201'을 등록한 뒤,
이 연결이 맞다고 인증되는 이벤트는 짧은 7번과 시간·극성만 전송한다.
경계 통과로 주소가 바뀌면 새 연결을 등록하거나 FULL로 전송한다.
인증이 만료되어 재계산했어도 주소가 같다면 연결 재등록은 필요 없다.

INSTALL은 참조 EVENT보다 먼저 수신부에서 유효해져야 한다. in-flight EVENT가 남은
slot을 재사용하면 안 되며, generation bit만 추가해 해결됐다고 보지 않는다.
순서 보장/fence/ack 또는 descriptor로 먼저 해석하는 규칙의 실제 비용이 필요하다.
source 주소를 사전에 남기면 해당 사전이 유효한 동안 raw source도 복원할 수 있다.

64-slot이면 번호는 6bit지만 generation·format은 추가다. 순이득 조건은 다음이다.

`hit 수 × (대조군의 대체되는 주소폭 − token 전체폭) > INSTALL·fence·ack·reset bits`

source-only 대조군에서는 16bit, world-only에서는 world 주소폭, source+world가 둘 다
필요한 대조군에서는 그 합을 기준으로 한다. token 후보에만 유리한 provenance를 고르지 않는다.
캐시를 수신부에 놓은 source-only scalar 전송도 반드시 비교한다.

### 기대와 기각 조건

- 기대: 반복 ray의 변환 횟수, 유효한 연결의 주소 전송량 감소. 이벤트를 삭제하지 않는다.
- 불변: mapper가 계산하는 의미, world write 수, 원래 sensor의 손실 가능성.
- 약점: 빠른 회전, 큰 world 해상도, 경계 부근, 드문 pixel 재접근이면 인증이 자주 만료된다.
- 비용: lookup, margin 생성, pose bound, 교체 상태, token 사전/통신, fallback 전체 engine.
- cache 이득 필요조건: `h*Cmap > Clookup + (1−h)*Cmargin + Ccontrol`.
- 인증 hit에서 주소 mismatch가 하나라도 있으면 정확성 실패.
- 일반 dictionary codec과 비교해 인증에 따른 연결 유지가 추가 이득을 주지 못하면 token 확장 기각.

생체적 연결은 자기 운동에 따라 감각의 공간 대응을 바꾼다는 기능적 영감이다.
영장류 remapping 연구가 이 원리를 뒷받침하지만 경계 인증 cache의 신경 구현을
입증하지는 않는다. [Sommer & Wurtz 2006](https://www.nature.com/articles/nature05279)

## 5. 독립 대안: 방향 위상 AER

회전을 world 수직축 회전 Z와 나머지 T로 `R=Z(ψ)T`로 나눈다.
T가 고정인 동안 각 sensor ray의 world longitude 기본값과 latitude를 미리 보관한다.
equirectangular world 주소는 이벤트마다 yaw 위상을 더해 구한다.

`world_x = floor(ray_phase + yaw_phase) mod N`

소수 부분의 carry까지 포함해야 한다. 단순 정수 column shift만 하면 경계에서 틀린다.
AER는 공통 방향 context와 pixel/time을 전달하고 수신부는 lookup+add로 해석한다.
실제 world memory 주소로 write하며 memory 내용 전체를 회전시키지 않는다.

- 장점: yaw 중심의 회전에서는 일반 회전·angular projection 연산을 크게 줄일 여지.
- 한계: tilt/roll이 바뀌면 T 갱신과 table fill 또는 일반 mapper가 필요하다.
- 1024×512에서 pixel당 phase35bit를 모두 저장하면 약 184.6KiB/table이며 certificate 등은 추가.
- 기각: 잔여 pose 갱신/fallback 비용이 per-event mapper보다 크거나 동일 quantizer 경계가 어긋남.
- arbitrary pan/tilt/roll의 주구조로 확정할 근거는 없고, yaw특화 별도 후보로만 유지.

초파리의 heading 회로와 angular-velocity 갱신은 공통 방향 상태라는 영감에 해당한다.
이를 인간 시각 전체 또는 AER 회로의 직접 구현이라고 부르지 않는다.
[Turner-Evans et al. 2020](https://pubmed.ncbi.nlm.nih.gov/32916090/)

## 6. 생체 지각 중심 후보: 회전 조건을 고려한 특징 기억과 재방문 AER

같은 벽을 다시 보았을 때 world 위치에 기억을 유지하고, 새 관측이 그 기억을 어떻게
바꾸는지를 전달하는 방향이다. AER의 단위가 pixel event에서 feature update로 바뀐다.

```text
raw events + occurrence pose
  → world 방향에 대한 장면 특징 추정
  → 과거 특징과 비교하되 회전 방향·속도·관측 신뢰도 고려
  → CREATE / REVIEW / PATCH / INVALIDATE
  → persistent world feature memory
```

가장 먼저 필요한 특징 후보는 밝기 gradient/edge 방향이다. 정적 밝기와 calibrated
contrast threshold라는 가정에서 같은 sensor pixel의 연속 이벤트는 대략 다음 정보를 준다.

`L(world ray now) − L(world ray at previous trigger) ≈ polarity × contrast threshold`

즉 ON/OFF를 world 위치에 더하기만 해서는 회전과 무관한 밝기/물체 지도가 되지 않는다.
반대 방향으로 훑으면 같은 정적 edge에서도 극성이 바뀔 수 있다. 단순히 event count를
회전속도로 나누는 방법도 gradient와 motion 방향의 내적을 무시하므로 일반 해법이 아니다.

**contrast-link AER 확장 후보:** 두 world ray의 관계와 contrast를 후단 추정기로 전달하고,
반복 제약은 정의된 통계량으로 모은다. 이후 완성된 특징의 변화만 REVIEW/PATCH로 보낸다.
이는 함께 검토할 장기 경로이며 모두 한 번에 만들자는 제안이 아니다.

핵심 비용/위험:

- source별 이전 trigger의 시간/위치와 초기 contrast reference 상태가 필요하다.
- 손실된 중간 event, threshold 편차, 움직이는 물체·조명 변화에서 모델이 깨질 수 있다.
- 두 ray가 같은 world bin에 들어가도 contrast가 0이 아닐 수 있어 subcell 정보가 필요하다.
- gradient 추정/재구성 연산과 memory가 AER 절감량보다 클 수 있다.
- REVIEW는 '실제 새 관측이 이 특징을 지지했다'는 뜻이다. 무이벤트나 예측만으로 발행하지 않는다.
- feature packet으로 raw를 대체하면 raw event history를 잃는다. 양쪽을 모두 보내면 raw 링크 절감은 없다.

새로 만든 원리로 주장할 수는 없다. 기존 UZH 연구 코드가 **events+알려진 회전으로
gradient/panoramic brightness를 복원하는 EKF**를 제공한다. 이는 교수님이 권한 UZH
자료를 데이터셋 외에 알고리즘 대조군으로도 활용할 직접적인 경로다.
[UZH 공식 구현](https://github.com/uzh-rpg/rpg_image_reconstruction_from_events)
[Kim et al. 2014](https://www.bmva-archive.org.uk/bmvc/2014/papers/paper066/index.html)

우리 연구 여지는 특정 추정기에 필요한 event 관계/통계만 전달하는 bounded AER와
state update 비용 절감이다. 아직 최적 descriptor, 유리한 통계량, 성능 근거는 없다.

## 7. 나머지 후보와 통합 순위

| 후보 | 이번 판정 | 이유 |
| --- | --- | --- |
| 단순 sparse scalar mapper | 필수 비교 기준 | 적은 현재 평균 부하에서 가장 작은 구조가 이길 수 있음 |
| 경계 인증 lazy pixel cache | 우선 연구 가설 | 모든 회전축 적용 가능, 최종 주소 동등성을 직접 검사 가능 |
| 연결-token AER | cache와 별도 ablation | 실제 packet 변경이지만 설치비·generic dictionary 대비 이득 미확인 |
| PI-WTB 16pixel pose cache | 우선순위 하향 | ZOH 의미와 eager fill 비용, pixel cache 대비 필요성 미확인 |
| PEDV world vector | 우선순위 하향 | sparse traffic, fragmentation·metadata·원자적 처리 비용 |
| 방향 위상 AER | yaw 조건부 후보 | 일반 tilt/roll에서 table 재생성 부담 |
| world 특징/재방문 AER | 생체 지각 장기 후보 | 좋은 특징이 있어야 변화만 전송하는 이득이 성립 |
| WREAT 적응 threshold | 통계 요약 후보로 보류 | bounded count/시간 요약에는 쓸 수 있으나 raw timing 손실; 단순 집계와 비교 필요 |
| RAVEL visit delta | 기존 revisit 후보로 통합 | 횟수·극성은 motion에 의존; signature 복원과 장면 불변성을 구분 |
| pose-layer 지연 world materialization | 현재 주경로 보류 | world memory가 즉시 갱신되는 계약을 바꿈; query 패턴이 있어야 이득 |
| OBS_OPEN/CLOSE/GAP | 별도 성능 후보에서 제외 | 작은 watermark·구간 loss 상태로 같은 정확성 기능을 낼 수 있음 |
| 25-sector mesh/다수 transform | 주경로 보류 | 현재 부하에 대한 과잉 병렬화 위험과 더 넓은 packet |
| world bank/WCB | 필요에 따라 비교 | RMW·burst의 해결 수단이며 자체로 생체 혁신은 아님 |
| WCDC/predictor/feedback | 기존 독립 후보 보존 | priority가 총 service를 늘리지는 않음; 이번 제안과 자동 결합하지 않음 |

위는 **다음 연구의 우선순위**다. 실측 winner, 최초성, PPA 우위 판정이 아니다.

## 8. 다음 검증을 위한 작고 명확한 비교안

이번 요청에서는 아래 실험이나 구현을 실행하지 않았다.

1. source/time/pose law와 world memory의 update 의미를 같은 조건으로 고정한다.
   event ID는 검증 sidecar로만 쓸 수 있으며 회로가 필요하지 않은 ID를 wire에 강제하지 않는다.
2. 동일 C0 입력 뒤 direct scalar, lazy exact-pose pixel cache, 경계 인증 cache를 비교한다.
   cache를 달아야 얻는 이득과 인증 정책 덕분인 이득을 나눈다.
3. token은 scalar+수신부 cache 및 ordinary dictionary와 별도로 비교한다.
   모든 event의 timestamp·source/provenance 범위를 동일하게 맞춘다.
4. 측정할 값은 cache hit보다 **전체 transform+fill+인증 비용, 총 bits/event,
   주소 mismatch, finite queue, latency, mandatory world update 완료율**이다.
5. pan/tilt/roll, 작은/중간/큰 motion, seam/pole, 반전, pose gap, fine grid를 모두 포함한다.
   큰 N×M에서 이득이 사라지면 2차 확장성의 중요한 실패 조건으로 기록한다.
6. boxes 결과를 이번 판단에 이미 사용했다. 향후 조정한 후보를 동일 boxes에 적용해 얻는
   결과는 자동으로 untouched confirmation이 되지 않는다. 독립 확인 구간/데이터를 따로 정한다.
7. mapper/메모리의 service가 실제로 root ready를 제한하는 통합 조건을 검증한다.
   cache/token만으로 C0의 이전 always-ready 무손실을 이어받지 않는다.

## 9. 병렬 검토와 남은 불확실성

- Astra 3개: 독립 구조 구상, 생체 지각 공동설계, 기존 PI-WTB/PEDV 반박.
- tmux Sol high 8개(a2–a9): packet 경제성, geometry, 선행기술, 생체 후보,
  cache 인증, 의미/정확성, memory 비용, 기존 receipt/검증방법.
- supervisor가 서로 다른 제안을 통합했다. BCCA/CLRC 등 비슷한 이름들은
  별도 발명으로 세지 않고 경계 인증 재사용이라는 하나의 가족으로 묶었다.
- 실측 packet 수를 못 찾았다고 한 개별 bank 검토의 문장은 이번 master의 boxes 계수로 정정했다.
- arbitrary 회전 대신 yaw를 primary로 둔 개별 생체 검토는 전체 과제 조건으로 채택하지 않았다.
- 일부 제안의 4/16pixel fill, RAW를 mapping 완료처럼 취급하는 설명,
  무조건 8-wide mapper를 전제한 비용은 이 master의 더 작은 대조군·완료 조건으로 대체한다.

문헌은 원리/선행기술의 근거이며 제안 구조의 효과를 입증하지 않는다. 검토한 범위에서
새로워 보이는 조합도 exhaustive prior-art 검토나 특허성 판단을 통과한 것이 아니다.
현재 결과는 **구체적 작동 원리와 반증 조건을 갖춘 후보 정리**다.
