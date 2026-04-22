# SqlAssistant — Project Context

> This file is auto-loaded at the start of every Claude Code session in this directory.
> It's the handoff doc from the session where this project was bootstrapped.

---

## What this project is

An **agentic Text-to-SQL assistant** that answers natural-language questions
about the author's Solana smart-wallet dataset. User asks a question in plain
Chinese/English; the assistant generates a SQL query, runs it against BigQuery,
and summarizes the result. It can self-correct if the first query fails
(agentic loop with error recovery).

**Portfolio framing:** Project B in a two-project combo. Project A is
SmartWalletsTracker (data engineering pipeline). Project B (this) is the AI
application layer on top. Together: "I built the data layer, then built an AI
assistant on top of it."

---

## Relationship with SmartWalletsTracker (SWT)

SWT lives at `~/Desktop/myTrading/SWT/SmartWalletsTracker/`. **Do not modify
SWT from this project** — they're independent repos. This project only
**reads** SWT's BigQuery dataset.

- SWT git repo:       `~/Desktop/myTrading/SWT/` (its own .git)
- SqlAssistant repo:  `~/Desktop/myTrading/SqlAssistant/` (should get its own `git init`)
- Shared BQ dataset:  `smart-wallets-tracker.whale_tracker`

**SWT's key tables this assistant queries:**

| Table | Content |
|-------|---------|
| `wallets`                 | Tracked wallet addresses + collection status |
| `wallet_candidates`       | Buffer of Dune-sourced candidate addresses (some pending, some promoted) |
| `raw_swaps`               | Raw Helius swap payloads (JSON) |
| `analyzed_swaps`          | Normalized swap records (parsed from raw) |
| `wallet_classifications`  | Rule-based classifications (smart_candidate, market_maker, proxy_bot, etc.) |
| `sol_prices`              | Daily SOL close price (for PnL calculation) |
| `ingestion_runs`          | Metadata about Dune ingestion runs |

The user's definition of "smart wallet" = **swing trader on SOL/USDC/USDT,
holds days-to-weeks, not a memecoin sniper or bot**. Factor this in when the
assistant phrases its answers.

---

## Roadmap (three-phase learning-oriented plan)

**v1 — Bespoke agent (current goal)**
- CLI REPL (`python cli.py`)
- Anthropic SDK direct, Claude tool use (agentic loop)
- Two tools: `describe_table`, `execute_sql`
- Multi-turn conversation (history preserved)
- Error recovery (failed SQL → Claude sees error → retries, with max_iterations cap)
- Read-only BigQuery access (see security below)

**v2 — RAG layer**
- RAG over DesignDoc / business definitions / smart-wallet domain glossary
- Vector DB integration (likely Chroma or pgvector, TBD)
- Streamlit UI (optional)

**v3 — Refactor to MCP server**
- Expose the same tools (`describe_table`, `execute_sql`) as an **MCP server** (Anthropic's Model Context Protocol, JSON-RPC 2.0)
- v1's bespoke agent becomes one of many possible clients; Claude Desktop / other MCP-compatible clients can also connect
- Portfolio value: shows awareness of 2024 open standards, not just proprietary SDK usage

**Why this order:** build fundamentals first (tool use loop, prompt engineering, error recovery) on a hand-rolled agent, then layer on retrieval, then generalize to the open protocol. Jumping straight to MCP would skip the learning.

**Out of scope entirely:**
- Authentication / multi-user support
- Write access to BigQuery (non-negotiable, see security below)

---

## Critical security constraint

**LLM-generated SQL must NEVER be able to modify BigQuery state.** Before
any code writes SQL-executing logic:

1. Create a dedicated GCP service account `sqlassistant-reader` with ONLY:
   - `roles/bigquery.dataViewer` on `smart-wallets-tracker.whale_tracker`
   - `roles/bigquery.jobUser` on the project
2. Store its key path in `.env` as `GOOGLE_APPLICATION_CREDENTIALS`
3. Never reuse SWT's runner/scheduler SAs — those have write permissions

This is a non-negotiable design boundary. Even if the prompt says
"you can only SELECT", the GCP layer must enforce it.

---

## Tech stack decisions (already made)

- **LLM:** Claude (Anthropic SDK), not OpenAI/LangChain
  - Reason: user already has `CLAUDE_API_KEY`; Claude's tool use is first-class
  - Avoid LangChain/LlamaIndex in v1 — too much abstraction for a learning project
- **BQ client:** `google-cloud-bigquery` (same version as SWT uses)
- **Config:** `python-dotenv` + `.env` file (mirrors SWT's pattern)
- **UI:** CLI first (`cli.py`), no Streamlit in v1

---

## Planned directory layout

```
SqlAssistant/
├── CLAUDE.md              # this file
├── README.md              # public-facing
├── .env.example           # template
├── .gitignore             # ignore .env, key.json, __pycache__
├── requirements.txt       # anthropic, google-cloud-bigquery, python-dotenv
├── agent.py               # agentic loop (Claude + tool use)
├── tools.py               # tool definitions: describe_table, execute_sql
├── bq_client.py           # read-only BQ wrapper (timeout, row cap)
├── prompts.py             # SYSTEM_PROMPT with schema description
└── cli.py                 # REPL entry point
```

---

## Known engineering challenges (interview talking points)

1. **Schema description tradeoff** — put all table schemas in system prompt?
   Token cost vs. completeness. Might use the `describe_table` tool lazily
   instead of preloading everything.
2. **Error feedback loop** — when SQL fails, give Claude the raw BQ error or
   a summary? Raw is usually better for self-correction.
3. **Infinite loop guard** — `max_iterations` cap on the agent loop; abort
   with a clear message if Claude keeps failing.
4. **Cost observability** — log token usage per turn; print running total at
   REPL exit.
5. **Ambiguous queries** — "最近的钱包" = newly added? Recently active?
   Assistant should ask for clarification, not guess.

---

## Related SWT context (for cross-project understanding)

- SWT is a daily-scheduled Cloud Run Job (9am ET via Cloud Scheduler).
- 220+ wallets currently tracked; pipeline drip-feeds 20 new wallets/day
  from a 5000-candidate Dune pool.
- See `~/Desktop/myTrading/SWT/SmartWalletsTracker/INTERVIEW_TALKING_POINTS.md`
  for full engineering stories (predicate pushdown 189s→2s, adapter pattern,
  etc.) — helpful when shaping how this assistant describes the data.

---

## Starting a new session in this project

First thing to read: this file (you're reading it). Then:
- Check `git log` for recent commits
- Check `README.md` for the user-facing description
- Check `~/.claude/projects/<this-project-key>/memory/MEMORY.md` for memories

User's communication style (from memory):
- Chinese explanations with English technical terms in parentheses
- Undergrad CS background — explain code step-by-step, don't dump large blocks
- Preparing for DE internships — tie design decisions back to interview value
