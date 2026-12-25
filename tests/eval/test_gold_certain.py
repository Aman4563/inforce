"""A test question needs one certain answer. So no passage is taken for one if, on its day,
something about its rule is open, and the drafts that rest on such a rule are named. All rules are
invented."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from functools import partial

import pytest
from gold_fixtures import GOOD, GRAPH, HARBOUR, LIST, OLD, SNAP, doc
from typer.testing import CliRunner

from inforce.cli import app
from inforce.eval import drafting as G
from inforce.eval.candidates import write_candidates
from inforce.eval.certain import Doubts, unsure
from inforce.graph.edges import edge_id
from inforce.graph.status import Graph
from inforce.models import Edge, Evidence
from inforce.store import Snapshot, write_graph, write_snapshot

LAMPS = doc("rbi:nt:300", ["1. A ferry at night shall carry two lamps.",
                           "2. The boats of Annex I need no lamp."], date(2011, 3, 1), "Lamps")
NEXT = doc("rbi:nt:301", ["1. A ferry at night shall carry three lamps."], date(2012, 7, 2), "Lamps")
NOTICE = "rbi:nt:13170"  # the one that withdrew thousands of circulars at once
WITHDRAWN = date(2025, 11, 28)


def link(type: str, dst: str, day: date, src: str = NEXT.doc_id, quote: str = "made up",
         provenance: str = "explicit") -> Edge:
    return Edge(edge_id=edge_id(type, src, dst, None), type=type, src=src, dst=dst, effective=day,
                observed=day, audience=None, evidence=Evidence(src, quote), extractor="test",
                verified=True, provenance=provenance, review="none")


def snapshot(*edges: Edge, docs=(LAMPS, NEXT)) -> Snapshot:
    return Snapshot(docs=list(docs), edges=list(edges))


def about(snap: Snapshot, node: str, on: date) -> str | None:
    return Doubts(snap, Graph(snap)).about(node, on)


# ------------------------------------------------------------------ one rule on one day


@pytest.mark.parametrize(("edge", "last", "why"), [
    (link("WITHDRAWN_BY", LAMPS.doc_id, WITHDRAWN, NOTICE), date(2011, 6, 30),
     "RBI withdrew it only later, and from 2011-07-01 on it may not have applied any more"),
    (link("NEW_EDITION_OF", LAMPS.doc_id, NEXT.issued), date(2012, 7, 1),
     "it is not known if it applied"),
    (link("MAY_REPEAL", LAMPS.doc_id, NEXT.issued), date(2012, 7, 1), "it is not known if it applied"),
    (link("SUPERSEDES", LAMPS.doc_id, NEXT.issued, provenance="inferred"), date(2012, 7, 1),
     "a link that may end it is not confirmed"),
    (link("AMENDS", LAMPS.doc_id, NEXT.issued), date(2012, 7, 1), "rbi:nt:301 may have changed it"),
])
def test_a_rule_is_certain_until_something_about_it_is_open(edge, last, why):
    snap = snapshot(edge)
    assert about(snap, "rbi:nt:300/0001", last) is None
    assert about(snap, "rbi:nt:300/0001", last + timedelta(1)) == why
    assert about(snap, "rbi:nt:300", last + timedelta(1)) == why  # and so it is of the whole document


def test_a_rule_that_some_have_to_follow_only_later_is_open_until_then():
    late = doc("rbi:md:13751", ["1. A pier shall have a bell.",
                                "2. For a small harbour this holds from April 1, 2028."],
               date(2026, 7, 31), "Bells on piers")
    snap = snapshot(docs=[late])
    assert about(snap, "rbi:md:13751/0001", date(2028, 3, 31)) == "small operators only from 2028-04-01"
    assert about(snap, "rbi:md:13751/0001", date(2028, 4, 1)) is None


def test_a_rule_is_open_as_long_as_it_may_not_have_begun():
    """It begins with a notice that is not held, and a held rule began within a year of its issue."""
    waiting = doc("rbi:md:10598", ["1. These rules begin with a notice in the Official Gazette."],
                  date(2017, 3, 9), "Bells on piers")
    snap = snapshot(docs=[waiting])
    assert about(snap, "rbi:md:10598/0001", date(2017, 3, 8)) is None
    for on in (date(2017, 3, 9), date(2018, 3, 8)):
        assert about(snap, "rbi:md:10598/0001", on) == "it may have begun later"
    assert about(snap, "rbi:md:10598/0001", date(2018, 3, 9)) is None


def test_a_rule_that_has_surely_ended_or_not_begun_leaves_nothing_open():
    snap = snapshot(link("SUPERSEDES", LAMPS.doc_id, NEXT.issued))
    for on in (date(2011, 2, 28), date(2012, 7, 2), WITHDRAWN):
        assert about(snap, "rbi:nt:300/0001", on) is None
    late = snapshot(link("WITHDRAWN_BY", LAMPS.doc_id, WITHDRAWN, NOTICE))
    assert about(late, "rbi:nt:300/0001", WITHDRAWN) is None


def test_a_change_to_an_annex_concerns_only_the_passages_that_name_one():
    """RBI updated the page after it, but the annex is not on the page."""
    snap = snapshot(link("AMENDS", LAMPS.doc_id, NEXT.issued, quote="This shall be added to Annex I:"),
                    docs=[replace(LAMPS, version_date=date(2013, 1, 1)), NEXT])
    assert [a.why for a in Graph(snap).document_amendments(LAMPS.doc_id, NEXT.issued)] == ["annex"]
    assert about(snap, "rbi:nt:300/0001", NEXT.issued) is None
    assert about(snap, "rbi:nt:300/0002", NEXT.issued) == "rbi:nt:301 may have changed it"
    assert about(snap, "rbi:nt:300", NEXT.issued) == "rbi:nt:301 may have changed it"


# ------------------------------------------------------------------ the list of passages

# the old harbour circular, which the list asks about on 3 May 2015
LATE = replace(SNAP, edges=[link("WITHDRAWN_BY", OLD.doc_id, WITHDRAWN, NOTICE)])
MAYBE = replace(SNAP, edges=[link("MAY_REPEAL", OLD.doc_id, date(2024, 1, 1), HARBOUR.doc_id)])


@pytest.fixture
def load(tmp_path):
    """Loads a list, and gives what it holds and what it refused. Keyword arguments replace a type's
    entries."""
    def run(snap: Snapshot, **changed) -> tuple[list[str], list[str]]:
        path = tmp_path / "sources.json"
        path.write_text(json.dumps({**LIST, **changed}), encoding="utf-8")
        refused: list[str] = []
        found = G.load(snap, Graph(snap), path, on_refused=refused.append)
        return [s.type for s in found], refused

    return run


def test_a_source_whose_rule_is_open_on_its_day_is_refused_by_its_place_in_the_list(load):
    found, refused = load(LATE)
    assert found == [t for t in G.TYPES if t != "in_force_temporal"]  # and the others go on
    assert refused == [("in_force_temporal 1: nt:100/0002 on 2015-05-03: RBI withdrew it only later, "
                        "and from 2011-07-01 on it may not have applied any more")]
    (entry,) = LIST["in_force_temporal"]
    assert load(LATE, in_force_temporal=[{**entry, "on": "2011-06-30"}]) == (list(G.TYPES), [])
    assert load(SNAP) == (list(G.TYPES), [])


def test_a_trap_is_refused_if_it_is_not_known_that_its_old_rule_ended(load):
    found, refused = load(MAYBE)
    assert found == [t for t in G.TYPES if t != "trap"]
    assert refused == ["trap 1: nt:100/0001 on 2026-06-01: it is not known if it applied"]


def test_an_exception_counts_if_the_answer_has_to_state_it_and_not_if_the_question_leaves_it_out(load):
    (entry,) = LIST["in_force_temporal"]
    asked = {"on": "2012-07-02", "rule": ["nt:100/0002"]}
    maybe = link("SUPERSEDES", LAMPS.doc_id, NEXT.issued, provenance="inferred")
    snap = Snapshot(docs=[*SNAP.docs, LAMPS, NEXT], edges=[*SNAP.edges, maybe])
    _, refused = load(snap, in_force_temporal=[{**entry, **asked, "also": ["nt:300/0001"]}])
    assert refused == [("in_force_temporal 1: nt:300/0001 on 2012-07-02: a link that may end it is "
                        "not confirmed")]
    assert load(snap, in_force_temporal=[{**entry, **asked, "beside": ["nt:300/0001"]}])[1] == []


def test_the_next_passage_of_the_list_takes_the_place_of_a_refused_one(tmp_path):
    (entry,) = LIST["in_force_temporal"]
    path = tmp_path / "sources.json"
    path.write_text(json.dumps({**LIST, "in_force_temporal": [entry, {**entry, "on": "2011-02-01"}]}),
                    encoding="utf-8")
    listed = G.load(LATE, Graph(LATE), path, on_refused=lambda why: None)
    assert [s.as_of for s in G.first(listed, 1) if s.type == "in_force_temporal"] == [date(2011, 2, 1)]


def test_nobody_gets_a_shorter_list_without_being_told(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(LIST), encoding="utf-8")
    with pytest.raises(G.BadSources, match="in_force_temporal 1: nt:100/0002 on 2015-05-03: "):
        G.load(LATE, Graph(LATE), path)


def test_a_wrong_entry_still_stops_everything(load):
    with pytest.raises(G.BadSources, match="single_fact 1: rbi:md:200/0099 is not held") as e:
        load(LATE, single_fact=[{**LIST["single_fact"][0], "rule": ["md:200/0099"]}])
    assert "in_force_temporal" not in str(e.value)


def test_the_command_that_drafts_names_what_it_refuses_and_goes_on(tmp_path, monkeypatch):
    path, tasks = tmp_path / "sources.json", tmp_path / "tasks.md"
    path.write_text(json.dumps(LIST), encoding="utf-8")
    monkeypatch.setattr(G, "load", partial(G.load, path=path))
    write_snapshot(LATE, tmp_path / "snap")
    write_graph(LATE, tmp_path / "snap")
    res = CliRunner().invoke(app, ["gold", "draft", "--snapshot", str(tmp_path / "snap"), "--log",
                                   str(tmp_path / "drafts.jsonl"), "--export-tasks", str(tasks)])
    assert res.exit_code == 0, res.output
    assert res.stderr.startswith("refused: in_force_temporal 1: nt:100/0002 on 2015-05-03: RBI withdrew")
    assert len(res.stderr.splitlines()) == 1 and res.stdout == f"5 passages in {tasks}\n"


# ------------------------------------------------------------------ the drafts


@pytest.fixture
def drafts(tmp_path) -> dict:
    """One sound draft of each type, made while every rule was certain."""
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(LIST), encoding="utf-8")
    listed = G.load(SNAP, GRAPH, path)
    said = [{"id": s.id, "question": GOOD[s.type][0], "answer": GOOD[s.type][1]} for s in listed]
    done = G.answered(listed, said, "m", SNAP, GRAPH)
    assert [d.problems for d in done] == [()] * len(G.TYPES)
    return {d.source.type: d.candidate for d in done}


@pytest.mark.parametrize(("snap", "named"), [(SNAP, []), (LATE, ["in_force_temporal"]), (MAYBE, ["trap"])])
def test_a_draft_is_named_if_a_rule_it_rests_on_is_open_on_its_day(drafts, snap, named):
    assert unsure(drafts.values(), snap, Graph(snap)) == [drafts[t].cand_id for t in named]


def test_a_draft_that_the_other_checks_refuse_is_left_to_them(drafts):
    c = drafts["in_force_temporal"]
    elsewhere = replace(c, citations=[replace(c.citations[0], doc_id="rbi:nt:999")])
    assert unsure([replace(c, as_of=None), elsewhere], LATE, Graph(LATE)) == []


@pytest.fixture
def command(drafts, tmp_path):
    """Runs ``gold unsure`` on the six drafts, and sees to it that nothing in their folder changes."""
    path = tmp_path / "gold" / "candidates.jsonl"
    write_candidates(list(drafts.values()), path)

    def run(snap: Snapshot, at=path):
        write_snapshot(snap, tmp_path / "snap")
        write_graph(snap, tmp_path / "snap")
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in path.parent.iterdir()}
        res = CliRunner().invoke(app, ["gold", "unsure", "--candidates", str(at), "--snapshot",
                                       str(tmp_path / "snap")])
        assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in path.parent.iterdir()} == before
        return res

    return run


def test_the_command_prints_the_ids_and_no_word_of_a_draft(command, drafts):
    res = command(LATE)
    assert (res.output, res.exit_code) == (f"{drafts['in_force_temporal'].cand_id}\n", 1)


def test_the_command_says_so_if_there_is_none(command, tmp_path):
    res = command(SNAP)
    assert (res.output, res.exit_code) == ("none of the 6 drafts\n", 0)
    res = command(SNAP, tmp_path / "elsewhere.jsonl")
    assert "no drafts in" in res.output and res.exit_code == 1  # a wrong path is no clean bill
