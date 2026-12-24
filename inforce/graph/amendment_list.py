"""What a person read an amendment to amend, where the rules leave it open: a checklist.

Each line of the file (``config/amendments.md``) is one decision:

    - [ ] rbi:nt:709 amends rbi:nt:1113
    - [x] rbi:nt:421 amends nothing we list

Only a ticked line counts. An unticked line is a suggestion, and the build neither uses it nor
stops listing the amendment as unresolved. "nothing" says that the document amends nothing that
is held or listed. A ticked line that cannot be read stops the build.
"""

from __future__ import annotations

import re
from collections.abc import Container
from pathlib import Path

_LINE = re.compile(r"\s*[-*]\s*\[(?P<tick>[ xX])\]\s*`?(?P<src>rbi:[^\s`]+)`?\s+amends\s+"
                   r"(?:`?(?P<dst>rbi:[^\s`]+)`?|(?P<none>nothing)\b)")
_TICKED = re.compile(r"\s*[-*]\s*\[[xX]\]")


def read_decisions(path: str | Path, held: Container[str]) -> dict[str, list[str]]:
    """The ticked lines: document id to the ids it amends, or to an empty list for "nothing".
    A file that is not there holds none. ``ValueError`` names a ticked line that is not in the
    form above, contradicts another, or names an id that is neither ``held`` nor of a row of RBI's
    lists (``rbi:wd:``). The build finds whether there is such a row."""
    p = Path(path)
    out: dict[str, list[str]] = {}
    if not p.exists():
        return out
    nothing: set[str] = set()
    # not splitlines: a title may hold U+2028, and what follows it is not a line the owner ticked
    for n, line in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
        if not _TICKED.match(line):
            continue
        m = _LINE.match(line)
        if m is None:
            raise ValueError(f"{p}:{n}: not of the form '- [x] <id> amends <id>'")
        src, dst = m["src"], m["dst"]
        for node in (src, dst):
            if node is not None and node not in held and not (
                    node == dst and node.startswith("rbi:wd:")):
                raise ValueError(f"{p}:{n}: {node} is not held")
        targets = out.setdefault(src, [])
        if dst is None:
            nothing.add(src)
        elif dst not in targets:
            targets.append(dst)
        if src in nothing and targets:
            raise ValueError(f"{p}:{n}: {src} amends nothing, and it amends {targets[0]}")
    return out
