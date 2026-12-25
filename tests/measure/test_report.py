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
from inforce.measure.report import read, render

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


@pytest.mark.parametrize("key, sentence", [
    (("test", "dead", "right"), ("On these questions the plain system stated a rule that did not apply more "
                                "often than ours.")),
    (("test", "right", "right"), ("No difference was shown. With so few questions a smaller one could be "
                                 "missed, so this says neither that the graph helps nor that it does not.")),
])
def test_the_verdict_is_in_the_words_laid_down_before(results, key, sentence):
    text = text_of(results, *key)
    assert sentence in text and sentence in said_in_the_rule()
    others = {"more often than", "No difference was shown"} - {p for p in ("more often than", ("No difference "
              "was shown")) if p in sentence}
    assert not any(o in text for o in others)


def test_the_other_way_round(results):
    got = copy.deepcopy(read(results["test", "dead", "right"]))
    got["main"]["verdict"] = "ours_worse"
    assert "ours stated a rule that did not apply more often than the plain system." in render(got)


def test_with_the_verdict_stand_the_counts_the_interval_and_p(results):
    text = text_of(results, "test", "dead", "right")
    assert "Plain: 12 of 12. Ours: 0 of 12." in text
    assert "100 points (47 to 100)" in text and "p = 0.0005" in text
    text = text_of(results, "test", "right", "right")
    assert "Plain: 0 of 12. Ours: 0 of 12." in text and "p = 1" in text
    assert "It takes at least 6 to 0" in text  # more where questions share a rule
    for key in results:
        if key[0] == "test":
            behind = text_of(results, *key).split("## The answers")[0]
            assert "cites a needed paragraph" in behind and "refuses although the pages hold" in behind
            assert "0 by construction" in behind


def test_a_side_that_refuses_everything_is_marked(results):
    text = text_of(results, "test", "dead", "silent")
    assert "Ours refused everything, so no difference is claimed." in text
    assert "more often than" not in text and "refused everything" in said_in_the_rule()


def test_no_verdict_on_the_development_questions(results):
    text = text_of(results, "dev", "dead", "right")
    assert "development questions" in text and "is made on the test questions only" in text
    assert "They are picked from the test questions only" in text and "g-" not in text
    assert "more often than" not in text and "No difference" not in text and "p = " not in text


def test_what_is_invented_is_called_so_at_the_top(results):
    for key in results:
        top = text_of(results, *key).split("\n##")[0]
        assert "invented pages and questions" in top and "say nothing of how good" in top
    # nor can the verdict be quoted alone as if it were one
    assert "**Rehearsal: On these questions the plain" in text_of(results, "test", "dead", "right")
    assert "**Rehearsal: No difference" in text_of(results, "test", "right", "right")
    got = {**read(results["test", "right", "right"]), "about": "rbi"}
    assert "invented" not in render(got) and "Rehearsal" not in render(got)


def test_past_dates_and_traps_have_tables_of_their_own(results):
    text = text_of(results, "test", "dead", "right")
    assert text.count("### Past dates and traps, 12 questions") == 2  # the answers and the search
    assert text.count("### The other questions, 28") == 2
    first = text.split("### Past dates and traps, 12 questions")[1].split("###")[0]
    (row,) = [x for x in first.split("\n") if x.startswith("| states a rule that did not apply")]
    assert [c.strip() for c in row.strip("|").split("|")] == [
        "states a rule that did not apply", "12 of 12, 100% (74 to 100)\\*", "0 of 12, 0% (0 to 26)\\*",
        "+100 (47 to 100)\\*"]


def test_the_search_has_a_row_for_each_stage_and_what_it_adds(results):
    text = text_of(results, "test", "dead", "right").split("## The search")[1]
    for name in ("1. keywords", "2. vectors", "3. both, joined by rank", "4. reranker",
                 "5. issued by the date", "6. in force on the date"):
        assert text.count(f"| {name} |") == 2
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
