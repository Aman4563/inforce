"""Which lines limit a quoted one. Every page here is invented, not RBI text."""

from __future__ import annotations

import dataclasses
import re
from datetime import date
from itertools import pairwise

import pytest
from pipeline_fixtures import ROOT, book_of, constructed_edge, page

from inforce.graph.outline import openers
from inforce.graph.status import Graph
from inforce.index.chunker import load_tokenizer
from inforce.index.passages import index_chunks
from inforce.pipeline.in_force import Note, lines_in_force
from inforce.pipeline.limits import Limits, QuotedRule, limits_in_force, rules_quoted
from inforce.store import SNAPSHOT_DIR, Snapshot, read_snapshot


def limits(at: int, *texts: str) -> list[int]:
    """The places of the lines that limit the line ``at`` of a page and stand in its own rule."""
    return [i for x in Limits(page(*texts)).of(at) if not x.far and not x.maybe
            for i in range(x.first, x.last + 1)]


def far(at: int, *texts: str) -> list[int]:
    """The same for lines elsewhere on the page that say so by the rule's number."""
    return [i for x in Limits(page(*texts)).of(at) if x.far and not x.maybe
            for i in range(x.first, x.last + 1)]


def may_change(at: int, *texts: str) -> list[int]:
    """The same for lines that only may change it."""
    return [i for x in Limits(page(*texts)).of(at) if x.maybe for i in range(x.first, x.last + 1)]


# ------------------------------------------------------------------ whose exception it is


def test_a_proviso_in_the_next_line():
    texts = ["5. A lender keeps a book.", "Provided that a small lender may keep a list.",
             "6. The book is closed at night."]
    assert [limits(at, *texts) for at in range(3)] == [[1], [], []]


def test_two_provisos_in_a_row():
    texts = ["5. A lender keeps a book.", "Provided that a small lender may keep a list.",
             "Provided further that the list is closed at night.", "6. A fee is paid."]
    assert limits(0, *texts) == [1, 2]
    assert limits(1, *texts) == [2]


LIST = ["5. A lender keeps a book of:", "(1) blue tokens;", "(i) paid;", "(ii) unpaid;",
        "(2) red tokens."]


def sure_and_maybe(*texts: str) -> tuple[list[list[int]], list[list[int]]]:
    """For each line of a page what limits it for sure in its own rule, and what only may change it."""
    return tuple([look(at, *texts) for at in range(len(texts))] for look in (limits, may_change))


@pytest.mark.parametrize("said", ["Note: A small lender may keep a list.", "Explanation: A small lender keeps a list.",
                                  "A small lender need not keep it."])
def test_a_note_behind_a_whole_list_limits_every_item_and_the_opening_line(said):
    assert sure_and_maybe(*LIST, said, "6. A fee is paid.") == ([[5], [5], [5], [5], [5], [], []], [[]] * 7)


@pytest.mark.parametrize("said", ["Provided that a small lender may keep a list.",
                                  "(Provided, a small lender may keep a list.)",
                                  "Further, provided that a small lender may keep a list.",
                                  "Proviso: A small lender may keep a list."])
def test_a_proviso_behind_the_last_item_limits_that_item_and_may_change_the_ones_before_it(said):
    sure, maybe = sure_and_maybe(*LIST, said, "6. A fee is paid.")
    assert sure == [[5], [], [], [], [5], [], []]  # also the line that opens the list
    assert maybe == [[], [5], [5], [5], [], [], []]


def test_a_proviso_behind_the_last_item_of_an_inner_list_limits_that_item_and_the_lines_that_open_it():
    texts = [*LIST[:4], "Provided that a lost token is left out.", LIST[4], "6. A fee is paid."]
    assert sure_and_maybe(*texts) == ([[4], [4], [], [4], [], [], []], [[], [], [4], [], [], [], []])
    texts[4] = "Note: A lost token is left out."
    assert sure_and_maybe(*texts) == ([[4], [4], [4], [4], [], [], []], [[]] * 7)


def test_a_proviso_may_change_what_stands_under_the_items_before_the_last():
    texts = ["5. A lender keeps a book of:", "(1) blue tokens;", "Provided that a lost token is left out.",
             "(2) red tokens.", "Provided that a small lender may keep a list.",
             "Provided further that the list is closed at night.", "6. A fee is paid."]
    assert sure_and_maybe(*texts) == ([[2, 4, 5], [2], [], [4, 5], [5], [4], []],
                                      [[], [4, 5], [4, 5], [], [], [], []])


def test_a_proviso_behind_a_list_that_stands_in_the_middle_of_a_rule():
    texts = ["5. A lender has a house.", "It is open at noon.", "A lender who", "(1) is new, or", "(2) is small",
             "keeps a book of:", "(a) blue tokens;", "(b) red tokens.", "Provided that the book is blue."]
    sure, maybe = sure_and_maybe(*texts)
    assert [at for at, x in enumerate(sure) if x == [8]] == [0, 5, 7]  # the rule, the list and its last item
    assert [at for at, x in enumerate(maybe) if x == [8]] == [1, 2, 3, 4, 6]
    texts = ["17. A lender", "(1) that is new, and", "(2) that is small,", "keeps a book.",
             "Provided that the book is blue."]
    assert sure_and_maybe(*texts) == ([[4], [], [4], [4], []], [[], [4], [], [], []])


def test_the_first_line_of_a_rule_that_is_an_item_itself_is_one_of_the_others():
    texts = ["5. (1) A lender keeps a book.", "(2) It lists:", "(i) blue tokens;", "(ii) red tokens.",
             "Provided that a lost token is left out."]
    assert sure_and_maybe(*texts) == ([[], [4], [], [4], []], [[4], [], [4], [], []])


def test_the_heading_that_a_rule_begins_with_has_the_proviso_behind_its_items():
    texts = ["# 5. Books", "(1) A lender keeps a book.", "(2) It is blue.", "Provided that a small lender may keep a list."]
    assert sure_and_maybe(*texts) == ([[3], [], [3], []], [[], [3], [], []])


def test_a_proviso_that_is_an_item_itself_is_about_the_item_before_it():
    texts = ["5. A lender keeps a book of:", "(1) blue tokens;", "(2) red tokens;", "(i) paid;",
             "(3) Provided that a lost token is left out;", "(4) old tokens.", "6. A fee is paid."]
    assert sure_and_maybe(*texts) == ([[4], [], [4], [4], [], [], []], [[], [4], [], [], [], [4], []])


def test_a_proviso_under_no_number_may_change_the_text_before_its_list():
    texts = ["# Books", "A lender has a house.", "It keeps a book of:", "(1) blue tokens;", "(2) red tokens.",
             "Provided that the book is blue."]
    assert sure_and_maybe(*texts) == ([[], [], [5], [], [5], []], [[], [5], [], [5], [], []])


def test_a_proviso_with_no_list_before_it_limits_all_of_its_rule():
    texts = ["5. A lender keeps a book.", "It is blue.", "Provided that a small lender may keep a list."]
    assert sure_and_maybe(*texts) == ([[2], [2], []], [[], [], []])
    texts = ["5. A lender keeps a book of:", "(1) blue tokens;", "(2) red tokens.", "# Case 1", "A token is lost.",
             "Provided that it is red.", "# Case 2", "A token is found.", "6. A fee is paid."]
    assert sure_and_maybe(*texts) == ([[5], [], [], [5], [5], [], [], [], []], [[]] * 9)


def test_an_exception_behind_an_inner_item_limits_only_that_one():
    texts = [*LIST[:3], "Provided that a lost token is left out.", *LIST[3:], "6. A fee is paid."]
    assert [limits(at, *texts) for at in (2, 4, 5)] == [[3], [], []]


