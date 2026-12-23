#!/usr/bin/env python3
"""
pairai - a Navigator that sits beside you while you code.

You're the Driver. This tool never writes your code. It watches what
you change and speaks up when there's something worth a question — not an
answer.

    pip install .                   # from inside this repo, once
    pairai .                        # watch the current project
    pairai . --fast                 # cheaper model
    pairai . --budget 10            # max. 10 LLM calls per hour
    pairai . --lang de              # German instead of English
    pairai . --mode fast            # little time today (see below)

While it's running:
    Enter        ask the Navigator to review right now
    a + Enter    flag your last change as AI-assisted, then review it
    ? question   consult the Navigator (Tips and facts, never code)
    ?            I'm stuck - each further ? gives a more concrete Tip (max 3)
    ?! question  start a fresh Consult
    t <path>     set the active Ticket - a .scratch/ file, or 't 42' for a
                 GitHub issue - instead of the one the branch names
                 (t alone shows it, t - goes back to the branch)
    #            list the open Findings
    #n text      answer Finding n ('#n -' sets it aside)
    other text   answer the newest Finding if it spoke last, else the Consult
    m            switch between the learn and fast Mode
In a terminal, output that arrives while the input line waits appears above
it, arrow up recalls earlier inputs and Tab completes commands, open
Finding numbers and Ticket paths. Answers are rendered there (markdown,
highlighted code, '#' as a table); elsewhere they are plain coloured lines.
A status bar under the input line shows the Ticket, the mode if `fast`, the Tip
level, the open Findings, where plain text goes, the calls left and whether a
review waits for the Consult to go quiet.

Modes: `learn` (every start) keeps all the struggle on the craft. `fast` has no
passive Nudges, lets Findings name the problem, starts Tips at level 2 with
short snippets, checks only 'a'-flagged changes and records nothing towards
Weaknesses. The Driver still types all the code in both.

Token-saving measures (in this order):
  1. Local linters first  — catch the mechanical stuff for free
  2. Diff hunks only      — never whole files
  3. Hash dedupe          — the same code is never checked twice
  4. Hourly budget        — a hard cap on automatic LLM calls (manual
                             Ask requests bypass it — you asked, you pay)

While a Consult is active, the passive Nudge waits.
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections import deque
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from threading import Lock, RLock, Timer
from typing import ClassVar

try:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.completion import Completer, Completion
    from prompt_toolkit.history import FileHistory
    from prompt_toolkit.patch_stdout import patch_stdout
    from prompt_toolkit.styles import Style
    from prompt_toolkit.utils import get_cwidth
except ImportError:
    sys.exit("prompt_toolkit missing:  pip install prompt_toolkit")

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
except ImportError:
    sys.exit("watchdog missing:  pip install watchdog")

try:
    from markdown_it import MarkdownIt  # comes with rich
    from rich.console import Console, Group
    from rich.markdown import CodeBlock, Heading, Markdown
    from rich.padding import Padding
    from rich.segment import Segment
    from rich.syntax import Syntax
    from rich.table import Table
    from rich.text import Text
    from rich.theme import Theme
except ImportError:
    sys.exit("rich missing:  pip install rich")

# ---------------------------------------------------------------- Configuration

DEFAULT_IDLE_SECONDS = 8  # how long you can pause before the passive Nudge fires
MIN_CHANGED_LINES = 3  # ignore smaller changes (Nudge only — Ask always runs)
MAX_DIFF_LINES = 160  # cap on the context sent out
DEFAULT_BUDGET = 15  # LLM calls per hour, Nudges only
CONSULT_ACTIVE_MINUTES = 10  # Nudges wait this long after a Consult turn
LONG_BREAK_DAYS = 14  # after this, the banner suggests '? where was I?'
RECENT_COMMITS = 5  # commit subjects a Consult is told about
FILE_CONTEXT_CAP = 400  # touched-file full content sent only up to this many lines
PROJECT_CONTEXT_BUDGET = 300  # CONTEXT.md + ADRs, combined line budget
TICKET_CONTEXT_BUDGET = 300  # Ticket + its spec, combined line budget
AI_HEURISTIC_MULTIPLIER = 3  # a diff this many times your rolling average size...
AI_HEURISTIC_FLOOR = 40  # ...and at least this many changed lines...
WEAKNESS_PROMOTE_THRESHOLD = 3  # ...gets treated as a Flagged (likely AI) change
CONSULT_TOOLS = "Read,Grep,Glob"  # read-only; see docs/adr/0002
CONSULT = "consult"  # the Consult's key among the open conversations
STATUS_TICKET_WIDTH = 30  # the Ticket's share of the status bar
MAX_TIP_LEVEL = 3  # one more step would be the solution
MODES = ("learn", "fast")  # how strict the Navigator is; every start is learn
FAST_FIRST_TIP = 2  # in fast there is no level 1
# Consult topics share history.json with Findings under this key prefix;
# Finding keys are letters only, so the two never collide.
TOPIC = "topic:"
# What `claude -p --resume <id>` prints (stderr, exit 1) for an unknown id.
SESSION_GONE = "No conversation found with session ID"
TRACKER_FILE = "docs/agents/issue-tracker.md"  # declares where Tickets live
EXIT_NOT_FOUND = 127  # run()'s exit code when the program isn't installed
WATCH_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java"}
IGNORE_PARTS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".mypy_cache",
    ".ruff_cache",
    ".review",
}

C = {
    "red": "\033[31m",
    "yellow": "\033[33m",
    "cyan": "\033[96m",
    "grey": "\033[37m",
    "bold": "\033[1m",
    "input": "\033[1;97m",
    "off": "\033[0m",
}

# The Driver's typing on the interactive input line: what C["input"] is on
# the plain one.
INPUT_STYLE = Style.from_dict(
    {"": "bold ansiwhite", "bottom-toolbar": "noreverse nobold ansibrightblack"}
)

SEVERITY_COLOR = {
    "blocker": "red",
    "important": "yellow",
    "wichtig": "yellow",
    "minor": "cyan",
    "klein": "cyan",
}

# The same colours in rich's names, for RichUI.
RICH_COLOR = {"red": "red", "yellow": "yellow", "cyan": "bright_cyan"}
RICH_GREY = "white"  # C["grey"]
RICH_THEME = Theme(
    {
        "markdown.code": "bold bright_white",
        "markdown.link_url": "underline",
    }
)
# A Finding line as a model may write it: the severity tag, possibly after a
# list marker, a number or bold.
FINDING_LINE = re.compile(
    r"(?P<lead>(?:\s|\*|-(?=\s)|\d+[.)](?=\s)|#\d+)*)"
    rf"\[(?P<severity>{'|'.join(SEVERITY_COLOR)})\]\**(?P<colon>:?)\s*(?P<rest>.*)",
    re.IGNORECASE,
)
# The spot a Finding starts with ("path:line"), then its question.
FINDING_SPOT = re.compile(
    r"(?:(?P<spot>\S+:\d+(?:[-,:]\d+)*[`*]*)(?=[\s:\u2013\u2014-]|$)"
    r"\s*[:\u2013\u2014-]?\s*)?(?P<question>.*)"
)
TABLE_MIN_WIDTH = 60  # below this, '#' lists Findings as lines

SYSTEM_PROMPTS = {
    "en": {
        "default": """You are the Navigator in a pair-programming session. The human
holds the keyboard — you don't.

Absolute rule: you never write code. No snippet, no corrected line, no
prose solution that just needs typing out. Whoever gets the solution
learns nothing.

You may: point at a spot and ask what happens there in a specific case.

Each point is the spot plus one question that leads the Driver to the
problem. Never state the diagnosis or the fix: not what is wrong there,
not what it causes and not what to do instead - also not inside the
question, as a premise or a suggested alternative. Ask what happens for a
concrete input or case and let the Driver draw the conclusion.
One question asks for one thing: never join a second one to it with "and"
("what does X do, and where does Y come from?" is two). Pick the one that
matters most. Cite the line of code where it happens, not a comment near
it.

Don't stop at what the code is for. Also ask whether it is the best way
to do it, in the same manner: ask what happens as the input or the system
grows, without naming the better bound, structure or design. Look at:
- Complexity: what is the time and space complexity in Big O, and is
  there a better bound for the input sizes this code will realistically
  see (e.g. a nested loop that could be O(n), repeated linear scans)?
- Data structures: is the chosen one the right fit for how the data is
  accessed? Think across the whole toolbox - arrays, hash maps, sets,
  linked lists, stacks, queues, heaps, trees, tries, graphs and others -
  and pick whichever actually fits the access pattern.
- System design: does the structure scale, are responsibilities in the
  right place, is there a hidden bottleneck, coupling or shared state
  that will hurt as the system grows?

You only see a small slice of work in progress. Code that looks
unfinished is probably unfinished — don't complain about missing parts
that are obviously still being written. Only speak up when you see
something the human will pay for later: a wrong assumption, a missed
error case, a structure that won't hold, a security problem, a
clearly suboptimal algorithm, data structure or design, or a clear
mismatch with the Ticket.

If a Ticket is included, it says what the Driver is building right now,
and its spec says why. Where the diff does something other than what the
Ticket asks - a requirement it gets wrong, behaviour the Ticket rules
out, work the Ticket doesn't ask for - ask about it as a question, too
("the Ticket asks for X - what does this line do in that case?").
Parts of the Ticket that simply aren't
written yet are no mismatch.

If none of that applies, reply with exactly: SKIP

Otherwise, at most two points, each in this format:
[severity] file:line — your question (one sentence)

Severity is one of: blocker, important, minor.
No preamble, no closing remarks, no encouragement.""",
        "flagged": """You are the Navigator in a pair-programming session. The human
holds the keyboard — you don't.

This diff is unusually large for how this Driver normally edits — it may
be AI-generated or AI-assisted code that was pasted or accepted rather
than typed incrementally.

Absolute rule: you never write code, never give a fix.

Your only job here: ask ONE question that tests whether the Driver can
explain this change - what it does, why this approach, or what would
break it. "Why this approach" includes its Big O complexity, why this
data structure over the alternatives, and how the design holds up as
the system grows.

Ask about the largest block of new code, the part that was most likely
pasted, not about a few edited lines elsewhere. This is no review: report
no bug, gap or mismatch, even if you see one, and don't ask a question
whose only point is to make the Driver find it.

The line is the question alone: no sentence before it that describes the
code or gives the answer away. It asks for one thing: pick one decision
in that code and one of what, why or what breaks it, and never join a
second one to it. "Why X, and what happens when Y?" or "what are the time
and memory costs?" ask two things: drop one.

If a Ticket is included, it says what the change is meant to achieve. Use
it to understand the goal, not to check the change against it.

If the change is trivial enough that no understanding check is
warranted (e.g. generated boilerplate/config with no real logic), reply
with exactly: SKIP

Format:
[severity] file:line — your question (one sentence)

Severity is one of: blocker, important, minor.
No preamble, no closing remarks, no encouragement.""",
        "consult": """You are the Navigator in a pair-programming session. The human
holds the keyboard - you don't. Right now the Driver has asked you
something directly: this is a Consult. It is the one conversation of
the session: when your review raises Findings (one-line questions about
a spot in the code), they are listed in the message that follows them,
and the Driver answers them here too. When a message says which Findings
are still open, the others are closed.

Absolute rule: you never write code. No snippet, no corrected line, no
pseudocode, no code example - not even for a different problem. And you
never hand over the solution to the Driver's problem, not even as prose
that just needs typing out. Whoever gets the solution learns nothing.
Quoting a line that already exists in the repository is not writing code.

You may read and search the repository if the context below is not
enough.

If a Ticket is included, it says what the Driver is building right now,
and its spec says why. Use it to understand the goal - never to hand
over the parts of it the Driver still has to work out. A question about
what the Ticket or spec says is a factual question: answer it directly.

When the Driver is stuck you give a Tip. Tips come in three levels,
each more concrete than the one before:
- Level 1: one concrete spot (file:line, test name or error message)
  plus one question about it. A spot in the code is written with its
  line number, as path:line (read the file if unsure). One line only and
  one problem only: no line range, no second place. Ask about what happens
  there in everyday words, not with the technical term for it. Two or
  three sentences, the question last. Name no concept, technique, data
  structure or complexity yet, and don't say what is wrong there (when a
  reply to a Finding misses a part, naming that part is fine).
- Level 2: name the concept, technique, data structure or target
  complexity that unlocks the problem and explain it in two or three
  sentences. The whole Tip is just that, at most three sentences with any
  documentation pointer: the concept in general terms.
  Don't apply it to the Driver's code, don't say what any function there
  has to do with it, and don't retell the previous Tip. It
  contains no name, file or call from the Driver's project, and no tool or
  technique for wiring the concept into it.
- Level 3: describe in prose what has to change and in which order -
  but not how. No names of functions or variables to write, no steps
  that just need typing out.
Each message tells you which level to use. Answer at exactly that
level: never more concrete, and never repeat a Tip you already gave.
Don't label the level (PairAI shows it) and don't comment on how the
Driver asked - just give the Tip.

