# 틱별 기록 비교

Python 3.10 이상에서 표준 라이브러리만 사용한다. `aegithalos.parity.compare(source: Path, pc: Path, output: Path) -> bool`은 원본과 PC의 기록을 한 줄씩 읽고 `output`에 UTF-8 JSON 보고서를 쓴다. 입력 파일이나 게임을 실행하지 않는다.

## 입력

헤더와 BOM이 없는 UTF-8 JSONL 파일 두 개를 준비한다. 각 파일에는 최소 두 프레임이 필요하다.

```jsonl
{"tick":0,"input":"NONE","state":{"x":0},"events":[],"coverage":[]}
{"tick":1,"input":"RIGHT","state":{"x":1},"events":["STEP"],"coverage":["move"]}
```

- 한 줄에 위 다섯 필드만 담는다. `tick`은 0부터 1씩 증가하는 정수다. `input`은 공백 외 문자가 있는 문자열이다.
- `state`는 중첩 구조 안에 문자열, 숫자, 불리언 중 하나 이상을 담은 객체다. `0`과 `false`도 관측값이다.
- `events`는 순서와 반복을 보존하는 문자열 배열이다. `coverage`에는 해당 틱에 관측한 인벤토리 ID를 중복 없이 담는다. 두 배열 모두 비어 있어도 된다.
- 객체 키의 순서는 무시하고 배열의 순서는 비교한다. 불리언, 정수, 소수는 구별한다. 소수는 `Decimal`로 비교하므로 `1.00`과 `1e0`은 같다.
- LF와 CRLF를 지원한다. 마지막 줄바꿈은 선택 사항이다. 빈 줄, 중복 키, 한 줄의 추가 JSON, 잘린 JSON, 비유한 수는 양쪽에 똑같이 있어도 실패한다.

## 보고서

예시의 PC 기록에서 두 번째 줄의 `x`만 2라면 함수는 `False`를 반환하고 다음 차이를 남긴다.

```json
{
  "differences": [
    {"tick":1,"field":"/state/x","reason":"different value","source":1,"pc":2}
  ],
  "matched":false,
  "ticks":2,
  "coverage":["move"]
}
```

`ticks`는 유효한 원본 프레임 수다. `coverage`는 유효한 원본에서 처음 관측한 순서로 ID를 한 번씩 담는다. `differences`의 `field`는 JSON Pointer 경로이며 빈 문자열은 프레임 전체를 가리킨다. 값이 누락된 쪽은 해당 키를 생략해 명시적인 `null`과 구분한다. 형식 오류는 `reason`에 파일 구분과 1부터 세는 줄 번호를 남긴다.

두 입력이 같은 파일이면 `False`를 반환한다. 보고서가 입력 파일을 가리키거나 파일을 읽고 쓸 수 없으면 `OSError`가 발생한다. 기존 보고서는 덮어쓴다.

`True`는 제출한 두 기록의 관측 범위에서만 일치를 뜻한다. 양쪽이 같은 지점에서 끝난 경우 이후 프레임의 존재는 판별할 수 없다. 출처 연결, 전체 인벤토리 충족 여부와 검토 기록은 CLI에서 별도로 확인한다.
