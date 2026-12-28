"""A result file as Markdown. The sentences on the main comparison are those of docs/evaluation.md,
written before there was a result."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from inforce.measure.compare import BESIDE
from inforce.measure.given import SIDES
from inforce.measure.run import ANSWER_FIGURES, SUMS, TABLES, only_figures
from inforce.measure.search import FIGURES, ROWS

KEYS = {"about", "part", "state", "memory", "test_runs_before", "main", "examples", "tables", "cost", "counts"}
NAMES = {"plain": "Plain", "ours": "Ours"}
SAID = {
    "plain_worse": "A difference is shown.", "ours_worse": "A difference is shown.",
    "not_shown": ("No difference is shown. With so few questions a smaller one could be missed, so this says "
                  "neither that the graph helps nor that it does not."),
    "too_few_answers": "No difference is claimed, because {} answered fewer than half of all these questions.",
}
TYPES = {"single_fact": "single facts", "table_lookup": "values from a table", "multi_hop": "on several rules",
         "in_force_temporal": "on past dates", "trap": "traps"}
CONSTRUCTION = ("Ours throws away what the graph has as not in force, and this figure counts by the same graph. "
                "So for ours it is 0 by construction: the comparison says how often the plain system goes "
                "wrong, if the graph is right.")
REHEARSAL = ("**A rehearsal on invented pages and questions.** The figures show that the code works. They say "
             "nothing of how good any system is.")
ANSWERS = {
    "did_not_apply": "states a rule that did not apply",
    "old_told": "states one, but its words let it off",
    "quotes_old": "quotes a paragraph that did not apply",
    "unknown": "the graph does not know the status",
    "trap": "falls for the trap",
    "cites": "cites a needed paragraph",
    "cites_all": "cites all of them",
    "leaves_out": "leaves out an exception",
    "refuses_rightly": "refuses, and the pages hold no answer",
    "refuses_wrongly": "refuses although the pages hold it",
}
HANGS_ON = {
    "word_for_word": "questions, if a rule had to say the same word for word",
    "nearly": "claims let off because a rule says nearly the same",
    "nearly_trap": "claims on the paragraph marked as the trap that this would let off: they count as wrong",
    "old_told": "questions on which its own words let such a claim off",
    "open_question": "claims that rest on a rule in force with an open question",
    "later_wording": "claims that rest on a rule of which only a later wording is held",
}
TOTALS = {
    "claims": "claims that stand", "dropped": "thrown away: the quote is not in the passage",
    "not_in_force": "thrown away: not in force", "bad_replies": "replies not in the form asked for",
    "exceptions": "exceptions that the code is sure of", "left_out": "of these not mentioned",
    "read": "passages read",
}
STAGES = {"keywords": "1. keywords", "vectors": "2. vectors", "both": "3. both, joined by rank",
          "reranker": "4. reranker", "issued_by": "5. issued by the date",
          "in_force": "6. in force on the date"}
FOUND = {"all_at_5": "all needed in the first 5", "all_at_10": "in the first 10", "first": "1/rank",
         "ndcg": "nDCG@10", "old_at_5": "a rule that did not apply in the first 5",
         "old_whole_at_5": "a passage with no rule that applied"}
MEANS = ("first", "ndcg")  # the others are shares of the questions
TITLES = {"past_dates": "Past dates, {} questions", "traps": "Traps, {} questions",
          "others": "The other {} questions"}
PARTS = {"dev": "development questions", "test": "test questions"}
PICKED = {"only_plain": "only plain states a rule that did not apply", "ours_worse": "ours does worse",
          "neither": "neither states one, and both cite a needed paragraph"}


def read(path: str | Path) -> dict[str, Any]:
    """The result in ``path``. ValueError if it is none, or holds any words."""
    got = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(got, dict) or got.keys() != KEYS or got["tables"].keys() != set(TABLES):
        raise ValueError(f"{path} is not the result of a measurement")
    only_figures(got)
    return got


def render(got: Mapping[str, Any]) -> str:
    lines = [f"# Plain search and answer against ours: {PARTS[got['part']]}", ""]
    if got["about"] == "invented":
        lines += [REHEARSAL, ""]
    lines += ["How each figure is counted, and where the code can be wrong: `docs/evaluation.md`.", "",
              "## The main comparison", "", *_main(got), "", "## The answers", "",
              ("Of the questions that a figure concerns, with 95% intervals. Behind them plain less ours, in "
               "points. None of these tables carries a claim."), ""]
    for name in TABLES:
        lines += _answers(name, got["tables"][name])
    lines += ["## The search", "", "Below each row but the first: less the row above.", ""]
    for name in TABLES:
        lines += _search(name, got["tables"][name])
    lines += [("\\* All these questions have the same value. A draw shows no spread there, so the exact "
              "interval stands instead."), "", "## Examples", ""]
    if got["examples"] is None:
        lines += ["They are picked from the test questions only."]
    else:
        lines += [f"- {PICKED[k]}: {f'`{i}`' if i else 'there is none'}" for k, i in got["examples"].items()]
    lines += ["", "## What it took", "", *_cost(got), "", "## What it was made from", ""]
    lines += [f"- {k.replace('_', ' ')}: `{v}`" for k, v in got["state"].items()]
    lines += [f"- test questions had been answered in {got['test_runs_before']} earlier states"]
    return "\n".join(lines) + "\n"


def _main(got: Mapping[str, Any]) -> list[str]:
    main = got["main"]
    if main is None:
        return ["It is made on the test questions only. These are the development questions."]
    if main["verdict"] == "no_questions":
        return ["None of these questions has an answer on the pages, so there is nothing to compare."]
    n, groups, least = main["n"], main["groups"], main["least_to_show"]
    answered, cited = main["answered"], main["cited"]
    said = [_counted(main), *_alone(main), SAID[main["verdict"]].format(" and ".join(main["too_few_answers"])),
            (f"Of all {n}, plain answered {answered['plain']} and cited a needed paragraph on {cited['plain']}, "
             f"ours answered {answered['ours']} and cited one on {cited['ours']}.")]
    out = [f"**{'Rehearsal: ' if got['about'] == 'invented' else ''}{' '.join(said)}**", ""]
    takes = (f"It takes at least {least} groups to 0 to show a difference." if least else
             f"No outcome on {groups} groups could show a difference.")
    kinds = ", ".join(f"{main['types'][t]} {name}" for t, name in TYPES.items() if t in main["types"])
    out += [(f"- These questions are the {n} test questions that have an answer: {kinds}. They stand in {groups} "
             "groups that share no rule."),
            (f"- States a rule that did not apply. Plain: {main['plain']} of {n}. Ours: {main['ours']} of {n}. "
             f"Difference: {_points(main['difference'])}, {_p(main['p'])}. {takes}")]
    for key, name in (("cites", "cites a needed paragraph"),
                      ("refused_wrongly", "refuses although the pages hold the answer")):
        both = "; ".join(f"{NAMES[s].lower()} {_share(main[key][s])}" for s in SIDES)
        out += [f"- How often each {name}: {both}."]
    out += ["", "| beside the main figure | Plain | Ours |", "|---|---|---|"]
    out += [f"| {HANGS_ON[k]} | {main['beside']['plain'][k]} | {main['beside']['ours'][k]} |" for k in BESIDE]
    return [*out, "", CONSTRUCTION]


def _counted(main: Mapping[str, Any]) -> str:
    """On how many questions each side stated a rule that did not apply, first the one with more of them."""
    plain, ours, n = main["plain"], main["ours"], main["n"]
    if ours > plain:
        return (f"On {ours} of these {n} questions ours stated a rule that did not apply. The plain system did on "
                f"{plain or 'none'}.")
    return (f"On {plain} of these {n} questions the plain system stated a rule that did not apply. Ours did on "
            f"{ours or 'none, and by construction it cannot'}.")


def _alone(main: Mapping[str, Any]) -> list[str]:
    """How many of the questions that decide it the other side answered. It could be silent on just those."""
    return [f"Of the {got['n']} question{'s' * (got['n'] > 1)} on which only {side} did so, {other} answered "
            f"{got['answered']}." for side, other in (("plain", "ours"), ("ours", "plain"))
            if (got := main["alone"][side])["n"]]


def _answers(name: str, table: Mapping[str, Any]) -> list[str]:
    out = [f"### {TITLES[name].format(table['questions'])}", "", "| | Plain | Ours | Plain less ours |",
           "|---|---|---|---|"]
    for f in ANSWER_FIGURES:
        own = [table["answers"][k][f] for k in (*SIDES, "difference")]
        if own[0]["n"]:
            out += [f"| {ANSWERS[f]} | {_share(own[0])} | {_share(own[1])} | {_signed(own[2])} |"]
    out += ["", "| in all | Plain | Ours |", "|---|---|---|"]
    out += [f"| {TOTALS[k]} | {table['sums']['plain'][k]} | {table['sums']['ours'][k]} |" for k in SUMS]
    return [*out, ""]


def _search(name: str, table: Mapping[str, Any]) -> list[str]:
    out = [f"### {TITLES[name].format(table['questions'])}", "",
           f"| | {' | '.join(FOUND[f] for f in FIGURES)} |", "|---" * (len(FIGURES) + 1) + "|"]
    for row in ROWS:
        own, less = table["search"][row]["figures"], table["search"][row]["less_above"]
        out += [f"| {STAGES[row]} | " + " | ".join(
            (_mean if f in MEANS else _share)(own[f]) for f in FIGURES) + " |"]
        if less:
            out += ["| less the row above | " + " | ".join(
                (_signed_mean if f in MEANS else _signed)(less[f]) for f in FIGURES) + " |"]
    return [*out, ""]


def _cost(got: Mapping[str, Any]) -> list[str]:
    out = ["| | Plain | Ours |", "|---|---|---|"]
    cost = got["cost"]
    for key, name in (("answers", "answers"), ("calls", "calls of the model"),
                      ("seconds_median", "seconds for an answer, median"), ("seconds_max", "the longest"),
                      ("tokens_in_max", "tokens read in a call, most"), ("tokens_out_max", "written, most")):
        out += [f"| {name} | {cost['plain'][key]:g} | {cost['ours'][key]:g} |"]
    return [*out, "", f"The model took {got['memory'] / 1e9:.1f} GB with its context, by what its server says."]


def _star(s: Mapping[str, Any]) -> str:
    return "\\*" if s["exact"] else ""


def _pct(x: float) -> str:
    return f"{100 * x:.0f}".replace("-0", "0") if round(100 * x) == 0 else f"{100 * x:.0f}"


def _share(s: Mapping[str, Any]) -> str:
    if not s["n"]:
        return "none"
    return (f"{round(s['value'] * s['n'])} of {s['n']}, {_pct(s['value'])}% ({_pct(s['lo'])} to "
            f"{_pct(s['hi'])}){_star(s)}")


def _signed(s: Mapping[str, Any]) -> str:
    if not s["n"]:
        return "none"
    sign = "+" if round(100 * s["value"]) > 0 else ""
    return f"{sign}{_pct(s['value'])} ({_pct(s['lo'])} to {_pct(s['hi'])}){_star(s)}"


def _points(s: Mapping[str, Any]) -> str:
    return f"{_pct(s['value'])} points ({_pct(s['lo'])} to {_pct(s['hi'])})"


def _mean(s: Mapping[str, Any]) -> str:
    return f"{s['value']:.2f} ({s['lo']:.2f} to {s['hi']:.2f}){_star(s)}" if s["n"] else "none"


def _signed_mean(s: Mapping[str, Any]) -> str:
    return f"{s['value']:+.2f} ({s['lo']:.2f} to {s['hi']:.2f}){_star(s)}" if s["n"] else "none"


def _p(p: float) -> str:
    if p < 0.0001:
        return "p below 0.0001"
    return "p = " + (f"{p:.4f}" if p < 0.01 else f"{p:.3f}".rstrip("0").rstrip("."))


__all__ = ["read", "render"]
