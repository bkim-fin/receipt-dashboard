# Install Receipt Calendar Matcher Skill

This folder contains a backup of the personal Codex skill.

To install the skill on another Mac, run these commands from the backup folder.

```bash
mkdir -p "$HOME/.codex/skills"
rsync -a "receipt-calendar-matcher/" "$HOME/.codex/skills/receipt-calendar-matcher/"
```

From the project root, use the following commands instead.

```bash
cd "$HOME/내 드라이브/Business_Receipts/receipt-calendar-matcher"
mkdir -p "$HOME/.codex/skills"
rsync -a "skill-backup/receipt-calendar-matcher/" "$HOME/.codex/skills/receipt-calendar-matcher/"
```

After installation, start a new Codex session and invoke the skill by name.

```text
Run $receipt-calendar-matcher.
```

You can also ask:

```text
Reprocess Receipt_Drop.
Update the receipt matching rules.
Set up receipt-calendar-matcher on another Mac.
```
