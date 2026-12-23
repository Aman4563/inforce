"""Where an amendment leaves a doubt: a mark on the paragraph or a warning on the document,
never silence, and never a live rule shown as gone.

The clauses in ``clauses(...)`` are constructed. They stand under the real opening of an RBI
amendment (tests/fixtures/rbi/amendments.json) and are not RBI text."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12939
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12949
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12957
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=10286&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=10347&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=1109&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=1173&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13255&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13313&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13317&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13370&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13379&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13407&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13493&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13494&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13501&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13539&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13540&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13567&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13672&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13673&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=224&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=421&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=7206&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=7564&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=8663&Mode=0

import dataclasses
import re
import time
from datetime import date

import pytest

from inforce.graph import amendment_report
from inforce.graph.amend_clauses import CLAUSES, clauses_of, read_clause
from inforce.graph.amend_lines import KNOWN, TEMPLATES, at_once, entries, plain
from inforce.graph.amendments import unexplained
from inforce.graph.clauses import wording_date
from inforce.graph.status import Graph
from inforce.graph.verify import verify
from inforce.models import Doc, Link, Paragraph, Stub
from tests.graph.excerpts import built, excerpts
from tests.graph.graph_fixtures import by, numbered

BEFORE, FROM = date(2026, 12, 31), date(2027, 1, 1)
HFC, RBC, OPENING = "rbi:md:12939", "rbi:md:12942", {"13673": 9, "13672": 9, "13493": 9}


def text(doc_id: str, ordinal: int, words: str, number: str | None = None,
         kind: str = "text", links=()) -> Paragraph:
    return Paragraph(f"{doc_id}/{ordinal:04d}", doc_id, ordinal, number, None, None, kind,
                     words, 0, len(words), list(links))


def clauses(*words: str, src: str = "13673", **fields) -> Doc:
    """``src`` up to its amending statement, with ``words`` as its clauses."""
    doc = excerpts()[f"rbi:nt:{src}"]
    head = [p for p in doc.paragraphs if p.ordinal <= OPENING[src]]
    return dataclasses.replace(doc, paragraphs=head + [
        text(doc.doc_id, 500 + i, w) for i, w in enumerate(words)], **fields)


def with_numbers(md: str, *numbers: str) -> Doc:
    """The Direction ``md``, with a one-line paragraph for each number it lacks."""
    doc = excerpts()[md]
    have = {p.number for p in doc.paragraphs}
    new = [dataclasses.replace(text(md, 600 + i, f"{n}. A rule.", n), chapter="Chapter X")
           for i, n in enumerate(numbers) if n not in have]
    return dataclasses.replace(doc, paragraphs=doc.paragraphs + new)


def effects(snap, md: str, src: str = "rbi:nt:13673") -> dict[str, str]:
    numbers = {p.para_id: p.number for p in snap.doc(md).paragraphs}
    return {numbers[c.para_id]: c.effect for cs in Graph(snap).paragraph_changes.values()
            for c in cs if c.by == src and c.para_id == c.named and c.para_id in numbers}


def warned(snap, md: str, on: date = FROM) -> list[str]:
    return [a.note for a in Graph(snap).document_amendments(md, on)]


# ------------------------------------------------------------------ a sub-paragraph of its own


def item(snap, words: str) -> str:
    return next(p.para_id for p in snap.doc(RBC).paragraphs if p.text.startswith(words))


@pytest.mark.parametrize("words", ["(7) Engagement of recovery agents", "(8) Code of Conduct"])
def test_deleted_sub_paragraphs_end_and_the_rest_is_marked(words):
    """13672 deletes 7(7) and 7(8) of 12942 from 1 January 2027. The heading "A.1 Policies"
    stands between paragraph 7 and its items."""
    snap, _ = built(13672, 12942)
    graph = Graph(snap)
    para = item(snap, words)
    (change,) = graph.paragraph_changes[para]
    assert (change.effect, change.effective, change.named) == (
        "deleted", FROM, numbered(snap.doc(RBC), "7").para_id)
    assert graph.status_on(para, BEFORE).status == "in_force"
    assert graph.status_on(para, BEFORE).pending == [change.edge_id]
    assert graph.status_on(para, FROM).status == "superseded"
    assert graph.status_on(para, FROM).by == [change.edge_id]


def test_the_other_items_of_paragraph_7_are_marked_and_hold():
    snap, _ = built(13672, 12942)
    graph = Graph(snap)
    for words in ("7. An NBFC shall have", "(1) Fair Practices Code", "(6) Policy on reset"):
        para = item(snap, words)
        assert [c.effect for c in graph.paragraph_changes[para]] == ["amended"], words
        on = graph.status_on(para, FROM)
        assert on.status == "in_force" and "changed in part by rbi:nt:13672" in on.notes[0]
    for p in snap.doc(RBC).paragraphs:
        if p.number == "8":  # the next numbered paragraph is a rule of its own
            assert p.para_id not in graph.paragraph_changes


def test_text_past_a_heading_of_a_deleted_paragraph_is_marked():
    """Nothing says whether items under a heading go with the paragraph above it."""
    snap, _ = built(12942, docs=[clauses("(1) Paragraph 7 shall be deleted.", src="13672")])
    changes = Graph(snap).paragraph_changes
    assert [c.effect for c in changes[numbered(snap.doc(RBC), "7").para_id]] == ["deleted"]
    assert [c.effect for c in changes[item(snap, "(1) Fair Practices Code")]] == ["amended"]


# ------------------------------------------------------------------ never a live rule as gone


@pytest.mark.parametrize("clause", [
    "Sub-section (3) of paragraph 156 shall be deleted.",
    "In Chapter II of Annex I, paragraph 156 shall be deleted.",
    "In Chapter X, with effect from April 1, 2028, paragraph 156 shall be deleted.",
    "Section B in paragraph 156 shall be deleted.",
    "Sub-section A.2 under paragraph 156 shall be deleted.",
    "Paragraph 156 of Annex II shall be deleted.",
    "In cases of doubt, paragraph 156 shall be deleted.",
    "A company to which it applies, and paragraph 156, shall be deleted.",
    "In Part B of the Schedule, paragraph 156 shall be substituted by the following:",
])
def test_words_not_known_before_the_paragraph_make_it_a_change_in_part(clause):
    snap, _ = built(12939, docs=[clauses(clause)])
    assert effects(snap, HFC) == {"156": "amended"}


def test_a_line_that_names_another_direction_governs_the_clauses_under_it():
    line = ("5. In the Reserve Bank of India (Non-Banking Financial Companies - Responsible "
            "Business Conduct) Directions, 2025, the following changes shall be made:")
    doc = clauses("(1) Paragraph 150 shall be deleted.", line, "(1) Paragraph 26 shall be deleted.")
    snap, result = built(12942, docs=[with_numbers(HFC, "26"), doc])
    # never its own paragraph 26; and no held page has this line, so nothing is certain
    assert effects(snap, HFC) == {"150": "amended"} and warned(snap, HFC)
    # one sign names 12942, so it is left for a person, with the clause under it
    (entry,) = result.report["amendments"]["partly_resolved"]
    assert entry["unresolved"][0]["suggested"] == [RBC]
    name = line[10:line.index(", the following")]
    at = next(i for i, p in enumerate(doc.paragraphs) if p.text == line)
    doc.paragraphs[at] = dataclasses.replace(
        doc.paragraphs[at], links=[Link(RBC, name, 10, 10 + len(name))])
    snap, result = built(12942, docs=[with_numbers(HFC, "26"), doc])
    assert not result.failed
    assert effects(snap, HFC) == {"150": "amended"} and effects(snap, RBC) == {"26": "amended"}


def test_the_clause_after_another_directions_list_is_not_guessed():
    line = ("5. In the Reserve Bank of India (Non-Banking Financial Companies - Responsible "
            "Business Conduct) Directions, 2025, the following changes shall be made:")
    snap, result = built(12942, 12939, docs=[clauses(
        line, "(1) Paragraph 26 shall be deleted.", "6. Paragraph 150 shall be deleted.")])
    assert effects(snap, HFC) == {} and effects(snap, RBC) == {}
    (entry,) = result.report["amendments"]["all"]
    assert [u["para_id"][-3:] for u in entry["unresolved"]] == ["500", "501", "502"]
    assert "not clear" in entry["unresolved"][2]["reason"]


@pytest.mark.parametrize("limit", [
    "5. The above shall not apply to HFCs in the Base Layer.",
    "5. These amendments shall be applicable only to HFCs in the Upper Layer.",
    "(2) Provided that the aforesaid deletion shall not apply until the next review.",
    "5. The above deletion shall come into force from April 1, 2028.",
])
def test_a_later_limit_makes_the_clauses_above_it_changes_in_part(limit):
    numbers = ("160", "161", "162", "163")
    snap, result = built(docs=[with_numbers(HFC, *numbers), clauses(
        "(1) Paragraphs 160 to 163 shall be deleted.", limit)])
    assert effects(snap, HFC) == dict.fromkeys(numbers, "amended")
    (target,) = result.report["amendments"]["all"][0]["targets"]
    assert target["paragraphs"] == dict.fromkeys(numbers, "amended")


def test_a_plain_closing_line_sets_no_limit():
    snap, _ = built(12939, docs=[clauses(
        "(1) Paragraph 150 shall be deleted.",
        "5. The above amendments shall come into force from January 1, 2027.")])
    assert effects(snap, HFC) == {"150": "deleted"}


# ------------------------------------------------------------------ no clause is dropped


@pytest.mark.parametrize("words", [
    "Paragraph 150 has ceased to have effect.",
    "The provisions of paragraph 150 are discontinued.",
])
def test_a_sentence_that_names_a_paragraph_and_is_not_read_warns(words):
    snap, result = built(12939, docs=[clauses("(1) Paragraph 151 shall be deleted.", words)])
    assert effects(snap, HFC) == {"151": "amended"}  # the line may limit it
    assert warned(snap, HFC) == [
        "amended by rbi:nt:13673 from 2027-01-01; paragraphs not identified"]
    (log,) = result.report["amendments"]["paragraphs_not_identified"]
    assert log["clauses"] == [words]
    assert not result.failed


def test_an_insert_without_a_number_of_its_own_inside_a_range_warns():
    """RBI prints a paragraph it inserted as "9[64A. ...", which the parser gives no number."""
    md = with_numbers(HFC, "164", "165")
    at = next(i for i, p in enumerate(md.paragraphs) if p.number == "165")
    md.paragraphs.insert(at, dataclasses.replace(
        md.paragraphs[at], para_id=f"{HFC}/0700", ordinal=700, number=None,
        text="9[164A. An inserted rule.]"))
    snap, result = built(docs=[md, clauses("(1) Paragraphs 164 to 165 shall be deleted.")])
    graph = Graph(snap)
    assert effects(snap, HFC) == {"164": "deleted", "165": "deleted"}
    assert graph.status_on(f"{HFC}/0700", FROM).status == "in_force"
    assert warned(snap, HFC) and result.report["amendments"]["paragraphs_not_identified"]


@pytest.mark.parametrize(("clause", "effect"), [
    ("Paragraph 150 stands withdrawn.", "deleted"),
    ("Paragraph 150 shall stand withdrawn.", "deleted"),
    ("Paragraph 150 shall be read as under:", "replaced"),
    ("Paragraph 150 shall be revised as under:", "replaced"),
    ("Paragraph 150 will be deleted.", "deleted"),
    ("Paragraph 150 will be substituted by the following:", "replaced"),
    ("Paragraph 150 shall be revised.", "amended"),
    ("In paragraph 150, the following proviso may be inserted:", "amended"),
])
def test_other_words_for_the_same_changes(clause, effect):
    assert read_clause(clause).effect_on("150") == effect


def test_one_sentence_that_inserts_and_deletes_is_two_clauses():
    snap, result = built(12939, docs=[clauses(
        "(1) Paragraph 149A shall be inserted as below and paragraph 151 shall be deleted.",
        "(2) Paragraph 152 shall be deleted, and in paragraph 153, sub-paragraph (4) shall be deleted.")])
    assert effects(snap, HFC) == {"151": "deleted", "152": "deleted", "153": "amended"}
    assert not result.failed
    # what is left over in one clause may be of the whole sentence
    snap, result = built(12939, docs=[clauses(
        "(3) Paragraph 154 shall be deleted and paragraph 155A shall be inserted, except for "
         "HFCs in the Base Layer.")])
    assert effects(snap, HFC) == {"154": "amended"} and warned(snap, HFC)
    assert not result.failed


# ------------------------------------------------------------------ dates nothing states


def undated(*words: str, issued: date = date(2026, 8, 6)) -> tuple:
    """An amendment with no date of effect, issued before the date of the held wording."""
    doc = clauses("(1) Paragraph 150 shall be deleted.", *words)
    doc = dataclasses.replace(
        doc, effective=None, issued=issued,
        paragraphs=[p for p in doc.paragraphs if "come into effect" not in p.text])
    return built(12939, docs=[doc])


def test_an_assumed_date_is_logged():
    snap, result = undated()
    assert result.report["amendments"]["dates_assumed"] == [
        {"doc_id": "rbi:nt:13673", "date": "2026-08-06", "later": [], "warns": [HFC]}]
    assert len(warned(snap, HFC)) == 1
    snap, _ = undated(issued=date(2026, 12, 1))  # after the date of the held wording
    assert len(warned(snap, HFC)) == 1 and effects(snap, HFC) == {"150": "amended"}


@pytest.mark.parametrize("words", [
    "5. These Directions shall be applicable from April 1, 2027.",
    "5. The Directions shall take effect on adoption or on April 1, 2027, whichever is earlier.",
    "5. They apply from adoption or the next review, whichever is earlier.",
])
def test_a_later_date_warns_and_is_not_taken_to_be_in_the_wording(words):
    snap, result = undated(words)
    assert any("its date of effect is not certain" in n for n in warned(snap, HFC))
    (log,) = result.report["amendments"]["dates_assumed"]
    assert log["warns"] == [HFC]


def test_an_endnote_that_names_the_amendment_settles_that_it_is_in_the_wording():
    doc = excerpts()[HFC]
    note = "1 Deleted with effect from August 6, 2026, vide the Third Amendment Directions."
    doc = dataclasses.replace(doc, paragraphs=[*doc.paragraphs, text(HFC, 999, note, links=[
        Link("rbi:nt:13673", "Third Amendment Directions", 47, 73)])])
    snap, _ = undated("5. These Directions shall be applicable from April 1, 2027.")
    snap.docs = [d if d.doc_id != HFC else doc for d in snap.docs]
    assert warned(snap, HFC) == []


# ------------------------------------------------------------------ what names the target


CARDS = "rbi:md:13155"


def credit_cards(listed: bool) -> tuple:
    """13388: one hyperlink names 13155, which is not held. RBI's own list has its title too."""
    from inforce.graph import build_graph
    from inforce.ingest.rbi_listings import ListingRow
    from inforce.models import ListSnapshot
    from inforce.store import Snapshot

    title = ("Reserve Bank of India (Commercial Banks \u2013 Credit Cards and Debit Cards: "
             "Issuance and Conduct) Directions, 2025 (Updated as on October 1, 2026)")
    seen = date(2026, 12, 22)
    rows = [ListingRow("md", "md", 13155, None, title, date(2025, 11, 28))] if listed else []
    snap = Snapshot(docs=[excerpts()["rbi:nt:13388"]], lists=[ListSnapshot(
        "rbi:list:md", None, rows=rows, row_titles=[r.title for r in rows], fetched_on=seen,
        first_seen=seen)])
    result = build_graph(snap, rows, previous=[])
    snap.edges = result.edges
    return snap, result


