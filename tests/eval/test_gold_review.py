"""The owner's review of drafted gold questions, and the later recheck.

Every answer here is scripted. All files are in tmp_path, and a guard fails any test that changes
the real gold set. The documents are invented.
"""

from __future__ import annotations

import io
import json
import os
import pty
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from inforce.eval import review as R
from inforce.eval.candidates import Candidate, cand_id, read_candidates, write_candidates
from inforce.eval.gold import QUOTAS, Citation, GoldItem, make_id, read_items, validate
from inforce.graph.edges import edge_id
from inforce.graph.status import Graph
from inforce.models import Doc, Edge, Evidence, Paragraph
from inforce.store import Snapshot, write_graph, write_snapshot

ROOT = Path(__file__).resolve().parents[2]
TODAY = date(2026, 6, 1)
CHANGED = date(2025, 1, 1)


@pytest.fixture(autouse=True)
def _never_touch_the_gold_set():
    files = [ROOT / "eval" / "gold" / n for n in ("items.jsonl", "rejected.jsonl")]
    before = [f.read_bytes() for f in files]
    yield
    assert [f.read_bytes() for f in files] == before, "a test changed the real gold set"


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


class Files:
    def __init__(self, tmp: Path, cands: list[Candidate], items: list[GoldItem] = ()):
        self.cands, self.items = tmp / "candidates.jsonl", tmp / "gold" / "items.jsonl"
        self.rejected, self.snap = tmp / "gold" / "rejected.jsonl", tmp / "snapshot"
        tmp.mkdir(exist_ok=True)
        write_candidates(cands, self.cands)
        self.items.parent.mkdir()
        self.items.write_text("".join(json.dumps(i.to_dict()) + "\n" for i in items))
        self.rejected.write_text("")
        write_snapshot(SNAP, self.snap)
        write_graph(SNAP, self.snap)

    def kept(self) -> list[GoldItem]:
        return read_items(self.items)

    def refused(self) -> list[dict]:
        return [json.loads(x) for x in self.rejected.read_text().splitlines()]


class Keys:
    """Scripted keys; ``at_prompt`` runs before each is given, to see what is already saved."""

    def __init__(self, *keys: str, at_prompt=None):
        self.keys, self.prompts, self.at_prompt = list(keys), [], at_prompt

    def __call__(self, prompt: str) -> str:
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


# ------------------------------------------------------------------ accept and reject


def test_accept_writes_item(tmp_path):
    c = cand("How large a reserve must a covered entity keep?")
    files = Files(tmp_path, [c])
    stats, _, _ = go(files, "y", clock=Clock(step=45))
    (it,) = files.kept()
    assert (stats.accepted, stats.shown) == (1, 1)
    assert it.id == c.id and it.split == "test"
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


def test_splits_follow_the_order_of_acceptance(tmp_path):
    files = Files(tmp_path, [cand(f"Question number {i} on the reserve?") for i in range(7)])
    go(files, *"yyyyyyy")
    assert [i.split for i in files.kept()] == ["test", "dev", "test", "test", "dev", "test", "test"]
    assert validate(files.kept(), SNAP, GRAPH) == []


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
    assert cands[0].question not in text and cands[1].question not in text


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


def test_two_drafts_of_one_question_are_asked_once(tmp_path):
    q = "How large a reserve must a covered entity keep?"
    files = Files(tmp_path, [cand(q), cand(q, cand_id="c-other")])
    stats, _, _ = go(files, "y", "y")
    assert (stats.shown, stats.accepted, stats.refused) == (1, 1, 0)
    # taking the answer back brings the question back
    files = Files(tmp_path / "again", [cand(q), cand(q, cand_id="c-other")])
    stats, _, _ = go(files, "y", "u", "n", "1", "y")
    assert (len(files.kept()), len(files.refused())) == (1, 1)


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
            citations=c.citations, trap_source=c.trap_source, split="test",
            provenance={**c.provenance, "checker": "owner", "checked_on": "2026-05-01",
                        "minutes": 1.0}))
    return out


