"""Prompts that are written to a file for a model run elsewhere, and its answers read from one."""

import json

import pytest

from inforce import llm
from inforce.eval import handover as H

PROMPT = "# Do this\n\nThe common rules.\n\n## one\nRules for one.\n\n## two\nRules for two.\n"


@pytest.fixture
def prompt(tmp_path):
    path = tmp_path / "prompt.md"
    path.write_text(PROMPT, encoding="utf-8")
    return path


def items(*kinds: str) -> list[dict]:
    return [{"id": f"i{n}", "type": kind} for n, kind in enumerate(kinds)]


def test_a_prompt_holds_only_the_rules_its_items_need(prompt):
    text = H.render(prompt, items("two"))
    assert text.startswith("# Do this\n\nThe common rules.\n\n## two\nRules for two.\n\n")
    assert "Rules for one" not in text and "<<<ITEMS" in text
    both = H.render(prompt, items("two", "one"))
    assert both.index("Rules for one") < both.index("Rules for two")


def test_a_kind_without_rules_is_refused(prompt):
    with pytest.raises(ValueError, match="three"):
        H.render(prompt, items("one", "three"))


def test_the_items_are_split_into_calls_or_shared_out(prompt):
    def ids(prompts):
        return [[i for i in range(60) if f'"i{i}"' in p] for p in prompts]

    many = items(*["one"] * 30, *["two"] * 30)
    render = lambda part: H.render(prompt, part)
    assert ids(H.prompts(many, render)) == [list(range(25)), list(range(25, 50)), list(range(50, 60))]
    shared = ids(H.prompts(many, render, 2))
    assert [len(s) for s in shared] == [30, 30] and sorted(shared[0] + shared[1]) == list(range(60))
    assert all(sum(i < 30 for i in s) == 15 for s in shared)  # some of every kind in each
    assert len(H.prompts(many[:1], render, 3)) == 1
    assert H.prompts(many, render)[0].endswith(llm.INSTRUCTION)


def test_one_file_for_each_prompt(tmp_path):
    assert H.write(["a"], tmp_path / "new" / "t.md") == [tmp_path / "new" / "t.md"]
    paths = H.write(["a", "b"], tmp_path / "t.md")
    assert [(p.name, p.read_text()) for p in paths] == [("t-1.md", "a\n"), ("t-2.md", "b\n")]


@pytest.mark.parametrize(("text", "said"), [
    (None, "cannot be read"), ("{", "is not JSON"), ('{"id": "i0"}', "is not a JSON array")])
def test_a_file_that_holds_no_answers_is_named(tmp_path, text, said):
    path = tmp_path / "answers.json"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=f"answers.json {said}"):
        H.read(path)


def test_answers_are_matched_to_their_tasks():
    assert H.by_task([{"id": "b", "x": 1}, {"id": "a"}], {"a", "b", "c"}) == {
        "b": {"id": "b", "x": 1}, "a": {"id": "a"}}
    for bad, said in (([{"id": "z"}], "answer 1 has the id 'z'"), ([{"x": 1}], "the id None"),
                      (["b"], "the id None"), ([{"id": ["b"]}], "the id"),
                      ([{"id": "a"}, {"id": "a"}], "answered twice")):
        with pytest.raises(ValueError, match=said):
            H.by_task(json.loads(json.dumps(bad)), {"a", "b"})
