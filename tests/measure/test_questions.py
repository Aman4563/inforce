"""Only questions that the owner has confirmed are measured. Each way in for another one is tried here,
on the invented set, whose files are made by the same code as the owner's."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest

from inforce.eval import public
from inforce.eval.files import read_records, write_records
from inforce.eval.gold import GoldItem
from inforce.measure import invented, material
from inforce.measure.questions import Unconfirmed, confirmed
from inforce.store import Snapshot


@pytest.fixture
def paths(tmp_path):
    return invented.write(tmp_path, each=2)


def read(paths, snap=None):
    return confirmed(paths["items"], paths["accepted"], paths["rejected"], snap or invented.snapshot(),
                     invented.graph())


def change(path, n: int, **over) -> str:
    records = read_records(path)
    records[n] = {**records[n], **over}
    write_records(path, records)
    return records[n]["id"]


def test_confirmed_questions_come_with_their_quotes_and_their_part(paths):
    items = read(paths)
    assert len(items) == 12 and items == sorted(items, key=lambda it: it.id)
    assert {it.split for it in items} == {"dev", "test"}
    asked = {it.id: it for it in invented.questions(each=2)}
    for it in items:
        assert it.question == asked[it.id].question
        assert [c.quote for c in it.citations] == [c.quote for c in asked[it.id].citations]


def test_no_file_and_an_empty_one_hold_no_confirmed_question(paths):
    write_records(paths["items"], [])
    with pytest.raises(Unconfirmed, match="no confirmed question"):
        read(paths)
    paths["items"].unlink()
    with pytest.raises(Unconfirmed, match="no confirmed question"):
        read(paths)


def test_without_the_owners_answers_nobody_can_tell(paths):
    paths["accepted"].unlink()
    with pytest.raises(Unconfirmed, match="the owner's answers are not here"):
        read(paths)


def test_a_question_that_the_owner_did_not_accept(paths):
    records = read_records(paths["accepted"])
    write_records(paths["accepted"], records[1:])
    with pytest.raises(Unconfirmed, match=records[0]["id"]):
        read(paths)


def test_a_draft_put_among_the_accepted_answers(paths):
    """It has no seal. With a seal made by hand it still lacks who checked it."""
    docs = {d.doc_id: d for d in invented.snapshot().docs}
    draft = next(it for it in invented.questions() if it.type == "single_fact")
    without = {k: v for k, v in draft.provenance.items() if k not in ("checker", "checked_on", "minutes")}
    for it in (draft, public.pinned(dataclasses.replace(draft, provenance=without), docs)):
        invented.write(paths["accepted"].parent, each=2)
        rest = [r for r in read_records(paths["accepted"]) if r["id"] != it.id]
        write_records(paths["accepted"], [*rest, it.to_dict()])
        with pytest.raises(Unconfirmed, match=it.id):
            read(paths)


def test_an_answer_that_was_changed_after_the_owner_accepted_it(paths):
    changed = change(paths["accepted"], 3, answer="Something else.")
    with pytest.raises(Unconfirmed, match=changed):
        read(paths)


def test_the_seal_shows_a_change_that_was_made_in_both_files(paths):
    """Then the two agree, and nothing but the seal tells."""
    changed = change(paths["items"], 0, answer="Something else.")
    (n,) = [n for n, r in enumerate(read_records(paths["accepted"])) if r["id"] == changed]
    change(paths["accepted"], n, answer="Something else.")
    with pytest.raises(Unconfirmed, match=changed):
        read(paths)


def test_the_seal_shows_a_change_that_the_public_file_does_not_hold(paths):
    record = read_records(paths["accepted"])[0]
    change(paths["accepted"], 0, provenance={**record["provenance"], "checked_on": "2020-01-01"})
    with pytest.raises(Unconfirmed, match=record["id"]):
        read(paths)


@pytest.mark.parametrize("over", [{"question": "What else?"}, {"as_of": "2020-01-01"}, {"entity": "nbfc"}])
def test_a_public_question_that_is_not_as_the_owner_accepted_it(paths, over):
    changed = change(paths["items"], 0, **over)
    with pytest.raises(Unconfirmed, match=changed):
        read(paths)


def test_a_question_moved_to_the_other_part_by_hand(paths):
    split = read_records(paths["items"])[0]["split"]
    change(paths["items"], 0, split={"dev": "test", "test": "dev"}[split])
    with pytest.raises(Unconfirmed):
        read(paths)


def test_an_accepted_answer_that_is_not_public_yet(paths):
    records = read_records(paths["items"])
    write_records(paths["items"], records[:-1])
    with pytest.raises(Unconfirmed, match="inforce gold export"):
        read(paths)


def test_a_file_of_drafts_in_the_place_of_the_public_one(paths):
    drafts = [GoldItem.to_dict(it) for it in invented.questions(each=1)]
    write_records(paths["items"], [{**d, "cand_id": "c"} for d in drafts])
    with pytest.raises(Unconfirmed):
        read(paths)


def test_a_page_that_has_changed_since(paths):
    snap = invented.snapshot()
    cited = next(it for it in invented.questions(each=2) if it.citations).citations[0].doc_id
    docs = []
    for d in snap.docs:
        if d.doc_id == cited:
            paras = [dataclasses.replace(p, text=p.text.upper()) for p in d.paragraphs]
            d = dataclasses.replace(d, paragraphs=paras)
        docs.append(d)
    with pytest.raises(Unconfirmed):
        read(paths, Snapshot(docs=docs, edges=snap.edges))


@pytest.mark.parametrize("day, stops", [
    (date(2025, 11, 27), False), (date(2025, 11, 28), True), (date(2026, 6, 1), True), (date(2026, 12, 21), True),
    (date(2026, 12, 22), False)])
def test_no_question_on_rbis_pages_asks_about_a_day_on_which_too_much_is_not_known(monkeypatch, day, stops):
    """The invented ones may: their pages have no such gap."""
    class GoesOn(Exception):
        pass

    def check_graph(snap):
        raise GoesOn("on to the graph")

    asked = [dataclasses.replace(it, as_of=on) for it, on in
             zip(invented.questions(each=1), [day] + [date(2019, 5, 3)] * 9, strict=False)]
    monkeypatch.setattr(material, "confirmed", lambda *_: asked)
    monkeypatch.setattr("inforce.index.bundle.check_graph", check_graph)
    with pytest.raises(Unconfirmed if stops else GoesOn, match=asked[0].id if stops else "on to the graph"):
        material.confirmed_material("", "", "", invented.snapshot(), invented.graph())
