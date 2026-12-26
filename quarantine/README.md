# APK 정적 검사와 승인 자료 분리

먼저 `audit.json`에서 검토할 항목을 확인해 주세요. 원본과 자료의 해시를 승인 파일에 함께 기록하면, 검토한 파일만 별도 폴더로 내보낼 수 있습니다.

Python 3.10 이상에서 표준 라이브러리만 사용합니다. 원본 APK를 읽기 전용으로 열고, 앱·스크립트·네이티브 라이브러리·미디어를 실행하거나 재생하지 않습니다. 원본을 수정하거나 APK를 다시 패키징하지 않습니다. 승인한 이미지와 음원만 새 디렉터리에 복사해 앱 로직이 복구 자료에 섞이지 않도록 합니다.

## 검사와 승인

```python
from pathlib import Path
from aegithalos.quarantine import audit, export

apk = Path("source.apk")
audit(apk, Path("audit.json"))
# 보고서를 검토하고 별도의 approvals.json을 작성한 뒤 실행합니다.
export(apk, Path("approvals.json"), Path("approved"))
```

두 함수 모두 성공 시 `None`을 반환합니다. 보고서 파일과 대상 디렉터리는 아직 존재하지 않아야 하며, 상위 디렉터리는 미리 만들어 주세요. 입력 오류는 `ValueError`, 파일 시스템 오류는 `OSError`로 전달합니다. CLI를 사용할 때는 초기화한 케이스에서 `python -m aegithalos audit CASE SOURCE.apk`와 `python -m aegithalos export CASE SOURCE.apk approvals.json`을 순서대로 실행합니다.

### 보고서

UTF-8 JSON의 최상위 `sha256`은 서명 블록과 ZIP 주석을 포함한 APK 전체의 SHA-256입니다. `entries`에는 디렉터리를 포함해 각 ZIP 항목이 한 번씩 나옵니다.

| 필드 | 의미 |
| --- | --- |
| `path` | 대소문자를 보존한 APK 내부 경로 |
| `sha256`, `bytes` | 압축을 푼 원본 바이트의 SHA-256과 길이 |
| `decision` | 사람이 검토할 후보는 `REVIEW`, 내보낼 수 없으면 `EXCLUDE` |
| `reason` | `PNG`, `PCM_WAV`, `markers`, `unsupported-or-invalid` 중 하나 |
| `markers` | 발견한 표식의 문자열 배열. 예를 들어 `permission:android.permission.INTERNET`, `service:service`, `tracking:firebase`, `dynamic-loading:dexclassloader`가 기록됩니다. |

