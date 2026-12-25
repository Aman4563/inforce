"""From the questions to a result file, in as many sittings as it takes.

**The state** of a run is what docs/evaluation.md says that a result is made from: a commit without open
changes, the version of the model server, and the SHA-256 of the index, the graph with its pages, the
questions, both prompts and the model's settings with the form of its reply. ``key_of`` it names the
folder that the run keeps its records in, and stands in each of them. So a run that was stopped goes on
where it was, and a record that another state left is refused (``OtherState``).

**That folder stays on this machine**: it holds the answers in words. ``result`` makes ids, counts and
figures of it, and ``write_result`` writes nothing else.

**No figure before the end.** ``say`` is told how far a run is and never what came out so far.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import statistics
import subprocess
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from inforce import browser_config
from inforce.eval import public
from inforce.eval.files import session
from inforce.eval.gold import QUOTAS
from inforce.index.bm25 import postings_bytes, vocab_bytes
from inforce.index.bundle import _snapshot_hash
from inforce.index.dense import dense_bytes
from inforce.llm import canonical_json
from inforce.measure.compare import decides, difference, group_of, main_comparison, share
from inforce.measure.count import Counter, count
from inforce.measure.given import SIDES, WHY, Call, Given, given
from inforce.measure.material import Material
from inforce.measure.model import Stopped
from inforce.measure.plain import PROMPT_PATH as PLAIN_PROMPT
from inforce.measure.plain import answer_plain
from inforce.measure.search import FIGURES, ROWS, SIDE_ROW, figures, query, row_configs, search
from inforce.pipeline.answer import answer
from inforce.pipeline.prompt import PROMPT_PATH as OUR_PROMPT

if TYPE_CHECKING:
    from inforce.eval.gold import GoldItem
    from inforce.measure.model import Settings
    from inforce.pipeline.retrieve import Result

ROOT = Path(__file__).resolve().parents[2]
KEPT_DIR = Path("data/cache/measure")
OUT_DIR = Path("eval/out")
RANKED = 10  # passages of each search that are looked at
TABLES = ("past_dates", "traps", "others")
ANSWER_FIGURES = ("did_not_apply", "old_told", "quotes_old", "unknown", "trap", "cites", "cites_all",
                  "leaves_out", "refuses_rightly", "refuses_wrongly")
SUMS = ("claims", "dropped", "not_in_force", "bad_replies", "exceptions", "left_out", "read")
EXAMPLES = ("only_plain", "ours_worse", "neither")
VERDICTS = ("plain_worse", "ours_worse", "not_shown", "too_few_answers", "no_questions")
_ID = re.compile(r"g-[0-9a-f]{10}")
_ANSWERED = re.compile(rb'"item_id": "(g-[0-9a-f]{10})"')  # in a line of answers.jsonl
clock = time.monotonic


class OtherState(ValueError):
    """What a run kept does not belong to its state, or is damaged."""


class Model(Protocol):
    settings: Settings
    schema: dict[str, Any]
    version: str
    memory: int

    def ask(self, prompt: str) -> tuple[str, Call]: ...


# ------------------------------------------------------------------ the state


def commit(root: Path = ROOT) -> str:
    """The commit that ``root`` is at. ``Stopped`` if it has changes that are in none."""
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    if git("status", "--porcelain"):
        raise Stopped("there are changes that are not committed, and a result names the commit it was "
                      "made with")
    return git("rev-parse", "HEAD")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def state_of(m: Material, model: Model) -> dict[str, str]:
    idx, s = m.idx, model.settings
    rows = [c.to_dict() for c in idx.chunks]
    files = (canonical_json(rows).encode(), postings_bytes(idx.bm25), vocab_bytes(idx.bm25),
             dense_bytes(idx.codes, idx.scales))
    asked = [{**public.record(it), "split": it.split, "group": it.group} for it in m.items]
    return {
        "commit": commit(), "server": model.version,
        "index": _sha256("".join(map(_sha256, files)).encode()),
        "graph": _sha256(canonical_json([_snapshot_hash(m.snap), m.graph.effects]).encode()),
        "questions": _sha256(canonical_json(asked).encode()),
        "prompt_plain": _sha256(PLAIN_PROMPT.read_bytes()), "prompt_ours": _sha256(OUR_PROMPT.read_bytes()),
        "model": s.model, "model_digest": s.digest,
        "model_settings": _sha256(canonical_json([s.to_dict(), model.schema]).encode()),
    }


def key_of(state: Mapping[str, str]) -> str:
    return _sha256(canonical_json(state).encode())[:16]


# ------------------------------------------------------------------ what a run keeps


class Kept:
    """The records of the run with ``state``, in a folder of its own in ``home``. Each is on the disk
    before the next question is asked."""

    def __init__(self, home: Path, state: Mapping[str, str]) -> None:
        self.home, self.key = home, key_of(state)
        self.folder = home / self.key
        self.search: dict[str, dict[str, list[str]]] = {}
        self.answers: dict[tuple[str, str], Given] = {}
        self.memory = 0  # the most that the model took, in bytes
        path, text = self.folder / "state.json", json.dumps(state, indent=1) + "\n"
        if not path.exists():
            _write(path, text)
        elif path.read_text(encoding="utf-8") != text:
            raise OtherState(f"{path} is of another state, or damaged")
        for r in self._read("search.jsonl"):
            self._once(r["item_id"] in self.search, r)
            self.search[r["item_id"]] = r["ranked"]
        for r in self._read("answers.jsonl"):
            del r["part"]
            self.memory = max(self.memory, r.pop("memory"))
            got = Given.from_dict(r)
            self._once((got.item_id, got.side) in self.answers, r)
            self.answers[got.item_id, got.side] = got

    def add_search(self, part: str, item_id: str, ranked: dict[str, list[str]]) -> None:
        """Once for each question. The same search has to find the same again."""
        if item_id not in self.search:
            self.search[item_id] = ranked
            self._add("search.jsonl", {"part": part, "item_id": item_id, "ranked": ranked})
        elif self.search[item_id] != ranked:
            raise OtherState(f"the search finds other passages for {item_id} than before")

    def add_answer(self, part: str, got: Given, memory: int) -> None:
        self.answers[got.item_id, got.side], self.memory = got, max(self.memory, memory)
        self._add("answers.jsonl", {"part": part, "memory": memory, **got.to_dict()})

    def answered_before(self, ids: Iterable[str]) -> int:
        """In how many other states at least one of the questions ``ids`` was answered, whichever part it
        was in then. Their files are only read."""
        wanted = {i.encode() for i in ids}
        others = (p for p in self.home.glob("*/answers.jsonl") if p.parent != self.folder)
        return sum(not wanted.isdisjoint(_ANSWERED.findall(p.read_bytes())) for p in others)

    def _once(self, held: bool, r: Mapping[str, Any]) -> None:
        if held:
            raise OtherState(f"{self.folder}: {r['item_id']} is there twice")

    def _read(self, name: str) -> Iterator[dict[str, Any]]:
        path = self.folder / name
        data = path.read_bytes() if path.exists() else b""
        whole = data[: data.rfind(b"\n") + 1]
        if whole != data:  # the program ended in the middle of a line
            os.truncate(path, len(whole))
        for n, line in enumerate(whole.split(b"\n")[:-1], 1):
            try:
                r = json.loads(line)
                key = r.pop("state")
            except (ValueError, KeyError, AttributeError):
                raise OtherState(f"{path}, line {n} is no record") from None
            if key != self.key:
                raise OtherState(f"{path}, line {n} is of another state")
            yield r

    def _add(self, name: str, record: Mapping[str, Any]) -> None:
        with (self.folder / name).open("a", encoding="utf-8") as f:
            f.write(json.dumps({"state": self.key, **record}) + "\n")
            f.flush()
            os.fsync(f.fileno())


# ------------------------------------------------------------------ the run


def run(m: Material, model: Model, part: str, *, kept_dir: str | Path = KEPT_DIR,
        out_dir: str | Path = OUT_DIR, minutes: float | None = None,
        say: Callable[[str], None] = print) -> Path:
    """Ask what is not yet answered of ``part``, "dev" or "test", and write its result file. ``Stopped``
    if the run cannot go on, or if its next question would end after ``minutes``; what is answered is
    kept, and the same call goes on from there."""
    home, state = Path(kept_dir) / m.about, state_of(m, model)
    with session(home / "answers", "measure run"):
        kept = Kept(home, state)
        items = [it for it in m.items if it.split == part]
        _ask(m, model, part, items, kept, minutes, say)
        got = result(m, part, items, kept, state)
        path = write_result(Path(out_dir) / f"measure-{m.about}-{part}-{kept.key}.json", got)
    say(f"written: {path}")
    return path


def _ask(m: Material, model: Model, part: str, items: Sequence[GoldItem], kept: Kept,
         minutes: float | None, say: Callable[[str], None]) -> None:
    configs = row_configs(browser_config.load())
    chunks = {c.chunk_id: c for c in m.idx.chunks}
    began, asked = clock(), 0
    for n, it in enumerate(items, 1):
        missing = [side for side in SIDES if (it.id, side) not in kept.answers]
        if it.id in kept.search and not missing:
            continue
        each = (clock() - began) / asked if asked else 0.0
        if minutes is not None and clock() - began + each > 60 * minutes:
            raise Stopped(f"the time is over: {n - 1} of {len(items)} questions are answered")
        found = search(it, configs, m.idx, m.graph)
        kept.add_search(part, it.id, {row: r.ranked[:RANKED] for row, r in found.items()})
        for side in missing:
            got = _answered(it, side, found[SIDE_ROW[side]], m, model, chunks)
            kept.add_answer(part, got, model.memory)
        asked += 1
        each = (clock() - began) / asked
        say(f"{n} of {len(items)} questions, {each:.0f} s each, about {each * (len(items) - n) / 60:.0f} "
            "minutes left")


def _answered(it: GoldItem, side: str, found: Result, m: Material, model: Model,
              chunks: Mapping[str, Any]) -> Given:
    replies: list[str] = []
    calls: list[Call] = []

    def llm(prompt: str) -> str:
        text, call = model.ask(prompt)
        replies.append(text)
        calls.append(call)
        return text

    ask = {"plain": answer_plain, "ours": answer}[side]
    return given(it.id, side, ask(query(it), found, llm, chunks, m.graph), replies, calls)


# ------------------------------------------------------------------ the result


def result(m: Material, part: str, items: Sequence[GoldItem], kept: Kept, state: Mapping[str, str]
           ) -> dict[str, Any]:
    """All that is made of the answers to ``items``: ids, counts and figures."""
    chunks = {c.chunk_id: c for c in m.idx.chunks}
    counter = Counter(m.graph, chunks)
    rows = {side: {it.id: _row(it, count(it, kept.answers[it.id, side], m.graph, chunks, counter))
                   for it in items} for side in SIDES}
    found = {row: figures(items, {it.id: kept.search[it.id][row] for it in items}, m.graph, chunks)
             for row in ROWS}
    apart = {name: [it for it in items if _table(it) == name] for name in TABLES}
    return {
        "about": m.about, "part": part, "state": dict(state), "memory": kept.memory,
        "test_runs_before": kept.answered_before(it.id for it in m.items if it.split == "test"),
        "main": main_comparison(items, rows) if part == "test" else None,
        "examples": examples(items, rows) if part == "test" else None,
        "tables": {name: {"questions": len(own), "search": _search_table(own, found),
                          "answers": _answer_table(own, rows),
                          "sums": {side: {k: sum(rows[side][it.id][k] for it in own) for k in SUMS}
                                   for side in SIDES}} for name, own in apart.items()},
        "cost": {side: _cost([kept.answers[it.id, side] for it in items]) for side in SIDES},
        "counts": {it.id: {"type": it.type, "search": {row: found[row].get(it.id) for row in ROWS},
                           **{side: rows[side][it.id] for side in SIDES}} for it in items},
    }


def _table(it: GoldItem) -> str:
    return {"in_force_temporal": "past_dates", "trap": "traps"}.get(it.type, "others")


def _row(it: GoldItem, counts: dict[str, Any]) -> dict[str, Any]:
    refused, answerable = int(bool(counts["refused"])), it.type != "unanswerable"
    return {**counts, "refuses_rightly": None if answerable else refused,
            "refuses_wrongly": refused if answerable else None}


def _search_table(items: Sequence[GoldItem], found: Mapping[str, Mapping[str, Mapping[str, Any]]]
                  ) -> dict[str, Any]:
    """Each row's figures, and what they are less those of the row above."""
    asked = [it for it in items if decides(it)]
    groups = [group_of(it) for it in asked]
    out, above = {}, None
    for row in ROWS:
        own = {f: [found[row][it.id][f] for it in asked] for f in FIGURES}
        out[row] = {"figures": {f: share(own[f], groups) for f in FIGURES},
                    "less_above": above and {f: difference(own[f], above[f], groups) for f in FIGURES}}
        above = own
    return out


