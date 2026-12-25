# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=10567
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12945
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12951
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12952
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12957
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=13751
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13755&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13778&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=7203&Mode=0

from __future__ import annotations

import dataclasses
import json
import re
from datetime import date
from pathlib import Path

import pytest
from selectolax.lexbor import LexborHTMLParser

from inforce.ingest import rbi_pages
from inforce.ingest.rbi_pages import (
    UnreadPage,
    effective_date,
    has_contact,
    paragraph_number,
    parse_date,
    parse_page,
    parse_page_full,
)
from inforce.ingest.scope import MD_URL, NT_URL, PageTarget
from inforce.textnorm import normalize

ROOT = Path(__file__).resolve().parent.parent.parent
FIX = ROOT / "tests" / "fixtures" / "rbi"
GOLDEN = ROOT / "tests" / "golden"
RAW = ROOT / "data" / "raw"

# md12799 (PSL), md12938 (Primary Dealers) and n13778 (FEMA) are outside the lens, so
# select_pages never yields them; their targets are built by hand.
TARGETS = {
    "md12951": PageTarget("rbi:md:12951", MD_URL.format(id=12951), "md_current", ["nbfc"]),
    "md12957": PageTarget("rbi:md:12957", MD_URL.format(id=12957), "md_current", ["nbfc"]),
    "md12799": PageTarget("rbi:md:12799", MD_URL.format(id=12799), "md_current", []),
    "md12938": PageTarget("rbi:md:12938", MD_URL.format(id=12938), "md_current", []),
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


MD12938 = TARGETS["md12938"]


def test_empty_cells_keep_their_column():
    # md12938's risk weights: "(iii) Investments" heads a group whose items sit one column
    # in, under a blank cell. Dropping the blank cell would put "(a)" under "Nature of
    # asset/item" and the weight under the wrong heading.
    doc = parse_page(read("md12938"), MD12938)
    rows = [p for p in doc.paragraphs if p.kind == "table_row"]
    head = next(p for p in rows if p.text.startswith("(iii)"))
    assert head.cells == ["(iii)", "Investments", ""]
    assert head.text == "(iii) | Investments | "
    item = next(p for p in rows if "Government securities" in p.text)
    assert item.cells[:2] == ["", "(a)"] and item.cells[3] == "0" and len(item.cells) == 4
    assert item.text == " | ".join(item.cells)
    assert item.text.startswith(" | (a) | Government securities")
    for p in rows:
        assert p.text == " | ".join(p.cells)


def test_link_offsets_after_a_blank_cell():
    # md12799's appendix row 1 with its "1" emptied: the link in the next cell keeps its span
    html = read("md12799").replace(
        '<td width="64" align="center" valign="top">1</td>',
        '<td width="64" align="center" valign="top"> </td>',
    )
    doc = parse_page(html, TARGETS["md12799"])
    row = [p for p in doc.paragraphs if p.kind == "table_row"][1]
    assert row.cells[0] == ""
    assert row.text.startswith(" | FIDD.CO.PSD.BC.No.10/04.09.001/2026-27 | ")
    (ln,) = row.links
    assert ln.target == "rbi:nt:13698"
    assert row.text[ln.start : ln.end] == ln.text == "FIDD.CO.PSD.BC.No.10/04.09.001/2026-27"


FORMULA = "as per the following formula:"


def test_image_is_marked_not_lost():
    # md12938 para 48: the formula is an image in its own <div>, after "... formula:". It
    # has no text; the paragraph it follows records where it stood.
    result = parse_page_full(read("md12938"), MD12938)
    assert result.dropped["image"] == 1
    before = next(p for p in result.doc.paragraphs if p.text.endswith(FORMULA))
    assert before.images == [len(before.text)]
    assert "jpg" not in result.doc.text
    assert sum(len(p.images) for p in result.doc.paragraphs) == 1


def test_image_positions_inside_text_and_cells():
    html = read("md12938")
    html = html.replace("<p>H = haircut", '<p>H <img src="a.jpg">= haircut', 1)
    html = html.replace(">Fixed Deposits,", '><img src="b.jpg">Fixed Deposits,', 1)
    html = html.replace("<p>(J P Sharma)", '<p><img src="sign.jpg">(J P Sharma)', 1)
    result = parse_page_full(html, MD12938)
    assert result.dropped["image"] == 4  # the formula, two here, and one in the signature
    doc = result.doc
    h = next(p for p in doc.paragraphs if p.text == "H = haircut")
    assert h.images == [2]  # before "="
    row = next(p for p in doc.paragraphs if "Fixed Deposits" in p.text)
    assert row.images == [row.text.index("Fixed Deposits")]
    # the signature image goes with the dropped signature
    assert sum(len(p.images) for p in doc.paragraphs) == 3
    assert all(p.images == [] for p in doc.paragraphs if p.text.startswith("(J P"))


FOOTNOTED_TABLE = (
    "<table>"
    "<tr><td>Nature of asset/item</td><td>Percentage weight</td></tr>"
    '<tr><td>Cash<sup><a href="#F1">1</a></sup></td><td>0</td></tr>'
    '<tr><td>Call money<sup><a href="#FN2">2</a></sup></td><td>20</td></tr>'
    '<tr><td>Bonds<sup><a href="#FT3">3</a></sup></td><td>100</td></tr>'
    '<tr><td>Shares<sup><a href="#FM4">4</a></sup></td><td>@</td></tr>'
    "</table>"
)


def test_footnoted_table_is_not_contents():
    # Four of five rows link to an anchor on the page, but the anchors are footnotes
    # (#F1, #FN2, #FT3, #FM4: the four shapes the research pages use), not headings.
    html = read("md12938").replace("<p>48. Formula", FOOTNOTED_TABLE + "<p>48. Formula", 1)
    result = parse_page_full(html, MD12938)
    assert result.dropped["contents"] == 14  # the real contents table only
    texts = [p.text for p in result.doc.paragraphs]
    assert "Cash1 | 0" in texts and "Shares4 | @" in texts
    assert_in_source(result, html)


def test_footnote_marks_are_recorded():
    # md12957 para 31 was deleted: "31.<sup><a href="#F3">3</a></sup>[*****]". The text keeps
    # the mark; its span is recorded, so the number is 31, not "31.3".
    doc = parse("md12957")
    p31 = numbered(doc, "31")
    assert p31.text == "31.3[*****]"
    assert [(f.start, f.end, f.text) for f in p31.footnotes] == [(3, 4, "3")]
    # a footnote's own label is a mark too, and gives no number
    fn2 = next(p for p in doc.paragraphs if p.text.startswith("2 Substituted"))
    assert (fn2.footnotes[0].start, fn2.footnotes[0].text) == (0, "2")
    assert fn2.number is None
    # an ordinal suffix is not a mark
    assert all(f.text.isdigit() or f.text in "*#@$" for p in doc.paragraphs for f in p.footnotes)


def test_paragraph_number_skips_footnote_marks():
    assert paragraph_number("31.3[*****]", [(3, 4)]) == "31"
    assert paragraph_number("6.24 For the purpose", [(3, 4)]) == "6.2"
    assert paragraph_number("31.3[*****]") is None  # no number is made up without the mark
    assert paragraph_number("1 Inserted with effect from", [(0, 1)]) is None
    assert paragraph_number("(ii)3 The provisions", [(4, 5)]) == "(ii)"


def test_effective_is_the_first_commencement_clause():
    # Real sentences from the research pages. The literal "first dated match" rule would
    # take a sub-provision's date for all three Master Directions.
    md12945 = [
        "2. These Directions shall come into force with immediate effect.",
        (
            "Note: As regards NFB credit limits, the bank shall be guided by the Reserve Bank "
            "of India (Non-Banking Financial Companies - Credit Facilities) Directions, 2025, "
            "as amended from time to time. These Directions shall come into force from April "
            "1, 2026, or from any earlier date as decided by an NBFC as per its internal "
            'policy ("effective date").'
        ),
    ]
    md12952 = [
        (
            "2. These Directions shall come into effect on the day it is placed on the "
            "official website of the Reserve Bank of India of India."
        ),
        (
            "Provided that, the Directions under Part B shall come into force from January 1, "
            "2026, or from any earlier date as decided by a NBFC as per its internal policy "
            '("effective date").'
        ),
    ]
    md13751 = [
        (
            "3. The Directions shall come into effect on the day they are placed on the "
            "official website of the RBI for Large1 and Medium2 non-bank PSOs. For small "
            "non-bank PSOs3, the directions shall come into effect from April 01, 2028."
        )
    ]
    n13755 = ["3. The Amendment Directions shall come into effect from April 01, 2027."]
    assert effective_date(md12945) is None
    assert effective_date(md12952) is None
    assert effective_date(md13751) is None
    assert effective_date(n13755) == date(2027, 4, 1)
    assert effective_date(["no commencement clause"]) is None
    # nt:12300, md:12616; and a scope sentence that is no commencement
    assert effective_date(["(b) These Directions shall be effective from July 01, 2022."]
                          ) == date(2022, 7, 1)
    assert effective_date(["These Directions shall be applicable from April 01, 2024."]
                          ) == date(2024, 4, 1)
    assert effective_date(["These Directions shall be applicable to every NBFC.",
                           "They shall come into force from July 1, 2026."]) == date(2026, 7, 1)


def test_a_rule_a_firm_may_adopt_sooner_begins_on_the_day_it_binds_everyone():
    either = "The {} Directions shall be {} when a lender takes up the Sample Norms or from May 1, 2031, whichever is {}."
    assert effective_date([either.format("Sample", "applicable", "earlier")]) == date(2031, 5, 1)
    assert effective_date([either.format("Sample", "effective", "earlier")]) == date(2031, 5, 1)
    # the later of the two depends on the firm, so the clause gives no day
    assert effective_date([either.format("Sample", "applicable", "later")]) is None
    # a day in another sentence is not the end of this one
    other = "The Directions shall be applicable when a lender takes them up. Forms may be sent now or from {}."
    assert effective_date([other.format("May 1, 2031, whichever is earlier")]) is None


def test_table_caption_is_kept():
    # md12799's appendix table carries no <caption>; give it the heading text as one
    html = read("md12799").replace(
        '<tr class="head">    <td width="6%" align="center">Sr. #',
        '<caption>List of Circulars Consolidated</caption>'
        '<tr class="head">    <td width="6%" align="center">Sr. #',
    )
    doc = parse_page(html, TARGETS["md12799"])
    texts = [p.text for p in doc.paragraphs]
    i = texts.index("Sr. # | Circular No. | Date | Subject")
    assert texts[i - 1] == "List of Circulars Consolidated"
    assert doc.paragraphs[i - 1].kind == "text"


def test_list_markers_are_not_invented():
    doc = parse("n13778")
    (item,) = [p for p in doc.paragraphs if p.text.startswith("Non-resident Indians")]
    assert item.number is None


def test_quoted_substitution_has_no_number():
    doc = parse("n13755")
    quoted = [p for p in doc.paragraphs if p.text.startswith('"27.')]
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
        assert p.text
        if p.kind == "table_row":
            # empty cells keep their column, so the row text may hold "|  |" or end in " "
            assert p.text == " | ".join(p.cells)
            assert any(p.cells)
            assert all(cell == normalize(cell) and "|" not in cell for cell in p.cells)
        else:
            assert p.text == normalize(p.text)
            assert p.cells == []


@pytest.mark.parametrize("name", NAMES)
def test_links(name):
    html = read(name)
    doc = parse_page(html, TARGETS[name])
    anchors = page_anchors(html)
    seen = 0
    for p in doc.paragraphs:
        for ln in p.links:
            assert re.fullmatch(r"rbi:(md|nt):\d+", ln.target), ln
            assert p.text[ln.start : ln.end] == ln.text
            assert ln.text == ln.text.strip() and ln.text
            # independent of the offsets: the page has an anchor to this target with this text
            assert (ln.target, ln.text) in anchors, ln
            seen += 1
    assert seen == sum(1 for t, _ in anchors_in_body(html))  # no md/nt anchor is lost


_PAGE_LINK = re.compile(
    r"(BS_ViewMasDirections|NotificationUser)\.aspx\?id=(\d+)", re.IGNORECASE
)


def anchors_in_body(html: str) -> list[tuple[str, str]]:
    """(target, normalised anchor text) for each md/nt anchor in the document body, read
    straight from the DOM. Anchors in dropped paragraphs (none in the goldens) would count."""
    body = LexborHTMLParser(html).css_first("tr.tablecontent2 > td")
    out = []
    for a in body.css("a[href]"):
        m = _PAGE_LINK.search(a.attributes.get("href") or "")
        if m:
            kind = "md" if m.group(1).lower().startswith("bs_") else "nt"
            out.append((f"rbi:{kind}:{m.group(2)}", normalize(a.text(separator=""))))
    return out


def page_anchors(html: str) -> set[tuple[str, str]]:
    return set(anchors_in_body(html))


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
    "md12951": {"contents": 37, "previous_versions": 1, "signature": 1, "contact": 0, "image": 0},
    "md12957": {"contents": 53, "previous_versions": 1, "signature": 1, "contact": 0, "image": 0},
    "md12799": {"contents": 5, "previous_versions": 0, "signature": 2, "contact": 0, "image": 0},
    "md12938": {"contents": 14, "previous_versions": 1, "signature": 1, "contact": 0, "image": 1},
    "n13755": {"contents": 0, "previous_versions": 0, "signature": 0, "contact": 0, "image": 0},
    "n13778": {"contents": 0, "previous_versions": 0, "signature": 0, "contact": 0, "image": 0},
}

