# 차량 LLM 시연

데스크톱 DP-4에서 Jetson이 제공하는 웹 화면을 열고, Jetson에서는 실행 터미널로 모델 호출을 확인합니다. 두 화면은 각각 내부 캡처합니다. 접속 주소의 토큰은 캡처에 넣지 않습니다. 시연은 본 실험과 동시에 실행하지 않습니다.

## 실행

```bash
# 개발 PC: 모델이나 GPIO 없이 버튼·상태 변경 확인
bash bringup/demo.sh --mock

# Jetson: GPIO 없이 Local·Cloud·Selective 리허설
bash bringup/demo.sh --live --bind 192.168.10.10 --enable-cloud

# 전류 제한 배선과 핀 설정을 확인한 뒤에만 RGB를 활성화
bash bringup/demo.sh --live --bind 192.168.10.10 --enable-cloud --gpio-rgb

# Local만 시연하려면 --enable-cloud 생략
```

- 터미널에 출력된 전체 URL을 데스크톱 브라우저에서 열기. `#` 뒤 토큰은 시연 접속용이므로 공유하거나 녹화하지 않음. HTTP이므로 신뢰하는 직결 Ethernet 또는 loopback에서만 실행.
- Local은 Ollama에 설치된 `qwen3:4b` 사용. 실행 직후 모델을 한 번 예열한 뒤 접속 링크 출력. 예열은 화면 요청 기록과 LED에 표시하지 않음. 화면 요청은 형식·권한·값 검증이 끝나고 기한을 지킨 경우에만 **모의** 상태에 반영. 검증 통과가 데이터셋 정답을 보장하지 않음.
- 예제 버튼은 매번 시나리오 초기 상태부터 시작. 직접 입력은 마지막 예제의 차량 맥락과 현재 상태를 사용. 모의 모드에서는 데이터셋 정답을 반환하므로 직접 입력 비활성화.
- Cloud 활성화 시 `configs/demo.json`의 Codex 버전·로그인 확인. Cloud 요청에는 해당 명령과 모의 차량 맥락을 전송하므로 개인정보 입력 금지. 시연용 최대 50회/24시간은 공급자 한도가 아닌 별도 내부 제한. 로그 및 장부는 `results/demo/`에만 저장.
- GPU·RAM·온도는 `tegrastats`의 1초 간격 값. 없는 값은 표시하지 않음. 차량 주기 태스크나 부하 전환은 실행하지 않으므로 실험 결과와 혼용 금지.

## 화면 캡처 순서

1. 데스크톱에서는 브라우저 시연 화면만, Jetson에서는 접속 링크를 가린 실행 터미널만 캡처합니다.
2. **Local → 에어컨 켜줘:** Local 호출이 끝나면 모의 공조 전원이 꺼짐에서 켜짐으로 바뀌는지 확인합니다.
3. **Selective → 평소 좋아하는 온도로 맞춰줘:** 화면에 Local 다음으로 Cloud 호출이 표시되는지 확인합니다. 성공하면 선호 온도인 23°C가 표시됩니다. 시간 초과나 검증 실패가 나면 해당 예제의 초기 상태를 유지합니다.

두 요청은 각각의 예제 초기 상태에서 시작합니다. 모의 모드의 응답을 실제 시연으로 제시하지 않습니다.

## 실모델 시연 캡처 (2026-12-06)

아래 화면은 재실험 종료 후 실제 모델을 호출한 별도 시연입니다. 바뀐 값은 가상 차량 상태입니다. GPIO는 끄고 촬영했으므로 실물 RGB 점등을 확인한 화면은 아닙니다.

**데스크톱 DP-4 · Local:** ‘에어컨 켜줘’ 요청을 검증하고 공조 전원을 켰습니다(1.74초). 왼쪽 차량 평면도는 바뀐 부분을 2초 동안 노란 테두리로 표시합니다. 열선은 주황, 통풍과 켜진 공조는 파랑입니다.

