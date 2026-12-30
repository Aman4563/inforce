"""Pages that are not the rule itself: the text that they announce or enclose is in a file of RBI's that is not held.

Such a page says that a notification "is enclosed", or that Directions are "hereinafter specified", and then ends.
On most pages the text follows. Whether it does is told by its words: a text of RBI's that orders something has a
"shall" or a "hereby", and a letter's closing lines, or a form to be filled in, have neither.
"""

from __future__ import annotations

import re

from inforce.models import Doc

_GIVES = re.compile(r"\b(?:enclosed(?!\s+(?:format|form)\b)|forwarded\s+herewith|hereinafter\s+specified)\b", re.IGNORECASE)
_ORDERS = re.compile(r"\b(?:shall|hereby)\b", re.IGNORECASE)


def is_cover(doc: Doc) -> bool:
    """Whether a page gives a text that does not stand on it."""
    at = next((n for n, p in enumerate(doc.paragraphs) if _GIVES.search(p.text)), None)
    return at is not None and not any(_ORDERS.search(p.text) for p in doc.paragraphs[at + 1:])
