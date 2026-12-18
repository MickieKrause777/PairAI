"""Findings are numbered, and the Driver chooses which one a reply answers."""

import pytest

import pairai
from tests.test_reply import make_llm_runner

TWO_FINDINGS = (
    "[important] foo.py:2 - why the conditional?\n"
    "[minor] foo.py:1 - is foo ever called with an argument?"
)


def _navigator(git_repo, llm, lang="en"):
    return pairai.Navigator(git_repo, "sonnet", 15, True, lang, 8, llm_runner=llm)


def _review(git_repo, nav, returned=2, flagged=False):
    (git_repo / "foo.py").write_text(
        f"def foo():\n    return 1 if True else {returned}\n", encoding="utf-8"
    )
    nav.review(manual=True, flagged=flagged)


def test_findings_are_numbered_from_one_after_their_severity(git_repo, capsys):
    llm = make_llm_runner([TWO_FINDINGS, "[blocker] foo.py:2 - and now?"])
    nav = _navigator(git_repo, llm)

    _review(git_repo, nav)
    _review(git_repo, nav, returned=3)

    shown = capsys.readouterr().out
    assert "[important] #1 foo.py:2 - why the conditional?" in shown
    assert "[minor] #2 foo.py:1 - is foo ever called with an argument?" in shown
    assert "[blocker] #3 foo.py:2 - and now?" in shown
    assert pairai.C["red"] + "[blocker] #3" in shown


def test_a_number_the_model_wrote_itself_is_replaced(git_repo, capsys):
    nav = _navigator(
        git_repo, make_llm_runner(["[minor] #7 foo.py:2 - why the conditional?"])
    )

    _review(git_repo, nav)

    shown = capsys.readouterr().out
    assert "[minor] #1 foo.py:2" in shown
    assert "#7" not in shown


def test_understanding_checks_from_an_earlier_session_get_fresh_numbers(
    git_repo, capsys
):
    first = _navigator(
        git_repo, make_llm_runner([TWO_FINDINGS, "Right.\nresolved: yes"])
    )
    _review(git_repo, first, flagged=True)
    first.handle_input("#1 True never changes")
    capsys.readouterr()

    nav = _navigator(git_repo, make_llm_runner(["[minor] foo.py:2 - why 3?"]))
    nav.handle_input("#")
    _review(git_repo, nav, returned=3)

    shown = capsys.readouterr().out
    assert "[minor] #1 foo.py:1 - is foo ever called with an argument?" in shown
    assert "[minor] #2 foo.py:2 - why 3?" in shown


def test_hash_n_answers_that_finding_and_the_header_says_so(git_repo, capsys):
    llm = make_llm_runner([TWO_FINDINGS, "Right, it never is.\nresolved: yes"])
    nav = _navigator(git_repo, llm)
    _review(git_repo, nav)
    capsys.readouterr()

    nav.handle_input("#1 True is constant")

    prompt = llm.inputs[1]
    replied = prompt.split("The Driver replies to this Finding:")[1]
    assert "#1 foo.py:2 - why the conditional?" in replied
    assert "is foo ever called" not in replied
    assert "True is constant" in replied
    assert "#2 foo.py:1" in prompt  # the other one, sent alongside
    shown = capsys.readouterr().out
    assert "consult · re #1 ·" in shown
    assert [e.resolved for e in nav.open_checks.items] == [True, False]


@pytest.mark.parametrize("line", ["#7 what about it?", "#1 and again", "#7", "#1 -"])
def test_an_unknown_or_closed_number_gets_a_notice_and_no_call(git_repo, capsys, line):
    llm = make_llm_runner([TWO_FINDINGS, "Right.\nresolved: yes"])
    nav = _navigator(git_repo, llm)
    _review(git_repo, nav)
    nav.handle_input("#1 True is constant")
    capsys.readouterr()

    nav.handle_input(line)

    assert len(llm.calls) == 2
    number = line.split()[0]
    assert f"(no open Finding {number} - '#' lists them)" in capsys.readouterr().out


def test_hash_n_alone_shows_that_finding(git_repo, capsys):
    llm = make_llm_runner([TWO_FINDINGS])
    nav = _navigator(git_repo, llm)
    _review(git_repo, nav)
    capsys.readouterr()

    nav.handle_input("#1")

    shown = capsys.readouterr().out
    assert "[important] #1 foo.py:2" in shown
    assert "#2" not in shown
    assert len(llm.calls) == 1


def test_hash_lists_the_open_findings_or_says_there_are_none(git_repo, capsys):
    llm = make_llm_runner([TWO_FINDINGS])
    nav = _navigator(git_repo, llm)

    nav.handle_input("#")
    assert "(no open Findings)" in capsys.readouterr().out
    _review(git_repo, nav)
    nav.handle_input("#2 -")
    capsys.readouterr()
    nav.handle_input("#")

    shown = capsys.readouterr().out
    assert "[important] #1 foo.py:2 - why the conditional?" in shown
    assert "#2" not in shown
    assert len(llm.calls) == 1