![데스크톱 브라우저 시연: Local 요청을 처리한 뒤 가상 차량의 공조 전원이 켜짐](images/demo-desktop-local.png)

**데스크톱 DP-4 · Selective:** Local 뒤에 [Cloud를 호출하는 중](images/demo-desktop-selective-cloud.png)입니다. 요청을 마치면 선호 온도인 23°C를 반영했습니다(6.81초: Local 2.16초 → Cloud 4.65초).

![데스크톱 브라우저 시연: Selective가 Local과 Cloud를 호출해 공조 온도를 23도로 변경](images/demo-desktop-selective.png)

**Jetson DP-1 · 터미널:** 같은 두 요청의 처리 로그입니다. 시연 직후 접속 링크를 제외한 로그를 Jetson 터미널에 표시해 캡처했습니다.

![Jetson 터미널: Local 공조 전원 변경과 Selective의 Local·Cloud 호출 및 온도 23도 변경 로그](images/demo-jetson.png)

## GPIO: 촬영용 RGB

- **지금처럼 직결된 배선에서 `--gpio-rgb`를 실행하지 않습니다.** Jetson을 종료하고 전원을 분리한 뒤, 공통 캐소드 모듈의 초록 선은 물리 핀 31, 파랑 선은 핀 33에 **각각 4.7 kΩ을 직렬로** 넣고 공통 캐소드는 GND(핀 6)에 연결합니다. 빨강 선은 연결하지 않습니다. [P3737 핀 사양서 표 3-4](https://cdck-file-uploads-global.s3.dualstack.us-west-2.amazonaws.com/nvidia/original/4X/b/0/e/b0ee896c81ad82fc4759d121710e723ecb459ad7.pdf#page=38)에서 31·33번의 출력 전류 사양은 ±1 mA입니다. 촬영에 너무 어두우면 저항을 빼지 말고 3.3 V 논리 입력을 받는 외부 LED 드라이버를 사용하거나 화면의 색 표시만 보여 줍니다.
- **초록 = Local 호출 중, 파랑 = Cloud 호출 중.** 예열, 대기, 검증, 종료 시에는 꺼집니다. 결과 성공 표시나 GPU 동작 표시가 아닙니다. `--gpio-rgb`는 `--gpio-led`와 동시에 사용할 수 없습니다.

## GPIO: 단색 LED 대안

수업 자료 `05_Embedded IO (Prof. Hwang).pdf`의 `GPIO.BOARD` 사용법과 [Lab 6 개정 배선·핀 표](https://github.com/IRCVLab/2026-VCE6004/blob/ce881b81bcafc2721a522390ad59a86e7d468ba4/lab6_revised/WIRING.md)를 기준으로 함. 대상은 AGX Orin Developer Kit P3737의 40핀 헤더.

```text
물리 핀 11 (LED_L) → 3.3 kΩ 직렬 저항 → 고효율 적색 LED 애노드(+)
LED 캐소드(−) → 물리 핀 6 (GND)
```

- 전원을 끈 상태에서 배선. 핀 11이 GPIO 출력으로 설정되어 있고 UART RTS나 다른 실습에서 사용 중이지 않은지 확인. 3.3 V·5 V 전원 핀에 연결하지 않음. LED를 저항 없이 연결하지 않음.
- `--gpio-led` 실행 전 Jetson의 Python/가상환경에 `Jetson.GPIO`를 가져올 수 있는지, 사용자에게 GPIO 접근 권한이 있는지 확인. 설정이 다르면 수업의 `lab6_revised/01_led/blink.py` 및 pinmux 절차부터 확인.
- 평소 LOW. 실제 Local 호출을 감싸는 동안만 HIGH. Cloud와 모의 호출에는 점등하지 않음. 오류·시간 초과에도 LOW로 내리고, 종료 시 GPIO 반납. Ollama 서버가 시간 초과 뒤에도 연산을 계속할 수 있으므로 **클라이언트 호출 활동등**이지 GPU의 동작을 직접 검출하는 LED는 아님.