@pytest.mark.parametrize("said", [
    "(3) This rule shall not apply to a small lender.",
    "(3) The duties above shall not be applicable to a small lender.",
    "(3) It will, however, not be applicable to a small lender.",
    "(3) A small lender is not required to keep it.",
    "(3) A small lender need not keep it.",
    "(3) The book is not mandatory for a small lender.",
    "(3) A small lender shall be exempted from it.",
    "(3) However, a small lender may keep a list.",
    "(3) Notwithstanding the above, a small lender may keep a list.",
    "(3) The exceptions to the said rule are listed by the lender.",
    "(3) A lender may add notes. The above provisions shall not apply to a small lender."])
def test_an_item_that_makes_an_exception_limits_the_items_beside_it(said):
    texts = [*LIST, said, "6. A fee is paid."]
    assert [limits(at, *texts) for at in range(7)] == [[5], [5], [5], [5], [5], [], []]


@pytest.mark.parametrize("said", [
    "(3) A token is a test unit. This does not apply to a red one.",
    "(3) A token that is lost is noted, unless it is red.",
    "(3) Unless the context otherwise requires, these words mean:",
    "(3) Except for a red token, the lender closes the book.",
    "(3) Notes to the accounts are kept.",
    "(3) A list, provided by the lender, is kept.",
    "(3) A lender under the Direction on Registration, Exemptions and Tokens keeps a list."])
def test_an_item_that_limits_only_itself_is_not_shown_beside_the_others(said):
    assert limits(1, *LIST, said, "6. A fee is paid.") == []


@pytest.mark.parametrize("said, limits_it", [
    ("(3) A red token is one paid in red (this is not applicable to a blue one).", False),
    ("(3) A red token is one paid in red (as asked by a lender (LDR), but not required of a new one).", False),
    ("(3) A small lender (a new one too) need not keep it.", True),
    ("(3) This rule (on books) shall not apply to a small lender (or a new one).", True)])
def test_what_an_item_says_in_brackets_is_about_itself(said, limits_it):
    assert limits(1, *LIST, said, "6. A fee is paid.") == [5] * limits_it


def test_a_line_that_is_no_item_may_limit_its_rule_in_brackets():
    texts = ["5. A lender keeps a book.", "It is closed at night (this is not required of a small lender)."]
    assert limits(0, *texts) == [1]


def test_an_exception_with_a_list_of_its_own_is_shown_whole():
    texts = [*LIST, "(3) This rule shall not apply to:", "(i) a small lender;",
             "(ii) a new lender.", "(4) The book is blue.", "6. A fee is paid."]
    assert limits(1, *texts) == [5, 6, 7]
    assert limits(8, *texts) == [5, 6, 7]
    texts = ["5. A lender keeps a book.", "Provided that where the lender is new,",
             "(i) it may keep a list; and", "(ii) it closes the list at night.",
             "Provided further that the list is blue.", "6. A fee is paid."]
    assert limits(0, *texts) == [1, 2, 3, 4]
    assert (limits(3, *texts), limits(2, *texts), may_change(2, *texts)) == ([4], [], [4])


@pytest.mark.parametrize("begins", ["Provided that,", "Provided that", "Note:", "Note -", "Exceptions:",
                                    "Explanation:"])
def test_a_marker_word_alone_on_its_line_takes_the_lines_behind_it(begins):
    texts = ["5. A lender has two duties:", "(1) It keeps a book.", begins,
             "a small lender may keep a list.", "The list is blue.", "(2) It pays a fee.",
             "6. A token is blue."]
    assert limits(1, *texts) == [2, 3, 4]
    assert limits(5, *texts) == []
    texts[3] = "this shall not apply to a small lender."
    assert limits(1, *texts) == [2, 3, 4]


@pytest.mark.parametrize("begins", ["Note: (1)", "Notes - 1)", "Provided that: (1)", "Explanation: Here, (1)"])
def test_a_note_that_begins_a_list_on_its_own_line_takes_the_items_behind_it(begins):
    texts = ["5. A lender has two duties:", "(i) It keeps a book.", f"{begins} A small lender may keep a list.",
             "(2) The list is blue:", "(a) light; or", "(b) dark.", "(3) It is closed at night.",
             "(ii) It pays a fee.", "6. A token is blue."]
    assert [limits(at, *texts) for at in (1, 7)] == [[2, 3, 4, 5, 6], []]


def test_the_list_around_a_note_goes_on_behind_it():
    texts = ["5. A lender keeps a book of:", "(1) blue tokens;", "Note: (1) Blue is a colour.",
             "(2) Red is another one.", "(2) red tokens.", "6. A fee is paid."]
    assert [limits(at, *texts) for at in (1, 4)] == [[2, 3], []]
    texts[2:4] = ["Note: The tokens in (1) are paid."]  # it only speaks of an item
    assert [limits(at, *texts) for at in (1, 3)] == [[2], []]


def test_a_proviso_that_breaks_off_goes_on_in_the_next_line():
    texts = ["5. A lender keeps a book.", "Provided that a small lender", "may keep a list.",
             "The book is blue.", "6. A fee is paid."]
    assert limits(0, *texts) == [1, 2]


def test_an_exception_takes_along_a_list_without_numbers():
    texts = ["5. A lender keeps a book.", "Provided that a lender may keep a list if:", "it is new;",
             "it is small.", "Note: New is a lender of this year.", "The book is blue."]
    assert limits(0, *texts) == [1, 2, 3, 4]
    assert limits(2, *texts) == [4]


def test_an_exception_takes_along_its_table():
    texts = ["5. A lender pays a fee.", "Note: The fee is as under:", "| blue | 1", "| red | 2",
             "6. A token is blue."]
    assert limits(0, *texts) == [1, 2, 3]


def test_a_note_between_the_items_of_an_exception_does_not_cut_it():
    texts = ["5. A lender keeps a book.", "Provided that where the lender is new:",
             "(i) it may keep a list;", "Explanation: A list is no book.",
             "(ii) it closes the list at night.", "6. A fee is paid."]
    assert limits(0, *texts) == [1, 2, 3, 4]
    assert limits(2, *texts) == [3]


@pytest.mark.parametrize("said", ["Explanation: A list is no book.", "Explanation 2: A list is no book.",
                                  "Note: A list is no book.", "Note 1 - A list is no book.",
                                  "Clarification: A list is no book.",
                                  "Nothing contained in this rule stops a lender from closing.",
                                  "This rule applies only to a large lender.",
                                  "Unless the lender is small.", "Except that a small lender may not.",
                                  "Further, provided that a small lender may not.",
                                  "For removal of doubt, the above does not stop a lender.",
                                  "It is clarified that a list is no book.",
                                  "* A small lender may keep a list."])
def test_notes_and_explanations_count(said):
    assert limits(0, "5. A lender keeps a book.", said, "6. A fee is paid.") == [1]


@pytest.mark.parametrize("said", [
    "The book is blue.", "Unless the context otherwise requires, a token is a test unit."])
def test_a_line_that_limits_nothing_is_not_shown(said):
    assert limits(0, "5. A lender keeps a book.", said, "6. A fee is paid.") == []


def test_an_exception_takes_along_what_limits_it():
    texts = [*LIST, "(3) This rule shall not apply to:", "(i) a small lender;", "(ii) a new lender.",
             "Provided that the lender says so.", "(4) The book is blue.", "6. A fee is paid."]
    assert limits(1, *texts) == [5, 6, 7, 8]
    assert limits(5, *texts) == [8]