def test_a_set_aside_finding_is_not_resolved_and_stops_being_the_target(
    git_repo, capsys
):
    llm = make_llm_runner([TWO_FINDINGS, "Right.\nresolved: yes"])
    nav = _navigator(git_repo, llm)
    _review(git_repo, nav)
    capsys.readouterr()

    nav.handle_input("#2 -")

    assert "(Finding #2 set aside)" in capsys.readouterr().out
    assert len(llm.calls) == 1
    assert nav.open_checks.items[1].resolved is False
    nav.handle_input("True is constant")
    assert "#1 foo.py:2" in llm.inputs[1].split("replies to this Finding:")[1]
    assert "is foo ever called" not in llm.inputs[1]


def test_a_set_aside_understanding_check_is_gone_after_a_restart(git_repo, capsys):
    first = _navigator(git_repo, make_llm_runner([TWO_FINDINGS]))
    _review(git_repo, first, flagged=True)
    first.handle_input("#1 -")
    capsys.readouterr()

    nav = _navigator(git_repo, make_llm_runner([]))
    nav.greet()

    assert "1 unanswered Understanding Check(s)" in capsys.readouterr().out


def test_plain_text_answers_the_newest_finding_when_it_spoke_last(git_repo, capsys):
    llm = make_llm_runner(["Use a set.", TWO_FINDINGS, "Not yet.\nresolved: no"])
    nav = _navigator(git_repo, llm)
    nav.handle_input("? list or set?")
    _review(git_repo, nav)
    capsys.readouterr()

    nav.handle_input("nobody passes one")

    assert "is foo ever called" in llm.inputs[2].split("replies to this Finding:")[1]
    assert "consult · re #2 ·" in capsys.readouterr().out


def test_plain_text_goes_to_the_consult_after_an_older_finding_was_answered(
    git_repo, capsys
):
    llm = make_llm_runner([TWO_FINDINGS, "Not yet.\nresolved: no", "Go on."])
    nav = _navigator(git_repo, llm)
    _review(git_repo, nav)
    nav.handle_input("#1 it picks the default")
    capsys.readouterr()

    nav.handle_input("what do you mean?")

    assert "The Driver asks:\nwhat do you mean?" in llm.inputs[2]
    assert "consult · re #" not in capsys.readouterr().out


def test_plain_text_goes_to_the_consult_after_the_newest_finding_was_resolved(git_repo):
    llm = make_llm_runner([TWO_FINDINGS, "Right.\nresolved: yes", "Go on."])
    nav = _navigator(git_repo, llm)
    _review(git_repo, nav)
    nav.handle_input("nobody passes one")

    nav.handle_input("what next?")

    assert "The Driver asks:\nwhat next?" in llm.inputs[2]


def test_a_nudge_during_a_reply_does_not_take_the_next_plain_text(git_repo):
    """The answer is the last thing on screen, so plain text follows it."""
    answers = iter([TWO_FINDINGS, None, "[minor] foo.py:2 - why 3?", "Go on."])
    inputs = []

    def llm(cmd, cwd=None, timeout=60, input=None):
        inputs.append(input)
        answer = next(answers)
        if answer is None:  # the reply: a Nudge arrives while it is answered
            _review(git_repo, nav, returned=3)
            return 0, "Not yet.\nresolved: no", ""
        return 0, answer, ""

    nav = _navigator(git_repo, llm)
    _review(git_repo, nav)
    nav.handle_input("it picks the default")

    nav.handle_input("what do you mean?")

    assert "The Driver asks:\nwhat do you mean?" in inputs[3]


def test_notices_are_localized(git_repo, capsys):
    nav = _navigator(git_repo, make_llm_runner([TWO_FINDINGS]), lang="de")

    nav.handle_input("#")
    nav.handle_input("#3 hm")
    _review(git_repo, nav)
    nav.handle_input("#1 -")

    shown = capsys.readouterr().out
    assert "(keine offenen Findings)" in shown
    assert "(kein offenes Finding #3 - '#' listet sie auf)" in shown
    assert "(Finding #1 beiseitegelegt)" in shown


def _restart_with_a_stored_consult(git_repo, monkeypatch, llm):
    """A session with an ordinary #1, a Flagged #2 and a Consult turn, then
    a new one on the same Ticket: the check is now #1."""
    monkeypatch.setattr(pairai.Navigator, "_detect_ticket", lambda self: ("t.md", ""))
    first = _navigator(
        git_repo,
        make_llm_runner(
            [
                "[minor] foo.py:1 - is foo ever called with an argument?",
                "[important] foo.py:2 - why the conditional?",
                "A set.",
            ]
        ),
    )
    _review(git_repo, first)
    _review(git_repo, first, returned=3, flagged=True)
    first.handle_input("? list or set?")
    return _navigator(git_repo, llm)


def test_plain_text_after_a_restart_goes_to_the_stored_consult(git_repo, monkeypatch):
    """The carried-over check hasn't been on screen, so it takes no text."""
    llm = make_llm_runner(["You were at foo."])
    nav = _restart_with_a_stored_consult(git_repo, monkeypatch, llm)

    nav.handle_input("where was I?")

    assert "The Driver asks:\nwhere was I?" in llm.inputs[0]


def test_a_resumed_consult_learns_a_carried_over_findings_new_number(
    git_repo, monkeypatch
):
    llm = make_llm_runner(["It asks why.", "Go on."])
    nav = _restart_with_a_stored_consult(git_repo, monkeypatch, llm)

    nav.handle_input("? can you explain #1?")
    nav.handle_input("? and then?")

    assert "[important] #1 foo.py:2 - why the conditional?" in llm.inputs[0]
    assert "why the conditional?" not in llm.inputs[1]
