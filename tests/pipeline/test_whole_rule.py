"""How far a rule reaches. Every page here is invented, not RBI text."""

from __future__ import annotations

import pytest
from pipeline_fixtures import page

from inforce.pipeline.whole_rule import Reach, Rules


def reach(at: int, *texts: str) -> tuple[int, int, int | None]:
    found = Rules(page(*texts)).reach(at)
    return found.first, found.last, found.doubt


BOOK = ["5. A test lender shall keep a book.", "(1) It lists the blue tokens.",
        "(2) It lists the red tokens.", "Provided that a small lender may keep a list."]


@pytest.mark.parametrize("at", range(4))
def test_every_line_of_a_rule_has_the_reach_of_the_rule(at):
    assert reach(at, *BOOK, "6. The book is closed at night.") == (0, 3, None)


@pytest.mark.parametrize("texts, at, expected", [
    pytest.param([*BOOK, "5A. The book is blue."], 0, (0, 3, None), id="to a rule put in later"),
    pytest.param([*BOOK, "7. The book is blue."], 0, (0, 3, None), id="where the page lost a rule"),
    pytest.param([*BOOK, "# 6. Provided that the fee is paid", "The fee is small."], 0, (0, 3, None),
                 id="to a rule whose heading reads like a proviso"),
    pytest.param(["6. Token files", "6.1 A file is kept.", "It is blue.", "6.2 It is closed.",
                  "7. Books"], 1, (1, 2, None), id="a part, to the next part"),
    pytest.param(["6. Token files", "6.1 A file is kept.", "It is blue.", "6.2 It is closed.",
                  "7. Books"], 0, (0, 3, None), id="a rule with its parts"),
    pytest.param(["6.1 A file is kept.", "6.2 It is closed.", "It is blue.", "7. Books"], 1,
                 (1, 2, None), id="the last part, to the next rule"),
])
def test_a_rule_ends_at_the_next_number(texts, at, expected):
    assert reach(at, *texts) == expected


@pytest.mark.parametrize("texts, at, expected", [
    pytest.param(["5. The lender pays for a late token.", "(1) It pays each day.", "# Case 1",
                  "A token is a day late.", "(2) This shall not apply to red tokens.",
                  "6. The next rule."], 0, (0, 4, None), id="a heading inside it"),
    pytest.param([*BOOK, "# B. Closing the book", "6. The book is closed at night."], 0,
                 (0, 3, None), id="not the heading of the next rule"),
    pytest.param([*BOOK, "# (3) Lists", "6. The book is closed at night."], 0, (0, 4, None),
                 id="but a heading that is an item"),
    pytest.param(["# A. Books", "7. The lender shall have policies.", "# A.1 Policies",
                  "(1) one on books;", "(2) one on files.", "# A.2 Review", "8. They are read yearly."],
                 1, (1, 4, None), id="a heading one level below that of the rule"),
    pytest.param(["# A. Books", "7. A book is kept.", "# B. Files", "This part is on files.",
                  "8. A file is kept."], 1, (1, 1, None), id="not the next heading of its level"),
    pytest.param(["# C.9 Books", "7. A book is kept.", "# C.10 Files", "This part is on files.",
                  "8. A file is kept."], 1, (1, 1, None), id="nor one with two parts"),
    pytest.param(["# A Books", "7. A book is kept.", "# B Files", "This part is on files.",
                  "8. A file is kept."], 1, (1, 1, None), id="nor one without a full stop"),
    pytest.param(["# B. Books", "7. A book has two parts.", "# A. Sales", "Each token sold.",
                  "# B. Loans", "Each token lent.", "8. A file is kept."], 1, (1, 5, None),
                 id="headings that begin at A inside the rule"),
    pytest.param(["7. A book is kept.", "# Chapter II - Files", "This chapter is on files.",
                  "8. A file is kept."], 0, (0, 0, None), id="not the next chapter"),
])
def test_a_heading_alone_does_not_end_a_rule(texts, at, expected):
    assert reach(at, *texts) == expected


@pytest.mark.parametrize("heading", [
    "# Annex I", "# ANNEXURE - 2", "# Appendix", "# First Schedule", "# Chapter III - Repeal",
    "# Section IV Tokens", "# Form A", "# Reserve Bank of Tokens (Files) Directions, 2031",
    "# Master Direction on Token Files"])
def test_the_last_rule_ends_where_another_part_of_the_page_begins(heading):
    assert reach(0, "9. The last rule.", "It is short.", heading, "1. A form.") == (0, 1, None)


def test_the_last_rule_ends_before_the_notes_at_the_foot():
    texts = ["9. The last rule.", "(1) It is short.", "^1 Inserted with effect from May 1, 2031.",
             "^2 A token is a test unit."]
    assert reach(0, *texts) == (0, 1, None)
    assert reach(3, *texts) == (3, 3, None)


def test_a_heading_after_which_the_numbers_do_not_go_on_leaves_the_end_open():
    assert reach(0, "9. The last rule.", "# Short words", "| TKN | token") == (0, 0, 2)
    assert reach(0, "9. The last rule.", "# Short words", "A token is a TKN.", "1. A form.") == (
        0, 0, 2)


