"""run_report.py: all five agents in one command, and the founder's report it prints.

Nothing here scans a URL, calls a model or clones anything. The report is checked on a saved final state; the
pipeline's stage-skipping is checked on saved states from earlier stages with the gate answering offline.
"""

import ast
import json
from pathlib import Path

import pytest

import run_report
from judge_helpers import EVALUATION, PROJECT, load_state, offline  # noqa: F401

FINISHED = EVALUATION / "runs" / "third" / "broken_shop" / "1.json"
CLEAN_FINISHED = EVALUATION / "runs" / "third" / "clean_shop" / "1.json"


@pytest.fixture
def finished() -> dict:
    return json.loads(FINISHED.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

def test_the_verdict_comes_first_and_the_disclaimer_last(finished):
    text = run_report.report(finished)

    assert text.index("LAUNCH VERDICT:  NOT READY TO LAUNCH") < text.index("WHAT TO FIX")
    assert text.index("WHAT TO FIX") < text.index("THINGS TO CONFIRM") < text.index("DISCLAIMER")
    after_heading = text.split("DISCLAIMER")[-1]
    assert " ".join(after_heading.split()).endswith(" ".join(finished["disclaimer"].split()))


def test_a_fix_names_the_file_and_line_and_what_to_change(finished):
    text = run_report.report(finished)
    fix = next(action for action in finished["action_plan"] if action["kind"] == "fix")

    assert fix["title"] in text
    assert "where: requirements.txt:4" in text
    assert fix["what_to_change"].split(". ")[0] in text.replace("\n    ", " ")


def test_the_things_to_confirm_carry_each_fact_as_a_confirm_line(finished):
    text = run_report.report(finished)

    assert "      - Confirm you have a data processing agreement with Mixpanel" in text
    assert "(5 findings, one fix)" in text                 # the five transfer findings merged


def test_fixes_come_first_and_each_section_keeps_agent_5s_priority_order(finished):
    """Agent 5 ranks both kinds together and the state keeps that rank; the report numbers what a founder reads in
    the order they read it, fixes first, without reordering either section. Presentation only."""
    import re
    text = run_report.report(finished)
    numbers = [int(found.group(1)) for line in text.split("\n") if (found := re.match(r"^\s*(\d+)\. \S", line))]
    assert numbers == list(range(1, len(numbers) + 1))

    printed_titles = [line.split(". ", 1)[1].split("   [")[0] for line in text.split("\n")
                      if re.match(r"^\s*\d+\. \S", line)]
    fixes = [a["title"] for a in finished["action_plan"] if a["kind"] == "fix"]
    confirms = [a["title"] for a in finished["action_plan"] if a["kind"] == "confirm"]
    assert [t[:40] for t in printed_titles] == [t[:40] for t in fixes + confirms]   # Agent 5's order, fixes first
    assert finished["action_plan"][0]["kind"] == "confirm"     # so the state's rank 1 is not the first line printed


FOURTH = EVALUATION / "inputs" / "fourth"


@pytest.mark.parametrize("name, where", [
    ("clean_shop", 'where: your answers to question 2, "Which legal basis do you rely on to process it?" and "What is '
                   'it used for? Name each use."'),
    ("flask_o_shop", 'where: your answers to question 4, "Which legal basis do you rely on to process it?" and "What '
                     'is it used for? Name each use."'),
])
def test_an_item_resting_on_answers_alone_names_the_questions_it_rests_on(name, where, offline):
    """The check that a legal basis covers every use has no line of code: Flask-O-shop's printed no "where" at all,
    and clean_shop's printed .env.example:8, the first consent line its point cites. It names the question the founder
    answered instead, by the number the terminal gave it and each part's own words.
    Every point comes back unclear here, so the check is on the list; the states are the ones rebuilt with today's
    evidence."""
    offline()
    state = run_report.run_advisor(run_report.run_judge(
        json.loads((FOURTH / f"{name}.agent3.json").read_text(encoding="utf-8"))))

    text = run_report.report(state)

    [block] = [block for block in text.split("\n\n") if "Check your legal basis covers every use" in block]
    assert where in " ".join(block.split())
    assert ".env.example:8" not in block
    [unread] = [block for block in text.split("\n\n") if "Check the files the scan could not read" in block] or [""]
    assert "where:" not in unread                          # a skipped file names itself, and rests on no answer


def test_a_clean_report_says_nothing_to_fix():
    state = json.loads(CLEAN_FINISHED.read_text(encoding="utf-8"))

    text = run_report.report(state)

    assert "LAUNCH VERDICT:  NO MAJOR ISSUES FOUND" in text
    assert "Nothing we can call a violation." in text
    assert "Dammam, inside Saudi Arabia" in text            # the in-Kingdom line, stated before what is open


def test_unjudged_points_are_named_as_our_failure(finished):
    state = json.loads(json.dumps(finished))
    ref = state["findings"][0]["finding_ref"]
    state["judge_status"]["points"][ref] = "failed"

    text = run_report.report(state)

    assert "NOT JUDGED" in text and ref in text and "our failure" in text


def test_no_line_of_the_report_runs_off_the_screen(finished):
    for line in run_report.report(finished).split("\n"):
        assert len(line) <= 76 or " " not in line.strip(), line


# ---------------------------------------------------------------------------
# --from-state runs only the stages a state lacks
# ---------------------------------------------------------------------------

def test_a_finished_state_is_printed_and_saved_without_running_anything(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_report, "run_judge", lambda state: pytest.fail("the judge ran on a finished state"))
    monkeypatch.setattr(run_report, "researcher", lambda state: pytest.fail("Agent 3 ran on a finished state"))
    out = tmp_path / "broken.report.json"

    assert run_report.main(["--from-state", str(FINISHED), "--out", str(out)]) == 0

    printed = capsys.readouterr().out
    assert "LAUNCH VERDICT:  NOT READY TO LAUNCH" in printed
    assert f"saved at {out}" in printed
    assert json.loads(out.read_text(encoding="utf-8"))["verdict"] == "Not ready to launch"


def test_an_agent_3_state_gets_the_judge_and_the_advisor_only(tmp_path, monkeypatch, offline, capsys):
    """The state Agent 3 saved for clean_shop: Agents 1 to 3 present, so only 4 and 5 run."""
    offline()
    monkeypatch.setattr(run_report, "researcher", lambda state: pytest.fail("Agent 3 ran twice"))
    monkeypatch.setattr(run_report.terminal, "ask", lambda *a, **k: pytest.fail("questions were asked again"))
    source = PROJECT.parent / "agent3" / "tests" / "fixtures" / "scored" / "clean_shop.agent3.json"
    out = tmp_path / "clean.report.json"

    assert run_report.main(["--from-state", str(source), "--out", str(out)]) == 0

    saved = json.loads(out.read_text(encoding="utf-8"))
    assert "findings" in saved and "action_plan" in saved
    assert saved["legal_points"] == load_state("clean_shop")["legal_points"]     # Agent 3's keys untouched
    assert "Starting from your saved answers" in capsys.readouterr().out


def test_the_default_output_name_never_collides_with_the_input(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    copied = tmp_path / "shop.preflight.json"
    copied.write_text(FINISHED.read_text(encoding="utf-8"), encoding="utf-8")

    assert run_report.main(["--from-state", str(copied)]) == 0

    assert (tmp_path / "shop.preflight.report.json").is_file()
    assert json.loads(copied.read_text(encoding="utf-8")) == json.loads(FINISHED.read_text(encoding="utf-8"))


def test_an_existing_output_file_is_refused_before_anything_runs(tmp_path, monkeypatch):
    out = tmp_path / "taken.json"
    out.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(run_report, "run_pipeline", lambda *a, **k: pytest.fail("the pipeline ran"))

    with pytest.raises(SystemExit):
        run_report.main(["--from-state", str(FINISHED), "--out", str(out)])


@pytest.mark.parametrize("argv", [[], ["a-repo", "--from-state", "x.json"]])
def test_a_repo_or_a_state_but_not_both(argv):
    with pytest.raises(SystemExit):
        run_report.main(argv)


def test_a_file_that_is_not_a_state_is_refused(tmp_path):
    not_a_state = tmp_path / "notes.json"
    not_a_state.write_text(json.dumps({"hello": "world"}), encoding="utf-8")

    with pytest.raises(SystemExit):
        run_report.main(["--from-state", str(not_a_state)])


# ---------------------------------------------------------------------------
# No second code path
# ---------------------------------------------------------------------------

NETWORK_PROCESS_AND_MODEL = {"subprocess", "socket", "ssl", "urllib", "http", "httpx", "requests", "ftplib",
                             "smtplib", "xmlrpc", "multiprocessing", "asyncio", "webbrowser", "pty", "git", "pygit2",
                             "dulwich", "openai", "langchain_core", "langsmith", "rag"}


def test_run_report_reaches_every_stage_through_an_existing_entry_point():
    """No git, network or model code of its own: the scan is run_scan's, the questions are clarify's, the rest are
    the agents' own entry points. rag is imported only inside researcher(), which is what the lazy-import rule for
    Agent 3's stack (C4') requires."""
    tree = ast.parse(Path(run_report.__file__).read_text(encoding="utf-8"))
    top_level = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            top_level |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            top_level.add(node.module.split(".")[0])

    assert top_level & NETWORK_PROCESS_AND_MODEL == set()
    assert {"run_scan", "run_questions", "clarify", "judge", "advise"} <= top_level


# ---------------------------------------------------------------------------
# What the terminal says when an outside service fails
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("refusal, sentence", [("NoCredit", "NO_CREDIT"), ("SpendLimitReached", "SPEND_LIMIT")])
def test_agent_3_stopping_for_an_account_that_cant_pay_says_so_and_names_no_missing_key_or_index(monkeypatch,
                                                                                                 refusal, sentence):
    from rag import agent3, embeddings
    from scanner import interpret
    said = getattr(interpret, sentence)

    def spent(state):
        raise getattr(embeddings, refusal)(f"https://api.openai.com/v1/embeddings returned HTTP 429: {said}")

    monkeypatch.setattr(agent3, "run_agent3", spent)
    with pytest.raises(run_report.StageFailed) as stopped:
        run_report.researcher({})

    assert str(stopped.value) == f"Agent 3 could not run: {said}"
    assert "OPENAI_API_KEY" not in str(stopped.value) and "index" not in str(stopped.value)


def test_agent_3s_retries_reach_the_log_every_time_with_the_retry_that_succeeds(monkeypatch, caplog):
    """warnings.warn prints a message once per place by default, and outside the log: a server meeting the same retry
    on two checks showed it once. Routed as run_report.py and run_web.py route them, both show, with the recovery."""
    import io
    import logging
    import urllib.error
    import warnings

    from rag import embeddings

    def limited_then_answering():
        replies = [urllib.error.HTTPError("u", 429, "Too Many Requests", {"Retry-After": "0"}, io.BytesIO(b"slow")),
                   io.BytesIO(b'{"ok": true}')]

        def fake_urlopen(request, timeout):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return fake_urlopen

    monkeypatch.setattr(embeddings.time, "sleep", lambda seconds: None)
    root, rag_logger = logging.getLogger(), logging.getLogger("rag")
    levels = root.level, rag_logger.level
    with warnings.catch_warnings():
        warnings.simplefilter("default")                     # Python's own rule: once per message and place
        try:
            root.setLevel(logging.WARNING)                   # as the commands' basicConfig leaves it
            logging.captureWarnings(False)                   # from nothing captured, whatever ran before
            run_report.agent_3_in_the_log()
            for _ in range(2):
                monkeypatch.setattr(embeddings.urllib.request, "urlopen", limited_then_answering())
                embeddings.post_json("https://example.test", {}, "key")
        finally:
            logging.captureWarnings(False)
            root.setLevel(levels[0])
            rag_logger.setLevel(levels[1])

    retried = [record for record in caplog.records
               if record.name == "py.warnings" and "retrying" in record.getMessage()]
    recovered = [record for record in caplog.records
                 if record.name == "rag.embeddings" and "answered on attempt 2 of 7" in record.getMessage()]
    assert (len(retried), len(recovered)) == (2, 2)


def test_agent_3_says_an_account_that_cant_pay_in_the_words_agents_1_and_4_use():
    """Agent 3 can't import preflight's own words, so it keeps a copy, and this holds the two to one wording."""
    from rag import embeddings
    from scanner import interpret

    assert (embeddings.NO_CREDIT, embeddings.SPEND_LIMIT) == (interpret.NO_CREDIT, interpret.SPEND_LIMIT)
    assert (embeddings.SPENT_QUOTA, embeddings.SPEND_LIMIT_REACHED) == (interpret.SPENT_QUOTA,
                                                                        interpret.SPEND_LIMIT_REACHED)
