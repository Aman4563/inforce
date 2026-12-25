"""The public form of the gold set: what the export writes, what is checked, and what is left out.

The documents are invented, and every answer is scripted. All files are in tmp_path.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import io
import json
import subprocess
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from inforce import cli
from inforce.eval import gold
from inforce.eval import public as P
from inforce.eval import review as R
from inforce.eval.candidates import Candidate, cand_id, write_candidates
from inforce.eval.files import read_records, write_records
from inforce.eval.gold import QUOTAS, Citation, GoldItem, make_id, quote_span, read_items, validate
from inforce.graph.edges import edge_id
from inforce.graph.status import Graph
from inforce.models import Doc, Edge, Evidence, ListSnapshot, Paragraph, UnreadDoc
from inforce.store import Snapshot, write_graph, write_snapshot

ROOT = Path(__file__).resolve().parents[2]
TODAY = date(2026, 6, 1)
CHANGED = date(2025, 1, 1)


def build(doc_id: str, blocks: list[tuple[str | None, str]], start: date) -> Doc:
    paras, at = [], 0
    for n, (number, text) in enumerate(blocks, 1):
        paras.append(Paragraph(para_id=f"{doc_id}/{n:04d}", doc_id=doc_id, ordinal=n, number=number,
                               chapter=None, section=None, kind="text", text=text, start=at,
                               end=at + len(text)))
        at += len(text) + 1
    return Doc(doc_id=doc_id, kind=doc_id.split(":")[1], rbi_id=int(doc_id.rsplit(":", 1)[1]),
               refs=[], title=f"Invented Directions {doc_id}", issued=start, effective=start,
               version_date=start, entity_types=["nbfc"], listed_status="current", parent_ids=[],
               paragraphs=paras)


LAMPS = build("rbi:md:700", [
    ("1", "1.  A lighthouse shall burn  “white” light at night, and red light in a storm."),
    ("2", "2. The keeper shall trim every wick once in six hours."),
    (None, "Provided that no wick need be trimmed while the lamp is out for repair."),
    ("3", "3. A visitor may climb the tower on any Sunday."),
], CHANGED)
OLD_LAMPS = build("rbi:nt:70", [("1", "1. The keeper shall trim every wick once in two hours.")],
                  date(2020, 1, 1))
GONE = Edge(edge_id=edge_id("WITHDRAWN_BY", "rbi:md:700", "rbi:nt:70", None), type="WITHDRAWN_BY",
            src="rbi:md:700", dst="rbi:nt:70", effective=CHANGED, observed=CHANGED, audience=None,
            provenance="explicit", evidence=Evidence("rbi:md:700", "trim every wick"),
            extractor="test", verified=True, review="none")
SNAP = Snapshot(docs=[LAMPS, OLD_LAMPS], edges=[GONE])
GRAPH = Graph(SNAP)
WICK = Citation("rbi:md:700", "trim every wick once in six hours")
REPAIR = Citation("rbi:md:700", "no wick need be trimmed while the lamp is out for repair")
OLD_WICK = Citation("rbi:nt:70", "trim every wick once in two hours")


def cand(question: str, type: str = "single_fact", **over) -> Candidate:
    base = {
        "cand_id": cand_id(type, question), "id": make_id(question), "question": question,
        "type": type, "as_of": TODAY, "entity": "nbfc", "answer": "Six hours.",
        "citations": [WICK], "trap_source": OLD_WICK if type == "trap" else None,
        "provenance": {"source": "llm", "source_ref": "test", "generator": {"model": "model-one"},
                       "prechecks": {"code": {"ok": True, "reasons": []}}, "recheck": None}}
    return Candidate(**{**base, **over})


DRAFTS = [
    cand("How often does a wick need care?"),
    cand("Which light does a lighthouse show at night?", answer="White.",
         citations=[Citation("rbi:md:700", 'burn "white" light at night')]),  # plain quote marks
    cand("Is two hours still the time between two trims?", "trap", answer="No, six hours."),
    cand("When may a wick stay untrimmed, and how often is it due otherwise?", "multi_hop",
         answer="During a repair; otherwise every six hours.", citations=[WICK, REPAIR],
         provenance={**cand("x").provenance, "beside": ["rbi:md:700/0004"]}),
    cand("What does a visitor pay?", "unanswerable", answer="Not covered by the held RBI pages.",
         citations=[], provenance={**cand("x").provenance, "prechecks": {"found": [
             {"doc_id": "rbi:md:700", "para_ids": ["rbi:md:700/0004"]}]}}),
]


class Set:
    """The owner's folder, the public file and the pages, all under ``tmp``."""

    def __init__(self, tmp: Path, drafts=DRAFTS, accept: bool = True):
        self.cands, self.accepted = tmp / "own" / "candidates.jsonl", tmp / "own" / "accepted.jsonl"
        self.rejected, self.public = tmp / "own" / "rejected.jsonl", tmp / "public" / "items.jsonl"
        self.snap = tmp / "snapshot"
        write_candidates(drafts, self.cands)
        self.public.parent.mkdir(parents=True)
        self.public.write_text("")
        self.pages(SNAP)
        if accept:
            self.review(*"y" * len(drafts))

    def pages(self, snap: Snapshot) -> None:
        write_snapshot(snap, self.snap)
        write_graph(snap, self.snap)

    def review(self, *keys: str, **kw) -> str:
        left, out = list(keys), io.StringIO()
        R.review(self.cands, self.accepted, self.rejected, snapshot=self.snap, today=TODAY,
                 input=lambda prompt: "" if prompt == R.START else left.pop(0) if left else "q",
                 console=Console(file=out, width=200), **kw)
        return " ".join(out.getvalue().split())

    def run(self, *args: str, done: bool = True):
        """``gold validate`` or ``gold export``, which is told that there are no more answers to
        come unless ``done`` is False."""
        return CliRunner().invoke(cli.app, [
            "gold", *args, "--items", str(self.public), "--snapshot", str(self.snap),
            "--accepted", str(self.accepted), "--rejected", str(self.rejected),
            *(["--done"] if args[0] == "export" and done else [])])

    def change(self, **over) -> None:
        """Change the first accepted answer behind the owner's back."""
        first, *rest = read_records(self.accepted)
        write_records(self.accepted, [{**first, **over}, *rest])


