import json

import pairai
from tests.test_reply import make_llm_runner

NOT_FOUND = (
    "GraphQL: Could not resolve to an issue or pull request with the number "
    "of {n}. (repository.issue)\n"
)


def _issue(title, body, comments=(), parent=None):
    return {
        "title": title,
        "body": body,
        "comments": [
            {"author": {"login": login}, "body": text} for login, text in comments
        ],
        "parent": parent,
    }


def _parent(number, title):
    # gh reports the parent without its body (checked against gh 2.100).
    return {"number": number, "title": title, "url": f"https://x/issues/{number}"}


def make_gh_runner(issues):
    """Fake gh: answers `gh issue view <n> --json <fields>` from `issues`
    ({number: issue dict}) the way real gh does - only the asked fields,
    and gh's own error text for an unknown number. Records every command
    in `.calls`; `issues` stays live, so tests can edit an issue between
    calls."""
    calls = []

    def runner(cmd, cwd=None, timeout=60, input=None):
        calls.append(cmd)
        assert cmd[:3] == ["gh", "issue", "view"], cmd
        n = int(cmd[3])
        if n not in issues:
            return 1, "", NOT_FOUND.format(n=n)
        fields = cmd[cmd.index("--json") + 1].split(",")
        issue = {"number": n, **issues[n]}
        return 0, json.dumps({f: issue.get(f) for f in fields}), ""

    runner.calls = calls
    return runner


def _github_tracker(git_repo):
    agents = git_repo / "docs" / "agents"
    agents.mkdir(parents=True)
    (agents / "issue-tracker.md").write_text(
        "# Issue tracker: GitHub\n\n"
        "Issues and specs for this repo live as GitHub issues. Use the `gh` CLI.\n",
        encoding="utf-8",
    )


def _navigator(git_repo, llm, gh, lang="en"):
    return pairai.Navigator(
        git_repo, "sonnet", 15, True, lang, 8, llm_runner=llm, gh_runner=gh
    )


def _search_issues():
    return {
        7: _issue("Spec: Search", "Users wait too long for search results."),
        42: _issue(
            "Fast lookup",
            "Look up a user by id in O(1).",
            comments=[("maintainer", "ids can also be UUIDs")],
            parent=_parent(7, "Spec: Search"),
        ),
    }


def test_consult_includes_the_issue_its_comments_and_its_parent_spec(git_repo):
    _github_tracker(git_repo)
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm, make_gh_runner(_search_issues()))

    nav.handle_input("t 42")
    nav.handle_input("? where do I start?")

    prompt = llm.inputs[0]
    assert "Look up a user by id in O(1)." in prompt
    assert "ids can also be UUIDs" in prompt
    assert "Users wait too long for search results." in prompt


def test_without_a_sub_issue_parent_the_spec_comes_from_a_part_of_line(git_repo):
    _github_tracker(git_repo)
    issues = _search_issues()
    issues[42] = _issue("Fast lookup", "Part of #7\n\nLook up a user by id in O(1).")
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm, make_gh_runner(issues))

    nav.handle_input("t 42")
    nav.handle_input("? where do I start?")

    assert "Users wait too long for search results." in llm.inputs[0]


def test_an_unknown_issue_number_keeps_the_active_ticket(git_repo, capsys):
    _github_tracker(git_repo)
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm, make_gh_runner(_search_issues()))
    nav.handle_input("t 42")
    capsys.readouterr()

    nav.handle_input("t 99")
    nav.handle_input("? where do I start?")

    assert "no such issue: #99" in capsys.readouterr().out
    assert "Look up a user by id in O(1)." in llm.inputs[0]


def test_without_gh_installed_t_says_so_and_sets_no_ticket(
    git_repo, tmp_path_factory, monkeypatch, capsys
):
    _github_tracker(git_repo)
    monkeypatch.setenv("PATH", str(tmp_path_factory.mktemp("empty_path")))
    nav = pairai.Navigator(
        git_repo, "sonnet", 15, True, "en", 8, llm_runner=make_llm_runner([])
    )

    nav.handle_input("t 42")
    nav.handle_input("t")

    out = capsys.readouterr().out
    assert "gh not found" in out
    assert "no active Ticket" in out


