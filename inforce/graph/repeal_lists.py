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
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from inforce.models import Doc, Paragraph
from inforce.refs import find_ref_spans

# "following" and the repeal verb in one clause: no sentence or clause end between them.
FOLLOWING_REPEALED = re.compile(
    r"\bfollowing\b[^.:;]*?\b(?:stands?|are|is)\s+(?:hereby\s+)?repealed\b", re.IGNORECASE
)
# An exception to the repeal in the same sentence, after the verb.
_EXCEPT = re.compile(r"\brepealed\b[^.]*?\b(?:except|save)\b", re.IGNORECASE)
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
        conditional = _EXCEPT.search(sentence) is not None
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