# ------------------------------------------------------------------ from the owner's yes to the file


def test_from_the_owners_yes_to_the_public_file_and_back(tmp_path):
    s = Set(tmp_path)
    assert len(read_items(s.accepted)) == len(DRAFTS)
    res = s.run("export")
    assert res.exit_code == 0, res.output
    records = read_records(s.public)
    assert [r["id"] for r in records] == sorted(c.id for c in DRAFTS)
    assert s.run("validate", "--files-only").exit_code == 0
    assert s.run("validate").exit_code == 0
    # with the pages at hand every quote is back, where it stood
    items, left = P.read_public(s.public, SNAP)
    assert left == [] and P.problems(items, SNAP, GRAPH) == {}
    accepted = {i.id: i for i in read_items(s.accepted)}
    for it, r in zip(items, records, strict=True):
        assert it.citations == accepted[it.id].citations
        assert it.trap_source == accepted[it.id].trap_source
        assert (it.split, it.group) == (r["split"], r["group"])
        assert (accepted[it.id].split, accepted[it.id].group) == (None, None)
        for c, place in zip(it.citations, r["citations"], strict=True):
            doc_id, start, end = quote_span(c, SNAP)
            p = next(p for p in SNAP.doc(doc_id).paragraphs if p.para_id == place["para_id"])
            assert (start, end) == (p.start + place["start"], p.start + place["end"])


def test_the_public_file_holds_places_and_no_text_of_a_page(tmp_path):
    s = Set(tmp_path)
    s.run("export")
    text = s.public.read_text(encoding="utf-8")
    for word in ("wick once", "“white” light", "quote", "model-one", "provenance", "minutes"):
        assert word not in text, word
    by_type = {r["type"]: r for r in read_records(s.public)}
    keys = {"id", "question", "answer", "type", "as_of", "entity", "split", "group", "citations",
            "trap_source"}
    assert by_type["multi_hop"].keys() == keys | {"beside"}
    assert by_type["multi_hop"]["beside"] == ["rbi:md:700/0004"]
    assert by_type["trap"].keys() == keys and by_type["unanswerable"]["citations"] == []
    old = OLD_LAMPS.paragraphs[0]
    at = old.text.index("trim")
    assert by_type["trap"]["trap_source"] == {
        "doc_id": "rbi:nt:70", "para_id": "rbi:nt:70/0001", "start": at, "end": len(old.text) - 1,
        "sha256": hashlib.sha256(old.text[at:-1].encode()).hexdigest()}


def test_an_accepted_quote_is_the_pages_own_text(tmp_path):
    s = Set(tmp_path, [DRAFTS[1]])
    (c,) = read_items(s.accepted)[0].citations
    assert c.quote == "burn  “white” light at night"  # its spaces and quote marks
    assert (c.para_id, c.sha256) == ("rbi:md:700/0001", hashlib.sha256(c.quote.encode()).hexdigest())
    assert LAMPS.paragraphs[0].text[c.start : c.end] == c.quote


