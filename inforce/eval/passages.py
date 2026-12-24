"""What has to be shown around a passage before anyone can judge it.

A rule quoted alone often says too little. "(2) 40 per cent of its capital to a single group"
needs the sentence it hangs from, and a table row needs the names of its columns. Nor does it say
where it ends: a proviso, a note or a later sub-paragraph may take back part of it. So the model
that drafts a question, those that read the draft and the owner who checks it are shown the whole
rule, from here.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from inforce.models import Doc, Paragraph
from inforce.textnorm import find_normalized

_UPDATED = re.compile(r"\s*\((?:updated|amended)\s+(?:as\s+on|up\s?to)\b[^)]*\)", re.IGNORECASE)
_FIRST = {"(1)", "(i)", "(a)", "(A)", "(I)"}
_STYLES = (("section", r"\d+[A-Z]{0,2}|\d+(?:\.\d+)+"), ("digit", r"\(\d+[A-Z]?\)"),
           ("roman", r"\([ivxl]+\)"), ("letter", r"\([a-z]{1,2}\)"), ("capital", r"\([A-Z]{1,4}\)"))
# A section's number that was left in the text: "20.(1) Where", "7.The", and in a heading, often
# after the mark of a footnote, "30[17A. Loans".
_LEFT_IN = {"text": re.compile(r"\d{1,3}[A-Z]{0,2}\.(?:\d+\s+|\s?)[A-Z(]"),
            "heading": re.compile(r"\W*(?:\d{1,2}\W{1,2})?\d{1,4}\s?[A-Z]{0,2}[.\s]")}
# A heading that opens another part of the page: an annex, a form, a notification printed in it.
_PART = re.compile(r"\W*(?:annex|appendix|(?:(?:first|second|third|fourth|fifth|sixth)\s+)?schedule\b"
                   r"|chapter\b|part\b|form\b|list\s+of\b|notification\s+no"
                   r"|reserve\s+bank\s+of\s+india\b)", re.IGNORECASE)
_LETTERED = re.compile(r"\W*([A-Z])\.\s")


def title_of(doc: Doc) -> str:
    """The document's title without its "(Updated as on ...)" note."""
    return _UPDATED.sub("", doc.title).strip()


def where(p: Paragraph) -> str:
    """The chapter and section a paragraph stands under, in one line."""
    return " · ".join(x for x in (p.chapter, p.section) if x)


def paragraph(pid: str, docs: Mapping[str, Doc]) -> tuple[Doc, Paragraph]:
    """The paragraph with the id ``pid`` and its document. ``KeyError`` when it is not held."""
    doc = docs[pid.rsplit("/", 1)[0]]
    p = next((p for p in doc.paragraphs if p.para_id == pid), None)
    if p is None:
        raise KeyError(pid)
    return doc, p


def _style(number: str | None) -> str | None:
    return next((name for name, rx in _STYLES if number and re.fullmatch(rx, number)), None)


def _style_at(ps: list[Paragraph], i: int) -> str | None:
    """The style of paragraph ``i``'s number. "(i)", "(l)", "(v)" and "(x)" are letters or Roman
    numerals, and only the numbers around them can tell which."""
    style, number = _style(ps[i].number), ps[i].number
    if style != "roman" or len(number) != 3:
        return style
    before = f"({chr(ord(number[1]) - 1)})"
    if number == "(i)":
        if i == 0 or ps[i - 1].number != before:
            return "roman"
        after = next((p.number for p in ps[i + 1 :] if p.number in ("(ii)", "(j)")), None)
        return "letter" if after == "(j)" else "roman"
    roman = {"(v)": "(iv)", "(x)": "(ix)", "(l)": "(xlix)"}[number]
    prior = next((p.number for p in reversed(ps[:i]) if p.number in (before, roman)), None)
    return "letter" if prior == before else "roman"


def _parent(doc: Doc, i: int) -> int | None:
    """The index of the paragraph that paragraph ``i`` hangs from: for "(3)", the one just before
    its "(1)"; for an unnumbered paragraph, the one before it. None for a numbered section."""
    ps = doc.paragraphs
    style = _style_at(ps, i)
    if style == "section":
        return None
    j = i
    if style is not None:
        while ps[j].number not in _FIRST or (ps[j].number == "(i)" and style == "letter"):
            j -= 1
            while j >= 0 and ps[j].kind != "heading" and _style_at(ps, j) not in (style, "section"):
                j -= 1
            if j < 0 or ps[j].kind == "heading":
                return None
            if _style_at(ps, j) == "section":
                return j
    if j == 0 or ps[j - 1].kind == "heading":
        return None
    return j - 1


def _table_start(doc: Doc, i: int) -> int:
    while i > 0 and doc.paragraphs[i - 1].kind == "table_row":
        i -= 1
    return i


def lead_in(doc: Doc, p: Paragraph, depth: int = 2) -> list[Paragraph]:
    """The sentences ``p`` hangs from, outermost first, at most ``depth`` of them."""
    ps = doc.paragraphs
    i = next(k for k, x in enumerate(ps) if x.para_id == p.para_id)
    out: list[Paragraph] = []
    if p.kind == "table_row":
        i = _table_start(doc, i) - 1
        if i < 0 or ps[i].kind == "heading":
            return []
        out.append(ps[i])
    while len(out) < depth:
        up = _parent(doc, i)
        if up is None or ps[up].kind != "text":
            break
        out.append(ps[up])
        i = up
    return out[::-1]