def test_one_hyperlink_is_one_sign():
    _, result = credit_cards(listed=False)
    assert by(result.edges, type="AMENDS") == []
    (log,) = result.report["amendments"]["unresolved"]
    assert log["unresolved"][0]["suggested"] == [CARDS]


def test_rbis_list_is_a_second_sign_and_the_warning_names_the_paragraph():
    snap, result = credit_cards(listed=True)
    (e,) = by(result.edges, type="AMENDS")
    assert (e.dst, e.verified) == (CARDS, True) and not result.failed
    assert warned(snap, CARDS, date(2027, 3, 31)) == [
        ("upcoming: to be amended by rbi:nt:13388 from 2027-04-01; it names paragraph 23(5), and "
         "that text is not held")]


def test_a_number_and_a_title_that_disagree_are_left_for_a_person():
    """8663 holds two notifications. The second gives the title of the Directions for companies
    that do not accept deposits, and the number of those for companies that do."""
    listed = [Stub(f"rbi:wd:{n}", "wd_dor", f"Notification No.DNBS.{n}/DG(VL)-2007",
                   f"Non-Banking Financial ({who} or Holding) Companies Prudential Norms (Reserve "
                   "Bank) Directions, 2007", date(2007, 2, 22), "Department of Regulation", None)
              for n, who in (("193", "Non-Deposit Accepting"), ("192", "Deposit Accepting"))]
    from inforce.graph.amendments import Directions, statements, target_of

    doc = excerpts()["rbi:nt:8663"]
    known = Directions({doc.doc_id: doc}, {s.doc_id: s for s in listed})
    first, second = (target_of(doc, st, known) for st in statements(doc))
    assert first.node == "rbi:wd:193" and {"named", "number"} <= set(first.signs)
    assert second.node is None and second.unsure == ("rbi:wd:192", "rbi:wd:193")


def test_a_number_and_its_date_must_fit():
    doc = excerpts()["rbi:nt:1173"]
    wrong = dataclasses.replace(doc, paragraphs=[
        dataclasses.replace(p, text=p.text.replace("January 31, 1998", "January 30, 1998"))
        for p in doc.paragraphs])
    assert wrong != doc
    _, result = built(1113, docs=[wrong])
    assert by(result.edges, type="AMENDS") == []
    assert "the number and its date do not fit" in str(result.report["amendments"]["unresolved"])


def test_a_link_to_another_amendment_is_no_sign():
    """13494 with its link moved to a sister amendment: title and text still name 12939."""
    doc = excerpts()["rbi:nt:13494"]
    moved = dataclasses.replace(doc, paragraphs=[
        dataclasses.replace(p, links=[dataclasses.replace(ln, target="rbi:nt:13673")
                                      for ln in p.links]) for p in doc.paragraphs])
    assert moved != doc
    _, result = built(12939, 13673, docs=[moved])
    (entry,) = [a for a in result.report["amendments"]["all"] if a["doc_id"] == doc.doc_id]
    assert "link" not in str([t["signs"] for t in entry["targets"]])
    assert "rbi:nt:13673" not in str(entry)


def test_a_statement_may_give_its_own_date():
    doc = clauses("(1) Paragraph 150 shall be deleted.")
    dated = dataclasses.replace(doc, paragraphs=[
        dataclasses.replace(p, text=p.text.replace(
            "Directions, 2025 as under", "Directions, 2025 with effect from March 1, 2027 as "
            "under")) if p.text.startswith("4. These") else p for p in doc.paragraphs])
    assert dated != doc
    _, result = built(12939, docs=[dated])
    assert {e.effective for e in by(result.edges, type="AMENDS")} == {date(2027, 3, 1)}


# ------------------------------------------------------------------ reading the paragraphs


def test_readable_and_unreadable_clauses_give_marks_and_a_warning():
    snap, result = built(12939, docs=[clauses(
        "(1) Paragraph 150 shall be deleted.", "(2) Part D of Chapter X shall be deleted.")])
    assert effects(snap, HFC) == {"150": "amended"}  # what is not read may limit what is
    assert set(warned(snap, HFC)) == {
        "amended by rbi:nt:13673 from 2027-01-01; paragraphs not identified"}
    assert {e.dst for e in by(result.edges, type="AMENDS")} == {
        HFC, numbered(snap.doc(HFC), "150").para_id}


def test_notes_the_clause_keeps_are_not_changed():
    """13501: "Paragraphs 45 to 49 (except Notes) of the Master Direction shall be omitted."""
    md = excerpts()["rbi:md:12961"]
    at = next(i for i, p in enumerate(md.paragraphs) if p.number == "49")
    kept = dataclasses.replace(md.paragraphs[at], para_id="rbi:md:12961/0900", ordinal=900,
                               number=None, kind="text",
                               text="Note: The value is that of the last quarter.")
    more = dataclasses.replace(md, paragraphs=[*md.paragraphs[: at + 1], kept,
                                               *md.paragraphs[at + 1:]])
    snap, _ = built(13501, docs=[more])
    changes = Graph(snap).paragraph_changes
    assert [c.effect for c in changes[md.paragraphs[at].para_id]] == ["deleted"]
    assert kept.para_id not in changes


def test_a_heading_with_a_number_of_its_own_ends_the_mark():
    """12961 prints some numbers in the heading: "40. Taking up Insurance Agency Business" is
    replaced, and what stands under "45. Board Approved Policy" is not of paragraph 40."""
    md = excerpts()["rbi:md:12961"]
    at = next(i for i, p in enumerate(md.paragraphs) if p.number == "45")
    under = dataclasses.replace(md.paragraphs[at], para_id="rbi:md:12961/0900", ordinal=900,
                                number="(1)", kind="text", text="(1) The policy is reviewed.")
    more = dataclasses.replace(md, paragraphs=[*md.paragraphs[: at + 1], under,
                                               *md.paragraphs[at + 1:]])
    snap, _ = built(13501, docs=[more])
    changes = Graph(snap).paragraph_changes[under.para_id]
    assert {c.named for c in changes} == {md.paragraphs[at].para_id}


