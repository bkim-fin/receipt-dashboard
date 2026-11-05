# Install Receipt Calendar Matcher Skill

이 폴더는 Codex 개인 스킬 백업입니다.

다른 Mac에서 이 스킬을 쓰려면:

```bash
mkdir -p "$HOME/.codex/skills"
rsync -a "receipt-calendar-matcher/" "$HOME/.codex/skills/receipt-calendar-matcher/"
```

프로젝트 루트에서 실행한다면:

```bash
cd "$HOME/내 드라이브/Business_Receipts/receipt-calendar-matcher"
mkdir -p "$HOME/.codex/skills"
rsync -a "skill-backup/receipt-calendar-matcher/" "$HOME/.codex/skills/receipt-calendar-matcher/"
```

설치 후 새 Codex 세션에서 아래처럼 부를 수 있습니다.

```text
$receipt-calendar-matcher 실행해줘
```

또는:

```text
Receipt_Drop 다시 처리해줘
영수증 매칭 규칙 업데이트해줘
다른 맥에서 receipt-calendar-matcher 셋업해줘
```
