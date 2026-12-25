"""What may be in the web app's files in RBI's words: the check of runs, and that of quotes.

All of RBI's words used here are read from the committed snapshot when the tests run."""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "pipeline"))

import pipeline_fixtures as px

from inforce.graph.clauses import sentences
from inforce.index import bundle_check
from inforce.index.bundle_check import (
    CUT,
    MAX_PARA_SHARE,
    MAX_PER_PAGE,
    MAX_WORDS,
    MIN_GAP,
    MIN_PIECE,
    RUN,
    BundleError,
    Quote,
    check_evaluation,
    check_quotes,
    check_words,
    copied,
    read_quotes,
    sha256,
    words,
)

SNAP = px.snapshot()
DOCS = {d.doc_id: d for d in SNAP.docs}
DOC = DOCS["rbi:md:12951"]
PARA = max((p for p in DOC.paragraphs if p.kind == "text"), key=lambda p: len(p.text))
PAGE = words(PARA.text)


def dump(value) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def fields_of(**files) -> set[str]:
    return {name for name, _, _ in copied(files, SNAP)}


# ------------------------------------------------------------------ runs of words


def test_eight_words_in_a_row_are_found_and_seven_are_not():
    assert RUN == 8
    for a in range(0, len(PAGE) - 8, 5):
        for n in (8, 7):
            files = {"graph.json": dump({"names": " ".join(PAGE[a : a + n])})}
            assert bool(copied(files, SNAP)) == (n == 8), PAGE[a : a + n]
    with pytest.raises(BundleError, match="graph.json.names"):
        check_words({"graph.json": dump({"names": PARA.text})}, SNAP)


@pytest.mark.parametrize("change", [
    str.upper, lambda s: " ".join(words(s)), lambda s: "_".join(words(s)),
    lambda s: s.replace(" ", " \n "), lambda s: " | ".join(words(s))])
def test_other_punctuation_or_capitals_hide_nothing(change):
    assert copied({"graph.json": dump({"names": change(PARA.text)})}, SNAP)


def test_a_text_cut_into_pieces_is_found():
    rows = [{"id": i, "w": w} for i, w in enumerate(PAGE[:20])]
    assert fields_of(**{"chunks.json": dump(rows)}) == {"chunks.json[].w"}
    assert fields_of(**{"chunks.json": dump(PAGE[:20])}) == {"chunks.json[]"}
    assert fields_of(**{"refs.json": dump({PARA.text[:300]: []})}) == {"refs.json{}"}


def test_binary_files_are_read_too():
    data = b"\x00\x01" + PARA.text.encode("utf-8") + b"\xff"
    assert fields_of(**{"dense.bin": data}) == {"dense.bin"}


def test_a_title_passes_only_as_the_title_of_its_own_document():
    title = DOC.title
    assert len(words(title)) > RUN
    row = {"id": DOC.doc_id, "title": title}
    assert not copied({"docs.json": dump([row])}, SNAP)
    assert copied({"docs.json": dump([{"id": "rbi:nt:13755", "title": title}])}, SNAP)
    assert copied({"docs.json": dump([{**row, "title": PARA.text}])}, SNAP)
    assert copied({"docs.json": dump([{"id": DOC.doc_id, "about": title}])}, SNAP)
    assert copied({"graph.json": dump([row])}, SNAP)


def test_a_reference_passes_and_a_sentence_in_its_place_does_not():
    assert not copied({"docs.json": dump([{"id": d.doc_id, "refs": d.refs} for d in SNAP.docs])},
                      SNAP)
    assert copied({"docs.json": dump([{"id": DOC.doc_id, "refs": [PARA.text]}])}, SNAP)
    assert copied({"stubs.json": dump([{"id": "x", "ref": PARA.text}])}, SNAP)


def test_the_id_of_a_document_known_by_its_number_passes_where_an_amendment_names_it():
    """Such an id is the number itself, which a page may print."""
    ref = "XYZ.AB.PD.No.A-99/12.34.056/2031-32"
    page = dataclasses.replace(SNAP.docs[0], title=f"A list that names {ref}")
    snap = dataclasses.replace(SNAP, docs=[page, *SNAP.docs[1:]])
    row = {"doc_id": f"rbi:ref:{ref}", "by": f"rbi:ref:{ref}"}
    assert not copied({"graph.json": dump({"document_amendments": [row]})}, snap)
    for field in row:
        text = {"document_amendments": [{**row, field: PARA.text}]}
        assert fields_of(**{"graph.json": dump(text)}) == {f"graph.json.document_amendments[].{field}"}


def test_lists_are_pages_too():
    title = max((t for x in SNAP.lists for t in x.row_titles), key=lambda t: len(words(t)))
    assert len(words(title)) > RUN
    assert copied({"stubs.json": dump([{"id": "x", "title": title}])}, SNAP)


