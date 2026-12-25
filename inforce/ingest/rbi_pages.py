"""Parse an RBI document page (a Master Direction or a notification) into a Doc.

The parser is pure: it takes the page HTML and the PageTarget it was fetched for. The
document body is the cell under ``tr.tablecontent2``; the title is ``td.tableheader b``.
Paragraph text is normalised (inforce.textnorm) and otherwise reproduced as it stands:
nothing is reworded, and list markers the browser draws (``<ol type="a">``) are not added.

Dropped, counted in ``ParseResult.dropped`` and listed, in page order, in
``ParseResult.drops`` (so a check can put kept and dropped text back together):

- ``contents``: the contents table, one per row: a table whose first row is "Table of
  Contents", "Contents" or "Index"; one that follows such a heading (which goes too, as in
  md12799's INDEX); or one whose rows mostly link to anchors on the page (footnote
  references such as ``#F1`` do not count) and link nowhere else but a PDF (md12932 has
  no header row);
- ``previous_versions``: the "Previous Versions" link paragraph;
- ``signature``: from "Yours faithfully" or "Yours sincerely" to the next numbered
  paragraph, heading, annex, table or rule (``<hr>``), and any paragraph of more than 150
  characters also ends it; plus a bare "(Name) <designation>" signature paragraph, which
  most Master Directions end with and which carries no "Yours faithfully". An image in a
  block of its own inside a sign-off (a signature scan) goes with it, as one block;
- ``contact``: any paragraph with a personal e-mail address or a 10-digit phone number.
  The RBI's own ``@rbi.org.in`` addresses are institutional and stay;
- ``image``: every ``<img>`` in the body, since images carry no text. Each is also marked
  on its paragraph (``Paragraph.images``) unless it sits in a dropped block.

A page with a title and no text, or whose header gives no issue date, raises UnreadPage; the
date is never taken from a listing or guessed (see ``_header``).
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import pairwise
from typing import NamedTuple

from selectolax.lexbor import LexborHTMLParser, LexborNode

from inforce.ingest.rbi_listings import page_ref
from inforce.ingest.scope import PageTarget, Reason
from inforce.models import Doc, FootnoteMark, Link, ListedStatus, PageState, Paragraph
from inforce.textnorm import normalize, normalize_with_map

BLOCK = frozenset(
    {
        "address", "article", "blockquote", "caption", "center", "dd", "div", "dl", "dt",
        "fieldset", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
        "hr", "li", "nav", "ol", "p", "pre", "section", "table", "tbody", "td", "tfoot", "th",
        "thead", "tr", "ul",
    }
)
_BLOCK_CSS = ", ".join(sorted(BLOCK))
SKIP = frozenset(
    {
        "script", "style", "noscript", "template", "img", "input", "select", "button",
        "iframe", "object", "svg",
    }
)
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})

# ------------------------------------------------------------------ patterns (normalised text)

_MONTHS = (
    "January|February|March|April|May|June|July|August|September|October|November|December"
    "|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec"
)
_MDY = rf"(?:{_MONTHS})\.? \d{{1,2}}(?:st|nd|rd|th)?(?: ?,)? \d{{4}}"
_DMY = rf"\d{{1,2}}(?:st|nd|rd|th)? (?:{_MONTHS})\.?,? \d{{4}}"
DATE = rf"(?:{_MDY}|{_DMY})"
_DATE_RE = re.compile(DATE, re.IGNORECASE)
# A block that is only a date, and a header line that ends in one: "Notification No. DNBS.
# 148 / CGM (RS) - 2001 dated June 27, 2001".
_PLAIN_DATE = re.compile(rf"{DATE}\.?", re.IGNORECASE)
_DATED_LINE = re.compile(
    rf"((?:ref\b|notification\b|circular\b).*?),? dated (?:the )?({DATE})\.?", re.IGNORECASE
)
_REF_LINE = re.compile(r"\bNos?\b\.?|\d\s*/\s*[\w.]*\d", re.IGNORECASE)
_LETTERHEAD = re.compile(r"\bCENTRAL OFFICE\b", re.IGNORECASE)
_HEADER_BLOCKS = 6  # how far down the page a header date is looked for
_COMES_INTO = re.compile(r"\bcomes? into (?:force|effect)\b", re.IGNORECASE)
_EFFECTIVE_DATE = re.compile(rf" (?:on|from|with effect from) ({DATE})", re.IGNORECASE)
# "These Directions shall be effective from July 01, 2022" (nt:12300). Only with its date:
# "shall be applicable to every NBFC" says whom they bind, not from when.
_BINDS_FROM = re.compile(
    rf"\bdirections shall be (?:effective|applicable) (?:from|with effect from) ({DATE})",
    re.IGNORECASE,
)
# nt:13245: a firm may begin sooner, when it adopts another text; this day binds everyone.
_BINDS_BY = re.compile(
    rf"\bdirections shall be (?:effective|applicable) when [^.]*? or from ({DATE}), whichever is "
    r"earlier\b",
    re.IGNORECASE,
)
_UPDATED = re.compile(rf"\(updated as on ({DATE})\)", re.IGNORECASE)
_UPDATED_ANY = re.compile(r"\s*\(updated as on [^)]*\)", re.IGNORECASE)

_DOTTED = re.compile(r"^(\d{1,3}[A-Z]?(?:\.\d{1,3}[A-Z]?)*)(\.?)(?=\s)")
_PAREN = re.compile(r"^(\((?:\d{1,3}|[ivxlc]{1,6}|[a-z])\))(?=\s)")
_LETTER = re.compile(r"^([a-z]|[ivxlc]{1,6})[.)](?=\s)")

_CHAPTER = re.compile(r"^chapter\b", re.IGNORECASE)
_ANNEX = re.compile(r"^(?:annex|annexure|appendix|schedule)\b", re.IGNORECASE)
_LABEL_ONLY = re.compile(
    r"^(?:chapter|annex|annexure|appendix|schedule)\s*[-:.]?\s*(?:[ivxlcdm]+|\d+)?"
    r"(?:\s*-?\s*[a-z])?\s*[-:.]?$",
    re.IGNORECASE,
)
_CONTENTS = re.compile(r"^(?:table of contents|contents|index)$", re.IGNORECASE)
_SIGN_OFF = re.compile(r"^yours (?:faithfully|sincerely)\b", re.IGNORECASE)
_SIGNATURE = re.compile(
    r"^\((?=[^)]*[a-z])[A-Z][A-Za-z.' -]{1,60}\)\s+[A-Za-z ,&()/-]{0,80}?"
    r"\b(?:Manager|Director|Governor|Officer|Adviser|Secretary)\b[A-Za-z ,&()/-]{0,40}$"
)
_SIGNATURE_MAX = 120
_SIGN_OFF_MAX = 150
_PLEASE_REFER = re.compile(r"^please refer to\b", re.IGNORECASE)
# A footnote reference: #F1, #FN1, #FT1 or #FM1 (the four shapes on the research pages,
# 208 references in all; only 93 are the bare #F1 shape).
FOOTNOTE_REF = re.compile(r"^#F[NTM]?\d+$", re.IGNORECASE)
# The text of a <sup> that is a footnote mark: a number, in digits or in small Roman numerals (one
# page numbers its notes i to xxiii), or a footnote symbol. Not "th".
_MARK = re.compile(r"\d{1,3}|[ivxl]{1,6}|[*#@$\u2020\u2021\u00a7]{1,3}")

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
RBI_DOMAIN = "rbi.org.in"
# Not next to a letter, digit or underscore either side, so ten digits inside an
# alphanumeric identifier ("AB1234567890") are not a phone number.
PHONE = re.compile(
    r"(?<![\w/.-])(?:\+91[\s-]?)?"
    r"(?:\d{10}|\d{5}[\s-]\d{5}|\d{3}[\s-]\d{3}[\s-]\d{4}|\d{4}[\s-]\d{3}[\s-]\d{3}"
    r"|0\d{2,4}[\s-]\d{6,8})"
    r"(?![\w/-])"
)

_LISTED: dict[Reason, ListedStatus] = {
    "md_current": "current",
    "md_superseded": "superseded",
    "repealed_direction": "withdrawn",
    "amendment": "current",
    "rss": "current",
    "pinned": "current",
}

DROP_RULES = ("contents", "previous_versions", "signature", "contact", "image")


def _personal(address: str) -> bool:
    domain = address.rsplit("@", 1)[1].lower()
    return not (domain == RBI_DOMAIN or domain.endswith("." + RBI_DOMAIN))


def has_contact(text: str) -> bool:
    """True if the text carries a personal e-mail address or a 10-digit phone number.

    An institutional address of the RBI (``@rbi.org.in``, or a subdomain of it) is not a
    contact detail: md13590 paras 45 and 57 tell entities to report to one, and they stay.
    """
    if any(_personal(m.group(0)) for m in EMAIL.finditer(text)):
        return True
    return PHONE.search(text) is not None


def parse_date(text: str) -> date:
    m = _DATE_RE.search(text)
    if m is None:
        raise ValueError(f"no date in {text!r}")
    raw = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", m.group(0)).replace(" ,", ",")
    raw = raw.replace(",", "").replace(".", "")
    raw = re.sub(r"\bSept\b", "Sep", raw)
    for fmt in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unreadable date {m.group(0)!r}")


def paragraph_number(text: str, marks: Iterable[tuple[int, int]] = ()) -> str | None:
    """The paragraph's own number: "26", "1.2", "27A", "(1)", "(vii)", "a"; else None.

    A bare leading integer counts only with a dot after it ("26.") or inside it ("1.2"), so
    a footnote ("1 Substituted ...") or an amount is not a number. Upper-case letters
    ("A. Short title") are section labels, not numbers. Quoted text ('"26. ...') is None.

    ``marks`` are the (start, end) spans of footnote marks. Each is read as a space, so
    "31.3[*****]" with the "3" a mark is para 31 (md12957), not "31.3".
    """
    for start, end in marks:
        text = text[:start] + " " * (end - start) + text[end:]
    m = _DOTTED.match(text)
    if m and (m.group(2) == "." or "." in m.group(1)):
        return m.group(1)
    m = _PAREN.match(text)
    if m:
        return m.group(1)
    m = _LETTER.match(text)
    if m:
        return m.group(1)
    return None


def effective_date(texts: list[str]) -> date | None:
    """The commencement date: the first "come(s) into force/effect" in the document, if a
    date follows it directly ("on", "from" or "with effect from" <date>), or a "Directions
    shall be effective (or applicable) from <date>" before it; else None. Where a firm may begin
    sooner ("when ... or from <date>, whichever is earlier"), it is the day that binds everyone.

    Only the first mention counts. A later dated mention is a sub-provision's date, not the
    document's: a proviso for one Part (md12952, "Part B ... from January 1, 2026"), one
    audience (md13751, "for small non-bank PSOs ... from April 01, 2028") or another
    Direction quoted in a note (md12945). Those documents commence "immediately" or "on the
    day these are placed on the official website", which give no date, so None.
    """
    for text in texts:
        m = _COMES_INTO.search(text)
        b = _BINDS_FROM.search(text) or _BINDS_BY.search(text)
        if b and (m is None or b.start() < m.start()):
            return parse_date(b.group(1))
        if m:
            d = _EFFECTIVE_DATE.match(text, m.end())
            return parse_date(d.group(1)) if d else None
    return None


# ------------------------------------------------------------------ walking the body


class _Buf:
    """Raw text of one block, with raw offsets of links and line breaks."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.n = 0
        self.links: list[tuple[str, int, int]] = []
        self.breaks: list[int] = []
        self.images: list[int] = []
        self.marks: list[tuple[int, int]] = []

    def add(self, s: str) -> None:
        if s:
            self.parts.append(s)
            self.n += len(s)

    def img(self) -> None:
        self.images.append(self.n)

    def br(self) -> None:
        self.breaks.append(self.n)
        self.add("\n")

    def raw(self) -> str:
        return "".join(self.parts)


