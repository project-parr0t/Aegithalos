# APK 후보 탐색

로컬 백업은 `scan`으로, 보관소에서 받은 JSONL 목록은 `catalog`로 검색할 수 있습니다. 두 검색 결과의 구조가 같으므로 후보와 오류를 같은 방식으로 검토하실 수 있습니다.

Python 3.10 이상에서 표준 라이브러리만 사용합니다. 두 함수 모두 경로 인자로 `pathlib.Path`를 받아 새 UTF-8 JSON 파일을 만듭니다. 상위 폴더가 없으면 생성하며 기존 파일은 덮어쓰지 않습니다. 반환값은 `None`입니다. APK를 설치하거나 실행하지 않으며 색인의 URL에 접속하지 않습니다.

```python
from pathlib import Path
from aegithalos.discovery import scan, catalog

scan(Path("backups"), "", Path("reports/local.json"))
catalog(Path("archive.jsonl"), "퍼즐", Path("reports/archive.json"))
```

## 공통 결과

| 필드 | 의미 |
| --- | --- |
| `schemaVersion` | 정수 `1` |
| `mode` | `scan` 또는 `catalog` |
| `source` | 입력 디렉터리 또는 색인 파일의 실제 절대 경로 |
| `query` | 입력한 검색어. 빈 문자열은 전체, 그 외에는 유니코드 대소문자를 구별하지 않는 부분 문자열 검색 |
| `candidates` | 검색에 일치한 항목 배열. 로컬 파일은 `status`를 확인해야 합니다. |
| `issues` | 입력 전체에서 발견한 문제 배열. 필터와 관계없이 `code`와 위치(`path` 또는 `line`)를 보존합니다. |

## 로컬 파일 검색

`scan(directory, query, output)`은 하위 폴더까지 일반 파일을 조사합니다. 하위 심볼릭 링크와 Windows 재분석 지점은 건너뜁니다. ZIP 시작 시그니처로 확장자 없는 파일도 찾으며, `.apk`, `.apks`, `.apkm`, `.xapk`, `.zip` 파일은 시그니처가 손상돼도 기록합니다. 검색 대상은 상대 경로와 SHA-256입니다.

각 항목에는 `path`(입력 기준, 구분자 `/`), `size`(바이트), `sha256`(원본 전체의 소문자 16진수), `status`가 들어갑니다. 읽지 못한 값은 생략합니다. 경로를 문자열 순으로 정렬하며, 같은 해시가 다시 나오면 `duplicateOf`에 첫 경로를 씁니다. 검색 조건으로 첫 경로가 제외돼도 이 값은 유지됩니다.

| 상태 또는 문제 코드 | 판정 근거 |
| --- | --- |
| `APK` | ZIP 루트의 유일한 `AndroidManifest.xml`이 길이·CRC 검사에 통과하고 텍스트 XML 또는 Android 바이너리 XML에서 `manifest` 루트를 확인함 |
| `MISSING_MANIFEST`, `DUPLICATE_MANIFEST`, `INVALID_MANIFEST` | 루트 매니페스트 누락, 중복, 형식 오류 또는 금지된 DTD |
| `INVALID_ZIP`, `TRUNCATED_ZIP` | ZIP 구조·CRC 오류 또는 ZIP 시작부만 남았거나 끝 레코드가 없거나 불완전함 |
| `SPLIT_CONTAINER` | 분할 ZIP 표식이 있거나 루트 매니페스트 없이 내부에 `.apk` 항목이 있음. 후자에는 항목 수 `nestedApks`를 기록함 |
| `ZIP64_UNSUPPORTED`, `UNSUPPORTED_ZIP` | ZIP64 끝 레코드, 암호화된 매니페스트, 미지원 ZIP 기능 또는 저장·Deflate 이외의 매니페스트 압축 방식 |
| `FILE_LIMIT`, `DIRECTORY_LIMIT`, `MANIFEST_LIMIT` | 각각 파일 2 GiB, ZIP 중앙 디렉터리 8 MiB, 매니페스트 압축 전후 4 MiB 한도 초과 |
| `READ_ERROR`, `SOURCE_CHANGED`, `DEPTH_LIMIT` | 읽기 실패, 검사 중 크기·수정 시각 변경이나 조기 EOF, 깊이 64에 도달한 하위 디렉터리 |

파일 크기 한도를 넘거나 검사 중 변경된 파일에는 해시를 부여하지 않습니다. ZIP 내부에서는 매니페스트만 읽고 내부 APK를 풀지 않습니다. 바이너리 XML은 청크 경계와 루트 이름 등 후보 식별에 필요한 구조만 확인합니다. 서명, 설치 가능성, 다른 엔트리의 무결성, 개별 분할 APK의 의존성은 별도 확인이 필요합니다.

## 오프라인 색인 검색

`catalog(index, query, output)`은 UTF-8 JSONL을 한 줄씩 읽습니다. `aegithalos.archive.search`가 생성한 기본 형식과 선택 필드를 추가한 형식을 모두 지원합니다.

```jsonl
{"title":"퍼즐 🎮 / 한글판 [v1]","url":"https://archive.org/details/example-1"}
{"title":"퍼즐","url":"https://example.invalid/item/2","package":"dev.example.puzzle","version":"1.2","sha256":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}
```

- `url`은 호스트가 있고 로그인 정보가 없는 HTTP 또는 HTTPS 문자열입니다. 포트 번호를 지정하면 1~65535 범위여야 합니다. 제목 `title`은 공백이나 기호를 포함한 원문을 보존합니다. 제목이 비어 있거나 없으면 `identifier` 문자열, 그다음 `archive.org/details/{식별자}`의 식별자를 사용합니다.
- `package`는 문자열, `version`은 문자열 또는 유한한 숫자, `sha256`은 64자리 16진수입니다. 생략하거나 `null`을 쓰면 결과에서 빠집니다. 색인에 적힌 해시는 소문자로 변환해 표시합니다. 검색 중에는 실제 파일을 내려받아 해시를 대조하지 않습니다.
- 위 다섯 필드의 값에서 검색합니다. 결과에는 원본 줄 번호 `line`(1부터 시작)을 추가합니다. 빈 줄은 번호에 포함하고 건너뜁니다. 나머지 필드는 출력하지 않습니다.
- 줄바꿈을 제외한 한 줄이 64 KiB를 넘으면 `LINE_LIMIT`, 잘못된 UTF-8·JSON이나 중복 키는 `INVALID_JSON`, 필드 오류는 `INVALID_METADATA`로 기록하고 다음 줄로 진행합니다.

한 번에 탐색하는 경로가 100,000개를 넘거나 색인 오류가 100,000건을 넘으면 `ValueError`로 중단합니다. 원본 경로·출력 파일 오류는 호출자에게 전달합니다.
