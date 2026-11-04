import pairai
from tests.test_branch_tickets import _checkout
from tests.test_github_tickets import (
    _github_tracker,
    _issue,
    _search_issues,
    make_gh_runner,
)
from tests.test_local_tickets import TICKET, _local_tracker
from tests.test_reply import make_llm_runner


def _navigator(git_repo, llm, gh=None):
    return pairai.Navigator(
        git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm, gh_runner=gh
    )


def _change_code(git_repo):
    # Enough changed lines for a Nudge, not just an Ask.
    (git_repo / "foo.py").write_text(
        "def foo(users, wanted):\n"
        "    for user in users:\n"
        "        if user.id == wanted:\n"
        "            return user\n",
        encoding="utf-8",
    )


def test_an_ask_includes_the_active_ticket_and_its_spec(git_repo):
    _local_tracker(git_repo)
    llm = make_llm_runner(["SKIP"])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    _change_code(git_repo)

    nav.handle_input("")

    prompt = llm.inputs[0]
    assert "Look up a user by id in O(1)." in prompt
    assert "Users wait too long for search results." in prompt


def test_an_ask_after_t_dash_includes_no_ticket(git_repo):
    _local_tracker(git_repo)
    llm = make_llm_runner(["SKIP"])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("t -")
    _change_code(git_repo)

    nav.handle_input("")

    prompt = llm.inputs[0]
    assert "Ticket" not in prompt
    assert "Users wait too long for search results." not in prompt


def test_a_review_uses_the_ticket_as_last_read_not_the_file_now(git_repo):
    _local_tracker(git_repo)
    llm = make_llm_runner(["SKIP"])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    (git_repo / TICKET).write_text(
        "# 02: Fast lookup\n\nLook up a user by name.\n", encoding="utf-8"
    )
    _change_code(git_repo)

    nav.handle_input("")

    prompt = llm.inputs[0]
    assert "Look up a user by id in O(1)." in prompt
    assert "Look up a user by name." not in prompt


def test_a_review_sends_the_github_ticket_without_calling_gh(git_repo):
    _github_tracker(git_repo)
    llm = make_llm_runner(["SKIP"])
    gh = make_gh_runner(_search_issues())
    nav = _navigator(git_repo, llm, gh)
    nav.handle_input("t 42")
    fetches = len(gh.calls)
    _change_code(git_repo)

    nav.handle_input("")

    prompt = llm.inputs[0]
    assert "ids can also be UUIDs" in prompt
    assert "Users wait too long for search results." in prompt
    assert len(gh.calls) == fetches


def test_a_nudge_right_after_startup_includes_the_branch_ticket(git_repo):
    _local_tracker(git_repo)
    _checkout(git_repo, "search/02-fast-lookup")
    llm = make_llm_runner(["SKIP"])
    nav = _navigator(git_repo, llm)
    nav.greet()
    _change_code(git_repo)

    nav.schedule(git_repo / "foo.py")
    nav.timer.cancel()
    nav.review()

    assert "Look up a user by id in O(1)." in llm.inputs[0]


def test_after_a_branch_switch_a_review_leaves_out_the_old_ticket(git_repo):
    _local_tracker(git_repo)
    _checkout(git_repo, "search/02-fast-lookup")
    llm = make_llm_runner(["SKIP"])
    nav = _navigator(git_repo, llm)
    nav.greet()

    _checkout(git_repo, "search/03-ranking")
    _change_code(git_repo)
    nav.handle_input("")

    assert "Look up a user by id in O(1)." not in llm.inputs[0]


def test_a_review_after_a_branch_switch_keeps_the_consults_notice(git_repo, capsys):
    _github_tracker(git_repo)
    issues = _search_issues()
    issues[43] = _issue("Ranking", "Rank results by relevance.")
    _checkout(git_repo, "feat/42-fast-lookup")
    llm = make_llm_runner(["SKIP", "Relevance to whom?"])
    nav = _navigator(git_repo, llm, make_gh_runner(issues))
    nav.greet()
    capsys.readouterr()

    _checkout(git_repo, "feat/43-ranking")
    _change_code(git_repo)
    nav.handle_input("")
    nav.handle_input("? and now?")

    assert "Rank results by relevance." in llm.inputs[1]
    assert (
        "ticket: Ranking (#43) - from branch feat/43-ranking" in capsys.readouterr().out
    )
