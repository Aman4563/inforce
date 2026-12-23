"""Split a document into chunks: verbatim slices of ``Doc.text`` of at most ``max_tokens``.

Tokens are counted with the active embedder's pinned ``tokenizer.json`` (``config/browser.json``
``embedder.role``, files and sha256 from ``models.lock.json``), without special tokens: [CLS] and
[SEP] are not part of the text, and the spike's chunker and its 350-token check counted the same
way. Truncation, which the pinned file sets at 512, is turned off.

Chunking is greedy over paragraphs:

- A heading never ends a chunk. Each run of headings is packed together with the paragraph it
  leads into (a block), so when that paragraph does not fit, its headings move into the next
  chunk with it.
- A block is split only if it alone exceeds ``max_tokens``; for a block with no headings that is
  exactly "a paragraph is split only if it alone exceeds max_tokens". The cut is the last
  ``(?<=[.;:])\\s`` that keeps the piece within the limit, else the last whitespace under it.
  The first piece keeps the headings, so it must end inside the paragraph, past its number ("26."
  is not a sentence end). The whitespace at a cut belongs to neither piece. The last piece stays
  open, so the next paragraphs may join it.
- Last resorts, never seen in the research corpus (56 Directions): a run of words with no
  whitespace under the limit is cut inside a word; a run of headings that fills the limit by
  itself may be cut anywhere. Headings that end the document have nothing to move into, so they
  stay at the end of the last chunk.

Chunk text is only ever a slice: it is never stripped, joined or re-normalised, so table rows
with empty cells ("a |  | b") stay exactly as they are in ``Doc.text``.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import groupby, pairwise
from pathlib import Path
from typing import TYPE_CHECKING

from inforce import browser_config, models_lock
from inforce.models import Chunk, Doc, Paragraph

if TYPE_CHECKING:
    from tokenizers import Tokenizer

MAX_TOKENS = 350
SENTENCE_END = re.compile(r"(?<=[.;:])\s")
SPACE = re.compile(r"\s")
_CONTENT = re.compile(r"[^\s.;:]")  # text that is more than a number's or sentence's stop
_NONSPACE = re.compile(r"\S")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# ------------------------------------------------------------------ tokenizer


def embedder_role(config_path: str | Path = browser_config.CONFIG_PATH) -> str:
    """The active embedder's role in models.lock.json, from config/browser.json."""
    return browser_config.load(config_path).embedder_role


def load_tokenizer(
    role: str | None = None,
    *,
    lock: dict | None = None,
    dest: str | Path = ".models",
    config_path: str | Path = browser_config.CONFIG_PATH,
) -> Tokenizer:
    """The pinned tokenizer.json of ``role`` (default: the active embedder), checked against its
    sha256 in models.lock.json, with truncation and padding off so that counts are exact.

    Raises FileNotFoundError if the file is not fetched and models_lock.ModelHashError if it
    does not match its pin.
    """
    from tokenizers import Tokenizer

    role = role or embedder_role(config_path)
    data = models_lock.read_pinned(role, "tokenizer.json", dest=dest, lock=lock)
    tok = Tokenizer.from_str(data.decode("utf-8"))
    tok.no_truncation()
    tok.no_padding()
    return tok


def count_tokens(tok: Tokenizer, text: str) -> int:
    """Tokens in ``text``, without special tokens."""
    return len(tok.encode(text, add_special_tokens=False).ids)


# ------------------------------------------------------------------ chunking


@dataclass(frozen=True)
class _Block:
    """A run of headings and the paragraph they lead into (``body``). Headings that end the
    document make a block with no body."""

    start: int
    end: int
    body: Paragraph | None


def _blocks(paras: Sequence[Paragraph]) -> list[_Block]:
    out: list[_Block] = []
    lead: list[Paragraph] = []
    for p in paras:
        if p.kind == "heading":
            lead.append(p)
            continue
        out.append(_Block((lead[0] if lead else p).start, p.end, p))
        lead = []
    if lead:
        out.append(_Block(lead[0].start, lead[-1].end, None))
    return out


def blocks_over_limit(doc: Doc, tok: Tokenizer, max_tokens: int = MAX_TOKENS) -> int:
    """How many blocks of ``doc`` are over the limit on their own, and so have to be split."""
    text = doc.text
    return sum(
        count_tokens(tok, text[b.start : b.end]) > max_tokens for b in _blocks(doc.paragraphs)
    )


def _number_end(text: str, block: _Block) -> int:
    """Offset the first piece of a split block must reach past: the end of its paragraph's
    number ("26" in "26. The ..."), or the paragraph's start. A block with no body: its start."""
    body = block.body
    if body is None:
        return block.start
    if body.number and text.startswith(body.number, body.start):
        return body.start + len(body.number)
    return body.start


