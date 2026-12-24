"""What has to be shown around a passage before anyone can judge it.

A rule quoted alone often says too little. "(2) 40 per cent of its capital to a single group"
needs the sentence it hangs from, and a table row needs the names of its columns. The model that
drafts a question and the owner who checks it are shown the same surroundings, from here.
"""

from __future__ import annotations

import re

from inforce.models import Doc, Paragraph

_UPDATED = re.compile(r"\s*\((?:updated|amended)\s+(?:as\s+on|up\s?to)\b[^)]*\)", re.IGNORECASE)
_FIRST = {"(1)", "(i)", "(a)", "(A)", "(I)"}
_STYLES = (("section", r"\d+[A-Z]{0,2}|\d+(?:\.\d+)+"), ("digit", r"\(\d+[A-Z]?\)"),
           ("roman", r"\([ivxl]+\)"), ("letter", r"\([a-z]{1,2}\)"), ("capital", r"\([A-Z]{1,4}\)"))


def title_of(doc: Doc) -> str:
    """The document's title without its "(Updated as on ...)" note."""
    return _UPDATED.sub("", doc.title).strip()


def where(p: Paragraph) -> str:
    """The chapter and section a paragraph stands under, in one line."""
    return " · ".join(x for x in (p.chapter, p.section) if x)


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
