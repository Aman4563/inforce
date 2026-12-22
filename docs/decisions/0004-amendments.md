# 0004: Amendments: which document, which paragraphs, and from when

An amending page is linked to the Direction it amends by what its amending statement says, in
this order: the title, the notification number, a link. The statement is the sentence that says
the page amends something; a link elsewhere, such as "Please refer to ...", decides nothing.

**No rule checks itself.** An edge is verified only if a second sign on RBI's pages names the
same document: the title in the text, the number with its date, a link, or a note at the end of
the Direction that names the amendment. Before this, the check read the same first link that had
made the edge, so an edge to the wrong page passed it.

**No guessing.** If two signs name different documents, if only one sign names any, or if we do
not hold or list the document, no edge is made. The build report lists the amendment under
`amendments`, with what it may be. A person can settle it in `config/amendments.md`; only ticked
lines count. If a page looks like an amendment and has neither an edge nor an entry in that
list, `inforce graph build` stops and writes nothing.

**Paragraphs.** Each clause is read for the paragraphs it deletes, replaces or changes in part.
Any limit ("deleted for NBFC-UL", "other than its proviso") makes it a change in part. If a
clause cannot be read, every hit of the document says "amended by ... from ...; paragraphs not
identified", and reads as upcoming until that date. Text after the clause in the same paragraph
makes it a change in part too, unless it only adds new paragraphs elsewhere.

**An amendment that ended.** Withdrawn or replaced before its date, it changes nothing. After its
date, nothing says whether the old paragraph came back, so the paragraph's status is unknown.

**Already in the wording.** An amendment in effect on or before the date in RBI's "(Updated as on
...)" is taken to be in the held wording, and gives no warning. This trusts RBI's date.
`tests/graph/test_wording_dates.py` tries it on the pages we hold: the new words of the earlier
amendments are in the held text, and those of the later ones are not. One could not be tried:
13379 adds to Annex I of 12961, which is not on RBI's page.

What this does not do: an amendment that RBI has published and we do not hold, or whose wording
is not recognised as an amendment at all, is not found.
