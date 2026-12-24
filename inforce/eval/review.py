"""The owner's review of drafted gold questions, one key each, and the later recheck.

``review`` shows one draft at a time with what a decision needs: the question and answer, each
quote marked in its paragraph with the sentences it hangs from, the document with its dates and
whether that paragraph is in force on the question's date, and what the two models said. Drafts
that pass the code check and that both models support come first, then those the models disagree
on; a draft that fails the code check is hidden unless ``show_failed``. The code check is run again
here, so a draft that no longer fits the snapshot is not shown as good.

Each answer is on disk before the next draft is shown, so quitting or a crash loses nothing and
the next session goes on from there. An accepted draft is appended to the gold items only if it
passes the validator; a rejected one goes to the rejected file with a one-word reason. ``u`` takes
back an answer of the same session, and ``reopen`` one of any session, by the ID shown when it was
saved.

``recheck`` shows a sample of the items checked at least a week ago, without the models' verdicts
or anything about the first check, and records whether the owner still agrees.

What keeps the answers the owner's own, and all of them:

- they are read from a person at a terminal, on which the question is shown, and nowhere else;
- one session has the question set at a time, and every save starts from the files as they are at
  that moment and changes one record (``inforce.eval.files``);
- a key counts only once the question has been on the screen for a moment, and every save is
  confirmed there;
- text from a draft or a page is shown with its control characters written out, and marked
  wherever it is cut.

No model is called here, and nothing answers for the owner.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import re
import select
import shlex
import shutil
import subprocess
import sys
import time
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.padding import Padding
from rich.table import Table
from rich.text import Text

from inforce.eval.candidates import Candidate, _today, code_precheck, read_candidates
from inforce.eval.files import Record, read_records, session, update
from inforce.eval.gold import (
    MAX_QUOTE_CHARS,
    QUOTAS,
    Citation,
    GoldItem,
    _quote_para,
    assign_split,
    make_id,
    question_key,
    validate,
)
from inforce.eval.passages import lead_in, table_header, title_of, where
from inforce.graph.status import Graph
from inforce.models import Doc, Paragraph
from inforce.store import Snapshot, read_snapshot
from inforce.textnorm import find_normalized

SNAPSHOT_DIR = "data/snapshot/rbi"
SETTLE = 1.0  # seconds a new question is on the screen before a key can answer it
QUIET = 0.3  # and a key held down until then must have been let go for this long
CLOSEST = 3  # passages shown for an unanswerable draft; the full view shows every one found
REASONS = {"1": "unclear", "2": "wrong", "3": "quote", "4": "status", "5": "type",
           "6": "trivial", "7": "duplicate"}
AUDIENCES = {"nbfc": "for NBFCs", "payments": "for payment companies", None: "for any company"}
CHECKS = {
    "single_fact": "Does the marked text give this answer?",
    "table_lookup": "Does the marked row give this answer?",
    "multi_hop": "Do the marked texts give this answer, and are both needed?",
    "in_force_temporal": "Was this the rule on that date, and does it give this answer?",
    "trap": "Does the rule in force give this answer, and has the old rule stopped applying?",
    "unanswerable": "Do the passages found leave this question without an answer?",
}
FIELDS = ("question", "answer", "type", "as_of", "entity", "citations", "trap_source")
KEYS = "y accept · n reject · e edit · s skip · f full text · u undo · q quit > "
WHY = ("why?  1 unclear · 2 wrong answer · 3 quote does not support it · 4 not in force · "
       "5 wrong type · 6 trivial · 7 duplicate · 8 another word · Enter back > ")
AGAIN = "y yes · n no · f full text · u undo · q quit > "
LAST = "That was the last one. u undo · any other key to finish > "
CUT = "[cut here, f shows it all]"


# ------------------------------------------------------------------ keys


class NoTerminal(RuntimeError):
    """There is no terminal, so nobody can be reading the question and answering it."""


def _need_terminal() -> None:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise NoTerminal("the answers are the owner's own, so this runs only in a terminal: "
                         "nothing piped in, and nothing redirected")


def read_key(prompt: str, *, settle: float = 0.0) -> str:
    """One key from the terminal, with no Enter. Keys pressed before the prompt was shown are
    dropped. With ``settle`` so are those of the first ``settle`` seconds, and a key held down
    past them until it is let go: they were meant for the question before. An arrow or function key
    is returned as an empty answer. ``NoTerminal`` when the input or the output is not one."""
    _need_terminal()
    import termios
    import tty

    fd = sys.stdin.fileno()
    before = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd, termios.TCSAFLUSH)
        until = time.monotonic() + settle
        sys.stdout.write(prompt)
        sys.stdout.flush()
        while (left := until - time.monotonic()) > 0:
            if select.select([fd], [], [], left)[0]:
                if not os.read(fd, 1024):
                    raise EOFError
                until = max(until, time.monotonic() + QUIET)
        key = os.read(fd, 1)
        while key and (key == b"\x1b" or key[0] >= 0x80) and select.select([fd], [], [], 0.02)[0]:
            os.read(fd, 32)  # the rest of an arrow key or an accented letter
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, before)
    if key in (b"", b"\x04"):  # the terminal is gone, or Ctrl-D
        raise EOFError
    answer = key.decode("ascii", errors="ignore").strip()
    answer = answer if answer.isprintable() else ""
    sys.stdout.write(answer + "\n")
    return answer


def _ask(ask: Callable[..., str], prompt: str) -> str:
    """The answer in lower case; "q" when the input has ended, the window is gone or Ctrl-C was
    pressed."""
    try:
        return ask(prompt).strip().lower()
    except (EOFError, KeyboardInterrupt, OSError):
        return "q"


# ------------------------------------------------------------------ the screen


def visible(text: Any) -> str:
    """``text`` with every character that a terminal obeys, or that draws nothing, written out as
    its escape, so what is judged is what is there. A line break stays one."""
    def drawn(c: str) -> str:
        if c == "\n" or c.isprintable():
            return c
        if c == "\t" or unicodedata.category(c) == "Zs":
            return " "
        return c.encode("unicode_escape").decode()

    return "".join(map(drawn, str(text)))


def _day(d: date | None) -> str:
    return f"{d.day} {d:%B %Y}" if isinstance(d, date) else "no date"


def _dates(doc: Doc) -> str:
    issued = f"issued {_day(doc.issued)}" if doc.issued else "issue date not known"
    newer = doc.version_date not in (None, doc.issued)
    return f"{issued}, updated {_day(doc.version_date)}" if newer else issued


def _name(type: Any) -> str:
    return "temporal" if type == "in_force_temporal" else str(type).replace("_", " ")


def _cand_id(record: Record) -> str | None:
    prov = record.get("provenance")
    return record.get("cand_id") or (prov.get("cand_id") if isinstance(prov, dict) else None)


class _Screen:
    """Draws one question. ``full`` shows every text whole, and ``cut`` says whether the last
    drawing left any out. ``blind`` leaves out what the models and the first check said."""

    def __init__(self, console: Console, snap: Snapshot, graph: Graph):
        self.console, self.graph = console, graph
        self.docs: dict[str, Doc] = {d.doc_id: d for d in snap.docs}
        self.full = self.cut = False

    def draw(self, it: Candidate | GoldItem, head: str, *, blind: bool = False,
             quota: str = "", problems: Iterable[str] = ()) -> None:
        window = self.console.height if self.console.is_terminal else math.inf
        if self.console.is_terminal:
            self.console.clear()
        for roomy in (True,) if self.full else (True, False):
            self.cut = not roomy
            parts = self._parts(it, blind, quota, problems, roomy)
            used = sum(len(self.console.render_lines(p)) for p in parts) + 5  # heading, note, keys
            if used <= window:
                break
        self.console.rule(Text(visible(head)))
        for p in parts:
            self.console.print(p)
        if used > window:
            self.console.print(Text(f"This takes {used} lines and the window shows {window}: "
                                    "scroll up for the question.", style="yellow"))

    def _parts(self, it, blind: bool, quota: str, problems: Iterable[str], roomy: bool) -> list:
        parts: list[Any] = [Text(quota, style="dim")] if quota else []
        parts.append(self._line("Question", it.question, "bold"))
        about = f"{_name(it.type)} · asked as of {_day(it.as_of)} · " \
                f"{AUDIENCES.get(it.entity, it.entity)}"
        parts.append(self._line("", about, "cyan"))
        parts.append(self._line("Answer", it.answer, "bold"))
        for c in it.citations or []:
            parts += self._source("Rule", c, it, True, roomy)
        if it.trap_source is not None:
            parts += self._source("Old rule", it.trap_source, it, False, roomy)
        checks = (it.provenance or {}).get("prechecks") or {}
        if it.type == "unanswerable":
            parts += self._found(checks.get("found"))
        if not blind:
            parts += self._models(it, checks)
        parts += [self._line("Fails", p, "red") for p in problems]
        parts.append(self._line("Check", CHECKS.get(it.type, ""), "dim"))
        return parts

    @staticmethod
    def _line(label: str, value: Any, style: str = "") -> Table:
        """A label and its text, which wraps under itself; a word too long for a line goes on in
        the next one (left to itself, a table would cut it)."""
        row = Table.grid(padding=0)
        row.add_column(width=10)
        row.add_column(overflow="fold")
        row.add_row(Text(label, style="bold blue"),
                    value if isinstance(value, Text) else Text(visible(value), style=style))
        return row

    def _short(self, text: Any, room: int) -> Text:
        text = visible(text)
        if self.full or len(text) <= room:
            return Text(text)
        self.cut = True
        return Text.assemble(text[:room].rsplit(" ", 1)[0], " ", (CUT, "yellow"))

    def _source(self, label: str, c: Citation, it, in_force: bool, roomy: bool) -> list:
        doc = self.docs.get(c.doc_id)
        if doc is None:
            return [self._line(label, f"{c.doc_id} is not held", "red")]
        out: list[Any] = [Text(""), self._line(label, title_of(doc), "")]
        pid = _quote_para(c.quote, doc)
        ref = doc.refs[0] if doc.refs else doc.doc_id
        good, words = False, "no date to judge it on"
        if it.as_of is not None:
            st = self.graph.status_on(pid or doc.doc_id, it.as_of, it.entity)
            good = (st.status == "in_force") is in_force
            words = f"in force on {_day(it.as_of)}" if st.status == "in_force" else (
                f"{_name(st.status)}" + (f" since {_day(st.since)}" if st.since else ""))
        out.append(self._line("", Text.assemble(
            (visible(f"{ref} · {_dates(doc)} · "), "dim"), (words, "green" if good else "bold red"))))
        if pid is None:
            return [*out, self._line("", "the quote is not found exactly once in this document",
                                     "red"), Padding(Text(visible(c.quote)), (0, 0, 0, 2))]
        p = next(x for x in doc.paragraphs if x.para_id == pid)
        if where(p):
            place = self._short(where(p), 240)
            place.stylize("dim")
            out.append(self._line("", place))
        return [*out, *self._passage(doc, p, c.quote, roomy)]

    def _passage(self, doc: Doc, p: Paragraph, quote: str, roomy: bool) -> list:
        """The paragraph with its quote marked, under what it hangs from; and, where there is
        room, between its neighbours."""
        i = next(k for k, x in enumerate(doc.paragraphs) if x.para_id == p.para_id)
        shown = {x.para_id: x for x in lead_in(doc, p)}
        header = table_header(doc, p)
        if header is not None:
            shown[header.para_id] = header
        if roomy:
            shown |= {x.para_id: x for x in doc.paragraphs[max(i - 1, 0) : i + 2]
                      if x.kind != "heading"}
        shown[p.para_id] = p
        out, last = [], None
        for x in sorted(shown.values(), key=lambda x: x.ordinal):
            if last is not None and x.ordinal > last + 1:
                out.append(Padding(Text("⋮", style="dim"), (0, 0, 0, 2)))
            if x is p:
                body = self._marked(x.text, quote)
            else:
                body = self._short(x.text, 400 if x is header else 180)
                body.stylize("dim")
            out.append(Padding(body, (0, 0, 0, 2)))
            last = x.ordinal
        return out

    def _marked(self, text: str, quote: str, whole: int = 900, around: int = 280) -> Text:
        """``text`` with the quote marked, cut around it when it is long."""
        spans = find_normalized(quote, text)
        start, end = 0, len(text)
        if spans and len(text) > whole and not self.full:
            a, b = spans[0][0], spans[-1][1]
            start = 0 if a <= around else text.rfind(" ", 0, a - around) + 1
            end = text.find(" ", b + around)
            end = len(text) if end < 0 else end
            self.cut = self.cut or start > 0 or end < len(text)
        body, at = Text(), start
        if start:
            body.append(CUT, "yellow").append(" ")
        for a, b in spans:
            body.append(visible(text[at:a])).append(visible(text[a:b]), "bold reverse")
            at = b
        body.append(visible(text[at:end]))
        if end < len(text):
            body.append(" ").append(CUT, "yellow")
        return body

    def held(self, found: Any) -> list[tuple[Doc, list[Paragraph]]]:
        """The passages a search found that can be shown, closest first."""
        out = []
        for f in found or []:
            doc = self.docs.get(f.get("doc_id"))
            wanted = set(f.get("para_ids") or [])
            ps = [p for p in doc.paragraphs if p.para_id in wanted] if doc is not None else []
            if ps:
                out.append((doc, ps))
        return out

    def _found(self, found: Any) -> list:
        """The passages a search returns for the question, each in full."""
        if not found:
            return [self._line("Found", "no passage is recorded for this question", "red")]
        near = found if self.full else found[:CLOSEST]
        how_many = "" if len(near) == len(found) else \
            f", the {len(near)} closest of {len(found)} (f shows them all)"
        self.cut = self.cut or len(near) < len(found)
        out: list[Any] = [Text(""), self._line(
            "Found", f"the passages a search returns for this question{how_many}")]
        for f in near:
            passage = self.held([f])
            if not passage:
                out.append(Padding(Text(visible(f"{f.get('doc_id')} is not held"), style="red"),
                                   (0, 0, 0, 2)))
            for doc, ps in passage:
                out.append(Padding(Text(visible(f"{title_of(doc)} · {_dates(doc)}"), style="cyan"),
                                   (0, 0, 0, 2)))
                out += [Padding(Text(visible(p.text)), (0, 0, 0, 4)) for p in ps]
        return out

    def _models(self, it, checks: dict[str, Any]) -> list:
        out: list[Any] = []
        for key in ("model_a", "model_b"):
            v = checks.get(key)
            if not isinstance(v, dict):
                continue
            if "answerable_from_these" in v:
                said = {"no": "the passages found do not answer it",
                        "yes": "the passages found answer it"}.get(
                            v["answerable_from_these"], "the passages found partly answer it")
                good = v["answerable_from_these"] == "no"
            else:
                said = f"quote supports it: {v.get('supports')} · " \
                       f"answer right: {v.get('answer_correct')}"
                good = v.get("supports") == "yes" and v.get("answer_correct") == "yes"
            who = f"{v.get('model')}" + (" (wrote this draft)" if v.get("same_as_generator") else "")
            line = Text.assemble(visible(who) + " · ", (visible(said), "green" if good else "yellow"))
            if v.get("issue"):
                line.append(" · ").append_text(self._short(v["issue"], 240))
            out.append(self._line("Model", line))
        if out and it.provenance.get("edited"):
            out.append(self._line("", "the models read the text as it was before your edit", "yellow"))
        return [Text(""), *out]


# ------------------------------------------------------------------ editing


def _edit(c: Candidate, kept: Path) -> Record | str:
    """The fields of ``c`` as changed in the owner's editor, or why nothing is changed. A text that
    cannot be used stays in ``kept``, and the next edit of this draft goes on with it."""
    record = c.to_dict()
    before = {k: record[k] for k in FIELDS}
    text = "".join(ch if ch == "\n" or ch.isprintable() else json.dumps(ch)[1:-1]
                   for ch in json.dumps(before, ensure_ascii=False, indent=2)) + "\n"
    if not kept.exists():
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(text, encoding="utf-8")
    command = os.environ.get("VISUAL") or os.environ.get("EDITOR") or (
        "nano" if shutil.which("nano") else "vi")
    problem = ""
    try:
        code = subprocess.run([*shlex.split(command), str(kept)], check=False).returncode
        problem = f"the editor stopped with code {code}" if code else ""
    except (OSError, ValueError) as exc:
        problem = f"the editor did not start ({command}): {exc}"
    own = kept.read_text(encoding="utf-8", errors="replace") if kept.exists() else ""
    if own == text or not own.strip():
        kept.unlink(missing_ok=True)
        return f"{problem}; nothing changed" if problem else "no change made"
    after = None
    if not problem:
        try:
            after = json.loads(own)
            problem = _shape(after)
        except ValueError as exc:
            problem = f"the edited text could not be read ({exc})"
    if problem:
        return f"{problem}; nothing changed, and your text is kept: e goes on with it, and an " \
               "empty file drops it"
    if after == before:
        kept.unlink(missing_ok=True)
        return "no change made"
    return after


def _shape(d: Any) -> str:
    """What is wrong with the shape of an edited item. What it says is the code check's to judge."""
    if not isinstance(d, dict):
        return "the item must stay one JSON object"
    for k in FIELDS:
        if k not in d:
            return f"{k} is missing"
    for k in d:
        if k not in FIELDS:
            return f"{k} is not one of the fields"
    for k in ("question", "answer", "type"):
        if not isinstance(d[k], str):
            return f"{k} must be text"
    try:
        date.fromisoformat(d["as_of"])
    except (TypeError, ValueError):
        return "as_of must be a date like 2026-06-01"
    trap = [d["trap_source"]] if d["trap_source"] is not None else []
    if not isinstance(d["citations"], list) or not all(
            isinstance(x, dict) and set(x) == {"doc_id", "quote"}
            and all(isinstance(v, str) for v in x.values()) for x in [*d["citations"], *trap]):
        return "each citation must hold a doc_id and a quote, and nothing else"
    return ""


