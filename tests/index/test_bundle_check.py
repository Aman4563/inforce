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
    MAX_PER_PAGE,
    MAX_WORDS,
    MIN_PIECE,
    RUN,
    BundleError,
    Quote,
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
            if p.kind == "text" and 6 <= len(p.text[a:b].split()) <= 30:
                yield p, p.text[a:b]
                break


CUT_PAGE = max(DOCS.values(), key=lambda d: len(list(short_sentences(d))))
# the page is cut in the snapshot, so it is filled up to a length at which 5% leaves room
QDOC = dataclasses.replace(CUT_PAGE, paragraphs=[
    *CUT_PAGE.paragraphs, dataclasses.replace(
        CUT_PAGE.paragraphs[-1], para_id=f"{CUT_PAGE.doc_id}/9999", ordinal=9999,
        text=" ".join(["word"] * 5000))])
FULL = {**DOCS, QDOC.doc_id: QDOC}
OTHER = next(i for i in DOCS if i != QDOC.doc_id)
GOOD = [quote(p, s, n) for n, (p, s) in enumerate(short_sentences(CUT_PAGE))]

APART = GOOD[::2]  # with a paragraph between them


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
    check_quotes(APART[:MAX_PER_PAGE], FULL)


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
    filler = dataclasses.replace(para, para_id=f"{QDOC.doc_id}/9999")
    n = len(q.text.split())
    for total, ok in ((n * 20, True), (n * 20 - 1, False)):
        rest = total - len(para.text.split())
        doc = dataclasses.replace(QDOC, paragraphs=[
            para, dataclasses.replace(filler, text=" ".join(["word"] * rest))])
        if ok:
            check_quotes([q], {QDOC.doc_id: doc})
        else:
            refused([q], "words are quoted, over 5%", {QDOC.doc_id: doc})


def test_five_hundred_at_most(monkeypatch):
    assert bundle_check.MAX_QUOTES == 500
    monkeypatch.setattr(bundle_check, "MAX_QUOTES", 1)
    refused(GOOD[:2], "2 quotes, over 1")


def test_no_quote_twice():
    refused([GOOD[0], GOOD[0]], "one id")
    refused([GOOD[0], dataclasses.replace(GOOD[0], id="other")], "there twice")


def test_quotes_that_touch_or_overlap_are_one():
    a, b, c = ("Alpha beta gamma delta epsilon.", "Zeta eta theta iota kappa lambda.",
               "Omicron sigma upsilon omega.")
    text = f"{a} {b} {c} " + " ".join(["Word"] * 3000)
    p = dataclasses.replace(QDOC.paragraphs[0], text=text, start=0, end=len(text))
    docs = {QDOC.doc_id: dataclasses.replace(QDOC, paragraphs=[p])}
    check_quotes([quote(p, a, 1), quote(p, c, 3)], docs)
    refused([quote(p, a, 1), quote(p, b, 2)], "q1 and q2 overlap or touch", docs)
    refused([quote(p, c, 3), quote(p, b, 2)], "q2 and q3 overlap or touch", docs)
    head, tail = f"Zeta eta theta {CUT}", f"{CUT} iota kappa lambda."
    refused([quote(p, head, 1), quote(p, tail, 2)], "overlap or touch", docs)
    refused([quote(p, b, 1), quote(p, head, 2)], "overlap or touch", docs)
    check_quotes([quote(p, head, 1), quote(p, c, 2)], docs)


def test_the_end_of_one_paragraph_and_the_start_of_the_next_touch():
    para = QDOC.paragraphs[0]
    one = dataclasses.replace(para, text="Alpha beta gamma delta.", start=0, end=23)
    two = dataclasses.replace(para, text="(2) Epsilon zeta eta theta.", start=24, end=51,
                              para_id=f"{QDOC.doc_id}/0002", ordinal=2)
    far = dataclasses.replace(para, text=" ".join(["word"] * 500), start=52, end=2551,
                              para_id=f"{QDOC.doc_id}/0003", ordinal=3)
    doc = dataclasses.replace(QDOC, paragraphs=[one, two, far])
    refused([quote(one, one.text, 1), quote(two, two.text, 2)], "overlap or touch",
            {doc.doc_id: doc})


def test_words_are_counted_both_ways():
    """"and/or" is one word between spaces, and two."""
    para = QDOC.paragraphs[0]
    for joined, ok in ((20, True), (21, False)):
        text = " ".join(["either/or"] * joined) + "."
        p = dataclasses.replace(para, text=text, start=0, end=len(text))
        fill = dataclasses.replace(para, text=" ".join(["word"] * 2000), start=len(text) + 1,
                                   end=len(text) + 10_000, para_id=f"{QDOC.doc_id}/0002", ordinal=2)
        doc = dataclasses.replace(QDOC, paragraphs=[p, fill])
        if ok:
            check_quotes([quote(p, text)], {doc.doc_id: doc})
        else:
            refused([quote(p, text)], "42 words, over 40", {doc.doc_id: doc})


def test_a_file_of_another_form_is_refused(tmp_path):
    path = tmp_path / "quotes.json"
    row = GOOD[0].to_dict()
    path.write_text(json.dumps([row]))
    assert read_quotes(path) == [GOOD[0]]
    for bad in ({"quotes": []}, [{**row, "note": "x"}], [{"id": "q"}], [{**row, "text": 1}], ["x"]):
        path.write_text(json.dumps(bad))
        with pytest.raises(BundleError, match="every quote needs"):
            read_quotes(path)
