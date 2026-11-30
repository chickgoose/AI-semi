# 2026-09-25 AI-SEMI 전체 점검 인계본

먼저 읽을 파일:

1. **PROJECT_STATUS_KO.md / 프로젝트_현황_전체.txt** — Git·서버·로컬 종합 현황과 다음 작업.
2. **QNA3_REVIEW_KO.md / 3차_QnA_검토.txt** — 전체 녹음 전사 대조, 영상/PPT 확인, 요구사항과 해석 구분.
3. **MANIFEST.json** — 이번 수집본 hash, 출처별 정확한 refs·시각.

## 자료 폴더

- `github-stage2-head`: GitHub `codex/ai-semi-stage2` ce9ccc31 (9/11), 16×16/shared-affine 최신 계열.
- `github-ganghee-head`: GitHub main ecb6c256 (9/22), Bayes/soft-commit/contrast 계열.
- `server`: 실제 서버9/20·9/10 사본, 팀 현황, 원본 Genus 리포트. GitHub 최신본과 다르다.
- `prior-results`: 우리9/14 ERP 개선 보고서/재현 archive와 predictor 결과·source/evidence 묶음.
- `official`: 공식 SDK, DVS ZIP, 회전 셋업 PPT, 다운로드 당시 공지 HTML/문서 추출물. SDK 실행/설치하지 않음.
- `audio-pass1`, `audio-pass2`: 전체 오디오 자동 전사 두 번. **인증 축어록 아님**. 2차를 우선하고 Q&A 검토본의 불확실성 표시를 읽을 것.
- `video-frames`: 원 녹화의 선정 시각 화면. 동영상 전체나 오디오 원본은 중복 복사하지 않음.
- `worker-reports`: 여덟 worker의 감사 중간 결과. 최신 정정을 적은 README를 먼저 읽을 것.
- `*.bundle`: Git 이력 보존용. 최신 코드로 기존 worktree에 자동 병합하지 말 것.

이 폴더를 통째로 별도 Windows 하위 폴더에 복사했다. 기존 개발 경로·브랜치·서버 파일·Windows 원본을 이동하거나 덮어쓰지 않았다. Windows 사본의 최신성은 이 보고서 날짜 기준이다.

범위: 프로젝트 코드와 검증 자료만. 개인 면담·자소서 내용은 포함하지 않는다. 이번 감사가 새 RTL 구현이나 최종 후보 채택을 뜻하지 않는다.
