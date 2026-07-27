<<<<<<< HEAD
# ChronoGit-MCP
A local MCP server that gives coding agents git archaeology powers, helping them understand why code exists, trace when bugs were introduced, investigate past fixes, and see how the codebase evolved over time.
=======
<p align="center">
  <img src="docs/banner.svg" alt="git-timeline-mcp — git archaeology for coding agents" width="920"/>
</p>

<p align="center">
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.10%2B-blue.svg" alt="Python 3.10+"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-green.svg" alt="Apache 2.0"/></a>
  <img src="https://img.shields.io/badge/MCP-compatible-8b5cf6.svg" alt="MCP compatible"/>
  <img src="https://img.shields.io/badge/git-only-local-64748b.svg" alt="Local git only — no cloud"/>
  <a href="https://github.com/1NF1N172/ChronoGit-MCP/actions"><img src="https://github.com/1NF1N172/ChronoGit-MCP/actions/workflows/ci.yml/badge.svg" alt="CI"/></a>
</p>

# git-timeline-mcp

**Give your coding agent git archaeology powers.**

An [MCP](https://modelcontextprotocol.io) server that lets Claude, Cursor, or any
MCP-compatible agent answer questions like:

- *"Why does this function do it this way?"*
- *"Which commit introduced this bug, and why?"*
- *"Have we run into this exact problem before?"*
- *"What's the riskiest, most bug-prone code in this repo right now?"*

...by mining the repo's own git history. **No embeddings, no vector DB, no API
keys, no cloud calls.** It shells out to `git` — the same `git` already sitting
in your repo — and turns its output into structured, agent-friendly JSON.

```mermaid
flowchart LR
  A["Coding agent\n(Cursor / Claude)"] -->|MCP tools| B["git-timeline-mcp"]
  B -->|subprocess| C["git blame / log / -S / -G"]
  C --> D["Your repo\n(local disk)"]
  B -->|compact JSON| A
```

Most MCP servers give an agent *more data* (Slack, Postgres, the filesystem).
This one gives an agent *more context about the data it already has*: the
reasoning trail left behind in commit messages and diffs, which today's
coding agents almost never look at.

---

## Why this instead of just telling the agent to run `git log`?

| Raw `git` in chat | git-timeline-mcp |
|-------------------|------------------|
| Long porcelain text | One task → one JSON payload |
| Agent re-parses every time | Pre-grouped blame, ranked search, risk rows |
| Easy to hit token limits | Truncation and structure built in |

It can run `git log`, but general-purpose output is verbose and
unstructured — agents burn tokens re-parsing it and often give up after one
attempt. Each tool here does one archaeology task well and returns compact,
pre-parsed JSON (grouped blame ranges, ranked search hits, risk scores)
instead of raw porcelain text.

---

## Tools

<p align="center">
  <img src="docs/tool-map.svg" alt="Diagram: five MCP tools mapped to git commands" width="720"/>
</p>

| Tool | What it answers |
|---|---|
| `blame_narrative` | "Who touched these lines, and why?" — groups contiguous lines by commit with message + any `#issue` refs. |
| `symbol_history` | "How has this function/block evolved over time?" — full chronological diff history of a line range. |
| `search_commit_history` | "Have we dealt with this before?" — keyword search over commit messages *and* diff content, ranked by relevance. |
| `find_bug_introduction` | "Which commit added/removed this exact line/value?" — classic `git log -S` pickaxe search, pre-parsed. |
| `hotspot_report` | "Where's the riskiest code in this repo?" — ranks files by fix-like commit count and churn. |

```mermaid
flowchart TD
  Q{"What do you need?"}
  Q -->|Understand current lines| B["blame_narrative"]
  Q -->|Evolution of a block| S["symbol_history"]
  Q -->|Prior art / regressions| H["search_commit_history"]
  Q -->|Who changed this literal| P["find_bug_introduction"]
  Q -->|Risky files| R["hotspot_report"]
```

---

## Install

Requires Python 3.10+ and `git` on `PATH`.

```bash
git clone https://github.com/1NF1N172/ChronoGit-MCP
cd ChronoGit-MCP
pip install -e ".[dev]"   # optional: pytest for development
```

Or run without installing, via `uvx`:

```bash
uvx --from git+https://github.com/1NF1N172/ChronoGit-MCP git-timeline-mcp
```

### Claude Desktop / Claude Code

Add to your MCP config (`claude_desktop_config.json`, or `.mcp.json` for
Claude Code):

```json
{
  "mcpServers": {
    "git-timeline": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/1NF1N172/ChronoGit-MCP", "git-timeline-mcp"]
    }
  }
}
```

If installed locally instead:

```json
{
  "mcpServers": {
    "git-timeline": {
      "command": "git-timeline-mcp"
    }
  }
}
```

### Cursor

In **Cursor Settings → MCP** (or `.cursor/mcp.json` in your project):

```json
{
  "mcpServers": {
    "git-timeline": {
      "command": "git-timeline-mcp",
      "args": []
    }
  }
}
```

Use the `uvx` block above if you prefer not to `pip install` globally.

---

## Usage

Every tool takes a `repo_path` argument (**repository root**), so one server
instance can serve any repo on disk — you don't need to run the server from
inside that repo.

Example prompts once connected:

> "Using git-timeline, explain why lines 40-60 of `auth.py` look the way they
> do before I refactor them."

> "Search the git history for anything related to 'connection pool timeout' —
> have we fought this before?"

> "Which commit changed `MAX_RETRIES` last, and why?"

> "Give me a hotspot report for this repo so I know where to focus test
> coverage."

---

## Design notes / limitations

- **Local and deterministic by design.** Search ranking is plain keyword/term
  frequency (via `git log -G` and simple scoring), not semantic embeddings.
  That's a deliberate tradeoff for zero setup and zero cost — it works
  offline, on private repos, with no data leaving your machine.
- `issue_refs` are just `#123`-style regex matches pulled from commit
  messages. Pair this server with a GitHub/Jira MCP server if you want the
  agent to resolve those references to full issue content.
- Works on any local git repository, not just GitHub-hosted ones.
- Large monorepos: `symbol_history` and `blame_narrative` scale with the
  length of the file's history for that line range, not the whole repo, so
  they stay fast even in big repos.

---

## Contributing

Issues and PRs welcome, especially for additional archaeology tools (e.g.
merge/rebase-aware history, cross-branch comparison, co-change analysis).

---

## License

[Apache License 2.0](LICENSE)
>>>>>>> 3cd4f1b (Initial release: git archaeology MCP server)
