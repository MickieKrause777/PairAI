import uuid

import pairai
from tests.test_reply import make_llm_runner


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def _navigator(git_repo, llm):
    return pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm)


def test_first_consult_starts_a_session_that_later_consults_resume(git_repo):
    llm = make_llm_runner(["Use a set.", "Membership is O(1) on average."])
    nav = _navigator(git_repo, llm)

    nav.handle_input("? which structure for fast membership checks?")
    nav.handle_input("? and what does that cost?")

    first, second = llm.calls
    session_id = _arg(first, "--session-id")
    assert uuid.UUID(session_id)
    assert "--resume" not in first
    assert _arg(second, "--resume") == session_id
    assert "--session-id" not in second
    assert _arg(second, "--tools") == "Read,Grep,Glob"
    assert (
        _arg(second, "--append-system-prompt")
        == (pairai.SYSTEM_PROMPTS["en"]["consult"])
    )
    assert "and what does that cost?" in llm.inputs[1]


def test_a_failed_first_consult_leaves_nothing_to_resume(git_repo):
    calls = []

    def runner(cmd, cwd=None, timeout=60, input=None):
        calls.append(cmd)
        if len(calls) == 1:
            return 1, "", "Error: network down"
        return 0, "Use a set.", ""

    nav = pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=runner)

    nav.handle_input("? which structure for fast membership checks?")
    nav.handle_input("? which structure for fast membership checks?")

    assert "--resume" not in calls[1]
    assert uuid.UUID(_arg(calls[1], "--session-id"))


def _raise_finding(git_repo, nav):
    (git_repo / "foo.py").write_text(
        "def foo():\n    return 1 if True else 2\n", encoding="utf-8"
    )
    nav.review(manual=True, flagged=True)
    return nav.open_checks.active()


def test_plain_text_after_a_consult_answer_continues_the_consult(git_repo, capsys):
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            "What does the caller pass in?",
            "Then a set fits that access pattern.",
        ]
    )
    nav = _navigator(git_repo, llm)
    finding = _raise_finding(git_repo, nav)

    nav.handle_input("? should foo take a list or a set?")
    nav.handle_input("mostly membership checks")

    third = llm.calls[2]
    assert _arg(third, "--resume") == _arg(llm.calls[1], "--session-id")
    assert (
        _arg(third, "--append-system-prompt")
        == (pairai.SYSTEM_PROMPTS["en"]["consult"])
    )
    assert "mostly membership checks" in llm.inputs[2]
    assert nav.open_checks.active().uid == finding.uid
    assert "Then a set fits that access pattern." in capsys.readouterr().out


def test_plain_text_after_a_newer_finding_replies_to_it_in_the_consult(git_repo):
    llm = make_llm_runner(
        [
            "Use a set.",
            "[important] foo.py:2 - why the conditional?",
            "Right, True never changes.\nresolved: yes",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input("? which structure for fast membership checks?")
    _raise_finding(git_repo, nav)

    nav.handle_input("the True branch is the intended default")

    third = llm.calls[2]
    assert _arg(third, "--resume") == _arg(llm.calls[0], "--session-id")
    assert "The Driver replies to this Finding:" in llm.inputs[2]
    assert "the True branch is the intended default" in llm.inputs[2]
    assert nav.open_checks.active() is None


def test_resolving_the_newest_finding_hands_plain_text_back_to_the_consult(git_repo):
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            "What does the caller pass in?",
            "[minor] foo.py:2 - why return 3 now?",
            "Right, 3 is the default now.\nresolved: yes",
            "Then a set fits that access pattern.",
        ]
    )
    nav = _navigator(git_repo, llm)
    older_finding = _raise_finding(git_repo, nav)
    nav.handle_input("? should foo take a list or a set?")
    (git_repo / "foo.py").write_text(
        "def foo():\n    return 3 if True else 2\n", encoding="utf-8"
    )
    nav.review(manual=True, flagged=True)
    nav.handle_input("3 is the new default")

    nav.handle_input("mostly membership checks")

    assert _arg(llm.calls[4], "--resume") == _arg(llm.calls[1], "--session-id")
    assert "mostly membership checks" in llm.inputs[4]
    assert nav.open_checks.active().uid == older_finding.uid


