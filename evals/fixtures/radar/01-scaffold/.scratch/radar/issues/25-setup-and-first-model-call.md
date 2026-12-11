# 25: Setup and first model call

**What to build:** The `run` and `first-run` subcommands, wired through `main`. Exit codes as in the spec. `http` and `now` reach the subcommands, so the tests can replace them.

**Blocked by:** none

**Status:** ready-for-agent

- [ ] `ki-radar run` and `ki-radar first-run` exist and dispatch to their functions
- [ ] Exit codes per spec: `0` on success, `78` for a broken profile
- [ ] `http` and `now` are injectable for tests and reach the subcommands
- [ ] `tests/test_run.py` passes
