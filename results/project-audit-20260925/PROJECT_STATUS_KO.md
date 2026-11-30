# AI-SEMI 전체 현황 감사 — 2026-09-25

## 0. 가장 중요한 결론

**작업이 사라진 것이 아니라, 서로 다른 날짜·저장소·브랜치에 나뉘어 있다. 서버도 최신 GitHub보다 뒤처져 있다.** 기존 Windows 시작 문서와 a1 checkout만 보면 실제 진행을 크게 과소평가하게 된다.

현재 프로젝트는 단순한 ‘4×4 AER + CAV 데모’보다 훨씬 진행됐다. 주요 자산은 다음 네 계열이다.

1. 1차 cluster2_steal_buf/polarity AER와 연동·물리 검증 자료.
2. 우리 쪽 구면 ERP/팔면체/큐브맵 RTL 및 9/14 병렬화 개선·재현 패키지.
3. 별도 `codex/ai-semi-stage2`의 실제 자세 기반 local-affine 검증, occurrence 태그, pose 수명 관리, 4-bank 지도 기록, 16×16 공유 변환 RTL.
4. 강희 main의 Bayes 추정기 RTL, 1024-state/SRAM 확장, 9/22 soft-commit·contrast Python 탐색.

**이 네 계열이 한 개의 최신 end-to-end 설계로 합쳐져 검증된 상태는 아니다.** 다음 핵심은 새 아이디어 수를 늘리는 것보다, 촬영 기하·시각/pose 계약·입출력 경계를 맞춰 검증된 계열을 연결하는 것이다. 특히 최신 contrast 결과는 코드상 타당성 문제를 먼저 해결해야 한다.

이번 감사는 기존 기록·코드·원본 보고서와 신규 Q&A 자료를 읽어 대조했다. 새 RTL 수정, 재합성, 대규모 시뮬레이션, 팀 저장소 덮어쓰기·병합·push는 하지 않았다. 숫자는 별도 표시가 없으면 **과거 저장된 결과**이며 이번에 다시 실행한 성능 결과가 아니다.

## 1. 어디에 무엇이 저장돼 있는가

| 위치 | 확인한 버전·시점 | 의미와 주의 |
|---|---|---|
| WSL `projects/a1` | `integration/a7-k4-physical-candidate`, `2042d731`, 8/18 | 현재 checkout 자체는 최신이 아님. 9/9·9/14 미추적 파일/결과가 같이 존재 |
| WSL 공유 Git | 최신 로컬 predictor tip `689bf67d`, 9/14 | 로컬 276 branch. GitHub에 없는 이력 포함. 현재 local-allrefs bundle로도 보존 |
| `chickgoose/AI-semi` GitHub | 최신 branch tip `ebf2dab5`, `dev/cluster2-scale-240x180-stage0`, 9/7 | 9/14 로컬 작업은 이 원격에 올라가 있지 않음 |
| Windows `C:\Users\박준영\AI-semi` | Git checkout 아닌 파일 허브. 기본 README 9/7 | 제출물·발표자료·개발 스냅샷·공식 자료·복구 자료. 최신 전체 현황 authority로는 낡음 |
| 서버 `aiasic26911@210.126.11.79`, hostname `snu.polaris.09`, `~/redred-faer` | main `de3abd72`, 9/20 21:22 | Bayes 1024 확장까지. 최신 GitHub main보다 3 commit 뒤 |
| 같은 서버 `~/redred-faer-codex` | `codex/ai-semi-stage2`, `c73d44fa`, 9/10 | 초기 affine 경로와 실제 Genus 원본 보고서. 6개 합성 script의 `read_hdl -sv` 수정은 dirty 상태 |
| `GangHeeJo/AI-SEMI` GitHub main | **`ecb6c256`, 9/22 20:08** | v2 구형 크기 복원, soft-commit, contrast sweep, 3차 Q&A 요약까지 |
| 같은 GitHub `codex/ai-semi-stage2` | **`ce9ccc31`, 9/11 13:42** | 서버 복사본보다 최신. 실제 full-sensor 부하·region affine·16×16 공유 경로 포함 |
| 서버 `~/semi-ai` | main `64a90ef`, 8/23 | 현수의 기존 압축·비교 작업. 원격 `vijvahcitys-create/semi-ai`는 이번 접근에서 Repository not found여서 최신 원격 여부 미확인 |
| 서버 `~/TEAM_PROGRESS.md` | 파일 mtime 9/20 | 강희 부분만 최근. 준영 시작 섹션은 8/7이고 일부 현재 상태와 충돌. 파일 날짜가 모든 섹션의 최신성을 뜻하지 않음 |

