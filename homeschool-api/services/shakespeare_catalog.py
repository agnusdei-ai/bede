"""
Shakespeare passages for recitation in Art & Music: a short, curated list a
parent picks from, quoted VERBATIM (never improvised by the model).

SOURCING. Each passage was read line by line from two editions and compared
word for word:

  * "moby": The Complete Works of William Shakespeare as published by MIT
    (shakespeare.mit.edu), the public-domain Moby edition. This is the base
    text stored here.
  * "gutenberg100": Project Gutenberg eBook #100 (the World Library
    electronic edition), read from the GITenberg mirror on GitHub while
    gutenberg.org was down for maintenance. Used only to COMPARE wording,
    since that electronic edition carries its own notice; nothing here is
    copied from it.

Shakespeare's words are in the public domain. Where the two editions
differ only in spelling ("honourable"/"honorable", "slumber'd"/"slumb'red")
the base text is kept and services/recitation.py's matcher accepts either.
Where they differ in WORDS the base text is kept and the other reading is
recorded in `variants`, which the matcher also accepts, so a child taught
from either edition is never marked as having forgotten a word they said.
Where the base text has an evident slip (a stray full stop, two lines run
together) the fix is listed in `corrections`. Nothing else was changed.

CHOICES. A passage is here because children have long learned it by heart,
it stands on its own, and it is fit for the grades it is offered to. Two
famous speeches are deliberately absent:
  * "To be, or not to be": a speech weighing whether to go on living is not
    a recitation piece for a child, whatever its standing.
  * "Once more unto the breach": it asks the speaker to "Hold hard the
    breath", which recited as a lesson is an instruction aimed at the
    child's own body (see _physical_safety_guardrails in ai_service.py).
    St Crispin's Day represents the same play.
Two excerpts stop where the usual school extract stops: Portia ends at
"When mercy seasons justice." (the rest of that line addresses Shylock by
his faith, which a child would be asked to say aloud without the play
around it), and John of Gaunt ends at "this England," before the speech
turns to its complaint.

EVERY PLAY, AND THE SONNETS. The nine passages written out below came
first. The rest live in data/shakespeare/passages.json, built by
scripts/build_shakespeare_passages.py from the same two editions (eBook
#1537 for Pericles, which eBook #100 does not carry): at least one passage
from each of the 37 plays, more from the comedies, and a selection of the
Sonnets. The script checks every line belongs to the named speaker, records
each word the other edition reads differently as a variant, and fails when
the two disagree by more than that. Every passage carries references to
both open texts (services/shakespeare_sources.py), so a family can read the
whole scene.

Not offered, on purpose:
  * Venus and Adonis, The Rape of Lucrece and A Lover's Complaint: their
    subjects (seduction, rape) are not for a child's recitation.
  * The Phoenix and the Turtle and The Passionate Pilgrim: the MIT edition
    does not carry them, so there is no base text here to check against.
  * Sonnets about desire or jealousy (among them 129, 135, 136, 138, 151):
    the selection keeps to time, memory, friendship and steady love.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from models.schemas import VALID_GRADES
from services import shakespeare_sources

SOURCES = (
    "moby: The Complete Works of William Shakespeare, MIT (shakespeare.mit.edu), public domain",
    "gutenberg100: Project Gutenberg eBook #100, compared for wording only",
    "gutenberg1537: Project Gutenberg eBook #1537 (Pericles), compared for wording only",
)
DATA = Path(__file__).resolve().parents[1] / "data" / "shakespeare" / "passages.json"


@dataclass(frozen=True)
class Passage:
    id: str
    title: str
    play: str
    act: int
    scene: int
    first_line: int        # line numbers as the Moby edition numbers the scene
    last_line: int
    speaker: str
    min_grade: str         # offered from this grade up
    lines: tuple[str, ...]
    # line index -> other edition's reading of that whole line
    variants: dict[int, tuple[str, ...]] = field(default_factory=dict)
    corrections: tuple[str, ...] = ()
    note: str = ""         # for the parent, never read to the child as a rule
    # "speech" (a speech or song in a play) or "sonnet" (play="Sonnets",
    # scene=the sonnet's number, act=0).
    kind: str = "speech"
    excerpt: str = ""      # where an excerpt stops inside a line, for the parent

    @property
    def sources(self) -> list[dict]:
        return shakespeare_sources.references(self.play, self.act, self.scene,
                                              self.first_line, self.kind)

    @property
    def reference(self) -> str:
        """Where it is, in words: "Twelfth Night, Act 1, Scene 1" or "Sonnet 18"."""
        if self.kind == "sonnet":
            return f"Sonnet {self.scene}"
        return f"{self.play}, Act {self.act}, Scene {self.scene}"


PASSAGES: tuple[Passage, ...] = (
    Passage(
        id="over_hill", title="Over hill, over dale",
        play="A Midsummer Night's Dream", act=2, scene=1, first_line=2, last_line=13,
        speaker="A Fairy", min_grade="K",
        lines=(
            "Over hill, over dale,",
            "Thorough bush, thorough brier,",
            "Over park, over pale,",
            "Thorough flood, thorough fire,",
            "I do wander everywhere,",
            "Swifter than the moon's sphere;",
            "And I serve the fairy queen,",
            "To dew her orbs upon the green.",
            "The cowslips tall her pensioners be:",
            "In their gold coats spots you see;",
            "Those be rubies, fairy favours,",
            "In those freckles live their savours:",
        ),
        note="A fairy's song. \"Thorough\" is an old way of saying \"through\".",
    ),
    Passage(
        id="where_the_bee", title="Where the bee sucks",
        play="The Tempest", act=5, scene=1, first_line=93, last_line=99,
        speaker="Ariel", min_grade="K",
        lines=(
            "Where the bee sucks, there suck I:",
            "In a cowslip's bell I lie;",
            "There I couch when owls do cry.",
            "On the bat's back I do fly",
            "After summer merrily.",
            "Merrily, merrily shall I live now",
            "Under the blossom that hangs on the bough.",
        ),
        corrections=("line 1: the Moby text prints a full stop after \"sucks\"; "
                     "the comma follows the other edition",),
        note="Ariel's song as Prospero sets him free.",
    ),
    Passage(
        id="greenwood", title="Under the greenwood tree",
        play="As You Like It", act=2, scene=5, first_line=2, last_line=8,
        speaker="Amiens", min_grade="3",
        lines=(
            "Under the greenwood tree",
            "Who loves to lie with me,",
            "And turn his merry note",
            "Unto the sweet bird's throat,",
            "Come hither, come hither, come hither:",
            "Here shall he see",
            "No enemy",
            "But winter and rough weather.",
        ),
        corrections=("\"Here shall he see\" and \"No enemy\" are one line in the "
                     "Moby text; the other edition sets them as two, as here",),
        note="A song about the simple life in the Forest of Arden.",
    ),
    Passage(
        id="puck_epilogue", title="If we shadows have offended",
        play="A Midsummer Night's Dream", act=5, scene=1, first_line=413, last_line=428,
        speaker="Puck", min_grade="3",
        lines=(
            "If we shadows have offended,",
            "Think but this, and all is mended,",
            "That you have but slumber'd here",
            "While these visions did appear.",
            "And this weak and idle theme,",
            "No more yielding but a dream,",
            "Gentles, do not reprehend:",
            "If you pardon, we will mend:",
            "And, as I am an honest Puck,",
            "If we have unearned luck",
            "Now to 'scape the serpent's tongue,",
            "We will make amends ere long;",
            "Else the Puck a liar call;",
            "So, good night unto you all.",
            "Give me your hands, if we be friends,",
            "And Robin shall restore amends.",
        ),
        corrections=("line 8: capital \"If\" as in the other edition (lower case in the Moby text)",),
        note="Puck's goodbye to the audience at the end of the play. "
             "\"The serpent's tongue\" is the audience hissing.",
    ),
    Passage(
        id="mercy", title="The quality of mercy",
        play="The Merchant of Venice", act=4, scene=1, first_line=191, last_line=204,
        speaker="Portia", min_grade="6",
        lines=(
            "The quality of mercy is not strain'd,",
            "It droppeth as the gentle rain from heaven",
            "Upon the place beneath: it is twice blest;",
            "It blesseth him that gives and him that takes:",
            "'Tis mightiest in the mightiest: it becomes",
            "The throned monarch better than his crown;",
            "His sceptre shows the force of temporal power,",
            "The attribute to awe and majesty,",
            "Wherein doth sit the dread and fear of kings;",
            "But mercy is above this sceptred sway;",
            "It is enthroned in the hearts of kings,",
            "It is an attribute to God himself;",
            "And earthly power doth then show likest God's",
            "When mercy seasons justice.",
        ),
        corrections=("ends partway through line 204, at \"When mercy seasons justice.\" "
                     "(see the module note)",),
        note="Portia asks for mercy in a court of law. \"Not strain'd\" means it "
             "cannot be forced.",
    ),
    Passage(
        id="seven_ages", title="All the world's a stage",
        play="As You Like It", act=2, scene=7, first_line=142, last_line=169,
        speaker="Jaques", min_grade="6",
        lines=(
            "All the world's a stage,",
            "And all the men and women merely players:",
            "They have their exits and their entrances;",
            "And one man in his time plays many parts,",
            "His acts being seven ages. At first the infant,",
            "Mewling and puking in the nurse's arms.",
            "And then the whining school-boy, with his satchel",
            "And shining morning face, creeping like snail",
            "Unwillingly to school. And then the lover,",
            "Sighing like furnace, with a woeful ballad",
            "Made to his mistress' eyebrow. Then a soldier,",
            "Full of strange oaths and bearded like the pard,",
            "Jealous in honour, sudden and quick in quarrel,",
            "Seeking the bubble reputation",
            "Even in the cannon's mouth. And then the justice,",
            "In fair round belly with good capon lined,",
            "With eyes severe and beard of formal cut,",
            "Full of wise saws and modern instances;",
            "And so he plays his part. The sixth age shifts",
            "Into the lean and slipper'd pantaloon,",
            "With spectacles on nose and pouch on side,",
            "His youthful hose, well saved, a world too wide",
            "For his shrunk shank; and his big manly voice,",
            "Turning again toward childish treble, pipes",
            "And whistles in his sound. Last scene of all,",
            "That ends this strange eventful history,",
            "Is second childishness and mere oblivion,",
            "Sans teeth, sans eyes, sans taste, sans everything.",
        ),
        variants={6: ("Then the whining school-boy, with his satchel",)},
        note="Jaques describes a life as seven parts in a play. \"Sans\" means \"without\".",
    ),
    Passage(
        id="friends_romans", title="Friends, Romans, countrymen",
        play="Julius Caesar", act=3, scene=2, first_line=82, last_line=116,
        speaker="Mark Antony", min_grade="9",
        lines=(
            "Friends, Romans, countrymen, lend me your ears;",
            "I come to bury Caesar, not to praise him.",
            "The evil that men do lives after them;",
            "The good is oft interred with their bones;",
            "So let it be with Caesar. The noble Brutus",
            "Hath told you Caesar was ambitious:",
            "If it were so, it was a grievous fault,",
            "And grievously hath Caesar answer'd it.",
            "Here, under leave of Brutus and the rest--",
            "For Brutus is an honourable man;",
            "So are they all, all honourable men--",
            "Come I to speak in Caesar's funeral.",
            "He was my friend, faithful and just to me:",
            "But Brutus says he was ambitious;",
            "And Brutus is an honourable man.",
            "He hath brought many captives home to Rome",
            "Whose ransoms did the general coffers fill:",
            "Did this in Caesar seem ambitious?",
            "When that the poor have cried, Caesar hath wept:",
            "Ambition should be made of sterner stuff:",
            "Yet Brutus says he was ambitious;",
            "And Brutus is an honourable man.",
            "You all did see that on the Lupercal",
            "I thrice presented him a kingly crown,",
            "Which he did thrice refuse: was this ambition?",
            "Yet Brutus says he was ambitious;",
            "And, sure, he is an honourable man.",
            "I speak not to disprove what Brutus spoke,",
            "But here I am to speak what I do know.",
            "You all did love him once, not without cause:",
            "What cause withholds you then, to mourn for him?",
            "O judgment! thou art fled to brutish beasts,",
            "And men have lost their reason. Bear with me;",
            "My heart is in the coffin there with Caesar,",
            "And I must pause till it come back to me.",
        ),
        note="Antony's funeral speech. It is worth talking through how he praises "
             "Brutus while turning the crowd against him.",
    ),
    Passage(
        id="crispin", title="This day is called the feast of Crispian",
        play="Henry V", act=4, scene=3, first_line=42, last_line=69,
        speaker="King Henry", min_grade="9",
        lines=(
            "This day is called the feast of Crispian:",
            "He that outlives this day, and comes safe home,",
            "Will stand a tip-toe when the day is named,",
            "And rouse him at the name of Crispian.",
            "He that shall live this day, and see old age,",
            "Will yearly on the vigil feast his neighbours,",
            "And say 'To-morrow is Saint Crispian:'",
            "Then will he strip his sleeve and show his scars.",
            "And say 'These wounds I had on Crispin's day.'",
            "Old men forget: yet all shall be forgot,",
            "But he'll remember with advantages",
            "What feats he did that day: then shall our names,",
            "Familiar in his mouth as household words",
            "Harry the king, Bedford and Exeter,",
            "Warwick and Talbot, Salisbury and Gloucester,",
            "Be in their flowing cups freshly remember'd.",
            "This story shall the good man teach his son;",
            "And Crispin Crispian shall ne'er go by,",
            "From this day to the ending of the world,",
            "But we in it shall be remember'd;",
            "We few, we happy few, we band of brothers;",
            "For he to-day that sheds his blood with me",
            "Shall be my brother; be he ne'er so vile,",
            "This day shall gentle his condition:",
            "And gentlemen in England now a-bed",
            "Shall think themselves accursed they were not here,",
            "And hold their manhoods cheap whiles any speaks",
            "That fought with us upon Saint Crispin's day.",
        ),
        variants={
            2: ("Will stand a tip-toe when this day is nam'd,",),
            8: ("And say 'These wounds I had on Crispian's day.'",),
        },
        corrections=("line 12: the Moby text prints a full stop after \"names\"; "
                     "the comma follows the other edition",),
        note="King Henry speaks to his outnumbered army before the battle of Agincourt.",
    ),
    Passage(
        id="scepterd_isle", title="This royal throne of kings",
        play="Richard II", act=2, scene=1, first_line=40, last_line=50,
        speaker="John of Gaunt", min_grade="9",
        lines=(
            "This royal throne of kings, this scepter'd isle,",
            "This earth of majesty, this seat of Mars,",
            "This other Eden, demi-paradise,",
            "This fortress built by Nature for herself",
            "Against infection and the hand of war,",
            "This happy breed of men, this little world,",
            "This precious stone set in the silver sea,",
            "Which serves it in the office of a wall,",
            "Or as a moat defensive to a house,",
            "Against the envy of less happier lands,",
            "This blessed plot, this earth, this realm, this England,",
        ),
        note="A dying man's praise of his country; the sentence goes on past this "
             "excerpt, where the usual school extract stops.",
    ),
)



def _load(path: Path = DATA) -> tuple[Passage, ...]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return tuple(Passage(
        id=e["id"], title=e["title"], play=e["play"], act=e["act"], scene=e["scene"],
        first_line=e["first_line"], last_line=e["last_line"], speaker=e["speaker"],
        min_grade=e["min_grade"], lines=tuple(e["lines"]),
        variants={int(k): tuple(v) for k, v in e["variants"].items()},
        corrections=tuple(e.get("corrections", ())), note=e.get("note", ""),
        kind=e.get("kind", "speech"), excerpt=e.get("excerpt", ""),
    ) for e in raw["passages"])


# The nine written out above stay first, so each grade's default passage
# (default_for_grade) is unchanged by the additions.
PASSAGES = PASSAGES + _load()

_BY_ID = {p.id: p for p in PASSAGES}


def _grade_index(grade: str) -> int:
    try:
        return VALID_GRADES.index(grade)
    except ValueError:
        return 0


def get(passage_id: Optional[str]) -> Optional[Passage]:
    return _BY_ID.get(passage_id) if passage_id else None


def passages_for_grade(grade: str) -> list[Passage]:
    """Every passage a parent may pick for this grade: anything offered from
    this grade or below. A parent may choose an easier passage; a harder one
    is not offered."""
    g = _grade_index(grade)
    return [p for p in PASSAGES if _grade_index(p.min_grade) <= g]


def default_for_grade(grade: str) -> Passage:
    """The first passage of the highest band this grade reaches."""
    offered = passages_for_grade(grade)
    top = max(_grade_index(p.min_grade) for p in offered)
    return next(p for p in offered if _grade_index(p.min_grade) == top)


def chosen(passage_id: Optional[str], grade: str) -> Passage:
    """The parent's pick when it is offered for this grade, else the default."""
    p = get(passage_id)
    if p is not None and p in passages_for_grade(grade):
        return p
    return default_for_grade(grade)


