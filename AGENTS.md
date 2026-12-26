# Aegithalos

게임 조사·복구 요청에는 먼저 [aegithalos 스킬](skills/aegithalos/SKILL.md)을 적용한다. 새 작업의 첫 대화는 trustworthy-worker-agent 사용 여부다. 선택 기록이 있으면 다시 묻지 않고 그대로 상속한다. 선택을 받기 전에는 자료를 조사하거나 하위 작업을 시작하지 않는다.

Aegithalos와 분석기는 Python으로 유지한다. desktop은 별도 Gradle·Java·LWJGL 게임 구현체다. PC 포트가 분석 폴더를 의존하거나 원본 코드를 실행하지 않도록 한다. 작업별 산출물은 소스 트리 밖에 보관한다.