def test_a_range_with_an_end_not_held_marks_nothing_and_warns():
    snap, _ = built(12939, docs=[clauses("(1) Paragraphs 155 to 159 shall be deleted.")])
    assert numbered(snap.doc(HFC), "155")
    assert effects(snap, HFC) == {} and len(warned(snap, HFC)) == 1


def test_an_older_page_gives_the_date_of_its_wording_in_a_line_of_its_own():
    doc = excerpts()["rbi:nt:1113"]
    assert "AS AMENDED UPTO" in doc.text
    assert doc.version_date < wording_date(doc) == date(2002, 10, 1)


def test_an_annex_that_is_not_held_is_named():
    """13379 adds to Annex I of 12961, a separate file that RBI's page only links."""
    snap, _ = built(13379, 12961)
    assert warned(snap, "rbi:md:12961") == [
        "rbi:nt:13379 changes Annex I from 2026-04-27; Annex I is not held here"]


def test_the_following_paras_for_a_paragraph_replace_the_whole_of_it():
    clause = "1. For Paragraph 8 of the said Directions, the following paras shall be substituted;"
    assert read_clause(clause).effect_on("8") == "replaced"


# ------------------------------------------------------------------ the build's own check


def test_the_check_reads_the_endnotes_itself():
    """Endnotes of 12939 say that 13567 changed it, and 13567 names 12947 only."""
    snap, result = built(13567, 12939, 12947)
    r = result.report["amendments"]
    assert {"target": HFC, "amendment": "rbi:nt:13567"}.items() <= r["named_in_endnotes"][0].items()
    assert r["unaccounted"] == []
    unlogged = [u for u in result.report["unresolved"] if u["kind"] != "amends_note"]
    again = amendment_report([], snap.docs, result.edges, unlogged)
    assert {"rbi:nt:13567 (endnote of rbi:md:12939)"} <= set(again["unaccounted"])


def test_the_check_reads_rbis_list_of_amendments():
    from inforce.ingest.rbi_listings import ListingRow

    title = "Reserve Bank of India (Housing Finance Companies) Fourth Amendment Directions, 2026"
    other = "Reserve Bank of India (Payments Banks - Branch) Amendment Directions, 2026"
    rows = [ListingRow("amend", "nt", 13999, None, title, date(2026, 12, 1)),
            ListingRow("amend", "nt", 13998, None, other, date(2026, 12, 1))]
    docs = [excerpts()[HFC], excerpts()["rbi:nt:13673"]]
    r = amendment_report([], docs, [], [], rows)
    assert "rbi:nt:13999 (RBI's list of amendments)" in r["unaccounted"]
    assert not any("13998" in x for x in r["unaccounted"])
    assert [x["doc_id"] for x in r["listed_for_others"]] == ["rbi:nt:13998"]


def test_the_verifier_refuses_a_target_only_a_link_names():
    snap, result = credit_cards(listed=True)
    (e,) = by(result.edges, type="AMENDS")
    snap.lists = []
    assert not verify(e, snap).ok


def test_a_listed_amendment_whose_page_is_not_held_warns():
    """RBI lists 13382, an amendment of the Directions 12932 (updated as on 5 December 2025).
    Its page is not held, so nothing is known of it but its title and date."""
    from inforce.graph import build_graph
    from inforce.ingest.rbi_listings import ListingRow
    from inforce.store import Snapshot

    held = dataclasses.replace(
        excerpts()[HFC], doc_id="rbi:md:12932", version_date=date(2025, 12, 5), paragraphs=[],
        title=("Reserve Bank of India (Non-Operative Financial Holding Companies) Directions, 2025 "
               "(Updated as on December 05, 2025)"))
    row = ListingRow("amend", "nt", 13382, None, "Reserve Bank of India (Non-Operative Financial "
                     "Holding Companies) Amendment Directions, 2026", date(2026, 4, 27))
    snap = Snapshot(docs=[held])
    result = build_graph(snap, [], previous=[], listed=[row])
    r = result.report["amendments"]
    assert r["unaccounted"] == []
    assert [(x["doc_id"], x["target"]) for x in r["listed_not_held"]] == [
        ("rbi:nt:13382", "rbi:md:12932")]
    snap.edges = result.edges
    assert warned(snap, "rbi:md:12932") == [
        ("rbi:nt:13382 of 2026-04-27 amends this document, and its page is not held; what it "
         "changes, and from when, is not known")]


def test_new_text_that_cites_another_direction_is_no_header():
    """13263: "... as defined in <title> Directions, 2025 shall be disclosed as per the following
    table:" is new text, printed without quotes."""
    snap, result = built(12939, 12942, docs=[clauses(
        "(1) In paragraph 150, a new sub-paragraph (9A) shall be inserted, as given below:",
        ("Exposures as defined in Reserve Bank of India (Non-Banking Financial Companies - "
         "Responsible Business Conduct) Directions, 2025 shall be disclosed as per the following "
         "table:"), "(2) Paragraph 151 shall be deleted.")])
    # no header, so 151 is of 12939; and no line of the clauses either, so nothing is certain
    assert effects(snap, HFC) == {"150": "amended", "151": "amended"}
    assert result.report["amendments"]["partly_resolved"] == []


@pytest.mark.parametrize(("opener", "new"), [
    # 13435, 13679, 13293, 13561 and 13540 print their new text without quotation marks
    ("(1) Paragraph 157A shall be inserted as under:", "157A. Credit assessments shall be fair."),
    ("(1) After paragraph 157, a new paragraph 157A shall be inserted as follows, namely:-", "157A. It holds."),
    ("(1) Para 157 (1), shall be substituted as below:", "157. (1) Assets shall be classified."),
    ("(1) In paragraph 157, an Explanation shall be added as under:", "Explanation: Where it may."),
    ("(1) After paragraph 157, the following proviso shall be inserted, namely:", "Provided that it may lend."),
])
def test_new_text_that_begins_as_its_clause_says_needs_no_quotes(opener, new):
    snap, _ = built(12939, docs=[clauses(opener, new, "(2) Paragraph 151 shall be deleted.")])
    assert effects(snap, HFC)["151"] == "deleted" and warned(snap, HFC) == []


@pytest.mark.parametrize("line", [
    "Explanation: Where it may.",  # not what the clause announces
    "Provided that HFCs in the Base Layer are left out.",
    "5. HFCs in the Base Layer have six more months.",
])
def test_a_line_that_is_not_what_the_clause_announces_is_not_new_text(line):
    for opener in ("(1) Paragraph 158A shall be inserted as under:",
                   "(1) In paragraph 5, the following shall be inserted:"):
        snap, _ = built(12939, docs=[clauses(opener, line, "(2) Paragraph 151 shall be deleted.")])
        assert effects(snap, HFC)["151"] == "amended"


def test_a_letterhead_and_a_signature_change_nothing():
    for line in ("Sd/- (C. S. Murthy) Chief General Manager - in - Charge",
                 ("RESERVE BANK OF INDIA DEPARTMENT OF NON-BANKING REGULATION CENTRAL OFFICE, "
                 "CENTRE I, WORLD TRADE CENTRE CUFFE PARADE, COLABA, MUMBAI 400 005")):
        snap, _ = built(12939, docs=[clauses("(1) Paragraph 151 shall be deleted.", line)])
        assert effects(snap, HFC) == {"151": "deleted"}


def test_a_clause_that_stands_twice_is_limited_if_one_of_them_is(monkeypatch):
    from inforce.graph import changes

    doc = clauses("(1) Paragraph 151 shall be deleted.", "(1) Paragraph 151 shall be deleted.")
    last = len(doc.paragraphs) - 1
    monkeypatch.setattr(changes, "limited", lambda _, at: at == last)
    assert changes._limited(doc, "(1) Paragraph 151 shall be deleted.")


def test_a_clause_that_no_statement_governs_is_not_certain():
    from inforce.graph.amendments import limited, statements

    two = excerpts()["rbi:nt:1173"]
    assert len(statements(two)) == 2 and statements(two)[0].at > 0
    assert limited(two, 0)


def test_a_quote_that_is_not_on_its_page_is_never_verified():
    """So the graph never asks what limits it."""
    snap, _ = built(12939, docs=[clauses("(1) Paragraph 151 shall be deleted.")])
    (e,) = [e for e in snap.edges if e.type == "AMENDS"]
    lost = dataclasses.replace(e, evidence=dataclasses.replace(
        e.evidence, quote="(1) Paragraph 151 must be deleted."))
    assert verify(e, snap).ok and not verify(lost, snap).ok


def test_new_text_that_names_a_direction_not_held_asks_nobody():
    """10286 prints "8. The provisions of ... Directions, 2007 shall apply" without quotes."""
    snap, result = built(12939, docs=[clauses(
        "(1) In paragraph 150, a new sub-paragraph (9A) shall be inserted, as given below:",
        ("The provisions of Reserve Bank of India (Non-Banking Financial Companies - Made Up) "
         "Directions, 2007 apply to an HFC."), "(2) Paragraph 151 shall be deleted.")])
    assert result.report["amendments"]["partly_resolved"] == []
    assert "deleted" not in effects(snap, HFC).values() and warned(snap, HFC)


def test_the_title_checks_the_number_it_stands_with():
    """532 and others amend "Prudential Norms (Reserve Bank) Directions, 1998", number DFC.119 of
    January 31, 1998. The held page 1113 has that number and gives itself that title. RBI's lists
    have later rows with the same title and numbers of their own: amendments of it, not it."""
    from inforce.graph.amendments import Directions, statements, target_of

    doc, held = excerpts()["rbi:nt:1173"], excerpts()["rbi:nt:1113"]
    later = Stub("rbi:wd:190", "wd_dor", "Notification No.DNBS.190/CGM(PK)-2006",
                 "Non-Banking Financial Companies Prudential Norms (Reserve Bank) Directions, 1998",
                 date(2006, 12, 6), "Department of Regulation", None)
    known = Directions({d.doc_id: d for d in (doc, held)}, {later.doc_id: later})
    t = target_of(doc, statements(doc)[0], known)
    assert (t.node, t.rule) == ("rbi:nt:1113", "number")
    assert {"named", "number", "dated"} <= set(t.signs)


# ------------------------------------------------------------------ wordings not met so far


