---
Status: accepted - revisit together with ADR-0001 if the backend changes
---

# Enforce the Navigator's tool permissions at the Claude CLI level

The Navigator never writes code. Until now that rule lived only in the system prompt, while `claude -p` quietly allowed its default read-only tools (and would have used anything a Driver's local settings permitted). We now pass the allowed tool set explicitly with the CLI's `--tools` flag on every call:

- **Nudge and Ask** get no tools at all (`--tools ""`). PairAI already sends the diff, touched files and project context, so reviews stay fast, cheap and predictable, and an automatic Nudge can never wander through the repo on its own.
- **Consult**, which includes replies to a Finding since ADR-0004, gets exactly `Read`, `Grep` and `Glob`, so it can answer questions like "where is this called?" but can never edit a file or run a command.

A prompt can be argued with; a missing tool cannot. Enforcing the permissions in the CLI makes "never writes code" a technical guarantee rather than a request. The cost is coupling to a Claude CLI flag: if the backend is swapped for a local model (see ADR-0001), this guarantee has to be rebuilt with that runtime's own mechanism.
