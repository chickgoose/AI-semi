# Worldmap 구현·실험 패키지

먼저 [최종 판정 보고서](../docs/research/worldmap_implementation_results_20260909.md)를 읽는다.
실행 위치는 저장소 root. Python standard library만 사용한다.
팀 공유용 경로는 모두 상대 경로이며, 과거 실행 receipt의 절대 경로는 당시 환경 기록이다.

## 코드 찾기

- `worldmap/geometry.py`: 공통 좌표 모델/finite oracle.
- `worldmap/erp_constants.py`: Python·RTL ERP 경계 상수의 공통 생성 정의.
- `rtl/worldmap/wm_rotate_ray.sv`: supplied pose rotation.
- `rtl/worldmap/wm_rotate_map.sv`: 회전 + 세 mapper 선택 wrapper.
- `rtl/worldmap/wm_erp_mapper.sv`, `wm_octa_mapper.sv`, `wm_cube_mapper.sv`: 실제 mapper RTL.
- `rtl/worldmap/wm_world_count_memory.sv`: count memory/RMW/overflow/초기화.
- `worldmap/perception.py`: fixed/adaptive/dual 국소 gradient 모델. RTL 아님.
- `worldmap/perception_assay.py`: 별도 frozen 평가기.
- `worldmap/workloads.py`, `uzh_workload.py`: 합성 입력과 UZH adapter.
- `tests/worldmap/independent_rtl/`: 별도 구현한 full-width RTL oracle TB.
- `docs/research/worldmap_implementation_contract_20260909.md`: 사전 고정 계약.
- `docs/research/worldmap_geometry_schema_20260909.md`, `worldmap_perception_schema_20260909.json`: 상세 교환 schema.

## 재실행

Python만으로:

```bash
python3 -m unittest discover -s tests/worldmap -p 'test_*.py' -v
python3 -m worldmap.benchmark --output results/worldmap/replay-geometry
python3 -m worldmap.perception_assay --candidate-module worldmap.perception --output results/worldmap/replay-perception.json --pretty
python3 -m worldmap.real_assay --case results/worldmap/uzh-shapes-0100-0200.json --case results/worldmap/uzh-boxes-0100-0200.json --output results/worldmap/replay-real.json
```

출력은 새 이름을 사용한다. Geometry/perception/주요 runner는 기존 결과를 덮어쓰지 않는다.
Tool 의존 테스트는 tool 부재 시 skip일 수 있으므로 **OK 문자열만으로 RTL 검증을 주장하지 않는다.**

RTL 실행에는 Icarus Verilog, generic synthesis에는 Yosys/ABC가 필요하다. 측정 버전은 Icarus12.0, Yosys0.52다. 설치된 도구가 PATH에 있다면:

```bash
python3 -m worldmap.configure_tools --output results/worldmap/my-tools.json
python3 -m worldmap.verify --tools results/worldmap/my-tools.json --output results/worldmap/replay-regression.json
python3 -m worldmap.rtl_screen --tools results/worldmap/my-tools.json --rtl-dir rtl/worldmap --geometry worldmap/geometry.py --output results/worldmap/replay-screen.json
python3 -m worldmap.pipeline_assay --tools results/worldmap/my-tools.json --output results/worldmap/replay-large --profile large
```

분리 설치 도구는 `results/worldmap/tools-original-environment.json` schema에 맞춰 실행 경로·prefix·환경을 지정한다. 원래 환경의 `/tmp` 경로를 다른 PC에서 그대로 사용하지 않는다. 원 receipt에는 local 다운로드/버전 정보가 남아 있다. Python 결과 재현에 서버 PDK는 필요 없다. Generic cells를 같은 값으로 비교하려면 동일 toolchain이 필요하다.

원본 UZH 재생성은 `python3 -m worldmap.uzh_workload --help`를 따른다. 원본 대용량 데이터 파일은 이 패키지에 포함하지 않았다. 보존한 8,749개 ray 사례로 geometry 결과는 다시 계산할 수 있다.

## 판정 및 보존 원칙

ERP는 표본 오차 조건에서 논리 저장 공간 winner, cube는 이번 mapper generic-cell 최소다. 전체45nm PPA winner는 아직 없음. 지각 후보는 fixed 유지. Count map을 brightness panorama라고 부르지 않는다.

```bash
python3 -m worldmap.package_evidence --manifest results/worldmap/evidence-manifest.json --verify
```

`results/worldmap/worldmap-source-evidence-20260909.tar.gz`는 이번 package의 source/결과/문서를 묶은 로컬 스냅샷이다. Git push를 했다는 뜻이 아니다. Tool binaries·대용량 원본 영상·개인 면담 문서는 포함하지 않는다.
