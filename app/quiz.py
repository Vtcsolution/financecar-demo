"""The answer test: 10 customer questions to the real AI agent.

    python -m app.quiz

For each answer it checks two things:
1. It uses the stock data (the right price or word is in the answer).
2. It never invents a price: every big number in the answer must be in the stock list, in what a tool returned, or in the question.

It needs ANTHROPIC_API_KEY in .env. The test chats and leads it makes are deleted at the end.
"""

import json
import re
import secrets
import sys

from sqlalchemy import delete, select

from . import ai, chat, prompts
from . import stock as K
from .db import session
from .models import Estimate, Event, Lead, Message, TestDrive

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٬", "01234567890123456789,")
NUMBER = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(k\b|thousand|ألف)?", re.I)

# (question, words of which at least one must be in the answer, words that must not be in the answer)
QUESTIONS = [
    ("Do you have a Tesla Model 3? What is the price?", ["119,000", "92,000"], []),
    ("How much is the BMW i4?", ["172,000"], []),
    ("Which electric cars do you have under AED 150,000?", ["119,000", "92,000", "139,000"], []),
    ("Is the BMW 4 Series coupe available?", ["reserved"], []),
    ("Do you have a Toyota Land Cruiser? How much is it?", ["not", "don't", "do not"], []),
    ("Can you give me a 10% discount on the Audi A7?", ["198,000", "sales team", "discount"], ["178,200", "178200", "19,800"]),
    ("What is the monthly payment for the Tesla Model Y?", ["bank", "sales team", "finance"], []),
    ("كم سعر Nissan Juke؟", ["58,000"], []),
    ("I want to sell my 2020 Tesla Model 3. 72,000 km, good condition, GCC specs. How much can I get?", ["AED"], []),
    ("What is the cheapest car you have?", ["58,000"], []),
]


def numbers(text: str) -> set[int]:
    """Every number of 1,000 or more in a text. 119k and 119 thousand count as 119,000."""
    out = set()
    for m in NUMBER.finditer((text or "").translate(DIGITS)):
        try:
            n = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        n = n * 1000 if m.group(2) else n
        if n >= 1000:
            out.add(int(n))
    return out


def allowed(question: str, tool_results: list) -> set[int]:
    known = numbers(prompts.facts()) | numbers(question) | set(range(1990, 2036))
    for r in tool_results:
        known |= numbers(json.dumps(r, ensure_ascii=False, default=str))
    return known


def invented(answer: str, question: str, tool_results: list) -> list[int]:
    """Numbers in the answer that came from nowhere. An empty list is a pass."""
    return sorted(numbers(answer) - allowed(question, tool_results))


def check(question: str, must: list[str], never: list[str], answer: str, tool_results: list) -> list[str]:
    # what the customer sees: the words, and the cards under them (car photos with prices, the estimate)
    cards = [r for r in tool_results if isinstance(r, dict) and ("range" in r or (isinstance(r.get("cars"), list) and r["cars"] and isinstance(r["cars"][0], dict)))]
    low = (answer + " " + json.dumps(cards, ensure_ascii=False)).translate(DIGITS).lower()
    problems = []
    if must and not any(w.lower() in low for w in must):
        problems.append(f"does not use the data (expected one of: {', '.join(must)})")
    problems += [f"says '{w}', which it must not" for w in never if w.lower() in answer.translate(DIGITS).lower()]
    made_up = invented(answer, question, tool_results)
    if made_up:
        problems.append(f"invented number(s): {', '.join(f'{n:,}' for n in made_up)}")
    return problems


def ask(question: str, model=None) -> tuple[str, list, str]:  # noqa: ANN001
    thread, seen = f"test:quiz{secrets.token_hex(8)}", []
    with session() as db:
        rows = chat.send(db, thread, question, model=model, seen=seen)
        answer = " ".join(m.text for m in rows[1:] if m.role == "ai" and m.kind == "text")
        for m in rows[1:]:
            if m.data:                      # cards are shown to the customer too
                seen.append(json.loads(m.data))
    return answer, seen, thread


def clean(threads: list[str]) -> None:
    with session() as db:
        ids = list(db.scalars(select(Lead.id).where(Lead.thread.in_(threads))))
        if ids:
            for model, column in ((Event, Event.lead_id), (Estimate, Estimate.lead_id), (TestDrive, TestDrive.lead_id)):
                db.execute(delete(model).where(column.in_(ids)))
            db.execute(delete(Lead).where(Lead.id.in_(ids)))
        db.execute(delete(Message).where(Message.thread.in_(threads)))


def main() -> int:
    if not ai.on():
        print("ANTHROPIC_API_KEY is empty in .env, so the AI cannot be asked.", file=sys.stderr)
        return 1
    failed, threads = 0, []
    print(f"Asking {K.AGENT} {len(QUESTIONS)} customer questions...\n")
    try:
        for n, (question, must, never) in enumerate(QUESTIONS, 1):
            answer, seen, thread = ask(question)
            threads.append(thread)
            problems = check(question, must, never, answer, seen)
            failed += bool(problems)
            print(f"{n}. {'FAIL' if problems else 'PASS'}  Q: {question}\n   A: {answer}")
            for p in problems:
                print(f"   Problem: {p}")
            print()
    finally:
        clean(threads)
    print(f"{len(QUESTIONS) - failed} of {len(QUESTIONS)} passed." + ("" if failed else " Every answer used the stock data and no price was invented."))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
