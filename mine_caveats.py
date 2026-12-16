#!/usr/bin/env python3
"""Mine logic caveats from source comments and git history into a compact digest."""

import argparse
import os
import re
import subprocess
from pathlib import Path

CODE_EXTS = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".sql",
    ".go", ".rs", ".kt", ".java", ".sh",
}

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", ".next", "dist", "build",
    "__pycache__", ".pytest_cache", ".mypy_cache", "coverage", "target",
}

COMMENT_CAVEAT_RE = re.compile(
    r"^\s*(?:#|//|/\*|\*|--)\s*.*\b("
    r"caveat|gotcha|invariant|important|warning|do not|don't|never|"
    r"why:|note:|subtle|intentional(?:ly)?|edge[- ]?case|off[- ]?by[- ]?one|"
    r"rounding|timezone|utc|dst|idempotent|dedup|order(?:ing)? matters|"
    r"must run before|must stay|load[- ]?bearing|quirk|workaround"
    r")\b",
    re.IGNORECASE,
)

COMMIT_CAVEAT_RE = re.compile(
    r"\b(edge[- ]?case|boundary|invariant|caveat|rounding|precision|float|decimal|"
    r"timezone|utc|dst|off[- ]?by[- ]?one|idempotent|dedup|duplicate|ordering|"
    r"stale|race|out[- ]?of[- ]?order|empty|null|zero|negative|overflow|guard|"
    r"fallback|coalesce|yield|shrinkage|rate[- ]?limit|backoff)\b",
    re.IGNORECASE,
)

EXCLUDES = [
    ":(exclude)*.lock", ":(exclude)package-lock.json", ":(exclude)pnpm-lock.yaml",
    ":(exclude)*.min.*", ":(exclude)*.map", ":(exclude)*.jsonl", ":(exclude)*.db",
]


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


def scan_comments(repo: Path, max_hits: int) -> list[str]:
    hits: list[str] = []
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fname in sorted(files):
            fpath = Path(root) / fname
            if fpath.suffix.lower() not in CODE_EXTS:
                continue
            try:
                lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue

            i = 0
            while i < len(lines):
                if COMMENT_CAVEAT_RE.search(lines[i]):
                    start = max(0, i - 1)
                    end = min(len(lines), i + 7)
                    rel = fpath.relative_to(repo).as_posix()
                    snippet = "\n".join(
                        f"{ln + 1}: {lines[ln]}" for ln in range(start, end)
                    )
                    hits.append(f"#### `{rel}:{i + 1}`\n```\n{snippet}\n```")
                    if len(hits) >= max_hits:
                        return hits
                    i = end
                    continue
                i += 1
    return hits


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


def scan_commits(repo: Path, days: int, limit: int, max_diff: int) -> list[str]:
    raw = run_git(
        repo,
        [
            "log", "--no-merges", f"--since={days} days ago", "--max-count=400",
            "--date=short", "--format=%x1e%H%x1f%ad%x1f%s%x1f%b",
        ],
    )
    hits: list[str] = []
    for rec in raw.split("\x1e"):
        if not rec.strip():
            continue
        parts = rec.split("\x1f")
        if len(parts) != 4:
            continue
        sha, date, subject, body = (x.strip() for x in parts)
        if not COMMIT_CAVEAT_RE.search(f"{subject}\n{body}"):
            continue

        patch = run_git(
            repo,
            ["show", "--no-color", "--stat", "--patch", "--unified=2", "--format=", sha, "--", ".", *EXCLUDES],
        ).strip()
        if not patch:
            continue
        if len(patch) > max_diff:
            patch = patch[:max_diff] + "\n... [diff truncated]"

        block = [f"#### {date} | `{sha[:8]}` | {subject}"]
        if body:
            block.append(f"**Body:** {body}")
        block.append(f"```diff\n{patch}\n```")
        hits.append("\n".join(block))
        if len(hits) >= limit:
            break
    return hits


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--comment-limit", type=int, default=25)
    parser.add_argument("--commit-limit", type=int, default=15)
    parser.add_argument("--max-diff", type=int, default=1800)
    parser.add_argument("-o", "--out", type=Path, default=Path("caveat_candidates.md"))
    args = parser.parse_args()

    repos = find_repos(args.paths)
    sections = [f"# Logic Caveat Candidates ({len(repos)} repos)\n"]
    total = 0

    for repo in repos:
        comments = scan_comments(repo, args.comment_limit)
        commits = scan_commits(repo, args.days, args.commit_limit, args.max_diff)
        if not comments and not commits:
            continue
        parts = [f"## Repo: {repo.name}"]
        if comments:
            parts.append("### Inline Warning Comments\n\n" + "\n\n".join(comments))
        if commits:
            parts.append("### Edge-Case & Logic Commits\n\n" + "\n\n".join(commits))
        sections.append("\n\n".join(parts))
        total += len(comments) + len(commits)

    args.out.write_text("\n\n---\n\n".join(sections), encoding="utf-8")
    print(f"Wrote {total} caveat candidates across {len(repos)} repos to {args.out}")


if __name__ == "__main__":
    main()
