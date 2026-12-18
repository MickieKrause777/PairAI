import pytest

import pairai

# What `claude -p` prints when its login has expired: on stdout, exit 1,
# nothing on stderr.
EXPIRED = (
    "Failed to authenticate: this login reached its time limit and cannot be "
    "renewed. Run `claude auth login` to sign in again"
)


def expired_cli(cmd, cwd=None, timeout=60, input=None):
    return 1, EXPIRED + "\n", ""


@pytest.mark.parametrize("typed", ["", "? what does sum() return?"])
def test_a_failed_call_shows_the_reason_the_cli_printed_on_stdout(
    git_repo, capsys, typed
):
    (git_repo / "foo.py").write_text(
        "def foo():\n    return 1 if True else 2\n", encoding="utf-8"
    )
    nav = pairai.Navigator(
        git_repo, "sonnet", 15, True, "en", 8, llm_runner=expired_cli
    )

    nav.handle_input(typed)

    assert "Failed to authenticate" in capsys.readouterr().out