@pytest.mark.parametrize("line", [
    "5. Clause (1) shall take effect on April 1, 2028.",
    "5. This shall not apply to loans sanctioned before January 1, 2027.",
    "5. Loans sanctioned earlier are governed by the old text.",
    "5. The above amendments shall come into force from April 1, 2028.",
    "5. HFCs in the Base Layer have six more months.",
    # words of a plain line, and no date
    "5. The said modification shall come into effect separately, on issue of a notification.",
    ("5. The modification under this direction shall come into effect from the date of commencement "
     "of the revised framework."),
])
def test_a_line_that_is_not_explained_leaves_no_certain_mark(line):
    for words in (("(1) Paragraph 150 shall be deleted.", line),
                  (line, "(1) Paragraph 150 shall be deleted.")):
        snap, result = built(12939, docs=[clauses(*words)])
        assert effects(snap, HFC) == {"150": "amended"}
        assert not result.failed


def test_a_header_with_a_limit_makes_changes_in_part():
    snap, _ = built(12939, docs=[clauses(
        "The following amendments shall apply only to HFCs in the Middle Layer:",
        "(1) Paragraph 150 shall be deleted.")])
    assert effects(snap, HFC) == {"150": "amended"}


@pytest.mark.parametrize("words", [
    ("These Directions shall come into effect from January 1, 2027, except clause 4(2), which "
     "shall come into effect from April 1, 2028."),
    "These Directions shall come into effect from January 1, 2027 for HFCs in the Upper Layer.",
])
def test_a_commencement_line_with_an_exception_makes_changes_in_part(words):
    doc = clauses("(1) Paragraph 150 shall be deleted.", "(2) Paragraph 151 shall be deleted.")
    changed = dataclasses.replace(doc, paragraphs=[
        dataclasses.replace(p, text=words) if "come into effect" in p.text else p
        for p in doc.paragraphs])
    assert changed != doc
    snap, _ = built(12939, docs=[changed])
    assert effects(snap, HFC) == {"150": "amended", "151": "amended"}


@pytest.mark.parametrize("line", [
    "5. Consequential changes to {}", "5. {}", "5. As a consequence, the {} also change.",
    "5. The following changes are made in terms of {}:",
])
def test_a_line_with_no_verb_names_the_directions_for_the_clauses_under_it(line):
    line = line.format("Reserve Bank of India (Non-Banking Financial Companies - "
                       "Responsible Business Conduct) Directions, 2025")
    doc = clauses("(1) Paragraph 150 shall be deleted.", line, "(1) Paragraph 26 shall be deleted.")
    snap, _ = built(12942, docs=[with_numbers(HFC, "26"), doc])
    assert "26" not in effects(snap, HFC)
    # one sign is not enough for a link, and the Direction it names says that it may be changed
    assert warned(snap, RBC) == [
        "rbi:nt:13673 may amend this document from 2027-01-01; what it amends is not settled"]


def test_a_clause_that_may_be_of_either_direction_warns_on_both():
    line = ("5. In the Reserve Bank of India (Non-Banking Financial Companies - Responsible "
            "Business Conduct) Directions, 2025, the following changes shall be made:")
    snap, result = built(12942, 12939, docs=[clauses(
        line, "(1) Paragraph 26 shall be deleted.", "6. Paragraph 150 shall be deleted.")])
    assert effects(snap, HFC) == {} and effects(snap, RBC) == {}
    assert warned(snap, HFC) and warned(snap, RBC) and not result.failed
    # and not only when nothing else of the page was read
    snap, _ = built(12942, 12939, docs=[clauses(
        "(1) Paragraph 151 shall be deleted.", line, "(1) Paragraph 26 shall be deleted.",
        "6. Paragraph 150 shall be deleted.")])
    assert effects(snap, HFC) == {"151": "amended"}
    assert warned(snap, HFC) == [
        "amended by rbi:nt:13673 from 2027-01-01; paragraphs not identified"]


def test_a_clause_with_a_later_date_may_speak_of_the_others():
    snap, _ = built(12939, docs=[clauses(
        "(1) Paragraph 150 shall be deleted.",
        "(2) Paragraph 151, and those above, shall be modified from April 1, 2028.")])
    assert effects(snap, HFC) == {"150": "amended", "151": "amended"}


@pytest.mark.parametrize("words", [
    "5. These Directions shall come into force on a date to be notified.",
    "5. These Directions shall come into force six months from the date of issue.",
    "5. These Directions shall be applicable from the financial year 2027-28.",
    ("5. These Directions shall be effective, for every company to which they are addressed and "
     "for each of the classes set out in the Annex to them, whatever its size, from April 1, 2028."),
    "5. HFCs may need time to make the changes.",
    "5. These Directions shall come into force from the date of issue of a separate notification.",
    ("5. These Directions shall come into force immediately following the date of issue of the "
     "revised Directions."),
])
@pytest.mark.parametrize("issued", [date(2026, 8, 6), date(2026, 12, 1)])
def test_an_assumed_date_warns_and_ends_no_rule(words, issued):
    """Issued before, and after, the date of the held wording (October 1, 2026)."""
    snap, result = undated(words, issued=issued)
    assert any("its date of effect is not certain" in n for n in warned(snap, HFC))
    assert set(effects(snap, HFC).values()) <= {"amended"}
    assert result.report["amendments"]["dates_assumed"][0]["warns"] == [HFC]


@pytest.mark.parametrize("words", [
    "5. These Directions shall come into force with immediate effect.",
    "5. The above amendment shall come into force immediately.",
    "5. These Amendment Directions shall come into force with effect from date of issuance.",
    "5. These Amendment Directions shall come into force forthwith.",
])
def test_a_page_that_takes_effect_at_once_leaves_no_doubt(words):
    snap, _ = undated(words, issued=date(2026, 12, 1))
    assert effects(snap, HFC) == {"150": "deleted"} and warned(snap, HFC) == []


@pytest.mark.parametrize("words", [
    # 10347 and 1109: the powers used, and "with immediate effect" in the same sentence
    ("The Reserve Bank of India, (the Bank) having considered it necessary in public interest, and "
     "being satisfied that, for the purpose of enabling the Bank to regulate the credit system to the "
     "advantage of the country, it is necessary to amend the Core Investment Companies (Reserve Bank) "
     "Directions, 2011 (Notification DNBS.PD.No.234/CGM(US)-2011 dated December 02, 2011) ('the "
     "Directions'), in exercise of the powers conferred by sections 45-JA and 45-L of the Reserve Bank "
     "of India Act, 1934 (2 of 1934) and of all the powers enabling it in this behalf, hereby directs "
     "that the said Directions shall be amended with immediate effect as follows, namely -"),
    ("The Reserve Bank of India, having considered it necessary in the public interest and being "
     "satisfied that, for the purpose of enabling the Bank to regulate the credit system to the "
     "advantage of the country, it is necessary to amend the Residuary Non-Banking Companies (Reserve "
     "Bank) Directions, 1987, hereby, in exercise of the powers conferred by Sections 45J, 45K, 45L "
     "and 45JA of the Reserve Bank of India Act, 1934 (2 of 1934) and all the powers enabling it in "
     "this behalf, directs that the said Directions contained in Notification No.DFC.55/DG(O)-87 dated "
     "the May 15, 1987 shall stand amended with immediate effect as follows, namely :-"),
])
def test_an_amending_sentence_that_says_immediate_is_plain(words):
    assert at_once(words)
    assert not at_once(words.replace("with immediate effect", "from a date to be notified"))


def test_a_wording_whose_endnotes_do_not_name_the_amendment_warns():
    """12939 has an endnote for each past change. An amendment in effect before its date that
    none of them names may have been left out of the text."""
    snap, _ = undated("5. These Directions shall come into force with immediate effect.")
    assert warned(snap, HFC) == [
        ("rbi:nt:13673 amends this document from 2026-08-06, and no endnote of it says so; the "
        "wording held may not have the change")]


def test_a_line_that_is_not_read_warns():
    snap, result = built(12939, docs=[clauses(
        "(1) A new paragraph 158A shall be inserted after paragraph 158.",
        "(2) HFCs shall cease to follow the rule on brochures.")])
    assert warned(snap, HFC) == [
        "amended by rbi:nt:13673 from 2027-01-01; paragraphs not identified"]
    assert not result.failed


def test_clauses_after_a_quote_that_never_closes_warn():
    snap, _ = built(12939, docs=[clauses(
        "(1) A new paragraph 158A shall be inserted after paragraph 158:",
        '"158A. An HFC shall keep a register.', "(2) The rule on brochures shall be deleted.")])
    assert warned(snap, HFC)


@pytest.mark.parametrize("clause", [
    "Section B shall be replaced by the following:", "Section B shall be modified as under:"])
def test_a_section_with_new_text_is_not_a_change_of_heading(clause):
    assert read_clause(clause).kind == "unclear"


def test_an_inserted_paragraph_whose_number_is_taken_warns():
    snap, _ = built(12939, docs=[clauses("(1) Paragraph 150 shall be inserted as under:")])
    assert warned(snap, HFC)


@pytest.mark.parametrize("clause", [
    "Section B of Annex II and paragraph 3 shall be deleted.",
    "Section B with effect from April 1, 2028 and paragraph 3 shall be deleted.",
])
def test_an_annex_or_a_date_in_the_subject_makes_it_a_change_in_part(clause):
    assert read_clause(clause).effect_on("3") == "amended"


@pytest.mark.parametrize(("line", "effect"), [
    ("100 * {(4-.25) / (5-.25)} = 78.95", "deleted"),
    ("H10 = 10-business-day haircut for the instrument", "deleted"),
    ("I. HFCs that do not meet the test shall wait.", "amended"),  # an item, or a section
    ("1) any right acquired thereunder;", "deleted"),
    ("30 days from the end of the month;", "deleted"),
    ("16 An HFC shall keep a register.", "amended"),  # a new rule, or not
    # 1113 prints "11B (i) No equipment leasing company ..." right after its paragraph 11A
    ("16B (i) No HFC shall invest in land.", "amended"),
    ("2FA is not needed for gift cards.", "amended"),
    ("16. An HFC shall keep a register.", None),
    ("6[16A. An HFC shall keep a register.", None),
])
def test_what_a_line_begins_with_says_if_it_is_of_the_rule(line, effect):
    md = with_numbers(HFC, "160", "161")
    at = next(i for i, p in enumerate(md.paragraphs) if p.number == "161")
    new = [dataclasses.replace(md.paragraphs[at], para_id=f"{HFC}/07{n:02d}", ordinal=700 + n,
                               number=None, text=x) for n, x in enumerate((line, "More of it."))]
    md.paragraphs[at:at] = new
    snap, _ = built(docs=[md, clauses("(1) Paragraph 160 shall be deleted.")])
    got = [[c.effect for c in Graph(snap).paragraph_changes.get(p.para_id, ())] for p in new]
    assert got == [[effect] if effect else []] * 2


