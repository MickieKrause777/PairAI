"""RichUI renders what the Navigator says: markdown, hanging indentation,
severity colours, highlighted code and the '#' list as a table. It is picked in
a terminal, PlainUI otherwise."""

import io

import pytest
from rich.console import Console

import pairai
from tests.test_reply import make_llm_runner

RED, YELLOW, CYAN = "\x1b[31m", "\x1b[33m", "\x1b[96m"
HEADER = ["10:42", "consult", "14 calls left"]


def make_ui(width=60):
    console = Console(
        file=io.StringIO(),
        width=width,
        record=True,
        force_terminal=True,
        color_system="standard",
        legacy_windows=False,
    )
    return pairai.RichUI(console)


def shown(ui, styles=False):
    text = ui.console.export_text(clear=False, styles=styles)
    return "\n".join(line.rstrip() for line in text.splitlines())


def test_markdown_shows_no_markup():
    ui = make_ui()

    ui.answer(HEADER, "Use a **set** here, see `in` in the docs.")

    assert "  Use a set here, see in in the docs." in shown(ui)


def test_wrapped_lines_are_indented():
    ui = make_ui(width=30)

    ui.answer(HEADER, "one two three four five six seven eight nine ten")

    body = [line for line in shown(ui).splitlines()[2:] if line]
    assert len(body) > 1
    assert all(line.startswith("  ") and len(line) <= 30 for line in body)


def test_a_wrapped_finding_hangs_under_its_first_line():
    ui = make_ui(width=30)

    ui.answer(HEADER, "[minor] #1 foo.py:2 - why is this conditional here at all?")

    first, *rest = [line for line in shown(ui).splitlines()[2:] if line]
    assert first.startswith("  [minor] #1")
    assert rest and all(line.startswith("    ") and line[4] != " " for line in rest)


@pytest.mark.parametrize(
    "severity, colour",
    [("blocker", RED), ("important", YELLOW), ("wichtig", YELLOW), ("klein", CYAN)],
)
def test_findings_keep_their_severity_colour(severity, colour):
    ui = make_ui()

    ui.answer(HEADER, f"[{severity}] #1 foo.py:2 - why?")

    assert f"{colour}[{severity}] #1" in shown(ui, styles=True)


def test_lines_of_an_answer_stay_separate_lines():
    ui = make_ui()

    ui.answer(HEADER, "first line\nsecond line")

    assert "  first line\n  second line" in shown(ui)


def test_python_names_and_angle_brackets_survive_markdown():
    ui = make_ui()

    ui.answer(HEADER, "Look at __init__ and list<int> in <module>, not `a<__b__`.")

    assert "__init__ and list<int> in <module>, not a<__b__." in shown(ui)


def test_a_link_shows_its_address():
    ui = make_ui()

    ui.answer(HEADER, "See [the docs](https://docs.python.org/3/).")

    assert "the docs (https://docs.python.org/3/)" in shown(ui)


def test_code_blocks_are_highlighted_and_keep_their_indentation():
    ui = make_ui()

    ui.answer(HEADER, "Like this:\n```python\ndef f():\n    return __name__\n```")

    assert "\n  def f():\n      return __name__" in shown(ui)
    assert "```" not in shown(ui)
    code = shown(ui, styles=True).split("Like this:")[1]
    keyword = code[: code.index("def")]
    assert keyword.rstrip().endswith("m")  # a colour code right before 'def'


def test_lint_output_is_shown_as_it_is():
    ui = make_ui(width=80)

    ui.answer(HEADER, 'a.py:1: error: "__main__" has no **x** <y>', verbatim=True)

    assert '  a.py:1: error: "__main__" has no **x** <y>' in shown(ui)


def test_the_header_stays_on_one_line():
    ui = make_ui(width=20)

    ui.answer(HEADER, "ok")

    assert [line for line in shown(ui).splitlines() if line][1] == "  ok"


def test_square_brackets_in_a_notice_are_not_read_as_markup():
    ui = make_ui()

    ui.notice("[error] claude: [bold]boom")

    assert "  [error] claude: [bold]boom" in shown(ui)


def test_the_banner_is_indented_under_its_title():
    ui = make_ui()

    ui.banner("Navigator running", "go.", ["/repo", "first\n  second"])

    assert shown(ui).startswith("Navigator running - go.\n  /repo\n  first\n  second\n")


