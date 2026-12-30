"""The owner's review of drafted gold questions, one key each, and the later recheck.

``review`` shows one draft at a time with everything a decision needs (``inforce.eval.screen``) and
how many questions the set still lacks. Drafts that pass the code check and that both readers
support come first, then those that one of them doubts; drafts on the same rule come one after
another. A draft that fails the code check is hidden
unless ``show_failed``. The code check is run again here, so a draft that no longer fits the
snapshot is not shown as good.

Each answer is on disk before the next draft is shown, so quitting or a crash loses nothing and
the next session goes on from there. An accepted draft is appended to the gold items only if it
passes the validator; a rejected one goes to the rejected file with a one-word reason. ``u`` takes
back an answer of the same session, and ``reopen`` one of any session, by the ID shown when it was
saved.

``recheck`` shows a sample of the items checked at least a week ago, without the readers' verdicts
or anything about the first check, and records whether the owner still agrees.

What keeps the answers the owner's own, and all of them:

- they are read from a person at a terminal, on which the question is shown, and nowhere else;
- one session has the question set at a time, and every save starts from the files as they are at
  that moment and changes one record (``inforce.eval.files``);
- a session leaves a second copy of the answers in another place, also when its window is closed;
- a yes counts only once every page of the question has been shown, the last of them for a moment,
  and every save is confirmed on the screen;
- text from a draft or a page is shown whole, with its control characters written out.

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
import signal
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from rich.console import Console
from rich.table import Table
from rich.text import Text

from inforce.eval.candidates import (
    Candidate,
    _today,
    code_precheck,
    draft_of,
    read_candidates,
)
from inforce.eval.files import Record, read_records, second_copy, session, update
from inforce.eval.gold import (
    MAX_QUOTE_CHARS,
    QUOTAS,
    GoldItem,
    make_id,
    question_key,
    validate,
)
from inforce.eval.public import DAMAGED, intact, pinned, sealed, unsound
from inforce.eval.readers import supported, verdicts
from inforce.eval.screen import Read, Screen, name_of, visible
from inforce.graph.status import Graph
from inforce.store import Snapshot, read_snapshot

SNAPSHOT_DIR = "data/snapshot/rbi"
SETTLE = 1.0  # seconds the last page of a question is on the screen before a key can answer it
QUIET = 0.3  # and a key held down until then must have been let go for this long
WAKE = 0.2  # the longest wait for a key in one piece
GOAL = sum(QUOTAS.values())
REASONS = {"1": "unclear", "2": "wrong", "3": "quote", "4": "status", "5": "type",
           "6": "trivial", "7": "duplicate"}
FIELDS = ("question", "answer", "type", "as_of", "entity", "citations", "trap_source")
NEXT = "space next page"  # takes the place of the first key until every page was shown
UNREAD = "Not saved: {} more page{} to read first. The space key shows the next one."
KEYS = "y accept · n reject · e edit · s skip · u undo · q quit > "
ABOUT = ("Each draft is a question and its answer, with the whole of the rule behind it and what two "
         "models that read it said. You decide which of them are right and worth asking.")
REVIEW_KEYS = (("y", "accept; it counts once you have seen every page of the draft"),
               ("n", "reject, with a reason"), ("e", "edit the draft in your editor"),
               ("s", "skip; it comes last the next time"), ("u", "undo the last answer"),
               ("space", "next page; b goes back"))
WHY = ("1 unclear", "2 wrong or incomplete", "3 quote does not support it", "4 not in force",
       "5 wrong type", "6 trivial", "7 duplicate", "8 another word", "Enter back > ")
AGAIN = "y yes · n no · u undo · q quit > "
ABOUT_AGAIN = ("These questions were drawn by lot from those checked a while ago. What was said of them "
               "then is not shown. Is each a good question with a right answer?")
AGAIN_KEYS = (("y", "yes; it counts once you have seen every page of the question"), ("n", "no"),
              ("u", "undo the last answer"), ("space", "next page; b goes back"))
SEARCH = "uv run inforce gold precheck --export-tasks data/cache/unread.md"
NO_PASSAGE = ("there is no passage to judge this by. Press q, run `" + SEARCH + "`, which "
              "searches the documents, and start the review again. Nothing is lost by this: every "
              "answer and edit is saved.")
NO_UNDO = "Nothing to undo in this session. `inforce gold reopen <ID>` takes back an earlier answer."
LAST = "That was the last one. u undo · any other key to finish > "
START = "q quit · any other key to start > "
SAVED = "Every answer is saved at once. q stops, and the same command goes on from there."
WINDOW = (120, 40)  # in a window of this size most drafts fit on one page
SMALL = ("This window is {} by {}. Please make it at least {} by {} before you start: most drafts "
         "then fit on one page. In a small window a long rule takes many pages, and y counts only "
         "after the last of them.")


# ------------------------------------------------------------------ keys


class NoTerminal(RuntimeError):
    """There is no terminal, so nobody can be reading the question and answering it."""


def _need_terminal() -> None:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise NoTerminal("the answers are the owner's own, so this runs only in a terminal: "
                         "nothing piped in, and nothing redirected")


_modes: list[tuple[list[Any], list[Any]]] = []  # in a session: the terminal as it was, and with no echo


def _set_terminal(mode: list[Any], when: int) -> None:
    import termios

    with suppress(termios.error):  # the window was closed: there is nothing to set
        termios.tcsetattr(sys.stdin.fileno(), when, mode)


@contextmanager
def _silent() -> Iterator[None]:
    """For a whole session the terminal shows no key by itself, and ``read_key`` writes the one that it
    takes: a key pressed between two questions would stand on the screen and push a line over its end.
    After the session the terminal is as it was, also after an error, Ctrl-C or a kill, and such keys are
    dropped."""
    import termios

    before = termios.tcgetattr(sys.stdin.fileno())
    silent = [*before[:3], before[3] & ~(termios.ECHO | termios.ECHONL), *before[4:]]

    def killed(number: int, _frame: Any) -> None:
        _set_terminal(before, termios.TCSANOW)
        signal.signal(number, signal.SIG_DFL)
        os.kill(os.getpid(), number)

    usual = signal.signal(signal.SIGTERM, killed)
    _modes.append((before, silent))
    try:
        _set_terminal(silent, termios.TCSADRAIN)
        yield
    finally:
        _modes.pop()
        _set_terminal(before, termios.TCSAFLUSH)
        signal.signal(signal.SIGTERM, usual)


@contextmanager
def _as_it_was() -> Iterator[None]:
    """In a session, the terminal as it was before: for a line that the owner types, and their editor."""
    if not _modes:
        yield
        return
    import termios

    before, silent = _modes[-1]
    _set_terminal(before, termios.TCSADRAIN)
    try:
        yield
    finally:
        _set_terminal(silent, termios.TCSADRAIN)


def read_key(prompt: str, *, settle: float = 0.0) -> str:
    """One key from the terminal, with no Enter. Keys pressed before the prompt was shown are
    dropped. With ``settle`` so are those of the first ``settle`` seconds, and a key held down
    past them until it is let go: they were meant for what was there before. An arrow down or right
    and Page Down count as a space, the ones up or left and Page Up as ``b``; any other function key
    is an empty answer. ``NoTerminal`` when the input or the output is not one."""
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
        while not select.select([fd], [], [], WAKE)[0]:
            pass  # Python sees a Ctrl-C now that came just before the wait, not only with the next key
        key, rest = os.read(fd, 1), b""
        while key and (key == b"\x1b" or key[0] >= 0x80) and select.select([fd], [], [], 0.02)[0]:
            rest += os.read(fd, 32)  # the rest of an arrow key or an accented letter
        if key == b"\x1b":
            key = {b"B": b" ", b"C": b" ", b"6~": b" ", b"A": b"b", b"D": b"b", b"5~": b"b"}.get(
                rest[1:], key)
    finally:
        with suppress(termios.error):  # the window was closed: there is nothing to put back
            termios.tcsetattr(fd, termios.TCSADRAIN, before)
    if key in (b"", b"\x04"):  # the terminal is gone, or Ctrl-D
        raise EOFError
    answer = key.decode("ascii", errors="ignore")
    answer = answer if answer.isprintable() else ""
    sys.stdout.write(answer + "\n")
    return answer


def _ask(ask: Callable[..., str], prompt: str) -> str:
    """The answer in lower case, and ">" for a space; "q" when the input has ended, the window is
    gone or Ctrl-C was pressed."""
    try:
        answer = ask(prompt)
        return ">" if answer == " " else answer.strip().lower()
    except (EOFError, KeyboardInterrupt, OSError):
        with suppress(OSError):  # the window may be gone
            print(flush=True)  # what follows doesn't stand behind the prompt
        return "q"


def _in_lines(name: str, parts: Iterable[str], width: int) -> str:
    """A prompt with a dot between its parts, in lines that end only between two of them. The last
    place of a line stays free, as some terminals go on with the next line once it is taken."""
    lines, first = [name + " "], True
    for part in parts:
        more = (" " if first else " · ") + part
        if len(lines[-1]) + len(more) < width or first:
            lines[-1] += more
        else:
            lines.append(" " * (len(name) + 2) + part)
        first = False
    return "\n".join(lines)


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
        with _as_it_was():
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


def _unfinished(cands_path: str | Path, cid: Any) -> Path:
    """Where the text of an edit that could not be used waits for the next edit of that draft."""
    name = hashlib.sha256(str(cid).encode()).hexdigest()[:12]
    return Path(cands_path).parent / f"edit-{name}.json"


def _drop_unfinished(cands_path: str | Path, cid: Any) -> None:
    with suppress(OSError):
        _unfinished(cands_path, cid).unlink(missing_ok=True)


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


@contextmanager
def _hold(name: str, items_path: str | Path, copy_to: str | Path | None, console: Console,
          ask: Callable[..., str]) -> Iterator[None]:
    """Hold the question set for the command ``name``, and the terminal if ``ask`` reads one (see
    ``_silent``). However that ends, the folder of the answers is then copied to ``copy_to`` and the
    place shown. Closing the window ends it as q does and not in the middle: a save in hand is
    finished, and the next question finds nobody there."""
    with session(items_path, name), _silent() if ask is read_key else nullcontext():
        before = signal.signal(signal.SIGHUP, lambda *_: None)
        try:
            yield
        finally:
            if copy_to is not None:
                _copy(Path(items_path).parent, copy_to, console)
            signal.signal(signal.SIGHUP, before)


def _copy(folder: Path, to: str | Path, console: Console) -> None:
    now, style = datetime.now(ZoneInfo("Asia/Kolkata")), ""
    try:
        place = second_copy(folder, to, f"{now:%Y-%m-%d-%H%M%S}")
        text = f"A second copy of {folder} is in:\n{place}" if place else ""
    except OSError as exc:
        text, style = (f"There is no second copy of this session: {exc}. The answers themselves are "
                       f"saved in {folder}."), "red"
    with suppress(OSError):  # the window may be gone
        for line in filter(None, text.split("\n")):
            console.print(Text(visible(line), style=style), soft_wrap=True)


class _Refused(Exception):
    """An answer that must not be saved, and why."""


class _Sitting:
    """What a review and a recheck share: the screen and its pages, the keys, the notes shown above
    them, and a save that says so when it fails."""

    def __init__(self, ask: Callable[..., str], console: Console, snap: Snapshot, graph: Graph):
        self.console, self.screen, self.ask = console, Screen(console, snap, graph), ask
        self.first_ask = _once_read(ask)
        self.notes: list[Text] = []

    def tell(self, text: str, style: str = "green") -> None:
        """Keep a line to be shown just above the keys the next time they are asked for."""
        self.notes.append(Text(visible(text), style=style))

    def told(self) -> list[Text]:
        """The lines kept, which are then no longer kept."""
        notes, self.notes = self.notes, []
        return notes

    def start(self, head: str, about: str, keys: Iterable[tuple[str, str]]) -> bool:
        """The page before the first question: what it is ``about``, and what each key does. False
        when the owner stops there."""
        c = self.console
        table = Table.grid(padding=(0, 2))
        for key, what in keys:
            table.add_row(Text(f"  {key}", style="bold"), Text(what))
        if c.is_terminal:
            c.clear()
        c.rule(Text(head))
        small = c.is_terminal and (c.width < WINDOW[0] or c.height < WINDOW[1])
        for part in ("", Text(about), "", table, "", Text(SAVED), *self.told(), "", *([Text(
                SMALL.format(c.width, c.height, *WINDOW), style="yellow"), ""] if small else [])):
            c.print(part)
        return _ask(self.ask, START)[:1] != "q"

    def key(self, draw: Callable[[], bool], keys: str) -> str:
        """The answer to the question that ``draw`` shows (see ``Screen.draw``). Its pages are
        turned here, by the space key and ``b``. A yes is given back only once the owner has seen
        them all; before that it does nothing but say how many are left."""
        while True:
            ask = self.first_ask if draw() else self.ask
            unseen = self.screen.unseen
            key = _ask(ask, NEXT + keys[keys.index(" · "):] if unseen else keys)[:1]
            if key == ">":
                if not (self.screen.turn(1) or self.screen.turn(None)):
                    self.tell("There is no further page.", "yellow")
            elif key == "b":
                self.screen.turn(-1)
            elif key == "y" and unseen:
                self.tell(UNREAD.format(unseen, "s" * (unseen != 1)), "yellow")
            else:
                return key

    def last(self) -> bool:
        """After the last question: whether the owner goes back to the one before."""
        for note in self.told():
            self.console.print(note)
        return _ask(self.first_ask, LAST)[:1] == "u"

    def save(self, path: str | Path, change: Callable[[list[Record]], list[Record] | None]) -> bool:
        """Change one file on the disk. False, with the reason told, when it is not changed."""
        try:
            update(path, change)
        except _Refused as exc:
            for why in exc.args:
                self.tell(f"Not saved: {why}", "red")
        except (OSError, ValueError) as exc:
            self.tell(f"Not saved: {exc}. The file is as it was; try again, or q to stop.", "red")
        else:
            return True
        return False


def _once_read(ask: Callable[..., str]) -> Callable[..., str]:
    """``ask`` for a question that has just appeared (see ``read_key``)."""
    return partial(ask, settle=SETTLE) if ask is read_key else ask


# ------------------------------------------------------------------ review


@dataclass
class ReviewStats:
    """What a session did. ``shown`` counts drafts; ``refused`` is accepts the validator stopped.
    Of the drafts that were not shown, ``hidden`` failed the code check, ``waiting`` have no passage
    yet that a search found, ``full`` are of a type that has its quota, and ``same`` ask what
    another draft with an answer asks."""

    shown: int = 0
    accepted: int = 0
    rejected: int = 0
    skipped: int = 0
    edited: int = 0
    refused: int = 0
    hidden: int = 0
    waiting: int = 0
    full: int = 0
    same: int = 0
    left: int = 0
    quit: bool = False


def _tier(problems: list[str], read: Read) -> int:
    """Where a draft comes in the order: 0 when both readers support it as it is now, 1 when both
    find the answer in the text and one doubts that it is right, 2 for every other, 3 when the
    code check fails."""
    if problems:
        return 3
    now = [v for v, current in read.values() if current]
    if len(now) < 2:
        return 2
    if all(map(supported, now)):
        return 0
    return 1 if all(v.get("supports") == "yes" for v in now) else 2


def _together(drafts: list[Candidate], rules: Callable[[Candidate], set[str]]) -> list[Candidate]:
    """``drafts`` in their order, but those that share a rule one after another, from where the
    first of them stands. A skipped one is not brought forward: it keeps its place at the end."""
    groups: list[tuple[set[str], list[int]]] = []
    for i, c in enumerate(drafts):
        own = set() if (c.provenance or {}).get("skipped") else rules(c)
        tied = [g for g in groups if g[0] & own]
        groups = [g for g in groups if not g[0] & own]
        groups.append((own.union(*(g[0] for g in tied)), sorted([i, *(x for g in tied for x in g[1])])))
    return [drafts[i] for _, group in sorted(groups, key=lambda g: g[1][0]) for i in group]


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
        self.recount()
        self.lost = unsound(map(GoldItem.from_dict, read_records(items_path)), snap, graph)
        for i, why in self.lost.items():
            self.tell(f"{i} does not count: {why[0]}. `inforce gold reopen {i}` asks it again.", "red")
        self.cands = {c.cand_id: c for c in read_candidates(cands_path)}
        new = [c for c in self.cands.values() if not self.is_answered(c)]
        self.problems = {c.cand_id: self.check(c) for c in new}
        self.read = {c.cand_id: verdicts(c, snap, graph) for c in new}
        tiers = {i: _tier(self.problems[i], self.read[i]) for i in self.read}
        shown = [c for c in new if show_failed or tiers[c.cand_id] < 3 or _reopened(c)]
        self.hidden = [c for c in new if c not in shown]
        # those taken back come first, the latest of them at the top: ``reopen`` puts it there
        ordered = sorted(shown, key=lambda c: -1 if _reopened(c) else tiers[c.cand_id])
        self.order = [c.cand_id for c in _together(ordered, self.screen.rule_ids)]
        self.skipped: set[str] = set()
        self.history: list[tuple[Candidate, str]] = []  # this session's answers, latest last
        self.seen: set[str] = set()

    def recount(self) -> None:
        """What is answered and how full each type is, by the two files as they are now."""
        held = read_records(self.items_path)
        answers = [*held, *read_records(self.rejected_path)]
        self.count = Counter(r.get("type") for r in held)
        self.answered = {draft_of(r) for r in answers}
        self.asked = {question_key(str(r.get("question"))) for r in answers}

    def held(self) -> int:
        """How many accepted answers count towards the goal."""
        return sum(self.count.values()) - len(self.lost)

    def check(self, c: Candidate) -> list[str]:
        wrong = code_precheck(c, self.snap, self.graph)
        found = ((c.provenance or {}).get("prechecks") or {}).get("found")
        if c.type == "unanswerable" and not self.screen.held(found):
            wrong.append(NO_PASSAGE)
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

    # -------------------------------------------------- the session

    def run(self) -> None:
        if self.next() is not None and not self.start(self.so_far(), ABOUT, REVIEW_KEYS):
            self.stats.quit = True
            return
        while True:
            c = self.next()
            if c is not None:
                if not self.judge(c):
                    return
            elif not self.history or not self.last():
                return
            else:
                self.undo()

    def so_far(self) -> str:
        held, left = self.held(), sum(not self.is_full(x) for x in self.open())
        return f"{held} of {GOAL} accepted, {max(GOAL - held, 0)} to go · " \
               f"{left} draft{'s' * (left != 1)} left"

    # -------------------------------------------------- one draft

    def judge(self, c: Candidate) -> bool:
        """Show ``c`` until it is answered; False when the owner quits."""
        self.screen.open()
        if c.cand_id not in self.seen:
            self.seen.add(c.cand_id)
            self.stats.shown += 1
        started = self.clock()
        while True:
            key = self.key(partial(self.draw, c), KEYS)
            if key == "q":
                self.stats.quit = True
                return False
            if (key == "y" and self.accept(c, started)) or (key == "n" and self.reject(c, started)) \
                    or (key == "s" and self.skip(c)) or (key == "u" and self.undo()):
                return True
            if key == "e":
                c = self.change(c)

    def draw(self, c: Candidate) -> bool:
        so_far = f" · {self.count[c.type]} of {QUOTAS[c.type]} so far" if c.type in QUOTAS else ""
        return self.screen.draw(
            c, self.so_far(), so_far=so_far, note=self.told(), keys=len(KEYS), said=len(UNREAD),
            problems=self.problems[c.cand_id], read=self.read[c.cand_id])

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
                c.to_gold_item(), provenance={
                    **{k: v for k, v in (c.provenance or {}).items() if k != "skipped"},
                    "cand_id": c.cand_id, "checker": "owner",
                    "checked_on": self.today.isoformat(), "minutes": minutes})
            wrong = self.earlier(c, held, read_records(self.rejected_path))
            n, quota = sum(it.type == c.type for it in items), QUOTAS.get(c.type, math.inf)
            if n >= quota:
                wrong.append(f"the set has {n} of {quota} {name_of(c.type)} questions, its quota")
            wrong = wrong or [e for e in validate([item], self.snap, self.graph)
                              if e not in self.problems[c.cand_id]] + self.problems[c.cand_id]
            if wrong:
                raise _Refused(*wrong)
            return [*held, pinned(item, self.screen.docs).to_dict()]

        if not self.save(self.items_path, add):
            self.stats.refused += 1
            return False
        self.done(c, "accepted", "accepted")
        return True

    def reject(self, c: Candidate, started: float) -> bool:
        minutes = self.minutes(started)
        why = _ask(self.ask, _in_lines("why?", WHY, self.console.width))
        if why == "8":  # a word of the owner's own, typed on a line of its own
            with _as_it_was():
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
            mine = [{**r, "provenance": {  # skipped and no longer reopened, or it would come first
                **{k: v for k, v in (r.get("provenance") or {}).items() if k != "reopened"},
                "skipped": True}} for r in mine]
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
                  f"Skipped: {c.id} comes last next time.")

    def undo(self) -> bool:
        """Take back the last answer of this session, on disk too, so it is asked again."""
        if not self.history:
            self.tell(NO_UNDO, "yellow")
            return False
        c, how = self.history[-1]
        path = {"accepted": self.items_path, "rejected": self.rejected_path}.get(how)
        if path is not None and not self.save(
                path, lambda held: [r for r in held if draft_of(r) != c.cand_id]):
            return False
        self.history.pop()
        self.skipped.discard(c.cand_id)
        self.recount()
        setattr(self.stats, how, getattr(self.stats, how) - 1)
        self.tell(f"Taken back: {c.id} is open again.")
        return True

    def change(self, c: Candidate) -> Candidate:
        kept = _unfinished(self.cands_path, c.cand_id)
        try:
            after = _edit(c, kept)
        except OSError as exc:
            after = f"the edit could not be started or read ({exc}); nothing changed"
        if isinstance(after, str):
            self.tell(after, "yellow")
            return c
        new: Record = {}

        def mine(held: list[Record]) -> list[Record]:
            at = next((i for i, r in enumerate(held) if r.get("cand_id") == c.cand_id), len(held))
            now = held[at] if at < len(held) else c.to_dict()
            prov = {**(now.get("provenance") or {}), "edited": True}
            # the passages were found for the question as it was, on its date, for its audience
            if any(after[k] != now.get(k) for k in ("question", "as_of", "entity")):
                checks = prov.get("prechecks") or {}
                prov["prechecks"] = {k: v for k, v in checks.items() if k != "found"}
            new.update({**now, **after, "id": make_id(after["question"]), "provenance": prov})
            return [*held[:at], new, *held[at + 1 :]]

        if not self.save(self.cands_path, mine):
            return c
        kept.unlink(missing_ok=True)
        c = self.cands[c.cand_id] = Candidate.from_dict(new)
        self.problems[c.cand_id] = self.check(c)
        self.read[c.cand_id] = verdicts(c, self.snap, self.graph)
        self.screen.open()  # another text, or other marks in it: no page of it was seen yet
        self.stats.edited += 1
        if self.problems[c.cand_id]:
            self.tell("Edited. The code check fails, as shown above.", "red")
        else:
            self.tell("Edited. The code check passes.")
        return c

    def finish(self) -> ReviewStats:
        s = self.stats
        self.recount()
        self.skipped.clear()  # the next session asks these again, if their type still has room
        waiting = self.open()
        s.full = sum(self.is_full(c) for c in waiting)
        s.left = len(waiting) - s.full
        s.same = sum(self.is_answered(c) and c.cand_id not in self.answered
                     for c in self.cands.values())
        hidden = [c for c in self.hidden if not self.is_answered(c)]
        s.waiting = sum(self.problems[c.cand_id] == [NO_PASSAGE] for c in hidden)
        s.hidden = len(hidden) - s.waiting
        for i in self.answered:  # by now no answer can be undone, only reopened
            _drop_unfinished(self.cands_path, i)
        held = self.held()
        lack = [f"{n - self.count[t]} {name_of(t)}" for t, n in QUOTAS.items() if n > self.count[t]]
        drafts = f"{s.left or 'no'} draft{'s' * (s.left > 1)} left"
        lines = [
            *(str(note) for note in self.told()),
            f"This time: {s.accepted} accepted, {s.rejected} rejected, {s.skipped} skipped.",
            f"In all: {held} of {GOAL} accepted, {max(GOAL - held, 0)} to go, {drafts}.",
            "The same command goes on from here." if s.left else "",
            f"The set still needs {', '.join(lack)}." if lack and not s.left else "",
            f"{s.full} more not shown: their type has its quota." if s.full else "",
            f"{s.same} more not shown: another draft of the same question has its answer."
            if s.same else "",
            f"{s.waiting} more wait{'s' * (s.waiting == 1)} for a search of the documents "
            f"(`{SEARCH}`)." if s.waiting else "",
            f"{s.hidden} more failed the code check; --show-failed shows them." if s.hidden else "",
            "`inforce gold reopen <ID>` takes back an answer later."
            if s.accepted or s.rejected else ""]
        self.console.rule()
        for part in answers(self.items_path, self.rejected_path):
            self.console.print(part)
        for line in filter(None, lines):
            self.console.print(Text(visible(line)))
        return s


def answers(items_path: str | Path, rejected_path: str | Path) -> list[Text | Table]:
    """What the owner has accepted and what turned down, in the order of the answers, ready to be
    printed: each with its ID, its question and the reason."""
    out: list[Text | Table] = []
    for how, records in (("Accepted", read_records(items_path)),
                         ("Turned down", read_records(rejected_path))):
        table = Table.grid(padding=(0, 2, 0, 0))
        table.add_column(no_wrap=True)
        table.add_column(overflow="fold")
        for r in records:
            why = f" ({r['reason']})" if r.get("reason") else ""
            table.add_row(Text(f"  {visible(r.get('id'))}"), Text(visible(f"{r.get('question')}{why}")))
        out += [Text(f"{how}, {len(records)}:"), table] if records else []
    return out


def review(cands_path: str | Path, items_path: str | Path, rejected_path: str | Path, *,
           snapshot: str | Path = SNAPSHOT_DIR, show_failed: bool = False,
           today: date | None = None, input: Callable[..., str] = read_key,
           console: Console | None = None, clock: Callable[[], float] = time.monotonic,
           copy_to: str | Path | None = None) -> ReviewStats:
    """Go through the drafts with the owner (see the module docstring). ``input`` is given a prompt
    and returns the answer; the default takes one key from a terminal. The second copy is made only
    with ``copy_to``. ``Busy`` when another session is open, ``NoTerminal`` when nobody could be
    answering."""
    if input is read_key:
        _need_terminal()
    console = console or Console(highlight=False)
    with _hold("gold review", items_path, copy_to, console, input):
        snap = read_snapshot(snapshot)
        s = _Review(cands_path, items_path, rejected_path, snap, Graph(snap), show_failed,
                    today or _today(), input, console, clock)
        try:
            s.run()
        except KeyboardInterrupt:  # Ctrl-C outside a prompt; what was saved is saved
            s.stats.quit = True
        return s.finish()


# ------------------------------------------------------------------ taking back an earlier answer


class NoAnswer(LookupError):
    """No question with this ID has an answer."""


def _bare(citation: Any) -> Any:
    """A citation as a draft has it, without the place it was given when it was accepted."""
    if not isinstance(citation, dict):
        return citation
    return {k: citation.get(k) for k in ("doc_id", "quote")}


def reopen(ref: str, cands_path: str | Path, items_path: str | Path, rejected_path: str | Path, *,
           today: date | None = None, input: Callable[..., str] = read_key,
           console: Console | None = None, copy_to: str | Path | None = None) -> bool:
    """Take back the latest answer to the question with the ID ``ref``, once the owner has seen it
    and said yes; True if so. The recheck goes first, if there was one, and is asked again. An
    accept or a reject goes with its record, and the draft is the first of the next review."""
    if input is read_key:
        _need_terminal()
    console, today = console or Console(highlight=False), today or _today()

    def say(text: str, style: str = "") -> None:
        console.print(Text(visible(text), style=style))

    with _hold("gold reopen", items_path, copy_to, console, input):
        path, record = next(((p, r) for p in (items_path, rejected_path) for r in read_records(p)
                             if ref in (r.get("id"), draft_of(r))), (None, None))
        if record is None:
            raise NoAnswer(f"no question with the ID {ref} has an answer")
        prov = record.get("provenance") or {}
        # a damaged answer is taken back whole, with its recheck
        again = prov.get("recheck") if path is items_path and intact(GoldItem.from_dict(record)) else None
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
        cid = draft_of(record) or f"c-{record.get('id')}"
        owners = {"cand_id", "checker", "checked_on", "minutes", "seal"}
        draft = {**{k: record.get(k) for k in ("id", *FIELDS)}, "cand_id": cid,
                 "citations": [_bare(c) for c in record.get("citations") or []],
                 "trap_source": _bare(record.get("trap_source")),
                 "provenance": {k: v for k, v in prov.items() if k not in owners}}

        def first(held: list[Record]) -> list[Record]:
            mine = next((r for r in held if r.get("cand_id") == cid), draft)
            mine = {**mine, "provenance": {**(mine.get("provenance") or {}),
                                           "reopened": today.isoformat()}}
            return [mine, *(r for r in held if r.get("cand_id") != cid)]

        update(cands_path, first)  # the draft is back before its answer goes
        update(path, lambda held: [r for r in held if r != record])
        _drop_unfinished(cands_path, cid)
        kind, quota = record.get("type"), QUOTAS.get(record.get("type"), math.inf)
        n = sum(r.get("type") == kind for r in read_records(items_path))
        if n >= quota:
            say(f"Taken back. But the set has {n} of {quota} {name_of(kind)} questions, its quota, so "
                "this one is not asked until one of them is taken back.", "yellow")
        else:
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
    """The change that gives one item its ``recheck``, with a new seal, and leaves every other
    record alone. An item that is damaged gets neither: the new seal would hide it."""
    def change(held: list[Record]) -> list[Record]:
        at = next((i for i, r in enumerate(held) if r.get("id") == item_id), None)
        if at is None:
            raise _Refused("this item is no longer in the gold set")
        item = GoldItem.from_dict(held[at])
        if not intact(item):
            raise _Refused(f"{DAMAGED}. `inforce gold reopen {item_id}` asks it again")
        held[at] = sealed(dataclasses.replace(
            item, provenance={**(item.provenance or {}), "recheck": value})).to_dict()
        return held

    return change


def recheck(items_path: str | Path, *, snapshot: str | Path = SNAPSHOT_DIR, fraction: float = 0.2,
            min_age_days: int = 7, seed: int = 4563, today: date | None = None,
            input: Callable[..., str] = read_key, console: Console | None = None,
            copy_to: str | Path | None = None) -> RecheckStats:
    """Ask the owner about a sample of older items again, showing nothing of the first check, and
    record ``recheck.agrees`` in each item as it is answered. ``u`` takes the last one back.
    ``Busy`` and ``NoTerminal`` as for ``review``."""
    if input is read_key:
        _need_terminal()
    today, console = today or _today(), console or Console(highlight=False)
    with _hold("gold recheck", items_path, copy_to, console, input):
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
        if not self.start(f"recheck · {len(self.sample)} left", ABOUT_AGAIN, AGAIN_KEYS):
            self.quit = True
            return
        while True:
            waiting = [i for i in self.sample if i not in self.answers]
            if waiting:
                if not self.judge(waiting[0], len(waiting)):
                    return
            elif self.last():
                self.undo()
            else:
                return

    def judge(self, item_id: str, left: int) -> bool:
        """Show one item until it is answered; False when the owner quits."""
        record = next((r for r in read_records(self.items_path) if r.get("id") == item_id), None)
        if record is None:  # taken out of the set since the sample was drawn
            self.sample.remove(item_id)
            return True
        self.screen.open()
        while True:
            key = self.key(partial(self.draw, record, left), AGAIN)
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

    def draw(self, record: Record, left: int) -> bool:
        return self.screen.draw(
            GoldItem.from_dict(record), f"recheck · {left} left", keys=len(AGAIN),
            said=len(UNREAD) + self.console.width,  # above the line that is always there
            note=[*self.told(), Text("Is this a good question with a right answer?")])

    def undo(self) -> bool:
        if not self.answers:
            self.tell(NO_UNDO, "yellow")
            return False
        item_id = next(reversed(self.answers))
        if not self.save(self.items_path, _with_recheck(item_id, None)):
            return False
        del self.answers[item_id]
        self.tell(f"Taken back: {item_id} is asked again.")
        return True


__all__ = ["MAX_QUOTE_CHARS", "NoAnswer", "NoTerminal", "RecheckStats", "ReviewStats", "answers",
           "read_key", "recheck", "recheck_sample", "reopen", "review", "visible"]
