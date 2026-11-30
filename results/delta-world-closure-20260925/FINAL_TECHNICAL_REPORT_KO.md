# DELTA 통합·계수 공유 최종 기술 보고

작성: 2026-09-26. 이번 결과는 과거 CAV/ERP 후보 판정과 별개다.
기준선 ce9ccc31187c2f1eb6b847871311c6d50530b5fa, 사용자 변경, 이전 캠페인을 보존했다.

## 결론

**현재 균일 affine 프로파일에는 선택형 GLOBAL_AFFINE을 추천한다.** 같은 행렬을
10,800개 영역에 반복 설정하던 비용을 제거했고, 실제 SDK 좌표 입력에서 기존 모드와
출력·메모리값이 일치했다. 일반 영역별 모드는 기본값 GLOBAL_AFFINE=0으로 유지한다.
이는 에이전트 추천이며 사용자의 최종 채택으로 기록하지 않는다.

**전체 장면 world 정합 완성은 HOLD다.** RTL은 주어진 계수를 정확히 실행하지만
장거리 영상 정합 계수의 정확성이 기존 기준을 통과하지 못했다. 외부 SRAM 포함
P&R·hold signoff·실기 검증도 남았다. 대회 과제 전체 완료라고 표현하지 않는다.

## 1. Q&A·SDK를 반영한 시스템 경계

- 과제는 움직이는 관측 방향을 더 큰 world memory에 대응시키는 것이다. 제공 DELTA
  촬영에는 광학 중심 이동 가능성이 있어 순수 회전 모델의 타당성을 별도 확인해야 한다.
- SDK 출력은960×720 x/y, SDK timestamp, polarity이며 제조사 AER 이후 직렬 데이터다.
  이 입력 경로는 전체 센서 병렬 AER 구현이 아니다.
- 별도 native 경로는16×16 동시 펄스 aperture AER이다. 전역 좌표 표현과 실제 동시
  입력256개를 구별하고, 두 경로의 손실률·면적을 직접 섞지 않는다.
- 후단은 SDK 순서 보존 → valid/ready → epoch 계수 조회 → Q14 affine →4-bank 외부
  SRAM time surface다. 계수 추정은 오프라인 소프트웨어이며 RTL 자세 추정기가 아니다.
- 지도2048×1024는 고정 영상 기준 캔버스다. 보정된3D/ERP 물리 좌표가 아니다.
  셀은 valid1+timestamp32+polarity_seen2=35bit, 논리 payload8.75MiB다.
  최신 시각이면 교체, 같은 시각이면 polarity OR, 오래된 시각이면 유지한다.
  이벤트 개수를 저장하지 않는다. SRAM macro·ECC·주변회로 면적은 포함하지 않는다.
- 이전 SDK 검증에서 Sep22 출력75,329,889개와 HDF5 전 필드가 일치했다. 이번7창
  population6,406,969개와 RTL 표본28,672개는 다르다. SDK 역행 시각을 정렬·수정하지
  않았다. SDK 시각을 정확한 광학 발생 시각이나 물리 도착률로 해석하지 않는다.

## 2. 병목과 변경 원리

현재 입력은 epoch당 같은 여섯 affine 계수를 전체 센서에 적용한다. 기존 범용 경로는
120×90=10,800개 영역에 같은 값을 복제했다. 영역별 다른 보정에는 필요한 구조지만
현재 프로파일에는 중복이다. 가설은 산술·정밀도·writer를 바꾸지 않고 중복 설정만
없애는 것이다. epoch당 한 레코드로 lookup 주소만 공유하고 원래 region metadata는
유지한다. 센서 범위 밖 좌표는 record0으로 alias하지 않고 unmapped로 보낸다.
BEGIN→WRITE(0,0)→PUBLISH와 두 epoch slot 보호를 유지했다.

대가: global 모드는 영역별 서로 다른 행렬을 표현하지 못한다. 그래서 범용 모드를
삭제하거나 비균일 입력에도 자동 적용하지 않았다. 새 버퍼·파이프라인·오차 완화는 없다.

## 3. 동일 조건 전후 비교와 개선 원인

동일7창×4096 SDK 입력·계수, sensor960×720, region120×90, matrix16/offset28 Q14,
timestamp32, canvas2048×1024, 동일 writer·메모리 모델이다. publication마다
메모리 stall 위상을 동일하게 맞췄다. cycle은 RTL 시뮬레이션 값이지 보드 실측이 아니다.

