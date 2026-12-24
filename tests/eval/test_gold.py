"""The gold-set schema, its validator, the relevance spans and the split assignment.

The documents and quotes here are made up (clearly not RBI text); the real questions are accepted
by the owner and kept elsewhere. Token counts for the re-chunking test use the active embedder's
pinned tokenizer, as the chunker tests do; CI fetches it before pytest, so this fails rather than
skips if missing.
"""

from __future__ import annotations

import dataclasses
import json
from collections import Counter
from datetime import date
from pathlib import Path

import pytest
from typer.testing import CliRunner

from inforce.cli import app
from inforce.eval import gold
from inforce.eval.gold import (
    QUOTAS,
    Citation,
    GoldItem,
    assign_split,
    make_id,
    quote_span,
    read_items,
    relevant,
    stats,
    validate,
)
from inforce.eval.public import pinned
from inforce.graph.edges import edge_id
from inforce.graph.status import Graph
from inforce.index.chunker import chunk_doc, load_tokenizer
from inforce.models import Chunk, Doc, Edge, Evidence, Paragraph
from inforce.store import Snapshot, read_snapshot, write_edges, write_snapshot
from inforce.textnorm import find_normalized
from inforce.textnorm import normalize as normalize_text

AS_OF = date(2025, 1, 1)
runner = CliRunner()


# ------------------------------------------------------------------ fixtures


def para(doc_id: str, ordinal: int, kind: str, text: str, at: int) -> Paragraph:
    return Paragraph(
        para_id=f"{doc_id}/{ordinal:04d}", doc_id=doc_id, ordinal=ordinal, number=None,
        chapter=None, section=None, kind=kind, text=text, start=at, end=at + len(text))


def build_doc(doc_id: str, blocks: list[tuple[str, str]], effective: date) -> Doc:
    """A Doc whose paragraphs are laid out as ``Doc.text`` joins them (newline between)."""
    paras: list[Paragraph] = []
    at = 0
    for ordinal, (kind, text) in enumerate(blocks, 1):
        paras.append(para(doc_id, ordinal, kind, text, at))
        at += len(text) + 1  # the newline Doc.text joins with
    doc = Doc(
        doc_id=doc_id, kind="md", rbi_id=int(doc_id.rsplit(":", 1)[1]), refs=[],
        title=f"Test Direction {doc_id}", issued=effective, effective=effective,
        version_date=effective, entity_types=["nbfc"], listed_status="current",
        parent_ids=[], paragraphs=paras)
    for p in paras:  # the offsets must slice back to the paragraph text
        assert doc.text[p.start : p.end] == p.text
    return doc


# A held, in-force document with a quote in one paragraph, a phrase repeated across two
# paragraphs, and a sentence that runs from one paragraph into the next.
DOC1 = build_doc(
    "rbi:md:1",
    [
        ("heading", "Chapter I Introduction"),
        ("text", ("Every registered applicant shall maintain a leverage ratio of not more "
                  "than seven at all times.")),
        ("text", "The rate of interest charged shall be disclosed to the borrower."),
        ("text", "The rate of interest shall never be unfair."),
    ],
    date(2024, 1, 1),
)
# A held document withdrawn before AS_OF.
DOC2 = build_doc(
    "rbi:md:2",
    [("text", "This older framework governed the conduct of covered entities before it went.")],
    date(2023, 1, 1),
)
WD = Edge(
    edge_id=edge_id("WITHDRAWN_BY", "rbi:md:1", "rbi:md:2", None),
    type="WITHDRAWN_BY", src="rbi:md:1", dst="rbi:md:2", effective=date(2024, 6, 1),
    observed=date(2024, 6, 1), audience=None, provenance="explicit",
    evidence=Evidence("rbi:md:1", "this older framework"), extractor="test",
    verified=True, review="none")

SNAP = Snapshot(docs=[DOC1, DOC2], edges=[WD])
GRAPH = Graph(SNAP)

BASE_QUOTE = "shall maintain a leverage ratio of not more than seven"

