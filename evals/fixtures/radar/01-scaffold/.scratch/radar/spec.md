# Spec: ki-radar

**Status:** ready-for-agent

## Problem Statement

Keeping up with AI news takes too long. I want one command that collects the day's news from a few sources and writes a short digest.

## Solution

`ki-radar` is a command-line tool:

- `ki-radar first-run` sets up the profile (sources, topics) and then runs once.
- `ki-radar run` collects today's news and writes the digest.

## Implementation Decisions

- Everything that talks to the outside world is injectable, so tests never touch the network or the real clock: `main(argv, *, http=..., now=...)` receives an http client and the current time and hands them to the subcommands.
- Exit codes: `0` success; `78` (EX_CONFIG) the profile is missing or broken. Other failures use `1`.
- The console script `ki-radar` is `ki_radar:main`; its return value is the process exit code.

## Testing Decisions

- Tests drive the CLI through the `radar` fixture in `tests/conftest.py`, which calls `main` with a fake http client and a fixed clock.