@dataclass
class _Block:
    kind: str  # "para", "row", "image" (no text), "hr", "table_start", "table_end"
    text: str = ""
    links: list[Link] = field(default_factory=list)
    hrefs: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    heading: bool = False
    align: str | None = None
    footnote: bool = False
    cells: list[str] = field(default_factory=list)  # a row's cells, empty ones included
    images: list[int] = field(default_factory=list)  # offsets into text
    footnotes: list[FootnoteMark] = field(default_factory=list)

    @property
    def number(self) -> str | None:
        return paragraph_number(self.text, [(f.start, f.end) for f in self.footnotes])

    @property
    def rule_text(self) -> str:
        """What the drop rules read: a row's non-empty cells, so a blank cell does not
        hide "Table of Contents" or a sign-off."""
        return " | ".join(c for c in self.cells if c) if self.kind == "row" else self.text


def _collect(node: LexborNode, buf: _Buf, block_breaks: bool = False) -> None:
    for child in node.iter(include_text=True):
        if child.is_text_node:
            buf.add(child.text_content or "")
        elif child.is_element_node:
            _inline(child, buf, block_breaks)


def _inline(el: LexborNode, buf: _Buf, block_breaks: bool = False) -> None:
    """Add one element's text to buf, marking images, links and footnote marks."""
    tag = el.tag
    if tag == "img":
        buf.img()
    elif tag in SKIP:
        return
    elif tag == "br":
        buf.br()
    elif block_breaks and tag in BLOCK:
        buf.br()
        _collect(el, buf, block_breaks)
        buf.br()
    elif tag == "a":
        start = buf.n
        _collect(el, buf, block_breaks)
        buf.links.append((el.attributes.get("href") or "", start, buf.n))
    elif tag == "sup" and _MARK.fullmatch(normalize(el.text(separator=""))):
        start = buf.n
        _collect(el, buf, block_breaks)
        buf.marks.append((start, buf.n))
    else:
        _collect(el, buf, block_breaks)


