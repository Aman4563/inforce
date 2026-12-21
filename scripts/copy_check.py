"""Copy rule: no model brand names in the README hero or the web app's headline copy."""

import re
import sys
from pathlib import Path

BANNED = [
    "GPT", "ChatGPT", "Gemini", "Claude", "OpenAI", "Anthropic", "Grok",
    "xAI", "Llama", "Mistral", "Qwen", "DeepSeek",
]
_PATTERN = re.compile(r"\b(" + "|".join(map(re.escape, BANNED)) + r")\b", re.IGNORECASE)


def banned_hits(text: str) -> list[str]:
    """Banned model names found in text, as whole words, case-insensitive, in order."""
    return [m.group(1) for m in _PATTERN.finditer(text)]


def readme_hero(md: str) -> str:
    """Text before the first `## ` heading."""
    parts = re.split(r"^## ", md, maxsplit=1, flags=re.MULTILINE)
    return parts[0]


if __name__ == "__main__":
    hero = readme_hero(Path("README.md").read_text(encoding="utf-8"))
    hits = banned_hits(hero)
    if hits:
        print("banned in README hero:", hits)
        sys.exit(1)
