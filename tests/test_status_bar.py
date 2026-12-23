"""The status bar: one line computed from the Navigator's state, with the reply
target taken from the same routing handle_input uses."""

import pytest
from prompt_toolkit.data_structures import Size
from prompt_toolkit.output import DummyOutput

import pairai
from tests.test_input_line import run_interactive, wait_for
from tests.test_reply import make_llm_runner

FINDING_A = "[important] foo.py:2 - why the conditional?"
FINDING_B = "[minor] foo.py:2 - what does it return?"
IDLE = 3600  # the real timer must not fire while a test runs


@pytest.fixture
def tickets(git_repo):
    """A local tracker with one Ticket."""
    tracker = git_repo / pairai.TRACKER_FILE
    tracker.parent.mkdir(parents=True)
    tracker.write_text("# Issue tracker: Local Markdown\n", encoding="utf-8")
    issues = git_repo / ".scratch" / "shop" / "issues"
    issues.mkdir(parents=True)
    (issues / "01-cart.md").write_text("# 01: Cart\n", encoding="utf-8")
    (issues / "notes.md").write_text(
        "# A title that is far too long to fit into a status bar line\n",
        encoding="utf-8",
    )
    (issues / "untitled.md").write_text("no heading\n", encoding="utf-8")
    return git_repo


@pytest.fixture
def start(git_repo):
    """Start a Navigator; its timers are cancelled after."""
    started = []

    def _start(answers=(), lang="en", **kwargs):
        llm = make_llm_runner(list(answers))
        nav = pairai.Navigator(
            git_repo, "sonnet", 15, True, lang, IDLE, llm_runner=llm, **kwargs
        )
        started.append(nav)
        return nav

    yield _start
    for nav in started:
        if nav.timer:
            nav.timer.cancel()


def change_code(git_repo):
    (git_repo / "foo.py").write_text(
        "def foo():\n    x = 2\n    y = x\n    return y\n", encoding="utf-8"
    )
    return git_repo / "foo.py"


def test_a_fresh_session_shows_only_the_calls_left(start):
    assert pairai.status_line(start()) == "15 calls left"


def test_the_ticket_leads_the_line(tickets, start):
    nav = start()

    nav.handle_input("t .scratch/shop/issues/01-cart.md")

    assert pairai.status_line(nav) == "01: Cart · 15 calls left"


def test_a_title_without_a_number_is_named_with_its_file_and_truncated(tickets, start):
    nav = start()

    nav.handle_input("t .scratch/shop/issues/notes.md")

    ticket = pairai.status_line(nav).split(" · ")[0]
    assert ticket == "notes.md A title that is far …"
    assert len(ticket) == pairai.STATUS_TICKET_WIDTH


def test_a_ticket_without_a_title_is_named_by_its_file(tickets, start):
    nav = start()

    nav.handle_input("t .scratch/shop/issues/untitled.md")

    assert pairai.status_line(nav) == "untitled.md · 15 calls left"


def test_a_github_ticket_shows_number_and_title(git_repo, start):
    tracker = git_repo / pairai.TRACKER_FILE
    tracker.parent.mkdir(parents=True)
    tracker.write_text("# Issue tracker: GitHub\n", encoding="utf-8")

    def gh(cmd, cwd=None, timeout=60):
        return 0, '{"title": "Fast lookup", "body": "", "comments": []}', ""

    nav = start(gh_runner=gh)

    nav.handle_input("t 42")

    assert pairai.status_line(nav) == "#42 Fast lookup · 15 calls left"


def test_findings_and_the_reply_target_follow_the_conversation(git_repo, start):
    nav = start([f"{FINDING_A}\n{FINDING_B}", "A set.", "Look at foo.py:2."])
    change_code(git_repo)

    nav.handle_input("")
    assert pairai.status_line(nav) == "open: #1 #2 · ↳ #2 · 15 calls left"

    nav.handle_input("? list or set?")
    assert pairai.status_line(nav) == "open: #1 #2 · ↳ consult · 15 calls left"

    nav.handle_input("#1 -")
    nav.handle_input("?")
    assert pairai.status_line(nav) == ("Tip 1/3 · open: #2 · ↳ consult · 15 calls left")


