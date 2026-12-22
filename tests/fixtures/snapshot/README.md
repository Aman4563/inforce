# A small snapshot for the search tests

Eight cut documents, 20 stubs and their edges, in the format of `data/snapshot/rbi`. Written by `scripts/export_fixture_snapshot.py`; do not edit by hand.

- **Source.** Reserve Bank of India. Reproduced for testing without modification, apart from the cuts; not endorsed by RBI. All text comes from pages already in `tests/fixtures/rbi` and `tests/golden`. The Digital Lending Directions are `nt12848.html` (paragraphs 1 to 3), and the withdrawal notice is `n13170.html`.
- **One edge is test data.** The edge that says the Credit Facilities Directions (12957) replaced the Digital Lending Directions (12848) has the extractor `test_data_not_owner_confirmed`. Its review is set to "confirmed" only so that the tests can show a replacement. It is an inference that no person has confirmed, RBI does not state it, and it must never be copied into real data.