def _answer_table(items: Sequence[GoldItem], rows: Mapping[str, Mapping[str, Mapping[str, Any]]]
                  ) -> dict[str, Any]:
    groups = [group_of(it) for it in items]
    own = {side: {f: [rows[side][it.id][f] for it in items] for f in ANSWER_FIGURES} for side in SIDES}
    return {**{side: {f: share(own[side][f], groups) for f in ANSWER_FIGURES} for side in SIDES},
            "difference": {f: difference(own["plain"][f], own["ours"][f], groups) for f in ANSWER_FIGURES}}


def _cost(answers: Sequence[Given]) -> dict[str, Any]:
    """What the answers of one side took: seconds and tokens."""
    seconds = [sum(c.seconds for c in a.calls) for a in answers]
    calls = [c for a in answers for c in a.calls]
    return {
        "answers": len(answers), "calls": len(calls),
        "seconds": round(sum(seconds), 1), "seconds_median": round(statistics.median(seconds or [0]), 1),
        "seconds_max": max(seconds, default=0),
        "tokens_in": sum(c.tokens_in for c in calls), "tokens_out": sum(c.tokens_out for c in calls),
        "tokens_in_max": max((c.tokens_in for c in calls), default=0),
        "tokens_out_max": max((c.tokens_out for c in calls), default=0),
    }


