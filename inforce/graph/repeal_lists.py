"""Lists of repealed circulars inside a document: "the following circulars ... stand repealed".

Several Directions end their repeal chapter with such a list:

- a sentence that says "the following" circulars (guidelines, directions) "stand(s)
  repealed" or "are hereby repealed" (md13374, md13502, md13526, md13760, md13761, md13762:
  "... the instructions/guidelines contained in the following circulars ... stand
  repealed.");
- then the circulars, as the table that follows the paragraph (a header row, then a row per
  circular), or as lettered paragraphs ("a. A.P. (DIR Series) Circular No. 17 dated ...",
  md12896).

``repeal_lists(doc)`` finds them; the extractor turns each listed circular into a REPEALS
edge (inforce.graph.extract), and the verifier accepts a REPEALS quote that is a row of such
a list (inforce.graph.verify). A list whose sentence makes an exception ("are hereby
repealed except for an existing PA - CB which had applied ...", md12896) is ``conditional``:
the repeal does not hold for everyone, so it is reported for review and never asserted.

A repeal can also cover only part of a document. n12620's "The following circular/paragraph
stands repealed" lists two circulars and "Paragraph 60 and Annex XVII of the Master
Direction ... Scale Based Regulation) Directions, 2023": the Direction itself stayed in
force. ``partial_scope`` finds such a scope in a row, ``intro_scope`` in the sentence that
opens a list, and ``RepealList.scope`` puts the two together. A scoped row is reported and
never becomes a repeal of the whole document. The rule prefers a report to a wrong repeal:
a row that only looks scoped is reported too.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from inforce.models import Doc, Paragraph, Stub
from inforce.refs import find_ref_spans

# "following" and the repeal verb in one clause: no sentence or clause end between them.
FOLLOWING_REPEALED = re.compile(
    r"\bfollowing\b[^.:;]*?\b(?:stands?|are|is)\s+(?:hereby\s+)?repealed\b", re.IGNORECASE
)
# An exception to the repeal in the same sentence, before or after the verb.
_EXCEPT = re.compile(
    r"\b(?:except|save|excluding|other\s+than|to\s+the\s+extent|in\s+so\s+far\s+as|insofar\s+as)\b",
    re.IGNORECASE,
)

# A part of a document, and the labels that name one ("60", "2.1", "4(b)", "XVII", "A").
_UNIT = (
    r"(?:(?i:sub-?\s?)?(?i:paragraphs?|paras?|annexures?|annex(?:es)?|appendix|appendices|clauses?"
    r"|chapters?|sections?|schedules?|parts?|items?|points?|footnotes?|provisos?|regulation"
    r"|articles?|tables?|entry|entries))"
)
_LABEL = (
    r"(?:(?i:nos?\.?)\s*)?"
    r"(?:\d{1,3}[A-Z]{0,2}(?:\.\d{1,3}[A-Z]?)*(?:\s?\(\w{1,5}\))*|\(\w{1,5}\)|[IVXLC]{1,7}|[A-Z])"
    r"(?![\w/])"
)
_JOIN = r"\s*(?:,|&|/|-|\band\b|\bor\b|\bto\b)\s*(?:and\s+)?"
_SCOPED = re.compile(rf"\b{_UNIT}\.?\s*-?\s*{_LABEL}(?:{_JOIN}(?:{_UNIT}\s+)?{_LABEL})*")
_DOC_WORD = r"(?:circulars?|directions?|instructions?|guidelines?|notifications?)"
# "Annex to the circular", "Chapter on KYC of the Master Direction": a part with no label,
# opening a cell.
_UNLABELLED = re.compile(
    rf"^\W*(?:the\s+)?({_UNIT})\s+(?:of|to|in|on|from|contained)\b(?=.*\b(?i:{_DOC_WORD})\b)"
)
# "Section 45QB of RBI Act" is a statute's section, not a part of the listed document, and
# "paragraph 3 of these Directions" is the repealing document's own.
_NOT_THE_TARGET = re.compile(
    r"\s+(?:of|in|to|under)\s+(?:(?:these|this)\b|(?:the\s+)?(?:[\w&(),.'-]+\s+){0,8}?"
    r"(?:Act|Rules|Code)\b)"
)
# "Amendments to paragraph 7.9" is the subject of an amending circular, listed whole.
_AMENDING = re.compile(r"\bamendments?\s+(?:to|of|in)\s+(?:the\s+)?$", re.IGNORECASE)
# The parts are what the sentence lists: "Paragraph 5 of the following circulars", "the
# following paragraphs of the Master Direction". "The following circular/paragraph" lists
# circulars too, so there each row says which it is.
_OF_FOLLOWING = re.compile(
    rf"\b({_UNIT}(?:\s*{_LABEL}(?:{_JOIN}(?:{_UNIT}\s+)?{_LABEL})*)?)\s+"
    r"(?i:of|in|to|from|under|contained\s+in)\s+(?i:(?:each\s+of\s+)?the\s+)?(?i:following)\b"
)
_FOLLOWING_PARTS = re.compile(rf"\b(?i:following)\s+(?:[\w-]+\s+){{0,2}}?({_UNIT})(?![\w])")
# A lettered item's own label ("a", "(b)", "iv"), as the parser reads a paragraph number.
_LETTERED = re.compile(r"^\(?(?:[a-z]|[ivx]{1,5})\)?$")


@dataclass(frozen=True)
class RepealList:
    """A "following ... repealed" sentence and the circulars listed after it.

    ``intro`` is the paragraph holding the sentence, ``sentence`` the sentence's text as it
    stands in ``intro.text``. ``header`` is the table's header row, if it has one, and
    ``items`` the rows or lettered paragraphs, one per listed circular.
    """

    intro: Paragraph
    sentence: str
    items: list[Paragraph]
    header: Paragraph | None = None
    conditional: bool = False
    kind: str = "table"  # or "lettered"
    item_ids: frozenset[str] = field(default_factory=frozenset)

    def scope(self, item: Paragraph) -> str | None:
        """The part of a document that ``item`` repeals, if it is not the whole one."""
        return intro_scope(self.sentence) or item_scope(item)


def partial_scope(text: str) -> str | None:
    """The part of a document ``text`` names ("Paragraph 60 and Annex XVII"), or None if it
    names none. A statute's section does not count, nor a part of "these Directions", nor the
    paragraph an amending circular's title says it amends."""
    for m in _SCOPED.finditer(text):
        if not _NOT_THE_TARGET.match(text, m.end()) and not _AMENDING.search(text[:m.start()]):
            return m.group(0)
    m = _UNLABELLED.match(text)
    return m.group(1) if m else None


