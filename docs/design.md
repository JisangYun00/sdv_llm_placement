# 설계 결정

결정과 그 이유만 다룸. 연구 질문과 지표는 [protocol.md](protocol.md).

## 확정 (코드에 반영됨)

| 항목 | 결정 | 이유 |
|---|---|---|
| 기반 코드 | `archive/SDV_Experiment_Kit_v0_5`의 데이터셋, 검증, 채점, 차량 모사, 계측, 모델 호출을 옮김 | 이미 테스트된 부분을 다시 만들지 않음 |
| 폴더 구조 | `core`(순수 규칙) / `service`, `vehicle`(각 실행 주체) / `experiment`(조립) / `analysis`(로그 읽기) | `virtual_zonal_architecture`의 core·장치 분리 방식. 규칙은 하드웨어 없이 테스트됨 |
| 차량 SW 독립 | `vehicle/`은 `service/`를 import하지 않음 (테스트로 검사) | 차량 SW가 LLM을 기다리지 않는다는 연구 전제를 코드 구조로 고정 |
| 아키텍처 이름 | `baseline / local / cloud / selective / parallel` 문자열. 숫자 ID 안 씀 | v0.5(`1~4`)와 개요서(`A0~A4`)의 번호가 서로 달라 로그가 섞일 위험 |
| 아키텍처 표 | `core/plan.py`의 `ARCHITECTURE_USES` 한 곳. Local·Cloud 사용 여부를 여기서만 판단 | Ollama 정지 여부, 설정 확인, 호출 경로가 같은 표를 봄 |
| 명령 스키마 | 데이터셋 v1.0의 목표값 명령, 응답 유형 5종(execute/query/clarify/reject/no_change) 유지 | 96개 시나리오와 채점기가 이미 검증됨. 목표값 명령은 반복 적용해도 결과가 같음 |
| Selective | Local 우선, 시간 예산 안에 쓸 수 있는 답이 없으면 Cloud가 직접 답함 | 개요서 7.4. v0.5의 "Local이 경로 판단 → Cloud 조언 → Local 최종"보다 단순하고 설명하기 쉬움 |
| Selective 전환 조건 | 시간 초과, 통신 오류, JSON 오류, 형식 오류 | 거부·추가 질문은 정상 답이므로 넘기지 않음 (개요서 7.4) |
| Parallel 일치 판정 | 키 순서와 명령 순서를 무시하고 비교 | v0.5는 키 순서까지 비교해 같은 답도 불일치로 보고 재판단 호출을 추가했음 |
| 프롬프트 | v0.5 `prefix_v2` 하나만. 시스템 부분은 모든 요청에서 같은 바이트 | Provider 프롬프트 캐시 재사용. 쓰지 않는 모드 제거 |
| 시간 | 모든 시각은 `time.monotonic_ns()`. 프로세스 간에도 같은 시계 | 요청, 주기 태스크, 자원 로그를 같은 기준으로 겹쳐 분석 |
| 재현성 | plan에 설정·코드·데이터셋 해시. 다르면 실행 거부 | 설정이 섞인 결과를 같은 비교표에 넣지 않음 |
| 설정 형식 | JSON | Jetson Python 3.8에서 추가 설치 없이 읽음 |
| Python | 3.8 문법 (`ruff.toml`, 테스트로 검사) | Jetson이 3.8.10 (2026-12-02 재확인) |
| Ollama 버전 | 0.40.17 고정 | 0.40.18부터 JetPack 5 GPU 빌드 없음. 업그레이드하면 CPU로만 추론 ([measurements.md](measurements.md)) |

## 잠정 (예비 실험 후 확정)

| 항목 | 현재 값 | 바꿀 곳 |
|---|---|---|
| 주기 태스크 | 20 ms 주기, Deadline 20 ms, 연산량 미정 | `configs/experiment.json` |
| 배경 부하 | `low` 0건/s, `high` 미정. CPU 계산만 함 | `configs/experiment.json`, `vehicle/workload.py` |
| 요청 | 60건, 10초 간격, 기한 단일·복합 미정 | `configs/experiment.json` |
| Cloud 호출 | Claude CLI 기본. Anthropic API, Groq, OpenAI 선택 가능 | `cloud_provider` |
| Parallel 불일치 | Local 재판단 (`local_judge`) | `parallel_policy` |

## 미정

- **Selective 시간 예산** (`selective_local_budget_ms`): 전체 기한 중 Local에 줄 시간. 예비 호출의 Local 응답시간을 보고 정함
- **Cloud 호출 방식**: Claude CLI는 요청마다 새 프로세스를 띄워 Jetson CPU를 씀. HTTP API는 가벼우나 과금. Cloud 조건의 차량 SW 영향 비교에 영향을 줌
- **배경 부하의 메모리 사용**: 지금 배경 작업은 CPU 계산만 함. 공유 DRAM 경합을 보려면 메모리 대역폭을 쓰는 작업이 필요
- **"해석 불가"를 Local이 명시하는 방법**: 개요서 7.4의 전환 조건 후보. 현재 응답 스키마에 해당 필드가 없음
- **반복 횟수**: 1회 80분 기준으로 일정에 맞춰 결정

## 알려진 한계

- Local 시간 초과 후에도 Ollama 서버의 추론은 계속될 수 있음. 클라이언트 타임아웃은 GPU 작업을 취소하지 않음
- Local과 Cloud 모델이 달라 배치 위치만의 효과로 해석할 수 없음
- Claude CLI는 temperature, max_tokens를 직접 지정할 수 없음
- Jetson(Python 3.8.10)에서 테스트, 모의 실행, Local 예비 호출 6건까지 확인. Cloud 호출과 본 실험 조건 실행은 아직 안 함

## v0.5에서 옮기지 않은 것

| v0.5 | 이유 | 필요하면 |
|---|---|---|
| `h1_analysis.py`, `freeze.py`, `h1_criteria.json` | 개요서는 H1 판정 대신 RQ1~3 비교. plan 해시가 설정 고정을 대신함 | 판정 기준을 정하면 `analysis/`에 추가 |
| Selective route → advice → final | 개요서의 Fallback 방식으로 교체 | archive 참고 |
| `network_check.py` (RQ4) | 선택 범위 | `experiment/`에 하위 명령으로 추가 |
| `demo.py`, `gpio_check.py` (음성·차량 상태 LED) | 기존 시연은 옮기지 않음 | 별도 `demo/`에서 브라우저 버튼과 Local·Cloud 호출 표시등 사용 |
| `probe.py`, `config_check.py`, `budget.py` | `live_check`가 빈 설정을 모두 알려 줌. 장비 정보는 `hardware`에 직접 기록 | |
| CPU affinity 정책 (v0.3) | 선택 범위 | `vehicle/tasks.py`, `experiment/ollama.py` |
| 프롬프트 모드 `full_v1`, `compact_v1` | 기본값 `prefix_v2`만 사용 | |
