"""The owner's review of drafted gold questions, one key each, and the later recheck.

``review`` shows one draft at a time with what a decision needs: the question and answer, each
quote marked in its paragraph with the sentences it hangs from, the document and whether that
paragraph is in force on the question's date, and what the two models said. Drafts that pass the
code check and that both models support come first, then those the models disagree on; a draft that
fails the code check is hidden unless ``show_failed``. The code check is run again here, so a draft
that no longer fits the snapshot is not shown as good.

Each answer is on disk before the next draft is shown, so quitting or a crash loses nothing and
the next session goes on from there. An accepted draft is appended to the gold items only if it
passes the validator CI runs; a rejected one goes to the rejected file with a one-word reason.

``recheck`` shows a sample of the items checked at least a week ago, without the models' verdicts
or anything about the first check, and records whether the owner still agrees.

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
import tempfile
import time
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

from inforce.eval.candidates import (
    Candidate,
    _today,
    code_precheck,
    read_candidates,
    write_candidates,
)
from inforce.eval.gold import (
    MAX_QUOTE_CHARS,
    QUOTAS,
    Citation,
    GoldItem,
    _quote_para,
    assign_split,
    make_id,
    read_items,
    validate,
    write_records,
)
from inforce.eval.passages import lead_in, table_header, title_of, where
from inforce.graph.status import Graph
from inforce.models import Doc, Paragraph
from inforce.store import Snapshot, read_snapshot
from inforce.textnorm import find_normalized

SNAPSHOT_DIR = "data/snapshot/rbi"
QUIET = 0.3  # seconds without a key before a new screen is answered, so a held key answers one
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
KEYS = "y accept · n reject · e edit · s skip · u undo · q quit > "
WHY = ("why?  1 unclear · 2 wrong answer · 3 quote does not support it · 4 not in force · "
       "5 wrong type · 6 trivial · 7 duplicate · 8 another word · Enter back > ")


# ------------------------------------------------------------------ keys


def read_key(prompt: str, *, quiet: float = 0.0) -> str:
    """One key from the terminal, with no Enter; a line when the input is not a terminal. Keys
    pressed before the prompt was shown are dropped, and with ``quiet`` so is every key until none
    has come for that many seconds. An arrow or function key is returned as an empty answer."""
    if not sys.stdin.isatty():
        return input(prompt)
    import termios
    import tty

    fd = sys.stdin.fileno()
    before = termios.tcgetattr(fd)
    sys.stdout.write(prompt)
    sys.stdout.flush()
    try:
        tty.setcbreak(fd, termios.TCSAFLUSH)
        while quiet and select.select([fd], [], [], quiet)[0]:
            os.read(fd, 1024)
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


def _ask(ask: Callable[[str], str], prompt: str) -> str:
    """The answer in lower case; "q" when the input has ended or Ctrl-C was pressed."""
    try:
        return ask(prompt).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return "q"


# ------------------------------------------------------------------ files


def _lines(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def _cand_id(record: dict[str, Any]) -> str | None:
    prov = record.get("provenance")
    return record.get("cand_id") or (prov.get("cand_id") if isinstance(prov, dict) else None)


# ------------------------------------------------------------------ the screen


def _day(d: date | None) -> str:
    return f"{d.day} {d:%B %Y}" if isinstance(d, date) else "no date"


def _short(text: str, room: int) -> str:
    return text if len(text) <= room else text[:room].rsplit(" ", 1)[0] + " …"


def _name(type: str) -> str:
    return "temporal" if type == "in_force_temporal" else str(type).replace("_", " ")


class _Screen:
    """Draws one question. ``blind`` leaves out what the models and the first check said."""

    def __init__(self, console: Console, snap: Snapshot, graph: Graph):
        self.console, self.graph = console, graph
        self.docs: dict[str, Doc] = {d.doc_id: d for d in snap.docs}

    def draw(self, it: Candidate | GoldItem, head: str, *, blind: bool = False,
             quota: str = "", problems: Iterable[str] = ()) -> None:
        if self.console.is_terminal:
            self.console.clear()
        for roomy in (True, False):
            parts = self._parts(it, blind, quota, problems, roomy)
            if not self.console.is_terminal or not roomy:
                break
            used = sum(len(self.console.render_lines(p)) for p in parts)
            if used + 5 <= self.console.height:  # the heading and the line of keys
                break
        self.console.rule(Text(head))
        for p in parts:
            self.console.print(p)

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
        for i, f in enumerate(checks.get("found") or []):
            parts += self._found(f, i, 220 if roomy else 110)
        if not blind:
            parts += self._models(it, checks)
        parts += [self._line("Fails", p, "red") for p in problems]
        parts.append(self._line("Check", CHECKS.get(it.type, ""), "dim"))
        return parts

    @staticmethod
    def _line(label: str, value: Any, style: str = "") -> Table:
        """A label and its text, which wraps under itself."""
        row = Table.grid(padding=0)
        row.add_column(width=10)
        row.add_column()
        row.add_row(Text(label, style="bold blue"),
                    value if isinstance(value, Text) else Text(str(value), style=style))
        return row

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
            (ref + " · ", "dim"), (words, "green" if good else "bold red"))))
        if pid is None:
            return [*out, self._line("", "the quote is not found exactly once in this document",
                                     "red"), Padding(Text(str(c.quote)), (0, 0, 0, 2))]
        p = next(x for x in doc.paragraphs if x.para_id == pid)
        if where(p):
            out.append(self._line("", _short(where(p), 150), "dim"))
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
            body = self._marked(x.text, quote) if x is p else Text(
                _short(x.text, 400 if x is header else 180), style="dim")
            out.append(Padding(body, (0, 0, 0, 2)))
            last = x.ordinal
        return out

    @staticmethod
    def _marked(text: str, quote: str, whole: int = 900, around: int = 280) -> Text:
        """``text`` with the quote marked, cut around it when it is long."""
        body = Text(text)
        spans = find_normalized(quote, text)
        for a, b in spans:
            body.stylize("bold reverse", a, b)
        if len(text) <= whole or not spans:
            return body
        a, b = spans[0][0], spans[-1][1]
        start = 0 if a <= around else text.rfind(" ", 0, a - around) + 1
        end = text.find(" ", b + around)
        end = len(text) if end < 0 else end
        return Text.assemble("… " if start else "", body[start:end],
                             " …" if end < len(text) else "")

    def _found(self, f: dict[str, Any], n: int, room: int) -> list:
        doc = self.docs.get(f.get("doc_id"))
        if doc is None:
            return []
        wanted = set(f.get("para_ids") or [])
        text = " ".join(p.text for p in doc.paragraphs if p.para_id in wanted)
        head = [Text(""), self._line("Found", "the passages a search returns for this question",
                                     "")] if n == 0 else []
        return [*head, Padding(Text.assemble((title_of(doc) + ": ", "cyan"), _short(text, room)),
                               (0, 0, 0, 2))]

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
            line = Text.assemble(who + " · ", (said, "green" if good else "yellow"))
            if v.get("issue"):
                line.append(f" · {_short(str(v['issue']), 240)}")
            out.append(self._line("Model", line))
        if out and it.provenance.get("edited"):
            out.append(self._line("", "the models read the text as it was before your edit", "yellow"))
        return [Text(""), *out]


# ------------------------------------------------------------------ editing


def _edit(c: Candidate) -> Candidate | str:
    """``c`` as changed in the owner's editor, or why nothing was changed."""
    fields = ("question", "answer", "type", "as_of", "entity", "citations", "trap_source")
    before = {k: v for k, v in c.to_dict().items() if k in fields}
    text = json.dumps({k: before[k] for k in fields}, ensure_ascii=False, indent=2) + "\n"
    command = os.environ.get("VISUAL") or os.environ.get("EDITOR") or (
        "nano" if shutil.which("nano") else "vi")
    fd, name = tempfile.mkstemp(prefix="inforce-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        try:
            code = subprocess.run([*shlex.split(command), name], check=False).returncode
        except (OSError, ValueError) as exc:
            return f"the editor did not start ({command}): {exc}"
        if code:
            return f"the editor stopped with code {code}; nothing changed"
        after = json.loads(Path(name).read_text(encoding="utf-8"))
    except ValueError as exc:
        return f"the edited text could not be read ({exc}); nothing changed"
    finally:
        Path(name).unlink(missing_ok=True)
    if after == before:
        return "no change made"
    wrong = _shape(after)
    if wrong:
        return f"{wrong}; nothing changed"
    new = Candidate.from_dict({**c.to_dict(), **{k: after.get(k) for k in fields}})
    return dataclasses.replace(new, id=make_id(new.question),
                               provenance={**(c.provenance or {}), "edited": True})


def _shape(d: Any) -> str | None:
    """What is wrong with the shape of an edited item. What it says is the code check's to judge."""
    if not isinstance(d, dict):
        return "the item must stay one JSON object"
    for k in ("question", "answer", "type"):
        if not isinstance(d.get(k), str):
            return f"{k} must be text"
    try:
        date.fromisoformat(d.get("as_of"))
    except (TypeError, ValueError):
        return "as_of must be a date like 2026-06-01"
    cites = d.get("citations")
    trap = [d["trap_source"]] if d.get("trap_source") is not None else []
    if not isinstance(cites, list) or not all(
            isinstance(x, dict) and isinstance(x.get("doc_id"), str)
            and isinstance(x.get("quote"), str) for x in [*cites, *trap]):
        return "each citation must hold a doc_id and a quote"
    return None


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


class _Session:
    def __init__(self, cands_path, items_path, rejected_path, snap: Snapshot, graph: Graph,
                 show_failed: bool, today: date, ask: Callable[..., str], console: Console,
                 clock: Callable[[], float]):
        self.paths = (cands_path, items_path, rejected_path)
        self.snap, self.graph, self.today, self.clock = snap, graph, today, clock
        self.console, self.screen = console, _Screen(console, snap, graph)
        self.ask = ask
        self.first_ask = partial(ask, quiet=QUIET) if ask is read_key else ask
        self.stats = ReviewStats()
        self.cands = read_candidates(cands_path)
        held = _lines(items_path)
        answered = {_cand_id(r) for r in (*held, *_lines(rejected_path))}
        self.ids = {r.get("id") for r in held}
        self.count = Counter(r.get("type") for r in held)
        new = [c for c in self.cands if c.cand_id not in answered and c.id not in self.ids]
        self.problems = {c.cand_id: code_precheck(c, snap, graph) for c in new}
        tiers = {c.cand_id: _tier(c, self.problems[c.cand_id]) for c in new}
        self.stats.hidden = 0 if show_failed else sum(t == 3 for t in tiers.values())
        self.order = [c.cand_id for c in sorted(new, key=lambda c: tiers[c.cand_id])
                      if show_failed or tiers[c.cand_id] < 3]
        self.closed: dict[str, str] = {}  # cand_id -> what was done with it in this session
        self.history: list[str] = []
        self.seen: set[str] = set()

    # -------------------------------------------------- which one is next

    def _is_full(self, c: Candidate) -> bool:
        return self.count[c.type] >= QUOTAS.get(c.type, math.inf)

    def _open(self) -> list[Candidate]:
        by_id = {c.cand_id: c for c in self.cands}
        return [by_id[i] for i in self.order if i not in self.closed
                and by_id[i].id not in self.ids]

    def next(self) -> Candidate | None:
        return next((c for c in self._open() if not self._is_full(c)), None)

    # -------------------------------------------------- one draft

    def judge(self, c: Candidate) -> bool:
        """Show ``c`` until it is answered; False when the owner quits."""
        self._draw(c)
        if c.cand_id not in self.seen:
            self.seen.add(c.cand_id)
            self.stats.shown += 1
        started, ask = self.clock(), self.first_ask
        while True:
            key, ask = _ask(ask, KEYS)[:1], self.ask
            if key == "q":
                self.stats.quit = True
                return False
            if key == "y" and self._accept(c, started):
                return True
            if key == "n" and self._reject(c, started):
                return True
            if key == "s":
                self._skip(c)
                return True
            if key == "u":
                if self.undo():
                    return True
                self.console.print("Nothing to undo in this session.")
            if key == "e":
                c = self._change(c)

    def _draw(self, c: Candidate) -> None:
        left = sum(not self._is_full(x) for x in self._open())
        quota = " · ".join(f"{self.count[t]}/{n} {_name(t)}" for t, n in QUOTAS.items())
        self.screen.draw(c, f"{_name(c.type)} · {left} left to review", quota=quota,
                         problems=self.problems[c.cand_id])

    def _minutes(self, started: float) -> float:
        return max(round((self.clock() - started) / 60, 2), 0.01)

    def _accept(self, c: Candidate, started: float) -> bool:
        path = self.paths[1]
        items = read_items(path) if Path(path).exists() else []
        item = dataclasses.replace(
            c.to_gold_item(), split=assign_split(c.type, items),
            provenance={**(c.provenance or {}), "cand_id": c.cand_id, "checker": "owner",
                        "checked_on": self.today.isoformat(), "minutes": self._minutes(started)})
        wrong = validate([item], self.snap, self.graph)  # the others were, when they were saved
        if any(it.id == item.id for it in items):
            wrong.append(f"{item.id}: this question is already in the gold set")
        if wrong:
            self.stats.refused += 1
            for e in wrong:
                self.console.print(Text(f"Not saved: {e}", style="red"))
            return False
        write_records(path, [*_lines(path), item.to_dict()])
        self.ids.add(item.id)
        self.count[c.type] += 1
        self.stats.accepted += 1
        self._close(c, "accepted")
        return True

    def _reject(self, c: Candidate, started: float) -> bool:
        minutes = self._minutes(started)
        why = _ask(self.ask, WHY)
        if why == "8":  # a word of the owner's own, typed on a line of its own
            why = _ask(input if self.ask is read_key else self.ask, "in one word > ")
        words = re.findall(r"[\w-]+", REASONS.get(why, why if len(why) > 1 else ""))
        if not words:  # Enter, or a key that is no reason: nothing is rejected
            return False
        path = self.paths[2]
        write_records(path, [*_lines(path), {**c.to_dict(), "reason": words[0], "minutes": minutes,
                                     "rejected_on": self.today.isoformat()}])
        self.stats.rejected += 1
        self._close(c, "rejected")
        return True

    def _skip(self, c: Candidate) -> None:
        self.cands = [x for x in self.cands if x.cand_id != c.cand_id] + [c]
        write_candidates(self.cands, self.paths[0])
        self.stats.skipped += 1
        self._close(c, "skipped")

    def _close(self, c: Candidate, how: str) -> None:
        self.closed[c.cand_id] = how
        self.history.append(c.cand_id)

    def undo(self) -> bool:
        """Take back the last answer of this session, on disk too, so it is asked again."""
        if not self.history:
            return False
        cid = self.history.pop()
        how = self.closed.pop(cid)
        if how in ("accepted", "rejected"):
            path = self.paths[1 if how == "accepted" else 2]
            write_records(path, [r for r in _lines(path) if _cand_id(r) != cid])
        if how == "accepted":
            c = next(c for c in self.cands if c.cand_id == cid)
            self.ids.discard(c.id)
            self.count[c.type] -= 1
        setattr(self.stats, how, getattr(self.stats, how) - 1)
        return True

    def _change(self, c: Candidate) -> Candidate:
        new = _edit(c)
        if isinstance(new, str):
            self._draw(c)
            self.console.print(Text(new, style="yellow"))
            return c
        self.cands = [new if x.cand_id == c.cand_id else x for x in self.cands]
        write_candidates(self.cands, self.paths[0])
        self.problems[c.cand_id] = code_precheck(new, self.snap, self.graph)
        self.stats.edited += 1
        self._draw(new)
        ok = not self.problems[c.cand_id]
        self.console.print(Text("Edited. The code check passes." if ok else
                                "Edited. The code check fails, as shown above.",
                                style="green" if ok else "red"))
        return new

    def finish(self) -> ReviewStats:
        s = self.stats
        waiting = self._open()
        s.full = sum(self._is_full(c) for c in waiting)
        s.left = len(waiting) - s.full + s.skipped
        held = sum(self.count.values())
        self.console.rule()
        self.console.print(Text(
            f"{s.accepted} accepted, {s.rejected} rejected, {s.skipped} skipped. "
            f"{held} of {sum(QUOTAS.values())} gold questions held, {s.left} left to review."))
        if s.full:
            self.console.print(f"{s.full} more not shown: their type has its quota.")
        if s.hidden:
            self.console.print(f"{s.hidden} more failed the code check; --show-failed shows them.")
        return s


def review(cands_path: str | Path, items_path: str | Path, rejected_path: str | Path, *,
           snapshot: str | Path = SNAPSHOT_DIR, show_failed: bool = False,
           today: date | None = None, input: Callable[..., str] = read_key,
           console: Console | None = None,
           clock: Callable[[], float] = time.monotonic) -> ReviewStats:
    """Go through the drafts with the owner (see the module docstring). ``input`` is given a prompt
    and returns the answer; the default takes one key from a terminal."""
    snap = read_snapshot(snapshot)
    s = _Session(cands_path, items_path, rejected_path, snap, Graph(snap), show_failed,
                 today or _today(), input, console or Console(highlight=False), clock)
    while True:
        c = s.next()
        if c is not None:
            if not s.judge(c):
                break
        elif not s.history or _ask(
                input, "That was the last one. u undo · any other key to finish > ")[:1] != "u":
            break
        else:
            s.undo()
    return s.finish()


# ------------------------------------------------------------------ recheck


@dataclass
class RecheckStats:
    shown: int = 0
    agree: int = 0
    disagree: int = 0
    quit: bool = False


def _checked_on(record: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(record["provenance"]["checked_on"])
    except (KeyError, TypeError, ValueError):
        return None


def recheck_sample(records: list[dict[str, Any]], today: date, *, fraction: float = 0.2,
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


def recheck(items_path: str | Path, *, snapshot: str | Path = SNAPSHOT_DIR, fraction: float = 0.2,
            min_age_days: int = 7, seed: int = 4563, today: date | None = None,
            input: Callable[..., str] = read_key,
            console: Console | None = None) -> RecheckStats:
    """Ask the owner about a sample of older items again, showing nothing of the first check, and
    record ``recheck.agrees`` in each item as it is answered."""
    today, console = today or _today(), console or Console(highlight=False)
    stats = RecheckStats()
    sample = recheck_sample(_lines(items_path), today, fraction=fraction,
                            min_age_days=min_age_days, seed=seed)
    if not sample:
        console.print(f"Nothing to recheck: no item is due, {min_age_days} days or more after its "
                      "check.")
        return stats
    snap = read_snapshot(snapshot)
    screen = _Screen(console, snap, Graph(snap))
    first = partial(input, quiet=QUIET) if input is read_key else input
    for n, item_id in enumerate(sample):
        records = _lines(items_path)
        record = next(r for r in records if r["id"] == item_id)
        screen.draw(GoldItem.from_dict(record), f"recheck · {len(sample) - n} left", blind=True)
        stats.shown += 1
        key, ask = "", first
        while key not in ("y", "n", "q"):
            key, ask = _ask(ask, "Is this a good question with a right answer?  "
                                 "y yes · n no · q quit > ")[:1], input
        if key == "q":
            stats.shown -= 1
            stats.quit = True
            break
        record["provenance"]["recheck"] = {"agrees": key == "y", "checked_on": today.isoformat()}
        write_records(items_path, records)
        stats.agree += key == "y"
        stats.disagree += key == "n"
    console.rule()
    console.print(f"{stats.agree + stats.disagree} rechecked: {stats.agree} the same as before, "
                  f"{stats.disagree} not.")
    return stats


__all__ = ["MAX_QUOTE_CHARS", "RecheckStats", "ReviewStats", "read_key", "recheck",
           "recheck_sample", "review"]
