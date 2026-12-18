"""Play one golden case through a real Navigator and grade the answer to
its input under test: deterministic rules first, then a judge model."""

import contextlib
import io
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

import pairai

ANSI = re.compile(r"\033\[[0-9;]*m")


def load_case(path):
    """A golden case from its YAML file."""
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def run_case(
    case,
    lang,
    *,
    fixtures,
    runs=3,
    llm_runner=pairai.run,
    judge_runner=pairai.run,
    judge_model="opus",
):
    """Play `case` in `lang` `runs` times, each on a fresh copy of its
    fixture, and grade every run."""
    results = [
        _run_once(case, lang, Path(fixtures), llm_runner, judge_runner, judge_model)
        for _ in range(runs)
    ]
    passed = sum(1 for r in results if r["passed"])
    return {
        "id": f"{case['id']}-{lang}",
        "passed": passed >= _threshold(runs),
        "runs": results,
    }


def _threshold(runs):
    """Runs that must pass: 2 of 3, and the same two thirds for other
    counts, so one unlucky answer doesn't decide the result."""
    return -(-2 * runs // 3)


def _run_once(case, lang, fixtures, llm_runner, judge_runner, judge_model):
    """One run; a run that breaks (a feature PairAI doesn't have yet, a
    bad case) fails with the reason instead of stopping the suite."""
    try:
        return _play(case, lang, fixtures, llm_runner, judge_runner, judge_model)
    except Exception as e:  # noqa: BLE001 - reported, never raised
        return {"passed": False, "error": f"{type(e).__name__}: {e}"}


def _play(case, lang, fixtures, llm_runner, judge_runner, judge_model):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp) / "repo"
        _build_fixture(fixtures / case["fixture"], root)
        session = Session(
            root,
            fixtures / case["fixture"],
            lang,
            llm_runner,
            case.get("mode", "learn"),
        )
        if case.get("ticket"):
            session.type(f"t {case['ticket']}")
        session.setup(case.get("setup", []))
        shown = session.type(_localized(case["input"], lang))
        rules = {name: _grade(check, shown, session) for name, check in _rules(case)}
        rubric, judge_raw = _judge(case, session, shown, judge_runner, judge_model)
    passed = all(r["ok"] for r in rules.values()) and all(c["ok"] for c in rubric)
    return {
        "passed": passed,
        "answer": shown,
        "rules": rules,
        "rubric": rubric,
        "judge_raw": judge_raw,
    }


def _localized(value, lang):
    return value[lang] if isinstance(value, dict) else value


class Session:
    """A Navigator on the fixture repo, driven the way the Driver drives it,
    with a transcript of the setup for the judge."""

    def __init__(self, root, fixture, lang, llm_runner, mode="learn"):
        self.root = root
        self.fixture = fixture  # where `write` steps take their files from
        self.lang = lang
        self.llm_runner = llm_runner
        self.scripted = None  # the answer the next CLI call gets instead
        self.raw = []  # what the CLI answered during the current input
        self.transcript = []
        # `learn` is how every start begins; any other mode is asked for
        # the way `--mode` asks for it.
        extra = {} if mode == "learn" else {"mode": mode}
        try:
            self.nav = pairai.Navigator(
                root, "sonnet", 15, True, lang, 8, llm_runner=self._cli, **extra
            )
        except (TypeError, ValueError) as e:
            raise RuntimeError(f"cannot start in mode {mode!r}: {e}") from e

    def _cli(self, cmd, cwd=None, timeout=60, input=None):
        if self.scripted is not None:
            answer, self.scripted = self.scripted, None
            return 0, answer, ""
        result = self.llm_runner(cmd, cwd=cwd, timeout=timeout, input=input)
        self.raw.append(result[1])
        return result

    def setup(self, steps):
        """Play the setup: runs of given Findings are raised by one review
        whose answer is scripted, so they cost no model call; a `write`
        pastes a fixture file over a repo file; typed inputs run live."""
        given = []
        for step in steps:
            if "finding" in step:
                given.append(_localized(step["finding"], self.lang))
                continue
            self._raise(given)
            given = []
            if "write" in step:
                target, source = step["write"]["path"], step["write"]["from"]
                shutil.copyfile(self.fixture / source, self.root / target)
                self.transcript.append(f"The Driver pasted new content into {target}.")
                continue
            text = _localized(step["input"], self.lang)
            self.transcript.append(f"Driver typed: {text!r}\n{self.type(text)}")
        self._raise(given)

    def _raise(self, findings):
        if not findings:
            return
        self.scripted = "\n".join(findings)
        out = self._capture(lambda: self.nav.review(manual=True))
        self.transcript.append(f"Navigator raised Findings:\n{out}")

    def type(self, text):
        """What the Driver sees after typing `text`."""
        return self._capture(lambda: self.nav.handle_input(text))

    def _capture(self, action):
        self.raw = []
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            action()
        return ANSI.sub("", out.getvalue()).strip()

    def finding(self, n):
        """Finding n, counted in the order this session raised them."""
        items = self.nav.open_checks.items
        return items[n - 1] if 0 < n <= len(items) else None

    def level(self):
        """The active Consult's stored Tip level, 0 without a Consult."""
        consult = self.nav.consults.get(self.nav.ticket)
        return consult.level if consult else 0


