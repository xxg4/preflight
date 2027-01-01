"""web/jobs.py: a check runs through the pipeline's own entry points, says which agent it is in, and stops with a reason
a founder can act on.

Nothing here clones over the network or calls a model. Agent 1 answers from a saved state or scans a fixture a fake git
"cloned"; Agent 3 answers from the same saved run; the Judge runs for real with the gate offline, as in the Judge's own
tests. Where a test needs to see a stage while it runs, the agent is paused on an event on a real thread, so what the job
says is what is running, never what a timer guessed.
"""

import json
import logging
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

import run_report
import run_scan
from advise import wording as advice
from advise.agent import ADVISOR_KEYS
from helpers import BROKEN_SHOP
from judge.agent import JUDGE_KEYS
from judge_helpers import applies_to_all, offline, slug  # noqa: F401 - offline is a fixture
from scanner import agent
from web import jobs as checks
from web import views
from web import wording as w
from web_helpers import AGENT_3_KEYS, COMMIT, GIT, URL, given, saved, scanned, wait_for, with_keys


@pytest.fixture
def jobs():
    """Jobs that run each half of a check at once, in the test's own thread."""
    made = checks.Jobs(background=lambda work: work())
    yield made
    made.close()


@pytest.fixture
def run() -> dict:
    return saved()


@pytest.fixture
def agent_1_and_3(monkeypatch, run):
    """Agent 1 and Agent 3 answer from broken_shop's saved run, and each call is recorded."""
    calls = []

    def scan(url):
        calls.append(("scan", url))
        return scanned(run)

    def research(state):
        calls.append(("research", "legal_points" in state))
        return with_keys(state, run, AGENT_3_KEYS)

    monkeypatch.setattr(run_scan, "scan_target", scan)
    monkeypatch.setattr(run_report, "researcher", research)
    return calls


# ---------------------------------------------------------------------------
# A whole check, through the entry points
# ---------------------------------------------------------------------------

def test_a_check_reaches_every_stage_through_its_own_entry_point(jobs, agent_1_and_3, run, offline):
    offline()
    job = jobs.start(URL)

    asked = job.view()
    assert set(asked) == {"id", "repo", "status", "stage", "step", "steps", "detail", "progress", "questions",
                          "report", "error"}                            # never the state itself: that is a download
    assert (asked["status"], asked["stage"]) == ("awaiting_answers", w.INTERVIEWER)
    assert [question["id"] for question in asked["questions"]] == [question["id"] for question in run["questions"]]
    assert asked["questions"] == views.questions(job.state)            # generate_questions ran, for real
    assert asked["report"] is None and asked["repo"]["commit"] == COMMIT

    jobs.answer(job, given(run))

    done = job.view()
    assert (done["status"], done["stage"], done["error"]) == ("done", w.ADVISOR, None)
    assert done["report"]["verdict"] in advice.VERDICTS and done["questions"] is None
    assert job.state["answers"] == run["answers"]                        # process_answers recorded exactly these
    assert agent_1_and_3 == [("scan", URL), ("research", False)]
    assert set(job.state) == set(run)                                    # every agent's keys, and nothing else


def test_the_stage_is_the_agent_that_is_running(monkeypatch, run):
    """Each agent is paused on a real thread; while it waits, the job says it is in that agent's step."""
    names = ("scan", "research", "judge", "advise")
    entered = {name: threading.Event() for name in names}
    release = {name: threading.Event() for name in names}

    def paused(name, then):
        def call(argument):
            entered[name].set()
            assert release[name].wait(10)
            return then(argument)
        return call

    monkeypatch.setattr(run_scan, "scan_target", paused("scan", lambda url: scanned(run)))
    monkeypatch.setattr(run_report, "researcher", paused("research", lambda state: with_keys(state, run, AGENT_3_KEYS)))
    monkeypatch.setattr(checks, "run_judge", paused("judge", lambda state: with_keys(state, run, JUDGE_KEYS)))
    monkeypatch.setattr(checks, "run_advisor", paused("advise", lambda state: with_keys(state, run, ADVISOR_KEYS)))
    jobs = checks.Jobs()
    try:
        job = jobs.start(URL)
        assert entered["scan"].wait(10)
        assert (job.view()["status"], job.view()["stage"]) == ("running", w.READER)
        release["scan"].set()
        wait_for(lambda: job.view()["status"] == "awaiting_answers")

        jobs.answer(job, given(run))
        for name, stage in (("research", w.RESEARCHER), ("judge", w.JUDGE), ("advise", w.ADVISOR)):
            assert entered[name].wait(10)
            seen = job.view()
            assert (seen["status"], seen["stage"], seen["step"]) == ("running", stage, w.STEPS.index(stage))
            assert seen["detail"] == w.STEP_DETAILS[stage]
            release[name].set()
        wait_for(lambda: job.view()["status"] == "done")
    finally:
        for event in release.values():
            event.set()
        jobs.close()


