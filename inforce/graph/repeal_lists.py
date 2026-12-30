"""Lists of repealed circulars inside a document: "the following circulars ... stand repealed".

Several Directions end their repeal chapter with such a list:

- a sentence that says "the following" circulars (guidelines, directions) "stand(s)
  repealed" or "are hereby repealed" (md13374, md13502, md13526, md13760, md13761, md13762:
  "... the instructions/guidelines contained in the following circulars ... stand
  repealed.");
- then the circulars, as the table that follows the paragraph (a header row, then a row per
  circular), or as lettered paragraphs ("a. A.P. (DIR Series) Circular No. 17 dated ...",
  md12896).

The list can also stand in an annex, or under "The list of circulars / directions that are
repealed are listed below" (md13751). The heading over its table then says "List of circulars
[to be] repealed", and a paragraph of the text repeals "the circulars mentioned in the Annex -
III" (n12848), "listed in Annexure-2" (md12898). That sentence is the list's: its exception
("Save as provided herein, circulars listed in Annexure-3 stands repealed", md12896) holds
for every row. An annex of circulars "to be repealed" that no sentence repeals is in doubt.

The verb has variants: "stand subsumed in these Directions and repealed" (md13752) is a
repeal. ``superseded_lists(doc)`` reads the same kind of table under "the following ... have
been superseded by these Directions" (md12616).

``repeal_lists(doc)`` finds them; the extractor turns each listed circular into a REPEALS
edge (inforce.graph.extract), and the verifier accepts a REPEALS quote that is a row of such
a list (inforce.graph.verify). A list whose sentence makes an exception ("are hereby
repealed except for an existing PA - CB which had applied ...", md12896) is ``conditional``:
the repeal does not hold for everyone, so it is reported for review and its rows become
MAY_REPEAL edges, which leave a circular's status unknown, never REPEALS.

A repeal can also cover only part of a document. n12620's "The following circular/paragraph
stands repealed" lists two circulars and "Paragraph 60 and Annex XVII of the Master
Direction ... Scale Based Regulation) Directions, 2023": the Direction itself stayed in
force. ``partial_scope`` finds such a scope in a row, ``intro_scope`` in the sentence that
opens a list, and ``RepealList.scope`` puts the two together. A scoped row is reported and
never becomes a repeal of the whole document. The rule prefers a report to a wrong repeal:
a row that only looks scoped is reported too. What it does to the document is an amendment, so
the extractor gives it an AMENDS edge (``ENDS_PART``), and ``ended_part`` says what ends.
"""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12896

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from inforce.graph.clauses import (
    STANDS_REPEALED,
    SUPERSEDED_BY_THIS,
    in_effect,
    row_date,
    sentences,
)
from inforce.ingest.rbi_pages import DATE
from inforce.models import Doc, Paragraph
from inforce.refs import find_ref_spans