def test_the_finding_list_is_an_aligned_table():
    ui = make_ui(width=70)
    entries = [
        pairai.OpenCheck("a", "a", "[blocker] foo.py:2 - why `x`?", False, number=1),
        pairai.OpenCheck(
            "b",
            "b",
            "[minor] pkg/module.py:10 - what happens when this list grows "
            "to a million entries?",
            False,
            number=12,
        ),
        pairai.OpenCheck("c", "c", "no tag, no spot", False, number=13),
    ]

    ui.findings(HEADER, entries)

    rows = [line for line in shown(ui).splitlines()[2:] if line]
    first, second = rows[0], rows[1]
    assert first.index("blocker") == second.index("minor")
    assert first.index("foo.py:2") == second.index("pkg/module.py:10")
    assert first.index("why x?") == second.index("what happens")
    # A wrapped question stays in its column.
    assert rows[2].startswith(" " * second.index("what happens"))
    assert "no tag, no spot" in shown(ui)
    assert RED in shown(ui, styles=True)


def test_hash_lists_findings_through_the_ui(git_repo):
    ui = make_ui(width=100)
    llm = make_llm_runner(["[minor] foo.py:2 - why the conditional?"])
    nav = pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm, ui=ui)
    (git_repo / "foo.py").write_text("def foo():\n    return 2\n", encoding="utf-8")

    nav.greet()
    nav.ask()
    nav.handle_input("#")

    text = shown(ui)
    assert "Navigator running" in text
    assert "[minor] #1 foo.py:2 - why the conditional?" in text
    assert "#1  minor  foo.py:2  why the conditional?" in text


def test_the_ui_follows_the_terminal(git_repo, monkeypatch):
    def nav():
        return pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8)

    assert isinstance(nav().ui, pairai.PlainUI)
    monkeypatch.setattr(pairai, "interactive", lambda: True)
    assert isinstance(nav().ui, pairai.RichUI)


@pytest.mark.parametrize(
    "text",
    [
        "glob *.py and tests/*.py",
        r"C:\Users\Maxi\.review\_tmp and \\server",
        "the _private_ name and __init__",
        "2**10 and 3**4",
        "[minor]: ignored?",
        "[note]: kept",
    ],
)
def test_literal_text_is_not_eaten_as_markup(text):
    ui = make_ui(width=80)

    ui.answer(HEADER, text)

    assert f"  {text}" in shown(ui)


@pytest.mark.parametrize(
    "block",
    [
        "~~~\ndef __init__(self) -> list<int>:\n~~~",
        "```\ndef __init__(self) -> list<int>:\n```",
        "    def __init__(self) -> list<int>:",
        "`def\n__init__(self) -> list<int>:`",
    ],
)
def test_code_is_never_escaped(block):
    ui = make_ui(width=80)

    ui.answer(HEADER, f"Like this:\n\n{block}")

    assert "__init__(self) -> list<int>:" in shown(ui)
    assert "\\" not in shown(ui)


@pytest.mark.parametrize(
    "line",
    [
        "1. [blocker] foo.py:2 - why?",
        "- **[blocker]** foo.py:2 - why?",
        "**#3** [blocker] foo.py:2 - why?",
        "#1 1. [blocker] foo.py:2 - why?",
    ],
)
def test_a_finding_keeps_its_colour_however_the_model_lists_it(line):
    ui = make_ui()

    ui.answer(HEADER, line)

    assert f"{RED}[blocker]" in shown(ui, styles=True)
    rows = [row for row in shown(ui).splitlines()[2:] if row]
    assert len(rows) == 1 and rows[0].startswith("  [blocker]")


def test_an_indented_line_under_a_finding_hangs_with_it():
    ui = make_ui()

    ui.answer(HEADER, "[minor] foo.py:2 - why?\n   and then?")

    assert "  [minor] foo.py:2 - why?\n    and then?" in shown(ui)


@pytest.mark.parametrize(
    "text, spot",
    [
        ("- **[important]** `src/a.py:10-20` \u2014 why?", "src/a.py:10-20"),
        ("[important] `pkg/__init__.py`:2 - why?", "pkg/__init__.py:2"),
        ("[important] `foo.py:2`: why?", "foo.py:2"),
    ],
)
def test_the_table_reads_a_marked_up_spot(text, spot):
    ui = make_ui(width=80)

    ui.findings(HEADER, [pairai.OpenCheck("a", "a", text, False, number=3)])

    assert f"  #3  important  {spot}  why?" in shown(ui)


def test_a_question_in_the_table_is_not_read_as_a_list():
    ui = make_ui(width=80)
    text = "[minor] foo.py:2 - 1. first?"

    ui.findings(HEADER, [pairai.OpenCheck("a", "a", text, False, number=1)])

    assert "  #1  minor  foo.py:2  1. first?" in shown(ui)


def test_a_narrow_terminal_lists_findings_as_lines():
    ui = make_ui(width=40)
    text = "[minor] pkg/__init__.py:2 - why is this here?"

    ui.findings(HEADER, [pairai.OpenCheck("a", "a", text, False, number=1)])

    assert "  [minor] #1 pkg/__init__.py:2" in shown(ui)