# ---------------------------------------------------------------------------
# The Reader's step: the clone, read from run_scan's own lines, and removed once the scan is over
# ---------------------------------------------------------------------------

@pytest.fixture
def git(monkeypatch, tmp_path):
    """A fake git that "clones" broken_shop into the clone's folder, with the temp folder moved to tmp_path."""
    seen = []

    def fake(command, **options):
        if "clone" in command:
            seen.append(command)
            shutil.copytree(BROKEN_SHOP, command[-1])
            return subprocess.CompletedProcess(command, 0, "", "")
        return subprocess.CompletedProcess(command, 0, COMMIT + "\n", "")

    monkeypatch.setattr(run_scan, "_run", fake)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(run_scan.shutil, "which", lambda name: GIT if name == "git" else None)
    return seen


def test_the_clone_is_named_until_run_scan_says_it_is_done_and_removed_once_the_scan_is_over(git, monkeypatch,
                                                                                               tmp_path):
    """The real scan_target, on a clone a fake git made. With no key in any test, labelling fails, so the Reader stops
    with the AI service named, before a single question; and the clone is gone either way."""
    pending, details = [], {}
    jobs = checks.Jobs(background=pending.append)
    real_scan, cloning = agent.scan_repo, run_scan._run

    def scan_repo(folder):
        details["scanning"] = job.view()["detail"]
        details["folder"] = Path(folder)
        return real_scan(folder)

    def git_running(command, **options):
        if "clone" in command:
            details["cloning"] = job.view()["detail"]
        return cloning(command, **options)

    monkeypatch.setattr(agent, "scan_repo", scan_repo)
    monkeypatch.setattr(run_scan, "_run", git_running)
    try:
        job = jobs.start(URL)
        details["before"] = job.view()["detail"]
        pending.pop()()
    finally:
        jobs.close()

    assert details["before"] == w.QUEUED and git
    assert details["cloning"] == w.CLONING                            # while git runs
    assert details["scanning"] == w.STEP_DETAILS[w.READER]           # "cloned ... at commit", from run_scan's own log
    assert details["folder"].parent.parent == tmp_path
    assert list(tmp_path.iterdir()) == []                             # removed once the scan was over
    error = job.view()["error"]
    assert (error["kind"], error["stage"], error["retry"]) == (w.AI_UNAVAILABLE, w.READER, w.RESCAN)
    assert "the Reader was reading your code" in error["message"]
    assert job.view()["questions"] is None


# ---------------------------------------------------------------------------
# The Judge's step: how many points are decided, from the Judge's own lines
# ---------------------------------------------------------------------------

def test_the_judges_progress_counts_its_points_as_it_decides_them(jobs, agent_1_and_3, run, offline):
    job_holder, seen = [], []

    def reply(payload):
        seen.append(job_holder[0].view()["progress"]["done"])
        return applies_to_all(payload)

    offline(default=reply)
    job = jobs.start(URL)
    job_holder.append(job)
    jobs.answer(job, given(run))

    assert seen == list(range(len(run["legal_points"])))           # one gate call per point, counted as each returns
    assert job.view()["status"] == "done" and job.view()["progress"] is None


# ---------------------------------------------------------------------------
# Each failure, and what it tells the founder
# ---------------------------------------------------------------------------

def refused(url: str) -> Exception:
    try:
        run_scan.check_url(url)
    except run_scan.UnsafeUrl as error:
        return error
    raise AssertionError(f"{url} was accepted")


