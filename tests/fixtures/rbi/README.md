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
- `md12958.html` (Acceptance of Public Deposits; not a golden): the header, the full contents table, the "Chapter-I Preliminary" and "C. Definitions" headings, para 7, and definition (14) with clauses (i) to (iii), then the signature. The footnotes are left out. Clause (ii) is 361 tokens with the active embedder's tokenizer. Among the 56 research Directions, it is the only text paragraph (as opposed to a table row) over the chunker's 350-token limit, so the chunker tests split it (Task 8).

Graph fixtures (Task 9). Cut the same way as the goldens: whole elements of the main region, kept text unchanged, the archive year tree removed. Neither is a golden.

- `n13170.html` (Consolidation of Regulations - Withdrawal of circulars, November 28, 2025): the header (refs, date, title) and paras 1-4. Para 3 is the mass withdrawal ("9445 circulars listed in the Annex ... are withdrawn ... and are hereby repealed.") that every dated withdrawal edge quotes. The sign-off and the signature are left out.
- `md12965.html` (Registration, Exemptions and Framework for Scale Based Regulation): the header (refs, date, "Previous Versions", title), the "Chapter-VI - Repeal and Other Provisions" and "A. Repeal and saving" headings, and para 69, the repeal clause "relating to Registration, Exemptions and Framework for Scale Based Regulation ... stand repealed", which names no repealed document and links notice 13170 as the circular that communicated it. The contents table, every other paragraph and the footnotes are left out.
