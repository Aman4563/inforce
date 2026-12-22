from __future__ import annotations

import dataclasses
import json
import re
from datetime import date
from pathlib import Path

import pytest
from selectolax.lexbor import LexborHTMLParser

from inforce.ingest.rbi_pages import has_contact, parse_page, parse_page_full
from inforce.ingest.scope import MD_URL, NT_URL, PageTarget
from inforce.textnorm import normalize

ROOT = Path(__file__).resolve().parent.parent.parent
FIX = ROOT / "tests" / "fixtures" / "rbi"
GOLDEN = ROOT / "tests" / "golden"
RAW = ROOT / "data" / "raw"

# md12799 (PSL) and n13778 (FEMA) are outside the lens, so select_pages never yields them;
# their targets are built by hand.
TARGETS = {
    "md12951": PageTarget("rbi:md:12951", MD_URL.format(id=12951), "md_current", ["nbfc"]),
    "md12957": PageTarget("rbi:md:12957", MD_URL.format(id=12957), "md_current", ["nbfc"]),
    "md12799": PageTarget("rbi:md:12799", MD_URL.format(id=12799), "md_current", []),
    "n13755": PageTarget("rbi:nt:13755", NT_URL.format(id=13755), "amendment", ["nbfc"]),
    "n13778": PageTarget("rbi:nt:13778", NT_URL.format(id=13778), "rss", []),
}
NAMES = list(TARGETS)


def read(name: str) -> str:
    return (FIX / f"{name}.html").read_text(encoding="utf-8")


def parse(name: str):
    return parse_page(read(name), TARGETS[name])


def golden(name: str) -> dict:
    return json.loads((GOLDEN / f"{name}.json").read_text(encoding="utf-8"))


def numbered(doc, number: str):
    hits = [p for p in doc.paragraphs if p.number == number]
    assert len(hits) == 1, (number, [p.text[:40] for p in hits])
    return hits[0]


# ------------------------------------------------------------------ goldens


@pytest.mark.parametrize("name", NAMES)
def test_golden_docs(name):
    assert parse(name).to_dict() == golden(name)


def test_securitisation_meta():
    doc = parse("md12951")
    assert doc.version_date == date(2026, 7, 1)
    assert doc.issued == date(2025, 11, 28)
    assert "RBI/DOR/2025-26/353" in doc.refs
    assert numbered(doc, "26").text == (
        "26. The minimum ticket size for issuance of securitisation notes shall be ₹1 crore."
    )


def test_amendment_meta():
    doc = parse("n13755")
    assert doc.effective == date(2027, 4, 1)
    assert doc.parent_ids == ["rbi:md:12951"]
    assert "RBI/2026-27/306" in doc.refs
    assert "DOR.STR.REC.258/21-04-177/2026-27" in doc.refs


def test_md12951_keeps_paras_26_and_27():
    doc = parse("md12951")
    p26, p27 = numbered(doc, "26"), numbered(doc, "27")
    for p in (p26, p27):
        assert p.chapter == "Chapter II - General requirements for securitisation"
        assert p.section == "F. Issuance and Listing"
        assert p.kind == "text"
    assert p27.text.startswith("27. The listing of securitisation notes")


def test_psl_both_spellings():
    doc = parse("md12799")
    cover = numbered(doc, "2")
    clause = numbered(doc, "1.2")
    assert "FIDD.CO.Plan.BC.5/04.09.01/2020-21" in cover.text
    assert "FIDD.CO. Plan.BC.5/04.09.01/2020-21" in clause.text
    assert cover.chapter is None
    assert clause.chapter == "CHAPTER - I PRELIMINARY"
    assert clause.section == "1. Short Title and Commencement"
    # the cover letter links the 2020 Directions twice: by title (with the ref) and as
    # "Master Directions on PSL dated September 04, 2020"
    assert [ln.target for ln in cover.links] == ["rbi:md:11959", "rbi:md:11959"]
    assert [ln.target for ln in clause.links] == ["rbi:md:11959"]


def test_credit_facilities_chapters():
    doc = parse("md12957")
    assert any(
        p.kind == "heading" and p.text == "Chapter III - Digital Lending" for p in doc.paragraphs
    )
    p112 = numbered(doc, "112")
    assert p112.chapter == "Chapter X - Repeal and other Provisions"
    assert p112.section == "A. Repeal and saving"
    assert doc.version_date == date(2026, 7, 15)  # "(updated as on ...)", lower case


def test_psl_dates():
    doc = parse("md12799")
    assert doc.issued == date(2025, 3, 24)  # first line of the right-aligned date block
    assert doc.version_date == date(2026, 9, 11)  # from the title's red span
    assert doc.effective == date(2025, 4, 1)