@pytest.mark.parametrize("raised, kind, retry, said", [
    (run_scan.CloneFailed("couldn't clone https://github.com/o/r: fatal: could not read Username for "
                          "'https://github.com': terminal prompts disabled. " + run_scan.PRIVATE_HINT),
     w.NOT_FOUND, None, "It may be private, or the link may be mistyped"),
    (run_scan.CloneFailed("couldn't clone https://gitlab.com/o/r: fatal: repository 'https://gitlab.com/o/r/' not "
                          "found"), w.NOT_FOUND, None, "It may be private"),
    (run_scan.CloneFailed("couldn't clone https://githb.com/o/r: fatal: unable to access 'https://githb.com/o/r/': "
                          "Could not resolve host: githb.com"),
     w.CLONE_FAILED, w.RESCAN, "Couldn't clone https://githb.com/o/r: fatal: unable to access"),
    (run_scan.CloneFailed("couldn't clone https://github.com/o/r: git didn't finish within 300 s"),
     w.CLONE_FAILED, w.RESCAN, "git didn't finish within 300 s. Nothing was scanned."),
])
def test_a_clone_that_fails_says_whether_the_link_or_the_download_is_to_blame(jobs, monkeypatch, raised, kind, retry,
                                                                              said):
    def fails(url):
        raise raised
    monkeypatch.setattr(run_scan, "scan_target", fails)

    error = jobs.start(URL).view()["error"]

    assert (error["kind"], error["stage"], error["retry"], error["title"]) == (kind, w.READER, retry, w.TITLES[kind])
    assert said in error["message"]
    assert "run_scan.py" not in error["message"]


def test_a_token_in_what_git_said_is_masked_before_the_founder_reads_it(jobs, monkeypatch):
    token = "ghp_A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"   # shaped like a GitHub token, and not one

    def fails(url):
        raise run_scan.CloneFailed(f"couldn't clone https://github.com/o/r: fatal: unable to access "
                                   f"'https://x:{token}@github.com/o/r/': Could not resolve host")
    monkeypatch.setattr(run_scan, "scan_target", fails)

    error = jobs.start(URL).view()["error"]
    assert error["kind"] == w.CLONE_FAILED and token not in json.dumps(error)


def test_a_link_run_scan_refuses_is_named_by_its_first_sentence_only(jobs, monkeypatch):
    """The web checks a link before a job starts; this is the second guard, and the advice for the command line
    (clone a private repo yourself and pass its folder) is not the web's to give."""
    def fails(url):
        raise refused("https://someone@github.com/o/r")
    monkeypatch.setattr(run_scan, "scan_target", fails)

    error = jobs.start(URL).view()["error"]
    assert error["kind"] == w.BAD_LINK and error["retry"] is None
    assert "has an @, which puts a username or token in a URL, so nothing was cloned." in error["message"]
    assert "pass its folder" not in error["message"] and "someone" not in error["message"]


@pytest.mark.parametrize("tool, status, kind, retry", [
    ("interpret", "failed", w.AI_UNAVAILABLE, w.RESCAN),
    ("collect_files", "failed", w.UNREADABLE, None),
])
def test_a_scan_the_rest_cant_stand_on_stops_before_any_question(jobs, monkeypatch, run, tool, status, kind, retry):
    state = scanned(run)
    state["scan_status"]["tools"][tool] = status
    monkeypatch.setattr(run_scan, "scan_target", lambda url: state)
    monkeypatch.setattr(checks, "generate_questions", lambda state: pytest.fail("questions were asked"))

    job = jobs.start(URL)

    assert (job.view()["error"]["kind"], job.view()["error"]["retry"]) == (kind, retry)
    assert job.state == state                           # what the Reader wrote is still the record to download


def test_questions_generated_under_tracing_are_named_as_the_servers_problem(jobs, monkeypatch, run):
    monkeypatch.setattr(run_scan, "scan_target", lambda url: scanned(run))
    monkeypatch.setattr(checks, "generate_questions", lambda state: {
        **state, "questions": [], "question_status": dict.fromkeys(run["question_status"], "not_run")})

    error = jobs.start(URL).view()["error"]
    assert (error["kind"], error["message"]) == (w.SERVER_SETUP, w.TRACING_ON)


def agent_3_raising(error: Exception):
    def run_agent3(state):
        raise error
    return run_agent3


