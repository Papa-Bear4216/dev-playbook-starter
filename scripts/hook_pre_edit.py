#!/usr/bin/env python3
"""PreToolUse hook: inject matching active caveat notes once per session on Edit/Write/apply_patch."""

import json
import os
import re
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
PATCH_FILE_RE = re.compile(r"^\*\*\*\s+(?:Update|Add|Delete)\s+File:\s*(.+)$|^\*\*\*\s+Move to:\s*(.+)$", re.M)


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


def extract_target_paths(tool_input: object, cwd: str) -> list[str]:
    raw_paths: list[str] = []
    if isinstance(tool_input, str):
        for m in PATCH_FILE_RE.finditer(tool_input):
            raw_paths.append((m.group(1) or m.group(2)).strip())
    elif isinstance(tool_input, dict):
        fp = tool_input.get("file_path") or tool_input.get("path")
        if isinstance(fp, str) and fp.strip():
            raw_paths.append(fp.strip())
        for key in ("input", "patch", "patchText", "content", "raw"):
            val = tool_input.get(key)
            if isinstance(val, str) and "*** " in val:
                for m in PATCH_FILE_RE.finditer(val):
                    raw_paths.append((m.group(1) or m.group(2)).strip())
        if not raw_paths:
            for val in tool_input.values():
                if isinstance(val, str) and "*** " in val:
                    for m in PATCH_FILE_RE.finditer(val):
                        raw_paths.append((m.group(1) or m.group(2)).strip())

    norm_paths: list[str] = []
    base = Path(cwd) if cwd else None
    for rp in raw_paths:
        p = Path(rp)
        if not p.is_absolute() and base is not None:
            p = base / p
        norm_paths.append(p.as_posix().lower())
    return norm_paths


def matches_file(target_norm: str, entry: str, repo: str) -> bool:
    f_norm = entry.replace("\\", "/").lstrip("./").lower()
    if not f_norm:
        return False
    if "/" in f_norm:
        return target_norm == f_norm or target_norm.endswith("/" + f_norm)
    if not target_norm.endswith("/" + f_norm) and target_norm != f_norm:
        return False
    return (not repo) or (f"/{repo.lower()}/" in target_norm)


def main() -> None:
    raw = sys.stdin.read()
    if not raw.strip():
        return
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        return

    cwd = str(payload.get("cwd") or "")
    targets = extract_target_paths(payload.get("tool_input"), cwd)
    if not targets or not CAVEATS_DIR.is_dir():
        return

    session_id = str(payload.get("session_id") or "default")
    safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", session_id)[:80]
    seen_file = Path(tempfile.gettempdir()) / f"dev_playbook_seen_{safe_id}.json"
    seen: set[str] = set()
    if seen_file.exists():
        try:
            loaded = json.loads(seen_file.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                seen = {str(x) for x in loaded}
        except Exception:
            seen = set()

    matched: list[tuple[str, str]] = []
    for md in sorted(CAVEATS_DIR.glob("*.md")):
        if md.name.startswith("_"):
            continue
        rel = md.relative_to(PLAYBOOK_ROOT).as_posix()
        if rel in seen:
            continue
        try:
            content = md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        meta = parse_frontmatter(content)
        status = str(meta.get("status", "active")).strip().lower()
        if status in ("superseded", "template"):
            continue
        files = meta.get("files")
        if not isinstance(files, list) or not files:
            continue
        repo = str(meta.get("repo", "")).strip()
        if any(matches_file(t, str(f), repo) for t in targets for f in files):
            matched.append((rel, content.strip()))
            seen.add(rel)

    if not matched:
        return

    try:
        seen_file.write_text(json.dumps(sorted(seen)), encoding="utf-8")
    except Exception:
        pass

    sections = ["PLAYBOOK CAVEAT ALERT — verify these active invariants still hold:", ""]
    for rel, content in matched:
        sections.append(f"=== {rel} ===")
        sections.append(content)
        sections.append("")

    sys.stdout.write(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": "\n".join(sections).rstrip(),
        }
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
