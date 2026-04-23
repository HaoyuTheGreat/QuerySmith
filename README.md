# SqlAssistant

A natural-language BigQuery assistant for a Solana smart-wallet dataset. Ask a
question in English or Chinese, and Claude generates the SQL, executes it
against BigQuery, and summarizes the result. If the SQL fails, the agent
reads the BigQuery error and rewrites the query on the next iteration — no
hand-coded retry logic.

This is **Project B** of a two-project portfolio:

| | Project |
|---|---|
| **A** | [SmartWalletsTracker](../SWT/) — daily pipeline that ingests, parses, classifies wallets into BigQuery |
| **B** | **SqlAssistant** (this repo) — LLM application layer on top of that dataset |

---

## Highlights

- **Agentic tool-use loop** with self-healing via `is_error` flag — Claude
  sees raw BigQuery errors and self-corrects (observed recovering from
  QUALIFY/aggregate conflicts without any retry code on my side).
- **Read-only BigQuery access** enforced at the IAM layer. A dedicated
  `sqlassistant-reader` service account holds only `dataViewer` + `jobUser` —
  the LLM cannot write even if the prompt is jailbroken.
- **Multi-turn conversation** with client-side history persistence — pronouns
  like *"which one"* / *"the ones"* resolve against prior turns.
- **Cost + token observability** — every turn prints input/output tokens,
  iteration count, and USD cost; session cumulative cost printed on exit.
- **Hybrid schema strategy** — hot-path tables in the system prompt, cold-path
  tables fetched on demand via `describe_table` tool call.
- **Layered guardrails** — query timeout (server + client), row cap
  (injected SQL `LIMIT` + result-iteration break), and a `max_iterations`
  cap on the agent loop.

See [`INTERVIEW_TALKING_POINTS.md`](INTERVIEW_TALKING_POINTS.md) for the full
design rationale and trade-off discussion behind each decision.

---

## Demo

```
================================================================
 SqlAssistant — Solana smart-wallet dataset assistant
 Ask questions in Chinese or English. Type 'exit' to leave.
================================================================

You: How many wallets do you have?
(thinking...)

A: There are 341 wallets in total, all currently active.

[turn 1]   in=5297 out=123 iters=2 cost=$0.0177

You: which one has the highest PnL?
(thinking...)

A: The top wallet by total PnL is DXuH9h...4oKV at 121,073 SOL,
   though it carries a `data_clipped` tag — its upstream swap data
   was truncated, so the PnL is an approximation. The highest
   reliably-classified (`smart_candidate`) wallet is G8p5ww...3S2h
   at 54,762 SOL with a 55.6% win rate over 829 swaps.

[turn 2]   in=7414 out=875 iters=2 cost=$0.0354

You: give me the ones marked as market_maker?
(thinking...)

A: 12 wallets are tagged `market_maker`. Most are also high_frequency —
   one trades at 355 swaps/day. Two are in the red; most sit at ~0 PnL
   because they couldn't close positions cleanly. [...]

[turn 3]   in=19131 out=1389 iters=3 cost=$0.0782

=== session summary ===
Turns:         3
Input tokens:  31842
Output tokens: 2387
Total cost:    $0.1313
```

Note how turn 2's *"which one"* and turn 3's *"the ones"* resolve correctly —
that's multi-turn context working. `iters=3` on turn 3 indicates a silent
self-heal (`verbose=False` in CLI mode; `verbose=True` in `agent.py` shows
the intermediate tool calls).

---

## Architecture