# ------------------------------------------------------------------ a session


class _Refused(Exception):
    """An answer that must not be saved, and why."""


class _Sitting:
    """What a review and a recheck share: the screen, the keys, the note shown with the next
    question, and a save that says so when it fails."""

    def __init__(self, ask: Callable[..., str], console: Console, snap: Snapshot, graph: Graph):
        self.console, self.screen, self.ask = console, _Screen(console, snap, graph), ask
        self.first_ask = _once_read(ask)
        self.note: tuple[str, ...] = ()

    def say(self, text: str, style: str = "") -> None:
        self.console.print(Text(visible(text), style=style))

    def tell(self, text: str, style: str = "green") -> None:
        """Keep a line to be shown just above the keys of the next screen."""
        self.note = (text, style)

    def say_note(self) -> None:
        if self.note:
            self.say(*self.note)
        self.note = ()

    def save(self, path: str | Path, change: Callable[[list[Record]], list[Record] | None]) -> bool:
        """Change one file on the disk. False, with the reason on the screen, when it is not."""
        try:
            update(path, change)
        except _Refused as exc:
            for why in exc.args:
                self.say(f"Not saved: {why}", "red")
        except (OSError, ValueError) as exc:
            self.say(f"Not saved: {exc}. The file is as it was; try again, or q to stop.", "red")
        else:
            return True
        return False

    def show_all(self) -> bool:
        """Turn the full view on or off; False when there is nothing more to show."""
        if not self.screen.full and not self.screen.cut:
            self.say("Nothing was cut: this is the full text.")
            return False
        self.screen.full = not self.screen.full
        return True