def test_a_reopened_draft_can_be_edited_and_accepted_again(tmp_path, monkeypatch):
    s = Set(tmp_path, [DRAFTS[2]])
    s.cands.unlink()  # so that the draft comes from the accepted answer
    assert R.reopen(DRAFTS[2].id, s.cands, s.accepted, s.rejected, today=TODAY,
                    input=lambda prompt: "y", console=Console(file=io.StringIO()))
    (draft,) = read_records(s.cands)
    assert [set(c) for c in (*draft["citations"], draft["trap_source"])] == [{"doc_id", "quote"}] * 2
    assert R._shape({k: draft[k] for k in R.FIELDS}) == ""
    s.review("y")
    assert len(read_items(s.accepted)) == 1 and s.run("validate").exit_code == 0


# ------------------------------------------------------------------ development and test


ON_ONE_RULE = [cand("How often does a wick need care?"),
               cand("When may a wick be left as it is?", answer="During a repair.",
                    citations=[REPAIR])]


def test_questions_on_one_rule_are_not_parted(tmp_path):
    s = Set(tmp_path, ON_ONE_RULE)
    assert s.run("export").exit_code == 0
    one, two = read_records(s.public)
    assert one["split"] == two["split"]
    assert one["group"] == two["group"] == min(c.id for c in ON_ONE_RULE)


def test_the_parts_do_not_depend_on_the_order_of_the_answers(tmp_path):
    files = []
    for n, drafts in enumerate((DRAFTS, DRAFTS[::-1])):
        s = Set(tmp_path / str(n), drafts)
        assert s.run("export").exit_code == 0
        files.append(s.public.read_bytes())
    assert files[0] == files[1]


def test_the_parts_are_drawn_when_the_owner_is_done(tmp_path):
    s = Set(tmp_path, DRAFTS[:2])
    res = s.run("export", done=False)
    said = " ".join(res.output.split())
    assert res.exit_code == 1 and s.public.read_text() == ""
    assert f"2 of {sum(QUOTAS.values())} questions are accepted" in said and "--done" in said
    assert s.run("export").exit_code == 0


def test_a_full_set_needs_no_word_that_it_is_done(tmp_path, monkeypatch):
    s = Set(tmp_path)
    room = Counter(c.type for c in DRAFTS)
    for spare, code in ((1, 1), (0, 0)):
        monkeypatch.setattr(gold, "QUOTAS", {**room, "table_lookup": spare})
        assert s.run("export", done=False).exit_code == code


def test_the_export_says_the_real_numbers_and_what_stays_together(tmp_path):
    s = Set(tmp_path)
    said = [" ".join(line.split()) for line in s.run("export").output.splitlines()]
    records = read_records(s.public)
    dev = sum(r["split"] == "dev" for r in records)
    assert said[0].startswith(f"5 of {sum(QUOTAS.values())} questions written to ")
    assert said[0].endswith(f": {dev} for development and {5 - dev} for the test")
    n = Counter((r["type"], r["split"]) for r in records)
    assert said[1:1 + len(QUOTAS)] == [f"{t}: {n[t, 'dev']} and {n[t, 'test']}" for t in QUOTAS]
    # three of them rest on the rule about the wick, one on another and one on none
    assert "3 share a rule with another and stay with it: 1 group, the largest of 3" in said


def flat(res) -> str:
    return " ".join(res.output.split())


def test_an_export_that_changes_a_question_waits_for_a_word(tmp_path):
    s, records = exported(tmp_path)
    assert s.run("export").exit_code == 0 and read_records(s.public) == records  # nothing changed
    other = {"dev": "test", "test": "dev"}
    name = {"dev": "development", "test": "the test"}
    moved = next(r for r in records if r["group"] is None)
    trap = next(r for r in records if r["type"] == "trap")
    was = {moved["id"]: {**moved, "split": other[moved["split"]]},
           trap["id"]: {**trap, "answer": "No.", "as_of": "2026-05-31"}}
    write_records(s.public, [was.get(r["id"], r) for r in records])
    before = s.public.read_bytes()
    said = (f"{moved['id']}: from {name[other[moved['split']]]} to {name[moved['split']]}",
            f"{trap['id']}: another answer, as_of")
    res = s.run("export")
    assert res.exit_code == 1 and s.public.read_bytes() == before
    assert all(line in res.output.splitlines() for line in said)
    assert "2 questions of the last export changed or are gone, so nothing was written" in flat(res)
    assert "add --replace" in flat(res)
    res = s.run("export", "--replace")
    assert res.exit_code == 0 and read_records(s.public) == records
    assert all(line in res.output.splitlines() for line in said)
    assert s.run("export").exit_code == 0