def _link_target(href: str) -> str | None:
    kind, page_id = page_ref(href)
    return f"rbi:{kind}:{page_id}" if kind else None


class _Finished(NamedTuple):
    text: str
    links: list[Link]
    lines: list[str]
    images: list[int]
    marks: list[FootnoteMark]


def _finish(buf: _Buf) -> _Finished:
    raw = buf.raw()
    text, m = normalize_with_map(raw)

    def span(rs: int, re_: int) -> tuple[int, int]:
        a, b = bisect_left(m, rs), bisect_left(m, re_)
        while a < b and text[a] == " ":
            a += 1
        while b > a and text[b - 1] == " ":
            b -= 1
        return a, b

    links: list[Link] = []
    for href, rs, re_ in buf.links:
        target = _link_target(href)
        a, b = span(rs, re_)
        if target is not None and a < b:
            links.append(Link(target=target, text=text[a:b], start=a, end=b))
    marks = [FootnoteMark(text[a:b], a, b) for a, b in (span(*r) for r in buf.marks) if a < b]
    images = [min(bisect_left(m, r), len(text)) for r in buf.images]
    cuts = [0, *[i + 1 for i in buf.breaks], len(raw)]
    lines = [normalize(raw[x:y]) for x, y in pairwise(cuts)]
    return _Finished(text, links, [ln for ln in lines if ln], images, marks)


