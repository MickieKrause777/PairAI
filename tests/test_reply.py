import json
import uuid

import pytest

import pairai


def make_llm_runner(responses):
    """Fake llm_runner: returns each response in `responses` in order,
    (exit code 0, that text, ''). Raises if called more times than provided.
    Records each command in `.calls` and each stdin prompt in `.inputs`."""
    calls = []
    inputs = []

    def runner(cmd, cwd=None, timeout=60, input=None):
        calls.append(cmd)
        inputs.append(input)
        text = responses[len(calls) - 1]
        return 0, text, ""

    runner.calls = calls
    runner.inputs = inputs
    return runner


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def _navigator(git_repo, llm):
    return pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm)


def _raise_finding(git_repo, nav, flagged=True):
    (git_repo / "foo.py").write_text(
        "def foo():\n    return 1 if True else 2\n", encoding="utf-8"
    )
    nav.review(manual=True, flagged=flagged)
    return nav.open_checks.active()


def test_a_reply_to_a_finding_starts_the_consult_and_a_correct_one_resolves_it(
    git_repo, capsys
):
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            (
                "Right: the else branch can never run, so the conditional hides "
                "nothing.\nresolved: yes"
            ),
        ]
    )
    nav = _navigator(git_repo, llm)
    _raise_finding(git_repo, nav)
    capsys.readouterr()
    budget_before = nav.budget.left()

    nav.handle_input("True is constant, so the else branch is dead code")

    reply = llm.calls[1]
    assert uuid.UUID(_arg(reply, "--session-id"))
    assert _arg(reply, "--tools") == "Read,Grep,Glob"
    assert (
        _arg(reply, "--append-system-prompt") == pairai.SYSTEM_PROMPTS["en"]["consult"]
    )
    assert "why the conditional?" in llm.inputs[1]
    assert "True is constant, so the else branch is dead code" in llm.inputs[1]
    shown = capsys.readouterr().out
    assert "the else branch can never run" in shown
    assert "resolved:" not in shown
    assert nav.open_checks.active() is None
    assert nav.budget.left() == budget_before
    saved = json.loads((git_repo / ".review" / "open_checks.json").read_text())
    assert saved[0]["resolved"] is True


def test_a_finding_stays_open_and_every_answer_is_shown_until_a_reply_resolves_it(
    git_repo, capsys
):
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            "Not quite: when does True ever change?\nresolved: no",
            "Look at foo.py:2 again: which branch can run at all?",
            (
                "Right: the else branch is dead, so the conditional says "
                "nothing.\n**resolved: yes**"
            ),
        ]
    )
    nav = _navigator(git_repo, llm)
    finding = _raise_finding(git_repo, nav)

    nav.handle_input("it picks the default branch")
    nav.handle_input("please explain it in more detail")
    assert nav.open_checks.active().uid == finding.uid
    nav.handle_input("True never changes, so the else branch is dead code")

    session_id = _arg(llm.calls[1], "--session-id")
    assert _arg(llm.calls[2], "--resume") == session_id
    assert _arg(llm.calls[3], "--resume") == session_id
    shown = capsys.readouterr().out
    assert "when does True ever change?" in shown
    assert "which branch can run at all?" in shown
    assert "the else branch is dead" in shown
    assert "resolved" not in shown.replace("(understanding check resolved)", "")
    assert nav.open_checks.active() is None


def test_hidden_lines_close_a_reply_in_either_order_and_are_never_shown(
    git_repo, capsys
):
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            (
                "Right: the else branch can never run.\n\n"
                "**resolved:** yes\n`topic: dead-code`"
            ),
        ]
    )
    nav = _navigator(git_repo, llm)
    _raise_finding(git_repo, nav)
    capsys.readouterr()

    nav.handle_input("the else branch is dead code")

    shown = capsys.readouterr().out
    assert "the else branch can never run" in shown
    assert "resolved:" not in shown and "topic" not in shown
    assert nav.open_checks.active() is None
    history = json.loads((git_repo / ".review" / "history.json").read_text())
    assert history["topic:dead-code"]["count"] == 1


