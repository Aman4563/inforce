"""The chunker: verbatim slices of Doc.text, at most max_tokens embedder tokens each.

Token counts use the active embedder's pinned tokenizer.json (config/browser.json embedder.role,
models.lock.json). CI fetches the pinned model files before pytest (ci.yml), so these tests run
against the real file and fail, rather than skip, if it is missing.
"""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12951

from __future__ import annotations

import dataclasses
import itertools
import json
import re
import shutil
from datetime import date
from pathlib import Path

import pytest

from inforce import models_lock
from inforce.index.chunker import (
    SENTENCE_END,
    breadcrumb,
    chunk_doc,
    count_tokens,
    embedder_role,
    load_tokenizer,
)
from inforce.ingest.rbi_pages import parse_page
from inforce.ingest.scope import MD_URL, PageTarget
from inforce.models import Chunk, Doc, Paragraph

ROOT = Path(__file__).resolve().parent.parent.parent
GOLDEN = ROOT / "tests" / "golden"
FIX = ROOT / "tests" / "fixtures" / "rbi"
NAMES = ["md12799", "md12938", "md12951", "md12957", "n13755", "n13778"]
MAX = 350
# Budgets above the longest heading run in the goldens (45 tokens, md12957), so every rule holds.
BUDGETS = [MAX, 150, 60]
# Budgets below it: headings themselves must be cut, so only the slice rules are asserted.
TINY = [8, 3]


@pytest.fixture(scope="module")
def tok():
    return load_tokenizer()