def test_a_field_that_only_one_of_two_exports_has_is_a_change():
    """``beside`` is on some items only, and scoring reads it."""
    plain = {"id": "g-1", "question": "Why?", "split": "dev"}
    more = {**plain, "beside": ["rbi:md:1/0001"]}
    assert P.changes([plain], [more]) == P.changes([more], [plain]) == ["g-1: another beside"]
    assert P.changes([more], [more]) == []


@pytest.mark.parametrize("key", ["citations", "trap_source"])
def test_a_quote_that_changed_its_place_is_named(tmp_path, key):
    s, records = exported(tmp_path)
    trap = next(r for r in records if r["type"] == "trap")
    place = trap[key][0] if key == "citations" else trap[key]
    moved = {**place, "start": place["start"] + 1}
    write_records(s.public, [{**r, key: [moved] if key == "citations" else moved}
                             if r["id"] == trap["id"] else r for r in records])
    res = s.run("export")
    assert res.exit_code == 1 and f"{trap['id']}: another {key}" in res.output.splitlines()


def test_an_answer_that_is_gone_is_named_and_not_dropped_in_silence(tmp_path):
    s, records = exported(tmp_path)
    lost = next(r for r in records if r["type"] == "unanswerable")
    write_records(s.accepted, [r for r in read_records(s.accepted) if r["id"] != lost["id"]])
    res = s.run("export")
    assert res.exit_code == 1 and read_records(s.public) == records
    assert f"{lost['id']}: gone ({lost['question']})" in res.output.splitlines()
    res = s.run("export", "--replace")
    assert res.exit_code == 0 and lost["id"] not in {r["id"] for r in read_records(s.public)}


def test_a_new_question_alone_needs_no_word(tmp_path):
    # the wick has one part whatever else there is: the two types are drawn by themselves
    s = Set(tmp_path, [DRAFTS[1]])
    s.run("export")
    (first,) = read_records(s.public)
    write_candidates([DRAFTS[4]], s.cands)
    s.review("y")
    res = s.run("export")
    assert res.exit_code == 0 and first in read_records(s.public)
    assert len(read_records(s.public)) == 2


def test_a_part_that_was_not_drawn_is_an_error(tmp_path):
    s, records = exported(tmp_path)
    other = {"dev": "test", "test": "dev"}
    alone = next(r for r in records if r["group"] is None)
    alone["split"] = other[alone["split"]]
    write_records(s.public, records)
    assert s.run("validate", "--files-only").exit_code == 0  # this needs the pages
    res = s.run("validate")
    assert res.exit_code == 1 and f"{alone['id']}: its part is not the one that is drawn" in res.output
    assert "1 errors" in res.output


# ------------------------------------------------------------------ what never counts


@pytest.mark.parametrize("damage, why", [
    ("quote", "does not match its SHA-256"),
    ("answer", "not as the owner accepted it"),
    ("place", "no place on record"),
])
def test_a_damaged_answer_is_named_and_not_exported(tmp_path, damage, why):
    s = Set(tmp_path, DRAFTS[:2])
    first = read_records(s.accepted)[0]
    c = first["citations"][0]
    s.change(**{
        "quote": {"citations": [{**c, "quote": c["quote"].replace("six", "ten")}]},
        "answer": {"answer": "Ten hours."},
        "place": {"citations": [{k: c[k] for k in ("doc_id", "quote")}]}}[damage])
    s.public.write_text("")
    for args in (["export"], ["validate"]):
        res = s.run(*args)
        assert res.exit_code == 1 and why in res.output and first["id"] in res.output, args
        assert s.public.read_text() == ""
    # the owner sees it at the next review, and it is not counted there either
    text = s.review("q")
    total = sum(QUOTAS.values())
    assert f"1 of {total} accepted, {total - 1} to go" in text
    assert f"{first['id']} does not count" in text and f"inforce gold reopen {first['id']}" in text


@pytest.mark.parametrize("over", [
    {"minutes": 99.0}, {"checked_on": "2020-01-01"}, {"edited": True},
    {"recheck": {"agrees": True, "checked_on": "2027-01-01"}}, {"generator": {"model": "another"}},
], ids=lambda over: next(iter(over)))
def test_a_change_by_hand_to_anything_on_record_is_noticed(tmp_path, over):
    s = Set(tmp_path, DRAFTS[:2])
    first = read_records(s.accepted)[0]
    s.change(provenance={**first["provenance"], **over})
    for args in (["export"], ["validate"]):
        res = s.run(*args)
        assert res.exit_code == 1 and f"{first['id']}: this is not as the owner" in res.output, args
    assert s.public.read_text() == ""