def test_plain_text_goes_where_the_bar_says(git_repo, start):
    nav = start([FINDING_A, "Right.\nresolved: yes"])
    change_code(git_repo)
    nav.handle_input("")
    assert "↳ #1" in pairai.status_line(nav)

    nav.handle_input("the else branch is dead")

    # It answered #1, which is closed now, so plain text goes to the Consult.
    assert pairai.status_line(nav) == "↳ consult · 15 calls left"


def test_fast_is_shown_while_it_is_active(start):
    nav = start()

    nav.handle_input("m")
    assert pairai.status_line(nav) == "fast · 15 calls left"

    nav.handle_input("m")
    assert pairai.status_line(nav) == "15 calls left"


def test_a_review_waiting_for_the_consult_is_marked(git_repo, start):
    nav = start(["A set."])
    nav.handle_input("? list or set?")

    nav.schedule(change_code(git_repo))

    assert pairai.status_line(nav) == ("↳ consult · 15 calls left · review waits")


def test_no_review_waits_without_an_active_consult_or_in_fast(git_repo, start):
    nav = start(["A set."])
    nav.schedule(change_code(git_repo))
    assert "review waits" not in pairai.status_line(nav)

    nav.handle_input("? list or set?")
    nav.handle_input("m")

    assert "review waits" not in pairai.status_line(nav)


def test_the_line_is_localized(git_repo, start):
    nav = start([FINDING_A], lang="de")
    change_code(git_repo)

    nav.handle_input("")

    assert pairai.status_line(nav) == "offen: #1 · ↳ #1 · 15 Calls uebrig"


@pytest.mark.parametrize(
    "width, line",
    [
        (35, "01: Cart · fast · 15 calls left"),
        (30, "01: Cart · fast"),
        (15, "01: Cart · fast"),
        (14, "01: Cart"),
        (6, "01: C…"),
    ],
)
def test_segments_drop_from_the_right_instead_of_wrapping(tickets, start, width, line):
    nav = start(mode="fast")
    nav.handle_input("t .scratch/shop/issues/01-cart.md")

    assert pairai.status_line(nav, width) == line


class ScreenOutput(DummyOutput):
    """A terminal tall and wide enough for the bar, recording what is drawn."""

    def __init__(self, columns=80):
        self.columns = columns
        self.drawn = ""

    def get_size(self):
        return Size(rows=40, columns=self.columns)

    def get_rows_below_cursor_position(self):
        return 40

    def write(self, data):
        self.drawn += data

    write_raw = write


def test_the_bar_refreshes_after_background_output(git_repo, start, monkeypatch):
    nav = start([FINDING_A])
    output = ScreenOutput()
    change_code(git_repo)

    def driver(keys, session, lines):
        wait_for(lambda: "15 calls left" in output.drawn)
        nav.review(manual=True)  # what another thread would do
        wait_for(lambda: "open: #1" in output.drawn)

    run_interactive(nav, monkeypatch, driver, output)


def test_the_bar_refreshes_when_a_review_starts_waiting(git_repo, start, monkeypatch):
    nav = start(["A set."])
    nav.handle_input("? list or set?")
    output = ScreenOutput()

    def driver(keys, session, lines):
        wait_for(lambda: "15 calls left" in output.drawn)
        nav.schedule(change_code(git_repo))  # the watcher saw a save
        wait_for(lambda: "review waits" in output.drawn)

    run_interactive(nav, monkeypatch, driver, output)


def test_a_nudge_shows_the_spent_call_while_it_is_still_running(git_repo, start):
    seen = []
    nav = start()

    def slow_model(cmd, cwd=None, timeout=60, input=None):
        seen.append(drawn[-1])
        return 0, "SKIP", ""

    drawn = []
    nav.llm_runner = slow_model
    nav.on_change = lambda: drawn.append(pairai.status_line(nav))
    nav.schedule(change_code(git_repo))

    nav.review()  # what the idle timer does

    assert seen == ["14 calls left"]
