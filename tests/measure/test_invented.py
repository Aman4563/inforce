"""The invented pages and questions keep the rules of the real set, and hold something to find."""

from __future__ import annotations

import re
from collections import Counter

import pytest

from inforce.eval import public
from inforce.eval.files import read_records
from inforce.eval.gold import QUOTAS, validate
from inforce.measure import invented
from inforce.measure.compare import decides, group_of
from inforce.measure.count import DID_NOT_APPLY
from inforce.pipeline.in_force import lines_in_force
from inforce.pipeline.limits import Limits, limits_in_force


@pytest.fixture(scope="module")
def items(tmp_path_factory):
    paths = invented.write(tmp_path_factory.mktemp("invented"))
    found, left = public.read_public(paths["items"], invented.snapshot())
    assert not left
    return found


def reason(citation, as_of):
    doc, n = citation.para_id.split("/")
    return lines_in_force(invented.graph(), doc, [int(n) - 1], as_of, None).reason


def test_they_are_as_many_of_each_type_as_the_real_set_holds(items):
    assert Counter(it.type for it in items) == Counter(QUOTAS)
    assert len({it.question for it in items}) == sum(QUOTAS.values()) == 60


def test_they_keep_the_rules_of_the_set(items, tmp_path):
    snap, graph = invented.snapshot(), invented.graph()
    assert validate(invented.questions(), snap, graph) == []
    assert public.problems(items, snap, graph) == {}
    assert public.misdrawn(items, snap) == []
    paths = invented.write(tmp_path)
    assert public.check_public(read_records(paths["items"])) == []


def test_the_main_comparison_has_as_many_as_the_rule_reckons_with(items):
    main = [it for it in items if decides(it)]
    assert Counter(it.split for it in main) == {"test": 34, "dev": 17}  # the rule: about 35
    # and some share a rule, so that a group is not always one question
    assert len({group_of(it) for it in main if it.split == "test"}) == 30


def test_what_is_needed_applied_on_the_date_and_a_trap_did_not(items):
    for it in items:
        assert {reason(c, it.as_of) for c in it.citations} <= {None}, it.question
        if it.type == "trap":
            assert reason(it.trap_source, it.as_of) in DID_NOT_APPLY, it.question
    # an old book of rules, and one paragraph of a book that still applies
    pages = {invented.graph().status_on(it.trap_source.doc_id, it.as_of).status
             for it in items if it.type == "trap"}
    assert pages == {"superseded", "in_force"}


def test_a_past_date_asks_for_words_that_have_changed_since(items):
    asked = [it for it in items if it.type == "in_force_temporal"]
    assert asked and all(it.as_of < invented.NEW_FROM for it in asked)
    assert all(reason(c, invented.NOW) in DID_NOT_APPLY for it in asked for c in it.citations)


def test_some_rules_have_an_exception_that_the_code_is_sure_of(items):
    graph, sure = invented.graph(), 0
    for it in items:
        for c in it.citations:
            doc, n = c.para_id.split("/")
            page = Limits(graph.docs[doc].paragraphs)
            found = limits_in_force(page, [int(n) - 1], graph, doc, it.as_of, None)
            sure += any(not x.maybe for x in found)
    assert sure >= 5


def test_they_read_as_a_person_would_write_them():
    text = " ".join([*(d.text for d in invented.snapshot().docs), *(it.question for it in invented.questions())])
    assert re.findall(r"\b[Aa] [aeio]\w*", text) == []


def test_nobody_can_take_them_for_real():
    snap = invented.snapshot()
    assert all(d.title.startswith("Harbour Board (") for d in snap.docs)
    text = " ".join([*(d.text for d in snap.docs), *(it.question for it in invented.questions())])
    assert "Reserve Bank" not in text and "RBI" not in text


def test_fewer_can_be_asked_for():
    assert Counter(it.type for it in invented.questions(each=1)) == Counter(dict.fromkeys(QUOTAS, 1))
