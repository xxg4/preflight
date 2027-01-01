"""Ask Agent 2's questions in a terminal, and collect the answers in the shape process_answers takes.

Display and input only. Nothing here decides what's asked or judges an answer, so a web page can replace this module
later without touching agent.py or triggers.py. What each question reads like comes from display.py, which the demo
page shares. A question resting on places an earlier question showed points back to them rather than repeating them.

Every part can be skipped with an empty line, and a skipped part is left out of what's returned, so process_answers
records it as unanswered: a founder who doesn't know says so, and is never forced into an answer. A choice is a number
from the list, and anything else is asked for again, because that means the terminal didn't understand the founder,
not that the answer was judged.

Each question is shown with why it's asked and the file and line behind it, redacted (C3), so the founder can see it
rests on something real in their code. brief leaves those two lines out, for demos and repeat runs.
"""

from collections.abc import Callable

from clarify import display

SKIP = "press Enter to skip"
INPUT_ENDED = "Input ended, so every part not answered yet is recorded as unanswered."


def ask(state: dict, read: Callable[[str], str], write: Callable[[str], None], brief: bool = False) -> dict:
    """Show each of the state's questions and read its answers, returning ``{question_id: {part_id: {"choice", "text"}}}``.

    ``read(prompt)`` returns the line the founder typed, and raises EOFError when input ends: every part not answered by
    then is left unanswered. ``write(line)`` shows one line. ``brief`` shows each question and its options only,
    without why it's asked or where in the code it came from.
    """
    items = display.shown(state)
    if not items:
        write("There are no questions to ask.")
        return {}
    count = len(items)
    write(f"There {'is 1 question' if count == 1 else f'are {count} questions'}. Answer what you can, and {SKIP} any "
          "part you can't: a skipped part is recorded as unanswered, never guessed.")
    answers = {}
    try:
        for number, item in enumerate(items, start=1):
            _show(item, number, count, write, brief)
            question = item["question"]
            for part_number, part in enumerate(question["parts"], start=1):
                answer = _ask_part(part, part_number, len(question["parts"]), read, write)
                if answer:
                    answers.setdefault(question["id"], {})[part["id"]] = answer
    except EOFError:
        write(INPUT_ENDED)
    return answers


def _show(item: dict, number: int, count: int, write: Callable[[str], None], brief: bool) -> None:
    lines = ["", f"Question {number} of {count}", item["text"]]
    if not brief:
        lines += [f"Why we ask: {item['question']['why_asked']['reason']}",
                  f"Found in your code at: {display.places_line(item)}"]
    for line in lines:
        write(line)


def _ask_part(part: dict, number: int, count: int, read: Callable[[str], str], write: Callable[[str], None]) -> dict:
    """One part's answer: {"choice"}, {"choice", "text"} or {"text"}, or {} when the founder skips it."""
    if count > 1:
        write(f"Part {number} of {count}: {part['prompt']}")
    elif part["prompt"]:
        write(part["prompt"])
    if part["type"] == "text":
        text = read(f"Your answer ({SKIP}): ").strip()
        return {"text": text} if text else {}
    options = part["options"]
    for option_number, option in enumerate(options, start=1):
        write(f"  {option_number}. {option['label']}")
    while True:
        typed = read(f"Choose 1-{len(options)}, or {SKIP}: ").strip()
        if not typed:
            return {}
        if typed.isdecimal() and 1 <= int(typed) <= len(options):  # Arabic-Indic digits count: ٦ is 6
            break
        write(f"Choose a number from 1 to {len(options)}, or press Enter to skip.")
    option = options[int(typed) - 1]
    if not option["detail"]:
        return {"choice": option["value"]}
    detail = read(f"{option['detail']} ({SKIP}): ").strip()
    return {"choice": option["value"], "text": detail} if detail else {"choice": option["value"]}