@pytest.mark.parametrize("said", [
    "The above shall not apply to a small lender.", "Except for a small lender:",
    "Notwithstanding the above, a small lender may keep a list.",
    "Unless it is a small lender, a lender may keep a list.", "Exceptions",
    "A small lender need not keep one.", "In a week of rain no list need be kept.",
    "A small lender may, however, keep a list.", "In case, however, it is lost, a list will do.",
    "A list will do under exceptional circumstances.", "In exceptional cases a list will do.",
    "The colour stands changed to red.", "A lender exempted from the fee keeps a list.",
    "Lost tokens are excluded from the purview of this part.", "Lost tokens will be excluded from this book.",
    "This relief shall be limited to blue tokens."])
def test_a_later_rule_that_speaks_like_a_limit_may_change_the_rules_before_it(said):
    texts = ["# A. Fees", "4. A fee is paid.", "# B. Books", "5. A lender keeps a book of:",
             "(1) blue tokens.", "6. It is closed at night.", f"7. {said}", "Provided that it is blue.",
             "8. The fee is small."]
    assert [may_change(at, *texts) for at in range(9)] == [[], [], [], [6, 7], [6, 7], [6, 7], [], [], []]
    assert [limits(at, *texts) + far(at, *texts) for at in range(6)] == [[]] * 6


@pytest.mark.parametrize("said", [
    "The book of exceptions is blue.", "The book is blue; however, a red one will do.",
    "The list is limited to tokens.", "Paragraph 4 shall not apply to a small lender."])
def test_a_later_rule_that_says_no_limit_or_says_of_which_rule_is_no_guess(said):
    assert may_change(1, "4. A fee is paid.", "5. A lender keeps a book.", f"6. {said}") == []


def test_what_is_reached_through_a_guess_is_a_guess():
    texts = ["5. A lender keeps a book.", "6. The above shall not apply to a small lender.", "# B. Others",
             "9. Paragraph 6 shall not apply to a new lender."]
    assert may_change(0, *texts) == [1, 3] and far(0, *texts) == []
    assert far(1, *texts) == [3] and may_change(1, *texts) == []


def test_what_limits_a_rule_for_sure_is_not_said_again_as_a_guess():
    texts = ["4. A fee is paid.", "5. A lender keeps a book.",
             "6. The above shall not apply to a small lender. Paragraph 5 shall not apply to a new lender."]
    assert (far(1, *texts), may_change(1, *texts)) == ([2], [])
    assert (far(0, *texts), may_change(0, *texts)) == ([], [2])


def test_a_guess_does_not_hide_the_part_of_it_that_is_sure():
    texts = ["5. A lender keeps a book.", "6. These lenders are exempt:", "(1) a small one;",
             "(2) one to which paragraph 5 is not applicable.", "7. A fee is paid."]
    assert far(0, *texts) == [3]
    assert may_change(0, *texts) == [1, 2, 3]


@pytest.mark.parametrize("said", [
    "However, a small lender may keep a list.",
    "Notwithstanding the conditions above, a small lender may keep a list."])
def test_a_next_rule_that_begins_so_limits_the_whole_rule_before_it(said):
    texts = ["4. A fee is paid.", "5. A lender keeps a book of:", "(1) blue tokens;", "(2) red tokens.",
             f"6. {said}", "Provided that the list is closed at night.", "7. The fee is one rupee."]
    assert [far(at, *texts) for at in range(7)] == [[], [4, 5], [4, 5], [4, 5], [], [], []]


def test_a_rule_that_begins_so_limits_its_own_level_only():
    texts = ["5. A lender keeps a book.", "5.1 It is blue.", "5.2 However, a lost one is red.",
             "6. However, a small lender may keep a list."]
    assert [far(at, *texts) for at in range(4)] == [[3], [2, 3], [3], []]


def test_a_rule_that_begins_a_new_count_limits_no_rule_before_it():
    assert far(0, "9. A lender keeps a book.", "# Annex", "1. However, a small lender may keep a list.") == []


# ------------------------------------------------------------------ tables and headings


TABLE = ["5. A lender pays as follows:", "(1) for tokens, by the table:", "| Token | Fee",
         "| blue | 1", "| Note : A lost token costs nothing.", "| red | 2", "(2) for files, nothing.",
         "6. A fee is paid."]


def test_a_note_in_a_table_limits_its_rows_and_the_item_that_holds_it():
    assert [limits(at, *TABLE) for at in (1, 2, 3, 5)] == [[4]] * 4
    assert [limits(at, *TABLE) for at in (4, 6, 7)] == [[], [], []]


def test_the_last_table_of_a_rule_keeps_its_note_to_itself():
    texts = ["5. A lender pays as follows:", "(1) for files, nothing;", "(2) for tokens, by the table:",
             "| blue | 1", "| * not mandatory for a small lender", "6. A fee is paid."]
    assert [limits(at, *texts) for at in (1, 2, 3)] == [[], [4], [4]]


def test_the_notes_at_the_end_of_a_table_are_shown_whole():
    texts = ["5. A lender pays by the table:", "| blue | 1", "| Notes:", "| (1) A lost token is free.",
             "| (2) A red one is not.", "6. A fee is paid."]
    assert limits(1, *texts) == [2, 3, 4]


def test_a_row_with_a_number_is_no_note():
    texts = ["5. A lender keeps these files:", "| 1. | Token list", "| 2. | Note: on red tokens",
             "| 3. | Explanation sheet"]
    assert limits(1, *texts) == []


def test_notes_under_a_heading():
    texts = ["5. A lender pays by the table:", "| blue | 1", "# Notes:", "(1) A lost token is free.",
             "(2) A red one is not.", "6. A fee is paid."]
    assert limits(1, *texts) == [2, 3, 4]
    texts = ["5. A lender has two duties:", "(1) It keeps a book.", "# Exceptions",
             "A small lender may keep a list.", "(2) It pays a fee.", "6. A token is blue."]
    assert limits(1, *texts) == [2, 3]


def test_a_note_under_one_of_several_headings_stays_there():
    texts = ["5. A lender pays as in these cases:", "# Case 1", "A token is lost.",
             "Note: A lost token is free.", "# Case 2", "A token is red.", "6. A fee is paid."]
    assert [limits(at, *texts) for at in (2, 5)] == [[3], []]


def test_a_heading_that_says_whom_its_part_does_not_concern_limits_every_line_up_to_the_next():
    texts = ["# A. Books (not applicable to a small lender)", "5. A lender keeps a book of:",
             "(1) blue tokens.", "6. A fee is paid.", "# B. Fees", "7. The fee is not applicable to tokens.",
             "# 8. Tokens (Not applicable to a new lender)", "A token is blue."]
    assert [far(at, *texts) for at in range(8)] == [[], [0], [0], [0], [], [], [], [6]]


def test_a_heading_limits_the_tables_of_its_part_too():
    texts = ["# Fees (for a small lender only)", "5. The fees are:", "| Book | One token |", "| Card | Two tokens |",
             "# Books", "6. A lender keeps a book."]
    assert [far(at, *texts) for at in range(6)] == [[], [0], [0], [0], [], []]


@pytest.mark.parametrize("lines, under", [
    (["(1) A lender keeps a book.", "(2) It is blue.", "5. A fee is paid.", "It is small."], [1, 2]),
    (["4.1 A lender keeps a book.", "4.2 It is blue.", "5. A fee is paid."], [1, 2]),
    (["1. A lender keeps a book.", "2. It is blue.", "3. It is new.", "5. A fee is paid."], [1, 2, 3]),
    # nothing tells whether the fee is rule 5 or goes on with the list
    (["1. A book.", "2. A card.", "3. A list.", "4. A note.", "5. A fee."], [1, 2, 3, 4, 5]),
    (["A lender keeps a book.", "1. It is blue.", "2. It is new."], [1, 2, 3])])
