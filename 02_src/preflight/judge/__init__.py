"""Agent 4, the Judge: it reads the state and decides each of Agent 3's legal points.

It appends ``findings``, ``judge_status`` and ``judge_searches`` and edits nothing an earlier agent wrote. What it
judges is chosen in Python; the model judges only what Python delivered (C8).

Agent 3 is imported rather than copied. ``rag.pointers`` is the one resolver for the evidence pointers Agents 2 and 3
write, and ``rag.corpus.get_article`` is how LAW 29 is cited when the cross-border scope fired and Agent 3 therefore
delivered nothing about transfer. Both need nothing but the standard library, which is what C4' requires of anything
``preflight/`` imports outside the scanning pipeline: ``scanner/`` and ``clarify/`` import neither ``rag`` nor numpy,
faiss or jsonschema, and a test pins that. Agent 3's own package lives beside ``preflight/`` rather than inside it, so
its folder goes on the path here, once, where every module of Agent 4 can see it.
"""

import sys
from pathlib import Path

AGENT_3 = Path(__file__).resolve().parent.parent.parent / "agent3"

if str(AGENT_3) not in sys.path:
    sys.path.insert(0, str(AGENT_3))
