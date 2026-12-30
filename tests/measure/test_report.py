"""The report says what docs/evaluation.md lays down, in those words, and nothing that the result file
does not hold."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest
from fakes import System, found, material

from inforce.eval import public
from inforce.measure import invented
from inforce.measure import run as R
from inforce.measure.report import _p, read, render

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    """By part and by what the plain system and ours do."""
    tmp = tmp_path_factory.mktemp("results")
    items, _ = public.read_public(invented.write(tmp / "set")["items"], invented.snapshot())
    m, out = material(sorted(items, key=lambda it: it.id)), {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(R, "search", found)
        patch.setattr(R, "commit", lambda: "c" * 40)
        for part, plain, ours in (("test", "dead", "right"), ("test", "right", "right"),
                                  ("test", "dead", "silent"), ("dev", "dead", "right")):
            folder = tmp / f"{part}-{plain}-{ours}"
            out[part, plain, ours] = R.run(m, System(items, plain, ours), part, kept_dir=folder,
                                           out_dir=folder / "out", say=lambda _: None)
    return out


def text_of(results, *key):
    return render(read(results[key]))


def said_in_the_rule() -> str:
    return " ".join((ROOT / "docs" / "evaluation.md").read_text(encoding="utf-8").split())


COUNTED = "the plain system stated a rule that did not apply. Ours did on none, and by construction it cannot."
VERDICTS = {
    ("test", "dead", "right"): ["A difference is shown."],
    ("test", "right", "right"): [
        ("No difference is shown. With so few questions a smaller one could be missed, so this says neither that "
         "the graph helps nor that it does not.")],
    ("test", "dead", "silent"): ["No difference is claimed, because", "answered fewer than half of all these questions"],
}


@pytest.mark.parametrize("key", VERDICTS)
def test_the_verdict_is_in_the_words_laid_down_before(results, key):
    text = text_of(results, *key)
    for words in (COUNTED, *VERDICTS[key]):
        assert words in text and words in said_in_the_rule()
    for other in VERDICTS.keys() - {key}:
        assert not any(words in text for words in VERDICTS[other])


@pytest.mark.parametrize("key, breath", [
    (("test", "dead", "right"),
     (f"On 34 of these 34 questions {COUNTED} Of the 34 questions on which only plain did so, ours answered 34. "
      "A difference is shown. Of all 34, plain answered 34 and cited a needed paragraph on 0, ours answered 34 and "
      "cited one on 34.")),
    (("test", "right", "right"),
     (f"On 0 of these 34 questions {COUNTED} No difference is shown. With so few questions a smaller one could be "
      "missed, so this says neither that the graph helps nor that it does not. Of all 34, plain answered 34 and "
      "cited a needed paragraph on 34, ours answered 34 and cited one on 34.")),
    (("test", "dead", "silent"),
     (f"On 34 of these 34 questions {COUNTED} Of the 34 questions on which only plain did so, ours answered 0. "
      "No difference is claimed, because ours answered fewer than half of all these questions. Of all 34, plain "
      "answered 34 and cited a needed paragraph on 0, ours answered 0 and cited one on 0.")),
])
def test_what_is_printed_bold_says_how_much_each_side_answered(results, key, breath):
    """A system that says little states few wrong rules. So nobody can quote the verdict without it."""
    assert f"**Rehearsal: {breath}**\n" in text_of(results, *key)


def alone(**sides: tuple[int, int]) -> dict:
    """On how many questions only that side stated a rule that did not apply, and how many of them the other answered."""
    return {side: {"n": n, "answered": answered} for side, (n, answered) in sides.items()}


def test_the_other_way_round_and_two_silent_sides(results):
    got = copy.deepcopy(read(results["test", "dead", "right"]))
    got["main"].update(verdict="ours_worse", plain=0, ours=7, alone=alone(plain=(0, 0), ours=(7, 2)))
    round_ = "ours stated a rule that did not apply. The plain system did on none."
    assert (f"**Rehearsal: On 7 of these 34 questions {round_} Of the 7 questions on which only ours did so, plain "
            "answered 2. A difference is shown. Of all 34") in render(got)
    assert round_ in said_in_the_rule()
    got["main"].update(plain=1, alone=alone(plain=(0, 0), ours=(6, 6)))
    assert "The plain system did on 1. Of the 6 questions" in render(got)
    got["main"].update(verdict="too_few_answers", too_few_answers=["plain", "ours"], plain=3, ours=2,
                       alone=alone(plain=(0, 0), ours=(0, 0)))
    # it was not 0, so nothing is said of what cannot be
    assert ("On 3 of these 34 questions the plain system stated a rule that did not apply. Ours did on 2. No difference "
            "is claimed, because plain and ours answered fewer than half of all these questions. Of all 34") in render(got)
    # right behind the 6 that decide it, "half of them" would be half of those
    got["main"].update(too_few_answers=["plain"], plain=6, ours=0, alone=alone(plain=(6, 6), ours=(0, 0)))
    assert ("Of the 6 questions on which only plain did so, ours answered 6. No difference is claimed, because plain "
            "answered fewer than half of all these questions. Of all 34") in render(got)


def test_it_says_how_many_of_the_questions_that_decide_it_the_other_side_answered(results):
    got = copy.deepcopy(read(results["test", "dead", "right"]))
    got["main"].update(plain=6, alone=alone(plain=(6, 0), ours=(0, 0)))
    breath = "Of the 6 questions on which only plain did so, ours answered 0."
    assert f"by construction it cannot. {breath} A difference is shown." in render(got) and breath in said_in_the_rule()
    got["main"].update(plain=3, ours=4, alone=alone(plain=(1, 1), ours=(2, 0)))
    assert ("The plain system did on 3. Of the 1 question on which only plain did so, ours answered 1. Of the 2 questions "
            "on which only ours did so, plain answered 0. A difference is shown.") in render(got)


def test_nowhere_does_it_sound_as_if_a_rule_applied_less_often(results):
    """Which side did so "more often" can be read in that way. So the counts are said instead."""
    assert "more often" not in said_in_the_rule()
    assert not any("more often" in text_of(results, *key) for key in results)


def test_with_the_verdict_stand_the_questions_the_counts_the_interval_and_p(results):
    over = ("the 34 test questions that have an answer: 10 single facts, 6 values from a table, 6 on several "
            "rules, 6 on past dates, 6 traps. They stand in 30 groups that share no rule.")
    text = text_of(results, "test", "dead", "right")
    assert over in text and "Plain: 34 of 34. Ours: 0 of 34." in text
    assert "100 points (77 to 100), p below 0.0001" in text
    text = text_of(results, "test", "right", "right")
    assert over in text and "Plain: 0 of 34. Ours: 0 of 34." in text and "p = 1." in text
    assert "It takes at least 6 groups to 0 to show a difference." in text
    for key in results:
        if key[0] == "test":
            behind = text_of(results, *key).split("## The answers")[0]
            assert "cites a needed paragraph" in behind and "refuses although the pages hold" in behind
            assert "0 by construction" in behind


def test_beside_the_main_figure_stands_what_hangs_on_each_rule_of_the_count(results):
    got = copy.deepcopy(read(results["test", "dead", "right"]))
    got["main"]["beside"]["plain"] = {"word_for_word": 31, "nearly": 12, "nearly_trap": 16, "old_told": 13,
                                      "open_question": 14, "later_wording": 15}
    got["main"]["beside"]["ours"] = {"word_for_word": 1, "nearly": 2, "nearly_trap": 6, "old_told": 3,
                                     "open_question": 4, "later_wording": 5}
    behind = render(got).split("## The answers")[0]
    for row in ("| questions, if a rule had to say the same word for word | 31 | 1 |",
                "| claims let off because a rule says nearly the same | 12 | 2 |",
                "| claims on the paragraph marked as the trap that this would let off: they count as wrong | 16 | 6 |",
                "| questions on which its own words let such a claim off | 13 | 3 |",
                "| claims that rest on a rule in force with an open question | 14 | 4 |",
                "| claims that rest on a rule of which only a later wording is held | 15 | 5 |"):
        assert row in behind, row


@pytest.mark.parametrize("p, said", [
    (1, "p = 1"), (0.125, "p = 0.125"), (0.03125, "p = 0.031"), (0.0078125, "p = 0.0078"),
    (0.0001, "p = 0.0001"), (0.00005, "p below 0.0001"), (2 / 2**30, "p below 0.0001"),
])
def test_p_is_never_printed_as_nothing(p, said):
    assert _p(p) == said


def test_no_verdict_on_the_development_questions(results):
    text = text_of(results, "dev", "dead", "right")
    assert "development questions" in text and "is made on the test questions only" in text
    assert "They are picked from the test questions only" in text and "g-" not in text
    assert not any(w in text for w in ("of these 17", "difference", "p = ", "p below", "groups"))


def test_what_is_invented_is_called_so_at_the_top(results):
    for key in results:
        top = text_of(results, *key).split("\n##")[0]
        assert "invented pages and questions" in top and "say nothing of how good" in top
    # nor can the verdict be quoted alone as if it were one
    assert "**Rehearsal: On 34 of these 34" in text_of(results, "test", "dead", "right")
    assert "**Rehearsal: On 0 of these 34" in text_of(results, "test", "right", "right")
    got = {**read(results["test", "right", "right"]), "about": "rbi"}
    assert "invented" not in render(got) and "Rehearsal" not in render(got)


def test_past_dates_traps_and_the_others_have_tables_of_their_own_and_carry_no_claim(results):
    text = text_of(results, "test", "dead", "right")
    for title, want in (
        ("Past dates, 6 questions", ["6 of 6, 100% (54 to 100)\\*", "0 of 6, 0% (0 to 46)\\*", "+100 (8 to 100)\\*"]),
        ("Traps, 6 questions", ["6 of 6, 100% (54 to 100)\\*", "0 of 6, 0% (0 to 46)\\*", "+100 (8 to 100)\\*"]),
        ("The other 28 questions", ["28 of 28, 100% (88 to 100)\\*", "0 of 28, 0% (0 to 12)\\*",
                                    "+100 (75 to 100)\\*"])):
        assert text.count(f"### {title}") == 2  # the answers and the search
        table = text.split(f"### {title}")[1].split("\n###")[0]
        (row,) = [x for x in table.split("\n") if x.startswith("| states a rule that did not apply |")]
        assert [c.strip() for c in row.strip("|").split("|")][1:] == want
        assert "p =" not in table and "p below" not in table
    assert "None of these tables carries a claim." in text.split("## The answers")[1].split("###")[0]


def test_the_search_has_a_row_for_each_stage_and_what_it_adds(results):
    text = text_of(results, "test", "dead", "right").split("## The search")[1]
    for name in ("1. keywords", "2. vectors", "3. both, joined by rank", "4. reranker",
                 "5. issued by the date", "6. in force on the date"):
        assert text.count(f"| {name} |") == 3
    assert "less the row above" in text


def test_a_result_names_what_it_was_made_from(results):
    got = read(results["test", "dead", "right"])
    text = render(got)
    for value in got["state"].values():
        assert value in text
    assert "answered in 0 earlier states" in text


def test_nothing_but_the_result_is_read(results):
    """No id of a question but the examples', and no word of a page."""
    got = read(results["test", "dead", "right"])
    text = render(got)
    assert set(re.findall(r"g-[0-9a-f]{10}", text)) == {i for i in got["examples"].values() if i}
    assert "harbour" not in text.lower()


def test_a_file_that_is_no_result_is_refused(results, tmp_path):
    whole = json.loads(results["test", "right", "right"].read_text())
    for n, bad in enumerate(({}, {**whole, "tables": {}}, {**whole, "note": "Some words."}, [1])):
        path = tmp_path / f"{n}.json"
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            read(path)