def test_a_heading_with_a_number_limits_no_line_of_the_next_rule(lines, under):
    texts = ["# 4. Books (not applicable to a small lender)", *lines, "# B. Tokens", "9. A token is blue."]
    assert [at for at in range(len(texts)) if far(at, *texts) == [0]] == under


@pytest.mark.parametrize("heading, limits_it", [
    ("A. Books (other than those of a small lender)", True),
    ("A. Books of lenders (all but new ones, excluding small lenders)", True),
    ("A. Books (Applicable to a large lender and above)", True),
    ("A. Books [applicable for large lenders]", True),
    ("A. Books (large and middle lenders only)", True),
    ("A. Books applicable to a lender", False),
    ("A. Books (where they are applicable to a lender)", False),
    ("A. Books (they may only be blue)", False),
    ("A. Only books (of any kind)", False)])
def test_a_heading_says_in_brackets_whom_its_part_concerns(heading, limits_it):
    texts = [f"# {heading}", "5. A lender keeps a book.", "# B. Fees", "6. A fee is paid."]
    assert [far(at, *texts) for at in range(4)] == [[], [0] if limits_it else [], [], []]


# ------------------------------------------------------------------ elsewhere on the page


def book(said: str) -> list[str]:
    """Rules 5, 6, 6A and 7, and rule 9 that says ``said``."""
    return ["# A. Books", "5. A lender keeps a book.", "6. The book lists:", "(1) blue tokens;",
            "(2) red tokens.", "6A. It is closed at night.", "7. The fee is small.", "# B. Others",
            "9. This part has exceptions:", said, "(i) that is new; or", "(ii) that is small.",
            "10. A token is blue."]


@pytest.mark.parametrize("said, rules", [
    ("(1) Paragraph 6 shall not apply to a lender:", "6"),
    ("(1) The instructions in paragraph 6(1) above are not applicable to a lender:", "6"),
    ("(1) The duties, as set out in paragraphs 5 to 6 of these Directions, shall not be applicable:",
     "56"),
    ("(1) Paragraphs 5, 6 and 6A will not be mandatory for a lender:", "56A"),
    ("(1) The fee in paragraph 5 to paragraph 7 shall not apply to a lender:", "56A7"),
    ("(1) Notwithstanding the provisions contained in paragraph 7, or the proviso to paragraph 5:",
     "57"),
    ("(1) As an exception to paragraph 7, no fee is paid by a lender:", "7"),
    ("(1) These Directions except provisions contained in paragraph 5 and paragraph 7 shall apply to:",
     "57"),
    ("(1) These Directions except paragraph 6 shall be applicable to a lender:", "6"),
    ("(1) Nothing contained in paragraphs 5 to 6 of these Directions shall apply to a lender:", "56"),
    ("(1) Nothing in paragraph 7 shall be applicable to a lender:", "7"),
    ("(1) Nothing contained in paragraph 5 shall prevent a lender from closing a book:", "5"),
    ("(1) Nothing contained in paragraphs 5 to 3[6A] shall apply to a lender:", "56A"),
    ("(1) The week in paragraph 7 stands changed to a day for a lender:", "7"),
    ("(1) The fees under paragraph 5 and paragraph 7 above stand reduced for a lender:", "57"),
    ("(1) The week in paragraph 7 stands changed to that of paragraph 7 of the Token Directions:", "7"),
    ("(1) These tokens shall not be included in the book under paragraph 5 for a lender:", "5"),
    ("(1) Lost tokens do not attract the fee as per paragraph 7 for a lender:", "7"),
    ("(1) One that does not meet the duties set out in paragraphs 5 to 6 may be a lender:", "56"),
    ("(1) One that is not able to show a book, as asked for in paragraph 5, may be a lender:", "5"),
    ("(1) Paragraph 7 shall be applicable only to a lender:", "7"),
    ("(1) The duties in paragraphs 5 to 6 above shall only apply to a lender:", "56"),
    ("(1) The fee in paragraph 7 shall be applicable to a new lender only:", "7"),
    ("(1) The list in paragraph 6 of these Directions is available to a lender only if it asks:", "6"),
    ("(1) The duties in paragraph 5 shall apply exclusively to a lender:", "5"),
    ("(1) As to the duty in paragraph 5, it would suffice if a lender keeps a list:", "5"),
    ("(1) The tokens held in terms of paragraph 5 may be written back by a lender:", "5"),
    ("(1) The fee due under paragraph 7, along with all others, shall be reversed by a lender:", "7"),
    ("(1) The time in paragraph 7 may be extended by a lender:", "7"),
    ("(1) The duties contained in paragraph 6 shall lapse at once for a lender:", "6"),
    ("(1) What is said in paragraph 5 shall remain in force for a lender till the end of 2031:", "5"),
    ("(1) A lender is exempt from the duties set out in paragraph 5 if it is:", "5"),
    ("(1) A lender need not comply with paragraph 7 for a token:", "7"),
    ("(1) A lender shall not be required to follow paragraphs 5 and 6 for a token:", "56"),
    ("(1) In relaxation of paragraph 7, no fee is paid by a lender:", "7"),
    ("(1) In modification of paragraph 7, no fee is paid by a lender:", "7"),
    ("(1) In partial modification to the duties set out for it in paragraph 5, a lender keeps:", "5"),
    ("(1) A lender may exceed the red/blue sums, as set out in paragraph 5, by a tenth:", "5"),
    ("(1) These Directions apply now except paragraph 5, which shall come into effect in 2032:", "5"),
    (("(1) These apply now except for paragraph 5, which shall take effect in 2032, and paragraph 7, "
      "which shall take effect in 2033:"), "57"),
    ("(1) Paragraphs 5 and 6 shall come into force for a lender in 2032:", "56"),
    ("(1) The fee under paragraph 7 will be effective from 2032 for a lender:", "7"),
    ("(1) The fee in paragraph 7 shall be with immediate effect from 2032 for a lender:", "7"),
    ("(1) The duties in paragraphs 5 and 6 are subject to these terms for a lender:", "56"),
    ("(1) Paragraph 7 shall be subject to what a lender agrees to:", "7"),
    ("(1) Despite paragraph 7, no fee is paid by a lender:", "7"),
    ("(1) In lieu of the fee in paragraph 7, a rupee is paid by a lender:", "7"),
    ("(1) In place of the list in paragraph 6, a book is kept by a lender:", "6"),
    ("(1) A lender pays a rupee instead of the fee in paragraph 7:", "7"),
    ("(1) The time in paragraph 7 is reduced to a day for a lender:", "7"),
    ("(1) The fees in paragraphs 5 and 7 are raised for a lender:", "57"),
    ("(1) The fee in paragraph 7 will be increased for a lender:", "7"),
    ("(1) The fee in paragraph 7 is deferred for a lender:", "7"),
    ("(1) Paragraph 7 is suspended for a lender:", "7"),
    ("(1) The duty in paragraph 5 may be dispensed with by a lender:", "5"),
    ("(1) The sum in paragraph 5 may be exceeded by a lender:", "5"),
    ("(1) Paragraph 7 ceases to apply to a lender:", "7"),
    ("(1) The duty in paragraph 5 lapses for a lender:", "5"),
    ("(1) Paragraph 7 has no application to a lender:", "7"),
    ("(1) Paragraphs 5 and 6 do not extend to a lender:", "56"),
    ("(1) Paragraph 7 is not binding on a lender:", "7"),
    ("(1) A lender is relieved of the duty in paragraph 5 if it is:", "5"),
    ("(1) A lender may disregard paragraph 7 for a token:", "7"),
    ("(1) A lender may deviate from paragraph 7 for a token:", "7"),
    ("(1) A lender shall not be subject to paragraphs 5 to 6A if it is:", "56A"),
    ("(1) The fee under paragraph 7 is waived for a lender:", "7"),
    ("(1) Paragraphs 5 and 6 are relaxed for a lender:", "56"),
    ("(1) The duty stated in paragraph 5 shall cease for a lender:", "5"),
    ("(1) The list as per paragraph 6 will be valid until the end of 2031 for a lender:", "6"),
    ("(1) One that is unable to keep the book in paragraph 5 may be a lender:", "5"),
    ("(1) One that does not comply with paragraph 5 may be a lender:", "5"),
    ("(1) As per paragraph 6, it shall be sufficient if a lender lists the tokens:", "6"),
    ("(1) Paragraphs 5 through 6A shall not apply to a lender:", "56A"),
    ("(1) Paragraphs 5 & 7 shall not apply to a lender:", "57"),
    ("(1) Paragraphs 5-6 shall not apply to a lender:", "56"),
    ("(1) Paragraphs 5 \u2013 6A shall not apply to a lender:", "56A"),
    ("(1) Paragraph 6(1) and (2) shall not apply to a lender:", "6"),
])
def test_an_exception_elsewhere_that_names_the_rule_by_its_number(said, rules):
    texts = book(said)
    places = {"5": [1], "6": [2, 3, 4], "A": [5], "7": [6]}
    named = {at for rule in rules for at in places[rule]}
    assert {at for at in range(1, 7) if far(at, *texts) == [9, 10, 11]} == named
    assert {at for at in range(1, 7) if far(at, *texts)} == named
    assert far(12, *texts) == []


