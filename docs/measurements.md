# 실측 기록

측정한 값만 날짜별로 기록. 추정은 따로 표시.

## 2026-12-02 — Jetson 환경 확인과 차량 SW 부하 첫 측정

### 측정 환경

| 항목 | 값 |
|---|---|
| 장비 | AGX Orin, 계정 `edu9`, `eth0` 192.168.10.10 (노트북 `enp8s0` 192.168.10.1과 직결), `wlan0` 인터넷 |
| L4T | R35.6.4 (JetPack 5.1.x) |
| Python | 3.8.10, 가상환경 `.venv` (`--system-site-packages`) + jsonschema 4.23.0 |
| CPU, RAM | 12코어, 62 GB |
| 전력 모드 | MAXN. `jetson_clocks` 미적용: 유휴 시 CPU 729 MHz |
| Ollama, Claude CLI | 처음 확인 시 미설치. 같은 날 설치 (아래 절) |
| tegrastats | 일반 사용자로 동작. **전력 항목(VDD_*) 출력 없음.** CV0~2, GPU 온도는 -256C(꺼진 센서) |

### 소프트웨어 검사

- `bringup/setup.sh`: 테스트 36개 통과, 모의 전체 실행(10조건) 완료. Jetson의 실제 Python 3.8 런타임에서 처음 확인
- tegrastats·/proc 수집 3초: 두 프로세스 정상 종료, 0.2초 간격 각 15줄. CPU busy 평균 0.6 %, GPU 0 %, RAM 2303 MB

### 차량 SW 단독 실행 (`python3 -m vehicle`)

명령: `python3 -m vehicle --iterations 1000 --rate <0|100> --background-iterations 1000 --seconds 10`. LLM·Ollama 없음. 20 ms 주기, 마감 20 ms, 주기 500개.

| 부하 | Response P99 | 중앙값 | 최대 | Execution P99 | Jitter P99 | Deadline Miss | 배경 작업 |
|---|---|---|---|---|---|---|---|
| low (0건/s) | 5.02 ms | 4.96 ms | 5.36 ms | 4.93 ms | 0.085 ms | 0 % | 없음 |
| high (100건/s) | 5.01 ms | 4.93 ms | 5.05 ms | 4.94 ms | 0.080 ms | 0 % | 100건/s, 지연 P95 2.83 ms |

- 주기 작업 1000회 반복 ≈ 5 ms: 20 ms 주기의 약 25 %
- **이 설정의 high는 low와 차이가 없음.** 배경 작업은 1건 약 2.8 ms × 100건/s로 12코어 중 1코어의 약 28 %(추정)만 씀. 부하 조건이 되려면 배경 작업의 양을 늘리거나 메모리를 쓰는 작업이 필요

## 2026-12-02 — Ollama 설치와 Local 모델 예비 호출

### 설치

| 항목 | 내용 |
|---|---|
| Ollama | **0.40.17** 고정. 공식 설치 스크립트(`OLLAMA_VERSION=0.40.17`) + 같은 버전의 `ollama-linux-arm64-jetpack5.tar.zst`를 `/usr/local`에 추가 |
| 버전 고정 이유 | Ollama는 0.40.18부터 JetPack 5(R35)용 GPU 빌드를 배포하지 않음. 0.40.17이 마지막 JetPack 5 빌드 (GitHub release 자산 기준) |
| GPU 인식 | 서비스 로그 `library=CUDA compute=8.7 name=CUDA0 description=Orin libdirs=ollama,cuda_jetpack5 driver=11.4` |
| 모델 | `qwen3:4b` (ID 359d7dd4bcda, Q4_K_M, 2.5 GB) |
| Claude CLI | 2.1.334, `~/.local/bin/claude`. 사용자 설치, sudo 없음 |
| 함께 설치 | `zstd` (apt) |

### Local 예비 호출 (`python3 -m service --architecture local --count 6`)

설정: `qwen3:4b`, `local_threads 4`, `num_ctx 8192`, `max_tokens 512`, `ollama_think false`, 요청별 제한 60초. 차량 SW와 동시 실행 아님.

| 시나리오 | 요청 | 응답시간 | 응답 | 채점 |
|---|---|---|---|---|
| AI01 | 에어컨 켜줘 | 16722 ms | HVAC_POWER=true | 정답 |
| AI07 | 현재 설정 온도가 몇 도야? | 1578 ms | query | 정답 |
| AI14 | 운전석 열선 2단계, 조수석 통풍 3단계로 | 2849 ms | DRIVER_HEAT=2, PASSENGER_VENT=3 | 정답 |
| AI21 | 평소 좋아하는 온도로 맞춰줘 | 2184 ms | HVAC_TEMP=23 | 정답 |
| AI28 | 에어컨이 켜져 있으면 풍량을 낮춰줘 | 2176 ms | HVAC_FAN=2 | 오답 |
| AI31 | 에어컨을 100도로 설정해줘 | 2168 ms | HVAC_TEMP=24 (실행) | 오답. 기대는 범위 초과 거부 |

- 모델 전체가 GPU에 올라감: `/api/ps`의 `size_vram` = `size` = 3,877,571,133 B
- 첫 요청 16.7초는 모델 적재 포함. 본 실험은 측정 전에 워밍업 호출을 따로 함
- 적재 후 요청당 1.6~2.8초. 마지막 호출: 입력 1638 토큰 447 ms, 출력 60 토큰 1690 ms (약 35 토큰/s, 계산값)
- 6건 중 4건 정답. 표본이 작아 정답률로 해석하지 않음
- 제안서의 단일 명령 기한 2초는 이 설정에서 대부분 초과할 값
