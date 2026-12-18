import pytest

import pairai
from tests.test_local_tickets import TICKET, _local_tracker
from tests.test_reply import make_llm_runner


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def _navigator(git_repo, llm, lang="en"):
    return pairai.Navigator(git_repo, "sonnet", 15, True, lang, 8, llm_runner=llm)


def test_a_restart_on_the_same_ticket_resumes_its_consult_at_the_stored_level(
    git_repo,
):
    _local_tracker(git_repo)
    llm = make_llm_runner(
        ["Where is the lookup?", "Think hashing.", "First build the index, then..."]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("?")
    nav.handle_input("?")

    restarted = _navigator(git_repo, llm)
    restarted.handle_input("?")

    assert _arg(llm.calls[2], "--resume") == _arg(llm.calls[0], "--session-id")
    assert "The Driver is stuck. Give a level 3 Tip." in llm.inputs[2]


def test_after_a_restart_plain_text_continues_the_tickets_consult(git_repo):
    _local_tracker(git_repo)
    llm = make_llm_runner(["Which access pattern dominates?", "Then a dict fits."])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("? list or dict for the users?")

    restarted = _navigator(git_repo, llm)
    restarted.handle_input("mostly lookups by id")

    assert _arg(llm.calls[1], "--resume") == _arg(llm.calls[0], "--session-id")
    assert "mostly lookups by id" in llm.inputs[1]


@pytest.mark.parametrize(
    "lang, line",
    [
        ("en", "(Consult continues at Tip 2/3 - '?!' starts a fresh one)"),
        ("de", "(Consult geht weiter bei Tipp 2/3 - '?!' startet einen neuen)"),
    ],
)
def test_the_banner_says_when_the_tickets_consult_continues(
    git_repo, capsys, lang, line
):
    _local_tracker(git_repo)
    llm = make_llm_runner(["Where is the lookup?", "Think hashing."])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("?")
    nav.handle_input("?")
    capsys.readouterr()

    _navigator(git_repo, llm, lang=lang).greet()

    assert line in capsys.readouterr().out


OTHER_TICKET = ".scratch/search/issues/03-ranking.md"


def _second_ticket(git_repo):
    (git_repo / OTHER_TICKET).write_text(
        "# 03: Ranking\n\nRank results by relevance.\n", encoding="utf-8"
    )


def test_switching_the_ticket_switches_to_that_tickets_own_consult(git_repo):
    _local_tracker(git_repo)
    _second_ticket(git_repo)
    llm = make_llm_runner(["Where is the lookup?", "What is relevance?", "Hashing."])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("? where do I start?")

    nav.handle_input(f"t {OTHER_TICKET}")
    nav.handle_input("? where do I start?")
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("?")

    lookup, ranking, back = llm.calls
    assert "--resume" not in ranking
    assert _arg(ranking, "--session-id") != _arg(lookup, "--session-id")
    assert "Rank results by relevance." in llm.inputs[1]
    assert _arg(back, "--resume") == _arg(lookup, "--session-id")


def test_bang_discards_only_the_active_tickets_stored_consult(git_repo, capsys):
    _local_tracker(git_repo)
    _second_ticket(git_repo)
    llm = make_llm_runner(
        ["What is relevance?", "Where is the lookup?", "Hashing.", "Score first."]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {OTHER_TICKET}")
    nav.handle_input("? where do I start?")
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("? where do I start?")
    nav.handle_input("?!")

    restarted = _navigator(git_repo, llm)
    restarted.greet()
    banner = capsys.readouterr().out
    restarted.handle_input("? where do I start?")
    restarted.handle_input(f"t {OTHER_TICKET}")
    restarted.handle_input("?")

    ranking, _lookup, fresh_lookup, ranking_again = llm.calls
    assert "Consult continues" not in banner
    assert "--resume" not in fresh_lookup
    assert "Look up a user by id in O(1)." in llm.inputs[2]
    assert _arg(ranking_again, "--resume") == _arg(ranking, "--session-id")


def test_without_a_ticket_a_restart_starts_a_fresh_consult(git_repo, capsys):
    _local_tracker(git_repo)  # a tracker, but no Ticket set or on the branch
    llm = make_llm_runner(["Use a set.", "Where is foo called from?"])
    nav = _navigator(git_repo, llm)
    nav.handle_input("? which structure for fast membership checks?")

    restarted = _navigator(git_repo, llm)
    restarted.greet()
    restarted.handle_input("? where is foo called from?")

    assert "Consult continues" not in capsys.readouterr().out
    assert "--resume" not in llm.calls[1]
    assert _arg(llm.calls[1], "--session-id") != _arg(llm.calls[0], "--session-id")


def test_a_stored_consult_the_cli_forgot_starts_over_fresh_at_level_one(
    git_repo, capsys
):
    _local_tracker(git_repo)
    llm = make_llm_runner(["Where is the lookup?", "Think hashing."])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("?")
    nav.handle_input("?")
    calls, inputs = [], []

    def forgetful(cmd, cwd=None, timeout=60, input=None):
        calls.append(cmd)
        inputs.append(input)
        if "--resume" in cmd and _arg(cmd, "--resume") == stored:
            return 1, "", f"No conversation found with session ID: {stored}\n"
        return 0, "Where is the lookup?", ""

    stored = _arg(llm.calls[0], "--session-id")
    restarted = _navigator(git_repo, forgetful)
    capsys.readouterr()
    restarted.handle_input("?")
    restarted.handle_input("?")

    _forgotten, fresh, follow_up = calls
    out = capsys.readouterr().out
    assert "(the stored Consult is gone - starting a fresh one)" in out
    assert "[error]" not in out
    assert _arg(fresh, "--session-id") != stored
    assert "Look up a user by id in O(1)." in inputs[1]
    assert "The Driver is stuck. Give a level 1 Tip." in inputs[1]
    assert "consult · Tip 1/3" in out
    assert _arg(follow_up, "--resume") == _arg(fresh, "--session-id")
    assert "The Driver is stuck. Give a level 2 Tip." in inputs[2]


def test_a_restart_does_not_send_the_consult_a_finding_it_already_saw(git_repo):
    _local_tracker(git_repo)
    (git_repo / "foo.py").write_text(
        "def foo():\n    return 1 if True else 2\n", encoding="utf-8"
    )
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?",
            "Not quite: when does True ever change?\nresolved: no",
            "It is a plain list.",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("a")
    nav.handle_input("it picks the default branch")

    restarted = _navigator(git_repo, llm)
    restarted.handle_input("? what does the search return?")

    assert "--resume" in llm.calls[2]
    assert restarted.open_checks.open_count() == 1
    assert "why the conditional?" not in llm.inputs[2]