def _once_read(ask: Callable[..., str]) -> Callable[..., str]:
    """``ask`` for a question that has just appeared (see ``read_key``)."""
    return partial(ask, settle=SETTLE) if ask is read_key else ask


# ------------------------------------------------------------------ review


@dataclass
class ReviewStats:
    """What a session did. ``shown`` counts drafts; ``refused`` is accepts the validator stopped;
    ``hidden`` is drafts that failed the code check and ``full`` those whose type has its quota."""

    shown: int = 0
    accepted: int = 0
    rejected: int = 0
    skipped: int = 0
    edited: int = 0
    refused: int = 0
    hidden: int = 0
    full: int = 0
    left: int = 0
    quit: bool = False


def _tier(c: Candidate, problems: list[str]) -> int:
    """Where a draft comes in the order: 0 when both models support it, 1 when they do but one
    doubts the answer, 2 when they disagree, 3 when the code check fails."""
    if problems:
        return 3
    checks = (c.provenance or {}).get("prechecks") or {}
    both = [v for v in (checks.get("model_a"), checks.get("model_b")) if isinstance(v, dict)]
    if len(both) < 2:
        return 2
    if c.type == "unanswerable":
        return 0 if all(v.get("answerable_from_these") == "no" for v in both) else 2
    if not all(v.get("supports") == "yes" for v in both):
        return 2
    return 0 if all(v.get("answer_correct") == "yes" for v in both) else 1


