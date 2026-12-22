# 0004: Amendments: which document, which paragraphs, and from when

An amending page is linked to the Direction it amends by what its amending statement says, in
this order: the title, the notification number, a link. The statement is the sentence that says
the page amends something; a link elsewhere, such as "Please refer to ...", decides nothing. A line
further down that names another Direction ("In the ... Directions, 2025, the following changes shall
be made:") sets the target of the clauses under it.

**No rule checks itself.** An edge is verified only if a second sign on RBI's pages names the
same document: the title in the text, the number with its date, a link, or a note at the end of
the Direction that names the amendment. One link is one sign, whatever its text says. Titles are
compared with the rows of RBI's lists as well as with the pages we hold. Before this, the check
read the same first link that had made the edge, so an edge to the wrong page passed it.

RBI's withdrawn lists have many rows with one title, each with a number of its own. If the text gives
a title and a number, the title is compared with that of the number's document. If they agree, the
number makes the link and the title confirms it. If they do not, nothing is linked: the second
notification of 8663 names the Non-Deposit Accepting companies and the number of the others.

**What the mark does not prove.** The check finds the signs with the same code that finds them for
the link. So "verified" means that the quote is on the page, that two separate facts on RBI's
pages name this document, and that none names another. It does not mean that a second program, or
a person, read the page and agreed: a mistake in how the code reads a title or a number would
pass both. The build compares the result with two sources that the reading does not use (below).

**No guessing.** If two signs name different documents, if only one sign names any, or if we do
not hold or list the document, no edge is made. The build report lists the amendment under
`amendments`, with what it may be. A person can settle it in `config/amendments.md`; only ticked
lines count. If a page looks like an amendment and has neither an edge nor an entry in that
list, `inforce graph build` stops and writes nothing.

**Two other sources.** The build also reads RBI's own list of amendments, and the endnotes of the
Directions we hold ("1 Inserted with effect from ..., vide ..."). If either names an amendment that
is neither linked nor logged, it stops too. A page may be named only in an endnote: it changed the
Direction as a consequence, and does not say so itself. That is logged, not linked, for the change
is in the wording. An amendment on RBI's list whose page we do not hold is logged, and every hit of
the Direction in its title says that the amendment is not held.

**Paragraphs.** Each clause is read for the paragraphs it deletes, replaces or changes in part. A
rule is shown as gone only if the clause names the whole of it in words known here. Anything else
before or after the number (a sub-section, an annex, a date, "for NBFC-UL", "other than its
proviso") makes it a change in part, and so does a later line of the page that limits the clause
("The above shall not apply to ..."). A change in part leaves the text in force with a mark.
"Sub-paragraph 7(7) shall be deleted" ends that sub-paragraph and marks the rest of paragraph 7,
past plain headings up to the next number. A sentence that names a paragraph and cannot be read
is logged, and every hit of the document says "amended by ... from ...; paragraphs not
identified", or names the paragraph if its text is not held, and reads as upcoming until that
date. New text that RBI prints without quotation marks may be taken for such a sentence, so this can
warn too often. If the change is to an annex that is not on RBI's page, the note names the annex.

**From when.** If the page does not say, its own date is used, and that is logged. If it also gives a
later date near "applicable", "effect" or "force", or says "whichever is earlier", the change is not
taken to be in the held wording and every hit warns, unless an endnote of the Direction names
the amendment.

**An amendment that ended.** Withdrawn or replaced before its date, it changes nothing. After its
date, nothing says whether the old paragraph came back, so the paragraph's status is unknown.

**Already in the wording.** An amendment in effect on or before the date in RBI's "(Updated as on
...)" is taken to be in the held wording, and gives no warning. This trusts RBI's date.
`tests/graph/test_wording_dates.py` tries it on the pages we hold: the new words of the earlier
amendments are in the held text, and those of the later ones are not. One could not be tried:
13379 adds to Annex I of 12961, which is not on RBI's page.

What this does not do: an amendment is not found if we do not hold its page and RBI's list of
amendments does not have it under the title of a Direction we hold, or if its page is held and its
wording is not recognised as an amendment at all.
