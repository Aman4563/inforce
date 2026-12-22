from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from inforce.ingest.rbi_listings import (
    list_heading,
    md_list_snapshot,
    parse_amendments,
    parse_md_listing,
    parse_rss,
    parse_withdrawn,
    withdrawn_snapshots,
)
from inforce.ingest.scope import LENS_SECTIONS, LENS_TITLE, select_pages

FIX = Path(__file__).parent.parent / "fixtures" / "rbi"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def md_rows():
    return parse_md_listing(read("md_list.html"))


@pytest.fixture(scope="module")
def wd_rows():
    return parse_withdrawn(read("withdrawn.html"))


def by_source(rows, source):
    return [r for r in rows if r.source == source]


def by_id(rows, page_id):
    return next(r for r in rows if r.page_id == page_id)


def test_md_listing_lens(md_rows):
    in_lens = [r for r in md_rows if r.section in LENS_SECTIONS]
    assert len(in_lens) == 56
    assert sum(LENS_SECTIONS[r.section] == "nbfc" for r in in_lens) == 44
    assert sum(LENS_SECTIONS[r.section] == "payments" for r in in_lens) == 12
    ids = {r.page_id for r in in_lens}
    assert {12951, 12957, 12965} <= ids
    assert 12799 not in ids
    assert any(r.page_id == 12799 for r in md_rows)


def test_md_listing_superseded_flag(md_rows):
    psl = by_id(md_rows, 11959)
    assert psl.superseded is True
    assert psl.superseded_by == 12799
    assert psl.title.startswith("Master Directions – Priority Sector Lending (PSL)")
    assert by_id(md_rows, 12799).superseded is False
    assert by_id(md_rows, 12799).superseded_by is None
    assert [r.page_id for r in md_rows if r.superseded] == [11959]


def test_md_list_snapshot_carries_superseded_evidence():
    snap = md_list_snapshot(read("md_list.html"))
    assert snap.list_id == "rbi:list:md"
    assert len(snap.rows) == len(snap.row_titles)
    evidence = snap.row_titles[[r.page_id for r in snap.rows].index(11959)]
    assert "[superseded by Master Directions - Reserve Bank of India (Priority Sector" in evidence
    assert evidence.startswith("Master Directions – Priority Sector Lending (PSL)")
    assert evidence.endswith("Directions, 2025]")
    # every row title is a contiguous piece of the page text
    page_text = " ".join(read("md_list.html").split())
    flat = page_text.replace("</a> <a", "").replace(" </a>", "")
    assert all(t.split(" [superseded")[0][:40] in flat for t in snap.row_titles)


def test_withdrawn_dor_rows(wd_rows):
    dor = by_source(wd_rows, "wd_dor")
    first = dor[0]
    assert first.ref == "DOR.CRE.REC.402/07-01-001/2025-26"
    assert first.page_id == 13297
    assert first.date == date(2026, 2, 13)
    digital = by_id(dor, 12848)
    assert digital.title == "Reserve Bank of India (Digital Lending) Directions, 2025"
    assert digital.date == date(2025, 5, 8)
    assert by_id(dor, 12550).page_id == 12550
    at_row = by_id(dor, 12407)
    assert at_row.deferred is True
    assert "@" not in at_row.title
    assert at_row.title.endswith("Regional Rural Banks, 2022")
    assert sum(r.deferred for r in wd_rows) == 1


def test_withdrawn_rra_rows_without_ref(wd_rows):
    rra = by_source(wd_rows, "wd_rra")
    assert all(r.ref is None for r in rra)
    assert all(r.department == "Department of Payment and Settlement Systems" for r in rra)
    assert by_id(rra, 11667).title.startswith("Real Time Gross Settlement (RTGS) System")
    assert sum(r.page_id is None for r in rra) == 3  # rows without links


def test_withdrawn_sources_by_heading(wd_rows):
    html = read("withdrawn.html")
    counts = {s: len(by_source(wd_rows, s)) for s in ("wd_rra", "wd_dor", "wd_dos")}
    # rows 1-5, 44-45, 46-50 and 208 of the DoR list give 13 rows
    assert counts == {"wd_rra": 5, "wd_dor": 13, "wd_dos": 5}
    assert list_heading(html, "wd_dor") == "Circulars Withdrawn by the Department of Regulation"
    assert list_heading(html, "wd_dos") == "Circulars Withdrawn by the Department of Supervision"
    assert list_heading(html, "wd_rra").startswith("CIRCULARS WITHDRAWN AS PER")