def test_unless_an_item_behind_it_goes_on_with_a_list_of_the_rule():
    assert reach(0, "9. The last rule.", "(1) A token may be lost.", "# Case 1", "It is found.",
                 "(2) This shall not apply to red tokens.") == (0, 4, None)


def test_or_the_heading_is_an_item_that_the_line_above_it_introduces():
    texts = ["9. The last rule has two parts, as under:", "# i) Files", "A file is kept.",
             "# ii) Books", "A book is kept."]
    assert reach(0, *texts) == (0, 4, None)
    assert reach(0, "9. The last rule.", *texts[1:]) == (0, 0, 2)


def test_numbers_that_begin_again_with_no_heading_leave_the_end_open():
    assert reach(0, "9. The last rule.", "It is short.", "1. A form is sent.") == (0, 1, 2)


def test_a_numbered_list_inside_a_rule_is_a_part_of_it():
    texts = ["5. The form asks for:", "1. the name.", "2. the town.", "This is not required at night.",
             "6. The form is sent."]
    for at in range(4):
        assert reach(at, *texts) == (0, 3, None)
    assert reach(4, *texts) == (4, 4, None)


def test_two_numbered_lists_inside_a_rule_are_parts_of_it():
    texts = ["5. The form asks for:", "1. the name.", "2. the town.", "The letter asks for:",
             "1. the day.", "2. the hour.", "6. The form is sent."]
    assert {reach(at, *texts) for at in range(6)} == {(0, 5, None)}


def test_a_rule_that_an_amendment_quotes_stands_in_the_amending_rule_and_for_itself():
    texts = ["3. The following rules shall be inserted:", "13A. A file is kept.", "It is blue.",
             "13B. It is closed at night.", "4. This applies from May 1, 2031."]
    assert reach(0, *texts) == (0, 3, None)
    assert reach(1, *texts) == (1, 2, None)
    assert reach(3, *texts) == (3, 3, None)


def test_a_quoted_rule_with_no_rule_behind_it_leaves_the_end_of_the_amending_rule_open():
    assert reach(0, "4. The following rule shall be inserted:", "13A. A file is kept.") == (0, 0, 1)


AMENDMENT = ["3. The rules on tokens are changed as under:", "i. Rule 27A shall be inserted as under:",
             "27A. A file is kept.", "(i) It is blue.", "(ii) It is closed at night.",
             "ii. This chapter on lost tokens shall be inserted:", "# Chapter VI-A - Lost tokens",
             "36D. A lost token is noted.", "36F. It is not paid.", "4. This applies at once."]


def test_an_item_of_the_amendment_ends_the_rule_quoted_above_it():
    assert reach(3, *AMENDMENT) == (2, 4, None)
    assert reach(5, *AMENDMENT) == (0, 8, None)


def test_a_quoted_rule_ends_at_the_next_one_whatever_its_number():
    assert reach(7, *AMENDMENT) == (7, 7, None)
    assert reach(8, *AMENDMENT) == (8, 8, None)


def test_a_chapter_that_an_amendment_quotes_does_not_end_the_amending_rule():
    assert reach(0, *AMENDMENT) == (0, 8, None)
    assert reach(0, "3. The following is inserted:", '# "Chapter VI-A - Lost tokens',
                 "36D. A lost token is noted.", "4. This applies at once.") == (0, 2, None)


def test_a_page_that_leaves_out_the_stop_behind_every_number():
    texts = ["# A. Books", "1 The lender keeps a book.", "(1) It is blue.", "2 It is closed at night.",
             "3 The lender keeps a file.", "Provided that it is small.", "# B. Files",
             "4 The file is red.", "^1 Inserted with effect from May 1, 2031."]
    assert reach(2, *texts) == (1, 2, None)
    assert reach(5, *texts) == (4, 5, None)
    assert reach(7, *texts) == (7, 7, None)


def test_a_number_without_a_stop_counts_only_on_such_a_page():
    texts = ["1. The lender keeps a book.", "2 Books are blue.", "3 Books are red.",
             "2. It is closed at night."]
    assert reach(0, *texts) == (0, 2, None)


def test_text_under_no_number_reaches_from_heading_to_heading():
    texts = ["# F. Fees", "(a) A fee is paid.", "# Small fees", "(b) It is small.",
             "(c) It is not required at night.", "# G. Books", "(a) A book is kept."]
    assert reach(1, *texts) == (1, 4, None)
    assert reach(6, *texts) == (6, 6, None)


def test_text_under_a_plain_heading_ends_at_the_next_one_and_may_go_on():
    texts = ["# Fees", "A fee is paid.", "It is small.", "# Books", "A book is kept.",
             "1. The first rule."]
    assert reach(1, *texts) == (1, 2, 4)
    assert reach(4, *texts) == (4, 4, None)


def test_a_heading_has_the_reach_of_what_it_leads_into():
    texts = ["# A. Books", *BOOK, "# B. Files", "6. A file is kept."]
    assert reach(0, *texts) == (1, 4, None)
    assert reach(5, *texts) == (6, 6, None)
    assert Rules(page("# A. Books")).reach(0) == Reach(0, 0, None)
