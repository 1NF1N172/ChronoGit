"""
git-timeline-mcp
=================

An MCP server that gives LLM coding agents "git archaeology" powers:
why does this code look the way it does, which commit introduced a bug,
and have we seen this problem before -- all computed locally from the
repo's own git history. No embeddings API, no cloud calls, no API keys.

Tools exposed:
    - blame_narrative       explain who/why touched a line range, in order
    - symbol_history        full chronological history of a function/class
    - search_commit_history keyword search over commit messages + diffs
    - find_bug_introduction pickaxe search: which commit added/removed a pattern
    - hotspot_report        churn + "fix"-commit density per file (risk radar)
"""

from __future__ import annotations

import os
import re
import subprocess
from collections import Counter
from typing import Optional

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("git-timeline")

ISSUE_REF_RE = re.compile(r"#(\d+)")
FIX_KEYWORDS = re.compile(
    r"\b(fix|fixes|fixed|bug|bugfix|hotfix|revert|regression|patch|broke|breaks|crash)\b",
    re.IGNORECASE,
)


class GitError(RuntimeError):
    pass


def _run_git(repo_path: str, args: list[str]) -> str:
    """Run a git command in repo_path and return stdout as text."""
    repo_path = os.path.abspath(os.path.expanduser(repo_path))
    if not os.path.isdir(repo_path):
        raise GitError(f"Not a directory: {repo_path}")
    try:
        result = subprocess.run(
            ["git", "-C", repo_path] + args,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except FileNotFoundError:
        raise GitError("git is not installed or not on PATH")
    except subprocess.TimeoutExpired:
        raise GitError("git command timed out (repo may be huge; narrow your query)")

    if result.returncode != 0:
        raise GitError(result.stderr.strip() or "git command failed")
    return result.stdout


def _is_git_repo(repo_path: str) -> bool:
    """True if repo_path is the root of a git repo with at least one commit."""
    repo_path = os.path.abspath(os.path.expanduser(repo_path))
    if not os.path.isdir(repo_path):
        return False
    try:
        toplevel = os.path.realpath(
            _run_git(repo_path, ["rev-parse", "--show-toplevel"]).strip()
        )
        if os.path.normcase(toplevel) != os.path.normcase(os.path.realpath(repo_path)):
            return False
        _run_git(repo_path, ["rev-parse", "HEAD"])
        return True
    except GitError:
        return False


def _extract_issue_refs(message: str) -> list[str]:
    return sorted(set(ISSUE_REF_RE.findall(message)))


@mcp.tool()
def blame_narrative(
    repo_path: str,
    file_path: str,
    start_line: int,
    end_line: int,
) -> dict:
    """
    Explain the history behind a specific line range in a file: who last
    touched each line, when, in what commit, and why (commit message).
    Groups contiguous lines that share the same commit so the agent gets
    a readable narrative instead of a flat per-line dump.

    Use this when an agent needs to understand *why* a chunk of code
    looks the way it does before changing it.
    """
    if not _is_git_repo(repo_path):
        return {"error": f"{repo_path} is not inside a git repository"}

    porcelain = _run_git(
        repo_path,
        ["blame", "-p", f"-L{start_line},{end_line}", "--", file_path],
    )

    entries = []
    current = {}
    meta_cache: dict[str, dict] = {}
    for line in porcelain.splitlines():
        if re.match(r"^[0-9a-f]{40} ", line):
            if current:
                entries.append(current)
            parts = line.split()
            h = parts[0]
            current = {"commit": h, "orig_line": int(parts[1]), "final_line": int(parts[2])}
            if h in meta_cache:
                current.update(meta_cache[h])
        elif line.startswith("author "):
            current["author"] = line[len("author "):]
        elif line.startswith("author-time "):
            current["author_time"] = int(line.split()[1])
        elif line.startswith("summary "):
            current["summary"] = line[len("summary "):]
        elif line.startswith("\t"):
            current["code"] = line[1:]
            # snapshot whatever metadata we have for this commit so later
            # occurrences (which the porcelain format abbreviates) can reuse it
            meta_cache.setdefault(current["commit"], {
                k: v for k, v in current.items() if k in ("author", "author_time", "summary")
            })
    if current:
        entries.append(current)

    # group contiguous lines by commit
    groups = []
    for e in entries:
        if groups and groups[-1]["commit"] == e["commit"]:
            groups[-1]["lines"].append(e.get("code", ""))
            groups[-1]["line_range"][1] = e["final_line"]
        else:
            groups.append({
                "commit": e["commit"][:10],
                "author": e.get("author", "unknown"),
                "summary": e.get("summary", ""),
                "issue_refs": _extract_issue_refs(e.get("summary", "")),
                "line_range": [e["final_line"], e["final_line"]],
                "lines": [e.get("code", "")],
            })

    return {
        "file": file_path,
        "range_requested": [start_line, end_line],
        "commits_touching_range": groups,
        "note": (
            "issue_refs (if any) are #N references pulled from commit messages -- "
            "cross-reference with a GitHub/issue-tracker tool if one is available "
            "to pull full context."
        ),
    }


@mcp.tool()
def symbol_history(
    repo_path: str,
    file_path: str,
    start_line: int,
    end_line: int,
    max_commits: int = 15,
) -> dict:
    """
    Return the full chronological change history for a specific line range
    (typically a function or class body) across the file's history at its
    current path. Unlike blame_narrative (which shows
    only the *current* owning commit per line), this walks backwards through
    every commit that ever touched those lines, showing what changed and why.

    Use this to answer "why does this function behave this way" or
    "has this logic been rewritten before, and what went wrong last time".
    """
    if not _is_git_repo(repo_path):
        return {"error": f"{repo_path} is not inside a git repository"}

    log_output = _run_git(
        repo_path,
        [
            "log",
            f"-L{start_line},{end_line}:{file_path}",
            f"-{max_commits}",
            "--pretty=format:%H|%an|%ad|%s",
            "--date=short",
        ],
    )

    commits = []
    current_commit = None
    current_diff_lines: list[str] = []

    def flush():
        if current_commit:
            commits.append({**current_commit, "diff": "\n".join(current_diff_lines[:40])})

    for line in log_output.splitlines():
        if re.match(r"^[0-9a-f]{40}\|", line):
            flush()
            h, author, date, subject = line.split("|", 3)
            current_commit = {
                "commit": h[:10],
                "author": author,
                "date": date,
                "message": subject,
                "issue_refs": _extract_issue_refs(subject),
            }
            current_diff_lines = []
        elif current_commit is not None:
            current_diff_lines.append(line)
    flush()

    return {
        "file": file_path,
        "range_requested": [start_line, end_line],
        "commit_count_returned": len(commits),
        "history_newest_first": commits,
    }


@mcp.tool()
def search_commit_history(
    repo_path: str,
    query: str,
    max_results: int = 20,
    search_diffs: bool = True,
) -> dict:
    """
    Search the entire commit history (messages, and optionally diff content)
    for a keyword or short phrase. Results are ranked by a simple relevance
    score (term frequency across message + matched diff hunks), since this
    tool intentionally avoids embeddings/vector search to stay dependency-free
    and fully local.

    Use this to answer "have we dealt with this before" -- e.g. searching
    "timeout retry" before implementing retry logic, to find prior art or
    past regressions related to the same area.
    """
    if not _is_git_repo(repo_path):
        return {"error": f"{repo_path} is not inside a git repository"}

    terms = [t.lower() for t in re.findall(r"\w+", query) if len(t) > 2]
    if not terms:
        return {"error": "query too short / no usable search terms"}

    args = ["log", "--all", "--regexp-ignore-case", "--pretty=format:%H|%an|%ad|%s", "--date=short"]
    if search_diffs:
        # -G matches commits whose diff content added/removed a line matching this regex
        args.append("-G" + "|".join(re.escape(t) for t in terms))
    else:
        args += ["--grep=" + query, "-i"]

    raw = _run_git(repo_path, args + [f"-{max_results * 3}"])  # over-fetch, then rank

    scored = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        h, author, date, subject = line.split("|", 3)
        haystack = subject.lower()
        score = sum(haystack.count(t) for t in terms)
        scored.append({
            "commit": h[:10],
            "author": author,
            "date": date,
            "message": subject,
            "issue_refs": _extract_issue_refs(subject),
            "relevance_score": score,
        })

    scored.sort(key=lambda c: c["relevance_score"], reverse=True)
    return {
        "query": query,
        "terms_used": terms,
        "results": scored[:max_results],
        "note": "Ranked by simple term-frequency; not semantic. Widen/narrow terms if results look off.",
    }


@mcp.tool()
def find_bug_introduction(
    repo_path: str,
    file_path: str,
    pattern: str,
    max_results: int = 10,
) -> dict:
    """
    Classic "pickaxe" search: find every commit that added or removed an
    occurrence of `pattern` (a literal string, e.g. a variable name, a
    condition, a magic number) inside `file_path`. This is the fastest way
    to find which commit introduced a specific line of buggy logic, or when
    a particular constant/condition was last changed.

    Example: pattern="timeout=30" on config.py to find every commit that
    changed that literal value.
    """
    if not _is_git_repo(repo_path):
        return {"error": f"{repo_path} is not inside a git repository"}

    raw = _run_git(
        repo_path,
        [
            "log",
            f"-S{pattern}",
            "--pretty=format:%H|%an|%ad|%s",
            "--date=short",
            f"-{max_results}",
            "-p",
            "--",
            file_path,
        ],
    )

    commits = []
    current = None
    diff_lines: list[str] = []

    def flush():
        if current:
            relevant = [l for l in diff_lines if pattern in l and l[:1] in "+-"]
            commits.append({**current, "matching_diff_lines": relevant[:10]})

    for line in raw.splitlines():
        if re.match(r"^[0-9a-f]{40}\|", line):
            flush()
            h, author, date, subject = line.split("|", 3)
            current = {
                "commit": h[:10],
                "author": author,
                "date": date,
                "message": subject,
                "issue_refs": _extract_issue_refs(subject),
            }
            diff_lines = []
        elif current is not None:
            diff_lines.append(line)
    flush()

    return {
        "file": file_path,
        "pattern": pattern,
        "commits_changing_pattern_newest_first": commits,
        "note": (
            "Each commit either introduced or removed an occurrence of the pattern. "
            "Check matching_diff_lines: a '+' line added it, a '-' line removed it."
        ),
    }


@mcp.tool()
def hotspot_report(
    repo_path: str,
    top_n: int = 15,
    since: Optional[str] = None,
) -> dict:
    """
    Risk radar: ranks files by how often they change (churn) and how often
    those changes look like bug fixes (commit message contains fix/bug/revert/
    regression/etc). High churn + high fix-density = the riskiest code in the
    repo, i.e. where an agent should tread carefully, add tests, or prioritize
    review.

    `since` accepts any git-recognized date expression, e.g. "6 months ago".
    """
    if not _is_git_repo(repo_path):
        return {"error": f"{repo_path} is not inside a git repository"}

    args = ["log", "--name-only", "--pretty=format:__COMMIT__|%H|%s"]
    if since:
        args.append(f"--since={since}")

    raw = _run_git(repo_path, args)

    file_total = Counter()
    file_fix = Counter()
    current_is_fix = False

    for line in raw.splitlines():
        if line.startswith("__COMMIT__|"):
            _, _h, subject = line.split("|", 2)
            current_is_fix = bool(FIX_KEYWORDS.search(subject))
        elif line.strip():
            file_total[line.strip()] += 1
            if current_is_fix:
                file_fix[line.strip()] += 1

    rows = []
    for f, total in file_total.items():
        fixes = file_fix.get(f, 0)
        risk = fixes / total if total else 0
        rows.append({
            "file": f,
            "total_commits_touching": total,
            "fix_like_commits": fixes,
            "fix_ratio": round(risk, 2),
        })

    rows.sort(key=lambda r: (r["fix_like_commits"], r["total_commits_touching"]), reverse=True)

    return {
        "since": since or "full history",
        "top_files": rows[:top_n],
        "note": (
            "fix_ratio = fraction of commits touching this file whose message looked "
            "like a bugfix. High churn + high fix_ratio is the strongest risk signal."
        ),
    }


def main():
    mcp.run()


if __name__ == "__main__":
    main()