def _last_fitting(cands: list[int], fits: Callable[[int], bool]) -> int | None:
    """The last candidate that fits, by bisection (token counts grow with the cut)."""
    if not cands or not fits(cands[0]):
        return None
    lo, hi = 0, len(cands)  # cands[lo] fits; cands[hi] does not (or is past the end)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if fits(cands[mid]):
            lo = mid
        else:
            hi = mid
    return cands[lo]


class _Chunker:
    def __init__(self, text: str, tok: Tokenizer, max_tokens: int) -> None:
        self.text = text
        self.tok = tok
        self.max = max_tokens

    def count(self, a: int, b: int) -> int:
        return count_tokens(self.tok, self.text[a:b])

    def spans(self, paras: Sequence[Paragraph]) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        open_: tuple[int, int] | None = None  # the chunk being filled
        for block in _blocks(paras):
            if open_ is not None and self.count(open_[0], block.end) <= self.max:
                open_ = (open_[0], block.end)
                continue
            if open_ is not None:
                out.append(open_)
            pieces = self.split(block)
            out.extend(pieces[:-1])
            open_ = pieces[-1]
        if open_ is not None:
            out.append(open_)
        return out

    def split(self, block: _Block) -> list[tuple[int, int]]:
        """The block as one piece if it fits, else as pieces that each fit."""
        text, end = self.text, block.end
        pieces: list[tuple[int, int]] = []
        a = block.start
        floor = _number_end(text, block)
        while self.count(a, end) > self.max:
            cut = self.cut(a, end, floor, _CONTENT)
            if cut is None:  # the headings alone fill the limit, or only stops are left
                cut = self.cut(a, end, a, _NONSPACE)
            if cut is None:  # cannot happen: one character always fits
                raise AssertionError(f"no cut in text[{a}:{end}] within {self.max} tokens")
            b = cut
            while b > a and text[b - 1].isspace():
                b -= 1
            pieces.append((a, b))
            a = cut
            while a < end and text[a].isspace():
                a += 1
            floor = a
        if _NONSPACE.search(text, a, end) or not pieces:
            pieces.append((a, end))
        return pieces

    def cut(self, a: int, e: int, floor: int, content: re.Pattern[str]) -> int | None:
        """Where to end a piece that starts at ``a``: the last sentence end, else the last
        whitespace, else the last character, that keeps it within the limit and puts some
        ``content`` past ``floor`` in it. None if there is none."""
        m = content.search(self.text, floor, e)
        if m is None:
            return None
        first = m.start()  # a cut must come after this character

        def fits(c: int) -> bool:
            return self.count(a, c) <= self.max

        for pattern in (SENTENCE_END, SPACE):
            cands = [x.start() for x in pattern.finditer(self.text, first + 1, e)]
            c = _last_fitting(cands, fits)
            if c is not None:
                return c
        return _last_fitting(list(range(first + 1, e)), fits)


def chunk_doc(doc: Doc, tok: Tokenizer, max_tokens: int = MAX_TOKENS) -> list[Chunk]:
    """Chunks of ``doc``, numbered from 1, each ``doc.text[start:end]`` with at most
    ``max_tokens`` tokens of ``tok`` (see the module docstring for the rules)."""
    if max_tokens < 1:
        raise ValueError(f"max_tokens must be at least 1, not {max_tokens}")
    if tok.truncation is not None or tok.padding is not None:
        raise ValueError(
            "the tokenizer truncates or pads, so its counts would be wrong; load it with "
            "load_tokenizer"
        )
    text = doc.text
    out: list[Chunk] = []
    for n, (start, end) in enumerate(_Chunker(text, tok, max_tokens).spans(doc.paragraphs), 1):
        piece = text[start:end]
        tokens = count_tokens(tok, piece)
        if tokens > max_tokens:  # the spans were measured as they are cut
            raise AssertionError(f"{doc.doc_id}#{n:04d}: {tokens} > {max_tokens} tokens")
        chunk = Chunk(
            chunk_id=f"{doc.doc_id}#{n:04d}",
            doc_id=doc.doc_id,
            n=n,
            para_ids=[p.para_id for p in doc.paragraphs if p.start < end and p.end > start],
            text=piece,
            start=start,
            end=end,
            tokens=tokens,
            breadcrumb="",
            marks=[(p.start + m.start - start, p.start + m.end - start)
                   for p in doc.paragraphs for m in p.footnotes
                   if start <= p.start + m.start and p.start + m.end <= end],
        )
        out.append(dataclasses.replace(chunk, breadcrumb=breadcrumb(doc, chunk)))
    return out


