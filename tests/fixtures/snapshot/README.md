# A small snapshot for the search tests

Eight cut documents, 20 stubs and their edges, in the format of `data/snapshot/rbi`. Written by `scripts/export_fixture_snapshot.py`; do not edit by hand.

- **Credit.** Source: Reserve Bank of India. Excerpts, text unchanged; not endorsed by RBI. The addresses are below. All text comes from pages already in `tests/fixtures/rbi` and `tests/golden`. The Digital Lending Directions are `nt12848.html` (paragraphs 1 to 3), and the withdrawal notice is `n13170.html`.
- **One edge is test data.** The edge that says the Credit Facilities Directions (12957) replaced the Digital Lending Directions (12848) has the extractor `test_data_not_owner_confirmed`. Its review is set to "confirmed" only so that the tests can show a replacement. It is an inference that no person has confirmed, RBI does not state it, and it must never be copied into real data.

| Document | Title | Page |
|---|---|---|
| rbi:md:12799 | Master Directions - Reserve Bank of India (Priority Sector Lending - Targets and Classification) Directions, 2025 (Updated as on September 11, 2026) | `https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12799` |
| rbi:md:12938 | Reserve Bank of India (Standalone Primary Dealers) Directions, 2025 (Updated as on March 10, 2026) | `https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12938` |
| rbi:md:12951 | Reserve Bank of India (Non-Banking Financial Companies - Securitisation Transactions) Directions, 2025 (Updated as on July 01, 2026) | `https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12951` |
| rbi:md:12957 | Reserve Bank of India (Non-Banking Financial Companies - Credit Facilities) Directions, 2025 (updated as on July 15, 2026) | `https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12957` |
| rbi:nt:12848 | Reserve Bank of India (Digital Lending) Directions, 2025 | `https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12848&Mode=0` |
| rbi:nt:13170 | Consolidation of Regulations - Withdrawal of circulars | `https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13170&Mode=0` |
| rbi:nt:13755 | Reserve Bank of India (Non-Banking Financial Companies - Securitisation Transactions) Amendment Directions, 2026 | `https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13755&Mode=0` |
| rbi:nt:13778 | Reserve Bank of India (Non-resident Investment in Debt Instruments) Directions, 2026 | `https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13778&Mode=0` |

The rows of `lists.jsonl` and `stubs.jsonl` are from RBI's lists of withdrawn circulars, `https://www.rbi.org.in/Scripts/NotificationUserWithdrawnCircular.aspx`, and from the links in these pages.