@pytest.mark.parametrize("said", [
    "(1) A lender under paragraph 6 of the Test Bank (Tokens) Directions, 2031 shall not apply:",
    "(1) These Directions shall not apply to a lender as defined in paragraph 6:",
    "(1) Apart from the lists in paragraph 6 above, where a lender is not required to keep a book:",
    "(1) Notwithstanding the above, the duty in paragraph 6 falls on a lender:",
    "(1) Section 6 shall not apply to a lender:",
    "(1) Notwithstanding paragraph 6 of the Directions, no fee is paid by a lender:",
    "(1) In modification of paragraph 6 of the Directions, no fee is paid by a lender:",
    "(1) No fee paid by a lender may exceed the one in paragraph 6:",
    "(1) A fee may not exceed the one in paragraph 6:",
    "(1) A lender under paragraph 6 is subject to a fee:",
    "(1) Nothing contained in paragraph 6 of the Test Bank (Tokens) Directions, 2031 shall apply:",
    "(1) Nothing in paragraph 6 shall change how the fee is paid by a lender:",
    "(1) These Directions except paragraph 6 shall not apply to a lender:",
    "(1) All duties except those listed in paragraphs 5 to 6 above will not be applicable to a lender:",
    "(1) Paragraph 6 shall be applicable to a lender that keeps only blue tokens:",
    "(1) Only paragraph 6 shall be applicable to a lender:",
    "(1) The fee under paragraph 6 shall be paid by a lender until the end of 2031:",
    "(1) The duties in paragraph 6 shall remain in force for a lender:",
    "(1) A lender, as in paragraph 6, holds tokens that may be reversed:",
    "(1) Paragraph 6 stands changed as follows:",
    "(1) Paragraph 6 shall be replaced by:",
    "(1) A lender is not relieved of the duties in paragraph 6:",
    "(1) Despite paragraph 6 of the Directions, no fee is paid by a lender:",
    "(1) A lender is not exempt from the duties in paragraph 6:",
    "(1) A lender is exempt from these Directions except paragraph 6:",
    "(1) A lender that is not required to keep tokens listed in paragraph 6 pays a fee:",
    "(1) A lender is not able to pay the fee. Paragraph 6 lists the tokens:"])
def test_a_number_that_the_sentence_does_not_limit(said):
    assert [at for at in range(1, 7) if far(at, *book(said))] == []


@pytest.mark.parametrize("named", ["paragraph 5", "paragraphs 4 to 6"])
def test_a_number_that_the_rule_takes_from_another_document(named):
    texts = ["5. A lender keeps a book.",
             f"9. A lender follows {named} of the Test Bank (Tokens) Directions, 2031.",
             "Provided that paragraph 5 is not applicable to a small lender."]
    found = Limits(page(*texts))
    assert found.of(0) == []
    assert [x.first for x in found.of(1)] == [2]


def test_an_exception_elsewhere_that_is_a_rule_is_shown_whole():
    texts = ["5. A lender keeps a book.", "6. Notwithstanding paragraph 5, no book is kept by:",
             "(1) a small lender;", "(2) a new lender.", "Explanation: New is a lender of this year.",
             "The list is blue.", "7. A fee is paid."]
    assert far(0, *texts) == [1, 2, 3, 4, 5]


def test_an_exception_to_an_exception_comes_with_it():
    texts = ["5. A lender keeps a book.", "6. Paragraph 5 shall not apply to a small lender.",
             "7. Paragraph 6 shall not apply to a lender of blue tokens.",
             "8. Paragraph 7 shall not apply to a lender that is closed.", "9. A fee is paid."]
    assert [far(at, *texts) for at in range(5)] == [[1, 2, 3], [2, 3], [3], [], []]


def test_two_rules_that_except_each_other_are_not_followed_round():
    texts = ["5. Paragraph 6 shall not apply to a small lender.",
             "6. Paragraph 5 shall not apply to a lender of blue tokens."]
    assert [far(at, *texts) for at in range(2)] == [[1], [0]]


def test_a_number_that_two_rules_have_may_change_both():
    texts = ["2. This Direction is about books.", "# Test Bank (Tokens) Directions, 2031",
             "1. A lender keeps a book.", "2. The book is blue.",
             "3. Paragraph 2 shall not apply to a small lender, and paragraph 8 shall not apply at all.",
             "4. Paragraph 1 shall not apply to a new lender."]
    assert [far(at, *texts) for at in range(6)] == [[], [], [5], [], [], []]
    assert [may_change(at, *texts) for at in range(6)] == [[4], [], [], [4], [], []]


def test_a_number_inside_a_range_that_two_rules_have_may_change_both():
    texts = ["1. This Direction is about books.", "2. It is short.",
             "# Test Bank (Tokens) Directions, 2031", "2. A lender keeps a book.", "3. The book is blue.",
             "4. Paragraphs 1 to 3 shall not apply to a small lender."]
    assert [far(at, *texts) for at in range(6)] == [[5], [], [], [], [5], []]
    assert [may_change(at, *texts) for at in range(6)] == [[], [5], [], [5], [], []]


def test_a_range_that_ends_with_a_number_of_no_rule_may_change_the_rules_in_it():
    texts = ["1. This Direction is about books.", "2. A lender keeps a book.", "3. The book is blue.",
             "9. Paragraphs 2 to 5 shall not apply to a small lender."]
    assert [far(at, *texts) for at in range(4)] == [[], [], [], []]
    assert [may_change(at, *texts) for at in range(4)] == [[], [3], [3], []]


def test_an_exception_that_names_its_own_rule_is_not_elsewhere():
    texts = ["5. A lender has two duties:", "(1) It keeps a book.",
             "(2) Paragraph 5 shall not apply to a small lender.", "6. A token is blue."]
    assert limits(1, *texts) == [2]
    assert far(1, *texts) == []


# ------------------------------------------------------------------ on the date asked about


def test_a_page_read_once_has_the_same_opening_lines_as_each_line_by_itself():
    d = book_of("These words come first:", "(1) a book;", "(2) a list.", *LIST, "| Token | Fee", "| (1) blue | 1",
                "Provided that a small lender keeps:", "(a) a card; or", "(b) a note.", "# B. Fees",
                "6. A fee is paid by:", "(1) a lender.", "7. A token is blue.")
    graph, places = Graph(Snapshot(docs=[d])), range(len(d.paragraphs))
    found = [lines_in_force(graph, d.doc_id, [i], AFTER, None).openers for i in places]
    assert found == [openers(d.paragraphs, i) for i in places]
    assert [len(x) for x in found] == [0, 1, 1, 0, 1, 2, 2, 1, 0, 0, 0, 2, 2, 0, 0, 1, 0]


