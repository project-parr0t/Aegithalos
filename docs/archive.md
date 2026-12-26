# Internet Archive에서 소프트웨어 후보 찾기

`archive`를 직접 실행하면 [Internet Archive 상세 검색](https://archive.org/advancedsearch.php)에 HTTPS 요청을 한 번 보낸다. 입력한 값 중 **검색어와 페이지 번호**만 전송한다. 공개된 작품명이나 주제어를 사용하고 개인정보, 인증 정보, 로컬 경로는 입력하지 않는다. 서버는 검색어와 접속 IP를 기록할 수 있다.

## 검색과 로컬 확인

이미 초기화한 작업 폴더를 `CASE`로 가정한다. 첫 명령은 온라인 검색 결과를 저장하고, 두 번째 명령은 그 파일을 오프라인으로 읽어 후보와 오류를 정리한다.

```console
python -m aegithalos archive CASE "FreeDOS 1.2" 1 CASE/archive-1.jsonl
python -m aegithalos catalog CASE CASE/archive-1.jsonl CASE/candidates.json
```

- 검색어는 공백만으로 구성되지 않은 인쇄 가능한 1~200자다. 앞뒤 공백을 제거한 문구를 소프트웨어 항목의 제목(`title`) 또는 주제어(`subject`)에서 찾는다. 검색 연산자와 URL을 직접 실행하지 않는다.
- 페이지는 1부터 시작하며 식별자 오름차순으로 최대 25건을 요청한다. 다음 페이지가 필요하면 페이지 번호와 출력 파일명을 모두 바꾼다. 검색 색인이 바뀌면 페이지별 내용도 달라질 수 있다.
- Python 3.10 이상에서 `aegithalos.archive.search(query: str, page: int, output: pathlib.Path) -> None`으로도 호출할 수 있다. 표준 라이브러리만 사용한다.

## 결과의 의미

UTF-8 JSONL 파일에 항목마다 한 줄을 쓴다. 검색 결과가 없으면 빈 파일을 만들고 기존 파일은 덮어쓰지 않는다.

```json
{"title":"FreeDOS 1.2","url":"https://archive.org/details/fd-12-cd"}
```

제목의 한글, 기호, 이모지를 보존하며 줄바꿈과 따옴표는 JSON 규칙으로 이스케이프한다. 제목이 없거나 유효한 문자열이 아니거나 공백뿐이면 식별자를 쓴다. 상세 페이지 주소는 [공식 식별자 규칙](https://archive.org/developers/metadata-schema/index.html#archive-org-identifiers)에 맞는 값으로만 만든다. 첫 글자는 ASCII 영문자 또는 숫자이고 이후에는 `_`, `-`, `.`도 허용하며 전체 길이는 최대 100자다.

검색에서는 `identifier`와 `title`만 요청한다. 로컬 색인의 선택 필드인 `package`, `version`, `sha256`은 추정해서 넣지 않는다. 검색어, 페이지와 조회 시각은 작업 원장에 따로 기록한다.

## 제한과 실패 처리

- 리디렉션을 따라가지 않는다. HTTP 200의 `application/json` 응답만 처리한다. 소켓 작업별 제한은 8초이고 본문을 읽을 때마다 요청 시작 후 20초가 지났는지 확인한다. DNS 조회나 진행 중인 읽기 때문에 실제 대기 시간은 20초를 넘을 수 있다.
- 응답 본문은 최대 256 KiB, 로컬 색인 한 줄은 줄바꿈을 제외한 UTF-8 기준 64 KiB다. 한도 초과, 잘린 응답, 검색 오류, 잘못된 JSON이나 식별자가 있으면 해당 페이지를 저장하지 않는다. 오류가 발생하면 원인을 확인한 뒤 다시 요청한다.