def _reopened(c: Candidate) -> bool:
    return bool((c.provenance or {}).get("reopened"))


class _Review(_Sitting):
    def __init__(self, cands_path, items_path, rejected_path, snap: Snapshot, graph: Graph,
                 show_failed: bool, today: date, ask: Callable[..., str], console: Console,
                 clock: Callable[[], float]):
        super().__init__(ask, console, snap, graph)
        self.cands_path, self.items_path, self.rejected_path = cands_path, items_path, rejected_path
        self.snap, self.graph, self.today, self.clock = snap, graph, today, clock
        self.stats = ReviewStats()
        self.tell("Every answer is saved at once. q stops, and the same command goes on from "
                  "there.", "cyan")
        self.recount()
        self.cands = {c.cand_id: c for c in read_candidates(cands_path)}
        new = [c for c in self.cands.values() if not self.is_answered(c)]
        self.problems = {c.cand_id: self.check(c) for c in new}
        tiers = {c.cand_id: _tier(c, self.problems[c.cand_id]) for c in new}
        shown = [c for c in new if show_failed or tiers[c.cand_id] < 3 or _reopened(c)]
        self.stats.hidden = len(new) - len(shown)
        self.order = [c.cand_id for c in sorted(
            shown, key=lambda c: (not _reopened(c), tiers[c.cand_id]))]
        self.skipped: set[str] = set()
        self.history: list[tuple[Candidate, str]] = []  # this session's answers, latest last
        self.seen: set[str] = set()

    def recount(self) -> None:
        """What is answered and how full each type is, by the two files as they are now."""
        held = read_records(self.items_path)
        answers = [*held, *read_records(self.rejected_path)]
        self.count = Counter(r.get("type") for r in held)
        self.answered = {_cand_id(r) for r in answers}
        self.asked = {question_key(str(r.get("question"))) for r in answers}

    def check(self, c: Candidate) -> list[str]:
        wrong = code_precheck(c, self.snap, self.graph)
        found = ((c.provenance or {}).get("prechecks") or {}).get("found")
        if c.type == "unanswerable" and not self.screen.held(found):
            wrong.append("there is no passage to judge this by: run `inforce gold precheck` first")
        return wrong

    # -------------------------------------------------- which one is next

    def is_answered(self, c: Candidate) -> bool:
        """Whether this draft, or another draft of the same question, has its answer."""
        return c.cand_id in self.answered or question_key(str(c.question)) in self.asked

    def is_full(self, c: Candidate) -> bool:
        return self.count[c.type] >= QUOTAS.get(c.type, math.inf)

    def open(self) -> list[Candidate]:
        drafts = (self.cands[i] for i in self.order if i not in self.skipped)
        return [c for c in drafts if not self.is_answered(c)]

    def next(self) -> Candidate | None:
        return next((c for c in self.open() if not self.is_full(c)), None)

    # -------------------------------------------------- one draft

    def judge(self, c: Candidate) -> bool:
        """Show ``c`` until it is answered; False when the owner quits."""
        self.screen.full = False
        self.draw(c)
        if c.cand_id not in self.seen:
            self.seen.add(c.cand_id)
            self.stats.shown += 1
        started, ask = self.clock(), self.first_ask
        while True:
            key, ask = _ask(ask, KEYS)[:1], self.ask
            if key == "q":
                self.stats.quit = True
                return False
            if (key == "y" and self.accept(c, started)) or (key == "n" and self.reject(c, started)) \
                    or (key == "s" and self.skip(c)) or (key == "u" and self.undo()):
                return True
            if key == "e":
                c = self.change(c)
            if key == "f" and self.show_all():
                self.draw(c)

    def draw(self, c: Candidate) -> None:
        left = sum(not self.is_full(x) for x in self.open())
        quota = " · ".join(f"{self.count[t]}/{n} {_name(t)}" for t, n in QUOTAS.items())
        self.screen.draw(c, f"{_name(c.type)} · {left} left to review", quota=quota,
                         problems=self.problems[c.cand_id])
        self.say_note()

    def minutes(self, started: float) -> float:
        return max(round((self.clock() - started) / 60, 2), 0.01)

    def earlier(self, c: Candidate, held: list[Record], rejected: list[Record]) -> list[str]:
        """Why ``c`` cannot be answered: the answer its question has already."""
        for records, how in ((held, "already in the gold set"), (rejected, "already rejected")):
            for r in records:
                if question_key(str(r.get("question"))) == question_key(c.question):
                    why = (f"this question is {how} as {r.get('id')}; `inforce gold reopen "
                           f"{r.get('id')}` takes that answer back")
                    return [why]
        return []

    def accept(self, c: Candidate, started: float) -> bool:
        minutes = self.minutes(started)

        def add(held: list[Record]) -> list[Record]:
            items = [GoldItem.from_dict(r) for r in held]
            item = dataclasses.replace(
                c.to_gold_item(), split=assign_split(c.type, items),
                provenance={**(c.provenance or {}), "cand_id": c.cand_id, "checker": "owner",
                            "checked_on": self.today.isoformat(), "minutes": minutes})
            wrong = self.earlier(c, held, read_records(self.rejected_path))
            n, quota = sum(it.type == c.type for it in items), QUOTAS.get(c.type, math.inf)
            if n >= quota:
                wrong.append(f"the set has {n} of {quota} {_name(c.type)} questions, its quota")
            wrong = wrong or [e for e in validate([item], self.snap, self.graph)
                              if e not in self.problems[c.cand_id]] + self.problems[c.cand_id]
            if wrong:
                raise _Refused(*wrong)
            return [*held, item.to_dict()]

        if not self.save(self.items_path, add):
            self.stats.refused += 1
            return False
        self.done(c, "accepted", "accepted")
        return True

    def reject(self, c: Candidate, started: float) -> bool:
        minutes = self.minutes(started)
        why = _ask(self.ask, WHY)
        if why == "8":  # a word of the owner's own, typed on a line of its own
            why = _ask(input if self.ask is read_key else self.ask, "in one word > ")
        words = re.findall(r"[\w-]+", REASONS.get(why, why if len(why) > 1 else ""))
        if not words:  # Enter, or a key that is no reason: nothing is rejected
            return False

        def add(held: list[Record]) -> list[Record]:
            wrong = self.earlier(c, read_records(self.items_path), held)
            if wrong:
                raise _Refused(*wrong)
            return [*held, {**c.to_dict(), "reason": words[0], "minutes": minutes,
                            "rejected_on": self.today.isoformat()}]

        if not self.save(self.rejected_path, add):
            return False
        self.done(c, "rejected", f"rejected as {words[0]}")
        return True

    def skip(self, c: Candidate) -> bool:
        def last(held: list[Record]) -> list[Record] | None:
            mine = [r for r in held if r.get("cand_id") == c.cand_id]
            return [r for r in held if r.get("cand_id") != c.cand_id] + mine if mine else None

        if not self.save(self.cands_path, last):
            return False
        self.skipped.add(c.cand_id)
        self.done(c, "skipped", "")
        return True

    def done(self, c: Candidate, how: str, saved: str) -> None:
        self.recount()
        self.history.append((c, how))
        setattr(self.stats, how, getattr(self.stats, how) + 1)
        self.tell(f"Saved: {saved}, {c.id}. u takes it back." if saved else
                  "Skipped: it comes last next time.")

    def undo(self) -> bool:
        """Take back the last answer of this session, on disk too, so it is asked again."""
        if not self.history:
            self.say("Nothing to undo in this session. `inforce gold reopen <ID>` takes back an "
                     "earlier answer.")
            return False
        c, how = self.history[-1]
        path = {"accepted": self.items_path, "rejected": self.rejected_path}.get(how)
        if path is not None and not self.save(
                path, lambda held: [r for r in held if _cand_id(r) != c.cand_id]):
            return False
        self.history.pop()
        self.skipped.discard(c.cand_id)
        self.recount()
        setattr(self.stats, how, getattr(self.stats, how) - 1)
        self.tell(f"Taken back: {c.id} is open again.")
        return True

    def change(self, c: Candidate) -> Candidate:
        name = hashlib.sha256(str(c.cand_id).encode()).hexdigest()[:12]
        kept = Path(self.cands_path).parent / f"edit-{name}.json"
        try:
            after = _edit(c, kept)
        except OSError as exc:
            after = f"the edit could not be started or read ({exc}); nothing changed"
        if isinstance(after, str):
            self.tell(after, "yellow")
            self.draw(c)
            return c
        new: Record = {}

        def mine(held: list[Record]) -> list[Record]:
            at = next((i for i, r in enumerate(held) if r.get("cand_id") == c.cand_id), len(held))
            now = held[at] if at < len(held) else c.to_dict()
            new.update({**now, **after, "id": make_id(after["question"]),
                        "provenance": {**(now.get("provenance") or {}), "edited": True}})
            return [*held[:at], new, *held[at + 1 :]]

        if not self.save(self.cands_path, mine):
            return c
        kept.unlink(missing_ok=True)
        c = self.cands[c.cand_id] = Candidate.from_dict(new)
        self.problems[c.cand_id] = self.check(c)
        self.stats.edited += 1
        if self.problems[c.cand_id]:
            self.tell("Edited. The code check fails, as shown above.", "red")
        else:
            self.tell("Edited. The code check passes.")
        self.draw(c)
        return c

    def finish(self) -> ReviewStats:
        s = self.stats
        self.recount()
        waiting = self.open()
        s.full = sum(self.is_full(c) for c in waiting)
        s.left = len(waiting) - s.full + s.skipped
        held = sum(self.count.values())
        self.console.rule()
        self.say(f"{s.accepted} accepted, {s.rejected} rejected, {s.skipped} skipped. {held} of "
                 f"{sum(QUOTAS.values())} gold questions held, {s.left} left to review.")
        if s.full:
            self.say(f"{s.full} more not shown: their type has its quota.")
        if s.hidden:
            self.say(f"{s.hidden} more failed the code check; --show-failed shows them.")
        if s.accepted or s.rejected:
            self.say("`inforce gold reopen <ID>` takes back an answer later.")
        return s


