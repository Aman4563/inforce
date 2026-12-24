"""Work for a model that is not called from here: its prompt goes into a file, its answers come back
in one.

Such a model is given that file and nothing else of this project. So whoever drafts a question
cannot shape it to suit our own search, and whoever reads a draft does not know who wrote it or what
another reader said. A model on this machine gets the same prompts through ``inforce.llm``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Iterable
from pathlib import Path
from typing import Any

from inforce import llm

BACKEND = "answers"  # stands where a backend is named, when the answers came from a file

Item = dict[str, Any]


def render(prompt: Path, items: list[Item]) -> str:
    """The prompt for ``items``: what the file says before its first section, the sections named for
    the kinds (``type``) of item asked about, and the items, marked as data."""
    head, *parts = re.split(r"^## ", prompt.read_text(encoding="utf-8"), flags=re.MULTILINE)
    kinds = {i["type"] for i in items}
    rules = {p.split("\n", 1)[0].strip(): f"## {p.strip()}" for p in parts}
    if kinds - rules.keys():
        raise ValueError(f"{prompt} has no rules for {', '.join(sorted(kinds - rules.keys()))}")
    return "\n\n".join([head.strip(), *(r for k, r in rules.items() if k in kinds),
                        llm.untrusted_block(items)])


def prompts(items: list[Item], render: Callable[[list[Item]], str],
            files: int | None = None) -> list[str]:
    """What a model would be sent for ``items``: one prompt for every ``llm.BATCH_SIZE`` of them, or
    ``files`` prompts with some of every kind in each."""
    size = llm.BATCH_SIZE
    parts = ([items[i::files] for i in range(files)] if files else
             [items[i : i + size] for i in range(0, len(items), size)])
    return [f"{render(part)}\n\n{llm.INSTRUCTION}" for part in parts if part]


def write(texts: list[str], path: str | Path) -> list[Path]:
    """Write one file for each text: ``path``, or ``path`` with -1, -2 and so on for several."""
    path = Path(path)
    paths = [path] if len(texts) == 1 else [path.with_stem(f"{path.stem}-{n}")
                                            for n in range(1, len(texts) + 1)]
    path.parent.mkdir(parents=True, exist_ok=True)
    for p, text in zip(paths, texts, strict=True):
        p.write_text(text + "\n", encoding="utf-8")
    return paths


def read(path: str | Path) -> list[Any]:
    """The answers in a file: a JSON array with an object for each task."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"{path} cannot be read ({exc.strerror})") from None
    except ValueError as exc:
        raise ValueError(f"{path} is not JSON ({exc})") from None
    if not isinstance(data, list):
        raise ValueError(f"{path} is not a JSON array")  # noqa: TRY004 - the file is wrong, not the call
    return data


def by_task(answers: Iterable[Any], ids: Collection[str]) -> dict[str, Item]:
    """``answers`` by the id of the task each belongs to. ``ValueError`` when one belongs to none,
    or two to the same one: the file is then for other tasks, and nothing is taken from it."""
    out: dict[str, Item] = {}
    for n, a in enumerate(answers, 1):
        id = a.get("id") if isinstance(a, dict) else None
        if not isinstance(id, str) or id not in ids:
            raise ValueError(f"answer {n} has the id {id!r}, which no task has now")
        if id in out:
            raise ValueError(f"the task {id} is answered twice")
        out[id] = a
    return out
