"""How the lines of a page stand to each other. Every page here is invented, not RBI text."""

from __future__ import annotations

import re

import pytest

from inforce.graph.outline import last_under, openers, put_in_between
from inforce.models import Paragraph


def lines(*texts: str) -> list[Paragraph]:
    """The paragraphs of a page: "# ..." is a heading and "| ..." a row of a table."""
    out, at = [], 0
    for n, text in enumerate(texts, 1):
        kind = {"#": "heading", "|": "table_row"}.get(text[0], "text")
        text = text.lstrip("#| ")
        number = re.match(r"\d+[A-Z]*(?=\.)", text) if kind != "table_row" else None
        out.append(Paragraph(
            para_id=f"rbi:md:1/{n:04d}", doc_id="rbi:md:1", ordinal=n,
            number=number and number[0], chapter=None, section=None, kind=kind, text=text,
            start=at, end=at + len(text)))
        at += len(text) + 1
    return out


@pytest.mark.parametrize("texts, at, opened_by", [
    pytest.param(
        ["4. In this rule:", "(1) 'token value' means N x P.", "Where:", "(i) N is a number; and",
         "(ii) P is a price.", "(2) 'token book' means the list of tokens."],
        5, [0], id="not by a line inside the item before it"),
    pytest.param(
        ["3. (1) This rule applies to these lenders:", "(i) a token lender;", "(ii) a test lender.",
         "(2) This rule does not apply to these:", "(i) a blue lender."],
        3, [], id="the first item may be on the rule's own line"),
    pytest.param(
        ["3. (1) This rule applies to these lenders:", "(i) a token lender;", "(ii) a test lender.",
         "(2) This rule does not apply to these:", "(i) a blue lender."],
        4, [3], id="and the list under the second item is its own"),
    pytest.param(
        ["6. [(1) (a) The lender shall keep books.", "(b) A book has two parts:", "(i) sales;",
         "(ii) loans.", "(2) The lender shall show them."],
        4, [], id="also behind a bracket"),
    pytest.param(
        ["8. The lender shall see to this:", "(7) The caller shall not:", "(i) call at night;",
         "(8) Letters", "(i) A letter shall name the lender."],
        4, [0, 3], id="by the item it stands under, not by the nearest colon"),
    pytest.param(
        ["7. The book shows:", "(3) the price;", "(3A) the day of the price;", "(4) the holder."],
        2, [0], id="an item put in later"),
    pytest.param(
        ["2. The form asks for:", "(g) the name;", "(h) the town;", "(i) the day."],
        3, [0], id="the letter after (h)"),
    pytest.param(
        ["2. The form asks for:", "(g) the name;", "(h) the following:", "(i) the day."],
        3, [0, 2], id="the numeral after a line that introduces a list"),
    pytest.param(
        ["9. The lender shall keep:", "(a) a book of:", "(i) sales;", "(ii) loans;",
         "(b) a file of:", "(i) letters;", "(ii) calls."],
        6, [0, 4], id="numbers that begin again"),
    pytest.param(
        ["6. The lender shall:", "(1) keep a book;", "(2) (i) keep a file;", "(ii) show the file;",
         "(3) close both."],
        4, [0], id="two markers on one line"),
    pytest.param(
        ["5. The lender shall not:", "(a) lend at night;", "(c) lend by phone."],
        2, [0], id="a page that has lost an item"),
    pytest.param(
        ["4. The lender shall not:", "(a) lend at night.", "# Files", "(a) A file is kept.",
         "(b) It is then closed."],
        4, [], id="not by the item before it, nor by a line above the heading"),
    pytest.param(
        ["# Files", "There are two kinds of file.", "(a) Open files.", "(b) Closed files."],
        3, [1], id="the first line under a heading"),
    pytest.param(
        ["4. The table shows the fees:", "| (a) Blue token | 5", "| (b) Red token | 6"],
        2, [], id="a row of a table is not an item"),
    pytest.param(
        ["5. The lender shall not:", "(1) hold red tokens;", "Explanation: pink is red.",
         "(2) lend at night."],
        2, [0], id="an explanation in a list, by what opens the list"),
    pytest.param(
        ["5. The lender shall not:", "(1) hold these tokens:", "red ones;", "pink ones."],
        3, [0, 1], id="the lines of a list without markers"),
    pytest.param(
        ["5. The lender shall keep a book.", "It is closed at night.", "It is opened at noon."],
        2, [], id="a line that stands in no list"),
    pytest.param(
        ["5. In this rule:", "(1) 'token value' means N x P.", "Where:", "(i) N is a number.",
         "N is never below 1."],
        4, [0, 2], id="a line under words that open a list for themselves"),
    pytest.param(
        ["4. The lender shall keep:", "(a) a book;", "(2) a file;", "(3) a list."],
        3, [0], id="an item that begins no list stands beside the line above it"),
    pytest.param(
        ["4. The lender shall keep:", "(a) three things: (1) a book;", "(2) a file."],
        2, [0, 1], id="unless that line holds the item before it"),
    pytest.param(
        ["4. The lender shall keep:", "(ia) a book;", "(i) a file."],
        2, [0], id="the first numeral goes on from one put in as (ia)"),
    pytest.param(
        ["4. The lender shall keep:", "(a) what rule 9(1) asks for;", "(2) a file."],
        2, [0], id="a rule's number with a bracket is no item"),
    pytest.param(
        ["4. The form asks for the name.", "The lender shall also give", "(1) the town;",
         "(2) the day."],
        3, [0, 1], id="a line with no full stop right above the first item"),
    pytest.param(
        ["6. The lender shall:", "Keep the following:", "(i) a book;", "(ii) a file."],
        3, [0, 1], id="a line with no marker keeps the lines that open its own list"),
    pytest.param(
        ["6. The lender shall:", "(1) keep a file:", "It shows the following:", "(i) calls."],
        3, [0, 1, 2], id="also under an item"),
    pytest.param(
        ["4. In this rule:", "(1) 'token value' means N x P.", "Where:", "(i) N is a number; and",
         "(ii) P is a price.", "Further, these apply:", "(i) a token."],
        6, [0, 5], id="but not a line of the list that is over"),
])
def test_what_opens_a_list(texts, at, opened_by):
    page = lines(*texts)
    assert [page.index(p) for p in openers(page, at)] == opened_by