# "following" and the repeal verb in one clause: no sentence or clause end between them.
FOLLOWING_REPEALED = re.compile(
    rf"\bfollowing\b[^.:;]*?\b(?:{STANDS_REPEALED}|(?:stands?|are|is)\s+(?:hereby\s+)?repealed)\b",
    re.IGNORECASE,
)
# "Following guidelines and circulars ... have been superseded by these Directions:"
_FOLLOWING = re.compile(r"\bfollowing\b", re.IGNORECASE)
# The heading or sentence right over a table: "List of circulars repealed with the issuance of
# this Master Direction", "The list of circulars / directions that are repealed are listed below".
_LIST_OF_REPEALED = re.compile(
    r"\blist\s+of\s+(?:the\s+)?circulars\b[^.;]*?\brepealed\b", re.IGNORECASE
)
_TO_BE = re.compile(r"\bto\s+be\s+repealed\b", re.IGNORECASE)
_ANNEX_LABEL = re.compile(
    r"\b(?:Annex(?:ure)?|Appendix)\b(?:\s*-?\s*(\d{1,2}|[IVX]{1,5}|[A-Z])\b)?", re.IGNORECASE
)
# An exception to the repeal in the same sentence, before or after the verb. "List of Circulars
# or part thereof repealed" (nt:10622) does not say which rows are repealed in part.
_EXCEPT = re.compile(
    r"\b(?:except|save|excluding|other\s+than|to\s+the\s+extent|in\s+so\s+far\s+as|insofar\s+as"
    r"|or\s+parts?\s+thereof|with\s+the\s+exception\s+of|excepting|barring|unless"
    r"|only\s+(?:for|in\s+relation\s+to|in\s+respect\s+of)|apart\s+from|subject\s+to"
    r"|with\s+the\s+exclusion\s+of|not\s+including|provided\s+that"
    # "but paragraph 4 shall continue to apply", "however, para 4 will remain in force"
    r"|(?:but|however|though|although|while|whereas)\b[^.;]*?\b(?:continues?|remains?)"
    # "one year from the date of issue", "on the expiry of 90 days from the date of ..."
    r"|(?:days?|weeks?|months?|years?)\s+(?:from|after)\s+the\s+date"
    r"|(?:on|upon|after)\s+(?:the\s+)?expiry\s+of)\b",
    re.IGNORECASE,
)
_OR_PART = re.compile(r"\bor\s+parts?\s+thereof\b", re.IGNORECASE)
# A date of the sentence's own: "stand repealed with effect from April 1, 2027".
_FROM_DATE = re.compile(
    r"\b(?:with\s+effect\s+from|w\.?\s?e\.?\s?f\.?|effective(?:\s+from)?|from|after|on|until|till)"
    rf"\s+(?:the\s+)?({DATE}|\d{{2}}[./-]\d{{2}}[./-]\d{{4}})",
    re.IGNORECASE,
)
# An endnote on a change: "xxiii Amended vide Circular dated March 07, 2024".
_CHANGE_NOTE = re.compile(
    r"\W*(\d{1,3}|[ivxlc]{1,7})\W*\s*(?:amended|inserted|added|substituted|modified|updated)\b",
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
ENDS_PART = "repeals_part"  # the extractor of such an edge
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
    openers: frozenset[tuple[str, str]] = frozenset()  # (para_id, sentence) that introduce it
    amended: bool = False  # an endnote says the section holding the list was amended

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


def ended_part(row: str) -> str | None:
    """``partial_scope`` of a row, as a sentence can say it: "paragraph 60 and Annex XVII"."""
    scope = partial_scope(row)
    return None if scope is None else re.sub(r"\bPara", "para", scope)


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


def repeal_exception(sentence: str, start: date) -> str | None:
    """The words that limit a repeal sentence: an exception ("except", "save", "unless"), or
    a date of its own after ``start``, the day its document takes effect. None if neither."""
    m = _EXCEPT.search(sentence)
    if m is not None:
        return m.group(0)
    return next((m.group(0) for m in _FROM_DATE.finditer(sentence)
                 if (day := row_date(m.group(1))) is not None and day > start), None)


def only_or_part(sentence: str, start: date) -> bool:
    """Whether all that limits a repeal sentence is "or part thereof": it ends what it lists on its day, some of it
    only in part, and doesn't say which."""
    rest = _OR_PART.sub("", sentence)
    return rest != sentence and repeal_exception(rest, start) is None


# "Notification No. DNBS.134/CGM(VSNM)-2000", "Notification No.DNBS.(PD).219/CGM (US)-2011"
_NOTIFICATION = re.compile(
    r"\bNotification\s*(?:No\.?)?\s*[A-Z][A-Z.() ]*?(\d+)\s*/", re.IGNORECASE
)
_NOTIFICATION_HEADING = re.compile(rf"\W*{_NOTIFICATION.pattern}.{{0,40}}\bdated\b", re.IGNORECASE)
_HEADING_MAX = 140  # characters; longer text only mentions a notification


def bundle_scope(row: str, doc: Doc | None) -> str | None:
    """What a repeal-list row names, if that is one notification of a page (``doc``, or
    None if we do not hold it) that may hold several: page 224 is "Notification Nos.
    134-140", and a list repeals No. 134. The page is one node, so the row does not repeal
    all of it. A page we do not hold cannot be checked, so it is not taken as the
    notification's own unless the row gives a full reference. A row that names a circular
    repeals the circular with the notifications enclosed in it."""
    m = _NOTIFICATION.search(row)
    if m is None:
        return None
    if doc is None:
        return None if find_ref_spans(row) else (
            f"Notification {m.group(1)} on a page we do not hold")
    heads = (_NOTIFICATION_HEADING.match(p.text) for p in doc.paragraphs
             if len(p.text) <= _HEADING_MAX)
    several = len({h.group(1) for h in heads if h}) > 1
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


def _table_after(paras: list[Paragraph], i: int) -> tuple[Paragraph | None, list[Paragraph]]:
    """The header row, if any, and the rows of the table right after ``paras[i]``."""
    j = i + 1
    while j < len(paras) and paras[j].kind == "table_row":
        j += 1
    rows = paras[i + 1 : j]
    if rows and not _names_something(rows[0]):
        return rows[0], rows[1:]
    return None, rows


def _amended_near(doc: Doc, i: int, items: list[Paragraph]) -> bool:
    """True if the mark of an endnote on a change stands on the list, on the sentence at
    ``paras[i]`` or on the heading over it. Marks are glued to the text they stand on
    ("xxiii34. Repeal"), so a number is read as one only at the end of a piece of text."""
    marks = {m.group(1) for p in doc.paragraphs if p.kind != "table_row"
             and (m := _CHANGE_NOTE.match(p.text))}
    if not marks:
        return False
    paras = doc.paragraphs
    head = next((p for p in reversed(paras[max(0, i - 3) : i]) if p.kind == "heading"), None)
    texts = [paras[i].text, *([head.text] if head else [])]
    texts += [c for p in items for c in (p.cells or [p.text])]
    return any(re.match(rf"{m}(?=\d|\()", t) if m.isalpha()
               else re.search(rf"(?<=[A-Za-z.:)]){m}$", t.strip())
               for m in marks for t in texts)


def _annexed_list(doc: Doc, i: int) -> RepealList | None:
    """The list under ``paras[i]``, if that is a "list of circulars ... repealed"."""
    paras, start = doc.paragraphs, in_effect(doc)
    head = paras[i]
    if _LIST_OF_REPEALED.search(head.text) is None:
        return None
    header, items = _table_after(paras, i)
    if not items:
        return None
    # the annex is named by the heading itself, or by one just above it; one with no label
    # ("Appendix", nt:12704) has the label ""
    label = next(((m.group(1) or "").upper() for p in reversed(paras[max(0, i - 3) : i + 1])
                  if (m := _ANNEX_LABEL.search(p.text)) and p.kind == "heading"), None)
    stated = [(p, p.text[a:b]) for p in paras[:i] if label is not None and p.kind != "table_row"
              for a, b in sentences(p.text)
              if "repealed" in p.text[a:b].lower() and _TO_BE.search(p.text, a, b) is None
              and label in {x.upper() for x in _ANNEX_LABEL.findall(p.text[a:b])}]
    intro = stated[0][0] if stated else head
    # an exception in the heading counts too, so the heading is then part of the sentence
    said = [t for _, t in stated]
    if not said or repeal_exception(head.text, start) is not None:
        said.append(head.text)
    sentence = " ".join(said)
    conditional = (repeal_exception(sentence, start) is not None
                   or (not stated and _TO_BE.search(head.text) is not None))
    openers = {(p.para_id, t) for p, t in stated}
    openers |= {(head.para_id, head.text[a:b]) for a, b in sentences(head.text)}
    return RepealList(intro, sentence, items, header, conditional, "table",
                      frozenset(x.para_id for x in items), frozenset(openers),
                      _amended_near(doc, i, items))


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
            annexed = _annexed_list(doc, i)
            if annexed is not None:
                out.append(annexed)
            continue
        sentence = _sentence_around(p.text, m.start(), m.end())
        conditional = repeal_exception(sentence, in_effect(doc)) is not None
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
                              frozenset(x.para_id for x in items),
                              amended=_amended_near(doc, i, items)))
    return out


def superseded_lists(doc: Doc) -> list[RepealList]:
    """The tables of circulars "superseded by these Directions": the same shape as a table of
    repealed ones, under a sentence that says "following" and that this document supersedes."""
    out: list[RepealList] = []
    for i, p in enumerate(doc.paragraphs):
        if p.kind == "table_row":
            continue
        m = SUPERSEDED_BY_THIS.search(p.text)
        if m is None:
            continue
        sentence = _sentence_around(p.text, m.start(), m.end())
        header, items = _table_after(doc.paragraphs, i)
        if items and _FOLLOWING.search(sentence):
            out.append(RepealList(
                p, sentence, items, header,
                repeal_exception(sentence, in_effect(doc)) is not None, "table",
                frozenset(x.para_id for x in items), frozenset({(p.para_id, sentence)})))
    return out
