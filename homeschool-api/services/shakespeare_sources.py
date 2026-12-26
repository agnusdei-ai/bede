"""Where every Shakespeare passage Bede offers can be read in full.

Two open, public-domain texts back the recitation catalog
(services/shakespeare_catalog.py) and the scenes (services/shakespeare_scenes.py):

  * the MIT Moby edition, the base text, one page per scene or sonnet,
    with every line numbered and anchored, so a reference can point at the
    first line of a passage;
  * Project Gutenberg eBook #100, the comparison text (eBook #1537 for
    Pericles, which #100 does not carry).

`PLAY_SLUGS` names all 37 plays exactly as the catalog does, and
tests/test_shakespeare_complete.py checks the catalog and scenes together
offer at least one passage from each.
"""
from __future__ import annotations

MIT_BASE = "https://shakespeare.mit.edu"
# eBook #100 (the complete works) as mirrored has no Pericles, which
# Gutenberg publishes on its own as eBook #1537 (the Clark edition).
GUTENBERG_EBOOKS = {"Pericles, Prince of Tyre": 1537}

PLAY_SLUGS: dict[str, str] = {
    # Comedies
    "All's Well That Ends Well": "allswell",
    "As You Like It": "asyoulikeit",
    "The Comedy of Errors": "comedy_errors",
    "Cymbeline": "cymbeline",
    "Love's Labour's Lost": "lll",
    "Measure for Measure": "measure",
    "The Merry Wives of Windsor": "merry_wives",
    "The Merchant of Venice": "merchant",
    "A Midsummer Night's Dream": "midsummer",
    "Much Ado About Nothing": "much_ado",
    "Pericles, Prince of Tyre": "pericles",
    "The Taming of the Shrew": "taming_shrew",
    "The Tempest": "tempest",
    "Troilus and Cressida": "troilus_cressida",
    "Twelfth Night": "twelfth_night",
    "The Two Gentlemen of Verona": "two_gentlemen",
    "The Winter's Tale": "winters_tale",
    # Histories
    "Henry IV, Part 1": "1henryiv",
    "Henry IV, Part 2": "2henryiv",
    "Henry V": "henryv",
    "Henry VI, Part 1": "1henryvi",
    "Henry VI, Part 2": "2henryvi",
    "Henry VI, Part 3": "3henryvi",
    "Henry VIII": "henryviii",
    "King John": "john",
    "Richard II": "richardii",
    "Richard III": "richardiii",
    # Tragedies
    "Antony and Cleopatra": "cleopatra",
    "Coriolanus": "coriolanus",
    "Hamlet": "hamlet",
    "Julius Caesar": "julius_caesar",
    "King Lear": "lear",
    "Macbeth": "macbeth",
    "Othello": "othello",
    "Romeo and Juliet": "romeo_juliet",
    "Timon of Athens": "timon",
    "Titus Andronicus": "titus",
}

_ROMAN = ((100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
          (5, "V"), (4, "IV"), (1, "I"))


def _roman(n: int) -> str:
    out = ""
    for value, sym in _ROMAN:
        while n >= value:
            out += sym
            n -= value
    return out


def sonnet_url(number: int) -> str:
    return f"{MIT_BASE}/Poetry/sonnet.{_roman(number)}.html"


def scene_url(play: str, act: int, scene: int, first_line: int | None = None) -> str:
    slug = PLAY_SLUGS[play]
    anchor = f"#{first_line}" if first_line else ""
    return f"{MIT_BASE}/{slug}/{slug}.{act}.{scene}.html{anchor}"


def gutenberg_ebook(play: str) -> int:
    return GUTENBERG_EBOOKS.get(play, 100)


def references(play: str, act: int, scene: int, first_line: int, kind: str = "speech") -> list[dict]:
    """The open texts a passage can be read in, the base edition first."""
    base = sonnet_url(scene) if kind == "sonnet" else scene_url(play, act, scene, first_line)
    return [
        {"name": "MIT Shakespeare (Moby edition)", "url": base},
        {"name": f"Project Gutenberg eBook #{gutenberg_ebook(play)}",
         "url": f"https://www.gutenberg.org/ebooks/{gutenberg_ebook(play)}"},
    ]
