# Aegithalos

지정한 게임의 원본 판본을 찾고 보존한 뒤, 의심 로직을 분리하고 PC에서 동작을 **의미론적으로 1:1 복구**하기 위한 작업 도구와 에이전트 스킬이다. 게임별로 원본에서 확인한 모든 규칙과 경로를 기록하고, 같은 입력에서 첫 차이가 사라질 때까지 검증을 반복한다.

| 구성 | 역할 |
| --- | --- |
| [Python 도구](aegithalos/) | Python 3.10 이상. 탐색, 정적 검사, 작업 분배, 증거 관리, 시계열 대조와 회귀 판정 |
| [에이전트 스킬](skills/aegithalos/SKILL.md) | 최초 선택과 상속, 병렬 실행, 원본 전수 조사와 반복 수정 |
| [게임 구현 예제](desktop/) | 별도 Gradle 프로젝트. Java 21, LWJGL 3, 실제 OpenGL 렌더링과 입력 재생 |
| [실패 유형 22개](docs/failures.md) | 겉으로 보이는 증상에서 경쟁 가설, 판별 방법, 함께 검증할 경로까지 |
| [현장 지침](docs/fieldwork.md) · [1:1 판정 기준](docs/equivalence.md) | 장르·엔진별 원본 조사와 출고 근거 |

어떤 게임을 지정해도 공통 절차를 재사용한다. 작품별로 포맷 해석, 원본 관측기와 게임 로직을 구현해야 한다.

## 시작

소스 폴더에서 터미널로 실행한다. 기본 Python 도구는 표준 라이브러리만 사용한다. 작업 폴더는 소스 폴더 밖에 만들고 한 판본에 하나를 배정한다.

```console
python -m aegithalos init ../case
python -m aegithalos context ../case
python -m aegithalos --help
```

