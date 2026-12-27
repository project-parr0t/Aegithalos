# Aegithalos

Aegithalos는 오래된 Android 게임의 원본을 찾고, PC 이식본이 원본과 같은 방식으로 동작하는지 검증하는 Python 도구입니다.

**복구의 목표는 원본과의 의미론적 1:1 동등성입니다.** 예를 들어 같은 버튼을 눌러도 주변 상황에 따라 공격하거나 대화를 시작하는 게임이라면, 두 동작을 구분하는 조건과 입력 시점, 화면에 나타나는 결과까지 일치해야 합니다. Aegithalos는 두 실행 기록이 처음 달라지는 시점을 찾고, 수정 후에도 같은 문제가 재발하는지 추적합니다.

[복구 절차](docs/fieldwork.md) · [동등성 판정 기준](docs/equivalence.md) · [실패 유형별 진단](docs/failures.md) · [에이전트용 스킬](skills/aegithalos/SKILL.md)

## 시작하기

처음 사용하신다면 아래 예제로 입력 재생과 기록 비교를 먼저 확인해 보세요. 원본 APK 없이도 실행할 수 있습니다.

| 작업 | 필요한 환경 |
| --- | --- |
| 원본 탐색, 정적 검사, 기록 비교 | Python 3.10 이상과 표준 라이브러리 |
| PC 게임 예제 빌드 및 실행 | JDK 21, OpenGL 3.2를 지원하는 그래픽 환경. Gradle Wrapper가 포함되어 있습니다. |
| Java·DEX 및 네이티브 코드 분석 | 필요에 따라 [JADX 또는 Ghidra와 PyGhidra](docs/analysis.md)를 준비해 주세요. |

저장소 루트에서 다음 명령을 실행해 주세요. `../case`는 작업 기록을 보관할 폴더입니다. 다른 버전이나 지역판을 분석하실 때는 별도의 폴더를 사용해 주세요.

```console
python -m aegithalos init ../case
python -m aegithalos context ../case
```

