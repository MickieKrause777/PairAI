# PairAI

A pair-programming companion that sits beside a developer as they code, watching for moments worth a question rather than handing over answers.

## Guiding principle

**Accelerate orientation, keep the struggle on the craft.**

- The Navigator takes over what teaches nothing: where the Driver stands, what the next goal is and why, which test or line matters, what existing code does and how it flows, facts about languages, libraries and tools, what an error means, and what a concept is and why it exists.
- The Driver keeps what teaches: how to solve the problem in their own code, writing new code, and design decisions. There the Navigator helps only through Tips, which in the `learn` Mode never give the solution.

See `docs/adr/0004-accelerate-orientation-keep-the-struggle.md`.

## Language

**Driver**:
The human at the keyboard. Writes all the code; the one the session exists to help improve.
_Avoid_: User, developer (when "Driver" is meant specifically - use "Driver" whenever the role in the pairing session, not just "someone using the software," is meant)

**Navigator**:
The AI role that watches the Driver's changes and raises questions, but never writes the Driver's code; only in the `fast` Mode does it show short snippets.
_Avoid_: Assistant, bot, reviewer, copilot

**Finding**:
A single flagged observation the Navigator raises about the Driver's code: one severity, one number, one location, one question. In the `learn` Mode it points at the spot and asks a question that leads the Driver to the problem, without stating the diagnosis or the fix. Every Finding joins the active Ticket's Consult, and the Driver's replies to it are Consult turns.
_Avoid_: Issue, comment, suggestion (suggestion implies a proposed fix, which the Navigator never gives)

**Tip**:
Help the Navigator gives when the Driver is stuck, in the Consult: it points the way without handing over the solution. Tips escalate through three levels: level 1 points at one concrete spot (file:line, test name or error message) and asks one question; level 2 names the concept, technique, data structure or target complexity and explains it in two or three sentences; level 3 says in prose what has to change and in which order, but not how. Typing `?` or asking for more help in words ("give me more tips", "explain it in more detail") moves one level up. There is no fourth level, because it would be the solution.
_Avoid_: hint, answer, fix

**Severity**:
The urgency label on a Finding: `blocker`, `important`, or `minor`.

**Nudge**:
A passive review the Navigator initiates on its own after the Driver pauses. It waits while a Consult is active, so it can neither spoil a Tip nor steal a reply.
_Avoid_: notification, alert

**Ask**:
An on-demand review the Driver explicitly triggers, right when they want feedback, independent of any pause.
_Avoid_: request, trigger

**Consult**:
The one conversation between the Driver and the Navigator for the active Ticket. The Driver asks something directly (a fact, Orientation, an explanation of a concept or of existing code, help when stuck, or an own approach to check), and every Finding joins it, so replies to a Finding are Consult turns with the code, the Ticket and the repo in view. The Navigator answers facts, Orientation and explanations directly and helps with the craft only through Tips and questions, never with code (outside `fast`) and never with the solution.
_Avoid_: chat, help, mentor (the Navigator is the only AI role)

**Orientation**:
Knowing where the Driver stands and where to go next: the next concrete goal, why it is next (including why a test currently fails) and where to look (file:line, test name), or a summary of the Ticket, recent commits and open Findings after a break. The Navigator answers it directly because it teaches nothing; it never says how to build the next step.
_Avoid_: hint, plan, roadmap

**Mode**:
How strict the Navigator is for the running session: `learn` (the default, every start) keeps all the struggle on the craft; `fast`, for days with little time, has no Nudges, lets Findings name the problem, starts Tips at level 2 with short snippets (never whole functions, files or the Ticket's solution), checks only `a`-flagged changes and records nothing towards Weaknesses. The Driver still types all the code in both.
_Avoid_: level, setting, profile

**Ticket**:
The unit of work the Driver is building right now, as written in the repo's issue tracker, together with the spec it belongs to. The Navigator reads it to understand the goal, never to hand over the parts the Driver still has to work out.
_Avoid_: issue, task, story

**Weakness**:
A Finding pattern that has recurred across multiple sessions, or a topic the Driver needed a Consult on again and again (each Consult counts once), promoted from one-off into the Driver's persistent, automatically-maintained learning history.
_Avoid_: issue, bad habit

**Flagged change**:
A diff the Navigator treats as likely AI-authored - either by size heuristic (not in the `fast` Mode) or the Driver marking it explicitly - which gets an Understanding Check instead of an ordinary review.

**Understanding Check**:
A question that tests whether the Driver can explain a Flagged change, rather than reviewing it for correctness. Whether a reply resolves it is judged on content with the code in view, not on wording. It stays open until it is resolved or the Driver sets it aside.

**Golden case**:
A fixed scenario (a fixture project, setup steps, one input) with the properties a good answer must have, checked by deterministic rules and a judge model. Golden cases run on demand against the real Claude CLI, so every prompt change is measured against a baseline.
_Avoid_: test, eval, benchmark (when one scenario is meant)
