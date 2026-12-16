#!/usr/bin/env python3
"""SessionStart hook: background git pull + compact active caveat index for current repo."""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def resolve_playbook_root() -> Path:
    env_dir = os.environ.get("DEV_PLAYBOOK_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


PLAYBOOK_ROOT = resolve_playbook_root()
CAVEATS_DIR = PLAYBOOK_ROOT / "caveats"


def parse_frontmatter(text: str) -> dict[str, object]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return {}

    meta: dict[str, object] = {}
    fm = lines[1:end_idx]
    i = 0
    while i < len(fm):
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", fm[i])
        if not m:
            i += 1
            continue
        key, val = m.group(1), m.group(2).strip()
        if val.startswith("[") and val.endswith("]"):
            meta[key] = [x.strip().strip("\"'") for x in val[1:-1].split(",") if x.strip()]
            i += 1
        elif val == "":
            items: list[str] = []
            i += 1
            while i < len(fm) and fm[i].lstrip().startswith("- "):
                item = fm[i].lstrip()[2:].strip().strip("\"'")
                if item:
                    items.append(item)
                i += 1
            meta[key] = items if items else ""
        else:
            meta[key] = val.strip("\"'")
            i += 1
    return meta


def resolve_repo_name(cwd_str: str) -> str:
    if not cwd_str:
        return ""
    p = Path(cwd_str).resolve()
    for candidate in (p, *p.parents):
        if (candidate / ".git").exists():
            return candidate.name
    return p.name


def spawn_background_pull() -> None:
    if not (PLAYBOOK_ROOT / ".git").exists():
        return
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    popen_kwargs: dict[str, object] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "env": env,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        )
    else:
        popen_kwargs["start_new_session"] = True
    try:
        subprocess.Popen(
            ["git", "-C", str(PLAYBOOK_ROOT), "pull", "--ff-only", "--quiet"],
            **popen_kwargs,
        )
    except Exception:
        pass


def main() -> None:
    raw = sys.stdin.read()
    payload = json.loads(raw) if raw.strip() else {}
    if not isinstance(payload, dict):
        payload = {}

    session_id = str(payload.get("session_id") or "")
    source = str(payload.get("source") or "").lower()
    if source == "compact" and session_id:
        safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", session_id)[:80]
        seen_file = Path(tempfile.gettempdir()) / f"dev_playbook_seen_{safe_id}.json"
        try:
            seen_file.unlink(missing_ok=True)
        except Exception:
            pass

    spawn_background_pull()

    repo_name = resolve_repo_name(str(payload.get("cwd") or ""))
    if not repo_name or not CAVEATS_DIR.is_dir():
        return

    bullets: list[str] = []
    for md in sorted(CAVEATS_DIR.glob("*.md")):
        if md.name.startswith("_"):
            continue
        try:
            meta = parse_frontmatter(md.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        status = str(meta.get("status", "active")).strip().lower()
        if status in ("superseded", "template"):
            continue
        if str(meta.get("repo", "")).strip().lower() != repo_name.lower():
            continue
        title = str(meta.get("title") or md.stem).strip()
        files = meta.get("files")
        files_str = ", ".join(str(f) for f in files) if isinstance(files, list) else str(files or "")
        entry = f"- {title} (`{files_str}`)" if files_str else f"- {title}"
        if sum(len(b) + 1 for b in bullets) + len(entry) > 850:
            bullets.append("- ... (more caveats in dev-playbook/caveats/)")
            break
        bullets.append(entry)

    if not bullets:
        return

    ctx = f"Active dev-playbook caveats for {repo_name} (full note auto-injects on edit):\n" + "\n".join(bullets)
    sys.stdout.write(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": ctx,
        }
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
