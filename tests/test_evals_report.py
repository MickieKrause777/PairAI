"""The golden report: pass rates per case and criterion, and what changed
against the previous run."""

import io
import sys

import evals.__main__ as cli
from evals.report import format_report


def a_run(passed, rule_ok=True, rubric_ok=True, reason=""):
    return {
        "passed": passed,
        "rules": {
            "no_code_block": {
                "ok": rule_ok,
                "detail": "" if rule_ok else "has a code block",
            }
        },
        "rubric": [
            {"criterion": "Says it returns 0.", "ok": rubric_ok, "reason": reason}
        ],
        "judge_raw": None,
    }


def a_case(case_id, runs):
    return {"id": case_id, "passed": sum(r["passed"] for r in runs) >= 2, "runs": runs}


def line_with(report, *parts):
    """The one report line that contains all `parts`."""
    (line,) = [l for l in report.splitlines() if all(p in l for p in parts)]
    return line


def test_the_report_gives_pass_rates_per_case_and_criterion():
    results = [
        a_case(
            "G05-en",
            [
                a_run(True),
                a_run(False, rubric_ok=False, reason="says None"),
                a_run(True),
            ],
        )
    ]

    report = format_report(results)

    assert "PASS" in line_with(report, "G05-en", "2/3")
    assert "3/3" in line_with(report, "no_code_block")
    assert "2/3" in line_with(report, "Says it returns 0.")


def test_the_report_shows_what_changed_against_the_previous_run():
    before = [
        a_case("G05-en", [a_run(False, rubric_ok=False)] * 2 + [a_run(True)]),
        a_case("G07-en", [a_run(True)] * 3),
    ]
    now = [
        a_case("G05-en", [a_run(True)] * 2 + [a_run(False, rubric_ok=False)]),
        a_case("G07-en", [a_run(True)] * 3),
        a_case("G13-de", [a_run(True)] * 3),
    ]

    report = format_report(now, previous=before)

    assert "was 1/3" in line_with(report, "G05-en", "2/3")
    assert "was 1/3" in line_with(report, "Says it returns 0.", "2/3")
    assert "was" not in line_with(report, "G07-en")  # unchanged
    assert "new" in line_with(report, "G13-de")


def test_the_report_says_why_runs_failed():
    unreadable = a_run(False)
    unreadable["rubric"][0].update(ok=False, reason="the judge gave no verdict")
    unreadable["judge_raw"] = "Looks fine overall."
    results = [
        a_case(
            "G02-de",
            [
                a_run(False, rubric_ok=False, reason="asks another question"),
                a_run(False, rule_ok=False),
                {"passed": False, "error": "RuntimeError: cannot start in mode 'fast'"},
                unreadable,
            ],
        )
    ]

    report = format_report(results)

    assert "run 1" in line_with(report, "asks another question")
    assert "run 2" in line_with(report, "has a code block")
    assert "run 3" in line_with(report, "cannot start in mode 'fast'")
    assert "run 4" in line_with(report, "Looks fine overall.")
    assert "0/4" in line_with(report, "G02-de")


def test_the_report_prints_into_a_file_whose_encoding_lacks_its_characters(
    tmp_path, monkeypatch
):
    """`python -m evals > report.txt` on Windows writes cp1252, and judge
    reasons quote arrows and umlauts the Driver typed."""
    monkeypatch.setattr(cli, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(cli, "_check_cli", lambda model: None)
    monkeypatch.setattr(
        cli,
        "run_case",
        lambda case, lang, **kw: a_case(
            f"{case['id']}-{lang}",
            [a_run(False, rubric_ok=False, reason="kaputtes Profil → 78")] * 3,
        ),
    )
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", out)

    cli.main(["--case", "G02", "--lang", "en", "--runs", "3"])

    out.flush()
    assert "kaputtes Profil → 78" in raw.getvalue().decode("utf-8")
