# 연구 실험 실행 및 결과 기록 v5 (dev)

기존 v4의 11조건 기능 진단과 별도로 실행한다. 데이터셋 v1.0 및 기존 routing/validator/vehicle 코드는 유지한다. 자동 그래프, ZIP, HTML, 네트워크 복구 측정은 추가하지 않는다.

## 실행 (Jetson 프로젝트 루트, Bash)

```bash
bash bringup/research.sh --out results/research/smoke-mock
bash bringup/research.sh --live --allow-code-mode-warning --out results/research/smoke-live
```

기본은 Smoke 12개, 5개 아키텍처 x 2개 부하, 반복 1회. Mock은 oracle 응답이며 연구 수치가 아니다. Live Smoke는 AI 요청 96개, Cloud 최대 72개, 기본 측정 구간 60분 (30초 × 12 × 10조건)이며 준비 시간 별도. 구독 사용량 확인 후 실행한다. `--plan-only`는 모델 호출 없이 계획/설정을 저장한다. `--resume --out PATH`는 저장된 인자를 재사용하고 완료 조건을 건너뛴다. 실패/중단 폴더는 타임스탬프를 붙여 보존하고 해당 조건 처음부터 다시 측정한다. 같은 코드/데이터/설정/환경이어야 재개할 수 있다. 기존 파일이 있는 새 결과 폴더는 덮어쓰지 않는다.

본 실험은 Smoke 결과와 부하/Deadline 검토 후 정확한 모델 ID를 명시하고 `--confirm-settings`를 사용한다. 예시에서 `MODEL_ID`는 실제 사용 가능한 Codex 모델 ID로 교체한다.

```bash
bash bringup/research.sh --dataset core --live --model MODEL_ID --confirm-settings --allow-code-mode-warning --out results/research/core-live
bash bringup/research.sh --resume --out results/research/core-live
```

Core는 사전 고정된 60개, full은 96개, random은 유형별 층화 추출(--count, 기본 60), smoke는 고정 12개. 반복은 `--repeats 1|3|5`, Seed 기본 20261201. 동일 반복에서 모든 조건의 질문 순서는 동일하며 조건 실행 순서도 Seed로 고정한다. 각 시나리오는 지정된 상태/문맥에서 독립 실행. 정답은 채점에만 사용. 기본 임시 설정: 질문 간격 30초, 전체 Deadline 25초, Selective 5초, 차량 주기/Deadline 20ms, 주기 연산 1000회, High 배경 작업 초당 100개, 작업 연산 1000회, Worker 1개. `--interval`, `--deadline`, `--local-budget-ms`, `--high-rate`, `--vehicle-iterations`, `--background-iterations`, `--workers`로 조정. 실제 고부하인지 확인이 필요하며 기본값을 최종 확정값으로 간주하지 않는다.

학교 장비 설정 보존: sudo/서비스 재시작/네트워크 설정 변경 없음. Baseline/Cloud 시작 전에 연구 대상 Qwen3:4b 모델만 Ollama API로 일시 unload하고 /api/ps 확인; 다른 모델이 로드된 경우 중단. Ollama daemon은 계속 실행되므로 엄밀한 daemon 없는 Baseline과는 다르다. Local 사용 조건은 모델을 먼저 warm-up하고 실제 GPU 배치 및 digest를 확인, warm-up 로그는 측정에서 분리. 종료 시 원래 모델 로딩 상태를 자동 복구하지 않는다. 장비를 다른 작업과 동시에 사용하지 않는다.

Cloud는 기존 ChatGPT 인증 및 API-key 차단 유지, 자동 API 전환/자동 재시도 없음. 0.173.0에서 실측된 code_mode_host 경고만 명시적 `--allow-code-mode-warning`으로 허용: 기존 조건(정상 종료, 완료 턴 1개, 최종 JSON 일치, 실제 도구/미확인 이벤트 없음, 치명적 오류 없음)을 모두 통과해야 한다. 경고는 수치와 함께 기록. 완전한 보안 격리 보장 아님. 이 옵션 없이 엄격 처리. 모델 ID 미지정 Smoke는 CLI 기본값이며 모델이 고정된 비교 결과가 아니다.

