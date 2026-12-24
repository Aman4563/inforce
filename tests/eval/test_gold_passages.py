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


def whole(d: Doc, n: int) -> tuple[list[str], list[str]]:
    before, after = P.rule_around(d, d.paragraphs[n - 1])
    return [p.text for p in before], [p.text for p in after]


def test_a_rule_runs_from_its_number_to_the_next_one():
    seven = [p.text for p in NESTED.paragraphs[1:9]]
    for n in range(2, 10):
        assert whole(NESTED, n) == (seven[: n - 2], seven[n - 1 :])
    assert seven[-1] == "Provided that ten is enough."
    assert whole(NESTED, 10) == ([], [])  # the heading ends rule 8, which has one paragraph
    assert whole(NESTED, 12) == ([], [])


def test_a_rule_with_no_number_runs_from_heading_to_heading():
    d = doc(("#", "Fees"), ("(i)", "(i) A boat pays."), ("(ii)", "(ii) A raft does not."), (None, "Note."),
            ("#", "Bells"), (None, "A bell rings."))
    assert whole(d, 3) == (["(i) A boat pays."], ["Note."])
    assert whole(d, 6) == ([], [])


RATES = doc(("1", "1. The rates:"), ("|", "Size | Rate"), ("|", "small | 1"), ("|", "large | 2"),
            (None, "Provided that,"), (None, "a new boat pays nothing."), ("(2)", "(2) Not for a raft."),
            ("2", "2. Another rule."))


def test_what_is_shown_with_a_passage_is_its_whole_rule_and_no_other():
    row = P.surroundings(RATES, RATES.paragraphs[2], "small | 1")
    assert row["row"] == {"Size": "small", "Rate": "1"}
    assert row["before"] == ["1. The rates:"]  # the names of the columns are in the row
    assert row["after"] == ["large | 2", "Provided that,", "a new boat pays nothing.",
                            "(2) Not for a raft."]
    alone = P.surroundings(RATES, RATES.paragraphs[7], "2. Another rule.")
    assert "before" not in alone and "after" not in alone
    # what an answer's figures are checked against stays as narrow as it was
    near = P.surroundings(RATES, RATES.paragraphs[2], "small | 1", whole=False)
    assert near["before"] == ["1. The rates:"] and "after" not in near


@pytest.mark.parametrize("quote", ["A raft need not.", "A  raft need not."])
def test_a_passage_quoted_in_part_comes_with_the_rest_of_its_paragraph(quote):
    d = doc(("1", "1. A boat shall have a bell. A raft need not. A canoe may."), ("(1)", "(1) It rings."))
    shown = P.surroundings(d, d.paragraphs[0], quote)
    assert shown["before"] == ["1. A boat shall have a bell."]
    assert shown["after"] == ["A canoe may.", "(1) It rings."]