@pytest.mark.parametrize("error, kind", [
    ("EmbeddingError", w.AI_UNAVAILABLE),
    ("NoCredit", w.NO_CREDIT),
    ("SpendLimitReached", w.SPEND_LIMIT),
    ("FileNotFoundError", w.SERVER_SETUP),
    ("KeyError", w.INTERNAL),
])
def test_agent_3_failing_says_why_and_try_again_resumes_from_the_answers(jobs, monkeypatch, run, offline, error, kind):
    """The real run_report.researcher, wrapping an Agent 3 that raises what Agent 3 raises."""
    from rag import agent3
    from rag.embeddings import EmbeddingError, NoCredit, SpendLimitReached
    raised = {"EmbeddingError": EmbeddingError("https://api.openai.com/v1/embeddings unreachable: timed out"),
              "NoCredit": NoCredit("https://api.openai.com/v1/embeddings returned HTTP 429 insufficient_quota"),
              "SpendLimitReached": SpendLimitReached("https://api.openai.com/v1/embeddings returned HTTP 429 "
                                                     "project_spend_limit_exceeded"),
              "FileNotFoundError": FileNotFoundError("no index for openai-3-large in agent3/index"),
              "KeyError": KeyError("legal_points")}[error]
    monkeypatch.setattr(run_scan, "scan_target", lambda url: scanned(run))
    monkeypatch.setattr(agent3, "run_agent3", agent_3_raising(raised))
    offline()
    job = jobs.start(URL)
    jobs.answer(job, given(run))

    stopped = job.view()["error"]
    assert (stopped["kind"], stopped["stage"], stopped["retry"]) == (kind, w.RESEARCHER, w.RESUME)
    assert "the Researcher was looking up the law" in stopped["message"] or kind == w.SERVER_SETUP
    assert "answers" in job.state and "legal_points" not in job.state

    monkeypatch.setattr(agent3, "run_agent3", lambda state: with_keys(state, run, AGENT_3_KEYS))
    jobs.retry(job)
    assert job.view()["status"] == "done" and job.state["answers"] == run["answers"]


def test_a_judge_that_decided_nothing_is_the_ai_service_and_try_again_judges_from_agent_3s_state(
        jobs, agent_1_and_3, run, offline):
    offline(default=(500, {"error": {"message": "server error", "type": "server_error"}}))
    job = jobs.start(URL)
    jobs.answer(job, given(run))

    stopped = job.view()["error"]
    assert (stopped["kind"], stopped["stage"], stopped["retry"]) == (w.AI_UNAVAILABLE, w.JUDGE, w.RESUME)
    assert "the Judge was judging each point" in stopped["message"]
    assert "legal_points" in job.state and "findings" not in job.state  # the failed judgment was not kept

    offline()
    jobs.retry(job)
    assert job.view()["status"] == "done"
    assert agent_1_and_3 == [("scan", URL), ("research", False)]          # Agent 3 was not run again


def test_a_few_points_that_failed_are_named_in_the_report_not_as_an_error(jobs, agent_1_and_3, run, offline):
    first = run["legal_points"][0]["finding_ref"]
    offline(**{slug(first): (500, {"error": {"message": "down"}})})
    job = jobs.start(URL)
    jobs.answer(job, given(run))

    report = job.view()["report"]
    assert job.view()["status"] == "done" and report["not_judged"]["points"] == [first]
    assert "which is our failure" in report["not_judged"]["sentence"]        # a server error names no account


def test_an_agent_that_stops_unexpectedly_is_named_and_never_left_running(jobs, agent_1_and_3, monkeypatch, run,
                                                                           offline):
    offline()

    def broken(state):
        raise RuntimeError("something inside Agent 5")
    monkeypatch.setattr(checks, "run_advisor", broken)
    job = jobs.start(URL)
    jobs.answer(job, given(run))

    stopped = job.view()["error"]
    assert (stopped["kind"], stopped["stage"], stopped["retry"]) == (w.INTERNAL, w.ADVISOR, w.RESUME)
    assert "(RuntimeError)" in stopped["message"] and "something inside" not in stopped["message"]
    assert "findings" in job.state                                  # the Judge's work is kept for the retry


# ---------------------------------------------------------------------------
# What a job refuses
# ---------------------------------------------------------------------------