| 지표 | 기존 regional | GLOBAL_AFFINE | 의미 |
|---|---:|---:|---|
| 두 epoch 계수 payload | 2,592,000bit | 240bit | 계수만10,800분의1 |
| 7창 설정 명령 | 75,614 | 21 | 창당10,802→3 |
| 설정 cycle | 151,235 | 49 | 151,186감소 |
| 설정 제외 service cycle | 125,822 | 125,822 | 완전히 동일 |
| 총 cycle | 277,057 | 125,871 | 이 fixture에서54.57% 감소 |
| source ready 대기 cycle | 68,307 | 68,307 | 서비스 가속 없음 |
| 입력/mapped/unmapped | 28,672/28,530/142 | 동일 | 순서·metadata도 동일 |
| 최종 유효 지도 셀 | 27,340 | 27,340 | 집합·값 일치 |
| 외부 지도 payload | 8.75MiB | 8.75MiB | 변경 없음 |

총 감소량이 설정 감소량과 정확히 같다. publication 상대 입력 수락·출력 cycle도
전 이벤트에서 일치해 개선 원인을 분리했다. 원래 절대-clock stall 비교에서는
277038→125873cycle, service에21cycle 차이가 있었다. 위상 통일 비교가 그 원인을
확인한 것이며 원래 실험을 삭제하거나 덮어쓰지 않았다.

54.57%는 설정 비중이 큰 표본 batch의 결과다. epoch의 이벤트가 많아지면 이득 비중은
줄어든다. 기존 전체 k6는 설정21,605cycle/총3,805,644cycle로 약0.57%였다.
이는 새 global 전체 k6 측정값이 아니며 전체 녹화54.57% 가속을 주장할 수 없다.

## 4. 기능 검증 범위

| 우려 | 검증 | 결과 |
|---|---|---|
| metadata/좌표/순서 훼손 | 실제 생산 RTL 양모드28,672개 trace | 동일 |
| invalid 좌표가 유효계수로 alias | sentinel·경계·missing epoch와 RTL 변이 | 정상은unmapped, 변이는거부 |
| 산술·지도 갱신 오류 | 독립 Q14 oracle, read/write와전체2,097,152셀 유효집합 검사 | PASS |
| timestamp wrap/equal/stale·반올림 | 양모드109개 directed case | 60mapped+49unmapped,46최종셀 일치 |
| 계수 교체와 inflight 경합 | admission/WRITE/retire 같은 edge 및 upstream barrier | 옛 이벤트의 계수 보호 |
| checker 자체의 약점 | 컴파일·실행된4개 RTL 변이 | oracle/assertion이4개 모두 거부 |
| 기존 기본 모드 변화 | 기본 회귀·1536개 차등 검증 | PASS |
| 기존 증거 변경 | 독립 검증자가824개 기존 파일 hash 검사 | 변경 없음 |

초기 regional 통합은 단일 k6 전체890,969개 →877,761mapped+13,208unmapped,
307,594셀도 확인했다. global 전체 k6 실행으로 바꾸어 말하지 않는다.
범위 밖과 전송 손실은 다르다. k6 표본과 전체 실행은 겹치므로 이벤트 수를 합산하지 않는다.

## 5. 실제 합성과 물리 한계

새 고정 target closure_global_target은 post-SDK global 입력과4-bank writer를 포함한다.
11개 RTL hash를 서버 파일과 대조했다. Genus23.14, slow PVT0.9V/125°C,
clock5ns, uncertainty0.1ns, I/O0.25ns, output0.010pF, low effort/no clock gating이다.

- mapped cells8,157; cell area22,052.912 library area units.
- 보고된 최악 setup slack+94ps, pre-layout.
- vectorless 추정1.02680mW; 실제 활동도·에너지 측정 아님.

외부8.75MiB SRAM macro·native AER·SDK·clock tree·배선 제외다. P&R/추출기생/
hold signoff/전체 PVT/FPGA·실리콘 완료가 아니다. 전체 칩200MHz 보장·전력 감소로
확대하지 않는다. check_design의321개 계층 핀 경고는 최종 독립 netlist 검토에서
사용하지 않는 loader120bit와 bank ingress201bit로 정확히 분해됐다. 살아 있는 leaf
fanout은 없었지만 formal/gate-level 등가성 검증을 대체하지 않는다.
unconstrained path 없음은 빈 coverage 파일이 아니라 실제 run.log의 메시지로 확인했다.
자세한 근거는 PHYSICAL_WARNING_REVIEW.md와 a9 보고에 있다.
초기 작은 native top195,945cells·setup−3509ps와는 입력 경계·파라미터가 다르므로
면적/전력 절감률을 계산하지 않는다. 동등 full regional top과의 mapped PPA 비교는 없다.

## 6. 영상 품질 대안과 보류 이유