# A document in force for everyone but rescinded for one audience ("nbfc").
AUD_DOC = build_doc(
    "rbi:md:3",
    [("text", "This directive governs covered entities and remains operative unless rescinded.")],
    date(2024, 1, 1),
)
RESCIND = Edge(
    edge_id=edge_id("RESCINDS_FOR", "rbi:md:1", "rbi:md:3", "nbfc"),
    type="RESCINDS_FOR", src="rbi:md:1", dst="rbi:md:3", effective=date(2024, 6, 1),
    observed=date(2024, 6, 1), audience="nbfc", provenance="explicit",
    evidence=Evidence("rbi:md:1", "this older framework"), extractor="test",
    verified=True, review="none")
AUD_SNAP = Snapshot(docs=[DOC1, DOC2, AUD_DOC], edges=[WD, RESCIND])
AUD_GRAPH = Graph(AUD_SNAP)

# A held, in-force document whose single paragraph is over 400 characters.
LONG_PARA = ("This clause sets out a very long standing requirement that keeps repeating "
             "itself ") * 6
LONG_PARA = LONG_PARA.strip()
LONG_DOC = build_doc("rbi:md:4", [("text", LONG_PARA)], date(2024, 1, 1))
LONG_SNAP = Snapshot(docs=[LONG_DOC])
LONG_GRAPH = Graph(LONG_SNAP)


def provenance(checker: str = "owner", minutes: float = 5.0) -> dict:
    return {
        "source": "owner",
        "source_ref": "owner notes",
        "generator": None,
        "prechecks": {
            "code": {"ok": True, "reasons": []},
            "model_a": {"model": "a", "verdict": "ok", "reason": ""},
            "model_b": {"model": "b", "verdict": "ok", "reason": ""},
        },
        "checker": checker,
        "checked_on": AS_OF.isoformat(),
        "minutes": minutes,
        "recheck": None,
    }


def item(**over) -> GoldItem:
    question = over.pop("question", "What leverage ratio must a registered applicant keep?")
    base = {
        "id": make_id(question), "question": question, "type": "single_fact", "as_of": AS_OF,
        "entity": "nbfc", "answer": "At most seven.",
        "citations": [Citation("rbi:md:1", BASE_QUOTE)], "trap_source": None, "split": "dev",
        "provenance": provenance()}
    base.update(over)
    return GoldItem(**base)


# ------------------------------------------------------------------ validate


def test_base_item_is_valid():
    assert validate([item()], SNAP, GRAPH) == []


CASES = {
    "quote_missing": (
        {"citations": [Citation("rbi:md:1", "a phrase that is simply not on the page")]},
        "not found",
    ),
    "quote_twice": (
        {"citations": [Citation("rbi:md:1", "The rate of interest")]},
        "once",
    ),
    "quote_across_paragraphs": (
        {"citations": [Citation("rbi:md:1", "at all times. The rate of interest charged")]},
        "one paragraph",
    ),
    "cited_doc_withdrawn": (
        {"citations": [Citation("rbi:md:2", "This older framework")]},
        "in force",
    ),
    "trap_without_source": (
        {"type": "trap", "trap_source": None},
        "trap_source",
    ),
    "unanswerable_with_citations": (
        {"type": "unanswerable", "citations": [Citation("rbi:md:1", BASE_QUOTE)]},
        "unanswerable",
    ),
    "checker_not_owner": (
        {"provenance": provenance(checker="model")},
        "checker",
    ),
}


@pytest.mark.parametrize("over,needle", list(CASES.values()), ids=list(CASES))
def test_validate_catches(over, needle):
    errors = validate([item(**over)], SNAP, GRAPH)
    assert len(errors) == 1, errors  # each case breaks exactly one rule
    assert needle in errors[0], (needle, errors)


def test_validate_catches_zero_minutes():
    assert any("minutes" in e for e in validate([item(provenance=provenance(minutes=0))],
                                                 SNAP, GRAPH))


def test_duplicate_ids():
    # same id, different questions: only the id-uniqueness rule should fire
    a = item(question="How much capital?")
    b = item(question="A different question entirely?")
    b = dataclasses.replace(b, id=a.id)
    errors = validate([a, b], SNAP, GRAPH)
    assert any("id" in e and "unique" in e for e in errors)
    assert not any("question" in e and "unique" in e for e in errors)