def test_full_quota_type_skipped(tmp_path):
    trap, fact = cand("Is it still five units?", "trap"), cand("How large is the reserve?")
    files = Files(tmp_path, [trap, fact], items=held("trap", QUOTAS["trap"]))
    stats, text, _ = go(files, "y")
    assert stats.accepted == 1 and files.kept()[-1].type == "single_fact"
    assert trap.question not in text and stats.full == 1
    assert "15/15 trap" in text


def test_a_type_that_fills_up_during_the_session_is_skipped(tmp_path):
    traps = [cand(f"Is it still five units, case {i}?", "trap") for i in range(3)]
    files = Files(tmp_path, traps, items=held("trap", QUOTAS["trap"] - 1))
    stats, _, _ = go(files, "y", "y", "y")
    assert stats.accepted == 1 and stats.full == 2
    assert len(files.kept()) == QUOTAS["trap"]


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
        "2. A covered entity shall file its statement",  # the neighbouring paragraph
        "Covered Entities (Reserve) Circular", "withdrawn since 1 January 2025",
        "reserve of five units", "model-one", "wrote this draft", "model-two", "reads well",
        "0/15 trap", "0/25 single fact",
    ):
        assert part in text, part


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
    assert "no fee is given" in text and "do not answer it" in text
    assert stats.accepted == 1 and files.kept()[0].citations == []


def test_a_long_paragraph_is_cut_around_the_quote(tmp_path):
    long = "1. " + "An unrelated remark follows. " * 60 + "The limit is seven units exactly. " \
        + "Another remark closes. " * 60
    doc = build("rbi:md:300", "Long Directions", [("text", "1", long)], CHANGED)
    snap = Snapshot(docs=[doc], edges=[])
    c = cand("What is the limit?",
             citations=[Citation("rbi:md:300", "The limit is seven units exactly.")])
    files = Files(tmp_path, [c])
    write_snapshot(snap, files.snap)
    write_graph(snap, files.snap)
    _, text, raw = go(files, "q")
    assert "The limit is seven units exactly." in text
    assert len(raw.splitlines()) < 45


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
    assert better not in text and stats.shown == 1  # answered: not asked again under its new id


def test_an_edit_into_a_question_already_held_is_refused(tmp_path, monkeypatch):
    (old,) = held("single_fact", 1)
    files = Files(tmp_path, [cand("How big is it?")], items=[old])
    editor(tmp_path, monkeypatch, f"it['question'] = {old.question!r}; {SAVE}")
    stats, text, _ = go(files, "e", "y", "q")
    assert "already in the gold set" in text and len(files.kept()) == 1 and stats.refused == 1


