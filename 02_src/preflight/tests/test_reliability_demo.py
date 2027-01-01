"""reliability_demo.py: the failure trace and the recovery trace, for the presentation, offline.

The demo runs the pipeline's own retry and fallback code against a fake OpenAI inside the process. This checks that
each scene shows what it says it shows, from what that code returned, and that no key and no network are needed.
"""

import logging
import warnings

import reliability_demo


def test_the_demo_shows_each_retry_recovery_and_fallback_without_a_key_or_a_network(capsys, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    handlers, level, showing = list(logging.getLogger().handlers), logging.getLogger().level, warnings.showwarning

    assert reliability_demo.main(["--quick"]) == 0

    shown = capsys.readouterr().out
    reader, down, judge, agent_3, credit = shown.split("\n=== ")[1:]
    assert "failed (APITimeoutError: Request timed out.), retrying: attempt 2 of 3" in reader
    assert "failed (RateLimitError: " in reader and "retrying: attempt 3 of 3" in reader
    assert "reply from" in reader and "--- 3 requests; labelling ok; 4 of 4 fields labelled: recovered" in reader

    assert "labelling failed (APITimeoutError: Request timed out.)" in down
    assert "labelling failed; the scan is kept, 10 findings, 0 labelled: the fallback" in down

    assert "judging national_id at models/user.py:12 failed (Request timed out.)" in judge
    assert "reply from gpt-5.6-luna (the fake server) for email at models/user.py:10" in judge
    assert "13 points: 12 judged, 1 failed" in judge and "is unclear at high, its severity kept" in judge

    assert agent_3.count("retrying in 1s") == 2
    assert "answered on attempt 3 of 7, after 2 retries" in agent_3

    assert "labelling failed (the OpenAI account has no credit left" in credit
    assert shown.rstrip().endswith("no network, and no model was called.")

    # Whatever the demo changed to show all this, it put back.
    assert logging.getLogger().handlers == handlers and logging.getLogger().level == level
    assert warnings.showwarning is showing
