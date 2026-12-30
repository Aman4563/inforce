"""Pages whose rule is in a file that is not held. The pages here are made up, but for the last test."""

from datetime import date
from pathlib import Path

import pytest
from graph_fixtures import invented

from inforce.graph.cover import is_cover
from inforce.store import read_snapshot

SNAPSHOT = Path("data/snapshot/rbi")
LETTER = "It has been decided that every made-up firm shall keep a token."


def page(*blocks):
    return invented("rbi:nt:90088", *blocks, title="A made-up circular", issued=date(2031, 1, 4))


@pytest.mark.parametrize("blocks", [
    [LETTER, "The amending Notification No. 9 is enclosed for compliance."],
    [LETTER, "A copy is  forwarded\nherewith for your information."],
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


@pytest.mark.raw
def test_seven_of_the_held_pages_are_cover_notes():
    """Each was read. Those after the first four also say in the letter what changes."""
    if not (SNAPSHOT / "docs.jsonl").exists():
        pytest.skip("no snapshot")
    docs = read_snapshot(SNAPSHOT).docs
    assert len(docs) == 256
    assert {d.doc_id for d in docs if is_cover(d)} == {
        "rbi:nt:12550", "rbi:nt:12030", "rbi:nt:4290", "rbi:nt:8706",
        "rbi:nt:2659", "rbi:nt:6892", "rbi:nt:709"}
