"""Build data/shakespeare/passages.json from the public-domain sources.

Run by hand (it fetches; CI never runs it):

    python scripts/build_shakespeare_passages.py --cache /tmp/shakespeare-src

For every selection below it:

1. reads the scene (or sonnet) from the MIT Moby edition
   (shakespeare.mit.edu), the base text, keeping the edition's own line
   numbers, and checks that every line belongs to the named speaker;
2. finds the same words in Project Gutenberg eBook #100 (read from the
   GITenberg mirror) and compares them word for word;
3. records a word the other edition reads differently as a `variants` line
   (services/recitation.py accepts it), leaves a spelling difference the
   matcher already accepts alone, and FAILS when the two editions disagree
   by more than that, so nothing reaches the catalog unchecked.

Nothing is copied from the Gutenberg text: it is read to compare only, as
services/shakespeare_catalog.py's docstring says.

A selection names its first and last line by their opening words, never by
number, so the numbers in the output are the edition's own.
"""
from __future__ import annotations

import argparse
import difflib
import html
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.recitation import _close  # noqa: E402
from services.shakespeare_sources import MIT_BASE, PLAY_SLUGS, gutenberg_ebook, sonnet_url  # noqa: E402

GUTENBERG_MIRRORS = {
    100: ("https://raw.githubusercontent.com/GITenberg/"
          "The-Complete-Works-of-William-Shakespeare_100/master/100.txt"),
    # eBook #100 as mirrored has no Pericles; Gutenberg's own Pericles is #1537.
    1537: "https://raw.githubusercontent.com/GITenberg/Pericles-Prince-of-Tyre_1537/master/1537.txt",
}
OUT = ROOT / "data" / "shakespeare" / "passages.json"

