"""What the web app's files may say in RBI's words: nothing, but for a few short quotes.

**Quotes** (``check_quotes``). ``config/quotes.json`` is a list of

    {"id": "...", "doc_id": "...", "para_id": "...", "para_sha256": "...", "text": "..."}

and each must be whole sentences of that paragraph, character for character. A cut is marked
``[…]``: "An NBFC shall […] disclose the rate." The hash is of the paragraph's whole text (UTF-8),
so a quote chosen from older wording is refused even if its own words are still there. The limits:

- at most 500 quotes in all, and at most 40 words in each;
- of one RBI page, at most 3 quotes, and at most 5% of its words in them together;
- of one paragraph, at most half its words, in one quote or more. So of a paragraph that is one
  sentence, a quote gives a part, with the cut marked;
- between two quotes of a page stand at least 20 words of three letters or more, numbers not
  counted, whether they are in one paragraph or not: two that touch are one longer quote.

``rbi:md:N`` and ``rbi:nt:N`` are one page, and its quotes must all name the same one of the two,
so that they can be compared. Words are counted both ways, as what stands between spaces and as
runs of letters or digits (``words``), and both counts keep to the limits.

**The figures of an evaluation** (``check_evaluation``). A list of words in some other order has no
run that a page has, and still brings the words back. So of an evaluation only the numbers in
``COUNTS`` and ``MEANS`` go in, each under its own name and within its range. Any other name, text,
list or table is refused, by the build and by the reader.

**Everything else** (``check_words``). No file may have 8 or more words in a row that a held page
has too. A word here is a run of letters or digits, whatever its case, so other punctuation or
spacing hides nothing. The words of one field are read on from row to row, so a text cut into
pieces is found as well. The keys of a table count as a field. Files packed with gzip are read
unpacked.

Why 8 (measured on the 256 held documents and RBI's lists, docs/decisions/0005-web-files.md): it is
the shortest length that lets every field through, with two kinds of name set apart:

- **Titles** run to 48 such words, and no length would let them through and still stop a
  sentence. So a title is passed over by what it is: a string in the title field of ``docs.json``
  that is the title of that very document.
- **References and paragraph numbers** (``NUMBERS``) are long runs of digits and codes, such as "DNBS
  (PD) CC No. 144/ 03.02.001/ 2009-10". In those fields only words of three letters or more, with no
  digit, are counted, here and on the page. The longest run is then 7: "RBI/DoR(NBFC)/2016-17/45
  Master Direction DoR(NBFC)", two references on two lines. A sentence put there by mistake is
  found once it has 8 such words in a row, so up to a dozen or so words of any kind could pass.

In all other fields the longest is 6, part of a page's address.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, fields
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce.graph.amendments import UNSETTLED_LIST
from inforce.graph.clauses import sentences

if TYPE_CHECKING:
    from inforce.models import Doc
    from inforce.store import Snapshot

QUOTES_PATH = Path(__file__).resolve().parents[2] / "config" / "quotes.json"
CUT = "[…]"
MAX_QUOTES = 500
MAX_WORDS = 40
MAX_PER_PAGE = 3
MAX_SHARE = 0.05  # of the words of the page
MAX_PARA_SHARE = 0.5  # of the words of the paragraph
MIN_GAP = 20  # words between two quotes of a page
MIN_PIECE = 12  # characters: less would not say which words are meant
RUN = 8
# of an evaluation: how many questions, and for how many a passage that answers came first, or
# among the first 3 or 8; and the mean of 1/rank of the first that answers
COUNTS = ("questions", "answer_first", "answer_in_first_3", "answer_in_first_8")
MEANS = ("mean_reciprocal_rank",)
MAX_QUESTIONS = 10_000
NUMBERS = frozenset({
    "docs.json[].refs[]", "refs.json{}", "refs.json.*[]", "stubs.json[].id", "stubs.json[].ref",
    "graph.json.edges[].src", "graph.json.edges[].dst", "graph.json.paragraphs.*.numbers[]",
    "graph.json.document_amendments[].doc_id", "graph.json.document_amendments[].by",
    "graph.json.listed_as.*.*[]", "graph.json.taken_in_part{}",
})


class BundleError(ValueError):
    """The files must not be written, or cannot be read."""


# ------------------------------------------------------------------ quotes


@dataclass(frozen=True)
class Quote:
    id: str
    doc_id: str
    para_id: str
    para_sha256: str
    text: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_quotes(path: str | Path = QUOTES_PATH) -> list[Quote]:
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    names = {f.name for f in fields(Quote)}
    if not isinstance(rows, list) or not all(
            isinstance(r, dict) and set(r) == names and all(isinstance(v, str) for v in r.values())
            for r in rows):
        raise BundleError(f"{path}: every quote needs exactly {', '.join(sorted(names))}, as text")
    return [Quote(**r) for r in rows]


def _verbatim(quote: str, text: str) -> tuple[int, int] | str:
    """From where to where ``quote`` runs in ``text``, cuts included, or what is wrong with it."""
    pieces = [p.strip() for p in quote.split(CUT)]
    inner = [p for i, p in enumerate(pieces) if p or 0 < i < len(pieces) - 1]
    if not inner or any(len(p) < MIN_PIECE for p in inner):
        return f"a piece of it is shorter than {MIN_PIECE} characters"
    spans = sentences(text)
    starts = {a for a, _ in spans}
    ends = {b for _, b in spans}
    # an unmarked end must be the end of a sentence; between pieces the mark says there is a cut
    open_start, open_end = not pieces[0], not pieces[-1]
    at, begin = 0, 0
    for n, piece in enumerate(inner):
        found = -1
        places = [m.start() for m in re.finditer(f"(?={re.escape(piece)})", text) if m.start() >= at]
        for a in places:
            b = a + len(piece)
            whole = (a == 0 or not (text[a - 1].isalnum() and text[a].isalnum())) and (
                b == len(text) or not (text[b - 1].isalnum() and text[b].isalnum()))
            if whole and (n > 0 or open_start or a in starts) and (
                    n < len(inner) - 1 or open_end or b in ends):
                found = b
                begin = a if n == 0 else begin
                break
        if found < 0:
            return ("it is not in the paragraph as whole sentences" if places
                    else "its words are not in the paragraph, in that order")
        at = found
    return begin, at


def _counts(text: str) -> tuple[int, int]:
    """The words of ``text``, counted between spaces and as ``words`` does."""
    return len(text.split()), len(words(text))


def check_quotes(quotes: Iterable[Quote], docs: Mapping[str, Doc]) -> None:
    """Raise BundleError, with every reason, unless ``quotes`` keep all the rules above."""
    quotes = list(quotes)
    bad: list[str] = []
    if len(quotes) > MAX_QUOTES:
        bad.append(f"{len(quotes)} quotes, over {MAX_QUOTES}")
    if len({q.id for q in quotes}) < len(quotes):
        bad.append("two quotes have one id")
    if len({(q.para_id, q.text) for q in quotes}) < len(quotes):
        bad.append("a quote is there twice")
    pages: dict[int, list[Quote]] = defaultdict(list)
    places: dict[str, list[tuple[int, int, str]]] = defaultdict(list)  # in each document's text
    for q in quotes:
        if max(_counts(q.text)) > MAX_WORDS:
            bad.append(f"{q.id}: {max(_counts(q.text))} words, over {MAX_WORDS}")
        doc = docs.get(q.doc_id)
        para = next((p for p in doc.paragraphs if p.para_id == q.para_id), None) if doc else None
        if para is None:
            bad.append(f"{q.id}: no paragraph {q.para_id} is held in {q.doc_id}")
            continue
        pages[doc.rbi_id].append(q)
        if sha256(para.text.encode("utf-8")) != q.para_sha256:
            bad.append(f"{q.id}: {q.para_id} no longer reads as it did when this was chosen")
        found = _verbatim(q.text, para.text)
        if isinstance(found, str):
            bad.append(f"{q.id}: {found}")
        else:
            places[doc.doc_id].append((para.start + found[0], para.start + found[1], q.id))
    paras: dict[str, list[Quote]] = defaultdict(list)
    for q in (q for own in pages.values() for q in own):
        paras[q.para_id].append(q)
    for para_id, own in sorted(paras.items()):
        text = next(p.text for p in docs[own[0].doc_id].paragraphs if p.para_id == para_id)
        for way in (0, 1):
            of, used = _counts(text)[way], sum(_counts(q.text)[way] for q in own)
            if used > MAX_PARA_SHARE * of:
                bad.append(f"{own[0].id}: {used} of the {of} words of {para_id} are quoted, over "
                           f"{MAX_PARA_SHARE:.0%}")
                break
    for page, own in sorted(pages.items()):
        # of two copies of one page, the shorter sets the limit
        if len({q.doc_id for q in own}) > 1:
            bad.append(f"page {page}: its quotes name both its ids")
        if len(own) > MAX_PER_PAGE:
            bad.append(f"page {page}: {len(own)} quotes, over {MAX_PER_PAGE}")
        for way in (0, 1):
            of = min(_counts(docs[i].text)[way] for i in {q.doc_id for q in own})
            used = sum(_counts(q.text)[way] for q in own)
            if used > MAX_SHARE * of:
                bad.append(f"page {page}: {used} of its {of} words are quoted, over "
                           f"{MAX_SHARE:.0%}")
                break
    for doc_id, spans in sorted(places.items()):
        text = docs[doc_id].text
        for (_, end, one), (start, _, other) in pairwise(sorted(spans)):
            gap = sum(1 for w in words(text[end:start]) if _PLAIN.fullmatch(w))
            if start < end:
                bad.append(f"{one} and {other} overlap")
            elif gap < MIN_GAP:
                bad.append(f"{one} and {other} have {gap} words between them, under {MIN_GAP}")
    if bad:
        raise BundleError("quotes: " + "; ".join(bad))


# ------------------------------------------------------------------ the figures of an evaluation


def check_evaluation(value: object) -> None:
    """Raise BundleError unless ``value`` is a table of ``COUNTS`` and ``MEANS`` and nothing else.
    The error does not repeat what was found."""
    if not isinstance(value, dict) or not value.keys() <= {*COUNTS, *MEANS}:
        raise BundleError("the evaluation file may hold these figures and nothing else: "
                          f"{', '.join((*COUNTS, *MEANS))}")
    asked = value.get("questions")
    if type(asked) is not int or not 1 <= asked <= MAX_QUESTIONS:
        raise BundleError(f"the evaluation file: questions is not a number from 1 to {MAX_QUESTIONS}")
    for name, x in value.items():
        if name in COUNTS and not (type(x) is int and 0 <= x <= asked):
            raise BundleError(f"the evaluation file: {name} is not a number from 0 to {asked}")
        if name in MEANS and not (type(x) in (int, float) and 0 <= x <= 1 and round(x, 4) == x):
            raise BundleError(f"the evaluation file: {name} is not a number from 0 to 1 with at "
                              "most 4 decimals")


# ------------------------------------------------------------------ runs of RBI's words

_WORD = re.compile(r"[^\W_]+")
_PLAIN = re.compile(r"[^\W\d_]{3,}")


def words(text: str) -> list[str]:
    return _WORD.findall(text.casefold())


def _leaves(value: Any, path: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, list):
        for x in value:
            yield from _leaves(x, f"{path}[]")
    elif isinstance(value, dict):
        # a table's keys are data ("rbi:md:12957"); a row's are the names of its fields
        table = not all(re.fullmatch(r"[a-z][a-z0-9_]*", k) for k in value)
        for k, x in value.items():
            if table:
                yield f"{path}{{}}", k
            yield from _leaves(x, f"{path}.*" if table else f"{path}.{k}")


def text_fields(files: Mapping[str, bytes], titles: Mapping[str, str]) -> dict[str, list[str]]:
    """The words of each field of ``files`` (stem and extension to unpacked bytes), rows joined.
    ``quotes.json`` is not read, nor a title in ``docs.json`` that is the document's own
    (``titles``: by document id)."""
    out: dict[str, list[str]] = defaultdict(list)
    for name, data in files.items():
        if name == "quotes.json":
            continue
        if not name.endswith(".json"):
            out[name] += words(data.decode("latin-1"))
            continue
        value = json.loads(data)
        if name == "docs.json":
            value = [{k: x for k, x in d.items() if k != "title" or titles.get(d["id"]) != x}
                     for d in value]
        for path, text in _leaves(value, name):
            out[path] += words(text)
    return out


def held_texts(snap: Snapshot) -> Iterator[tuple[str, str]]:
    """The text of every page and list of RBI's in the snapshot. The list of amendments left for
    a person to settle is ours, and holds ids."""
    for d in snap.docs:
        yield d.doc_id, f"{d.title}\n{d.text}"
    for x in snap.lists:
        if x.list_id != UNSETTLED_LIST:
            yield x.list_id, "\n".join([x.heading or "", *x.row_titles, *x.footnotes])
    for u in snap.unread:
        yield u.doc_id, u.title


def held_pages(snap: Snapshot) -> Iterator[tuple[str, list[str]]]:
    """The words of each of ``held_texts``."""
    for page, text in held_texts(snap):
        yield page, words(text)


def shared_runs(
    found: Mapping[str, list[str]], pages: Iterable[tuple[str, list[str]]], n: int = RUN
) -> list[tuple[str, str, str]]:
    """Each run of ``n`` words that a field and a page share: the field, the words, the page (the
    first that has them)."""
    where: dict[tuple[str, ...], str] = {}
    pages = list(pages)
    known = {w for _, page in pages for w in page}
    for name, own in found.items():
        run = 0  # words in a row that some page has
        for i, w in enumerate(own):
            run = run + 1 if w in known else 0
            if run >= n:
                where.setdefault(tuple(own[i - n + 1 : i + 1]), name)
    out = []
    for page, own in pages:
        for gram in zip(*(own[i:] for i in range(n)), strict=False):
            name = where.pop(gram, None)
            if name is not None:
                out.append((name, " ".join(gram), page))
    return sorted(out)


def _plain(own: list[str]) -> list[str]:
    return [w for w in own if _PLAIN.fullmatch(w)]


def copied(files: Mapping[str, bytes], snap: Snapshot, n: int = RUN) -> list[tuple[str, str, str]]:
    """``shared_runs`` of ``files`` (unpacked) and all held pages, by the rules above."""
    found = text_fields(files, {d.doc_id: d.title for d in snap.docs})
    pages = list(held_pages(snap))
    numbers = {k: _plain(found.pop(k)) for k in NUMBERS & found.keys()}
    return sorted(shared_runs(found, pages, n)
                  + shared_runs(numbers, [(page, _plain(own)) for page, own in pages], n))


def check_words(files: Mapping[str, bytes], snap: Snapshot) -> None:
    """Raise BundleError if a file has a run of RBI's words that is not a quote."""
    found = copied(files, snap)
    if found:
        shown = "; ".join(f"{name}: {run!r} ({page})" for name, run, page in found[:5])
        raise BundleError(f"{len(found)} runs of {RUN} words from RBI's pages: {shown}")