자체 rolling 24h 상한 기본 500회 / 10,000,000 tokens, reserve 20,000/호출 (공식 한도 아님). 기존 `results/codex_pilot/cloud_ledger.jsonl` 장부를 사용하며 실패 예약량도 보존한다. 조건별 최악 호출량을 사전 검사하고 사용량/인증 오류에 중단; 실제 공급자 한도는 별도. 조정 옵션 `--daily-calls`, `--daily-tokens`, `--reserve-tokens`는 신규 계획에 적용, 재개 시 설정 유지. 같은 계정으로 다른 파일/프로그램을 동시에 실행하지 않는다.

## 인터넷 미연결 비교 (복구 실험 없음)

온라인 및 오프라인에서 AI01, AI14, AI43, AI67, AI31 동일 질문, 동일 모델/부하/순서를 적용한다. 먼저 온라인 결과 확보:

```bash
bash bringup/research.sh --dataset offline --live --model MODEL_ID --allow-code-mode-warning --out results/research/offline-online
```

이후 직접 외부 Wi-Fi/인터넷 경로를 차단한다. Jetson 화면/키보드를 사용하며 localhost Ollama는 유지한다. 다음 명령으로 실제 CLI 요청을 보내고 네트워크 오류를 측정한다(의도적으로 가짜 응답을 만들지 않는다).

```bash
bash bringup/research.sh --dataset offline --network offline --live --model MODEL_ID --allow-code-mode-warning --out results/research/offline-live
bash bringup/research_report.sh results/research/offline-live --compare-online results/research/offline-online
```

IPv4/IPv6 기본 경로 및 대표 외부 목적지 경로, 프록시 환경변수 존재 여부를 검사하고 시작/종료 증거 저장. 모든 특수 터널을 검증할 수 있는 것은 아니므로 물리적인 외부 인터넷 차단도 필요하다. 네트워크 미연결이어도 cloud CLI 요청을 실제 실행하며 예상되는 오류는 결과로 보존한다. 인증/사용량 실패는 네트워크 결과로 간주하지 않고 중단한다. 오프라인 Cloud 시도는 보수적 내부 장부에 예약 기록될 수 있으며 실제 토큰 사용과 분리한다. 복구/재연결 명령은 실행하지 않는다.

## 결과 파일

`results/research/<ID>/report/`에 완료 조건별로 갱신되는 사진 촬영용 TXT 표, CSV, JSON. `plan.json`, `selected_scenarios.json`, 각 조건별 원본 호출/차량/자원 로그는 상위 결과 폴더에 저장. `code results/research/<ID>/report`로 열고 번호가 붙은 TXT를 사진 촬영. `bash bringup/research_report.sh PATH`로 AI 호출 없이 재생성. 조건별 표는 완료 반복 평균이며 CSV에는 표준편차와 표본 수 포함, 1회 반복이면 SD는 NA. 실패 포함 모든 요청이 분모. Baseline 정확도 및 사용 불가 센서값은 NA. JSON 유효성은 관측 가능한 provider 응답만 분모로 보고. Cloud 실제 보고 토큰과 내부 예약 토큰은 다르며 CLI 경고 수 기록. 소비전력 센서 샘플이 충분할 때만 측정 구간의 근사 에너지(보드 전체)를 계산하며 LLM 단독 소비전력이 아니다. 차량 주기 P99와 LLM 실행 구간 P99를 분리. 실제 차량 하드웨어 명령은 실행하지 않고 시뮬레이션 상태를 검증한다. 보고서는 그래프용 수치 원본이며 그래프/해석은 별도 작업.
