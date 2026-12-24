"""One question of the gold set on the owner's screen, with everything the decision needs.

The question and the answer stay at the top. Under them comes the whole of each rule the answer
rests on, with the quotes marked where they stand; the old rule of a trap; an exception that the
question leaves out; for a question that should have no answer, the passages a search found; what
the two readers said, in plain words; and what there is to judge.

Nothing is shortened. What the window has no room for goes on further pages, and
``Screen.seen_all`` says whether every page that the decision needs has been shown.

Text from a draft or a page is drawn with its control characters written out, so what is judged is
what is there.
"""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

from rich.console import Console
from rich.padding import Padding
from rich.segment import Segment, Segments
from rich.table import Table
from rich.text import Text

from inforce.eval.gold import Citation, GoldItem, _quote_para
from inforce.eval.passages import lead_in, paragraph, rule_around, table_header, title_of, where
from inforce.eval.readers import supported
from inforce.graph.status import Graph
from inforce.models import Doc, Paragraph
from inforce.store import Snapshot
from inforce.textnorm import find_normalized

if TYPE_CHECKING:
    from inforce.eval.candidates import Candidate

SHORT = 5  # lines
CLOSEST = 3  # passages that an unanswerable draft is judged by; the rest are on further pages
AUDIENCES = {"nbfc": "for NBFCs", "payments": "for payment companies", None: "for any company"}
_WHOLE = "with every condition and exception that matters"
CHECKS = {
    "single_fact": f"Does the marked text give this answer, {_WHOLE}?",
    "table_lookup": f"Does the marked row give this answer, {_WHOLE}?",
    "multi_hop": f"Do the marked texts give this answer, {_WHOLE}, and are all of them needed?",
    "in_force_temporal": f"Was this the rule on that date, and does it give this answer, {_WHOLE}?",
    "trap": f"Does the rule in force give this answer, {_WHOLE}, and has the old rule stopped "
            "applying?",
    "unanswerable": "Do the passages found leave this question without an answer?",
}

Line = list[Segment]
Read = Mapping[str, tuple[dict[str, Any], bool]]  # see ``inforce.eval.readers.verdicts``


def visible(text: Any) -> str:
    """``text`` with every character that a terminal obeys, or that draws nothing, written out as
    its escape. A line break stays one."""
    def drawn(c: str) -> str:
        if c == "\n" or c.isprintable():
            return c
        if c == "\t" or unicodedata.category(c) == "Zs":
            return " "
        return c.encode("unicode_escape").decode()

    return "".join(map(drawn, str(text)))


def name_of(type: Any) -> str:
    return "temporal" if type == "in_force_temporal" else str(type).replace("_", " ")


def _day(d: date | None) -> str:
    return f"{d.day} {d:%B %Y}" if isinstance(d, date) else "no date"


def _dates(doc: Doc) -> str:
    issued = f"issued {_day(doc.issued)}" if doc.issued else "issue date not known"
    newer = doc.version_date not in (None, doc.issued)
    return f"{issued}, updated {_day(doc.version_date)}" if newer else issued


# ------------------------------------------------------------------ pages


@dataclass(frozen=True)
class _Block:
    """Lines that belong together. A ``title`` is not left behind at the foot of a page."""

    lines: list[Line]
    title: bool = False


def _pages(blocks: Iterable[_Block], room: float) -> list[list[Line]]:
    """The lines of ``blocks``, ``room`` to a page. A short block is not split."""
    pages: list[list[Line]] = [[]]
    for b in blocks:
        together = len(b.lines) + 2 if b.title else len(b.lines) if len(b.lines) <= SHORT else 2
        if pages[-1] and len(pages[-1]) + together > room:
            pages.append([])
        for line in b.lines:
            if len(pages[-1]) >= room:
                pages.append([])
            if pages[-1] or _text(line):  # no page begins with an empty line
                pages[-1].append(line)
    return pages if pages[-1] or len(pages) == 1 else pages[:-1]


def _text(line: Line) -> str:
    return "".join(s.text for s in line).strip()


def _is_marked(line: Line) -> bool:
    return any(s.style is not None and s.style.reverse for s in line)


# ------------------------------------------------------------------ the readers


