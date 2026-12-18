"""python -m evals: play the golden cases against the real Claude CLI,
grade them and compare with the previous run."""

import argparse
import json
import sys
import time
from pathlib import Path

import pairai
from evals.report import format_report
from evals.runner import load_case, run_case

HERE = Path(__file__).parent
GOLDEN = HERE / "golden"
FIXTURES = HERE / "fixtures"
RESULTS = HERE / "results"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m evals", description=__doc__)
    ap.add_argument("--case", action="append", help="only this case id (repeatable)")
    ap.add_argument("--tag", action="append", help="only cases with this tag")
    ap.add_argument("--lang", choices=["en", "de"], help="only this language")
    ap.add_argument("--runs", type=int, default=3, help="runs per case (default 3)")
    ap.add_argument("--judge-model", default="opus", help="model of the judge")
    args = ap.parse_args(argv)
    # Judge reasons quote what the Driver typed (umlauts, arrows): a report
    # redirected to a file would otherwise be written in the locale's
    # encoding (cp1252 on Windows) and fail after every case has run.
    sys.stdout.reconfigure(encoding="utf-8")

    cases = [load_case(p) for p in sorted(GOLDEN.glob("*.yaml"))]
    if args.case:
        cases = [c for c in cases if c["id"] in args.case]
    if args.tag:
        cases = [c for c in cases if set(args.tag) & set(c.get("tags", []))]
    plays = [
        (case, lang)
        for case in cases
        for lang in case["langs"]
        if args.lang in (None, lang)
    ]
    if not plays:
        sys.exit("no golden case matches")
    _check_cli(args.judge_model)

    results = []
    for case, lang in plays:
        print(f"{case['id']}-{lang} {case['name']} ...", file=sys.stderr, flush=True)
        results.append(
            run_case(
                case,
                lang,
                fixtures=FIXTURES,
                runs=args.runs,
                judge_model=args.judge_model,
            )
        )

    previous = _latest_results()
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(format_report(results, previous=previous))
    print(f"\nresults: {path}")


def _check_cli(model):
    """Stop before spending anything when the claude CLI can't answer (not
    installed, login expired): otherwise every run fails the same way."""
    code, out, err = pairai.run(
        ["claude", "-p", "--tools", "", "--model", model],
        timeout=120,
        input="Reply with OK.",
    )
    if code != 0:
        sys.exit(f"claude CLI not usable: {pairai.failure_detail(code, out, err)}")


def _latest_results():
    """Each case's most recent earlier result, so a run filtered with
    --case or --tag never hides the others from the next comparison; None
    before the first run."""
    files = sorted(RESULTS.glob("*.json")) if RESULTS.is_dir() else []
    if not files:
        return None
    latest = {}
    for file in files:
        for result in json.loads(file.read_text(encoding="utf-8")):
            latest[result["id"]] = result
    return list(latest.values())


if __name__ == "__main__":
    main()
