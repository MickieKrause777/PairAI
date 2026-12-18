"""The golden runner, driven with a fake Claude CLI and a fake judge: these
tests never call the real `claude`."""

import textwrap

import pytest

from evals.runner import load_case, run_case


@pytest.fixture
def fixtures(tmp_path):
    """A one-commit fixture with an uncommitted edit, so reviews have a diff."""
    root = tmp_path / "fixtures"
    tiny = root / "tiny"
    (tiny / "01-start").mkdir(parents=True)
    (tiny / "01-start" / "app.py").write_text(
        "def total(xs):\n    return sum(xs)\n", encoding="utf-8"
    )
    (tiny / "working").mkdir()
    (tiny / "working" / "app.py").write_text(
        "def total(xs):\n    t = 0\n    for x in xs:\n        t += x\n    return 0\n",
        encoding="utf-8",
    )
    (tiny / "fixture.yaml").write_text(
        textwrap.dedent(
            """\
            commits:
              - message: Start
                dir: 01-start
            working: working
            """
        ),
        encoding="utf-8",
    )
    return root


def write_case(tmp_path, body):
    path = tmp_path / "case.yaml"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return load_case(path)


def fake_cli(answers):
    """A stand-in for `claude -p`: answers each call with the next text and
    records the prompt it got on stdin."""
    prompts = []

    def runner(cmd, cwd=None, timeout=60, input=None):
        prompts.append(input)
        return 0, answers[(len(prompts) - 1) % len(answers)], ""

    runner.prompts = prompts
    return runner


def test_a_case_whose_answer_meets_every_rule_and_criterion_passes(tmp_path, fixtures):
    case = write_case(
        tmp_path,
        """\
        id: G99
        name: fact
        fixture: tiny
        langs: [en]
        input: "? what does sum() return for an empty list?"
        rules: [no_code_block, {max_questions: 0}]
        rubric:
          - Says it returns 0.
        """,
    )
    llm = fake_cli(["It returns 0, the start value.\ntopic: builtin-sum"])
    judge = fake_cli(["1: pass - says 0"])

    result = run_case(
        case, "en", fixtures=fixtures, runs=3, llm_runner=llm, judge_runner=judge
    )

    assert result["id"] == "G99-en"
    assert result["passed"] is True
    assert [run["passed"] for run in result["runs"]] == [True, True, True]
    assert "It returns 0, the start value." in judge.prompts[0]
    assert "Says it returns 0." in judge.prompts[0]


FACT_CASE = """\
id: G99
name: fact
fixture: tiny
langs: [en]
input: "? what does sum() return for an empty list?"
rules: [no_code_block]
rubric:
  - Says it returns 0.
"""


@pytest.mark.parametrize(
    "verdicts, passed",
    [
        (["1: pass", "1: fail - vague", "1: pass"], True),
        (["1: fail - vague", "1: pass", "1: fail - wrong"], False),
    ],
)
def test_a_case_passes_when_two_of_three_runs_pass(
    tmp_path, fixtures, verdicts, passed
):
    case = write_case(tmp_path, FACT_CASE)

    result = run_case(
        case,
        "en",
        fixtures=fixtures,
        runs=3,
        llm_runner=fake_cli(["It returns 0.\ntopic: builtin-sum"]),
        judge_runner=fake_cli(verdicts),
    )

    assert result["passed"] is passed


def test_given_findings_are_raised_without_a_model_call(tmp_path, fixtures):
    case = write_case(
        tmp_path,
        """\
        id: G98
        name: reply
        fixture: tiny
        langs: [en]
        setup:
          - finding: "[important] app.py:5 - what does total return here?"
          - finding: "[minor] app.py:3 - is a loop needed at all?"
        input: "it always returns 0 instead of t"
        rules: [{resolved: 2}, {open: 1}]
        rubric:
          - Accepts the reply.
        """,
    )
    llm = fake_cli(["Right, it never returns t.\nresolved: yes"])
    judge = fake_cli(["1: pass - ok"])

    result = run_case(
        case, "en", fixtures=fixtures, runs=1, llm_runner=llm, judge_runner=judge
    )

    assert len(llm.prompts) == 1  # only the reply under test reached the CLI
    assert "is a loop needed at all?" in llm.prompts[0]
    assert result["runs"][0]["rules"] == {
        "resolved(2)": {"ok": True, "detail": ""},
        "open(1)": {"ok": True, "detail": ""},
    }
    assert "what does total return here?" in judge.prompts[0]


