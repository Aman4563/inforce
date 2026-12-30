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
`amendments`, with what it may be, and if that is one held document, every hit of it says that the
amendment may change it. A person can settle it in `config/amendments.md`; only ticked
lines count. If a page looks like an amendment and has neither an edge nor an entry in that
list, `inforce graph build` stops and writes nothing.

**Two other sources.** The build also reads RBI's own list of amendments, and the endnotes of the
Directions we hold ("1 Inserted with effect from ..., vide ..."). If either names an amendment that
is neither linked nor logged, it stops too. A page may be named only in an endnote: it changed the
Direction as a consequence, and does not say so itself. That is logged, not linked, for the change
is in the wording. An endnote does not show that the page itself was read, so it does not count as
an entry for it. An amendment on RBI's list whose page we do not hold is logged, and every hit of
the Direction in its title says that the amendment is not held.

**Paragraphs.** Each clause is read for the paragraphs it deletes, replaces or changes in part. A
rule is shown as gone only if the clause names the whole of it in words known here. Anything else
before or after the number (a sub-section, an annex, a date, "for NBFC-UL", "other than its
proviso") makes it a change in part. A change in part leaves the text in force with a mark.
"Sub-paragraph 7(7) shall be deleted" ends that sub-paragraph and marks the rest of paragraph 7,
past plain headings up to the next number. A sentence that names a paragraph and cannot be read
is logged, and every hit of the document says "amended by ... from ...; paragraphs not
identified", or names the paragraph if its text is not held, and reads as upcoming until that
date. RBI often prints new text without quotation marks. A line is taken as new text if it begins as the
clause above it says ("Paragraph 8A shall be inserted as under:", then "8A. ..."). Any other such
text is taken for a line nobody has explained, so this can warn too often: 12 of the 40 linked
amendments of 2025 and 2026 would have warned before their text was in the wording. If the change is to an annex that is not on RBI's page, the note names the annex.

**A repeal of a part.** A row of a list of repeals can end one paragraph and leave the rest. That is an
amendment, so the document gets an AMENDS edge from the day of the list. The row names it as any other
row does, by its number or by a link. Two rows of the held pages are like that: 12620 ends paragraph 60
and Annex XVII of 12550 from March 7, 2024, and 13761 ends paragraphs 5 and 6 of a circular of 2021 from
November 27, 2026. We hold the text of neither part. So the card says what ended, and no passage is
marked. If the sentence over the list makes an exception, there is no edge.

**A line that nobody has explained.** Any other line of the page may limit its clauses ("Clause (1)
shall take effect on April 1, 2028", "All Housing Finance Companies (excluding Base Layer)"). The ways
to say so cannot be listed, so the harmless lines are. A line outside the clauses is harmless only if
the whole of it, from the first word to the last, is one of the templates in
`inforce/graph/amend_lines.py`. Each template is a line of a held page, whose number stands beside
it. A slot takes known values only: the title of Directions on RBI's list or on a held page
(`DIRECTIONS` in that file), a date, a reference number, sections of Acts, and "at once" or "from" a
date. A line that names a group of companies ("All Housing Finance Companies (HFCs)") is harmless only
on a page that amends the Directions it was read with, since elsewhere it may set a limit. This is so for the head of the
letter, its reasons, the powers used, the short title, the commencement, and all that stands below
the clauses. Any other line makes each deletion and replacement of the page a change in part, and the
document warns. That includes harmless wording not seen before, until it is read and added. A language
model read the lines that are templates now, and nobody has confirmed yet that they are harmless.

Four held pages (13493, 13494, 13672 and 13673) say that new instructions are for "all NBFCs, excluding
..." some kinds of company. That says whom the new instructions are for. It does not limit the clauses
below, which have no condition ("shall be deleted and substituted"). These sentences are tied too:
12942 for 13493 and 13672, 12939 for 13494 and 13673. A page amends one document for certain only if
every amending statement of it links that document, and nothing further down names or links another. A
letter addressed to a limited group ("All NBFCs (excluding RNBCs)") is not a template.

**A clause with words left over.** A deletion or replacement is certain only if the whole clause has a
form that is known, with nothing left over: "Paragraphs 26, 27 and 89 to 97 shall be deleted". "...
shall be deleted, save where the borrower is an individual" has words left over. They may limit more
than that clause, so the page is treated as one with an unexplained line.
So do a section's name that no held page has ("Section B Upper Layer Companies Only"), and words in
quotation marks after the verb.

**Other clauses beside a deletion or replacement.** If a page deletes or replaces a whole paragraph or
item, each of its other
clauses must be, from the first word to the last, one of the forms in `CLAUSES`
(`inforce/graph/amend_clauses.py`), each from a held page. Otherwise it may say for whom the paragraph
goes: "Paragraph 150 shall be amended only for HFCs in the Upper Layer". And no other clause may change
the same paragraph, whatever its form; new text put after it is no change. In any other case nothing on
the page is certain, and the document warns.

**Two amending statements.** What each governs changes from the date that statement gives.

Known limits:

- A limited deletion of only a part of a paragraph ("clause (i) of paragraph 150 shall be deleted for
  small HFCs") marks the paragraph as changed in part, but gives no document warning.
- Quoted text after a dash ("replaced by the following - '...'") counts as new text.
- Quoted new text is not checked for limits, or for sentences about a deleted paragraph.
- A part deleted beside the whole ("Paragraph 150 shall be deleted." and "Sub-paragraph 150(1) shall be
  deleted.") leaves the deletion of the whole certain.

**Other Directions on the page.** A line that
names another Direction, and does not just cite it, is taken to open a list of changes to it.

**Where a rule ends.** A deleted paragraph takes with it what follows, up to the next number with
its full stop. A line that only may begin a rule ("11B (i) No equipment leasing company ...",
"A. ...") ends what is certain: from there on the text is marked as changed in part.

**From when.** If no plain line of the page says from when, its own date is used and logged, nothing
it changes is shown as gone, and every hit warns, unless the page says that it takes effect at
once or an endnote of the Direction names the amendment.

**An amendment that ended.** Withdrawn or replaced before its date, it changes nothing. After its
date, nothing says whether the old paragraph came back, so the paragraph's status is unknown.

**Already in the wording.** An amendment in effect on or before the date in RBI's "(Updated as on
...)" is taken to be in the held wording. This trusts RBI's date. If the Direction has endnotes that
name its amendments and none names this one, every hit says so.
`tests/graph/test_wording_dates.py` tries it on the pages we hold: the new words of the earlier
amendments are in the held text, and those of the later ones are not. One could not be tried:
13379 adds to Annex I of 12961, which is not on RBI's page.

What this does not do: an amendment is not found if we do not hold its page and RBI's list of
amendments does not have it under the title of a Direction we hold, or if its page is held and its
wording is not recognised as an amendment at all.
