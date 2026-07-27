import subprocess
import textwrap

import pytest

from git_timeline_mcp import server as s


@pytest.fixture()
def toy_repo(tmp_path):
    repo = tmp_path / "toy_repo"
    repo.mkdir()

    def run(*args):
        subprocess.run(["git"] + list(args), cwd=repo, check=True,
                        capture_output=True, text=True)

    run("init", "-q")
    run("config", "user.email", "a@example.com")
    run("config", "user.name", "Alice")

    def write_and_commit(content, message, author=None):
        (repo / "config.py").write_text(textwrap.dedent(content))
        run("add", "-A")
        if author:
            run("config", "user.name", author)
        run("commit", "-q", "-m", message)

    write_and_commit(
        """\
        TIMEOUT = 10
        RETRIES = 1

        def connect():
            return {"timeout": TIMEOUT, "retries": RETRIES}
        """,
        "Initial config with basic connect()",
    )
    write_and_commit(
        """\
        TIMEOUT = 10
        RETRIES = 1

        def connect():
            # simple retry loop
            for i in range(RETRIES):
                pass
            return {"timeout": TIMEOUT, "retries": RETRIES}
        """,
        "Add retry loop scaffold, refs #12",
    )
    write_and_commit(
        """\
        TIMEOUT = 30
        RETRIES = 1

        def connect():
            # simple retry loop
            for i in range(RETRIES):
                pass
            return {"timeout": TIMEOUT, "retries": RETRIES}
        """,
        "Bump timeout to 30s, fixes flaky connections #14",
        author="Bob",
    )

    return str(repo)


def test_blame_narrative_groups_by_commit(toy_repo):
    out = s.blame_narrative(toy_repo, "config.py", 1, 2)
    assert "commits_touching_range" in out
    authors = {g["author"] for g in out["commits_touching_range"]}
    assert "Bob" in authors  # last touched TIMEOUT line


def test_blame_narrative_repeated_commit_keeps_metadata(toy_repo):
    out = s.blame_narrative(toy_repo, "config.py", 1, 8)
    for g in out["commits_touching_range"]:
        assert g["author"] != "unknown"
        assert g["summary"] != ""


def test_find_bug_introduction_locates_commit(toy_repo):
    out = s.find_bug_introduction(toy_repo, "config.py", "TIMEOUT = 30")
    commits = out["commits_changing_pattern_newest_first"]
    assert len(commits) == 1
    assert "14" in commits[0]["issue_refs"]


def test_search_commit_history_case_insensitive(toy_repo):
    out = s.search_commit_history(toy_repo, "timeout retry")
    messages = [r["message"] for r in out["results"]]
    assert any("Bump timeout" in m for m in messages)
    assert any("retry loop" in m for m in messages)


def test_hotspot_report_counts_fix_commits(toy_repo):
    out = s.hotspot_report(toy_repo)
    row = out["top_files"][0]
    assert row["file"] == "config.py"
    assert row["fix_like_commits"] >= 1


def test_symbol_history_returns_diffs(toy_repo):
    out = s.symbol_history(toy_repo, "config.py", 4, 8)
    assert out["commit_count_returned"] >= 2
    assert all("diff" in c for c in out["history_newest_first"])


def test_non_repo_path_errors_gracefully(tmp_path):
    out = s.blame_narrative(str(tmp_path), "nope.py", 1, 2)
    assert "error" in out