def shown(at: int, day: date, *texts: str, gone: str | None = None) -> list[tuple[str, bool]]:
    """The text of each exception shown for the line ``at`` on ``day``, and whether it stands elsewhere. ``gone``:
    the paragraph that another Direction withdrew on 2026-02-01."""
    d = book_of(*texts)
    other = dataclasses.replace(d, doc_id="rbi:md:2", rbi_id=2, paragraphs=[])
    edges = [constructed_edge("WITHDRAWN_BY", "rbi:md:2", gone, date(2026, 2, 1))] if gone else []
    graph = Graph(Snapshot(docs=[d, other], edges=edges))
    found = limits_in_force(Limits(d.paragraphs), [at], graph, "rbi:md:1", day, None)
    return [(x.text, x.far) for x in found]


BEFORE, AFTER = date(2026, 1, 15), date(2026, 7, 1)
RULE = ("5. A lender keeps a book.", "Provided that a small lender may keep a list.",
        "Provided further that the list is blue.", "6. A fee is paid.")


def test_an_exception_withdrawn_before_the_date_is_not_shown():
    first, second = ((t, False) for t in RULE[1:3])
    assert shown(0, BEFORE, *RULE, gone="rbi:md:1/0002") == [first, second]
    assert shown(0, AFTER, *RULE, gone="rbi:md:1/0002") == [second]


def test_an_exception_added_after_the_date_is_not_shown():
    added = "1[Provided that a small lender may keep a list.]"
    texts = [RULE[0], added, "6. A fee is paid.", "^1 Added with effect from March 10, 2026."]
    assert shown(0, date(2026, 3, 9), *texts) == []
    assert shown(0, date(2026, 3, 10), *texts) == [(added, False)]


def test_an_exception_whose_first_line_is_withdrawn_is_gone_with_all_its_lines():
    texts = ["5. A lender keeps a book.", "Provided that,", "a small lender may keep a list.",
             "6. A fee is paid."]
    assert shown(0, BEFORE, *texts, gone="rbi:md:1/0002") == [("\n".join(texts[1:3]), False)]
    assert shown(0, AFTER, *texts, gone="rbi:md:1/0002") == []


def test_one_withdrawn_line_of_an_exception_is_left_out():
    texts = ["5. A lender keeps a book.", "This rule shall not apply to:", "(1) a small lender;",
             "(2) a new lender.", "6. A fee is paid."]
    assert shown(0, AFTER, *texts, gone="rbi:md:1/0003") == [(f"{texts[1]}\n{texts[3]}", False)]


def test_an_exception_elsewhere_has_to_be_in_force_too():
    texts = ["5. A lender keeps a book.", "6. Paragraph 5 shall not apply to a small lender."]
    assert shown(0, BEFORE, *texts, gone="rbi:md:1/0002") == [(texts[1], True)]
    assert shown(0, AFTER, *texts, gone="rbi:md:1/0002") == []


def test_an_exception_goes_when_the_line_that_opens_its_list_does():
    texts = ["5. A lender keeps a book.", "9. This part has exceptions:",
             "(1) Paragraph 5 shall not apply to a small lender."]
    assert shown(0, BEFORE, *texts, gone="rbi:md:1/0002") == [(texts[2], True)]
    assert shown(0, AFTER, *texts, gone="rbi:md:1/0002") == []


def test_the_exceptions_of_two_quoted_lines_are_shown_once_and_never_a_quoted_line():
    d = book_of(*LIST, "Provided that a lost token is left out.", "Note: Red is a colour.")
    graph = Graph(Snapshot(docs=[d]))
    for quoted, ids in (([1, 4], [6, 7]), ([4, 5], [7])):
        found = limits_in_force(Limits(d.paragraphs), quoted, graph, "rbi:md:1", AFTER, None)
        assert [x.para_ids for x in found] == [[f"rbi:md:1/{n:04d}"] for n in ids]


def test_an_exception_inside_another_is_shown_once():
    texts = ["5. A lender keeps a book.", "Provided that a small lender keeps:", "(a) a list; or",
             "Provided that the list is closed at night.", "(b) a card.", "6. A fee is paid."]
    d = book_of(*texts)
    got = limits_in_force(Limits(d.paragraphs), [0, 2], Graph(Snapshot(docs=[d])), "rbi:md:1", AFTER, None)
    assert [[i[-1] for i in x.para_ids] for x in got] == [["2", "4", "5"]]


def test_an_exception_in_a_list_brings_the_line_that_opens_the_list():
    texts = ["5. A lender keeps a book.", "6. These lenders have it easier:", "(a) small ones:",
             "(i) paragraph 5 shall not apply to them;", "(ii) they pay no fee.", "7. A fee is paid."]
    d = book_of(*texts)
    [one] = limits_in_force(Limits(d.paragraphs), [0], Graph(Snapshot(docs=[d])), "rbi:md:1", AFTER, None)
    assert one.para_ids == ["rbi:md:1/0004"] and one.text == texts[3]
    assert one.openers == [("rbi:md:1/0002", texts[1]), ("rbi:md:1/0003", texts[2])]


def test_a_quoted_line_is_not_repeated_as_the_line_that_opens_an_exception():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "(2) red ones, but this shall not apply to:",
                "(a) small lenders;", "6. A fee is paid.")
    [one] = limits_in_force(Limits(d.paragraphs), [0, 1], Graph(Snapshot(docs=[d])), "rbi:md:1", AFTER, None)
    assert one.para_ids == ["rbi:md:1/0003", "rbi:md:1/0004"] and one.openers == []


def test_an_exception_changed_in_part_says_so():
    d = dataclasses.replace(book_of(*RULE), version_date=date(2024, 1, 1))
    other = dataclasses.replace(d, doc_id="rbi:md:2", rbi_id=2, paragraphs=[])
    edge = constructed_edge("AMENDS", "rbi:md:2", "rbi:md:1/0003", date(2026, 2, 1))
    graph = Graph(Snapshot(docs=[d, other], edges=[edge]))
    [first, second] = limits_in_force(Limits(d.paragraphs), [0], graph, "rbi:md:1", AFTER, None)
    assert first.notes == []
    assert second.notes == [Note(
        "rbi:md:1/0003", "changed in part by rbi:md:2 from 2026-02-01; the rest may still hold")]


# ------------------------------------------------------------------ rules that only name it


def quoted_rule(at: int, *texts: str, day: date = AFTER, gone: str | None = None,
                quoted: tuple[int, ...] = ()) -> QuotedRule:
    """What a reader sees with the quoted line ``at``. ``quoted``: what is quoted with it. ``gone`` as in
    ``shown``."""
    d = book_of(*texts)
    other = dataclasses.replace(d, doc_id="rbi:md:2", rbi_id=2, paragraphs=[])
    edges = [constructed_edge("WITHDRAWN_BY", "rbi:md:2", gone, date(2026, 2, 1))] if gone else []
    graph = Graph(Snapshot(docs=[d, other], edges=edges))
    return rules_quoted(Limits(d.paragraphs), [at, *quoted], graph, "rbi:md:1", day, None)[0]


def named_in(at: int, *texts: str, **how) -> list[int]:
    """The places of the lines listed under the quoted line ``at`` because they name the number of its rule."""
    return [int(i[-4:]) - 1 for i in quoted_rule(at, *texts, **how).named_in]


