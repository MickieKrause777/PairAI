---
Status: accepted
---

# Take the ticket tracker only from `docs/agents/issue-tracker.md`

PairAI gives the Navigator the Ticket the Driver is working on. To find it, PairAI has to know where the repo's Tickets live: on GitHub or as local `.scratch/` markdown files. We read that from exactly one place, the target repo's `docs/agents/issue-tracker.md`, whose `# Issue tracker: <kind>` heading the planning skills the Driver uses (grilling, specs, tickets) already write and read. When that file is missing or names no tracker PairAI knows, there is no Ticket context: startup says so in one line, and `t` explains why it can't be used.

We deliberately don't guess. Probing for a `.scratch/` folder or a GitHub remote would work most of the time, but a wrong guess sends the wrong Ticket, or nothing, without the Driver noticing, and every repo has a GitHub remote whether its Tickets live there or not. Declaring the tracker once, in the file the skills already maintain, keeps one source of truth.

The cost is coupling to that convention: a repo that tracks work some other way gets no Ticket context until it adds the file. If PairAI is used beyond that workflow, add another explicit source (for example a PairAI setting) rather than a heuristic.
