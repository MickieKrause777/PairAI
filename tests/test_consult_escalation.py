import pairai
from tests.test_reply import make_llm_runner


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def _navigator(git_repo, llm, lang="en"):
    return pairai.Navigator(git_repo, "sonnet", 15, True, lang, 8, llm_runner=llm)


def test_question_mark_alone_asks_for_a_level_one_tip(git_repo, capsys):
    llm = make_llm_runner(["Where is foo called from?"])
    nav = _navigator(git_repo, llm)

    nav.handle_input("?")

    assert len(llm.calls) == 1
    cmd = llm.calls[0]
    assert _arg(cmd, "--tools") == "Read,Grep,Glob"
    assert _arg(cmd, "--append-system-prompt") == pairai.SYSTEM_PROMPTS["en"]["consult"]
    assert "The Driver is stuck. Give a level 1 Tip." in llm.inputs[0]
    out = capsys.readouterr().out
    assert "consult · Tip 1/3" in out
    assert "Where is foo called from?" in out


def test_each_further_question_mark_escalates_the_tip_in_the_same_consult(
    git_repo, capsys
):
    llm = make_llm_runner(
        ["Where is foo called from?", "Think binary search.", "First sort, then..."]
    )
    nav = _navigator(git_repo, llm)

    nav.handle_input("?")
    nav.handle_input("?")
    nav.handle_input("?")

    assert "The Driver is stuck. Give a level 2 Tip." in llm.inputs[1]
    assert "The Driver is stuck. Give a level 3 Tip." in llm.inputs[2]
    session_id = _arg(llm.calls[0], "--session-id")
    assert _arg(llm.calls[1], "--resume") == session_id
    assert _arg(llm.calls[2], "--resume") == session_id
    out = capsys.readouterr().out
    assert "consult · Tip 2/3" in out
    assert "consult · Tip 3/3" in out


def test_a_fourth_question_mark_asks_for_the_approach_instead_of_escalating(
    git_repo, capsys
):
    llm = make_llm_runner(["Where?", "Think binary search.", "First sort, then..."])
    nav = _navigator(git_repo, llm)
    for _ in range(3):
        nav.handle_input("?")
    capsys.readouterr()

    nav.handle_input("?")

    assert len(llm.calls) == 3
    out = capsys.readouterr().out
    assert "next step would be the solution" in out
    assert "explain your approach" in out
    assert "Tip 4/3" not in out


def test_the_approach_asked_for_after_the_last_tip_goes_to_the_consult(git_repo):
    llm = make_llm_runner(
        [
            "Where?",
            "Think binary search.",
            "First sort, then...",
            "[important] foo.py:2 - why the conditional?",
            "Sorting first costs O(n log n) - does that pay off here?",
        ]
    )
    nav = _navigator(git_repo, llm)
    for _ in range(3):
        nav.handle_input("?")
    (git_repo / "foo.py").write_text(
        "def foo():\n    return 1 if True else 2\n", encoding="utf-8"
    )
    nav.review(manual=True, flagged=True)
    finding = nav.open_checks.active()

    nav.handle_input("?")
    nav.handle_input("I would sort once and then bisect")

    assert _arg(llm.calls[4], "--resume") == _arg(llm.calls[0], "--session-id")
    assert "I would sort once and then bisect" in llm.inputs[4]
    assert nav.open_checks.active().uid == finding.uid
    assert nav.open_checks.active().followups == 0


def test_a_fresh_consult_starts_again_at_level_one(git_repo, capsys):
    llm = make_llm_runner(
        ["Where?", "Think binary search.", "First sort, then...", "Where else?"]
    )
    nav = _navigator(git_repo, llm)
    for _ in range(3):
        nav.handle_input("?")
    capsys.readouterr()

    nav.handle_input("?!")
    nav.handle_input("?")

    assert "The Driver is stuck. Give a level 1 Tip." in llm.inputs[3]
    assert "--resume" not in llm.calls[3]
    assert "consult · Tip 1/3" in capsys.readouterr().out


def test_a_free_question_carries_the_current_level_without_escalating(git_repo):
    llm = make_llm_runner(
        [
            "What have you tried?",
            "Where?",
            "Think binary search.",
            "Which half can you rule out?",
            "First sort, then...",
        ]
    )
    nav = _navigator(git_repo, llm)

    nav.handle_input("? how do I solve this?")
    nav.handle_input("?")
    nav.handle_input("?")
    nav.handle_input("? so how do I implement it?")
    nav.handle_input("?")

    assert "Current Tip level: 1." in llm.inputs[0]
    assert "how do I solve this?" in llm.inputs[0]
    assert "Current Tip level: 2." in llm.inputs[3]
    assert "The Driver is stuck. Give a level 3 Tip." in llm.inputs[4]
