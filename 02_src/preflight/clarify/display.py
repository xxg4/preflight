"""What a founder reads for each of Agent 2's questions. Presentation only.

The terminal and the demo page both show questions through here, so they read the same. Nothing here changes a
question: the saved state keeps every question's text and every evidence pointer exactly as generate_questions wrote
them, and those are what Agents 3 to 5 read.

What changes is only what a founder would otherwise read twice. A question may rest on
exactly the places an earlier question showed. Then the fields or routes its text shares with that question become a
back-reference, "the four fields listed above", and its places point back to that question, instead of the same fields
and lines being printed again.
"""

from scanner.redact import redact

from clarify import triggers, wording


def shown(state: dict) -> list[dict]:
    """Each asked question, in asking order, as a founder should see it.

    Each is {"question": the question as saved, "text": its words, "places": its evidence as source:line, each place
    once and redacted, "places_shown_in": the number of the earlier question that showed exactly these places, or
    None}. The listing a back-reference replaces is the one Agent 2's own data anchor built, found word for word.
    """
    anchor = triggers._data_anchor(state["personal_data_fields"], state["collection_endpoints"],
                                   state["consent_signals"]["evidence"])
    listing = anchor.listing if anchor else ""
    first_shown, listed, items = {}, False, []
    for number, question in enumerate(state["questions"], start=1):
        places = tuple(dict.fromkeys(redact(f"{item['source']}:{item['line']}")
                                     for item in question["why_asked"]["evidence"]))
        earlier = first_shown.setdefault(places, number)
        earlier = earlier if earlier != number else None
        text = question["text"]
        if listing and listing in text:
            if listed and earlier is not None:
                text = text.replace(listing, _listed_above(anchor), 1)
            listed = True
        items.append({"question": question, "text": text, "places": list(places), "places_shown_in": earlier})
    return items


def places_line(item: dict) -> str:
    """Where a question's evidence is: its places, or the earlier question that showed the same ones."""
    if item["places_shown_in"] is None:
        return ", ".join(item["places"])
    return wording.SAME_PLACES.format(places="place" if len(item["places"]) == 1 else "places",
                                      number=item["places_shown_in"])


def _listed_above(anchor) -> str:
    one, many = wording.LISTED_NOUNS[anchor.kind]
    if anchor.count == 1:
        return wording.LISTED_ABOVE_ONE.format(noun=one)
    count = wording.COUNT_WORDS[anchor.count] if anchor.count < len(wording.COUNT_WORDS) else str(anchor.count)
    return wording.LISTED_ABOVE.format(count=count, noun=many)