def recheck(s: Set, *keys: str) -> str:
    left, out = list(keys), io.StringIO()
    R.recheck(s.accepted, snapshot=s.snap, today=TODAY + timedelta(days=30), fraction=1.0,
              input=lambda prompt: "" if prompt == R.START else left.pop(0) if left else "q",
              console=Console(file=out, width=200))
    return " ".join(out.getvalue().split())


def test_what_the_recheck_adds_is_the_owners_too(tmp_path):
    s = Set(tmp_path, DRAFTS[:2])
    recheck(s, "y", "n", "u", "n")
    assert sorted(r["provenance"]["recheck"]["agrees"] for r in read_records(s.accepted)) == [False,
                                                                                              True]
    assert s.run("validate").exit_code == 0
    assert R.reopen(DRAFTS[0].id, s.cands, s.accepted, s.rejected, input=lambda prompt: "y",
                    console=Console(file=io.StringIO()))
    assert len(read_records(s.accepted)) == 2 and s.run("validate").exit_code == 0  # only the recheck


def test_a_damaged_answer_with_a_recheck_is_taken_back_whole(tmp_path):
    s = Set(tmp_path, DRAFTS[:1])
    recheck(s, "y")
    s.change(answer="Ten hours.")
    assert R.reopen(DRAFTS[0].id, s.cands, s.accepted, s.rejected, input=lambda prompt: "y",
                    console=Console(file=io.StringIO()))
    assert read_records(s.accepted) == []
    s.review("y")
    assert len(read_items(s.accepted)) == 1 and s.run("validate").exit_code == 0


def test_a_recheck_does_not_make_a_damaged_answer_good(tmp_path):
    s = Set(tmp_path, DRAFTS[:1])
    s.change(answer="Ten hours.")
    before = s.accepted.read_bytes()
    text = recheck(s, "y", "q")
    assert "Not saved: this is not as the owner accepted it" in text
    assert f"inforce gold reopen {DRAFTS[0].id}" in text and s.accepted.read_bytes() == before


def test_a_line_that_is_not_json_is_named_and_nothing_is_exported(tmp_path):
    s = Set(tmp_path, DRAFTS[:2])
    s.accepted.write_text(s.accepted.read_text() + '{"id": "g-1", \n')
    for args in (["export"], ["validate"]):
        res = s.run(*args)
        assert res.exit_code == 1 and "accepted.jsonl, line 3 is not JSON" in res.output
    assert s.public.read_text() == ""


def changed(text: str, n: int = 1) -> Snapshot:
    """The pages after paragraph ``n`` of the lighthouse rules was changed to ``text``."""
    blocks = [(p.number, text if k == n else p.text) for k, p in enumerate(LAMPS.paragraphs)]
    return Snapshot(docs=[build("rbi:md:700", blocks, CHANGED), OLD_LAMPS], edges=[GONE])


@pytest.mark.parametrize("now", [
    changed("2. The keeper shall trim every wick once in nine hours."),
    changed("2. The keeper shall  trim every wick once in six hours."),  # moved by a space
    Snapshot(docs=[OLD_LAMPS], edges=[]),
])
def test_an_item_whose_page_changed_is_named_and_left_out(tmp_path, now):
    s = Set(tmp_path, DRAFTS[:2])
    assert s.run("export").exit_code == 0
    before = s.public.read_bytes()
    s.pages(now)
    items, left = P.read_public(s.public, now)
    gone = [DRAFTS[0].id] if now.docs[0].doc_id == "rbi:md:700" else sorted(d.id for d in DRAFTS[:2])
    assert [x.split(":")[0] for x in left] == gone and DRAFTS[0].id not in {i.id for i in items}
    assert all("the page has changed since" in x or "is not held" in x for x in left)
    for args in (["export"], ["validate"]):
        res = s.run(*args)
        assert res.exit_code == 1 and DRAFTS[0].id in res.output
        assert "the page has changed since" in res.output or "is not held" in res.output
        # and nobody else is: with one missing, the draw over the rest says nothing
        assert sorted(d.id for d in DRAFTS[:2] if d.id in res.output) == gone
    assert s.public.read_bytes() == before


