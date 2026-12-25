"""Sentences, and the repeal clauses among them: shared by the extractors and the verifier."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12156
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=13760
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=10622&Mode=0

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from inforce.graph.stubs import doc_ref_keys
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, Paragraph
from inforce.refs import canonical_ref, find_ref_spans

# "stand repealed", and md13752's "stand subsumed in these Directions and repealed"
STANDS_REPEALED = r"stands?\s+(?:subsumed\b[^.:;]*?\band\s+)?repealed"
_STAND_REPEALED = re.compile(rf"\b{STANDS_REPEALED}\b", re.IGNORECASE)
# Other wordings of a repeal. They are reported, never read as an edge. "Had not been
# repealed", in every savings clause, is not one.
OTHER_REPEAL = re.compile(r"\b(?:is|are|to\s+be)\s+(?:hereby\s+)?repealed\b", re.IGNORECASE)
# "For small non-bank PSOs, the directions shall come into effect from April 01, 2028"
# (md13751), "shall ensure compliance with these directions by April 01, 2026" (md12898).
_BINDS_LATER = re.compile(
    r"\b(?:the|these)\s+(?:master\s+)?directions\s+shall\s+come\s+into\s+(?:force|effect)\s+"
    rf"(?:on|from|with\s+effect\s+from)\s+({DATE})"
    rf"|\bcompliance\s+with\s+these\s+(?:master\s+)?directions\s+by\s+({DATE})",
    re.IGNORECASE,
)
_EXISTING = re.compile(r"\bexisting\b", re.IGNORECASE)
RELATING = re.compile(
    r"\bexisting\b.*?\brelating\s+to\s+(?P<subject>.+?),?\s+stands?\s+repealed\b",
    re.IGNORECASE,
)

# Active forms only: in "X, since superseded by Y" the name after the verb is the newer
# document, and reading it as "this document supersedes Y" would reverse the edge.
SUPERSEDE = re.compile(
    r"\b(?:(?:shall|hereby|will|do|does)\s+)?supersedes?\b(?!\s+by\b)", re.IGNORECASE
)
# "In supersession of X, the Bank hereby issues Y": what follows the verb is the new text.
_IN_SUPERSESSION = re.compile(r"\bin\s+supersession\s+of\b", re.IGNORECASE)
_ISSUES = re.compile(r"\b(?:hereby|issues|gives|new\s+directions)\b", re.IGNORECASE)
# The passive form with this document as the superseder: "Following guidelines and circulars
# ... have been superseded by these Directions:" (md12616 section 9). The documents are the
# rows of the table that follows (repeal_lists.superseded_lists).
SUPERSEDED_BY_THIS = re.compile(
    r"\b(?:is|are|was|were|has|have|had|stands?)\s+(?:been\s+)?(?:hereby\s+)?superseded\s+by"
    r"\s+(?:these|this|the\s+present)\b",
    re.IGNORECASE,
)
_CONSOLIDATED_HEADING = re.compile(r"\blist\s+of\b.*\bconsolidated\b", re.IGNORECASE)
# "List of Circulars partially consolidated (to the extent they are applicable to ...)"
PARTLY = re.compile(r"\b(?:partially|partly|in\s+part|to\s+the\s+extent)\b", re.IGNORECASE)
# "All the repealed circulars are deemed to have been in force prior to the coming into
# effect of these directions" (md10690), "The circulars and guidelines so repealed shall be
# deemed to have been in force until the date of coming into effect of this Direction"
_DEEMED = re.compile(
    r"\brepealed\b.*?\bdeemed\s+to\s+have\s+been\s+in\s+force\b.*?\b(?:prior\s+to|until)\b"
    r".*?\bcoming\s+into\s+(?:effect|force)\s+of\s+(?:these|this)\b",
    re.IGNORECASE,
)
_AMENDMENT = re.compile(r"\bamendment\b", re.IGNORECASE)


@dataclass(frozen=True)
class RepealClause:
    doc_id: str
    para_id: str
    quote: str
    subject: str


# Words whose trailing dot is not a sentence end even before a capital: titles before a name
# and labels before a number or a ref ("No. DOR...", "Ref. FIDD..."). Words that also end
# sentences ("Annex.", "Dept.", "Co.", "Ltd.", "Govt.") are not here: a sentence only ends
# before a capital, so before a number or a lower-case word they never split anyway.
_ABBREV = frozenset(
    {
        "no", "nos", "ref", "sr", "rs", "dr", "mr", "mrs", "ms", "shri", "smt", "viz", "vs",
        "pvt", "para", "paras", "sec", "cl", "art", "ch", "fig", "vol", "rev", "st",
    }
)
# A document part's label ends a sentence like any word: "listed in Annex I. The ..." (once
# each in md12937, md12938, md12942, md12951 and md12955), "Schedule B.", "Appendix II.".
# Read as an initial, "I." joined the next sentence.
_PART = frozenset({"annex", "annexure", "appendix", "schedule", "part", "chapter"})
_PART_LABEL = re.compile(r"^(?:[A-Z]|[IVXLC]{1,6})$")
# A paragraph's own number or label: "112.", "1.2", "27A.", "(a).", "iv.", "A."
_MARKER = re.compile(
    r"^\(?(?:\d{1,3}[A-Z]?(?:\.\d{1,3}[A-Z]?)*|[ivxlc]{1,6}|[A-Za-z])\)?\.?$"
)


def sentences(text: str) -> list[tuple[int, int]]:
    """``[start, end)`` of each sentence. A sentence ends at ``.``, ``?`` or ``!`` before a
    space and a capital or a quote, outside brackets, unless the dot ends an abbreviation,
    an initial (one letter, but not a part label as in ``Annex I.``), a ref segment
    (``FIDD.CO. Plan``) or a leading paragraph number (``112.``)."""
    out: list[tuple[int, int]] = []
    start = depth = 0
    n = len(text)
    for i, c in enumerate(text):
        if c in "([":
            depth += 1
        elif c in ")]":
            depth = max(0, depth - 1)
        elif c in ".?!" and depth == 0 and i + 2 < n and text[i + 1] == " ":
            nxt = text[i + 2]
            if not (nxt.isupper() or nxt == '"'):
                continue
            if c == ".":
                j = i
                while j > 0 and (text[j - 1].isalnum() or text[j - 1] == "."):
                    j -= 1
                word = text[j:i]
                if word.lower() in _ABBREV:
                    continue
                if len(word) == 1 and word.isalpha() and not _part_label(text, j, word):
                    continue  # an initial ("Shri A. Kumar")
                if "." in word or (j > 0 and text[j - 1] in "./"):
                    continue  # a ref segment or an initial run ("A.P.")
                if _MARKER.match(text[start : i + 1].strip()):
                    continue  # "112." or "(a)." opening the paragraph
            out.append((start, i + 1))
            start = i + 2
    if start < n and text[start:].strip():
        out.append((start, n))
    return [(a + (len(text[a:b]) - len(text[a:b].lstrip())), b) for a, b in out]


def _part_label(text: str, j: int, word: str) -> bool:
    """True if ``word``, at ``text[j:]``, labels a document part: "Annex I", "Part-C"."""
    if not _PART_LABEL.match(word) or j == 0 or text[j - 1] not in " -\u2013":
        return False
    before = text[: j - 1].rstrip().rsplit(None, 1)
    return bool(before) and before[-1].lower() in _PART


def sentence_at(text: str, pos: int) -> tuple[int, int]:
    for a, b in sentences(text):
        if a <= pos < b:
            return a, b
    return 0, len(text)


def page_parts(node_id: str) -> tuple[str, int] | None:
    parts = node_id.split(":")
    if len(parts) == 3 and parts[0] == "rbi" and parts[1] in ("md", "nt") and parts[2].isdigit():
        return parts[1], int(parts[2])
    return None


def repeal_span(text: str, a: int, b: int) -> tuple[int, int] | None:
    """Where the repeal sentence ``text[a:b]`` names what it repeals: after "existing", if it
    says so, and before "stand(s) repealed". A document named after the verb ("as
    communicated vide circular ...") is how the repeal was announced, not what it repeals."""
    m = _STAND_REPEALED.search(text, a, b)
    if m is None:
        return None
    e = _EXISTING.search(text, a, m.start())
    return (e.end() if e else a), m.start()


def repeal_object(text: str, a: int, b: int) -> tuple[int, int] | None:
    """``repeal_span``, also for the other wordings: before "is hereby repealed"."""
    span = repeal_span(text, a, b)
    if span is None:
        m = OTHER_REPEAL.search(text, a, b)
        span = (a, m.start()) if m else None
    return span


def superseded_span(text: str, a: int, b: int) -> tuple[int, int] | None:
    """Where the sentence ``text[a:b]`` names what its document supersedes: after "supersedes",
    or after "in supersession of" and before it issues the new text."""
    m = SUPERSEDE.search(text, a, b)
    if m is not None:
        return m.end(), b
    m = _IN_SUPERSESSION.search(text, a, b)
    if m is None:
        return None
    verb = _ISSUES.search(text, m.end(), b)
    return m.end(), verb.start() if verb else b


def in_effect(doc: Doc) -> date:
    return doc.effective or doc.issued


_AMENDED_UPTO = re.compile(rf"\(\s*as\s+amended\s+up\s?to\s+({DATE})\s*\)", re.IGNORECASE)


def wording_date(doc: Doc) -> date:
    """The date up to which the held wording has the amendments, as RBI states it: the title's
    "(Updated as on ...)", else the issue date, or an "(AS AMENDED UPTO October 1, 2002)" line
    at the top of an older page. An amendment in effect by then is taken to be in the wording;
    RBI's date is trusted for it."""
    dates = [doc.version_date]
    for p in doc.paragraphs[:6]:
        m = _AMENDED_UPTO.fullmatch(p.text.strip())
        if m is not None:
            dates.append(parse_date(m[1]))
    return max(dates)


def full_effect(doc: Doc) -> date:
    """The date from which ``doc`` binds everyone it addresses: ``in_effect``, or a later one
    it gives for some of them, or for compliance. A repeal in it is unsettled until then."""
    dates = [in_effect(doc)]
    for p in doc.paragraphs:
        if p.kind != "table_row":
            dates += [parse_date(m.group(1) or m.group(2)) for m in _BINDS_LATER.finditer(p.text)]
    return max(dates)


def repeal_clauses(snap) -> list[RepealClause]:
    """Repeal clauses that name no document: "the existing Directions, instructions, and
    guidelines relating to <subject> ... stand repealed". They are kept for owner review,
    since what they repeal must be read from the subject; they never become edges here. A
    clause that names what it repeals is a REPEALS edge instead."""
    return [c for doc in sorted(snap.docs, key=lambda d: d.doc_id) for c in doc_clauses(doc)]


def doc_clauses(doc: Doc) -> list[RepealClause]:
    """The repeal clauses of one document (see ``repeal_clauses``)."""
    out: list[RepealClause] = []
    own = set(doc_ref_keys(doc))
    for p in doc.paragraphs:
        if p.kind == "table_row":
            continue
        for a, b in sentences(p.text):
            span = repeal_span(p.text, a, b)
            if span is None or names_in(p, doc, own, *span):
                continue
            m = RELATING.search(p.text, a, b)
            if m is None:
                continue
            out.append(RepealClause(doc.doc_id, p.para_id, p.text[a:b],
                                    m.group("subject").strip()))
    return out


def deemed_in_force(doc: Doc) -> Paragraph | None:
    """The paragraph in which ``doc`` says the circulars it repeals were in force until it
    took effect, or None. The sentence reaches to ``in_effect(doc)`` and no later."""
    return next((p for p in doc.paragraphs if p.kind != "table_row"
                 and any(_DEEMED.search(p.text, a, b) for a, b in sentences(p.text))), None)


_WORD = re.compile(r"[a-z]{4,}")
_UPDATED = re.compile(r"\(updated as on [^)]*\)", re.IGNORECASE)
_COMMON = frozenset({"master", "direction", "directions", "reserve", "bank", "india"})


def same_title(a: str, b: str) -> bool:
    """True if two titles share at least 60% of the shorter one's words."""
    x, y = ({w for w in _WORD.findall(_UPDATED.sub("", t).lower())} - _COMMON for t in (a, b))
    return bool(x and y) and len(x & y) >= 0.6 * min(len(x), len(y))


def amendments_of(doc: Doc, docs: Iterable[Doc]) -> list[Doc]:
    """The held amendments that made ``doc``'s last update: dated on its ``version_date``,
    and named by their title as an amendment of it."""
    if doc.version_date == doc.issued:
        return []
    return [d for d in docs if d.doc_id != doc.doc_id and d.issued == doc.version_date
            and _AMENDMENT.search(d.title) and same_title(d.title, doc.title)]


_DAY_FIRST = re.compile(r"\s*(\d{2})([./-])(\d{2})\2(\d{4})\s*")


def is_date(text: str) -> bool:
    return re.fullmatch(rf"\s*{DATE}\s*\.?", text, re.IGNORECASE) is not None


def row_date(text: str) -> date | None:
    """A date cell of a list: "August 21, 2019", "December 31,1999", or day first as
    "14.06.2021" or "03-10-2022"."""
    m = _DAY_FIRST.fullmatch(text)
    try:
        if m is not None:
            return date(int(m.group(4)), int(m.group(3)), int(m.group(1)))
        text = re.sub(r",(?=\d)", ", ", text)
        return parse_date(text) if is_date(text) else None
    except ValueError:
        return None


def consolidated_lists(doc: Doc, partly: bool = False) -> list[tuple[Paragraph, list[Paragraph]]]:
    """Each "List of Circulars Consolidated" heading with its table's rows, header included.
    A list consolidated only in part leaves its circulars in force for the rest, so those are
    given only with ``partly``, and then alone."""
    paras, out = doc.paragraphs, []
    for i, head in enumerate(paras):
        if head.kind == "table_row" or not _CONSOLIDATED_HEADING.search(head.text):
            continue
        if (PARTLY.search(head.text) is not None) != partly:
            continue
        rows = []
        for p in paras[i + 1 :]:
            if p.kind != "table_row":
                break
            rows.append(p)
        if rows:
            out.append((head, rows))
    return out


_STRAY_SLASH = re.compile(r"(No\.)\s*/\s*(?=\d)", re.IGNORECASE)


def row_refs(p: Paragraph) -> list[tuple[int, int, str]]:
    """``find_ref_spans`` of a paragraph. In a table row where that finds nothing, a cell with
    a stray slash after "No." counts if it is one ref without the slash and its spaces:
    "DPSS. CO. AD. No. / 780/ 02.27.004 / 2010-11" (md12156)."""
    spans = find_ref_spans(p.text)
    at = 0
    for c in p.cells if not spans else ():
        ref = re.sub(r"\s+", "", _STRAY_SLASH.sub(r"\1", c))
        if (_STRAY_SLASH.search(c)
                and [s[:2] for s in find_ref_spans(ref)] == [(0, len(ref))]):
            spans.append((at, at + len(c), ref))
        at += len(c) + len(" | ")
    return spans


def names_in(p: Paragraph, doc: Doc, own: set[str], lo: int, hi: int) -> bool:
    """True if ``p.text[lo:hi]`` names another document by ref or by link."""
    if any(lo <= a and b <= hi and canonical_ref(r) not in own
           for a, b, r in find_ref_spans(p.text)):
        return True
    return any(lo <= ln.start and ln.end <= hi and page_parts(ln.target)
               and ln.target != doc.doc_id for ln in p.links)
