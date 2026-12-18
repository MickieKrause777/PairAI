"""Passive Nudges wait while the Driver is in the middle of a Consult."""

import pytest

import pairai
from tests.test_reply import make_llm_runner

FINDING = "[important] foo.py:2 - why the conditional?"
NOTICE = "(review waits until the Consult is quiet - Enter reviews now)"
WINDOW = pairai.CONSULT_ACTIVE_MINUTES * 60
IDLE = 3600  # the real timer must not fire while a test runs


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def start(git_repo, clock):
    """Start a Navigator on a changed repo; its timers are cancelled after."""
    started = []

    def _start(answers, lang="en"):
        llm = make_llm_runner(answers)
        nav = pairai.Navigator(
            git_repo,
            "sonnet",
            15,
            True,
            lang,
            IDLE,
            llm_runner=llm,
            clock=clock,
        )
        started.append(nav)
        return nav, llm

    yield _start
    for nav in started:
        if nav.timer:
            nav.timer.cancel()


def _type_code(git_repo, nav, value=2):
    path = git_repo / "foo.py"
    path.write_text(
        f"def foo():\n    x = {value}\n    y = x\n    return y\n", encoding="utf-8"
    )
    nav.schedule(path)


def test_an_idle_review_inside_the_window_is_held(git_repo, start, clock):
    nav, llm = start(["Use a set."])
    nav.handle_input("? list or set?")
    _type_code(git_repo, nav)
    clock.now += WINDOW - 1

    nav.review()  # what the idle timer does

    assert len(llm.calls) == 1
    assert nav.budget.left() == 15
    assert nav.pending == {git_repo / "foo.py"}


def test_only_the_first_held_review_in_a_window_prints_the_notice(
    git_repo, start, clock, capsys
):
    nav, _ = start(["Use a set.", "A hash."])
    nav.handle_input("? list or set?")
    _type_code(git_repo, nav)
    capsys.readouterr()

    nav.review()
    assert capsys.readouterr().out.count(NOTICE) == 1

    nav.handle_input("? and why?")  # the same window goes on
    capsys.readouterr()
    nav.review()
    assert NOTICE not in capsys.readouterr().out


def test_a_new_window_prints_the_notice_again(git_repo, start, clock, capsys):
    nav, _ = start(["Use a set.", "A hash."])
    nav.handle_input("? list or set?")
    _type_code(git_repo, nav)
    nav.review()
    clock.now += WINDOW
    nav.handle_input("? and why?")
    capsys.readouterr()

    nav.review()

    assert NOTICE in capsys.readouterr().out


def test_the_first_idle_review_after_the_window_reviews_the_held_files(
    git_repo, start, clock, capsys
):
    nav, llm = start(["Use a set.", FINDING])
    nav.handle_input("? list or set?")
    _type_code(git_repo, nav)
    nav.review()
    clock.now += WINDOW

    nav.review()

    assert "#1 foo.py:2" in capsys.readouterr().out
    assert len(llm.calls) == 2
    assert nav.budget.left() == 14
    assert nav.pending == set()


def test_a_held_review_is_rescheduled_for_when_the_window_closes(
    git_repo, start, clock
):
    """The Driver may not touch a file again, so the pause alone must do."""
    nav, _ = start(["Use a set."])
    nav.handle_input("? list or set?")
    _type_code(git_repo, nav)
    clock.now += 60
    nav.idle_seconds = 8

    nav.review()

    assert nav.timer.is_alive()
    assert nav.timer.interval == WINDOW - 60


@pytest.mark.parametrize(
    "turn", ["?", "? list or set?", "?! list or set?", "#1 it is constant", "constant"]
)
def test_every_kind_of_consult_turn_opens_the_window(git_repo, start, clock, turn):
    nav, llm = start([FINDING, "Right.\nresolved: no"])
    _type_code(git_repo, nav)
    nav.review()
    clock.now += WINDOW
    nav.handle_input(turn)
    _type_code(git_repo, nav, value=3)

    nav.review()

    assert len(llm.calls) == 2


def test_a_question_to_the_consult_in_plain_text_keeps_the_window_open(
    git_repo, start, clock
):
    nav, llm = start(["Use a set.", "A hash."])
    nav.handle_input("? list or set?")
    clock.now += WINDOW - 1
    nav.handle_input("why a set?")
    clock.now += WINDOW - 1
    _type_code(git_repo, nav)

    nav.review()

    assert len(llm.calls) == 2