```
┌─────────────────┐
│     cli.py      │  REPL — reads user input, persists messages list
└────────┬────────┘
         │ run_agent(question, bq, client, messages)
         ▼
┌─────────────────┐
│    agent.py     │  Claude tool-use loop — dispatches tools, self-heals,
└────────┬────────┘  tracks tokens + cost, capped by max_iterations
         │
   ┌─────┴─────┬──────────┐
   ▼           ▼          ▼
┌────────┐ ┌────────┐ ┌───────────┐
│tools.py│ │prompts │ │ Anthropic │
│  tool  │ │  .py   │ │    API    │
│schemas │ │ SYSTEM │ │           │
│+ disp. │ │_PROMPT │ └───────────┘
└───┬────┘ └────────┘
    │
    ▼
┌──────────────┐
│ bq_client.py │  Single chokepoint for BigQuery — timeout,
└──────┬───────┘  row cap, schema introspection
       │
       ▼
┌──────────────┐
│   BigQuery   │  smart-wallets-tracker.whale_tracker
│  (read-only) │  (IAM-enforced: dataViewer + jobUser)
└──────────────┘
```

**One-line summary per file:**

| File | Purpose |
|---|---|
| `cli.py` | Interactive REPL — multi-turn, cost logging |
| `agent.py` | Agentic tool-use loop with self-healing + cost tracking |
| `tools.py` | `describe_table` and `execute_sql` tool schemas + dispatcher |
| `prompts.py` | `SYSTEM_PROMPT` with hybrid schema strategy |
| `bq_client.py` | Read-only BigQuery wrapper with guardrails |

---

## Quickstart

**Prerequisites:**
- Python 3.11+
- A GCP service account with `roles/bigquery.dataViewer` on the target
  dataset and `roles/bigquery.jobUser` on the project
- An Anthropic API key

**Setup:**

```bash
git clone <this-repo>
cd SqlAssistant

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env and set:
#   ANTHROPIC_API_KEY=sk-ant-...
#   GOOGLE_APPLICATION_CREDENTIALS=./your-sa-key.json
#   BQ_PROJECT_ID=smart-wallets-tracker
#   BQ_DATASET=whale_tracker
```

**Run:**

```bash
python cli.py              # interactive REPL (verbose=False, clean output)
python agent.py            # debug mode — shows every tool call and result
python bq_client.py        # smoke-test the BQ connection
```

---

## Tech stack

- **Python 3.11**
- **Anthropic SDK** (`claude-sonnet-4-6`) — tool-use protocol
- **google-cloud-bigquery** — official BQ client
- **python-dotenv** — `.env` config loading

No LangChain, no LlamaIndex, no vector DB in v1 — intentionally
hand-rolled to learn the tool-use loop from first principles.

---

## Design decisions (short version)

1. **Read-only at the IAM layer, not the prompt layer.** The LLM is
   untrusted input; a jailbreak can't cause writes because the service
   account literally doesn't have write permissions.
2. **BQClient as a single chokepoint.** All BigQuery traffic routes
   through one class, so guardrails (timeout, row cap) apply uniformly
   and swapping to Snowflake later means one file changes.
3. **Errors pass through unaltered.** `is_error=True` on tool results
   lets Claude read raw BigQuery error text and self-correct. Swallowing
   or "prettifying" errors would remove signal.
4. **Hybrid schema in the prompt.** Hot-path tables (`wallets`,
   `analyzed_swaps`, `wallet_classifications`) are described inline —
   cheap tokens, fewer round trips. Cold-path tables are fetched via
   `describe_table` on demand.
5. **State lives client-side.** The `messages` list in `cli.py` is the
   conversation state; the Anthropic API is stateless. Multi-turn works
   because we resend the full history each turn — at the cost of
   compounding input tokens.

Full rationale (with observed evidence from real runs) in
[`INTERVIEW_TALKING_POINTS.md`](INTERVIEW_TALKING_POINTS.md).

---

## Roadmap

- [x] **v1 — Bespoke agent** — CLI REPL, Anthropic SDK direct, two tools,
      multi-turn history, cost tracking, self-healing loop.
- [ ] **v2 — RAG layer** — retrieve domain glossary / design notes at query
      time; add message summarization to control context growth.
- [ ] **v3 — MCP server refactor** — expose the same tools over Anthropic's
      Model Context Protocol so Claude Desktop and other MCP clients can
      connect.

---

## License

Personal portfolio project. No license granted for reuse.
