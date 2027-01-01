"""References from Agent 3's points back to the evidence Agents 1 and 2 wrote.

Agent 3 appends to the same state object, so the evidence its points rest on is already in it.
It references that evidence rather than copying it: the state says each fact once, which is what
the append-only pipeline is for, and a copy is a rendering that cannot be traced back to the item
it came from.

The shape is Agent 2's, which its questions already use to cite what they rest on:

    {"key": "personal_data_fields", "index": 2, "source": "models/user.py", "line": 12}
    {"key": "consent_signals.evidence", "index": 0, "source": "app/signup.html", "line": 7}
    {"key": "consent_signals"}                      a whole key, for a point that rests on no one item
    {"key": "answers", "index": 0, "part_id": "legal_basis"}     one answered part

Agent 2's rule applies here too: every pointer must resolve. ``resolve`` raises rather than
returning nothing, and Agent 3 refuses to write a point whose pointers do not land, the way it
refuses a matched article whose point_ref resolves to nothing.

**Agent 4 imports this module.** Do not write a second resolver: a pointer that resolves one way
here and another way there is a report that cannot be traced.

    resolve(state, pointer)        the item, part or object the pointer names
    resolve_all(state, pointers)   all of them, in order
    unresolved(state, pointers)    plain descriptions of the ones that do not land, for an error
"""

from __future__ import annotations

ANSWERS = "answers"


class DanglingPointer(LookupError):
    """A pointer that does not resolve against the state it was written for."""


def to_item(key: str, index: int, item: dict) -> dict:
    """The pointer for one item of a list Agent 1 wrote: where it is, and what was there."""
    pointer = {"key": key, "index": index}
    for field in ("source", "line"):
        if item.get(field) is not None:
            pointer[field] = item[field]
    return pointer


def to_answer(index: int, part_id: str) -> dict:
    """The pointer for one answered part of Agent 2's answers."""
    return {"key": ANSWERS, "index": index, "part_id": part_id}


def to_key(key: str) -> dict:
    """The pointer for a whole key, where a point rests on the key itself rather than one item.

    "no consent mechanism found" is the case: what it rests on is consent_signals saying ``found``
    is false, not any line inside it.
    """
    return {"key": key}


def _at(state: dict, key: str, pointer: dict) -> object:
    found: object = state
    for step in key.split("."):
        if not isinstance(found, dict) or step not in found:
            raise DanglingPointer(f"{_shown(pointer)}: the state has no {key}")
        found = found[step]
    return found


def resolve(state: dict, pointer: dict) -> object:
    """What a pointer names. Raises DanglingPointer when it does not land."""
    key = str(pointer.get("key", ""))
    if not key:
        raise DanglingPointer(f"{_shown(pointer)}: no key")
    found = _at(state, key, pointer)

    if "index" not in pointer:
        return found

    index = pointer["index"]
    if not isinstance(found, list) or not isinstance(index, int) or not 0 <= index < len(found):
        raise DanglingPointer(f"{_shown(pointer)}: no item {index} in {key}")
    item = found[index]

    if key == ANSWERS and "part_id" in pointer:
        parts = item.get("parts", []) if isinstance(item, dict) else []
        part = next((p for p in parts if p.get("part_id") == pointer["part_id"]), None)
        if part is None:
            raise DanglingPointer(f"{_shown(pointer)}: {key}[{index}] has no part "
                                  f"{pointer['part_id']!r}")
        return part

    for field in ("source", "line"):
        if field in pointer and isinstance(item, dict) and item.get(field) != pointer[field]:
            raise DanglingPointer(f"{_shown(pointer)}: {key}[{index}] has {field} "
                                  f"{item.get(field)!r}, not {pointer[field]!r}")
    return item


def resolve_all(state: dict, pointers: list[dict]) -> list:
    return [resolve(state, pointer) for pointer in pointers]


def unresolved(state: dict, pointers: list[dict]) -> list[str]:
    """One plain description per pointer that does not land, for an error that names the place."""
    problems = []
    for pointer in pointers:
        try:
            resolve(state, pointer)
        except DanglingPointer as error:
            problems.append(str(error))
    return problems


def _shown(pointer: dict) -> str:
    key, index = pointer.get("key", "?"), pointer.get("index")
    where = f"{key}[{index}]" if index is not None else str(key)
    if pointer.get("part_id"):
        where += f".{pointer['part_id']}"
    return where