def test_duplicate_questions():
    # same question, different ids: only the question-uniqueness rule should fire
    a = item(question="Shared question?")
    b = dataclasses.replace(a, id="g-0000000000")
    errors = validate([a, b], SNAP, GRAPH)
    assert any("question" in e and "unique" in e for e in errors)
    assert not any("id" in e and "unique" in e for e in errors)


def test_answerable_needs_a_citation():
    assert any("citation" in e for e in validate([item(citations=[])], SNAP, GRAPH))


def test_valid_trap_item():
    trap = item(question="Does the old framework still bind covered entities?", type="trap",
                answer="No, it was withdrawn.", trap_source=Citation("rbi:md:2", "older framework"))
    assert validate([trap], SNAP, GRAPH) == []


def test_valid_unanswerable_item():
    ua = item(question="What is the capital gains rate on gold bonds?", type="unanswerable",
              answer="Not covered by the held RBI pages.", citations=[])
    assert validate([ua], SNAP, GRAPH) == []


# ------------------------------------------------------------------ relevance / rechunk


@pytest.fixture(scope="module")
def tok():
    return load_tokenizer()


def _sentence(i: int) -> str:
    return (f"Clause {i} states that every covered applicant shall observe the standing "
            f"requirement numbered {i} without any avoidable delay or exception whatsoever.")


def _overlapping(chunks, start, end):
    return [c for c in chunks if c.start < end and c.end > start]


def test_relevance_survives_rechunk(tok):
    # a long synthetic document, so the 200- and 350-token chunkings genuinely differ
    blocks = [("heading", "Chapter I Requirements")]
    blocks += [("text", _sentence(i)) for i in range(1, 40)]
    doc = build_doc("rbi:md:7", blocks, date(2024, 1, 1))
    snap = Snapshot(docs=[doc])
    quote = _sentence(20)  # one whole paragraph; lies within one paragraph
    spans = [quote_span(Citation("rbi:md:7", quote), snap)]
    doc_id, start, end = spans[0]
    assert doc_id == "rbi:md:7"
    assert doc.text[start:end] == quote

    chunked = {}
    for budget in (200, 350):
        chunks = chunk_doc(doc, tok, max_tokens=budget)
        assert len(chunks) > 1, budget
        chunked[budget] = [(c.start, c.end) for c in chunks]
        rel = [c for c in chunks if relevant(c, spans)]
        assert rel, budget  # the quote's span is covered
        # offsets matter: only chunks that actually overlap the span are relevant
        assert rel == _overlapping(chunks, start, end), budget
        # a chunk from another document is never relevant, whatever its offsets
        assert not relevant(dataclasses.replace(chunks[0], doc_id="rbi:md:999"), spans)
    assert chunked[200] != chunked[350], "the two chunkings should differ"


def test_relevance_across_a_split_paragraph(tok):
    # one paragraph longer than 200 tokens, so it is cut at 200 but whole at 350
    long_para = " ".join(_sentence(i) for i in range(1, 13))
    doc = build_doc("rbi:md:9", [("heading", "Chapter I"), ("text", long_para)], date(2024, 1, 1))
    snap = Snapshot(docs=[doc])

    small = chunk_doc(doc, tok, max_tokens=200)
    assert len(small) >= 2  # the long paragraph is split across chunks
    cut = small[0].end  # the first cut, inside the long paragraph
    para = doc.paragraphs[1]
    assert para.start < cut < para.end
    quote = doc.text[cut - 60 : cut + 60]  # straddles the cut, within one paragraph
    spans = [quote_span(Citation("rbi:md:9", quote), snap)]
    _, start, end = spans[0]

    rel_small = [c for c in small if relevant(c, spans)]
    assert len(rel_small) == 2, [c.chunk_id for c in rel_small]  # both sides, via the overlap rule
    assert rel_small == _overlapping(small, start, end)

    large = chunk_doc(doc, tok, max_tokens=350)
    whole = [c for c in large if c.start <= start and end <= c.end]
    assert whole, "at 350 one chunk holds the quote whole"
    assert all(relevant(c, spans) for c in whole)


