# 협업 규칙

사용법은 [README](README.md), 코드를 올릴 때 지킬 규칙은 이 문서 참고

## 1. 담당

| 폴더 | 담당 |
|---|---|
| `service/`, `dataset/` | 정준홍 |
| `vehicle/`, `experiment/monitor.py` | 윤지상 |
| `core/`, `experiment/`, `analysis/`, `bringup/`, `tests/`, `docs/` | 공동 |

## 2. 브랜치

- `main`과 짧은 작업 브랜치만 사용
- 이름 형식: `<종류>/<주제>`. 예: `feat/selective-budget`, `bugfix/periodic-skip`
- `<종류>`: `feat`, `bugfix`, `refactor`, `docs`, `chore`

## 3. 병합

- `main`에 직접 push 금지. PR로만 병합
- PR 전 필수: `python3 -m unittest discover -s tests -v` 통과
- PR 본문에 무엇을 왜 바꿨는지, 실제로 돌려 본 것을 적음. 예: "unittest 통과", "Jetson에서 `python3 -m service --architecture local --count 3` 3건 성공"

| 바꾼 위치 | 병합 조건 |
|---|---|
| `core/`, `configs/`, `bringup/`, `tests/test_architecture.py` | 상대방 승인 필수. 두 사람의 코드가 함께 쓰는 약속 |
| 자기 담당 폴더 안에서만 | 테스트 통과 시 본인이 병합 |

- 병합 방식: squash merge. 병합한 작업 브랜치는 바로 삭제

## 4. 폴더 규칙

| 폴더 | 규칙 |
|---|---|
| `bringup/` | 사용자 진입점. 실행 전 준비와 환경 확인은 여기에 추가 |
| `core/` | 판단 규칙과 계산만. 소켓, 프로세스, 파일 쓰기, 시계 사용 금지. 시각과 로그 레코드는 인자로 받음 |
| `service/`, `vehicle/` | 실행 주체. 서로 import 금지 |
| `experiment/` | 부품 조립. 판단은 `core/`에 맡김 |
| `analysis/` | 로그만 읽음. `service/`, `vehicle/`, `experiment/` import 금지 |
| `dataset/` | 데이터셋 v1.0. `dataset_manifest.json`의 해시로 고정. 수정하면 이전 결과와 비교 불가 |
| `results/` | 실험 원본 로그와 분석 결과. 커밋 금지 (`.gitignore`) |

- import 규칙은 `tests/test_architecture.py`가 자동 검사

## 5. 코드 규칙

- **명령 검증:** `core/command.py`의 `validate()`만 상태를 바꿈. 모든 아키텍처가 같은 함수를 씀
- **프롬프트:** `core/prompt.py`로만 만듦. Local과 Cloud가 같은 바이트를 받음
- **아키텍처:** 이름과 Local·Cloud 사용 여부는 `core/plan.py`의 `ARCHITECTURE_USES` 한 곳
- **설정 값:** `configs/experiment.json` 한 곳. 코드에 숫자를 따로 적지 않음
- **인증 정보:** API 키는 환경 변수로만. 파일, 로그, 커밋에 남기지 않음
- **외부 패키지:** `jsonschema`만. 추가하면 `requirements.txt`와 Jetson 설치 확인을 함께
- **Python 3.8 문법:** 타입 힌트에 `list[...]`를 쓰려면 파일 맨 위에 `from __future__ import annotations`
- **경로:** 개인 PC의 절대 경로 커밋 금지
- **언어:** 코드와 주석은 영어. README와 `docs/`는 한국어, 개조식, 명사형 끝맺음

## 6. 이름 규칙

| 대상 | 규칙 | 예 |
|---|---|---|
| 폴더 | 역할을 나타내는 명사 | `service`, `vehicle` |
| 모듈 | 책임지는 대상 하나 | `command`, `prompt`, `quota` |
| 클래스 | 상태를 가진 것만 | `Models`, `Quota` |
| 함수 | 판단 함수는 결과를 돌려줌, 입출력 함수는 동사 | `validate()`, `runs()`, `handle()` |
| 로그 파일 | `<내용>.jsonl`, 한 줄에 레코드 하나 | `requests.jsonl`, `periodic.jsonl` |
| 테스트 | `test_<패키지>.py` | `test_core.py`, `test_service.py` |