# (id, title, play, act, scene, first words, last words, speaker, min_grade, note)
SPEECHES: list[tuple] = [
    # Comedies
    ("love_all", "Love all, trust a few", "All's Well That Ends Well", 1, 1,
     "Be thou blest, Bertram", "Fall on thy head!", "COUNTESS", "6",
     "A mother's blessing as her son leaves home."),
    ("drop_of_water", "A drop of water", "The Comedy of Errors", 1, 2,
     "He that commends me to mine own content", "In quest of them, unhappy, lose myself.",
     "ANTIPHOLUS OF SYRACUSE", "6",
     "A traveller far from home, looking for his lost brother."),
    ("fear_no_more", "Fear no more the heat o' the sun", "Cymbeline", 4, 2,
     "Fear no more the heat o' the sun", "As chimney-sweepers, come to dust.", "GUIDERIUS", "9",
     "The first verse of a song of farewell, sung for a friend they believe has died."),
    ("winter_song", "When icicles hang by the wall", "Love's Labour's Lost", 5, 2,
     "When icicles hang by the wall", "While greasy Joan doth keel the pot.", "ADRIANO DE ARMADO", "3",
     "The winter song that ends the play. \"Keel the pot\" means to stir it so it does not boil over."),
    ("as_mercy_does", "No ceremony that to great ones 'longs", "Measure for Measure", 2, 2,
     "No ceremony that to great ones 'longs", "As mercy does.", "ISABELLA", "9",
     "Isabella tells a judge that mercy becomes the powerful more than any crown."),
    ("search_windsor", "About, about", "The Merry Wives of Windsor", 5, 5,
     "About, about;", "Worthy the owner, and the owner it.", "MISTRESS QUICKLY", "3",
     "Dressed as the Fairy Queen, she sends the fairies to bless Windsor Castle. "
     "\"Ouphes\" are elves; \"the perpetual doom\" is the end of time."),
    ("sigh_no_more", "Sigh no more, ladies", "Much Ado About Nothing", 2, 3,
     "Sigh no more, ladies, sigh no more,", "Into Hey nonny, nonny.", "BALTHASAR", "6",
     "A song telling sad hearts to turn their sighs into cheerful singing."),
    ("gower_prologue", "To sing a song that old was sung", "Pericles, Prince of Tyre", 1, 0,
     "To sing a song that old was sung,", "Have read it for restoratives:", "GOWER", "6",
     "The old poet Gower steps forward to begin the tale; the excerpt stops before the story begins."),
    ("mind_makes_rich", "'Tis the mind that makes the body rich", "The Taming of the Shrew", 4, 3,
     "For 'tis the mind that makes the body rich;", "For this poor furniture and mean array.",
     "PETRUCHIO", "6",
     "Fine clothes matter less than a good mind and an honest heart."),
    ("observe_degree", "The heavens themselves", "Troilus and Cressida", 1, 3,
     "The heavens themselves, the planets and this centre", "Office and custom, in all line of order;",
     "ULYSSES", "9",
     "A Greek general argues that order holds the world together, from the stars down."),
    ("food_of_love", "If music be the food of love", "Twelfth Night", 1, 1,
     "If music be the food of love, play on;", "It had a dying fall:", "DUKE ORSINO", "6",
     "The play's opening lines: a duke asks for music."),
    ("wind_and_rain", "When that I was and a little tiny boy", "Twelfth Night", 5, 1,
     "When that I was and a little tiny boy,", "For the rain it raineth every day.", "Clown", "3",
     "The first verse of Feste's closing song."),
    ("who_is_silvia", "Who is Silvia?", "The Two Gentlemen of Verona", 4, 2,
     "Who is Silvia? what is she,", "That she might admired be.", "Musician", "3",
     "The first verse of a serenade."),
    ("jog_on", "Jog on, jog on", "The Winter's Tale", 4, 3,
     "Jog on, jog on, the foot-path way", "Your sad tires in a mile-a.", "AUTOLYCUS", "K",
     "A walking song: a merry heart lasts all day."),
    ("spotted_snakes", "You spotted snakes", "A Midsummer Night's Dream", 2, 2,
     "You spotted snakes with double tongue,", "Come not near our fairy queen.", "First Fairy", "K",
     "The fairies' lullaby for their queen."),
    ("know_a_bank", "I know a bank", "A Midsummer Night's Dream", 2, 1,
     "I know a bank where the wild thyme blows,", "Weed wide enough to wrap a fairy in:",
     "OBERON", "3", "The fairy king describes where the fairy queen sleeps."),
    ("winter_wind", "Blow, blow, thou winter wind", "As You Like It", 2, 7,
     "Blow, blow, thou winter wind.", "This life is most jolly.", "AMIENS", "3",
     "A song that says an ungrateful friend is colder than winter."),
    ("uses_of_adversity", "Sweet are the uses of adversity", "As You Like It", 2, 1,
     "Now, my co-mates and brothers in exile,", "Sermons in stones and good in every thing.",
     "DUKE SENIOR", "6", "A banished duke finds good things in a hard life in the forest."),
    ("full_fathom_five", "Full fathom five", "The Tempest", 1, 2,
     "Full fathom five thy father lies;", "Sea-nymphs hourly ring his knell", "ARIEL", "3",
     "Ariel's sea song to a prince who believes his father drowned (he did not)."),
    ("isle_full_of_noises", "Be not afeard", "The Tempest", 3, 2,
     "Be not afeard; the isle is full of noises,", "I cried to dream again.", "CALIBAN", "6",
     "Caliban describes the island's music."),
    ("revels_ended", "Our revels now are ended", "The Tempest", 4, 1,
     "Our revels now are ended. These our actors,", "Is rounded with a sleep.", "PROSPERO", "9",
     "Prospero ends a masque and reflects that all things pass."),
    ("moonlight_sleeps", "How sweet the moonlight sleeps", "The Merchant of Venice", 5, 1,
     "How sweet the moonlight sleeps upon this bank!", "Still quiring to the young-eyed cherubins;",
     "LORENZO", "9", "On a quiet night, Lorenzo speaks of music and the stars."),
    # Histories
    ("muse_of_fire", "O for a Muse of fire", "Henry V", 1, 0,
     "O for a Muse of fire, that would ascend", "The vasty fields of France?", "Chorus", "6",
     "The Chorus asks the audience to imagine a whole war on a small stage."),
    ("i_know_you_all", "I know you all", "Henry IV, Part 1", 1, 2,
     "I know you all, and will awhile uphold", "Redeeming time when men think least I will.",
     "PRINCE HENRY", "9", "Prince Hal promises himself he will change and surprise everyone."),
    ("gentle_sleep", "O sleep, O gentle sleep", "Henry IV, Part 2", 3, 1,
     "How many thousand of my poorest subjects", "And steep my senses in forgetfulness?",
     "KING HENRY IV", "9", "A troubled king cannot sleep, while his poorest subjects can."),
    ("circle_in_the_water", "Glory is like a circle in the water", "Henry VI, Part 1", 1, 2,
     "Glory is like a circle in the water,", "Till by broad spreading it disperse to nought.",
     "JOAN LA PUCELLE", "6", "Fame spreads like ripples and then disappears."),
    ("heart_untainted", "What stronger breastplate", "Henry VI, Part 2", 3, 2,
     "What stronger breastplate than a heart untainted!", "Whose conscience with injustice is corrupted.",
     "KING HENRY VI", "6", "A clear conscience protects better than armour."),
    ("homely_swain", "A happy life", "Henry VI, Part 3", 2, 5,
     "O God! methinks it were a happy life,", "How many make the hour full complete;",
     "KING HENRY VI", "6", "A king wishes he were a shepherd, counting out the quiet hours."),
    ("orpheus", "Orpheus with his lute", "Henry VIII", 3, 1,
     "Orpheus with his lute made trees,", "There had made a lasting spring.", "Gentlewoman", "3",
     "A song about music strong enough to make trees bow and flowers grow."),
    ("gild_refined_gold", "To gild refined gold", "King John", 4, 2,
     "To gild refined gold, to paint the lily,", "Is wasteful and ridiculous excess.", "SALISBURY", "6",
     "Making something already perfect \"better\" only spoils it."),
    ("winter_of_discontent", "Now is the winter of our discontent", "Richard III", 1, 1,
     "Now is the winter of our discontent", "Our dreadful marches to delightful measures.",
     "GLOUCESTER", "9", "Richard opens the play: the war is over, and peace has come."),
    # Tragedies
    ("barge_she_sat_in", "The barge she sat in", "Antony and Cleopatra", 2, 2,
     "The barge she sat in, like a burnish'd throne,", "As amorous of their strokes.",
     "DOMITIUS ENOBARBUS", "9", "Enobarbus describes Cleopatra arriving by river."),
    ("world_elsewhere", "There is a world elsewhere", "Coriolanus", 3, 3,
     "You common cry of curs! whose breath I hate", "There is a world elsewhere.", "CORIOLANUS", "9",
     "Banished by his city, Coriolanus turns the sentence around."),
    ("to_thine_own_self", "To thine own self be true", "Hamlet", 1, 3,
     "And these few precepts in thy memory", "Thou canst not then be false to any man.", "LORD POLONIUS", "6",
     "A father's advice to his son before a journey."),
    ("poor_naked_wretches", "Poor naked wretches", "King Lear", 3, 4,
     "Poor naked wretches, whereso'er you are,", "And show the heavens more just.", "KING LEAR", "9",
     "In a storm, the old king thinks for the first time about the poor."),
    ("good_name", "Good name in man and woman", "Othello", 3, 3,
     "Good name in man and woman, dear my lord,", "And makes me poor indeed.", "IAGO", "9",
     "A good name is worth more than money. (Iago says it to deceive; the words are still true.)"),
    ("whats_in_a_name", "What's in a name?", "Romeo and Juliet", 2, 2,
     "'Tis but thy name that is my enemy;", "Take all myself.", "JULIET", "6",
     "Juliet wishes names did not matter."),
    ("sun_is_a_thief", "The sun's a thief", "Timon of Athens", 4, 3,
     "The sun's a thief, and with his great attraction", "The moon into salt tears:",
     "TIMON", "9", "A bitter man claims everything in nature borrows from something else."),
    ("knit_again", "Knit again this scatter'd corn", "Titus Andronicus", 5, 3,
     "You sad-faced men, people and sons of Rome,", "These broken limbs again into one body;",
     "MARCUS ANDRONICUS", "9", "After a war, a leader asks Rome to be whole again."),
]