텍스트와 바이너리에서 권한, 서비스, 컴포넌트, 추적 SDK, 동적 로딩, 실행, 네트워크, 식별자 관련 문자열과 실행 파일 등의 서명을 찾습니다. [Android 바이너리 XML](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/libs/androidfw/include/androidfw/ResourceTypes.h)의 매니페스트 문자열 풀은 UTF-8과 UTF-16LE를 해석합니다. 최대 8 MiB, 문자열 65,536개까지 처리합니다. 범위를 넘거나 해석에 실패하면 표식을 남깁니다. [DEX](https://source.android.com/docs/core/runtime/dex-format)는 바이트를 순회하면서 문자열에 포함된 ASCII 식별자를 찾습니다.

표식은 검토할 단서입니다. 실제 호출이나 권한 사용을 입증하지 않으며, 사용하지 않는 문자열도 표시될 수 있습니다. 난독화·암호화·런타임 조합·중첩 파일 안의 동작은 놓칠 수 있습니다. DEX 명령어 분석, 앱 설치 가능 여부, 서명 유효성 검증은 수행하지 않습니다.

### 승인 파일

`REVIEW` 항목 중 승인할 자료를 고른 뒤 `path`와 `sha256`만 아래 형식의 별도 UTF-8 JSON 파일에 저장해 주세요. 예시의 해시는 형식만 보여 주므로 반드시 실제 값으로 바꿔 주세요.

```json
{
  "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "entries": [
    {
      "path": "assets/title.png",
      "sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    }
  ]
}
```

승인 파일은 최대 2 MiB이며 한 항목 이상을 명시해야 합니다. 해시는 소문자 16진수 64자리입니다. 추가 필드, 중복 키·경로, 누락된 항목, 해시 불일치, 제외 항목은 전체 요청을 실패시킵니다. 보고서를 그대로 제출할 수 없습니다. 승인 파일을 쓸 수 있는 사람이 곧 승인 권한자이므로 원본과 분리해 보호합니다.

## 내보내기 범위

`assets/` 또는 `res/` 아래에서 확장자와 내용이 맞고 표식이 없는 항목만 원래 상대 경로와 바이트 그대로 보존합니다. 항목당 64 MiB까지 허용합니다.

- [PNG](https://www.w3.org/TR/png-3/)는 비인터레이스 회색조·RGB 및 각각의 알파 채널 형식으로 채널당 8 또는 16비트를 지원합니다. 각 변은 1~8192픽셀입니다. IHDR, 연속된 IDAT, IEND만 허용하며 최대 4,096개 청크의 순서·길이·CRC, 단일 zlib 스트림, 행 길이·필터와 파일 끝을 검사합니다. 필터 바이트를 포함한 해제량은 이미지당 64 MiB, APK당 합계 512 MiB까지입니다. 잘못된 이미지의 검증 시도도 총량에 포함합니다.
- [WAV](https://www.mmsp.ece.mcgill.ca/Documents/AudioFormats/WAVE/WAVE.html)는 RIFF/WAVE의 16바이트 `fmt `와 비어 있지 않은 `data` 청크만 허용합니다. 정수 PCM, 모노 또는 스테레오, 8~192 kHz, 8·16·24·32비트를 지원합니다. 길이·전송률·프레임 정렬과 홀수 길이 패딩을 확인합니다.
- 팔레트·부가 청크·애니메이션을 포함한 PNG, JPEG, WebP, Ogg, MP3, 추가 메타데이터가 있는 WAV, XML·스크립트·실행 파일·미확인 형식은 제외합니다. 임의의 픽셀이나 PCM 샘플에 숨긴 정보의 부재까지 보증할 수 없습니다. 분리된 자료도 데이터로만 다룹니다.

## 처리 한도와 실패 동작

- [ZIP32](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT) 단일 볼륨, UTF-8 경로, 저장 또는 DEFLATE 방식을 지원합니다. APK는 4 GiB 미만, 중앙 디렉터리 16 MiB, 항목 32,768개, 항목당 해제량 512 MiB, 총 해제량 4 GiB까지입니다. 1 MiB를 넘는 항목은 압축 크기의 200배까지 허용합니다. 정렬 패딩을 포함한 APK 서명 블록은 최대 64 MiB입니다.
- ZIP 경로는 최대 512바이트, 24단계입니다. 전체 경로 요소는 131,072개, 표식 문자열의 합은 8 MiB까지입니다. 경로 이탈, 링크·특수 파일, 장치명, 역슬래시, 물결표, 중복 이름, 대소문자·유니코드 정규화 충돌과 파일·디렉터리 충돌은 아카이브 전체를 거부합니다.
- APK를 64 KiB 단위로 읽으며 ZIP 헤더, 실제 해제 길이, CRC와 해시를 대조합니다. 내보낼 때도 같은 검사를 수행합니다. 중간 결과는 같은 파일 시스템의 임시 디렉터리에 두고, 모든 검증이 끝나면 지정한 경로에 결과를 저장합니다. 정상적인 예외 처리 시 임시 결과를 정리합니다. 실행 중 다른 프로세스가 경로를 바꾸지 않는 신뢰할 수 있는 로컬 상위 디렉터리를 사용합니다. 강제 종료나 디스크 장애 시 임시 디렉터리가 남을 수 있습니다.
- ZIP64, 분할 APK, 암호화된 아카이브나 한도 초과 자료는 원본과 해시를 보존합니다. 분할 파일은 CLI의 `register`로 원본 명세만 등록할 수 있습니다. 미지원 미디어는 별도 검토 대상으로 남기고 형식별 검증기를 추가한 뒤 새로 검사하고 승인합니다. 확장자 변경이나 승인 JSON 편집으로 제외 결정을 해제할 수 없습니다.

## 검증

저장소 루트에서 `python -B -m unittest -v tests.test_quarantine`을 실행합니다. 합성 APK를 공개 API에 전달해 원본 불변성, 선택한 파일의 바이트 일치, AXML 두 인코딩, 블록 경계를 넘는 DEX 표식, 경로·링크 충돌, 손상된 미디어와 ZIP, 승인 오류 및 마지막 항목 실패 시 정리를 확인합니다. 실제 게임과의 동작 동등성은 이 검증 범위에 포함되지 않습니다.
