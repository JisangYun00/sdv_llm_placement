# Codex CLI 예비실험 (dev)

- 기존 Claude, Groq, OpenAI, Anthropic 경로 보존. dev 기본 cloud_provider만 codex_cli로 변경.
- Jetson 설치 경로 `~/sdv-tools/codex/codex`. 이미 설치되어 있다면 재설치 불필요.
- 실제 인증 위치는 현재 `CODEX_HOME` 또는 CLI 기본값. 기존 개인 로그인 유지, Claude 인증 변경 없음. 공유 장비이므로 본인 계정인지 확인, 반환 전 본인 Codex 로그아웃 및 개인 자료 정리. 인증 파일 커밋 금지.
- Jetson 프로젝트 루트에서 `bash bringup/check_env.sh` (추론 없음), `bash bringup/pilot.sh local`, `bash bringup/pilot.sh codex` (실제 구독 사용량 차감 가능, 1회 호출).
- 특정 모델을 지정할 경우 `bash bringup/pilot.sh codex --model MODEL_ID`. 미지정 시 CLI 기본 모델 사용; 실제 모델 ID 확정 전 본 실험 금지.
- Codex 파일 접근/도구 최소화: 임시 작업 폴더, read-only, 승인 never, 사용자 설정 무시, ephemeral, 웹 검색/쉘/MCP 제한, 도구 활동 이벤트 감지 시 응답 폐기. 관리형 설정이나 CLI 버전에 따른 차이 가능. 보안 격리 보장 아님. 옵션 오류 시 자동 완화하지 않음.
- 공통 system/user 내용을 하나의 CLI 프롬프트로 이어 전달. HTTP/Ollama와 역할 채널 및 Codex 자체 지시문은 다를 수 있음. 연구 한계로 명시.
- `results/codex_pilot/`에 예비실험 설정, `pilot/` 호출 로그, 자체 quota 장부 생성. 하루 최대 3회 및 1회 10000토큰 예약이라는 내부 안전 상한(공식 구독 한도 아님). 실패 호출도 예약 유지. 이 장부는 다른 결과 경로/다른 프로그램의 사용량을 알지 못함. 사용량 초과는 재시도 금지. 자동 추가 결제는 코드에서 요청하지 않지만 계정의 크레딧 정책까지 보장하지 않음.
- 모델명, CLI 버전, 실제 공급자 사용 한도, Deadline, 차량 SW 부하 등은 예비실험 후 확정. pilot_confirmed=false 유지. 본 실험 기본 8조건 및 Selective/Parallel 로직 유지. 10조건 변경은 별도 협의.
- `python -m unittest discover -s tests -v` (Windows에서 fcntl 의존 테스트가 실패할 경우 Jetson에서 전체 실행), `bash bringup/experiment.sh mock --out /tmp/sdv_mock_codex` (새 경로 사용). 신규 테스트는 모의 subprocess를 사용하므로 구독 사용량 없음.

## v2 (Codex CLI 0.173.0)

- 실행별 기능 제한에 code_mode/host, skill_search, multi_agent 등을 추가. 제거된 feature는 설정하지 않음. CLI 자체 지시와 도구 노출은 완전히 제거된다고 보장하지 않음.
- `error` item은 CLI 오류로 별도 분류하고 `todo_list`를 포함한 실제 도구/계획 활동은 계속 폐기. 미확인 이벤트도 차단.
- 실패한 호출의 `usage` (공급자 보고값이 있을 때만) 및 `codex_diagnostics`를 호출 로그에 보존. 이벤트 이름만 기록하고 도구 인자/출력이나 stderr 원문은 보존하지 않음.
- 프롬프트에 도구 사용 금지 문구 추가. 이전 v1 예비실험과 분리하고 본 실험 전 프롬프트/모델 고정 필요.
- `python -m service.codex_diagnostic`으로 최근 호출 로그의 오류, 이벤트 종류, 토큰 확인. 실제 AI 호출 없음.

## v3 예비실험 진단

- `bash bringup/pilot.sh codex`는 진단용 1회 호출. 도구/미확인 이벤트, 실패 턴, 인증/한도/네트워크/권한 오류는 차단. 프로세스 정상 종료, 완료 턴 1개, 마지막 agent_message와 출력 JSON 일치 조건에서만 일부 비치명적 item 오류를 기록하고 검증기로 전달. 미분류 오류도 이 조건에서만 진단용으로 허용하며 본 실험 결과로 사용 금지. `--strict`는 기존 엄격 검사. `pilot_confirmed=true`에서는 예외 허용하지 않음.
- 오류 유형 및 메시지 SHA-256 일부를 기록하고 원문/인증 정보는 저장하지 않음. `python -m service.codex_diagnostic --limit 5`는 최근 로그를 조회.
- 자체 기본 예산: 24시간 3회/60000토큰, 호출당 20000토큰 예약. 기존 장부 유지. 변경이 필요하면 `--daily-tokens`, `--daily-calls`, `--reserve-tokens`로 명시. 실제 구독 한도 아님. 재시도 및 자동 결제 요청 없음.

## v4 통합 예비실험

- `bash bringup/architecture_pilot.sh` : Jetson에서 10조건 mock 및 별도 fallback probe. 실제 LLM 호출 없음.
- `bash bringup/architecture_pilot.sh --live` : 10조건 실제 진단, 별도 짧은 local deadline probe 1개. Codex 최대 7회 신규 호출, 재시도 없음. 동일 AI01 사용. 실제 구독 사용량 차감 가능.
- `--architecture selective`, `--architecture parallel`, `--load low`, `--fallback-only`, `--no-fallback-probe`로 부분 재시험 가능.
- 동일한 `results/codex_pilot/cloud_ledger.jsonl` 장부를 유지하며 기본 내부 24시간 예산 20회/400000토큰, 호출당 20000토큰 예약. 공식 구독 한도 아님. `--daily-calls`, `--daily-tokens`, `--reserve-tokens`로 명시 조정 가능. 실제 quota/auth 오류 시 중단.
- Low는 주기 태스크만, High는 기존 배경 작업 100 jobs/s와 1 worker를 임시 사용. 부하 강도, 45초 deadline, 5초 selective budget, 모델 등은 본 실험 확정값 아님.
- 코드와 설정을 분리: `pilot_confirmed=false`, 원본 experiment.json 변경 없음. 기존 Ollama 서비스를 중단하지 않으므로 baseline/cloud에 resident model 영향이 남을 수 있음. 순수 비교 실측으로 사용하지 말 것.
- Code Mode Host로 분류된 오류만 정상 종료, 최종 JSON 일치, 미확인/도구 이벤트 없음 등의 조건에서 진단용으로 허용. 다른 오류 및 본 실험에서는 기존 차단 유지.
- 결과 `results/architecture_pilot/<run-id>/summary.json` 및 조건별 호출/요청/주기 태스크/자원 로그. 병렬 실제 overlap과 selective local-only 유지/전환을 따로 확인.