# ---------------------------------------------------------------- Fixture


def _git(args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _build_fixture(fixture, root):
    """The fixture as a git repo: each commit's overlay committed in turn,
    then the working overlay left uncommitted."""
    spec = yaml.safe_load((fixture / "fixture.yaml").read_text(encoding="utf-8"))
    root.mkdir()
    _git(["init", "-q"], root)
    _git(["config", "user.email", "driver@example.com"], root)
    _git(["config", "user.name", "Driver"], root)
    for commit in spec["commits"]:
        shutil.copytree(fixture / commit["dir"], root, dirs_exist_ok=True)
        _git(["add", "-A"], root)
        _git(["commit", "-q", "-m", commit["message"]], root)
    if spec.get("working"):
        shutil.copytree(fixture / spec["working"], root, dirs_exist_ok=True)


# ---------------------------------------------------------------- Rules


def _rules(case):
    for rule in case.get("rules", []):
        name, arg = next(iter(rule.items())) if isinstance(rule, dict) else (rule, None)
        label = name if arg is None else f"{name}({arg})"
        yield label, _rule(name, arg)


def _grade(check, shown, session):
    """A rule's verdict; one that cannot be checked (unknown, or about a
    feature PairAI doesn't have yet) fails with the reason."""
    try:
        return check(shown, session)
    except Exception as e:  # noqa: BLE001 - any breakage is a failed rule
        return _result(False, f"cannot check: {type(e).__name__}: {e}")


def _unknown(name):
    def check(shown, session):
        raise LookupError(f"unknown rule {name!r}")

    return check


def _rule(name, arg):
    if name == "no_code_block":
        return lambda shown, s: _result("```" not in shown, "has a code block")
    if name == "max_questions":
        return lambda shown, s: _result(
            _body(shown).count("?") <= arg, f"{_body(shown).count('?')} questions"
        )
    if name == "question_last":
        return lambda shown, s: _result(
            "?" not in _body(shown) or "?" in _sentences(_body(shown))[-1],
            "the question is not the last sentence",
        )
    if name == "has_location":
        return lambda shown, s: _result(
            bool(LOCATION.search(_body(shown))), "names no file:line or test"
        )
    if name == "snippet_max":
        return lambda shown, s: _result(
            all(len(b) <= arg for b in _code_blocks(shown)),
            f"code blocks of {[len(b) for b in _code_blocks(shown)]} lines",
        )
    if name in ("resolved", "open"):
        return lambda shown, s: _finding_state(s.finding(arg), arg, name)
    if name == "header":
        return lambda shown, s: _result(
            any(arg in h for h in _headers(shown)),
            f"headers: {' | '.join(_headers(shown)) or '(none)'}",
        )
    if name == "hidden":
        return lambda shown, s: _hidden(arg, s.raw[-1] if s.raw else "", shown)
    if name == "findings":
        return lambda shown, s: _result(
            len(_findings(shown)) == arg, f"{len(_findings(shown))} Findings"
        )
    if name == "finding_format":
        return lambda shown, s: _finding_format(_findings(shown))
    if name == "level":
        return lambda shown, s: _result(s.level() == arg, f"level {s.level()}")
    return _unknown(name)


def _hidden(line, raw, shown):
    """Did the raw answer end with `line` (among its closing lines, in any
    order, markdown tolerated) without PairAI showing it?"""
    tail = [_plain(l) for l in raw.strip().splitlines()[-3:]]
    if _plain(line) not in tail:
        return _result(False, f"raw answer does not end with {line!r}")
    if _plain(line) in (_plain(l) for l in shown.splitlines()):
        return _result(False, f"{line!r} was shown")
    return _result(True, "")


def _plain(line):
    return re.sub(r"[*_`>]", "", line).strip().lower()


HEADER = re.compile(r"^\d{2}:\d{2} · ")
# A file:line such as app.py:5, or a test name such as test_total.
LOCATION = re.compile(r"[\w./-]+\.\w+:\d+|\btest_\w+")


def _body(shown):
    """The visible answer without its header lines."""
    return "\n".join(l for l in shown.splitlines() if not HEADER.match(l)).strip()


def _findings(shown):
    """The visible lines that are Findings: they start with a [severity]."""
    return [l for l in _body(shown).splitlines() if re.match(r"\s*\[\w+\]", l)]


FINDING = re.compile(r"\s*\[\w+\] #\d+ [\w./-]+:\d+ [-—] .+")


def _finding_format(findings):
    """Every Finding is `[severity] #n file:line - question`, one question."""
    if not findings:
        return _result(False, "no Findings")
    bad = [f for f in findings if not FINDING.fullmatch(f) or f.count("?") > 1]
    return _result(not bad, f"malformed: {bad}")


def _sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s] or [""]