def golden(name: str) -> Doc:
    return Doc.from_dict(json.loads((GOLDEN / f"{name}.json").read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def long_doc() -> Doc:
    """md12958 (Acceptance of Public Deposits): definition (14)(ii) is 361 tokens."""
    target = PageTarget("rbi:md:12958", MD_URL.format(id=12958), "md_current", ["nbfc"])
    return parse_page((FIX / "md12958.html").read_text(encoding="utf-8"), target)


def paras_of(doc: Doc, c: Chunk):
    ids = set(c.para_ids)
    return [p for p in doc.paragraphs if p.para_id in ids]


def chunks_of(doc: Doc, para_id: str, chunks: list[Chunk]) -> list[Chunk]:
    return [c for c in chunks if para_id in c.para_ids]


def assert_slices(doc: Doc, chunks: list[Chunk], tok, max_tokens: int) -> None:
    text = doc.text
    assert chunks, doc.doc_id
    for k, c in enumerate(chunks, start=1):
        assert c.doc_id == doc.doc_id
        assert c.n == k
        assert c.chunk_id == f"{doc.doc_id}#{k:04d}"
        assert text[c.start : c.end] == c.text
        assert c.text and not c.text.isspace()
        assert c.tokens == count_tokens(tok, c.text)
        assert c.tokens <= max_tokens, (c.chunk_id, c.tokens)
        # para_ids are exactly the paragraphs the slice touches, in order
        touched = [p.para_id for p in doc.paragraphs if p.start < c.end and p.end > c.start]
        assert c.para_ids == touched


def assert_covered(doc: Doc, chunks: list[Chunk]) -> None:
    """Chunks are in order and do not overlap, and every character of Doc.text that is not
    whitespace is in exactly one chunk (nothing is dropped)."""
    text = doc.text
    for a, b in itertools.pairwise(chunks):
        assert a.end <= b.start, (a.chunk_id, b.chunk_id)
        assert text[a.end : b.start].isspace() or a.end == b.start
    seen = [0] * len(text)
    for c in chunks:
        for i in range(c.start, c.end):
            seen[i] += 1
    missing = [i for i, ch in enumerate(text) if not ch.isspace() and seen[i] != 1]
    assert missing == [], (doc.doc_id, [text[i - 10 : i + 10] for i in missing[:3]])


def ends_with_heading(doc: Doc, c: Chunk) -> bool:
    return paras_of(doc, c)[-1].kind == "heading"


def trailing_headings_start(doc: Doc) -> int | None:
    """Offset where the run of headings that ends the document starts (None if it ends with a
    paragraph that is not a heading)."""
    start = None
    for p in reversed(doc.paragraphs):
        if p.kind != "heading":
            break
        start = p.start
    return start


# ------------------------------------------------------------------ slices


@pytest.mark.parametrize("name", NAMES)
def test_chunks_are_slices(name, tok):
    doc = golden(name)
    chunks = chunk_doc(doc, tok)
    assert_slices(doc, chunks, tok, MAX)
    assert all(c.tokens <= 350 for c in chunks)
    assert_covered(doc, chunks)


@pytest.mark.parametrize("budget", BUDGETS[1:] + TINY)
@pytest.mark.parametrize("name", NAMES)
def test_chunks_are_slices_at_any_budget(name, budget, tok):
    """Small budgets force the split paths (sentence end, last space, the cut inside a word)
    on real text."""
    doc = golden(name)
    chunks = chunk_doc(doc, tok, max_tokens=budget)
    assert_slices(doc, chunks, tok, budget)
    assert_covered(doc, chunks)


def test_long_doc_is_sliced(long_doc, tok):
    for budget in BUDGETS + TINY:
        chunks = chunk_doc(long_doc, tok, max_tokens=budget)
        assert_slices(long_doc, chunks, tok, budget)
        assert_covered(long_doc, chunks)


def test_chunk_text_is_not_renormalised(tok):
    """md12938's table rows with an empty cell (" | (a) | ...", "(iii) | Investments | ") are
    not stable under normalize; chunk text keeps them exactly as Doc.text has them."""
    doc = golden("md12938")
    rows = [p for p in doc.paragraphs if p.kind == "table_row" and p.cells and not p.cells[0]]
    assert rows
    for budget in BUDGETS:
        chunks = chunk_doc(doc, tok, max_tokens=budget)
        for row in rows:
            assert any(row.text in c.text for c in chunks), (budget, row.text)


def test_chunk_round_trip(tok):
    for c in chunk_doc(golden("md12951"), tok, max_tokens=60):
        assert Chunk.from_dict(json.loads(json.dumps(c.to_dict()))) == c


def test_bad_budget(tok):
    with pytest.raises(ValueError):
        chunk_doc(golden("md12951"), tok, max_tokens=0)


# ------------------------------------------------------------------ splitting


@pytest.mark.parametrize("name", NAMES)
def test_paragraph_split_only_when_long(name, tok):
    """At 350 no golden paragraph is split (none is over 350 tokens): every chunk starts and
    ends on paragraph boundaries. At smaller budgets a paragraph is split only if it, with the
    headings that lead into it, is over the budget."""
    doc = golden(name)
    assert max(count_tokens(tok, p.text) for p in doc.paragraphs) <= MAX
    chunks = chunk_doc(doc, tok)
    starts = {p.start for p in doc.paragraphs}
    ends = {p.end for p in doc.paragraphs}
    for c in chunks:
        assert c.start in starts and c.end in ends, c.chunk_id
    for budget in BUDGETS[1:]:
        chunks = chunk_doc(doc, tok, max_tokens=budget)
        lead: list = []
        for p in doc.paragraphs:
            if p.kind == "heading":
                lead.append(p)
                continue
            if len(chunks_of(doc, p.para_id, chunks)) > 1:
                block = doc.text[(lead[0] if lead else p).start : p.end]
                assert count_tokens(tok, block) > budget, (budget, p.para_id)
            lead = []


def test_long_paragraph_splits_at_sentence_end(long_doc, tok):
    text = long_doc.text
    para = next(p for p in long_doc.paragraphs if p.number == "(ii)")
    assert count_tokens(tok, para.text) > MAX  # 361
    others = [p for p in long_doc.paragraphs if p is not para]
    assert all(count_tokens(tok, p.text) <= MAX for p in others)

    chunks = chunk_doc(long_doc, tok)
    pieces = chunks_of(long_doc, para.para_id, chunks)
    assert len(pieces) == 2
    first, second = pieces
    # the paragraph starts a chunk of its own: it does not fit after (i)
    assert first.start == para.start and first.para_ids == [para.para_id]
    # the cut is the last sentence end under the limit, "...under any Statute;"
    assert first.text.endswith("established by or under any Statute;")
    assert SENTENCE_END.match(text, first.end)
    assert second.text.startswith("or a cooperative society registered")
    assert text[first.end : second.start] == " "  # only the split whitespace is left out
    nxt = SENTENCE_END.search(text, first.end + 1, para.end)
    if nxt:  # the next sentence end would not fit
        assert count_tokens(tok, text[para.start : nxt.start()]) > MAX
    else:
        assert count_tokens(tok, text[para.start : para.end]) > MAX
    # no other paragraph is split; the second piece is packed with (iii)
    for p in others:
        assert len(chunks_of(long_doc, p.para_id, chunks)) == 1
    assert second.end == next(p for p in long_doc.paragraphs if p.number == "(iii)").end


def test_long_paragraph_falls_back_to_last_space(long_doc, tok):
    """At 100 tokens no sentence end of (14)(ii) is early enough: the cut is the last space
    that keeps the piece within the budget."""
    text = long_doc.text
    para = next(p for p in long_doc.paragraphs if p.number == "(ii)")
    first_end = SENTENCE_END.search(text, para.start, para.end)
    assert count_tokens(tok, text[para.start : first_end.start()]) > 100
    chunks = chunk_doc(long_doc, tok, max_tokens=100)
    first = chunks_of(long_doc, para.para_id, chunks)[0]
    assert first.start == para.start
    assert text[first.end].isspace() and not text[first.end - 1].isspace()
    nxt = re.compile(r"\s").search(text, first.end + 1)
    assert count_tokens(tok, text[first.start : nxt.start()]) > 100


def test_paragraph_number_is_not_a_sentence_end(tok):
    """"1. These Directions..." does not end a sentence at "1.": with its headings, md12951
    para 1 does not fit in 60 tokens, and the first piece holds more than the number."""
    doc = golden("md12951")
    p1 = next(p for p in doc.paragraphs if p.number == "1")
    chunks = chunk_doc(doc, tok, max_tokens=60)
    first = chunks_of(doc, p1.para_id, chunks)[0]
    body = doc.text[p1.start : first.end]
    assert body.startswith("1. These") and body != p1.text


# ------------------------------------------------------------------ headings


@pytest.mark.parametrize("budget", BUDGETS)
@pytest.mark.parametrize("name", NAMES)
def test_heading_never_last(name, budget, tok):
    doc = golden(name)
    for c in chunk_doc(doc, tok, max_tokens=budget):
        assert not ends_with_heading(doc, c), (budget, c.chunk_id, c.text[-60:])


def test_heading_never_last_long_doc(long_doc, tok):
    for budget in BUDGETS:
        for c in chunk_doc(long_doc, tok, max_tokens=budget):
            assert not ends_with_heading(long_doc, c), (budget, c.chunk_id)


def test_heading_moves_into_next_chunk(tok):
    """md12951 at 150 tokens: paras up to 2 fill 133 tokens. The "Chapter II" and "F. Issuance
    and Listing" headings would still fit, but para 26 would not, so both headings start the
    next chunk instead of ending this one."""
    doc = golden("md12951")
    chunks = chunk_doc(doc, tok, max_tokens=150)
    ch2 = next(p for p in doc.paragraphs if p.text.startswith("Chapter II"))
    sec_f = next(p for p in doc.paragraphs if p.text == "F. Issuance and Listing")
    p2 = next(p for p in doc.paragraphs if p.number == "2")
    p26 = next(p for p in doc.paragraphs if p.number == "26")
    # both headings would have fitted after para 2; para 26 would not
    assert count_tokens(tok, doc.text[: sec_f.end]) <= 150
    assert count_tokens(tok, doc.text[: p26.end]) > 150
    before = next(c for c in chunks if c.end == p2.end)
    after = chunks_of(doc, p26.para_id, chunks)[0]
    assert after.n == before.n + 1
    assert after.start == ch2.start
    assert after.text.startswith("Chapter II - General requirements for securitisation\n")


def test_headings_shrink_the_first_piece(tok):
    """md12951 at 60 tokens: the Directions' title, "Chapter I- Preliminary" and "A. Short
    title and commencement" (41 tokens) plus para 1 (30) are over the budget, though para 1
    alone is not. The headings stay with the start of para 1 and the rest follows."""
    doc = golden("md12951")
    p1 = next(p for p in doc.paragraphs if p.number == "1")
    title = doc.paragraphs[2]
    assert title.kind == "heading"
    assert count_tokens(tok, p1.text) <= 60
    assert count_tokens(tok, doc.text[title.start : p1.end]) > 60
    chunks = chunk_doc(doc, tok, max_tokens=60)
    pieces = chunks_of(doc, p1.para_id, chunks)
    assert len(pieces) == 2
    assert pieces[0].start == title.start
    assert pieces[0].end < p1.end and pieces[1].end >= p1.end


def test_heading_at_document_end_stays(tok):
    """A heading with nothing after it cannot move on: it stays at the end of the last chunk.
    This is the only chunk that may end with a heading. (md12951 cut after "F. Issuance and
    Listing".)"""
    full = golden("md12951")
    k = next(i for i, p in enumerate(full.paragraphs) if p.text == "F. Issuance and Listing")
    doc = dataclasses.replace(full, paragraphs=full.paragraphs[: k + 1])
    tail = trailing_headings_start(doc)
    assert tail is not None
    for budget in BUDGETS:
        chunks = chunk_doc(doc, tok, max_tokens=budget)
        assert_slices(doc, chunks, tok, budget)
        assert_covered(doc, chunks)
        assert chunks[-1].end == len(doc.text)
        for c in chunks[:-1]:
            assert not ends_with_heading(doc, c)
    # a document of headings only still yields its text
    title = full.paragraphs[2]
    assert title.kind == "heading"
    title = dataclasses.replace(title, start=0, end=len(title.text))
    only = dataclasses.replace(full, paragraphs=[title])
    chunks = chunk_doc(only, tok)
    assert [c.text for c in chunks] == [only.text]


# ------------------------------------------------------------------ breadcrumb


@pytest.mark.parametrize("name", NAMES)
def test_breadcrumb_not_in_text(name, tok):
    doc = golden(name)
    for budget in BUDGETS:
        for c in chunk_doc(doc, tok, max_tokens=budget):
            assert c.breadcrumb == breadcrumb(doc, c)
            assert c.breadcrumb not in c.text
            assert "›" not in c.text and "| issued " not in c.text
            assert c.text == doc.text[c.start : c.end]


def _chunk(doc: Doc, ordinals: list[int]) -> Chunk:
    paras = [p for p in doc.paragraphs if p.ordinal in ordinals]
    start, end = paras[0].start, paras[-1].end
    return Chunk(
        chunk_id=f"{doc.doc_id}#0001", doc_id=doc.doc_id, n=1,
        para_ids=[p.para_id for p in paras], text=doc.text[start:end], start=start, end=end,
        tokens=0, breadcrumb="",
    )


def test_breadcrumb_format():
    md12951 = golden("md12951")
    # "Chapter II" heading, "F. Issuance and Listing", 26, Explanation, 27
    assert breadcrumb(md12951, _chunk(md12951, [8, 9, 10, 11, 12])) == (
        "Reserve Bank of India (Non-Banking Financial Companies - Securitisation Transactions) "
        "Directions, 2025 (Updated as on July 01, 2026) › Chapter II - General requirements for "
        "securitisation › F. Issuance and Listing › para 26–27 | issued 28 Nov 2025 | "
        "updated 1 Jul 2026"
    )
    # one numbered paragraph: "para 26", not "para 26–26"
    assert breadcrumb(md12951, _chunk(md12951, [10, 11])).endswith(
        "› F. Issuance and Listing › para 26 | issued 28 Nov 2025 | updated 1 Jul 2026"
    )
    # a numbered heading counts: "1. Short Title and Commencement", 1.1, 1.2
    md12799 = golden("md12799")
    assert breadcrumb(md12799, _chunk(md12799, [12, 13, 14])) == (
        f"{md12799.title} › CHAPTER - I PRELIMINARY › 1. Short Title and Commencement › "
        "para 1–1.2 | issued 24 Mar 2025 | updated 11 Sep 2026"
    )
    # no chapter, no section, no numbered paragraph, never updated (version_date == issued)
    n13755 = golden("n13755")
    assert n13755.version_date == n13755.issued
    assert breadcrumb(n13755, _chunk(n13755, [1, 2])) == f"{n13755.title} | issued 23 Nov 2026"
    # numbers mix styles (and repeat across a document): the first and last numbered
    # paragraphs of 3, 4, (1), (2) and an unnumbered one are 3 and (2)
    assert breadcrumb(n13755, _chunk(n13755, [5, 6, 7, 8, 9])) == (
        f"{n13755.title} › para 3–(2) | issued 23 Nov 2026"
    )


def _placed(*places: tuple[str | None, str | None], heads: bool = False) -> tuple[Doc, Chunk]:
    """A made-up document with one line of text in each (chapter, section), and all of it as a
    chunk. ``heads``: a heading that names no section of the text stands before the last line."""
    paras, at = [], 0
    for i, (chapter, section) in enumerate(places, 1):
        last = heads and i == len(places)
        for kind, words in ([("heading", "A parent")] if last else []) + [("text", f"{i}. It is.")]:
            paras.append(Paragraph(
                f"rbi:md:1/{len(paras) + 1:04d}", "rbi:md:1", len(paras) + 1,
                f"{i}" if kind == "text" else None, chapter,
                section if kind == "text" else "A parent", kind, words, at, at + len(words)))
            at += len(words) + 1
    doc = dataclasses.replace(golden("md12951"), doc_id="rbi:md:1", title="T", paragraphs=paras)
    return doc, _chunk(doc, [p.ordinal for p in paras])


def _named(*places, **kw) -> str:
    return breadcrumb(*_placed(*places, **kw)).split(" › para ")[0]


def test_breadcrumb_names_every_section_of_the_passage():
    assert _named(("I", "A"), ("I", "B"), ("I", "B"), ("I", "C")) == "T › I › A; B; C"
    assert _named(("I", "C"), ("II", "A"), ("II", "B")) == "T › I › C; II › A; B"
    assert _named((None, "1"), (None, "2")) == "T › 1; 2"
    # a section of the same name in another chapter is another section
    assert _named(("I", "A"), ("II", "A")) == "T › I › A; II › A"
    # each once, where it first stands
    assert _named(("I", "A"), ("I", "B"), ("I", "A")) == "T › I › A; B"


def test_a_colon_at_the_end_of_a_name_is_dropped_before_the_next():
    assert _named((None, "10. Demand deposit:"), (None, "11. Period -"), (None, "12. Ceiling:")) == (
        "T › 10. Demand deposit; 11. Period; 12. Ceiling:")


def test_breadcrumb_of_text_that_is_under_no_section():
    assert _named((None, None), ("I", "A")) == "T › I › A"
    assert _named(("I", None), ("I", "A")) == "T › I › A"
    assert _named(("I", "A"), ("II", None)) == "T › I › A; II"
    assert _named((None, "Acronyms"), (None, None)) == "T › Acronyms"
    assert _named((None, None), (None, None)) == "T"


def test_a_heading_with_no_text_of_its_own_is_not_a_section_of_the_passage():
    """It stands in the text of the passage already."""
    assert _named(("I", "A"), ("I", "B"), heads=True) == "T › I › A; B"


def test_long_names_are_cut_when_there_are_many_but_none_is_left_out():
    names = [f"{x}. " + f"Duties of the {x} auditor in each branch, " * 4 for x in "ABCD"]
    got = _named(*[("Chapter I", n) for n in names])
    cut = got.removeprefix("T › Chapter I › ").split("; ")
    assert len(cut) == 4 and len(got) < 4 * 52 + 20
    for name, short in zip(names, cut, strict=True):
        assert short.endswith("…") and len(short) <= 51
        assert name.startswith(short[:-1]) and name[len(short) - 1] in " ,"  # at a word
    # one long name, or two short ones, stay whole
    assert _named(("I", names[0])) == f"T › I › {names[0]}"
    assert _named(("I", "A" * 100), ("I", "B")) == f"T › I › {'A' * 100}; B"


def test_the_long_name_of_a_single_section_is_cut_only_past_the_limit():
    name = "A. " + "Duties of the auditor in each branch, " * 7 + "always"  # 275
    assert _named(("I", name)) == f"T › I › {name}"
    longer = _named(("I", name + ", and at the head office too"))
    assert longer == "T › I › A. Duties of the auditor in each branch, Duties of…"
    assert _named((None, "A" * 301)) == f"T › {'A' * 50}…"  # no word to end at


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("budget", BUDGETS)
def test_no_section_with_text_is_missing(name, budget, tok):
    doc = golden(name)
    for c in chunk_doc(doc, tok, max_tokens=budget):
        for p in paras_of(doc, c):
            if p.kind != "heading":
                for x in (p.chapter, p.section):
                    assert x is None or x in c.breadcrumb or "…" in c.breadcrumb


def test_breadcrumb_dates_are_not_zero_padded():
    doc = dataclasses.replace(
        golden("md12951"), issued=date(2026, 9, 4), version_date=date(2026, 12, 1)
    )
    assert breadcrumb(doc, _chunk(doc, [1])).endswith("| issued 4 Sep 2026 | updated 1 Dec 2026")


# ------------------------------------------------------------------ tokenizer


def test_tokenizer_is_the_active_embedders(tok):
    assert embedder_role() == json.loads(
        (ROOT / "config" / "browser.json").read_text(encoding="utf-8")
    )["embedder"]["role"]
    assert tok.truncation is None and tok.padding is None
    # special tokens are not counted: [CLS] and [SEP] would add 2
    text = "Chapter II - General requirements for securitisation"
    assert count_tokens(tok, text) == len(tok.encode(text, add_special_tokens=True).ids) - 2


def test_tokenizer_counts_past_512(long_doc, tok):
    """The pinned tokenizer.json truncates at 512; the loader turns that off."""
    text = "\n".join(p.text for p in long_doc.paragraphs) * 3
    assert count_tokens(tok, text) > 512


def _copy_tokenizer(tmp_path: Path, role: str) -> tuple[dict, Path]:
    lock = models_lock.load_lock()
    src = models_lock.path(role, "tokenizer.json", lock=lock)
    dst = models_lock.path(role, "tokenizer.json", dest=tmp_path, lock=lock)
    dst.parent.mkdir(parents=True)
    shutil.copyfile(src, dst)
    return lock, dst


def test_tokenizer_refused_on_hash_mismatch(tmp_path):
    role = embedder_role()
    lock, dst = _copy_tokenizer(tmp_path, role)
    assert load_tokenizer(role, lock=lock, dest=tmp_path) is not None
    data = dst.read_bytes()
    dst.write_bytes(data.replace(b'"[UNK]"', b'"[UNX]"', 1))
    with pytest.raises(models_lock.ModelHashError):
        load_tokenizer(role, lock=lock, dest=tmp_path)


def test_tokenizer_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="inforce models fetch"):
        load_tokenizer(lock=models_lock.load_lock(), dest=tmp_path)


def test_tokenizer_role_from_config(tmp_path):
    cfg = json.loads((ROOT / "config" / "browser.json").read_text(encoding="utf-8"))
    other = "embedder" if cfg["embedder"]["role"] != "embedder" else "embedder_alt"
    cfg["embedder"]["role"] = other
    path = tmp_path / "browser.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    assert embedder_role(path) == other
    lock, _ = _copy_tokenizer(tmp_path / "models", other)
    assert load_tokenizer(lock=lock, dest=tmp_path / "models", config_path=path) is not None
    with pytest.raises(FileNotFoundError):  # only the other role's file is there
        load_tokenizer(lock=lock, dest=tmp_path / "models")


def test_tokenizer_with_truncation_is_refused(tok):
    from tokenizers import Tokenizer

    raw = Tokenizer.from_file(str(models_lock.path(embedder_role(), "tokenizer.json")))
    assert raw.truncation is not None  # the file as pinned
    with pytest.raises(ValueError, match="truncat"):
        chunk_doc(golden("md12951"), raw)