def clerk(does: str) -> list[str]:
    """Rules 5, 6, 6A and 7, and rule 9 with an item that says what a clerk ``does``."""
    return ["# Chapter II - Books", "5. A lender keeps a book.", "6. The book lists:", "(1) blue tokens;",
            "(2) red tokens.", "6A. It is closed at night.", "7. The fee is small.", "# Chapter III - Clerks",
            "9. Each day a clerk:", does, "(2) goes home.", "10. A token is blue."]


@pytest.mark.parametrize("does, rules", [
    ("(1) signs the book of paragraph 5;", "5"),
    ("(1) reads paragraphs 5 to 6A aloud;", "5 6 6A"),
    ("(1) reads paragraphs 5, 6(2) and 7 of these Directions aloud;", "5 6 7"),
    ("(1) reads paragraphs 5 to7 aloud;", "5 6 6A 7"),
    ("(1) reads paragraph 5 and / or 7 aloud;", "5 7"),
    ("(1) reads paragraphs 5 to  [6A] and 7 aloud;", "5 6 6A 7"),
    ("(1) counts the tokens of paragraph-6(2);", "6"),
    ("(1) counts the tokens of para no. 6;", "6"),
    ("(1) takes the fee of section 7 of these Directions;", "7"),
    ("(1) takes the fee of clause 7 of these Directions;", "7"),
    ("(1) reads paragraphs 6 and 7 of Chapter II aloud;", "6 7"),
    ("(1) takes the fee of paragraph 7 of the Master Directions;", "7"),
    ("(1) takes the fee of paragraph 7 of the MD;", "7"),
    ("(1) reads the Invented Loan Directions, 2025 and paragraph 5;", "5"),
    ("(1) counts what was lent on March 31, 2025 under paragraph 5;", "5"),
    ("(1) reads paragraph 5 of the Invented Loan Directions and takes the fee of paragraph 7;", "7"),
    ("(1) signs the book of paragraph 5 and reads paragraph 5 of the Invented Loan Directions;", "5"),
    # these are numbers of another document, and one that no rule of the page has
    ("(1) reads paragraphs 5 to 7 of the Invented Loan Directions aloud;", ""),
    ("(1) reads paragraph 5 of the Master Direction on Cards aloud;", ""),
    ("(1) reads section 5 of the Invented Cards Act aloud;", ""),
    ("(1) reads paragraph 6 except 6(2) of the Invented Loan Directions aloud;", ""),
    ("(1) reads the Invented Loan Directions, 2025 except paragraphs 5 to 7;", ""),
    ("(1) reads the Invented Loan Directions, 2025, excluding what is contained in paragraph 5;", ""),
    ("(1) reads the Invented Loan Directions, 2025, under the proviso to paragraph 5;", ""),
    ("(1) reads paragraph 8 aloud;", ""),
])
def test_a_rule_that_only_names_another_by_its_number_is_listed(does, rules):
    for rule, lines in {"5": [1], "6": [2, 3, 4], "6A": [5], "7": [6], "9": [8, 9, 10], "10": [11]}.items():
        for at in lines:
            assert named_in(at, *clerk(does)) == [9] * (rule in rules.split()), (rule, at)


def test_a_number_that_the_naming_rule_took_from_another_document_before():
    texts = ["5. A lender keeps a book.", "9. A clerk reads paragraph 5 of the Invented Loan Directions:",
             "(1) with paragraph 5 goes a card."]
    assert named_in(0, *texts) == []


def test_numbers_under_a_line_that_gives_them_to_another_document():
    texts = ["5. A lender keeps a book.", "9. A clerk knows the following provisions of the Invented Loan Directions, 2025:",
             "(1) cards (paragraphs 4 to 7);", "(2) what a clerk under paragraph 5 does."]
    assert named_in(0, *texts) == []
    for says in ("9. A clerk knows the following provisions of these Directions:",
                 "9. The duties of a clerk, as amended from time to time, are as under:"):
        assert named_in(0, texts[0], says, *texts[2:]) == [2]


@pytest.mark.parametrize("says", ["These Amendment Directions modify the Invented Loan Directions, 2025 as under:",
                                  "The Directions are amended as provided below:"])
def test_an_amendment_names_the_rules_it_quotes_and_not_its_own(says):
    texts = ["3. The Amendment Directions begin in May.", f"4. {says}", "(1) Paragraph 3 loses the word blue.",
             "(2) Paragraphs 8A and 8B come in as under:", "8A. A token is blue.", "8B. A card is red.",
             "5. A fee is paid."]
    assert named_in(0, *texts) == named_in(6, *texts) == []
    assert named_in(4, *texts) == named_in(5, *texts) == [3]
    assert named_in(4, *texts[:5]) == [3]  # no later number shows that 8A is quoted


def test_each_rule_is_listed_once_and_in_the_order_of_the_page():
    texts = ["4. A clerk has the key of paragraph 5.", "5. A lender keeps a book:", "(1) as in paragraph 5(2); or",
             "(2) on a card.", "# Chapter III - Cards", "(Paragraph 5 is about cards too.)", "7. A card is:",
             "(1) as big as the book of paragraph 5;", "(2) as blue as the book of paragraph 5.", "8. The fees:",
             "| Card | As in paragraph 5 |", "| Book | As in paragraph 5 |", "# Annex II (see paragraph 5)",
             "A card is blue."]
    assert named_in(1, *texts) == named_in(2, *texts) == named_in(3, *texts) == [0, 5, 7, 10, 12]


def test_what_is_shown_as_a_limit_or_a_guess_is_not_listed_too():
    texts = ["5. A lender keeps a book.", "6. Paragraph 5 shall not apply to a new lender.",
             "7. A small lender need not sign the book of paragraph 5.", "8. For the cards of paragraph 5:",
             "(1) paragraph 5 shall not apply on Sundays;", "(2) the fee is that of paragraph 5."]
    d = book_of(*texts)
    [rule] = rules_quoted(Limits(d.paragraphs), [0], Graph(Snapshot(docs=[d])), "rbi:md:1", AFTER, None)
    assert [x.text for x in rule.limits] == [texts[1], texts[4]] and rule.limits[1].openers[0][1] == texts[3]
    assert [x.text for x in rule.may_change] == [texts[2]]
    # rule 8 is shown in part only, and what else it says of rule 5 is not
    assert named_in(0, *texts) == [5]
    assert named_in(0, *texts[:5]) == []


def test_each_quoted_paragraph_has_its_own_list():
    d = book_of("5. A lender keeps a book.", "6. A fee is paid.",
                "7. Paragraph 5 shall not apply to one that has paid the fee of paragraph 6.")
    five, six = rules_quoted(Limits(d.paragraphs), [0, 1], Graph(Snapshot(docs=[d])), "rbi:md:1", AFTER, None)
    assert ([x.para_ids for x in five.limits], five.named_in) == ([["rbi:md:1/0003"]], [])
    assert (six.limits, six.named_in) == ([], ["rbi:md:1/0003"])


def test_a_line_that_is_quoted_too_is_not_listed():
    texts = ["5. A lender keeps a book.", "6. A clerk signs the book of paragraph 5."]
    assert named_in(0, *texts) == [1]
    assert named_in(0, *texts, quoted=(1,)) == []


def test_a_rule_that_only_names_another_is_listed_by_a_line_in_force_on_the_date():
    texts = ["5. A lender keeps a book.", "6. A clerk:", "(1) signs the book of paragraph 5;",
             "(2) reads paragraph 5 aloud."]
    assert named_in(0, *texts, day=BEFORE, gone="rbi:md:1/0003") == [2]
    assert named_in(0, *texts, gone="rbi:md:1/0003") == [3]
    assert named_in(0, *texts, gone="rbi:md:1/0002") == []
    added = [texts[0], "1[6. A clerk signs the book of paragraph 5.]", "7. A fee is paid.",
             "^1 Added with effect from March 10, 2026."]
    assert named_in(0, *added, day=date(2026, 3, 9)) == []
    assert named_in(0, *added, day=date(2026, 3, 10)) == [1]


