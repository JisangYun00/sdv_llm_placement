# sdv_llm_placement

SDV 중앙 HPC 환경에서 차량 내 LLM 서비스를 **어디에 배치할지(Local / Cloud / Selective Hybrid)** 비교하는 실험 레포.

Jetson AGX Orin을 차량 중앙 컴퓨터로 두고, 기존 차량 소프트웨어(주기 태스크, 배경 부하)와 LLM 서비스를 함께 실행해 측정함.

- 자연어 차량 명령의 처리 성공률과 응답시간
- LLM 추론이 기존 차량 주기 태스크에 주는 영향 (응답시간, Jitter, Deadline Miss)
- 차량 SW 부하에 따른 아키텍처별 성능 변화

특정 아키텍처의 우수성 입증이 아니라 아키텍처별 Trade-off와 적용 조건 분석이 목표.

Python 3.8 이상. 외부 패키지는 `jsonschema` 하나 (`requirements.txt`).

| 문서 | 내용 |
|---|---|
| [docs/protocol.md](docs/protocol.md) | 연구 질문, 비교 조건, 지표, 실험 절차 |
| [docs/design.md](docs/design.md) | 설계 결정과 이유, 미정 항목 |
| [docs/progress.md](docs/progress.md) | 한 것과 할 것 |
| [docs/measurements.md](docs/measurements.md) | 날짜별 실측값 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 담당, 브랜치, 폴더·코드 규칙 |

## 실행

```bash
bringup/setup.sh                       # .venv 준비 + 전체 테스트

# 하드웨어·모델 없이 전체 흐름 확인 (정답을 그대로 돌려주는 모의 응답, 연구 결과 아님)
bringup/experiment.sh mock --out /tmp/mock
python3 -m analysis /tmp/mock

# Jetson 실측
python3 -m vehicle --iterations 1000 --rate 100           # 차량 SW 부하 보정 (LLM 없음)
python3 -m service --architecture local --count 3         # LLM 예비 호출 (데이터셋 채점)
python3 -m service --architecture cloud --text "에어컨 켜줘"  # 직접 입력 (검증만)
bringup/experiment.sh plan                                # results/plan.json 생성
bringup/experiment.sh batch --apply                       # 전체 조건 순서대로 실행
python3 -m analysis results/                              # 비교표 생성
```

- 설정은 `configs/experiment.json`. `null`은 예비 실험 후 채울 값. 채우지 않으면 `run`과 `batch`가 시작하지 않음
- `batch --apply`는 조건마다 sudo로 `ollama.service`를 멈추거나 재시작하고, 끝나면 원래 상태로 되돌림
- plan은 설정·코드·데이터셋 해시를 담음. 하나라도 바뀌면 실행을 막음. 새 plan은 새 results 폴더에

## 버튼 시연

`bash bringup/demo.sh --mock`으로 버튼과 모의 차량 상태를 확인할 수 있습니다. Jetson 실시간 호출 화면, 데스크톱·Jetson 캡처, RGB 배선은 [시연 안내](docs/demo.md)를 참고하세요.

## 동작 약속

- **비교 조건:** `baseline`(LLM 없음), `local`, `cloud`, `selective` × 부하 `low`, `high` = 필수 8조건. `parallel`은 선택
- **같은 입력:** 모든 아키텍처가 같은 프롬프트, 같은 요청 순서, 같은 도착 시각을 받음. 모델에는 정답을 보내지 않음
- **같은 검증:** 응답은 아키텍처와 무관하게 `core/command.py`의 같은 규칙으로 검증. 명령은 전부 반영되거나 하나도 반영되지 않음
- **Selective:** Local 먼저 호출. Local이 시간 예산(`selective_local_budget_ms`) 안에 쓸 수 있는 답을 못 내면(시간 초과, 통신 오류, JSON·형식 오류) Cloud로 넘김. 거부나 추가 질문도 정상 답이라 넘기지 않음
- **차량 SW 독립:** 주기 태스크와 배경 부하는 별도 프로세스. LLM 응답을 기다리지 않음
- **성공 판정:** 기대 결과와 같고 기한 안에 끝난 요청만 성공. 실패와 시간 초과도 분모에 포함
- **Cloud 예산:** 호출 전에 예상 토큰을 예약하고, 한도에 걸리면 그 조건을 미완료로 멈춤

## 구조

