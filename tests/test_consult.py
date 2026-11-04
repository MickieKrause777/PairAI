import pairai
from tests.test_reply import make_llm_runner


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def _navigator(git_repo, llm, lang="en"):
    return pairai.Navigator(git_repo, "sonnet", 15, True, lang, 8, llm_runner=llm)


def test_free_question_starts_a_read_only_consult(git_repo, capsys):
    llm = make_llm_runner(["zip stops at the shortest input; see itertools."])
    nav = _navigator(git_repo, llm)
    budget_before = nav.budget.left()

    nav.handle_input("? what does zip do with inputs of different length?")

    assert len(llm.calls) == 1
    cmd = llm.calls[0]
    assert _arg(cmd, "--tools") == "Read,Grep,Glob"
    assert _arg(cmd, "--append-system-prompt") == pairai.SYSTEM_PROMPTS["en"]["consult"]
    assert "what does zip do with inputs of different length?" in llm.inputs[0]
    assert nav.budget.left() == budget_before
    out = capsys.readouterr().out
    assert "consult" in out
    assert "zip stops at the shortest input" in out


def test_question_goes_to_consult_even_with_an_open_finding(git_repo):
    (git_repo / "foo.py").write_text(
        "def foo():\n    return 1 if True else 2\n", encoding="utf-8"
    )
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            "A conditional expression evaluates only the chosen branch.",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.review(manual=True, flagged=True)
    open_finding = nav.open_checks.active()

    nav.handle_input("? does a conditional expression evaluate both sides?")

    assert (
        _arg(llm.calls[1], "--append-system-prompt")
        == (pairai.SYSTEM_PROMPTS["en"]["consult"])
    )
    assert nav.open_checks.active().uid == open_finding.uid
    assert nav.open_checks.active().followups == 0


def test_failed_consult_call_is_reported(git_repo, capsys):
    def failing_runner(cmd, cwd=None, timeout=60, input=None):
        return 1, "", "Error: not logged in\nmore detail"

    nav = pairai.Navigator(
        git_repo, "sonnet", 15, True, "en", 8, llm_runner=failing_runner
    )

    nav.handle_input("? anything")

    out = capsys.readouterr().out
    assert "[error] claude: Error: not logged in" in out
    assert "consult ·" not in out


def test_consult_without_changes_still_gets_project_context(git_repo):
    (git_repo / "CONTEXT.md").write_text(
        "# Glossary\n\n**Widget**: a thing.\n", encoding="utf-8"
    )
    llm = make_llm_runner(["It is defined in the glossary."])
    nav = _navigator(git_repo, llm, lang="de")

    nav.handle_input("? was ist ein Widget?")

    assert (
        _arg(llm.calls[0], "--append-system-prompt")
        == (pairai.SYSTEM_PROMPTS["de"]["consult"])
    )
    assert "**Widget**: a thing." in llm.inputs[0]


def test_consult_sees_work_in_progress_without_consuming_its_review(git_repo):
    (git_repo / "CONTEXT.md").write_text(
        "# Glossary\n\n**Widget**: a thing.\n", encoding="utf-8"
    )
    (git_repo / "foo.py").write_text(
        "def foo(items, x):\n    return x in items\n", encoding="utf-8"
    )
    llm = make_llm_runner(
        [
            "What does the caller pass as items?",
            "[minor] foo.py:2 - is items ever large?",
        ]
    )
    nav = _navigator(git_repo, llm)

    nav.handle_input("? I want to check membership with a list, ok?")
    nav.handle_input("")  # Ask: the same diff still gets its review

    consult_prompt = llm.inputs[0]
    assert "+    return x in items" in consult_prompt  # the diff
    assert "def foo(items, x):" in consult_prompt  # touched file
    assert "**Widget**: a thing." in consult_prompt  # project context
    assert len(llm.calls) == 2
    assert (
        _arg(llm.calls[1], "--append-system-prompt")
        == (pairai.SYSTEM_PROMPTS["en"]["default"])
    )