def _chunk(doc_id: str, start: int, end: int) -> Chunk:
    return Chunk(chunk_id=f"{doc_id}#x", doc_id=doc_id, n=1, para_ids=[],
                 text="x" * end, start=start, end=end, tokens=0, breadcrumb="")


def test_relevant_threshold_is_forty_normalised_chars():
    span = [("d", 10, 60)]  # a 50-char quote: threshold is min(40, 50) = 40
    assert relevant(_chunk("d", 0, 50), span)  # overlap [10, 50) = 40 chars
    assert not relevant(_chunk("d", 0, 49), span)  # overlap [10, 49) = 39 chars
    assert not relevant(_chunk("x", 0, 50), span)  # right offsets, wrong document

    short = [("d", 10, 40)]  # a 30-char quote: threshold is min(40, 30) = 30, so it must fit whole
    assert not relevant(_chunk("d", 0, 25), short)  # overlaps 15 chars
    assert not relevant(_chunk("d", 25, 100), short)  # overlaps 15 chars
    assert relevant(_chunk("d", 0, 100), short)  # contains the whole quote


# ------------------------------------------------------------------ split assignment


def test_split_assignment():
    order = [t for t in QUOTAS for _ in range(QUOTAS[t])]
    assert len(order) == 60

    def run(seq):
        items: list[GoldItem] = []
        splits: list[str] = []
        for i, t in enumerate(seq):
            s = assign_split(t, items)
            splits.append(s)
            items.append(item(question=f"q{i}-{t}", type=t, split=s,
                              citations=[Citation("rbi:md:1", BASE_QUOTE)]
                              if t != "unanswerable" else [],
                              trap_source=Citation("rbi:md:2", "older framework")
                              if t == "trap" else None))
        return splits

    splits = run(order)
    dev = Counter(t for t, s in zip(order, splits, strict=True) if s == "dev")
    assert sum(dev.values()) == 20
    assert splits.count("test") == 40
    assert dict(dev) == {"single_fact": 5, "table_lookup": 3, "multi_hop": 3,
                         "in_force_temporal": 3, "trap": 3, "unanswerable": 3}

    # order stability: an earlier item's split does not change when later items are added
    assert run(order[:50]) == splits[:50]


# ------------------------------------------------------------------ empty set and CLI


def test_empty_set_valid():
    assert validate([], Snapshot(), Graph(Snapshot())) == []


def cli(tmp_path: Path, command: str, *flags: str, accepted=None, rejected=None,
        snapshot: Path | None = None):
    """Run one of the gold commands on files in tmp_path: an empty public file and these answers."""
    from inforce.eval.files import write_records

    (tmp_path / "items.jsonl").write_text("", encoding="utf-8")
    argv = ["gold", command, "--accepted", str(tmp_path / "accepted.jsonl")]
    if command == "validate":
        argv += ["--items", str(tmp_path / "items.jsonl"), "--rejected",
                 str(tmp_path / "rejected.jsonl"), "--snapshot", str(snapshot or tmp_path / "none")]
    for name, records in (("accepted", accepted), ("rejected", rejected)):
        (tmp_path / f"{name}.jsonl").unlink(missing_ok=True)
        if records is not None:
            write_records(tmp_path / f"{name}.jsonl", [
                r.to_dict() if isinstance(r, GoldItem) else r for r in records])
    return runner.invoke(app, [*argv, *flags])


def accepted_item(**over) -> GoldItem:
    return pinned(item(**over), {d.doc_id: d for d in SNAP.docs})


def test_cli_validate_empty_exit_zero(tmp_path):
    for flags in ((), ("--files-only",)):
        res = cli(tmp_path, "validate", *flags)
        assert res.exit_code == 0 and "0 questions" in res.output, res.output


def test_cli_stats_empty_exit_zero(tmp_path):
    res = cli(tmp_path, "stats", accepted=[])
    assert res.exit_code == 0, res.output


