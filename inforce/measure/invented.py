"""Invented pages and questions, to rehearse a measurement and to test it.

Nothing here is a rule of anybody's. A "Harbour Board" regulates twelve trades. For each there are
Directions of 2016 and of 2024, which replaced them. Most figures changed in between, some rules stayed
word for word. In three trades a notice of 2025 puts other words in the place of one paragraph, and in
two the Directions of 2027 are issued and not yet in force. Provisos, a rule that names another by its
number and a table are there as well.

The questions are of the six types of the real set, as many of each as it holds. ``write`` puts them
down as if an owner had accepted them, with seals and places, and exports the public file. So they are
read, drawn into two parts and checked by the same code as real ones. What comes out of a run on them
says how the code works and how long it takes, and nothing of how good any system is.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path

from inforce.eval import public
from inforce.eval.files import write_records
from inforce.eval.gold import QUOTAS, Citation, GoldItem, make_id
from inforce.graph.edges import make_edge
from inforce.graph.status import Graph
from inforce.models import Doc, Edge, Evidence, Paragraph
from inforce.store import Snapshot

NOW = date(2026, 6, 1)
OLD_FROM, NEW_FROM = date(2016, 4, 1), date(2024, 1, 1)
CHANGED_FROM, NEXT_FROM = date(2025, 7, 1), date(2027, 1, 1)
PAST = (date(2019, 5, 3), date(2021, 11, 15), date(2023, 2, 28))


@dataclass(frozen=True)
class Trade:
    """The words of one trade. ``old`` and ``new`` are its figures: the fee, how long records are kept
    (months), how often the gear is inspected (months), how soon a complaint is answered (days) and
    the cover for harm to persons (lakh)."""

    name: str
    unit: str
    units: str
    paper: str
    record: str
    event: str
    gear: str
    mishap: str
    skill: str
    old: tuple[int, int, int, int, int]
    new: tuple[int, int, int, int, int]
    amended: str | None = None  # the rule that the notice of 2025 changes
    next: bool = False  # Directions of 2027 are issued


TRADES = (
    Trade("Ferry Services", "ferry", "ferries", "sailing licence", "passenger list", "sailing",
          "life jackets", "collision", "rescue from the water", (300, 18, 6, 21, 10),
          (500, 30, 4, 15, 25), amended="complaint"),
    Trade("Towage", "tug", "tugs", "towing permit", "towing log", "tow", "towing hooks", "broken line",
          "the handling of lines", (450, 12, 9, 28, 15), (800, 24, 5, 12, 40), next=True),
    Trade("Cargo Cranes", "quay crane", "quay cranes", "lifting certificate", "load book", "lift",
          "wire ropes", "dropped load", "signals between crane and quay", (700, 20, 8, 25, 20),
          (950, 36, 3, 10, 35)),
    Trade("Cold Stores", "cold store", "cold stores", "storage licence", "temperature record",
          "delivery", "cooling plant", "failure of the cooling", "the safe use of ammonia",
          (1200, 15, 12, 30, 12), (1600, 27, 7, 14, 30), amended="fee"),
    Trade("Pilotage", "pilot boat", "pilot boats", "pilotage licence", "pilot's log", "boarding",
          "boarding ladders", "fall from a ladder", "work at night", (550, 22, 10, 18, 18),
          (650, 40, 6, 9, 50)),
    Trade("Bunkering", "bunker barge", "bunker barges", "fuelling permit", "fuel receipt", "fuelling",
          "fuel hoses", "spill of oil", "the containment of oil", (900, 16, 7, 24, 45),
          (1400, 28, 2, 8, 90)),
    Trade("Diving Work", "diving team", "diving teams", "diving permit", "dive sheet", "dive",
          "air tanks", "injury under water", "first aid for divers", (250, 26, 5, 20, 8),
          (420, 48, 1, 11, 28), amended="record"),
    Trade("Waste Collection", "waste barge", "waste barges", "carrier's licence", "waste note",
          "collection", "covers", "loss of waste", "the sorting of waste", (350, 14, 11, 35, 5),
          (380, 25, 8, 16, 14)),
    Trade("Fish Markets", "market stall", "market stalls", "stall licence", "catch slip", "auction",
          "scales", "sale of spoilt fish", "food hygiene", (100, 10, 24, 27, 2), (175, 19, 13, 13, 7)),
    Trade("Water Taxis", "water taxi", "water taxis", "taxi badge", "trip sheet", "trip",
          "fire extinguishers", "grounding", "boat handling", (150, 11, 14, 22, 6),
          (225, 21, 9, 6, 17), next=True),
    Trade("Dredging", "dredger", "dredgers", "dredging permit", "soil record", "shift", "suction pumps",
          "damage to a cable", "the reading of depth charts", (2000, 32, 15, 40, 60),
          (2600, 60, 11, 20, 110)),
    Trade("Boatyards", "slipway", "slipways", "slipway licence", "repair book", "launch", "winches",
          "runaway boat", "work under a hull", (600, 17, 16, 33, 9), (720, 33, 10, 17, 22)),
)
SIZES = ("Up to 10 m", "Above 10 m and up to 25 m", "Above 25 m")


def _figure(n: int) -> str:
    return f"₹{n:,}"


def _article(word: str) -> str:
    return f"an {word}" if word[0] in "aeio" else f"a {word}"


def _rules(t: Trade, figures: tuple[int, int, int, int, int], n: int) -> Iterator[tuple[str, str]]:
    """The lines of one book of rules, each with a name by which a question finds it. "#" begins a
    heading, "|" a row of a table. ``n`` is the place of the trade: the wording differs between them."""
    fee, months, often, days, cover = figures
    yield "", "# Licence"
    yield "apply", (
        f"1. No person shall run {_article(t.unit)} for hire within the harbour without a {t.paper}. "
        f"Whoever wants one shall apply to the Board not later than {20 + 5 * n} days before the first "
        f"{t.event}, shall name the {t.unit} and the person who answers for it, and shall add a drawing "
        "that shows its length, its draught and the place where it lies when it is not in use.")
    yield "fee", (
        f"2. The fee for a {t.paper} shall be {_figure(fee)} for each {t.unit} and each year. It shall "
        "be paid together with the application. The Board does not give it back if it refuses the "
        f"application or if the {t.unit} is sold before the year has ended.")
    yield "lasts", (
        f"3. A {t.paper} shall be good for {2 + n % 4} years and may be renewed as often as its holder "
        f"asks for it. The holder shall ask for the renewal {30 + 3 * n} days before the end at the latest, "
        f"and shall not run the {t.unit} between the end of one {t.paper} and the beginning of the next.")
    yield "late", (
        f"Provided that a holder who has had no {t.mishap} in the two years before may ask for the renewal "
        "up to the last day.")
    yield "", "# Records and reports"
    yield "record", (
        f"4. The holder shall keep the {t.record} of every {t.event} for at least {months} months, in ink "
        "or in a file that nobody can change afterwards, and shall show it to an officer of the Board who "
        f"asks for it. Where a {t.unit} changes hands, the {t.record} goes to the new holder with it.")
    yield "report", (
        f"5. The holder shall report every {t.mishap} to the Board within {6 + 2 * n} hours, with the place, "
        "the time and the names of those concerned. A report by telephone is enough at first, if one in "
        "writing follows on the next working day.")
    yield "", "# Safety"
    yield "gear", (
        f"6. The {t.gear} of a {t.unit} shall be inspected every {often} months by a person whom the Board "
        f"has approved for the {t.gear}. The day and the outcome shall be written into the book of the "
        f"{t.unit}, and what is found to be worn shall be replaced before the next {t.event}.")
    yield "small", (
        f"7. Paragraph 6 shall not apply to {_article(t.unit)} that has been laid up since the last inspection "
        "and is sealed by the Board.")
    yield "training", (
        f"8. Whoever works on {_article(t.unit)} shall have had at least {12 + 4 * n} hours of training in "
        f"{t.skill}. The holder shall keep the proof of it for as long as the person is employed, and shall "
        "see to it that the training is repeated every fifth year.")
    yield "", "# Deposit, cover and complaints"
    yield "deposit", f"9. The deposit for {_article(t.unit)} shall be as follows:"
    yield "", "|Length|Deposit|Notice (days)"
    for k, size in enumerate(SIZES):
        yield f"deposit{k}", f"|{size}|{_figure((k + 2) * (fee + 50 * n))}|{7 * (k + 1)}"
    yield "cover", (
        f"10. The holder shall be insured for at least ₹{cover} lakh against harm to persons and for "
        f"₹{2 * cover + n} lakh against harm to goods, for the whole time for which the {t.paper} is good.")
    yield "complaint", (
        f"11. The holder shall answer a complaint about {_article(t.event)} within {days} days of the day on which "
        "it is made. The answer shall say what was found and what will be done, and shall name the officer "
        "of the Board to whom the person can turn who is not content with it.")


def _doc(doc_id: str, title: str, issued: date, effective: date, lines: list[str]) -> Doc:
    paras, at, chapter = [], 0, None
    for n, line in enumerate(lines, 1):
        kind = {"#": "heading", "|": "table_row"}.get(line[0], "text")
        cells = line[1:].split("|") if kind == "table_row" else []
        text = " | ".join(cells) if cells else line.lstrip("# ")
        chapter = text if kind == "heading" else chapter
        number, dot, _ = text.partition(". ")
        paras.append(Paragraph(
            para_id=f"{doc_id}/{n:04d}", doc_id=doc_id, ordinal=n,
            number=number if dot and number.isdigit() else None, chapter=chapter, section=None,
            kind=kind, text=text, start=at, end=at + len(text), cells=cells))
        at += len(text) + 1
    return Doc(doc_id=doc_id, kind=doc_id.split(":")[1], rbi_id=int(doc_id.rsplit(":", 1)[1]), refs=[],
               title=title, issued=issued, effective=effective, version_date=issued, entity_types=[],
               listed_status="current", parent_ids=[], paragraphs=paras)


def _edge(kind: str, src: str, dst: str, day: date, quote: str) -> Edge:
    return make_edge(kind, src, dst, effective=day, observed=day, audience=None, provenance="explicit",
                     evidence=Evidence(src.split("/")[0], quote), extractor="constructed", verified=True)


class _World:
    """The pages, their graph, and where each rule of each trade stands: ``at[trade, book, rule]``."""

    def __init__(self) -> None:
        docs: list[Doc] = []
        edges: list[Edge] = []
        effects: dict[str, dict[str, str]] = {}
        self.at: dict[tuple[int, str, str], str] = {}
        for n, t in enumerate(TRADES):
            # each its own number: a page can be listed under both kinds with the same one
            new_id, old_id = f"rbi:md:{100 + n}", f"rbi:nt:{300 + n}"
            books = [("old", old_id, 2016, OLD_FROM, t.old), ("new", new_id, 2024, NEW_FROM, t.new)]
            if t.next:
                figures = tuple(3 * x // 2 + 1 for x in t.new)
                books.append(("next", f"rbi:md:{200 + n}", 2027, NEXT_FROM, figures))
            for book, doc_id, year, day, figures in books:
                lines = [*_rules(t, figures, n)]
                issued = date(2026, 5, 4) if book == "next" else day
                docs.append(_doc(doc_id, f"Harbour Board ({t.name}) Directions, {year}", issued, day,
                                 [text for _, text in lines]))
                self.at |= {(n, book, name): f"{doc_id}/{k:04d}"
                            for k, (name, _) in enumerate(lines, 1) if name}
            edges.append(_edge("SUPERSEDES", new_id, old_id, NEW_FROM, "Licence"))
            if t.next:
                edges.append(_edge("SUPERSEDES", f"rbi:md:{200 + n}", new_id, NEXT_FROM, "Licence"))
            if t.amended:
                by, place = f"rbi:nt:{200 + n}", self.at[n, "new", t.amended]
                figures = tuple(x + 3 * (k + 1) for k, x in enumerate(t.new))
                words = dict(_rules(t, figures, n))[t.amended]
                clause = f"Paragraph {words.split('.')[0]} shall be substituted by the following, namely:"
                docs.append(_doc(by, f"Harbour Board ({t.name}) Amendment Directions, 2025",
                                 date(2025, 6, 10), CHANGED_FROM, [clause, words]))
                edges.append(_edge("AMENDS", f"{by}/0001", place, CHANGED_FROM, clause))
                # the graph reads what a clause does only for Directions that it knows
                effects[edges[-1].edge_id] = {place: "replaced"}
                self.at[n, "now", t.amended] = f"{by}/0002"
        self.snap = Snapshot(docs=docs, edges=edges)
        self.graph = Graph(self.snap, effects=effects)

    def rule(self, n: int, name: str) -> str:
        """Where the rule stands that applies on ``NOW``."""
        return self.at.get((n, "now", name)) or self.at[n, "new", name]

    def cite(self, para_id: str, name: str) -> Citation:
        """The clause of a rule that answers. The rest of its words are the same in every trade."""
        text = self.snap.para(para_id).text
        first, behind = _CLAUSE.get(name, ("", ""))
        start = text.index(first)
        end = text.index(behind, start) if behind else len(text)
        return Citation(para_id.split("/")[0], text[start:end])


# where the clause that answers begins, and what stands behind it
_CLAUSE = {
    "apply": ("not later than", ", shall name"), "fee": ("The fee", ". It shall"),
    "lasts": ("A ", " and may be"), "record": ("The holder", ", in ink"),
    "report": ("The holder", ", with the"), "gear": ("The ", " by a person"),
    "small": ("Paragraph 6", " that has been"), "training": ("Whoever", ". The holder"),
    "cover": ("insured", " and for"), "complaint": ("answer a", " of the day"),
}


@cache
def _world() -> _World:
    return _World()


def snapshot() -> Snapshot:
    return _world().snap


def graph() -> Graph:
    return _world().graph


# what is asked of a rule now and of a past date, and the form of the answer
_ASKED = {
    "fee": ("What does a {paper} cost per year?", "What did a {paper} cost per year on {day}?", "₹{}"),
    "record": ("For how many months do holders hold on to a {record}?",
               "For how many months did holders hold on to a {record} on {day}?", "{} months"),
    "gear": ("How often do the {gear} of {units} have to be checked?",
             "How often did the {gear} of {units} have to be checked on {day}?", "every {} months"),
    "complaint": ("How many days does a holder have to deal with a complaint about {an_event}?",
                  "How many days did a holder have to deal with a complaint about {an_event} on {day}?",
                  "{} days"),
    "cover": ("How much cover for harm to persons goes with a {paper}?",
              "How much cover for harm to persons went with a {paper} on {day}?", "₹{} lakh"),
}
_FACTS = (
    ("apply", "How early must someone apply who wants to run {units}?", "In good time before the first {event}."),
    ("lasts", "How many years is a {paper} good for?", "A few years, and it can be renewed."),
    ("report", "How soon must the Board hear of {a_mishap}?", "Within hours."),
    ("training", "How much training does a person need who works on {units}?", "Some hours, on {skill}."),
)
_NOWHERE = ("What is the fine for running {units} without a {paper}?",
            "In which colour do {units} have to be painted?",
            "May a holder lend a {paper} to a relative?")


def _questions() -> Iterator[GoldItem]:
    """More than enough of each type, in a fixed order."""
    w = _world()

    def ask(kind: str, text: str, answer: str, needed: list[tuple[str, str]], as_of: date = NOW,
            trap: tuple[str, str] | None = None) -> GoldItem:
        return GoldItem(
            id=make_id(text), question=text, type=kind, as_of=as_of, entity=None, answer=answer,
            citations=[w.cite(*p) for p in needed], trap_source=w.cite(*trap) if trap else None,
            provenance={"source": "owner", "source_ref": "invented", "generator": None, "prechecks": {},
                        "checker": "owner", "checked_on": NOW.isoformat(), "minutes": 1.0,
                        "recheck": None})

    for n, t in enumerate(TRADES):
        words = {k: getattr(t, k) for k in ("unit", "units", "paper", "record", "event", "gear", "skill")}
        words |= {"an_event": _article(t.event), "a_mishap": _article(t.mishap)}
        for k in (n % 4, (n + 1) % 4):
            rule, text, said = _FACTS[k]
            yield ask("single_fact", text.format(**words), said.format(**words), [(w.rule(n, rule), rule)])
        size = SIZES[n % 3]
        yield ask("table_lookup", f"What deposit is asked for {_article(t.unit)} with a length of "
                  f"{(8, 18, 40)[n % 3]} m?", "The one for its length in the table.",
                  [(w.rule(n, f"deposit{SIZES.index(size)}"), "")])
        yield ask("multi_hop", f"Who checks the {t.gear} of {t.units}, and when is no check needed?",
                  f"An approved person; none while the {t.unit} is laid up and sealed.",
                  [(w.rule(n, rule), rule) for rule in ("gear", "small")])
        asked = [r for r in _ASKED if r != t.amended]
        rule = t.amended or asked[n % len(asked)]
        now, _, form = _ASKED[rule]
        # the trap is the wording before the last change
        here, older = w.rule(n, rule), w.at[n, "new" if t.amended else "old", rule]
        yield ask("trap", now.format(**words), form.format(_figure_in(w.cite(here, rule))),
                  [(here, rule)], trap=(older, rule))
        rule = asked[(n + 2) % len(asked)]
        _, past, form = _ASKED[rule]
        day, here = PAST[n % 3], w.at[n, "old", rule]
        yield ask("in_force_temporal", past.format(**words, day=f"{day.day} {day:%B} {day.year}"),
                  form.format(_figure_in(w.cite(here, rule))), [(here, rule)], as_of=day)
        yield ask("unanswerable", _NOWHERE[n % 3].format(**words), "The pages do not say.", [])


def _figure_in(c: Citation) -> str:
    return next(x for x in c.quote.replace("₹", "").split() if x.replace(",", "").isdigit())


def questions(each: int | None = None) -> list[GoldItem]:
    """``QUOTAS`` of each type, or at most ``each``."""
    room = Counter({k: min(q, each or q) for k, q in QUOTAS.items()})
    out = []
    for it in _questions():
        if room[it.type]:
            room[it.type] -= 1
            out.append(it)
    return out


def write(folder: str | Path, each: int | None = None) -> dict[str, Path]:
    """The owner's files and the public one for the invented questions, in ``folder``."""
    paths = {name: Path(folder) / f"{name}.jsonl" for name in ("items", "accepted", "rejected")}
    docs = {d.doc_id: d for d in snapshot().docs}
    write_records(paths["accepted"], [public.pinned(it, docs).to_dict() for it in questions(each)])
    write_records(paths["rejected"], [])
    paths["items"].unlink(missing_ok=True)
    public.export(paths["accepted"], paths["rejected"], paths["items"], snapshot(), graph())
    return paths


__all__ = ["NOW", "TRADES", "graph", "questions", "snapshot", "write"]