def test_the_quotes_file_is_left_to_its_own_check():
    assert not copied({"quotes.json": dump([{"text": PARA.text}])}, SNAP)


# ------------------------------------------------------------------ quotes


def quote(para, text: str, n: int = 0, **change) -> Quote:
    q = Quote(f"q{n}", para.doc_id, para.para_id, sha256(para.text.encode("utf-8")), text)
    return dataclasses.replace(q, **change)


def short_sentences(doc):
    """The sentences of ``doc`` that may be quoted, one of each paragraph."""
    for p in doc.paragraphs:
        for a, b in sentences(p.text):
            if p.kind == "text" and p.text[a].isupper() and 6 <= len(p.text[a:b].split()) <= 30:
                yield p, p.text[a:b]
                break


def page_of(doc, texts):
    """``doc`` with a paragraph for each of ``texts``, placed as in a whole page."""
    paras, at = [], 0
    for n, text in enumerate(texts, 1):
        paras.append(dataclasses.replace(
            doc.paragraphs[0], para_id=f"{doc.doc_id}/{n:04d}", ordinal=n, kind="text", text=text,
            start=at, end=at + len(text)))
        at += len(text) + 1
    return dataclasses.replace(doc, paragraphs=paras)


def filler(n: int) -> str:
    return " ".join(["Word", *["word"] * (n - 1)]) + "." if n else ""


PICKED = [s for d in DOCS.values() for _, s in short_sentences(d)][:6]
# a page of them: each has more words before it, so that half its paragraph may be shown and the
# next quote is far off, and the page is long enough for 5%
QDOC = page_of(DOC, [*(f"{filler(40)} {s}" for s in PICKED), filler(5000)])
FULL = {**DOCS, QDOC.doc_id: QDOC}
OTHER = next(i for i in DOCS if i != QDOC.doc_id)
GOOD = [quote(p, s, n) for n, (p, s) in enumerate(zip(QDOC.paragraphs, PICKED, strict=False))]


def refused(quotes, match: str, docs=FULL) -> None:
    with pytest.raises(BundleError, match=match):
        check_quotes(quotes, docs)


def test_the_file_is_there_and_empty():
    assert read_quotes() == []
    check_quotes([], DOCS)


def test_whole_sentences_pass():
    assert len(GOOD) >= 4
    for q in GOOD[:4]:
        check_quotes([q], FULL)
    check_quotes(GOOD[:MAX_PER_PAGE], FULL)


def test_a_quote_must_be_exact():
    q = GOOD[0]
    refused([dataclasses.replace(q, text=q.text.swapcase())], "not in the paragraph")
    refused([dataclasses.replace(q, text=q.text.replace(" ", "  ", 1))], "not in the paragraph")
    refused([dataclasses.replace(q, text="too short")], "shorter than 12")
    refused([dataclasses.replace(q, para_id=f"{QDOC.doc_id}/9998")], "no paragraph")
    refused([dataclasses.replace(q, doc_id="rbi:md:1")], "no paragraph")
    refused([dataclasses.replace(q, doc_id=OTHER)], "no paragraph")
    refused([dataclasses.replace(q, para_sha256="0" * 64)], "no longer reads")


def test_a_cut_must_be_marked():
    q = max(GOOD, key=lambda q: len(q.text))
    own = q.text.split()
    assert len(own) >= 9
    head, tail = " ".join(own[:4]), " ".join(own[-4:])
    refused([dataclasses.replace(q, text=head)], "whole sentences")
    refused([dataclasses.replace(q, text=tail)], "whole sentences")
    refused([dataclasses.replace(q, text=f"{head} {tail}")], "not in the paragraph")
    for text in (f"{head} {CUT}", f"{CUT} {tail}", f"{head} {CUT} {tail}"):
        check_quotes([dataclasses.replace(q, text=text)], FULL)
    refused([dataclasses.replace(q, text=f"{tail} {CUT} {head}")], "in the paragraph")
    refused([dataclasses.replace(q, text=CUT)], "shorter than")


def test_a_cut_is_not_inside_a_word():
    q = GOOD[0]
    at = next(i for i in range(MIN_PIECE, len(q.text))
              if q.text[i - 1].isalpha() and q.text[i].isalpha())
    refused([dataclasses.replace(q, text=f"{q.text[:at]} {CUT}")], "whole sentences")


def test_forty_words_at_most():
    p = next(p for d in SNAP.docs for p in d.paragraphs if p.kind == "text" and any(
        len(p.text[a:b].split()) > MAX_WORDS for a, b in sentences(p.text)))
    a, b = next(s for s in sentences(p.text) if len(p.text[slice(*s)].split()) > MAX_WORDS)
    refused([quote(p, p.text[a:b])], f"over {MAX_WORDS}")