def item_scope(p: Paragraph) -> str | None:
    """``partial_scope`` of a list item: of any cell of a row, or of a lettered paragraph
    without its own label."""
    texts = p.cells or [re.sub(r"^\(?\w{1,5}[.)]\s+", "", p.text)]
    return next((x for x in map(partial_scope, texts) if x is not None), None)


def intro_scope(sentence: str) -> str | None:
    """The part of a document that every item of a list is, by the sentence opening it."""
    m = _OF_FOLLOWING.search(sentence)
    if m is not None:
        return m.group(1)
    m = _FOLLOWING_PARTS.search(sentence)
    if m is not None and not re.search(_DOC_WORD, m.group(0), re.IGNORECASE):
        return m.group(1)
    for m in _SCOPED.finditer(sentence):
        if (re.match(rf"\s+(?:of|to|in)\s.*?{_DOC_WORD}", sentence[m.end():], re.IGNORECASE)
                and not _NOT_THE_TARGET.match(sentence, m.end())):
            return m.group(0)
    return None


def repeal_exception(sentence: str) -> str | None:
    """The word that makes an exception to a repeal sentence, or None."""
    m = _EXCEPT.search(sentence)
    return m.group(0) if m else None


# "Notification No. DNBS.134/CGM(VSNM)-2000", "Notification No.DNBS.(PD).219/CGM (US)-2011"
_NOTIFICATION = re.compile(
    r"\bNotification\s*(?:No\.?)?\s*[A-Z][A-Z.() ]*?(\d+)\s*/", re.IGNORECASE
)
_NOTIFICATION_HEADING = re.compile(rf"\W*{_NOTIFICATION.pattern}.{{0,40}}\bdated\b", re.IGNORECASE)
_HEADING_MAX = 140  # characters; longer text only mentions a notification


def bundle_scope(row: str, doc: Doc | None, stub: Stub | None) -> str | None:
    """What a repeal-list row names, if that is one notification of a page holding several:
    page 224 is "Notification Nos. 134-140", and a list repeals No. 134. The page is one
    node, so the row says nothing about all of it. A page we do not hold shows this only
    when RBI's lists know it by another notification. A row that names a circular repeals
    the circular with the notifications enclosed in it."""
    m = _NOTIFICATION.search(row)
    if m is None:
        return None
    if doc is not None:
        heads = (_NOTIFICATION_HEADING.match(p.text) for p in doc.paragraphs
                 if len(p.text) <= _HEADING_MAX)
        several = len({h.group(1) for h in heads if h}) > 1
    else:
        known = _NOTIFICATION.search(stub.ref) if stub is not None and stub.ref else None
        several = known is not None and known.group(1) != m.group(1)
    return f"Notification {m.group(1)} on a page of several" if several else None


def _sentence_around(text: str, start: int, end: int) -> str:
    """The sentence of ``text`` that holds ``[start, end)``: from after the previous ". "
    to the next "." or ":" that ends a sentence (or the end of the text)."""
    lo = text.rfind(". ", 0, start)
    lo = 0 if lo == -1 else lo + 2
    m = re.compile(r"[.:](?=\s|$)").search(text, end)
    hi = m.end() if m else len(text)
    return text[lo:hi].strip()


def _names_something(p: Paragraph) -> bool:
    return bool(find_ref_spans(p.text)) or bool(p.links)


def repeal_lists(doc: Doc) -> list[RepealList]:
    """Every "following ... repealed" list of ``doc``, in order (see the module docstring).

    The table shape is the run of table rows right after the sentence's paragraph; its first
    row is a header when it names no circular (no ref and no link). The lettered shape is
    the run of text paragraphs right after it whose number is a letter or a small roman
    numeral. A sentence followed by neither lists nothing here.
    """
    out: list[RepealList] = []
    paras = doc.paragraphs
    for i, p in enumerate(paras):
        if p.kind == "table_row":
            continue
        m = FOLLOWING_REPEALED.search(p.text)
        if m is None:
            continue
        sentence = _sentence_around(p.text, m.start(), m.end())
        conditional = repeal_exception(sentence) is not None
        j = i + 1
        items: list[Paragraph] = []
        header = None
        kind = "table"
        if j < len(paras) and paras[j].kind == "table_row":
            while j < len(paras) and paras[j].kind == "table_row":
                items.append(paras[j])
                j += 1
            if items and not _names_something(items[0]):
                header, items = items[0], items[1:]
        else:
            kind = "lettered"
            while (j < len(paras) and paras[j].kind == "text" and paras[j].number
                   and _LETTERED.match(paras[j].number)):
                items.append(paras[j])
                j += 1
        if not items:
            continue
        out.append(RepealList(p, sentence, items, header, conditional, kind,
                              frozenset(x.para_id for x in items)))
    return out