def test_a_reply_to_a_finding_keeps_the_window_open(git_repo, start, clock):
    nav, llm = start(["Use a set.", FINDING, "Not yet.\nresolved: no"])
    nav.handle_input("? list or set?")
    _type_code(git_repo, nav)
    nav.ask()
    clock.now += WINDOW - 1
    nav.handle_input("#1 it is constant")
    clock.now += WINDOW - 1
    _type_code(git_repo, nav, value=3)

    nav.review()

    assert len(llm.calls) == 3


def test_the_no_more_tips_answer_counts_as_a_consult_turn(git_repo, start, clock):
    nav, llm = start(["One.", "Two.", "Three."])
    for _ in range(3):
        nav.handle_input("?")
    clock.now += WINDOW
    nav.handle_input("?")  # refused without a call, but the Driver asked
    _type_code(git_repo, nav)

    nav.review()

    assert len(llm.calls) == 3


@pytest.mark.parametrize("line", ["#", "#1", "#1 -", "#7 hm"])
def test_looking_at_findings_opens_no_window(git_repo, start, line):
    nav, llm = start([FINDING, "[minor] foo.py:2 - why 3?"])
    _type_code(git_repo, nav)
    nav.review()
    nav.handle_input(line)
    _type_code(git_repo, nav, value=3)

    nav.review()

    assert len(llm.calls) == 2


@pytest.mark.parametrize("line, mark_ai", [("", False), ("a", True)])
def test_asking_reviews_inside_the_window(git_repo, start, line, mark_ai):
    nav, llm = start(["Use a set.", FINDING])
    nav.handle_input("? list or set?")
    _type_code(git_repo, nav)
    nav.review()

    nav.handle_input(line)

    assert len(llm.calls) == 2
    assert nav.open_checks.items[0].flagged is mark_ai


def test_question_bang_alone_closes_the_window(git_repo, start):
    nav, llm = start(["Use a set.", FINDING])
    nav.handle_input("? list or set?")
    _type_code(git_repo, nav)
    nav.review()
    nav.idle_seconds = 8

    nav.handle_input("?!")

    assert nav.timer.interval == 8  # the held files wait for one pause only
    nav.review()
    assert len(llm.calls) == 2


def test_the_notice_is_localized(git_repo, start, capsys):
    nav, _ = start(["Nimm ein Set."], lang="de")
    nav.handle_input("? Liste oder Set?")
    _type_code(git_repo, nav)
    capsys.readouterr()

    nav.review()

    shown = capsys.readouterr().out
    assert "(Review wartet, bis der Consult ruht - Enter prueft jetzt)" in shown


def test_a_nudge_already_running_is_held_back_by_a_consult_turn(
    git_repo, clock, capsys
):
    """Its Findings would spoil the Tip and take the next plain reply."""
    calls = []

    def llm(cmd, cwd=None, timeout=60, input=None):
        calls.append(input)
        if len(calls) == 1:  # the Nudge: the Driver asks while it runs
            nav.handle_input("? list or set?")
            return 0, FINDING, ""
        return 0, "Use a set." if len(calls) == 2 else FINDING, ""

    nav = pairai.Navigator(
        git_repo, "sonnet", 15, True, "en", IDLE, llm_runner=llm, clock=clock
    )
    _type_code(git_repo, nav)

    nav.review()

    shown = capsys.readouterr().out
    assert "foo.py:2" not in shown
    assert NOTICE in shown
    assert nav.open_checks.items == []
    assert nav.pending == {git_repo / "foo.py"}

    clock.now += WINDOW
    nav.review()
    nav.timer.cancel()

    assert "#1 foo.py:2" in capsys.readouterr().out


def test_the_window_opens_before_the_ticket_is_fetched(git_repo, clock):
    """'gh' can take long enough for the idle timer to fire meanwhile."""
    tracker = git_repo / "docs" / "agents" / "issue-tracker.md"
    tracker.parent.mkdir(parents=True)
    tracker.write_text("# Issue tracker: GitHub\n", encoding="utf-8")
    llm = make_llm_runner(["Use a set."])
    fetching = []

    def gh(cmd, cwd=None, timeout=60, input=None):
        if fetching:
            nav.review()  # the idle timer, mid-fetch
        return 0, '{"title": "T", "body": "", "comments": []}', ""

    nav = pairai.Navigator(
        git_repo,
        "sonnet",
        15,
        True,
        "en",
        IDLE,
        llm_runner=llm,
        gh_runner=gh,
        clock=clock,
    )
    nav.handle_input("t 42")
    _type_code(git_repo, nav)
    fetching.append(True)

    nav.handle_input("? list or set?")
    nav.timer.cancel()

    assert len(llm.calls) == 1