# ------------------------------------------------------------------ the rules under the same heading


def same_heading(at: int, *texts: str, **how) -> list[int]:
    """The places of the rules listed under the quoted line ``at`` because they stand under the same heading."""
    return [int(i[-4:]) - 1 for i in quoted_rule(at, *texts, **how).same_heading]


def test_the_other_rules_under_the_smallest_heading_are_listed_by_their_first_line():
    texts = ["# Chapter II - Books", "4. A clerk has a key.", "# A. Blue books", "5. A lender keeps a book of:",
             "(1) tokens;", "(2) cards.", "6. The hours are:", "| Night | From nine |", "7. A fee is paid.",
             "It is small.", "# B. Red books", "8. A red book is thin."]
    assert [same_heading(at, *texts) for at in range(12)] == [
        [], [], [6, 8], *[[6, 8]] * 3, *[[3, 8]] * 2, *[[3, 6]] * 2, [], []]


def test_a_heading_inside_a_rule_parts_it_from_no_rule_behind_it():
    texts = ["# Books", "5. A lender keeps a book.", "# Case 1", "A token is lost.", "6. It is closed at night.",
             "# 7. Fees", "A fee is paid.", "8. A card is blue."]
    assert [same_heading(at, *texts) for at in (1, 3)] == [[4, 5, 7]] * 2
    assert (same_heading(4, *texts), same_heading(7, *texts)) == ([1, 5, 7], [1, 4, 5])
    assert same_heading(6, *texts) == []  # rule 7 is all that stands under its own heading


def test_the_rules_that_an_amendment_quotes_under_a_heading():
    texts = ["# Changes", "3. This chapter is inserted:", "# Chapter IIA - Cards", "8A. A card is blue.",
             "8B. A card is thin.", "4. These Directions begin in May."]
    assert same_heading(3, *texts) == [4] and same_heading(4, *texts) == [3]
    assert same_heading(1, *texts) == [5] and same_heading(5, *texts) == [1]


def test_a_rule_inside_another_is_listed_beside_the_rules_of_its_level():
    texts = ["# Books", "5. A lender has:", "5.1 A book.", "5.2 A card.", "6. A clerk has:", "6.1 A key.",
             "6.2 A pen."]
    assert same_heading(1, *texts) == [4]  # what stands inside rule 5 is where it goes on
    assert same_heading(2, *texts) == [1, 3, 4]
    assert same_heading(5, *texts) == [1, 4, 6]


def test_text_under_no_number_is_a_rule_too_and_a_note_at_the_foot_is_not():
    texts = ["# Books", "This part is for a large lender.", "It is new.", "5. A lender keeps a book.",
             "6. A fee is paid.", "^1 Added in May.", "^2 Added in June."]
    assert [same_heading(at, *texts) for at in range(7)] == [[3, 4], [3, 4], [3, 4], [1, 4], [1, 3], [], []]


def test_rules_under_no_heading_have_no_list():
    assert same_heading(0, "5. A lender keeps a book.", "6. A fee is paid.", "# Cards", "7. A card is blue.") == []


def test_a_rule_that_is_shown_or_named_already_is_not_listed_again():
    texts = ["# Books", "5. A lender keeps a book.", "6. Paragraph 5 shall not apply to a new lender.",
             "7. A small lender need not sign it.", "8. A clerk:", "(1) reads paragraph 5 aloud;", "9. For cards:",
             "(1) paragraph 5 shall not apply on Sundays;", "10. A card is blue.",
             "Provided that nothing in paragraph 5 shall apply to it.", "11. A fee is paid."]
    rule = quoted_rule(1, *texts)
    assert [x.text for x in rule.limits] == [texts[2], texts[7], texts[9]]
    assert [x.text for x in rule.may_change] == [texts[3]] and rule.named_in == ["rbi:md:1/0006"]
    assert same_heading(1, *texts) == [8, 10]  # of rule 10 the reader sees only the proviso
    assert same_heading(1, *texts, quoted=(10,)) == [8]


def test_a_rule_under_the_same_heading_is_listed_if_it_is_in_force_on_the_date():
    texts = ["# Books", "5. A lender keeps a book.", "6. A fee is paid.", "7. A card is blue."]
    assert same_heading(1, *texts, day=BEFORE, gone="rbi:md:1/0003") == [2, 3]
    assert same_heading(1, *texts, gone="rbi:md:1/0003") == [3]
    added = [*texts[:2], "1[6. A fee is paid.]", texts[3], "^1 Added with effect from March 10, 2026."]
    assert same_heading(1, *added, day=date(2026, 3, 9)) == [3]
    assert same_heading(1, *added, day=date(2026, 3, 10)) == [2, 3]


# ------------------------------------------------------------------ over the local collection

# how a passage begins that starts with an exception to the rule in the passage before it; this is
# the pattern they were first counted with, on purpose not the module's own
PARTED = re.compile(
    r"[\W_]*(?:\d+\[)?[\W_]*(?:(?:\(\s*(?:\d{1,3}|[A-Za-z]{1,4})\s*\)|(?:\d{1,3}|[ivxl]{1,5}|[A-Za-z])"
    r"[.)])[\W_]*){0,2}(?:provided\b(?!\s+(?:by|with|to|under)\b)"
    r"|(?:however|exceptions?|exempt(?:ions?|ed)?|(?P<self>except|unless)|notwithstanding(?!\s+such\s+repeal)"
    r"|nothing\s+(?:contained\s+|stated\s+)?in)\b"
    r"|(?:foot)?notes?\b\s*(?:[-\u2013\u2014:.,(]|\d|$|that\b)|n\.\s?b\.|explanat(?:ions?|ory)\b)",
    re.IGNORECASE)


def test_local_corpus_parted_exceptions_are_carried_by_the_rule_before_them():
    if not (ROOT / SNAPSHOT_DIR / "docs.jsonl").exists():
        pytest.skip("the parsed corpus is not in the repo: `inforce parse` writes it locally")
    snap = read_snapshot(ROOT / SNAPSHOT_DIR)
    graph, docs = Graph(snap), {d.doc_id: d for d in snap.docs}
    pages: dict[str, Limits] = {}
    carried, not_reached, not_shown = 0, [], []
    for before, passage in pairwise(index_chunks(snap, load_tokenizer())):
        d = docs[passage.doc_id]
        if before.doc_id != d.doc_id or graph.status_on(d.doc_id, date(2026, 12, 25)).status != "in_force":
            continue
        at = next(i for i, p in enumerate(d.paragraphs) if p.end > passage.start)
        begins = PARTED.match(passage.text)
        if begins is None or d.paragraphs[at].kind == "heading":
            continue
        limits = pages.setdefault(d.doc_id, Limits(d.paragraphs))
        if limits.rules.number(at) is not None:
            continue  # a next rule is no part of the rule before it, whatever its first word
        rule = [i for i, p in enumerate(d.paragraphs[:at]) if p.end > before.start and p.kind != "heading"]
        if not any(limits.rules.reach(i).last >= at for i in rule):
            not_reached.append(passage.chunk_id)
        elif begins["self"]:
            assert limits.rules.is_item(at)  # an item that speaks of itself only
        elif not any(x.first <= at <= x.last for i in rule for x in limits.of(i)):
            not_shown.append(passage.chunk_id)
        else:
            carried += 1
    assert not_reached == not_shown == []
    assert carried > 80