def _opens(ps: list[Paragraph], i: int) -> bool:
    """Whether paragraph ``i`` has the number of a section."""
    left_in = _LEFT_IN.get(ps[i].kind) if ps[i].number is None else None
    return _style_at(ps, i) == "section" or bool(left_in and left_in.match(ps[i].text))


def _closes(ps: list[Paragraph], start: int, i: int) -> bool:
    """Whether the rule that starts at ``start`` ends before paragraph ``i``: at the next section's
    number, or at a heading of a higher level. That one opens another part of the page, or goes on
    with letters that began above the rule ("A. Limits", "B. Other"). Any other heading stands
    inside the rule."""
    if _opens(ps, i):
        return True
    if ps[i].kind != "heading":
        return False
    letter = _LETTERED.match(ps[i].text)
    return bool(_PART.match(ps[i].text)) or bool(letter and letter[1] != "A" and not any(
        x.kind == "heading" and _LETTERED.match(x.text) for x in ps[start:i]))


def _rule(ps: list[Paragraph], i: int) -> tuple[int, int]:
    """Where the rule that paragraph ``i`` is part of starts and ends. It starts with the paragraph
    or heading that has its number; under no number, it is what stands between two headings."""
    start = next((k for k in range(i, -1, -1) if _opens(ps, k)), None)
    if start is not None:
        end = next((k for k in range(start + 1, len(ps)) if _closes(ps, start, k)), len(ps))
        if i < end:
            while end > i + 1 and ps[end - 1].kind == "heading":  # it belongs to what comes next
                end -= 1
            return start, end
    start, end = i, i + 1
    while start > 0 and ps[start - 1].kind != "heading":
        start -= 1
    while end < len(ps) and ps[end].kind != "heading" and not _opens(ps, end):
        end += 1
    return start, end


def rule_around(doc: Doc, p: Paragraph) -> tuple[list[Paragraph], list[Paragraph]]:
    """The rest of the rule that ``p`` is part of: its paragraphs before ``p`` and those after it. A
    rule runs from a section's number to the next one. A heading alone does not end it: notes,
    explanations and exceptions often have one. A heading right above the rule is left to ``where``.
    An exception in another rule, which names this one by its number, is not found here."""
    ps = doc.paragraphs
    i = next(k for k, x in enumerate(ps) if x.para_id == p.para_id)
    start, end = _rule(ps, i)
    while start < i and ps[start].kind == "heading":
        start += 1
    return ps[start:i], ps[i + 1 : end]


def rule_start(doc: Doc, p: Paragraph) -> Paragraph:
    """The first paragraph of the rule that ``p`` is part of, its number, by which it is known."""
    ps = doc.paragraphs
    return ps[_rule(ps, next(k for k, x in enumerate(ps) if x.para_id == p.para_id))[0]]


def _names_columns(cells: list[str]) -> bool:
    named = [c for c in cells if re.search(r"[A-Za-z]{2}", c)]
    figures = [c for c in cells if re.fullmatch(r"[\d.,%\s₹-]+", c.strip() or "-") and c.strip()]
    return len(named) >= 2 and not figures


def table_header(doc: Doc, p: Paragraph) -> Paragraph | None:
    """The row that names the columns of the table row ``p``: one of the table's top two rows,
    with as many cells as ``p`` and no figures. None when there is none, or ``p`` is that row."""
    if p.kind != "table_row":
        return None
    i = next(k for k, x in enumerate(doc.paragraphs) if x.para_id == p.para_id)
    start = _table_start(doc, i)
    for row in doc.paragraphs[start : min(start + 2, i)]:
        if len(row.cells) == len(p.cells) and _names_columns(row.cells):
            return row
    return None


def _flat(text: str) -> str:
    return " ".join(text.split())


def surroundings(doc: Doc, p: Paragraph, quote: str, *, whole: bool = True) -> dict[str, Any]:
    """The passage ``quote`` of ``p`` as a model is given it: its document and section, the text
    itself, or the table row with each cell under its column's name, and the rest of its rule
    ``before`` and ``after`` it. Not ``whole``, only the sentences it hangs from are before it, and
    nothing is after it."""
    out: dict[str, Any] = {"document": title_of(doc)}
    if where(p):
        out["section"] = where(p)
    header = table_header(doc, p)
    above, below = rule_around(doc, p) if whole else (lead_in(doc, p), [])
    before = [_flat(x.text) for x in above if x is not header]
    after = [_flat(x.text) for x in below]
    if whole and (spans := find_normalized(quote, p.text)):  # the passage may be part of a paragraph
        before += [_flat(p.text[: spans[0][0]])]
        after = [_flat(p.text[spans[-1][1] :]), *after]
    if before := [x for x in before if x]:
        out["before"] = before
    if header is None:
        out["passage"] = _flat(quote)
    else:
        row: dict[str, str] = {}
        for name, value in zip(header.cells, p.cells, strict=True):
            name = _flat(name)
            row[f"{name} ({len(row) + 1})" if name in row else name] = _flat(value)
        out["row"] = row
    if after := [x for x in after if x]:
        out["after"] = after
    return out
