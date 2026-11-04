import pairai
from tests.test_local_tickets import TICKET, _local_tracker
from tests.test_reply import make_llm_runner


def _navigator(git_repo, llm):
    return pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm)


def test_the_topic_line_is_never_shown_to_the_driver(git_repo, capsys):
    llm = make_llm_runner(["Which lookups dominate?\ntopic: set-membership"])
    nav = _navigator(git_repo, llm)

    nav.handle_input("? list or set for the seen ids?")

    out = capsys.readouterr().out
    assert "Which lookups dominate?" in out
    assert "topic" not in out
    assert "set-membership" not in out


def test_the_third_consult_on_a_topic_makes_it_a_weakness(git_repo, capsys):
    llm = make_llm_runner(
        [
            "Which lookups dominate?\ntopic: set-membership",
            "How often is it called?\ntopic: set-membership",
            "What does `in` cost on a list?\ntopic: Set-Membership",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input("? list or set for the seen ids?")
    nav.handle_input("?! is a dict overkill here?")
    nav.handle_input("?! why is the dedupe slow?")
    capsys.readouterr()

    _navigator(git_repo, llm).greet()

    assert "watching for: set-membership" in capsys.readouterr().out


def test_two_consults_on_a_topic_are_no_weakness_yet(git_repo, capsys):
    llm = make_llm_runner(
        [
            "Which lookups dominate?\ntopic: set-membership",
            "How often is it called?\ntopic: set-membership",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input("? list or set for the seen ids?")
    nav.handle_input("?! is a dict overkill here?")
    capsys.readouterr()

    _navigator(git_repo, llm).greet()

    assert "watching for" not in capsys.readouterr().out


def test_a_topic_counts_once_per_consult_even_across_a_restart(git_repo, capsys):
    _local_tracker(git_repo)
    llm = make_llm_runner(
        [
            "Which lookups dominate?\ntopic: set-membership",
            "Think hashing.\ntopic: set-membership",
            "What does `in` cost on a list?\ntopic: set-membership",
            "Then a set fits.\ntopic: set-membership",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("? list or set for the seen ids?")
    nav.handle_input("?")
    restarted = _navigator(git_repo, llm)
    restarted.handle_input("?")
    restarted.handle_input("?! is a dict overkill here?")
    capsys.readouterr()

    _navigator(git_repo, llm).greet()

    assert "watching for" not in capsys.readouterr().out


def test_a_new_consult_is_told_the_known_topics(git_repo):
    llm = make_llm_runner(
        [
            "Which lookups dominate?\ntopic: set-membership",
            "What happens on the empty input?\ntopic: base-case",
            "Where does it recurse?\ntopic: base-case",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input("? list or set for the seen ids?")
    nav.handle_input("?! when does my recursion stop?")

    nav.handle_input("?! why does it overflow?")

    assert "topic" not in llm.inputs[0].lower()
    assert "Known topics: base-case, set-membership" in llm.inputs[2]


def test_a_running_consult_hears_of_new_topics_only_once_they_appear(git_repo):
    _local_tracker(git_repo)
    llm = make_llm_runner(
        [
            "Which lookups dominate?\ntopic: set-membership",
            "Think hashing.\ntopic: set-membership",
            "What happens on the empty input?\ntopic: base-case",
            "Where does it recurse?\ntopic: base-case",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("? list or set for the seen ids?")
    nav.handle_input("?")
    nav.handle_input("t -")
    nav.handle_input("? when does my recursion stop?")
    nav.handle_input(f"t {TICKET}")

    nav.handle_input("? and the dedupe?")

    assert "Known topics" not in llm.inputs[1]
    assert "Known topics: base-case, set-membership" in llm.inputs[3]


def test_an_answer_without_a_topic_line_is_shown_whole_and_counts_nothing(
    git_repo, capsys
):
    llm = make_llm_runner(
        ["Which lookups dominate?", "How often is it called?", "Then a set fits."]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input("? list or set for the seen ids?")
    nav.handle_input("?! is a dict overkill here?")
    nav.handle_input("?! why is the dedupe slow?")
    out = capsys.readouterr().out

    _navigator(git_repo, llm).greet()

    assert "Which lookups dominate?" in out
    assert "Then a set fits." in out
    assert "Known topics" not in llm.inputs[2]
    assert "watching for" not in capsys.readouterr().out


def test_a_topic_inside_an_existing_weakness_still_becomes_its_own(git_repo, capsys):
    review = git_repo / ".review"
    review.mkdir()
    (review / "weaknesses.md").write_text(
        "\n## foo.py:2 - does this recursion ever stop?\n\nRecurring since 2026-10-01.\n",
        encoding="utf-8",
    )
    llm = make_llm_runner(
        [
            "What is the smallest input?\ntopic: recursion",
            "What does each call shrink?\ntopic: recursion",
            "When does it return?\ntopic: recursion",
        ]
    )
    nav = _navigator(git_repo, llm)
    nav.handle_input("? why does my walk never end?")
    nav.handle_input("?! why does it overflow?")
    nav.handle_input("?! how deep does it go?")
    capsys.readouterr()

    _navigator(git_repo, llm).greet()

    assert (
        "watching for: foo.py:2 - does this recursion ever stop?, recursion"
        in capsys.readouterr().out
    )