@pytest.mark.parametrize("body, words", [
    ("open(p, 'w').write('{not json')", "could not be read"),
    (f"it['as_of'] = 'soon'; {SAVE}", "as_of"),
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
                    answer="Nine units.", citations=[RESERVE], split="dev",
                    provenance={**c.provenance, "checker": "owner", "checked_on": on.isoformat(),
                                "minutes": 7.77, **prov})


def again(files: Files, *keys, **kw):
    out = io.StringIO()
    keys = keys[0] if keys and isinstance(keys[0], Keys) else Keys(*keys)
    stats = R.recheck(files.items, snapshot=files.snap, today=TODAY, input=keys,
                      console=Console(file=out, width=100), **kw)
    return stats, " ".join(out.getvalue().split())


def test_recheck_is_blind_and_sampled(tmp_path):
    aged = [checked(i, TODAY - timedelta(days=7 + i)) for i in range(20)]
    fresh = [checked(100 + i, TODAY - timedelta(days=6)) for i in range(10)]
    files = Files(tmp_path, [], items=[*fresh, *aged])
    stats, text = again(files, "y", "n", "y", "y", "y", "y")
    done = [i for i in files.kept() if i.provenance["recheck"]]
    assert stats.shown == len(done) == 4  # 20% of the 20 that are old enough
    assert {i.id for i in done} <= {i.id for i in aged}
    assert sorted(i.provenance["recheck"]["agrees"] for i in done) == [False, True, True, True]
    assert all(i.provenance["recheck"]["checked_on"] == "2026-06-01" for i in done)
    for hidden in ("7.77", "model-one", "model-two", "wrote this draft", " dev", "accepted"):
        assert hidden not in text, hidden
    assert validate(files.kept(), SNAP, GRAPH) == []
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


# ------------------------------------------------------------------ a real terminal, and the CLI


def on_a_terminal(body: str, *steps: tuple[str, float, bytes]) -> str:
    """Run ``body`` in Python on a pseudo-terminal. Each step is (text, seconds, keys): once the
    text has been printed, wait that long and press the keys."""
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(ROOT)
        os.execv(sys.executable, [sys.executable, "-c", body])
    out, steps, done = b"", list(steps), 0
    while True:
        while steps and steps[0][0].encode() in out[done:]:
            text, wait, keys = steps.pop(0)
            done = out.index(text.encode(), done) + len(text)
            time.sleep(wait)
            os.write(fd, keys)
        try:
            chunk = os.read(fd, 4096)
        except OSError:  # the program has ended
            chunk = b""
        if not chunk:
            break
        out += chunk
    os.waitpid(pid, 0)
    return out.decode(errors="replace")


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
    # one key at once and one half a second later: a second without a key has not passed yet
    out = on_a_terminal(READ + "print('got', repr(read_key('? ', quiet=1.5)))",
                        ("? ", 0.0, b"y"), ("", 0.4, b"y"), ("", 0.4, b"y"), ("", 4.0, b"n"))
    assert "got 'n'" in out


def test_an_arrow_key_is_not_an_answer():
    out = on_a_terminal(READ + "a = read_key('? '); b = read_key('! '); print('got', [a, b])",
                        ("? ", 0.2, b"\x1b[A"), ("! ", 0.2, b"s"))
    assert "got ['', 's']" in out


def test_the_terminal_is_put_back_as_it_was():
    # after a key the terminal reads whole lines and shows them again, as before
    out = on_a_terminal(READ + "read_key('? '); print('got', repr(input('line ')))",
                        ("? ", 0.2, b"y"), ("line ", 0.2, b"ab\x7fc\n"))
    assert "got 'ac'" in out  # the delete key worked, and the line came with Enter


def test_a_whole_session_on_a_terminal(tmp_path):
    files = Files(tmp_path, [cand("How large is the reserve?"), cand("How big is the reserve?")])
    out = on_a_terminal(
        "from inforce.eval.review import review; "
        f"review({str(files.cands)!r}, {str(files.items)!r}, {str(files.rejected)!r}, "
        f"snapshot={str(files.snap)!r})",
        ("quit > ", 0.8, b"y"), ("quit > ", 0.8, b"n"), ("back > ", 0.2, b"8"),
        ("one word > ", 0.2, b"boring\n"), ("finish > ", 0.2, b"."))
    assert len(files.kept()) == 1 and files.refused()[0]["reason"] == "boring"
    assert "1 accepted, 1 rejected" in out


def test_cli_review_and_recheck(tmp_path):
    from inforce.cli import app

    files = Files(tmp_path, [cand("How large is the reserve?"), cand("How big is the reserve?")])
    paths = ["--items", str(files.items), "--snapshot", str(files.snap)]
    res = CliRunner().invoke(app, ["gold", "review", "--candidates", str(files.cands),
                                   "--rejected", str(files.rejected), *paths], input="y\nn\n1\n")
    assert res.exit_code == 0, res.output
    assert len(files.kept()) == 1 and len(files.refused()) == 1
    assert "1 accepted, 1 rejected" in " ".join(res.output.split())
    res = CliRunner().invoke(app, ["gold", "recheck", *paths], input="y\n")
    assert res.exit_code == 0 and "Nothing to recheck" in res.output


def test_cli_review_names_what_is_missing(tmp_path):
    from inforce.cli import app

    files = Files(tmp_path, [])
    res = CliRunner().invoke(app, ["gold", "review", "--candidates", str(tmp_path / "none.jsonl"),
                                   "--items", str(files.items), "--rejected", str(files.rejected),
                                   "--snapshot", str(files.snap)])
    assert res.exit_code == 1 and "none.jsonl" in res.output
    write_candidates([cand("How large is the reserve?")], files.cands)
    res = CliRunner().invoke(app, ["gold", "review", "--candidates", str(files.cands),
                                   "--items", str(files.items), "--rejected", str(files.rejected),
                                   "--snapshot", str(tmp_path / "nowhere")])
    assert res.exit_code == 1 and "inforce parse" in res.output