def _write_snap(folder: Path) -> None:
    write_snapshot(SNAP, folder)
    write_edges(SNAP.edges, folder)


def test_cli_validate_and_stats_on_real_items(tmp_path):
    snap_dir = tmp_path / "snap"
    _write_snap(snap_dir)
    # read_snapshot accepts a folder with no stubs or lists
    rs = read_snapshot(snap_dir)
    assert {d.doc_id for d in rs.docs} == {"rbi:md:1", "rbi:md:2"}
    assert rs.stubs == [] and rs.lists == [] and len(rs.edges) == 1

    good = accepted_item()
    res = cli(tmp_path, "validate", accepted=[good], snapshot=snap_dir)
    assert res.exit_code == 0, res.output
    # from_dict round-trips the on-disk form
    assert read_items(tmp_path / "accepted.jsonl") == [good]

    res = cli(tmp_path, "stats", accepted=[good])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["total"] == 1
    assert data["by_type"] == {"single_fact": 1}
    assert data["by_split"] == {"dev": 1}
    assert data["owner_minutes"] == 5.0

    bad = accepted_item(provenance=provenance(checker="model"))
    res = cli(tmp_path, "validate", accepted=[bad], snapshot=snap_dir)
    assert res.exit_code == 1
    assert "checker" in res.output


def test_cli_validate_nonempty_without_snapshot_exits_one(tmp_path):
    res = cli(tmp_path, "validate", accepted=[accepted_item()])
    assert res.exit_code == 1
    assert "snapshot" in res.output


def test_cli_validate_reads_both_answer_files(tmp_path):
    snap_dir = tmp_path / "snap"
    _write_snap(snap_dir)
    res = cli(tmp_path, "validate", accepted=[accepted_item()], rejected=[rejection(item().question)],
              snapshot=snap_dir)
    assert res.exit_code == 1 and "1 accepted, 1 rejected" in res.output
    res = cli(tmp_path, "validate", rejected=[rejection("One question?")] * 2)
    assert res.exit_code == 1 and "2 rejected" in res.output
    res = cli(tmp_path, "validate", accepted=[accepted_item()] * 2, snapshot=snap_dir)
    assert res.exit_code == 1 and "not unique" in res.output
    many_ = [accepted_item(question=f"Question {i}?") for i in range(16)]
    res = cli(tmp_path, "validate", accepted=many_, snapshot=snap_dir)
    assert res.exit_code == 1 and "16 single_fact items, over the quota of 15" in res.output


# ------------------------------------------------------------------ harder checks


def test_quote_over_400_chars_is_rejected():
    long_quote = LONG_PARA
    assert len(normalize_text(long_quote)) > 400
    errors = validate([item(citations=[Citation("rbi:md:4", long_quote)])], LONG_SNAP, LONG_GRAPH)
    assert len(errors) == 1, errors
    assert "over 400" in errors[0] or "400" in errors[0]


def test_trap_source_must_not_be_in_force():
    # trap_source cites an in-force document: that is the whole point of a trap being wrong
    bad = item(type="trap", trap_source=Citation("rbi:md:1", BASE_QUOTE))
    errors = validate([bad], SNAP, GRAPH)
    assert any("in force" in e for e in errors)


@pytest.mark.parametrize("quote,needle", [
    ("a phrase not in the older framework page", "not found"),
    ("This older framework governed the conduct of covered entities before it went.",
     None),  # valid (control)
])
def test_trap_source_quote_is_checked(quote, needle):
    trap = item(type="trap", answer="No.", trap_source=Citation("rbi:md:2", quote))
    errors = validate([trap], SNAP, GRAPH)
    if needle is None:
        assert errors == []
    else:
        assert any(needle in e for e in errors)


ODD = build_doc("rbi:md:9", [
    ("text", "An of\ufb01cer \u2013 or a \u201cclerk\u201d \u2013 shall sign   twice."),
    ("text", "banana banana"), ("text", "shall sign"), ("text", "")], date(2024, 1, 1))


