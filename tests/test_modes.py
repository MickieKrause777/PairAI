"""The `learn` and `fast` Modes: how strict the Navigator is for one run."""

import sys

import pytest

import pairai
from tests.test_reply import make_llm_runner

FINDING = "[important] foo.py:2 - the else branch is dead code."
IDLE = 3600  # the real timer must not fire while a test runs


@pytest.fixture
def start(git_repo):
    """Start a Navigator on the repo; its timers are cancelled after."""
    started = []

    def _start(answers, **kwargs):
        llm = make_llm_runner(answers)
        lang = kwargs.pop("lang", "en")
        nav = pairai.Navigator(
            git_repo, "sonnet", 15, True, lang, IDLE, llm_runner=llm, **kwargs
        )
        started.append(nav)
        return nav, llm

    yield _start
    for nav in started:
        if nav.timer:
            nav.timer.cancel()


def _change(git_repo, lines=3):
    path = git_repo / "foo.py"
    body = "".join(f"    x{i} = {i}\n" for i in range(lines))
    path.write_text(f"def foo():\n{body}    return 1\n", encoding="utf-8")
    return path


def _system(cmd):
    return cmd[cmd.index("--append-system-prompt") + 1]


def test_every_start_is_learn_and_m_toggles_without_persisting(start, capsys):
    nav, _ = start([])
    assert nav.mode == "learn"
    nav.handle_input("m")
    assert nav.mode == "fast"
    assert "(mode: fast" in capsys.readouterr().out

    again, _ = start([])
    assert again.mode == "learn"

    nav.handle_input("m")
    assert nav.mode == "learn"
    assert "(mode: learn" in capsys.readouterr().out


def test_the_toggle_notice_is_localized(start, capsys):
    nav, _ = start([], lang="de")
    nav.handle_input("m")
    assert "(Modus: fast" in capsys.readouterr().out


@pytest.mark.parametrize("argv, mode", [([], "learn"), (["--mode", "fast"], "fast")])
def test_the_mode_flag_sets_the_starting_mode(
    git_repo, monkeypatch, capsys, argv, mode
):
    started = []

    class Observed(pairai.Navigator):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            started.append(self)

    monkeypatch.setattr(pairai, "Navigator", Observed)
    monkeypatch.setattr(pairai, "have", lambda tool: True)
    monkeypatch.setattr(sys, "argv", ["pairai", str(git_repo), *argv])
    monkeypatch.setattr("builtins.input", lambda: (_ for _ in ()).throw(EOFError))

    pairai.main()

    assert started[0].mode == mode
    banner = capsys.readouterr().out
    assert ("(mode: fast" in banner) == (mode == "fast")


def test_the_controls_line_names_m():
    for msg in pairai.MSG.values():
        assert "'m'" in msg["controls"]


@pytest.mark.parametrize("lang", ["en", "de"])
def test_prompts_carry_the_mode_line_and_fast_rules(git_repo, start, lang):
    nav, llm = start(["SKIP", "a.", "SKIP", "b."], lang=lang)
    _change(git_repo)
    nav.handle_input("")
    nav.handle_input("? why?")
    nav.handle_input("m")
    _change(git_repo, lines=4)
    nav.handle_input("")
    nav.handle_input("? and now?")

    for prompt, mode in zip(llm.inputs, ["learn", "learn", "fast", "fast"]):
        assert prompt.startswith(f"Mode: {mode}\n")
    learn_review, learn_consult, fast_review, fast_consult = map(_system, llm.calls)
    prompts = pairai.SYSTEM_PROMPTS[lang]
    assert learn_review == prompts["default"]
    assert learn_consult == prompts["consult"]
    assert fast_review != learn_review and fast_review.startswith(learn_review)
    assert fast_consult != learn_consult and fast_consult.startswith(learn_consult)
    assert "10" in fast_consult[len(learn_consult) :]  # the snippet limit
    # Tools are the same in both Modes.
    tools = [cmd[cmd.index("--tools") + 1] for cmd in llm.calls]
    assert tools == ["", pairai.CONSULT_TOOLS, "", pairai.CONSULT_TOOLS]


def test_in_fast_the_idle_timer_never_reviews_but_enter_and_a_do(git_repo, start):
    nav, llm = start([FINDING, "SKIP"], mode="fast")
    nav.schedule(_change(git_repo))

    nav.review()  # what the idle timer does
    assert llm.calls == []
    assert nav.budget.left() == 15

    nav.handle_input("")
    assert len(llm.calls) == 1

    _change(git_repo, lines=4)
    nav.handle_input("a")
    assert len(llm.calls) == 2