def summary(p: Passage) -> dict:
    """What a parent picks from: no text, just enough to choose."""
    return {"id": p.id, "title": p.title, "play": p.play, "speaker": p.speaker,
            "act": p.act, "scene": p.scene, "lines": len(p.lines), "note": p.note,
            "kind": p.kind, "reference": p.reference, "sources": p.sources}


def full(p: Passage) -> dict:
    return {**summary(p), "text": list(p.lines),
            "first_line": p.first_line, "last_line": p.last_line}


def recitation_note(p: Passage) -> str:
    """The prompt block for an Art & Music session. The passage is quoted
    exactly; Bede is told never to paraphrase it as the text."""
    text = "\n".join(p.lines)
    return (
        "<recitation_passage>\n"
        "Shakespeare recitation is the third strand of Art & Music, beside picture study "
        "and composer study. Give it a few unhurried minutes in most sessions, never "
        "crowding out the picture or the music.\n"
        f"The passage this child is learning by heart, chosen by their parent: "
        + (f"\"{p.title}\", from Shakespeare's Sonnets.\n" if p.kind == "sonnet" else
           f"\"{p.title}\", {p.play}, Act {p.act}, Scene {p.scene}, spoken by {p.speaker}.\n") +
        "Quote it ONLY exactly as written below, word for word, never from memory "
        "and never altered. If you are unsure of a word, look here.\n"
        f"---\n{text}\n---\n"
        "How to teach it: meaning before memory. Talk about who is speaking, to whom, "
        "and why, and what the hard words mean, before any learning by heart. Then a "
        "line or two at a time. Recitation is a pleasure, never a test: never count or "
        "announce how many words the child got right, never correct their voice or "
        "accent, and praise only what they actually said. When they are ready to say "
        "it from memory, invite them to press \"Practice reciting\", where the words "
        "they remember are counted for their parent; you do not count them in the chat.\n"
        "</recitation_passage>"
    )