def _said(verdict: dict[str, Any], current: bool) -> tuple[str, bool]:
    """What one reader said of the draft, in plain words, and whether it found nothing wrong."""
    if not current:
        return "read an earlier text of this draft, not this one", False
    issue = f": {verdict['issue']}" if verdict.get("issue") else ""
    if supported(verdict):
        if issue:
            return f"accepts it, with a remark{issue}", False
        return ("found no answer in these passages" if "answerable_from_these" in verdict
                else "found nothing wrong"), True
    doubts = {("answerable_from_these", "yes"): "the passages answer the question",
              ("supports", "partial"): "the marked text says only part of the answer",
              ("supports", "no"): "the marked text does not say this",
              ("answer_correct", "no"): "the answer is wrong or leaves something out"}
    doubt = ", and ".join(words for (k, v), words in doubts.items() if verdict.get(k) == v)
    if verdict.get("error") or not doubt:
        return f"gave no verdict that can be used{issue}", False
    return f"doubts it: {doubt}{issue}", False


# ------------------------------------------------------------------ the screen


class Screen:
    """Draws one question at a time, page by page."""

    def __init__(self, console: Console, snap: Snapshot, graph: Graph):
        self.console, self.graph = console, graph
        self.docs: dict[str, Doc] = {d.doc_id: d for d in snap.docs}
        self.open()

    def open(self) -> None:
        """Start on another question, at its first page."""
        self.page = 0
        self._shape: tuple[int, int] | None = None
        self._top: list[str] = []  # the lines that every page begins with
        self._foot = 1  # room kept for the notes, so that a page stays the same without them
        self._must: list[set[str]] = []  # the lines of each page that the decision needs
        self._shown: set[str] = set()  # the lines that have been on the screen

    @property
    def unseen(self) -> int:
        """How many pages that the decision needs have not been shown in a window of this width."""
        return sum(not lines <= self._shown for lines in self._must)

    @property
    def seen_all(self) -> bool:
        return bool(self._must) and not self.unseen

    def turn(self, by: int | None) -> bool:
        """Go ``by`` pages on, or with None to the next one that is still to be seen. Drawing it is
        left to the caller. False when there is no such page."""
        n = self._shape[1] if self._shape else 1
        at = self.page + by if by is not None else next(
            (i for i, lines in enumerate(self._must) if not lines <= self._shown), -1)
        if not 0 <= at < n or at == self.page:
            return False
        self.page = at
        return True

    def draw(self, it: Candidate | GoldItem, head: str, *, so_far: str = "",
             note: Sequence[Text] = (), keys: int = 80, said: int = 0,
             problems: Iterable[str] = (), read: Read | None = None) -> bool:
        """Show the current page. ``so_far`` follows the type, ``note`` stands at the foot, and
        ``keys`` is how long the line may be that the caller asks for a key on. A note of up to
        ``said`` characters can be shown later without a change to the pages. Without ``read``
        nothing is said of the readers. True when a key pressed before cannot be meant for this
        page: the question has just appeared, or the last of what the decision needs."""
        c = self.console
        about = f"{name_of(it.type)}{so_far} · as of {_day(it.as_of)} · " \
                f"{AUDIENCES.get(it.entity, it.entity)}"
        top = self._lines(self._line("Question", it.question, "bold"), self._line("", about, "cyan"),
                          self._line("Answer", it.answer, "bold"))
        foot = self._lines(*note)
        self._foot = max(self._foot, len(foot), math.ceil(said / c.width))
        needed, more = self._body(it, problems, read)
        window = c.height if c.is_terminal else math.inf  # less the heading and an empty line
        room = max(window - 2 - len(top) - self._foot - math.ceil(keys / c.width), 4)
        pages, must = _pages([*needed, *more], room), 1
        if len(pages) > 1:  # a line then says which page this is
            pages = _pages(needed, room - 1)
            must = len(pages)
            pages += _pages(more, room - 1) if more else []
        shape = (c.width, len(pages))
        if self._shape not in (None, shape):
            self.page = 0
        self._shape = shape
        self._must = [{_text(line) for line in page} for page in pages[:must]]
        new = {_text(line) for line in pages[self.page]} - self._shown
        self._shown |= new
        first, self._top = self._top != (now := [_text(line) for line in top]), now

        if c.is_terminal:
            c.clear()
        c.rule(Text(visible(head)))
        self._print([*top, [], *pages[self.page]])
        if len(pages) > 1:
            marks = [str(i) for i, page in enumerate(pages, 1) if any(map(_is_marked, page))]
            text = f"marked text on page{'s' * (len(marks) > 1)} {', '.join(marks)} · "
            c.print(Text(f"page {self.page + 1} of {len(pages)} · {text if marks else ''}"
                         "space next page · b back", style="yellow"))
        self._print(foot)
        return first or (bool(new) and self.seen_all)

    def _print(self, lines: list[Line]) -> None:
        flat = [s for line in lines for s in (*line, Segment.line())]
        self.console.print(Segments(flat), end="")

    def _lines(self, *parts: Any) -> list[Line]:
        return [line for p in parts for line in self.console.render_lines(p, pad=False)]

    def _block(self, *parts: Any, title: bool = False) -> _Block:
        return _Block(self._lines(*parts), title)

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

    def _body(self, it, problems: Iterable[str],
              read: Read | None) -> tuple[list[_Block], list[_Block]]:
        """What the decision needs, and the passages found that are further from the question."""
        needed, more = self._rules(it) + self._old_rule(it) + self._left_out(it), []
        if it.type == "unanswerable":
            found = ((it.provenance or {}).get("prechecks") or {}).get("found")
            closest, more = self._found(found)
            needed += closest
        if read is not None:
            needed += self._changes(it) + self._readers(read)
        needed += [self._block(self._line("Fails", p, "red")) for p in problems]
        needed.append(self._block(Text(""), self._line("Check", CHECKS.get(it.type, ""), "cyan")))
        return needed, more

    # -------------------------------------------------- the rules

    def _rules(self, it) -> list[_Block]:
        """The rules that the answer rests on, each whole and once, with every quote marked."""
        out: list[_Block] = []
        rules: dict[str, tuple[Doc, list[Paragraph], dict[str, list[str]]]] = {}
        for c in it.citations or []:
            doc, p = self._place(c)
            if doc is None or p is None:
                out += self._not_there("Rule", c, doc)
                continue
            above, below = rule_around(doc, p)
            rule = [*above, p, *below]
            _, _, quotes = rules.setdefault(rule[0].para_id, (doc, rule, {}))
            quotes.setdefault(p.para_id, []).append(c.quote)
        last = None
        for doc, rule, quotes in rules.values():
            marked = [p for p in rule if p.para_id in quotes]
            out.append(self._title("Rule", doc, marked, it, True, named=doc is not last))
            out += [self._paragraph(p, quotes.get(p.para_id, ())) for p in rule]
            last = doc
        return out

    def _old_rule(self, it) -> list[_Block]:
        if it.trap_source is None:
            return []
        doc, p = self._place(it.trap_source)
        if doc is None or p is None:
            return self._not_there("Old rule", it.trap_source, doc)
        return [self._title("Old rule", doc, [p], it, False),
                *self._with_lead_in(doc, [p], it.trap_source.quote)]

    def _left_out(self, it) -> list[_Block]:
        """The exceptions that the question was worded to leave out. The answer cites none."""
        ids = (it.provenance or {}).get("beside") or []
        if not ids:
            return []
        out = [self._block(Text(""), self._line(
            "Left out", "The question is worded so that this cannot apply, and the answer does not "
            "mention it:"), title=True)]
        rules: dict[str, tuple[Doc, list[Paragraph]]] = {}
        for pid in ids:
            try:
                doc, p = paragraph(pid, self.docs)
            except KeyError:
                out.append(self._block(self._line("", f"{pid} is not held", "red")))
                continue
            above, _ = rule_around(doc, p)
            rules.setdefault((above or [p])[0].para_id, (doc, []))[1].append(p)
        for doc, ps in rules.values():
            out.append(self._block(self._line("", where(ps[0]) or title_of(doc), "dim"), title=True))
            out += self._with_lead_in(doc, ps)
        return out

    def _place(self, c: Citation) -> tuple[Doc | None, Paragraph | None]:
        doc = self.docs.get(c.doc_id)
        pid = _quote_para(c.quote, doc) if doc is not None else None
        return doc, paragraph(pid, self.docs)[1] if pid else None

    def _not_there(self, label: str, c: Citation, doc: Doc | None) -> list[_Block]:
        if doc is None:
            return [self._block(self._line(label, f"{c.doc_id} is not held", "red"))]
        return [self._block(
            Text(""), self._line(label, title_of(doc)),
            self._line("", "the quote is not found exactly once in this document", "red"),
            Padding(Text(visible(c.quote)), (0, 0, 0, 2)))]

    def _title(self, label: str, doc: Doc, ps: list[Paragraph], it, in_force: bool, *,
               named: bool = True) -> _Block:
        """The document, its dates, whether ``ps`` apply on the question's date, and their place."""
        good, words = True, []
        for p in ps:
            if it.as_of is None:
                good, said = False, "no date to judge it on"
            else:
                st = self.graph.status_on(p.para_id, it.as_of, it.entity)
                good = good and (st.status == "in_force") is in_force
                said = f"in force on {_day(it.as_of)}" if st.status == "in_force" else (
                    f"{name_of(st.status)}" + (f" since {_day(st.since)}" if st.since else ""))
            words += [said] if said not in words else []
        ref = doc.refs[0] if doc.refs else doc.doc_id
        parts = [Text(""), self._line(label, title_of(doc) if named else "in the same document"),
                 self._line("", Text.assemble(
                     (visible(f"{ref} · {_dates(doc)} · "), "dim"),
                     (", ".join(words), "green" if good else "bold red")))]
        if where(ps[0]):
            parts.append(self._line("", where(ps[0]), "dim"))
        return self._block(*parts, title=True)

    def _with_lead_in(self, doc: Doc, ps: list[Paragraph], quote: str = "") -> list[_Block]:
        """``ps`` and the sentences they hang from, with a mark where paragraphs are left out."""
        shown = {x.para_id: x for p in ps for x in [*lead_in(doc, p), table_header(doc, p), p] if x}
        out, last = [], None
        for x in sorted(shown.values(), key=lambda x: x.ordinal):
            if last is not None and x.ordinal > last + 1:
                out.append(self._block(Padding(Text("⋮", style="dim"), (0, 0, 0, 2))))
            out.append(self._paragraph(x, (quote,) if quote and x in ps else ()))
            last = x.ordinal
        return out

    def _paragraph(self, p: Paragraph, quotes: Iterable[str] = ()) -> _Block:
        """The whole paragraph, with ``quotes`` marked in it."""
        body, at = Text(), 0
        for a, b in sorted(span for q in quotes for span in find_normalized(q, p.text)):
            a = max(a, at)
            if a < b:
                body.append(visible(p.text[at:a])).append(visible(p.text[a:b]), "bold reverse")
                at = b
        body.append(visible(p.text[at:]))
        return self._block(Padding(body, (0, 0, 0, 2)))

    # -------------------------------------------------- the passages found, and the readers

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

    def _found(self, found: Any) -> tuple[list[_Block], list[_Block]]:
        """The passages closest to the question, and the others, each whole."""
        if not found:
            return [self._block(self._line("Found", "no passage is recorded for this question",
                                           "red"))], []
        near, far = found[:CLOSEST], found[CLOSEST:]
        which = f", the {len(near)} closest of {len(found)}" if far else ""

        def drawn(title: str, passages: list) -> list[_Block]:
            out = [self._block(Text(""), self._line("Found", title), title=True)]
            for f in passages:
                if not (held := self.held([f])):
                    out.append(self._block(self._line("", f"{f.get('doc_id')} is not held", "red")))
                for doc, ps in held:
                    out.append(self._block(self._line(
                        "", f"{title_of(doc)} · {_dates(doc)}", "cyan"), title=True))
                    out += [self._paragraph(p) for p in ps]
            return out

        return (drawn(f"the passages a search returns for this question{which}", near),
                drawn("the other passages, further from the question", far) if far else [])

    def _changes(self, it) -> list[_Block]:
        """Why the draft is not as the drafting model left it."""
        whys = [ch.get("why") for ch in (it.provenance or {}).get("changes") or []]
        return [self._block(*([Text("")] if n == 0 else []),
                            self._line("" if n else "Changed", why, "dim"))
                for n, why in enumerate(whys)]

    def _readers(self, read: Read) -> list[_Block]:
        if not read:
            return [self._block(Text(""), self._line("Readers", "no model has read this draft"))]
        agree: dict[str, list[str]] = {}
        lines = []
        for v, current in read.values():
            who = f"{v.get('model')}" + (
                " (the model that drafted it)" if v.get("same_as_generator") else "")
            said, plain = _said(v, current)
            if plain:
                agree.setdefault(said, []).append(who)
            else:
                lines.append((f"{who} {said}", "yellow"))
        lines += [(f"{' and '.join(who)} {said}", "green") for said, who in agree.items()]
        return [self._block(*([Text("")] if n == 0 else []),
                            self._line("" if n else "Readers", text, style))
                for n, (text, style) in enumerate(lines)]


__all__ = ["CLOSEST", "Screen", "name_of", "visible"]
