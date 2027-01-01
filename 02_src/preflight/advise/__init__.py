"""Agent 5, the Advisor: it turns Agent 4's findings into a prioritised to-do list and one line of verdict.

It appends ``action_plan``, ``verdict``, ``verdict_reason`` and ``disclaimer``, and edits nothing an earlier agent
wrote. It makes no model call: every word it says is in ``advise/wording.py``, and every decision -- what merges with
what, how much effort a fix is, what order the list is in, and the launch verdict itself -- is a Python rule.

It reads Agent 4's ``findings`` and ``judge_status`` and nothing else of the judgment, and it reaches the state's
earlier keys only through ``judge.rules``, which resolves evidence with ``rag.pointers``. There is no second
resolver and no second copy of the in-Kingdom rule. The one earlier key it reads directly is Agent 1's
``scan_status``: an all-clear needs every finder to have read everything, and a binary file the scan skipped is
listed under things to confirm.
"""
