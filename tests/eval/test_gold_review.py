"""The owner's review of drafted gold questions, and the later recheck.

Every answer here is scripted. All files are in tmp_path, and the guard in conftest.py fails any test
that changes the real gold set. The documents are invented.
"""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import fcntl
import io
import json
import os
import pty
import re
import select
import signal
import stat
import struct
import sys
import termios
import time
import unicodedata
from datetime import date, timedelta
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from inforce.cli import app
from inforce.eval import files as F
from inforce.eval import readers
from inforce.eval import review as R
from inforce.eval import screen as S
from inforce.eval.candidates import Candidate, cand_id, read_candidates, write_candidates
from inforce.eval.gold import QUOTAS, Citation, GoldItem, make_id, read_items, validate
from inforce.eval.public import pinned
from inforce.graph.edges import edge_id
from inforce.graph.status import Graph
from inforce.models import Doc, Edge, Evidence, Paragraph
from inforce.store import Snapshot, write_graph, write_snapshot

ROOT = Path(__file__).resolve().parents[2]
TODAY = date(2026, 6, 1)
CHANGED = date(2025, 1, 1)


# ------------------------------------------------------------------ an invented corpus


def build(doc_id: str, title: str, blocks: list[tuple], start: date) -> Doc:
    paras, at = [], 0
    for n, (kind, number, text) in enumerate(blocks, 1):
        cells = text.split(" | ") if kind == "table_row" else []
        paras.append(Paragraph(para_id=f"{doc_id}/{n:04d}", doc_id=doc_id, ordinal=n,
                               number=number, chapter="Chapter I - Buffers", section=None,
                               kind=kind, text=text, start=at, end=at + len(text), cells=cells))
        at += len(text) + 1
    kind = doc_id.split(":")[1]
    return Doc(doc_id=doc_id, kind=kind, rbi_id=int(doc_id.rsplit(":", 1)[1]),
               refs=[f"TEST/{doc_id.rsplit(':', 1)[1]}/1"], title=title, issued=start,
               effective=start, version_date=start, entity_types=["nbfc"],
               listed_status="current", parent_ids=[], paragraphs=paras)


NEW = build("rbi:md:100", "Covered Entities (Buffers) Directions", [
    ("heading", None, "Chapter I - Buffers"),
    ("text", "1", "1. Every covered entity shall keep a reserve of nine units of capital."),
    ("text", "2", "2. A covered entity shall file its statement within fifteen days."),
    ("text", "3", "3. A covered entity shall hold a buffer at the following rates:"),
    ("table_row", None, "Class | Buffer (in per cent)"),
    ("table_row", None, "Class one | 4"),
    ("table_row", None, "Class two | 6"),
], CHANGED)
OLD = build("rbi:nt:50", "Covered Entities (Reserve) Circular", [
    ("text", "1", "1. Every covered entity shall keep a reserve of five units of capital."),
], date(2020, 1, 1))
GONE = Edge(edge_id=edge_id("WITHDRAWN_BY", "rbi:md:100", "rbi:nt:50", None), type="WITHDRAWN_BY",
            src="rbi:md:100", dst="rbi:nt:50", effective=CHANGED, observed=CHANGED, audience=None,
            provenance="explicit", evidence=Evidence("rbi:md:100", "reserve of nine units"),
            extractor="test", verified=True, review="none")
SNAP = Snapshot(docs=[NEW, OLD], edges=[GONE])
GRAPH = Graph(SNAP)

RESERVE = Citation("rbi:md:100", "keep a reserve of nine units of capital")
FILING = Citation("rbi:md:100", "2. A covered entity shall file its statement within fifteen days.")
ROW = Citation("rbi:md:100", "Class one | 4")
OLD_RESERVE = Citation("rbi:nt:50", "keep a reserve of five units of capital")


def verdict(supports="yes", right="yes", issue="", model="model-one", mine=False) -> dict:
    return {"model": model, "same_as_generator": mine, "supports": supports,
            "answer_correct": right, "issue": issue}


def cand(question: str, type: str = "single_fact", a: dict | None = None, b: dict | None = None,
         **over) -> Candidate:
    checks = {"code": {"ok": True, "reasons": []},
              "model_a": a or verdict(mine=True), "model_b": b or verdict(model="model-two")}
    base = {
        "cand_id": cand_id(type, question), "id": make_id(question), "question": question,
        "type": type, "as_of": TODAY, "entity": "nbfc", "answer": "Nine units of capital.",
        "citations": [RESERVE],
        "trap_source": OLD_RESERVE if type == "trap" else None,
        "provenance": {"source": "llm", "source_ref": "test", "prechecks": checks,
                       "generator": {"backend": "ollama", "model": "model-one"}, "recheck": None}}
    base.update(over)
    return Candidate(**base)


def as_read(c: Candidate, snap: Snapshot) -> Candidate:
    """``c`` with its verdicts given on the text it has now, where it can be shown to a reader."""
    checks = (c.provenance or {}).get("prechecks") or {}
    with contextlib.suppress(LookupError, AttributeError):
        now = readers.item(c, snap, Graph(snap))["id"]
        for v in (checks.get("model_a"), checks.get("model_b")):
            if isinstance(v, dict):
                v.setdefault("item", now)
    return c


class Files:
    def __init__(self, tmp: Path, cands: list[Candidate], items: list[GoldItem] = (),
                 snap: Snapshot | None = None):
        self.cands, self.items = tmp / "candidates.jsonl", tmp / "gold" / "accepted.jsonl"
        self.rejected, self.snap = tmp / "gold" / "rejected.jsonl", tmp / "snapshot"
        self.copies = tmp / "copies"
        tmp.mkdir(exist_ok=True)
        snap = snap or SNAP
        write_candidates([as_read(c, snap) for c in cands], self.cands)
        docs = {d.doc_id: d for d in snap.docs}
        self.items.parent.mkdir()
        self.items.write_text("".join(
            json.dumps(pinned(i, docs).to_dict()) + "\n" for i in items))
        self.rejected.write_text("")
        write_snapshot(snap, self.snap)
        write_graph(snap, self.snap)

    def kept(self) -> list[GoldItem]:
        return read_items(self.items)

    def refused(self) -> list[dict]:
        return [json.loads(x) for x in self.rejected.read_text().splitlines()]

    def copied(self) -> list[Path]:
        """The second copies, oldest first. The latest has the files as they are now."""
        places = sorted(self.copies.iterdir()) if self.copies.exists() else []
        if places:
            for path in (self.items, self.rejected):
                assert (places[-1] / path.name).read_bytes() == path.read_bytes()
        return places


class Keys:
    """Scripted keys; ``at_prompt`` runs before each is given, to see what is already saved. The
    page before the first question is left with a key of its own."""

    def __init__(self, *keys: str, at_prompt=None):
        self.keys, self.prompts, self.at_prompt, self.starts = list(keys), [], at_prompt, 0

    def __call__(self, prompt: str) -> str:
        if prompt == R.START:
            self.starts += 1
            return ""
        self.prompts.append(prompt)
        if self.at_prompt is not None:
            self.at_prompt(len(self.prompts))
        if not self.keys:
            raise EOFError
        return self.keys.pop(0)


class Clock:
    """Seconds that move on by ``step`` every time they are read."""

    def __init__(self, step: float = 30.0):
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def go(files: Files, *keys, clock=None, **kw):
    out = io.StringIO()
    keys = keys[0] if keys and isinstance(keys[0], Keys) else Keys(*keys)
    stats = R.review(files.cands, files.items, files.rejected, snapshot=files.snap, today=TODAY,
                     input=keys, console=Console(file=out, width=100), clock=clock or Clock(), **kw)
    return stats, " ".join(out.getvalue().split()), out.getvalue()


def asked(text: str) -> str:
    """What a session showed before its end, where the questions that have an answer are listed."""
    return re.split(r"(?:Accepted|Turned down), \d", text)[0]


# ------------------------------------------------------------------ accept and reject


def test_accept_writes_item(tmp_path):
    c = cand("How large a reserve must a covered entity keep?")
    files = Files(tmp_path, [c])
    stats, _, _ = go(files, "y", clock=Clock(step=45))
    (it,) = files.kept()
    assert (stats.accepted, stats.shown) == (1, 1)
    assert it.id == c.id
    # which part it is for is not known yet, and nothing in the file pretends otherwise
    assert not {"split", "group"} & F.read_records(files.items)[0].keys()
    prov = it.provenance
    assert prov["checker"] == "owner" and prov["checked_on"] == "2026-06-01"
    assert prov["minutes"] == pytest.approx(0.75)
    assert prov["cand_id"] == c.cand_id and prov["prechecks"]["model_a"]["supports"] == "yes"
    assert validate([it], SNAP, GRAPH) == []
    assert files.refused() == []


