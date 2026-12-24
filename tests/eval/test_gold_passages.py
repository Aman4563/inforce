"""What is shown around a passage (inforce.eval.passages), on invented documents."""

from datetime import date

import pytest

from inforce.eval import passages as P
from inforce.models import Doc, Paragraph


def doc(*blocks: tuple[str | None, str]) -> Doc:
    """``blocks`` are (number, text); number "#" makes a heading and "|" a table row."""
    out, at = [], 0
    for n, (number, text) in enumerate(blocks, 1):
        kind = {"#": "heading", "|": "table_row"}.get(number or "", "text")
        out.append(Paragraph(
            para_id=f"rbi:md:1/{n:04d}", doc_id="rbi:md:1", ordinal=n,
            number=None if kind != "text" else number, chapter="Chapter I", section=None, kind=kind,
            text=text, start=at, end=at + len(text),
            cells=text.split(" | ") if kind == "table_row" else []))
        at += len(text) + 1
    day = date(2025, 1, 1)
    return Doc(doc_id="rbi:md:1", kind="md", rbi_id=1, refs=[], issued=day, effective=day,
               title="Test Directions, 2025 (Updated as on May 05, 2025)", version_date=day,
               entity_types=["nbfc"], listed_status="current", parent_ids=[], paragraphs=out)


NESTED = doc(
    ("#", "A. Limits"), ("7", "7. The limits are as under:"), ("(1)", "(1) For a small entity,"),
    ("(i)", "(i) five units;"), ("(ii)", "(ii) six units."), ("(2)", "(2) For a large entity,"),
    ("(a)", "(a) nine units;"), ("(b)", "(b) ten units."), (None, "Provided that ten is enough."),
    ("8", "8. A plain rule."), ("#", "B. Other"), ("(1)", "(1) An orphan."))


def texts(d: Doc, n: int, **kw) -> list[str]:
    return [p.text for p in P.lead_in(d, d.paragraphs[n - 1], **kw)]


@pytest.mark.parametrize("n, expected", [
    (2, []),
    (3, ["7. The limits are as under:"]),
    (5, ["7. The limits are as under:", "(1) For a small entity,"]),
    (6, ["7. The limits are as under:"]),  # (2) hangs from 7, not from the (ii) before it
    (8, ["7. The limits are as under:", "(2) For a large entity,"]),
    (10, []),
    (12, []),  # nothing above it but a heading
])
def test_lead_in_climbs_the_numbering(n, expected):
    assert texts(NESTED, n) == expected


def test_an_unnumbered_paragraph_hangs_from_the_one_before_it():
    assert texts(NESTED, 9, depth=1) == ["(b) ten units."]


def test_the_letter_i_after_h_is_not_a_roman_one():
    d = doc(("3", "3. Any of these:"), *[(f"({c})", f"({c}) item {c}") for c in "abcdefghij"])
    assert texts(d, 10) == texts(d, 11) == ["3. Any of these:"]


TABLE = doc(
    ("4", "4. Provisions are kept as below:"), ("(1)", "(1) For projects:"),
    ("|", "(per cent)"), ("|", "Class | Building | Running"), ("|", "One | 1.25 | 1.00"),
    ("|", "Two | 1.00 | 0.75"), ("|", "Three | see note"))


def test_a_row_is_shown_with_its_columns_and_the_sentence_above_the_table():
    row = TABLE.paragraphs[5]
    assert P.table_header(TABLE, row).text == "Class | Building | Running"
    assert texts(TABLE, 6) == ["4. Provisions are kept as below:", "(1) For projects:"]


def test_no_header_where_the_cells_do_not_match_or_the_row_names_the_columns():
    assert P.table_header(TABLE, TABLE.paragraphs[6]) is None  # two cells under three columns
    assert P.table_header(TABLE, TABLE.paragraphs[3]) is None  # it is the header itself
    assert P.table_header(TABLE, TABLE.paragraphs[0]) is None  # not a table row
    bare = doc(("|", "One | 1 | 2"), ("|", "Two | 3 | 4"))
    assert P.table_header(bare, bare.paragraphs[1]) is None  # figures name no columns


def test_title_and_place():
    assert P.title_of(NESTED) == "Test Directions, 2025"
    assert P.where(NESTED.paragraphs[1]) == "Chapter I"
