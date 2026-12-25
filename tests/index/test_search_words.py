"""The search words of the rules: what the check refuses, and that the ones of this repository hold."""

from __future__ import annotations

import dataclasses
import json
from datetime import date

import pytest

from inforce.graph.edges import make_edge
from inforce.graph.status import Graph
from inforce.index.bundle_check import BundleError
from inforce.index.search_words import (
    SEARCH_WORDS,
    check_search_words,
    form,
    read_search_words,
    wanted,
)
from inforce.models import Doc, Evidence, Paragraph
from inforce.store import Snapshot

HARBOUR = """Lending against boats and boat engines
A boat keeper shall keep a register of the engines that borrowers pledge with it.
| Boat | Fees for late payment |
Every keeper appoints an auditor for three years. Outsourced repairs stay the keeper's duty."""


def rule(text: str = HARBOUR, title: str = "Harbour (Keepers) Directions, 2026") -> Doc:
    paras = [Paragraph(para_id=f"rbi:md:1/{n:04d}", doc_id="rbi:md:1", ordinal=n, number=None, chapter=None,
                       section=None, kind="text", text=line, start=0, end=len(line))
             for n, line in enumerate(text.split("\n"), 1)]
    return Doc(doc_id="rbi:md:1", kind="md", rbi_id=1, refs=[], title=title, issued=date(2026, 1, 1),
               effective=None, version_date=date(2026, 1, 1), entity_types=[], listed_status=None, parent_ids=[],
               paragraphs=paras)


GOOD = ["lending against boats", "engine pledge", "auditor appointment", "late fee", "outsourcing"]
HELD = {"rbi:md:1": rule()}


@pytest.mark.parametrize("words", [
    "loan loans", "lend lending lenders", "auditor auditors audit auditing audits", "fee fees", "case cases",
    "charge charges charged charging", "policy policies", "company companies", "security securities", "facility facilities", "process processes processing",
    "business businesses", "loss losses", "manage management managing manager", "settle settlement settlements",
    "authorisation authorise authorised authorized authorization", "tokenisation tokenise tokens token",
    "outsource outsourcing outsourced", "approve approval approved", "director directors", "kyc", "atm atms"])
def test_the_forms_of_a_word_are_one(words):
    assert len({form(w) for w in words.split()}) == 1, [form(w) for w in words.split()]


@pytest.mark.parametrize("a, b", [
    ("gold", "goods"), ("loan", "loss"), ("credit", "card"), ("bank", "banker's"), ("penal", "penalty"),
    ("audit", "authority"), ("fee", "feed"), ("gas", "ga"), ("rate", "ratio"), ("securitisation", "security"),
    ("securitised", "securities"), ("unit", "unity")])
def test_two_words_are_not_taken_for_one(a, b):
    assert form(a) != form(b)


def test_good_entries_pass_and_a_word_may_stand_in_the_title():
    check_search_words({"rbi:md:1": GOOD}, HELD)
    check_search_words({"rbi:md:1": [*GOOD, "harbour"]}, HELD)


@pytest.mark.parametrize("entries, why", [
    ([*GOOD, "gold loan"], r"rbi:md:1: no paragraph has 'gold loan'"),
    ([*GOOD, "auditor engine"], r"no paragraph has 'auditor engine'"),  # both are there, but apart
    ([*GOOD, "keepers of boat engines register"], r"'keepers of boat engines register' has more than 4 words"),
    ([*GOOD, "the boat of a keeper"], r"has more than 4 words"),  # small words count
    ([*GOOD, "lending-against-boats-and-engines"], r"has more than 4 words"),
    ([*GOOD, "Boat"], r"'Boat' is not in small letters"),
    ([*GOOD, " boat"], r"' boat' is not in small letters"),
    ([*GOOD, "of the"], r"'of the' says nothing"),
    ([*GOOD, ""], r"'' says nothing"),
    ([*GOOD, "late fees"], r"'late fees' is there twice"),
    (GOOD[:4], r"4 entries, not 5 to 15"),
    ([*GOOD, *(f"{w}{x}" for w in ("boat", "engine", "keeper", "auditor", "borrower", "pledge") for x in ("", "s"))],
     r"17 entries, not 5 to 15"),
    ("boat", r"a list of texts"),
    ([*GOOD, 3], r"a list of texts")])
def test_an_entry_that_breaks_a_rule_is_refused(entries, why):
    with pytest.raises(BundleError, match=why):
        check_search_words({"rbi:md:1": entries}, HELD)


def test_the_rules_that_are_in_force_or_new_need_words():
    graph = Graph(Snapshot(docs=[
        dataclasses.replace(rule(), doc_id=f"rbi:nt:{n}", kind="nt", rbi_id=n, issued=date(year, 6, 1),
                            version_date=date(year, 6, 1), title=f"Harbour rules {n}", paragraphs=[],
                            refs=[f"RBI/{year}-{year % 100 + 1}/{n}"])
        for n, year in ((1, 2019), (2, 2020), (3, 2025), (4, 2026))], edges=[
        make_edge("REPEALS", "rbi:nt:4", f"rbi:nt:{n}", effective=date(2026, 7, 1), observed=date(2026, 6, 1),
                  provenance="explicit", evidence=Evidence("rbi:nt:4/0001", ""), extractor="constructed",
                  verified=True) for n in (1, 3)]))
    assert wanted(graph, date(2026, 6, 30)) == ["rbi:nt:1", "rbi:nt:2", "rbi:nt:3", "rbi:nt:4"]
    assert graph.status_on("rbi:nt:3", date(2026, 7, 1)).status == "repealed"  # new, though it has ended
    assert wanted(graph, date(2026, 7, 1)) == ["rbi:nt:2", "rbi:nt:3", "rbi:nt:4"]


def test_words_for_a_rule_that_is_not_held_are_refused():
    with pytest.raises(BundleError, match="rbi:md:2: not held here"):
        check_search_words({"rbi:md:1": GOOD, "rbi:md:2": GOOD}, HELD)


def test_all_faults_are_said_at_once():
    with pytest.raises(BundleError, match="(?s)2 .*gold loan.*silver loan"):
        check_search_words({"rbi:md:1": [*GOOD, "gold loan", "silver loan"]}, HELD)


def test_the_file_is_an_object_of_lists_and_names_no_rule_twice(tmp_path):
    path = tmp_path / "words.json"
    path.write_text('{"rbi:md:1": ["boat"]}')
    assert read_search_words(path) == {"rbi:md:1": ["boat"]}
    path.write_text('{"rbi:md:1": ["boat"], "rbi:md:1": ["engine"]}')
    with pytest.raises(BundleError, match="rbi:md:1 is there twice"):
        read_search_words(path)
    for bad in ("[]", "{", "3"):
        path.write_text(bad)
        with pytest.raises(BundleError, match=r"words\.json"):
            read_search_words(path)
    with pytest.raises(BundleError, match=r"none\.json"):
        read_search_words(tmp_path / "none.json")


def test_the_words_of_this_repository_are_well_formed():
    """What can be said of them without the pages, which are not committed."""
    ours = json.loads(SEARCH_WORDS.read_text(encoding="utf-8"))
    assert ours == read_search_words(SEARCH_WORDS)
    everything = " ".join(w for entries in ours.values() for w in entries)
    docs = {i: rule(everything) for i in ours}
    check_search_words(ours, docs)
    assert list(ours) == sorted(ours)