def _failing_gh(code, stderr):
    def runner(cmd, cwd=None, timeout=60, input=None):
        return code, "", stderr

    return runner


def test_when_gh_is_not_logged_in_t_says_how_to_log_in(git_repo, capsys):
    _github_tracker(git_repo)
    gh = _failing_gh(
        4,
        "To get started with GitHub CLI, please run:  gh auth login\n"
        "Alternatively, populate the GH_TOKEN environment variable with a "
        "GitHub API authentication token.\n",
    )
    nav = _navigator(git_repo, make_llm_runner([]), gh, lang="de")

    nav.handle_input("t 42")

    assert "gh ist nicht angemeldet - fuehre 'gh auth login' aus" in (
        capsys.readouterr().out
    )


def test_any_other_gh_error_is_passed_on_in_one_line(git_repo, capsys):
    _github_tracker(git_repo)
    nav = _navigator(
        git_repo, make_llm_runner([]), _failing_gh(1, "no git remotes found\n")
    )

    nav.handle_input("t 42")

    out = capsys.readouterr().out
    assert "gh failed: no git remotes found" in out
    assert "no such issue" not in out


def test_a_comment_added_on_github_shows_up_in_the_next_consult(git_repo):
    _github_tracker(git_repo)
    issues = _search_issues()
    llm = make_llm_runner(["What is the id range?", "Does that change anything?"])
    nav = _navigator(git_repo, llm, make_gh_runner(issues))
    nav.handle_input("t 42")
    nav.handle_input("? where do I start?")

    issues[42]["comments"].append({"author": {"login": "pm"}, "body": "ids are sparse"})
    nav.handle_input("? ids are dense integers")

    assert "ids are sparse" in llm.inputs[1]
    assert "Users wait too long for search results." not in llm.inputs[1]


def test_when_gh_fails_before_a_consult_it_uses_the_last_fetched_ticket(
    git_repo, capsys
):
    _github_tracker(git_repo)
    issues = _search_issues()
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm, make_gh_runner(issues))
    nav.handle_input("t 42")
    capsys.readouterr()

    issues.clear()  # e.g. the network dropped
    nav.handle_input("? where do I start?")

    assert "no such issue: #42" in capsys.readouterr().out
    assert "Look up a user by id in O(1)." in llm.inputs[0]


def test_after_a_restart_startup_shows_the_github_ticket_by_title(git_repo, capsys):
    _github_tracker(git_repo)
    gh = make_gh_runner(_search_issues())
    _navigator(git_repo, make_llm_runner([]), gh).handle_input("t 42")
    capsys.readouterr()

    _navigator(git_repo, make_llm_runner([]), gh).greet()

    assert "ticket: Fast lookup (#42)" in capsys.readouterr().out


def test_on_github_t_asks_for_an_issue_number(git_repo, capsys):
    _github_tracker(git_repo)
    gh = make_gh_runner(_search_issues())
    nav = _navigator(git_repo, make_llm_runner([]), gh)

    nav.handle_input("t")
    nav.handle_input("t .scratch/search/issues/02-fast-lookup.md")

    out = capsys.readouterr().out
    assert "no active Ticket - set one with 't <number>'" in out
    assert "GitHub Tickets are issue numbers, e.g. 't 42'" in out
    assert gh.calls == []


def test_a_part_of_line_naming_a_missing_issue_still_loads_the_ticket(git_repo):
    _github_tracker(git_repo)
    issues = _search_issues()
    issues[42] = _issue("Fast lookup", "Part of #8\n\nLook up a user by id in O(1).")
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm, make_gh_runner(issues))

    nav.handle_input("t 42")
    nav.handle_input("? where do I start?")

    assert "Look up a user by id in O(1)." in llm.inputs[0]


def test_when_gh_fails_at_startup_the_ticket_is_shown_by_number(git_repo, capsys):
    _github_tracker(git_repo)
    gh = make_gh_runner(_search_issues())
    _navigator(git_repo, make_llm_runner([]), gh).handle_input("t 42")
    capsys.readouterr()

    _navigator(git_repo, make_llm_runner([]), make_gh_runner({})).greet()

    out = capsys.readouterr().out
    assert "no such issue: #42" in out
    assert "  ticket: #42 - set with 't'\n" in out
