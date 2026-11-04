import pairai
from tests.test_reply import make_llm_runner


def _tools_arg(cmd):
    """The value passed to the Claude CLI's --tools flag, or None if absent."""
    if "--tools" not in cmd:
        return None
    return cmd[cmd.index("--tools") + 1]


def test_review_and_reply_calls_get_no_tools(git_repo):
    """The Navigator never writes code - during reviews and replies that is
    enforced by giving the Claude CLI no tools at all, not just by prompt."""
    (git_repo / "foo.py").write_text(
        "def foo():\n    return 1 if True else 2\n", encoding="utf-8"
    )
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            "What happens when the flag is False?",
        ]
    )
    nav = pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm)

    nav.handle_input("")  # Ask
    nav.handle_input("it picks the default branch")  # Reply

    assert len(llm.calls) == 2
    assert [_tools_arg(cmd) for cmd in llm.calls] == ["", ""]
