# Research v6
기존 결과에는 `python -m analysis.research_detail <run>`으로 20~26번 파일만 추가한다. 이전 기록에 없는 근거는 not_recorded. 기존 01~19 및 raw logs 보존.
새 Core 기본 15s/14s, Smoke 기본 30s/25s. --selective-policy legacy/validated, --parallel-policy local_judge/strict_agreement/validated_cloud_priority. 개선 정책은 정답지를 보지 않는다. Parallel은 양쪽의 응답 형태를 모두 받아야 하며 차량 정책 검증 후 유효한 후보를 사용한다. 둘 다 유효하고 다르면 명시적 Cloud 우선 정책. 이는 Pilot을 보고 정의한 후속 정책이며 기존 결과와 섞지 않는다. Selective는 정책 위반을 추가 전환 조건으로 사용하나 의미 오류 탐지는 보장하지 않는다.
`bash bringup/calibrate_load.sh`는 AI 없이 부하 후보를 측정하며 설정을 자동 변경하지 않는다. 보고서 CPU/P99/Miss/throughput을 검토하여 --high-rate, --workers, --background-iterations를 결정한다. 기존 결과 재개는 코드 해시가 달라지므로 기존 버전에서만 가능하다.