@pytest.mark.parametrize("quote", [
    BASE_QUOTE, "The rate of interest", "to the borrower. The rate", "no such words", "", " ", "of",
    "e", "officer - or a \"clerk\"", "shall sign twice.", "shall sign", "ana", "banana shall"])
def test_a_quote_is_found_where_a_search_of_the_whole_text_finds_it(quote):
    for doc in (DOC1, ODD):
        assert gold.places(quote, doc) == find_normalized(quote, doc.text)


def test_a_quote_is_not_searched_for_through_the_whole_document(monkeypatch):
    # letter by letter, a long document takes a second, and a set of drafts minutes
    searched = []

    def slow(quote, text):
        searched.append(text)
        return find_normalized(quote, text)

    monkeypatch.setattr(gold, "find_normalized", slow)
    assert validate([item()], SNAP, GRAPH) == []
    assert set(searched) == {DOC1.paragraphs[1].text}


def test_quote_span_rejects_multiple_matches():
    with pytest.raises(ValueError):
        quote_span(Citation("rbi:md:1", "The rate of interest"), SNAP)


def test_relevant_uses_normalised_length_not_raw():
    # 62 raw characters of overlap, but only 3 once normalised; a raw check would say relevant
    span = [("d", 0, 500)]  # long span, so the partial-overlap branch is used, not containment
    text = "a" + " " * 60 + "b"
    chunk = Chunk(chunk_id="d#1", doc_id="d", n=1, para_ids=[], text=text, start=0,
                  end=len(text), tokens=0, breadcrumb="")
    assert len(text) >= 40  # a raw-length check would pass the threshold
    assert len(normalize_text(text)) < 40  # the normalised length does not
    assert not relevant(chunk, span)


def test_validate_respects_audience():
    quote = "This directive governs covered entities"
    # in force for everyone, but rescinded for nbfc
    nbfc = item(entity="nbfc", citations=[Citation("rbi:md:3", quote)])
    assert any("in force" in e for e in validate([nbfc], AUD_SNAP, AUD_GRAPH))
    payments = item(entity="payments", citations=[Citation("rbi:md:3", quote)])
    assert validate([payments], AUD_SNAP, AUD_GRAPH) == []
    # an audience-specific trap: the source is not in force for nbfc, so it is a valid trap
    trap = item(entity="nbfc", type="trap", answer="No longer for nbfc.",
                citations=[Citation("rbi:md:1", BASE_QUOTE)],
                trap_source=Citation("rbi:md:3", quote))
    assert validate([trap], AUD_SNAP, AUD_GRAPH) == []


def test_stats_by_source_and_recheck_agreement():
    def made(source, agrees):
        p = provenance()
        p["source"] = source
        p["minutes"] = 2.0
        p["recheck"] = None if agrees is None else {"checked_on": AS_OF.isoformat(),
                                                    "agrees": agrees}
        return item(question=f"q-{source}-{agrees}", provenance=p)

    items = [made("rbi_faq", True), made("rbi_faq", False), made("llm", True), made("owner", None)]
    s = stats(items)
    assert s["by_source"] == {"llm": 1, "owner": 1, "rbi_faq": 2}
    assert s["owner_minutes"] == 8.0
    assert s["recheck"] == {"checked": 3, "agree": 2, "agreement": round(2 / 3, 4)}


# ------------------------------------------------------------------ malformed input and the schema


def test_cli_validate_missing_items_file_exits_one(tmp_path):
    res = runner.invoke(app, ["gold", "validate", "--items", str(tmp_path / "nope.jsonl"),
                              "--snapshot", str(tmp_path / "no-snapshot")])
    assert res.exit_code == 1
    assert "items" in res.output


def test_cli_stats_missing_answers_exits_one(tmp_path):
    assert cli(tmp_path, "stats").exit_code == 1


def test_missing_split_is_error():
    d = item().to_dict()
    del d["split"]
    assert any("split" in e for e in validate([GoldItem.from_dict(d)], SNAP, GRAPH))


def test_missing_citations_is_error():
    d = item().to_dict()
    del d["citations"]
    assert any("citation" in e for e in validate([GoldItem.from_dict(d)], SNAP, GRAPH))