def review(cands_path: str | Path, items_path: str | Path, rejected_path: str | Path, *,
           snapshot: str | Path = SNAPSHOT_DIR, show_failed: bool = False,
           today: date | None = None, input: Callable[..., str] = read_key,
           console: Console | None = None,
           clock: Callable[[], float] = time.monotonic) -> ReviewStats:
    """Go through the drafts with the owner (see the module docstring). ``input`` is given a prompt
    and returns the answer; the default takes one key from a terminal. ``Busy`` when another
    session is open, ``NoTerminal`` when nobody could be answering."""
    if input is read_key:
        _need_terminal()
    with session(items_path, "gold review"):
        snap = read_snapshot(snapshot)
        s = _Review(cands_path, items_path, rejected_path, snap, Graph(snap), show_failed,
                    today or _today(), input, console or Console(highlight=False), clock)
        try:
            while True:
                c = s.next()
                if c is not None:
                    if not s.judge(c):
                        break
                elif not s.history:
                    break
                else:
                    s.say_note()
                    if _ask(s.first_ask, LAST)[:1] != "u":
                        break
                    s.undo()
        except KeyboardInterrupt:  # Ctrl-C outside a prompt; what was saved is saved
            s.stats.quit = True
        return s.finish()


# ------------------------------------------------------------------ taking back an earlier answer