`ce9ccc31`은 main의 현재 구현이 아니라 **별도 stage2 브랜치**다. main의 §번호와 stage2의 §번호도 같은 내용을 뜻하지 않는다. 예: main §123과 stage2 §123은 전혀 다르다.

정확한 차이는 서버 main→GitHub main **3 commit**, 서버 stage2→GitHub stage2 **11 commit**이다. 현수 원격 주소는 서버 설정과 문서가 같았으며, 이번 읽기 접근으로는 열리지 않았다.

서버 접속은 실제 성공했다. ‘26 서버’라는 별칭의 별도 host가 존재하는지까지 증명한 것은 아니지만, 기존 AI-SEMI 계정의 실제 소스·팀 문서·합성 결과를 읽었다. 다른 PC의 미동기화 파일이나 접근 불가 저장소까지 확인했다고 주장하지 않는다.

## 2. 보존 상태

- a1의 기존 tracked 수정 4개와 미추적 개발 파일을 보존했다. checkout/reset/prune하지 않았다.
- 재부팅 후 `/tmp/worldmap-improve-20260914`, `/tmp/predictor-comparison-20260914` 등 임시 작업 경로는 없지만, 영구 tar/bundle/검증 receipt가 남아 있다.
- worldmap 개선 archive: 41,845,184 bytes, SHA `0e75c84702b25fca5126cf3d432939ca49fd9189a0df4478a20241630d4e2551`; gzip/해시와 1,488개 일반 파일 보존 확인.
- predictor 소스 bundle과 evidence tar의 기존 해시·bundle 무결성 확인. 존재/무결성 확인이지 이번 장시간 재실행 성공은 아니다.
- 이번에는 원격들을 기존 저장소에 merge하지 않고 격리 다운로드했다. `AI-semi-github.bundle`, `GangHeeJo-github.bundle`, `AI-semi-local-allrefs.bundle`, `server/redred-server.bundle`로 Git 이력을 보존했다.
- `github-ganghee-head/`, `github-stage2-head/`, `server/redred/`, `server/codex-stage2-head/`, `server/codex-stage2/`는 서로 다른 버전의 스냅샷이다. 한 디렉터리의 파일을 다른 버전 결과와 섞지 않는다.
- Windows 1차 제출 봉인 패키지와 SHA 검사는 확인됐다. 실제 발송 메일·접수 영수증·수상/순위는 이 파일 검사로 확인되지 않았다.
- 공식 1차 공지는 별도 결과 발표가 없다고 명시한다. ‘아직 결과가 안 왔으니 평가가 미진행’이라고 단정하지 않는다. [공식 1차 제출 공지](https://www.disu.or.kr/LOCnLOS/AIX/notice?bbsidx=8837&md=v)
- 개인 면담·자소서·수업 자료는 이 팀 기술 보고서의 내용에 포함하지 않았다.

## 3. 1차 AER와 240×180 C0 계열

### 구현·검증된 것

- 4×4 cluster2_steal_buf/polarity, native 중재·소스 버퍼·극성 보존 및 strict scoreboard 기반 검증 자료가 있다.
- 8,503 UZH 패치 이벤트를 누락·phantom 없이 전달한 **특정 TB/입력 조건** 기록과 release 검증이 있다. 다른 repeat wrapper나 시간축/백프레셔 조건의 결과까지 모두 무손실이라는 뜻은 아니다.
- 240×180 계층화 계열은 4×4 leaf 2,700개, merge 902개, 6단계, root 두 lane 구성과 3,603 module elaboration 기록이 있다.
- 작은 sparse 기능시험은 generated 79 = accepted 51 + overrun 28, accepted 51 = retired 43 + reset-flushed 8. 명시적 drop/flush를 포함해 보존식을 확인한 시험이지 79개 무손실 전달이 아니다.
- 공유 overflow buffer의 burst 이득을 비교한 모델/축소 workload 결과가 있다. 예: 같은 계층 workload 유한 burst의 loss 37.50%→8.33%, 지속 과부하 72.92%→41.67%. full-frame 실측 RTL의 일반 손실률로 확대하면 안 된다.

### 아직 아닌 것

- 전체 240×180 병렬 픽셀 AER→정확한 world map→실제 메모리를 하나의 top으로 묶은 장시간 raw replay/P&R 완료는 확인되지 않았다.
- 전체 UZH 모델에서 zero drop이어도 physical AER의 무손실·타이밍 보증이 아니다.
- C0/C1/C2라는 예전 후보명이 현재 stage2/main의 구현 구분을 대체하지 않는다. 새 source/top/commit을 기준으로 논의해야 한다.

주요 근거: `worker-reports/a5-aer-local.md`, 기존 9/7 scale 자료, 이번 원격 AI-semi bundle.

현수의 기존 기여도 별도로 남아 있다. 팀 문서에는 col-vartier와 repeat-flag 결합, 같은 5ns 조건의 합성 비교, 실제 UZH 패치에서 전송 비트 절감 약4.55%(합성 workload25.12%와 구분), bridge 독립 재현 및 같은 크기 파일 변조 탐지 문제 제기가 기록돼 있다. 이번에는 해당 예전 수치의 전체 실험을 재실행하지 않았다. 팀 문서의8/25 `source_crosswalk.py` 미해결 표시는 이후 봉인본과의 수정 이력 대조 없이 현재 blocker로 단정하지 않는다. 9월 이후 현수의 새 개발은 접근 가능한 기록에서 확인되지 않았다.

## 4. 우리 ERP·팔면체·큐브맵 및 9/14 개선

### 이 경로의 정확한 의미

calibrated 관측 ray + 공급된 occurrence-time pose → SO(3) 회전 → 구면 주소 → ON/OFF 누적 지도다. **거리·깊이를 복원한 3D 점 지도는 아니다.** pose를 생성하는 추정기와 raw AER 전체는 이 검증 경계 밖이다. 여기서 occurrence-time은 시험/RTL의 입력 발생 태그 계약명이다. 센서 파일의 보고 timestamp가 물리적 광변화 발생시각을 정확히 나타낸다는 뜻은 아니다.

| 시험 구성 | 논리 지도 payload | 표본 최대 각도 오차 | 원 변환기 generic 셀 |
|---|---:|---:|---:|
| ERP 512×256 | 1 MiB | 약 0.49718° | 33,672 |
| 팔면체 512×512 | 2 MiB | 약 0.45413° | 2,947 |
| 큐브맵 6×256×256 | 3 MiB | 약 0.31651° | 2,678 |

공통 표본·개발 목표 0.5°에서의 비교다. 전 영역 이론 상한이나 공식 정확도 요구가 아니다. 논리 payload와 원 큐브맵 RTL 실제 할당 4 MiB는 다르다. 메모리 우선 ERP 선정은 시스템 전체 PPA winner 선언이 아니다.

### 9/14 실제 개선은 남아 있다

| 변경 | 동일 기준선 대비 결과 | 대가·경계 |
|---|---|---|
| ERP 수평/수직 독립 탐색 병렬화 | confirm 8,192입력·고정 output stall: 162,352→106,757 cycle, −34.24%; 유한 batch 처리율 +52.08% | mapper generic 셀 33,672→33,711(+0.116%), 1 MiB 유지. 전체 칩 PPA 아님 |
| ERP 지연 | 동일 조건 평균 21.903→14.884, p95 32→22, max 36→30 cycle | 초기화/전체 probe는 서비스 사이클에서 제외. 32-cycle 저부하 입력에서는 처리량 이득 0% |
| 큐브맵 Q2 | dev 고정 stall 47,655→30,844 cycle(−35.28%) | mapper 셀 2,678→3,146(+17.48%); 조합 depth proxy 43→46, 실제 Fmax 미측정 |
| 큐브맵 정확 깊이 A | 할당 payload 4→3 MiB(−25%) | 논리 지도는 원래 3 MiB. 패딩 주소를 오류로 바꿔 정상 주소 범위에서 동치 |
| memory refill B | 단독 II 3→2지만 연결 경로 0~1cycle 차이 | 현재 경로 병목이 아니므로 추천 조합에서 제외 |

주소/극성/태그/누적값·누락/중복·경계 시험, dev/confirm 구분과 source archive가 있다. 사용자 최종 채택이 기록됐다고 추정하지 않는다.

핵심 원문은 기존 `../worldmap-improve-20260914/FINAL_REPORT.md`다. 이 인계 폴더의 `prior-results/WORLDMAP_IMPROVEMENT_20260914.md`에도 복사했으며, 같은 폴더에 핵심 재현 묶음을 보존했다.

별도 9/14 자세 예측기(RG3/DSPB/SO3-PLL) 캠페인은 DSPB가 initial screen에서 앞섰지만 연속 gate에서 FAIL_PREFIX가 나와 **기존 CAV 유지, predictor winner 없음**이다. ERP 최적화와 섞지 않는다.

## 5. 가장 많이 누락됐던 작업: GitHub stage2 9/11

이 계열은 단순 affine 데모에서 끝나지 않았다. **실제 UZH pose/calibration으로 구면 지도를 local affine으로 근사하는 검증**과 그 계수를 안전하게 공급하는 RTL까지 있다.

### 5.1 기하 검증

- calibration 역왜곡 → quaternion/SLERP → world ray → 512×256 ERP 방향 grid를 물리 oracle로 사용.
- 중앙 4×4: 8,503 event에 대한 고정소수점 affine RTL 결과가 해당 fixed oracle와 bit-exact. 정확 구면 정수 셀과는 8,479/8,503=99.7177% 일치, 나머지는 경계 차이. **bit-exact oracle 일치와 정확 구면 일치를 구별한다.**
- 전체 sensor의 55개 risk-augmented pose, 2,376,000 pose-pixel 시험에서 region 크기별 비교:

| 계수 공유 region | region 수 | 연속 Q14 최대 오차(cell) | 정확한 정수 셀 비율 | 당시 개발 gate |
|---|---:|---:|---:|---|
| 4×4 | 2,700 | 0.030991 | 99.4929% | PASS |
| **8×8** | **690** | **0.132046** | **99.2662%** | **PASS** |
| 12×12 | 300 | 0.333611 | 98.7188% | exact-rate FAIL |
| 16×16 | 180 | 0.555265 | 97.9292% | continuous/exact FAIL |

8×8은 시험한 크기 중 최대 PASS 영역이었다. 이는 임의 회전·극점·translation까지 일반 보장한 것이 아니다. 512×256 grid와 0.5-cell/99%는 당시 개발 기준이다.

계수를 하나로 sensor 전체에 적용하는 접근은 큰 오차를 보였고, **영역별 계수 + 하나의 공유 계산기**가 실측 부하에 맞는 다음 구조로 선택됐다. 최신 16×16 top은 **4개의 8×8 계수 영역**을 가진다. 위 표의 ‘16×16 하나의 계수 공유 실패’와 모순되지 않는다.

### 5.2 실제 시간축과 처리 흐름

- 이전 8,503-event K/depth sweep은 **1ms bin을 RTL 한 cycle로 처리한 압축 burst stress**다. 200MHz 실제 traffic 기준으로 FIFO128이 필요하다고 말하면 안 된다.
- 수정된 시험은 원본 event의 보고 timestamp를 5ns RTL cycle에 배치한다. 중앙 4×4, K4+4-bank SRAM model, identity mapping에서 8,503/8,503 commit, AER/FIFO drop 0. 원 timestamp의 최소 양의 간격은999ns이며, 센서 시간 정밀도가5ns라는 뜻이 아니다.
- 추가 read-response wait 0/2/8/32에서 평균 지연 7/9/15/39 cycle, 최대 11/15/27/75 cycle. 완전 idle일 때만 event-driven fast-forward. 이 시험은 기능 시간축이지 200MHz STA 통과 증명은 아니다.
- 전체 shapes raw 23,126,288 event / 59.798386001s: 평균 약 386,738 events/s, 1ms peak 1,100, 5ns 동일-cycle 최대8. 중앙 crop은 전체의 0.03677%뿐.
- 이 recording의 모델에서 shared server II=1/2/4/8 모두 batch 사이 overlap 0, post-dispatch peak waiting 7. 이 때문에 690개의 affine engine 복제보다 공유 lane을 우선했다. **전체 frame RTL 무손실 증명은 아니다.**

### 5.3 구현된 최신 RTL

아래는 전체 센서가 아니라 **네 개의 8×8 region으로 구성된 256-pulse aperture proof**다. 690-record table은 전체240×180용 용량이고, 이 top의 실제 입력 영역은 그중 네 region이다.

```text
16×16 병렬 pixel pulse
 → 4×4 AER leaf 16개 (4개의 8×8 region)
 → occurrence pose/time/polarity 보존 + leaf FIFO
 → 공정한 merge → 공유 depth-8 FIFO
 → 중앙 690-region × 2-epoch coefficient table
 → 공유 affine lane (관측 II=2)
 → world event
```

- table는 690×112×2 = **154,560bit의 generic RTL storage**다. 실제 SRAM macro mapping/PPA는 미확인이다. BEGIN→WRITE→PUBLISH와 pose reference count로 처리 중인 old 계수 덮어쓰기를 방지한다.
- 16×16 top `aer_tx256_region_shared_affine`: stress 6,164 pulse = blocked2 + AER drop2,560 + leaf drop3,308 + world294. shared FIFO peak8, overflow0. **전체 lossless가 아니라 loss accounting PASS**다.
- 같은 slot 마지막 참조 retire edge1770, rewrite1771; 256 동시 admission·stall·fairness·두 epoch·경계 검증 기록.
- 최신 기본 regression 34/34, synthesis-facing elaboration17/17 기록. 서로 옵션이 다른 이전38/38보다 테스트를 덜 검증했다는 단순 비교는 금지.
- 별도 `serialized_sensor_region_affine2d`는 이미 직렬화된 240×180 입력용이다. 원 픽셀 중재 회로가 아니라 후단 처리기이므로 AER leaf 2,700개를 필요로 하지 않는다.
- `world_time_surface_sram_banked4`는 `world_x mod 4`로 동일 cell을 동일 bank에 보내고, occurrence time 기준 최신값/동시 ON-OFF/오래된 입력을 처리한다. full 16×16 top과 이 최종 map endpoint가 함께 닫힌 것으로 확대하지 않는다.
- 전체 240×180 병렬 tiling, 새 top의 실제 SRAM macro/PPA, 새로운 DELTA 입력, runtime pose/계수 생성은 남아 있다.

근거: `github-stage2-head/STAGE2_RTL.md`, `STAGE2_PHYSICAL_MAPPING.md`, `STAGE2_FULL_SENSOR_TRAFFIC.md`, `progress.md` **§111–123**, 관련 RTL/TB/runner.

## 6. 강희 main 9/20–9/22: 새로 된 것과 보류할 것

### 상태를 둘로 나눠야 한다

| 경로 | 현재 구현 | 검증 수준 |
|---|---|---|
| 통합 v2, 최신 GitHub | 4×4 입력 + **256 theta / 64×64** `bayes_filter_v1` 동결본 | 9/21 소스/TB 정합 복원. 새 HEAD 통합 regression 실행 receipt는 이번에 못 찾음 |
| 신형 standalone Bayes | 4×4 입력 + **1024 theta / 1024×1024 map**, 외부 1cycle SRAM interface | 300 event oracle 일치 기록. 이전256판8,503 PASS를 신형에 전이 금지 |
| soft-commit | float belief 가중 분산 기록, fixed판은 상위 후보 동일+1 근사 | Python 함수 있음. 현재 RTL에는 미반영. 완전한 sweep receipt/driver 부족 |
| contrast-max | window16, candidate θ별 histogram concentration, radius sweep | Python 탐색만. fixed/RTL/PPA 없음. 아래 타당성 문제 존재 |

서버 de3abd7만 읽으면 v2가 신형 포트와 불일치한다. **최신 GitHub는 구형 predictor 사본으로 연결을 되돌린 상태**다. 따라서 ‘최신 v2가 아직 그대로 깨졌다’도, ‘1024 통합이 끝났다’도 둘 다 틀리다.

### Bayes 구조의 남은 문제

- RMCM oracle는 4×4 평면 패치의 회전과 원형 위치 이동을 같은 θ로 결합한 synthetic grid 모델이다. 보정된 카메라 투영과 동치가 아니다.
- GT는 `2*acos(abs(q_rel.w))`로 축·방향을 버린 0..π 회전 크기다. signed yaw나 full SO(3) 자세 오차가 아니다.
- event builder는 `(1ms bin, source)` 정렬을 한다. 같은 bin 안 실제 timestamp 순서 역전이 생길 수 있어 causal 추정기 평가 전 입력 계약을 확인해야 한다.
- 1024판 FSM은 매 event마다 diffuse1024 + likelihood 약2048 cycle에 기타 절차를 더한다. **3천 cycle 이상**은 코드상 하한 추정이며 측정된 처리율이 아니다.
- 구형 v2는 predictor 쪽 pending/source와 AER쪽 큐가 다르고, arrival에 최신 완료 estimate를 붙인다. 이 자체가 비인과인 것은 아니지만 pose age·추정 샘플링·손실의 계약이 없다.
- 24.4°/25.3° 등의 평균은 전체 event 평균이 아니라 **각 patch 마지막10% 평균을 다시 patch 평균**한 지표다. float/fixed는 eps도 달라 quantization-only 효과가 아니다.
- RobotEvt35.2°/91.8°는 6개4×4patch의 문서 결과이며, 한 patch는22events. 이번 접근 가능한 data root와 서버 예상 위치에서 원본/변환 trace를 못 찾았다. 로봇팔 손목의 회전 명령이 광학 중심의 병진0을 보장하지도 않는다.

### 9/22 contrast의 10.7°는 현재 성과로 채택하기 어렵다

문서에는 global17.8°/75.6°, radius30–32에서10.7°/59.4°, radius38에서15.1°/145.2°로 악화했다고 기록됐다. 하지만 **수치 보고가 있다는 것과 물리적으로 유효한 모션 추정이라는 것은 다르다.**

코드는 window 전체 event에 **같은 θ의 동일 rigid transform**을 적용하고 `Σcount²`를 비교한다. event별 timestamp나 후보 각속도로 서로 다른 시각을 같은 기준시각에 되돌리지 않는다. 연속 좌표에서 동일 rigid 변환은 점들 사이 거리/겹침을 보존하므로, 후보별 concentration 차이는 주로 **정수 grid 반올림 충돌**에서 생길 수 있다. 독립 코드 리뷰도 같은 우려를 확인했다. 이는 새로운 실측이 아니라 수학·코드 구조에서 도출한 타당성 문제다.

또한 같은20위치에서 radius를 선택했고 별도 held-out 결과·committed sweep 실행기·raw 결과를 찾지 못했다. GT는 score에 직접 유입되지 않지만 tuning/평가 선택에 사용됐다. local radius30이면 첫window1024후61후보이므로 ‘매번1024전수 비용’이라는 설명도 정확하지 않다.

**권고: 이 10.7°를 최종 개선 성과나 RTL화 근거로 사용하지 말고 보류.** 시간 의존 warp/기하/오라클/고정 baseline/독립평가를 정리하기 전 대규모 이식은 낭비 위험이 크다. 알고리즘 자체의 contrast-max 원리가 잘못됐다는 뜻은 아니다. 현재 코드가 그 원리를 충분히 구현하지 못했다는 지적이다.

## 7. 실제 PPA는 어디까지 있나

### 서버에서 원본 보고서를 확인한 stage2 이전 endpoint

Genus23.14, demo45 slow library, **보고서 실제 PVT 0.9V·125°C**, 5ns/200MHz, uncertainty100ps, enclosed wireload, vectorless 조건이다. library 이름의 vdd1v0만 보고 실제1.0V라고 쓰지 않는다.

| top 범주 | 셀 수 | 합성 cell area μm² | vectorless 총전력 mW | setup slack |
|---|---:|---:|---:|---:|
| 4×4 K1 d32 | 28,384 | 76,750.255 | 0.817967 | 0ps MET |
| 4×4 K4 d8/bank | 31,689 | 83,576.848 | 0.915804 | 0ps MET |
| 4×4 K8 direct | 45,373 | 102,574.333 | 0.886469 | 0ps MET |
| 4×4 K2 d32/bank | 36,451 | 103,628.326 | 0.841232 | 0ps MET |
| 4×4 K1 d128 | 66,504 | 177,569.239 | 0.840814 | 0ps MET |
| 8×8 K1 | 79,688 | 215,929.925 | 2.562000 | 0ps MET |

여섯 보고서 모두 확인됐다. **모두 여유0**이며 post-route/hold/실사용 전력/energy per event는 아니다. 출력 port 수와 FIFO 용량이 달라 면적만으로 winner를 정할 수 없다. 9/11 16×16 central path나1024 Bayes의 PPA로 사용 금지.

서버 main의 별도 구형 RMCM+SRAM-interface v1은 cell area35,110.746μm², vectorless0.523304mW, slack+1819ps 기록이 있다. 제한적 LUT 매핑이라 general affine과 기능이 다르다. FF map을 외부 SRAM으로 빼 줄어든 logic area를 전체 칩 memory 포함 절감으로 포장하면 안 된다.

1차 polarity AER에는 별도 Innovus P&R 자료가 있다(3.5ns, area1254.114μm², setup+0.454ns/hold+0.167ns, vectorless0.10738887mW). 이는 **1차 작은 AER**의 물리 결과이며 2차 world path의 물리 완료가 아니다.

## 8. 3차 Q&A가 바꾸는 우선순위

전문 검토는 [QNA3_REVIEW_KO.md](QNA3_REVIEW_KO.md)에 timestamp와 함께 정리했다.

- 핵심은 AER 비효율 분석·개선과 센서 관측의 안정적인 world mapping이다. 회전속도 추정 그 자체가 주목적이라는 해석은 맞지 않는다.
- 같은 대상이 같은 world 위치에 모이는 결과를 보여야 한다. 저장값은 자유: count/time surface 등을 선택해 이유를 설명한다.
- Q&A는 센서960×720, **렌즈 초점거리6mm**, frame/group timestamp 방식을 설명한다. 아직 DVS 원본 전체 decoding으로 확인한 것은 아니다. UZH240×180의 event별 timestamp 조건을 그대로 가져오면 안 된다.
- 제공 촬영은 optical-center 고정 순수회전만이 아니다. 회전축 offset이 있으므로 finite-depth 장면에서 translation/parallax 한계를 명시해야 한다. 그렇다고 갑자기 fullSLAM이 필수라고 확대하지 않는다.
- 카메라 공전이 RMCM의 평면 원호 pixel mapping을 정당화한다는 최신 §138의 해석은 성립하지 않는다.
- 발생 시각 보존은 유효하지만 실제 링크에 태그를 모두 보내는 비용과 내부 추적 metadata를 구분해야 한다. 비트/이벤트를 포함해 timestamp overhead와 시간 정밀도 trade-off를 평가한다.
- 기존 ERP512×256 시험 map은 새960×720 sensor보다 셀 수가 작다. **기존 시험 해상도를 최종 과제의 n×m≪N×M 충족으로 자동 승격할 수 없다.** 최종 센서 범위/crop과 world coverage·angular resolution을 따로 정의해야 한다.

공식 신규 SDK·DVS 두 종류·셋업 PPT를 이 감사 폴더에 내려받았다. 9/22 자료(1)/(2)의 ZIP은 **동일 hash**다. 아직 전체 DVS decoding·부하·pose estimation을 실행하지 않았다. 원본 보유와 실제 검증 완료를 구분한다.

## 9. 이제 해야 할 일 — 권고 순서

### 1순위: 기준 소스와 시스템 경계 고정

- GitHub stage2 `ce9ccc31`, GitHub main `ecb6c256`, 우리9/14개선 archive를 각각 고정한다. 서버/Windows의 낡은 설명을 현재자료처럼 사용하지 않는다.
- **권고 주경로는 stage2의 occurrence-aware region/shared-transform 인프라 + 검증된 구면 oracle.** ERP 병렬 변환은 정확 계산 기준/대안으로 유지. Bayes/contrast는 별도 연구 후보로 격리한다. 이것은 이번 감사의 기술 권고이지 사용자의 최종 채택 기록이 아니다.
- 제품 경계를 정한다: (A) 센서 내부 병렬 pixel→AER를 새로 설계하거나, (B) 이미 전송된 DELTA/DAVIS stream의 후단을 설계. 두 경계의 source loss와PPA는 섞지 않는다.

### 2순위: 제공 DELTA 입력을 정확히 이해

- SDK로 `.dvs` header/column/group/frame-end를 확인하고, 고정 원본 hash에 묶인 canonical event/frame 기록을 만든다.
- timestamp 종류·해상도·프레임 경계·ON/OFF·동일픽셀 반복·빈프레임/overflow를 검증한다. 원본에 없는 개별 발생시각을 임의 복원하지 않는다.
- event/frame/bit 보존과 평균·burst 부하를 측정한다. 아직 안 한240×180 대규모 RTL 반복보다 이 작업을 우선한다.

### 3순위: world mapping의 뜻을 확정하고 작은 폐루프 검증

- 이상적 fixed-center rotation은 calibrated ray+SO(3) 구면 oracle로 확인.
- 공식 orbital촬영은 실제 offset·scene plane/depth 가정과 오차를 명시. 축/거리 단위·K/왜곡 미확정 항목은 필요한 범위에서 확보한다.
- 우선 supplied/reference pose로 정적 막대/edge가 지도 같은 위치에 누적되는지 확인한다. pose estimation 성능과 mapper 성능을 분리한다.
- 8×8 local affine과 exact mapper를 같은 최종 grid·시야·pose 범위에서 다시 비교한다. 기존8×8PASS를960×720/새lens에 그대로 적용하지 않는다.

### 4순위: end-to-end 시간·대역폭·지도품질을 함께 닫기

- 기존16×16sharedpath에 map-writer를 연결하는 데 필요한 최소 시험을 설계한다. 발생→accept→drop→transform→write를 동일 event 기준으로 추적.
- pose publication/oldtag backlog, reset, wrap, backpressure, samecellnewer/equal/older, partialedge를 유지한다.
- payload+timestamp+pose/control traffic을 포함한 link비용, loss, latency/p99, bankskew, mapsharpness/coordinateerror를 함께 기록한다.
- K복제나buffer증설은 실제 이 단계 병목이 측정된 다음 선택한다. 기존 UZH 평균부하만 보면 공유engine으로 충분할 가능성이 있지만 DELTA는 미측정이다.

### 5순위: 추정/feedback은 물리·인과 계약을 갖춘 후보만 추가

- Bayes를 쓸 경우 scalar θ가 실제 어떤축/부호인지 정의, chronological input, poseage·sampleloss·confidence/fallback을 규정한다.
- contrast를 계속 볼 경우 event시각별 상대warp와 평가용GT 분리, constant/lastpose/IMU또는suppliedpose 기준을 만들고 held-out 검증한다. 현10.7°를 목표로 맞추지 않는다.
- 요구가 rotation 추정 자체를 강제하지 않는 만큼, 여기 때문에 주경로 완성을 늦추지 않는 것이 합리적이다.

### 6순위: 마지막에 맞는 PPA/확장 검증

- 선택한 동일 top·동일memory경계·동일inputload로 Genus/STA, 가능한 SRAMmacro모델, 후속P&R. 1차PNR을2차에복사하지 않는다.
- 실제240×180또는최종규모fullparalleltiling/partialedge/merge입력전체를 완성한다. 960×720전체를의무라고단정하지말고최종범위와확장논증을구분한다.
- logicalbits/genericcells/합성면적/vectorlesspower/활동기반power/postroute결과를 각각 표기한다.

## 10. 남아 있는 불확실성과 공유할 때의 표현

**확인됨:** 1차 결과 보존, 구면 mapping RTL·9/14 개선, stage2 실제 기하/시간축 감사와 16×16 source, 서버 6종 합성 원본, Bayes 두 규모 source, 9/22 후속 Python, 전체 Q&A 전사와 공식 신규 자료 확보.

**미확인/미완료:** 최신 v2 회귀 실행 receipt, contrast 20위치 raw sweep 명령/결과, RobotEvt 원본 보존 위치, 새 DELTA 전구간 분석, world geometry의 공식 촬영 동일 조건 실증, 새 16×16/1024/full-frame 물리 PPA, 팀의 단일 최종 채택/최종 제출 상태.

접근 가능한 기록을 모두 합친 **가장 정확한 한 문장**:

> AER·구면 좌표 변환·영역별 공유 변환·자세 추정 후보는 각각 상당 부분 구현돼 있고 일부는 RTL/합성까지 검증됐다. 그러나 서로 다른 기하와 시간축·메모리 경계를 사용하므로, 최신 공식 데이터에 맞춘 하나의 통합 시스템으로 확정하기 전 계약 정합과 end-to-end 검증이 필요하다.

## 11. 근거 찾아보기

- 본 보고서: 최신 통합 해석. 초기 worker 보고는 이후 GitHub 발견으로 일부 수정됐다.
- `QNA3_REVIEW_KO.md`: Q&A 전사/화면/공식PPT 대조, 시간표.
- `github-stage2-head/progress.md` §111–123 및 `STAGE2_*`: 실제기하,시간축정정,지역별affine,공유table,16×16.
- `github-ganghee-head/progress.md` §131–138, `rtl/bayes_filter*.v`, `scripts/rotation_estimate_model.py`: Bayes/contrast 최신상태.
- `server/codex-stage2/syn/reports/stage2/`: 이번 확인한6종원본area/timing/power.
- `server/redred/progress.md`, `server/TEAM_PROGRESS.md`: 서버9/20사본, 최신GitHub와구분.
- `worker-reports/`: 분업별 상세 경로/소스줄. `README.md`의 정정 우선순위를 읽을 것.
- `official/inspected/archive-inventory.json`, `MANIFEST.json`: 출처·파일hash·archive목록.

작업 주체: 사용자는 ‘현재 Git·서버·로컬·Q&A를 모두 확인해 현황과 다음 일을 정리’하도록 요청했다. 이번 자료 수집·자동 전사·코드 감사·기술 권고는 에이전트가 수행했다. 이를 사용자의 과거 설계 판단이나 기존 구현 성과로 소급하지 않는다.
