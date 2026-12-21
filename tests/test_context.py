import subprocess

import pairai
from tests.test_reply import make_llm_runner


def test_context_reaches_the_prompt_and_caps_large_files(git_repo):
    (git_repo / "CONTEXT.md").write_text(
        "# Glossary\n\n**Driver**: the human at the keyboard.\n", encoding="utf-8"
    )
    (git_repo / "docs" / "adr").mkdir(parents=True)
    (git_repo / "docs" / "adr" / "0001-cloud-backend.md").write_text(
        "# Use the hosted Claude CLI\n\nWe accept the cloud dependency.\n",
        encoding="utf-8",
    )

    (git_repo / "foo.py").write_text(
        "def foo():\n    return 1 if True else 2\n", encoding="utf-8"
    )
    llm = make_llm_runner(["SKIP"])
    nav = pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm)
    nav.review(manual=True)

    prompt = llm.inputs[0]
    assert "def foo():" in prompt  # full touched-file content
    assert "Driver**: the human at the keyboard" in prompt  # CONTEXT.md
    assert "Use the hosted Claude CLI" in prompt  # ADR

    big_file = "\n".join(f"line {i}" for i in range(500))
    (git_repo / "foo.py").write_text(big_file, encoding="utf-8")
    llm2 = make_llm_runner(["SKIP"])
    nav2 = pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm2)
    nav2.review(manual=True)

    prompt2 = llm2.inputs[0]
    assert "(full file)" not in prompt2  # silently falls back to diff-only
    assert "line 499" not in prompt2


def test_prompt_goes_over_stdin_not_argv(git_repo):
    # The prompt carries "--- <file> (full file) ---" whenever file
    # context is included; as an argv entry the claude CLI rejected one as
    # an unknown option, so every review failed.
    (git_repo / "foo.py").write_text(
        "def foo():\n    return 1 if True else 2\n", encoding="utf-8"
    )
    llm = make_llm_runner(["SKIP"])
    nav = pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm)
    nav.review(manual=True)

    assert "--- foo.py (full file) ---" in llm.inputs[0]
    assert not any("(full file)" in arg for arg in llm.calls[0])


def test_file_context_names_files_with_forward_slashes(git_repo):
    # The model copies the path into its Finding; a Windows one would not
    # match the diff's and breaks the `file:line` form.
    (git_repo / "pkg").mkdir()
    (git_repo / "pkg" / "bar.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "pkg/bar.py"], cwd=git_repo, check=True)
    llm = make_llm_runner(["SKIP"])
    nav = pairai.Navigator(git_repo, "sonnet", 15, True, "en", 8, llm_runner=llm)
    nav.review(manual=True)

    assert "--- pkg/bar.py (full file) ---" in llm.inputs[0]
