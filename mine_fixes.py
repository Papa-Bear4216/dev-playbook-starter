#!/usr/bin/env python3
"""Scan local git repos for fix/workaround commits and write a token-lean digest."""

import argparse
import os
import re
import subprocess
from pathlib import Path

SIGNAL_RE = re.compile(
    r"\b(fix|fixed|fixes|bug|hotfix|patch|workaround|hack|revert|broke|broken|"
    r"crash|race|timeout|deadlock|memory|leak|oom|cors|auth|ssl|tls|wsl|"
    r"docker|sqlite|encoding|utf-?8|retry|fallback|quirk|gotcha)\b",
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


def run_git(repo: Path, args: list[str]) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    return res.stdout if res.returncode == 0 else ""


def find_repos(paths: list[Path]) -> list[Path]:
    repos: list[Path] = []
    for p in paths:
        if (p / ".git").exists():
            repos.append(p)
        elif p.is_dir():
            for child in sorted(p.iterdir()):
                if child.is_dir() and (child / ".git").exists():
                    repos.append(child)
    return repos


def mine_repo(repo: Path, days: int, limit: int, max_diff_chars: int) -> list[str]:
    raw = run_git(
        repo,
        [
            "log",
            "--no-merges",
            f"--since={days} days ago",
            "--max-count=400",
            "--date=short",
            "--format=%x1e%H%x1f%ad%x1f%s%x1f%b",
        ],
    )
    entries: list[str] = []
    for record in raw.split("\x1e"):
        if not record.strip():
            continue
        parts = record.split("\x1f")
        if len(parts) != 4:
            continue
        sha, date, subject, body = (x.strip() for x in parts)
        if not SIGNAL_RE.search(f"{subject}\n{body}"):
            continue

        patch = run_git(
            repo,
            ["show", "--no-color", "--stat", "--patch", "--unified=2", "--format=", sha, "--", ".", *EXCLUDES],
        ).strip()
        if not patch:
            continue
        if len(patch) > max_diff_chars:
            patch = patch[:max_diff_chars] + "\n... [diff truncated]"

        block = [
            f"### [{repo.name}] {date} | `{sha[:8]}` | {subject}",
        ]
        if body:
            block.append(f"**Body:** {body}")
        block.append(f"```diff\n{patch}\n```")
        entries.append("\n".join(block))

        if len(entries) >= limit:
            break
    return entries


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path, help="Repo folders or a parent folder containing repos")
    parser.add_argument("--days", type=int, default=365, help="Lookback window in days (default: 365)")
    parser.add_argument("--limit", type=int, default=20, help="Max commits per repo (default: 20)")
    parser.add_argument("--max-diff", type=int, default=2000, help="Max diff chars per commit (default: 2000)")
    parser.add_argument("-o", "--out", type=Path, default=Path("candidates.md"), help="Output file")
    args = parser.parse_args()

    repos = find_repos(args.paths)
    sections: list[str] = [f"# Playbook Mining Candidates ({len(repos)} repos)\n"]
    total = 0

    for repo in repos:
        hits = mine_repo(repo, args.days, args.limit, args.max_diff)
        if hits:
            sections.append(f"## Repo: {repo.name}\n\n" + "\n\n".join(hits))
            total += len(hits)

    args.out.write_text("\n\n---\n\n".join(sections), encoding="utf-8")
    print(f"Wrote {total} candidate commits across {len(repos)} repos to {args.out}")


if __name__ == "__main__":
    main()
