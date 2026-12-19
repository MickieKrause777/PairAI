"""Orientation, concepts and stronger Tips in the Consult, and finding the
way back after a long break."""

import json
import subprocess

import pytest

import pairai
from tests.test_local_tickets import TICKET, _local_tracker
from tests.test_reply import make_llm_runner

DAY = 24 * 60 * 60
BREAK = pairai.LONG_BREAK_DAYS * DAY
SUGGESTION = {
    "en": "(it has been a while - '? where was I?' catches you up)",
    "de": "(eine Weile her - '? wo war ich?' bringt dich wieder rein)",
}


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def _commit_time(repo):
    out = subprocess.run(
        ["git", "log", "-1", "--format=%ct"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return int(out)


def _commit(repo, message):
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", message],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _navigator(repo, llm, clock, lang="en"):
    return pairai.Navigator(
        repo, "sonnet", 15, True, lang, 8, llm_runner=llm, clock=clock
    )


def _banner(repo, clock, capsys, lang="en"):
    capsys.readouterr()
    _navigator(repo, make_llm_runner([]), clock, lang).greet()
    return capsys.readouterr().out


# ---------------------------------------------------------------- Prompts

PROMPT_PARTS = {
    "en": [
        "Orientation (",
        "why it is next (including why a test currently fails",
        "where to look (file:line, test name). Never how",
        "A question about existing code",
        "quote lines that already exist, with file:line",
        '"Where was I?"',
        "the Ticket in exactly one short sentence, the recent commits, the open",
        "Explain a named concept",
        "a documentation pointer",
        "no escalation",
        "Level 1: one concrete spot (file:line, test name or error message)",
        "Level 2: name the concept, technique, data structure or target complexity that unlocks the problem and explain it in two or three",
        "Level 3: describe in prose what has to change and in which order - but not how.",
        "something the Driver did not have",
        "At most one question, and it comes last",
        "say why",
        "At most 4-5 sentences",
    ],
    "de": [
        "Orientierung (",
        "warum es als Naechstes dran ist (auch warum ein Test gerade fehlschlaegt",
        "wo er hinschauen soll (datei:zeile, Testname). Nie das Wie",
        "Eine Frage zu vorhandenem Code",
        "vorhandene Zeilen mit datei:zeile zitieren",
        '"Wo war ich?"',
        "das Ticket in genau einem kurzen Satz, die letzten Commits, die offenen",
        "Ein benanntes Konzept erklaeren",
        "Verweis auf die Dokumentation",
        "keine Eskalation",
        "Stufe 1: eine konkrete Stelle (datei:zeile, Testname oder Fehlermeldung)",
        "Stufe 2: das Konzept, die Technik, die Datenstruktur oder die Zielkomplexitaet beim Namen nennen, die das Problem aufschliesst, und in zwei oder drei Saetzen erklaeren",
        "Stufe 3: in Prosa beschreiben, was sich aendern muss und in welcher Reihenfolge - aber nicht wie.",
        "etwas, das der Driver noch nicht hatte",
        "Hoechstens eine Frage, und sie kommt zuletzt",
        "sag warum",
        "Hoechstens 4-5 Saetze",
    ],
}


@pytest.mark.parametrize(
    "lang, part",
    [(lang, part) for lang, parts in PROMPT_PARTS.items() for part in parts],
)
def test_the_consult_prompt_carries_the_kind_or_rule(lang, part):
    # Whitespace aside: where the prompt wraps its lines carries no meaning.
    assert part in " ".join(pairai.SYSTEM_PROMPTS[lang]["consult"].split())


# ---------------------------------------------------------------- Where was I


def test_the_first_turn_carries_the_recent_commit_subjects(git_repo):
    for n in range(1, 6):
        _commit(git_repo, f"step {n}")
    llm = make_llm_runner(["You added five steps."])
    nav = _navigator(git_repo, llm, Clock(0))

    nav.handle_input("? where was I?")

    assert (
        "Recent commits (newest first):\n"
        "- step 5\n- step 4\n- step 3\n- step 2\n- step 1\n" in llm.inputs[0]
    )
    assert "initial" not in llm.inputs[0]


def test_commits_are_sent_again_only_once_there_is_a_new_one(git_repo):
    llm = make_llm_runner(["One.", "Two.", "Three."])
    nav = _navigator(git_repo, llm, Clock(0))
    nav.handle_input("? where was I?")

    nav.handle_input("? and then?")
    _commit(git_repo, "add the index")
    nav.handle_input("? where was I?")

    assert "Recent commits" not in llm.inputs[1]
    assert "- add the index" in llm.inputs[2]


def test_a_finding_set_aside_is_no_longer_reported_as_open(git_repo):
    (git_repo / "foo.py").write_text(
        "def foo():\n    return 1 if True else 2\n", encoding="utf-8"
    )
    llm = make_llm_runner(
        [
            "[important] foo.py:2 - why the conditional?\n[minor] foo.py:2 - why 2?",
            "A literal.",
            "Still one open.",
            "Nothing new.",
        ]
    )
    nav = _navigator(git_repo, llm, Clock(0))
    nav.handle_input("")
    nav.handle_input("? what is True?")
    nav.handle_input("#1 -")

    nav.handle_input("? where was I?")
    nav.handle_input("? and then?")

    assert "Open Findings are now only: #2\n" in llm.inputs[2]
    assert "Open Findings" not in llm.inputs[3]


# ---------------------------------------------------------------- Long break


@pytest.mark.parametrize("lang", ["en", "de"])
def test_the_banner_suggests_where_was_i_after_a_long_break_without_commits(
    git_repo, capsys, lang
):
    last = _commit_time(git_repo)

    assert SUGGESTION[lang] not in _banner(git_repo, Clock(last + BREAK), capsys, lang)
    assert SUGGESTION[lang] in _banner(git_repo, Clock(last + BREAK + 1), capsys, lang)


@pytest.mark.parametrize("turn_after_commit", [-30 * DAY, 30 * DAY])
def test_the_break_counts_from_the_later_of_commit_and_consult_turn(
    git_repo, capsys, turn_after_commit
):
    _local_tracker(git_repo)
    committed = _commit_time(git_repo)
    clock = Clock(committed + turn_after_commit)
    nav = _navigator(git_repo, make_llm_runner(["Where is the lookup?"]), clock)
    nav.handle_input(f"t {TICKET}")
    nav.handle_input("? where do I start?")
    last = max(committed, clock.now)

    assert SUGGESTION["en"] not in _banner(git_repo, Clock(last + BREAK), capsys)
    assert SUGGESTION["en"] in _banner(git_repo, Clock(last + BREAK + 1), capsys)


def test_a_refused_fourth_tip_still_counts_as_a_turn(git_repo, capsys):
    _local_tracker(git_repo)
    clock = Clock(_commit_time(git_repo))
    nav = _navigator(git_repo, make_llm_runner(["One.", "Two.", "Three."]), clock)
    nav.handle_input(f"t {TICKET}")
    for _ in range(3):
        nav.handle_input("?")
    clock.now += 30 * DAY

    nav.handle_input("?")

    assert SUGGESTION["en"] not in _banner(git_repo, Clock(clock.now + BREAK), capsys)


def test_a_consults_file_without_a_turn_time_still_loads(git_repo, capsys):
    _local_tracker(git_repo)
    stored = git_repo / ".review" / "consults.json"
    stored.parent.mkdir()
    stored.write_text(
        json.dumps({TICKET: {"session": "abc", "level": 2}}), encoding="utf-8"
    )
    (git_repo / ".review" / "ticket.json").write_text(
        json.dumps({"path": TICKET}), encoding="utf-8"
    )

    banner = _banner(git_repo, Clock(_commit_time(git_repo)), capsys)

    assert "Consult continues at Tip 2/3" in banner
    assert SUGGESTION["en"] not in banner


def test_a_repo_without_commits_gets_no_suggestion(tmp_path, capsys):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)

    assert SUGGESTION["en"] not in _banner(tmp_path, Clock(10**10), capsys)


def test_the_consult_gets_touched_files_with_line_numbers(git_repo):
    (git_repo / "foo.py").write_text(
        "def foo():\n    x = 2\n    return x\n", encoding="utf-8"
    )
    llm = make_llm_runner(["It returns x."])
    nav = _navigator(git_repo, llm, Clock(0))

    nav.handle_input("? what does foo return?")

    assert "1: def foo():\n2:     x = 2\n3:     return x" in llm.inputs[0]