첫 명령은 **trustworthy-worker-agent 사용 여부**를 묻는다. 사용한다면 먼저 `TRUSTWORTHY_SKILL` 환경 변수에 신뢰하는 [trustworthy-worker-agent](https://github.com/project-parr0t/trustworthy-worker-agent)의 `skills/epistemic-execution-audit/SKILL.md` 경로를 설정한다. 에이전트가 이미 사용자의 선택을 받았다면 첫 명령을 `init ../case yes 경로/SKILL.md` 또는 `init ../case no`로 실행한다. 기본 선택은 없다.

선택은 작업마다 한 번 기록한다. 사용을 선택한 작업은 명령마다 스킬과 두 참조 파일의 해시를 대조한다. 작업 지시서와 회차별 인계에도 같은 선택이 전달된다. 실제 적용은 총괄과 작업자가 `context` 내용을 읽고 수행한다. CLI는 에이전트 서비스에 자동 접속하지 않는다.

## 1. 탐색과 원본 선정

```console
python -m aegithalos find ../case ../backups ../case/local.json
python -m aegithalos archive ../case "Title" 1 ../case/page1.jsonl
python -m aegithalos catalog ../case ../case/page1.jsonl ../case/candidates.json
```

`archive`만 [Internet Archive 상세 검색](https://archive.org/advancedsearch.php)으로 검색어를 전송한다. 온라인 검색은 선택 사항이다. 다른 보관소의 JSONL 목록도 검색할 수 있다. 후보 파일명과 해시는 판본 검토의 출발점이다. [로컬 탐색과 색인 규격](discovery/README.md) · [온라인 검색](docs/archive.md)

## 2. 정적 조사와 분리

```console
python -m aegithalos audit ../case ../source.apk
python -m aegithalos plan ../case
python -m aegithalos domain ../case rhythm "판정 창 경계와 동시 입력"
python -m aegithalos issue ../case input pad_release "두 방향키 중 하나를 뗐을 때 입력이 끊김"
```

`audit.json`을 검토한다. 원본을 그대로 보존하고 PC 포트에 실행 코드가 들어오지 않도록 분리한다. 디컴파일이 필요하면 [JADX와 Ghidra 헤드리스 분석](docs/analysis.md)을 적용한다. 네트워크·동적 로딩·추적 흔적은 검토 단서다. 정상적인 게임 동작인지 확인하고, 배제한 동작이 플레이에 영향을 주면 안전한 대체 구현도 비교한다.

`export`는 [승인 형식](quarantine/README.md)에 맞게 경로와 두 해시를 명시한 PNG·PCM WAV만 새 폴더에 복사한다. 다른 포맷은 포맷별 검토와 별도 변환이 필요하다. 아래 단계는 필요한 자료만 검토한 뒤 실행한다.

```console
python -m aegithalos export ../case ../source.apk ../approvals.json
```

여러 APK와 OBB 또는 다른 형식이 한 판본을 구성할 때는 새 작업에서 `audit` 대신 `python -m aegithalos register ../case ../sources.json`을 사용한다. `sources.json`은 다음 구조로 작성한다.

```json
{"title":"Title","version":"1.0-region","engine":"custom","parts":[{"file":"base.apk","sha256":"실제 파일의 SHA-256"}]}
```

판본 목록 기준의 상대 경로 또는 절대 경로를 사용한다. 이 모드는 각 구성 파일의 동일성만 확인한다. 자동 내보내기를 차단하며, 각 APK의 정적 조사와 승인된 별도 변환은 개별 작업에서 수행한다. 검증 명령의 원본 인자로는 이 목록 파일을 쓴다.

## 3. 병렬 포팅

`plan`은 11개 기본 분야의 작업 지시서와 검증 양식을 만든다. `domain`과 `issue`의 위 인자는 예시다. 총괄 에이전트는 실제 서브에이전트에 분야별 지시서를 배정한다. 원본 전담자가 `baseline.json`에 판본 전체를 열거하고, 포트 담당자는 `workers/*.json`에 구현 위치와 검증 자료를 남긴다. 독립 검토자가 누락과 불일치를 확인한다. 필요한 도메인은 회차 중에도 추가한다.

```console
python -m aegithalos new-port ../game
```

이 명령은 빌드 잔여물과 APK를 제외하고 독립 게임 프로젝트를 만든다. 예제의 시뮬레이션, 입력 처리와 화면을 지정된 원본 동작으로 구현한다. 원본과 PC에서 독립적으로 [틱별 기록](parity/README.md)을 수집한다.

## 4. 예제 빌드와 비교

이 절은 처음 초기화한 작업에서도 실행할 수 있다. JDK 21과 OpenGL 3.2가 필요하다. 최초 Gradle 빌드는 의존성을 받는다. Windows 명령의 `desktop\gradlew.bat`은 macOS·Linux에서 `./desktop/gradlew`로 바꾼다.

```console
desktop\gradlew.bat -p desktop clean test installDist distZip
python -m aegithalos play ../case examples/inputs.txt ../case/pc.jsonl --show
python -m aegithalos compare ../case examples/expected.jsonl ../case/pc.jsonl ../case/compare.json
```

[예제 명세](desktop/README.md)에 따른 8틱의 이동과 공격을 확인한다. `play`는 저장소의 예제 게임만 실행한다. 숨김 모드에도 윈도 시스템이 필요하다. 별도 포트는 해당 프로젝트의 배포 실행기로 재생한다. 예제의 기대값은 실제 원본 캡처로 사용할 수 없다.

## 5. 수정과 검증 반복

[1:1 판정 기준](docs/equivalence.md)에 따라 원본 목록, 작업자 보고, `runs.json`과 독립 증거를 채운다. 실제 포트의 배포 파일로 검증한다.

```console
python -m aegithalos verify ../case ../source.apk ../game/build/distributions/game-port-0.1.0.zip
```

새 회차에 모든 시나리오와 과거의 검증 의무를 다시 확인한다. `rounds/round-*/summary.json`과 `next.md`가 다음 행동을 알려 준다. 에이전트는 원인 분석, 수정, 재실행, 독립 검토를 회차 제한 없이 반복한다. 외부 자료가 없으면 미확인 상태와 재개 조건을 보존한다.

종료 코드 0은 해당 명령의 성공, 1은 차이·미완료·재실행 필요, 2는 사용법·입력·실행 오류다. `TRACE_MATCH`는 두 기록의 일치만, `DECLARED_SCOPE_MATCH`는 제출 범위의 반복 일치만 의미한다. 전체 1:1 판정에는 독립적인 원본 전수 검토가 추가로 필요하다.

## 도구 검증

```console
python -m unittest discover -s tests -v
```

생성한 합성 입력으로 검증한다. 실제 게임 또는 분석 결과, 사적 경로, 인증 정보는 배포 자료에 포함하지 않는다.
