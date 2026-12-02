# 진행 현황

기준일: 2026-12-02. 실측값은 [measurements.md](measurements.md), 결정과 미정 항목은 [design.md](design.md).

## 요약

- **완료:** 실험 하네스 구축, Jetson 환경 준비, 예비 측정 (차량 SW 단독, Local LLM 단독)
- **미완료:** Cloud 호출, 차량 SW와 LLM 동시 실행, 본 실험 8조건
- **다음:** high 부하 조정 → Cloud 예비 호출 → 동시 실행 예비 측정 → 설정 확정 → 본 실험

## 한 것

| 항목 | 내용 |
|---|---|
| 하네스 | v0.5 기반으로 `core` / `service` / `vehicle` / `experiment` / `analysis` 구성. 프롬프트·검증·표본·차량 작업은 v0.5와 바이트 단위로 같음 |
| Jetson 환경 | Ollama 0.40.17 (GPU 인식), `qwen3:4b`, Claude CLI 2.1.334, 프로젝트 `.venv` |
| 소프트웨어 검사 | Jetson Python 3.8.10에서 테스트 37개, 모의 전체 실행 통과 |
| 차량 SW 단독 | low·high 모두 응답시간 P99 약 5.0 ms, 마감 초과 0 % |
| Local LLM 단독 | 요청당 1.6~2.8초 (모델 적재 후), 6건 중 4건 정답 |

## 할 것

| 순서 | 할 일 | 완료 기준 |
|---|---|---|
| 1 | high 부하 조정 (`python3 -m vehicle`) | high의 CPU 사용 또는 주기 응답시간이 low와 구분됨. 기준선 마감 초과 없음 |
| 2 | Cloud 예비 호출 1~3건 (`python3 -m service --architecture cloud`) | 응답시간, 토큰 사용량 확인. 로그인 자동 갱신 확인 |
| 3 | 차량 SW와 Local 동시 실행 예비 측정 | 동시 실행 시 주기 응답시간 변화 확인 |
| 4 | 설정 확정 | `configs/experiment.json`의 `null` 제거, `pilot_confirmed=true` |
| 5 | 클록 고정 | `sudo jetson_clocks --store` 후 `sudo jetson_clocks`. 끝나면 `--restore` |
| 6 | 본 실험 | `plan` → `batch --apply` → `python3 -m analysis results/`. 1회 반복 약 80분 |
| 7 | 발표자료 결과 반영 | 12/08 발표 전 |

## 정할 값

- 요청 기한 (단일·복합). 제안서의 단일 2초는 `qwen3:4b`로는 대부분 초과
- Selective의 Local 시간 예산 (`selective_local_budget_ms`)
- 주기 작업·배경 작업 연산량, high 부하 작업률
- 반복 횟수

## 알려진 위험

- **Ollama 버전:** 0.40.18부터 JetPack 5 GPU 빌드 없음. 업그레이드하면 CPU로만 추론
- **Claude 계정:** Jetson `edu9`에 저장된 기존 팀 구독 로그인 사용. 만료 표시 2026-12-02 17:54 KST
- **전력 측정 없음:** 이 보드의 tegrastats는 일반 사용자 실행 시 전력 항목을 출력하지 않음
- **Local 시간 초과:** 클라이언트가 기다림을 멈춰도 Ollama의 GPU 추론은 계속될 수 있음
