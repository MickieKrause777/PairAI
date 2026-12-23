"""The interactive input line: background output leaves typing intact, with
history and completion. Without a terminal, lines are read with input()."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

import pairai

UP = "\x1b[A"
CTRL_C = "\x03"
CTRL_D = "\x04"
PROMPT_SESSION = pairai.prompt_session  # before a test replaces it


class RecordingOutput(DummyOutput):
    """What reaches the terminal from outside the input line."""

    def __init__(self):
        self.written = ""

    def write_raw(self, data):
        self.written += data


def make_nav(root):
    return pairai.Navigator(root, "sonnet", 15, True, "en", 8)


def wait_for(condition, timeout=5):
    deadline = time.time() + timeout
    while not condition():
        assert time.time() < deadline, "timed out"
        time.sleep(0.01)


def run_interactive(nav, monkeypatch, driver, output=None):
    """Run the input loop on a fake terminal while `driver(keys, session,
    lines)` types into it from another thread. Returns the submitted lines."""
    lines, sessions = [], []

    def capture(nav):
        sessions.append(PROMPT_SESSION(nav))
        return sessions[0]

    monkeypatch.setattr(pairai, "interactive", lambda: True)
    monkeypatch.setattr(pairai, "prompt_session", capture)
    monkeypatch.setattr(nav, "handle_input", lines.append)

    with create_pipe_input() as keys:

        def drive():
            try:
                wait_for(lambda: sessions and sessions[0].app.is_running)
                driver(keys, sessions[0], lines)
            finally:
                keys.send_text("\x15" + CTRL_D)  # clear the line, then leave

        session = create_app_session(input=keys, output=output or DummyOutput())
        with session, ThreadPoolExecutor() as pool:
            driven = pool.submit(drive)
            pairai.run_session(nav)
            driven.result()  # raises what failed in the driver

    return lines


def test_background_output_leaves_the_typed_line_intact(git_repo, monkeypatch):
    nav = make_nav(git_repo)
    output = RecordingOutput()

    def driver(keys, session, lines):
        keys.send_text("? how do")
        wait_for(lambda: session.default_buffer.text == "? how do")
        nav._notice("a review is waiting")
        wait_for(lambda: "a review is waiting" in output.written)
        keys.send_text(" sets work\r")
        wait_for(lambda: lines)  # the line was taken

    lines = run_interactive(nav, monkeypatch, driver, output)

    assert lines == ["? how do sets work"]
    assert pairai.C["grey"] in output.written  # colours pass through
    assert pairai.C["input"] not in output.written


def test_arrow_up_recalls_a_line_from_an_earlier_session(git_repo, monkeypatch):
    def first(keys, session, lines):
        keys.send_text("? what is a deque\r")
        wait_for(lambda: lines)  # the line was taken

    def second(keys, session, lines):
        wait_for(lambda: session.history.get_strings())
        time.sleep(0.1)  # the buffer picks the loaded history up
        keys.send_text(UP)
        wait_for(lambda: session.default_buffer.text)
        keys.send_text("\r")
        wait_for(lambda: lines)  # the line was taken

    run_interactive(make_nav(git_repo), monkeypatch, first)
    lines = run_interactive(make_nav(git_repo), monkeypatch, second)

    assert lines == ["? what is a deque"]
    history = git_repo / ".review" / "input_history"
    assert "? what is a deque" in history.read_text(encoding="utf-8")


def test_tab_completes_a_ticket_path(local_repo, monkeypatch):
    def driver(keys, session, lines):
        keys.send_text("t 01\t")
        wait_for(lambda: session.default_buffer.text.endswith(".md"))
        keys.send_text("\r")
        wait_for(lambda: lines)  # the line was taken

    lines = run_interactive(make_nav(local_repo), monkeypatch, driver)

    assert lines == ["t .scratch/shop/issues/01-cart.md"]


@pytest.mark.parametrize("key", [CTRL_C, CTRL_D])
def test_ctrl_c_and_ctrl_d_end_the_session(git_repo, monkeypatch, key):
    output = RecordingOutput()
    monkeypatch.setattr(pairai, "interactive", lambda: True)
    with create_pipe_input() as keys:
        keys.send_text(key)
        with create_app_session(input=keys, output=output):
            pairai.run_session(make_nav(git_repo))

    assert "Session ended." in output.written


def test_without_a_terminal_lines_are_read_with_input(git_repo, monkeypatch):
    nav = make_nav(git_repo)
    typed = iter(["  ? hi  ", ""])
    lines = []

    def fake_input():
        try:
            return next(typed)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr(pairai, "interactive", lambda: False)
    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(nav, "handle_input", lines.append)

    pairai.run_session(nav)

    assert lines == ["? hi", ""]
    assert not (git_repo / ".review" / "input_history").exists()


@pytest.fixture
def local_repo(git_repo):
    tracker = git_repo / pairai.TRACKER_FILE
    tracker.parent.mkdir(parents=True)
    tracker.write_text("# Issue tracker: Local Markdown\n", encoding="utf-8")
    issues = git_repo / ".scratch" / "shop" / "issues"
    issues.mkdir(parents=True)
    (issues / "01-cart.md").write_text("# 01: Cart\n", encoding="utf-8")
    (issues / "02-pay.md").write_text("# 02: Pay\n", encoding="utf-8")
    (issues.parent / "spec.md").write_text("# Spec\n", encoding="utf-8")
    return git_repo


def completions(nav, line):
    """The whole lines Tab offers for `line`."""
    completer = pairai.CommandCompleter(nav)
    event = CompleteEvent(completion_requested=True)
    return [
        line[: len(line) + c.start_position] + c.text
        for c in completer.get_completions(Document(line), event)
    ]


def test_an_empty_line_offers_the_commands(git_repo):
    assert completions(make_nav(git_repo), "") == ["?", "?!", "#", "t", "m"]


def test_a_command_prefix_offers_the_commands_that_start_with_it(git_repo):
    assert completions(make_nav(git_repo), "?") == ["?", "?!"]


def test_free_text_gets_no_completion(git_repo):
    assert completions(make_nav(git_repo), "why does") == []


def test_hash_offers_the_open_findings(git_repo):
    nav = make_nav(git_repo)
    nav.open_checks.add("a", "[minor] foo.py:1 - a?", False)
    closed = nav.open_checks.add("b", "[minor] foo.py:2 - b?", False)
    nav.open_checks.add("c", "[minor] foo.py:2 - c?", False)
    nav.open_checks.set_aside(closed.uid)

    assert completions(nav, "#") == ["#", "#1", "#3"]
    assert completions(nav, "#3") == ["#3"]


def test_t_offers_the_markdown_files_under_scratch(local_repo):
    nav = make_nav(local_repo)

    assert completions(nav, "t ") == [
        "t .scratch/shop/issues/01-cart.md",
        "t .scratch/shop/issues/02-pay.md",
        "t .scratch/shop/spec.md",
    ]
    assert completions(nav, "t pay") == ["t .scratch/shop/issues/02-pay.md"]
    assert completions(nav, "t shop\\issues\\01") == [
        "t .scratch/shop/issues/01-cart.md"
    ]


def test_t_offers_no_paths_without_a_local_tracker(local_repo):
    (local_repo / pairai.TRACKER_FILE).write_text(
        "# Issue tracker: GitHub\n", encoding="utf-8"
    )

    assert completions(make_nav(local_repo), "t ") == []