def test_minutes_are_never_zero(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    go(files, "y", clock=Clock(step=0.001))
    assert files.kept()[0].provenance["minutes"] > 0


@pytest.mark.parametrize("answer, reason", [("1", "unclear"), ("2", "wrong"), ("vague", "vague"),
                                            ("  Two  words ", "two")])
def test_reject_records_reason(tmp_path, answer, reason):
    c = cand("How large a reserve must a covered entity keep?")
    files = Files(tmp_path, [c])
    stats, _, _ = go(files, "n", answer)
    (r,) = files.refused()
    assert stats.rejected == 1 and files.kept() == []
    assert r["reason"] == reason and r["rejected_on"] == "2026-06-01"
    assert r["cand_id"] == c.cand_id and r["question"] == c.question and r["minutes"] > 0


@pytest.mark.parametrize("key", ["", "x", "9", "q"])
def test_a_rejection_can_be_called_off_at_the_reason(tmp_path, key):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    stats, _, _ = go(files, "n", key, "y")  # no reason: back to the question, nothing written
    assert files.refused() == [] and len(files.kept()) == 1
    assert stats.shown == 1


def test_every_rejection_is_kept(tmp_path):
    drafts = [cand(f"Question {i} on the reserve?") for i in range(4)]
    files = Files(tmp_path, drafts)
    go(files, "n", "1", "n", "2", "q")
    go(files, "n", "3", "y")  # and in a later session
    assert [r["cand_id"] for r in files.refused()] == [c.cand_id for c in drafts[:3]]
    assert [i.id for i in files.kept()] == [drafts[3].id]


def test_a_reason_of_ones_own(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    go(files, "n", "8", "Boring")
    assert files.refused()[0]["reason"] == "boring"


def test_an_unknown_key_changes_nothing_and_asks_again(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    stats, _, _ = go(files, "x", "", "Y")
    assert stats.accepted == 1 and len(files.kept()) == 1


def test_an_item_the_validator_refuses_is_not_written(tmp_path):
    lost = cand("Is this quote on the page?", citations=[Citation("rbi:md:100", "no such words")])
    files = Files(tmp_path, [lost])
    stats, text, _ = go(files, "y", "s", show_failed=True)
    assert files.kept() == [] and stats.accepted == 0 and stats.refused == 1
    assert "Not saved" in text and "not found" in text


def test_a_question_already_in_the_gold_set_is_not_asked(tmp_path):
    c = cand("How large a reserve must a covered entity keep?")
    files = Files(tmp_path, [c], items=held("single_fact", 1, question=c.question))
    stats, _, _ = go(files, "y")
    assert stats.shown == 0 and len(files.kept()) == 1


# ------------------------------------------------------------------ saving, resuming, undoing


def test_saved_after_every_key(tmp_path):
    files = Files(tmp_path, [cand(f"Question {i} on the reserve?") for i in range(3)])
    seen = []
    keys = Keys("y", "n", "1", "y", at_prompt=lambda n: seen.append(
        (len(files.kept()), len(files.refused()))))
    stats, _, _ = go(files, keys)
    # before each prompt: first question, second question, its reason, third question, the end
    assert seen == [(0, 0), (1, 0), (1, 0), (1, 1), (2, 1)]
    assert stats.quit is False


def test_a_later_session_does_not_ask_again(tmp_path):
    cands = [cand(f"Question {i} on the reserve?") for i in range(4)]
    files = Files(tmp_path, cands)
    go(files, "y", "n", "3", "q")
    stats, text, _ = go(files, "q")
    assert stats.shown == 1 and cands[2].question in text
    assert cands[0].question not in asked(text) and cands[1].question not in asked(text)


def test_quit_and_end_of_input_stop_quietly(tmp_path):
    files = Files(tmp_path, [cand(f"Question {i} on the reserve?") for i in range(3)])
    stats, _, _ = go(files, "y", "q")
    assert stats.quit and stats.accepted == 1
    stats, _, _ = go(files)  # the input ends at once
    assert stats.quit and len(files.kept()) == 1


def test_ctrl_c_keeps_what_was_saved(tmp_path):
    files = Files(tmp_path, [cand(f"Question {i} on the reserve?") for i in range(2)])

    def stop(n):
        if n == 2:
            raise KeyboardInterrupt

    stats, _, _ = go(files, Keys("y", "y", at_prompt=stop))
    assert stats.quit and len(files.kept()) == 1


def test_undo_takes_back_the_last_answer(tmp_path):
    a, b = cand("Question one on the reserve?"), cand("Question two on the reserve?")
    files = Files(tmp_path, [a, b])
    stats, _, _ = go(files, "y", "u", "n", "1", "u", "y", "y")
    assert [i.question for i in files.kept()] == [a.question, b.question]
    assert files.refused() == [] and stats.accepted == 2 and stats.rejected == 0


def test_the_very_last_answer_can_be_taken_back(tmp_path):
    files = Files(tmp_path, [cand("The only question?")])
    stats, _, _ = go(files, "y", "u", "n", "2")
    assert files.kept() == [] and files.refused()[0]["reason"] == "wrong"
    assert (stats.accepted, stats.rejected, stats.shown) == (0, 1, 1)


def test_undo_of_a_skip_asks_again(tmp_path):
    a, b = cand("Question one on the reserve?"), cand("Question two on the reserve?")
    files = Files(tmp_path, [a, b])
    stats, _, _ = go(files, "s", "u", "y", "q")
    assert [i.question for i in files.kept()] == [a.question] and stats.skipped == 0


def test_undo_with_nothing_to_take_back(tmp_path):
    files = Files(tmp_path, [cand("Question one on the reserve?")])
    stats, text, _ = go(files, "u", "y")
    assert stats.accepted == 1 and "Nothing to undo" in text


def test_a_skipped_item_comes_last_next_time(tmp_path):
    cands = [cand(f"Question {i} on the reserve?") for i in range(3)]
    files = Files(tmp_path, cands)
    stats, _, _ = go(files, "s", "q")
    assert stats.skipped == 1
    assert [c.question for c in read_candidates(files.cands)] == [
        cands[1].question, cands[2].question, cands[0].question]
    assert files.kept() == [] and files.refused() == []


# ------------------------------------------------------------------ which items, in which order


def test_agreed_items_first_then_disagreements_and_failures_hidden(tmp_path):
    split = cand("The models disagree here?", b=verdict("partial", "yes", "half of it"))
    wrong = cand("Is the answer right here?", b=verdict("yes", "no", "it is ten"))
    lost = cand("Is this quote on the page?", citations=[Citation("rbi:md:100", "no such words")])
    good = cand("Do both models agree here?")
    files = Files(tmp_path, [split, wrong, lost, good])
    stats, text, raw = go(files, *"ssss")
    at = [raw.index(c.question) for c in (good, wrong, split)]
    assert at == sorted(at) and lost.question not in raw
    assert (stats.hidden, stats.shown) == (1, 3)
    assert "1 more failed the code check" in text

    stats, text, raw = go(files, *"ssss", show_failed=True)
    assert (stats.hidden, stats.shown) == (0, 4)
    assert raw.index(lost.question) > raw.index(split.question)
    assert "not found" in text  # and says why it failed


OTHER = build("rbi:md:200", "Fees Directions",
              [("text", "1", "1. Every covered entity shall pay a fee of two units.")], CHANGED)


def on_rules(*drafts: tuple[str, Citation]) -> list[Candidate]:
    return [cand(f"{name} on the reserve?", citations=[quote]) for name, quote in drafts]


def accepted_in_order(files: Files, n: int) -> list[str]:
    go(files, *["y"] * n, "q")
    return [i.question.split()[0] for i in files.kept()]


def test_drafts_on_one_rule_come_one_after_another(tmp_path):
    files = Files(tmp_path, [
        *on_rules(("A", RESERVE), ("B", FILING), ("C", ROW), ("D", RESERVE), ("E", FILING)),
        unanswerable([{"doc_id": "rbi:md:100", "para_ids": ["rbi:md:100/0002"]}])])
    assert accepted_in_order(files, 6) == ["A", "D", "B", "E", "C", "What"]


def test_one_rule_is_one_however_it_is_rested_on(tmp_path):
    traps = [cand(f"{name} on the reserve?", "trap", citations=[q])  # they share the old rule
             for name, q in (("T", RESERVE), ("U", FILING))]
    left = cand("V on the reserve?", citations=[ROW])  # ROW is in the rule that W leaves out
    other = cand("W on the reserve?", citations=[Citation("rbi:md:200", "a fee of two units")])
    other.provenance["beside"] = ["rbi:md:100/0004"]
    between = unanswerable([{"doc_id": "rbi:md:100", "para_ids": ["rbi:md:100/0002"]}])
    snap = Snapshot(docs=[NEW, OLD, OTHER], edges=[GONE])
    files = Files(tmp_path, [traps[0], between, left, traps[1], other], snap=snap)
    assert accepted_in_order(files, 5) == ["T", "U", "What", "V", "W"]


def test_a_skipped_draft_is_not_brought_forward_by_one_on_its_rule(tmp_path):
    files = Files(tmp_path, on_rules(("A", RESERVE), ("C", RESERVE), ("B", FILING)))
    go(files, "s", "q")  # A, the first
    assert accepted_in_order(files, 3) == ["C", "B", "A"]
    assert "skipped" not in files.kept()[-1].provenance


def test_two_drafts_of_one_question_are_asked_once(tmp_path):
    q = "How large a reserve must a covered entity keep?"
    files = Files(tmp_path, [cand(q), cand(q, cand_id="c-other")])
    stats, _, _ = go(files, "y", "y")
    assert (stats.shown, stats.accepted, stats.refused) == (1, 1, 0)
    # taking the answer back brings the question back, and a rejection closes it as well
    files = Files(tmp_path / "again", [cand(q), cand(q, cand_id="c-other")])
    stats, _, _ = go(files, "y", "u", "n", "1", "y")
    assert (len(files.kept()), len(files.refused())) == (0, 1)
    stats, _, _ = go(files, "y")
    assert stats.shown == 0


@pytest.mark.parametrize("answer", [("y",), ("n", "1")])
def test_a_draft_that_another_answer_closed_is_counted(tmp_path, answer):
    q = "How large a reserve must a covered entity keep?"
    lost = cand(q, cand_id="c-lost", citations=[Citation("rbi:md:100", "no such words")])
    files = Files(tmp_path, [cand(q), cand(q, cand_id="c-other"), lost, cand("How big is it?")])
    said = "2 more not shown: another draft of the same question has its answer."
    stats, text, _ = go(files, *answer, "q")
    assert (stats.same, stats.left, stats.hidden) == (2, 1, 0) and said in text
    stats, text, _ = go(files, "q")  # and in a later session
    assert (stats.same, stats.left, stats.hidden) == (2, 1, 0) and said in text


def test_the_end_of_a_session_says_how_far_the_set_is_and_how_to_go_on(tmp_path):
    total = sum(QUOTAS.values())
    files = Files(tmp_path, [cand(f"Question {i}?") for i in range(4)])
    _, text, _ = go(files, "y", "n", "1", "s", "q")
    assert "This time: 1 accepted, 1 rejected, 1 skipped." in text
    assert f"In all: 1 of {total} accepted, {total - 1} to go, 2 drafts left." in text
    assert "The same command goes on from here." in text
    _, text, _ = go(files, "y", "y")
    assert f"In all: 3 of {total} accepted, {total - 3} to go, no draft left." in text
    assert "The same command goes on" not in text.split("In all")[1]
    lack = ", ".join(f"{n - 3 * (t == 'single_fact')} {R.name_of(t)}" for t, n in QUOTAS.items())
    assert f"The set still needs {lack}." in text


def test_a_draft_that_waits_for_the_search_is_counted_as_that(tmp_path):
    lost = cand("Is this quote on the page?", citations=[Citation("rbi:md:100", "no such words")])
    files = Files(tmp_path, [cand("How large is the reserve?"), unanswerable(None), lost])
    stats, text, _ = go(files, "q")
    assert (stats.waiting, stats.hidden, stats.shown) == (1, 1, 1)
    assert f"1 more waits for a search of the documents (`{R.SEARCH}`)." in text
    assert "1 more failed the code check" in text


def test_a_draft_of_an_unknown_type_can_be_seen_and_mended(tmp_path):
    odd = cand("How large is the reserve?", "riddle")
    files = Files(tmp_path, [odd])
    stats, text, _ = go(files, "q", show_failed=True)
    assert stats.shown == 1 and "unknown type" in text


def test_a_draft_no_model_has_read(tmp_path, monkeypatch):
    c = cand("How large is it?")
    c.provenance["prechecks"] = {}
    files = Files(tmp_path, [c])
    editor(tmp_path, monkeypatch, f"it['question'] = 'How large is the reserve?'; {SAVE}")
    stats, text, _ = go(files, "e", "y")
    assert stats.accepted == 1 and "Model" not in text and "models read" not in text


def held(type: str, n: int, question: str = "") -> list[GoldItem]:
    out = []
    for i in range(n):
        c = cand(question or f"Held {type} question {i}?", type)
        out.append(GoldItem(
            id=c.id, question=c.question, type=type, as_of=TODAY, entity="nbfc", answer="Nine.",
            citations=c.citations, trap_source=c.trap_source,
            provenance={**c.provenance, "checker": "owner", "checked_on": "2026-05-01",
                        "minutes": 1.0}))
    return out


def test_full_quota_type_skipped(tmp_path):
    trap, fact = cand("Is it still five units?", "trap"), cand("How large is the reserve?")
    files = Files(tmp_path, [trap, fact], items=held("trap", QUOTAS["trap"]))
    stats, text, _ = go(files, "y")
    assert stats.accepted == 1 and files.kept()[-1].type == "single_fact"
    assert trap.question not in text and stats.full == 1
    assert f"{QUOTAS['trap']} of {sum(QUOTAS.values())} accepted" in text
    assert "1 more not shown: their type has its quota." in text


def test_drafts_of_a_full_type_are_not_among_those_left(tmp_path):
    room = QUOTAS["trap"] - 1
    files = Files(tmp_path, [cand(f"Trap {i}?", "trap") for i in range(3)] + [cand("A fact?")],
                  items=held("trap", room))
    lines, _, _ = begin(files, "q")
    assert "to go · 4 drafts left" in lines[0]
    screens, _ = pages(files, "y", "q")  # with this trap the type has all it can take
    assert "to go · 4 drafts left" in screens[0][0] and "to go · 1 draft left" in screens[1][0]
    lines, _, _ = begin(files, "q")
    assert "to go · 1 draft left" in lines[0]


def test_a_type_that_fills_up_during_the_session_is_skipped(tmp_path):
    traps = [cand(f"Is it still five units, case {i}?", "trap") for i in range(3)]
    files = Files(tmp_path, traps, items=held("trap", QUOTAS["trap"] - 1))
    stats, _, _ = go(files, "y", "y", "y")
    assert stats.accepted == 1 and stats.full == 2
    assert len(files.kept()) == QUOTAS["trap"]


def test_a_skipped_draft_is_not_left_when_its_type_has_filled_up_since(tmp_path):
    traps = [cand(f"Is it still five units, case {i}?", "trap") for i in range(2)]
    files = Files(tmp_path, traps, items=held("trap", QUOTAS["trap"] - 1))
    stats, text, _ = go(files, "s", "y")
    assert (stats.skipped, stats.full, stats.left) == (1, 1, 0)
    assert "no draft left" in text and "The same command goes on from here" not in text
    # with room in its type it is left, and comes again
    files = Files(tmp_path / "2", traps)
    stats, text, _ = go(files, "s", "y")
    assert (stats.skipped, stats.full, stats.left) == (1, 0, 1)
    assert "1 draft left" in text and "The same command goes on from here" in text


# ------------------------------------------------------------------ the screen


def test_the_screen_shows_what_a_decision_needs(tmp_path):
    c = cand("Is the reserve still five units?", "trap",
             a=verdict(mine=True), b=verdict(issue="reads well", model="model-two"))
    files = Files(tmp_path, [c])
    _, text, _ = go(files, "q")
    for part in (
        "Is the reserve still five units?", "trap", "1 June 2026", "NBFCs",
        "Nine units of capital.",
        "Covered Entities (Buffers) Directions", "TEST/100/1", "in force on 1 June 2026",
        "1. Every covered entity shall keep a reserve of nine units of capital.",
        "Covered Entities (Reserve) Circular", "withdrawn since 1 January 2025",
        "reserve of five units", "model-one (the model that drafted it)", "model-two", "reads well",
        f"0 of {sum(QUOTAS.values())} accepted, {sum(QUOTAS.values())} to go", "1 draft left",
        f"trap · {c.id} · 0 of {QUOTAS['trap']} so far", "exception",
    ):
        assert part in text, part
    assert "2. A covered entity shall file its statement" not in text  # another rule


def test_the_quote_is_highlighted(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    out = io.StringIO()
    R.review(files.cands, files.items, files.rejected, snapshot=files.snap, today=TODAY,
             input=Keys("q"), clock=Clock(),
             console=Console(file=out, width=200, force_terminal=True, color_system="standard"))
    assert "\x1b[1;7mkeep a reserve of nine units of capital\x1b[0m" in out.getvalue()


def test_a_table_row_is_shown_with_its_columns_and_lead_in(tmp_path):
    c = cand("What buffer must class one hold?", "table_lookup", answer="4 per cent.",
             citations=[ROW])
    files = Files(tmp_path, [c])
    _, text, _ = go(files, "q")
    assert "3. A covered entity shall hold a buffer at the following rates:" in text
    assert "Class | Buffer (in per cent)" in text and "Class one | 4" in text
    assert text.index("Buffer (in per cent)") < text.index("Class one | 4")


def test_an_unanswerable_item_shows_the_passages_a_search_found(tmp_path):
    none = {"model": "model-one", "same_as_generator": True, "answerable_from_these": "no",
            "issue": "no fee is given"}
    c = cand("What fee does a covered entity pay to file?", "unanswerable", a=none,
             b={**none, "model": "model-two"}, answer="Not covered by the held RBI pages.",
             citations=[])
    c.provenance["prechecks"]["found"] = [
        {"doc_id": "rbi:md:100", "para_ids": ["rbi:md:100/0003"]}]
    files = Files(tmp_path, [c])
    stats, text, _ = go(files, "y")
    assert "2. A covered entity shall file its statement within fifteen days." in text
    assert "accepts it, with a remark: no fee is given" in text
    assert stats.accepted == 1 and files.kept()[0].citations == []


HARBOUR = build("rbi:md:400", "Harbour Fees Directions", [
    ("heading", None, "A. Fees"),
    ("text", "1", "1. A harbour shall charge the following fees for a night:"),
    ("text", "(1)", "(1) four rupees for a rowing boat;"),
    ("text", "(2)", "(2) nine rupees for a sailing boat;"),
    ("text", "(3)", "(3) thirty rupees for a ferry."),
    ("text", None, "Provided that a boat in distress shall pay nothing."),
    ("text", "2", "2. The fees of paragraph 1 shall not bind a fishing boat."),
    ("text", "3", "3. A harbour shall ring a bell in fog."),
], CHANGED)
ROWING = Citation("rbi:md:400", "(1) four rupees for a rowing boat;")
SAILING = Citation("rbi:md:400", "(2) nine rupees for a sailing boat;")
FEES = Snapshot(docs=[HARBOUR], edges=[])


def drawn(files: Files, *keys, **kw) -> str:
    """The review in colour, as a string: a quote is marked by the codes around it."""
    out = io.StringIO()
    R.review(files.cands, files.items, files.rejected, snapshot=files.snap, today=TODAY,
             input=Keys(*keys), clock=Clock(), **kw,
             console=Console(file=out, width=200, force_terminal=True, color_system="standard"))
    return out.getvalue()


def test_the_whole_rule_is_shown_with_its_proviso_below_the_quote(tmp_path):
    c = cand("What does a rowing boat pay for a night?", answer="Four rupees.", citations=[ROWING])
    _, text, _ = go(Files(tmp_path, [c], snap=FEES), "q")
    parts = ["1. A harbour shall charge the following fees", "(1) four rupees", "(2) nine rupees",
             "(3) thirty rupees", "Provided that a boat in distress shall pay nothing."]
    at = [text.index(p) for p in parts]
    assert at == sorted(at)
    assert "2. The fees of paragraph 1" not in text and "ring a bell" not in text  # other rules


def test_two_quotes_from_one_rule_are_marked_in_it_together(tmp_path):
    c = cand("What do a rowing boat and a sailing boat pay for a night?", "multi_hop",
             answer="Four rupees and nine rupees.", citations=[ROWING, SAILING])
    out = drawn(Files(tmp_path, [c], snap=FEES), "q")
    assert out.count("Harbour Fees Directions") == 1 and out.count("thirty rupees") == 1
    for quote in (ROWING.quote, SAILING.quote):
        assert f"\x1b[1;7m{quote}\x1b[0m" in out


def test_an_exception_that_the_question_leaves_out_is_shown_as_one(tmp_path):
    c = cand("What does a rowing boat that catches no fish pay for a night?", answer="Four rupees.",
             citations=[ROWING])
    c.provenance["beside"] = ["rbi:md:400/0007"]
    _, text, _ = go(Files(tmp_path, [c], snap=FEES), "y")
    rule, other = text.index("(1) four rupees"), text.index("2. The fees of paragraph 1 shall not bind")
    assert rule < text.index("The question is worded so that this cannot apply") < other


# ------------------------------------------------------------------ what the readers said


@pytest.mark.parametrize("b, said", [
    (verdict(model="model-two"),
     "model-one (the model that drafted it) and model-two found nothing wrong"),
    (verdict(issue="a remark", model="model-two"),
     "model-two accepts it, with a remark: a remark"),
    (verdict("partial", "yes", "half of it", "model-two"),
     "model-two doubts it: the marked text says only part of the answer: half of it"),
    (verdict("yes", "no", "it is ten", "model-two"),
     "model-two doubts it: the answer is wrong or leaves something out: it is ten"),
    (verdict("no", "no", "", "model-two"),
     ("model-two doubts it: the marked text does not say this, and the answer is wrong or leaves "
      "something out")),
    ({"model": "model-two", "error": "no answer"}, "model-two gave no verdict that can be used"),
])
def test_what_a_reader_said_is_put_in_plain_words(tmp_path, b, said):
    _, text, _ = go(Files(tmp_path, [cand("How large is the reserve?", b=b)]), "q")
    assert said in text


def test_why_a_draft_stays_as_it_is_stands_below_the_remark_it_is_about(tmp_path):
    """The owner is not left alone with a doubt that somebody has looked into."""
    a, b = (verdict(issue=f"remark {n}", model=f"model-{n}") for n in ("one", "two"))
    b["reason"] = {"why": "the row says so", "by": "model-four", "date": "2026-06-01"}
    c = cand("How large is the reserve?", a=a, b=b)
    _, text, _ = go(Files(tmp_path, [c]), "q")
    assert ("model-two accepts it, with a remark: remark two "
            "model-four, which also builds this tool, left the draft as it is: the row says so") in text
    assert text.count("left the draft as it is") == 1

    b["item"] = "of an earlier text"  # a reason for that text says nothing of this one
    _, text, _ = go(Files(tmp_path / "2", [c]), "q")
    assert "model-two read an earlier text" in text and "left the draft as it is" not in text


def test_why_a_draft_was_changed_after_drafting_is_shown_and_not_in_a_recheck(tmp_path):
    c = cand("How large is the reserve?")
    c.provenance["changes"] = [{"by": "model-one", "date": "2026-05-01", "changed": ["answer"],
                                "why": why} for why in ("it left out a proviso", "a typing error")]
    files = Files(tmp_path, [c])
    _, text, _ = go(files, "y")
    assert "Changed it left out a proviso a typing error" in text
    _, text = again(files, "q", today=date(2027, 1, 1))
    assert c.question in text and "proviso" not in text


def test_a_long_doubt_is_shown_whole(tmp_path):
    issue = " ".join(["The quote is close."] * 40)
    c = cand("How large is the reserve?", b=verdict(issue=issue, model="model-two"))
    _, text, _ = go(Files(tmp_path, [c]), "q")
    assert issue in text


def test_a_verdict_on_an_earlier_text_is_not_taken_for_one_on_this(tmp_path):
    old = cand("How large is the reserve?", b=verdict(model="model-two"))
    old.provenance["prechecks"]["model_b"]["item"] = "11111111"
    new = cand("How big is the reserve?")
    _, text, raw = go(Files(tmp_path, [old, new]), "s", "q")
    assert raw.index(new.question) < raw.index(old.question)  # what both support comes first
    assert "model-two read an earlier text of this draft" in text


# ------------------------------------------------------------------ editing


def editor(tmp_path, monkeypatch, body: str) -> None:
    """Make $EDITOR a script that runs ``body`` on the parsed item ``it``."""
    script = tmp_path / "an editor.py"
    script.write_text(f"import json, sys\np = sys.argv[-1]\nit = json.load(open(p))\n{body}\n")
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", f"'{sys.executable}' '{script}'")


SAVE = "json.dump(it, open(p, 'w'))"


def test_edit_reruns_code_check(tmp_path, monkeypatch):
    c = cand("How large a reserve must a covered entity keep?")
    files = Files(tmp_path, [c])
    editor(tmp_path, monkeypatch,
           f"it['citations'][0]['quote'] = 'words that are not on the page'; {SAVE}")
    stats, text, _ = go(files, "e", "y", "q")
    assert "not found" in text and "Not saved" in text
    assert files.kept() == [] and stats.edited == 1 and stats.refused == 1


def test_an_edit_is_saved_and_keeps_its_place(tmp_path, monkeypatch):
    c = cand("How big is it?")
    files = Files(tmp_path, [c, cand("Another question?")])
    better = "How large a reserve must a covered entity keep?"
    editor(tmp_path, monkeypatch, f"it['question'] = {better!r}; it['answer'] = 'Nine.'; {SAVE}")
    seen = []
    go(files, Keys("e", "y", "q", at_prompt=lambda n: seen.append(
        read_candidates(files.cands)[0].question)))
    assert seen[1] == better  # the edit is on disk before the next key
    (it,) = files.kept()
    assert (it.question, it.answer, it.id) == (better, "Nine.", make_id(better))
    assert it.provenance["cand_id"] == c.cand_id and it.provenance["edited"] is True
    assert validate([it], SNAP, GRAPH) == []
    stats, text, _ = go(files, "q")
    assert better not in asked(text) and stats.shown == 1  # answered: not asked again under its new id


def test_an_edit_into_a_question_already_held_is_refused(tmp_path, monkeypatch):
    (old,) = held("single_fact", 1)
    files = Files(tmp_path, [cand("How big is it?")], items=[old])
    editor(tmp_path, monkeypatch, f"it['question'] = {old.question!r}; {SAVE}")
    stats, text, _ = go(files, "e", "y", "q")
    assert "already in the gold set" in text and len(files.kept()) == 1 and stats.refused == 1


@pytest.mark.parametrize("body, words", [
    ("open(p, 'w').write('{not json')", "could not be read"),
    (f"it['as_of'] = 'soon'; {SAVE}", "as_of"),
    (f"del it['entity']; {SAVE}", "entity is missing"),
    (f"it['anwser'] = 'Ten.'; {SAVE}", "anwser is not one of the fields"),
    ("pass", "no change"),
    ("sys.exit(3)", "editor"),
])
def test_an_edit_that_cannot_be_used_changes_nothing(tmp_path, monkeypatch, body, words):
    c = cand("How large a reserve must a covered entity keep?")
    files = Files(tmp_path, [c])
    before = files.cands.read_bytes()
    editor(tmp_path, monkeypatch, body)
    stats, text, _ = go(files, "e", "q")
    assert words in text.lower() and files.cands.read_bytes() == before and stats.edited == 0


# ------------------------------------------------------------------ recheck


def checked(i: int, on: date, **prov) -> GoldItem:
    c = cand(f"Checked question {i} on the reserve?")
    return GoldItem(id=c.id, question=c.question, type="single_fact", as_of=TODAY, entity="nbfc",
                    answer="Nine units.", citations=[RESERVE],
                    provenance={**c.provenance, "checker": "owner", "checked_on": on.isoformat(),
                                "minutes": 7.77, **prov})


def again(files: Files, *keys, **kw):
    out = io.StringIO()
    keys = keys[0] if keys and isinstance(keys[0], Keys) else Keys(*keys)
    stats = R.recheck(files.items, snapshot=files.snap, input=keys,
                      console=Console(file=out, width=100), **{"today": TODAY, **kw})
    return stats, " ".join(out.getvalue().split())


def test_recheck_is_blind_and_sampled(tmp_path):
    aged = [checked(i, TODAY - timedelta(days=7 + i)) for i in range(20)]
    fresh = [checked(100 + i, TODAY - timedelta(days=6)) for i in range(5)]
    files = Files(tmp_path, [], items=[*fresh, *aged])
    stats, text = again(files, "y", "n", "y", "y", "y", "y")
    done = [i for i in files.kept() if i.provenance["recheck"]]
    assert stats.shown == len(done) == 4  # 20% of the 20 that are old enough
    assert {i.id for i in done} <= {i.id for i in aged}
    assert sorted(i.provenance["recheck"]["agrees"] for i in done) == [False, True, True, True]
    assert all(i.provenance["recheck"]["checked_on"] == "2026-06-01" for i in done)
    for hidden in ("7.77", "model-one", "model-two", "drafted", " dev", "accepted"):
        assert hidden not in text, hidden
    wrong = validate(files.kept(), SNAP, GRAPH)  # nothing but that there are too many of them
    assert [e for e in wrong if "over the quota" not in e] == []
    # the same seed draws the same items, another seed others
    twin = Files(tmp_path / "b", [], items=[*fresh, *aged])
    again(twin, *"yyyy")
    assert {i.id for i in twin.kept() if i.provenance["recheck"]} == {i.id for i in done}
    other = Files(tmp_path / "c", [], items=[*fresh, *aged])
    again(other, *"yyyy", seed=1)
    assert {i.id for i in other.kept() if i.provenance["recheck"]} != {i.id for i in done}


def test_recheck_saves_each_answer_and_finishes_the_same_sample(tmp_path):
    items = [checked(i, TODAY - timedelta(days=30)) for i in range(15)]
    files = Files(tmp_path, [], items=items)

    def done():
        return [i.id for i in files.kept() if i.provenance["recheck"]]

    seen = []
    again(files, Keys("y", "q", at_prompt=lambda n: seen.append(len(done()))))
    assert seen == [0, 1]
    first = done()
    stats, _ = again(files, "y", "y", "y")
    assert stats.shown == 2 and done() and set(first) < set(done()) and len(done()) == 3
    stats, text = again(files, "y")
    assert stats.shown == 0 and "Nothing to recheck" in text
    assert [i.id for i in files.kept()] == [i.id for i in items]  # order and content are kept


def test_recheck_says_when_the_items_are_too_new(tmp_path):
    files = Files(tmp_path, [], items=[checked(1, TODAY - timedelta(days=2))])
    stats, text = again(files, "y")
    assert stats.shown == 0 and "Nothing to recheck" in text


# ------------------------------------------------------------------ other hands on the same files


def when(n: int, act):
    """An ``at_prompt`` that runs ``act`` as the ``n``-th question is asked."""
    return lambda k: act() if k == n else None


def put(path: Path, *records) -> None:
    """Add records to a file as another program would, in the middle of a session."""
    with path.open("a", encoding="utf-8") as f:
        f.writelines(json.dumps(r.to_dict() if hasattr(r, "to_dict") else r) + "\n"
                     for r in records)


def rejection(c: Candidate) -> dict:
    return {**c.to_dict(), "reason": "wrong", "minutes": 1.0, "rejected_on": "2026-05-01"}


def test_a_skip_keeps_what_was_added_meanwhile(tmp_path):
    a, b, late = (cand(f"Question {i} on the reserve?") for i in range(3))
    files = Files(tmp_path, [a, b])
    go(files, Keys("s", "q", at_prompt=when(1, lambda: put(files.cands, late))))
    assert [c.question for c in read_candidates(files.cands)] == [
        b.question, late.question, a.question]


def test_a_skip_leaves_a_new_set_of_drafts_alone(tmp_path):
    fresh = [cand(f"A newer question {i}?") for i in range(3)]
    files = Files(tmp_path, [cand("Question one on the reserve?")])
    go(files, Keys("s", "q", at_prompt=when(1, lambda: write_candidates(fresh, files.cands))))
    assert read_candidates(files.cands) == fresh


def test_a_skip_does_not_bring_back_the_old_text_of_another_draft(tmp_path):
    a, b = cand("Question one on the reserve?"), cand("Question two on the reserve?")
    files = Files(tmp_path, [a, b])
    mended = dataclasses.replace(b, answer="Nine units, as mended elsewhere.")
    go(files, Keys("s", "q", at_prompt=when(1, lambda: write_candidates([a, mended], files.cands))))
    skipped = dataclasses.replace(a, provenance={**a.provenance, "skipped": True})
    assert read_candidates(files.cands) == [mended, skipped]


def test_an_edit_changes_its_own_draft_and_nothing_else(tmp_path, monkeypatch):
    a, late = cand("How big is it?"), cand("A question drafted later?")
    files = Files(tmp_path, [a])
    editor(tmp_path, monkeypatch, f"it['question'] = 'How large is the reserve?'; {SAVE}")

    def meanwhile():
        code = {"ok": True, "reasons": ["meanwhile"]}
        checked = {**a.provenance, "prechecks": {**a.provenance["prechecks"], "code": code}}
        write_candidates([dataclasses.replace(a, provenance=checked), late], files.cands)

    go(files, Keys("e", "q", at_prompt=when(1, meanwhile)))
    mine, other = read_candidates(files.cands)
    assert other == late and mine.question == "How large is the reserve?"
    assert mine.provenance["edited"] is True
    assert mine.provenance["prechecks"]["code"]["reasons"] == ["meanwhile"]


def test_a_recheck_keeps_an_item_accepted_meanwhile(tmp_path):
    items = [checked(i, TODAY - timedelta(days=30)) for i in range(5)]
    files = Files(tmp_path, [], items=items)
    late = checked(99, TODAY)
    again(files, Keys("y", at_prompt=when(1, lambda: put(files.items, late))))
    assert [i.id for i in files.kept()] == [*(i.id for i in items), late.id]
    assert sum(bool(i.provenance["recheck"]) for i in files.kept()) == 1


def test_a_recheck_of_an_item_that_is_gone_brings_nothing_back(tmp_path):
    files = Files(tmp_path, [], items=[checked(1, TODAY - timedelta(days=30))])
    stats, text = again(files, Keys("y", at_prompt=when(1, lambda: files.items.write_text(""))))
    assert files.kept() == [] and stats.agree == 0 and "no longer" in text


def test_a_question_answered_elsewhere_is_not_answered_twice(tmp_path):
    c = cand("How large is the reserve?")
    files = Files(tmp_path, [c])
    stats, text, _ = go(files, Keys("y", "q", at_prompt=when(
        1, lambda: put(files.rejected, rejection(c)))))
    assert files.kept() == [] and stats.accepted == 0 and "already rejected" in text

    files = Files(tmp_path / "b", [c])
    stats, text, _ = go(files, Keys("n", "1", "q", at_prompt=when(
        2, lambda: put(files.items, *held("single_fact", 1, question=c.question)))))
    assert files.refused() == [] and stats.rejected == 0 and "already in the gold set" in text


def test_the_quota_is_counted_on_the_disk(tmp_path):
    files = Files(tmp_path, [cand("Is it still five units?", "trap")],
                  items=held("trap", QUOTAS["trap"] - 1))
    extra = cand("One trap more than was seen?", "trap")
    stats, text, _ = go(files, Keys("y", "q", at_prompt=when(1, lambda: put(
        files.items, *held("trap", 1, question=extra.question)))))
    assert len(files.kept()) == QUOTAS["trap"] and stats.accepted == 0
    assert f"{QUOTAS['trap']} of {QUOTAS['trap']} trap" in text


def test_an_edit_into_a_full_type_is_not_accepted(tmp_path, monkeypatch):
    c = cand("Is it still five units?", trap_source=None)
    files = Files(tmp_path, [c], items=held("trap", QUOTAS["trap"]))
    trap = {"doc_id": OLD_RESERVE.doc_id, "quote": OLD_RESERVE.quote}
    editor(tmp_path, monkeypatch, f"it['type'] = 'trap'; it['trap_source'] = {trap!r}; {SAVE}")
    stats, text, _ = go(files, "e", "y", "q")
    assert stats.edited == 1 and stats.accepted == 0
    assert f"{QUOTAS['trap']} of {QUOTAS['trap']} trap" in text
    assert len(files.kept()) == QUOTAS["trap"]


def test_one_session_at_a_time(tmp_path):
    from inforce.cli import app
    from inforce.eval.files import Busy, session

    files = Files(tmp_path, [cand("How large is the reserve?")],
                  items=[checked(1, TODAY - timedelta(days=30))])
    with session(files.items, "gold review"):
        for start in (go, again, lambda f, _: reopen(f, files.kept()[0].id, "y")):
            with pytest.raises(Busy, match="gold review"):
                start(files, "y")
        res = CliRunner().invoke(app, ["gold", "add", "--candidates", str(files.cands),
                                       "--accepted", str(files.items)], input="A question?\n")
        assert res.exit_code == 1 and "gold review" in res.output
    assert len(files.kept()) == 1 and len(read_candidates(files.cands)) == 1
    stats, _, _ = go(files, "y")
    assert stats.accepted == 1


def test_a_session_keeps_the_others_out_while_it_is_open(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    seen = []

    def second():
        try:
            go(files, "y")
        except RuntimeError as exc:
            seen.append(str(exc))

    go(files, Keys("q", at_prompt=when(1, second)))
    assert len(seen) == 1 and "gold review" in seen[0]


# ------------------------------------------------------------------ taking back an earlier answer


def reopen(files: Files, ref: str, *keys):
    out = io.StringIO()
    done = R.reopen(ref, files.cands, files.items, files.rejected, input=Keys(*keys),
                    today=TODAY, console=Console(file=out, width=100))
    return done, " ".join(out.getvalue().split())


def test_the_id_is_shown_with_every_answer_that_is_saved(tmp_path):
    cands = [cand(f"Question {i} on the reserve?") for i in range(3)]
    files = Files(tmp_path, cands)
    _, text, _ = go(files, "y", "n", "1", "s")
    assert f"Saved: accepted, {cands[0].id}" in text
    assert f"Saved: rejected as unclear, {cands[1].id}" in text
    # on the very next screen, which is the second question's
    saved = text.index(f"Saved: accepted, {cands[0].id}")
    assert text.index(cands[1].question) < saved < text.index(cands[2].question)


def answers(files: Files, *args: str):
    return CliRunner().invoke(app, ["gold", "answers", "--accepted", str(files.items), "--rejected",
                                    str(files.rejected), *args])


def test_the_end_screen_and_a_command_list_every_answer_with_its_id(tmp_path):
    a, b, c, d, e = (cand(f"Question {i} on the reserve?") for i in range(5))
    files = Files(tmp_path, [a, b, c, d, e])
    go(files, "y", "n", "1", "q")
    _, text, _ = go(files, "y", "n", "2", "q")
    listed = (f"Accepted, 2: {a.id} {a.question} {c.id} {c.question} "
              f"Turned down, 2: {b.id} {b.question} (unclear) {d.id} {d.question} (wrong)")
    end = text[text.rindex(e.question) :]
    assert listed in end and end.index(listed) < end.index("This time: 1 accepted, 1 rejected")
    res = answers(files)
    assert res.exit_code == 0 and listed == " ".join(res.output.split())
    assert f"  {a.id}  {a.question}" in res.output.splitlines()
    for ref in re.findall(r"g-\w+", res.output):  # each is what ``gold reopen`` takes
        assert reopen(files, ref, "y")[0]
    assert "no question has an answer yet" in answers(files).output
    _, text, _ = go(files, "q")
    assert "Accepted, " not in text and "Turned down, " not in text


def test_the_list_of_answers_shows_every_word_and_obeys_no_character(tmp_path):
    long = "What is the limit, " + "and what else is there to know, " * 12 + "in the end?"
    odd = "How big\x1b[2J is the reserve?"
    files = Files(tmp_path, [cand(long), cand(odd)])
    _, _, raw = go(files, "y", "n", "1")
    for out in (raw[raw.rindex("Accepted, 1:") :], answers(files).output):
        assert long in " ".join(out.split()) and "\\x1b[2J" in out and "\x1b" not in out
        # what does not fit in the line goes on below the question, not below the ID
        assert re.search(r"\n {16}\S", out)


def test_the_list_of_answers_needs_the_two_files_whole(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    files.rejected.write_text('{"id": \n')
    res = answers(files)
    assert res.exit_code == 1 and "rejected.jsonl" in res.output


@pytest.mark.parametrize("keys", [("y",), ("n", "2")])
def test_an_answer_can_be_reopened_in_a_later_session(tmp_path, keys):
    cands = [cand(f"Question {i} on the reserve?") for i in range(3)]
    files = Files(tmp_path, cands)
    go(files, *keys, "q")
    _, text, _ = go(files, "u", "q")
    assert "Nothing to undo in this session" in text and "gold reopen" in text

    done, text = reopen(files, cands[0].id, "n")  # it asks before it takes anything back
    assert not done and len(files.kept()) + len(files.refused()) == 1
    assert cands[0].question in text

    done, text = reopen(files, cands[0].id, "y")
    assert done and files.kept() == [] and files.refused() == []
    _, _, raw = go(files, "q")
    assert cands[0].question in raw  # and it is the first to be asked
    stats, _, _ = go(files, "y", "q")
    assert stats.accepted == 1 and files.kept()[0].id == cands[0].id
    assert validate(files.kept(), SNAP, GRAPH) == []


def test_reopening_puts_back_a_draft_that_is_no_longer_held(tmp_path):
    c = cand("How large is the reserve?")
    files = Files(tmp_path, [c])
    go(files, "y")
    write_candidates([], files.cands)
    assert reopen(files, c.id, "y")[0]
    (back,) = read_candidates(files.cands)
    assert (back.cand_id, back.question, back.answer) == (c.cand_id, c.question, c.answer)
    assert back.citations == c.citations and "checker" not in back.provenance


def test_reopening_takes_back_a_recheck_before_the_acceptance(tmp_path):
    files = Files(tmp_path, [], items=[checked(1, TODAY - timedelta(days=30))])
    again(files, "n")
    (it,) = files.kept()
    done, text = reopen(files, it.id, "y")
    assert done and "recheck" in text and files.kept()[0].provenance["recheck"] is None
    stats, _ = again(files, "y")
    assert stats.agree == 1


def test_the_answer_taken_back_last_is_asked_first(tmp_path):
    split = cand("The models disagree here?", b=verdict("partial", "yes", "half of it"))
    good = cand("Do both models agree here?")
    files = Files(tmp_path, [split, good])
    go(files, "y", "y")
    reopen(files, good.id, "y")
    assert "first question of the next" in reopen(files, split.id, "y")[1]
    _, _, raw = go(files, "q")
    assert split.question in raw


def test_a_reopened_draft_that_is_skipped_comes_last_next_time(tmp_path):
    files = Files(tmp_path, [cand(f"Question {i}?") for i in range(3)])
    go(files, "y", "q")
    reopen(files, files.kept()[0].id, "y")
    go(files, "s", "q")
    assert [c.question for c in read_candidates(files.cands)][-1] == "Question 0?"
    _, text, _ = go(files, "q")
    assert "Question 1?" in asked(text) and "Question 0?" not in asked(text)


def test_reopening_into_a_full_type_says_that_it_is_not_asked(tmp_path):
    c, quota = cand("Is it still five units?", "trap"), QUOTAS["trap"]
    files = Files(tmp_path, [c], items=held("trap", quota - 1))
    go(files, "n", "1")
    with files.items.open("a") as f:  # and another one is accepted
        f.write(json.dumps(held("trap", 1, "Is it five units or nine?")[0].to_dict()) + "\n")
    done, text = reopen(files, c.id, "y")
    assert done and files.refused() == []
    assert f"the set has {quota} of {quota} trap questions" in text and "is not asked" in text
    assert "first question of the next" not in text
    stats, _, _ = go(files, "y")
    assert (stats.shown, stats.full) == (0, 1)
    done, text = reopen(files, files.kept()[0].id, "y")  # an accepted one makes room for itself
    assert "first question of the next" in text


@pytest.mark.parametrize("keys", [("y",), ("n", "2")])
def test_a_reopening_killed_between_its_two_files_loses_nothing(tmp_path, keys):
    c = cand("How large is the reserve?")
    files = Files(tmp_path, [cand("How big is the reserve?"), c])
    go(files, "s", *keys, "q")
    answer = files.kept(), files.refused()
    killed = ("import os, signal, inforce.eval.review as R; real = R.update\n"
              "def once(*a): real(*a); os.kill(os.getpid(), signal.SIGKILL)\n"
              "R.update = once\n")
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(ROOT)
        os.execv(sys.executable, [sys.executable, "-c", killed + command(files, "reopen", c.id)])
    wait_for(fd, "no > ")
    time.sleep(1.3)
    os.write(fd, b"y")
    drain(fd)
    _, status = os.waitpid(pid, 0)
    assert os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL
    # the draft is back and its answer still stands, so nothing is lost and nothing asked twice
    assert (files.kept(), files.refused()) == answer
    assert read_candidates(files.cands)[0].provenance["reopened"]
    _, text, _ = go(files, "q")
    assert c.question not in asked(text)
    assert reopen(files, c.id, "y")[0] and (files.kept(), files.refused()) == ([], [])
    assert sorted(x.cand_id for x in read_candidates(files.cands)) == sorted(
        x.cand_id for x in (c, cand("How big is the reserve?")))


def test_an_unknown_id_is_an_error(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    with pytest.raises(LookupError, match="g-0000000000"):
        reopen(files, "g-0000000000", "y")


def test_a_recheck_answer_can_be_taken_back(tmp_path):
    items = [checked(i, TODAY - timedelta(days=30)) for i in range(10)]
    files = Files(tmp_path, [], items=items)
    stats, text = again(files, "n", "u", "y", "y")
    done = [i for i in files.kept() if i.provenance["recheck"]]
    assert (stats.shown, stats.agree, stats.disagree) == (2, 2, 0)
    assert [i.provenance["recheck"]["agrees"] for i in done] == [True, True]
    assert done[0].id in text and "Taken back" in text


def test_a_recheck_answer_taken_back_is_off_the_disk_at_once(tmp_path):
    aged = [checked(i, TODAY - timedelta(days=30)) for i in range(20)]
    files = Files(tmp_path, [], items=aged)
    before = files.kept()
    again(files, "n", "u", "q")  # quit without another answer
    assert files.kept() == before


def test_the_last_recheck_answer_can_be_taken_back(tmp_path):
    files = Files(tmp_path, [], items=[checked(1, TODAY - timedelta(days=30))])
    stats, _ = again(files, "n", "u", "y")
    assert (stats.shown, stats.agree, stats.disagree) == (1, 1, 0)
    stats, text = again(Files(tmp_path / "b", [], items=[checked(1, TODAY - timedelta(days=30))]),
                        "u", "q")
    assert "Nothing to undo" in text and stats.quit


# ------------------------------------------------------------------ what a text can do to a screen


HOSTILE = "\x1b[2J\x1b[8m\x1b]0;title\x07\x1b]8;;http://example.org\x07\x9b2J\u202egnp\u200b\u2028x\ty\x00"


def leaks(text: str) -> set[str]:
    """The characters in ``text`` that a terminal obeys and does not draw."""
    return {c for c in text if c != "\n" and unicodedata.category(c) in {
        "Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}}


def test_control_characters_are_shown_and_not_obeyed(tmp_path):
    bad = verdict("yes" + HOSTILE, "yes" + HOSTILE, "an issue" + HOSTILE, "model" + HOSTILE)
    c = cand("How large?" + HOSTILE, answer="Nine." + HOSTILE, a=bad, b=bad)
    files = Files(tmp_path, [c])
    _, text, raw = go(files, "y", "q")
    assert leaks(raw) == set()
    whole = "".join(text.split())  # a long word is folded at the edge of the screen
    for shown in ("\\x1b[2J", "\\x1b[8m", "\\x07", "\\x9b", "\\u202e", "\\u200b", "\\u2028", "\\x00"):
        assert shown in whole, shown
    # in a field that is wrong because of it, and in the reason that says so
    odd = cand("How large?", type="riddle" + HOSTILE, entity="nbfc" + HOSTILE,
               citations=[Citation("rbi:md:100" + HOSTILE, "nine" + HOSTILE)])
    _, text, raw = go(Files(tmp_path / "b", [odd]), "y", "q", show_failed=True)
    assert leaks(raw) == set() and "Not saved" in text


def test_control_characters_in_a_rule_are_shown_too(tmp_path):
    odd = HOSTILE.replace("\u2028", "")  # which a snapshot file cannot hold
    doc = build("rbi:md:300", "A title" + odd, [
        ("text", "1", "1. The lead-in" + odd + " is as follows:"),
        ("text", "(1)", "(1) The limit is \x1b[8mseven units, and a covered entity shall keep it."),
        ("table_row", None, "Class" + odd + " | Rate"), ("table_row", None, "One | 4" + odd),
    ], CHANGED)
    doc.refs[0] += odd
    doc.paragraphs[1] = dataclasses.replace(doc.paragraphs[1], chapter="Chapter" + odd)
    snap = Snapshot(docs=[doc], edges=[])
    c = cand("What is the limit?", citations=[Citation("rbi:md:300", "seven units"),
                                              Citation("rbi:md:300", "One | 4")])
    files = Files(tmp_path, [c])
    write_snapshot(snap, files.snap)
    write_graph(snap, files.snap)
    _, text, raw = go(files, "q")
    assert leaks(raw) == set() and "\\x1b[8mseven units" in text


def test_control_characters_in_an_id_are_shown_when_it_is_confirmed(tmp_path):
    files = Files(tmp_path, [cand(f"Question {i}?", id=f"g-{i}{HOSTILE}") for i in range(2)])
    _, text, raw = go(files, "n", "1", "u", "q", show_failed=True)
    assert "Saved: rejected as unclear, g-0\\x1b[2J" in text and leaks(raw) == set()


def test_an_accepted_text_with_an_odd_line_break_can_be_read_again(tmp_path):
    c = cand("How large\u2028is the reserve?", answer="Nine\x85units.")
    files = Files(tmp_path, [c, cand("How big is the reserve?")])
    go(files, "y", "q")
    stats, _, _ = go(files, "y", "q")
    assert stats.accepted == 1 and files.kept()[0].answer == "Nine\x85units."


# ------------------------------------------------------------------ text that does not fit


LONG = ("1. Subject to the exception at the end, " + "an unrelated remark follows. " * 60
        + "The limit is seven units exactly. " + "Another remark closes. " * 60
        + "This does not apply to a new entity.")


def long_files(tmp_path, **over) -> Files:
    doc = build("rbi:md:300", "Long Directions", [("text", "1", LONG)], CHANGED)
    c = cand("What is the limit?", citations=[
        Citation("rbi:md:300", "The limit is seven units exactly.")], **over)
    old = GoldItem(**{**{k: getattr(c, k) for k in (
        "id", "question", "type", "as_of", "entity", "answer", "citations")},
        "provenance": {**c.provenance, "checker": "owner", "checked_on": "2026-01-01",
                       "minutes": 1.0}})
    return Files(tmp_path, [c], items=[old] if over else [], snap=Snapshot(docs=[doc], edges=[]))


class Window(Console):
    """A terminal of a fixed size whose screens are kept: what was drawn since it was cleared. The
    first is the page before the questions."""

    def __init__(self, width: int = 80, height: int = 24):
        super().__init__(file=io.StringIO(), width=width, height=height, force_terminal=True,
                         color_system=None, highlight=False)

    def screens(self) -> list[list[str]]:
        return [x.split("\n") for x in self.file.getvalue().split("\x1b[2J\x1b[H")[1:]]


def pages(files: Files, *keys, start=None, **size) -> tuple[list[list[str]], Keys]:
    window, asked = Window(**size), Keys(*keys)
    start = start or (lambda f, k, w: R.review(f.cands, f.items, f.rejected, snapshot=f.snap,
                                               today=TODAY, input=k, console=w, clock=Clock()))
    start(files, asked, window)
    return window.screens()[1:], asked


def test_no_text_is_cut_whatever_its_length(tmp_path):
    _, text, _ = go(long_files(tmp_path), "q")
    assert " ".join(LONG.split()) in text
    screens, _ = pages(long_files(tmp_path / "b"), *[" "] * 20, "q")
    shown = " ".join(" ".join(line for s in screens for line in s[:-1]).split())
    for part in ("1. Subject to the exception at the end,", "The limit is seven units exactly.",
                 "This does not apply to a new entity."):
        assert part in shown


def test_what_does_not_fit_goes_on_the_next_page_under_the_question(tmp_path):
    files = long_files(tmp_path)
    screens, _ = pages(files, *[" "] * 20, "q")
    n = int(re.search(r"page 1 of (\d+)", "\n".join(screens[0]))[1])
    assert n > 3 and len({tuple(s) for s in screens[:n]}) == n
    for k, s in enumerate(screens[:n], 1):
        assert len(s) <= 24  # with the line that the keys are read on
        text = "\n".join(s)
        assert "What is the limit?" in text and "Nine units of capital." in text
        assert f"page {k} of {n}" in text
    # and back again
    screens, _ = pages(files, " ", "b", " ", "q")
    assert screens[2][:20] == screens[0][:20] != screens[1][:20] == screens[3][:20]


@pytest.mark.parametrize("width", [80, 120])
def test_the_id_stands_after_the_type_on_every_page_and_in_the_note_of_a_skip(tmp_path, width):
    files = long_files(tmp_path)
    ident = read_candidates(files.cands)[0].id
    screens, _ = pages(files, " ", " ", " ", "s", width=width)
    for s in screens[:4]:
        assert f"single fact · {ident}" in " ".join("\n".join(s).split())
    _, text, _ = go(files, "s", "q")
    assert f"Skipped: {ident} comes last next time." in text


def test_a_short_text_is_not_split_between_two_pages(tmp_path):
    c = cand("How large is the reserve?")
    why = "the answer left out a proviso that stands two paragraphs further down in the same rule"
    c.provenance["changes"] = [{"why": why}]
    for height in range(12, 20):  # wherever the page ends
        screens, _ = pages(Files(tmp_path / str(height), [c]), *[" "] * 5, "q", height=height)
        assert len(screens) > 1
        assert any(why in " ".join("\n".join(s).split()) for s in screens), height


def test_the_line_with_the_page_says_where_the_marked_text_is(tmp_path):
    screens, _ = pages(long_files(tmp_path), " ", "q")
    for s in screens[:2]:
        assert re.search(r"page \d of 4 · marked text on page 2 · space", "\n".join(s))
    doc = build("rbi:md:300", "Long Directions", [("text", "1", LONG)], CHANGED)
    c = cand("What is the limit?", "multi_hop", citations=[
        Citation("rbi:md:300", LONG[:43]), Citation("rbi:md:300", LONG[-36:])])
    screens, _ = pages(Files(tmp_path / "b", [c], snap=Snapshot(docs=[doc], edges=[])), "q")
    assert "marked text on pages 1, 4 ·" in "\n".join(screens[0])


def page(screen: list[str]) -> tuple[int, int]:
    """Which page a screen shows, and of how many."""
    n, of = re.search(r"page (\d+) of (\d+)", "\n".join(screen)).groups()
    return int(n), int(of)


def test_yes_never_turns_a_page(tmp_path):
    files = long_files(tmp_path)
    screens, asked = pages(files, "y", "y", " ", "y", " ", "b", "y", " ", " ", "b", "q")
    assert [page(s) for s in screens] == [(n, 4) for n in (1, 1, 1, 2, 2, 3, 2, 2, 3, 4, 3)]
    said = {n: re.findall("Not saved: .*", "\n".join(s)) for n, s in enumerate(screens)}
    assert {n: x for n, x in said.items() if x} == {
        1: ["Not saved: 3 more pages to read first. The space key shows the next one."],
        2: ["Not saved: 3 more pages to read first. The space key shows the next one."],
        4: ["Not saved: 2 more pages to read first. The space key shows the next one."],
        7: ["Not saved: 1 more page to read first. The space key shows the next one."]}
    assert files.kept() == []
    for n, prompt in enumerate(asked.prompts):  # and it is offered only once it counts
        assert ("y accept" in prompt) == (n > 8) != ("space next page" in prompt)
        assert "n reject" in prompt


@pytest.mark.parametrize("width", [50, 60, 73, 80])
def test_yes_turns_no_page_in_any_window(tmp_path, width):
    doc = build("rbi:md:300", "Long Directions", [("text", "1", LONG)], CHANGED)
    limit = Citation("rbi:md:300", "The limit is seven units exactly.")
    for height in range(14, 26):  # the note above the keys can take two lines
        files = Files(tmp_path / str(height), [
            cand("How large is the reserve?"), cand("What is the limit?", citations=[limit])],
            snap=Snapshot(docs=[NEW, doc], edges=[]))
        screens, _ = pages(files, "s", " ", "y", "y", "q", width=width, height=height)
        assert "What is the limit?" in screens[2][1]
        assert len({page(s) for s in screens[2:]}) == 1 and page(screens[2])[0] == 2, height


def test_yes_counts_once_every_page_was_shown(tmp_path):
    files = long_files(tmp_path)
    pages(files, " ", " ", "y", "q")
    assert files.kept() == []
    pages(files, " ", " ", " ", "b", "y")  # from any page then
    assert len(files.kept()) == 1


def test_after_an_edit_every_page_has_to_be_seen_again(tmp_path, monkeypatch):
    files = long_files(tmp_path)
    other = "This does not apply to a new entity."
    editor(tmp_path, monkeypatch, f"it['citations'][0]['quote'] = {other!r}; {SAVE}")
    screens, asked = pages(files, " ", " ", " ", "e", "y", "q")
    before, after = ("\n".join(screens[n]) for n in (3, 4))
    assert "page 4 of 4 · marked text on page 2" in before and "y accept" in asked.prompts[3]
    assert "page 1 of 4 · marked text on page 4" in after and "y accept" not in asked.prompts[4]
    assert files.kept() == []
    editor(tmp_path, monkeypatch, "")  # nothing is changed, so what was seen was seen
    screens, asked = pages(files, " ", " ", " ", "e", "q")
    assert "page 4 of 4" in "\n".join(screens[4]) and "y accept" in asked.prompts[4]


def test_an_edit_of_the_answer_alone_has_every_page_read_again(tmp_path, monkeypatch):
    """The quotes and their marks stay where they were, so the pages look much as before."""
    files = long_files(tmp_path)
    editor(tmp_path, monkeypatch, f"it['answer'] = 'Seven units of capital.'; {SAVE}")
    screens, asked = pages(files, " ", " ", " ", "e", "y", "q")
    assert "y accept" in asked.prompts[3] and "y accept" not in asked.prompts[4]
    assert page(screens[4]) == (1, 4) and files.kept() == []


def test_a_draft_can_be_rejected_from_its_first_page(tmp_path):
    files = long_files(tmp_path)
    pages(files, "n", "1", "q")
    assert files.refused()[0]["reason"] == "unclear"


def test_the_pages_start_again_when_the_window_changes(tmp_path):
    files, window = long_files(tmp_path), Window()

    def smaller(n):
        if n == 3:
            window.size = (60, 20)

    asked = Keys(" ", " ", *[" ", "y"] * 2, "q", at_prompt=smaller)
    R.review(files.cands, files.items, files.rejected, snapshot=files.snap, today=TODAY,
             input=asked, console=window, clock=Clock())
    screens = window.screens()[1:]
    assert (page(screens[2]), page(screens[3])[0]) == ((3, 4), 1)
    assert files.kept() == [] and "Not saved: " in "\n".join(screens[-1])


def test_a_recheck_has_pages_too(tmp_path):
    files = long_files(tmp_path, answer="Seven.")

    def start(f, keys, window):
        R.recheck(f.items, snapshot=f.snap, today=TODAY, input=keys, console=window)

    screens, asked = pages(files, "y", " ", "y", "q", start=start)
    assert [page(s)[0] for s in screens] == [1, 1, 2, 2] and "y yes" not in asked.prompts[0]
    assert files.kept()[0].provenance["recheck"] is None
    pages(files, *[" "] * page(screens[0])[1], "y", start=start)
    assert files.kept()[0].provenance["recheck"]["agrees"] is True


def test_a_draft_that_fits_has_no_pages(tmp_path):
    screens, asked = pages(Files(tmp_path, [cand("How large is the reserve?")]), "q")
    assert "page 1" not in "\n".join(screens[0]) and "y accept" in asked.prompts[0]


# ------------------------------------------------------------------ dates and passages found


def test_the_dates_of_a_document_are_shown(tmp_path):
    doc = dataclasses.replace(NEW, version_date=date(2026, 3, 9),
                              title=NEW.title + " (Updated as on March 9, 2026)")
    files = Files(tmp_path, [cand("How large is the reserve?")])
    write_snapshot(Snapshot(docs=[doc, OLD], edges=[GONE]), files.snap)
    _, text, _ = go(files, "q")
    assert "issued 1 January 2025" in text and "updated 9 March 2026" in text


@pytest.mark.parametrize(("updated", "said"), [(date(2026, 3, 9), False), (TODAY, False),
                                               (date(2026, 6, 2), True)])
def test_a_page_updated_after_the_date_asked_about_is_said_to_be(tmp_path, updated, said):
    doc = dataclasses.replace(NEW, version_date=updated)
    files = Files(tmp_path, [cand("How large is the reserve?")])
    write_snapshot(Snapshot(docs=[doc, OLD], edges=[GONE]), files.snap)
    _, text, _ = go(files, "q")
    assert ("The page was updated after the date asked about, and is shown as it is now." in text) is said


def unanswerable(found) -> Candidate:
    none = {"model": "model-one", "same_as_generator": True, "answerable_from_these": "no"}
    c = cand("What fee does a covered entity pay to file?", "unanswerable", a=none,
             b={**none, "model": "model-two"}, answer="Not covered by the held RBI pages.",
             citations=[])
    if found is not None:
        c.provenance["prechecks"]["found"] = found
    return c


@pytest.mark.parametrize("found", [None, [], [{"doc_id": "rbi:md:999", "para_ids": ["x"]}],
                                   [{"doc_id": "rbi:md:100", "para_ids": ["rbi:md:100/0999"]}]])
def test_an_unanswerable_draft_needs_a_passage_to_judge_it_by(tmp_path, found):
    files = Files(tmp_path, [unanswerable(found)])
    stats, _, _ = go(files, "y")
    assert stats.shown == 0 and stats.hidden + stats.waiting == 1
    stats, text, _ = go(files, "y", "q", show_failed=True)
    assert files.kept() == [] and stats.refused == 1 and "gold precheck" in text


def test_the_passages_found_are_shown_whole_and_a_missing_one_is_named(tmp_path):
    text_ = "2. " + "A long rule about the filing of statements goes on and on. " * 30 + "Its end."
    doc = build("rbi:md:300", "Long Directions", [("text", "2", text_)], CHANGED)
    snap = Snapshot(docs=[NEW, doc], edges=[])
    c = unanswerable([{"doc_id": "rbi:md:300", "para_ids": ["rbi:md:300/0001"]},
                      {"doc_id": "rbi:md:999", "para_ids": ["rbi:md:999/0001"]}])
    files = Files(tmp_path, [c])
    write_snapshot(snap, files.snap)
    write_graph(snap, files.snap)
    stats, text, _ = go(files, "y")
    assert " ".join(text_.split()) in text and "rbi:md:999 is not held" in text
    assert stats.accepted == 1


def test_every_passage_found_has_to_be_seen_before_a_yes_counts(tmp_path):
    found = [{"doc_id": "rbi:md:100", "para_ids": [f"rbi:md:100/{n:04d}"]} for n in (2, 3, 4, 6, 7)]
    files = Files(tmp_path, [unanswerable(found)])
    _, n = page(pages(files, "q", height=16)[0][0])
    screens, asked = pages(files, "y", *[" "] * (n - 1), "y", height=16)
    first, *_, last = ("\n".join(s) for s in screens[: n + 1])
    assert n > 1 and "closest first" in first and "1. Every covered entity" in first
    assert "Class two | 6" not in first and "leave this question without an answer" in last
    assert ["y accept" in p for p in asked.prompts[: n + 1]] == [False] * n + [True]
    assert len(files.kept()) == 1


@pytest.mark.parametrize("change", [
    "it['question'] = 'What penal interest does a covered entity pay?'",
    "it['as_of'] = '2025-06-01'", "it['entity'] = 'payments'"])
def test_an_edited_question_loses_the_passages_found_for_the_old_one(tmp_path, monkeypatch, change):
    found = [{"doc_id": "rbi:md:100", "para_ids": ["rbi:md:100/0003"]}]
    files = Files(tmp_path, [unanswerable(found)])
    editor(tmp_path, monkeypatch, f"{change}; {SAVE}")
    stats, text, _ = go(files, "e", "y", "q")
    assert stats.edited == 1 and stats.accepted == 0 and files.kept() == []
    (held,) = read_candidates(files.cands)
    assert "found" not in held.provenance["prechecks"] and "model_a" in held.provenance["prechecks"]
    assert "uv run inforce gold precheck --export-tasks data/cache/unread.md" in text
    assert "Nothing is lost by this: every answer and edit is saved." in text
    # and the search then runs for the new text
    again = readers.search([held], SNAP, GRAPH, find=lambda c: found)
    assert again == {held.cand_id: {"found": found}}


def test_an_edit_of_the_answer_alone_keeps_the_passages_found(tmp_path, monkeypatch):
    found = [{"doc_id": "rbi:md:100", "para_ids": ["rbi:md:100/0003"]}]
    files = Files(tmp_path, [unanswerable(found)])
    editor(tmp_path, monkeypatch, f"it['answer'] = 'The pages held do not say it.'; {SAVE}")
    go(files, "e", "q")
    (held,) = read_candidates(files.cands)
    assert held.provenance["prechecks"]["found"] == found


LONGWORD = "deed" + "abcdefghij" * 13  # longer than a line, so it is broken over two
PASSAGE = ("1. Penalties and a PENAL rate apply to Lenders who released no title-deed in time. A fee "
           "for lateness is due, as we relate below. Indeed a subtitle does not pay for a debt of "
           f"the borrower. The {LONGWORD} stays.")
MARKED = ["Penalties", "PENAL", "Lenders", "released", "title", "deed", "lateness", LONGWORD]
ASKED = "What penalty does a lender pay for the late release of a title deed?"


def found_screens(tmp_path, width: int, height: int) -> list[str]:
    """Every page of a question without an answer, as the terminal gets it."""
    doc = build("rbi:md:300", "Some Directions", [("text", "1", PASSAGE)], CHANGED)
    snap = Snapshot(docs=[NEW, doc], edges=[])
    c = unanswerable([{"doc_id": "rbi:md:300", "para_ids": ["rbi:md:300/0001"]}])
    c = dataclasses.replace(c, question=ASKED, id=make_id(ASKED))
    files = Files(tmp_path, [c], snap=snap)
    window = Console(file=io.StringIO(), width=width, height=height, force_terminal=True,
                     color_system="standard", highlight=False)
    R.review(files.cands, files.items, files.rejected, snapshot=files.snap, today=TODAY,
             input=Keys(*[" "] * 6, "q"), console=window, clock=Clock())
    each: dict[str, str] = {}  # the last page is drawn again for every space after it
    for screen in window.file.getvalue().split("\x1b[2J\x1b[H")[2:]:
        at = re.search(r"page (\d+) of", bare(screen))
        each.setdefault(at[1] if at else "1", screen)
    return list(each.values())


def bare(screen: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", screen)


@pytest.mark.parametrize(("width", "height"), [(80, 24), (120, 40)])
def test_the_words_of_the_question_are_marked_in_the_passages_found(tmp_path, monkeypatch,
                                                                    width, height):
    screens = found_screens(tmp_path / "a", width, height)
    marked = [m for s in screens for m in re.findall("\x1b\\[1;7m(.*?)\x1b\\[0m", s)]
    # the long word comes in the parts that the lines cut it into
    assert "".join(marked) == "".join(MARKED) and marked[:7] == MARKED[:7] and len(marked) > 8
    text = " ".join(bare("".join(screens)).split())
    assert ("Marked: words of the question. They only help you find the place. An answer can also "
            "stand in other words.") in text
    assert "marked text on page" not in text
    assert all(bare(s).count("\n") <= height for s in screens)
    # marking moves no line and makes no page
    monkeypatch.setattr(S, "_words_of", lambda question: None)
    plain = found_screens(tmp_path / "b", width, height)
    assert [bare(s) for s in plain] == [bare(s) for s in screens]
    assert not any("\x1b[1;7m" in s for s in plain)


def test_only_a_question_without_an_answer_has_its_words_marked(tmp_path):
    files = Files(tmp_path, [cand("How large a reserve of capital shall a covered entity keep?")])
    out = Console(file=io.StringIO(), width=100, force_terminal=True, color_system="standard",
                  highlight=False)
    R.review(files.cands, files.items, files.rejected, snapshot=files.snap, today=TODAY,
             input=Keys("q"), console=out, clock=Clock())
    said = out.file.getvalue()
    assert re.findall("\x1b\\[1;7m(.*?)\x1b\\[0m", said) == [RESERVE.quote]
    assert "Marked: words" not in said


def begin(files: Files, key: str, start=None, **size) -> tuple[list[str], R.ReviewStats, list[str]]:
    """The page before the first question, on which ``key`` is pressed."""
    window, asked = Window(**size), []

    def give(prompt: str) -> str:
        asked.append(prompt)
        return key if prompt == R.START else "q"

    start = start or (lambda f, k, w: R.review(f.cands, f.items, f.rejected, snapshot=f.snap,
                                               today=TODAY, input=k, console=w, clock=Clock()))
    stats = start(files, give, window)
    return window.screens()[0], stats, asked


def test_the_first_page_says_what_is_asked_and_how(tmp_path):
    total = sum(QUOTAS.values())
    files = Files(tmp_path, [cand(f"Question {i} on the reserve?") for i in range(3)])
    go(files, "y", "q")
    lines, stats, asked = begin(files, " ")
    text = " ".join(" ".join(lines).split())
    assert f"1 of {total} accepted, {total - 1} to go · 2 drafts left" in lines[0]
    assert "Every answer is saved at once. q stops, and the same command goes on from there." in text
    for key in ("y accept", "n reject", "e edit", "s skip", "u undo", "space next page"):
        assert f" {key}" in f" {text}", key
    assert "on the reserve?" not in text and len(lines) <= 24
    assert asked[0] == R.START and stats.shown == 1
    _, stats, asked = begin(files, "q")
    assert asked == [R.START] and stats.shown == 0 and stats.quit


def test_the_first_page_asks_for_a_larger_window_and_says_why(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    for size, small in (((80, 24), True), ((119, 40), True), ((120, 39), True), ((120, 40), False)):
        lines, _, _ = begin(files, "q", width=size[0], height=size[1])
        text = " ".join(" ".join(lines).split())
        assert (f"This window is {size[0]} by {size[1]}. Please make it at least 120 by 40" in text) \
            == ("y counts only after the last" in text) == small, size


def test_with_nothing_left_to_ask_there_is_no_first_page(tmp_path):
    files, asked = Files(tmp_path, [cand("How large is the reserve?")]), Keys()
    _, text, _ = go(files, "y", ".")
    _, text, _ = go(files, asked)
    assert asked.starts == 0 and "no draft left" in text


def test_a_recheck_has_a_first_page_too(tmp_path):
    files = Files(tmp_path, [], items=[checked(i, date(2020, 1, 1)) for i in range(10)])

    def start(f, keys, window):
        return R.recheck(f.items, snapshot=f.snap, today=TODAY, input=keys, console=window)

    lines, stats, asked = begin(files, "", start)
    text = " ".join(" ".join(lines).split())
    assert "recheck · 2 left" in lines[0] and "saved at once" in text and "120 by 40" in text
    assert "y yes" in text and "accepted" not in text and asked[0] == R.START
    lines, stats, asked = begin(files, "q", start)
    assert asked == [R.START] and stats.quit and stats.shown == 0


def test_a_save_that_fails_is_said_and_can_be_tried_again(tmp_path, monkeypatch):

    c = cand("How large is the reserve?")
    files = Files(tmp_path, [c, cand("How big is the reserve?")])
    real, tries = F._to_disk, []

    def full_once(fd):
        if stat.S_ISREG(os.fstat(fd).st_mode):
            tries.append(fd)
            if len(tries) in (1, 2, 4):
                raise OSError(errno.ENOSPC, "No space left on device")
        real(fd)

    monkeypatch.setattr(F, "_to_disk", full_once)
    # accept fails, reject fails, accept is saved, taking it back fails and then works
    stats, text, _ = go(files, "y", "n", "1", "y", "u", "u", "q")
    assert text.count("No space left on device") == 3 and "Not saved" in text
    assert files.kept() == [] and files.refused() == [] and (stats.accepted, stats.rejected) == (0, 0)
    assert not list(files.items.parent.glob("*.tmp"))


@pytest.mark.parametrize("keys, name, said", [
    (("y",), "items", "accepted"), (("n", "2"), "rejected", "rejected as wrong")])
def test_saved_is_said_only_once_the_answer_is_on_the_disk(tmp_path, monkeypatch, keys, name, said):
    c = cand("How large is the reserve?")
    files = Files(tmp_path, [c, cand("How big is the reserve?")])
    path, flushed, told = getattr(files, name), [], []

    def flush(fd):
        folder = stat.S_ISDIR(os.fstat(fd).st_mode)
        flushed.append("folder" if folder else path.with_name(path.name + ".tmp").read_text())

    class Window(io.StringIO):
        def write(self, text):
            if "Saved: " in text:
                told.append((" ".join(text.split()), path.read_text(), flushed[-2:]))
            return super().write(text)

    monkeypatch.setattr(F, "_to_disk", flush)
    R.review(files.cands, files.items, files.rejected, snapshot=files.snap, today=TODAY,
             input=Keys(*keys, "q"), console=Console(file=Window(), width=100))
    ((line, there, last),) = told
    assert f"Saved: {said}, {c.id}." in line and c.id in there
    assert last == [there, "folder"]  # the file with this answer, and then the swap


@pytest.mark.parametrize("keys, name", [
    ([("quit > ", b"y")], "kept"), ([("quit > ", b"n"), ("back > ", b"2")], "refused")])
def test_a_kill_right_after_saved_loses_nothing(tmp_path, keys, name):
    files = Files(tmp_path, [cand("How large is the reserve?"), cand("How big is the reserve?")])
    pid, fd = started(command(files, "review"))
    for prompt, key in (("start > ", b" "), *keys):
        wait_for(fd, prompt)
        time.sleep(1.3)
        os.write(fd, key)
    wait_for(fd, "Saved: ")
    os.kill(pid, signal.SIGKILL)
    drain(fd)
    os.waitpid(pid, 0)
    assert len(getattr(files, name)()) == 1


def test_ctrl_c_during_a_save_still_counts_what_was_saved(tmp_path, monkeypatch):
    files = Files(tmp_path, [cand(f"Question {i}?") for i in range(2)])

    def interrupted(path, change):
        F.update(path, change)
        raise KeyboardInterrupt

    monkeypatch.setattr(R, "update", interrupted)
    stats, text, _ = go(files, "y")
    assert stats.quit and len(files.kept()) == 1
    total = sum(QUOTAS.values())
    assert f"In all: 1 of {total} accepted, {total - 1} to go, 1 draft left." in text


def test_a_file_that_cannot_be_opened_is_named_in_one_line(tmp_path):
    from inforce.cli import app

    files = Files(tmp_path, [])
    files.cands.unlink()
    files.cands.mkdir()
    res = CliRunner().invoke(app, ["gold", "review", "--candidates", str(files.cands),
                                   "--accepted", str(files.items),
                                   "--rejected", str(files.rejected)])
    assert res.exit_code == 1 and "stopped: " in res.output and str(files.cands.name) in res.output


# ------------------------------------------------------------------ the owner's own text in an edit


def test_an_edit_that_cannot_be_started_says_why(tmp_path, monkeypatch):
    files = Files(tmp_path, [cand("How big is it?")])

    def full(self, *args, **kw):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(Path, "write_text", full)
    stats, text, _ = go(files, "e", "y")
    assert "No space left on device" in text and (stats.edited, stats.accepted) == (0, 1)


def test_an_editor_is_still_told_when_the_window_closes(tmp_path, monkeypatch):
    # the session goes on for a moment then; a program it has started must not be left behind
    files = Files(tmp_path, [cand("How large is the reserve?")])
    editor(tmp_path, monkeypatch,
           f"import signal; it['answer'] = signal.getsignal(signal.SIGHUP).name; {SAVE}")
    go(files, "e", "q")
    assert read_candidates(files.cands)[0].answer == "SIG_DFL"


def test_an_edit_that_cannot_be_read_keeps_the_owners_text(tmp_path, monkeypatch):
    files = Files(tmp_path, [cand("How big is it?")])
    broken = "open(p, 'w').write(s.replace('How big is it?', 'My own words?').replace('{', '{,', 1))"
    script = tmp_path / "an editor.py"
    script.write_text(
        "import json, sys\np = sys.argv[-1]\ns = open(p).read()\n"
        f"if 'My own words?' not in s: {broken}\n"
        "else: open(p, 'w').write(s.replace('{,', '{', 1))\n")
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", f"'{sys.executable}' '{script}'")
    stats, text, _ = go(files, "e", "q")
    assert "your text is kept" in text and stats.edited == 0
    assert read_candidates(files.cands)[0].question == "How big is it?"
    stats, _, _ = go(files, "e", "q")  # in a later session even: the same key goes on with it
    assert stats.edited == 1 and read_candidates(files.cands)[0].question == "My own words?"
    assert not list(files.cands.parent.glob("edit-*"))


def test_the_text_of_an_unfinished_edit_goes_with_the_answer(tmp_path, monkeypatch):
    c = cand("How big is it?")
    files = Files(tmp_path, [c])
    editor(tmp_path, monkeypatch, "open(p, 'w').write('{not json')")

    def edits() -> list[Path]:
        return list(files.cands.parent.glob("edit-*"))

    go(files, "e", "n", "2", "u", "q")
    (left,) = edits()  # an answer taken back at once does not cost the owner their text
    go(files, "n", "2", "q")
    assert edits() == []
    left.write_text("{not json")  # left by a session that was killed right after the answer
    go(files, "q")
    assert edits() == []
    left.write_text("{not json")
    assert reopen(files, c.id, "y")[0] and edits() == []


def test_odd_characters_are_visible_in_the_editor_and_survive_it(tmp_path, monkeypatch):
    c = cand("How large\u202e is it?")
    files = Files(tmp_path, [c])
    seen = tmp_path / "seen.txt"
    editor(tmp_path, monkeypatch,
           f"open({str(seen)!r}, 'w').write(open(p).read()); it['answer'] = 'Nine.'; {SAVE}")
    go(files, "e", "q")
    assert "\\u202e" in seen.read_text() and "\u202e" not in seen.read_text()
    assert read_candidates(files.cands)[0].question == c.question


# ------------------------------------------------------------------ a real terminal, and the CLI


PATIENCE = 20  # seconds without a key sent after which a program is stuck


BEGIN = ("start > ", 0.1, b" ")


def on_a_terminal(body: str, *steps: tuple[str, float, bytes], rows: int = 24,
                  columns: int = 80) -> str:
    """Run ``body`` in Python on a pseudo-terminal. Each step is (text, seconds, keys): once the
    text has been printed, wait that long and press the keys."""
    pid, fd = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        for name in ("COLUMNS", "LINES", "NO_COLOR"):
            os.environ.pop(name, None)
        os.environ["TERM"] = "xterm-256color"
        signal.signal(signal.SIGINT, signal.SIG_DFL)  # as in a window; a job in the background ignores Ctrl-C
        os.chdir(ROOT)
        os.execv(sys.executable, [sys.executable, "-c", body])
    out, steps, done, due, moved = b"", list(steps), 0, None, time.monotonic()
    while True:
        if steps and due is None and (at := out.find(steps[0][0].encode(), done)) >= 0:
            done, due = at + len(steps[0][0].encode()), time.monotonic() + steps[0][1]
        left = PATIENCE if due is None else max(due - time.monotonic(), 0)
        if time.monotonic() > moved + PATIENCE:
            os.kill(pid, signal.SIGKILL)
            drain(fd)
            os.waitpid(pid, 0)
            raise AssertionError(f"it waits, with {steps} still to come, at:\n"
                                 + out.decode(errors="replace")[-2500:])
        if left == 0:
            with contextlib.suppress(OSError):  # the program may have ended already
                os.write(fd, steps.pop(0)[2])
            due, moved = None, time.monotonic()
        elif select.select([fd], [], [], left)[0]:
            try:
                chunk = os.read(fd, 4096)
            except OSError:  # it has ended
                chunk = b""
            if not chunk:
                break
            out += chunk
    os.waitpid(pid, 0)
    # macOS ends some lines with two carriage returns if a program writes a whole screen at once: when the
    # terminal's buffer is full between the return and the line feed, it sends the return again
    return re.sub(r"\r+\n", "\r\n", out.decode(errors="replace"))


def wait_for(fd: int, text: str) -> None:
    out = b""
    while text.encode() not in out:
        chunk = os.read(fd, 4096)
        assert chunk, f"the program ended before it printed {text!r}: {out.decode()[-500:]}"
        out += chunk


def drain(fd: int) -> None:
    """Read the terminal until its program has ended, and close it. On macOS a program that was
    killed is not gone, and cannot be waited for, while what it wrote has not been read."""
    with contextlib.suppress(OSError):
        while os.read(fd, 4096):
            pass
    os.close(fd)


READ = "import sys, time; from inforce.eval.review import read_key; "
SAY = "print('up', flush=True); "


def test_one_key_is_enough_on_a_terminal():
    out = on_a_terminal(READ + "print('got', repr(read_key('? ')))", ("? ", 0.2, b"y"))
    assert "got 'y'" in out  # no Enter was sent


def test_keys_pressed_before_the_question_was_shown_are_dropped():
    out = on_a_terminal(READ + SAY + "time.sleep(1.5); print('got', repr(read_key('? ')))",
                        ("up", 0.0, b"yy"), ("? ", 0.5, b"n"))
    assert "got 'n'" in out


def test_a_held_key_does_not_answer_the_next_question():
    # a key held down past the first moment is still the old answer, until it is let go
    held = [("", 0.4, b"y")] * 6
    out = on_a_terminal(READ + "import inforce.eval.review as R; R.QUIET = 2.0; "
                        "print('got', repr(read_key('? ', settle=0.5)))",
                        ("? ", 0.0, b"y"), *held, ("", 4.0, b"n"))
    assert "got 'n'" in out


@pytest.mark.parametrize("sent, key", [
    (b"\x1b[B", " "), (b"\x1b[6~", " "), (b"\x1bOB", " "),  # down, page down
    (b"\x1b[A", "b"), (b"\x1b[5~", "b"),  # up, page up
    (b"\x1bOP", ""), (b"\x1b", ""), ("é".encode(), "")])
def test_an_arrow_key_turns_a_page_and_is_no_answer(sent, key):
    out = on_a_terminal(READ + "a = read_key('? '); b = read_key('! '); print('got', [a, b])",
                        ("? ", 0.2, sent), ("! ", 0.2, b"s"))
    assert f"got {[key, 's']}" in out


def test_the_terminal_is_put_back_as_it_was():
    # after a key the terminal reads whole lines and shows them again, as before
    out = on_a_terminal(READ + "read_key('? '); print('got', repr(input('line ')))",
                        ("? ", 0.2, b"y"), ("line ", 0.2, b"ab\x7fc\n"))
    assert "got 'ac'" in out  # the delete key worked, and the line came with Enter


def command(files: Files, *args: str, copies: bool = True) -> str:
    """Python that runs one of the gold commands on ``files``, as the shell would. The second copy
    goes to ``files.copies``, or without ``copies`` to where the command puts it by itself."""
    paths = {"review": ["--candidates", files.cands, "--rejected", files.rejected],
             "reopen": ["--candidates", files.cands, "--rejected", files.rejected],
             "recheck": [], "add": ["--candidates", files.cands]}[args[0]]
    argv = ["gold", *args, *map(str, paths), "--accepted", str(files.items),
            "--snapshot", str(files.snap)]
    if args[0] == "reopen":
        argv = argv[:-2]
    if args[0] != "add" and copies:
        argv += ["--copy-to", str(files.copies)]
    return f"from inforce.cli import app; app({argv!r})"


def test_a_whole_session_on_a_terminal(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?"), cand("How big is the reserve?")])
    out = on_a_terminal(
        command(files, "review"), BEGIN,
        ("quit > ", 1.3, b"y"), ("quit > ", 1.3, b"n"), ("back > ", 0.2, b"8"),
        ("one word > ", 0.2, b"boring\n"), ("finish > ", 1.3, b"."))
    assert len(files.kept()) == 1 and files.refused()[0]["reason"] == "boring"
    assert "1 accepted, 1 rejected" in out


def test_a_whole_review_in_a_window_of_80_by_24(tmp_path, monkeypatch):
    """The real command on made-up drafts of every kind, from the first start to the last draft."""
    limit = build("rbi:md:300", "Long Directions", [("text", "1", LONG)], CHANGED)
    found = [{"doc_id": "rbi:md:100", "para_ids": [f"rbi:md:100/{n:04d}"]} for n in (2, 3, 4, 6, 7)]
    files = Files(tmp_path, [
        cand("How large is the reserve?"),
        cand("What is the limit?", "in_force_temporal", answer="Seven units.", citations=[
            Citation("rbi:md:300", "The limit is seven units exactly.")]),
        cand("Must a covered entity still keep a reserve of five units, and why?", "trap"),
        cand("What do a rowing boat and a sailing boat pay for a night?", "multi_hop",
             answer="Four rupees and nine rupees.", citations=[ROWING, SAILING]),
        cand("What rate holds for class one?", "table_lookup", answer="Four.", citations=[ROW]),
        unanswerable(found),
    ], snap=Snapshot(docs=[NEW, OLD, HARBOUR, limit], edges=[GONE]))
    editor(tmp_path, monkeypatch, f"it['answer'] = 'Four per cent.'; {SAVE}")
    total, ready = sum(QUOTAS.values()), 1.3
    first = on_a_terminal(
        command(files, "review"), BEGIN,
        ("quit > ", ready, b"y"),  # the reserve
        ("quit > ", ready, b"n"), ("back > ", 0.1, b"1"),  # the trap, which is on the same rule
        ("quit > ", ready, b" "), ("quit > ", 0.1, b"\x1b[B"), ("quit > ", 0.1, b"b"),
        ("quit > ", 0.1, b"y"),  # the pages of the limit: on, on, back, and a yes that is too early
        ("quit > ", 0.1, b" "), ("quit > ", 0.1, b" "), ("quit > ", ready, b"y"),  # the limit
        ("quit > ", ready, b"s"),  # the boats
        ("quit > ", ready, b"q"))
    assert [i.answer for i in files.kept()] == ["Nine units of capital.", "Seven units."]
    assert files.refused()[0]["type"] == "trap" and files.refused()[0]["reason"] == "unclear"
    assert f"2 of {total} accepted, {total - 2} to go · 3 drafts left" in first  # the last screen
    assert "The same command goes on from here." in first

    second = on_a_terminal(
        command(files, "review"), BEGIN,
        ("quit > ", ready, b"e"), ("quit > ", ready, b"y"),  # the rate, with a better answer
        ("quit > ", ready, b" "), ("quit > ", ready, b"y"),  # what has no answer, on two pages
        ("quit > ", ready, b"u"), ("quit > ", ready, b" "), ("quit > ", ready, b"y"),  # and again
        ("quit > ", ready, b"y"),  # the boats, which come last now
        ("finish > ", ready, b"."))
    assert f"2 of {total} accepted, {total - 2} to go · 3 drafts left" in second  # the first screen
    assert [i.answer for i in files.kept()][2:] == [
        "Four per cent.", "Not covered by the held RBI pages.", "Four rupees and nine rupees."]
    assert f"In all: 5 of {total} accepted, {total - 5} to go, no draft left." in second

    screens = [s for out in (first, second) for s in out.split("\x1b[2J\x1b[H")[1:]]
    assert len(screens) == 21
    for s in screens:
        lines = re.sub(r"\x1b\[[0-9;]*m", "", s[: s.index("> ") + 2]).split("\r\n")
        assert len(lines) <= 24 and max(map(len, lines)) <= 80, s
        assert "to go" in lines[0] and lines[1].startswith("Question  ") == ("start > " not in s)


def test_a_key_held_down_accepts_nothing(tmp_path):
    files = long_files(tmp_path)
    held = [("quit > ", 0.1, b"y")] * 6
    out = on_a_terminal(command(files, "review"), ("start > ", 0.1, b"y"), ("quit > ", 1.3, b"y"), *held,
                        ("quit > ", 0.1, b"q"))
    assert set(re.findall(r"page (\d) of 4", out)) == {"1"} and files.kept() == []
    # nor does a yes that comes with the last page: it was meant for the one before
    turned = [("quit > ", 0.1, b" ")] * 2
    out = on_a_terminal(command(files, "review"), BEGIN, ("quit > ", 1.3, b" "), *turned,
                        ("quit > ", 0.0, b"y"), ("", 2.0, b"q"))
    assert "page 4 of 4" in out and files.kept() == []


def test_a_second_press_does_not_answer_the_next_draft(tmp_path):
    files = Files(tmp_path, [cand(f"Question {i} on the reserve?") for i in range(3)])
    on_a_terminal(command(files, "review"), BEGIN,
                  ("quit > ", 1.3, b"y"), ("quit > ", 0.2, b"y"), ("", 2.0, b"q"))
    assert len(files.kept()) == 1


def test_the_key_that_starts_answers_nothing(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    on_a_terminal(command(files, "review"),
                  ("start > ", 0.0, b"y"), ("quit > ", 0.2, b"y"), ("", 2.0, b"q"))
    assert files.kept() == []


@pytest.mark.parametrize("name", ["review", "recheck", "reopen"])
def test_answers_come_from_a_terminal_and_nowhere_else(tmp_path, name):
    old = [checked(i, date(2020, 1, 1)) for i in range(5)]
    files = Files(tmp_path, [cand("How large is the reserve?")], items=old)
    before = files.items.read_bytes()
    args = [name, *([old[0].id] if name == "reopen" else [])]
    # answers piped in, though the question is on a terminal; keys from a terminal, though the
    # question is written where nobody sees it
    for elsewhere in ("input='yyyy', text=True", "stdout=subprocess.PIPE"):
        out = on_a_terminal(
            "import subprocess, sys; r = subprocess.run([sys.executable, '-c', "
            f"{command(files, *args)!r}], {elsewhere}); print('ended', r.returncode)",
            ("", 2.0, b"yyyy"), ("", 3.0, b"q"))
        assert "this runs only in a terminal" in " ".join(out.split()), elsewhere
        assert "ended 1" in out
        assert files.items.read_bytes() == before and files.refused() == []


def test_the_functions_ask_for_a_terminal_too(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    with pytest.raises(R.NoTerminal):
        R.review(files.cands, files.items, files.rejected, snapshot=files.snap)
    with pytest.raises(R.NoTerminal):
        R.recheck(files.items, snapshot=files.snap)


def started(code: str) -> tuple[int, int]:
    """Python that runs ``code`` in a window of its own: its process and the terminal."""
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(ROOT)
        os.execv(sys.executable, [sys.executable, "-c", code])
    return pid, fd


def at_the_first_question(code: str) -> tuple[int, int]:
    """``started``, with a key pressed on the page before the first question."""
    pid, fd = started(code)
    wait_for(fd, "start > ")
    os.write(fd, b" ")
    wait_for(fd, "quit > ")
    return pid, fd


def test_a_closed_window_counts_as_quitting(tmp_path):
    said = tmp_path / "said"
    pid, fd = started("import signal; from inforce.eval import review as R\n"
                      "signal.signal(signal.SIGHUP, lambda *_: None)\n"
                      f"open({str(said)!r}, 'w').write(R._ask(R.read_key, '? '))")
    wait_for(fd, "? ")
    os.close(fd)  # what closing the window does
    os.waitpid(pid, 0)
    assert said.read_text() == "q"


SLOW = """
import time
from inforce.eval import files
real = files._to_disk
def slow(fd):
    files._to_disk = real
    print("saving", flush=True)
    time.sleep(1.5)
    real(fd)
files._to_disk = slow
"""


def test_a_key_pressed_between_two_questions_does_not_show(tmp_path):
    """It is dropped, and on the screen it would push the next line out of the window."""
    files = Files(tmp_path, [cand("How large is the reserve?"), cand("How big is the reserve?")])
    out = on_a_terminal(SLOW + command(files, "review"), BEGIN, ("quit > ", 1.3, b"y"), ("saving", 0.3, b"%%"),
                        ("quit > ", 1.3, b"q"))
    assert "%%" not in out and len(files.kept()) == 1


WATCHED = """
import signal, subprocess, sys, termios
signal.signal(signal.SIGINT, lambda *_: None)
def settings():
    now = termios.tcgetattr(0)
    now[3] &= ~termios.PENDIN  # the kernel's own note that keys wait to be read
    return now
before = settings()
code = subprocess.Popen([sys.executable, "-c", {code!r}]).wait()
print("ended with", code, "and the terminal is", "as it was" if settings() == before else "changed")
"""
KILLED = """
import os, signal, threading, tty
real_mode = tty.setcbreak
def timed(*args):
    threading.Timer(1.0, os.kill, (os.getpid(), signal.SIGTERM)).start()
    return real_mode(*args)
tty.setcbreak = timed
"""


def at_the_save(what: str) -> str:
    return f"import os, signal\nfrom inforce.eval import files\ndef stop(fd): {what}\nfiles._to_disk = stop\n"


YES = ("quit > ", 1.3, b"y")


@pytest.mark.parametrize("first, steps, code", [
    ("", [BEGIN, ("quit > ", 1.3, b"q")], 0),
    ("", [BEGIN, ("quit > ", 1.3, b"\x03")], 0),
    (SLOW, [BEGIN, YES, ("saving", 0.3, b"\x03")], 0),
    (at_the_save("raise RuntimeError('boom')"), [BEGIN, YES], 1),
    (at_the_save("os.kill(os.getpid(), signal.SIGTERM)"), [BEGIN, YES], -signal.SIGTERM),
    (KILLED, [], -signal.SIGTERM),
], ids=["q", "Ctrl-C at a question", "Ctrl-C between two", "an error", "a kill between two", "a kill at a question"])
def test_however_a_session_ends_the_terminal_is_as_it_was(tmp_path, first, steps, code):
    files = Files(tmp_path, [cand("How large is the reserve?"), cand("How big is the reserve?")])
    out = on_a_terminal(WATCHED.format(code=first + command(files, "review")), *steps)
    assert f"ended with {code} and the terminal is as it was" in out, out[-600:]


@pytest.mark.parametrize("key", [b"\x03", b"\x04", b"q"], ids=["Ctrl-C", "Ctrl-D", "q"])
def test_what_closes_a_session_stands_on_lines_of_its_own(tmp_path, key):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    out = on_a_terminal(command(files, "review"), BEGIN, ("quit > ", 1.3, key))
    shown = re.sub(r"\x1b\[[\d;]*m", "", out.rpartition("quit > ")[2]).split("\r\n")
    assert shown[0] in ("", "q") and shown[1].startswith("──"), shown[:3]


@pytest.mark.parametrize("settle", [0.0, 0.3])
def test_no_ctrl_c_is_lost_while_it_waits_for_a_key(settle):
    # Python sees a Ctrl-C that comes just before a read that blocks only once the read is over, which takes another key
    out = on_a_terminal(f"""import os, select
real = os.read
def read(fd, n):
    if not select.select([fd], [], [], 0)[0]:
        print("BLOCKS")
    return real(fd, n)
os.read = read
from inforce.eval.review import read_key
print("got", read_key("key > ", settle={settle}))""", ("key > ", 1.0, b"x"))
    assert "got x" in out and "BLOCKS" not in out


@pytest.mark.parametrize("columns", [80, 120, 200])
def test_no_reason_is_broken_over_two_lines(tmp_path, columns):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    out = on_a_terminal(command(files, "review"), BEGIN, ("quit > ", 1.3, b"n"), ("back > ", 0.2, b"4"),
                        ("finish > ", 1.3, b"."), rows=40, columns=columns)
    asked = "why?  " + out.partition("why?  ")[2].partition("back > ")[0] + "back > "
    lines = asked.split("\r\n")
    assert all(len(line) < columns for line in lines), lines
    assert len(lines) == {80: 3, 120: 2, 200: 1}[columns]
    said = [part.strip() for line in lines for part in line.removeprefix("why?").split(" · ") if part.strip()]
    assert said == ["1 unclear", "2 wrong or incomplete", "3 quote does not support it", "4 not in force",
                    "5 wrong type", "6 trivial", "7 duplicate", "8 another word", "Enter back >"]
    assert files.refused()[0]["reason"]


def test_a_typed_word_shows_and_the_editor_has_the_terminal_as_it_was(tmp_path, monkeypatch):
    files, seen = Files(tmp_path, [cand("How large is the reserve?")]), tmp_path / "seen"
    editor(tmp_path, monkeypatch, "import termios; mode = termios.tcgetattr(0)[3]; "
           f"open({str(seen)!r}, 'w').write(str([bool(mode & x) for x in (termios.ECHO, termios.ICANON)]))")
    out = on_a_terminal(command(files, "review"), BEGIN, ("quit > ", 1.3, b"e"), ("quit > ", 1.3, b"n"),
                        ("back > ", 0.2, b"8"), ("one word > ", 0.2, b"boring\n"), ("finish > ", 1.3, b"."))
    assert seen.read_text() == "[True, True]"
    assert "one word > boring" in out and files.refused()[0]["reason"] == "boring"


def test_a_window_closed_in_the_middle_of_a_save_ends_the_session_properly(tmp_path):
    first = cand("How large is the reserve?")
    files = Files(tmp_path, [first, cand("How big is the reserve?")], items=held("trap", 3))
    pid, fd = at_the_first_question(SLOW + command(files, "review"))
    time.sleep(1.3)
    os.write(fd, b"y")
    wait_for(fd, "saving")
    os.close(fd)
    os.waitpid(pid, 0)
    # the yes was given, so it is finished, and the second copy has it as well
    assert files.kept()[-1].question == first.question and len(files.copied()) == 1
    # nothing to clear up: the next session opens at once, on the next question
    stats, _, _ = go(files, "y", "q")
    assert stats.accepted == 1 and len(files.kept()) == 5
    assert not list(files.items.parent.glob("*.tmp"))


@pytest.mark.parametrize("args, there", [
    (["review"], ""), (["review"], "start > "), (["recheck"], ""), (["reopen"], "key no > ")])
def test_a_window_closed_at_a_question_ends_the_session_properly(tmp_path, args, there):
    old = [checked(i, date(2020, 1, 1)) for i in range(5)]
    files = Files(tmp_path, [cand("How large is the reserve?")], items=old)
    before = files.items.read_bytes()
    args += [old[0].id] if args == ["reopen"] else []
    pid, fd = (started if there else at_the_first_question)(command(files, *args))
    if there:
        wait_for(fd, there)
    os.close(fd)
    os.waitpid(pid, 0)
    assert len(files.copied()) == 1 and files.items.read_bytes() == before


def test_a_kill_in_the_middle_of_a_save_leaves_the_file_as_it_was(tmp_path):
    first = cand("How large is the reserve?")
    files = Files(tmp_path, [first, cand("How big is the reserve?")], items=held("trap", 3))
    before = files.items.read_bytes()
    pid, fd = at_the_first_question(SLOW + command(files, "review"))
    time.sleep(1.3)
    os.write(fd, b"y")
    wait_for(fd, "saving")
    os.kill(pid, signal.SIGKILL)
    drain(fd)
    os.waitpid(pid, 0)
    assert files.items.read_bytes() == before
    # nothing to clear up: the next session opens at once, on the question that was not saved
    stats, _, _ = go(files, "y", "q")
    assert stats.accepted == 1 and files.kept()[-1].question == first.question
    assert not list(files.items.parent.glob("*.tmp"))


# ------------------------------------------------------------------ the second copy


def test_every_session_leaves_a_second_copy_and_says_where(tmp_path):
    old = [checked(i, date(2020, 1, 1)) for i in range(5)]
    files = Files(tmp_path, [cand("How large is the reserve?")], items=old)
    for n, (args, *steps) in enumerate([
            (["review"], BEGIN, ("quit > ", 1.3, b"y"), ("finish > ", 1.3, b".")),
            (["recheck"], BEGIN, ("quit > ", 1.3, b"y"), ("finish > ", 1.3, b".")),
            (["reopen", cand("How large is the reserve?").id], ("key no > ", 1.3, b"y")),
            (["review"], BEGIN, ("quit > ", 1.3, b"n"), ("back > ", 0.2, b"1"),
             ("finish > ", 1.3, b"."))], 1):
        out = on_a_terminal(command(files, *args), *steps)
        places = files.copied()
        assert len(places) == n
        assert re.fullmatch(r"\d{4}-\d\d-\d\d-\d{6}(-2)?", places[-1].name)
        assert f"A second copy of {files.items.parent} is in:\r\n{places[-1]}\r\n" in out
    # a session that changed nothing names the copy that is there
    out = on_a_terminal(command(files, "recheck"))
    assert files.copied() == places and f"{places[-1]}\r\n" in out


def test_a_copy_that_fails_is_said_and_no_answer_is_lost(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    files.copies.write_text("a file, where the folder should be")
    out = on_a_terminal(command(files, "review"), BEGIN, ("quit > ", 1.3, b"y"),
                        ("finish > ", 1.3, b"."))
    said = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", out).split())
    assert "There is no second copy of this session" in said and "File exists" in said
    assert "Traceback" not in said and "1 accepted" in said
    assert len(files.kept()) == 1


def test_the_second_copy_is_outside_the_project_unless_told_otherwise(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    home = tmp_path / "home"
    home.mkdir()
    out = on_a_terminal(f"import os; os.environ['HOME'] = {str(home)!r}\n"
                        + command(files, "review", copies=False), BEGIN,
                        ("quit > ", 1.3, b"y"), ("finish > ", 1.3, b"."))
    files.copies = home / "inforce-answers"
    (place,) = files.copied()
    assert f"{place}\r\n" in out


def test_a_session_that_breaks_off_leaves_a_copy_too(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?")])
    with pytest.raises(FileNotFoundError):
        R.review(files.cands, files.items, files.rejected, snapshot=tmp_path / "nowhere",
                 input=Keys("y"), console=Console(file=io.StringIO()), copy_to=files.copies)
    assert len(files.copied()) == 1


def test_the_functions_copy_only_where_they_are_told_to(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    files = Files(tmp_path, [cand("How large is the reserve?")])
    _, text, _ = go(files, "y")
    assert "second copy" not in text and not (tmp_path / "home").exists()


# ------------------------------------------------------------------


def test_cli_review_names_what_is_missing(tmp_path):
    files = Files(tmp_path, [])
    missing = Files(tmp_path / "b", [])
    missing.cands.unlink()
    out = on_a_terminal(command(missing, "review"))
    assert "no drafted questions" in " ".join(out.split())
    write_candidates([cand("How large is the reserve?")], files.cands)
    files.snap = tmp_path / "nowhere"
    out = on_a_terminal(command(files, "review"))
    assert "inforce parse" in " ".join(out.split())