def test_roman_items_after_a_colon_are_of_the_rule():
    """12965/38A: "... shall be as under:", then "I. NBFCs ..."."""
    md = with_numbers(HFC, "160", "161")
    at = next(i for i, p in enumerate(md.paragraphs) if p.number == "161")
    new = [dataclasses.replace(md.paragraphs[at], para_id=f"{HFC}/07{n:02d}", ordinal=700 + n,
                               number=None, text=x)
           for n, x in enumerate(("Explanation:", "I. HFCs that wait.", "II. All others."))]
    md.paragraphs[at:at] = new
    snap, _ = built(docs=[md, clauses("(1) Paragraph 160 shall be deleted.")])
    changes = Graph(snap).paragraph_changes
    assert [[c.effect for c in changes[p.para_id]] for p in new] == [["deleted"]] * 3


def test_an_entry_from_an_endnote_does_not_account_for_an_amendment(monkeypatch):
    """13567 is named in endnotes of 12939. If its own page is not read, the build still stops."""
    import sys

    module = sys.modules["inforce.graph.extract"]
    monkeypatch.setattr(module._DocPass, "amends", lambda self: None)
    _, result = built(13567, 12939)
    assert "rbi:nt:13567" in result.report["amendments"]["unaccounted"]


# ------------------------------------------------------------------ what stands above the clauses


def opened_with(*words: str, after_title: bool = False, kind: str = "text") -> Doc:
    """13673 with one constructed clause, and ``words`` among its opening paragraphs: before its
    short title, or after it."""
    doc = clauses("(1) Paragraph 150 shall be deleted.")
    at = next(i for i, p in enumerate(doc.paragraphs)
              if p.text.startswith("4. These" if after_title else "(1) These Directions"))
    new = [text(doc.doc_id, 700 + i, w, kind=kind) for i, w in enumerate(words)]
    return dataclasses.replace(doc, paragraphs=doc.paragraphs[:at] + new + doc.paragraphs[at:])


@pytest.mark.parametrize("line", [
    "The deletion of paragraph 150 is for Upper Layer HFCs.",
    "The Bank thanks all who sent comments.",  # harmless, and of no known kind
    "Paragraph 150 shall be deleted for HFCs in the Upper Layer.",  # no statement governs it
    "Please refer to paragraph 150, the deletion of which is for Upper Layer HFCs.",
    "Please refer to paragraph 150, which is meant for HFCs that take deposits.",
    "Please refer to paragraph 150; Base Layer HFCs keep it.",
    "It has been decided to issue instructions on brochures to all HFCs, and to keep paragraph 150.",
    "It has been decided to issue instructions on brochures to all HFCs in the Upper Layer.",
    "It has been decided to issue the deletion of paragraph 150 to HFCs that take deposits.",
    "Certain instructions on brochures have been issued to HFCs, which continue to follow them.",
    "There is a need to amend the Directions for HFCs in the Upper Layer.",
    ("There is a need to amend the Directions based on a review of regulations, except for HFCs in "
     "the Upper Layer."),
    ("It has been decided to issue instructions on brochures to all HFCs, excluding those that shall "
     "keep paragraph 150."),
    "All deletions are for deposit taking Companies",
    ("2. On a review, and in exercise of the powers conferred by Section 45L of the Reserve Bank of "
     "India Act, 1934, the Reserve Bank hereby issues to HFCs in the Upper Layer the following "
     "Amendment Directions."),
])
def test_an_opening_line_of_no_known_kind_leaves_no_certain_mark(line):
    snap, result = built(12939, docs=[opened_with(line)])
    assert effects(snap, HFC) == {"150": "amended"}
    assert warned(snap, HFC) == [
        "amended by rbi:nt:13673 from 2027-01-01; paragraphs not identified"]
    (log,) = result.report["amendments"]["paragraphs_not_identified"]
    assert log["clauses"] == [line] and not result.failed


# which companies the new instructions are for, as each page says it, and what the page amends
_SALES = ("The extant instructions have since been reviewed and it has been decided to issue comprehensive "
          "instructions on advertising, marketing and sale of financial products / services to all ")
_RECOVERY = (
    "The extant instructions have since been reviewed and it has been decided to issue comprehensive "
    "instructions on conduct related matters in recovery of loan dues and engagement of recovery "
    "agencies to all NBFCs, excluding Mortgage Guarantee Companies, Core Investment Companies, "
    "NBFC-Account Aggregators, Standalone Primary Dealers, Non-Operating Financial Holding Companies, "
    "and NBFCs not having any customer interface")
_KINDS = ("excluding Core Investment Companies, NBFC-Account Aggregators, Non-Operative Financial "
          "Holding Companies, and NBFCs not having any customer interface, ")
_UNDER = ("under the Reserve Bank of India (Non-Banking Financial Companies - Responsible Business "
          "Conduct) Directions, 2025.")
LEFT_OUT = {
    "13493": (RBC, (f"{_SALES}NBFCs, {_KINDS}(hereinafter referred to collectively as \"NBFCs\" and "
                    f"individually as an \"NBFC\") {_UNDER}")),
    "13494": (HFC, f"{_SALES}Non-Banking Financial Companies (NBFCs), including HFCs but {_KINDS}{_UNDER}"),
    "13672": (RBC, f"{_RECOVERY}."),
    "13673": (HFC, f"{_RECOVERY}, {_UNDER}"),
}
SAMPLE = {HFC: ("13673", "150"), RBC: ("13672", "7")}  # a page that amends it, a paragraph of it


def says_whom(md: str, line: str, *more: str) -> tuple[dict[str, str], list[str]]:
    """The marks and warnings on ``md`` of a page that amends it, has ``line`` among its opening
    paragraphs, and deletes one paragraph; ``more`` are further clauses."""
    src, number = SAMPLE[md]
    doc = clauses(f"(1) Paragraph {number} shall be deleted.", *more, src=src)
    at = next(i for i, p in enumerate(doc.paragraphs) if p.text.startswith("(1) These Directions"))
    snap, _ = built(12939, 12942, docs=[dataclasses.replace(doc, paragraphs=[
        *doc.paragraphs[:at], text(doc.doc_id, 700, line), *doc.paragraphs[at:]])])
    return effects(snap, md, f"rbi:nt:{src}"), warned(snap, md)


@pytest.mark.parametrize("page", LEFT_OUT)
def test_whom_new_instructions_are_for_limits_nothing_in_the_directions_the_page_amends(page):
    md, line = LEFT_OUT[page]
    assert says_whom(md, line) == ({SAMPLE[md][1]: "deleted"}, [])


@pytest.mark.parametrize("page", LEFT_OUT)
def test_the_same_sentence_on_a_page_that_amends_other_directions_warns(page):
    md, line = LEFT_OUT[page]
    other = HFC if md == RBC else RBC
    marks, warnings = says_whom(other, line)
    assert marks == {SAMPLE[other][1]: "amended"} and warnings


@pytest.mark.parametrize("more", [
    "(2) In paragraph 7 of the {title}, the words 'a' shall be replaced by 'b'.",
    "4. These Amendment Directions shall modify the {title} as under:",
])
@pytest.mark.parametrize("page", LEFT_OUT)
def test_the_same_sentence_on_a_page_that_amends_others_too_warns(page, more):
    md, line = LEFT_OUT[page]
    title = {HFC: "Reserve Bank of India (Non-Banking Financial Companies - Responsible Business Conduct) "
                  "Directions, 2025",
             RBC: "Reserve Bank of India (Housing Finance Companies) Directions, 2025"}[md]
    marks, warnings = says_whom(md, line, more.format(title=title))
    assert marks[SAMPLE[md][1]] == "amended" and warnings


def test_a_statement_without_a_link_does_not_settle_whose_sentence_it_is():
    line = LEFT_OUT["13673"][1]
    doc = opened_with(line)
    bare = dataclasses.replace(doc, paragraphs=[
        dataclasses.replace(p, links=[]) for p in doc.paragraphs])
    snap, _ = built(12939, docs=[bare])
    assert effects(snap, HFC) == {"150": "amended"} and warned(snap, HFC)


def test_only_the_page_that_every_part_of_an_amendment_is_about_is_its_page():
    """A second document in the statement, or a link or a number further down, leaves a doubt."""
    from inforce.graph.amendments import only_page

    def said(words: str, *more: str, target: str = "rbi:md:12959") -> int | None:
        doc = clauses("(1) Paragraph 150 shall be deleted.", *more)
        st = next(p for p in doc.paragraphs if p.text.startswith("4. These"))
        changed = dataclasses.replace(st, text=st.text.replace(" as under", words + " as under"))
        doc = dataclasses.replace(doc, paragraphs=[changed if p is st else p for p in doc.paragraphs])
        if more:
            last = doc.paragraphs[-1]
            doc.paragraphs[-1] = dataclasses.replace(last, links=[Link(target, last.text, 0, len(last.text))])
        return only_page(doc)

    assert said("") == 12939
    assert said(" and the Reserve Bank of India (Mortgage Guarantee Companies) Directions, 2025") is None
    assert said("", "See the Master Direction.") is None
    assert said("", "See the Master Direction.", target="rbi:nt:12939") == 12939
    assert said("", "The changes to Notification No. DNBS. 160/CGM(CSM)-2002 follow.", target="x") is None
    assert only_page(dataclasses.replace(clauses(), paragraphs=[])) is None


@pytest.mark.parametrize("number", LEFT_OUT)
def test_the_four_sentences_are_those_of_the_held_pages(number):
    """Each is a template of its own page, tied to the page it amends."""
    md, line = LEFT_OUT[number]
    amends = int(md.rsplit(":", 1)[1])
    assert plain(line, FROM, amends) and not plain(line, FROM)
    assert (int(number), amends) in {(page, tied) for page, tied, _ in KNOWN}


def test_a_table_above_the_clauses_leaves_no_certain_mark():
    snap, _ = built(12939, docs=[opened_with("Upper Layer | Paragraph 150", kind="table_row")])
    assert effects(snap, HFC) == {"150": "amended"} and warned(snap, HFC)