def test_answers_are_taken_once_and_answers_that_dont_fit_change_nothing(jobs, agent_1_and_3, run, offline):
    offline()
    job = jobs.start(URL)
    with pytest.raises(ValueError, match="no question 'nonsense' was asked"):
        jobs.answer(job, {"nonsense": {}})
    assert job.view()["status"] == "awaiting_answers" and "answers" not in job.state

    jobs.answer(job, given(run))
    with pytest.raises(checks.NotWaiting):
        jobs.answer(job, given(run))
    with pytest.raises(checks.NotWaiting):
        jobs.retry(job)


def test_a_check_that_stopped_before_the_answers_is_started_again_not_tried_again(jobs, monkeypatch):
    """Nothing the founder gave would be lost, and there is no state with answers to resume from."""
    def fails(url):
        raise run_scan.CloneFailed("couldn't clone https://github.com/o/r: git didn't finish within 300 s")
    monkeypatch.setattr(run_scan, "scan_target", fails)
    job = jobs.start(URL)

    assert job.view()["error"]["retry"] == w.RESCAN
    with pytest.raises(checks.NotWaiting):
        jobs.retry(job)


def test_a_folder_that_exists_is_refused_too_unless_the_developer_switch_is_on(jobs, monkeypatch):
    monkeypatch.setattr(run_scan, "scan_target", lambda target: pytest.fail(f"{target} was scanned"))
    with pytest.raises(ValueError):
        jobs.start(str(BROKEN_SHOP))


@pytest.mark.parametrize("target", ["C:/Users/founder/shop", "shop", "../broken_shop", "/etc"])
def test_only_a_repositorys_address_is_ever_scanned_from_the_web(jobs, monkeypatch, target):
    monkeypatch.setattr(run_scan, "scan_target", lambda target: pytest.fail(f"{target} was scanned"))
    with pytest.raises(ValueError):
        jobs.start(target)


# ---------------------------------------------------------------------------
# Jobs take turns through the pipeline, and a founder answering holds nobody up
# ---------------------------------------------------------------------------

def test_a_second_check_waits_its_turn_and_says_so(monkeypatch, run):
    entered, release = threading.Event(), threading.Event()
    scans = []

    def scan(url):
        scans.append(url)
        if len(scans) == 1:
            entered.set()
            assert release.wait(10)
        return scanned(run)

    monkeypatch.setattr(run_scan, "scan_target", scan)
    jobs = checks.Jobs()
    try:
        first = jobs.start(URL)
        assert entered.wait(10)
        second = jobs.start("https://github.com/founder/clean_shop")
        wait_for(lambda: second.view()["status"] == "queued")
        assert second.view()["detail"] == w.QUEUED and scans == [URL]

        release.set()
        wait_for(lambda: first.view()["status"] == "awaiting_answers")
        wait_for(lambda: second.view()["status"] == "awaiting_answers")   # the first's founder is still answering
    finally:
        release.set()
        jobs.close()


def test_closing_the_jobs_leaves_logging_as_it_found_it():
    loggers = [logging.getLogger(name) for name in checks.Progress.LOGGERS]
    before = [(named.level, list(named.handlers)) for named in loggers]

    made = checks.Jobs()
    assert all(made.progress in named.handlers and named.getEffectiveLevel() <= logging.INFO for named in loggers)
    made.close()

    assert [(named.level, list(named.handlers)) for named in loggers] == before


# ---------------------------------------------------------------------------
# What stops a server running a check at all
# ---------------------------------------------------------------------------