# ------------------------------------------------------------------ breadcrumb


def space_marks(text: str, marks: Sequence[tuple[int, int]]) -> str:
    """``text`` with a space between each footnote mark and a letter or digit that touches it, so
    that "Layer2" is searched as "Layer 2". For text that is searched, never shown or quoted."""
    cuts = {i for mark in marks for i in mark
            if 0 < i < len(text) and text[i - 1].isalnum() and text[i].isalnum()}
    ends = [0, *sorted(cuts), len(text)]
    return " ".join(text[a:b] for a, b in pairwise(ends))


def _spaced_headings(doc: Doc) -> dict[str, str]:
    """The chapter and section names that hold a mark, spaced. A chapter's name is one heading,
    or two joined by a space ("Annex I" and its title)."""
    heads = [(p.text, space_marks(p.text, [(m.start, m.end) for m in p.footnotes]))
             for p in doc.paragraphs if p.kind == "heading"]
    joined = [(f"{a} {b}", f"{x} {y}") for (a, x), (b, y) in pairwise(heads)]
    return {name: text for name, text in (*joined, *heads) if name != text}


def _day(d: date) -> str:
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


# A passage may hold up to 8 sections, some with names of 250 characters. The models read 512
# tokens, breadcrumb and passage (up to 350) together, and drop what is past that: the passage's
# end. So if the names take over LONG_LIST characters, each one over LONG_NAME is cut. With these
# limits no passage held loses its end to a question of 40 tokens.
LONG_LIST, LONG_NAME = 300, 50


def _cut(name: str) -> str:
    """``name``, or its first words and "…" if it is over LONG_NAME characters."""
    if len(name) <= LONG_NAME:
        return name
    words = name[: LONG_NAME + 1].rpartition(" ")[0] or name[:LONG_NAME]
    return words.rstrip(" ,;:(-") + "…"


def _joined(names: list[str]) -> str:
    """``a; b; c``, without the colon that a name before another may end with ("a:; b")."""
    return "; ".join([x.rstrip(" :;,-") for x in names[:-1]] + names[-1:])


def _sections(paras: Sequence[Paragraph], spaced: Mapping[str, str]) -> str | None:
    """Every chapter and section that ``paras`` stand in, each once, in order: ``{chapter} ›
    {section}; {section}; {next chapter} › {section}``. None if they stand in none."""
    held = [p for p in paras if p.kind != "heading"] or list(paras[:1])
    places = list(dict.fromkeys((p.chapter, p.section) for p in held))

    def text(name: Callable[[str], str]) -> str:
        parts = []
        for chapter, group in groupby(places, key=lambda x: x[0]):
            names = _joined([name(spaced.get(s, s)) for _, s in group if s])
            parts.append(" › ".join(
                x for x in (chapter and name(spaced.get(chapter, chapter)), names) if x))
        return _joined([x for x in parts if x])

    whole = text(str)
    return (text(_cut) if len(whole) > LONG_LIST else whole) or None


def breadcrumb(doc: Doc, chunk: Chunk) -> str:
    """``{title} › {chapter} › {section}; {section} › para {first}–{last} | issued {d MMM yyyy} |
    updated {d MMM yyyy}``, leaving out missing parts. Retrieval context only: never rendered,
    never part of the chunk's text.

    It names every chapter and section that the chunk holds text of, in order; none is ever left
    out (``_sections``). A heading with no text of its own in the chunk ("B. Presentation", right
    above "B.1 ...") is not named: it stands in the chunk's text.
    ``first`` and ``last`` are the numbers of its first and last numbered paragraphs (numbers
    repeat within a document, so this is a range of positions, not a numeric range); one number
    shows as ``para 26``. ``updated`` is left out when the version date is the issue date, which
    is what the parser records for a page that states no update. Footnote marks in a heading are
    spaced out (``space_marks``).
    """
    ids = set(chunk.para_ids)
    paras = [p for p in doc.paragraphs if p.para_id in ids]
    path: list[str | None] = [doc.title, _sections(paras, _spaced_headings(doc))]
    numbers = [p.number for p in paras if p.number]
    if numbers:
        first, last = numbers[0], numbers[-1]
        path.append(f"para {first}" if first == last else f"para {first}–{last}")
    parts = [" › ".join(x for x in path if x), f"issued {_day(doc.issued)}"]
    if doc.version_date != doc.issued:
        parts.append(f"updated {_day(doc.version_date)}")
    return " | ".join(parts)