@pytest.mark.parametrize("line", [
    "All Housing Finance Companies (HFCs)",
    "Dear Sir / Madam,",
    "RBI/2026-27/231 DOR.MCS.REC.No.201/01-01-039/2026-27",
    ("RESERVE BANK OF INDIA DEPARTMENT OF NON-BANKING REGULATION CENTRAL OFFICE, "
     "CENTRE I, WORLD TRADE CENTRE CUFFE PARADE, COLABA, MUMBAI 400 005"),
    "Please refer to Reserve Bank of India (Housing Finance Companies) Directions, 2025.",
    ("2. On a review, and in exercise of the powers conferred by Section 45L of the Reserve Bank of "
     "India Act, 1934, the Reserve Bank being satisfied that it is necessary and expedient in the public "
     "interest so to do, hereby issues the Amendment Directions hereinafter specified."),
])
def test_an_opening_line_of_a_known_kind_sets_no_limit(line):
    snap, _ = built(12939, docs=[opened_with(line)])
    assert effects(snap, HFC) == {"150": "deleted"} and warned(snap, HFC) == []


# None of these is a line of a held page. The first eleven were written by a reviewer, and the rest
# vary them: most limit a deletion in words that once passed for harmless.
LIMITS = (
    "Please refer to paragraph 150, now struck off save as regards loans sanctioned in 2025.",
    ("Certain instructions on removal of paragraph 150 for large HFCs alone have been issued to HFCs "
     "under the Directions."),
    ("The Reserve Bank had earlier issued instructions on brochures and paragraph 150 stays for small "
     "HFCs."),
    "It has been decided to issue instructions on brochures to all HFCs from April 1, 2028.",
    "It has been decided to issue instructions on removal of rules to all HFCs in the top tier.",
    "There is a need to amend the Directions for deposit-accepting HFCs.",
    "There is a felt need to amend these instructions from April 1, 2028.",
    ("In exercise of the powers conferred by Section 45L, and so that paragraph 150 continues for Base "
     "Layer HFCs, the Reserve Bank hereby issues the Amendment Directions hereinafter specified."),
    "All Housing Finance Companies (excluding Base Layer)",
    "(Upper Layer and Middle Layer only)",
    "(Applicable only to Upper Layer) Chief General Manager",
    "All Housing Finance Companies (Upper Layer)",
    "All Deposit Taking Companies (HFCs)",
    "All Non-Banking Financial Companies (excluding RNBCs)",
    "To All NBFCs (excluding PDs)",
    "Dear Sir / Madam of the Upper Layer,",
    "Yours faithfully, (Upper Layer HFCs) General Manager",
    "RESERVE BANK OF INDIA CENTRAL OFFICE, FOR UPPER LAYER HFCS, MUMBAI 400 005",
    "DEPARTMENT OF REGULATION, CENTRAL OFFICE, SMALL HFCS EXCEPTED",
    "Please refer to paragraph 150 as it stands for small HFCs.",
    "Please refer to the Directions as they stand for loans sanctioned in 2025.",
    ("Please refer to Reserve Bank of India (Housing Finance Companies, other than Base Layer HFCs) "
     "Directions, 2025."),
    ("Please refer to Reserve Bank of India (Housing Finance Companies) Directions, 2025, whose "
     "paragraph 150 small HFCs keep."),
    "Certain instructions on brochures have been issued to small HFCs.",
    "Certain instructions on brochures have been issued to HFCs under Chapter X of the Directions.",
    "The Reserve Bank had earlier issued instructions on paragraph 150, in use at small HFCs.",
    ("The Reserve Bank had issued Reserve Bank of India (Housing Finance Companies) Directions, 2025, "
     "and small HFCs abide by paragraph 150."),
    ("The Reserve Bank has issued Reserve Bank of India (Housing Finance Companies) Directions, 2025 "
     "for HFCs of a certain size."),
    "It has been decided to issue comprehensive instructions on brochures to all HFCs.",
    "It has been decided to issue instructions on brochures to all HFCs, excluding small ones.",
    "There is a need to amend the Directions as regards large HFCs.",
    "There is a need to amend the Directions based on a review of regulations on large HFCs.",
    ("Upon a review and to ensure that small HFCs keep paragraph 150, there is a felt need to amend "
     "these instructions."),
    ("In exercise of the powers conferred by Section 45L of the Reserve Bank of India Act, 1934 on "
     "large HFCs, the Reserve Bank hereby issues the following Amendment Directions."),
    ("The Reserve Bank, being satisfied that small HFCs need paragraph 150, hereby issues the "
     "following Amendment Directions."),
    "The extant regulations governing large HFCs have been reviewed and shall be amended.",
    "5. Consequent to amendments in terms of paragraph 4 above, another modification is being issued.",
)


@pytest.mark.parametrize("line", LIMITS)
def test_a_line_that_is_no_template_leaves_no_certain_mark(line):
    """Above the clauses, after the short title, and below the clauses."""
    for doc in (opened_with(line), opened_with(line, after_title=True),
                clauses("(1) Paragraph 150 shall be deleted.", line)):
        snap, result = built(12939, docs=[doc])
        assert effects(snap, HFC) == {"150": "amended"} and not result.failed
        assert any("rbi:nt:13673" in w for w in warned(snap, HFC))


@pytest.mark.parametrize("clause", [
    "Paragraph 150 shall be deleted for HFCs in the Upper Layer only.",
    "Paragraph 150 shall stand deleted, except for loans already sanctioned.",
    "Paragraph 150 shall be deleted in respect of deposit-taking HFCs.",
    "Paragraph 150 shall be deleted, save where the borrower is an individual.",
    "The deletion of paragraph 150 shall not apply to existing loans.",
    "Paragraph 150 shall continue to apply until March 31, 2028.",
    "The above deletion shall not apply until March 31, 2028.",
    "For small HFCs, paragraph 150 shall be deleted.",
    "Section B for small HFCs, and paragraph 150 shall be deleted.",
    "Paragraph 150 shall be replaced at small HFCs by the following:",
])
def test_a_clause_with_words_left_over_leaves_no_certain_mark(clause):
    """Alone, and beside a clause that says no more than that the paragraph goes."""
    whole = "(1) Paragraph 150 shall be deleted."
    for words in ((clause,), (whole, clause), (clause, whole), (whole, f"(2) {clause}"),
                  (f"{whole} {clause}",)):
        snap, result = built(12939, docs=[clauses(*words)])
        assert set(effects(snap, HFC).values()) == ({"amended"} if whole in words[0] or len(
            words) > 1 or read_clause(clause) else set())
        assert warned(snap, HFC) and not result.failed


@pytest.mark.parametrize("clause", [
    # the forms that end a paragraph on the held pages
    "(1) Paragraphs 150 and 151 shall be deleted.",
    "(1) The existing Section B, sub-sections A.1 and A.2, and paragraphs 150 to 152 shall be deleted.",
    "(1) Subsections A2 and A3 including paragraphs 150 to 152 shall stand deleted.",
    "(1) Paragraph 150 of the Master Direction shall be omitted.",
    "(1) Paragraph 150 shall be substituted by the following, namely:",
    "(1) For paragraph 150 of the said Directions, the following shall be substituted, namely:-",
    ("(1) In Chapter-X on 'Fair Practices Code', the sub-section A.15 Guidelines for engaging Recovery "
     "Agents and paragraphs 150 to 152 thereunder shall be deleted and substituted with a new "
     "sub-section and paragraph as under:"),
])
def test_no_full_form_of_a_clause_holds_a_limit(clause):
    """A limiting phrase at any place of it, but inside what it quotes, leaves nothing certain."""
    assert not any(unexplained(clauses(clause)))
    words = clause.split()
    for phrase in ("for small HFCs", "save old loans", "from April 1, 2028", "excluding RNBCs", "only", "not"):
        for at in range(1, len(words) + 1):
            limited_ = " ".join([*words[:at], phrase, *words[at:]])
            if " ".join(words[:at]).count("'") % 2:
                continue
            snap, _ = built(12939, docs=[clauses(limited_)])
            assert set(effects(snap, HFC).values()) <= {"amended"} and warned(snap, HFC), limited_


def filled(template: str, last: bool) -> str:
    """A line of ``template``: with what it may leave out, and the first of each choice; or
    without, and the last."""
    pick = -1 if last else 0
    before = None
    while before != template:
        before = template
        template = re.sub(r"\[([^\[\]()]*)\]", lambda m: "" if last else m[1].split("|")[0], template)
        template = re.sub(r"\(([^\[\]()]*)\)", lambda m: m[1].split("|")[pick], template)
    for slot, words in {
        "<title>": "Reserve Bank of India (Housing Finance Companies) Directions, 2025",
        "<ref>": "Notification No. DNBS. 160/CGM(CSM)-2002",
        "<group>": "NBFCs" if last else "Housing Finance Companies (HFCs)",
        "<powers>": "Sections 45JA and 45L of the Reserve Bank of India Act, 1934 (2 of 1934)",
        "<when>": "with immediate effect" if last else "with effect from <date>",
        "<date>": "November 28, 2025",
    }.items():
        template = template.replace(slot, words)
    return " ".join(template.split())


