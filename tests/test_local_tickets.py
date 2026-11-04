import pairai
from tests.test_reply import make_llm_runner

TICKET = ".scratch/search/issues/02-fast-lookup.md"


def _navigator(git_repo, llm, lang="en"):
    return pairai.Navigator(git_repo, "sonnet", 15, True, lang, 8, llm_runner=llm)


def _local_tracker(git_repo):
    agents = git_repo / "docs" / "agents"
    agents.mkdir(parents=True)
    (agents / "issue-tracker.md").write_text(
        "# Issue tracker: Local Markdown\n\n"
        "Issues and specs for this repo live as markdown files in `.scratch/`.\n",
        encoding="utf-8",
    )
    issues = git_repo / ".scratch" / "search" / "issues"
    issues.mkdir(parents=True)
    (git_repo / ".scratch" / "search" / "spec.md").write_text(
        "# Spec: Search\n\nUsers wait too long for search results.\n",
        encoding="utf-8",
    )
    (git_repo / TICKET).write_text(
        "# 02: Fast lookup\n\nLook up a user by id in O(1).\n", encoding="utf-8"
    )


def test_consult_includes_the_ticket_set_with_t_and_its_spec(git_repo):
    _local_tracker(git_repo)
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm)

    nav.handle_input(f"t {TICKET}")
    nav.handle_input("? where do I start?")

    assert len(llm.calls) == 1
    prompt = llm.inputs[0]
    assert "Look up a user by id in O(1)." in prompt
    assert "Users wait too long for search results." in prompt


def test_without_a_declared_tracker_t_explains_why_it_cannot_be_used(git_repo, capsys):
    _local_tracker(git_repo)
    (git_repo / "docs" / "agents" / "issue-tracker.md").unlink()
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm)

    nav.handle_input(f"t {TICKET}")
    nav.handle_input("? where do I start?")

    out = capsys.readouterr().out
    assert "no ticket tracker configured" in out
    assert "docs/agents/issue-tracker.md" in out
    assert "Look up a user by id in O(1)." not in llm.inputs[0]


def test_t_alone_shows_the_active_ticket_and_t_dash_clears_it(git_repo, capsys):
    _local_tracker(git_repo)
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm)
    nav.handle_input("t")
    assert "no active Ticket" in capsys.readouterr().out
    nav.handle_input(f"t {TICKET}")
    capsys.readouterr()

    nav.handle_input("t")
    shown = capsys.readouterr().out
    nav.handle_input("t -")
    cleared = capsys.readouterr().out
    nav.handle_input("? where do I start?")

    assert "02: Fast lookup" in shown
    assert TICKET in shown
    assert "no active Ticket" in cleared
    assert "Look up a user by id in O(1)." not in llm.inputs[0]


def test_t_with_a_path_that_does_not_exist_keeps_the_active_ticket(git_repo, capsys):
    _local_tracker(git_repo)
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    capsys.readouterr()

    nav.handle_input("t .scratch/search/issues/99-typo.md")
    nav.handle_input("? where do I start?")

    assert "no such Ticket file: .scratch/search/issues/99-typo.md" in (
        capsys.readouterr().out
    )
    assert "Look up a user by id in O(1)." in llm.inputs[0]


def test_the_chosen_ticket_survives_a_restart(git_repo):
    _local_tracker(git_repo)
    _navigator(git_repo, make_llm_runner([])).handle_input(f"t {TICKET}")
    llm = make_llm_runner(["What is the id range?"])

    _navigator(git_repo, llm).handle_input("? where do I start?")

    assert "Look up a user by id in O(1)." in llm.inputs[0]


def test_a_cleared_ticket_stays_cleared_after_a_restart(git_repo):
    _local_tracker(git_repo)
    nav = _navigator(git_repo, make_llm_runner([]))
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("t -")
    llm = make_llm_runner(["What is the id range?"])

    _navigator(git_repo, llm).handle_input("? where do I start?")

    assert "Look up a user by id in O(1)." not in llm.inputs[0]


def test_follow_ups_resend_the_ticket_only_once_it_changed(git_repo):
    _local_tracker(git_repo)
    llm = make_llm_runner(["What is the id range?", "Then a dict.", "Fine."])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("? where do I start?")

    nav.handle_input("? ids are dense integers")
    with (git_repo / TICKET).open("a", encoding="utf-8") as f:
        f.write("\n## Comments\n\n- ids can also be UUIDs now\n")
    nav.handle_input("? does that change anything?")

    unchanged, changed = llm.inputs[1], llm.inputs[2]
    assert "Look up a user by id in O(1)." not in unchanged
    assert "ids can also be UUIDs now" in changed
    assert "Users wait too long for search results." not in changed


def _lines(prefix, n):
    return "".join(f"{prefix} {i}\n" for i in range(1, n + 1))


def test_a_long_spec_is_cut_to_what_the_ticket_leaves_of_about_300_lines(git_repo):
    _local_tracker(git_repo)
    (git_repo / TICKET).write_text(
        "# 02: Fast lookup\n" + _lines("ticket line", 100), encoding="utf-8"
    )
    (git_repo / ".scratch" / "search" / "spec.md").write_text(
        "# Spec: Search\n" + _lines("spec line", 400), encoding="utf-8"
    )
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")

    nav.handle_input("? where do I start?")

    prompt = llm.inputs[0]
    assert "ticket line 100\n" in prompt
    assert "spec line 150\n" in prompt
    assert "spec line 250\n" not in prompt
    assert "(truncated)" in prompt


def test_a_ticket_longer_than_the_budget_is_cut_and_leaves_no_room_for_the_spec(
    git_repo,
):
    _local_tracker(git_repo)
    (git_repo / TICKET).write_text(
        "# 02: Fast lookup\n" + _lines("ticket line", 500), encoding="utf-8"
    )
    llm = make_llm_runner(["What is the id range?"])
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")

    nav.handle_input("? where do I start?")

    prompt = llm.inputs[0]
    assert "ticket line 250\n" in prompt
    assert "ticket line 350\n" not in prompt
    assert "Users wait too long for search results." not in prompt


def test_startup_shows_the_active_ticket(git_repo, capsys):
    _local_tracker(git_repo)
    _navigator(git_repo, make_llm_runner([])).handle_input(f"t {TICKET}")
    capsys.readouterr()

    _navigator(git_repo, make_llm_runner([])).greet()

    assert f"ticket: 02: Fast lookup ({TICKET})" in capsys.readouterr().out


def test_startup_says_when_no_ticket_tracker_is_configured(git_repo, capsys):
    _navigator(git_repo, make_llm_runner([])).greet()

    assert "no ticket tracker configured" in capsys.readouterr().out


def test_a_dragged_in_absolute_quoted_path_is_kept_relative_to_the_repo(
    git_repo, capsys
):
    _local_tracker(git_repo)
    nav = _navigator(git_repo, make_llm_runner([]))

    nav.handle_input(f't "{git_repo / TICKET}"')

    assert f"ticket: 02: Fast lookup ({TICKET})" in capsys.readouterr().out
