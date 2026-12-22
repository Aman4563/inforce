"""Licence gate of the pin resolver (spike/pins.py): only MIT and Apache-2.0 may be pinned."""

import pytest

from spike import pins


@pytest.mark.parametrize("lic", ["mit", "apache-2.0"])
def test_check_license_accepts_mit_and_apache(lic):
    pins.check_license(lic, "embedder")  # no exception


@pytest.mark.parametrize(
    "lic",
    [
        "unknown",
        "other",
        "cc-by-nc-4.0",
        "cc-by-4.0",
        "gpl-3.0",
        "agpl-3.0",
        "llama3.2",
        "gemma",
        "apache-1.1",
        "MIT",  # resolve_license lower-cases; the gate itself does not guess
        "",
    ],
)
def test_check_license_refuses_everything_else(lic):
    with pytest.raises(SystemExit, match="embedder: licence .* is not MIT or Apache-2.0"):
        pins.check_license(lic, "embedder")


def test_card_section_licence():
    assert pins.license_from_card_section("# M\n\n## License\n\nApache 2.0\n") == "apache-2.0"
    assert pins.license_from_card_section("## License\nReleased under the MIT licence.\n") == "mit"
    assert pins.license_from_card_section("## License\nCC BY-NC 4.0\n") is None
    assert pins.license_from_card_section("## Usage\nMIT is mentioned outside the section\n") is None


def test_resolve_license_order(monkeypatch):
    info = {"id": "org/a", "sha": "1" * 40, "cardData": {"license": "Apache-2.0"}}
    assert pins.resolve_license(info, "")[0] == "apache-2.0"

    # No repo licence: the base model's card metadata is used.
    base = {"id": "org/base", "sha": "2" * 40, "cardData": {"license": "mit"}}
    monkeypatch.setattr(pins, "api_model", lambda repo: base)
    info = {"id": "org/b", "sha": "3" * 40, "cardData": {"base_model": "org/base"}}
    lic, src = pins.resolve_license(info, "")
    assert (lic, src.startswith("base_model org/base@")) == ("mit", True)

    # Neither: the card's License section; else "unknown", which check_license refuses.
    info = {"id": "org/c", "sha": "4" * 40, "cardData": {}}
    assert pins.resolve_license(info, "## License\nApache-2.0\n")[0] == "apache-2.0"
    assert pins.resolve_license(info, "no licence here")[0] == "unknown"
