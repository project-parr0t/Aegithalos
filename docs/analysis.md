# 헤드리스 분석

원본 소스·명세·실제 관측으로 전이의 의미를 정할 수 없거나 구현 누락이 의심되면 정적 분석을 병행한다. 별도 격리 환경에서 신뢰하는 도구를 실행하고 원본 앱이나 라이브러리를 로드해 실행하지 않는다. 작업 폴더에는 분석 원문과 경로가 남으므로 공개 배포물에서 제외한다.

## 선택

| 단서 | 조사 방법 |
| --- | --- |
| Java, Kotlin, DEX, Android 생명주기 | JADX CLI로 진입점, 상태 변경, 분기와 호스트 호출을 추적한다. 다중 DEX의 모든 파일을 확인한다. |
| JNI, 네이티브 엔진, ABI별 라이브러리 | Ghidra의 헤드리스 디컴파일러로 함수별 출력과 실패를 조사한다. 호출 규약과 주소, 필드 너비·부호·순서를 대조한다. |
| 혼합 구현 | 두 경로를 병렬로 추적한다. 등록 테이블과 호출자·피호출자에서 데이터 단위와 콜백 순서를 맞춘다. |
| 스크립트·엔진 데이터 | 호스트의 로더와 인터프리터를 먼저 확인한다. 테이블 참조·명령 길이·분기 목적지와 실제 소비자를 추적한다. |

## 실행

`audit`으로 고정한 원본 APK 또는 `register`로 확인한 구성 파일을 입력한다. 경로 예시는 환경에 맞춘다. Windows에서는 JADX의 `bin/jadx.bat` 경로를 쓴다.

```console
python -m aegithalos decompile ../case jadx ../source.apk /opt/jadx/bin/jadx
python -m aegithalos decompile ../case jadx ../source.apk /opt/jadx/bin/jadx --member classes2.dex
python -m aegithalos decompile ../case ghidra ../source.apk /opt/ghidra --member lib/arm64-v8a/libgame.so
```

JADX는 APK·DEX·JAR·CLASS의 코드를 분석한다. Ghidra는 [PyGhidra 설치 및 실행 조건](ghidra.md)을 확인한다. `--member`는 정적 검사를 마친 APK 안의 정확한 DEX 또는 SO 하나만 허용한다. 임시 분석 파일을 만든 뒤 원본과 해시를 다시 대조하며 PC 프로젝트로 가져오지 않는다.

## 해석과 검토

각 실행은 `analysis/<작업 ID>/`에 입력 해시, 요청, 결과를 남긴다. JADX의 로그·파일 색인·본문 또는 Ghidra의 함수별 주소·의사 코드와 실패를 검토한다. 반환값, 예외 경로, 인덱스의 단위, 인라인 처리, 지연 실행과 이벤트 순서를 원본 명령 또는 독립적인 관측으로 검증한다. 분석 결과로 추정한 이름이 원본 의미를 보장하지 않는다.

`baseline.json`의 `analysis`에 모든 실행 ID별 검토 근거를 남긴다. 실패한 실행에는 재분석 결과나 원본 명령 대조 등 대체 근거까지 필요하다.

```json
{
  "jadx-작업ID": {"review":"evidence/dex.md","reviewSha256":"검토 파일 해시"},
  "ghidra-작업ID": {"review":"evidence/abi.md","reviewSha256":"검토 파일 해시","alternativeEvidence":"evidence/instructions.md","alternativeSha256":"대체 근거 파일 해시"}
}
```

근거가 없으면 해당 ID의 상태는 미완료다. 다른 독립 영역은 계속 분석한다.
