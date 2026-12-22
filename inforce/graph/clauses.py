"""Sentences, and the repeal clauses among them: shared by the extractors and the verifier."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from inforce.graph.stubs import doc_ref_keys
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, Paragraph
from inforce.refs import canonical_ref, find_ref_spans

_STAND_REPEALED = re.compile(r"\bstands?\s+repealed\b", re.IGNORECASE)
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
# The passive form with this document as the superseder: "Following guidelines and circulars
# ... have been superseded by these Directions:" (md12616 section 9). The documents are in
# the table that follows, so the sentence is reported, never made an edge.
SUPERSEDED_BY_THIS = re.compile(
    r"\b(?:is|are|was|were|has|have|had|stands?)\s+(?:been\s+)?(?:hereby\s+)?superseded\s+by"
    r"\s+(?:these|this|the\s+present)\b",
    re.IGNORECASE,
)
_CONSOLIDATED_HEADING = re.compile(r"\blist\s+of\b.*\bconsolidated\b", re.IGNORECASE)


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


def in_effect(doc: Doc) -> date:
    return doc.effective or doc.issued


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


def consolidated_lists(doc: Doc) -> list[list[Paragraph]]:
    """The table rows, header included, under each "List of Circulars Consolidated" heading."""
    paras, out = doc.paragraphs, []
    for i, head in enumerate(paras):
        if head.kind == "table_row" or not _CONSOLIDATED_HEADING.search(head.text):
            continue
        rows = []
        for p in paras[i + 1 :]:
            if p.kind != "table_row":
                break
            rows.append(p)
        if rows:
            out.append(rows)
    return out


def names_in(p: Paragraph, doc: Doc, own: set[str], lo: int, hi: int) -> bool:
    """True if ``p.text[lo:hi]`` names another document by ref or by link."""
    if any(lo <= a and b <= hi and canonical_ref(r) not in own
           for a, b, r in find_ref_spans(p.text)):
        return True
    return any(lo <= ln.start and ln.end <= hi and page_parts(ln.target)
               and ln.target != doc.doc_id for ln in p.links)