def test_question_with_bang_starts_a_new_consult_that_later_consults_resume(git_repo):
    llm = make_llm_runner(["Use a set.", "Look at the call site.", "It is O(n)."])
    nav = _navigator(git_repo, llm)
    nav.handle_input("? which structure for fast membership checks?")

    nav.handle_input("?! where is foo called from?")
    nav.handle_input("? and its cost?")

    old_id = _arg(llm.calls[0], "--session-id")
    new_id = _arg(llm.calls[1], "--session-id")
    assert uuid.UUID(new_id) and new_id != old_id
    assert "--resume" not in llm.calls[1]
    assert "where is foo called from?" in llm.inputs[1]
    assert _arg(llm.calls[2], "--resume") == new_id


def test_bang_alone_ends_the_consult_so_plain_text_no_longer_continues_it(
    git_repo, capsys
):
    llm = make_llm_runner(["Use a set.", "Look at the call site."])
    nav = _navigator(git_repo, llm)
    nav.handle_input("? which structure for fast membership checks?")
    capsys.readouterr()

    nav.handle_input("?!")

    assert len(llm.calls) == 1
    assert "(next question starts a new Consult)" in capsys.readouterr().out
    nav.handle_input("mostly membership checks")  # nothing open: a plain Ask
    assert len(llm.calls) == 1
    nav.handle_input("? where is foo called from?")
    assert _arg(llm.calls[1], "--session-id") != _arg(llm.calls[0], "--session-id")


def test_enter_and_a_still_review_while_a_consult_is_active(git_repo):
    llm = make_llm_runner(
        [
            "Use a set.",
            "[minor] foo.py:2 - is items ever large?",
            "[important] foo.py:2 - why a set here?",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input("? which structure for fast membership checks?")

    (git_repo / "foo.py").write_text(
        "def foo(items, x):\n    return x in items\n", encoding="utf-8"
    )
    nav.handle_input("")
    (git_repo / "foo.py").write_text(
        "def foo(items, x):\n    return x in set(items)\n", encoding="utf-8"
    )
    nav.handle_input("a")

    ask, flagged_ask = llm.calls[1], llm.calls[2]
    assert _arg(ask, "--append-system-prompt") == pairai.SYSTEM_PROMPTS["en"]["default"]
    assert (
        _arg(flagged_ask, "--append-system-prompt")
        == (pairai.SYSTEM_PROMPTS["en"]["flagged"])
    )
    assert "--resume" not in ask and "--resume" not in flagged_ask


def test_follow_ups_only_resend_the_diff_once_it_changed(git_repo):
    (git_repo / "CONTEXT.md").write_text(
        "# Glossary\n\n**Widget**: a thing.\n", encoding="utf-8"
    )
    (git_repo / "foo.py").write_text(
        "def foo(items, x):\n    return x in items\n", encoding="utf-8"
    )
    llm = make_llm_runner(["What is items?", "Then a set fits.", "That holds."])
    nav = _navigator(git_repo, llm)
    nav.handle_input("? list or set for items?")

    nav.handle_input("mostly membership checks")
    (git_repo / "foo.py").write_text(
        "def foo(items, x):\n    return x in set(items)\n", encoding="utf-8"
    )
    nav.handle_input("I changed it, does that hold?")

    unchanged, changed = llm.inputs[1], llm.inputs[2]
    assert "```diff" not in unchanged
    assert "**Widget**: a thing." not in unchanged
    assert "mostly membership checks" in unchanged
    assert "+    return x in set(items)" in changed
    assert "**Widget**: a thing." not in changed
