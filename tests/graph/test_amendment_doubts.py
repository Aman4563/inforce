"""Where an amendment leaves a doubt: a mark on the paragraph or a warning on the document,
never silence, and never a live rule shown as gone.

The clauses in ``clauses(...)`` are constructed. They stand under the real opening of an RBI
amendment (tests/fixtures/rbi/amendments.json) and are not RBI text."""

import dataclasses
from datetime import date

import pytest

from inforce.graph import amendment_report
from inforce.graph.amend_clauses import read_clause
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
    assert effects(snap, HFC) == {"150": "deleted"}  # and never its own paragraph 26
    # one sign names 12942, so it is left for a person, with the clause under it
    (entry,) = result.report["amendments"]["partly_resolved"]
    assert entry["unresolved"][0]["suggested"] == [RBC]
    name = line[10:line.index(", the following")]
    at = next(i for i, p in enumerate(doc.paragraphs) if p.text == line)
    doc.paragraphs[at] = dataclasses.replace(
        doc.paragraphs[at], links=[Link(RBC, name, 10, 10 + len(name))])
    snap, result = built(12942, docs=[with_numbers(HFC, "26"), doc])
    assert not result.failed
    assert effects(snap, HFC) == {"150": "deleted"} and effects(snap, RBC) == {"26": "deleted"}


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
    assert effects(snap, HFC) == {"151": "deleted"}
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
        ("(1) A new paragraph 149A shall be inserted after paragraph 149 and paragraph 151 "
         "shall be deleted."),
        "(2) Paragraph 152 shall be deleted, and in paragraph 153, a proviso shall be inserted.",
        ("(3) Paragraph 154 shall be deleted and paragraph 155A shall be inserted, except for "
         "HFCs in the Base Layer."))])
    assert effects(snap, HFC) == {"151": "deleted", "152": "deleted", "153": "amended",
                                  "154": "amended"}
    assert not result.failed


# ------------------------------------------------------------------ dates nothing states


def undated(*words: str, held: str = "150") -> tuple:
    """An amendment with no date of effect, issued before the date of the held wording."""
    doc = clauses("(1) Paragraph 150 shall be deleted.", *words)
    doc = dataclasses.replace(
        doc, effective=None, issued=date(2026, 8, 6),
        paragraphs=[p for p in doc.paragraphs if "come into effect" not in p.text])
    return built(12939, docs=[doc])


def test_an_assumed_date_is_logged():
    snap, result = undated()
    assert result.report["amendments"]["dates_assumed"] == [
        {"doc_id": "rbi:nt:13673", "date": "2026-08-06", "later": [], "warns": []}]
    assert warned(snap, HFC) == []


@pytest.mark.parametrize("words", [
    "5. These Directions shall be applicable from April 1, 2027.",
    "5. The Directions shall take effect on adoption or on April 1, 2027, whichever is earlier.",
    "5. They apply from adoption or the next review, whichever is earlier.",
])
def test_a_later_date_warns_and_is_not_taken_to_be_in_the_wording(words):
    snap, result = undated(words)
    (note,) = warned(snap, HFC)
    assert "its date of effect is not certain" in note and "rbi:nt:13673" in note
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
    assert effects(snap, HFC) == {"150": "deleted"}
    assert warned(snap, HFC) == [
        "amended by rbi:nt:13673 from 2027-01-01; paragraphs not identified"]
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
    assert effects(snap, HFC) == {"150": "amended", "151": "deleted"}
    assert result.report["amendments"]["partly_resolved"] == []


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
