"""Claude tool-use agent loop for SqlAssistant.

Ties together:
- SYSTEM_PROMPT (prompts.py)  — schema context + rules
- TOOLS + dispatch_tool (tools.py)  — describe_table, execute_sql
- BQClient (bq_client.py)  — read-only BQ access
- Anthropic SDK  — Claude API client

Loop: Claude responds → if tool_use, dispatch & append result → if end_turn, return text.
Self-heals on SQL error via is_error flag. max_iterations caps runaway loops.
"""

import os

from dotenv import load_dotenv
from anthropic import Anthropic

from bq_client import BQClient
from tools import TOOLS, dispatch_tool
from prompts import SYSTEM_PROMPT

load_dotenv()

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")
MAX_TOKENS = 4096

# Sonnet 4.6 on-demand pricing (USD per 1M tokens). Verify at anthropic.com/pricing.
INPUT_PRICE_PER_MTOK = 3.00
OUTPUT_PRICE_PER_MTOK = 15.00


def compute_cost_usd(input_tokens: int, output_tokens: int) -> float:
    return (
        input_tokens * INPUT_PRICE_PER_MTOK
        + output_tokens * OUTPUT_PRICE_PER_MTOK
    ) / 1_000_000


def run_agent(
    user_message: str,
    bq: BQClient,
    client: Anthropic,
    messages: list | None = None,
    max_iterations: int = 10,
    verbose: bool = False,
) -> tuple[str, list, dict]:
    """Run one user turn through the agentic loop.

    Args:
        user_message: the user's natural-language question.
        bq: BQClient instance (injected for testability).
        client: Anthropic SDK client.
        messages: prior conversation history (None for a fresh conversation).
        max_iterations: hard cap on tool-use rounds to prevent infinite loops.
        verbose: if True, print each tool call + result (for debugging / demo).

    Returns:
        (assistant_text, updated_messages, usage_stats)
    """
    messages = messages if messages is not None else []
    messages.append({"role": "user", "content": user_message})

    total_input_tokens = 0
    total_output_tokens = 0

    for iteration in range(max_iterations):
        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
        )

        total_input_tokens += response.usage.input_tokens
        total_output_tokens += response.usage.output_tokens

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            text_blocks = [b.text for b in response.content if b.type == "text"]
            final_text = "\n".join(text_blocks).strip()
            return final_text, messages, {
                "input_tokens": total_input_tokens,
                "output_tokens": total_output_tokens,
                "iterations": iteration + 1,
                "cost_usd": compute_cost_usd(total_input_tokens, total_output_tokens),
            }

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                if verbose:
                    print(f"[tool] {block.name}({block.input})")
                content, is_error = dispatch_tool(block.name, block.input, bq)
                if verbose:
                    preview = content if len(content) < 300 else content[:300] + "..."
                    tag = "ERROR" if is_error else "ok"
                    print(f"[{tag}] {preview}\n")
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": content,
                    "is_error": is_error,
                })
            messages.append({"role": "user", "content": tool_results})
            continue

        return (
            f"[agent] Unexpected stop_reason: {response.stop_reason}",
            messages,
            {
                "input_tokens": total_input_tokens,
                "output_tokens": total_output_tokens,
                "iterations": iteration + 1,
                "cost_usd": compute_cost_usd(total_input_tokens, total_output_tokens),
            },
        )

    return (
        f"[agent] Max iterations ({max_iterations}) reached without completion. "
        f"The query may be too complex or Claude got stuck in a retry loop.",
        messages,
        {
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
            "iterations": max_iterations,
            "cost_usd": compute_cost_usd(total_input_tokens, total_output_tokens),
        },
    )


if __name__ == "__main__":
    client = Anthropic()
    bq = BQClient()

    questions = [
        "How many active wallets are there?",
        "What's the average win rate across all wallets?",
    ]

    messages: list = []
    session_cost = 0.0
    session_in = 0
    session_out = 0

    for i, question in enumerate(questions, 1):
        print(f"\n=== Q{i}: {question} ===\n")

        text, messages, usage = run_agent(
            question, bq, client, messages=messages, verbose=True
        )

        session_in += usage["input_tokens"]
        session_out += usage["output_tokens"]
        session_cost += usage["cost_usd"]

        print(f"A: {text}\n")
        print(f"--- this turn ---")
        print(f"Iterations:    {usage['iterations']}")
        print(f"Input tokens:  {usage['input_tokens']}")
        print(f"Output tokens: {usage['output_tokens']}")
        print(f"Cost:          ${usage['cost_usd']:.4f}")
        print(f"--- session total ---")
        print(f"Input tokens:  {session_in}")
        print(f"Output tokens: {session_out}")
        print(f"Cost:          ${session_cost:.4f}")