class NoAnswer(LookupError):
    """No question with this ID has an answer."""


def reopen(ref: str, cands_path: str | Path, items_path: str | Path, rejected_path: str | Path, *,
           today: date | None = None, input: Callable[..., str] = read_key,
           console: Console | None = None) -> bool:
    """Take back the latest answer to the question with the ID ``ref``, once the owner has seen it
    and said yes; True if so. The recheck goes first, if there was one, and is asked again. An
    accept or a reject goes with its record, and the draft is the first of the next review."""
    if input is read_key:
        _need_terminal()
    console, today = console or Console(highlight=False), today or _today()

    def say(text: str, style: str = "") -> None:
        console.print(Text(visible(text), style=style))

    with session(items_path, "gold reopen"):
        path, record = next(((p, r) for p in (items_path, rejected_path) for r in read_records(p)
                             if ref in (r.get("id"), _cand_id(r))), (None, None))
        if record is None:
            raise NoAnswer(f"no question with the ID {ref} has an answer")
        prov = record.get("provenance") or {}
        again = prov.get("recheck")
        if again:
            said = f"rechecked on {again.get('checked_on')}: {'yes' if again.get('agrees') else 'no'}"
        elif path is items_path:
            said = f"accepted on {prov.get('checked_on')}"
        else:
            said = f"rejected as {record.get('reason')} on {record.get('rejected_on')}"
        say(f"{record.get('id')} · {record.get('question')}", "bold")
        say(f"{said[0].upper()}{said[1:]}. Answer: {record.get('answer')}")
        if _ask(_once_read(input), "Take this back?  y yes · any other key no > ")[:1] != "y":
            say("Nothing changed.")
            return False
        if again:
            update(items_path, _with_recheck(record["id"], None))
            say("The recheck is taken back. `inforce gold recheck` asks this one again.", "green")
            return True
        cid = _cand_id(record) or f"c-{record.get('id')}"
        owners = {"cand_id", "checker", "checked_on", "minutes"}
        draft = {**{k: record.get(k) for k in ("id", *FIELDS)}, "cand_id": cid,
                 "provenance": {k: v for k, v in prov.items() if k not in owners}}

        def first(held: list[Record]) -> list[Record]:
            mine = next((r for r in held if r.get("cand_id") == cid), draft)
            mine = {**mine, "provenance": {**(mine.get("provenance") or {}),
                                           "reopened": today.isoformat()}}
            return [mine, *(r for r in held if r.get("cand_id") != cid)]

        update(cands_path, first)  # the draft is back before its answer goes
        update(path, lambda held: [r for r in held if r != record])
        say("Taken back. It is the first question of the next `inforce gold review`.", "green")
        return True


