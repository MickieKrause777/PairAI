# PairAI

A pair-programming companion that sits beside a developer as they code, watching for moments worth a question rather than handing over answers.

## Language

**Driver**:
The human at the keyboard. Writes all the code; the one the session exists to help improve.
_Avoid_: User, developer (when "Driver" is meant specifically — use "Driver" whenever the role in the pairing session, not just "someone using the software," is meant)

**Navigator**:
The AI role that watches the Driver's changes and raises questions, but never writes code itself.
_Avoid_: Assistant, bot, reviewer, copilot

**Finding**:
A single flagged observation the Navigator raises about the Driver's code — one severity, one location, one question.
_Avoid_: Issue, comment, suggestion (suggestion implies a proposed fix, which the Navigator never gives)

**Tip**:
A nudge the Navigator gives when the Driver is stuck or asks for help, in a reply or a Consult - a counter-question, a spot worth looking at, or naming a data structure, technique, complexity target or design principle - that points the way without handing over the solution. When the Driver is stuck in a Consult, Tips escalate through three levels (counter-question or pointer, then the named concept or target complexity, then what has to change and in which order but not how); there is no fourth, because it would be the solution.
_Avoid_: hint, answer, fix

**Severity**:
The urgency label on a Finding: `blocker`, `important`, or `minor`.

**Nudge**:
A passive review the Navigator initiates on its own after the Driver pauses.
_Avoid_: notification, alert

**Ask**:
An on-demand review the Driver explicitly triggers, right when they want feedback, independent of any pause.
_Avoid_: request, trigger

**Consult**:
The Driver asking the Navigator something directly - a factual question, a request for help when stuck, or an own approach to check. The Navigator answers facts directly and otherwise gives Tips and questions, never code and never the solution.
_Avoid_: chat, help, mentor (the Navigator is the only AI role)

**Ticket**:
The unit of work the Driver is building right now, as written in the repo's issue tracker, together with the spec it belongs to. The Navigator reads it to understand the goal, never to hand over the parts the Driver still has to work out.
_Avoid_: issue, task, story

**Weakness**:
A Finding pattern that has recurred across multiple sessions, or a topic the Driver needed a Consult on again and again (each Consult counts once), promoted from one-off into the Driver's persistent, automatically-maintained learning history.
_Avoid_: issue, bad habit

**Flagged change**:
A diff the Navigator treats as likely AI-authored — either by size heuristic or the Driver marking it explicitly — which gets an Understanding Check instead of an ordinary review.

**Understanding Check**:
A question that tests whether the Driver can explain a Flagged change, rather than reviewing it for correctness.