def test_changes_made_in_fast_get_their_nudge_back_in_learn(git_repo, start):
    nav, llm = start(["SKIP"], mode="fast")
    path = _change(git_repo)
    nav.schedule(path)
    nav.review()
    nav.timer.cancel()
    nav.timer = None

    nav.handle_input("m")

    assert nav.timer is not None
    nav.review()
    assert len(llm.calls) == 1


def test_a_nudge_still_running_when_fast_starts_is_dropped(git_repo, start, capsys):
    nav, _ = start([])

    def switch_while_reviewing(cmd, cwd=None, timeout=60, input=None):
        nav.handle_input("m")
        return 0, FINDING, ""

    nav.llm_runner = switch_while_reviewing
    path = _change(git_repo)
    nav.schedule(path)

    nav.review()

    assert nav.open_checks.open_items() == []
    assert "dead code" not in capsys.readouterr().out
    assert nav.pending == {path}


def test_in_fast_tips_go_2_then_3_then_refuse(start, capsys):
    nav, llm = start(["Concept.", "Order."], mode="fast")
    nav.handle_input("?")
    assert "Tip 2/3" in capsys.readouterr().out
    nav.handle_input("?")
    assert "Tip 3/3" in capsys.readouterr().out
    assert "level 2" in llm.inputs[0] and "level 3" in llm.inputs[1]

    nav.handle_input("?")
    nav.handle_input("?")

    assert capsys.readouterr().out.count("That was the last Tip") == 2
    assert len(llm.calls) == 2


def test_in_fast_asking_for_more_in_words_goes_above_level_2(start, capsys):
    nav, llm = start(["More.\nescalated"], mode="fast")

    nav.handle_input("? explain it in more detail")

    assert "Current Tip level: 2." in llm.inputs[0]
    assert "Tip 3/3" in capsys.readouterr().out


def test_in_fast_a_large_change_is_not_flagged_but_a_still_is(git_repo, start):
    nav, llm = start(["SKIP"] * 3, mode="fast")
    _change(git_repo)
    nav.handle_input("")
    _change(git_repo, lines=80)
    nav.handle_input("")
    _change(git_repo, lines=81)
    nav.handle_input("a")

    prompts = pairai.SYSTEM_PROMPTS["en"]
    assert not _system(llm.calls[1]).startswith(prompts["flagged"])
    assert _system(llm.calls[2]).startswith(prompts["flagged"])


def test_nothing_in_fast_counts_towards_weaknesses(git_repo, start):
    nav, _ = start(
        [
            FINDING,
            "A set.\ntopic: set-membership",
            "A set.\ntopic: set-membership",
        ],
        mode="fast",
    )
    _change(git_repo)
    nav.handle_input("")
    nav.handle_input("? list or set?")

    assert nav.history == {}
    assert not (git_repo / ".review" / "history.json").exists()
    assert not (git_repo / ".review" / "weaknesses.md").exists()

    # The same Consult counts the topic once it comes up in `learn`.
    nav.handle_input("m")
    nav.handle_input("? list or set, again?")
    assert nav.history["topic:set-membership"]["count"] == 1


def test_headers_show_fast_only_while_it_is_active(git_repo, start, capsys):
    nav, _ = start([FINDING, "A set."])
    _change(git_repo)
    nav.handle_input("")
    assert "fast" not in capsys.readouterr().out

    nav.handle_input("m")
    capsys.readouterr()
    nav.handle_input("? list or set?")
    assert "· consult · fast ·" in capsys.readouterr().out
    nav.handle_input("#")
    assert "· fast ·" in capsys.readouterr().out


def test_a_snippet_keeps_its_indentation(start, capsys):
    answer = "Around the loop:\n```python\nfor a in b:\n    if a:\n\n        go(a)\n```"
    nav, _ = start([answer], mode="fast")

    nav.handle_input("?")

    out = capsys.readouterr().out
    plain = out.replace(pairai.C["cyan"], "").replace(pairai.C["off"], "")
    assert "  for a in b:\n      if a:\n  \n          go(a)\n" in plain


def test_switching_the_mode_reviews_the_same_changes_again(git_repo, start):
    nav, llm = start(["SKIP", "SKIP"])
    _change(git_repo)
    nav.handle_input("")

    nav.handle_input("M")
    nav.handle_input("")

    assert len(llm.calls) == 2