def test_three_for_a_page_whatever_its_id():
    refused(GOOD[:4], f"page {QDOC.rbi_id}: 4 quotes, over 3")
    old, new = QDOC.doc_id, f"rbi:xx:{QDOC.rbi_id}"
    twin = dataclasses.replace(QDOC, doc_id=new, paragraphs=[
        dataclasses.replace(p, doc_id=new, para_id=p.para_id.replace(old, new))
        for p in QDOC.paragraphs])
    split = [*GOOD[:2], *(dataclasses.replace(
        q, doc_id=new, para_id=q.para_id.replace(old, new)) for q in GOOD[2:4])]
    refused(split, f"page {QDOC.rbi_id}: 4 quotes", {**FULL, new: twin})
    refused([split[0], split[2]], "name both its ids", {**FULL, new: twin})


def test_five_percent_of_a_page_at_most():
    q = GOOD[0]
    para = next(p for p in QDOC.paragraphs if p.para_id == q.para_id)
    n = len(q.text.split())
    for total, ok in ((n * 20, True), (n * 20 - 1, False)):
        doc = page_of(QDOC, [para.text, filler(total - len(para.text.split()))])
        if ok:
            check_quotes([q], {QDOC.doc_id: doc})
        else:
            refused([q], "words are quoted, over 5%", {QDOC.doc_id: doc})


@pytest.mark.parametrize("text", ["Either/or " * 15 + "only.", "Alpha - " * 15 + "omega."],
                         ids=["more as runs of letters", "more between spaces"])
def test_the_five_percent_counts_both_ways(text):
    """Of 15 words counted one way, and 30 the other, only the second is over 5% of the page."""
    fewer, more = sorted((len(text.split()), len(words(text))))
    assert more >= 1.9 * fewer
    doc = page_of(QDOC, [f"{text} {filler(400)}"])
    assert fewer < 0.05 * (400 + fewer) and more > 0.05 * (400 + more)
    refused([quote(doc.paragraphs[0], text)], "words are quoted, over 5%", {doc.doc_id: doc})
    longer = page_of(QDOC, [f"{text} {filler(700)}"])
    check_quotes([quote(longer.paragraphs[0], text)], {doc.doc_id: longer})


def test_half_of_a_paragraph_at_most():
    assert MAX_PARA_SHARE == 0.5
    far = filler(3000)
    one = "Alpha beta gamma delta epsilon zeta."
    for rest, ok in ((6, True), (5, False)):
        doc = page_of(QDOC, [f"{one} {filler(rest)}", far])
        if ok:
            check_quotes([quote(doc.paragraphs[0], one)], {doc.doc_id: doc})
        else:
            refused([quote(doc.paragraphs[0], one)], "6 of the 11 words of .*/0001", {doc.doc_id: doc})
    # two quotes of one paragraph count together
    two = "Eta theta iota kappa " + "lambda " * 20 + "omega."
    one = "Alpha beta gamma delta " + "epsilon " * 20 + "zeta."
    doc = page_of(QDOC, [f"{one} {filler(MIN_GAP)} {two}", far])
    p = doc.paragraphs[0]
    check_quotes([quote(p, one, 1)], {doc.doc_id: doc})
    refused([quote(p, one, 1), quote(p, two, 2)], "over 50%", {doc.doc_id: doc})
    # and the share is counted both ways too
    slashed = "Either/or " * 5 + "one only."
    doc = page_of(QDOC, [f"{slashed} {filler(8)}", far])
    refused([quote(doc.paragraphs[0], slashed)], "12 of the 20 words", {doc.doc_id: doc})


def test_five_hundred_at_most(monkeypatch):
    assert bundle_check.MAX_QUOTES == 500
    monkeypatch.setattr(bundle_check, "MAX_QUOTES", 1)
    refused(GOOD[:2], "2 quotes, over 1")


def test_no_quote_twice():
    refused([GOOD[0], GOOD[0]], "one id")
    refused([GOOD[0], dataclasses.replace(GOOD[0], id="other")], "there twice")


A, B, C = ("Alpha beta gamma delta epsilon.", "Zeta eta theta iota kappa lambda.",
           "Omicron sigma upsilon omega.")


def test_quotes_that_overlap_or_touch_are_one():
    doc = page_of(QDOC, [f"{A} {B} {C} {filler(3000)}"])
    p, docs = doc.paragraphs[0], {doc.doc_id: doc}
    refused([quote(p, A, 1), quote(p, B, 2)], "q1 and q2 .*0 words between them, under 20", docs)
    refused([quote(p, C, 3), quote(p, B, 2)], "q2 and q3 ", docs)
    head, tail = f"Zeta eta theta {CUT}", f"{CUT} iota kappa lambda."
    refused([quote(p, head, 1), quote(p, tail, 2)], "q1 and q2 ", docs)
    refused([quote(p, B, 1), quote(p, head, 2)], "q1 and q2 overlap|q2 and q1 overlap", docs)