def _outside_emphasis(node: LexborNode, parts: list[str]) -> None:
    for child in node.iter(include_text=True):
        if child.is_text_node:
            parts.append(child.text_content or "")
        elif child.is_element_node and child.tag not in SKIP:
            classes = (child.attributes.get("class") or "").split()
            if child.tag in ("b", "strong") or "head" in classes:
                continue
            _outside_emphasis(child, parts)


def _is_heading(el: LexborNode, text: str) -> bool:
    if el.tag in _HEADINGS:
        return True
    if "head" in (el.attributes.get("class") or "").split():
        return True
    rest: list[str] = []
    _outside_emphasis(el, rest)
    return bool(text) and normalize("".join(rest)) == ""


def _has_block_inside(node: LexborNode) -> bool:
    # css() matches the node itself too, so compare identities
    return any(d.mem_id != node.mem_id for d in node.css(_BLOCK_CSS))


def _rows(table: LexborNode) -> list[LexborNode]:
    rows = []
    for child in table.iter():
        if child.tag in ("thead", "tbody", "tfoot"):
            rows.extend(r for r in child.iter() if r.tag == "tr")
        elif child.tag == "tr":
            rows.append(child)
    return rows


def _cells(row: LexborNode) -> list[LexborNode]:
    return [c for c in row.iter() if c.tag in ("td", "th")]