1. 20ms 고정 anchor 직접 affine: 개발 k1만 통과, k2 및 확인 k3..k6 실패.
2. projective: 일부 창만 통과, 전체 기준 실패; affine RTL에 구현하지 않았다.
3. 인접창 누적: feature 재사용 문제 때문에 연결 component 단위 train/holdout로
   다시 확인했다. 확인4창에서 direct affine1/4, direct projective0/4,
   chain affine0/4, chain projective0/4. 전체를 통과한 후보가 없다.
4. 4ms 폭 진단: k1..k5 통과, k6 실패. 사후 탐색이고20ms와 대응점 모집단이 다르다.
   row 분리는 했지만 일부 anchor pixel이 train/holdout에 중복돼 물리 feature 독립성을
   보장하지 못한다. 40ms 간격 중4ms만 보므로 연속 입력 검증도 아니다.

누적폭·모델·평가 독립성의 영향은 확인했지만 주원인이 parallax라고 단정할 수 없다.
기준을 낮추거나 유리한 창만 골라 성공으로 만들지 않았다. 다음 품질 단계는 독립 정적
특징/카메라 보정 정보와 손대지 않은 연속 입력으로 정합 실패 원인을 분해하는 것이다.
검증되지 않은 자세 추정기를 더 큰 RTL로 옮기는 것은 지금 추천하지 않는다.

## 7. 실제 메모리 연결 계약

- ready가 낮으면 upstream이 record를 안정적으로 유지·재시도해야 한다. upstream 센서
  손실 복원이나 무한 burst 수용을 의미하지 않는다.
- epoch 재사용 전 old epoch 유입 차단, accepted 이벤트·writer·메모리 전부 drain 필요.
  pose guard count0만으로 SRAM drain을 판단하지 않는다.
- reset 이전 SRAM 응답은 외부에서 취소·배출해야 한다. writer에 reset 전후 응답을
  구별하는 transaction ID가 없으므로 새 거래와 섞으면 안 된다.
- SRAM valid 초기화 필요. reset 후 SRAM 유지 시 timestamp epoch 연속성을 유지하거나
  지도를 명시적으로 무효화해야 한다. modulo age는2^31 미만이어야 한다.
- write completion은 요청 수락이다. 이후 같은 주소 read에 수락된 write가 보이는
  외부 read-after-write 순서 보장이 필요하다. durable ACK가 아니다.

## 8. 소유권·재현 근거

사용자는 생체 지각/world 문제의식, Q&A·SDK 반영, 실제 개선·독립 검증과 자율 진행을
승인했다. 이번 계수 공유 가설·수치 기준·코드·실험·추천은 에이전트 수행이다.
사용자가 과거에 직접 구현·선정했다고 소급하지 않는다. 최종 채택은 사용자의 판단이다.

주요 상대경로:

- snapshot/initial/: 8작업자의 입력·기준선·통합·검증·합성 동결본
- snapshot/final/a2/closure_global_integration/: 원래 절대-clock 전후 비교
- snapshot/final/a3/closure_global_audit/: 별도 protocol·trace 감사
- snapshot/final/a4/closure_tracksplit/, closure_probe_audit/: 정합 독립성·탐색 한계
- snapshot/final/a5/closure_deployment/: 생산RTL, 상대경로SOURCES.f,11파일SHA256SUMS
- snapshot/final/a6/closure_global_verify/: 실제 target의 독립 oracle·경합·RTL 변이
- snapshot/final/a7/closure_global_service/: 위상 통일 cycle·원인 분리
- snapshot/final/a8/closure_final_presentation/: 보조 그림·설명
- snapshot/final/a9/closure_global_physical/: Genus 보고·netlist·제약·실행기록
- optimization/, window_probe/, root-checks/: head 원형·진단·재검사

원본 worker 로그/영수증의 절대경로는 당시 provenance다. 원본 SDK 대용량 자료는
이전 ../delta-integration-20260925/를 재사용한다. 새로운 배포 RTL에는 상대 SOURCES.f를 쓴다.

## 짧은 사례 요약

균일 좌표 변환에서도10,800개 영역에 같은 계수를 반복 설정하는 병목을 발견했다.
일반 모드를 보존하며 균일 계수 공유 모드를 만들고 동일 SDK 입력에서 출력·지도값·
순서를 독립 검증했다. 설정과 서비스를 분리한7창 비교는277,057→125,871cycle로
54.57% 감소했고 서비스는125,822cycle로 동일했다. 계수 payload는2,592,000→240bit다.
균일 프로파일에 한정한 특수화를 추천하며 영상 정합 실패와 전체 물리 검증은 남겼다.
