"""Interactive CLI REPL for SqlAssistant.

Usage: python cli.py

Loop: read user question → run_agent → print answer + per-turn + session cost.
Exit: type 'exit' / 'quit', or Ctrl+D / Ctrl+C.
"""

from anthropic import Anthropic

from agent import run_agent
from bq_client import BQClient


BANNER = """\
================================================================
 SqlAssistant — Solana smart-wallet dataset assistant
 Ask questions in Chinese or English. Type 'exit' to leave.
================================================================"""


def main():
    print(BANNER)
    client = Anthropic()
    bq = BQClient()

    messages: list = []
    session_in = 0
    session_out = 0
    session_cost = 0.0
    turn_count = 0

    while True:
        try:
            question = input("\nYou: ").strip()
        except (KeyboardInterrupt, EOFError):
            print()
            break

        if not question:
            continue
        if question.lower() in {"exit", "quit", ":q"}:
            break

        print("(thinking...)")
        try:
            text, messages, usage = run_agent(
                question, bq, client, messages=messages
            )
        except Exception as e:
            print(f"\n[error] {type(e).__name__}: {e}")
            continue

        turn_count += 1
        session_in += usage["input_tokens"]
        session_out += usage["output_tokens"]
        session_cost += usage["cost_usd"]

        print(f"\nAssistant: {text}")
        print(
            f"\n[turn {turn_count}]   "
            f"in={usage['input_tokens']} out={usage['output_tokens']} "
            f"iters={usage['iterations']} cost=${usage['cost_usd']:.4f}"
        )
        print(
            f"[session]    "
            f"in={session_in} out={session_out} cost=${session_cost:.4f}"
        )

    print("\n=== session summary ===")
    print(f"Turns:         {turn_count}")
    print(f"Input tokens:  {session_in}")
    print(f"Output tokens: {session_out}")
    print(f"Total cost:    ${session_cost:.4f}")


if __name__ == "__main__":
    main()