처음 한 번은 [trustworthy-worker-agent](https://github.com/project-parr0t/trustworthy-worker-agent) 사용 여부를 묻습니다. 사용하시려면 초기화 전에 `TRUSTWORTHY_SKILL` 환경 변수에 설치본의 `skills/epistemic-execution-audit/SKILL.md` 경로를 지정해 주세요. 이미 선택하셨다면 초기화 명령에 `yes 경로/SKILL.md` 또는 `no`를 붙여 답을 전달할 수 있습니다.

작업을 재개하거나 서브에이전트에게 넘겨도 같은 선택이 유지됩니다. 사용을 선택하신 경우 매번 스킬 본문과 두 참조 파일의 해시를 확인합니다. 총괄 에이전트와 각 작업자는 `context`가 출력하는 지침을 읽고 적용합니다.

### 예제 게임 실행하기

Windows PowerShell에서는 아래 명령을 사용합니다. macOS와 Linux에서는 첫 줄의 `.\desktop\gradlew.bat`을 `./desktop/gradlew`로 바꿔 주세요. 첫 빌드에서 Gradle이 필요한 라이브러리를 내려받습니다.

```powershell
.\desktop\gradlew.bat -p desktop clean test installDist distZip
python -m aegithalos play ../case examples/inputs.txt ../case/pc.jsonl --show
python -m aegithalos compare ../case examples/expected.jsonl ../case/pc.jsonl ../case/compare.json
```

[예제 게임](desktop/README.md)이 8틱 동안 이동과 공격을 재생합니다. 예상 동작과 일치하면 터미널에 `TRACE_MATCH`가 표시됩니다. 차이가 있으면 `compare.json`의 `differences`에서 해당 틱과 두 값을 확인할 수 있습니다. 다시 실행하실 때는 새 출력 파일명을 지정해 주세요.

## 실제 게임 복구하기

게임마다 자료 형식과 동작이 다르므로 원본을 관측하는 방법과 PC 구현은 해당 게임에 맞게 준비해야 합니다.

### 1. 원본 후보 찾기

보유하신 백업에서 APK 후보를 찾으려면 다음 명령을 실행해 주세요.

```console
python -m aegithalos find ../case ../backups ../case/local.json
```

`local.json`에는 파일별 검사 상태와 SHA-256 해시, 중복 여부가 기록됩니다. 판본을 결정하기 전에 출처와 버전, 지역, 분할 파일 구성을 함께 확인해 주세요.

온라인 보관소에서 단서를 찾으실 때는 `archive`로 메타데이터를 수집하고 `catalog`로 목록을 검색할 수 있습니다. 아래의 `Title`을 찾으시는 작품명으로 바꿔 주세요.

```console
python -m aegithalos archive ../case "Title" 1 ../case/page1.jsonl
python -m aegithalos catalog ../case ../case/page1.jsonl ../case/candidates.json
```

세 명령 중 `archive`만 [Internet Archive](https://archive.org/advancedsearch.php)에 검색어를 전송합니다. 다른 보관소의 목록은 [오프라인 색인 규격](discovery/README.md)에 맞춰 사용할 수 있습니다.

### 2. 원본 검사 및 자료 분리

단일 APK는 `audit`으로 검사합니다. 원본 파일은 그대로 보존됩니다.

```console
python -m aegithalos audit ../case ../source.apk
```

`audit.json`에서 실행 코드와 네트워크 통신, 추적 기능, 동적 로딩에 관한 단서를 확인해 주세요. 문자열만으로 실제 동작을 판단하기 어렵다면 [헤드리스 분석 안내](docs/analysis.md)에 따라 DEX는 JADX로, 네이티브 라이브러리는 Ghidra로 분석할 수 있습니다.

PC로 옮길 자료를 검토하셨다면 [승인 파일 작성법](quarantine/README.md)에 따라 `approvals.json`을 준비해 주세요. 다음 명령은 경로와 해시가 일치하고 형식 검사를 통과한 PNG 및 PCM WAV만 새 폴더로 내보냅니다.

```console
python -m aegithalos export ../case ../source.apk ../approvals.json
```

<details>
<summary>여러 APK나 OBB가 한 판본을 구성하는 경우</summary>

새 작업 폴더를 초기화한 후 `audit` 대신 아래 명령을 사용해 주세요.

```console
python -m aegithalos register ../case ../sources.json
```

`sources.json`의 `parts`에 구성 파일을 모두 기재해 주세요. 각 경로는 목록 파일 기준의 상대 경로 또는 절대 경로로 지정할 수 있습니다.

```json
{
  "title": "Title",
  "version": "1.0-region",
  "engine": "custom",
  "parts": [
    {"file": "base.apk", "sha256": "실제 파일의 SHA-256 해시"}
  ]
}
```

`register`는 구성 파일의 동일성만 확인하므로 이 작업에서는 `export`를 사용할 수 없습니다. 각 APK는 별도로 검사해 주세요. 이후 `verify`의 원본 인자에는 `../sources.json`을 지정합니다.

</details>

### 3. 작업 분담과 PC 이식

```console
python -m aegithalos plan ../case
python -m aegithalos new-port ../case ../game
```

`plan`은 11개 분야의 작업 지시서와 검증 양식을 만듭니다. 총괄 에이전트가 지시서를 서브에이전트에 배정하며, CLI가 외부 에이전트 서비스에 직접 접속하지는 않습니다.

| 파일 | 담당자와 기록할 내용 |
| --- | --- |
| `baseline.json` | 원본 조사자가 기능, 분기, 관측할 상태와 자료형을 정리합니다. |
| `workers/*.json` | 분야별 담당자가 구현 위치와 근거를 기록하고 독립 검토자가 확인합니다. |
| `runs.json` | 원본과 PC에서 각각 수집한 [틱별 실행 기록](parity/README.md)과 실행 영수증을 연결합니다. |

`new-port`는 Gradle·Java·LWJGL 기반의 독립 게임 프로젝트를 만듭니다. 기존 PC 이식본이 있다면 이 명령을 생략하셔도 됩니다. 앞서 사용한 `play` 명령은 저장소의 예제 전용입니다. 실제 이식본은 해당 프로젝트의 실행기로 구동해 주세요.

게임 고유의 규칙이나 새로 발견한 문제는 작업 도중에도 등록할 수 있습니다.

```console
python -m aegithalos domain ../case rhythm "판정 시간 경계와 동시 입력"
python -m aegithalos issue ../case input pad_release "두 방향키 중 하나를 떼면 입력이 끊깁니다"
```

### 4. 전체 검증과 재검증

먼저 [전수 검증 절차와 회귀 점검표](docs/review.md)를 확인해 주세요. 사용자 지시와 입력 순서는 `contract.json`에, 두 번째 조사자가 원본에서 독립적으로 확인한 위치는 `source-index.jsonl`에 기록합니다. 기존 회차를 유지하려면 `continue-case`를 사용해 주세요.

[동등성 판정 기준](docs/equivalence.md)에 따라 증거 파일을 준비한 뒤, 검증할 PC 배포 파일의 경로를 지정해 주세요.

```console
python -m aegithalos verify ../case ../source.apk ../game/build/distributions/game-port-0.1.0.zip
```

실행할 때마다 `rounds/round-*/`에 새 검증 결과가 저장됩니다. `summary.json`에서 누락과 불일치를 확인하고 `next.md`에서 다음 작업을 확인할 수 있습니다.

| 판정 | 의미와 다음 단계 |
| --- | --- |
| `BLOCKED` | 차이가 있거나 검증 자료가 부족합니다. 원인을 수정하고 기존 회귀 항목을 포함해 다시 검증해 주세요. |
| `REPLAY_REQUIRED` | 첫 비교를 통과했습니다. 같은 빌드로 다시 실행해 새 PC 기록을 제출해 주세요. |
| `DECLARED_SCOPE_MATCH` | 제출한 범위에서 반복 실행 결과가 일치했습니다. 독립 검토자가 원본 목록과 관측 범위의 누락을 확인해야 합니다. |

**두 기록이 일치해도 게임 전체가 검증되었다고 볼 수는 없습니다.** 원본에서 가능한 모든 동작과 그 결과를 확인하고, 누락이나 차이가 발견되면 횟수 제한 없이 수정과 재검증을 이어갑니다.

### 5. 출고

같은 빌드에서 연속으로 두 번 새 PC 기록을 확보하고 별도 담당자의 최종 검토를 받아 주세요. `release`는 검증한 파일을 새 경로로만 내보냅니다. 스킬을 사용하면 같은 지시와 빌드에 대한 증거 파일 및 설치된 훅 경로도 필요합니다.

```console
python -m aegithalos release ../case ../source.apk ../case/candidate.zip ../published/game.zip --trust-hook ../plugin/hooks/enforce_trustworthy_worker.py
```

## 개발 및 테스트

```console
python -m aegithalos --help
python -m unittest discover -s tests -v
```

종료 코드 `0`은 명령 성공, `1`은 불일치 또는 추가 검증 필요, `2`는 입력이나 실행 오류를 의미합니다. 실제 Ghidra를 사용하는 통합 테스트는 [환경 설정 안내](docs/ghidra.md)를 참고해 주세요.