# Songs: the MIT pages set a song's lines under the heading of whoever spoke
# last, not the singer. The heading the page uses is checked, and the singer
# the play names is what is stored.
SONGS: dict[str, tuple[str, str]] = {
    "winter_song": ("ADRIANO DE ARMADO", "Winter"),
    "who_is_silvia": ("Host", "Musicians"),
    "spotted_snakes": ("TITANIA", "Fairies"),
    "full_fathom_five": ("FERDINAND", "Ariel"),
    "orpheus": ("QUEEN KATHARINE", "One of the Queen's women"),
}

# Evident slips in the base text, fixed and listed with the passage:
# (passage id, line as the base prints it, fixed line, reason).
SLIPS: list[tuple[str, str, str, str]] = [
    ("mind_makes_rich", "Because his fathers are more beautiful?",
     "Because his feathers are more beautiful?",
     "the Moby text prints \"fathers\"; the other edition, and the sense, read \"feathers\""),
    ("sonnet_60", "Crooked elipses 'gainst his glory fight,",
     "Crooked eclipses 'gainst his glory fight,",
     "the Moby text prints \"elipses\"; the other edition reads \"eclipses\""),
]

# Readings of the comparison text NOT offered as variants, with the reason.
# A dropped reading is still listed in the passage's `comparison`.
DROPPED_VARIANTS: dict[tuple[str, int], str] = {
    ("winter_song", 5): "the other edition repeats the owl's call; an extra word "
                        "said aloud is never counted against a child, so no variant is needed",
    ("i_know_you_all", 5): "the other edition's \"lie himself\" is a slip for \"be himself\"",
}