@pytest.mark.parametrize("between", [
    lambda n: [" ".join(filter(None, [A, filler(n), C, filler(3000)]))],  # in one paragraph
    lambda n: [f"{filler(9)} {A} {filler(n)}".strip(), f"{C} {filler(3000)}"],
    lambda n: [f"{filler(9)} {A}", *([filler(n)] if n else []), f"{C} {filler(3000)}"],
], ids=["one paragraph", "two paragraphs", "a paragraph between"])
def test_twenty_words_between_two_quotes(between):
    assert MIN_GAP == 20
    for n in (0, 1, 19, 20):
        doc = page_of(QDOC, between(n))
        one, two = (next(p for p in doc.paragraphs if t in p.text) for t in (A, C))
        quotes = [quote(one, A, 1), quote(two, C, 2)]
        if n == 20:
            check_quotes(quotes, {doc.doc_id: doc})
        else:
            refused(quotes, f"{n} words between them, under 20", {doc.doc_id: doc})


def test_numbers_and_short_words_do_not_keep_quotes_apart():
    doc = page_of(QDOC, [f"{A} {filler(19)} (2) It is so, as of 1 or 2. {C} {filler(3000)}"])
    p = doc.paragraphs[0]
    refused([quote(p, A, 1), quote(p, C, 2)], "19 words between them", {doc.doc_id: doc})


def test_words_are_counted_both_ways():
    """"and/or" is one word between spaces, and two."""
    for joined, ok in ((19, True), (20, False)):
        text = "Either/or " * joined + "one only."
        doc = page_of(QDOC, [f"{text} {filler(100)}", filler(2000)])
        if ok:
            check_quotes([quote(doc.paragraphs[0], text)], {doc.doc_id: doc})
        else:
            refused([quote(doc.paragraphs[0], text)], "42 words, over 40", {doc.doc_id: doc})


def test_a_file_of_another_form_is_refused(tmp_path):
    path = tmp_path / "quotes.json"
    row = GOOD[0].to_dict()
    path.write_text(json.dumps([row]))
    assert read_quotes(path) == [GOOD[0]]
    for bad in ({"quotes": []}, [{**row, "note": "x"}], [{"id": "q"}], [{**row, "text": 1}], ["x"]):
        path.write_text(json.dumps(bad))
        with pytest.raises(BundleError, match="every quote needs"):
            read_quotes(path)


# ------------------------------------------------------------------ the figures of an evaluation


MEASURED = {"questions": 32, "answer_first": 13, "answer_in_first_3": 20, "answer_in_first_8": 26,
            "mean_reciprocal_rank": 0.535}


def test_figures_pass():
    check_evaluation(MEASURED)
    check_evaluation({"questions": 1})
    check_evaluation({"questions": 1, "mean_reciprocal_rank": 1})
    check_evaluation({"questions": 1, "mean_reciprocal_rank": 0.0})


@pytest.mark.parametrize("value", [
    sorted(set(PAGE)), {"questions": 20, "words": sorted(set(PAGE))},
    {w: 1 for w in PAGE}, {**MEASURED, **{w: 0.5 for w in PAGE}},  # numbers, and words for keys
    {"questions": PAGE[0]}, {"questions": [1, 2]}, {"questions": {"a": 1}}, {"questions": None},
    {"questions": True}, {"questions": 20.0}, {"questions": 0}, {"questions": 10**6}, {},
    {"answer_first": 1}, {"questions": 5, "answer_first": 6}, {"questions": 5, "answer_first": -1},
    {"questions": 5, "answer_first": True},
    {**MEASURED, "mean_reciprocal_rank": 1.5}, {**MEASURED, "mean_reciprocal_rank": -0.1},
    {**MEASURED, "mean_reciprocal_rank": 0.12345678}, {**MEASURED, "mean_reciprocal_rank": False},
    {**MEASURED, "mean_reciprocal_rank": float("nan")},
    {**MEASURED, "mean_reciprocal_rank": float("inf")}, None, 3, "words", [MEASURED],
], ids=lambda v: repr(v)[:40])
def test_nothing_but_named_figures_passes(value):
    with pytest.raises(BundleError, match="evaluation"):
        check_evaluation(value)


def test_a_refusal_repeats_no_words():
    with pytest.raises(BundleError) as said:
        check_evaluation({"questions": 1, **{w: 1 for w in PAGE}})
    assert len(str(said.value)) < 300
