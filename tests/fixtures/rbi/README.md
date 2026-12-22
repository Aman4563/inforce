# RBI test fixtures

Trimmed pages from www.rbi.org.in, reproduced for testing with acknowledgement to the Reserve Bank of India.

- `challenge.html`: the `<head>` of a bot-challenge response (carries `bobcmn` and `/TSPD/`).
- `md12943_a.html`, `md12943_b.html`: the same Master Direction page, cut to the top of its main region, from two fetches that differ only in the rotating `f5_cspm` script.
- `md_list.html`: the Master Directions listing, cut to the intro and a few rows, with its own `f5_cspm` script.
- `md_list.html` also carries the full Non-Banking Financial Companies and Payment and Settlement System sections, the Priority Sector Lending rows (ids 12799 and 11959, the latter superseded), and the first three Financial Market rows. Rows are copied unchanged from the live page.
- `amend.html`: the first 20 listing rows of the Amendment Directions by DoR page (this includes id 13755).
- `notif_rss.xml`: all 10 items of the notifications feed; the item descriptions are emptied, titles, links and dates are unchanged.
- `withdrawn.html`: the three withdrawn lists, each under its own `<h3>`. RRA 2.0: rows 1-5. Department of Regulation: rows 1-5, 44-45, 46-50 and 208 (an "@" row), 13 rows, plus the "@" footnote row. Department of Supervision: rows 1-5.
- `nt12848.html`: the Digital Lending Directions, 2025 (id 12848), cut to the title, reference, date and paragraphs 1-3 of Chapter I, with the first year of the page's archive menu (which sits inside the main region). Text is copied unchanged from the fetched page.

Golden pages for the page parser. Each keeps the page's main region with whole elements cut out; kept text is unchanged, and the archive year tree (navigation) is removed. The expected outputs are in `tests/golden/<doc>.json`; they were generated once by `parse_page` and checked by hand against the pages.