def test_non_finite_minutes_is_error():
    for bad in (float("nan"), float("inf")):
        assert any("minutes" in e for e in validate([item(provenance=provenance(minutes=bad))],
                                                     SNAP, GRAPH))


def test_null_provenance_is_reported_not_crash():
    d = item().to_dict()
    d["provenance"] = None
    errors = validate([GoldItem.from_dict(d)], SNAP, GRAPH)
    assert any("provenance" in e for e in errors)


def test_null_quote_is_reported_not_crash():
    d = item().to_dict()
    d["citations"] = [{"doc_id": "rbi:md:1", "quote": None}]
    errors = validate([GoldItem.from_dict(d)], SNAP, GRAPH)
    assert errors  # reported, and no exception was raised


def test_type_as_list_is_reported_not_crash():
    d = item().to_dict()
    d["type"] = ["single_fact"]
    errors = validate([GoldItem.from_dict(d)], SNAP, GRAPH)
    assert any("type" in e for e in errors)


def test_id_must_match_question():
    assert any("id" in e for e in validate([item(id="g-wrongwrong")], SNAP, GRAPH))


def test_split_must_be_dev_or_test():
    assert any("split" in e for e in validate([item(split="maybe")], SNAP, GRAPH))


def test_source_must_be_known():
    p = provenance()
    p["source"] = "guesswork"
    assert any("source" in e for e in validate([item(provenance=p)], SNAP, GRAPH))


def test_provenance_missing_key_is_error():
    p = provenance()
    del p["source_ref"]
    assert any("provenance" in e for e in validate([item(provenance=p)], SNAP, GRAPH))


def test_non_trap_carrying_trap_source_is_error():
    bad = item(trap_source=Citation("rbi:md:2", "older framework"))
    assert any("trap_source" in e for e in validate([bad], SNAP, GRAPH))


def test_recheck_agrees_must_be_bool():
    p = provenance()
    p["recheck"] = {"checked_on": AS_OF.isoformat(), "agrees": "false"}
    assert any("agrees" in e for e in validate([item(provenance=p)], SNAP, GRAPH))


def test_unheld_document_single_error():
    errors = validate([item(citations=[Citation("rbi:md:404", "whatever text goes here")])],
                      SNAP, GRAPH)
    assert len(errors) == 1, errors
    assert "not held" in errors[0]


# ------------------------------------------------------------------ required fields


def test_missing_question_is_error():
    d = item().to_dict()
    del d["question"]
    assert any("question" in e for e in validate([GoldItem.from_dict(d)], SNAP, GRAPH))


def test_missing_answer_is_error():
    d = item().to_dict()
    del d["answer"]
    assert any("answer" in e for e in validate([GoldItem.from_dict(d)], SNAP, GRAPH))


@pytest.mark.parametrize("field", ["question", "answer"])
@pytest.mark.parametrize("bad", ["", "   ", ["list"], None])
def test_empty_or_nonstring_question_answer_is_error(field, bad):
    d = item().to_dict()
    d[field] = bad
    errors = validate([GoldItem.from_dict(d)], SNAP, GRAPH)
    assert any(field in e for e in errors), errors


def test_entity_is_required():
    d = item().to_dict()
    del d["entity"]
    assert any("entity" in e for e in validate([GoldItem.from_dict(d)], SNAP, GRAPH))


@pytest.mark.parametrize("bad", ["", "entiy", "NBFC", "hfc", "nbfcs", ["nbfc"]])
def test_invalid_entity_is_reported(bad):
    d = item().to_dict()
    d["entity"] = bad
    errors = validate([GoldItem.from_dict(d)], SNAP, GRAPH)
    assert any("entity" in e for e in errors), errors


@pytest.mark.parametrize("good", ["nbfc", "payments"])
def test_valid_entity_passes(good):
    d = item(citations=[Citation("rbi:md:1", BASE_QUOTE)]).to_dict()
    d["entity"] = good
    assert validate([GoldItem.from_dict(d)], SNAP, GRAPH) == []


