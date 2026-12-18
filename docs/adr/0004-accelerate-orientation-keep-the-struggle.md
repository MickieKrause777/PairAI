---
Status: accepted
---

# Accelerate orientation, keep the struggle on the craft

## Context

PairAI should make the Driver feel accelerated by AI while they still do the learning themselves. A real session on 2026-12-11 (analysed in `.scratch/learning-flow/spec.md`) did neither. The Consult answered "what should I think about next?" with three counter-questions and no goal. A Nudge one minute later named the exact line and the exact problem, spoiling the Tip ladder the Consult had just started. Findings ran in a second conversation with its own prompt that saw only the Finding and the reply: no diff, no files, no Ticket, no Tip ladder. Plain text silently switched between the two conversations, so the Driver's replies landed in the wrong one, and a request for help was closed as "still unclear" and its answer thrown away.

The Navigator withheld what teaches nothing (orientation, explanations of concepts and of existing code) and handed over what teaches (the diagnosis). And there was one fixed strictness, even on days when the Driver has little time.

## Decision

- **The principle.** The Navigator takes over what teaches nothing: where the Driver stands, the next goal and why, which test or line matters, what existing code does, facts, what an error means and what a concept is. The Driver keeps what teaches: solving the problem in their own code, writing new code and design decisions. There the Navigator helps through the Tip ladder only. `CONTEXT.md` states the principle; every prompt change is checked against it.
- **One conversation.** The Finding conversation is merged into the Consult. Every Finding joins the active Ticket's Consult session and replies to a Finding are Consult turns, which see the diff, the touched files and the Ticket and may read the repo. The separate reply prompt goes away. Two conversations stole each other's replies, and the Finding thread had no context; one conversation with visible reply targets (numbered Findings, headers saying what an answer answers) fixes both.
- **Two Modes.** `learn` (the default for every start) applies the principle strictly. `fast` is for days with little time: it relaxes the no-code rule to short snippets (about 10 lines for the concrete spot, never whole functions, files or the Ticket's solution), lets Findings name the problem and skips Nudges and Weakness tracking. The Driver still types all the code.
- **Tools stay read-only in both Modes.** `fast` changes only what the prompts allow the Navigator to say. Consult keeps `Read,Grep,Glob`, reviews keep no tools; ADR-0002 is unchanged.
- **Golden cases.** Because these decisions live in prompts, every prompt change is measured with golden cases: fixed scenarios run against the real Claude CLI on demand and graded by rules and a judge model, against a recorded baseline.

## Consequences

- Answers become more generous where they teach nothing and stricter where they teach: Findings point rather than tell, while Orientation, concept and existing-code questions are answered directly.
- Every Consult turn now carries Finding replies too, so a Consult session grows faster and Finding replies cost a Consult call with full context rather than a small one-off call. Replies stay free of the hourly budget as before.
- `fast` is the first place the Navigator may show code. The limit is enforced only by the prompt; the guarantee that the Navigator can never edit or run anything still comes from the CLI's tool set (ADR-0002).
- Prompt quality becomes measurable but not free: golden runs call the real CLI and a judge model, so they run on demand and never in the default test run.
