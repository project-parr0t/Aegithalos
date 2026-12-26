# Ghidra로 네이티브 함수 읽기

신뢰하는 Ghidra 설치 폴더와 Python 환경을 직접 지정한다. APK에서 꺼낸 파일은 로더가 읽을 데이터로만 전달한다. 입력 파일이나 생성된 C를 실행하지 않는다. 별도 프로세스가 운영체제 수준의 격리를 제공하지는 않는다.

## 로컬 환경 준비

PyGhidra는 이 기능에만 필요하다. Windows x64에서 CPython 3.10.7, Ghidra 12.2 PUBLIC, Temurin JDK 25.0.4+7, PyGhidra 3.2.0, JPype1 1.5.2, packaging 25.0, typing_extensions 4.16.0 조합을 확인했다. Ghidra 12.2에는 JDK 25 이상이 필요하다. 게임 프로젝트의 JDK 설정은 그대로 둔다.

저장소 루트에서 PowerShell로 실행한다. 설치 폴더 두 곳은 로컬 경로에 맞춘다. 아래 명령은 Ghidra에 동봉된 wheel만 사용한다.

```powershell
$ghidra = 'C:\tools\ghidra_12.2_PUBLIC'
$env:JAVA_HOME_OVERRIDE = 'C:\Program Files\Eclipse Adoptium\jdk-25.0.4.7-hotspot'
$env:AEGITHALOS_GHIDRA_INSTALL = $ghidra
$venv = '..\ghidra-validation\venv'
py -3.10 -m venv $venv
$python = Join-Path $venv 'Scripts\python.exe'
$wheels = Join-Path $ghidra 'Ghidra\Features\PyGhidra\pypkg\dist'
& $python -I -B -m pip --disable-pip-version-check install --no-index --no-cache-dir --no-compile --find-links $wheels pyghidra
& $python -B -X utf8 -m unittest -v tests.test_ghidra
```

`AEGITHALOS_GHIDRA_INSTALL`은 실제 Ghidra 통합 테스트를 켠다. 변수가 없으면 두 통합 테스트가 건너뛰기로 표시된다. 테스트는 512바이트 ELF를 직접 만들어 두 반환값과 제어 흐름이 끊긴 변형을 확인한다.

## 실행

[헤드리스 분석](analysis.md)에 따라 `audit`으로 등록한 APK에서 ABI와 라이브러리 경로를 선택한다. ABI마다 별도로 실행한다.

```powershell
& $python -B -X utf8 -m aegithalos decompile ..\case ghidra ..\source.apk $ghidra --member lib/arm64-v8a/libgame.so
```

직접 호출할 때는 이미 분리한 파일 하나와 아직 존재하지 않는 출력 경로를 넘긴다.

```python
from pathlib import Path
from aegithalos.ghidra_headless import decompile

decompile(Path("C:/tools/ghidra_12.2_PUBLIC"), Path("sample.so"), Path("out-001"))
```

호출마다 독립된 Python 프로세스에서 헤드리스 JVM을 시작한다. ELF·PE·Mach-O 로더만 허용한다. Ghidra가 정적 분석으로 찾은 외부 참조 이외의 함수를 주소순으로 디컴파일한다. 입력과 C 출력은 각각 최대 512 MiB, JVM 힙은 2 GiB, 함수는 10만 개까지 허용한다. 함수당 디컴파일 제한은 30초, 프로세스 제한은 1,800초다.

## 외부 참조와 실제 함수 구별하기

ELF 로더가 외부 함수를 가리키기 위해 할당한 가상 주소에는 실행할 명령이 없을 수 있습니다. Ghidra가 외부 블록으로 식별하고 초기화된 바이트도 없는 항목은 `inventory.json`의 `externalReferences`에 이름·주소·블록을 기록합니다. 호출부와 외부 동작은 별도로 검토해 주세요. 실제 명령이 있는 전달 함수와 내부 함수의 해석 실패는 계속 미완료로 처리합니다.

## 결과 판정

직접 호출은 성공 시 `None`을 반환한다. CLI의 결과 위치는 `<case>/analysis/ghidra-<작업 ID>/output/`이다.

- `functions.c`에는 성공한 함수의 C 의사 코드를 UTF-8로 저장한다.
- `inventory.json`에서 입력의 `sha256`, Ghidra의 `language`, 함수 목록 `functions`를 확인한다. 분석 메시지가 있으면 `analysisLog`에 앞 16,384자를 남긴다.
- 함수별 `name`과 진입 주소 `address`를 대조한다. 성공한 함수는 `error`가 `null`이다. `functions.c`를 바이트로 읽고 `offset`부터 `size`바이트를 잘라 UTF-8로 디코딩한다. `warning`은 추가 검토가 필요한 디컴파일러 메시지다.
- 실패한 함수는 `offset`이 `null`, `size`가 0이며 `error`에 사유가 남는다. 제어 흐름을 잘라 낸 Ghidra 연산자 `halt_baddata`, `halt_unimplemented`, `halt_missing`도 실패로 처리한다.

함수가 없거나 하나라도 실패하면 `ValueError`를 발생시킨다. 설치 오류, 실행 중단, 제한 초과, 파일 오류도 `ValueError` 또는 `OSError`로 전달한다. 강제 종료나 전체 작업 실패 시 목록이 없을 수 있다. 기존 출력은 덮어쓰지 않으므로 재시도할 때 새 경로를 사용한다.

CLI의 `INCOMPLETE`는 누락을 조사해야 한다는 뜻이다. `REVIEW_REQUIRED`에서도 미발견 함수, 간접 호출, 자료형 추정과 경고를 원본 명령이나 독립된 관측 기록으로 검토한다. C 출력만으로 원본과의 의미론적 동등성을 확정할 수 없다.
