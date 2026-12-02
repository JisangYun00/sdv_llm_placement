# 연구 프로토콜

## 연구 질문

| 구분 | 질문 |
|---|---|
| RQ1 | LLM 배치 방식에 따라 명령 처리 성공률과 응답시간은 어떻게 달라지는가? |
| RQ2 | LLM 추론이 기존 차량 SW의 자원 사용과 주기 태스크에 어떤 영향을 주는가? |
| RQ3 | 차량 SW 부하가 늘면 아키텍처별 성능은 어떻게 변하는가? |
| RQ4 (선택) | 네트워크 지연·단절 시 아키텍처별 서비스 가용성은 어떻게 달라지는가? |

## 비교 조건

| 이름 | 동작 | 구분 |
|---|---|---|
| `baseline` | LLM 없이 차량 SW만 실행. Ollama 서비스도 정지 | 필수 |
| `local` | 모든 요청을 Jetson의 Local 모델이 처리 | 필수 |
| `cloud` | 모든 요청을 Cloud 모델이 처리. Ollama 서비스 정지 | 필수 |
| `selective` | Local 우선. 시간 예산 안에 쓸 수 있는 답이 없으면 Cloud | 필수 |
| `parallel` | Local, Cloud 동시 호출. 답이 다르면 Local이 두 답을 보고 재판단 | 선택 |

| 부하 | 내용 |
|---|---|
| `low` | 주기 태스크만 실행 (`background_rate.low = 0`) |
| `high` | 주기 태스크 + 배경 작업 (`background_rate.high` 건/s) |

필수 8조건 × 반복 횟수. 반복마다 요청 순서를 한 번 정하고 모든 아키텍처에 같은 순서를 씀. 조건 실행 순서는 반복마다 섞음.

## 고정하는 것

- Jetson 한 대, 같은 전력 모드·냉각
- 데이터셋 v1.0 (시나리오 96개 중 16개 유형별로 고르게 `questions`개 추출, seed 20261201)
- 프롬프트, 명령 검증, 채점기
- 주기 태스크의 주기·Deadline·연산량, 배경 작업의 연산량
- 요청 간격, 요청별 기한(`deadline_ms`), 측정 시간

Local과 Cloud 모델은 같지 않음. 결과는 배치 위치와 모델 차이가 합쳐진 효과로 해석함.

## 지표

### LLM 서비스 (`requests.jsonl`)

| 지표 | 정의 |
|---|---|
| 성공률 `success_pct` | 기대 결과와 같고 기한 안에 끝난 요청 ÷ 전체 요청 |
| 정답률 `correct_pct` | 기대 결과와 같은 요청 ÷ 전체 요청 (기한 무관) |
| 시간 초과율 `timeout_pct` | 기한을 넘긴 요청 ÷ 전체 요청 |
| 응답시간 `latency_*` | 예정 도착부터 검증 완료까지. 평균, P95, 최대 |
| Cloud 호출률, Fallback률 | Cloud를 부른 요청, Selective에서 Cloud로 넘긴 요청의 비율 |

거부나 추가 질문이 기대 결과면 성공으로 셈. 모든 요청을 실행으로 연결하는 것이 목표가 아님.

### 차량 SW (`periodic.jsonl`, `background_*.jsonl`)

| 지표 | 정의 |
|---|---|
| Response Time | 예정 시작(release)부터 작업 완료까지. P99, 중앙값, 최대 |
| Execution Time | 실제 시작부터 완료까지 |
| Jitter | 예정 시작과 실제 시작의 차이 |
| Deadline Miss율 | (마감 후 완료 + 시작 못 한 주기) ÷ 예정 주기 수 |
| 기준선 대비 | 같은 부하·같은 반복의 `baseline` 실행과의 차이 |

### 자원 (`resources.jsonl`, `tegrastats.jsonl`)

CPU 사용률, GPU 사용률, RAM, 보드 전력, 온도. 원본 줄을 그대로 저장하고 분석에서 계산함.

## 절차

1. `bringup/setup.sh`로 환경 준비, 테스트 통과 확인
2. 하드웨어 기록: Jetson, JetPack, 전력 모드, RAM → `configs/experiment.json`의 `hardware`
3. 차량 SW 부하 보정: `python3 -m vehicle`로 `low`, `high`가 과포화되지 않는 연산량과 배경 작업률 결정
4. LLM 예비 호출: `python3 -m service`로 모델, 기한, Selective 시간 예산, Cloud 토큰 사용량 확인
5. 설정의 `null`을 모두 채우고 `pilot_confirmed = true`
6. `bringup/experiment.sh plan` → `batch --apply`
7. `python3 -m analysis results/`

조건 하나 = 워밍업 → `questions × interval_s`초 측정. 필수 8조건, 60건, 10초 간격이면 1회 반복에 약 80분 (워밍업, 서비스 재시작 제외).

## 해석 원칙

- 한 실행이 표본 하나. 한 실행 안의 주기 수천 개를 독립 반복으로 보지 않음
- 반복 1회면 기술 통계. 반복 간 편차는 반복 2회 이상에서만 보고
- 모의 실행(`mock`) 결과는 흐름 확인용이며 연구 결과에 넣지 않음
- 실제 차량의 기능안전·실시간 보장을 검증하지 않음
