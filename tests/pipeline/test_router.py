"""The route of a question, and the date and references read from it."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13755&Mode=0

from __future__ import annotations

from datetime import date

import pytest

from inforce.pipeline.router import extract_date, query_refs, route

ROUTES = [
    # lookup: a reference is named, whatever else is asked
    ("What is RBI/2026-27/306 about?", "lookup"),
    ("DOR.STR.REC.258/21.04.177/2026-27", "lookup"),
    ("rbi/2026-2027/306", "lookup"),
    ("Is rbi/dor/2025-26/353 in force?", "lookup"),
    ("Was RBI/2025-26/36 withdrawn on 28 November 2025?", "lookup"),
    # temporal: a date after "as on", "before" and so on, or a month and year
    ("Which digital lending rules applied as on 1 June 2025?", "temporal"),
    ("What was the minimum ticket size before April 01, 2027?", "temporal"),
    ("rules in force on 2026-12-21", "temporal"),
    ("limits since 01.04.2025", "temporal"),
    ("What did NBFCs have to report in March 2026?", "temporal"),
    ("Which rules changed after 1st April, 2027?", "temporal"),
    # change_history: a word of change, and no date
    ("How has the ticket size rule changed?", "change_history"),
    ("Which circulars were superseded by the credit facilities directions?", "change_history"),
    ("previous limits on gold loans", "change_history"),
    ("What was amended in para 26?", "change_history"),
    # general: neither
    ("What is the minimum ticket size for securitisation notes?", "general"),
    ("May an NBFC lend against gold coins?", "general"),
    ("Exchange of notes at 5 or more branches", "general"),  # "exchange" is not "change"
    ("rules on 26 types of exposure", "general"),
    ("What was the limit in 2025?", "general"),  # a year alone is no date
]


@pytest.mark.parametrize("text,expected", ROUTES)
def test_router_rules(text, expected):
    assert route(text) == expected


def test_router_table_covers_every_route_twice():
    routes = [r for _, r in ROUTES]
    assert len(ROUTES) >= 12
    assert all(routes.count(r) >= 2
               for r in ("lookup", "temporal", "change_history", "general"))


@pytest.mark.parametrize("text,expected", [
    ("rules as on 1 April 2027", date(2027, 4, 1)),
    ("as of April 1, 2027", date(2027, 4, 1)),
    ("from 1st Apr 2027 onwards", date(2027, 4, 1)),
    ("before 2027-04-01", date(2027, 4, 1)),
    ("since 01/04/2027", date(2027, 4, 1)),  # day first, as in India
    ("since 1.4.2027", date(2027, 4, 1)),
    ("on the 21st of December, 2026", date(2026, 12, 21)),
    ("reporting in April 2027", date(2027, 4, 1)),  # a month stands for its first day
    ("as on\u00a01\u00a0April\u00a02027", date(2027, 4, 1)),
    ("Sept 2026 limits", date(2026, 9, 1)),
    ("changes between 1 March 2026 and 1 April 2027", date(2026, 3, 1)),  # the first one
    ("on 31 February 2027", None),  # no such day, and not read as "February 2027"
    ("on 26 types of exposure", None),
    ("in 2025", None),
    ("what is the ticket size", None),
    ("section 45 of 1934", None),
])
def test_extract_date(text, expected):
    assert extract_date(text) == expected


def test_query_refs_are_canonical_and_keep_their_place():
    text = "Compare rbi/2026-2027/306 with DOR.STR.REC.258/21-04-177/2026-27"
    spans = query_refs(text)
    assert [r for _, _, r in spans] == ["RBI/2026-27/306", "DOR.STR.REC.258/21.04.177/2026-27"]
    assert text[spans[0][0]:spans[0][1]] == "rbi/2026-2027/306"


def test_a_department_in_a_lower_case_rbi_reference():
    assert [r for _, _, r in query_refs("is rbi/dor/2025-26/353 live")] == ["RBI/DOR/2025-26/353"]
    assert query_refs("the rbi/fidd list of 2025") == []