@pytest.mark.parametrize("last", [False, True])
@pytest.mark.parametrize(("page", "amends", "template"), KNOWN)
def test_no_template_holds_a_limit(page, amends, template, last):
    """A limiting phrase at any place of any template, its slots too, makes it a line that nobody
    has explained."""
    line = filled(template, last)
    assert plain(line, FROM, amends)
    words = line.split()
    for phrase in ("save paragraph 150", "for HFCs in the Upper Layer", "excluding RNBCs", "only", "not",
                   "except Base Layer HFCs", "from April 1, 2028"):
        for at in range(len(words) + 1):
            limited_ = " ".join([*words[:at], phrase, *words[at:]])
            assert not plain(limited_, FROM, amends), limited_
    for at in {0, len(words) // 2, len(words)}:
        limited_ = " ".join([*words[:at], "save as regards large HFCs", *words[at:]])
        for doc in (opened_with(limited_), clauses("(1) Paragraph 150 shall be deleted.", limited_)):
            assert any(unexplained(doc)), limited_


def test_each_template_names_a_held_page_once_and_all_are_read():
    for table, known in ((TEMPLATES, KNOWN), (CLAUSES, entries(CLAUSES))):
        assert len({(page, x) for page, _, x in known}) == sum(
            line[:1].isdigit() for line in table.splitlines())
        assert len(set(known)) == len(known)


def test_a_date_after_the_effective_one_is_not_plain():
    line = "These Directions shall come into effect from January 1, 2027."
    assert plain(line, date(2027, 1, 1)) and not plain(line, date(2026, 12, 31))
    assert not plain(line.replace("January 1", "June 31"), date(2027, 12, 31))


# ------------------------------------------------------------------ headings, and more than them


@pytest.mark.parametrize("clause", [
    "(1) Section B shall be substituted by 'An HFC keeps a register of its agents'.",
    "(1) Section B shall be modified as 'An HFC shall keep a register of its agents'.",
    "(1) The heading of Chapter X and Section B shall be replaced by the following:",
    "(1) The heading of Section A shall be renamed as 'Agents' and Section B shall be deleted.",
    "(1) A new Section AA shall be inserted after Section A and Section B shall be deleted.",
    "(1) A new paragraph 158A shall be inserted and Section B shall be deleted.",
    "(1) A new Section AA shall be inserted in place of Section A.",
    "(1) In place of Section A, a new Section AA shall be inserted as under:",
    "(1) Section B shall be modified as 'Duties of Agents'.",
    "(1) In Chapter III on 'Conduct', the Section I shall stand modified as 'An HFC keeps a register'.",
])
def test_more_than_a_heading_warns(clause):
    snap, result = built(12939, docs=[clauses(clause)])
    assert warned(snap, HFC) == [
        "amended by rbi:nt:13673 from 2027-01-01; paragraphs not identified"]
    assert not result.failed


@pytest.mark.parametrize("clause", [
    # as 13493, 13539, 13255 and 13370 word it
    "(1) In Chapter III on 'Conduct', the Section I shall stand modified as 'Duties of Agents'.",
    "(1) Heading of sub-section A.8.1 of Chapter II shall be substituted as under, namely:-",
    "(i) Heading of Section A shall be renamed as 'Lending to Related Parties'",
    'ii) Heading of subsection A1, shall be renamed as "Opening of branch in India".',
])
def test_a_heading_alone_changes_no_rule(clause):
    assert read_clause(clause).kind == "heading"


# ------------------------------------------------------------------ long lines


@pytest.mark.parametrize("subject", [
    "Section " + "1" * 5000 + "!",
    "Heading of Section " + "1" * 5000 + "!",
    "Heading of Section A" + ".1" * 2500 + "!",
    "Heading of Section " + "A" * 5000,
    "paragraph 3 " + "and paragraph 3 " * 300 + "!",
    "paragraph 3 " + ", and the section B and (paragraph 3) " * 200 + "!",
    "the section B and the section C, " * 200 + "paragraph 3!",
])
def test_a_long_subject_is_read_at_once_and_never_as_a_heading(subject):
    begun = time.perf_counter()
    for verb in ("shall be deleted.", "shall be replaced by the following:"):
        reading = read_clause(f"{subject} {verb}")
        assert reading is not None and reading.kind in ("unclear", "paragraphs")
        assert reading.effect == "amended"
    assert time.perf_counter() - begun < 0.5


@pytest.mark.parametrize("after", [
    " deleted" * 300, " the following" * 300, " by the following" * 300, ", and deleted" * 300,
    " as under" * 300, " " * 300,
])
def test_a_long_end_of_a_clause_is_read_at_once(after):
    begun = time.perf_counter()
    assert read_clause(f"Paragraph 3 shall be deleted{after} !").effect_on("3") == "amended"
    assert time.perf_counter() - begun < 0.5


@pytest.mark.parametrize("line", [
    "In exercise of the powers conferred by " + "section 45 of the act and " * 4000 + "more",
    "Non-Banking " + "Core Companies of " * 4000,
    "Reserve Bank of India (" + "Core Companies, " * 4000,
    "The Directions shall come into force " + "with effect from January 1, 2027 " * 4000,
    "(1) A new section shall be inserted" + " ," * 4000 + "more",
    "(1) Section A" + " " * 4000 + "shall be deleted.",
    "(1) Section A" + ", Section B" * 4000 + " shall be deleted.",
])
def test_a_long_line_is_compared_with_the_templates_at_once(line):
    start = time.perf_counter()
    assert not plain(line)
    read_clause(line)
    assert time.perf_counter() - start < 2


def test_a_long_quotation_between_two_verbs_is_passed_at_once():
    begun = time.perf_counter()
    said = f"Paragraph 3 shall be replaced by '{'word ' * 1000}' {{}} paragraph 4 shall be deleted."
    assert len(clauses_of(said.format("and"))) == 2
    assert len(clauses_of(said.format("then"))) == 1
    assert time.perf_counter() - begun < 0.5


def test_a_heading_longer_than_any_of_rbis_is_not_taken_for_one():
    name = "(1) Heading of Section A1{} of Chapter II shall be renamed as 'Agents'."
    assert read_clause(name.format("")).kind == "heading"
    snap, _ = built(12939, docs=[clauses(name.format(".1" * 150))])
    assert warned(snap, HFC)


# ------------------------------------------------------------------ a slot takes known values only

GONE = "(1) Paragraph 150 shall be deleted."


def beside(*words: str) -> tuple[dict[str, str], list[str]]:
    """The marks and warnings on 12939 of a page with ``words`` as its clauses."""
    snap, result = built(12939, docs=[clauses(*words)])
    assert not result.failed
    return effects(snap, HFC), warned(snap, HFC)


@pytest.mark.parametrize("clause", [
    "Section B Upper Layer Companies Only and paragraph 150 shall be deleted.",
    "The sub-section A.10 Upper Layer Companies Only (paragraph 150) shall be deleted.",
    "Section B, UL and paragraph 150 shall be deleted.",
    "Section UL and paragraph 150 shall be deleted.",
    "(HFCs) Paragraph 150 shall be deleted.",
    "Only) Paragraph 150 shall be deleted.",
    "In Chapter X on 'Upper Layer Companies Only', paragraph 150 shall be deleted.",
    "Paragraph 150 shall be deleted 'for HFCs in the Upper Layer only'.",
    "Paragraph 150 shall be deleted: 'for HFCs in the Upper Layer only'.",
    "Paragraph 150 shall be replaced with 'the rule for HFCs in the Upper Layer only'.",
])
def test_words_beside_a_deletion_that_are_no_known_title_are_left_over(clause):
    marks, warnings = beside(clause)
    assert marks == {"150": "amended"} and warnings


@pytest.mark.parametrize("clause", [
    # 13494, 13673, 13672 and 13255
    ("In Chapter-X on 'Fair Practices Code', the sub-sections A.10 Advertising, Marketing and Sales "
     "(paragraph 150) and A.11 Code of Conduct for DSAs/DMAs (paragraph 151) shall be deleted."),
    "The sub-section A.15 Guidelines for engaging Recovery Agents and paragraphs 150 to 151 shall be deleted.",
    ("The section I on 'Responsibilities of Recovery Agents of the NBFC' and the paragraphs 150 to 151 "
     "thereunder shall be deleted."),
    "The existing section B, sub-sections A.1 and A.2, and paragraphs 150 to 151 shall be deleted.",
    "Subsections A2 and A3 including paragraphs 150 and 151 shall stand deleted.",
])
def test_a_title_of_a_held_page_is_not_left_over(clause):
    assert beside(clause) == ({"150": "deleted", "151": "deleted"}, [])


@pytest.mark.parametrize("other", [
    "(2) Paragraph 150 shall be read as deleted for HFCs in the Upper Layer only.",
    "(2) Paragraph 150 shall be amended only for HFCs in the Upper Layer.",
    ("(2) After paragraph 150, which stays for HFCs in the Base Layer, the following paragraph 150A "
     "shall be inserted:"),
    "(2) Paragraph 151 shall be amended for HFCs in the Upper Layer.",
    "(2) Section B shall be modified as 'Rules for the Upper Layer'.",
    "(2) A new Section AA shall be inserted in place of Section A.",
    "(2) In Chapter III on 'Conduct', the Section I shall stand modified as 'Duties of Agents'.",
    "(2) Part D of Chapter X shall be deleted.",
    # of a known form, but of the same paragraph
    "(2) In paragraph 150, sub-paragraph (4) shall be deleted.",
    "(2) In paragraphs 149 to 151, an Explanation shall be added as under:",
    "(2) Paragraph 150 shall be substituted by the following, namely:",
    "(2) Paragraph 150 shall be inserted as below",
    "(2) In paragraph 150,",
])
def test_nothing_is_certain_beside_a_clause_of_no_known_form_or_on_the_same_paragraph(other):
    new = "(1) Paragraph 150 shall be substituted by the following, namely:"
    assert beside(new) == ({"150": "replaced"}, [])
    firsts = [GONE] if new[4:] == other[4:] else [GONE, new]  # the same clause twice is no conflict
    for words in [w for first in firsts for w in ((first, other), (other, first))]:
        marks, warnings = beside(*words)
        assert marks["150"] == "amended" and warnings, words


@pytest.mark.parametrize("other", [
    # 13672 puts new text after a paragraph it deletes
    "Further, the following section and paragraphs shall be inserted after paragraph 150, namely:",
    "(2) After paragraph 150, a new sub-section shall be inserted as under, namely:",
    "(2) In paragraph 151, sub-paragraph (4) shall be deleted.",
    "(2) Paragraph 150 shall be deleted.",
])
def test_a_clause_of_a_known_form_on_something_else_sets_no_limit(other):
    marks, warnings = beside(GONE, other)
    assert marks["150"] == "deleted" and warnings == []


def test_the_items_of_one_paragraph_are_told_apart():
    from inforce.graph.amend_clauses import conflict

    gone = "The sub-paragraphs 7(7) and 7(8) shall be deleted."
    assert conflict(gone, "In paragraph 7(7), an Explanation shall be added as under:")
    assert conflict(gone, "In paragraph 7, an Explanation shall be added as under:")
    assert not conflict(gone, "In paragraph 7(6), an Explanation shall be added as under:")
    assert not conflict("In paragraph 7(6), an Explanation shall be added as under:", gone)
    assert conflict("Paragraphs 5 to 9 shall be deleted.", "Paragraph 6A shall be amended.")


@pytest.mark.parametrize("clause", [c for _, _, c in entries(CLAUSES)])
def test_no_clause_form_holds_a_limit(clause):
    """A limiting phrase at any place of any clause form leaves nothing certain beside it."""
    from inforce.graph.amend_clauses import known_clause

    for last in (False, True):
        line = filled(clause, last)
        for slot, words in (("<list>", "paragraph 160"), ("<item>", "(4)")):
            line = line.replace(slot, words)
        assert known_clause(line), line
        words = line.split()
        for phrase in ("for HFCs in the Upper Layer", "only", "save old loans", "from April 1, 2028", "not"):
            for at in range(len(words) + 1):
                limited_ = " ".join([*words[:at], phrase, *words[at:]])
                assert not known_clause(limited_), limited_
        assert any(unexplained(clauses(GONE, f"{line} for HFCs in the Upper Layer"))), line


GROUP_LINES = {  # the Directions each was read with
    "All Housing Finance Companies (HFCs)": {HFC},
    "All Core Investment Companies (CICs)": set(),
    "All Non-Banking Financial Companies (NBFCs)": set(),
    ("There is a need to amend the Directions based on a review of regulations applicable to NBFCs in "
     "the Upper Layer under the Scale Based Regulatory Framework for NBFCs."): set(),
    ("2. Accordingly, in exercise of the powers conferred under Sections 45L and 45MA of the Reserve "
     "Bank of India Act, 1934, and of all powers enabling it in this behalf, the Reserve Bank having "
     "considered it necessary in the public interest, and being satisfied that, for the purpose of "
     "enabling the Reserve Bank to regulate the financial system to the advantage of the country so to "
     "do, hereby, issues to every HFC the following Amendment Directions."): {HFC},
}


@pytest.mark.parametrize("md", [HFC, RBC])
@pytest.mark.parametrize("line", GROUP_LINES)
def test_a_line_that_names_a_group_is_harmless_only_with_the_directions_it_was_read_with(line, md):
    marks, warnings = says_whom(md, line)
    whole = md in GROUP_LINES[line]
    assert marks == {SAMPLE[md][1]: "deleted" if whole else "amended"} and bool(warnings) != whole


def test_no_untied_template_names_a_group():
    for page, tied, line in KNOWN:
        if tied is None:
            assert re.search(r"\b(?:all|every|to|across|for)\s+(?:NBFC|HFC|CIC|SPD|MGC|Non-Banking|Housing|"
                             r"Core|Mortgage|Standalone)", line) is None, (page, line)


@pytest.mark.parametrize("title", [
    "Reserve Bank of India (Housing Finance Companies Excluding Base Layer) Directions, 2025",
    "Reserve Bank of India (Housing Finance Companies - Upper Layer Only) Third Amendment Directions, 2026",
    "Reserve Bank of India (Housing Finance Companies) Directions, 2031",
    "Non-Banking Financial Companies Upper Layer Only (Reserve Bank) Directions, 1998",
    "Non-Banking Financial Companies Prudential Norms (Reserve Bank) Directions, 2031",
])
def test_a_title_that_no_directions_have_is_no_plain_line(title):
    assert not plain(title) and not plain(f"Please refer to {title}.")
    marks, warnings = beside(GONE)
    assert (marks, warnings) == ({"150": "deleted"}, [])
    snap, _ = built(12939, docs=[opened_with(title)])
    assert effects(snap, HFC) == {"150": "amended"} and warned(snap, HFC)


@pytest.mark.parametrize("title", [
    "Reserve Bank of India (Housing Finance Companies) Directions, 2025",
    "Reserve Bank of India (Housing Finance Companies) Fourth Amendment Directions, 2027",
    "Reserve Bank of India (Non-Banking Financial Companies - Governance) Directions",
    "Non-Banking Financial Companies Prudential Norms (Reserve Bank) Directions, 1998",
])
def test_a_title_that_directions_have_is_a_plain_line(title):
    assert plain(title) and plain(f"Please refer to {title}.")


@pytest.mark.parametrize("line", ["\u0915\u0947\u0935\u0932 \u0905\u092a\u0930 \u0932\u0947\u092f\u0930",
                                  "150", "150.", "*", "(2)", "\u2260 150"])
def test_a_line_without_latin_letters_warns(line):
    marks, warnings = beside(GONE, line)
    assert marks == {"150": "amended"} and warnings
    snap, _ = built(12939, docs=[opened_with(line)])
    assert effects(snap, HFC) == {"150": "amended"} and warned(snap, HFC)


def test_the_bare_lines_of_held_pages_do_not():
    assert all(plain(x) for x in ("3(1).", "3(2).", '"'))  # 13255 twice, 419


@pytest.mark.parametrize(("end", "whole"), [
    (", under paragraph 3(3)(v);", True), (", under second proviso to paragraph 3(2)(i); and", True),
    (", under paragraph 3(3)(vi) and the proviso to paragraph 3(3);", True),
    (", under paragraph 3(3)(v), for HFCs in the Upper Layer;", False), (" for the Upper Layer;", False),
])
def test_an_item_of_a_list_of_directions_that_says_more_than_its_title(end, whole):
    """As 13407 lists them."""
    item_ = ("(i) Reserve Bank of India (Non-Banking Financial Companies - Credit Facilities) Directions, "
             f"2025{end}")
    doc = clauses(GONE, "(2) The words 'a' in the following Directions shall be replaced by 'b':", item_)
    found = [t for _, t in unexplained(doc)]
    assert (item_ in found) != whole
    if not whole:
        snap, _ = built(12939, docs=[doc])
        assert effects(snap, HFC) == {"150": "amended"} and warned(snap, HFC)


def second_statement(when: str) -> tuple[Doc, str]:
    """13673 with a second amending statement, worded as in 706, that has a date of its own."""
    words = ("The Reserve Bank of India, having considered it necessary in the public interest and being "
             "satisfied that for the purpose of enabling the Bank to regulate the credit system to the "
             "advantage of the country, it is necessary to amend the Reserve Bank of India (Housing "
             "Finance Companies) Directions, 2025, in exercise of the powers conferred by Section 45L of "
             "the Reserve Bank of India Act, 1934, hereby directs that the said Directions shall, with "
             f"effect from {when}, be amended as follows, namely:")
    title = "Reserve Bank of India (Housing Finance Companies) Directions, 2025"
    doc = clauses(GONE)
    at = words.index(title)
    new = [text(doc.doc_id, 600, words, links=[Link(HFC, title, at, at + len(title))]),
           text(doc.doc_id, 601, "(1) Paragraph 151 shall be deleted.")]
    return dataclasses.replace(doc, paragraphs=doc.paragraphs + new), words


def test_the_paragraphs_of_a_second_statement_change_from_its_own_date():
    doc, _ = second_statement("April 1, 2028")
    snap, result = built(12939, docs=[doc])
    graph, later = Graph(snap), date(2028, 4, 1)
    para = {n: numbered(snap.doc(HFC), n).para_id for n in ("150", "151")}
    assert effects(snap, HFC) == {"150": "deleted", "151": "deleted"} and not result.failed
    assert [c.effective for c in graph.paragraph_changes[para["150"]]] == [FROM]
    assert [c.effective for c in graph.paragraph_changes[para["151"]]] == [later]
    assert graph.status_on(para["150"], FROM).status == "superseded"
    assert graph.status_on(para["151"], FROM).status == "in_force"
    assert graph.status_on(para["151"], later).status == "superseded"
    targets = result.report["amendments"]["all"][0]["targets"]
    assert [(t["effective"], list(t["paragraphs"])) for t in targets] == [
        ("2027-01-01", ["150"]), ("2028-04-01", ["151"])]


def test_a_second_statement_of_no_known_form_with_a_later_date_warns():
    doc = clauses(GONE)
    st = next(p for p in doc.paragraphs if p.text.startswith("4. These"))
    again = dataclasses.replace(st, para_id=f"{doc.doc_id}/0600", ordinal=600, links=[], text=st.text.replace(
        "shall modify", "shall, with effect from April 1, 2028, modify"))
    snap, _ = built(12939, docs=[dataclasses.replace(doc, paragraphs=[
        *doc.paragraphs, again, text(doc.doc_id, 601, "(1) Paragraph 151 shall be deleted.")])])
    assert "deleted" not in effects(snap, HFC).values() and warned(snap, HFC)


def test_a_limit_in_the_amending_statement_itself_warns():
    doc = clauses(GONE)
    doc = dataclasses.replace(doc, paragraphs=[dataclasses.replace(p, text=p.text.replace(
        " as under:", " as under, for HFCs in the Upper Layer:")) for p in doc.paragraphs])
    snap, _ = built(12939, docs=[doc])
    assert effects(snap, HFC) == {"150": "amended"} and warned(snap, HFC)


# ------------------------------------------------------------------ three checks of their own


@pytest.mark.parametrize("words", ["above", "aforesaid", "aforementioned", "these amendments",
                                   "said deletion", "these Directions"])
def test_a_clause_that_speaks_of_the_others_is_never_explained(words):
    """Each would be of a known form but for the words that point at the other clauses."""
    line = f"(2) Paragraph 151 shall be substituted by the following, namely: '{words}'"
    assert read_clause(line).effect == "replaced"
    assert any(unexplained(clauses(GONE, line)))
    assert not any(unexplained(clauses(GONE, line.replace(words, "a rule"))))


def test_two_statements_on_two_documents_have_no_one_page():
    from inforce.graph.amendments import linked_page, only_page, statements

    doc = clauses(GONE)
    st = next(p for p in doc.paragraphs if p.text.startswith("4. These"))
    for target, page in ((HFC, 12939), (RBC, None)):
        two = dataclasses.replace(doc, paragraphs=[*doc.paragraphs, dataclasses.replace(
            st, para_id=f"{doc.doc_id}/0600", ordinal=600,
            links=[dataclasses.replace(ln, target=target) for ln in st.links])])
        assert None not in [linked_page(x) for x in statements(two)]
        assert only_page(two) == page


def test_a_line_that_sets_a_paragraph_counts_only_under_the_statement():
    """"(i) In paragraph 4 of the Master Direction," above it is a line that nobody has explained."""
    line = "(i) In paragraph 151 of the Master Direction,"
    assert not any(unexplained(clauses(GONE, line)))
    assert [t for _, t in unexplained(opened_with(line))] == [line]


def test_each_clause_of_a_page_is_read_once(monkeypatch):
    """However many clauses are compared with one another: 40 that delete beside 40 that do not."""
    from inforce.graph import amend_clauses

    doc = clauses(*(f"({n}) Paragraph {n + 700} shall be deleted." for n in range(1, 41)),
                  *(f"({n}) In paragraph {n + 700}, sub-paragraph (4) shall be deleted."
                    for n in range(41, 81)))
    reads: list[tuple] = []
    forms: list[str] = []
    read, titled = amend_clauses._read, amend_clauses.titled
    monkeypatch.setattr(amend_clauses, "_read", lambda *a: (reads.append(a), read(*a))[1])
    monkeypatch.setattr(amend_clauses, "titled", lambda x: (forms.append(x), titled(x))[1])
    assert not any(unexplained(doc))
    assert len([r for r in reads if "shall be deleted" in r[0]]) == 80
    assert len([f for f in forms if "shall be deleted" in f]) <= 80


def test_a_reading_that_is_kept_cannot_be_changed():
    one = read_clause("Paragraph 150 shall be deleted.")
    assert one is read_clause("Paragraph 150 shall be deleted.")
    for thing, name in ((one, "effect"), (one.parts[0], "first")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(thing, name, "x")
    assert isinstance(one.parts, tuple) and isinstance(one.parts[0].path, tuple)