def test_table_rows_kept():
    doc = parse("md12799")
    rows = [p for p in doc.paragraphs if p.kind == "table_row"]
    assert len(rows) == 11  # the appendix header row and rows 1-10
    assert all(" | " in p.text for p in rows)
    assert rows[0].text == "Sr. # | Circular No. | Date | Subject"
    assert all(p.chapter == "Appendix List of Circulars Consolidated" for p in rows)
    assert rows[1].links[0].target == "rbi:nt:13698"


def test_cell_with_pipe_raises():
    html = read("md12799").replace(">Sr. #<", ">Sr. | #<")
    with pytest.raises(ValueError, match=r"\|"):
        parse_page(html, TARGETS["md12799"])


def test_list_markers_are_not_invented():
    doc = parse("n13778")
    items = [p for p in doc.paragraphs if p.text.startswith(("Non-resident Indians", "Individual"))]
    assert len(items) == 2
    assert all(p.number is None for p in items)


def test_quoted_substitution_has_no_number():
    doc = parse("n13755")
    quoted = [p for p in doc.paragraphs if p.text.startswith('"26.')]
    assert len(quoted) == 1 and quoted[0].number is None


# ------------------------------------------------------------------ structure


@pytest.mark.parametrize("name", NAMES)
def test_doc_text_and_offsets(name):
    doc = parse(name)
    assert doc.text == "\n".join(p.text for p in doc.paragraphs)
    for i, p in enumerate(doc.paragraphs, start=1):
        assert p.ordinal == i
        assert p.para_id == f"{doc.doc_id}/{i:04d}"
        assert p.doc_id == doc.doc_id
        assert doc.text[p.start : p.end] == p.text
        assert p.text and p.text == normalize(p.text)
        if p.kind == "table_row":
            assert all(cell for cell in p.text.split(" | "))


@pytest.mark.parametrize("name", NAMES)
def test_links(name):
    doc = parse(name)
    for p in doc.paragraphs:
        for ln in p.links:
            assert re.fullmatch(r"rbi:(md|nt):\d+", ln.target), ln
            assert p.text[ln.start : ln.end] == ln.text
            assert ln.text == ln.text.strip() and ln.text


def test_link_targets_by_page():
    n13755 = parse("n13755")
    assert [ln.target for p in n13755.paragraphs for ln in p.links] == ["rbi:md:12951"] * 2
    n13778 = parse("n13778")
    p5 = numbered(n13778, "5")
    assert [ln.target for ln in p5.links] == ["rbi:md:13779", "rbi:md:12765"]
    assert p5.links[1].text == (
        "Master Direction - Reserve Bank of India (Non-resident Investment in Debt "
        "Instruments) Directions, 2025 dated January 07, 2025"
    )
    # " Reserve Bank ... " carries spaces inside the anchor; the span is trimmed
    md12957 = parse("md12957")
    fn2 = next(p for p in md12957.paragraphs if p.text.startswith("2 Substituted"))
    assert fn2.links[0].target == "rbi:nt:13293"
    assert fn2.links[0].text.startswith("Reserve Bank of India")


def test_parent_ids_only_from_please_refer_to():
    assert parse("md12951").parent_ids == []
    assert parse("n13778").parent_ids == []  # its "Please refer to" paragraph is trimmed out


# ------------------------------------------------------------------ dropped text

DROPPED = {
    "md12951": {"contents": 37, "previous_versions": 1, "signature": 1, "contact": 0},
    "md12957": {"contents": 53, "previous_versions": 1, "signature": 1, "contact": 0},
    "md12799": {"contents": 5, "previous_versions": 0, "signature": 2, "contact": 0},
    "n13755": {"contents": 0, "previous_versions": 0, "signature": 1, "contact": 0},
    "n13778": {"contents": 0, "previous_versions": 0, "signature": 2, "contact": 0},
}

SIGNATURE = re.compile(r"^\([^()]+\) .*(Manager|Director|Governor)", re.IGNORECASE)


@pytest.mark.parametrize("name", NAMES)
def test_dropped_counts(name):
    assert parse_page_full(read(name), TARGETS[name]).dropped == DROPPED[name]


@pytest.mark.parametrize("name", NAMES)
def test_no_contact_details(name):
    for p in golden(name)["paragraphs"]:
        assert not has_contact(p["text"]), p["para_id"]
        assert not re.search(r"[\w.+-]+@[\w-]+\.\w", p["text"]), p["para_id"]
        assert not re.search(r"(?<!\d)\d{10}(?!\d)", p["text"]), p["para_id"]
        assert "yours faithfully" not in p["text"].lower()
        assert "yours sincerely" not in p["text"].lower()
        assert not SIGNATURE.match(p["text"]), p["para_id"]
        assert p["text"] not in ("Previous Versions", "Table of Contents", "INDEX")