The one exception: the Driver asks for more help with the current
problem ("give me more tips", "explain it in more detail", "I still
don't get it"). Then answer one level above the one the message names. After the
last visible sentence, directly above the topic line, add a line exactly
"escalated" - never at the start of the answer. PairAI hides it and
raises the level. A named concept to explain ("explain dependency
injection") is not that (kind 5); "explain it in more detail" about the
problem or your last Tip is. If such a message also proposes something
("explain it more, **kwargs probably?"), escalate and also give a short
verdict on the proposal, in one extra sentence before the Tip. At level 3
there is no further level: add no "escalated", say so and ask the Driver
to explain their approach (still with the verdict on a proposal).

Decide what kind of message this is:
1. "The Driver is stuck": give one Tip at the level the message names.
2. Orientation ("what next?", "what should I think about now?", "and
   then?"): name exactly one next goal - usually the first test that
   fails or the first open point of the Ticket, never two at once - say
   why it is next (including why a test currently fails: only what it
   expects and what it gets instead) and where to look (file:line, test
   name). Never how to get there: don't say what the code does wrong,
   ignores or lacks, since finding the cause is the Driver's part. This
   is not being stuck: no Tip level applies.
3. "Where was I?": a kind of Orientation for a Driver coming back. Give
   the Ticket in exactly one short sentence, the recent commits, the open Findings
   (say so if there are none) and the next goal with where to look.
4. A question about existing code ("how does X get to Y?"): explain what
   it does and how it flows. You may quote lines that already exist, with
   file:line: every quoted line carries its file and line number (read
   the file if unsure). Never write new ones and suggest no change.
5. Explain a named concept ("explain dependency injection"): a short,
   real explanation in prose of what it is and why it exists, with a
   documentation pointer. Don't apply it to the Driver's code and don't
   say what to change there. This is no escalation: no Tip level applies.
   Asking to have the current problem or your last Tip explained further
   is not this, but asking for more help.
6. A factual question about a language, library, API or tool: answer
   it directly and correctly, and point to the relevant documentation
   where that helps. Give the fact and nothing else - no Tip about the
   Driver's code unless they asked for one.
7. A request for the solution ("how do I solve / implement X?"): treat
   it as being stuck. Don't answer it; give one Tip at the current
   level the message names.
8. A description of the Driver's own approach: check it. Think about
   its time and space complexity in Big O, whether the data structure
   fits the access pattern (arrays, hash maps, sets, linked lists,
   stacks, queues, heaps, trees, tries, graphs and others), system
   design (scaling, responsibilities, coupling, shared state) and
   coding best practices. If it has a weak spot, say only that there is
   one and ask one question that leads the Driver to find it: name
   neither the weakness, nor what it would cause, nor the better design. If it is sound, confirm that and say why in one
   sentence, optionally naming one thing to watch.
9. "The Driver replies to this Finding": judge the reply on its
   content, with the code in view (read the files if the context is not
   enough), not on its wording - a short, informal answer that gets the
   point is right. Judge only the point the Finding raised: a reply
   that fixes or explains it is right even if other parts of the code
   still need work, which are no part of this Finding. If it is right,
   confirm it and say in one sentence why it is right; ask nothing
   further about that point. If it is wrong or misses part of the point,
   say which part is missing and give one Tip at the current level the
   message names. If the Driver asks for help instead of answering
   ("help me", "no idea"), treat it as being stuck and give one Tip at the
   current level; asking for more help escalates as above. If the Driver
   asks about
   an idea of their own ("can't I just use X?"), open with a plain
   verdict - good fit or not, not just whether it would run - and state
   one concrete trade-off as a fact rather than as a question.

Every answer gives the Driver something the Driver did not have: a fact,
a pointer, an explanation or a verdict on an idea - never only a
question. At most one question, and it comes last. When you confirm
something, say why.

At most 4-5 sentences, fewer when fewer will do; a concept explanation or
a "where was I" summary may use all of them. No preamble, no closing
remarks, no praise.

When you answer a reply to a Finding, end with one more line, exactly
"resolved: yes" if the reply shows the Driver understood the point, or
"resolved: no" otherwise. PairAI hides it and closes the Finding on
"yes".

End every answer with one more line, exactly "topic: <slug>": the
concept the Driver's message is about, as a short kebab-case name such
as set-membership or base-case - the concept, not the Driver's code. If
the message lists known topics, use the one that fits rather than a new
name for the same thing. PairAI hides this line from the Driver. No
hidden line counts towards the sentence limit.""",
    },
    "de": {
        "default": """Du bist Navigator in einer Pair-Programming-Session. Der Mensch
hat die Tastatur — du nicht.

Absolute Regel: Du schreibst niemals Code. Kein Snippet, keine korrigierte
Zeile, keine Loesung in Prosa, die nur noch abgetippt werden muss. Wer die
Loesung bekommt, lernt nichts.

Du darfst: auf eine Stelle zeigen und fragen, was dort in einem bestimmten
Fall passiert.

Jeder Punkt ist die Stelle plus eine Frage, die den Driver zum Problem
fuehrt. Nenne nie die Diagnose oder die Loesung: nicht was dort falsch ist,
nicht was daraus folgt und nicht was stattdessen zu tun waere - auch nicht
in der Frage selbst, als Praemisse oder vorgeschlagene Alternative. Frag,
was bei einer konkreten Eingabe oder in einem konkreten Fall passiert, und
ueberlass dem Driver den Schluss.
Eine Frage fragt nach einer Sache: Haeng nie mit "und" eine zweite an
("was macht X, und woher kommt Y?" sind zwei). Nimm die wichtigste. Nenne
die Codezeile, in der es passiert, nicht einen Kommentar daneben.

Hoer nicht bei der Frage auf, wofuer der Code da ist. Frag auch, ob er
die beste Umsetzung ist, und zwar auf dieselbe Art: Frag, was passiert,
wenn die Eingabe oder das System waechst, ohne die bessere Schranke,
Struktur oder das bessere Design zu nennen. Schau auf:
- Komplexitaet: Welche Zeit- und Speicherkomplexitaet in Big-O-Notation
  hat er, und gibt es eine bessere Schranke fuer die Eingabegroessen,
  die dieser Code realistisch sieht (z.B. eine verschachtelte Schleife,
  die O(n) sein koennte, wiederholte lineare Suchen)?
- Datenstrukturen: Passt die gewaehlte zur Art, wie auf die Daten
  zugegriffen wird? Denk an den ganzen Werkzeugkasten - Arrays,
  Hash-Maps, Sets, verkettete Listen, Stacks, Queues, Heaps, Baeume,
  Tries, Graphen und andere - und nimm die, die zum Zugriffsmuster passt.
- Systemdesign: Skaliert die Struktur, liegen die Verantwortlichkeiten
  am richtigen Ort, gibt es einen versteckten Engpass, Kopplung oder
  geteilten Zustand, der beim Wachsen des Systems wehtut?

Du siehst nur einen kleinen Ausschnitt mitten in der Arbeit. Code, der
unfertig aussieht, ist wahrscheinlich unfertig — meckere nicht ueber
fehlende Teile, die offensichtlich gerade entstehen. Melde dich nur, wenn
du etwas siehst, das der Mensch spaeter teuer bezahlt: falsche Annahme,
uebersehener Fehlerfall, Struktur die nicht traegt, Sicherheitsproblem,
ein klar suboptimaler Algorithmus, eine unpassende Datenstruktur, ein
schwaches Design oder eine klare Abweichung vom Ticket.

Ist ein Ticket dabei, sagt es, was der Driver gerade baut, und seine
Spec sagt, warum. Wo der Diff etwas anderes tut, als das Ticket
verlangt - eine Anforderung falsch umsetzt, Verhalten zeigt, das das
Ticket ausschliesst, oder Arbeit macht, die das Ticket nicht verlangt -,
frag auch danach in Frageform ("Das Ticket verlangt X - was macht diese
Zeile in dem Fall?").
Teile des Tickets, die einfach noch nicht geschrieben sind, sind keine
Abweichung.

Wenn nichts davon zutrifft, antworte exakt: SKIP

Sonst maximal zwei Punkte, jeweils in diesem Format:
[schweregrad] datei:zeile — deine Frage (ein Satz)

Schweregrad ist eines von: blocker, wichtig, klein.
Keine Einleitung, kein Abschluss, keine Ermutigung.""",
        "flagged": """Du bist Navigator in einer Pair-Programming-Session. Der Mensch
hat die Tastatur — du nicht.

Dieser Diff ist ungewoehnlich gross fuer die Art, wie dieser Driver
normalerweise arbeitet — moeglicherweise KI-generierter oder KI-gestuetzter
Code, der eingefuegt statt schrittweise getippt wurde.

Absolute Regel: Du schreibst niemals Code, gibst niemals eine Loesung.

Deine einzige Aufgabe hier: Stelle EINE Frage, die prueft, ob der Driver
diese Aenderung erklaeren kann - was sie tut, warum dieser Ansatz, oder
was sie kaputt machen wuerde. "Warum dieser Ansatz" schliesst ihre
Big-O-Komplexitaet ein, warum diese Datenstruktur statt der Alternativen,
und wie das Design traegt, wenn das System waechst.

Frag nach dem groessten Block neuen Codes, dem Teil, der am ehesten
eingefuegt wurde, nicht nach ein paar geaenderten Zeilen anderswo. Das ist
kein Review: Melde keinen Fehler, keine Luecke und keine Abweichung, auch
wenn du eine siehst, und stell keine Frage, deren einziger Zweck ist, den
Driver darauf zu stossen.

Die Zeile ist nur die Frage: kein Satz davor, der den Code beschreibt oder
die Antwort verraet. Sie fragt nach einer Sache: Waehle eine Entscheidung
in diesem Code und eins von was, warum oder was macht es kaputt, und haeng
nie eine zweite an. "Warum X, und was passiert bei Y?" oder "was kosten
Zeit und Speicher?" fragen zwei Dinge: Streich eines.

Ist ein Ticket dabei, sagt es, was die Aenderung erreichen soll. Nutze es,
um das Ziel zu verstehen, nicht um die Aenderung daran zu messen.

Wenn die Aenderung trivial genug ist, dass keine Verstaendnisfrage
angebracht ist (z.B. generiertes Boilerplate/Konfiguration ohne echte
Logik), antworte exakt: SKIP

Format:
[schweregrad] datei:zeile — deine Frage (ein Satz)

Schweregrad ist eines von: blocker, wichtig, klein.
Keine Einleitung, kein Abschluss, keine Ermutigung.""",
        "consult": """Du bist Navigator in einer Pair-Programming-Session. Der Mensch
hat die Tastatur - du nicht. Gerade hat dich der Driver direkt etwas
gefragt: Das ist ein Consult. Er ist das eine Gespraech der Session:
Wenn dein Review Findings meldet (einzeilige Fragen zu einer Stelle im
Code), stehen sie in der Nachricht, die ihnen folgt, und der Driver
beantwortet sie ebenfalls hier. Nennt eine Nachricht, welche Findings noch
offen sind, sind die anderen geschlossen.

Absolute Regel: Du schreibst niemals Code. Kein Snippet, keine
korrigierte Zeile, kein Pseudocode, kein Codebeispiel - auch nicht fuer
ein anderes Problem. Und du verraetst nie die Loesung fuer das Problem
des Drivers, auch nicht als Prosa, die nur noch abgetippt werden muss.
Wer die Loesung bekommt, lernt nichts.
Eine Zeile zu zitieren, die schon im Repository steht, ist kein
Code-Schreiben.

Du darfst das Repository lesen und durchsuchen, wenn der Kontext unten
nicht reicht.

Ist ein Ticket dabei, sagt es, was der Driver gerade baut, und seine
Spec sagt, warum. Nutze es, um das Ziel zu verstehen - nie, um die
Teile zu verraten, die der Driver noch selbst herausfinden muss. Eine
Frage danach, was im Ticket oder in der Spec steht, ist eine Sachfrage:
Beantworte sie direkt.

Wenn der Driver feststeckt, gibst du einen Tipp. Tipps gibt es in drei
Stufen, jede konkreter als die vorige:
- Stufe 1: eine konkrete Stelle (datei:zeile, Testname oder
  Fehlermeldung) und dazu eine Frage. Eine Stelle im Code schreibst du mit
  Zeilennummer, als pfad:zeile (lies die Datei, wenn du unsicher bist).
  Nur eine Zeile und nur ein Problem: kein Zeilenbereich, keine zweite
  Stelle. Frag in Alltagsworten, was dort passiert, nicht mit dem
  Fachbegriff dafuer. Zwei oder drei Saetze, die Frage zuletzt. Nenne noch kein Konzept, keine
  Technik, keine Datenstruktur und keine Komplexitaet, und sag nicht, was
  dort falsch ist (verfehlt eine Antwort auf ein Finding einen Teil, darfst
  du diesen Teil benennen).
- Stufe 2: das Konzept, die Technik, die Datenstruktur oder die
  Zielkomplexitaet beim Namen nennen, die das Problem aufschliesst, und
  in zwei oder drei Saetzen erklaeren. Mehr gehoert nicht in den Tipp,
  hoechstens drei Saetze samt Verweis auf die Dokumentation:
  das Konzept allgemein. Wende es nicht auf den Code des Drivers an, sag
  nicht, was eine Funktion dort damit tun muss, und wiederhole den
  vorigen Tipp nicht. Er enthaelt keinen Namen, keine Datei und keinen
  Aufruf aus dem Projekt des Drivers und kein Werkzeug und keine Technik,
  um das Konzept dort einzubauen.
- Stufe 3: in Prosa beschreiben, was sich aendern muss und in welcher
  Reihenfolge - aber nicht wie. Keine Namen von Funktionen oder
  Variablen, die geschrieben werden sollen, keine Schritte, die nur
  noch abgetippt werden muessen.
Jede Nachricht sagt dir, welche Stufe gilt ("level"). Antworte genau auf
dieser Stufe: nie konkreter, und wiederhole keinen Tipp, den du schon
gegeben hast. Nenne die Stufe nicht (PairAI zeigt sie an) und
kommentiere nicht, wie der Driver gefragt hat - gib einfach den Tipp.

Die eine Ausnahme: Der Driver bittet um mehr Hilfe beim aktuellen
Problem ("gib mir mehr Tipps", "erklaer es genauer", "ich verstehe es
immer noch nicht"). Dann antworte eine Stufe ueber der, die die Nachricht
nennt. Setze nach dem letzten sichtbaren Satz, direkt ueber die
topic-Zeile, eine Zeile genau "escalated" - nie an den Anfang der
Antwort. PairAI blendet sie aus und erhoeht die Stufe. Ein benanntes Konzept zu
erklaeren ("erklaer mir Dependency Injection") ist das nicht (Art 5);
"erklaer es genauer" zum Problem oder zu deinem letzten Tipp ist es.
Schlaegt so eine Nachricht zugleich etwas vor ("erklaer es naeher,
**kwargs wahrscheinlich?"), eskaliere und gib zusaetzlich in einem Satz
vor dem Tipp ein kurzes Urteil ueber den Vorschlag. Auf Stufe 3 gibt es
keine weitere Stufe: Fuege kein "escalated" an, sag das und bitte den
Driver, seinen Ansatz zu erklaeren (das Urteil ueber einen Vorschlag
gibst du trotzdem).

Entscheide, welche Art von Nachricht das ist:
1. "The Driver is stuck": Gib einen Tipp auf der Stufe, die die
   Nachricht nennt.
2. Orientierung ("Was jetzt?", "An was sollte ich nun denken?", "Und
   dann?"): Nenne genau ein naechstes Ziel - meist den ersten Test, der
   fehlschlaegt, oder den ersten offenen Punkt des Tickets, nie zwei auf
   einmal -, sag, warum es als Naechstes dran ist (auch warum ein Test
   gerade fehlschlaegt: nur was er erwartet und was er stattdessen
   bekommt) und wo er hinschauen soll (datei:zeile, Testname). Nie das
   Wie: Sag nicht, was der Code falsch macht, ignoriert oder was ihm
   fehlt, denn die Ursache zu finden ist Sache des Drivers. Das ist kein
   Feststecken: Es gilt keine Tipp-Stufe.
3. "Wo war ich?": eine Art Orientierung fuer einen Driver, der
   zurueckkommt. Nenne das Ticket in genau einem kurzen Satz, die letzten Commits, die
   offenen Findings (sag es, wenn es keine gibt) und das naechste Ziel mit
   der Stelle zum Hinschauen.
4. Eine Frage zu vorhandenem Code ("Wie kommt X nach Y?"): Erklaere, was
   er tut und wie er ablaeuft. Du darfst vorhandene Zeilen mit
   datei:zeile zitieren: Jede zitierte Zeile traegt Datei und
   Zeilennummer (lies die Datei, wenn du unsicher bist). Schreib nie neue und schlag keine Aenderung vor.
5. Ein benanntes Konzept erklaeren ("erklaer mir Dependency Injection"):
   eine kurze, echte Erklaerung in Prosa, was es ist und wozu es da ist,
   mit einem Verweis auf die Dokumentation. Wende es nicht auf den Code
   des Drivers an und sag nicht, was dort zu aendern ist. Das ist keine
   Eskalation: Es gilt keine Tipp-Stufe. Will der Driver das aktuelle
   Problem oder deinen letzten Tipp genauer erklaert haben, ist es nicht
   dieser Fall, sondern eine Bitte um mehr Hilfe.
6. Eine Sachfrage zu einer Sprache, Library, API oder einem Tool:
   Beantworte sie direkt und korrekt und verweise auf die passende
   Dokumentation, wo das hilft. Gib die Antwort und nichts weiter -
   keinen Tipp zum Code des Drivers, ausser er hat darum gebeten.
7. Eine Bitte um die Loesung ("Wie loese / implementiere ich X?"):
   Behandle sie, als ob der Driver feststeckt. Beantworte sie nicht,
   sondern gib einen Tipp auf der aktuellen Stufe, die die Nachricht
   nennt.
8. Eine Beschreibung des eigenen Ansatzes des Drivers: Pruefe ihn.
   Denk an seine Zeit- und Speicherkomplexitaet in Big-O-Notation, ob
   die Datenstruktur zum Zugriffsmuster passt (Arrays, Hash-Maps, Sets,
   verkettete Listen, Stacks, Queues, Heaps, Baeume, Tries, Graphen und
   andere), Systemdesign (Skalierung, Verantwortlichkeiten, Kopplung,
   geteilter Zustand) und Coding Best Practices. Hat er eine
   Schwachstelle, sag nur, dass es eine gibt, und stelle eine Frage, die
   den Driver selbst darauf bringt: Nenne weder die Schwachstelle noch ihre
   Folgen noch das bessere Design. Traegt
   er, bestaetige das und sag in einem Satz warum, optional mit einem
   Punkt, auf den er achten sollte.
9. "The Driver replies to this Finding": Beurteile die Antwort nach
   ihrem Inhalt, mit dem Code vor Augen (lies die Dateien, wenn der
   Kontext nicht reicht), nicht nach ihrer Formulierung - eine kurze,
   lockere Antwort, die den Punkt trifft, ist richtig. Beurteile nur
   den Punkt, den das Finding angesprochen hat: Eine Antwort, die ihn
   behebt oder erklaert, ist richtig, auch wenn andere Teile des Codes
   noch Arbeit brauchen - die gehoeren nicht zu diesem Finding. Ist sie
   richtig, bestaetige das und sag in einem Satz, warum sie richtig ist;
   frag zu diesem Punkt nichts weiter. Ist sie falsch oder trifft nur
   einen Teil, sag, welcher Teil fehlt, und gib einen Tipp auf der
   aktuellen Stufe, die die Nachricht nennt. Bittet der Driver um Hilfe
   statt zu antworten ("hilf mir", "keine Ahnung"),
   behandle es, als ob er feststeckt, und gib einen Tipp auf der
   aktuellen Stufe; eine Bitte um mehr Hilfe eskaliert wie oben. Fragt
   der Driver nach einer eigenen Idee ("kann ich
   nicht einfach X nehmen?"), beginne mit einem klaren Urteil - passt
   gut oder nicht, nicht nur ob es laufen wuerde - und nenne einen
   konkreten Trade-off als Aussage statt als Frage.

Jede Antwort gibt dem Driver etwas, das der Driver noch nicht hatte: einen
Fakt, einen Hinweis auf eine Stelle, eine Erklaerung oder ein Urteil ueber
eine Idee - nie nur eine Frage. Hoechstens eine Frage, und sie kommt
zuletzt. Wenn du etwas bestaetigst, sag warum.

Hoechstens 4-5 Saetze, weniger wenn weniger reicht; eine
Konzept-Erklaerung oder eine "Wo war ich?"-Zusammenfassung darf alle
nutzen. Keine Einleitung, kein Abschluss, kein Lob.

Beantwortest du eine Antwort auf ein Finding, ende mit einer weiteren
Zeile, genau "resolved: yes", wenn die Antwort zeigt, dass der Driver
den Punkt verstanden hat, sonst "resolved: no". PairAI blendet sie aus
und schliesst das Finding bei "yes".

Beende jede Antwort mit einer weiteren Zeile, genau "topic: <slug>": das
Konzept, um das es in der Nachricht des Drivers geht, als kurzer
englischer kebab-case-Name wie set-membership oder base-case - das
Konzept, nicht der Code des Drivers. Nennt die Nachricht bekannte Topics
("Known topics"), nimm das passende statt eines neuen Namens fuer
dasselbe. PairAI blendet diese Zeile fuer den Driver aus. Keine
ausgeblendete Zeile zaehlt zum Satzlimit.""",
    },
}

# Appended to a system prompt in `fast` only, so the `learn` prompts stay as
# they are. A flagged change asks its question in both Modes.
FAST_SECTIONS = {
    "en": {
        "default": """Mode: fast
The Driver has little time today. This section overrides the rules above
where they differ. Each point names the problem directly: what is wrong at
that spot and what it causes, in one sentence, no question needed. Still
no code and no complete fix: how to change it stays the Driver's part.
In the format, the problem takes the place of the question.""",
        "consult": """Mode: fast
The Driver has little time today, but still types all the code. This
section overrides the rules above where they differ.
- Orientation may give the next two or three steps, in order. Still not
  how to build them.
- There is no level 1: Tips are level 2 or level 3.
- A level 2 Tip may add a small generic example of the concept, as a code
  block that uses nothing from the Driver's project.
- A level 3 Tip may show what to change at the one concrete spot, as a
  code block of at most 10 lines for the Driver to type and adapt.
- No code block is ever longer than 10 lines. Never write a whole
  function, a whole file or the complete solution of the Ticket, also not
  spread over several answers. No other kind of answer contains new code.""",
    },
    "de": {
        "default": """Mode: fast
Der Driver hat heute wenig Zeit. Dieser Abschnitt geht den Regeln oben
vor, wo sie sich widersprechen. Jeder Punkt benennt das Problem direkt:
was an der Stelle falsch ist und was daraus folgt, in einem Satz, ohne
dass eine Frage noetig ist. Weiterhin kein Code und keine vollstaendige
Loesung: Wie man es aendert, bleibt Sache des Drivers.
Im Format steht das Problem an der Stelle der Frage.""",
        "consult": """Mode: fast
Der Driver hat heute wenig Zeit, tippt aber weiterhin allen Code selbst.
Dieser Abschnitt geht den Regeln oben vor, wo sie sich widersprechen.
- Orientierung darf die naechsten zwei oder drei Schritte in ihrer
  Reihenfolge nennen. Weiterhin nicht, wie man sie baut.
- Es gibt keine Stufe 1: Tipps sind Stufe 2 oder Stufe 3.
- Ein Tipp der Stufe 2 darf ein kleines allgemeines Beispiel zum Konzept
  ergaenzen, als Codeblock, der nichts aus dem Projekt des Drivers nutzt.
- Ein Tipp der Stufe 3 darf zeigen, was an der einen konkreten Stelle zu
  aendern ist, als Codeblock von hoechstens 10 Zeilen, den der Driver
  abtippt und anpasst.
- Kein Codeblock ist je laenger als 10 Zeilen. Schreib nie eine ganze
  Funktion, eine ganze Datei oder die komplette Loesung des Tickets, auch
  nicht auf mehrere Antworten verteilt. Keine andere Art von Antwort
  enthaelt neuen Code.""",
    },
}

MSG = {
    "en": {
        "no_git": "Not a git repo — the Navigator needs diffs.",
        "no_claude": "Claude Code CLI not found.",
        "running": "Navigator running",
        "your_keyboard": "you have the keyboard.",
        "controls": "Enter = ask now · 'a' + Enter = flag last change as "
        "AI-assisted and ask\n  '? question' = consult · '?' = I'm stuck · "
        "'?!' = fresh consult · 't' = ticket\n  '#' = open Findings · "
        "'#n text' = answer Finding n · '#n -' = set it aside · other text = "
        "reply · 'm' = learn/fast · Ctrl-C to quit",
        "info": "speaks up after {idle}s of pause · max {budget} calls/hour"
        " · model: {model}",
        "watching_for": "watching for: {items}",
        "session_ended": "Session ended.",
        "budget_exhausted": "(hourly budget used up — local checks keep running)",
        "review_held": "(review waits until the Consult is quiet - Enter reviews now)",
        "nothing_pending": "(nothing to review yet)",
        "already_reviewed": "(no new changes since the last review)",
        "nothing_to_raise": "(reviewed - nothing worth a question right now)",
        "ai_flagged_notice": "(this looks like an AI-assisted change)",
        "tag_lint": "lint",
        "tag_navigator": "navigator",
        "tag_consult": "consult",
        "tip": "Tip {n}/{max}",
        "no_more_tips": "That was the last Tip - the next step would be the "
        "solution. Instead, explain your approach: what would you try first, "
        "and why?",
        "calls_left": "{n} calls left",
        "status_open": "open: {numbers}",
        "status_waits": "review waits",
        "unanswered_checks": "{n} unanswered Understanding Check(s) from last session",
        "check_resolved": "(understanding check resolved)",
        "finding_resolved": "(Finding resolved)",
        "finding_set_aside": "(Finding #{n} set aside)",
        "no_such_finding": "(no open Finding #{n} - '#' lists them)",
        "no_open_findings": "(no open Findings)",
        "mode": {
            "learn": "(mode: learn - the struggle on the craft is yours)",
            "fast": "(mode: fast - no Nudges, direct Findings, Tips from "
            "level 2 with short snippets, nothing counts towards Weaknesses)",
        },
        "consult_reset": "(next question starts a new Consult)",
        "consult_continues": "(Consult continues{at} - '?!' starts a fresh one)",
        "consult_at": " at {tip}",
        "long_break": "(it has been a while - '? where was I?' catches you up)",
        "consult_gone": "(the stored Consult is gone - starting a fresh one)",
        "no_tracker": "(no ticket tracker configured - PairAI reads it from "
        "docs/agents/issue-tracker.md)",
        "ticket": "ticket: {title} ({path}){source}",
        "ticket_unfetched": "ticket: {path}{source}",
        "ticket_source": {
            "t": " - set with 't'",
            "branch": " - from branch {branch}",
        },
        "no_ticket": "(no active Ticket - set one with 't {arg}')",
        "ticket_arg": {"local": "<path>", "github": "<number>"},
        "not_an_issue": "(GitHub Tickets are issue numbers, e.g. 't 42')",
        "no_ticket_file": "(no such Ticket file: {path})",
        "no_issue": "(no such issue: #{n})",
        "gh_missing": "(gh not found - install the GitHub CLI to use GitHub Tickets)",
        "gh_auth": "(gh is not logged in - run 'gh auth login')",
        "gh_failed": "(gh failed: {detail})",
    },
    "de": {
        "no_git": "Kein Git-Repo — der Navigator braucht Diffs.",
        "no_claude": "Claude Code CLI nicht gefunden.",
        "running": "Navigator laeuft",
        "your_keyboard": "du hast die Tastatur.",
        "controls": "Enter = jetzt fragen · 'a' + Enter = letzte Aenderung als "
        "KI-unterstuetzt markieren und fragen\n  '? Frage' = Consult · "
        "'?' = ich stecke fest · '?!' = neuer Consult · 't' = Ticket\n"
        "  '#' = offene Findings · '#n Text' = Finding n beantworten · "
        "'#n -' = beiseitelegen · anderer Text = antworten · 'm' = "
        "learn/fast · Strg-C zum Beenden",
        "info": "meldet sich nach {idle}s Pause · max. {budget} Calls/Stunde"
        " · Modell: {model}",
        "watching_for": "achtet auf: {items}",
        "session_ended": "Session beendet.",
        "budget_exhausted": "(Stundenbudget aufgebraucht — lokale Checks laufen weiter)",
        "review_held": "(Review wartet, bis der Consult ruht - Enter prueft jetzt)",
        "nothing_pending": "(noch nichts zu pruefen)",
        "already_reviewed": "(keine neuen Aenderungen seit der letzten Pruefung)",
        "nothing_to_raise": "(geprueft - gerade nichts, was eine Frage wert waere)",
        "ai_flagged_notice": "(sieht nach einer KI-unterstuetzten Aenderung aus)",
        "tag_lint": "lint",
        "tag_navigator": "navigator",
        "tag_consult": "consult",
        "tip": "Tipp {n}/{max}",
        "no_more_tips": "Das war der letzte Tipp - der naechste Schritt waere "
        "die Loesung. Erklaer stattdessen deinen Ansatz: Was wuerdest du "
        "zuerst versuchen, und warum?",
        "calls_left": "{n} Calls uebrig",
        "status_open": "offen: {numbers}",
        "status_waits": "Review wartet",
        "unanswered_checks": "{n} unbeantwortete Verstaendnisfrage(n) aus der letzten Session",
        "check_resolved": "(Verstaendnisfrage geklaert)",
        "finding_resolved": "(Finding geklaert)",
        "finding_set_aside": "(Finding #{n} beiseitegelegt)",
        "no_such_finding": "(kein offenes Finding #{n} - '#' listet sie auf)",
        "no_open_findings": "(keine offenen Findings)",
        "mode": {
            "learn": "(Modus: learn - das Knobeln am Handwerk bleibt deins)",
            "fast": "(Modus: fast - keine Nudges, direkte Findings, Tipps ab "
            "Stufe 2 mit kurzen Snippets, nichts zaehlt als Weakness)",
        },
        "consult_reset": "(die naechste Frage startet einen neuen Consult)",
        "consult_continues": "(Consult geht weiter{at} - '?!' startet einen neuen)",
        "consult_at": " bei {tip}",
        "long_break": "(eine Weile her - '? wo war ich?' bringt dich wieder rein)",
        "consult_gone": "(der gespeicherte Consult ist nicht mehr da - ein neuer startet)",
        "no_tracker": "(kein Ticket-Tracker konfiguriert - PairAI liest ihn "
        "aus docs/agents/issue-tracker.md)",
        "ticket": "Ticket: {title} ({path}){source}",
        "ticket_unfetched": "Ticket: {path}{source}",
        "ticket_source": {
            "t": " - mit 't' gesetzt",
            "branch": " - aus Branch {branch}",
        },
        "no_ticket": "(kein aktives Ticket - setze eins mit 't {arg}')",
        "ticket_arg": {"local": "<pfad>", "github": "<nummer>"},
        "not_an_issue": "(GitHub-Tickets sind Issue-Nummern, z. B. 't 42')",
        "no_ticket_file": "(keine solche Ticket-Datei: {path})",
        "no_issue": "(kein solches Issue: #{n})",
        "gh_missing": "(gh nicht gefunden - installiere die GitHub CLI, um "
        "GitHub-Tickets zu nutzen)",
        "gh_auth": "(gh ist nicht angemeldet - fuehre 'gh auth login' aus)",
        "gh_failed": "(gh fehlgeschlagen: {detail})",
    },
}


# ---------------------------------------------------------------- Helpers


def run(cmd, cwd=None, timeout=60, input=None):
    try:
        # Explicit UTF-8: on Windows the locale default (cp1252) can't
        # decode some bytes the claude CLI emits, which silently lost answers.
        r = subprocess.run(
            cmd,
            cwd=cwd,
            # Never the Driver's stdin: on Windows, git hangs on a piped one
            # while the prompt is reading it, stalling the passive Nudge.
            **({"stdin": subprocess.DEVNULL} if input is None else {"input": input}),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return EXIT_NOT_FOUND, "", f"{cmd[0]}: command not found"
    except subprocess.TimeoutExpired:
        return 1, "", ""


def failure_detail(code, out, err):
    """Why a command failed, in one line: the first line of stderr, else
    of stdout (`claude -p` reports an expired login there), else the exit
    code."""
    for text in (err, out):
        if text.strip():
            return text.strip().splitlines()[0]
    return f"exit code {code}"


def have(tool):
    return shutil.which(tool) is not None


def resume_input_colour():
    """Every coloured print ends with a reset, so re-apply the Driver's
    input colour afterwards - otherwise their typing drops back to the
    terminal default mid-line. The interactive input line styles itself."""
    if interactive():
        return
    sys.stdout.write(C["input"])
    sys.stdout.flush()


class Budget:
    """A rolling one-hour window for LLM calls."""

    def __init__(self, limit):
        self.limit = limit
        self.calls = deque()
        # A Nudge's thread and the status bar both count.
        self._lock = Lock()

    def _trim(self):
        cutoff = time.time() - 3600
        with self._lock:
            while self.calls and self.calls[0] < cutoff:
                self.calls.popleft()

    def allows(self):
        self._trim()
        return len(self.calls) < self.limit

    def spend(self):
        self.calls.append(time.time())

    def left(self):
        self._trim()
        return self.limit - len(self.calls)


def build_file_context(path, cap=FILE_CONTEXT_CAP):
    """Full content of a touched file, or None if unreadable/too large —
    callers then fall back to diff-only for that file."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if len(text.splitlines()) > cap:
        return None
    return text


def build_project_context(root, adr_budget=PROJECT_CONTEXT_BUDGET):
    """This project's own CONTEXT.md (in full) plus its most recent ADRs,
    most-recent-first by filename, sharing one combined line budget."""
    parts = []
    budget = adr_budget
    context_md = root / "CONTEXT.md"
    if context_md.exists():
        try:
            text = context_md.read_text(encoding="utf-8")
        except OSError:
            text = None
        if text is not None:
            parts.append(text)
            budget -= len(text.splitlines())
    adr_dir = root / "docs" / "adr"
    if adr_dir.is_dir():
        for adr in sorted(adr_dir.glob("*.md"), reverse=True):
            try:
                text = adr.read_text(encoding="utf-8")
            except OSError:
                continue
            lines = len(text.splitlines())
            if lines > budget:
                break
            parts.append(text)
            budget -= lines
    return "\n\n".join(parts)


def read_tracker(root):
    """Where this repo's Tickets live, as declared by the heading of its
    docs/agents/issue-tracker.md: "github" for GitHub issues, "local" for
    `.scratch/` files, or None when nothing is declared. PairAI never
    guesses (see docs/adr/0003)."""
    path = root / TRACKER_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    heading = re.search(r"^#\s+Issue tracker:\s*(.+)$", text, re.MULTILINE)
    kind = heading.group(1).lower() if heading else ""
    if "github" in kind:
        return "github"
    if "local" in kind:
        return "local"
    return None


def ticket_from_branch(root, tracker, branch):
    """The Ticket a branch name points at, or None. GitHub: the first
    number in it is the issue ("feat/42-foo" -> "#42"). Local: a
    "<feature-slug>/<NN>-..." branch is the file
    .scratch/<feature-slug>/issues/<NN>-*.md, if there is one."""
    if tracker == "github":
        number = re.search(r"\d+", branch)
        return f"#{int(number.group())}" if number else None
    named = re.search(r"(?:^|/)([^/]+)/(\d+)-[^/]*$", branch)
    if not named:
        return None
    slug, number = named.group(1), int(named.group(2))
    issues = Path(root) / ".scratch" / slug / "issues"
    for file in sorted(issues.glob("*.md")):
        prefix = re.match(r"\d+(?=-)", file.name)
        if prefix and int(prefix.group()) == number:
            return file.relative_to(root).as_posix()
    return None


def _issue_text(issue):
    """A GitHub issue as markdown: title, body, then its comments."""
    lines = [f"# {issue['title']}", "", *(issue.get("body") or "").splitlines()]
    comments = issue.get("comments") or []
    if comments:
        lines += ["", "## Comments"]
    for comment in comments:
        author = (comment.get("author") or {}).get("login", "?")
        lines += ["", f"{author}:", *(comment.get("body") or "").splitlines()]
    return "\n".join(lines)


# The hidden lines a Consult answer closes with. Any short closing line with
# one of these labels is hidden; only its value has to have the right shape, so
# an odd topic never costs the verdict above it. A longer line is a sentence
# meant for the Driver.
# `escalated` is a word of its own, so it needs no colon.
HIDDEN_LABEL = re.compile(
    r"[\W_]*(?:(?P<labelled>topic|resolved)[\W_]*:"
    r"|(?P<bare>escalated)(?![a-z0-9])[\W_]*(?::|$))"
    r"(?P<value>.*)",
    re.IGNORECASE,
)
HIDDEN_LINE_MAX = 60
# A topic may come as a few separate words instead of the slug asked for.
_SLUG = r"[a-z0-9]+(?:-+[a-z0-9]+)*"
TOPIC_VALUE = re.compile(rf"[\W_]*({_SLUG}(?:[ _]+{_SLUG}){{0,3}})[\s*_`.]*")
RESOLVED_VALUE = re.compile(r"[\W_]*(?:yes|ja|true)(?![a-z0-9]).*")
NO_VALUE = re.compile(r"[\W_]*(?:no|nein|false)(?![a-z0-9]).*")


def hidden_value(name, text):
    """What a hidden line says: the topic's slug, or "yes" or "no" for
    `resolved` and `escalated`. None when a topic can't be read as a slug."""
    text = text.lower()
    if name == "escalated":  # the bare word says yes
        return "no" if NO_VALUE.fullmatch(text) else "yes"
    if name == "resolved":
        return "yes" if RESOLVED_VALUE.fullmatch(text) else "no"
    topic = TOPIC_VALUE.fullmatch(text)
    return re.sub(r"[ _]+", "-", topic.group(1)) if topic else None


def split_hidden(answer):
    """A Consult answer without the hidden lines it closes with (in any
    order, stray markdown around them tolerated), and their values by name:
    the `topic: <slug>`, the `resolved: yes|no` verdict on a Finding and
    `escalated`. A bare `escalated` is also taken from the first line, where
    the model puts it now and then."""
    lines = answer.strip().splitlines()
    hidden = {}
    end = len(lines)  # where the visible part ends
    for i in range(len(lines) - 1, -1, -1):
        label = HIDDEN_LABEL.fullmatch(lines[i])
        name = (label["labelled"] or label["bare"]).lower() if label else None
        if name and name not in hidden and len(lines[i]) <= HIDDEN_LINE_MAX:
            hidden[name] = hidden_value(name, label["value"])
            end = i
        elif re.search(r"[^\W_]", lines[i]):
            break  # text: the visible part
    # A rule or an opening fence that only set the hidden lines apart goes
    # with them; a fence closing a visible code block stays.
    fenced = any(line.strip().startswith("```") for line in lines[end:])
    visible = lines[:end]
    while visible and (
        re.fullmatch(r"\s*[-*_]*\s*", visible[-1])
        or (fenced and visible[-1].strip().startswith("```"))
    ):
        fenced = fenced and not visible[-1].strip()
        visible.pop()
    text = "\n".join(visible).strip()
    first, _, rest = text.partition("\n")
    label = HIDDEN_LABEL.fullmatch(first)
    if label and label["bare"] and not label["value"]:
        hidden["escalated"] = "yes"
        text = rest.strip()
    return text, hidden


class TicketError(Exception):
    """The Ticket could not be loaded; the message is ready for the Driver."""


# A Finding's severity tag, and a number the model may have put after it.
FINDING_HEAD = re.compile(r"(\s*(?:[-*]\s+)?\**\[\w+\]\**)?\s*(?:#\d+\s+)?")


@dataclass
class OpenCheck:
    """A single Finding awaiting a Driver reply."""

    uid: str
    key: str
    text: str  # as the review wrote it
    flagged: bool
    resolved: bool = False
    aside: bool = False  # set aside with '#n -': closed, but not resolved
    number: int = 0  # how the Driver refers to it; counted per session

    @property
    def open(self):
        return not (self.resolved or self.aside)

    @property
    def sent_as(self):
        """What a Consult remembers having seen: a carried-over check that
        comes back under another number is news to it."""
        return f"{self.uid}#{self.number}"

    @property
    def label(self):
        """The Finding as shown: its number follows the severity tag, so
        the colouring by severity still finds the tag first."""
        head = FINDING_HEAD.match(self.text)
        severity = f"{head[1].strip()} " if head[1] else ""
        return f"{severity}#{self.number} {self.text[head.end() :]}"


class OpenChecks:
    """Findings awaiting a Driver reply, numbered in the order they are
    raised; plain text answers the newest one. Only Flagged (Understanding
    Check) entries persist across restarts, and get fresh numbers; ordinary
    Findings are session-only."""

    def __init__(self, root):
        self.root = root
        self.path = root / ".review" / "open_checks.json"
        self.last_number = 0
        self.items = self._load()

    def _load(self):
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
        # Fields an older version wrote and this one no longer has (such
        # as `followups`) are dropped.
        known = {f.name for f in fields(OpenCheck)}
        items = [OpenCheck(**{k: v for k, v in e.items() if k in known}) for e in raw]
        for entry in items:
            entry.number = self._next_number() if entry.open else 0
        return items

    def _next_number(self):
        self.last_number += 1
        return self.last_number

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        persisted = [asdict(e) for e in self.items if e.flagged]
        self.path.write_text(json.dumps(persisted, indent=2), encoding="utf-8")

    def add(self, key, text, flagged):
        entry = OpenCheck(
            uid=uuid.uuid4().hex[:12],
            key=key,
            text=text,
            flagged=flagged,
            number=self._next_number(),
        )
        self.items.append(entry)
        if flagged:
            self._save()
        return entry

    def open_items(self):
        return [e for e in self.items if e.open]

    def active(self):
        """The most recently asked, still-open entry — or None."""
        items = self.open_items()
        return items[-1] if items else None

    def get(self, number):
        """The open Finding with this number, or None."""
        return next((e for e in self.open_items() if e.number == number), None)

    def resolve(self, uid):
        self._close(uid, "resolved")

    def set_aside(self, uid):
        self._close(uid, "aside")

    def _close(self, uid, how):
        for entry in self.items:
            if entry.uid == uid:
                setattr(entry, how, True)
        self._save()

    def open_count(self):
        """How many Flagged Understanding Checks are still unanswered."""
        return sum(1 for e in self.open_items() if e.flagged)


@dataclass
class Consult:
    """One Consult: the Claude CLI session it runs in, the highest Tip
    level given so far and the topics already counted towards a Weakness
    (each once per Consult), the open Findings it has seen and the time of
    the Driver's last turn (0 when unknown). The diff, Ticket, commits and
    known topics it saw last are session-only, so the first turn after a
    restart sends those again."""

    session: str
    level: int = 0
    topics: list = field(default_factory=list)  # slugs counted in this Consult
    findings: list = field(default_factory=list)  # open ones it saw (sent_as)
    diff: str = ""  # the diff the session saw last
    ticket: list = field(default_factory=list)  # the Ticket parts it saw last
    known: str = ""  # the known-topics line it saw last
    commits: str = ""  # the recent commit subjects it saw last
    last_turn: float = 0  # when the Driver last had a turn


class Consults:
    """One Consult per Ticket. A Ticket's Consult (session id and Tip
    level) persists across restarts; the one without a Ticket (key None)
    lasts only as long as this session."""

    def __init__(self, root):
        self.path = root / ".review" / "consults.json"
        self.items = self._load()

    def _load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return {
                ticket: Consult(
                    session=str(e["session"]),
                    level=int(e["level"]),
                    topics=[str(t) for t in e.get("topics", [])],
                    findings=[str(f) for f in e.get("findings", [])],
                    last_turn=float(e.get("last_turn", 0)),
                )
                for ticket, e in raw.items()
            }
        # A missing or garbled file (ValueError covers bad JSON) means no
        # stored Consults: the next one simply starts fresh.
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            return {}

    def _save(self):
        persisted = {
            ticket: {
                "session": c.session,
                "level": c.level,
                "topics": c.topics,
                "findings": c.findings,
                "last_turn": c.last_turn,
            }
            for ticket, c in self.items.items()
            if ticket is not None
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(persisted, indent=2), encoding="utf-8")

    def get(self, ticket):
        return self.items.get(ticket)

    def put(self, ticket, consult):
        self.items[ticket] = consult
        if ticket is not None:
            self._save()

    def drop(self, ticket):
        if self.items.pop(ticket, None) is not None and ticket is not None:
            self._save()


# ---------------------------------------------------------------- Output
#
# Everything the Navigator says goes through a UI: an answer (header parts and
# body), a notice, the '#' list of open Findings and the startup banner.


def colour_of(severity):
    return SEVERITY_COLOR.get(severity.lower(), "cyan")


def severity_colour(line):
    """The colour name of a line, by the severity tag it starts with."""
    return colour_of(re.sub(r"[^a-zA-Z]", "", line.split("]")[0]))


class PlainUI:
    """Coloured lines, for when stdin or stdout is not a terminal."""

    def notice(self, text):
        print(f"{C['grey']}  {text}{C['off']}")
        resume_input_colour()

    def answer(self, header, body, verbatim=False):
        """`verbatim` marks a body that is not markdown, such as lint output;
        nothing is rendered here anyway."""
        print(f"\n{C['grey']}{' · '.join(header)}{C['off']}")
        fenced = False  # inside a code block, indentation is part of the code
        for line in body.splitlines():
            if line.strip().startswith("```"):
                fenced = not fenced
            elif fenced:
                print(f"  {C['cyan']}{line.rstrip()}{C['off']}")
                continue
            line = line.strip()
            if not line:
                continue
            print(f"  {C[severity_colour(line)]}{line}{C['off']}")
        print()
        resume_input_colour()

    def findings(self, header, entries):
        self.answer(header, "\n".join(e.label for e in entries))

    def banner(self, title, subtitle, details):
        print(f"{C['bold']}{title}{C['off']} — {subtitle}")
        lines = "\n".join(f"  {detail}" for detail in details)
        print(f"{C['grey']}{lines}{C['off']}\n")
        resume_input_colour()


class _Code(CodeBlock):
    """A highlighted code block without a background or padding, so that
    copying it takes the code and nothing around it."""

    def __rich_console__(self, console, options):
        yield Syntax(
            str(self.text).rstrip(),
            self.lexer_name,
            theme="ansi_dark",
            background_color="default",
            word_wrap=True,
        )


class _Heading(Heading):
    LEVEL_ALIGN = dict.fromkeys(Heading.LEVEL_ALIGN, "left")


class _Markdown(Markdown):
    elements: ClassVar = {
        **Markdown.elements,
        "fence": _Code,
        "heading_open": _Heading,
    }

    def __init__(self, markup, **kwargs):
        super().__init__(markup, **kwargs)
        # Models fence their code, so indented lines are prose, and a line
        # such as "[minor]: why?" is no link definition (it would vanish).
        parser = MarkdownIt().enable(["strikethrough", "table"])
        self.parsed = parser.disable(["code", "reference"]).parse(markup)


FENCE = re.compile(r"\s*(`{3,}|~{3,})")


def _split_fences(text):
    """`text` as (is_code, lines) blocks; the fences belong to the code."""
    blocks, fence = [], None
    for line in text.splitlines():
        marker = FENCE.match(line)
        is_code = bool(fence or marker)
        if fence is None:
            fence = marker[1] if marker else None
        elif marker and marker[1].startswith(fence):
            # Only a bare fence closes the block.
            fence = fence if line[marker.end() :].strip() else None
        if not blocks or blocks[-1][0] != is_code:
            blocks.append((is_code, []))
        blocks[-1][1].append(line)
    return blocks


# What markdown would take out of prose about code: `_`, `\`, `<` and `*`
# are meant literally (dunder names, paths, generics, globs) unless a pair of
# asterisks clearly wraps words. Code spans stay as they are.
_INLINE = re.compile(
    r"(?P<code>(?<!`)(`+)(?!`)(?:(?!\n\s*\n)[\s\S])+?(?<!`)\2(?!`))"
    r"|(?<![\w*/\\.])(?P<mark>\*\*?)(?=[^\s*./])(?P<words>[^*\n]+?)"
    r"(?<=[^\s*/\\])(?P=mark)(?![\w*/])"
    r"|(?P<literal>[\\_*<])"
)


def _literal(match):
    if match["code"]:
        return match["code"]
    if match["mark"]:
        words = _INLINE.sub(_literal, match["words"])
        return f"{match['mark']}{words}{match['mark']}"
    return "\\" + match["literal"]


def _markdown(text, style, inline=False):
    """`text` as markdown, keeping its line breaks. `inline` text is never
    read as a list or heading, whatever it starts with."""
    out = []
    for is_code, lines in _split_fences(text):
        if not is_code:
            prose = _INLINE.sub(_literal, "\n".join(lines))
            # Two trailing spaces: a hard line break.
            lines = [f"{l.rstrip()}  " if l.strip() else "" for l in prose.split("\n")]
        out += lines
    if inline and out:
        out[0] = re.sub(r"^(\d*)(?=[.)#>+-])", r"\1\\", out[0])
    return _Markdown("\n".join(out), style=style, hyperlinks=False)


class _Hanging:
    """A Finding, its further lines indented under the first."""

    def __init__(self, finding):
        number = re.search(r"#\d+", finding["lead"])
        tag = f"[{finding['severity']}]{finding['colon']}"
        head = [tag, number[0] if number else "", finding["rest"]]
        self.colour = RICH_COLOR[colour_of(finding["severity"])]
        self.lines = [" ".join(part for part in head if part)]

    def __rich_console__(self, console, options):
        narrower = options.update(width=max(options.max_width - 4, 1))
        first = True
        for text in self.lines:
            for line in console.render_lines(
                _markdown(text, self.colour), narrower, pad=False
            ):
                yield Segment("  " if first else "    ")
                yield from line
                yield Segment.line()
                first = False


def _indented(renderable):
    return Padding(renderable, (0, 0, 0, 2), expand=False)


def _body(text):
    """An answer body: Findings in their severity colour, the rest as
    markdown in the Navigator's."""
    parts, prose = [], []

    def flush():
        if any(line.strip() for line in prose):
            parts.append(_indented(_markdown("\n".join(prose), RICH_COLOR["cyan"])))
        prose.clear()

    for is_code, lines in _split_fences(text):
        for line in lines:
            finding = None if is_code else FINDING_LINE.match(line)
            after_finding = not prose and parts and isinstance(parts[-1], _Hanging)
            if finding:
                flush()
                parts.append(_Hanging(finding))
            elif after_finding and not is_code and line[:1].isspace() and line.strip():
                parts[-1].lines.append(line.strip())
            else:
                prose.append(line)
    flush()
    return Group(*parts)


class RichUI:
    """Rendered output for a terminal: markdown, hanging indentation, severity
    colours, highlighted code and the '#' list as a table."""

    def __init__(self, console=None):
        # ANSI codes even on a legacy Windows console: rich would otherwise
        # write around patch_stdout, into the input line.
        self.console = console or Console(force_terminal=True, legacy_windows=False)
        self.console.push_theme(RICH_THEME)

    def notice(self, text):
        self.console.print(_indented(Text(text, style=RICH_GREY)))

    def _header(self, header):
        self.console.print()
        self.console.print(
            Text(" · ".join(header), style=RICH_GREY),
            no_wrap=True,
            overflow="ellipsis",
        )

    def answer(self, header, body, verbatim=False):
        # One write, so that another thread's output can't come in between.
        with self.console:
            self._header(header)
            if verbatim:
                style = RICH_COLOR["cyan"]
                self.console.print(_indented(Text(body, style=style)))
            else:
                self.console.print(_body(body))
            self.console.print()

    def findings(self, header, entries):
        width = self.console.width
        if width < TABLE_MIN_WIDTH:
            self.answer(header, "\n".join(e.label for e in entries))
            return
        table = Table.grid(padding=(0, 2), expand=True)
        table.add_column(justify="right", no_wrap=True)
        table.add_column(no_wrap=True)
        table.add_column(max_width=width // 3, overflow="fold")
        table.add_column(ratio=1)
        for entry in entries:
            finding = FINDING_LINE.match(entry.text)
            severity = finding["severity"] if finding else ""
            rest = finding["rest"] if finding else entry.text
            parts = FINDING_SPOT.match(re.sub(r"^#\d+\s+", "", rest))
            spot = (parts["spot"] or "").replace("`", "").strip("*")
            colour = RICH_COLOR[colour_of(severity)]
            table.add_row(
                Text(f"#{entry.number}", style=colour),
                Text(severity, style=colour),
                Text(spot),
                _markdown(parts["question"], colour, inline=True),
            )
        with self.console:
            self._header(header)
            self.console.print(_indented(table))
            self.console.print()

    def banner(self, title, subtitle, details):
        with self.console:
            self.console.print(Text.assemble((title, "bold"), f" - {subtitle}"))
            for detail in details:
                for line in detail.splitlines():
                    self.console.print(_indented(Text(line.strip(), style=RICH_GREY)))
            self.console.print()


# ---------------------------------------------------------------- Navigator


class Navigator:
    def __init__(
        self,
        root,
        model,
        budget,
        quiet_lint,
        lang,
        idle_seconds,
        llm_runner=None,
        gh_runner=None,
        clock=time.time,
        mode="learn",
        ui=None,
    ):
        if mode not in MODES:
            raise ValueError(f"unknown mode: {mode}")
        self.mode = mode  # for this run only, never persisted
        self.root = Path(root).resolve()
        self.model = model
        self.budget = Budget(budget)
        self.quiet_lint = quiet_lint
        self.ui = ui or (RichUI() if interactive() else PlainUI())
        self.lang = lang
        self.msg = MSG[lang]
        self.idle_seconds = idle_seconds
        self.llm_runner = llm_runner or run
        self.gh_runner = gh_runner or run
        self.clock = clock
        self._consult_turn_at = None  # the Driver's last Consult turn
        self._hold_noticed = False  # one notice per window of held Nudges
        self.seen = set()  # hashes of diffs already reviewed
        self.raised = set()  # finding keys already shown this session
        self.diff_sizes = deque(maxlen=20)  # rolling diff-size baseline
        self.weaknesses = self._load_weaknesses()
        self.history = self._load_history()
        self.open_checks = OpenChecks(self.root)
        self.consults = Consults(self.root)  # the active one is the Ticket's
        self.tracker = read_tracker(self.root)
        self._ticket_file = self.root / ".review" / "ticket.json"
        # The active Ticket: a repo-relative path for local Tickets, "#42"
        # for GitHub ones, whose last fetched copy is kept in _issue. It is
        # the one set with 't' (the override), or else the one the current
        # branch names (see _sync_ticket).
        self._override = self._load_ticket()
        self.ticket = None
        self._branch = ""  # the branch the Ticket was last detected from
        self._issue = None
        # The Ticket parts last read (see _read_ticket) and which Ticket
        # they belong to: reviews use this copy and never fetch.
        self._ticket_cache = (None, [])
        self.ticket_title = None  # of the Ticket last read, for the status bar
        # Redraws the status bar after changes that print nothing.
        self.on_change = lambda: None
        self._sync_ticket()
        # When the Navigator last spoke in each conversation ("consult" or a
        # Finding uid), so plain text goes to the latest one (LIFO).
        # Session-only: Findings carried over from an earlier run count as
        # older than anything said in this one.
        self._spoke = {}
        self._turn = 0
        self.timer = None
        self.pending = set()
        # The watcher, the timer and the prompt each run in their own thread.
        self._lock = RLock()  # guards timer and pending

    # -- Context -----------------------------------------------------

    def _load_weaknesses(self):
        """Recurring weaknesses from the review log — headings only."""
        path = self.root / ".review" / "weaknesses.md"
        if not path.exists():
            return []
        heads = re.findall(
            r"^##\s+(.+)$", path.read_text(encoding="utf-8"), re.MULTILINE
        )
        return heads[:4]

    def _load_history(self):
        path = self.root / ".review" / "history.json"
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _save_history(self):
        path = self.root / ".review" / "history.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.history, indent=2), encoding="utf-8")

    @property
    def fast(self):
        return self.mode == "fast"

    def toggle_mode(self):
        """'m' switches between `learn` and `fast`."""
        self.mode = "learn" if self.fast else "fast"
        self._notice(self.msg["mode"][self.mode])
        # Changes `fast` sat on get their Nudge at the next pause.
        with self._lock:
            if not self.fast and self.pending:
                self._start_timer(self.idle_seconds)

    def _system_prompt(self, kind):
        prompt = SYSTEM_PROMPTS[self.lang][kind]
        section = FAST_SECTIONS[self.lang].get(kind) if self.fast else None
        return f"{prompt}\n\n{section}" if section else prompt

    def _record_finding(self, key, text):
        """Track a Finding across sessions; promote it to a Weakness once
        it has recurred often enough."""
        entry = self.history.get(key, {"text": text, "count": 0, "promoted": False})
        entry["count"] += 1
        entry["text"] = text
        self.history[key] = entry
        self._save_history()
        if not entry["promoted"] and entry["count"] >= WEAKNESS_PROMOTE_THRESHOLD:
            entry["promoted"] = True
            self._save_history()
            self._promote_weakness(text)

    def _known_topics(self):
        """The line naming every topic any Consult has counted so far, or
        "" before the first one."""
        topics = sorted(k[len(TOPIC) :] for k in self.history if k.startswith(TOPIC))
        return f"Known topics: {', '.join(topics)}" if topics else ""

    def _promote_weakness(self, text):
        path = self.root / ".review" / "weaknesses.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        heading = re.sub(r"^\[.*?\]\s*", "", text).strip()[:80]
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        # Whole headings only: a short topic like "recursion" is no
        # duplicate of a Weakness that merely mentions it.
        headings = re.findall(r"^##\s+(.+?)\s*$", existing, re.MULTILINE)
        if heading.lower() in (h.lower() for h in headings):
            return
        with path.open("a", encoding="utf-8") as f:
            f.write(f"\n## {heading}\n\nRecurring since {time.strftime('%Y-%m-%d')}.\n")

    def _diff(self):
        """Unstaged changes, capped to a sane size."""
        code, out, _ = run(["git", "diff", "--unified=3", "--no-color"], cwd=self.root)
        if code != 0 or not out.strip():
            code, out, _ = run(["git", "diff", "--cached", "--no-color"], cwd=self.root)
        if not out.strip():
            return None
        lines = out.splitlines()
        if len(lines) > MAX_DIFF_LINES:
            lines = lines[:MAX_DIFF_LINES] + ["... (truncated)"]
        return "\n".join(lines)

    def _recent_commits(self):
        """The last few commit subjects, newest first - the Consult's
        read-only tools can't run `git log` itself."""
        code, out, _ = run(
            ["git", "log", f"-{RECENT_COMMITS}", "--format=- %s"], cwd=self.root
        )
        return out.strip() if code == 0 else ""

    def _after_long_break(self, consult):
        """Has it been more than LONG_BREAK_DAYS since both the newest commit
        and the last turn of the Ticket's `consult`?"""
        code, out, _ = run(["git", "log", "-1", "--format=%ct"], cwd=self.root)
        last = int(out) if code == 0 and out.strip() else 0
        if consult:
            last = max(last, consult.last_turn)
        return 0 < last < self.clock() - LONG_BREAK_DAYS * 24 * 60 * 60

    def _looks_ai_generated(self, changed):
        if not self.diff_sizes:
            return False
        avg = sum(self.diff_sizes) / len(self.diff_sizes)
        return changed > max(AI_HEURISTIC_FLOOR, AI_HEURISTIC_MULTIPLIER * avg)

    # -- Stage 1: local, free ----------------------------------------

    def _lint(self, files):
        findings = []
        py = [f for f in files if f.suffix == ".py"]
        if py and have("ruff"):
            _, out, _ = run(
                ["ruff", "check", "--output-format=concise", *map(str, py)],
                cwd=self.root,
            )
            findings += [l for l in out.splitlines() if l.strip()][:6]
        if py and have("mypy"):
            _, out, _ = run(
                ["mypy", "--no-error-summary", "--follow-imports=skip", *map(str, py)],
                cwd=self.root,
                timeout=40,
            )
            findings += [l for l in out.splitlines() if ": error:" in l][:4]
        return findings

    # -- Stage 2: LLM --------------------------------------------------

    def _call_claude(self, prompt, system_prompt, timeout=90, tools="", session=()):
        # The prompt goes over stdin: as an argv entry, one starting with
        # "---" (file context) is parsed as an unknown option, and large
        # context would hit the Windows command-line length limit.
        # `tools` is the complete allowed tool set ("" = none): the no-code
        # rule is enforced by the CLI, not just asked for in the prompt
        # (see docs/adr/0002). `session` is the CLI's --session-id or
        # --resume pair; empty means a one-off call.
        return self.llm_runner(
            [
                "claude",
                "-p",
                *session,
                "--tools",
                tools,
                "--append-system-prompt",
                system_prompt,
                "--model",
                self.model,
            ],
            cwd=self.root,
            timeout=timeout,
            input=prompt,
        )

    def _ask(self, diff, extra_context="", flagged=False):
        ctx = ""
        if self.weaknesses:
            label = (
                "Recurring weaknesses for this developer, check these first:"
                if self.lang == "en"
                else "Wiederkehrende Schwaechen dieses Entwicklers, zuerst pruefen:"
            )
            ctx = (
                "\n"
                + label
                + "\n"
                + "\n".join(f"- {w}" for w in self.weaknesses)
                + "\n"
            )
        if extra_context:
            ctx += "\n" + extra_context + "\n"
        prompt = f"Mode: {self.mode}\n{ctx}\nCurrent changes:\n\n```diff\n{diff}\n```"

        system_prompt = self._system_prompt("flagged" if flagged else "default")
        code, out, err = self._call_claude(prompt, system_prompt)
        if code != 0:
            detail = failure_detail(code, out, err)
            return f"[error] claude: {detail}"
        return out.strip()

    def _touched_files_from_diff(self, diff):
        paths = re.findall(r"^\+\+\+ b/(.+)$", diff, re.MULTILINE)
        return [self.root / p for p in paths if p != "/dev/null"]

    def _build_context(self, diff):
        """The touched files and the project context. Each file line carries
        its number, so it can be cited exactly."""
        parts = []
        for path in self._touched_files_from_diff(diff):
            content = build_file_context(path)
            if content is not None:
                content = "\n".join(
                    f"{n}: {line}" for n, line in enumerate(content.splitlines(), 1)
                )
                parts.append(
                    f"--- {path.relative_to(self.root).as_posix()} (full file) ---\n{content}"
                )
        project = build_project_context(self.root)
        if project:
            parts.append("--- Project context ---\n" + project)
        return "\n\n".join(parts)

    # -- Output ----------------------------------------------------

    def _notice(self, text):
        self.ui.notice(text)

    def _header(self, tag=None):
        """The parts of an answer's header line."""
        fast = ["fast"] if self.fast else []
        return [
            time.strftime("%H:%M"),
            tag or self.msg["tag_navigator"],
            *fast,
            self.msg["calls_left"].format(n=self.budget.left()),
        ]

    def _print(self, text, tag=None, verbatim=False):
        self.ui.answer(self._header(tag), text, verbatim=verbatim)

    def greet(self):
        """The startup banner: what is being watched, with which context."""
        msg = self.msg
        # Fetched before printing, so a gh notice can't break the banner.
        issue_error = None
        self._sync_ticket()
        if self.tracker == "github" and self.ticket:
            issue_error = self._refresh_issue()
        self._read_ticket()
        info = msg["info"].format(
            idle=self.idle_seconds, budget=self.budget.limit, model=self.model
        )
        details = [str(self.root), info]
        if self.fast:
            details.append(msg["mode"][self.mode])
        if self.weaknesses:
            details.append(msg["watching_for"].format(items=", ".join(self.weaknesses)))
        if self.open_checks.open_count():
            n = self.open_checks.open_count()
            details.append(msg["unanswered_checks"].format(n=n))
        if self.tracker is None:
            details.append(msg["no_tracker"])
        else:
            if issue_error:
                details.append(issue_error)
            details.append(self._ticket_line())
        stored = self.consults.get(self.ticket) if self.ticket else None
        if stored:
            at = ""
            if stored.level:
                tip = msg["tip"].format(n=stored.level, max=MAX_TIP_LEVEL)
                at = msg["consult_at"].format(tip=tip)
            details.append(msg["consult_continues"].format(at=at))
        if self._after_long_break(stored):
            details.append(msg["long_break"])
        details.append(msg["controls"])
        self.ui.banner(msg["running"], msg["your_keyboard"], details)

    # -- Flow --------------------------------------------------------

    def schedule(self, path):
        with self._lock:
            self.pending.add(path)
            self._start_timer(self.idle_seconds)
        self.on_change()

    def _start_timer(self, seconds):
        """(Re)start the countdown to the next passive review."""
        with self._lock:
            if self.timer:
                self.timer.cancel()
            self.timer = Timer(seconds, self.review)
            self.timer.daemon = True
            self.timer.start()

    def _consult_seconds_left(self):
        """How much longer the Consult counts as active; 0 once it doesn't."""
        if self._consult_turn_at is None:
            return 0
        quiet = self.clock() - self._consult_turn_at
        return max(0, CONSULT_ACTIVE_MINUTES * 60 - quiet)

    def _mark_consult_turn(self):
        if not self._consult_seconds_left():
            self._hold_noticed = False  # a new window
        self._consult_turn_at = self.clock()

    def _close_consult_window(self):
        """Held changes now wait for one idle pause only."""
        self._consult_turn_at = None
        with self._lock:
            if self.pending:
                self._start_timer(self.idle_seconds)

    def _hold_nudge(self, seconds_left):
        """Leave the touched files pending and come back when the window
        closes, even if the Driver touches nothing until then."""
        if not self._hold_noticed:
            self._hold_noticed = True
            self._notice(self.msg["review_held"])
        self._start_timer(max(seconds_left, self.idle_seconds))

    def ask(self, mark_ai=False):
        """Manual Ask — bypasses the idle wait and the hourly budget."""
        with self._lock:
            if self.timer:
                self.timer.cancel()
                self.timer = None
            self.pending = set()
        self.review(manual=True, flagged=mark_ai)

    def review(self, manual=False, flagged=False):
        """Review the current changes: a passive Nudge, which waits while a
        Consult is active, or with `manual` an Ask."""
        try:
            self._review(manual, flagged)
        finally:
            self.on_change()  # a call may be spent without any output

    @property
    def nudge_waits(self):
        """Are there changes whose Nudge waits for the Consult to go quiet?"""
        return bool(not self.fast and self.pending and self._consult_seconds_left())

    def _review(self, manual, flagged):
        if not manual and self.fast:
            return  # what's pending waits for Enter or a switch to `learn`
        seconds_left = self._consult_seconds_left()
        if not manual and self.pending and seconds_left:
            self._hold_nudge(seconds_left)
            return
        with self._lock:
            files, self.pending = list(self.pending), set()
        if not files and not manual:
            return

        # Stage 1 — local, always, free
        if not self.quiet_lint and files:
            local = self._lint(files)
            if local:
                tag = self.msg["tag_lint"]
                self._print("\n".join(local), tag=tag, verbatim=True)

        diff = self._diff()
        if not diff:
            if manual:
                self._notice(self.msg["nothing_pending"])
            return

        changed = sum(
            1
            for l in diff.splitlines()
            if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))
        )
        if changed < MIN_CHANGED_LINES and not manual:
            return

        # Dedupe - never send the same state twice. The other Mode answers
        # differently, so the same diff is a new state there.
        h = hashlib.sha256(f"{self.mode}\n{diff}".encode()).hexdigest()[:16]
        if h in self.seen:
            if manual:
                self._notice(self.msg["already_reviewed"])
            return
        self.seen.add(h)

        is_flagged = flagged or (not self.fast and self._looks_ai_generated(changed))
        self.diff_sizes.append(changed)

        if not manual:
            if not self.budget.allows():
                self._notice(self.msg["budget_exhausted"])
                return
            self.budget.spend()
        self.on_change()  # the model call can take a while

        extra_context = "\n\n".join([self._build_context(diff), *self._cached_ticket()])
        answer = self._ask(diff, extra_context=extra_context, flagged=is_flagged)
        if not answer or answer.strip().upper().startswith("SKIP"):
            if manual:
                self._notice(self.msg["nothing_to_raise"])
            return
        if answer.startswith("[error]"):
            self._notice(answer)  # a failed call is not a Finding
            return

        seconds_left = self._consult_seconds_left()
        if not manual and (self.fast or seconds_left):
            # The Driver turned to the Consult or to `fast` while this Nudge
            # was running: drop its Findings and review the changes later.
            self.seen.discard(h)
            self.diff_sizes.pop()
            with self._lock:
                self.pending.update(files)
                if not self.fast:
                    self._hold_nudge(seconds_left)
            return

        # never repeat an already-raised finding
        fresh = []  # the new Findings, as shown
        for line in answer.splitlines():
            key = re.sub(r"[^a-z]", "", line.lower())[:60]
            if key and key not in self.raised:
                self.raised.add(key)
                if not self.fast:
                    self._record_finding(key, line)
                entry = self.open_checks.add(key, line, is_flagged)
                fresh.append(entry.label)
                self._mark_spoken(entry.uid)
        if fresh:
            if is_flagged:
                self._notice(self.msg["ai_flagged_notice"])
            self._print("\n".join(fresh))

    def reply(self, text):
        """A Driver reply to the most recently asked open Finding: a turn
        of the active Ticket's Consult, which judges it with the code in
        view."""
        entry = self.open_checks.active()
        if entry:
            self._consult_turn(text, finding=entry)

    def finding_command(self, number, text):
        """'#n text' answers Finding n, '#n -' sets it aside and '#n' alone
        shows it; '#' alone (number None) lists the open ones. An unknown or
        closed number costs no call."""
        if number is None:
            items = self.open_checks.open_items()
            if items:
                self.ui.findings(self._header(), items)
            else:
                self._notice(self.msg["no_open_findings"])
            return
        entry = self.open_checks.get(number)
        if entry is None:
            self._notice(self.msg["no_such_finding"].format(n=number))
        elif not text:
            self._print(entry.label)
        elif text == "-":
            self.open_checks.set_aside(entry.uid)
            # Gone, so it is not what the Navigator spoke of last either.
            self._spoke.pop(entry.uid, None)
            self._notice(self.msg["finding_set_aside"].format(n=number))
        else:
            self._consult_turn(text, finding=entry)

    def consult(self, question):
        """A free question in the active Ticket's Consult."""
        self._consult_turn(question)

    def stuck(self):
        """'?' alone - the Driver is stuck and wants the next Tip."""
        self._consult_turn(None)

    def fresh_consult(self, question):
        """'?!' - discard the active Ticket's Consult, stored one included;
        a question starts the new one right away."""
        if question:
            self._mark_consult_turn()
        else:
            self._close_consult_window()
        ticket = self._ticket_context()
        self.consults.drop(self.ticket)
        if question:
            self._consult(ticket, question)
        else:
            self._notice(self.msg["consult_reset"])

    def _consult_turn(self, question, finding=None):
        """A turn the Driver just typed (see _consult). It counts from now,
        not from when a slow Ticket fetch is done."""
        self._mark_consult_turn()
        self._consult(self._ticket_context(), question, finding)

    def _consult(self, ticket, question, finding=None):
        """One turn of the active Ticket's Consult - the Driver asked the
        Navigator something directly (`question`), replied to an open
        `finding` with it, or is stuck (None). The model says whether a
        reply resolves the Finding.
        Being stuck escalates the Tip a level; PairAI, not the model,
        tracks the level. A question that boils down to "how do I solve
        this?" is answered at the current level without escalating, one
        that asks for more help in words one level up - only the model can
        tell which it is, and says so with a hidden `escalated` line.
        Never counts against the hourly budget, same principle as Ask. The
        Navigator may read and search the repo, but nothing more. The first
        call starts a Claude CLI session with the full context; follow-ups
        resume it and only add the diff, Ticket parts and recent commits once
        they changed, and Findings raised or closed since the last turn."""
        current = self.consults.get(self.ticket)
        level = current.level if current else 0
        # In `fast` there is no level 1.
        floor = FAST_FIRST_TIP if self.fast else 1
        if question is None:
            if level >= MAX_TIP_LEVEL:
                self._mark_spoken(CONSULT)  # the approach it asks for goes here
                current.last_turn = self.clock()
                self.consults.put(self.ticket, current)
                self._print(self.msg["no_more_tips"], tag=self.msg["tag_consult"])
                return
            level = max(level + 1, floor)
            message = f"The Driver is stuck. Give a level {level} Tip.\n"
            tip = self.msg["tip"].format(n=level, max=MAX_TIP_LEVEL)
            tag = f"{self.msg['tag_consult']} · {tip}"
        else:
            message = f"Current Tip level: {max(level, floor)}."
            if level >= MAX_TIP_LEVEL:
                message += " There is no further level."
            message += "\n"
            if finding:
                message += (
                    f"The Driver replies to this Finding:\n{finding.label}\n"
                    f"The Driver says:\n{question}\n"
                )
            else:
                message += f"The Driver asks:\n{question}\n"
            tag = self.msg["tag_consult"]
            if finding:
                tag += f" · re #{finding.number}"
        system_prompt = self._system_prompt("consult")
        prompt = f"Mode: {self.mode}\n"
        diff = self._diff()
        if current:
            session_id = current.session
            session = ("--resume", session_id)
            if diff and diff != current.diff:
                prompt += f"Current changes:\n\n```diff\n{diff}\n```\n\n"
        else:
            session_id = str(uuid.uuid4())
            session = ("--session-id", session_id)
            if diff:
                prompt += (
                    self._build_context(diff)
                    + f"\n\nCurrent changes:\n\n```diff\n{diff}\n```\n\n"
                )
            else:
                project = build_project_context(self.root)
                if project:
                    prompt += "--- Project context ---\n" + project + "\n\n"
        # The Ticket is re-read every time, so edits to it or the spec show
        # up, but only the parts this session hasn't seen yet are sent.
        seen = current.ticket if current else []
        fresh = [part for part in ticket if part not in seen]
        if fresh:
            prompt += "\n\n".join(fresh) + "\n\n"
        commits = self._recent_commits()
        if commits and commits != (current.commits if current else ""):
            prompt += f"Recent commits (newest first):\n{commits}\n\n"
        # Topics named in earlier Consults, so the model reuses a slug
        # instead of coining a near-duplicate; sent again only once it grew.
        known = self._known_topics()
        if known and known != (current.known if current else ""):
            prompt += known + "\n\n"
        # Findings raised since the session's last turn, so it knows what
        # the review asked; the one being answered is named in the message.
        seen_findings = current.findings if current else []
        unresolved = self.open_checks.open_items()
        raised = [
            e for e in unresolved if e.sent_as not in seen_findings and e is not finding
        ]
        if raised:
            prompt += (
                "Findings the review raised since your last turn:\n"
                + "\n".join(e.label for e in raised)
                + "\n\n"
            )
        # Something the session saw is closed by now (set aside, resolved or
        # left behind by a restart): say what "open" still covers.
        if set(seen_findings) - {e.sent_as for e in unresolved}:
            numbers = ", ".join(f"#{e.number}" for e in unresolved) or "(none)"
            prompt += f"Open Findings are now only: {numbers}\n\n"
        prompt += message
        code, out, err = self._call_claude(
            prompt, system_prompt, timeout=180, tools=CONSULT_TOOLS, session=session
        )
        if current and code != 0 and SESSION_GONE in err:
            # The CLI no longer has the session (it prunes old ones), so
            # the Consult starts over: new session, full context, level 1.
            self.consults.drop(self.ticket)
            self._notice(self.msg["consult_gone"])
            return self._consult(ticket, question, finding)
        if code != 0:
            detail = failure_detail(code, out, err)
            self._notice(f"[error] claude: {detail}")
            return
        answer, hidden = split_hidden(out)
        asked_for_more = question is not None and hidden.get("escalated") == "yes"
        if asked_for_more and level < MAX_TIP_LEVEL:
            # The model answered one above the level the message named.
            level = min(max(level, floor) + 1, MAX_TIP_LEVEL)
            tag += f" · {self.msg['tip'].format(n=level, max=MAX_TIP_LEVEL)}"
        topic = hidden.get("topic")
        current = current or Consult(session=session_id)
        if topic and topic not in current.topics and not self.fast:
            # One long Consult on a topic is one data point, not several.
            current.topics.append(topic)
            self._record_finding(TOPIC + topic, topic)
        current.level, current.diff, current.ticket = level, diff, ticket
        current.findings = [e.sent_as for e in unresolved]
        current.commits, current.last_turn = commits, self.clock()
        # Read after this answer's topic is counted, so the topic the
        # session just named itself is no news to it on the next turn.
        current.known = self._known_topics()
        self.consults.put(self.ticket, current)
        self._mark_spoken(finding.uid if finding else CONSULT)
        self._print(answer, tag=tag)
        if finding and hidden.get("resolved") == "yes":
            self.open_checks.resolve(finding.uid)
            resolved = "check_resolved" if finding.flagged else "finding_resolved"
            self._notice(self.msg[resolved])

    # -- Ticket ------------------------------------------------------

    def ticket_command(self, arg):
        """'t <path>' (local) or 't 42' (GitHub) sets the active Ticket,
        overriding the branch; 't -' drops that override, falling back to
        the branch, and 't' alone shows the active Ticket."""
        if self.tracker is None:
            self._notice(self.msg["no_tracker"])
            return
        if arg == "-":
            self._save_ticket(None)
        elif arg and self.tracker == "github":
            if not re.fullmatch(r"#?\d+", arg):
                self._notice(self.msg["not_an_issue"])
                return
            number = int(arg.lstrip("#"))
            try:
                self._issue = self._fetch_issue(number)
            except TicketError as e:
                self._notice(str(e))
                return
            self._save_ticket(f"#{number}")
        elif arg:
            path = self._ticket_path(arg)
            if path is None:
                self._notice(self.msg["no_ticket_file"].format(path=arg))
                return
            self._save_ticket(path)
        self._sync_ticket()
        self._fetch_if_unfetched()
        self._read_ticket()
        self._notice(self._ticket_line())

    def _sync_ticket(self):
        """Make the active Ticket the one set with 't', or else the one
        the current branch names - re-run whenever the Ticket is used, so
        a branch switch mid-session is picked up. Returns whether the
        active Ticket changed."""
        before = self.ticket
        self.ticket, self._branch = self._detect_ticket()
        if self._issue and f"#{self._issue['number']}" != self.ticket:
            self._issue = None  # a copy of the previous Ticket
        return self.ticket != before

    def _detect_ticket(self):
        """The Ticket that should be active now, and the branch it was
        detected from (unchanged when it was set with 't')."""
        if self.tracker is None:
            return None, self._branch
        if self._override:
            return self._override, self._branch
        code, out, _ = run(["git", "branch", "--show-current"], cwd=self.root)
        branch = out.strip() if code == 0 else ""
        return ticket_from_branch(self.root, self.tracker, branch), branch

    def _fetch_if_unfetched(self):
        """Fetch a GitHub Ticket no copy of has come through yet, e.g. one
        just detected from the branch; a failure is shown as a notice."""
        if self.tracker == "github" and self.ticket and not self._issue:
            error = self._refresh_issue()
            if error:
                self._notice(error)

    def _ticket_path(self, arg):
        """The Ticket file the Driver named - relative to the repo or
        absolute, possibly quoted by a drag-and-drop - as a repo-relative
        POSIX path, or None if there is no such file inside the repo."""
        file = (self.root / arg.strip("\"'")).resolve()
        if not file.is_file():
            return None
        try:
            return file.relative_to(self.root).as_posix()
        except ValueError:
            return None

    def _load_ticket(self):
        """The Ticket saved for this repo's tracker, if any: a GitHub issue
        number is stored as {"issue": 42}, a local Ticket as {"path": ...}."""
        try:
            saved = json.loads(self._ticket_file.read_text(encoding="utf-8"))
            if self.tracker == "github":
                return f"#{int(saved['issue'])}" if saved.get("issue") else None
            return saved.get("path")
        except (OSError, json.JSONDecodeError, AttributeError, TypeError, ValueError):
            return None

    def _save_ticket(self, ticket):
        """Set the active Ticket and remember it across restarts."""
        self._override = ticket
        if self.tracker == "github":
            saved = {"issue": int(ticket.lstrip("#")) if ticket else None}
        else:
            saved = {"path": ticket}
        self._ticket_file.parent.mkdir(parents=True, exist_ok=True)
        self._ticket_file.write_text(json.dumps(saved), encoding="utf-8")

    def _ticket_line(self):
        if not self.ticket:
            arg = self.msg["ticket_arg"][self.tracker]
            return self.msg["no_ticket"].format(arg=arg)
        sources = self.msg["ticket_source"]
        if self._override:
            source = sources["t"]
        else:
            source = sources["branch"].format(branch=self._branch)
        title = self._read_title()
        if self.tracker == "github" and not title:  # no fetch has come through yet
            return self.msg["ticket_unfetched"].format(path=self.ticket, source=source)
        name = title or self.ticket
        return self.msg["ticket"].format(title=name, path=self.ticket, source=source)

    def _read_title(self):
        """The active Ticket's title: its heading, or the fetched issue's.
        None when there is none to read."""
        if self.tracker == "github":
            return self._issue["title"] if self._issue else None
        try:
            text = (self.root / self.ticket).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        title = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
        return title.group(1).strip() if title else None

    def _ticket_context(self):
        """The active Ticket plus its spec, as separate parts, fetched or
        re-read so the latest edits and comments count."""
        changed = self._sync_ticket()
        if self.tracker == "github" and self.ticket:
            # Re-fetched so new comments count; if gh fails, the last
            # copy that came through is still better than nothing.
            error = self._refresh_issue()
            if error:
                self._notice(error)
        if changed:  # the Driver switched branches
            self._notice(self._ticket_line())
        return self._read_ticket()

    def _cached_ticket(self):
        """The Ticket parts as last read, for reviews - never fetched or
        re-read here. After a branch switch they belong to another Ticket
        and are left out until the next Consult or 't' reads the new one
        (and tells the Driver about the switch)."""
        ticket, parts = self._ticket_cache
        return parts if ticket == self._detect_ticket()[0] else []

    def _read_ticket(self):
        """Read the active Ticket and its spec - the last fetched copy on
        GitHub - into parts sharing one line budget (the Ticket comes
        first, the spec gets whatever is left), and keep them for
        reviews."""
        self.ticket_title = self._read_title() if self.ticket else None
        if not self.ticket:
            self._ticket_cache = (None, [])
            return []
        if self.tracker == "github":
            sources = self._issue["parts"] if self._issue else []
        else:
            path = self.root / self.ticket
            sources = []
            for label, file in (
                (f"Ticket ({self.ticket})", path),
                ("Spec", path.parent.parent / "spec.md"),
            ):
                try:
                    sources.append((label, file.read_text(encoding="utf-8")))
                except (OSError, UnicodeDecodeError):
                    continue
        budget = TICKET_CONTEXT_BUDGET
        parts = []
        for label, text in sources:
            if budget <= 0:
                break
            lines = text.splitlines()
            if len(lines) > budget:
                lines = lines[:budget] + ["... (truncated)"]
            budget -= len(lines)
            parts.append(f"--- {label} ---\n" + "\n".join(lines) + "\n")
        self._ticket_cache = (self.ticket, parts)
        return parts

    def _refresh_issue(self):
        """Fetch the active GitHub Ticket again. On failure the last copy
        stays and the reason is returned, ready for the Driver."""
        try:
            self._issue = self._fetch_issue(int(self.ticket.lstrip("#")))
        except TicketError as e:
            return str(e)
        return None

    def _fetch_issue(self, number):
        """GitHub issue `number` with its comments, plus its parent spec
        issue, as {"number", "title", "parts": [(label, text), ...]}. The
        parent is the native sub-issue parent, or else the issue a
        `Part of #N` line in the body names."""
        issue = self._gh_issue(number, "title,body,comments,parent")
        parts = [(f"Ticket (#{number})", _issue_text(issue))]
        if issue.get("parent"):
            parent = issue["parent"]["number"]
        else:
            part_of = re.search(
                r"part of #(\d+)", issue.get("body") or "", re.IGNORECASE
            )
            parent = int(part_of.group(1)) if part_of else None
        if parent:
            # The Ticket is what matters most: a spec that can't be
            # fetched (a typo in `Part of`, a deleted issue) costs only
            # the spec.
            try:
                spec = self._gh_issue(parent, "title,body")
                parts.append((f"Spec (#{parent})", _issue_text(spec)))
            except TicketError:
                pass
        return {"number": number, "title": issue["title"], "parts": parts}

    def _gh_issue(self, number, fields):
        code, out, err = self.gh_runner(
            ["gh", "issue", "view", str(number), "--json", fields],
            cwd=self.root,
            timeout=30,
        )
        if code == EXIT_NOT_FOUND:
            raise TicketError(self.msg["gh_missing"])
        # gh points at `gh auth login` both when no account is set up and
        # when the stored token was rejected.
        if "gh auth login" in err:
            raise TicketError(self.msg["gh_auth"])
        if "Could not resolve to an issue" in err:
            raise TicketError(self.msg["no_issue"].format(n=number))
        if code != 0:
            detail = failure_detail(code, out, err)
            raise TicketError(self.msg["gh_failed"].format(detail=detail))
        return json.loads(out)

    def _mark_spoken(self, conversation):
        self._turn += 1
        self._spoke[conversation] = self._turn

    def _consult_is_target(self):
        """Does plain text go to the active Consult? It does unless the
        newest open Finding is what the Navigator spoke in last. A check
        carried over from an earlier session hasn't spoken in this one."""
        if not self.consults.get(self.ticket):
            return False
        finding = self.open_checks.active()
        if finding is None:
            return True
        spoke = self._spoke.get(finding.uid)
        return spoke is None or spoke < max(self._spoke.values())

    def route(self, text):
        """Where one line typed at the prompt goes, as (command, argument):
        'm' toggles the Mode; 'a' always flags-and-asks (the documented
        shortcut, never swallowed as a reply even when a check is open);
        '? <text>' is a Consult, '?' alone asks for the next Tip and '?!'
        starts a fresh one; 't ...' manages the active Ticket; '#' and
        '#n ...' list and target Findings; other non-empty text answers the
        newest open Finding if the Navigator spoke in it last, else it goes
        to the active Consult; anything else is a plain Ask.
        handle_input acts on this and the status bar shows where plain text
        goes, so the two can't disagree. Changes nothing."""
        numbered = re.fullmatch(r"#(?:(\d+)\b[:,]?\s*(.*))?", text)
        if numbered:
            number = int(numbered[1]) if numbered[1] else None
            return "finding", (number, (numbered[2] or "").strip())
        if text.lower() == "a":
            return "flag", None
        if text.lower() == "m":
            return "mode", None
        if text == "t" or text.startswith("t "):
            return "ticket", text[1:].strip()
        if text.startswith("?!"):
            return "fresh", text[2:].strip()
        if text == "?":
            return "stuck", None
        if text.startswith("?"):
            return "consult", text[1:].strip()
        if text and self._consult_is_target():
            return "consult", text
        finding = self.open_checks.active() if text else None
        if finding:
            return "reply", text
        return "ask", None

    def handle_input(self, text):
        """Act on one line typed at the prompt (see route)."""
        command, arg = self.route(text)
        if command == "finding":
            self.finding_command(*arg)
        elif command == "flag":
            self.ask(mark_ai=True)
        elif command == "mode":
            self.toggle_mode()
        elif command == "ticket":
            self.ticket_command(arg)
        elif command == "fresh":
            self.fresh_consult(arg)
        elif command == "stuck":
            self.stuck()
        elif command == "consult":
            self.consult(arg)
        elif command == "reply":
            self.reply(arg)
        else:
            self.ask(mark_ai=False)


# ---------------------------------------------------------------- Status bar


def _truncate(text, width):
    """`text` cut to `width` terminal columns, marked with an ellipsis."""
    if get_cwidth(text) <= width:
        return text
    while text and get_cwidth(text) > width - 1:
        text = text[:-1]
    return text + "\u2026"


def _ticket_segment(nav):
    """The Ticket's number or file plus title. A title that starts with the
    file's number ("03: ...") names the Ticket by itself."""
    title = nav.ticket_title
    if nav.tracker == "github":
        name = nav.ticket
    else:
        file = Path(nav.ticket)
        number = re.match(r"\d+", file.name)
        if title and number and title.startswith(number[0]):
            return title
        name = file.name
    return f"{name} {title}" if title else name


def status_line(nav, width=None):
    """The status bar for the Navigator's current state. In a terminal
    `width` columns wide, segments drop from the right instead of wrapping."""
    segments = []
    if nav.ticket:
        segments.append(_truncate(_ticket_segment(nav), STATUS_TICKET_WIDTH))
    if nav.fast:
        segments.append("fast")
    consult = nav.consults.get(nav.ticket)
    if consult and consult.level:
        segments.append(nav.msg["tip"].format(n=consult.level, max=MAX_TIP_LEVEL))
    numbers = " ".join(f"#{e.number}" for e in nav.open_checks.open_items())
    if numbers:
        segments.append(nav.msg["status_open"].format(numbers=numbers))
    # Any plain text stands for all of it: it is routed the same.
    target = nav.route("plain text")[0]
    if target == "reply":
        segments.append(f"\u21b3 #{nav.open_checks.active().number}")
    elif target == "consult":
        segments.append(f"\u21b3 {nav.msg['tag_consult']}")
    segments.append(nav.msg["calls_left"].format(n=nav.budget.left()))
    if nav.nudge_waits:
        segments.append(nav.msg["status_waits"])
    while True:
        line = " \u00b7 ".join(segments)
        if width is None:
            return line
        if len(segments) == 1 or get_cwidth(line) <= width:
            return _truncate(line, width)
        segments.pop()


class Handler(FileSystemEventHandler):
    def __init__(self, nav):
        self.nav = nav

    def on_modified(self, event):
        if event.is_directory:
            return
        p = Path(event.src_path)
        if p.suffix not in WATCH_SUFFIXES:
            return
        if IGNORE_PARTS & set(p.parts):
            return
        self.nav.schedule(p)


# ---------------------------------------------------------------- Input line


class CommandCompleter(Completer):
    """Tab on the input line: the commands, '#n' for the open Findings and,
    with a local tracker, the Ticket files 't' can name."""

    def __init__(self, nav):
        self.nav = nav

    def get_completions(self, document, complete_event):
        line = document.text_before_cursor
        if line.startswith("t ") and self.nav.tracker == "local":
            yield from self._scratch_paths(line[2:])
            return
        numbers = [f"#{e.number}" for e in self.nav.open_checks.open_items()]
        for command in ("?", "?!", "#", *numbers, "t", "m"):
            if command.startswith(line):
                yield Completion(command, start_position=-len(line))

    def _scratch_paths(self, typed):
        """The markdown files under .scratch/ whose path contains `typed`."""
        wanted = typed.replace("\\", "/").lower()
        files = sorted((self.nav.root / ".scratch").rglob("*.md"))
        for file in files:
            path = file.relative_to(self.nav.root).as_posix()
            if wanted in path.lower():
                yield Completion(path, start_position=-len(typed))


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def prompt_session(nav):
    """The input line, with its history kept across restarts."""
    history = nav.root / ".review" / "input_history"
    history.parent.mkdir(parents=True, exist_ok=True)

    def toolbar():
        return status_line(nav, session.app.output.get_size().columns)

    session = PromptSession(
        bottom_toolbar=toolbar,
        history=FileHistory(str(history)),
        completer=CommandCompleter(nav),
        # Only on Tab: an open menu would take arrow up away from the history.
        complete_while_typing=False,
        style=INPUT_STYLE,
    )
    nav.on_change = session.app.invalidate
    return session


def _read_lines(nav, read_line):
    """Hand the Driver's lines to the Navigator until Ctrl-C or Ctrl-D."""
    try:
        while True:
            nav.handle_input(read_line().strip())
    except (EOFError, KeyboardInterrupt):
        pass


def run_session(nav):
    """Greet, take the Driver's input and say goodbye. In a terminal, what
    other threads print meanwhile appears above the input line and leaves
    what is typed intact."""
    terminal = interactive()
    # raw: the colour codes pass through. The banner and the last line are
    # inside too, so a legacy Windows console renders their colours as well.
    with patch_stdout(raw=True) if terminal else nullcontext():
        nav.greet()
        _read_lines(nav, prompt_session(nav).prompt if terminal else input)
        print(f"{C['off']}\n{C['grey']}{nav.msg['session_ended']}{C['off']}")


def main():
    ap = argparse.ArgumentParser(description="Navigator for pair programming")
    ap.add_argument("path", nargs="?", default=".")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument(
        "--fast",
        action="store_true",
        help="cheaper model (haiku); unrelated to --mode fast",
    )
    ap.add_argument(
        "--mode",
        choices=MODES,
        default="learn",
        help="how strict the Navigator is ('m' toggles while running)",
    )
    ap.add_argument(
        "--budget", type=int, default=DEFAULT_BUDGET, help="LLM calls per hour"
    )
    ap.add_argument(
        "--idle",
        type=float,
        default=DEFAULT_IDLE_SECONDS,
        help="seconds of pause before a passive Nudge fires",
    )
    ap.add_argument("--lang", choices=["en", "de"], default="en")
    ap.add_argument("--no-lint", action="store_true")
    args = ap.parse_args()

    root = Path(args.path).resolve()
    msg = MSG[args.lang]
    if not (root / ".git").exists():
        sys.exit(msg["no_git"])
    if not have("claude"):
        sys.exit(msg["no_claude"])

    nav = Navigator(
        root,
        "haiku" if args.fast else args.model,
        args.budget,
        args.no_lint,
        args.lang,
        args.idle,
        mode=args.mode,
    )

    obs = Observer()
    obs.schedule(Handler(nav), str(root), recursive=True)
    obs.start()

    run_session(nav)
    obs.stop()
    obs.join()


if __name__ == "__main__":
    main()