# (number, min_grade, note)
SONNETS: list[tuple[int, str, str]] = [
    (18, "6", "Shall I compare thee to a summer's day? Poetry keeps beauty alive."),
    (29, "9", "A low mood lifted by remembering someone loved."),
    (30, "9", "Remembering old griefs, and a friend who makes them right."),
    (33, "9", "A bright morning clouded over."),
    (55, "9", "Poetry outlasts stone monuments."),
    (60, "9", "Like waves to the shore, our minutes hasten on."),
    (65, "9", "What can stand against time? Perhaps written words."),
    (73, "9", "Autumn, sunset, a dying fire: love made stronger by knowing time is short."),
    (98, "9", "Spring flowers seem only shadows when a friend is away."),
    (104, "9", "Three years of friendship, and the friend has not aged."),
    (106, "9", "Old poems praised beauty they had not yet seen."),
    (116, "9", "True love does not change when circumstances do."),
    (130, "9", "A playful sonnet: real love needs no false comparisons."),
]



def fetch(url: str, cache: Path) -> str:
    key = cache / re.sub(r"[^A-Za-z0-9.]+", "_", url)
    if key.exists():
        return key.read_text(encoding="utf-8")
    req = urllib.request.Request(url, headers={"User-Agent": "bede-content-check"})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
    text = raw.decode("utf-8", errors="replace") if b"charset=utf" in raw[:400].lower() \
        else raw.decode("latin-1")
    key.write_text(text, encoding="utf-8")
    return text


def _clean(s: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return re.sub(r"\s+", " ", s).strip()


def scene_lines(page: str) -> list[tuple[int, str, str]]:
    """(line number, speaker, text) for every spoken line of an MIT scene page."""
    out: list[tuple[int, str, str]] = []
    speaker = ""
    for m in re.finditer(r"<A NAME=speech\d+><b>(.*?)</b></a>|<A NAME=(\d+)>(.*?)</A>", page, re.S | re.I):
        if m.group(1) is not None:
            speaker = _clean(m.group(1))
        else:
            out.append((int(m.group(2)), speaker, _clean(m.group(3))))
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-z]+", "", s.lower().replace("’", "'"))


TRIMMED: dict[str, str] = {}


def _apply_slips(pid: str, lines: list[str]) -> tuple[list[str], list[str]]:
    fixed, notes = list(lines), []
    for sid, old, new, why in SLIPS:
        if sid != pid:
            continue
        if old not in fixed:
            raise SystemExit(f"{pid}: slip line {old!r} not in the passage")
        fixed[fixed.index(old)] = new
        notes.append(f"line {fixed.index(new) + 1}: {why}")
    return fixed, notes


def pick(lines, first: str, last: str, speaker: str, where: str):
    starts = [i for i, (_, _, t) in enumerate(lines) if _norm(t).startswith(_norm(first))]
    if len(starts) != 1:
        raise SystemExit(f"{where}: first line {first!r} found {len(starts)} times")
    i = starts[0]
    for j in range(i, len(lines)):
        if _norm(lines[j][2]).startswith(_norm(last)) or _norm(last) in _norm(lines[j][2]):
            chosen = lines[i:j + 1]
            break
    else:
        raise SystemExit(f"{where}: last line {last!r} not found after first")
    chosen = list(chosen)
    no, who_, text = chosen[-1]
    words = re.findall(r"[A-Za-z’']+", last)
    m = re.search(r"\W+".join(map(re.escape, words)) + r"[,;:.!?']*", text, re.I)
    if m and m.end() < len(text.rstrip()):
        chosen[-1] = (no, who_, text[:m.end()])
        TRIMMED[where] = f"the last line stops at \"{text[:m.end()]}\"; it goes on in the play"
    who = {s for _, s, _ in chosen}
    if len(who) != 1:
        raise SystemExit(f"{where}: lines from {sorted(who)}; a speech has one speaker")
    actual = next(iter(who))
    if not (_norm(speaker) in _norm(actual) or _norm(actual) in _norm(speaker)):
        raise SystemExit(f"{where}: spoken by {actual!r}, the selection says {speaker!r}")
    return chosen


