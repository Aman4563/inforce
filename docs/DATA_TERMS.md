# Data and terms

This project works from pages of the Reserve Bank of India (RBI). It publishes facts worked out from them and does not republish the pages: this repository holds short excerpts for its tests, and the site may show a few short quotes. This page records the terms it relies on, quoted from the sources, and what the project does about them.

## Terms (quoted)

**RBI**, from its Disclaimer and Website Policies (`https://www.rbi.org.in/Scripts/Disclaimer.aspx`, given as text because linking to RBI internal pages needs prior permission):

- Material "may be reproduced accurately and without modification, subject to appropriate acknowledgement of the RBI as the source".
- But: "caching and links to, and the framing of this Web Site or any of the contents are prohibited".
- Linking to an internal page needs prior permission. Linking to the home page needs written notice.

**SEBI**, from its [Website Policy](https://www.sebi.gov.in/website-policy.html):

- Material "may be reproduced free of charge after taking proper permission by sending a mail to us", with the source acknowledged.
- Deep links need "no prior permission", but SEBI asks to be informed.
- No framing; SEBI pages must open in a new window.

## What this project does

- The site does not publish RBI's pages. Its data files hold what the project worked out about the rules: dates, status, references, links between rules, paragraph numbers, titles of the pages held and search words. The files for a search by question hold one vector for each passage as well; the page with the dates does without them. They hold no passage or breadcrumb, no heading as such, and no list or count of the words of a passage. Circulars that are not held are given by number and date, without their titles. The build stops if any of them has 8 words in a row from a held page, titles apart. What can still be learned from them is in [decisions/0005-web-files.md](decisions/0005-web-files.md).
- The search words say on which subjects a rule is, so that a search finds it: 890 entries for 98 rules, 15,697 bytes in all. A language model wrote them, and nobody has confirmed them yet. Each has one to four words that occur in the rule, and 603 stand there just so, as "leverage ratio" does. The build stops if one has more words than four, or words that its rule doesn't have.
- The one place for RBI's words is a list of short quotes, each a whole sentence, exact, with any cut marked: at most 500 in all, 40 words each, and for each page at most 3 and at most 5% of its words. Of one paragraph at most half may be shown, and at least 20 words of three letters or more stand between two quotes of a page. A check enforces this. The list is empty so far.
- The evaluation questions in `eval/gold/items.jsonl` and their answers are in our own words: none has 8 words in a row from any page or list we hold, and a check stops the export otherwise. For each passage the file gives the document, the paragraph, the place in it and a SHA-256, not the text. The quotes stay on the owner's machine.
- Where the site shows facts and none of RBI's words, it says "Based on information from the Reserve Bank of India. Not endorsed by RBI." Beside each quote it says "Source: Reserve Bank of India. Reproduced without modification; not endorsed by RBI."
- No framing. The site sends `frame-ancestors 'none'`.
- No links into RBI pages until RBI gives permission. Until then the site shows RBI's reference numbers, and the address of a page as plain text, not as a link. The home-page link stays off until the written notice has been sent.
- SEBI is not published. The first release contains RBI only.
- The processed snapshot (the parsed text of the RBI pages) is not in this repo. It is built locally with `inforce parse` and stays local: RBI allows accurate reproduction with credit, but it also restricts caching and links, and the snapshot holds the text in another format. It will not be published unless that is settled, for example by a written reply from RBI. Raw files are never committed.
- The repo does hold short excerpts of RBI's pages, because the tests need RBI's real wording. The MIT licence does not cover them ([NOTICE](../NOTICE)). Of each page that could be measured, under half of the text is kept (12799 and 13778 were not measured, and 2671 is only a title). Each file that has an excerpt names RBI as the source and gives the page's address. A test fails if one does not (`tests/test_credits.py`). Earlier versions in the git history held more of three short notices: 7, 13170 and 13755.

## robots.txt

- RBI: `robots.txt` returns HTTP 418 "Unauthorised Access", so there is no crawl policy to read. HTML pages return 200 to an honest user agent. The project fetches slowly, with conditional requests, and stops at any challenge page.
- SEBI: `robots.txt` disallows only `/js` and `/css`.
- Neither site sends CORS headers, and both forbid framing.

## Not legal advice

Whether copyright exceptions apply was not verified. Nothing here is legal advice.

## Permission status

| Source | Requested on | Reply | Date |
|---|---|---|---|
| RBI | not yet sent | none | none |
| SEBI | not yet sent | none | none |
