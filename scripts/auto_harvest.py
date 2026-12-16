#!/usr/bin/env python3
"""Headless nightly auto-harvester for dev-playbook."""

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path


def resolve_playbook_root() -> Path:
    env_dir = os.environ.get("DEV_PLAYBOOK_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


PLAYBOOK_ROOT = resolve_playbook_root()
BM_DIR = PLAYBOOK_ROOT / ".basic-memory"
REPOS_FILE = BM_DIR / "repos.txt"
CURSOR_FILE = BM_DIR / "last_harvest.txt"
LOG_FILE = BM_DIR / "harvest.log"

SIGNAL_RE = re.compile(
    r"\b(fix|fixed|fixes|bug|hotfix|patch|workaround|hack|revert|broke|broken|"
    r"crash|race|timeout|deadlock|memory|leak|oom|cors|auth|ssl|tls|wsl|"
    r"docker|sqlite|encoding|utf-?8|retry|fallback|quirk|gotcha|"
    r"edge[- ]?case|boundary|invariant|caveat|rounding|timezone|utc|dst|idempotent)\b",
    re.IGNORECASE,
)

EXCLUDES = [
    ":(exclude)package-lock.json",
    ":(exclude)pnpm-lock.yaml",
    ":(exclude)yarn.lock",
    ":(exclude)*.lock",
    ":(exclude)*.min.*",
    ":(exclude)*.map",
    ":(exclude)*.jsonl",
    ":(exclude)*.svg",
    ":(exclude)*.db",
    ":(exclude)*.sqlite*",
]

CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0


def load_repos() -> list[Path]:
    repos: list[Path] = []
    seen: set[Path] = set()

    def add_repo(candidate: Path) -> None:
        resolved = candidate.resolve()
        if resolved == PLAYBOOK_ROOT or resolved in seen:
            return
        if (resolved / ".git").exists():
            seen.add(resolved)
            repos.append(resolved)

    if REPOS_FILE.is_file():
        for raw_line in REPOS_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            expanded = os.path.expandvars(line)
            add_repo(Path(expanded).expanduser())

    repos_dir_env = os.environ.get("DEV_PLAYBOOK_REPOS_DIR", "").strip()
    if repos_dir_env:
        root = Path(os.path.expandvars(repos_dir_env)).expanduser().resolve()
        if (root / ".git").exists():
            add_repo(root)
        elif root.is_dir():
            for child in sorted(root.iterdir()):
                if child.is_dir() and (child / ".git").exists():
                    add_repo(child)

    return repos


def log(msg: str) -> None:
    BM_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(f"[{ts}] {msg}\n")


def run_cmd(cmd: list[str], cwd: Path | None = None, input_text: str | None = None, timeout: int = 30) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    kwargs: dict[str, object] = {
        "cwd": str(cwd) if cwd else None,
        "input": input_text,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "env": env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = CREATION_FLAGS
    return subprocess.run(cmd, **kwargs)


def load_cursor(override: str | None) -> str:
    if override:
        return override
    if CURSOR_FILE.exists():
        val = CURSOR_FILE.read_text(encoding="utf-8").strip()
        if val:
            return val
    return (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")


def save_cursor(ts: str) -> None:
    BM_DIR.mkdir(parents=True, exist_ok=True)
    CURSOR_FILE.write_text(ts + "\n", encoding="utf-8")


def mine_since(cursor: str, repos: list[Path]) -> tuple[list[str], list[str], int]:
    sections: list[str] = []
    headers: list[str] = []
    scanned = 0
    for repo in repos:
        if not (repo / ".git").exists():
            continue
        scanned += 1
        res = run_cmd(
            ["git", "-C", str(repo), "log", "--no-merges", f"--since={cursor}", "--max-count=50", "--date=short", "--format=%x1e%H%x1f%ad%x1f%s%x1f%b"],
            timeout=15,
        )
        if res.returncode != 0 or not res.stdout.strip():
            continue
        for rec in res.stdout.split("\x1e"):
            if not rec.strip():
                continue
            parts = rec.split("\x1f")
            if len(parts) != 4:
                continue
            sha, date, subject, body = (x.strip() for x in parts)
            if not SIGNAL_RE.search(f"{subject}\n{body}"):
                continue
            diff = run_cmd(
                ["git", "-C", str(repo), "show", "--no-color", "--stat", "--patch", "--unified=2", "--format=", sha, "--", ".", *EXCLUDES],
                timeout=15,
            ).stdout.strip()
            if not diff:
                continue
            if len(diff) > 1800:
                diff = diff[:1800] + "\n... [diff truncated]"
            hdr = f"[{repo.name}] {date} | {sha[:8]} | {subject}"
            headers.append(hdr)
            sections.append(f"### {hdr}\n```diff\n{diff}\n```")
    return sections, headers, scanned


def run_distiller(digest: str, today: str) -> bool:
    prompt = f"""You are maintaining `{PLAYBOOK_ROOT}`.
Review the recent commit digest below and distill ONLY genuine, non-obvious bugs, gotchas, or logic caveats into `fixes/`, `gotchas/`, or `caveats/`.
Rules:
1. Skip routine features, formatting, typos, and dependency bumps. If nothing is non-obvious, write NO files.
2. Keep every file under 40 lines, lowercase kebab-case filename.
3. Read `TAGS.md` first and use 2-4 canonical tags.
4. Frontmatter MUST include: `status: active`, `source: auto-harvest`, `verified: {today}`, `repo: <name>`, and `files: [...]` (for caveats).
5. Redact ALL tokens, credentials, private/Tailscale IPs, internal hostnames, and real pricing/account numbers with `<REDACTED>`.

DIGEST:
{digest}
"""
    claude_exe = os.environ.get("CLAUDE_BIN") or shutil.which("claude")
    if claude_exe and Path(claude_exe).exists():
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
            json.dump({"mcpServers": {}}, tf)
            mcp_tmp = tf.name
        try:
            res = run_cmd(
                [
                    claude_exe, "-p",
                    "--strict-mcp-config", "--mcp-config", mcp_tmp,
                    "--permission-mode", "acceptEdits",
                    "--allowedTools", "Read,Write,Edit",
                ],
                cwd=PLAYBOOK_ROOT,
                input_text=prompt,
                timeout=240,
            )
            if res.returncode == 0:
                return True
            log(f"claude -p failed (rc={res.returncode}): {res.stderr.strip()[:300]}")
        finally:
            Path(mcp_tmp).unlink(missing_ok=True)

    codex_exe = os.environ.get("CODEX_BIN") or shutil.which("codex")
    if codex_exe and Path(codex_exe).exists():
        res = run_cmd([codex_exe, "exec", "--cd", str(PLAYBOOK_ROOT), "--full-auto", "-"], cwd=PLAYBOOK_ROOT, input_text=prompt, timeout=240)
        if res.returncode == 0:
            return True
        log(f"codex exec failed (rc={res.returncode}): {res.stderr.strip()[:300]}")

    log("No supported headless distiller CLI found (expected `claude` or `codex` on PATH).")
    return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--since", type=str, default=None)
    args = parser.parse_args()

    cursor = load_cursor(args.since)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = datetime.now().strftime("%Y-%m-%d")

    repos = load_repos()
    sections, headers, scanned = mine_since(cursor, repos)
    if args.dry_run:
        print(f"DRY_RUN cursor={cursor} repos_scanned={scanned} candidates={len(headers)}")
        for h in headers[:10]:
            print(f"  - {h}")
        return

    if not sections:
        save_cursor(now_iso)
        log(f"0 candidates since {cursor} across {scanned} repos.")
        return

    run_cmd(["git", "-C", str(PLAYBOOK_ROOT), "pull", "--ff-only", "--quiet"], timeout=20)
    ok = run_distiller("\n\n".join(sections[:20]), today)
    if not ok:
        log("Distiller failed; cursor not advanced.")
        return

    status = run_cmd(["git", "-C", str(PLAYBOOK_ROOT), "status", "--porcelain", "fixes", "gotchas", "caveats", "patterns", "decisions", "infra"], timeout=10)
    if not status.stdout.strip():
        save_cursor(now_iso)
        log(f"Distilled {len(sections)} candidates -> 0 new notes.")
        return

    run_cmd(["git", "-C", str(PLAYBOOK_ROOT), "add", "fixes", "gotchas", "caveats", "patterns", "decisions", "infra"], timeout=10)
    commit_res = run_cmd(["git", "-C", str(PLAYBOOK_ROOT), "commit", "-m", f"chore(harvest): auto-capture {today}"], timeout=30)
    if commit_res.returncode != 0:
        log(f"Commit blocked by pre-commit hook: {commit_res.stderr.strip()[:400]}")
        run_cmd(["git", "-C", str(PLAYBOOK_ROOT), "reset", "HEAD"], timeout=10)
        rej_dir = BM_DIR / f"rejected-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        rej_dir.mkdir(parents=True, exist_ok=True)
        for line in status.stdout.splitlines():
            rel = line[3:].strip()
            src = PLAYBOOK_ROOT / rel
            if line.startswith("??") and src.is_file():
                shutil.move(str(src), str(rej_dir / src.name))
        run_cmd(["git", "-C", str(PLAYBOOK_ROOT), "checkout", "--", "fixes", "gotchas", "caveats", "patterns", "decisions", "infra"], timeout=10)
        return

    push_res = run_cmd(["git", "-C", str(PLAYBOOK_ROOT), "push"], timeout=30)
    if push_res.returncode != 0:
        log(f"Push failed (offline?): {push_res.stderr.strip()[:200]}")
    save_cursor(now_iso)
    log(f"Harvest committed & pushed ({len(sections)} candidates).")


if __name__ == "__main__":
    main()
