# 진행 현황

기준일: 2026-12-06. [Core 60 고정 클록 재실험](core60_fixed.md)이 끝났습니다. 초기 실측값은 [measurements.md](measurements.md), 설계 결정은 [design.md](design.md)를 참고하세요.

## 요약

- **완료:** 실험 하네스, Jetson 환경, Codex CLI Cloud 경로, Core 60 예비 실험과 고정 클록 재실험(각 10조건).
- **비교 기준:** 예비 실험과 재실험은 따로 보고합니다. 차량 응답시간은 같은 부하에서 AI를 쓰지 않은 조건과 비교합니다.
- **다음:** 검증한 결과와 한계를 발표에 반영합니다.

## 한 것

| 항목 | 내용 |
|---|---|
| 하네스 | `core` / `service` / `vehicle` / `experiment` / `analysis`. 본 실험 실행기는 `experiment/research.py` (`bringup/research.sh`) |
| Jetson 환경 | Ollama 0.40.17 (GPU), `qwen3:4b`, Codex CLI 0.173.0 (`gpt-6.2-sol`) |
| Core 60 예비 실험 | 5구조 × low/high, 질문 60개, 15초 간격, 기한 14초, Selective `risk_aware`, Parallel `validated_cloud_priority`. 결과 Jetson `results/research/core-online-live-1796326403011868165/` |
| 예비 결과 (정답률) | Local 31.7%, Cloud 87.5%, Selective 53.3% (Cloud 호출 50%), Parallel 72.5% |

## 예비 실험의 한계 (원본 로그 확인, 2026-12-05)

- **클록:** 저부하 CPU 평균 732~945 MHz, 고부하 약 2,195 MHz. 클록 차이가 차량 P99 비교에 영향을 줬을 수 있습니다.
- **Cloud 호출 오류 47건:** 최종 `transport_or_timeout`이 Selective 저부하와 Parallel 고부하 등에 몰렸습니다. 오류가 네트워크, Cloud 처리, 클라이언트 대기 중 어디서 났는지는 구분하지 못했습니다.
- **코드 버전:** `cloud-high`, `baseline-low`는 v7, 나머지 8조건은 v8 (timeout 수정)
- **Selective 단어 목록:** 같은 데이터셋 smoke 결과를 본 뒤 작성. 데이터셋에 과적합 가능

## 고정 클록 재실험 (12/05–06)

한 코드 버전으로 10조건을 모두 실행했고, 종료 후 기존 CPU 클록 제한이 돌아온 것을 확인했습니다. 방법, 결과, 해석 범위는 [재실험 결과](core60_fixed.md)에 정리했습니다.

## 알려진 위험

- **Ollama 버전:** 0.40.18부터 JetPack 5 GPU 빌드 없음. 업그레이드하면 CPU로만 추론
- **전력 측정 없음:** 이 보드의 tegrastats는 일반 사용자 실행 시 전력 항목을 출력하지 않음
- **Local 시간 초과:** 클라이언트가 기다림을 멈춰도 Ollama의 GPU 추론은 계속될 수 있음
- **Parallel 정의:** Local 응답 형식 오류면 Cloud 답이 유효해도 요청 실패. 의도된 정의인지 팀 확인 필요 (`docs/research_v6.md`)
