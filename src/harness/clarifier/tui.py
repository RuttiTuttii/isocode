"""tiny terminal interview, stdlib only, arrow-key tui comes later."""

from __future__ import annotations

from harness.clarifier.types import ClarifierQuestion


def ask_one(question: ClarifierQuestion) -> str:
    # print one question, numbered options, free text always allowed
    print(f"\n[step {question.step_index}] {question.question_text}")
    if question.reasoning:
        print(f"why: {question.reasoning}")
    if question.options:
        for i, option in enumerate(question.options, start=1):
            print(f"  {i}) {option}")
        print("tip: type a number or your own answer")
    else:
        print("tip: type your answer freely")
    try:
        raw = input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        # ctrl-d / ctrl-c means stop the interview, caller treats empty as abort
        print("")
        return ""
    if question.options and raw.isdigit():
        idx = int(raw) - 1
        if 0 <= idx < len(question.options):
            return question.options[idx]
    return raw


def confirm_spec(spec_markdown: str) -> bool:
    # final yes/no gate before writing files, human-in-the-loop per manifesto
    print("\n--- draft spec ---")
    print(spec_markdown[:2000])
    print("------------------")
    try:
        raw = input("accept spec? [Y/n] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("")
        return False
    return raw in ("", "y", "yes")