WORD = re.compile(r"[A-Za-z’']+")


def _tok(text: str) -> list[str]:
    return [w.lower().replace("’", "'").strip("'") for w in WORD.findall(text)]


class Gutenberg:
    def __init__(self, text: str):
        # Speaker labels ("HAMLET.") and stage directions are left in; the
        # comparison skips inserted words that are not in the passage.
        self.words = [w for w in _tok(text) if w]

    def compare(self, lines: list[str], where: str) -> tuple[dict[int, list[str]], list[str]]:
        target = [w for line in lines for w in _tok(line) if w]
        # Anchor on the first run of five words the two editions share
        # within the passage's opening lines.
        best: list[int] = []
        for k in range(0, min(len(target) - 5, 30) + 1):
            head = target[k:k + 5]
            hits = [i - k for i in range(len(self.words) - 5) if self.words[i:i + 5] == head]
            hits = [i for i in hits if i >= 0]
            if hits:
                best = hits
                break
        if not best:
            raise SystemExit(f"{where}: opening words not found in the comparison text")
        scored = []
        for i in best:
            window = self.words[i:i + len(target) + 40]
            sm = difflib.SequenceMatcher(None, target, window, autojunk=False)
            scored.append((sm.ratio(), i, sm))
        _, start, sm = max(scored, key=lambda x: x[0])
        window = sm.b
        # Trim the window at the last matched word.
        blocks = [b for b in sm.get_matching_blocks() if b.size]
        end = blocks[-1].b + blocks[-1].size + 4
        window = window[:end]
        sm = difflib.SequenceMatcher(None, target, window, autojunk=False)
        word_line = [li for li, line in enumerate(lines) for w in _tok(line) if w]
        line_start = {li: word_line.index(li) for li in set(word_line)}
        variants: dict[int, list[str]] = {}
        report: list[str] = []
        for op, a0, a1, b0, b1 in sm.get_opcodes():
            if op == "equal":
                continue
            ours, theirs = target[a0:a1], window[b0:b1]
            if op == "insert" and (a0 == len(target) or a0 == 0):
                continue  # words after the passage ends, or before it begins
            if a1 == len(target):
                theirs = next((theirs[:k] for k in range(1, len(theirs) + 1)
                               if _same_words(ours, theirs[:k])), theirs)
            if _same_words(ours, theirs):
                report.append(f"spelling {ours} ~ {theirs}")
                continue
            if op == "insert":
                if a0 == 0:
                    continue  # words before the passage begins
                # Attach to the line of the word before, after it.
                k = a0 - 1
                li = word_line[k]
                report.append(f"other edition adds {theirs} after word {k}")
                alt = _edit_line(lines[li], k - line_start[li] + 1, k - line_start[li] + 1, theirs)
            else:
                li = word_line[a0]
                if word_line[a1 - 1] != li:
                    raise SystemExit(f"{where}: difference spans lines: {ours} vs {theirs}")
                report.append(f"{'omits' if op == 'delete' else 'words'} {ours} vs {theirs}")
                alt = _edit_line(lines[li], a0 - line_start[li], a1 - line_start[li], theirs)
            if (where, li) in DROPPED_VARIANTS:
                report.append(f"not offered as a variant: {DROPPED_VARIANTS[(where, li)]}")
                continue
            variants.setdefault(li, []).append(alt)
        words_differ = [r for r in report if not r.startswith(("spelling", "not offered"))]
        if len(words_differ) > max(3, len(target) // 20):
            raise SystemExit(f"{where}: editions differ too much: {report}")
        return variants, report


def _bare(word: str) -> str:
    """A word with its elision marks and silent e's gone: dar'd = dared."""
    return re.sub(r"['’e]", "", word)


def _same_words(ours: list[str], theirs: list[str]) -> bool:
    """A difference the recitation matcher already forgives: spelling,
    elision, or one word written as two ("my self", "foot path")."""
    if "".join(ours) == "".join(theirs) or _bare("".join(ours)) == _bare("".join(theirs)):
        return True
    return len(ours) == len(theirs) and all(
        _close(a, b) or _bare(a) == _bare(b) for a, b in zip(ours, theirs))


def _edit_line(line: str, i: int, j: int, words: list[str]) -> str:
    """The line with its words i..j (as _tok counts them) replaced by words."""
    tokens = [m for m in WORD.finditer(line) if m.group(0).strip("'’")]
    if i < len(tokens):
        s = tokens[i].start()
    else:
        s = tokens[-1].end()
    e = tokens[j - 1].end() if j > i else s
    insert = " ".join(words)
    if i < len(tokens) and tokens[i].group(0)[:1].isupper():
        insert = insert[:1].upper() + insert[1:]
    if j == i:
        insert = (" " + insert) if i >= len(tokens) else (insert + " ")
    return re.sub(r"\s+", " ", line[:s] + insert + line[e:]).strip()


def build(cache: Path) -> list[dict]:
    cache.mkdir(parents=True, exist_ok=True)
    texts = {n: Gutenberg(fetch(url, cache)) for n, url in GUTENBERG_MIRRORS.items()}
    out: list[dict] = []
    failures: list[str] = []
    for (pid, title, play, act, scene, first, last, speaker, grade, note) in SPEECHES:
        slug = PLAY_SLUGS[play]
        url = f"{MIT_BASE}/{slug}/{slug}.{act}.{scene}.html"
        try:
            label = SONGS[pid][0] if pid in SONGS else speaker
            chosen = pick(scene_lines(fetch(url, cache)), first, last, label, pid)
            lines, corrections = _apply_slips(pid, [t for _, _, t in chosen])
            if pid in SONGS:
                speaker = SONGS[pid][1]
            variants, report = texts[gutenberg_ebook(play)].compare(lines, pid)
        except SystemExit as e:
            failures.append(str(e))
            continue
        out.append({
            "id": pid, "title": title, "kind": "speech", "play": play, "act": act, "scene": scene,
            "first_line": chosen[0][0], "last_line": chosen[-1][0],
            "speaker": speaker.title() if speaker.isupper() else speaker,
            "min_grade": grade, "lines": lines,
            "variants": {str(k): v for k, v in variants.items()},
            "corrections": corrections,
            "excerpt": TRIMMED.get(pid, ""),
            "comparison": report or ["identical wording"], "note": note,
        })
        print(f"{pid}: {len(lines)} lines, {report or 'identical'}")
    for number, grade, note in SONNETS:
        url = sonnet_url(number)
        page = fetch(url, cache)
        body = re.search(r"<BLOCKQUOTE>(.*?)</BLOCKQUOTE>", page, re.S | re.I).group(1)
        lines = [_clean(x) for x in re.split(r"<BR>", body, flags=re.I) if _clean(x)]
        if len(lines) != 14:
            raise SystemExit(f"sonnet {number}: {len(lines)} lines")
        lines, corrections = _apply_slips(f"sonnet_{number}", lines)
        variants, report = texts[100].compare(lines, f"sonnet {number}")
        out.append({
            "id": f"sonnet_{number}", "title": f"Sonnet {number}: {lines[0].rstrip(',;:.?!')}",
            "kind": "sonnet", "play": "Sonnets", "act": 0, "scene": number,
            "first_line": 1, "last_line": 14, "speaker": "The poet",
            "min_grade": grade, "lines": lines,
            "variants": {str(k): v for k, v in variants.items()},
            "corrections": corrections,
            "comparison": report or ["identical wording"], "note": note,
        })
        print(f"sonnet {number}: {report or 'identical'}")
    if failures:
        raise SystemExit("not built:\n  " + "\n  ".join(failures))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path, required=True)
    args = ap.parse_args()
    data = build(args.cache)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "sources": [
            "moby: The Complete Works of William Shakespeare, MIT (shakespeare.mit.edu), public domain",
            "gutenberg100: Project Gutenberg eBook #100, compared for wording only",
        ],
        "built_by": "scripts/build_shakespeare_passages.py",
        "passages": data,
    }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(data)} passages to {OUT}")


if __name__ == "__main__":
    main()