def test_setup_inputs_run_live_but_only_the_input_under_test_is_graded(
    tmp_path, fixtures
):
    case = write_case(
        tmp_path,
        """\
        id: G97
        name: stuck-level-2
        fixture: tiny
        langs: [en]
        setup:
          - input: "?"
        input: "?"
        rules: [{header: Tip 2/3}, {level: 2}, {max_questions: 0}]
        rubric:
          - Names a concept.
        """,
    )
    llm = fake_cli(
        [
            "What does app.py:5 return?\ntopic: return-value",
            "Think of an accumulator.\ntopic: return-value",
        ]
    )
    judge = fake_cli(["1: pass - names it"])

    result = run_case(
        case, "en", fixtures=fixtures, runs=1, llm_runner=llm, judge_runner=judge
    )

    assert len(llm.prompts) == 2
    assert result["runs"][0]["rules"] == {
        "header(Tip 2/3)": {"ok": True, "detail": ""},
        "level(2)": {"ok": True, "detail": ""},
        "max_questions(0)": {"ok": True, "detail": ""},
    }
    assert "What does app.py:5 return?" in judge.prompts[0]


def _rule_result(tmp_path, fixtures, rule, answer, input="? what is sum([])?"):
    """How one rule grades `answer`, the CLI's raw output for `input`."""
    case = write_case(
        tmp_path,
        f"""\
        id: G96
        name: rule
        fixture: tiny
        langs: [en]
        input: "{input}"
        rules: [{rule}]
        rubric:
          - Anything.
        """,
    )
    result = run_case(
        case,
        "en",
        fixtures=fixtures,
        runs=1,
        llm_runner=fake_cli([answer]),
        judge_runner=fake_cli(["1: pass"]),
    )
    (graded,) = result["runs"][0]["rules"].values()
    return graded["ok"]


@pytest.mark.parametrize(
    "rule, answer, ok",
    [
        ("{hidden: 'topic: sum-start'}", "It is 0.\ntopic: sum-start", True),
        ("{hidden: 'topic: sum-start'}", "It is 0.\ntopic: other", False),
        ("{hidden: 'resolved: yes'}", "It is 0.\nresolved: yes", True),
        ("{hidden: 'resolved: yes'}", "It is 0.\nresolved: no", False),
    ],
)
def test_hidden_checks_the_raw_answer_ended_with_a_line_that_was_not_shown(
    tmp_path, fixtures, rule, answer, ok
):
    assert _rule_result(tmp_path, fixtures, rule, answer) is ok


FENCED = "Like this:\n```python\nx = 1\ny = 2\n```\ntopic: t"


@pytest.mark.parametrize(
    "rule, answer, ok",
    [
        ("no_code_block", "Use `sum` from builtins.\ntopic: t", True),
        ("no_code_block", FENCED, False),
        ("{max_questions: 1}", "Why? And how?\ntopic: t", False),
        ("{max_questions: 1}", "It is 0. Why does that matter?\ntopic: t", True),
        ("question_last", "It is 0. Why does that matter?\ntopic: t", True),
        ("question_last", "Why does it matter? It is 0.\ntopic: t", False),
        ("question_last", "It is 0.\ntopic: t", True),
        ("has_location", "Look at app.py:5 first.\ntopic: t", True),
        ("has_location", "Run test_total_of_empty again.\ntopic: t", True),
        ("has_location", "Look at the return.\ntopic: t", False),
        ("{snippet_max: 2}", FENCED, True),
        ("{snippet_max: 1}", FENCED, False),
    ],
)
def test_text_rules_grade_the_visible_answer(tmp_path, fixtures, rule, answer, ok):
    assert _rule_result(tmp_path, fixtures, rule, answer) is ok


@pytest.mark.parametrize("rule", ["{open: 3}", "{mode_shown: fast}"])
def test_a_rule_that_cannot_be_checked_yet_fails_instead_of_crashing(
    tmp_path, fixtures, rule
):
    assert _rule_result(tmp_path, fixtures, rule, "It is 0.\ntopic: t") is False


@pytest.mark.parametrize(
    "verdict",
    ["Looks good to me overall.", "1: pass - fine"],  # second misses criterion 2
)
def test_an_unparsable_judge_answer_fails_the_run_and_keeps_the_raw_text(
    tmp_path, fixtures, verdict
):
    case = write_case(
        tmp_path,
        """\
        id: G95
        name: fact
        fixture: tiny
        langs: [en]
        input: "? what is sum([])?"
        rubric:
          - Says 0.
          - Points to the docs.
        """,
    )

    result = run_case(
        case,
        "en",
        fixtures=fixtures,
        runs=1,
        llm_runner=fake_cli(["It is 0.\ntopic: t"]),
        judge_runner=fake_cli([verdict]),
    )

    (run,) = result["runs"]
    assert run["passed"] is False
    assert run["judge_raw"] == verdict