class _Walker:
    def __init__(self) -> None:
        self.blocks: list[_Block] = []

    def para(self, buf: _Buf, el: LexborNode | None) -> None:
        text, links, lines, images, marks = _finish(buf)
        if not text:
            if images:
                self.blocks.append(_Block("image", images=images))
            return
        hrefs = [h for h, _, _ in buf.links]
        heading = el is not None and _is_heading(el, text)
        attrs = el.attributes if el is not None else {}
        align = (attrs.get("align") or "").lower() or None
        footnote = "footnote" in (attrs.get("class") or "").split()
        self.blocks.append(
            _Block(
                "para", text, links, hrefs, lines, heading, align, footnote,
                images=images, footnotes=marks,
            )
        )

    def walk(self, node: LexborNode) -> None:
        buf = _Buf()
        for child in node.iter(include_text=True):
            if child.is_text_node:
                buf.add(child.text_content or "")
                continue
            if not child.is_element_node:
                continue
            tag = child.tag
            if tag in SKIP or tag == "br":  # an image is marked; the rest of SKIP adds nothing
                _inline(child, buf)
            elif tag == "hr":
                self.para(buf, None)
                buf = _Buf()
                self.blocks.append(_Block("hr"))
            elif tag == "table":
                self.para(buf, None)
                buf = _Buf()
                self.table(child)
            elif tag in BLOCK or _has_block_inside(child):
                self.para(buf, None)
                buf = _Buf()
                if _has_block_inside(child):
                    self.walk(child)
                else:
                    leaf = _Buf()
                    _collect(child, leaf)
                    self.para(leaf, child)
            else:
                _inline(child, buf)
        self.para(buf, None)

    def table(self, table: LexborNode) -> None:
        for caption in (c for c in table.iter() if c.tag == "caption"):
            buf = _Buf()
            _collect(caption, buf, block_breaks=True)
            self.para(buf, caption)
        rows = _rows(table)
        if not rows:
            return
        if len(rows) == 1 and len(_cells(rows[0])) == 1:  # a layout wrapper
            self.walk(_cells(rows[0])[0])
            return
        self.blocks.append(_Block("table_start"))
        for row in rows:
            texts: list[str] = []
            links: list[Link] = []
            hrefs: list[str] = []
            images: list[int] = []
            marks: list[FootnoteMark] = []
            offset = 0
            for cell in _cells(row):
                buf = _Buf()
                _collect(cell, buf, block_breaks=True)
                text, cell_links, _, cell_images, cell_marks = _finish(buf)
                if "|" in text:
                    raise ValueError(f"table cell contains '|': {text[:80]!r}")
                if texts:
                    offset += 3  # " | ", after an empty cell too
                links.extend(
                    Link(ln.target, ln.text, ln.start + offset, ln.end + offset)
                    for ln in cell_links
                )
                hrefs.extend(h for h, _, _ in buf.links)
                images.extend(i + offset for i in cell_images)
                marks.extend(
                    FootnoteMark(f.text, f.start + offset, f.end + offset) for f in cell_marks
                )
                texts.append(text)  # an empty cell keeps its column
                offset += len(text)
            if any(texts):
                row_text = " | ".join(texts)
                self.blocks.append(
                    _Block(
                        "row", row_text, links, hrefs, cells=texts, images=images,
                        footnotes=marks,
                    )
                )
            elif images:
                self.blocks.append(_Block("image", images=[0] * len(images)))
        self.blocks.append(_Block("table_end"))


# ------------------------------------------------------------------ assembling the document


@dataclass(frozen=True)
class Drop:
    """A dropped block: its rule, its text, (for a table row) its cells and the images in
    it. ``after`` is the ordinal of the kept paragraph it followed (0 before the first), so
    kept and dropped blocks can be put back in page order. Not part of the snapshot."""

    rule: str
    text: str
    cells: list[str]
    after: int
    images: int = 0


@dataclass(frozen=True)
class ParseResult:
    doc: Doc
    dropped: dict[str, int]
    drops: list[Drop] = field(default_factory=list)


def _in_page(href: str) -> bool:
    """A link to an anchor on the page that is not a footnote reference."""
    href = href.strip()
    return href.startswith("#") and not FOOTNOTE_REF.match(href)


def _is_anchor_index(rows: list[_Block]) -> bool:
    """A contents table with no "Contents" header: most rows link to an anchor on the page,
    and no row links anywhere but an anchor or a PDF (the annexes). Footnote references
    do not count: a table with footnoted rows is not a contents table. Nor does an anchor
    with no href, which is a target ("<a id="MD">" in md10567's "Subject" row)."""
    hrefs = [h.strip() for r in rows for h in r.hrefs if h.strip()]
    if not hrefs or any(not (h.startswith("#") or h.lower().endswith(".pdf")) for h in hrefs):
        return False
    anchored = sum(any(_in_page(h) for h in r.hrefs) for r in rows)
    return anchored >= 3 and anchored >= 0.6 * len(rows)


