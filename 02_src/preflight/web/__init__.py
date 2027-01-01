"""Preflight's web front end: a small FastAPI server and one plain page.

It sits outside the pipeline, like run_scan.py, run_questions.py and run_report.py (C7), and adds nothing to it. Every
stage is an existing entry point: the scan is ``run_scan.scan_target``, the one function that clones or scans for every
command; the questions are ``clarify.agent.generate_questions`` and ``process_answers``; Agent 3 is reached through
``run_report.researcher``; Agents 4 and 5 are ``run_judge`` and ``run_advisor``. There is no second copy of the
pipeline here, and no git, network or model code of its own; a test checks.

- ``jobs.py`` runs one check per job on a background thread and records the stage it is really in.
- ``views.py`` is what the page shows: the questions and the report, read from the state. Presentation only.
- ``wording.py`` is every word the server says.
- ``server.py`` is the API, bound to this machine only.

Run it with ``preflight/.venv/Scripts/python.exe preflight/run_web.py``.
"""