def test_unknown_withdrawn_heading_raises():
    html = read("withdrawn.html").replace(
        "Circulars Withdrawn by the Department of Supervision</h3>",
        "Circulars Withdrawn by the Department of Something Else</h3>",
    )
    with pytest.raises(ValueError, match="unknown withdrawn-list heading"):
        parse_withdrawn(html)


def test_withdrawn_dos_row_without_link(wd_rows):
    dos = by_source(wd_rows, "wd_dos")
    assert dos[0].ref == "DoS.CO.PPG.SEC.1/11.01.005/2026-27"
    assert dos[0].page_id is None
    assert dos[1].page_id == 12769


def test_withdrawn_footnote_is_parsed_verbatim():
    snaps = withdrawn_snapshots(read("withdrawn.html"))
    assert snaps["wd_dor"].footnotes == [
        "@-circulars shall be repealed with effect from January 01, 2026"
    ]
    assert snaps["wd_rra"].footnotes == []
    assert snaps["wd_dor"].list_id == "rbi:list:wd_dor"
    assert len(snaps["wd_dor"].rows) == len(snaps["wd_dor"].row_titles) == 13


def test_pinned_notice_selected(md_rows, wd_rows):
    targets = select_pages(md_rows + wd_rows)
    pinned = [t for t in targets if t.doc_id == "rbi:nt:13170"]
    assert len(pinned) == 1
    assert pinned[0].reason == "pinned"
    assert pinned[0].url == "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13170&Mode=0"
    assert [t.reason for t in select_pages([])] == ["pinned"]


def test_rss_items():
    rows = parse_rss(read("notif_rss.xml"))
    assert len(rows) == 10
    first = rows[0]
    assert first.page_id == 13794
    assert first.date == date(2026, 12, 21)
    assert first.title == (
        "Reserve Bank of India (Secondary Market Transactions in Government Securities)"
        " Directions, 2026"
    )
    assert all(r.source == "rss" and r.page_kind == "nt" for r in rows)


def test_amendment_rows():
    rows = parse_amendments(read("amend.html"))
    assert len(rows) == 20
    assert rows[0].page_id == 13793
    assert rows[0].date == date(2026, 12, 15)
    targets = {t.doc_id: t for t in select_pages(rows)}
    assert targets["rbi:nt:13755"].reason == "amendment"
    assert "rbi:nt:13793" not in targets  # Rural Co-operative Banks - Branch Authorisation
    assert rows[0].title.startswith("Reserve Bank of India (Rural Co-operative Banks - Branch")


def test_select_pages_md_reasons(md_rows):
    targets = {t.doc_id: t for t in select_pages(md_rows)}
    assert targets["rbi:md:12951"].reason == "md_current"
    assert targets["rbi:md:12951"].url.endswith("BS_ViewMasDirections.aspx?id=12951")
    assert "rbi:md:12799" not in targets and "rbi:md:11959" not in targets
    nbfc = [t for t in targets.values() if t.entity_types == ["nbfc"]]
    pay = [t for t in targets.values() if t.entity_types == ["payments"]]
    assert (len(nbfc), len(pay)) == (44, 12)


def test_select_pages_repealed(md_rows, wd_rows):
    targets = {t.doc_id: t for t in select_pages(md_rows + wd_rows)}
    assert targets["rbi:nt:12848"].reason == "repealed_direction"
    assert targets["rbi:nt:12550"].reason == "repealed_direction"
    assert "rbi:nt:13297" not in targets  # Commercial Banks, outside the lens
    assert not any("rbidocs" in t.url for t in targets.values())
    assert all(t.url.startswith("https://www.rbi.org.in/Scripts/") for t in targets.values())


def test_lens_title_examples():
    assert LENS_TITLE.search("Prepaid Payment Instruments")
    assert LENS_TITLE.search("Master Direction on UPI")
    assert not LENS_TITLE.search("Commercial Banks - Credit Facilities")