def examples(items: Sequence[GoldItem], rows: Mapping[str, Mapping[str, Mapping[str, Any]]]
             ) -> dict[str, str | None]:
    """The ids of the examples for readers, by the rule of docs/evaluation.md."""
    ids = sorted((it.id for it in items if decides(it)),
                 key=lambda i: _sha256(f"4563:{i}".encode()))
    plain, ours = rows["plain"], rows["ours"]

    def only_plain(i: str) -> bool:
        return bool(plain[i]["did_not_apply"] and not ours[i]["did_not_apply"])

    def ours_worse(i: str) -> bool:
        return bool((ours[i]["did_not_apply"] and not plain[i]["did_not_apply"])
                    or (plain[i]["cites"] and not ours[i]["cites"]))

    def neither(i: str) -> bool:
        return all(r[i]["cites"] and not r[i]["did_not_apply"] for r in (plain, ours))

    return {name: next((i for i in ids if fits(i)), None)
            for name, fits in (("only_plain", only_plain), ("ours_worse", ours_worse), ("neither", neither))}


# ------------------------------------------------------------------ what may leave the machine

_WORDS = frozenset({"invented", "rbi", "dev", "test", *SIDES, *WHY, *QUOTAS, *VERDICTS})
_KEY = re.compile(r"[a-z][a-z0-9_]{0,24}")
_HASH = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_NAME = re.compile(r"[A-Za-z0-9.:/_-]{1,60}")  # of a model or a version


