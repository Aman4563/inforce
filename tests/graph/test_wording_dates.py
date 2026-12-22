"""RBI's "Updated as on" date decides whether an amendment is already in the held wording. Here
that date is tried on the whole corpus: the words an amendment brings are in the held text if it
was in effect by that date, and are not if it comes later. Needs data/snapshot/rbi."""

import re
from pathlib import Path

import pytest

from inforce.graph import build_graph
from inforce.graph.amend_clauses import read_clause
from inforce.graph.amendments import list_header, outside_quotes, statements
from inforce.graph.clauses import sentences
from inforce.store import read_snapshot

SNAPSHOT = Path("data/snapshot/rbi")
LABEL = re.compile(r"^[\"'\s]*(?:\w{1,3}\.\s*|(?:\d+\w?)?(?:\s*\(\w{1,5}\))+\s*)?")
IN_LINE = re.compile(r"(?:words?|by adding|as)\s+[\"'\u2018]([^\"\u2019']{12,})[\"'\u2019]")
# It adds a line to Annex I of 12961, which paragraph 12 mentions and RBI's page does not have
NOT_ON_THE_PAGE = {"rbi:nt:13379"}
FEW = 25  # characters: shorter text may be anywhere
NOT_NEW = re.compile(r"come into (?:force|effect)|shall be applicable (?:from|when)|consequen"
                     r"|following amendments|Chief General Manager", re.IGNORECASE)


def key(text: str) -> str:
    """Letters and digits only, without the marks of footnotes."""
    text = re.sub(r"(?<=[A-Za-z.,])\d{1,3}(?=[A-Z\\[])|\[|\]", "", text)
    return re.sub(r"[^a-z0-9]", "", text.lower())


def new_words(doc) -> list[str]:
    at = statements(doc)[-1].at
    plain = outside_quotes(doc.paragraphs)
    out = []
    for i, p in enumerate(doc.paragraphs):
        if i <= at or p.kind == "heading" or NOT_NEW.search(p.text):
            continue
        if list_header(doc, p) is not None:
            continue  # about another Direction
        clause = plain[i] and any(read_clause(p.text[a:b]) for a, b in sentences(p.text))
        if clause:
            out += [key(w) for w in IN_LINE.findall(p.text)]
        else:
            out.append(key(LABEL.sub("", p.text)))
    return [w for w in out if len(w) > FEW]


def part_held(words: str, held: str) -> float:
    """How much of ``words`` is in ``held``, in pieces: one mark or label may differ."""
    pieces = [words[i:i + FEW] for i in range(0, len(words) - FEW + 1, FEW)]
    return sum(x in held for x in pieces) / len(pieces)


@pytest.mark.raw
def test_the_updated_as_on_date_says_what_the_wording_has():
    if not (SNAPSHOT / "docs.jsonl").exists():
        pytest.skip("no snapshot")
    snap = read_snapshot(SNAPSHOT)
    docs = {d.doc_id: d for d in snap.docs}
    report = build_graph(snap, [], previous=[]).report["amendments"]["all"]
    share: dict[bool, dict[str, float]] = {True: {}, False: {}}
    for a in report:
        first = next(iter(a["targets"]), None)
        if a["issued"] < "2025" or first is None or not first["held"]:
            continue
        words, held = new_words(docs[a["doc_id"]]), key(docs[first["target"]].text)
        if words:
            share[first["in_held_wording"]][a["doc_id"]] = (
                round(sum(part_held(w, held) for w in words) / len(words), 2))
    assert len(share[True]) >= 21
    assert {k: v for k, v in share[True].items() if v < 0.7}.keys() == NOT_ON_THE_PAGE
    assert {"rbi:nt:13493", "rbi:nt:13494", "rbi:nt:13501", "rbi:nt:13672",
            "rbi:nt:13673"} <= set(share[False])
    # new text that replaces old repeats some of it, so not none: a third at the most
    assert {k: v for k, v in share[False].items() if v > 0.5} == {}