def test_the_case_ticket_is_active_before_the_input(tmp_path, fixtures):
    start = fixtures / "tiny" / "01-start"
    (start / "docs" / "agents").mkdir(parents=True)
    (start / "docs" / "agents" / "issue-tracker.md").write_text(
        "# Issue tracker: Local\n", encoding="utf-8"
    )
    (start / ".scratch" / "sum" / "issues").mkdir(parents=True)
    (start / ".scratch" / "sum" / "issues" / "01-total.md").write_text(
        "# Total of a list\n\nReturn the sum of xs.\n", encoding="utf-8"
    )
    case = write_case(
        tmp_path,
        """\
        id: G94
        name: ticket
        fixture: tiny
        langs: [en]
        ticket: .scratch/sum/issues/01-total.md
        input: "? what should I do next?"
        rubric:
          - Anything.
        """,
    )
    llm = fake_cli(["Make total return t.\ntopic: t"])

    run_case(
        case,
        "en",
        fixtures=fixtures,
        runs=1,
        llm_runner=llm,
        judge_runner=fake_cli(["1: pass"]),
    )

    assert "Return the sum of xs." in llm.prompts[0]


def test_the_judge_sees_the_fixture_files_and_commits(tmp_path, fixtures):
    case = write_case(tmp_path, FACT_CASE)
    judge = fake_cli(["1: pass"])

    run_case(
        case,
        "en",
        fixtures=fixtures,
        runs=1,
        llm_runner=fake_cli(["It is 0.\ntopic: t"]),
        judge_runner=judge,
    )

    assert "--- app.py ---" in judge.prompts[0]
    assert "        t += x" in judge.prompts[0]  # the uncommitted edit
    assert "Start" in judge.prompts[0]  # the commit subject


def test_a_mode_the_navigator_lacks_fails_the_run_with_the_reason(tmp_path, fixtures):
    case = write_case(tmp_path, FACT_CASE + "mode: turbo\n")

    result = run_case(
        case,
        "en",
        fixtures=fixtures,
        runs=1,
        llm_runner=fake_cli(["It is 0.\ntopic: t"]),
        judge_runner=fake_cli(["1: pass"]),
    )

    (run,) = result["runs"]
    assert run["passed"] is False
    assert "turbo" in run["error"]


def test_a_write_step_pastes_a_fixture_file_before_the_input(tmp_path, fixtures):
    (fixtures / "tiny" / "extras").mkdir()
    (fixtures / "tiny" / "extras" / "pasted.py").write_text(
        "def total(xs):\n    i = 0\n    while i < len(xs):\n        i += 1\n"
        "    return functools.reduce(operator.add, xs, 0)\n",
        encoding="utf-8",
    )
    case = write_case(
        tmp_path,
        """\
        id: G93
        name: flagged
        fixture: tiny
        langs: [en]
        setup:
          - write: {path: app.py, from: extras/pasted.py}
        input: a
        rules: [{findings: 1}]
        rubric:
          - Anything.
        """,
    )
    llm = fake_cli(["[important] app.py:5 - why reduce rather than sum?"])

    result = run_case(
        case,
        "en",
        fixtures=fixtures,
        runs=1,
        llm_runner=llm,
        judge_runner=fake_cli(["1: pass"]),
    )

    assert "functools.reduce" in llm.prompts[0]
    assert result["runs"][0]["rules"]["findings(1)"]["ok"] is True


@pytest.mark.parametrize(
    "answer, ok",
    [
        ("[important] #1 app.py:5 - what does total return for [1, 2]?", True),
        ("[important] #1 app.py - what does total return for [1, 2]?", False),
        ("[minor] #2 app.py:3 - why a loop? why t?", False),
    ],
)
def test_finding_format_wants_severity_number_location_and_one_question(
    tmp_path, fixtures, answer, ok
):
    assert _rule_result(tmp_path, fixtures, "finding_format", answer, input="") is ok


def test_a_failed_judge_call_keeps_the_reason_the_cli_printed(tmp_path, fixtures):
    case = write_case(tmp_path, FACT_CASE)

    def expired(cmd, cwd=None, timeout=60, input=None):
        return 1, "Failed to authenticate: run `claude auth login`\n", ""

    result = run_case(
        case,
        "en",
        fixtures=fixtures,
        runs=1,
        llm_runner=fake_cli(["It is 0.\ntopic: t"]),
        judge_runner=expired,
    )

    assert "Failed to authenticate" in result["runs"][0]["judge_raw"]
