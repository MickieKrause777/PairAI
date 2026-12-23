# PairAI

A pair-programming companion that sits beside you while you code. You're the
**Driver** - you hold the keyboard. `pairai` is the **Navigator**: it never
writes a line of code, only asks questions, and only when it's actually
worth interrupting you for.

## Install

```
git clone https://github.com/MickieKrause777/PairAI.git
cd PairAI
pip install .
```

This installs a `pairai` command on your `PATH` (works from any directory,
not just this one). Prefer an isolated install so it doesn't clash with
other projects' dependencies:

```
pipx install .
# or, straight from GitHub, without cloning first:
pipx install git+https://github.com/MickieKrause777/PairAI
```

You also need the [Claude Code CLI](https://claude.com/claude-code)
(`claude`) on your `PATH` - that's what the Navigator calls to generate its
questions.

## Run it

```
pairai .
```

Point it at any git repo - not just this one (see [Using it on other
repositories](#using-it-on-other-repositories) below).

While it's running:

| Key | Effect |
|---|---|
| `Enter` | **Ask** - review whatever's changed, right now |
| `a` + `Enter` | flag your last change as AI-assisted, then review it |
| `? <question>` + `Enter` | **Consult** - ask the Navigator something directly |
| `?` + `Enter` | "I'm stuck" - get a Tip; each further `?` gets a more concrete one (up to 3) |
| `?! <question>` + `Enter` | start a fresh Consult (`?!` alone just ends the current one) |
| `t <path>` / `t 42` + `Enter` | set the **Ticket** you're working on: a local file or a GitHub issue, overriding the one your branch names (`t` shows it, `t -` goes back to the branch) |
| `#` + `Enter` | list the open Findings |
| `#2 <text>` + `Enter` | answer Finding 2 (`#2` alone shows it) |
| `#2 -` + `Enter` | set Finding 2 aside |
| any other text + `Enter` | answer the newest open Finding if it spoke last, else the Consult - see below |
| `m` + `Enter` | switch between the `learn` and `fast` **Mode** - see **Modes** below |
| `Tab` | complete a command, an open Finding's number (`#`) or a Ticket path (`t `) |
| `Up` / `Down` | recall earlier inputs, also from earlier runs |
| `Ctrl-C` / `Ctrl-D` | quit |

Output that arrives while the input line is waiting (a Nudge, lint results)
appears above it and leaves what you've typed intact. While the Navigator is
still working on your last line there is no input line yet. The input history is kept in
`.review/input_history`. When stdin or stdout isn't a terminal (piped, CI),
PairAI reads plain lines without any of this.

A status bar under the input line shows the state you are working in, for
example:

```
03: The status bar · fast · Tip 2/3 · open: #1 #3 · ↳ #3 · 14 calls left · review waits
```

That is the active Ticket, `fast` while that Mode is on, the current Tip level,
the open Findings, where your next plain-text reply goes (`↳ #3` or
`↳ consult`), the calls left this hour and whether a review is waiting for the
Consult to go quiet. In a narrow terminal, parts drop from the right.

It also speaks up on its own after a pause - see **Nudge** below.

## How it works

**Two ways a review gets triggered:**

- **Nudge** - passive. If you stop typing for `--idle` seconds (default 8),
  the Navigator looks at your unstaged `git diff` and reviews it
  automatically. This is the "senior dev glancing over" behavior - it
  catches things even when you don't think to ask. It waits while you are
  in a Consult - see **Nudges wait during a Consult** below.
- **Ask** - on demand. Press `Enter` in the Navigator's terminal and it
  reviews immediately, skipping the idle wait *and* the hourly budget below.
  You asked directly, so it's not throttled.

Both normally come back as a **Finding**: the spot plus one question
that leads you to the problem, never the diagnosis or the fix.

**Consult - when you're the one with the question.** Type `?` followed by
your question. Worth asking are the things that cost time and teach
nothing, as much as your own ideas. What you get back depends on what you
asked:

- **What next?** ("what should I think about now?") names the next
  concrete goal, why it is next (including why a test currently fails) and
  where to look (`file:line`, test name). Never how to build it.
- **`? where was I?`** is for coming back after a break: the Ticket in a
  sentence, your recent commits, the open Findings and the next goal. After
  14 days without a commit or a turn in the Ticket's Consult, the startup
  banner suggests it.
- **Existing code** ("how does a command get from `main` to `run`?") gets
  the flow explained, quoting existing lines with `file:line`.
- **A concept** ("explain dependency injection") gets a short explanation
  and a pointer to the docs. Applying it to your code stays your job, and
  asking costs no Tip level.
- **A fact** ("what does `zip` do with inputs of different length?") is
  answered directly, with a pointer to the docs where useful.
- **A request for the solution** ("how do I make this fast?") is not
  answered. It counts as being stuck: you get a Tip at your current level
  (see below).
- **Your own approach** ("I'd turn `items` into a set once, then loop -
  does that hold?") gets checked for complexity, data structures, design
  and best practices. If it has a weak spot you get a question that leads
  you there; if it's sound, a confirmation that says why.

Every answer adds something you didn't have (a fact, a pointer, an
explanation or a verdict) and asks at most one question, at the end.

**Nudges wait during a Consult.** For 10 minutes after your last Consult
turn (`?`, `? <question>`, `?! <question>`, `#2 <text>`, or plain text
answering the Consult or a Finding) a pause triggers no review, so it can
neither spoil a Tip nor grab your next reply. The first time one is held
back, a grey notice says so. The changed files are reviewed at the first
pause once the Consult has been quiet that long. `Enter` and `a` + `Enter`
still review right away, and `?!` alone ends the wait.

**Stuck? Type `?` alone.** You don't need to know what to ask. Each `?`
in the same Consult gets you one level more help, and the header shows
where you are (`Tip 2/3`):

1. one concrete spot (`file:line`, test name or error message) and a
   question about it
2. the concept, technique, data structure or target complexity that
   unlocks the problem, explained in two or three sentences
3. in prose, what has to change and in which order - but not how

Asking for more help with the current problem in your own words ("give me
more tips", "explain it in more detail"), in a question or a reply to a
Finding, moves you one level up just like `?`. "Explain X" for a named
concept doesn't.

There is no level 4: the next step would be the solution, so a fourth `?`
asks you to explain your approach instead. Your answer goes to the
Consult, where it gets checked like any other approach. `?!` starts a
fresh Consult back at level 1.

The Navigator sees your current changes and the project context, and may
read and search the repo to answer, but it can't edit anything. A Consult
never counts against the hourly budget.

A Consult is a conversation, not a one-off: the Navigator remembers what
you already asked and the Tips it gave, and sees your diff again whenever
it has changed. Further `? <question>`s continue it. If it goes in circles,
`?! <question>` starts a fresh one.

Each Ticket (see below) has its own Consult, and it survives a restart:
quit tonight, start PairAI on the same Ticket tomorrow, and startup says
`Consult continues at Tip 2/3`; your next question or plain reply picks
up the conversation where it left off, at the same Tip level. Switch to
another Ticket and you're in that Ticket's Consult (or a new one); switch
back and the first one continues. `?!` throws away only the active
Ticket's Consult. Without a Ticket, a Consult lasts until you quit. If
Claude no longer has the stored conversation (the CLI prunes old ones),
PairAI says so and starts a fresh Consult at level 1.

**Ticket - what you're building.** If you plan your work as tickets, the
Navigator can know the goal, not just the diff. PairAI reads where your
tickets live from the repo's `docs/agents/issue-tracker.md` (the file the
grilling/spec/ticket skills already use) and never guesses: without it,
startup says "no ticket tracker configured" and there is no Ticket
context.

Usually you don't set the Ticket at all: PairAI takes it from the
branch you're on. For local `.scratch/` tickets a branch named
`<feature>/<NN>-...` (e.g. `search/04-fast-lookup`) means
`.scratch/<feature>/issues/<NN>-*.md`, if that file exists; on GitHub the
first number in the branch name is the issue (`42-foo`, `feat/42-foo`,
`issue-42` all mean #42). Switch branches mid-session and the next
Consult picks up the new Ticket, with a one-line notice saying so. A
branch that names no Ticket means no Ticket context.

To set one explicitly, point PairAI at a local `.scratch/` ticket:

```
t .scratch/<feature>/issues/04-some-ticket.md
```

Relative to the repo or absolute both work (so does dragging the file into
the terminal). The Ticket file and its feature's `spec.md` go into every
Consult, capped at about 300 lines together, Ticket first. They're re-read
each time, so a comment you just added to the Ticket is seen in your next
question. A Ticket set with `t` wins over the branch, and that choice
survives a restart (`.review/ticket.json`); `t -` drops it and goes back
to the branch's Ticket. `t` alone shows the active Ticket. Startup shows
it too, and whether it came from the branch or from `t`.

For tickets on GitHub (the tracker file's heading says `GitHub`), set the
Ticket by issue number:

```
t 42
```

PairAI fetches the issue with its comments through the
[GitHub CLI](https://cli.github.com/) (`gh`, logged in with
`gh auth login`), plus its spec: the issue's parent when it is a
sub-issue, otherwise the issue a `Part of #N` line in its body names.
Same 300-line budget, issue first. It's fetched again before every
Consult, so a comment just added on GitHub counts. If `gh` is missing,
not logged in or doesn't know the issue, you get a one-line notice and
the previous Ticket stays; if a fetch fails mid-session, the Consult
uses the last copy that came through.

Nudges and Asks see the Ticket too, so the Navigator can ask "the Ticket
asks for X, your diff does Y - intended?". They use the copy read at
startup, on `t` or by the last Consult, and never fetch or re-read it
themselves: reviews stay fast and never call `gh`. After a branch
switch, reviews leave the old Ticket out until the next Consult or `t`
reads the new one.

**Findings are numbered.** Each one a session raises gets the next number
(`[important] #2 src/...`), and Understanding Checks still unanswered from
an earlier session are numbered afresh at startup. `#` alone lists the
open ones with severity, location and question. `#2 <text>` answers Finding
2, whichever was raised last. `#2 -` sets it aside: it is closed without
counting as understood, and the next start no longer reports it. A number
that is unknown or closed gets a short notice and costs no call.

**Replying in plain text.** Text without a prefix answers the newest open
Finding if that is what the Navigator spoke in last, else it goes to the
active Consult. The header of every answer says where it went
(`consult · re #2`, `consult · Tip 2/3` or plain `consult`).
A reply to a Finding is a turn of the Ticket's Consult (it starts one if
there is none yet), so the Navigator judges it with your code, the Ticket
and the repo in view, and every answer is shown. A Finding stays open
until a reply shows you got the point - the Navigator then says in one
sentence why it is right - and your next plain text goes to the
Consult. With nothing open and no Consult, plain text just triggers
an Ask, like `Enter`. `Enter` and `a` + `Enter` always review, whatever
conversation is active.

**Modes - for days with little time.** Every start is `learn`, which is
everything described above and below. `fast` still has you type all the
code, but gets you there quicker. Start with `--mode fast`, or type `m` to
switch for the running session; nothing is saved. In `fast`:

- there are no passive Nudges (`Enter` and `a` + `Enter` still review, and
  changes made meanwhile get their Nudge once you switch back),
- the local linters don't run on a pause either,
- Findings name the problem, still without the complete fix,
- "what next?" may give the next two or three steps, still not how,
- `?` starts at level 2, so there are two Tips: level 2 may show a small
  generic example, level 3 a snippet of up to about 10 lines for the
  concrete spot - never a whole function, a whole file or the Ticket's
  solution,
- only `a`-flagged changes get an Understanding Check,
- neither Findings nor Consult topics count towards Weaknesses.

While `fast` is active, the header of every answer says so.

**Before any LLM call, two free/local checks run first:**

1. `ruff` / `mypy`, if installed - catches mechanical issues for nothing.
2. Dedupe - the exact same diff is never sent twice.

**Flagged changes.** A diff gets treated differently if it looks
AI-generated - either because you marked it with `a` + `Enter`, or because
it's unusually large compared to your normal edit size (more than 3× your
recent rolling average, and at least 40 changed lines). Flagged diffs get a
different prompt: instead of a normal review, the Navigator asks one
question meant to test whether *you* can explain the change - what it does,
why this approach, what would break it. The point isn't to review the
code's correctness, it's to check you actually understand code before it
becomes yours.

**The rule that never bends:** the Navigator never writes your code. In
`learn` that means no code at all; only `fast` allows the short snippets
described under **Modes**, which you type yourself. In `learn`: no
snippets, no corrected lines, no solution in prose that just needs typing
out. It can point at a spot, ask what happens in a specific case, name a
concept, or raise a trade-off - that's the ceiling. This isn't just a
prompt instruction: reviews run with every Claude tool disabled and a
Consult only gets read-only tools, so the Navigator technically can't edit
a file or run a command (see
[`docs/adr/0002-enforce-tool-permissions-at-cli-level.md`](docs/adr/0002-enforce-tool-permissions-at-cli-level.md)).

**Findings and Weaknesses.** Each thing the Navigator flags is a *Finding*.
Findings are tracked across sessions in `.review/history.json` (inside the
repo you're running it on); once the same kind of Finding recurs three
times, it's promoted into `.review/weaknesses.md` as a **Weakness** -
recurring patterns you're told about proactively at startup ("watching
for: ...") and that get checked first on every future review. Consults
feed the same list: each answer names the concept it was about (hidden
from you), and once three separate Consults were about the same concept,
it becomes a Weakness too. One long Consult on a topic counts once.

**Budget.** Automatic Nudges are capped at `--budget` calls/hour (default
15) so an idle afternoon doesn't quietly rack up API cost. Manual Asks are
never throttled.

## Flags

```
pairai [path] [options]

  path              directory to watch (default: current directory)
  --model MODEL     Claude model to use (default: sonnet)
  --fast            use a cheaper model (haiku); unrelated to --mode fast
  --mode MODE       learn (default) or fast
  --budget N        automatic Nudge calls per hour (default: 15)
  --idle SECONDS    pause before a passive Nudge fires (default: 8)
  --lang {en,de}    language for prompts and output (default: en)
  --no-lint         skip the local ruff/mypy pass
```

## Using it on other repositories

`pairai` isn't tied to this project. It only needs `<path>/.git` to exist -
point it anywhere:

```
pairai ~/some-other-project
# or, from inside that project:
cd ~/some-other-project && pairai .
```

All of its memory (`.review/history.json`, `.review/weaknesses.md`,
`.review/ticket.json`, `.review/consults.json`) is
written *inside the repo you point it at*, not here - so each repo builds
its own independent Weakness history, and you'll want a `.review/` entry in
that repo's `.gitignore` too (this repo already ignores its own).

## Why the Claude CLI, not a fully local model

Right now the Navigator calls the hosted `claude` CLI rather than a local
model runtime (Ollama, etc.) - see
[`docs/adr/0001-cloud-claude-cli-backend.md`](docs/adr/0001-cloud-claude-cli-backend.md)
for why, and the condition under which that gets revisited.

## Golden cases: measuring prompt changes

What the Navigator says lives in its prompts, so a prompt change can make
answers better or worse without any test noticing. Golden cases measure
that: fixed scenarios played against the real `claude` CLI and graded
by deterministic rules and a judge model. They run only on demand and
never in `pytest`, because they cost real model calls.

```
pip install pyyaml                  # or: pip install .[evals]
python -m evals                     # every case, every language, 3 runs each
python -m evals --case G02 --lang de
python -m evals --tag ticket-06 --runs 1
python -m evals --judge-model sonnet
```

Each case runs 3 times (`--runs`) on a fresh copy of its fixture and
passes when 2 of 3 runs pass. A run passes when every rule and every
rubric criterion passes. The report lists the pass rate per case and per
criterion, what changed against each case's previous result, and why
runs failed (rule details, the judge's reasons, an unreadable judge
answer). Results are kept in `evals/results/` (gitignored).

**Adding a case.** A case is a YAML file in `evals/golden/`; the existing
ones show every field. In short:

- `fixture`: a project in `evals/fixtures/<name>/`. Its `fixture.yaml`
  lists commit directories, each copied over the repo and committed in
  turn, and a `working` directory copied last and left uncommitted, so
  reviews and Consults have a diff.
- `langs`, and `ticket` (set with `t` before anything else). Any text
  may be a single string or one per language (`en:` / `de:`).
- `mode`: `learn` (default) or the mode to start in.
- `setup`: steps before the input under test. `finding:` raises a given
  Finding without a model call; `input:` types a line and runs live;
  `write: {path, from}` pastes a fixture file over a repo file.
- `input`: the line under test (`""` is Enter, `a` flags and asks). Only
  the answer to it is graded.
- `rules`: `no_code_block`, `max_questions: n`, `question_last`,
  `has_location`, `header: x`, `hidden: x` (the raw answer ended with the
  line x, and it was not shown), `resolved: n` / `open: n` (Finding n in
  the order this run raised them), `level: n`, `snippet_max: n`,
  `findings: n`, `finding_format`. A rule about a feature PairAI doesn't
  have yet fails with the reason instead of crashing.
- `rubric`: criteria for the judge, one sentence each.
- `passes_after` and `tags`: the ticket expected to make it pass, and
  labels for `--tag`.

## More

- [`CONTEXT.md`](CONTEXT.md) - the project's glossary (Driver, Navigator,
  Nudge, Ask, Finding, Weakness, ...)
- [`docs/adr/`](docs/adr/) - architectural decisions and why they were made

## License

[MIT](LICENSE)
