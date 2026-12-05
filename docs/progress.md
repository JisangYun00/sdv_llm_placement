# 진행 현황

기준일: 2026-12-05. 실측값은 [measurements.md](measurements.md), 결정과 미정 항목은 [design.md](design.md).

## 요약

- **완료:** 실험 하네스, Jetson 환경, Codex CLI Cloud 경로, Core 60 예비 실험 1회 (10조건, 12/03~04)
- **문제:** 예비 실험은 CPU 클록 미고정, Cloud 일시 장애, 조건 간 코드 버전 혼합으로 부하 비교(RQ2·RQ3)에 쓸 수 없음
- **다음:** `jetson_clocks`로 클록 고정 → 한 코드 버전으로 10조건 한 번에 재실행 → 발표 반영

## 한 것

| 항목 | 내용 |
|---|---|
| 하네스 | `core` / `service` / `vehicle` / `experiment` / `analysis`. 본 실험 실행기는 `experiment/research.py` (`bringup/research.sh`) |
| Jetson 환경 | Ollama 0.40.17 (GPU), `qwen3:4b`, Codex CLI 0.173.0 (`gpt-6.2-sol`) |
| Core 60 예비 실험 | 5구조 × low/high, 질문 60개, 15초 간격, 기한 14초, Selective `risk_aware`, Parallel `validated_cloud_priority`. 결과 Jetson `results/research/core-online-live-1796326403011868165/` |
| 예비 결과 (정답률) | Local 31.7%, Cloud 87.5%, Selective 53.3% (Cloud 호출 50%), Parallel 72.5% |

## 예비 실험의 한계 (원본 로그 확인, 2026-12-05)

- **클록:** Low 조건 CPU 평균 732~945 MHz, High 약 2,195 MHz. High에서 차량 P99가 더 낮게 나온 원인. LLM 실행 시 클록 상승이 간섭을 가림
- **Cloud 시간 초과 47건:** 모두 Codex 호출. Selective Low(요청 3~35번), Parallel High에 몰림. 두 구조의 Low/High 정확도 차이는 부하가 아닌 이 장애로 설명됨
- **코드 버전:** `cloud-high`, `baseline-low`는 v7, 나머지 8조건은 v8 (timeout 수정)
- **Selective 단어 목록:** 같은 데이터셋 smoke 결과를 본 뒤 작성. 데이터셋에 과적합 가능

## 할 것

| 순서 | 할 일 | 완료 기준 |
|---|---|---|
| 1 | 클록 고정 | `sudo jetson_clocks --store` 후 `sudo jetson_clocks`. 끝나면 `--restore` |
| 2 | 10조건 재실행 | 한 코드 버전, 한 번에 이어서 실행. Cloud 응답시간 함께 기록 |
| 3 | 결과 분석 | `bringup/research_report.sh <결과 폴더>` |
| 4 | 발표자료 결과 반영 | 12/08 발표 전 |

## 알려진 위험

- **Ollama 버전:** 0.40.18부터 JetPack 5 GPU 빌드 없음. 업그레이드하면 CPU로만 추론
- **전력 측정 없음:** 이 보드의 tegrastats는 일반 사용자 실행 시 전력 항목을 출력하지 않음
- **Local 시간 초과:** 클라이언트가 기다림을 멈춰도 Ollama의 GPU 추론은 계속될 수 있음
- **Parallel 정의:** Local 응답 형식 오류면 Cloud 답이 유효해도 요청 실패. 의도된 정의인지 팀 확인 필요 (`docs/research_v6.md`)