def test_contact_predicate():
    # real md13590 text (para 45), and number shapes from the golden pages
    assert has_contact("furnished through e-mail ( fmgconbfc@rbi.org.in ) only")
    assert has_contact("call 0123456789 now")  # a bare 10-digit run
    assert has_contact("call 01234 56789 now")
    assert not has_contact("Total | 1280695 | 1288885 | 981 | 9171")
    assert not has_contact("DOR.STR.REC.272/21.04.177/2025-26")
    assert not has_contact("an aggregate sanctioned limit of ₹100 crore per borrower")
    assert not has_contact("@-circulars shall be repealed with effect from January 01, 2026")


def test_contact_paragraphs_dropped():
    target = PageTarget("rbi:md:13590", MD_URL.format(id=13590), "md_current", ["nbfc"])
    result = parse_page_full((FIX / "md13590.html").read_text(encoding="utf-8"), target)
    assert result.dropped["contact"] == 2  # paras 45 and 57 carry an e-mail address
    assert result.dropped["signature"] == 1  # bare "(Name) Chief General Manager" text
    texts = [p.text for p in result.doc.paragraphs]
    assert "Chapter VI - Reporting to Reserve Bank of India" in texts  # neighbours stay
    assert not any(t.startswith(("45.", "57.")) for t in texts)
    assert "@" not in result.doc.text


# ------------------------------------------------------------------ H1: text is in the source


def simple_region_text(html: str) -> str:
    """Independent extractor: lexbor text of the main region, no parser code.

    Scripts and styles are removed; a newline goes around each block element and <br> so
    that separate blocks never run together. Inline elements add nothing.
    """
    tree = LexborHTMLParser(html)
    region = (
        tree.css_first("div[role=main]") or tree.css_first("div.content_area") or tree.body
    )
    for node in region.css("script, style"):
        node.decompose()
    blocks = "br, p, div, li, ol, ul, td, th, tr, table, h1, h2, h3, h4, h5, h6, hr"
    for node in region.css(blocks):
        node.insert_before("\n")
        node.insert_after("\n")
    return normalize(region.text(deep=True, separator=""))


def assert_in_source(doc, html: str) -> None:
    source = simple_region_text(html)
    assert doc.title in source
    for p in doc.paragraphs:
        pieces = p.text.split(" | ") if p.kind == "table_row" else [p.text]
        for piece in pieces:
            assert piece in source, (p.para_id, piece[:80])


@pytest.mark.parametrize("name", NAMES + ["md13590"])
def test_paragraphs_in_source(name):
    html = read(name)
    if name == "md13590":
        target = PageTarget("rbi:md:13590", MD_URL.format(id=13590), "md_current", [])
    else:
        target = TARGETS[name]
    assert_in_source(parse_page(html, target), html)


@pytest.mark.parametrize(
    "alter",
    [
        lambda t: t.replace("₹1 crore", "₹2 crore"),  # an altered word
        lambda t: t.replace("ticket size", "ticketsize"),  # merged words
        lambda t: t.replace("minimum ", ""),  # a dropped word
        lambda t: t.replace("issuance", "issue"),  # a reworded word
    ],
)
def test_in_source_check_catches_altered_text(alter):
    # Not caught, by design: two adjacent blocks merged into one paragraph, because block
    # boundaries normalise to a single space. The goldens pin paragraph boundaries.
    html = read("md12951")
    doc = parse_page(html, TARGETS["md12951"])
    p26 = numbered(doc, "26")
    bad = dataclasses.replace(p26, text=alter(p26.text))
    altered = dataclasses.replace(
        doc, paragraphs=[bad if p is p26 else p for p in doc.paragraphs]
    )
    with pytest.raises(AssertionError):
        assert_in_source(altered, html)


def raw_pages() -> list[Path]:
    return sorted(RAW.glob("rbi_md_*.html")) + sorted(RAW.glob("rbi_nt_*.html"))


@pytest.mark.raw
def test_paragraphs_in_source_raw():
    pages = raw_pages()
    if not pages:
        pytest.skip("data/raw holds no document pages yet (the M2 full run is parked)")
    for path in pages:
        kind, ident = path.stem.split("_")[1:3]
        url = (MD_URL if kind == "md" else NT_URL).format(id=ident)
        html = path.read_text(encoding="utf-8", errors="replace")
        doc = parse_page(html, PageTarget(f"rbi:{kind}:{ident}", url, "md_current", []))
        assert_in_source(doc, html)