SIGNATURE = re.compile(r"^\([^()]+\) .*(Manager|Director|Governor)", re.IGNORECASE)


@pytest.mark.parametrize("name", NAMES)
def test_dropped_counts(name):
    assert parse_page_full(read(name), TARGETS[name]).dropped == DROPPED[name]


@pytest.mark.parametrize("name", NAMES)
def test_no_contact_details(name):
    for p in golden(name)["paragraphs"]:
        assert not has_contact(p["text"]), p["para_id"]
        for m in re.finditer(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", p["text"]):
            assert m.group(1).lower() == "rbi.org.in", p["para_id"]  # institutional only
        assert not re.search(r"(?<!\d)\d{10}(?!\d)", p["text"]), p["para_id"]
        assert "yours faithfully" not in p["text"].lower()
        assert "yours sincerely" not in p["text"].lower()
        assert not SIGNATURE.match(p["text"]), p["para_id"]
        assert p["text"] not in ("Previous Versions", "Table of Contents", "INDEX")


def test_contact_predicate():
    # An institutional @rbi.org.in address is not personal data, so it is kept; personal
    # addresses and phone numbers are contact details and are dropped. Real md13590 text (para 45):
    assert not has_contact("furnished through e-mail ( fmgconbfc@rbi.org.in ) only")
    assert not has_contact("write to FMGCONBFC@RBI.ORG.IN")
    assert has_contact("write to officer@example.com")
    assert has_contact("fmgconbfc@rbi.org.in or officer@example.com")  # one personal is enough
    assert has_contact("write to fmgconbfc@rbi.org.in.example.com")  # not the RBI domain
    assert has_contact("write to fmgconbfc@notrbi.org.in")
    assert has_contact("fmgconbfc@rbi.org.in, phone 0123456789")  # a phone still drops
    assert has_contact("call 0123456789 now")  # a bare 10-digit run
    assert has_contact("Tel: 0123456789.")
    # ten digits inside an alphanumeric identifier are not a phone number
    assert not has_contact("application AB1234567890 is closed")
    assert not has_contact("reference 1234567890AB is closed")
    assert not has_contact("token X0123456789_1 is closed")
    assert has_contact("call 01234 56789 now")
    assert not has_contact("Total | 1280695 | 1288885 | 981 | 9171")
    assert not has_contact("DOR.STR.REC.272/21.04.177/2025-26")
    assert not has_contact("an aggregate sanctioned limit of ₹100 crore per borrower")
    assert not has_contact("@-circulars shall be repealed with effect from January 01, 2026")


MD13590 = PageTarget("rbi:md:13590", MD_URL.format(id=13590), "md_current", ["nbfc"])


def test_rbi_addresses_are_kept():
    # paras 45 and 57 give the RBI's own fmgconbfc@rbi.org.in address: they stay
    result = parse_page_full((FIX / "md13590.html").read_text(encoding="utf-8"), MD13590)
    assert result.dropped["contact"] == 0
    assert result.dropped["signature"] == 1  # bare "(Name) Chief General Manager" text
    p45 = numbered(result.doc, "45")
    p57 = numbered(result.doc, "57")
    assert "(fmgconbfc@rbi.org.in)" in p45.text
    assert "(fmgconbfc@rbi.org.in)" in p57.text
    assert p45.chapter == "Chapter VI - Reporting to Reserve Bank of India"


def test_personal_address_is_dropped():
    # the same page with para 45's address swapped for a personal one
    html = (FIX / "md13590.html").read_text(encoding="utf-8")
    i = html.index("45. The Applicable NBFC")
    j = html.index("</p>", i)
    html = html[:i] + html[i:j].replace("fmgconbfc@rbi.org.in", "officer@example.com") + html[j:]
    result = parse_page_full(html, MD13590)
    assert result.dropped["contact"] == 1
    texts = [p.text for p in result.doc.paragraphs]
    assert not any(t.startswith("45.") for t in texts)
    assert any(t.startswith("57.") for t in texts)  # its neighbours stay
    assert "Chapter VI - Reporting to Reserve Bank of India" in texts
    assert "officer@example.com" not in result.doc.text


# ------------------------------------------------------------------ text is in the source
#
# An independent reading of the page, with no parser code: the main region split into
# segments at block elements and <br>, in page order. The parser's kept paragraphs and
# dropped blocks, put back in page order, must tile the document body exactly: each
# paragraph, cell and dropped block starts at a block boundary and is one or more whole
# consecutive segments, and no segment is left over. A paragraph may run across a <br> but
# not across a block boundary; a table cell or caption may hold several blocks. That checks
# both directions: nothing is invented, cut at either end, run together, moved or
# reordered, and every word of the body lands in a kept paragraph or in a counted drop.
# Outside the body cell the region may hold only the title and the page chrome: the
# breadcrumb and PDF size above, and the year and month archive links below.

# HTML elements that start a new line (rendered as blocks), plus <br>
SOURCE_BLOCKS = (
    "address, article, aside, blockquote, br, caption, center, dd, details, dialog, div, dl, "
    "dt, fieldset, figcaption, figure, footer, form, h1, h2, h3, h4, h5, h6, header, hr, li, "
    "main, nav, ol, p, pre, section, summary, table, tbody, td, tfoot, th, thead, tr, ul"
)
HEAD = re.compile(r"^(?:Home|Notifications|Master Directions|\(\d+ kb\))$")
_MONTH_NAMES = "January|February|March|April|May|June|July|August|September|October|November"
TAIL = re.compile(rf"^(?:\d{{4}}|Archives|All Months|{_MONTH_NAMES}|December)$")
# an anchor on the page that is not a footnote reference (#F1, #FN1, #FT1, #FM1)
IN_PAGE = re.compile(r"^#(?!F[A-Z]{0,2}\d+$)", re.IGNORECASE)
CONTENTS_LABELS = {"table of contents", "contents", "index"}
BODY_START, BODY_END, TOC_START, TOC_END = "\ue000", "\ue001", "\ue002", "\ue003"
HARD = "\ue004"  # a block boundary; a bare newline is a <br> or a block inside a cell


def direct_rows(table) -> list:
    rows = []
    for child in table.iter():
        if child.tag in ("thead", "tbody", "tfoot"):
            rows.extend(r for r in child.iter() if r.tag == "tr")
        elif child.tag == "tr":
            rows.append(child)
    return rows


def direct_cells(row) -> list[str]:
    return [normalize(c.text(separator="")) for c in row.iter() if c.tag in ("td", "th")]


def previous_element(node):
    node = node.prev
    while node is not None and not node.is_element_node:
        node = node.prev
    return node


def is_contents_table(table) -> bool:
    """A contents table, read off the DOM: its first row or the element just before it
    says so, or at least 3 rows (and 60% of them) link to an anchor on the page that is not
    a footnote."""
    rows = direct_rows(table)
    if not rows:
        return False
    if " ".join(c for c in direct_cells(rows[0]) if c).lower() in CONTENTS_LABELS:
        return True
    before = previous_element(table)
    if before is not None and normalize(before.text(separator="")).lower() in CONTENTS_LABELS:
        return True
    linked = sum(
        any(IN_PAGE.match((a.attributes.get("href") or "").strip()) for a in r.css("a[href]"))
        for r in rows
    )
    return linked >= 3 and linked >= 0.6 * len(rows)


@dataclasses.dataclass
class Source:
    head: list[str]  # region segments above the body cell
    body: list[str]  # body segments, in page order
    hard: list[bool]  # a block boundary comes before body[i] (not just a <br>)
    in_contents: list[bool]  # body[i] lies inside a contents table
    tail: list[str]  # region segments below the body cell
    rows: list[list[str]]  # the cells of each table row with any text, empty ones too
    images: int  # <img> elements in the body cell


def table_rows(node, out: list) -> None:
    """The cell elements of each row of the tables under node, in page order. A table of
    one row and one cell is a layout wrapper, read for the tables inside it; a table nested
    in a data cell is part of that cell's text."""
    for child in node.iter():
        if child.tag == "table":
            rows = direct_rows(child)
            cells = [[c for c in r.iter() if c.tag in ("td", "th")] for r in rows]
            if len(rows) == 1 and len(cells[0]) == 1:
                table_rows(cells[0][0], out)
                continue
            out.extend(cells)
        elif child.is_element_node and child.tag not in ("script", "style"):
            table_rows(child, out)


def read_source(html: str) -> Source:
    tree = LexborHTMLParser(html)
    region = tree.css_first("div[role=main]") or tree.body
    body = region.css_first("tr.tablecontent2 > td")
    images = len(body.css("img"))
    for table in body.css("table"):
        if is_contents_table(table):
            table.insert_before(f"\n{TOC_START}\n")
            table.insert_after(f"\n{TOC_END}\n")
    body.insert_before(f"\n{BODY_START}\n")
    body.insert_after(f"\n{BODY_END}\n")
    for node in region.css("script, style, template, noscript"):
        node.decompose()
    rows: list = []
    table_rows(body, rows)
    inside = set()  # elements inside a data cell or a caption
    for el in [c for row in rows for c in row] + body.css("caption"):
        inside.update(d.mem_id for d in el.css("*") if d.mem_id != el.mem_id)
    for node in region.css(SOURCE_BLOCKS):
        mark = "\n" if node.tag == "br" or node.mem_id in inside else f"\n{HARD}\n"
        node.insert_before(mark)
        node.insert_after(mark)
    src = Source([], [], [], [], [], [], images)
    for row in rows:  # after the marks, so blocks in a cell stay apart
        texts = [normalize(c.text(separator="")) for c in row]
        if any(texts):
            src.rows.append(texts)
    where, toc, hard = "head", False, True
    for piece in (normalize(x) for x in region.text(deep=True, separator="").split("\n")):
        if piece in (BODY_START, BODY_END, TOC_START, TOC_END, HARD):
            hard = True
            if piece in (BODY_START, BODY_END):
                where = "body" if piece == BODY_START else "tail"
            elif piece in (TOC_START, TOC_END):
                toc = piece == TOC_START
        elif piece and where == "body":
            src.body.append(piece)
            src.hard.append(hard)
            src.in_contents.append(toc)
            hard = False
        elif piece:
            (src.head if where == "head" else src.tail).append(piece)
            hard = False
    return src


def page_order(result) -> list:
    """(kept, unit) and (rule, unit) in page order; drop.after counts the kept paragraphs
    before it."""
    order: list = []
    drops = list(result.drops)
    for n, p in enumerate([None, *result.doc.paragraphs]):
        if p is not None:
            order.append(("kept", p))
        while drops and drops[0].after == n:
            d = drops.pop(0)
            order.append((d.rule, d))
    assert not drops, f"drops placed after the last paragraph: {drops[:2]}"
    return order


def pieces_of(unit) -> list[str]:
    """What a unit spells: a row's non-empty cells, or the text (none for a dropped image)."""
    return [c for c in unit.cells if c] if unit.cells else [unit.text] if unit.text else []


def take(src: Source, i: int, piece: str, what: str) -> int:
    """The end of the run of whole segments from i that spells piece: it starts at a block
    boundary and runs on across <br> only."""
    assert i < len(src.body), (what, "nothing left in the source for", piece[:80])
    assert src.hard[i], (what, "starts inside a block:", src.body[i][:80])
    acc, j = src.body[i], i + 1
    while len(acc) < len(piece) and j < len(src.body) and not src.hard[j]:
        acc, j = f"{acc} {src.body[j]}", j + 1
    assert acc == piece, (what, "source:", acc[:120], "parsed:", piece[:120])
    return j


def assert_in_source(result, html: str) -> None:
    src = read_source(html)
    doc = result.doc
    # page chrome, then the title, which may run across a <br> ("Residuary Non-Banking
    # Companies (RNBCs)-<br>Minimum rate ...") and so be several segments
    n = next((k for k, c in enumerate(src.head) if not HEAD.match(c)), len(src.head))
    assert " ".join(src.head[n:]) == doc.title, src.head
    assert all(TAIL.match(c) for c in src.tail), src.tail[:5]
    rules = [r for r in result.dropped if r != "image"]
    counted = {r: 0 for r in rules}
    i = 0
    for what, unit in page_order(result):
        start = i
        for piece in pieces_of(unit):
            i = take(src, i, piece, getattr(unit, "para_id", what))
        inside = src.in_contents[start:i]
        if what == "kept":
            assert not any(inside), (unit.para_id, "kept from a contents table", unit.text[:80])
        else:
            counted[what] += 1
            if what == "contents" and unit.text.lower() not in CONTENTS_LABELS:
                assert inside and all(inside), ("dropped as contents", unit.text[:80])
    assert i == len(src.body), ("left over in the source", src.body[i : i + 3])
    assert counted == {r: result.dropped[r] for r in rules}
    # an empty cell spells nothing, so check every row's cells, empty ones included
    assert [u.cells for _, u in page_order(result) if u.cells] == src.rows
    # every image is counted, and marked on a paragraph unless its block was dropped
    assert result.dropped["image"] == src.images
    marked = sum(len(p.images) for p in doc.paragraphs)
    assert marked + sum(d.images for d in result.drops) == src.images


# header layouts: a date in bold with a contents table whose first row is a link target; bold
# refs over a plain date; "May 11 , 2012"; a date on a line of its own; a "Notification No.
# ... dated ..." line
HEADER_TARGETS = {
    "md10567": PageTarget("rbi:md:10567", MD_URL.format(id=10567), "md_current", ["nbfc"]),
    **{f"n{i}": PageTarget(f"rbi:nt:{i}", NT_URL.format(id=i), "repealed_direction", [])
       for i in (7203, 7205, 480, 882, 7392)},
}
UNREAD_TARGETS = {
    f"n{i}": PageTarget(f"rbi:nt:{i}", NT_URL.format(id=i), "repealed_direction", [])
    for i in (2671, 5084, 7)
}


def _header_of(name: str) -> tuple:
    doc = parse_page(read(name), HEADER_TARGETS[name])
    return doc.issued.isoformat(), doc.version_date.isoformat(), doc.refs


def test_a_bold_right_aligned_date_is_the_issue_date():
    # the title's "(Updated as on May 05, 2025)" is the version, not the issue date
    refs = ["RBI/DNBR/2016-17/42", "Master Direction DNBR.PD.004/03.10.119/2016-17"]
    assert _header_of("md10567") == ("2016-08-23", "2025-05-05", refs)


def test_bold_ref_lines_are_refs_and_not_a_section():
    refs = ["RBI/2011-12/555", "DNBS.PD. CC No. 272/03.10.01/2011-12"]
    assert _header_of("n7203") == ("2012-05-11", "2012-05-11", refs)
    doc = parse_page(read("n7203"), HEADER_TARGETS["n7203"])
    assert not any("RBI/2011-12/555" in (p.section or "") for p in doc.paragraphs)


def test_a_date_with_a_space_before_the_comma():
    assert _header_of("n7205")[0] == "2012-05-11"
    assert _header_of("n7205")[2][0] == "RBI/2011-12/556"


def test_a_date_that_is_not_right_aligned():
    assert _header_of("n480") == (
        "2001-10-31", "2001-10-31", ["DNBS (PD) CC.No.17/02.01/2001-02"]
    )
    # the letterhead above the notification line is no ref
    assert _header_of("n882") == (
        "2002-10-01", "2002-10-01", ["Notification No.DNBS.159/CGM(CSM)-2002"]
    )


def test_a_date_in_the_body_never_dates_the_page():
    # n480 without its date line: "on and from November 1, 2001" is not an issue date, and a
    # date line far below the header (an enclosure's) is not either
    html = read("n480")
    bare = html.replace("<P>October 31, 2001</P>", "")
    assert bare != html
    with pytest.raises(UnreadPage) as exc:
        parse_page(bare, HEADER_TARGETS["n480"])
    assert exc.value.state == "unparsed"
    far = bare.replace("nidhi companies.</P>", "nidhi companies.</P>" + "<P>x</P>" * 6
                       + "<P>October 31, 2001</P>")
    with pytest.raises(UnreadPage):
        parse_page(far, HEADER_TARGETS["n480"])


@pytest.mark.parametrize(("name", "state", "title", "reason"), [
    ("n2671", "empty", "Submission of returns by MNBCs", "no text"),
    ("n5084", "unparsed", "Master Circular", "one table"),
    # its date stands in its title alone, and its body cites another notification's date
    ("n7", "unparsed", "Notification No. DNBS. 130/CGM(VSNM)-98", "no issue date"),
])
def test_unread_pages_say_why(name, state, title, reason):
    with pytest.raises(UnreadPage) as exc:
        parse_page_full(read(name), UNREAD_TARGETS[name])
    assert exc.value.state == state
    assert exc.value.title.startswith(title)
    assert reason in exc.value.reason


def test_a_commencement_before_the_issue_date_is_the_reproduced_text_s():
    # the Master Circular of July 2, 2012 reproduces the 2011 Directions, "with effect from
    # December 2, 2011"
    doc = parse_page(read("n7392"), HEADER_TARGETS["n7392"])
    assert any("with effect from December 2, 2011" in p.text for p in doc.paragraphs)
    assert (doc.issued.isoformat(), doc.effective) == ("2012-07-02", None)


def test_a_contents_table_headed_by_a_link_target_is_dropped():
    result = parse_page_full(read("md10567"), HEADER_TARGETS["md10567"])
    assert result.dropped["contents"] == 32
    assert any(p.text.startswith("(2) These directions") for p in result.doc.paragraphs)


# md12958 (not a golden) holds the long paragraph the chunker tests split
MD12958 = PageTarget("rbi:md:12958", MD_URL.format(id=12958), "md_current", ["nbfc"])
# the graph fixtures: the mass-withdrawal notice, the SBR repeal clause, and md12616's
# supersede sentences that name no document
N13170 = PageTarget("rbi:nt:13170", NT_URL.format(id=13170), "pinned", [])
MD12965 = PageTarget("rbi:md:12965", MD_URL.format(id=12965), "md_current", ["nbfc"])
MD12616 = PageTarget("rbi:md:12616", MD_URL.format(id=12616), "md_current", [])
MD12156 = PageTarget("rbi:md:12156", MD_URL.format(id=12156), "md_current", ["payments"])
MD13752 = PageTarget("rbi:md:13752", MD_URL.format(id=13752), "md_current", ["payments"])
N12300 = PageTarget("rbi:nt:12300", NT_URL.format(id=12300), "repealed_direction", ["nbfc"])
SOURCE_TARGETS = {
    **TARGETS, "md13590": MD13590, "md12958": MD12958, "n13170": N13170, "md12965": MD12965,
    "md12616": MD12616, "md12156": MD12156, "md13752": MD13752, "n12300": N12300,
    **HEADER_TARGETS,
}


@pytest.mark.parametrize("name", list(SOURCE_TARGETS))
def test_paragraphs_in_source(name):
    html = read(name)
    assert_in_source(parse_page_full(html, SOURCE_TARGETS[name]), html)


def _on_doc(change):
    return lambda r: dataclasses.replace(r, doc=change(r.doc))


def _edit(doc, number: str, change):
    paras = [
        dataclasses.replace(p, text=change(p.text)) if p.number == number else p
        for p in doc.paragraphs
    ]
    return dataclasses.replace(doc, paragraphs=paras)


def _without(doc, number: str):
    return dataclasses.replace(doc, paragraphs=[p for p in doc.paragraphs if p.number != number])


def _edit_row(doc, row: int, change):
    rows = [p for p in doc.paragraphs if p.kind == "table_row"]
    target = rows[row]
    cells = change(list(target.cells))
    bad = dataclasses.replace(target, text=" | ".join(cells), cells=cells)
    return dataclasses.replace(
        doc, paragraphs=[bad if p is target else p for p in doc.paragraphs]
    )


def _swap(doc, a: str, b: str):
    paras = list(doc.paragraphs)
    i = next(k for k, p in enumerate(paras) if p.number == a)
    j = next(k for k, p in enumerate(paras) if p.number == b)
    paras[i], paras[j] = paras[j], paras[i]
    return dataclasses.replace(doc, paragraphs=paras)


def _merge_next(number: str):
    """Run a paragraph on into the next one, as if a block boundary were lost (later drops
    keep their place)."""

    def mutate(result):
        paras = list(result.doc.paragraphs)
        k = next(k for k, p in enumerate(paras) if p.number == number)
        merged = dataclasses.replace(paras[k], text=f"{paras[k].text} {paras[k + 1].text}")
        doc = dataclasses.replace(result.doc, paragraphs=[*paras[:k], merged, *paras[k + 2 :]])
        drops = [
            dataclasses.replace(d, after=d.after - 1) if d.after > k + 1 else d
            for d in result.drops
        ]
        return dataclasses.replace(result, doc=doc, drops=drops)

    return mutate


def _keep_contents_row(result):
    """Move the first dropped contents row into the document, where it stood."""
    k = next(k for k, d in enumerate(result.drops) if d.rule == "contents" and d.cells)
    d = result.drops[k]
    row = dataclasses.replace(
        result.doc.paragraphs[0], kind="table_row", text=d.text, cells=d.cells
    )
    paras = list(result.doc.paragraphs)
    paras.insert(d.after, row)
    drops = [
        x if j < k else dataclasses.replace(x, after=x.after + 1)
        for j, x in enumerate(result.drops)
        if j != k
    ]
    dropped = {**result.dropped, "contents": result.dropped["contents"] - 1}
    doc = dataclasses.replace(result.doc, paragraphs=paras)
    return dataclasses.replace(result, doc=doc, drops=drops, dropped=dropped)


def _forget_drop(result):
    """A signature block dropped but not recorded."""
    k = next(k for k, d in enumerate(result.drops) if d.rule == "signature")
    dropped = {**result.dropped, "signature": result.dropped["signature"] - 1}
    drops = result.drops[:k] + result.drops[k + 1 :]
    return dataclasses.replace(result, drops=drops, dropped=dropped)


def _p26(change):
    return _on_doc(lambda d: _edit(d, "26", change))


def _row(n: int, change):
    return _on_doc(lambda d: _edit_row(d, n, change))


MUTATIONS = {
    "altered word": ("md12951", _p26(lambda t: t.replace("₹1", "₹2"))),
    "merged words": ("md12951", _p26(lambda t: t.replace("et s", "ets"))),
    "dropped word": ("md12951", _p26(lambda t: t.replace("minimum ", ""))),
    "reworded": ("md12951", _p26(lambda t: t.replace("issuance", "issue"))),
    "last word cut": ("md12951", _p26(lambda t: t.rsplit(" ", 1)[0])),
    "first word cut": ("md12951", _p26(lambda t: t.split(" ", 1)[1])),
    "paragraph dropped": ("md12951", _on_doc(lambda d: _without(d, "27"))),
    "paragraphs swapped": ("md12951", _on_doc(lambda d: _swap(d, "26", "27"))),
    "paragraphs merged": ("md12951", _merge_next("26")),
    "cell dropped": ("md12799", _row(1, lambda c: c[:1] + c[2:])),
    "cells swapped": ("md12799", _row(1, lambda c: [c[1], c[0], *c[2:]])),
    "empty cell dropped": ("md12938", _row(4, lambda c: c[1:])),
    "contents row kept": ("md12951", _keep_contents_row),
    "drop not recorded": ("md12951", _forget_drop),
}


@pytest.mark.parametrize("mutation", list(MUTATIONS))
def test_in_source_check_catches_altered_text(mutation):
    name, mutate = MUTATIONS[mutation]
    html = read(name)
    result = parse_page_full(html, SOURCE_TARGETS[name])
    assert_in_source(result, html)  # the unaltered result passes
    with pytest.raises(AssertionError):
        assert_in_source(mutate(result), html)


def raw_pages() -> list[Path]:
    return sorted(RAW.glob("rbi_md_*.html")) + sorted(RAW.glob("rbi_nt_*.html"))


@pytest.mark.raw
def test_paragraphs_in_source_raw():
    pages = raw_pages()
    if not pages:
        pytest.skip("data/raw holds no document pages yet (the full fetch has not run)")
    unread = {}
    for path in pages:
        kind, ident = path.stem.split("_")[1:3]
        url = (MD_URL if kind == "md" else NT_URL).format(id=ident)
        html = path.read_bytes().decode("utf-8")  # strict, as parse_and_write decodes
        target = PageTarget(f"rbi:{kind}:{ident}", url, "md_current", [])
        try:
            result = parse_page_full(html, target)
        except UnreadPage as exc:
            unread[target.doc_id] = exc.state
            continue
        assert_in_source(result, html)
    assert len(unread) < 0.05 * len(pages), unread


@pytest.mark.raw
def test_a_plain_right_aligned_date_still_dates_the_page_raw():
    """Reading bold dates too must not move a date the page states in plain type."""
    pages = raw_pages()
    if not pages:
        pytest.skip("data/raw holds no document pages yet (the full fetch has not run)")
    checked = 0
    for path in pages:
        kind, ident = path.stem.split("_")[1:3]
        target = PageTarget(f"rbi:{kind}:{ident}", "", "md_current", [])
        html = path.read_bytes().decode("utf-8")
        try:
            doc = parse_page(html, target)
        except UnreadPage:
            continue
        root = LexborHTMLParser(html).css_first("tr.tablecontent2 > td")
        walker = rbi_pages._Walker()
        walker.walk(root)
        kept, _, _ = rbi_pages._drop(walker.blocks)
        plain = next((b for b in kept if b.kind == "para" and not b.heading
                      and b.align == "right" and rbi_pages._DATE_RE.match(b.text)), None)
        if plain is not None:
            checked += 1
            assert parse_date(plain.text) == doc.issued, (target.doc_id, plain.text)
    assert checked > 100


def test_a_footnote_mark_may_be_a_roman_numeral():
    # one page numbers its notes i, ii, ... xxiii
    html = read("md12938").replace(
        "<p>48. Formula",
        "<p><sup>xii</sup> A token rule for the 5<sup>th</sup> day.</p><p>48. Formula", 1)
    p = next(p for p in parse_page(html, MD12938).paragraphs if p.text.startswith("xii"))
    assert [(f.start, f.end, f.text) for f in p.footnotes] == [(0, 3, "xii")]


@pytest.mark.parametrize("mark", ["iv", "xviii", "xxiii"])
def test_long_roman_numerals_are_footnote_marks_too(mark):
    assert rbi_pages._MARK.fullmatch(mark)