# ------------------------------------------------------------------ recheck


@dataclass
class RecheckStats:
    shown: int = 0
    agree: int = 0
    disagree: int = 0
    quit: bool = False


def _checked_on(record: Record) -> date | None:
    try:
        return date.fromisoformat(record["provenance"]["checked_on"])
    except (KeyError, TypeError, ValueError):
        return None


def recheck_sample(records: list[Record], today: date, *, fraction: float = 0.2,
                   min_age_days: int = 7, seed: int = 4563) -> list[str]:
    """The ids to look at again: ``fraction`` of the items checked at least ``min_age_days`` ago,
    less those rechecked already, so stopping half way does not enlarge the sample. The order
    comes from ``seed`` and each id alone, and does not change as items are added."""
    limit = today - timedelta(days=min_age_days)
    aged = [r for r in records if (_checked_on(r) or date.max) <= limit]
    waiting = [r["id"] for r in aged if not r["provenance"].get("recheck")]
    size = math.ceil(round(fraction * len(aged), 9)) - (len(aged) - len(waiting))
    waiting.sort(key=lambda i: hashlib.sha256(f"{seed}:{i}".encode()).hexdigest())
    return waiting[: max(size, 0)]


def _with_recheck(item_id: str, value: Record | None) -> Callable[[list[Record]], list[Record]]:
    """The change that gives one item its ``recheck`` and leaves every other record alone."""
    def change(held: list[Record]) -> list[Record]:
        at = next((i for i, r in enumerate(held) if r.get("id") == item_id), None)
        if at is None:
            raise _Refused("this item is no longer in the gold set")
        item = held[at]
        held[at] = {**item, "provenance": {**item["provenance"], "recheck": value}}
        return held

    return change