- `md12951.html` (Securitisation Transactions): the header (refs, date, "Previous Versions", title), the full contents table, Chapter I with section A and paras 1-2, Chapter II with section F and paras 26-27 (the two paragraphs n13755 substitutes), the signature and the one footnote. The page has no other table.
- `md12957.html` (Credit Facilities): the header, the full contents table, the "Chapter III - Digital Lending" heading with section A, para 6 and 6(1), the Chapter IV heading with para 31 (deleted: `31.<sup>3</sup>[*****]`, whose footnote mark must not read as "31.3"), the Chapter X heading with section A and para 112, the signature and the five footnotes.
- `md12799.html` (Priority Sector Lending): the cover letter (refs, the date with its three "Updated as on" lines, addressee, title, paras 1-2 with the unspaced `FIDD.CO.Plan.BC.5`, sign-off), the INDEX cut to its header and first three rows, the Directions' title, enacting sentence, CHAPTER - I, PRELIMINARY, para 1 and clauses 1.1-1.2 (with the spaced `FIDD.CO. Plan.BC.5`), and the Appendix "List of Circulars Consolidated" cut to its header and rows 1-10. The footnotes are left out.
- `n13755.html` (Securitisation amendment, November 23, 2026): the whole notice.
- `n13778.html` (Non-resident Investment in Debt Instruments, December 4, 2026): the header (refs, date, addressee, title), paras 4-5 and the sign-off.
- `md12938.html` (Standalone Primary Dealers): the header and the full contents table, para 19 with its risk-weight table cut to the header and 13 rows (the items under "(iii) Investments" and "(iv) Current assets" sit under a blank leading cell), para 48 and the "as per the following formula:" paragraph with the formula image that follows it in its own `<div>`, the "Where:" lines, the signature and the three footnotes.
- `md13590.html` (Fraud Risk Management; not a golden): the header, the Chapter VI and Chapter VIII headings with paras 45 and 57 (the only research-page paragraphs with an e-mail address: the RBI's own, so they are kept), the bare signature and the footnotes.
- `md12958.html` (Acceptance of Public Deposits; not a golden): the header, the full contents table, the "Chapter-I Preliminary" and "C. Definitions" headings, para 7, and definition (14) with clauses (i) to (iii), then the signature. The footnotes are left out. Clause (ii) is 361 tokens with the active embedder's tokenizer. Among the 56 research Directions, it is the only text paragraph (as opposed to a table row) over the chunker's 350-token limit, so the chunker tests split it.

Graph fixtures, used by the supersession-graph tests. Cut the same way as the goldens: whole elements of the main region, kept text unchanged, the archive year tree removed. None is a golden.

- `n13170.html` (Consolidation of Regulations - Withdrawal of circulars, November 28, 2025): the header (refs, date, title) and paras 1-4. Para 3 is the mass withdrawal ("9445 circulars listed in the Annex ... are withdrawn ... and are hereby repealed.") that every dated withdrawal edge quotes. The sign-off and the signature are left out.
- `md12965.html` (Registration, Exemptions and Framework for Scale Based Regulation): the header (refs, date, "Previous Versions", title), the "Chapter-VI - Repeal and Other Provisions" and "A. Repeal and saving" headings, and para 69, the repeal clause "relating to Registration, Exemptions and Framework for Scale Based Regulation ... stand repealed", which names no repealed document and links notice 13170 as the circular that communicated it. The contents table, every other paragraph and the footnotes are left out.
- `md12616.html` (Bharat Bill Payment System, February 29, 2024): the header (refs, date, addressee, salutation, title), the cover letter's paras 1-4 (para 1 cites the circular being replaced; para 4 "shall supersede the regulations cited in para 1", a supersede sentence that names no document), and section 9, "Following guidelines and circulars ... have been superseded by these Directions:", with its table of four circulars. The sign-off, the signature and the rest of the Directions are left out.

Repeal-list fixtures, used by the supersession-graph tests: Directions whose repeal paragraph says "the following circulars ... stand repealed" and lists them. Cut the same way: whole elements of the main region, kept text unchanged, the archive year tree removed. None is a golden.

- `md13374.html` (Digital Payments - E-mandate Framework, 2026): the header (refs, date), and the "11. Repeal" heading, its sentence ("... the instructions/guidelines contained in the following circulars, issued by the Reserve Bank stand repealed.") and the whole table after it: a header row and eight rows, each naming a circular by ref inside a link to its page, except row 5, a clarification to IBA that names none. The index, every other section and the footnotes are left out.
- `md13502.html` (Master Directions on Authorisation to operate a Payment System): the header (refs, date, title), and the "10. Repeal and Other Provisions" heading, para 10.1 ("... the following guidelines/ directions issued by the Reserve Bank, stands repealed (list as provided below). ...") and the whole table after it. Its dates are written day first ("15.10.2019"), each link sits in the subject column rather than around the ref, and row 1 is a press release. The contents table and every other section are left out.
- `md12896.html` (Master Direction on Regulation of Payment Aggregator): the header (refs, date, "Previous Versions", addressee, salutation, title), and the "Chapter VI" and "Repeal and Savings" headings, para 19 ("The following circulars are hereby repealed except for an existing PA - CB which had applied ..."), its lettered items a-c, each an A.P. (DIR Series) circular linked to its page, and para 20. Every other chapter, the annexures and the footnotes are left out.
- `n12620.html` (Amendment to the Credit Card and Debit Card Directions, 2024): the header (refs, date, addressee, title), and the "III. Repeal of circular/paragraph" heading, its sentence ("The following circular/paragraph stands repealed ...") and the whole table after it: two circulars, then "Paragraph 60 and Annex XVII of the Master Direction ... Scale Based Regulation) Directions, 2023", which repeals part of that Direction only.
- `md13761.html` (Cash Withdrawal Transactions Directions, 2026): the header (refs, date, addressee, title), and the "10. Repeal" heading, its sentence, the table's header row and rows 14 to 16. Row 15's subject is "Para 5 and 6 of Prepaid Payment Instruments ...". The other 14 rows are left out.

Header-layout fixtures, used by the page-parser tests: one page per way a header states its date, and one per way a page cannot be read. Cut the same way: whole elements of the main region, kept text unchanged, the archive year tree removed. None is a golden.

- `md10567.html` (Standalone Primary Dealers, 2016): the date is right-aligned and bold. The header (refs, date with its "Updated as on" lines, title), the enacting paragraph, the full contents table (its first row, "Subject", is a link target with no href) and paragraph 1.
- `n7203.html` (Rating of Fixed Deposits by Brickwork, May 11, 2012): the ref lines are bold and the date is not. The header (refs, date, addressee, salutation, title) and paragraph 4.
- `n7205.html` (Infrastructure Finance Companies, May 11, 2012): the date is written "May 11 , 2012". The header only.
- `n480.html` (Ceiling on rate of interest, October 31, 2001): the date is a line of its own, not right-aligned. The header (ref, date, addressee, salutation, title) and paragraph 2.
- `n882.html` (Notification 159, October 1, 2002): the date ends the "Notification No. ... dated ..." line. The letterhead, that line and the enacting paragraph.
- `n2671.html` (Submission of returns by MNBCs): a title and an empty body, as the site serves it. The whole region.
- `n5084.html` (Miscellaneous Non-Banking Companies, July 1, 2009): the whole document sits in one cell of a two-row table. The cell is cut to its header.
- `n7.html` (Notification 130, December 18, 1998): no date in the header, only in the title. The whole notification.
- `n7392.html` (Master Circular on NBFC-MFIs, July 2, 2012): a circular that reproduces the 2011 Directions. The header, and the Directions' "Short title and commencement" heading with its two clauses ("with effect from December 2, 2011").

Bundled-page fixtures, used by the supersession-graph tests: a repeal list that names one notification on a page holding several. Cut the same way.

- `n224.html` (Notification Nos. 134-140 on NBFCs, January 13, 2000): seven notifications on one page. The letterhead, and the heading and enacting paragraph of Nos. 134 and 135.
- `md10563.html` (Acceptance of Public Deposits, 2016): the header (refs, date, title), paragraph 44 (the repeal clause) and its table's header row and rows 6, 7 and 14. Row 6 is a circular; row 7 is Notification 134, linked to page 224; row 14 is Notification 170, linked to page 1281, which RBI's own list knows by Notification 172.

Annexed-list fixtures, used by the supersession-graph tests: repeal lists that are not under "the following circulars". Cut the same way.

- `n12848.html` (Digital Lending, 2025): the header (refs, date, title), the commencement sub-paragraph, para 30(i) ("... the circulars mentioned in the Annex - III issued by RBI stand repealed.") and Annex III with its table of three circulars.
- `md12898.html` (Authentication mechanisms, 2025): the header, "3. Effective Date" ("... shall ensure compliance with these directions by April 01, 2026 ..."), "11. Repeal" and Annexure-2 with its table of eight circulars.
- `md13751.html` (Cyber Resilience, non-bank PSOs, 2026): the header, para 3 (in effect at once for large and medium operators, from April 01, 2028 for small ones), "58. Repeal" with its table of six circulars, and the next table's first row.
- `md12896_annex.html` (Payment Aggregator): the header, para 21 ("Save as provided herein, circulars listed in Annexure-3 stands repealed ...") and Annexure-3 with its table of three circulars. The rest of this page's repeal chapter is in `md12896.html`.
- `md13752.html` (Domestic Money Transfer, 2026): the header and "Chapter III - Repeal", "the following circulars ... stand subsumed in these Directions and repealed", with its table of two circulars.
- `n12300.html` (Credit Card and Debit Card, 2022, updated as on March 07, 2024): the header, para 1(b) (in effect from July 01, 2022), and para 34 with its table of 21 circulars, its list of repealed paragraphs, and the sentence that deems the circulars in force "during the relevant periods". The section heading carries the page's amendment mark; two rows were added by an amendment of March 07, 2024.
- `md12156.html` (Prepaid Payment Instruments, 2021): the header, para 20, the first five rows of Annex-1 Table 1 (circulars consolidated) and Table 2 (circulars "partially consolidated (to the extent they are applicable ...)").

Amendment excerpts, used by the amendment tests.

- `amendments.json`: 19 amending pages and nine of the Directions they amend, as parsed, written by `scripts/export_amendment_fixture.py`. Whole paragraphs are left out, so that each excerpt is under half of its page; the text of those kept is unchanged. Of an amendment: the paragraphs that say what it amends, from when and how, and those that open or close quoted new text. Of a Direction: the title, the numbered paragraphs in question without what stands under them (but for paragraph 7 of 12942), and the endnotes that name one of these amendments.