def test_findings_raised_since_the_last_consult_turn_are_sent_once(git_repo):
    llm = make_llm_runner(
        [
            "What does the caller pass in?\ntopic: input-shape",
            (
                "[important] foo.py:2 - why the conditional?\n"
                "[minor] foo.py:1 - is foo ever called with an argument?"
            ),
            "Then a set fits.\ntopic: set-membership",
            "It is O(1) on average.\ntopic: set-membership",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input("? should foo take a list or a set?")
    _raise_finding(git_repo, nav, flagged=False)

    nav.handle_input("? mostly membership checks, so a set?")
    nav.handle_input("? and what does a lookup cost?")

    assert "why the conditional?" not in llm.inputs[0]
    assert "why the conditional?" in llm.inputs[2]
    assert "is foo ever called with an argument?" in llm.inputs[2]
    assert "why the conditional?" not in llm.inputs[3]
    assert "is foo ever called with an argument?" not in llm.inputs[3]


def test_a_reply_names_its_finding_once_and_sends_the_others_alongside(git_repo):
    llm = make_llm_runner(
        [
            (
                "[important] foo.py:2 - why the conditional?\n"
                "[minor] foo.py:1 - is foo ever called with an argument?"
            ),
            "Right, nobody passes one.\nresolved: yes",
        ]
    )
    nav = _navigator(git_repo, llm)
    _raise_finding(git_repo, nav, flagged=False)

    nav.handle_input("no, every caller uses foo()")

    prompt = llm.inputs[1]
    assert prompt.count("is foo ever called with an argument?") == 1
    assert prompt.index("why the conditional?") < prompt.index(
        "The Driver replies to this Finding:"
    )


def test_resolving_an_ordinary_finding_is_not_called_an_understanding_check(
    git_repo, capsys
):
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            "Right, True never changes.\nresolved: yes",
        ]
    )
    nav = _navigator(git_repo, llm)
    _raise_finding(git_repo, nav, flagged=False)

    nav.handle_input("True never changes, so the else branch is dead code")

    shown = capsys.readouterr().out
    assert "(Finding resolved)" in shown
    assert "understanding check" not in shown


@pytest.mark.parametrize(
    "closing, topic",
    [
        ("resolved: yes\ntopic: exit codes", "exit-codes"),
        ("resolved: yes\ntopic: exit_codes", "exit-codes"),
        ("_resolved: yes_\n_topic: exit-codes_", "exit-codes"),
        ("resolved: yes (got it)\ntopic: exit-codes", "exit-codes"),
        ("---\nresolved: yes\n\ntopic: exit-codes", "exit-codes"),
        ("```\nresolved: yes\ntopic: exit-codes\n```", "exit-codes"),
    ],
)
def test_hidden_lines_the_model_decorated_still_count_and_stay_hidden(
    git_repo, capsys, closing, topic
):
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            f"Right, True never changes.\n\n{closing}",
        ]
    )
    nav = _navigator(git_repo, llm)
    _raise_finding(git_repo, nav)
    capsys.readouterr()

    nav.handle_input("True never changes, so the else branch is dead code")

    shown = capsys.readouterr().out
    assert "Right, True never changes." in shown
    for hidden in ("resolved:", "topic", "---", "```"):
        assert hidden not in shown
    assert nav.open_checks.active() is None
    history = json.loads((git_repo / ".review" / "history.json").read_text())
    assert history[f"topic:{topic}"]["count"] == 1


@pytest.mark.parametrize(
    "visible",
    [
        "Read the docs page with this name:\nTopic: recursion",
        "Compare these two:\n```\na = 1\n```",
        "Topic: recursion is when a function calls itself on a smaller input.",
    ],
)
def test_visible_text_before_the_hidden_lines_is_kept(git_repo, capsys, visible):
    nav = _navigator(git_repo, make_llm_runner([f"{visible}\n\ntopic: base-case"]))

    nav.handle_input("? what is recursion?")

    shown = capsys.readouterr().out
    for line in visible.splitlines():
        assert line in shown
    assert "base-case" not in shown


@pytest.mark.parametrize(
    "closing",
    [
        "resolved: yes\ntopic: i/o",
        "resolved: yes\ntopic: c++",
        "resolved: yes\ntopic: übergabe",
        "resolved: yes\ntopic: passing dependencies into the subcommands",
        "resolved: yes\ntopic:",
        "resolved: yes - got it",
        "resolved: true",
        "resolved: ja",
        "resolved: yes. topic: dead-code",
    ],
)
def test_an_odd_hidden_line_costs_only_its_own_value(git_repo, capsys, closing):
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            f"Right, True never changes.\n{closing}",
        ]
    )
    nav = _navigator(git_repo, llm)
    _raise_finding(git_repo, nav)
    capsys.readouterr()

    nav.handle_input("True never changes, so the else branch is dead code")

    shown = capsys.readouterr().out
    assert "Right, True never changes." in shown
    assert "resolved:" not in shown and "topic:" not in shown
    assert nav.open_checks.active() is None
    history = json.loads((git_repo / ".review" / "history.json").read_text())
    assert not [key for key in history if key.startswith("topic:")]


@pytest.mark.parametrize("verdict", ["partially", "not yet", "no - yes, but why?"])
def test_a_verdict_that_is_not_a_yes_is_hidden_and_leaves_the_finding_open(
    git_repo, capsys, verdict
):
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            f"One part is missing.\nresolved: {verdict}\ntopic: dead-code",
        ]
    )
    nav = _navigator(git_repo, llm)
    finding = _raise_finding(git_repo, nav)
    capsys.readouterr()

    nav.handle_input("it picks the default branch")

    assert "resolved:" not in capsys.readouterr().out
    assert nav.open_checks.active().uid == finding.uid
