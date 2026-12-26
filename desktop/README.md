# 데스크톱 재생 예제 명세

독립 검증용으로 만든 도형과 동작이다. 아래 값만으로 기대 추적 파일을 작성할 수 있다. 원본 APK나 게임 데이터는 사용하지 않는다.

## 입력과 틱

`dev.aegithalos.desktop.Desktop.run(Path inputs, Path output, boolean visible) throws IOException`은 입력 파일 하나를 읽고 별도 경로에 추적 파일 하나를 쓴다.

Python에서 PC 배포판을 시작할 때 쓸 메인 클래스는 `dev.aegithalos.desktop.Desktop`이다. 인수 형식은 `Desktop <inputs> <output> [show]`다. 두 경로는 각각 별도 인수로 전달한다. 세 번째 인수를 생략하면 숨김 모드로 재생하고 소문자 `show`를 주면 창을 표시한다. 잘못된 인수나 재생 오류가 발생하면 프로세스는 0이 아닌 코드로 종료한다. 호출자는 종료 코드가 0일 때만 출력 파일을 읽는다.

- UTF-8 텍스트 한 줄이 한 틱이다. 첫 줄 맨 앞의 UTF-8 BOM은 허용한다. 줄 끝은 LF, CRLF 또는 CR이며 마지막 줄바꿈은 선택 사항이다.
- 정확히 `NONE`, `LEFT`, `RIGHT`, `ATTACK` 중 하나를 대문자로 쓴다. 빈 파일, 빈 줄, 공백, 주석, 알 수 없는 토큰과 잘못된 UTF-8은 `IOException`으로 거부한다.
- 초기 상태는 `x = 0`, `attackTicks = 0`이다. 첫 입력이 0번 틱이다. 매 틱은 125 ms이며 프레임 속도와 무관하게 입력 하나당 한 번만 갱신한다. 갱신 후의 상태로 화면과 기록을 만든다.

## 전이 규칙

1. `LEFT`는 x에서 1을 빼고 `RIGHT`는 1을 더한다. 결과를 정수 범위 −4부터 4까지로 제한한다. 나머지 입력은 x를 유지한다. 공격 중에도 이동할 수 있다.
2. 틱 시작 시 `attackTicks`가 0이고 입력이 `ATTACK`이면 2로 설정하고 `"ATTACK"` 이벤트를 한 번 낸다.
3. 틱 시작 시 `attackTicks`가 양수이면 입력에 관계없이 1을 뺀다. 0이 되는 틱에 `"ATTACK_END"` 이벤트를 한 번 낸다. 이 틱을 포함해 공격 중 받은 공격 입력은 저장하거나 재시작하지 않는다. 이외의 경우에는 0을 유지한다.
4. 이벤트가 없으면 `events`는 `[]`다. 이 예제의 관측 ID는 두 개다. x가 실제로 바뀐 틱에만 `["move"]`, 공격이 시작된 틱에만 `["attack"]`을 `coverage`에 쓴다. 그 외에는 `[]`다. 매 틱 새로 기록한다.

## 독립 검증용 예시

입력 파일의 전체 내용은 다음과 같다.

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

기대 출력은 헤더와 BOM 없이 UTF-8로 기록한 JSONL이다. 각 줄은 LF로 끝난다. 초기 상태나 마지막 화면 대기 시간을 별도 줄로 쓰지 않는다.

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

GLFW를 단독 소유하는 메인 스레드에서 호출한다. 두 모드 모두 실제 창과 OpenGL 3.2 코어 컨텍스트를 만들 수 있는 환경이 필요하다. 숨김 모드에서도 그래픽 드라이버와 윈도 시스템이 필요하다.

- 논리 화면은 320 × 180이다. 좌상단이 원점이며 오른쪽과 아래쪽이 양수다. 로봇의 중심 열은 `160 + 32 * x`다. 공격이 유지되는 두 틱 동안 오른쪽에 빛나는 칼날이 나타난다.
- 두 모드가 같은 프레임버퍼를 그린다. 좌상단 기준 사각형 `(x, y, w, h)`의 OpenGL 왼쪽 아래 좌표는 `(x, 180 - y - h)`다. 한 픽셀의 행은 `179 - y`다. 표시할 때는 다시 뒤집지 않는다.
- 매 틱 화면 위쪽, 바닥, 현재 로봇과 칼날 위치의 픽셀을 읽어 예상 색과 대조한다. 검증 실패는 `IOException`으로 보고한다.
- `visible=false`이면 화면 대기 없이 재생한다. `true`이면 틱마다 화면을 표시하고 마지막 장면을 약 2초간 더 보여 준다. 창을 닫으면 남은 입력은 숨김 모드로 계속 처리한다. 표시 시간은 기록에 영향을 주지 않는다.
