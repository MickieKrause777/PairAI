import subprocess

import pytest

import pairai
from tests.test_github_tickets import (
    _github_tracker,
    _issue,
    _search_issues,
    make_gh_runner,
)
from tests.test_local_tickets import TICKET, _local_tracker
from tests.test_reply import make_llm_runner


def _checkout(git_repo, branch):
    subprocess.run(
        ["git", "checkout", "-q", "-b", branch],
        cwd=git_repo,
        check=True,
        capture_output=True,
    )


def _navigator(git_repo, llm, gh=None, lang="en"):
    return pairai.Navigator(
        git_repo, "sonnet", 15, True, lang, 8, llm_runner=llm, gh_runner=gh
    )


def test_a_github_branch_named_after_an_issue_makes_it_the_ticket(git_repo):
    _github_tracker(git_repo)
    _checkout(git_repo, "feat/42-fast-lookup")
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm, make_gh_runner(_search_issues()))

    nav.handle_input("? where do I start?")

    prompt = llm.inputs[0]
    assert "Look up a user by id in O(1)." in prompt
    assert "Users wait too long for search results." in prompt


@pytest.mark.parametrize(
    "branch, ticket",
    [
        ("42-fast-lookup", "#42"),
        ("feat/42-fast-lookup", "#42"),
        ("issue-42", "#42"),
        ("fix/7-crash-on-42-items", "#7"),
        ("main", None),
        ("", None),
    ],
)
def test_github_takes_the_first_number_in_the_branch_name(tmp_path, branch, ticket):
    assert pairai.ticket_from_branch(tmp_path, "github", branch) == ticket


def _local_issue(root, slug, name):
    issues = root / ".scratch" / slug / "issues"
    issues.mkdir(parents=True, exist_ok=True)
    (issues / name).write_text(f"# {name}\n", encoding="utf-8")


@pytest.mark.parametrize(
    "branch, ticket",
    [
        (
            "consult/03-branch-tickets",
            ".scratch/consult/issues/03-ticket-from-branch.md",
        ),
        ("feat/consult/03-x", ".scratch/consult/issues/03-ticket-from-branch.md"),
        ("consult/3-x", ".scratch/consult/issues/03-ticket-from-branch.md"),
        ("consult/04-not-there", None),
        ("search/03-wrong-feature", None),
        ("03-no-feature-slug", None),
        ("consult", None),
    ],
)
def test_local_maps_slug_and_number_to_the_ticket_file(tmp_path, branch, ticket):
    _local_issue(tmp_path, "consult", "03-ticket-from-branch.md")
    _local_issue(tmp_path, "consult", "13-other.md")

    assert pairai.ticket_from_branch(tmp_path, "local", branch) == ticket


def test_a_local_branch_named_after_a_ticket_makes_it_the_ticket(git_repo):
    _local_tracker(git_repo)
    _checkout(git_repo, "search/02-fast-lookup")
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm)

    nav.handle_input("? where do I start?")

    prompt = llm.inputs[0]
    assert "Look up a user by id in O(1)." in prompt
    assert "Users wait too long for search results." in prompt


def _other_local_ticket(git_repo):
    other = ".scratch/search/issues/03-ranking.md"
    (git_repo / other).write_text(
        "# 03: Ranking\n\nRank results by relevance.\n", encoding="utf-8"
    )
    return other


def test_a_ticket_set_with_t_wins_over_the_branch_and_t_dash_falls_back(git_repo):
    _local_tracker(git_repo)
    _checkout(git_repo, "search/02-fast-lookup")
    llm = make_llm_runner(["Relevance to whom?", "What is the id range?"])
    nav = _navigator(git_repo, llm)

    nav.handle_input(f"t {_other_local_ticket(git_repo)}")
    nav.handle_input("? where do I start?")
    nav.handle_input("t -")
    nav.handle_input("?! where do I start?")

    overridden, fallen_back = llm.inputs
    assert "Rank results by relevance." in overridden
    assert "Look up a user by id in O(1)." not in overridden
    assert "Look up a user by id in O(1)." in fallen_back


def test_startup_shows_a_ticket_detected_from_the_branch(git_repo, capsys):
    _github_tracker(git_repo)
    _checkout(git_repo, "feat/42-fast-lookup")
    nav = _navigator(git_repo, make_llm_runner([]), make_gh_runner(_search_issues()))

    nav.greet()

    assert (
        "ticket: Fast lookup (#42) - from branch feat/42-fast-lookup"
        in capsys.readouterr().out
    )


def test_startup_shows_a_ticket_set_with_t(git_repo, capsys):
    _local_tracker(git_repo)
    _checkout(git_repo, "search/03-ranking")
    _other_local_ticket(git_repo)
    _navigator(git_repo, make_llm_runner([])).handle_input(f"t {TICKET}")
    capsys.readouterr()

    _navigator(git_repo, make_llm_runner([])).greet()

    assert f"ticket: 02: Fast lookup ({TICKET}) - set with 't'" in (
        capsys.readouterr().out
    )


def test_switching_branches_mid_session_switches_the_ticket_and_says_so(
    git_repo, capsys
):
    _github_tracker(git_repo)
    issues = _search_issues()
    issues[43] = _issue("Ranking", "Part of #7\n\nRank results by relevance.")
    _checkout(git_repo, "feat/42-fast-lookup")
    llm = make_llm_runner(["What is the id range?", "Relevance to whom?"])
    nav = _navigator(git_repo, llm, make_gh_runner(issues))
    nav.handle_input("? where do I start?")
    capsys.readouterr()

    _checkout(git_repo, "feat/43-ranking")
    nav.handle_input("? and now?")

    assert "Rank results by relevance." in llm.inputs[1]
    assert (
        "ticket: Ranking (#43) - from branch feat/43-ranking" in capsys.readouterr().out
    )


def test_t_alone_shows_the_branch_ticket_and_t_dash_returns_to_it(git_repo, capsys):
    _github_tracker(git_repo)
    issues = _search_issues()
    issues[43] = _issue("Ranking", "Rank results by relevance.")
    _checkout(git_repo, "feat/42-fast-lookup")
    nav = _navigator(git_repo, make_llm_runner([]), make_gh_runner(issues))

    nav.handle_input("t")
    shown = capsys.readouterr().out
    nav.handle_input("t 43")
    overridden = capsys.readouterr().out
    nav.handle_input("t -")
    fallen_back = capsys.readouterr().out

    branch_line = "ticket: Fast lookup (#42) - from branch feat/42-fast-lookup"
    assert branch_line in shown
    assert "ticket: Ranking (#43) - set with 't'" in overridden
    assert branch_line in fallen_back


def test_the_ticket_source_is_shown_in_german_too(git_repo, capsys):
    _local_tracker(git_repo)
    _checkout(git_repo, "search/02-fast-lookup")

    _navigator(git_repo, make_llm_runner([]), lang="de").greet()

    assert f"Ticket: 02: Fast lookup ({TICKET}) - aus Branch search/02-fast-lookup" in (
        capsys.readouterr().out
    )