def test_an_item_left_out_puts_no_other_in_doubt(tmp_path):
    # the two are one group, and a draw over the first alone would give it none
    s = Set(tmp_path, ON_ONE_RULE)
    assert s.run("export").exit_code == 0
    s.pages(changed("Provided that no wick need be trimmed on a holiday.", 2))
    res = s.run("validate")
    assert res.exit_code == 1 and f"{ON_ONE_RULE[1].id}: the page has changed since" in res.output
    assert ON_ONE_RULE[0].id not in res.output


def test_a_changed_page_fails_the_check_where_the_owners_answers_are_not(tmp_path):
    s = Set(tmp_path, DRAFTS[:2])
    s.run("export")
    s.accepted.unlink()
    s.pages(changed("2. The keeper shall trim every wick once in nine hours."))
    res = s.run("validate")
    assert res.exit_code == 1 and f"{DRAFTS[0].id}: the page has changed since" in res.output


def test_a_question_both_accepted_and_rejected_is_not_exported(tmp_path):
    s = Set(tmp_path, DRAFTS[:2])
    first = read_records(s.accepted)[0]
    write_records(s.rejected, [{**first, "reason": "unclear"}])
    for args in (["export"], ["validate"]):
        res = s.run(*args)
        assert res.exit_code == 1 and "(1 accepted, 1 rejected)" in " ".join(res.output.split()), args
    assert s.public.read_text() == ""


def test_eight_of_the_pages_words_in_a_row_are_refused(tmp_path):
    seven = "What if no wick need be trimmed while it rains?"  # "no wick need be trimmed while"
    eight = "And if no wick need be trimmed while the lamp is broken?"
    for question, ok in ((seven, True), (eight, False)):
        s = Set(tmp_path / question[:3], [cand(question)], accept=False)
        text = s.review("y", show_failed=True)
        assert (len(read_items(s.accepted)) if s.accepted.exists() else 0) == ok
        assert ("8 words in a row" in text) != ok
    # also when it reached the accepted file some other way: the proviso is part of the rule
    s = Set(tmp_path / "other", DRAFTS[:1])
    bad = "Nothing, as no wick need be trimmed while the lamp is out."
    s.change(answer=bad)
    res = s.run("export")
    assert res.exit_code == 1 and "8 words in a row" in res.output and s.public.read_text() == ""


# What the drafts do not rest on: a page with the numbers of two footnotes, a list, and a page with
# a title and no text.
OTHERS = Snapshot(
    docs=[*SNAP.docs, build("rbi:md:701", [
        ("1", "1. A bell shall be rung 12[at noon] and again at dusk by the11 keeper on duty.")],
        CHANGED)], edges=SNAP.edges,
    lists=[ListSnapshot("rbi:list:md", None, [], ["Upkeep of horns, buoys and ropes on the pier"])],
    unread=[UnreadDoc("rbi:nt:71", "empty", "Painting of doors and stairs in towers by the sea", "")])


@pytest.mark.parametrize("draft", [DRAFTS[0], DRAFTS[4]], ids=["with a rule", "unanswerable"])
@pytest.mark.parametrize(("answer", "ok"), [
    ("At noon and again at dusk by someone.", True),  # seven of them
    ("It is rung at noon and again at dusk by someone.", False),
    ("Yes, again at dusk by the keeper on duty.", False),
    ("The upkeep of horns, buoys and ropes on the quay.", False),
    ("The painting of doors and stairs in towers.", True),
    ("The painting of doors and stairs in towers by day.", False),
])
def test_nor_may_they_come_from_a_page_that_the_item_does_not_rest_on(tmp_path, draft, answer, ok):
    draft = dataclasses.replace(draft, answer=answer)
    s = Set(tmp_path / "shown", [draft], accept=False)
    s.pages(OTHERS)
    text = s.review("y", show_failed=True)
    assert (len(read_items(s.accepted)) if s.accepted.exists() else 0) == ok
    assert ("the answer has 8 words in a row" in text) != ok
    s = Set(tmp_path / "changed", [dataclasses.replace(draft, answer="Six hours.")])
    s.pages(OTHERS)
    s.change(answer=answer)
    assert ("the answer has 8 words in a row" in s.run("export").output) != ok


# ------------------------------------------------------------------ what CI can check


def exported(tmp_path) -> tuple[Set, list[dict]]:
    s = Set(tmp_path)
    s.run("export")
    return s, read_records(s.public)


