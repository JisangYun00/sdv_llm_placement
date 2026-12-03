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
