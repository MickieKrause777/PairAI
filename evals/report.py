"""The golden report: pass rates per case and per criterion, and what
changed against the previous run."""


def format_report(results, previous=None):
    before = {case["id"]: case for case in previous or []}
    lines = []
    for case in results:
        runs = case["runs"]
        passed = _passed(runs)
        verdict = "PASS" if case["passed"] else "FAIL"
        old = before.get(case["id"])
        change = (
            " (new)"
            if previous is not None and old is None
            else _change(passed, _passed(old["runs"]) if old else None, len(runs))
        )
        lines.append(f"{case['id']}  {verdict}  {passed}/{len(runs)} runs{change}")
        old_counts = _criteria(old["runs"]) if old else {}
        for name, count in _criteria(runs).items():
            change = _change(
                count, old_counts.get(name), len(old["runs"]) if old else 0
            )
            lines.append(f"  {name}  {count}/{len(runs)}{change}")
        lines += _failures(runs)
    return "\n".join(lines)


def _failures(runs):
    """One line per reason a run failed: its error, a failed rule with its
    detail, an unreadable judge answer or a failed criterion with the
    judge's reason."""
    lines = []
    for n, run in enumerate(runs, 1):
        if run.get("error"):
            lines.append(f"    run {n}: error: {run['error']}")
        for name, rule in run.get("rules", {}).items():
            if not rule["ok"]:
                lines.append(f"    run {n}: rule {name}: {rule['detail']}")
        if run.get("judge_raw") is not None:
            raw = " ".join(run["judge_raw"].split())
            lines.append(f"    run {n}: unreadable judge answer: {raw}")
        for i, item in enumerate(run.get("rubric", []), 1):
            if not item["ok"]:
                lines.append(f"    run {n}: rubric {i}: {item['reason']}")
    return lines


def _passed(runs):
    return sum(1 for r in runs if r["passed"])


def _change(now, then, of):
    """' (was 1/3)' when the count moved, '' when it didn't or is new."""
    if then is None or then == now:
        return ""
    return f" (was {then}/{of})"


def _criteria(runs):
    """How many runs met each rule and rubric criterion, in case order."""
    counts = {}
    for run in runs:
        for name, rule in run.get("rules", {}).items():
            key = f"rule {name}"
            counts[key] = counts.get(key, 0) + rule["ok"]
        for i, item in enumerate(run.get("rubric", []), 1):
            key = f"rubric {i}: {item['criterion']}"
            counts[key] = counts.get(key, 0) + item["ok"]
    return counts