@pytest.fixture
def ready(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-key")
    monkeypatch.setattr(checks, "_tracing_v2_is_enabled", lambda: False)
    monkeypatch.setattr(checks.shutil, "which", lambda name: GIT)
    monkeypatch.setattr(checks, "_agent_3_problems", lambda: [])


def test_a_ready_server_names_no_problem(ready):
    assert checks.problems() == []


@pytest.mark.parametrize("breaks, problem", [
    (lambda mp: mp.delenv("OPENAI_API_KEY"), w.NO_KEY),
    (lambda mp: mp.setattr(checks, "_tracing_v2_is_enabled", lambda: True), w.TRACING_ON),
    (lambda mp: mp.setattr(checks.shutil, "which", lambda name: None), w.NO_GIT),
])
def test_each_thing_that_would_stop_a_check_is_named(ready, monkeypatch, breaks, problem):
    breaks(monkeypatch)
    assert checks.problems() == [problem]


def test_agent_3s_index_is_looked_for_where_agent_3_keeps_it(monkeypatch, tmp_path):
    from rag import store
    vectors, metadata = tmp_path / "index.faiss", tmp_path / "index_meta.jsonl"
    monkeypatch.setattr(store, "index_paths", lambda name: (vectors, metadata, tmp_path / "index.json"))
    assert checks._agent_3_problems() == [w.NO_INDEX]

    vectors.write_bytes(b"")
    metadata.write_text("", encoding="utf-8")
    assert checks._agent_3_problems() == []


def test_run_scans_refusals_are_cut_to_their_first_sentence():
    said = checks.first_sentence(refused("http://github.com/o/r"))
    assert said == "'http://github.com/o/r' isn't an https:// URL, so nothing was cloned."
    assert checks.first_sentence(ValueError("no such sentence")) == "no such sentence"


# ---------------------------------------------------------------------------
# A spent quota, said as that
# ---------------------------------------------------------------------------

SPENT = (429, {"error": {"message": "You exceeded your current quota, please check your plan and billing details.",
                         "type": "insufficient_quota", "param": None, "code": "insufficient_quota"}})
SPEND_LIMITED = (429, {"error": {"message": "Your project has reached its configured enforced spend limit.",
                                 "type": "insufficient_quota", "param": None, "code": "project_spend_limit_exceeded"}})
CANT_PAY = [pytest.param(SPENT, w.NO_CREDIT, "The OpenAI account has no credit left", id="no-credit"),
            pytest.param(SPEND_LIMITED, w.SPEND_LIMIT, "The OpenAI project has reached its spending limit",
                         id="spend-limit")]


@pytest.mark.parametrize("refusal, kind, title", CANT_PAY)
def test_an_account_that_cant_pay_while_labelling_is_named_as_that(git, monkeypatch, jobs, refusal, kind, title):
    """The real scan, on a clone a fake git made, with OpenAI answering insufficient_quota to every try."""
    import httpx
    import openai
    from tenacity import wait_none

    from scanner import interpret
    asked = []

    def client():
        def answer(request):
            asked.append(request)
            return httpx.Response(refusal[0], json=refusal[1])
        return openai.OpenAI(api_key="sk-test-not-a-key", base_url="https://openai.invalid/v1", max_retries=0,
                             http_client=httpx.Client(transport=httpx.MockTransport(answer)))

    monkeypatch.setattr(interpret, "make_client", client)
    monkeypatch.setattr(interpret, "RETRY_WAIT", wait_none())

    error = jobs.start(URL).view()["error"]

    assert (error["kind"], error["stage"], error["retry"]) == (kind, w.READER, w.RESCAN)
    assert error["title"] == title and error["message"] == checks.MESSAGES[kind].format(
        step=w.STEP_IN_A_SENTENCE[w.READER], doing=w.DOING[w.READER])
    assert len(asked) == interpret.MAX_ATTEMPTS                     # retried as any rate limit is, then named


@pytest.mark.parametrize("refusal, kind, title", CANT_PAY)
def test_an_account_that_cant_pay_for_any_point_is_named_and_a_later_try_is_told_what_it_met(
        jobs, agent_1_and_3, run, offline, refusal, kind, title):
    offline(default=refusal)
    job = jobs.start(URL)
    jobs.answer(job, given(run))

    stopped = job.view()["error"]
    assert (stopped["kind"], stopped["stage"], stopped["retry"]) == (kind, w.JUDGE, w.RESUME)
    assert "the Judge was judging each point" in stopped["message"] and stopped["title"] == title

    offline(default=(500, {"error": {"message": "server error", "type": "server_error"}}))
    jobs.retry(job)
    assert job.view()["error"]["kind"] == w.AI_UNAVAILABLE           # this try met a server error, not a spent quota


def test_the_judges_progress_counts_a_point_agent_3_found_nothing_for(jobs, monkeypatch, run, offline):
    """A point in legal_unmatched is judged, so it is one of the points the page counts."""
    from judge import search
    moved = run["legal_points"][0]["finding_ref"]
    holder, at_the_end = [], []

    def research(state):
        written = with_keys(state, run, AGENT_3_KEYS)
        written["legal_points"] = [point for point in written["legal_points"] if point["finding_ref"] != moved]
        written["legal_matches"] = [match for match in written["legal_matches"] if match["finding_ref"] != moved]
        written["legal_unmatched"] = [moved]
        return written

    judging = checks.run_judge

    def judge(state):
        judged = judging(state)
        at_the_end.append(holder[0].view()["progress"])
        return judged

    monkeypatch.setattr(run_scan, "scan_target", lambda url: scanned(run))
    monkeypatch.setattr(run_report, "researcher", research)
    monkeypatch.setattr(checks, "run_judge", judge)
    monkeypatch.setattr(search, "research", lambda finding, point, state, client: ([], []))
    offline()
    job = jobs.start(URL)
    holder.append(job)
    jobs.answer(job, given(run))

    total = len(run["legal_points"])
    assert [(progress["done"], progress["total"]) for progress in at_the_end] == [(total, total)]
    assert job.view()["status"] == "done"
    assert any(moved in action["finding_refs"] for action in job.state["action_plan"])


@pytest.mark.parametrize("refusal, kind, title", CANT_PAY)
def test_running_out_partway_through_judging_is_named_on_the_page(jobs, agent_1_and_3, run, offline, refusal, kind,
                                                                   title):
    """The first point is judged; then the account can't pay, and the rest never are. The report stands, since every
    point that was judged does, and the page says why the others weren't rather than leaving it to the log."""
    first = run["legal_points"][0]["finding_ref"]
    offline(default=refusal, **{slug(first): applies_to_all})
    job = jobs.start(URL)
    jobs.answer(job, given(run))

    report = job.view()["report"]
    unjudged = [point["finding_ref"] for point in run["legal_points"][1:]]
    assert job.view()["status"] == "done" and report["not_judged"]["points"] == unjudged
    assert report["not_judged"]["sentence"] == w.NOT_JUDGED_SPENT[kind].format(count=f"{len(unjudged)} points",
                                                                               them="them")
    assert report["verdict"] != advice.NO_MAJOR_ISSUES         # the rule on the basis point still decides it


# ---------------------------------------------------------------------------
# Try again on a report with a point not judged
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("cause", [pytest.param((500, {"error": {"message": "down"}}), id="server-error"),
                                   pytest.param(SPENT, id="no-credit")])
def test_try_again_on_a_report_with_a_point_not_judged_gives_a_complete_report(jobs, agent_1_and_3, run, offline,
                                                                                monkeypatch, cause):
    """Nothing is patched into the report: from the state as it was before the Judge ran, Agents 4 and 5 run again,
    every point is asked about afresh, and the founder answers nothing again."""
    import copy
    first = run["legal_points"][0]["finding_ref"]
    offline(**{slug(first): cause})
    job = jobs.start(URL)
    jobs.answer(job, given(run))
    assert job.view()["report"]["not_judged"]["points"] == [first]
    before_the_judge = {key: value for key, value in job.state.items() if key not in JUDGE_KEYS + ADVISOR_KEYS}

    handed, judging = [], checks.run_judge
    monkeypatch.setattr(checks, "run_judge", lambda state: handed.append(copy.deepcopy(state)) or judging(state))
    working = offline()                                                  # the service works again
    jobs.retry(job)

    report = job.view()["report"]
    assert job.view()["status"] == "done" and report["not_judged"] is None
    assert not [status for status in job.state["judge_status"]["points"].values() if status in ("failed", "not_run")]
    assert handed == [before_the_judge]                                  # judged afresh, from before the Judge ran
    assert len(working.requests) == len(run["legal_points"])             # every point asked again, none patched in
    assert job.state["answers"] == before_the_judge["answers"]           # never asked again
    assert agent_1_and_3 == [("scan", URL), ("research", False)]         # Agents 1 to 3 never ran again


def test_try_again_is_only_for_a_report_with_a_point_not_judged(jobs, agent_1_and_3, run, offline):
    offline()
    job = jobs.start(URL)
    jobs.answer(job, given(run))
    assert job.view()["report"]["not_judged"] is None

    with pytest.raises(checks.NotWaiting):
        jobs.retry(job)
    assert job.view()["status"] == "done" and job.view()["report"]["not_judged"] is None
