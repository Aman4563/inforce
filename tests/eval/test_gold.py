"""The gold-set schema, its validator, the relevance spans and the split assignment.

The documents and quotes here are made up (clearly not RBI text): the real 100 gold items
are confirmed by the owner in a later task and ``eval/gold/items.jsonl`` starts empty.
Token counts for the re-chunking test use the active embedder's pinned tokenizer, as the
chunker tests do; CI fetches it before pytest, so this fails rather than skips if missing.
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
from inforce.eval.gold import (
    QUOTAS,
    Citation,
    GoldItem,
    assign_split,
    make_id,
    quote_span,
    read_items,
    relevant,
    validate,
)
from inforce.graph.edges import edge_id
from inforce.graph.status import Graph
from inforce.index.chunker import chunk_doc, load_tokenizer
from inforce.models import Chunk, Doc, Edge, Evidence, Paragraph
from inforce.store import Snapshot, read_snapshot, write_edges, write_snapshot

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


def test_duplicate_ids_and_questions():
    one = item()
    errors = validate([one, one], SNAP, GRAPH)
    assert any("unique" in e or "duplicate" in e for e in errors)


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
    assert len(order) == 100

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
    assert sum(dev.values()) == 33
    assert splits.count("test") == 67
    assert dict(dev) == {"single_fact": 8, "table_lookup": 5, "multi_hop": 5,
                         "in_force_temporal": 5, "trap": 5, "unanswerable": 5}

    # order stability: an earlier item's split does not change when later items are added
    assert run(order[:50]) == splits[:50]


# ------------------------------------------------------------------ empty set and CLI


def test_empty_set_valid():
    assert validate([], Snapshot(), Graph(Snapshot())) == []


def test_cli_validate_empty_exit_zero(tmp_path):
    items = tmp_path / "items.jsonl"
    items.write_text("", encoding="utf-8")
    res = runner.invoke(app, ["gold", "validate", "--items", str(items),
                              "--snapshot", str(tmp_path / "no-snapshot")])
    assert res.exit_code == 0, res.output


def test_cli_stats_empty_exit_zero(tmp_path):
    items = tmp_path / "items.jsonl"
    items.write_text("", encoding="utf-8")
    res = runner.invoke(app, ["gold", "stats", "--items", str(items)])
    assert res.exit_code == 0, res.output


def test_shipped_items_file_is_empty():
    path = Path(__file__).resolve().parents[2] / "eval" / "gold" / "items.jsonl"
    assert path.exists()
    assert path.read_text(encoding="utf-8").strip() == ""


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

    good = tmp_path / "good.jsonl"
    good.write_text(json.dumps(item().to_dict()) + "\n", encoding="utf-8")
    # from_dict round-trips the on-disk form
    assert read_items(good) == [item()]
    res = runner.invoke(app, ["gold", "validate", "--items", str(good),
                              "--snapshot", str(snap_dir)])
    assert res.exit_code == 0, res.output

    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps(item(provenance=provenance(checker="model")).to_dict()) + "\n",
                   encoding="utf-8")
    res = runner.invoke(app, ["gold", "validate", "--items", str(bad), "--snapshot", str(snap_dir)])
    assert res.exit_code == 1
    assert "checker" in res.output

    res = runner.invoke(app, ["gold", "stats", "--items", str(good)])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["total"] == 1
    assert data["by_type"] == {"single_fact": 1}
    assert data["by_split"] == {"dev": 1}
    assert data["owner_minutes"] == 5.0


def test_cli_validate_nonempty_without_snapshot_exits_one(tmp_path):
    good = tmp_path / "good.jsonl"
    good.write_text(json.dumps(item().to_dict()) + "\n", encoding="utf-8")
    res = runner.invoke(app, ["gold", "validate", "--items", str(good),
                              "--snapshot", str(tmp_path / "no-snapshot")])
    assert res.exit_code == 1
    assert "snapshot" in res.output