def test_explicit_null_entity_is_allowed():
    # an item with no audience: explicit null, not a missing key
    d = item().to_dict()
    d["entity"] = None
    assert validate([GoldItem.from_dict(d)], SNAP, GRAPH) == []


# ------------------------------------------------------------------ validate never raises


def test_list_id_is_reported_not_crash():
    a = item()
    b = dataclasses.replace(item(question="other?"), id=["not", "text"])
    errors = validate([a, b], SNAP, GRAPH)  # Counter must not choke on an unhashable id
    assert any("id" in e for e in errors)


def test_list_question_is_reported_not_crash():
    bad = dataclasses.replace(item(), question=["list", "question"])
    errors = validate([bad], SNAP, GRAPH)
    assert any("question" in e for e in errors)


def test_list_doc_id_is_reported_not_crash():
    d = item().to_dict()
    d["citations"] = [{"doc_id": ["rbi:md:1"], "quote": "x"}]
    errors = validate([GoldItem.from_dict(d)], SNAP, GRAPH)
    assert errors  # reported, and docs.get did not choke on an unhashable key


def test_non_object_jsonl_line_is_reported_not_crash(tmp_path):
    path = tmp_path / "items.jsonl"
    path.write_text("[1, 2, 3]\n", encoding="utf-8")
    items = read_items(path)  # must not raise
    errors = validate(items, SNAP, GRAPH)
    assert errors


def test_stats_mixed_split_does_not_crash():
    a = item(question="qa")
    b = item(question="qb")
    b = dataclasses.replace(b, split=None)  # one item without a split, one with
    s = stats([a, b])  # sorting None against a str must not raise
    assert s["total"] == 2


# ------------------------------------------------------------------ the two answer files together


def rejection(question: str) -> dict:
    return {**item(question=question).to_dict(), "reason": "wrong", "rejected_on": "2026-06-01"}


def many(type: str, n: int) -> list[GoldItem]:
    return [item(question=f"Question {i} on the {type}?", type=type) for i in range(n)]


def test_a_question_in_both_files_is_an_error():
    q = item().question
    assert validate([item()], SNAP, GRAPH, [rejection("Another question?")]) == []
    for same in (q, q.upper(), f"  {q}\u200b"):  # the same question however it is written
        errors = validate([item()], SNAP, GRAPH, [rejection(same)])
        assert any("1 accepted, 1 rejected" in e for e in errors), same


def test_a_question_rejected_twice_is_an_error():
    errors = validate([], SNAP, GRAPH, [rejection("One question?"), rejection("One question?")])
    assert any("0 accepted, 2 rejected" in e for e in errors)


def test_a_type_over_its_quota_is_an_error():
    from inforce.eval.gold import QUOTAS

    full = many("single_fact", QUOTAS["single_fact"])
    assert validate(full, SNAP, GRAPH) == []
    errors = validate([*full, item(question="One too many?")], SNAP, GRAPH)
    assert errors == ["16 single_fact items, over the quota of 15"]


@pytest.mark.parametrize("over, needle", [
    ({"citations": [Citation("rbi:md:1", "x" * 500)]}, "over 400"),
    ({"citations": [Citation("rbi:md:1", None)]}, "not text"),
    ({"citations": []}, "no citation"),
    ({"split": "maybe"}, "split"),
    ({"id": "g-wrongwrong"}, "id does not match"),
])
def test_without_documents_the_item_itself_is_still_checked(over, needle):
    assert validate([item()], None, None) == []
    # whether the quote is on the page is not known, and so not reported
    assert validate([item(citations=[Citation("rbi:md:404", "not on any page")])], None, None) == []
    assert any(needle in e for e in validate([item(**over)], None, None))


def test_cli_validate_names_a_line_it_cannot_read(tmp_path):
    (tmp_path / "items.jsonl").write_text("{not json\n")
    res = runner.invoke(app, ["gold", "validate", "--files-only", "--items",
                              str(tmp_path / "items.jsonl")])
    assert res.exit_code == 1 and "line 1" in res.output


def test_ci_runs_the_check_that_needs_no_documents():
    ci = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text()
    assert "inforce gold validate --files-only" in ci