def test_the_public_form_is_checked_without_the_pages(tmp_path):
    _, records = exported(tmp_path)
    assert P.check_public(records) == []
    of = {r["type"]: i for i, r in enumerate(records)}

    def wrong(kind: str, change) -> str:
        rows = copy.deepcopy(records)
        change(rows[of[kind]])
        return "\n".join(P.check_public(rows))

    def cite(**over):
        return lambda r: r["citations"][0].update(over)

    for kind, change, why in [
        ("single_fact", cite(quote="trim every wick"), "quote"),
        ("single_fact", lambda r: r.update(provenance={}), "provenance"),
        ("single_fact", lambda r: r.pop("split"), "split is missing"),
        ("single_fact", lambda r: r.update(split="train"), "split"),
        ("single_fact", lambda r: r.pop("group"), "group is missing"),
        ("unanswerable", lambda r: r.update(group=r["id"]), "the only one of its group"),
        ("unanswerable", lambda r: r.update(group=7), "group"),
        ("single_fact", lambda r: r.update(question="Another?"), "id does not match"),
        ("single_fact", lambda r: r.update(type="fact"), "unknown type"),
        ("single_fact", lambda r: r.update(entity="bank"), "entity"),
        ("single_fact", lambda r: r.update(as_of="June"), "as_of"),
        ("single_fact", lambda r: r.update(answer=" "), "answer"),
        ("single_fact", lambda r: r.update(citations=[]), "no citation"),
        ("single_fact", lambda r: r.update(citations="x"), "citations"),
        ("single_fact", lambda r: r.update(citations=["x"]), "citation"),
        ("single_fact", lambda r: r.update(trap_source=r["citations"][0]), "trap_source"),
        ("single_fact", cite(para_id="rbi:nt:70/0001"), "para_id"),
        ("single_fact", cite(para_id="rbi:md:700"), "para_id"),
        ("single_fact", cite(start=-1), "start"),
        ("single_fact", cite(start=True), "start"),
        ("single_fact", cite(end=0), "start"),
        ("single_fact", cite(sha256="ab"), "sha256"),
        ("single_fact", cite(sha256=None), "sha256"),
        ("trap", lambda r: r.update(trap_source=None), "trap_source"),
        ("unanswerable", lambda r: r.update(citations=records[of["trap"]]["citations"]), "citations"),
        ("multi_hop", lambda r: r.update(beside=["somewhere"]), "beside"),
        ("multi_hop", lambda r: r.update(beside=[]), "beside"),
    ]:
        assert why in wrong(kind, change), (kind, why, wrong(kind, change))
    assert "not an object" in "\n".join(P.check_public([*records, 7]))
    # the three about the wick: one of them on the other side, on its own, or under another name
    wick = [i for i, r in enumerate(records) if r["group"]]
    first, last = records[wick[0]], records[wick[-1]]
    assert len(wick) == 3 and first["group"] == first["id"]
    for over, why in (({"split": {"dev": "test", "test": "dev"}[last["split"]]},
                       f"{first['id']}: its group is in both parts"),
                      ({"group": None}, f"{last['id']}: it cites a paragraph that"),
                      ({"group": last["id"]}, f"{last['id']}: the only one of its group")):
        rows = copy.deepcopy(records)
        rows[wick[-1]].update(over)
        assert why in "\n".join(P.check_public(rows)), over
    renamed = [{**r, "group": last["id"]} if r["group"] else r for r in records]
    assert f"{last['id']}: not the first ID of its group" in "\n".join(P.check_public(renamed))
    assert "not unique" in "\n".join(P.check_public([*records, records[0]]))
    many = [P.record(dataclasses.replace(
        read_items(tmp_path / "own" / "accepted.jsonl")[0], id=make_id(q), question=q))
        for q in (f"Question {n}?" for n in range(QUOTAS["single_fact"] + 1))]
    assert "over the quota" in "\n".join(P.check_public(many))


@pytest.mark.parametrize("other", [
    cand("When may a wick be left as it is?", answer="In a repair.", citations=[WICK]),
    cand("What was the time between two trims in 2021?", "in_force_temporal", answer="Two hours.",
         as_of=date(2021, 6, 1), citations=[OLD_WICK]),
    cand("On which day may one climb the tower?", answer="Sunday.",
         citations=[Citation("rbi:md:700", "climb the tower on any Sunday")]),
], ids=["a quote", "the old rule of a trap", "an exception left out"])
def test_ci_sees_that_two_questions_on_one_paragraph_were_parted(tmp_path, other):
    # the trap cites the rule and its old version, and leaves out an exception
    trap = cand(DRAFTS[2].question, "trap", answer="No, six hours.",
                provenance={**cand("x").provenance, "beside": ["rbi:md:700/0004"]})
    s = Set(tmp_path, [trap, other])
    assert s.run("export").exit_code == 0
    records = read_records(s.public)
    assert len({r["group"] for r in records}) == 1 and P.check_public(records) == []
    parted = P.check_public([{**r, "group": None} for r in records])
    assert len(parted) == 1 and "it cites a paragraph that" in parted[0]