def only_figures(value: Any, at: tuple[str, ...] = ()) -> None:
    """ValueError if ``value`` holds a string that is no id, no hash, no name and no word of this
    program. The error says where it stands and not what it is."""
    if isinstance(value, dict):
        for n, (k, v) in enumerate(value.items()):
            if not (_ID.fullmatch(k) or _KEY.fullmatch(k)):
                raise ValueError(f"a result holds ids, counts and figures only: name {n} in {'.'.join(at)}")
            only_figures(v, (*at, k))
    elif isinstance(value, list):
        for v in value:
            only_figures(v, at)
    elif isinstance(value, str):
        form = _NAME if at in (("state", "model"), ("state", "server")) else _HASH if at[:1] == ("state",) else _ID
        if value not in _WORDS and not form.fullmatch(value):
            raise ValueError(f"a result holds ids, counts and figures only: {'.'.join(at)}")
    elif not isinstance(value, int | float | None):
        raise TypeError(f"{'.'.join(at)}: {type(value).__name__}")


def write_result(path: Path, got: Mapping[str, Any]) -> Path:
    """Write ``got`` whole, or nothing if it holds any words."""
    only_figures(got)
    return _write(path, json.dumps(got, indent=1, allow_nan=False) + "\n")


def _write(path: Path, text: str) -> Path:
    """``text`` as the whole of ``path``, or the file as it was."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


__all__ = ["KEPT_DIR", "OUT_DIR", "Kept", "Material", "Model", "OtherState", "key_of", "only_figures",
           "result", "run", "state_of", "write_result"]
