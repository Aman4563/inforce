"""Pages whose rule is in a file that is not held. The pages here are made up, but for the last test."""

from datetime import date
from pathlib import Path

import pytest
from graph_fixtures import invented

from inforce.graph.cover import encloses, is_cover
from inforce.store import read_snapshot

SNAPSHOT = Path("data/snapshot/rbi")
LETTER = "It has been decided that every made-up firm shall keep a token."


def page(*blocks):
    return invented("rbi:nt:90088", *blocks, title="A made-up circular", issued=date(2031, 1, 4))


@pytest.mark.parametrize("blocks", [
    [LETTER, "The amending Notification No. 9 is enclosed for compliance."],
    [LETTER, "A copy is  forwarded\nherewith for your information."],
    [LETTER, "We enclose a copy of the Notification."],
    [LETTER, "The amending Notification No. 9 is attached."],
    ["The Bank hereby issues the Token Directions, 2031 hereinafter specified."],
    [LETTER, "Copies are enclosed.", "Please tell us when you have this letter.", "Yours faithfully"],
])
def test_a_page_that_ends_after_it_gives_a_text_is_a_cover_note(blocks):
    assert is_cover(page(*blocks))


@pytest.mark.parametrize("blocks", [
    [LETTER],
    [LETTER, "Copies are enclosed.", "NOTIFICATION No. 9", "Every firm shall keep two tokens."],
    ["The Bank hereby issues the Token Directions, 2031 hereinafter specified.", "1. A firm shall keep a token."],
    [LETTER, "Copies are enclosed.", "The Reserve Bank hereby amends its Directions as follows.", "In para 3, for one read two."],
    [LETTER, "A firm has to apply in the enclosed format.", "Annex", "Name of the firm:"],
])
def test_a_page_that_has_its_text_is_none(blocks):
    assert not is_cover(page(*blocks))


def test_a_letter_that_first_says_what_changes_is_no_cover_note_but_encloses_a_text():
    told = page("Dear Sirs,", LETTER, "2. A token may be of paper from 1 May 2031.", "3. The amending Notification No. 9 is enclosed.")
    assert encloses(told) == "letter" and not is_cover(told)
    # the first paragraph of all has no number, and one that comes after says no more than what the enclosed text is about
    bare = page("Dear Sirs,", LETTER, "2. The amending Notification No. 9 is enclosed.", "3. Please tell us when you have it.")
    assert encloses(bare) == "cover" and is_cover(bare)
    # and where the text stands on the page, there is nothing to say
    assert encloses(page(LETTER, "2. A token may be of paper.", "3. Copies are enclosed.", "Every firm shall keep two.")) is None


@pytest.mark.raw
def test_seven_of_the_held_pages_give_a_text_that_is_not_on_them():
    """Each was read."""
    if not (SNAPSHOT / "docs.jsonl").exists():
        pytest.skip("no snapshot")
    docs = read_snapshot(SNAPSHOT).docs
    assert len(docs) == 256
    assert {d.doc_id for d in docs if encloses(d) == "cover"} == {
        "rbi:nt:12550", "rbi:nt:12030", "rbi:nt:4290", "rbi:nt:8706"}
    assert {d.doc_id for d in docs if encloses(d) == "letter"} == {"rbi:nt:2659", "rbi:nt:6892", "rbi:nt:709"}