def _drop(blocks: list[_Block]) -> tuple[list[_Block], dict[str, int], list[Drop]]:
    dropped = dict.fromkeys(DROP_RULES, 0)
    dropped["image"] = sum(len(b.images) for b in blocks)
    drops: list[Drop] = []
    kept: list[_Block] = []
    waiting = 0  # images in blocks of their own before the first kept block

    def drop(rule: str, b: _Block) -> None:
        dropped[rule] += 1
        drops.append(Drop(rule, b.text, list(b.cells), len(kept), len(b.images)))

    in_sign_off = False
    i = 0
    while i < len(blocks):
        b = blocks[i]
        i += 1
        if b.kind == "table_start":
            in_sign_off = False
            end = next(j for j in range(i, len(blocks)) if blocks[j].kind == "table_end")
            rows = blocks[i:end]
            first_text = rows[0].rule_text if rows else ""
            after_heading = bool(kept) and kept[-1].heading and _CONTENTS.match(kept[-1].text)
            if _CONTENTS.match(first_text) or after_heading or _is_anchor_index(rows):
                if after_heading:
                    drop("contents", kept.pop())
                for row in rows:
                    drop("contents", row)
                i = end
            continue
        if b.kind in ("hr", "table_end"):
            in_sign_off = False
            continue
        if b.kind == "image":
            if in_sign_off:
                drop("signature", b)  # a signature scan goes with the signature
                continue
            if kept:
                kept[-1].images.extend([len(kept[-1].text)] * len(b.images))
            else:
                waiting += len(b.images)
            continue
        text = b.rule_text
        if in_sign_off:
            if (
                b.heading
                or b.kind == "row"
                or b.number is not None
                or _ANNEX.match(text)
                or len(text) > _SIGN_OFF_MAX
            ):
                in_sign_off = False
            else:
                drop("signature", b)
                continue
        if _SIGN_OFF.match(text):
            in_sign_off = True
            drop("signature", b)
        elif len(text) <= _SIGNATURE_MAX and _SIGNATURE.match(text):
            drop("signature", b)
        elif text.lower() == "previous versions" or any(
            "notificationpreversion" in h.lower() for h in b.hrefs
        ):
            drop("previous_versions", b)
        elif has_contact(text):
            drop("contact", b)
        else:
            if waiting:
                b.images[:0] = [0] * waiting
                waiting = 0
            kept.append(b)
    return kept, dropped, drops


def _title_key(text: str) -> str:
    text = _UPDATED_ANY.sub("", text)
    text = re.sub(r"^master directions?\s*-\s*", "", text, flags=re.IGNORECASE)
    return text.strip().lower()


class UnreadPage(ValueError):
    """A document page whose text cannot be used. ``state`` is "empty" (the page has a title
    and no text) or "unparsed" (it has text, but its header states no issue date)."""

    def __init__(self, state: PageState, title: str, reason: str) -> None:
        super().__init__(reason)
        self.state = state
        self.title = title
        self.reason = reason


def _header(kept: list[_Block], title: str) -> tuple[list[str], date, int]:
    """refs, issued, and the index of the block that gives the date.

    The date is the first right-aligned paragraph that opens with one, bold or not; refs are
    the lines above it. A page with no such paragraph (the notifications of 1998 to 2002) is
    dated by one of its first _HEADER_BLOCKS paragraphs that is only a date, or that is a
    "Notification No. ... dated <date>" line; refs are then the lines above that carry a
    number, and that line's own. Nothing else dates a page: not the page title, and not
    the date a listing gives, which can differ from the page's own."""
    for i, b in enumerate(kept):
        if b.kind == "para" and b.align == "right" and _DATE_RE.match(b.text):
            refs = [ln for x in kept[:i] if x.kind == "para" for ln in x.lines]
            return refs, parse_date(b.text), i
    for i, b in enumerate(kept[:_HEADER_BLOCKS]):
        if b.kind != "para":
            continue
        m = _DATED_LINE.fullmatch(b.text)
        if m is None and not _PLAIN_DATE.fullmatch(b.text):
            continue
        refs = [ln for x in kept[:i] if x.kind == "para" and not _LETTERHEAD.search(x.text)
                for ln in x.lines if _REF_LINE.search(ln)]
        return refs + ([m.group(1)] if m else []), parse_date(m.group(2) if m else b.text), i
    reason = "no issue date in the page header"
    if kept and kept[0].kind == "row":
        reason = "the whole page is one table, its header included, so no header can be read"
    raise UnreadPage("unparsed", title, reason)