# ---- lens edges -------------------------------------------------------------------------


def test_lens_regexes_do_not_drift():
    from inforce.ingest import scope

    assert (
        scope.LENS_TITLE.pattern == scope._NBFC_TITLE.pattern + "|" + scope._PAYMENTS_TITLE.pattern
    )


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Credit Card Directions", True),
        ("Credit Cards - Issuance", True),
        ("P2P Lending", True),
        ("PPI Guidelines", True),
        ("PPIs - Interoperability", True),
        ("Discard of Notes", False),
        ("Cardholder Protection", False),
        ("Wildcards in Filing", False),
        ("Tokenisation of Card Transactions", True),
        ("Tokenization of Card Transactions", True),
        # Known gap of the lens regex: "Non Banking" without a hyphen does not match.
        ("Non Banking Financial Companies", False),
    ],
)
def test_lens_title_edges(title, expected):
    assert bool(LENS_TITLE.search(title)) is expected


def _row(title, source="amend", kind="nt", page_id=1):
    from inforce.ingest.rbi_listings import ListingRow

    return ListingRow(
        source=source, page_kind=kind, page_id=page_id, ref=None, title=title, date=date(2026, 1, 1)
    )


@pytest.mark.parametrize(
    "title,types",
    [
        ("Non-Banking Financial Company Directions", ["nbfc"]),
        ("Prepaid Payment Instruments Directions", ["payments"]),
        ("Digital Lending via UPI Directions", ["nbfc", "payments"]),
    ],
)
def test_entity_types_split(title, types):
    (t,) = [t for t in select_pages([_row(title)]) if t.reason == "amendment"]
    assert t.entity_types == types


def test_direction_gate_on_withdrawn_rows():
    with_word = _row("Non-Banking Financial Company Directions", "wd_dor", page_id=5)
    without = _row("Non-Banking Financial Company circular", "wd_dor", page_id=6)
    no_lens = _row("Credit Facilities Directions", "wd_dor", page_id=7)
    no_link = _row("Non-Banking Financial Company Directions", "wd_dor", None, None)
    ids = {t.doc_id for t in select_pages([with_word, without, no_lens, no_link])}
    assert ids == {"rbi:nt:5", "rbi:nt:13170"}


def test_footnote_is_in_fixture_text():
    from inforce.ingest.rbi_listings import normalize_ws

    flat = normalize_ws(read("withdrawn.html"))
    notes = withdrawn_snapshots(read("withdrawn.html"))["wd_dor"].footnotes
    assert len(notes) == 1 and all(n in flat for n in notes)


def test_empty_footnote_rows_are_skipped():
    html = read("withdrawn.html").replace(
        "</table>", '<tr><td colspan="4"> \n </td></tr></table>', 1
    )
    snaps = withdrawn_snapshots(html)
    assert snaps["wd_rra"].footnotes == []


def test_list_snapshot_lives_in_models():
    from inforce import models
    from inforce.ingest import rbi_listings

    assert rbi_listings.ListSnapshot is models.ListSnapshot


# The four date cells the live withdrawn page carries that do not fit "%B %d, %Y" (RRA 2.0
# rows, copied verbatim from the page): a trailing full stop and a missing space.
@pytest.mark.parametrize(
    "text,expected",
    [
        ("October 20, 2011.", date(2011, 10, 20)),
        ("August 07,1989", date(1989, 8, 7)),
        ("December 15,1986", date(1986, 12, 15)),
        ("September 25,1985", date(1985, 9, 25)),
        ("February 13, 2026", date(2026, 2, 13)),
    ],
)
def test_withdrawn_date_variants(text, expected):
    from inforce.ingest.rbi_listings import _parse_date

    assert _parse_date(text) == expected


def test_withdrawn_date_rejects_other_shapes():
    from inforce.ingest.rbi_listings import _parse_date

    with pytest.raises(ValueError):
        _parse_date("2011-10-20")


def test_parse_rss_rejects_doctype():
    from inforce.ingest.http import ContentError

    feed = read("notif_rss.xml").replace("<rss", '<!DOCTYPE rss [<!ENTITY x "y">]><rss', 1)
    with pytest.raises(ContentError):
        parse_rss(feed)
