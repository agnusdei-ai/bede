"""
Shakespeare scenes with several speakers, for Orator's Studio
(services/orators_studio.py): the child takes one part and Bede reads the
others aloud. Quoted VERBATIM, never improvised by the model.

SOURCING. The same two editions services/shakespeare_catalog.py uses, read
line by line and compared word for word (2026-11-30):

  * "moby": The Complete Works of William Shakespeare as published by MIT
    (shakespeare.mit.edu), the public-domain Moby edition. This is the base
    text stored here, with the speakers and the scene's line numbers as that
    edition prints them.
  * "gutenberg100": Project Gutenberg eBook #100, read from the GITenberg
    mirror on GitHub (gutenberg.org answered 503). Used only to COMPARE
    wording; nothing here is copied from it.

Where the two editions differ in a WORD the base text is kept and the other
reading is listed in the turn's `variants`, which the word comparison also
accepts, so a child taught from either edition is never shown a word as
missed that they said. Where they differ in who speaks a line, the base text
is kept and the difference is written in `note`. Punctuation and capitals
differ throughout and are ignored by the comparison.

CHOICES. Each scene is short, stands on its own, gives every part something
to say, and is fit for the grades it is offered to.
  * The opening of Macbeth (the three witches): the whole scene, thirteen lines.
  * The casting scene of A Midsummer Night's Dream: it stops at "You, Nick
    Bottom, are set down for Pyramus." The next line describes the part as a
    lover "that kills himself", which a child would be asked to say aloud
    without the play around it.
  * The Soothsayer in Julius Caesar: "Beware the ides of March", from the
    Soothsayer's first call to Caesar's "pass".
"""
from __future__ import annotations

from dataclasses import dataclass, field

from models.schemas import VALID_GRADES

SOURCES = (
    "moby: The Complete Works of William Shakespeare, MIT (shakespeare.mit.edu), public domain",
    "gutenberg100: Project Gutenberg eBook #100, compared for wording only",
)

#: A speaker name meaning "every part says this line together".
ALL = "All"


@dataclass(frozen=True)
class SceneTurn:
    speaker: str
    lines: tuple[str, ...]
    # line index within this turn -> the other edition's reading of that line
    variants: dict[int, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class Scene:
    id: str
    title: str
    play: str
    act: int
    scene: int
    first_line: int        # line numbers as the Moby edition numbers the scene
    last_line: int
    min_grade: str
    turns: tuple[SceneTurn, ...]
    note: str = ""         # for the parent

    @property
    def parts(self) -> tuple[str, ...]:
        seen: list[str] = []
        for t in self.turns:
            if t.speaker != ALL and t.speaker not in seen:
                seen.append(t.speaker)
        return tuple(seen)


SCENES: tuple[Scene, ...] = (
    Scene(
        id="witches", title="When shall we three meet again",
        play="Macbeth", act=1, scene=1, first_line=1, last_line=13, min_grade="3",
        turns=(
            SceneTurn("First Witch", ("When shall we three meet again", "In thunder, lightning, or in rain?")),
            SceneTurn("Second Witch", ("When the hurlyburly's done,", "When the battle's lost and won.")),
            SceneTurn("Third Witch", ("That will be ere the set of sun.",)),
            SceneTurn("First Witch", ("Where the place?",)),
            SceneTurn("Second Witch", ("Upon the heath.",)),
            SceneTurn("Third Witch", ("There to meet with Macbeth.",)),
            SceneTurn("First Witch", ("I come, Graymalkin!",)),
            SceneTurn("Second Witch", ("Paddock calls.",)),
            SceneTurn("Third Witch", ("Anon.",)),
            SceneTurn(ALL, ("Fair is foul, and foul is fair:", "Hover through the fog and filthy air.")),
        ),
        note=("The whole opening scene. Graymalkin and Paddock are the witches' cat and toad. "
              "The Gutenberg edition gives \"Paddock calls. Anon!\" to all three witches together; "
              "the words are the same."),
    ),
    Scene(
        id="casting", title="Is all our company here?",
        play="A Midsummer Night's Dream", act=1, scene=2, first_line=1, last_line=18, min_grade="4",
        turns=(
            SceneTurn("Quince", ("Is all our company here?",)),
            SceneTurn("Bottom", ("You were best to call them generally, man by man,", "according to the scrip.")),
            SceneTurn("Quince", ("Here is the scroll of every man's name, which is",
                                 "thought fit, through all Athens, to play in our",
                                 "interlude before the duke and the duchess, on his",
                                 "wedding-day at night.")),
            SceneTurn("Bottom", ("First, good Peter Quince, say what the play treats",
                                 "on, then read the names of the actors, and so grow",
                                 "to a point.")),
            SceneTurn("Quince", ("Marry, our play is, The most lamentable comedy, and",
                                 "most cruel death of Pyramus and Thisby.")),
            SceneTurn("Bottom", ("A very good piece of work, I assure you, and a",
                                 "merry. Now, good Peter Quince, call forth your",
                                 "actors by the scroll. Masters, spread yourselves.")),
            SceneTurn("Quince", ("Answer as I call you. Nick Bottom, the weaver.",)),
            SceneTurn("Bottom", ("Ready. Name what part I am for, and proceed.",)),
            SceneTurn("Quince", ("You, Nick Bottom, are set down for Pyramus.",)),
        ),
        note=("Quince hands out the parts for the workmen's play. \"Scrip\" is Bottom's muddle "
              "for \"script\"; \"interlude\" is a short play."),
    ),
    Scene(
        id="soothsayer", title="Beware the ides of March",
        play="Julius Caesar", act=1, scene=2, first_line=15, last_line=28, min_grade="6",
        turns=(
            SceneTurn("Soothsayer", ("Caesar!",)),
            SceneTurn("Caesar", ("Ha! who calls?",)),
            SceneTurn("Casca", ("Bid every noise be still: peace yet again!",)),
            SceneTurn("Caesar", ("Who is it in the press that calls on me?",
                                 "I hear a tongue, shriller than all the music,",
                                 "Cry 'Caesar!' Speak; Caesar is turn'd to hear.")),
            SceneTurn("Soothsayer", ("Beware the ides of March.",)),
            SceneTurn("Caesar", ("What man is that?",)),
            SceneTurn("Brutus", ("A soothsayer bids you beware the ides of March.",),
                      variants={0: ("A soothsayer you beware the ides of March.",)}),
            SceneTurn("Caesar", ("Set him before me; let me see his face.",)),
            SceneTurn("Cassius", ("Fellow, come from the throng; look upon Caesar.",)),
            SceneTurn("Caesar", ("What say'st thou to me now? speak once again.",)),
            SceneTurn("Soothsayer", ("Beware the ides of March.",)),
            SceneTurn("Caesar", ("He is a dreamer; let us leave him: pass.",)),
        ),
        note=("A soothsayer warns Caesar, in the crowd, of the day he will be killed; the scene "
              "stops before anything happens. The ides of March is the fifteenth of March."),
    ),
)

_BY_ID = {s.id: s for s in SCENES}


def _grade_index(grade: str) -> int:
    try:
        return VALID_GRADES.index(grade)
    except ValueError:
        return 0


def get(scene_id: str) -> Scene | None:
    return _BY_ID.get(scene_id)


def scenes_for_grade(grade: str) -> list[Scene]:
    """Every scene offered at this grade: anything from this grade or below."""
    g = _grade_index(grade)
    return [s for s in SCENES if _grade_index(s.min_grade) <= g]
