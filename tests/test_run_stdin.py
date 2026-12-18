"""A timer-thread review must not wait for the Driver's next line."""

import os
import subprocess
import sys
import threading
from pathlib import Path

# Stands in for PairAI at its prompt: one thread blocks reading stdin while a
# timer runs a command, as a Nudge does.
AT_THE_PROMPT = """
import sys, threading
import pairai

def nudge():
    code, _, _ = pairai.run(["git", "diff"], timeout=30)
    print(code, flush=True)

threading.Timer(0.5, nudge).start()
sys.stdin.readline()
"""


def test_a_command_runs_while_the_prompt_is_reading_a_piped_stdin(git_repo):
    """On Windows, git hangs on an inherited stdin pipe another thread reads
    (a pipe is what Git Bash's terminal hands to PairAI)."""
    child = subprocess.Popen(
        [sys.executable, "-c", AT_THE_PROMPT],
        cwd=git_repo,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        # Without the fix nothing arrives before stdin closes.
        finished = _first_line(child, timeout=15)
    finally:
        child.communicate(timeout=30)

    assert finished == "0"


def _first_line(child, timeout):
    lines = []
    reader = threading.Thread(
        target=lambda: lines.append(child.stdout.readline().strip()), daemon=True
    )
    reader.start()
    reader.join(timeout)
    return lines[0] if lines else None