```text
bringup/              사용자 진입점
  setup.sh              .venv 준비, 테스트
  experiment.sh         환경 확인 → python3 -m experiment
core/                 판단 규칙과 계산. 실행 중 I/O 없음
  plan.py               아키텍처 표, 요청 표본 추출, 조건 순서
  prompt.py             모델에 보내는 프롬프트 (모든 아키텍처 공통)
  command.py            응답 형식 검사와 명령 검증: 상태를 바꾸는 유일한 규칙
  metrics.py            로그 레코드 → 지표 (P99, Deadline Miss, 성공률, 자원)
service/              LLM 서비스 (정준홍)
  backends.py           Ollama, Cloud HTTP API 호출과 호출 로그
  claude_cli.py         Claude CLI 호출 (구독 로그인)
  manager.py            Service Manager: 아키텍처별 호출 경로, Selective 전환
  quota.py              Cloud 사용량 예약 장부
  __main__.py           예비 호출과 직접 입력 콘솔
vehicle/              차량 SW 모사 (윤지상)
  workload.py           주기 작업과 배경 작업의 계산
  tasks.py              고정 주기 실행, 시각 기록
  __main__.py           부하 보정용 단독 실행
experiment/           실험 실행 (공동)
  runner.py             조건 하나: 차량·감시 프로세스 + 요청 재생 + 로그
  monitor.py            /proc, tegrastats 수집
  ollama.py             Ollama 서비스 확인과 임시 설정
  config.py             설정 로드, 해시, 실측 전 확인
  __main__.py           plan / run / batch / mock
analysis/             결과 폴더 → summary.json, run_metrics.csv, condition_metrics.csv
dataset/              시나리오 96개와 기준 채점기 (v1.0, 해시 고정, 수정 금지)
configs/experiment.json
tests/                경계 검사, 규칙·서비스 단위 시험, 모의 전체 실행
docs/                 protocol.md, design.md
```

의존 방향: `experiment` → `service`, `vehicle` → `core` → `dataset`. `analysis` → `core`.

- `core/`는 소켓·프로세스·파일·시계를 쓰지 않음
- `vehicle/`은 `service/`를 import하지 않음. 차량 SW가 LLM을 기다리지 않는다는 연구 전제를 코드로 고정
- `service/`는 `vehicle/`, `experiment/`를 import하지 않음
- `tests/test_architecture.py`가 위 규칙을 검사

## 요청 하나의 흐름

```text
experiment/runner.py      도착 시각까지 대기 → request()
service/manager.py        handle(): 아키텍처에 따라 Local / Cloud 호출, Selective면 실패 시 Cloud
service/backends.py       Models.call(): core/prompt.py로 프롬프트 생성 → 호출 → calls.jsonl 기록
core/command.py           shape() → validate(): 형식, 허용 기능, 값 범위, 상태 제약
dataset/validate_dataset  evaluate(): 기대 결과와 비교, 기한 안일 때만 상태 반영
experiment/runner.py      requests.jsonl 한 줄 기록
```

그동안 `vehicle/tasks.py`는 별도 프로세스에서 `periodic.jsonl`, `background_*.jsonl`을, `experiment/monitor.py`는 `resources.jsonl`, `tegrastats.jsonl`을 기록함.

## 코드 읽는 순서

1. 이 README, [docs/protocol.md](docs/protocol.md)
2. `tests/test_experiment.py`: 모의 전체 실행으로 본 동작
3. `core/plan.py` → `core/prompt.py` → `core/command.py` → `core/metrics.py`
4. `service/manager.py` → `service/backends.py`
5. `vehicle/tasks.py` → `vehicle/workload.py`
6. `experiment/__main__.py` → `experiment/runner.py`
7. `analysis/__main__.py`

## 이전 코드

`../archive/`에 보관 (git 미포함).

- `SDV_Experiment_Kit_v0_5`: 이 레포의 기반. 데이터셋, 검증, 채점, 차량 모사, 계측, 모델 호출을 옮김
- `SDV_Experiment_Kit_v0_3`: CPU 코어 분리 비교 설계 (30조건). 옮긴 코드 없음

옮기지 않은 v0.5 기능과 이유는 [docs/design.md](docs/design.md) 참고.

## Codex CLI 예비실험 (dev)

[설치 및 실행 안내](docs/codex_backend.md). 본 실험 전에 모델, 버전, 사용량 및 안전 옵션 검증 필요.

## 연구용 실행 및 수치 보고서 (dev v5)

기존 v4 기능 진단과 별도로 고정 Smoke/Core/Full/Offline 데이터셋을 실행하고 사진 촬영용 TXT와 CSV/JSON을 저장한다. 그래프와 ZIP은 자동 생성하지 않는다. 자세한 사용법 및 측정 한계는 [docs/research_v5.md](docs/research_v5.md)를 참조.
