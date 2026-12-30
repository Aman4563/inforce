"""Pages that are not the rule itself: the text that they announce or enclose is in a file of RBI's that is not held.

Such a page says that a notification "is enclosed", or that Directions are "hereinafter specified", and then ends.
On most pages the text follows. Whether it does is told by its words: a text of RBI's that orders something has a
"shall" or a "hereby", and a letter's closing lines, or a form to be filled in, have neither.
"""

from __future__ import annotations

import re
from typing import Literal

from inforce.models import Doc

_GIVES = re.compile(
    r"\b(?:enclosed(?!\s+(?:format|form)\b)|we\s+enclose|(?:is|are)\s+attached|forwarded\s+herewith|hereinafter\s+specified)\b",
    re.IGNORECASE)
_ORDERS = re.compile(r"\b(?:shall|hereby)\b", re.IGNORECASE)


def encloses(doc: Doc) -> Literal["cover", "letter"] | None:
    """Whether a page gives a text that does not stand on it, and what the page is then: a cover note, or a letter
    that says by itself what changes. Such a letter has numbered paragraphs before the one that gives the text."""
    at = next((n for n, p in enumerate(doc.paragraphs) if _GIVES.search(p.text)), None)
    if at is None or any(_ORDERS.search(p.text) for p in doc.paragraphs[at + 1:]):
        return None
    return "letter" if any(p.number for p in doc.paragraphs[:at]) else "cover"


def is_cover(doc: Doc) -> bool:
    return encloses(doc) == "cover"
