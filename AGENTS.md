# Aegithalos

기존 회차는 continue-case로 계승하고 [검증 절차](docs/review.md)를 적용합니다. 각 요청에 대해 원본 위치, 실제 입력부터 관측 결과까지의 경로, 독립 검토자를 지정해 주세요. 실패하거나 중단된 작업의 승인 상태는 미검증으로 유지합니다. 진단용 빌드와 공개용 산출물을 분리하고 release에서 거절된 결과는 출고하지 않습니다.

게임 조사·복구 요청에는 먼저 [aegithalos 스킬](skills/aegithalos/SKILL.md)을 적용한다. 새 작업의 첫 대화는 trustworthy-worker-agent 사용 여부다. 선택 기록이 있으면 다시 묻지 않고 그대로 상속한다. 선택을 받기 전에는 자료를 조사하거나 하위 작업을 시작하지 않는다.

Aegithalos와 분석기는 Python으로 유지한다. desktop은 별도 Gradle·Java·LWJGL 게임 구현체다. PC 포트가 분석 폴더를 의존하거나 원본 코드를 실행하지 않도록 한다. 작업별 산출물은 소스 트리 밖에 보관한다.