@pytest.mark.parametrize("texts, at, last", [
    pytest.param(
        ["6A. The lender shall keep:", "(1) a book;", "(2) a file.", "Explanation: a book is a list.",
         "7. The next rule."],
        0, 3, id="a rule, to the next one"),
    pytest.param(
        ["21. The lender keeps a book.", "It is closed at night.", "21 A. The fee is small."],
        0, 1, id="which the page may write with a space"),
    pytest.param(
        ["6A. The key facts", "6A.1 The lender gives them.", "6A.2 They are short.", "6B. Letters"],
        0, 2, id="with its numbered parts"),
    pytest.param(
        ["6A. The key facts", "6A.1 The lender gives them.", "They are free.", "6A.2 They are short."],
        1, 2, id="a part, to the next part"),
    pytest.param(
        ["# 6A. Token files", "A file is kept.", "# Letters", "A letter is short."],
        0, 1, id="a heading ends a rule"),
    pytest.param(
        ["6. The lender shall keep:", "(1) a book;", "(2) a file of:", "(i) letters;", "(ii) calls;",
         "(3) a list."],
        2, 4, id="an item, to the next one of its list"),
    pytest.param(
        ["6. The lender shall keep:", "(1) a file of:", "(i) letters;", "(ii) calls;", "Note: or both.",
         "(2) a list."],
        3, 4, id="or of the list around it"),
    pytest.param(
        ["6. The lender shall:", "(iv) (a) keep a book;", "(iv) (b) keep a file;", "(v) close both."],
        1, 2, id="an item in two lines, each with its marker"),
    pytest.param(
        ["# Token files", "10A. A file is kept.", "10B. It is then closed.", "# 11. Books"],
        0, 2, id="a title, to the next heading"),
    pytest.param(
        ["Files Kept by Token Lenders", "A file is kept.", "11. It is then closed.", "# Books"],
        0, 2, id="a title that the page does not mark as a heading"),
    pytest.param(
        ["| (v) | Blue tokens", "| (vi) | Red tokens", "| (a) | light", "| (b) | dark",
         "| (vii) | Green tokens"],
        1, 3, id="a row, to the next one of its list"),
    pytest.param(
        ["| (v) | Blue tokens", "| (vi) | Red tokens", "| (a) | light", "The fee is small."],
        1, 2, id="or to the end of the table"),
    pytest.param(
        ["6. The lender keeps a book.", "It is closed at night.", "It is opened at noon."],
        1, 1, id="nothing under a plain line"),
])
def test_how_far_a_line_reaches(texts, at, last):
    assert last_under(lines(*texts), at) == last


@pytest.mark.parametrize("text, between", [
    ("13A. The fee is small.", True), ("# 14.1A Token files", True), ("(1A) The fee is small.", True),
    ("(ia) The fee is small.", True), ("13. The fee is small.", False), ("(1) A fee is paid.", False),
    ("(a) A fee is paid.", False), ("13A.1 The fee is small.", False), ("The fee is small.", False)])
def test_a_number_with_a_letter_was_put_in_between_two_others(text, between):
    assert put_in_between(*lines(text)) is between


def opened(at: int, *texts: str) -> list[int]:
    """The places of the lines that open the lists of the line at ``at``."""
    paragraphs = lines(*texts)
    return [paragraphs.index(line) for line in openers(paragraphs, at)]


def test_a_rule_without_the_stop_behind_its_number_stands_in_no_list():
    assert opened(4, "4. The lender shall keep:", "(1) a file:", "(i) a book.",
                  "5 Alternatively, the lender may keep the following:", "(1) a list;") == [3]


def test_a_line_that_holds_an_earlier_item_but_not_the_one_before_opens_nothing():
    assert opened(2, "4. The lender shall keep:", "(a) two things: (1) a book;", "(3) a list.") == [0]


def test_the_first_numeral_does_not_go_on_from_the_second():
    assert opened(3, "4. The lender shall:", "(i) keep a book;", "(ii) keep a file of",
                  "(i) a token.") == [0, 2]


def test_a_full_stop_inside_a_quotation_is_a_full_stop():
    assert opened(2, "4. The form asks for the name.", "The lender shall say 'token.'",
                  "(1) the town;") == [0]