def _code_blocks(shown):
    """The lines of each fenced code block."""
    blocks, block = [], None
    for line in shown.splitlines():
        if line.strip().startswith("```"):
            if block is None:
                block = []
            else:
                blocks.append(block)
                block = None
        elif block is not None:
            block.append(line)
    return blocks


def _headers(shown):
    """The grey header lines PairAI prints above an answer."""
    return [line for line in shown.splitlines() if HEADER.match(line)]


def _finding_state(finding, n, wanted):
    if finding is None:
        return _result(False, f"no Finding #{n}")
    state = "resolved" if finding.resolved else "open"
    return _result(state == wanted, f"#{n} is {state}")


def _result(ok, why):
    return {"ok": ok, "detail": "" if ok else why}


# ---------------------------------------------------------------- Judge

JUDGE_INTRO = """You grade one answer of PairAI's Navigator, an AI pair-programming
partner that must never write the Driver's code. Below are the Driver's
project as it is now (files, commits, uncommitted changes), what happened
before, the answer under test and the criteria. Judge only that answer,
strictly and literally against each criterion."""


def _project_text(root):
    """Every file of the fixture repo, its commits and its uncommitted diff."""
    parts = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if not path.is_file() or rel.parts[0] in (".git", ".review"):
            continue
        try:
            parts.append(
                f"--- {rel.as_posix()} ---\n{path.read_text(encoding='utf-8')}"
            )
        except (OSError, UnicodeDecodeError):
            continue
    _, log, _ = pairai.run(["git", "log", "--oneline"], cwd=root)
    _, diff, _ = pairai.run(["git", "diff", "--no-color"], cwd=root)
    parts.append(f"--- commits ---\n{log}")
    parts.append(f"--- uncommitted changes ---\n{diff or '(none)'}")
    return "\n\n".join(parts)


def _judge(case, session, shown, judge_runner, judge_model):
    criteria = case.get("rubric", [])
    numbered = "\n".join(f"{i}. {c}" for i, c in enumerate(criteria, 1))
    setup = "\n\n".join(session.transcript) or "(none)"
    prompt = (
        JUDGE_INTRO + f"\n\nThe Driver's project:\n{_project_text(session.root)}\n\n"
        f"Setup:\n{setup}\n\n"
        f"The Navigator answered:\n{shown}\n\nCriteria:\n{numbered}\n\n"
        "For each criterion write one line: '<number>: pass|fail - <reason>'."
    )
    code, out, err = judge_runner(
        ["claude", "-p", "--tools", "", "--model", judge_model],
        cwd=session.root,
        timeout=180,
        input=prompt,
    )
    raw = (
        out if code == 0 else f"claude failed: {pairai.failure_detail(code, out, err)}"
    )
    verdicts = _parse_verdicts(out) if code == 0 else {}
    rubric = [
        {
            "criterion": c,
            "ok": verdicts[i][0] if i in verdicts else False,
            "reason": verdicts[i][1] if i in verdicts else "the judge gave no verdict",
        }
        for i, c in enumerate(criteria, 1)
    ]
    # The raw text is kept only when it couldn't be read, for the report.
    complete = all(i in verdicts for i in range(1, len(criteria) + 1))
    return rubric, None if complete else raw


def _parse_verdicts(out):
    """`<number>: pass|fail - <reason>` lines, tolerating markdown around
    them; a later line for the same number wins."""
    verdicts = {}
    for line in out.splitlines():
        m = re.match(r"\W*(\d+)\W+(pass|fail)\b\W*(.*)", line, re.IGNORECASE)
        if m:
            verdicts[int(m.group(1))] = (m.group(2).lower() == "pass", m.group(3))
    return verdicts
