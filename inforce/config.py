"""Source terms gates, read from config/sources.json."""

import json
from dataclasses import dataclass
from pathlib import Path

SOURCES_PATH = Path(__file__).resolve().parent.parent / "config" / "sources.json"


@dataclass(frozen=True)
class SourceFlags:
    redistribute: bool
    deepLinks: bool
    homeLink: bool
    attribution: str  # where facts we worked out are shown
    quote_attribution: str = ""  # beside a quote, which is the source's own words


@dataclass(frozen=True)
class Sources:
    rbi: SourceFlags
    sebi: SourceFlags


def load_sources(path: Path = SOURCES_PATH) -> Sources:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Sources(rbi=SourceFlags(**raw["rbi"]), sebi=SourceFlags(**raw["sebi"]))
