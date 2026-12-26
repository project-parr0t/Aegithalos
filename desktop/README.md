# 데스크톱 재생 예제 명세

이 예제는 이동과 공격이 정해진 틱에 처리되는지, 같은 상태가 실제 화면에도 반영되는지 확인합니다. 별도의 게임 데이터 없이 [예제 실행 안내](../README.md#예제-게임-실행하기)에 따라 시작하실 수 있습니다.

아래 입력과 전이 규칙을 기준으로 예상 결과를 직접 계산하실 수 있습니다.

## 입력과 틱

`dev.aegithalos.desktop.Desktop.run(Path inputs, Path output, boolean visible) throws IOException`은 입력 파일 하나를 읽고 별도 경로에 추적 파일 하나를 씁니다.

Python에서 PC 배포판을 시작할 때 쓸 메인 클래스는 `dev.aegithalos.desktop.Desktop`입니다. 인수 형식은 `Desktop <inputs> <output> [show]`입니다. 두 경로는 각각 별도 인수로 전달합니다. 세 번째 인수를 생략하면 숨김 모드로 재생하고 소문자 `show`를 주면 창을 표시합니다. 잘못된 인수나 재생 오류가 발생하면 프로세스는 0이 아닌 코드로 종료합니다. 호출자는 종료 코드가 0일 때만 출력 파일을 읽습니다.

- UTF-8 텍스트 한 줄이 한 틱입니다. 첫 줄 맨 앞의 UTF-8 BOM은 허용합니다. 줄 끝은 LF, CRLF 또는 CR이며 마지막 줄바꿈은 선택 사항입니다.
- 정확히 `NONE`, `LEFT`, `RIGHT`, `ATTACK` 중 하나를 대문자로 씁니다. 빈 파일, 빈 줄, 공백, 주석, 알 수 없는 토큰과 잘못된 UTF-8은 `IOException`으로 거부합니다.
- 초기 상태는 `x = 0`, `attackTicks = 0`입니다. 첫 입력이 0번 틱입니다. 매 틱은 125 ms이며 프레임 속도와 무관하게 입력 하나당 한 번만 갱신합니다. 갱신 후의 상태로 화면과 기록을 만듭니다.

## 전이 규칙

1. `LEFT`는 x에서 1을 빼고 `RIGHT`는 1을 더합니다. 결과를 정수 범위 −4부터 4까지로 제한합니다. 나머지 입력은 x를 유지합니다. 공격 중에도 이동할 수 있습니다.
2. 틱 시작 시 `attackTicks`가 0이고 입력이 `ATTACK`이면 2로 설정하고 `"ATTACK"` 이벤트를 한 번 냅니다.
3. 틱 시작 시 `attackTicks`가 양수이면 입력에 관계없이 1을 뺍니다. 0이 되는 틱에 `"ATTACK_END"` 이벤트를 한 번 냅니다. 공격이 끝나는 틱까지는 `ATTACK`을 다시 눌러도 새 공격을 시작하거나 입력을 예약하지 않습니다. 이외의 경우에는 0을 유지합니다.
4. 이벤트가 없으면 `events`는 `[]`입니다. 이 예제의 관측 ID는 두 개입니다. x가 실제로 바뀐 틱에만 `["move"]`, 공격이 시작된 틱에만 `["attack"]`을 `coverage`에 씁니다. 그 외에는 `[]`입니다. 매 틱 새로 기록합니다.

## 독립 검증용 예시

입력 파일의 전체 내용은 다음과 같습니다.

```text
NONE
RIGHT
ATTACK
ATTACK
LEFT
ATTACK
NONE
NONE
```

기대 출력은 헤더와 BOM 없이 UTF-8로 기록한 JSONL입니다. 각 줄은 LF로 끝납니다. 초기 상태나 마지막 화면 대기 시간을 별도 줄로 쓰지 않습니다.

```jsonl
{"tick":0,"input":"NONE","state":{"x":0,"attackTicks":0},"events":[],"coverage":[]}
{"tick":1,"input":"RIGHT","state":{"x":1,"attackTicks":0},"events":[],"coverage":["move"]}
{"tick":2,"input":"ATTACK","state":{"x":1,"attackTicks":2},"events":["ATTACK"],"coverage":["attack"]}
{"tick":3,"input":"ATTACK","state":{"x":1,"attackTicks":1},"events":[],"coverage":[]}
{"tick":4,"input":"LEFT","state":{"x":0,"attackTicks":0},"events":["ATTACK_END"],"coverage":["move"]}
{"tick":5,"input":"ATTACK","state":{"x":0,"attackTicks":2},"events":["ATTACK"],"coverage":["attack"]}
{"tick":6,"input":"NONE","state":{"x":0,"attackTicks":1},"events":[],"coverage":[]}
{"tick":7,"input":"NONE","state":{"x":0,"attackTicks":0},"events":["ATTACK_END"],"coverage":[]}
```

## 화면과 실행 조건

GLFW를 단독 소유하는 메인 스레드에서 호출합니다. 두 모드 모두 실제 창과 OpenGL 3.2 코어 컨텍스트를 만들 수 있는 환경이 필요합니다. 숨김 모드에서도 그래픽 드라이버와 윈도 시스템이 필요합니다.

- 논리 화면은 320 × 180입니다. 좌상단이 원점이며 오른쪽과 아래쪽이 양수입니다. 로봇의 중심 열은 `160 + 32 * x`입니다. 공격이 유지되는 두 틱 동안 오른쪽에 빛나는 칼날이 나타납니다.
- 두 모드가 같은 프레임버퍼를 그립니다. 좌상단 기준 사각형 `(x, y, w, h)`의 OpenGL 왼쪽 아래 좌표는 `(x, 180 - y - h)`입니다. 한 픽셀의 행은 `179 - y`입니다. 표시할 때는 다시 뒤집지 않습니다.
- 매 틱 화면 위쪽, 바닥, 현재 로봇과 칼날 위치의 픽셀을 읽어 예상 색과 대조합니다. 검증 실패는 `IOException`으로 보고합니다.
- `visible=false`이면 화면 대기 없이 재생합니다. `true`이면 틱마다 화면을 표시하고 마지막 장면을 약 2초간 더 보여 줍니다. 창을 닫으면 남은 입력은 숨김 모드로 계속 처리합니다. 표시 시간은 기록에 영향을 주지 않습니다.
