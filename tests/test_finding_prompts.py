"""In `learn` a Finding points at a spot and asks; it never hands over the
diagnosis. The rule lives in the default review prompts, which Nudge and Ask
share."""

import pytest

import pairai
from tests.test_reply import make_llm_runner

PROMPT_PARTS = {
    "en": [
        "Each point is the spot plus one question that leads the Driver to the problem",
        "Never state the diagnosis or the fix",
        "not what is wrong there, not what it causes and not what to do instead",
        '("the Ticket asks for X - what does this line do in that case?")',
        'never join a second one to it with "and"',
        "[severity] file:line — your question (one sentence)",
    ],
    "de": [
        "Jeder Punkt ist die Stelle plus eine Frage, die den Driver zum Problem fuehrt",
        "Nenne nie die Diagnose oder die Loesung",
        "nicht was dort falsch ist, nicht was daraus folgt und nicht was stattdessen zu tun waere",
        '("Das Ticket verlangt X - was macht diese Zeile in dem Fall?")',
        'Haeng nie mit "und" eine zweite an',
        "[schweregrad] datei:zeile — deine Frage (ein Satz)",
    ],
}


@pytest.mark.parametrize(
    "lang, part",
    [(lang, part) for lang, parts in PROMPT_PARTS.items() for part in parts],
)
def test_the_review_prompt_carries_the_point_rather_than_tell_rule(lang, part):
    # Whitespace aside: where the prompt wraps its lines carries no meaning.
    assert part in " ".join(pairai.SYSTEM_PROMPTS[lang]["default"].split())


@pytest.mark.parametrize("line", ["", "a"])  # an Ask, and a flagged one
def test_a_review_gets_touched_files_with_line_numbers(git_repo, line):
    # A Finding is its spot: without numbers the model cites lines off by one.
    (git_repo / "foo.py").write_text(
        "def foo():\n    x = 2\n    return x\n", encoding="utf-8"
    )
    llm = make_llm_runner(["SKIP"])
    nav = pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm)

    nav.handle_input(line)

    assert "1: def foo():\n2:     x = 2\n3:     return x" in llm.inputs[0]


FLAGGED_PARTS = {
    "en": [
        "Ask about the largest block of new code",
        "This is no review: report no bug, gap or mismatch",
        "The line is the question alone",
        "never join a second one to it",
        "[severity] file:line — your question (one sentence)",
    ],
    "de": [
        "Frag nach dem groessten Block neuen Codes",
        "Das ist kein Review: Melde keinen Fehler, keine Luecke und keine Abweichung",
        "Die Zeile ist nur die Frage",
        "haeng nie eine zweite an",
        "[schweregrad] datei:zeile — deine Frage (ein Satz)",
    ],
}


@pytest.mark.parametrize(
    "lang, part",
    [(lang, part) for lang, parts in FLAGGED_PARTS.items() for part in parts],
)
def test_the_understanding_check_prompt_probes_and_does_not_review(lang, part):
    assert part in " ".join(pairai.SYSTEM_PROMPTS[lang]["flagged"].split())