def recheck(items_path: str | Path, *, snapshot: str | Path = SNAPSHOT_DIR, fraction: float = 0.2,
            min_age_days: int = 7, seed: int = 4563, today: date | None = None,
            input: Callable[..., str] = read_key,
            console: Console | None = None) -> RecheckStats:
    """Ask the owner about a sample of older items again, showing nothing of the first check, and
    record ``recheck.agrees`` in each item as it is answered. ``u`` takes the last one back.
    ``Busy`` and ``NoTerminal`` as for ``review``."""
    if input is read_key:
        _need_terminal()
    today, console = today or _today(), console or Console(highlight=False)
    with session(items_path, "gold recheck"):
        sample = recheck_sample(read_records(items_path), today, fraction=fraction,
                                min_age_days=min_age_days, seed=seed)
        if not sample:
            console.print(f"Nothing to recheck: no item is due, {min_age_days} days or more after "
                          "its check.")
            return RecheckStats()
        snap = read_snapshot(snapshot)
        s = _Recheck(items_path, sample, today, input, console, snap, Graph(snap))
        try:
            s.run()
        except KeyboardInterrupt:
            s.quit = True
        said = list(s.answers.values())
        console.rule()
        console.print(f"{len(said)} rechecked: {sum(said)} the same as before, "
                      f"{len(said) - sum(said)} not.")
        return RecheckStats(len(said), sum(said), len(said) - sum(said), s.quit)


class _Recheck(_Sitting):
    def __init__(self, items_path, sample: list[str], today: date, ask: Callable[..., str],
                 console: Console, snap: Snapshot, graph: Graph):
        super().__init__(ask, console, snap, graph)
        self.items_path, self.sample, self.today = items_path, sample, today
        self.answers: dict[str, bool] = {}  # by item, in the order given
        self.quit = False

    def run(self) -> None:
        while True:
            waiting = [i for i in self.sample if i not in self.answers]
            if waiting:
                if not self.judge(waiting[0], len(waiting)):
                    return
            else:
                self.say_note()
                if _ask(self.first_ask, LAST)[:1] != "u":
                    return
                self.undo()

    def judge(self, item_id: str, left: int) -> bool:
        """Show one item until it is answered; False when the owner quits."""
        record = next((r for r in read_records(self.items_path) if r.get("id") == item_id), None)
        if record is None:  # taken out of the set since the sample was drawn
            self.sample.remove(item_id)
            return True
        self.screen.full = False
        self.draw(record, left)
        ask = self.first_ask
        while True:
            key, ask = _ask(ask, AGAIN)[:1], self.ask
            if key == "q":
                self.quit = True
                return False
            if key in ("y", "n"):
                said = {"agrees": key == "y", "checked_on": self.today.isoformat()}
                if self.save(self.items_path, _with_recheck(item_id, said)):
                    self.answers[item_id] = key == "y"
                    self.tell(f"Saved: {'yes' if key == 'y' else 'no'} to {item_id}. u takes it "
                              "back.")
                    return True
            if key == "u" and self.undo():
                return True
            if key == "f" and self.show_all():
                self.draw(record, left)

    def draw(self, record: Record, left: int) -> None:
        self.screen.draw(GoldItem.from_dict(record), f"recheck · {left} left", blind=True)
        self.say_note()
        self.say("Is this a good question with a right answer?")

    def undo(self) -> bool:
        if not self.answers:
            self.say("Nothing to undo in this session. `inforce gold reopen <ID>` takes back an "
                     "earlier answer.")
            return False
        item_id = next(reversed(self.answers))
        if not self.save(self.items_path, _with_recheck(item_id, None)):
            return False
        del self.answers[item_id]
        self.tell(f"Taken back: {item_id} is asked again.")
        return True


__all__ = ["MAX_QUOTE_CHARS", "NoAnswer", "NoTerminal", "RecheckStats", "ReviewStats", "read_key",
           "recheck", "recheck_sample", "reopen", "review", "visible"]