def test_ci_sees_a_public_file_with_a_quote_in_it(tmp_path):
    s, records = exported(tmp_path)
    records[0]["quote"] = "trim every wick"
    write_records(s.public, records)
    res = s.run("validate", "--files-only")
    assert res.exit_code == 1 and "quote" in res.output


# ------------------------------------------------------------------ the check on the owner's machine


def test_a_public_item_that_the_owner_did_not_accept_is_named(tmp_path):
    s, records = exported(tmp_path)
    records[0]["answer"] = "Something else."
    write_records(s.public, records)
    res = s.run("validate")
    assert res.exit_code == 1
    assert f"{records[0]['id']}: not an answer the owner accepted" in res.output
    # CI cannot tell, and on a machine without the owner's folder it is said that nobody looked
    assert s.run("validate", "--files-only").exit_code == 0
    s.accepted.unlink()
    res = s.run("validate")
    assert res.exit_code == 0 and "not compared with the owner's answers" in res.output


def test_what_is_accepted_and_not_exported_is_said(tmp_path):
    s = Set(tmp_path)
    res = s.run("validate")
    assert res.exit_code == 0
    assert "5 accepted, 5 of them count" in res.output
    assert "5 are not in the public file: `inforce gold export` writes them" in res.output
    s.run("export")
    res = s.run("validate")
    assert res.exit_code == 0 and "not in the public file" not in res.output


def test_the_export_says_how_far_the_set_is(tmp_path):
    s = Set(tmp_path)
    res = s.run("export")
    total = sum(QUOTAS.values())
    assert f"5 of {total} questions written" in res.output
    dev = sum(r["split"] == "dev" for r in read_records(s.public))
    assert f"{dev} for development and {5 - dev} for the test" in res.output


def test_an_export_without_an_answer_writes_nothing(tmp_path):
    s = Set(tmp_path, accept=False)
    s.public.write_text("kept\n")
    res = s.run("export")
    assert res.exit_code == 1 and "no accepted question" in res.output
    assert s.public.read_text() == "kept\n"


def test_an_export_waits_for_an_open_review(tmp_path):
    from inforce.eval.files import session

    s = Set(tmp_path)
    with session(s.accepted, "gold review"):
        res = s.run("export")
    assert res.exit_code == 1 and "open in another window" in res.output
    assert s.public.read_text() == ""


def test_a_full_validate_still_passes_for_an_accepted_item(tmp_path):
    s = Set(tmp_path)
    assert validate(read_items(s.accepted), SNAP, GRAPH) == []
    assert all(isinstance(i, GoldItem) for i in read_items(s.accepted))


# ------------------------------------------------------------------ what is in the repository


def test_the_owners_answers_stay_out_of_git():
    def git(*args: str) -> list[str]:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                              check=False).stdout.split()

    assert git("ls-files", "eval/gold", "data/gold") == ["eval/gold/README.md",
                                                         "eval/gold/items.jsonl"]
    own = [f"data/gold/{n}" for n in ("accepted.jsonl", "rejected.jsonl", "candidates.jsonl",
                                      "drafts.jsonl", ".session.lock", "accepted.jsonl.tmp")]
    assert git("check-ignore", *own, "eval/gold/items.jsonl.tmp") == [
        *own, "eval/gold/items.jsonl.tmp"]


def test_every_command_that_writes_an_answer_writes_to_the_ignored_folder():
    assert cli.ACCEPTED_OPT.default == "data/gold/accepted.jsonl"
    assert cli.REJECTED_OPT.default == "data/gold/rejected.jsonl"
    assert cli.CAND_OPT.default == "data/gold/candidates.jsonl"
    commands = {c.name: c.callback for c in cli.gold_app.registered_commands}
    import inspect

    for name in ("add", "review", "reopen", "recheck"):
        defaults = [p.default for p in inspect.signature(commands[name]).parameters.values()]
        assert cli.GOLD_ITEMS_OPT not in defaults, name
        assert cli.ACCEPTED_OPT in defaults, name


def test_the_shipped_public_file_is_sound():
    records = read_records(ROOT / "eval" / "gold" / "items.jsonl")
    assert P.check_public(records) == []
    assert json.dumps(records)  # empty until the owner has answered
