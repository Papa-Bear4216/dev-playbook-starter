---
permalink: playbook/readme
title: README
type: note
---

# dev-playbook-starter

Plain Markdown + Git vault -> `basic-memory` MCP server -> deterministic `SessionStart` + `PreToolUse` hooks -> nightly headless commit harvester gated by `gitleaks`.
Every curated note stays under 40 lines, carries structured YAML frontmatter, and is injected into agent sessions only when relevant.
Pre-commit hooks enforce `gitleaks` and block raw private/Tailscale IPs before anything reaches Git.

## Quickstart (< 10 minutes)

### 1. Clone & Enable Git Hooks
```bash
git clone https://github.com/<owner>/dev-playbook-starter.git ~/dev-playbook
cd ~/dev-playbook
git config core.hooksPath .githooks
chmod +x .githooks/pre-commit   # macOS / Linux
```
Install [`gitleaks`](https://github.com/gitleaks/gitleaks) and ensure it is on `PATH` (`.githooks/pre-commit` requires it).

### 2. Install `basic-memory` & Register MCP
```bash
uv tool install basic-memory   # or: pipx install basic-memory
basic-memory project add playbook /path/to/dev-playbook
basic-memory mcp --project playbook
```
Register `basic-memory` as an MCP server in your coding agent (`basic-memory mcp --project playbook`).

### 3. Wire Agent Hooks

**Claude Code** (`~/.claude/settings.json`):
- Windows:
```json
{
  "hooks": {
    "SessionStart": [{ "matcher": "startup|resume|compact", "hooks": [{ "type": "command", "command": "py -3 C:/dev/dev-playbook/scripts/hook_session_start.py", "timeout": 5 }] }],
    "PreToolUse": [{ "matcher": "Edit|Write", "hooks": [{ "type": "command", "command": "py -3 C:/dev/dev-playbook/scripts/hook_pre_edit.py", "timeout": 5 }] }]
  }
}
```
- macOS / Linux: replace `py -3 C:/dev/dev-playbook/...` with `python3 /path/to/dev-playbook/scripts/...`.

**Codex CLI** (`~/.codex/hooks.json` — run `/hooks` once in Codex to trust the hook file):
- Windows:
```json
{
  "hooks": {
    "SessionStart": [{ "matcher": "startup|resume|compact", "hooks": [{ "type": "command", "command": "py -3 C:/dev/dev-playbook/scripts/hook_session_start.py", "timeout": 5 }] }],
    "PreToolUse": [{ "matcher": "apply_patch", "hooks": [{ "type": "command", "command": "py -3 C:/dev/dev-playbook/scripts/hook_pre_edit.py", "timeout": 5 }] }]
  }
}
```
- macOS / Linux: replace `py -3 C:/dev/dev-playbook/...` with `python3 /path/to/dev-playbook/scripts/...`.

Optional: set `DEV_PLAYBOOK_DIR` if you invoke the scripts from outside the vault directory; otherwise they resolve `Path(__file__).resolve().parent.parent`.

### 4. Smoke Test
```bash
echo '{"cwd":"/tmp/sample-app","session_id":"smoke-1","source":"startup"}' | python3 scripts/hook_session_start.py
```
On Windows, use `py -3` instead of `python3`.

## Vault Layout & Note Contract
- `fixes/` — Root-cause fixes for cryptic errors and bugs
- `gotchas/` — Library, OS, and API traps
- `patterns/` — Reusable architecture/code patterns
- `decisions/` — Architectural trade-offs and rejected approaches
- `caveats/` — Load-bearing invariants (`files:` frontmatter triggers `PreToolUse` injection once per session)
- `infra/` — OS, Docker, systemd, and network fixes (`infra/_TEMPLATE.md`)

Keep every note under **40 lines**, pull 2–4 tags from [TAGS.md](TAGS.md), and set `status: active` (flip to `status: superseded` with `superseded_by:` instead of deleting).

## Seeding an Existing Codebase
Scan local repositories for fix commits and inline warning comments (`candidates.md` and `caveat_candidates.md` are gitignored):
```bash
python3 mine_fixes.py /path/to/repos --days 365
python3 mine_caveats.py /path/to/repos --days 365
```

## Nightly Headless Automation
1. Copy `repos.example.txt` to `.basic-memory/repos.txt` (gitignored) and list one repo path per line, or set `DEV_PLAYBOOK_REPOS_DIR`.
2. Verify with a dry run:
```bash
python3 scripts/auto_harvest.py --dry-run
```
3. Schedule nightly runs (uses `claude` or `codex` CLI on `PATH`, commits only if `.githooks/pre-commit` passes, and quarantines blocked drafts in `.basic-memory/rejected-*`):
   - **Windows (Task Scheduler):**
     ```powershell
     .\scripts\install_windows_task.ps1 -At "02:30"
     ```
   - **macOS / Linux (`crontab -e`):**
     ```cron
     30 2 * * * DEV_PLAYBOOK_DIR="$HOME/dev-playbook" /usr/bin/env python3 "$HOME/dev-playbook/scripts/auto_harvest.py"
     ```