def parse_page_full(html: str, target: PageTarget) -> ParseResult:
    tree = LexborHTMLParser(html)
    region = tree.css_first("div[role=main]") or tree.body
    if region is None:
        raise ValueError("page has no body")
    title_node = region.css_first("td.tableheader b")
    root = region.css_first("tr.tablecontent2 > td")
    if title_node is None or root is None:
        raise ValueError("not a document page: no td.tableheader title or tr.tablecontent2 body")
    title = normalize(title_node.text(deep=True, separator=""))

    walker = _Walker()
    walker.walk(root)
    kept, dropped, drops = _drop(walker.blocks)
    if not kept and not walker.blocks:
        raise UnreadPage("empty", title, "the page has a title and no text")
    refs, issued, dated_at = _header(kept, title)
    m = _UPDATED.search(title)
    version_date = parse_date(m.group(1)) if m else issued

    title_key = _title_key(title)
    chapter: str | None = None
    section: str | None = None
    absorbed: set[int] = set()
    placed: list[tuple[_Block, str | None, str | None]] = []
    for i, b in enumerate(kept):
        if b.heading and i > dated_at and i not in absorbed:
            t = b.text
            if _CHAPTER.match(t) or _ANNEX.match(t):
                chapter, section = t, None
                nxt = kept[i + 1] if i + 1 < len(kept) else None
                if (
                    _LABEL_ONLY.match(t)
                    and nxt is not None
                    and nxt.heading
                    and not (_CHAPTER.match(nxt.text) or _ANNEX.match(nxt.text))
                    and nxt.number is None
                    and _title_key(nxt.text) != title_key
                ):
                    chapter = f"{t} {nxt.text}"  # "CHAPTER - I" + "PRELIMINARY"
                    absorbed.add(i + 1)
            elif _title_key(t) != title_key:
                section = t
        if b.footnote:  # page footnotes sit below the body, outside any chapter
            placed.append((b, None, None))
        else:
            placed.append((b, chapter, section))

    effective = effective_date([b.text for b in kept])
    if effective is not None and effective < issued:
        # a master circular of 2012 reproduces Directions that "come into force with effect
        # from December 2, 2011": their commencement, not the circular's
        effective = None

    parent_ids: list[str] = []
    for b in kept:
        if b.kind == "para" and _PLEASE_REFER.match(b.text):
            for ln in b.links:
                if ln.target not in parent_ids:
                    parent_ids.append(ln.target)

    _, kind, ident = target.doc_id.split(":")
    paragraphs: list[Paragraph] = []
    pos = 0
    for n, (b, ch, sec) in enumerate(placed, start=1):
        para_kind = "table_row" if b.kind == "row" else "heading" if b.heading else "text"
        paragraphs.append(
            Paragraph(
                para_id=f"{target.doc_id}/{n:04d}",
                doc_id=target.doc_id,
                ordinal=n,
                number=b.number if b.kind == "para" else None,
                chapter=ch,
                section=sec,
                kind=para_kind,
                text=b.text,
                start=pos,
                end=pos + len(b.text),
                links=b.links,
                cells=list(b.cells),
                images=list(b.images),
                footnotes=list(b.footnotes),
            )
        )
        pos += len(b.text) + 1

    doc = Doc(
        doc_id=target.doc_id,
        kind=kind,  # type: ignore[arg-type]
        rbi_id=int(ident),
        refs=refs,
        title=title,
        issued=issued,
        effective=effective,
        version_date=version_date,
        entity_types=list(target.entity_types),
        listed_status=_LISTED[target.reason],
        parent_ids=parent_ids,
        paragraphs=paragraphs,
    )
    return ParseResult(doc, dropped, drops)


def parse_page(html: str, target: PageTarget) -> Doc:
    """Parse one RBI document page. See the module docstring for what is dropped."""
    return parse_page_full(html, target).doc
