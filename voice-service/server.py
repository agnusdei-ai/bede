# SPDX-License-Identifier: GPL-3.0-or-later
"""
Bede's local voice: a small HTTP server that speaks a line with Kokoro-82M.

Owner ruling 2026-11-30 (docs/DECISIONS.md entry 46): Bede's provisional
local voice is Kokoro-82M (Apache-2.0) through kokoro-onnx (MIT), voice
`bm_fable` at speed 0.8, for English (lang `en-gb`) and for Spanish (lang
`es`, the same voice). kokoro-onnx turns text into phonemes with espeak-ng
through phonemizer (both GPL-3.0-or-later), so this program is distributed
under the GPL as its own program in its own container (`voice-service/`).
Bede's API talks to it only over HTTP and links none of its code. See
voice-service/README.md.

- POST /synthesize {"text": ..., "locale": "en"|"es"} -> audio/wav (16-bit
  PCM, mono, 24 kHz), every line levelled to one loudness with no clipped
  peak (`level`). With "format": "aac" (only the public demo's API asks) it
  answers audio/aac instead when the encoder is installed, and WAV otherwise.
- GET /health -> {"voices": [locales that have a voice]}.
- Nothing else. No text is logged or kept once the response is sent: the
  request body, the text and the audio are local to one request and released
  when it returns. (Python cannot scrub freed memory; nothing here holds a
  reference to it.) kokoro-onnx and phonemizer log the phonemes of the line at
  DEBUG and parts of it in some errors, so their loggers keep only errors,
  and a failure is reported by its type alone.
- Greek is never spoken: Greek-script text is left out of what is spoken (it
  stays on screen), so the voice never reads out letter names or character
  codes. A line that is only Greek is answered 422 `nothing_to_speak`, which
  the API treats as a silent line. Latin is spoken like any other text.
- The voice is read from the image (fetch_voice.py, from bede-voice.json,
  kept only if every hash matched) or from BEDE_VOICE_DIR, and never
  downloaded at run time.
- With no voice at all it still runs and reports none, so Bede is
  text-first rather than a container that restarts forever.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import select
import socket
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Dict, List, Optional, Sequence, Tuple

log = logging.getLogger("bede.voice")

MAX_TEXT_CHARS = 2000          # the API's own SpeakRequest limit
MAX_BODY_BYTES = 16 * 1024     # comfortably above 2000 characters of JSON
LOCALES = ("en", "es")
SAMPLE_RATE = 24000            # Kokoro's output rate

# A synthesizer takes text (and, from the real ones, optional `names=`: a
# learner's name and how to say it) and returns WAV bytes. The real ones wrap one
# shared Kokoro model; tests pass fakes, so this module never needs Kokoro to
# be tested.
Synthesizer = Callable[[str], bytes]

HERE = os.path.dirname(os.path.abspath(__file__))
BUILTIN_DIR = os.path.join(HERE, "voices")
MANIFEST = os.path.join(HERE, "bede-voice.json")

# Greek and Coptic, Greek Extended, and any combining marks riding on them.
_GREEK_RUN = re.compile(r"[Ͱ-Ͽἀ-῿][Ͱ-Ͽἀ-῿̀-ͯ]*")
_EMPTY_BRACKETS = re.compile(r"[(\[]\s*[,;:]?\s*[)\]]")
_BRACKET_LEAD = re.compile(r"([(\[])\s*[,;:]\s*")
_SPACE_BEFORE_MARK = re.compile(r"\s+([,.;:!?)\]])")
_ANYTHING_TO_SAY = re.compile(r"[^\W_]", re.UNICODE)


def speakable(text: str) -> str:
    """The part of a line the voice speaks: everything but Greek-script text,
    which stays on screen and is never read aloud. Tidies the punctuation the
    removal leaves behind ("love (ἀγάπη)" -> "love")."""
    out = _GREEK_RUN.sub("", text)
    out = _EMPTY_BRACKETS.sub("", out)
    out = _BRACKET_LEAD.sub(r"\1", out)
    out = _SPACE_BEFORE_MARK.sub(r"\1", out)
    out = " ".join(out.split())
    return out if _ANYTHING_TO_SAY.search(out) else ""


# ── Saying math signs, fractions and a few abbreviations in words ──────────
# espeak reads "3 x 4" as "three ex four" and "1/2" as "one slash two", says
# "Mt." letter by letter, and in Spanish drops "×" and "÷" altogether ("3 × 4
# = 12" became "tres cuatro igual doce") and does not expand "Sto."/"Sta.".
# normalize() rewrites those in the text handed to the voice, before the line
# is split into pieces (so "Sto. Tomás" is not cut at its full stop). The words
# on screen never change.
_TIMES = re.compile(r"(?<=\d)\s*[x×✕]\s*(?=\d)")
_DIVIDED = re.compile(r"(?<=\d)\s*÷\s*(?=\d)")
# A fraction: not part of a date (12/25/2026) or a longer slash run.
_FRACTION = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,3})(?![\d/])")
_EN_CARDINAL = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
                "eighteen", "nineteen", "twenty"]
_EN_ORDINAL = {2: ("half", "halves"), 3: ("third", "thirds"), 4: ("fourth", "fourths"),
               5: ("fifth", "fifths"), 6: ("sixth", "sixths"), 7: ("seventh", "sevenths"),
               8: ("eighth", "eighths"), 9: ("ninth", "ninths"), 10: ("tenth", "tenths"),
               12: ("twelfth", "twelfths"), 100: ("hundredth", "hundredths")}
_ES_CARDINAL = ["cero", "un", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez",
                "once", "doce", "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho",
                "diecinueve", "veinte"]
_ES_ORDINAL = {2: "medio", 3: "tercio", 4: "cuarto", 5: "quinto", 6: "sexto", 7: "séptimo",
               8: "octavo", 9: "noveno", 10: "décimo", 100: "centésimo"}
# Spanish words whose x is the Mexican j sound, and abbreviations espeak leaves.
_ES_WORDS = {"Oaxaca": "Uajaca", "Xalapa": "Jalapa", "Xavier": "Javier", "Texas": "Tejas",
             "Sto.": "Santo", "Sta.": "Santa", "Mt.": "Monte"}
_EN_WORDS = {"Mt.": "Mount"}


# A full stop after a title or an initial is heard as the end of a sentence:
# pieces() cuts there and adds a silence, and Kokoro itself pauses on the stop
# in the phonemes ("Mr. Tumnus" was "mister", a pause, "Tumnus"; owner report
# 2026-12-28). So a title before a name is written as the word it stands for,
# and an initial loses its stop. "St" stays short: espeak says it as "saint".
_CAP = r"(?=\s+[\"'“‘«(]?[A-ZÁÉÍÓÚÑ])"          # a capitalized word follows
_ON = r"(?=\s+[a-záéíóúñ0-9])"                  # the sentence plainly goes on
_EN_TITLES = {"Mr": "Mister", "Mrs": "Mrs", "Ms": "Miz", "Dr": "Doctor", "St": "St", "Fr": "Father",
              "Rev": "Reverend", "Prof": "Professor", "Capt": "Captain", "Gen": "General",
              "Col": "Colonel", "Lt": "Lieutenant", "Sgt": "Sergeant", "Gov": "Governor",
              "Sen": "Senator", "Pres": "President", "Ft": "Fort"}
_ES_TITLES = {"Sr": "Señor", "Sra": "Señora", "Srta": "Señorita", "Dr": "Doctor", "Dra": "Doctora",
              "Fr": "Fray", "Prof": "Profesor", "Profa": "Profesora", "Gral": "General",
              "Mr": "Míster", "Mrs": "Misis", "St": "San"}
# Read as words wherever they stand, and never the end of a sentence.
_EN_SHORT = {"e.g.": "for example", "i.e.": "that is", "vs.": "versus", "U.S.": "U S"}
_ES_SHORT = {"p. ej.": "por ejemplo", "Ud.": "usted", "Uds.": "ustedes"}
# These can end a sentence, so the stop goes only when a small letter follows.
_EN_MAY_END = {"Jr.": "Junior", "Sr.": "Senior", "etc.": "etcetera", "a.m.": "eigh m", "p.m.": "p m",
               "B.C.": "B C", "A.D.": "eigh D"}
_ES_MAY_END = {"etc.": "etcétera", "a.m.": "a m", "p.m.": "p m"}
# Two or more initials before a name ("C. S. Lewis", "J.R.R. Tolkien").
_INITIALS = re.compile(r"(?<![\w.])(?:[A-Z]\.\s*){2,}(?=\s[A-Z][a-z])")
# One initial inside a name ("John F. Kennedy"). Not a label ("Vitamin C. It"),
# a numeral ("Henry V. He") or a letter that ends a sentence ("Plan B. Then").
_MIDDLE_INITIAL = re.compile(
    r"(?<![\w.])(?!(?:Vitamin|Plan|Option|Answer|Part|Choice|Letter|Point|Grade|Group|Type|Team|Side|Line)\b)"
    r"([A-Z][a-z]+ )([A-HJ-UWYZ])\.(?=\s(?!(?:The|Then|This|That|These|Those|There|They|He|She|It|We|You|What"
    r"|Why|How|Who|When|Where|Which|Is|Are|Do|Does|Did|Can|Now|And|But|So|If|In|On|At|As|Let|Next|Your|My"
    r"|His|Her|Our|Their|Yes|No|Good|After|Before)\b)[A-Z][a-z])")


def _letters(run: str, spanish: bool) -> str:
    """Initials as letters to say; a lone "A" is read as the article in English."""
    return " ".join("Eigh" if c == "A" and not spanish else c for c in re.findall(r"[A-Z]", run))


def _say_abbreviations(text: str, spanish: bool) -> str:
    out = text
    for written, said in (_ES_SHORT if spanish else _EN_SHORT).items():
        out = re.sub(r"(?<![\w.])" + re.escape(written) + r"(?=\s)", said, out)
    for written, said in (_ES_MAY_END if spanish else _EN_MAY_END).items():
        out = re.sub(r"(?<![\w.])" + re.escape(written) + _ON, said, out)
    for written, said in (_ES_TITLES if spanish else _EN_TITLES).items():
        # "5 ft. Then" is a measure, and "ft" is never written "Ft" there.
        out = re.sub(r"(?<![\w.])" + written + r"\." + _CAP, said, out)
    out = _INITIALS.sub(lambda m: _letters(m.group(0), spanish), out)
    return _MIDDLE_INITIAL.sub(lambda m: m.group(1) + _letters(m.group(2), spanish), out)


def _fraction(m: "re.Match", lang: str) -> str:
    top, bottom = int(m.group(1)), int(m.group(2))
    if lang.startswith("es"):
        if top > 20 or bottom not in _ES_ORDINAL:
            return m.group(0)
        word = _ES_ORDINAL[bottom]
        return f"{_ES_CARDINAL[top]} {word if top == 1 else word + 's'}"
    if top > 20 or bottom not in _EN_ORDINAL:
        return m.group(0)
    one, many = _EN_ORDINAL[bottom]
    return f"{_EN_CARDINAL[top]} {one if top == 1 else many}"


def normalize(text: str, lang: str) -> str:
    """The line as the voice should say it: math signs, fractions and a few
    abbreviations in words, for this language."""
    spanish = lang.startswith("es")
    out = _TIMES.sub(" por " if spanish else " times ", text)
    out = _DIVIDED.sub(" entre " if spanish else " divided by ", out)
    out = _FRACTION.sub(lambda m: _fraction(m, lang), out)
    for written, said in (_ES_WORDS if spanish else _EN_WORDS).items():
        pattern = re.escape(written) + (r"(?=\s)" if written.endswith(".") else r"\b")
        out = re.sub(r"(?<![\w.])" + pattern, said, out)
    return _say_abbreviations(out, spanish)


_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+")
PIECE_CHARS = 240           # the longest piece of a line synthesized at once
PAUSE_SECONDS = 0.25        # Kokoro's own pause between sentences


def pieces(text: str, limit: int = PIECE_CHARS) -> list:
    """A line split into sentence-sized pieces of at most `limit` characters
    (at sentence ends, then commas, then spaces). Kokoro's memory grows with
    the length of what it is given at once: a whole 2000-character line peaked
    near 1.9 GB where a sentence at a time stays near the short-line figure
    (README.md, "Memory"), so a long line is spoken a piece at a time."""
    out = []
    for sentence in _SENTENCE_END.split(text.strip()):
        while len(sentence) > limit:
            cut = max(sentence.rfind(", ", 0, limit), sentence.rfind(" ", 0, limit))
            cut = cut + 1 if cut > 0 else limit
            out.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence.strip():
            out.append(sentence.strip())
    return out


# ── Words spelled alike and said differently ───────────────────────────────
# "read" now and "read" yesterday: settled one occurrence at a time, just
# before synthesis.
#
# Diagnosis (owner direction 2026-12-02; docs/VOICE_SETUP.md, "Words spelled
# alike and said differently"): Kokoro is fed the phonemes espeak-ng makes for
# the text (kokoro-onnx's Tokenizer). For "live" espeak already reads a whole
# sentence right ("a live show" /laɪv/, "how I like to live" /lɪv/), and goes
# wrong only when the sentence is cut before the word, which is what Bede's
# first-piece chunking used to do: "live." on its own is read /laɪv/. That was
# fixed in the chunker (speechPieces.ts keeps sentences whole), not here.
# espeak reads many words wrong even in a whole sentence: "read" in the past
# with no auxiliary ("Yesterday I read"), "lead" the metal ("made of lead"),
# "wind" a clock, "close" the door, "take a bow", "blessed are", and the verb of
# a stress pair ("Metals conduct heat"). The owner asked for every heteronym a
# lesson is likely to meet (2026-12-06); the measured set, both readings of
# each word, is voice-service/pronunciation_cases.json. Each is settled here by
# a small, local rule about the neighboring words, and only where those words
# make the reading clear; anywhere else the word is left to espeak.
#
# How an occurrence is changed: the word is swapped, in the string handed to
# espeak only, for a placeholder espeak reads predictably, the sentence is
# phonemized whole (so every other word keeps its own context), and the
# placeholder's phonemes are replaced by the reading the rule chose. Kokoro is
# then given those phonemes (`is_phonemes=True`), which is the same path its
# own text input takes after phonemizing. The displayed text, the transcript
# and the voice, speed and audio settings never change. There is no global
# replacement: a word no rule matches is left exactly to espeak, and when the
# placeholder cannot be found once per change, nothing is changed at all.
#
# English only. Not a language-understanding system: a reading that needs
# more than the next or previous couple of words is a known limit, recorded
# in docs/VOICE_SETUP.md.

# espeak-ng en-gb phonemes, as kokoro-onnx's Tokenizer returns them.
READ_PAST = "ɹˈɛd"
LEAD_METAL = "lˈɛd"
LEADS_METAL = "lˈɛdz"
WIND_TURN = "wˈaɪnd"
WOUND_TURN = "wˈaʊnd"
CLOSE_SHUT = "klˈəʊz"
BOW_BEND = "bˈaʊ"
MINUTE_TINY = "maɪnjˈuːt"
DOVE_DIVED = "dˈəʊv"
BASS_FISH = "bˈas"
LIVES_VERB = "lˈɪvz"
SOW_PIG = "sˈaʊ"
DOES_DEER = "dˈəʊz"
USE_VERB = "jˈuːz"
EXCUSE_VERB = "ɛkskjˈuːz"
PRODUCE_NOUN = "pɹˈɒdjuːs"
COMBINE_NOUN = "kˈɒmbaɪn"
BLESSED_ADJ = "blˈɛsɪd"
BELOVED_ADJ = "bɪlˈʌvɪd"
LEARNED_ADJ = "lˈɜːnɪd"
LEARNED_PAST = "lˈɜːnd"
AGED_ADJ = "ˈeɪdʒɪd"
LOURED = "lˈaʊəd"
LIVE_VERB = "lˈɪv"
TEAR_VERB = "tˈeə"
REFUSE_NOUN = "ɹˈɛfjuːs"
ROW_QUARREL = "ɹˈaʊ"
CONTENT_ADJ = "kəntˈɛnt"

# Words whose verb is stressed on the second syllable and whose noun (or
# adjective) is not. espeak reads the verb right after "to" and wrong in most
# other places a verb stands, so these get the verb reading where the words
# around them make it a verb (_verb_context), and are otherwise left alone.
VERB_READINGS = {
    "present": "pɹɪzˈɛnt", "record": "ɹɪkˈɔːd", "object": "ɒbdʒˈɛkt", "project": "pɹədʒˈɛkt",
    "contract": "kəntɹˈakt", "permit": "pəmˈɪt", "conduct": "kəndˈʌkt", "conflict": "kənflˈɪkt",
    "contest": "kəntˈɛst", "convict": "kənvˈɪkt", "insult": "ɪnsˈʌlt", "progress": "pɹəɡɹˈɛs",
    "protest": "pɹətˈɛst", "rebel": "ɹɪbˈɛl", "suspect": "səspˈɛkt", "increase": "ɪŋkɹˈiːs",
    "decrease": "dɪkɹˈiːs", "export": "ɛkspˈɔːt", "import": "ɪmpˈɔːt", "transport": "tɹanspˈɔːt",
    "survey": "səvˈeɪ", "extract": "ɛkstɹˈakt", "attribute": "ɐtɹˈɪbjuːt",
    "separate": "sˈɛpəɹˌeɪt", "estimate": "ˈɛstɪmˌeɪt",
}

# Ends in a consonant: a placeholder ending in a vowel took a British linking
# "r" before the next word ("zebra about" -> zˈɛbɹəɹ), which would be left
# hanging on the reading put in its place.
PLACEHOLDER = "zigzag"
# Spanish softens a final g before a vowel ("zigzag apareció" -> siɣsˈaɣ), so
# that marker would no longer be found; "zigzas" reads the same anywhere.
PLACEHOLDERS = {"es": "zigzas"}


def placeholder_for(lang: str) -> str:
    return PLACEHOLDERS.get(lang.split("-", 1)[0].lower(), PLACEHOLDER)

_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")

# A word right before "read" that makes it present-tense (to read, will read).
_PRESENT_BEFORE = {"to", "will", "would", "can", "could", "should", "must", "might", "shall",
                   "do", "does", "don't", "didn't", "doesn't", "let's", "please", "i'll", "we'll",
                   "you'll", "they'll", "she'll", "he'll"}
# A word right before "read" that makes it the past participle (had read).
_PAST_BEFORE = {"had", "has", "have", "i've", "we've", "you've", "they've", "already", "was",
                "were", "been", "being"}
# Words anywhere in the sentence that put a bare "read" in the past.
_PAST_TIME = {"yesterday", "ago"}
_LAST_WHAT = {"night", "week", "month", "year", "time", "summer", "winter", "spring", "autumn", "fall"}

# "lead" the metal. Said /led/, never /leed/. espeak says /leed/ every time, so
# every metal "lead" must be settled by a rule; one no rule reaches is heard as
# "leed" (a pencil's lead, "the lead in a pencil", "a lead sinker").
_LEAD_METAL_AFTER = {"pipe", "pipes", "paint", "pencil", "pencils", "poisoning", "weight",
                     "weights", "shot", "soldier", "soldiers", "sinker", "sinkers", "bullet",
                     "bullets", "apron", "aprons", "glass", "crystal", "acid", "battery",
                     "batteries", "solder", "plumbing", "poison", "poisoned", "lined",
                     "lining", "core", "ore", "mine", "mines", "roof", "roofs", "foil", "plate",
                     "plates", "block", "blocks", "bar", "bars", "ingot", "ingots", "pellet",
                     "pellets", "free", "based", "contamination", "exposure", "levels",
                     "balloon", "dust", "sheeting", "paste", "oxide", "smelter", "smelting"}
# A word right after "lead" that makes it the front or the main one, said /leed/,
# whatever else the sentence is about ("the lead actor in a pencil ad").
_LEAD_ROLE_AFTER = {"singer", "singers", "guitar", "guitarist", "vocalist", "vocals", "role",
                    "roles", "actor", "actress", "character", "story", "stories", "time",
                    "paragraph", "sentence", "author", "dog", "horse", "car", "vehicle",
                    "runner", "runners", "pack", "off", "on", "sheet", "sheets", "article",
                    "editor", "teacher", "scientist", "researcher", "investigator", "in",
                    "by", "with", "out", "up", "back", "away", "into", "us", "them", "me",
                    "him", "her", "you", "it"}
# Words just before "lead" that name the metal ("pencil lead", "pure lead", "used lead").
_LEAD_METAL_BEFORE = {"of", "from", "no", "some", "pencil", "red", "white", "pure", "soft",
                      "heavy", "molten", "melted", "toxic", "poisonous", "solid", "with",
                      "without", "used", "use", "uses", "using", "melt", "melts", "melting",
                      "contains", "contain", "contained", "containing", "pour", "poured",
                      "pours", "pouring", "mined", "mining", "smelted", "coated", "lined",
                      "graphite", "pencil's"}
# "set in lead", "wrapped in lead": "in" is a metal's only before these.
_LEAD_IN_AFTER = {"set", "coated", "covered", "wrapped", "lined", "dipped", "sealed", "encased",
                  "cast", "found", "trace", "traces", "traced"}
# Words that, near "lead", make the sentence about the metal or the pencil's core.
_LEAD_THINGS = {"pencil", "pencils", "pipe", "pipes", "paint", "graphite", "poisoning", "poison",
                "toxic", "periodic", "element", "atomic", "sinker", "sinkers", "bullets",
                "solder", "gasoline", "plumbing", "plumbers", "leaded", "unleaded", "sharpen",
                "sharpened", "sharpener", "water", "batteries", "battery", "toys", "pencil's"}
# "the lead in a pencil", "lead in paint": "in/of/from" then one of these.
_LEAD_IN_THINGS = {"pencil", "pencils", "pipe", "pipes", "paint", "gasoline", "water", "batteries",
                   "battery", "bullets", "toys", "solder", "glass", "crystal", "soil", "fuel",
                   "plumbing", "dust", "blood", "pottery", "ammunition"}
# A sentence's own start, where "Lead is a metal" can be told from "the lead is two points".
_LEAD_CLAUSE_START = {"careful", "that", "because", "if", "when", "and", "but", "since", "while",
                      "though", "so", "remember", "note", "like", "as", "than", "know", "learned",
                      "knew", "says", "said"}
_LEAD_METAL_VERB = {"is", "was", "are", "were", "weighs", "melts", "can", "has", "had", "may",
                    "does", "doesn't", "isn't", "sinks", "makes", "gets", "stays", "turns", "becomes",
                    "comes", "poisons", "hurts", "harms"}
_REFUSE_BEFORE = {"garbage", "trash", "rubbish", "waste", "litter", "household"}
_PEOPLE = {"people", "anyone", "anybody", "everyone", "everybody", "someone", "nobody", "children",
           "men", "women", "parents", "students", "citizens", "folks", "neighbors", "workers"}
_METALS = {"gold", "silver", "copper", "iron", "tin", "zinc", "mercury", "metal", "metals",
           "aluminum", "aluminium", "steel", "bronze", "brass", "nickel", "platinum"}

_DETERMINERS = {"the", "a", "an", "my", "your", "his", "her", "our", "their", "this", "that", "its"}
_POSSESSIVES = {"my", "your", "his", "her", "our", "their", "its", "thy"}
_SUBJECTS = {"i", "we", "you", "they", "he", "she", "it"}
_OBJECTS = {"me", "you", "him", "her", "us", "them", "it"}
_MODALS = {"will", "would", "can", "could", "may", "might", "must", "shall", "should", "do",
           "does", "did", "don't", "doesn't", "didn't", "won't", "can't", "cannot", "please",
           "not", "to", "let's", "i'll", "we'll", "you'll", "they'll",
           # the older forms in prayers, Scripture and Shakespeare
           "doth", "dost", "didst", "wilt", "shalt", "canst", "wouldst", "shouldst", "couldst", "mayst"}
_WOUND_THINGS = {"clock", "clocks", "watch", "watches", "yarn", "string", "thread", "rope",
                 "bandage", "spring", "toy", "key", "music"}
_WOUND_PATH = {"up", "around", "round", "through", "down", "along", "back", "its"}
_DIVE_WHERE = {"for", "from", "onto", "toward", "towards", "headfirst", "straight", "into", "under", "in", "off", "down", "deep", "beneath", "through", "below",
               "underwater", "after"}
_LIVE_WHERE = {"in", "on", "at", "near", "with", "by", "under", "there", "here", "alone", "far",
               "inside", "among", "beside", "underground", "together"}
_BOW_BEND_AFTER = {"down", "low", "before", "to", "at", "and", "your", "my", "his", "her", "our",
                   "their", "our", "politely", "themselves", "himself", "herself", "ourselves",
                   "yourself", "yourselves", "myself"}
_BOW_THING = {"arrow", "arrows", "ribbon", "ribbons", "tie", "tied", "ties", "violin", "cello",
              "fiddle", "string", "strings", "archer", "archery", "hunter", "shot", "shoot", "knot"}
_SHIP = {"ship", "ships", "boat", "boats", "vessel", "canoe", "ark"}
_TINY_THINGS = {"speck", "specks", "detail", "details", "amount", "amounts", "particle",
                "particles", "creature", "creatures", "grain", "grains", "piece", "pieces",
                "quantity", "quantities", "hair", "hairs", "insects", "bits", "drop", "drops"}
_FISHING = {"swam", "swim", "swims", "swimming", "dock", "ate", "eat", "ponds", "largemouth",
            "smallmouth", "striped", "fillet", "dinner", "fins", "caught", "catch", "fish", "fished", "fishing", "lake", "river", "pond", "hook", "bait"}
_MUSIC = {"play", "plays", "played", "sing", "sings", "sang", "guitar", "band", "voice", "voices",
          "part", "clef", "drum", "notes", "note", "music", "choir", "singer", "line"}
_PIG = {"piglet", "piglets", "pig", "pigs", "litter", "farrow", "boar", "pigsty", "sty"}
_SOW_PIG_AFTER = {"fed", "feeds", "nursed", "nurses", "is", "was", "has", "had", "lay", "lies",
                  "slept", "sleeps", "and", "with", "grunted", "rolled"}
_COUNTS = {"two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "many",
           "several", "some", "the", "these", "those", "few"}
_DEER_DO = {"and", "ran", "run", "runs", "graze", "grazed", "grazing", "were", "are", "stood",
            "eat", "ate", "with", "in", "of", "leaped", "leapt", "jumped", "fed", "drank", "drink"}
_BLESSED_AFTER = {"are", "is", "art", "be", "mother", "virgin", "sacrament", "trinity", "among",
                  "lady", "saint", "saints", "day", "feast", "hope", "assurance", "peace"}
_BLESSED_AFTER_WORD = {"the", "most", "thrice", "ever", "all", "a", "o", "and", "truly"}
_LEARNED_HABIT = {"behavior", "behaviour", "behaviors", "behaviours", "skill", "skills",
                  "response", "responses", "habit", "habits", "lesson", "lessons", "word", "words"}
_AGED_THINGS = {"cheese", "wine", "wood", "meat", "beef"}
_NUMBERS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
            "eleven", "twelve", "between", "from", "over", "under", "about"}
# Words ending in "s" that are not a plural subject.
_NOT_PLURAL = {"this", "his", "its", "is", "was", "has", "does", "yes", "us", "as", "thus", "plus",
               "always", "perhaps", "sometimes", "across", "bus", "gas", "class", "glass", "grass",
               "guess", "less", "miss", "kiss", "press", "dress", "focus", "jesus", "moses", "lots",
               "whereas", "unless", "news", "ours", "yours", "theirs", "hers", "series", "species"}
_PLURAL_VERB_NEXT = _DETERMINERS | {"when", "well", "heat", "electricity", "goods", "as", "against",
                                     "quickly", "slowly", "together", "if", "them", "it"}
_SEQUENCE_WORDS = {"first", "then", "next", "now", "finally", "always", "never", "also",
                   "carefully", "quickly", "often", "sometimes", "usually", "anon"}
_PLURAL_DETERMINERS = {"the", "these", "those", "many", "some", "all", "most", "our", "their",
                       "your", "my", "two", "three", "four", "few"}
_IMPERATIVE_NEXT = _DETERMINERS | {"how", "what", "each", "every", "them", "it", "me", "us",
                                   "these", "those", "all"}


def _verb_context(words: List[str], i: int) -> bool:
    """Whether the words around word i make it a verb: after a modal, "to",
    "not" or a subject pronoun; "let me/us ___"; first in a sentence and
    followed by what a command takes ("Present your work"); after a plural
    subject and before what a verb takes ("Metals conduct heat"); or before an
    object pronoun ("permit you"). Never after a determiner."""
    prev = words[i - 1].lower() if i > 0 else ""
    before_prev = words[i - 2].lower() if i > 1 else ""
    nxt = words[i + 1].lower() if i + 1 < len(words) else ""
    if prev in _DETERMINERS or prev in {"an", "no", "new", "good", "fresh", "big"}:
        return False
    if prev in _MODALS or prev in _SUBJECTS - {"it"}:
        return True
    if prev in {"me", "us"} and before_prev == "let":
        return True
    if i == 0 and nxt in _IMPERATIVE_NEXT:
        return True
    if prev in _SEQUENCE_WORDS and before_prev not in _DETERMINERS:
        return True  # "First estimate, then measure."
    if (len(prev) > 3 and prev.endswith("s") and not prev.endswith("ss") and prev not in _NOT_PLURAL
            and "'" not in prev and (i == 1 or before_prev in _PLURAL_DETERMINERS)):
        return True  # "Prices increase every year.", "The colonists protest the tax."
    if (len(prev) > 3 and prev.endswith("s") and not prev.endswith("ss") and prev not in _NOT_PLURAL
            and before_prev not in {"a", "an"} and nxt in _PLURAL_VERB_NEXT):
        return True
    return nxt in _OBJECTS - {"it", "her"} and i > 0


def _reading(words: List[str], i: int) -> Optional[str]:
    """The reading word i must take, or None to leave it to espeak."""
    w = words[i].lower()
    prev = words[i - 1].lower() if i > 0 else ""
    before_prev = words[i - 2].lower() if i > 1 else ""
    after = [x.lower() for x in words[i + 1:i + 4]]
    nxt = after[0] if after else ""
    lowered = {x.lower() for x in words}
    if w == "read":
        if prev in _PRESENT_BEFORE:
            return None
        if prev in _PAST_BEFORE:
            return READ_PAST
        if prev == "i" and nxt in {"was", "were"}:
            return READ_PAST  # "The book I read was long."
        everywhere = [x.lower() for x in words]
        if any(x in _PAST_TIME for x in everywhere):
            return READ_PAST
        if any(a == "last" and b in _LAST_WHAT for a, b in zip(everywhere, everywhere[1:])):
            return READ_PAST
        return None
    if w == "leads":
        # Only the pencil's: "Pencil leads are thin". A verb or a clue ("the road leads
        # to town", "this clue leads on") is left to espeak.
        if lowered & {"pencil", "pencils"} and prev not in _SUBJECTS | _DETERMINERS | {"that", "which", "who"} \
                and nxt not in _DETERMINERS | _OBJECTS | {"to", "on", "by", "from", "into", "us", "the"}:
            return LEADS_METAL
        return None
    if w == "lead":
        if nxt in _LEAD_ROLE_AFTER - {"in"}:
            return None  # a lead singer, a lead role, "lead on", "lead us": /leed/
        if prev == "not" and before_prev not in _MODALS | _SUBJECTS | {"to"} \
                and nxt in _LEAD_METAL_VERB | {"in", ""}:
            return LEAD_METAL  # "Graphite, not lead, is in a pencil."
        if prev in _MODALS | _SUBJECTS | {"to", "who", "that", "which", "or"}:
            return None  # "You lead", "will lead", "to lead", "who lead"
        if prev in _LEAD_METAL_BEFORE and nxt not in _LEAD_ROLE_AFTER - {"in"}:
            return LEAD_METAL
        if nxt in _LEAD_METAL_AFTER:
            return LEAD_METAL
        if prev == "in" and before_prev in _LEAD_IN_AFTER:
            return LEAD_METAL
        if nxt in {"in", "of", "from"} and _LEAD_IN_THINGS & set(after[1:3] + after[2:4]):
            return LEAD_METAL
        if (i == 0 or prev in _LEAD_CLAUSE_START) and nxt in _LEAD_METAL_VERB:
            return LEAD_METAL
        if lowered & (_METALS | _LEAD_THINGS) and prev not in _MODALS | _SUBJECTS \
                and nxt not in _OBJECTS | _DETERMINERS:
            return LEAD_METAL
        return None
    if w == "tear":
        if i == 0 and nxt in {"it", "the", "a", "this", "that", "off", "up", "out", "your", "them",
                              "each", "one", "these", "those", "my", "our"}:
            return TEAR_VERB  # "Tear it in half." (a tear on a cheek is already right)
        return None
    if w == "refuse":
        if nxt in {"bin", "bins", "truck", "trucks", "collector", "collectors", "dump", "heap", "pile"} \
                or prev in _REFUSE_BEFORE or (prev == "and" and before_prev in _REFUSE_BEFORE):
            return REFUSE_NOUN  # garbage; the verb ("I refuse") is already right
        return None
    if w == "row":
        if prev == "a" and before_prev in {"had", "have", "has", "having", "got", "get", "gets",
                                           "started", "start", "caused", "made"} and nxt not in {"of", "in"}:
            return ROW_QUARREL
        if prev in {"loud", "noisy", "terrible", "furious", "blazing", "big"} and before_prev == "a" \
                and nxt not in {"of", "in"} and not lowered & {"boat", "seeds", "corn", "chairs", "desks", "seats", "trees"}:
            return ROW_QUARREL  # "a loud row" (a quarrel); a row of seeds is already right
        return None
    if w == "content":
        if prev in {"am", "is", "are", "was", "were", "be", "been", "felt", "feel", "feels", "quite", "very",
                    "so", "perfectly", "fully", "rather", "really", "feeling"} \
                or (prev == "and" and before_prev in {"happy", "calm", "safe", "glad", "satisfied",
                                                      "peaceful", "quiet", "warm"}):
            if nxt not in {"of", "is", "was", "area", "creator", "creators", "provider", "marketing"}:
                return CONTENT_ADJ  # "I am content"; the noun ("the content of") is already right
        return None
    if w == "wind":
        if nxt == "up" or after[:2] in (["it", "up"], ["them", "up"]):
            return WIND_TURN
        if len(after) >= 2 and after[0] in _DETERMINERS and after[1] in _WOUND_THINGS:
            return WIND_TURN
        if prev == "please":
            return WIND_TURN
        return None
    if w == "wound":
        if prev in _DETERMINERS or prev in {"to", "a", "deep", "open", "bad"}:
            return None
        if nxt in _WOUND_PATH:
            return WOUND_TURN
        if prev in _SUBJECTS and (nxt in _DETERMINERS or nxt in {"it", "them", "up", "back"}):
            return WOUND_TURN
        if len(after) >= 2 and after[0] in _DETERMINERS and after[1] in _WOUND_THINGS:
            return WOUND_TURN
        return None
    if w == "close":
        if nxt in {"to", "by", "friends", "friend", "call", "together", "up"} and prev not in _MODALS:
            return None
        if prev in _MODALS or prev in _SUBJECTS or (prev == "us" and before_prev == "let"):
            return CLOSE_SHUT
        if i == 0 and nxt in _IMPERATIVE_NEXT | {"your", "our"}:
            return CLOSE_SHUT
        return None
    if w == "bow":
        if lowered & _BOW_THING:
            return None  # a bow and arrow, a violin bow, a bow tied in a ribbon
        if prev == "a" and before_prev in {"take", "took", "takes", "taking"}:
            return BOW_BEND
        if prev in _DETERMINERS and _SHIP & {x.lower() for x in words[i + 1:i + 5]}:
            return BOW_BEND
        if prev.endswith("'s") and prev[:-2] in _SHIP:
            return BOW_BEND  # "the ship's bow" is /bau/, the front of a ship
        if prev in {"deep", "low", "polite", "graceful", "formal", "final", "slight", "little",
                    "small", "respectful", "courtly"} and before_prev in _DETERMINERS | {"made", "make"}:
            return BOW_BEND  # "a deep bow"
        if prev not in _DETERMINERS and prev not in {"violin", "cello", "fiddle", "his", "her"} \
                and nxt in _BOW_BEND_AFTER:
            return BOW_BEND
        return None
    if w == "minute":
        if nxt in _TINY_THINGS:
            return MINUTE_TINY
        if prev in {"are", "is", "was", "were", "very", "so", "too"} and not nxt:
            return MINUTE_TINY
        return None
    if w == "dove":
        if prev not in _DETERMINERS and prev not in {"white", "gray", "grey", "little"} \
                and nxt in _DIVE_WHERE:
            return DOVE_DIVED
        if prev in _SUBJECTS:
            return DOVE_DIVED  # "She dove."
        return None
    if w == "bass":
        if lowered & _FISHING and not lowered & _MUSIC:
            return BASS_FISH
        return None
    if w == "live":
        if prev == "long" and i == 1:
            return LIVE_VERB  # "Long live the king"
        return None
    if w == "lives":
        if prev == "long" and before_prev in {"so", "as"}:
            return LIVES_VERB  # "So long lives this" (Sonnet 18)
        if prev not in _POSSESSIVES | _COUNTS | {"whose", "save", "saved", "saving", "many", "our"} \
                and nxt in _LIVE_WHERE:
            return LIVES_VERB
        return None
    if w == "sow":
        if prev in {"the", "a", "old", "mother"} and (nxt in _SOW_PIG_AFTER or lowered & _PIG):
            return SOW_PIG
        return None
    if w == "does":
        if prev in _COUNTS and nxt in _DEER_DO:
            return DOES_DEER
        return None
    if w == "use":
        if i == 0 and nxt in _IMPERATIVE_NEXT | {"your", "our"}:
            return USE_VERB
        return None
    if w == "excuse":
        if prev in _DETERMINERS or prev in {"an", "no", "good", "poor"}:
            return None
        if nxt in {"me", "us", "him", "her", "them", "my", "the", "our", "this", "yourself"} \
                or prev in _MODALS:
            return EXCUSE_VERB
        return None
    if w == "produce":
        if prev in {"fresh", "the", "farm", "local", "of", "garden", "some"}:
            return PRODUCE_NOUN
        return None
    if w == "combine":
        if prev in _DETERMINERS or prev == "combine":
            return COMBINE_NOUN
        return None
    if w == "blessed":
        if (i == 0 and nxt in {"are", "is", "art", "be"}) or nxt in _BLESSED_AFTER \
                or prev in _BLESSED_AFTER_WORD:
            return BLESSED_ADJ
        return None
    if w == "beloved":
        if prev in _POSSESSIVES | {"the", "a", "dearly", "most", "o"}:
            return BELOVED_ADJ
        return None
    if w == "learned":
        if nxt in _LEARNED_HABIT:
            return LEARNED_PAST  # "a learned behavior": espeak says lˈɜːnɪd after "a"
        if prev in {"a", "an", "the", "very", "most", "so"}:
            return LEARNED_ADJ
        return None
    if w == "aged":
        if prev in {"an", "the", "very"} | _POSSESSIVES and nxt not in _NUMBERS | _AGED_THINGS \
                and not nxt.isdigit():
            return AGED_ADJ
        return None
    if w == "lour'd":
        return LOURED  # "the clouds that lour'd upon our house" (Richard III): lowered
    if w in {"object", "protest", "rebel", "conflict"} and prev in _PEOPLE and nxt not in {"was", "is"}:
        return VERB_READINGS[w]  # "Some people object to homework."
    if w in VERB_READINGS and _verb_context(words, i):
        return VERB_READINGS[w]
    return None


# Sound Time's letter sounds (services/k2_practice/phonics.py's cues: "sss",
# "kuh", "ah"), spoken alone when a child taps a letter or inside a line
# ("Listen: kuh, ah, tuh. Put the sounds together: cat!"). espeak reads a held
# sound as letter names ("sss" -> "ess ess ess", "zzz" -> "zed zed zed",
# "ks" -> "kay ess") and three vowel cues as other vowels ("ih" -> "eye",
# "ay" -> "eye", "eh" -> "ay"), so a child heard the wrong sound. A held sound
# is its phoneme three times (about half a second in Kokoro).
# Never a word, so settled wherever it appears:
SOUND_CUES = {"sss": "sss", "mmm": "mmm", "nnn": "nnn", "fff": "fff", "zzz": "zzz", "shh": "ʃʃʃ",
              "lll": "lll", "rrr": "ɹɹɹ", "vvv": "vvv", "ks": "ks", "ih": "ˈɪ"}
# Also ordinary words, so a sound only beside another cue, or as the whole line:
VOWEL_CUES = {"ah": "ˈa", "aw": "ˈɒ", "eh": "ˈɛ", "ay": "ˈeɪ"}
# Cues espeak already says right; they mark a line as a list of sounds.
_OTHER_CUES = {"kuh", "buh", "duh", "puh", "guh", "tuh", "huh", "wuh", "juh", "yuh", "kwuh", "uh",
               "oh", "ee"}


def _sound_cue(words: List[str], i: int, cue_line: bool) -> Optional[str]:
    w = words[i].lower()
    if w in SOUND_CUES:
        return SOUND_CUES[w]
    if w in VOWEL_CUES and (cue_line or len(words) == 1):
        return VOWEL_CUES[w]
    return None


def overrides(sentence: str) -> List[Tuple[int, int, str]]:
    """(start, end, phonemes) for every occurrence a rule settles, in order."""
    matches = list(_WORD.finditer(sentence))
    words = [m.group(0) for m in matches]
    lowered = [w.lower() for w in words]
    cue_line = any(w in SOUND_CUES or w in _OTHER_CUES and w not in {"uh", "oh", "ee"} for w in lowered)
    out = []
    for i, m in enumerate(matches):
        reading = _sound_cue(words, i, cue_line) or _reading(words, i)
        if reading:
            out.append((m.start(), m.end(), reading))
    return out


# ── Latin and Greek ─────────────────────────────────────────────────────────
# Read by the English voice, Latin came out as English ("Fides" as "fydz",
# "Ora et labora" as "OR-uh et LAY-buh-ruh"), the Greek terms as English words
# ("agapē" as "AG-ape"), and the respellings Bede gives for both ("say it:
# ah-GAH-pay") letter by letter, since espeak spells a capitalized syllable
# ("GAH" as G, A, H). Three fixes, all from Bede's own catalogs (the block
# generated below by scripts/voice/build_classical_words.py):
#  - a respelling ("ah-GAH-pay", "KAH-ree-tahs") is said as its syllables, the
#    capitalized one stressed;
#  - a catalog term or vocabulary word ("Caritas", "agapē") is said as the
#    catalog's own respelling, which is what Bede is told to teach;
#  - any other Latin the catalogs quote, or common liturgical Latin ("Agnus
#    Dei, qui tollis peccata mundi"), is said in Church Latin by latin_ipa.
# A Latin word that is also an ordinary English (or Spanish) word ("in", "via",
# "Maria"; "ora", "mente") is Latin only beside other Latin.

_FRONT = "eiyæœ"
_VIPA = {"a": "a", "e": "ɛ", "i": "i", "o": "ɔ", "u": "u", "y": "i", "ae": "ɛ", "oe": "ɛ", "au": "aʊ"}


def _latin_units(w: str) -> List[Tuple[str, str]]:
    """A Latin word as (V, vowel or diphthong) and (C, consonant) units."""
    w = w.lower().replace("æ", "ae").replace("œ", "oe")
    out, i = [], 0
    while i < len(w):
        if w[i:i + 2] in ("ae", "oe", "au"):
            out.append(("V", w[i:i + 2]))
            i += 2
            continue
        ch = w[i]
        if ch in "aeiouy":
            # consonantal i: before a vowel at the start of a word or between vowels (Iesus, maior)
            if ch == "i" and i + 1 < len(w) and w[i + 1] in "aeiou" and (i == 0 or w[i - 1] in "aeiou"):
                out.append(("C", "j"))
            elif ch == "u" and i > 0 and w[i - 1] == "q":
                out.append(("C", "w"))
            else:
                out.append(("V", ch))
        else:
            out.append(("C", ch))
        i += 1
    return out


def _front(unit: str) -> bool:
    return bool(unit) and (unit[:1] in _FRONT or unit in ("ae", "oe"))


def _latin_consonant(units: List[Tuple[str, str]], k: int) -> str:
    c = units[k][1]
    nxt = units[k + 1][1] if k + 1 < len(units) else ""
    nxt2 = units[k + 2][1] if k + 2 < len(units) else ""
    prv = units[k - 1][1] if k > 0 else ""
    if c == "c":
        if prv == "s" and _front(nxt):
            return ""                       # sc before e/i: said at the s
        if prv == "x" and _front(nxt):
            return "ʃ"                      # excelsis: ek-SHEL-sis
        if nxt == "h":
            return "k"
        if nxt == "c" and _front(nxt2):
            return "t"                      # ecce: ET-che
        return "tʃ" if _front(nxt) else "k"
    if c == "s" and nxt == "c" and _front(nxt2):
        return "ʃ"
    if c == "g":
        if nxt == "n":
            return "ɲ"                      # Agnus: AH-nyoos
        return "dʒ" if _front(nxt) else "ɡ"
    if c == "n" and prv == "g":
        return ""
    if c == "h":
        return ""                           # silent; ch, ph, th are said at their first letter
    if c == "p" and nxt == "h":
        return "f"
    if c == "t":
        if nxt == "h":
            return "t"
        if nxt == "i" and k + 2 < len(units) and units[k + 2][0] == "V" and prv not in ("s", "t", "x"):
            return "ts"                     # gratia: GRAH-tsee-ah
        return "t"
    return {"x": "ks", "z": "dz", "q": "k"}.get(c, c)


def latin_ipa(word: str, stress_from_end: int = 0) -> str:
    """A Latin word in Church (Italianate) pronunciation, as phonemes. The
    stressed syllable is counted from the end; 0 takes the ordinary rule:
    the next-to-last syllable when it is heavy (a diphthong, or two
    consonants after it other than a stop and l or r), else the one before."""
    word = {"mihi": "miki", "nihil": "nikil"}.get(word.lower(), word)
    units = _latin_units(word)
    vowels = [k for k, u in enumerate(units) if u[0] == "V"]
    n = len(vowels)
    if not stress_from_end:
        if n <= 2:
            stress_from_end = n
        else:
            p = vowels[-2]
            between = [u[1] for u in units[p + 1:vowels[-1]]]
            heavy = units[p][1] in ("ae", "oe", "au") or between in (["x"], ["z"]) or (
                len(between) >= 2 and not (len(between) == 2 and between[0] in "bcdgpt" and between[1] in "lr"))
            stress_from_end = 2 if heavy else 3
    stressed = vowels[-stress_from_end] if 0 < stress_from_end <= n else None
    out = []
    for k, (kind, letters) in enumerate(units):
        if kind == "V":
            if k == stressed and n > 1:
                out.append("ˈ")
            out.append(_VIPA[letters])
        elif k > 0 and units[k - 1] == (kind, letters) and letters not in "ckq":
            out.append("ː")                 # a doubled consonant is one long one
        else:
            out.append(_latin_consonant(units, k))
    return "".join(out).replace("kk", "kː")


_RESPELLING = re.compile(r"(?<![\w-])([A-Za-z]+(?:-[A-Za-z]+)+)(?![\w-])")
_IPA_VOWEL = re.compile(r"[aeiouɑɒɔəɛɜɪʊʌæɐ]")


def _is_respelling(token: str) -> bool:
    parts = token.split("-")
    return any(p.isupper() and len(p) >= 2 for p in parts) and any(p.islower() for p in parts)


def _ends_in_offglide(phonemes: str) -> bool:
    """Ends in the ɪ or ʊ of a diphthong (eɪ, aɪ, ɔɪ, əʊ, aʊ): the sounds
    Kokoro runs into a following vowel ("eɪ" + "ə" heard as "ear")."""
    return phonemes.endswith(("ɪ", "ʊ"))


def respelling_phonemes(respelling: str, phonemize: Callable[[str], str],
                        separate_vowels: bool = False) -> str:
    """'ah-GAH-pay' as phonemes: each syllable as English reads it, the
    capitalized one (or a lone syllable) stressed, and a final "s" kept an
    "s" (a respelling writes "z" when it means one).

    separate_vowels (names only): a syllable that starts with a vowel after
    one that ends in a diphthong ("mah-TAY-oh") is marked as its own syllable
    (a secondary stress), so the two are not run together: Kokoro reads the
    bare "eɪəʊ" at the end of a name as "tee-yo" with the "oh" swallowed. An unstressed
    "uh" is the schwa of "sofa" ("sah-FEE-uh"), not the "uh" of "hum"."""
    parts = respelling.split("-")
    out = []
    for part in parts:
        # A respelling's g is hard ("ang-GEL"); a soft one is written "j".
        syllable = re.sub(r"g(?=[eiy])", "gh", part.lower())
        if separate_vowels and syllable == "uh" and not part.isupper() and len(parts) > 1:
            out.append("ə")
            continue
        if syllable[:1] in "aeiou":
            # espeak spells a short vowel-first syllable ("os" -> "oh ess"); read it
            # after a "p" and drop the "p".
            p = phonemize("p" + syllable).strip(" .,;:").replace("ˈ", "").replace("ˌ", "")
            p = p[1:] if p.startswith("p") else p
        else:
            p = phonemize(syllable).strip(" .,;:").replace("ˈ", "").replace("ˌ", "")
        if syllable.endswith("s") and p.endswith("z"):
            p = p[:-1] + "s"
        if syllable.endswith("eh") and p.endswith("eɪ"):
            p = p[:-2] + "ɛ"  # a respelling's "eh" is the e of "bed"
        if (part.isupper() and len(part) >= 2) or len(parts) == 1:
            m = _IPA_VOWEL.search(p)
            p = p[:m.start()] + "ˈ" + p[m.start():] if m else "ˈ" + p
        elif separate_vowels and out and p[:1] and _IPA_VOWEL.match(p[0]) and _ends_in_offglide(out[-1]):
            p = "ˌ" + p
        out.append(p)
    return "".join(out)


_CLASSICAL_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def classical_spans(sentence: str, lang: str) -> List[Tuple[int, int, object]]:
    """(start, end, reading) for the Latin and Greek in a line. A reading is
    phonemes, or ("respell", respelling) to be phonemized syllable by syllable."""
    english = lang.startswith("en")
    out: List[Tuple[int, int, object]] = []
    taken = []
    if english:
        for m in _RESPELLING.finditer(sentence):
            if _is_respelling(m.group(1)):
                out.append((m.start(1), m.end(1), ("respell", m.group(1))))
                taken.append((m.start(1), m.end(1)))
    toks = [m for m in _CLASSICAL_WORD.finditer(sentence)
            if not any(a <= m.start() < b for a, b in taken)]
    low = [m.group(0).lower() for m in toks]
    shared = LATIN_ENGLISH_TOO if english else LATIN_SPANISH_TOO
    latin_ctx = "latin" in low or any(w in LATIN_WORDS and w not in shared for w in low)
    greek_ctx = bool(taken) or "greek" in low or any(w in GREEK_RESPELLED and w not in GREEK_ENGLISH_TOO for w in low)
    i = 0
    while i < len(toks):
        j = i
        while j < len(toks) and (low[j] in LATIN_WORDS or low[j] in LATIN_RESPELLED):
            j += 1
        run = list(range(i, j))
        latin_only = [k for k in run if low[k] not in shared]
        if len(run) >= 2 and latin_only and (english or len(latin_only) >= 1):
            for k in run:
                out.append((toks[k].start(), toks[k].end(), latin_ipa(low[k], LATIN_WORDS.get(low[k], 0))))
        elif len(run) == 1 and english:
            w = low[i]
            if w in LATIN_RESPELLED and (w not in shared or latin_ctx and w != "in"):
                out.append((toks[i].start(), toks[i].end(), ("respell", LATIN_RESPELLED[w])))
            elif w in LATIN_WORDS and w not in shared:
                out.append((toks[i].start(), toks[i].end(), latin_ipa(w, LATIN_WORDS[w])))
        if english and j == i and low[i] in GREEK_RESPELLED and (low[i] not in GREEK_ENGLISH_TOO or greek_ctx):
            out.append((toks[i].start(), toks[i].end(), ("respell", GREEK_RESPELLED[low[i]])))
        i = max(j, i + 1)
    return sorted(out)


# region classical-words
# Generated by scripts/voice/build_classical_words.py from Bede's Latin and
# Greek catalogs. Do not edit by hand: change the catalogs or the script, then run it.
LATIN_WORDS = {
    "ad": 0,
    "adveniat": 0,
    "agnus": 0,
    "alleluia": 2,
    "amen": 0,
    "anima": 0,
    "animæ": 0,
    "autem": 0,
    "ave": 0,
    "benedicta": 0,
    "benedictus": 0,
    "bonae": 0,
    "caeli": 0,
    "caelis": 0,
    "caelo": 0,
    "caritas": 0,
    "christe": 0,
    "christi": 0,
    "corde": 0,
    "corpus": 0,
    "credendi": 0,
    "credo": 0,
    "cum": 0,
    "da": 0,
    "dei": 0,
    "deo": 0,
    "deum": 0,
    "deus": 0,
    "dicit": 0,
    "diliges": 0,
    "domini": 0,
    "dominum": 0,
    "dominus": 0,
    "dona": 0,
    "dulcedo": 2,
    "ecce": 0,
    "ego": 0,
    "ei": 0,
    "eleison": 0,
    "erat": 0,
    "es": 0,
    "est": 0,
    "et": 0,
    "ex": 0,
    "excelsis": 0,
    "fiat": 0,
    "fides": 0,
    "filii": 0,
    "filio": 0,
    "gaudentes": 0,
    "gloria": 0,
    "gloriam": 0,
    "gratia": 0,
    "gratias": 0,
    "hodie": 0,
    "hominibus": 0,
    "horum": 0,
    "hosanna": 0,
    "hæc": 0,
    "in": 0,
    "inimica": 2,
    "instantes": 0,
    "ite": 0,
    "jesus": 0,
    "kyrie": 0,
    "labora": 2,
    "laetare": 2,
    "laudamus": 2,
    "lex": 0,
    "lumen": 0,
    "magnificat": 0,
    "maiorem": 2,
    "major": 0,
    "manent": 0,
    "maria": 2,
    "mater": 0,
    "me": 0,
    "mea": 0,
    "mente": 0,
    "miserere": 2,
    "misericordiae": 0,
    "missa": 0,
    "mulieribus": 0,
    "mundi": 0,
    "nemo": 0,
    "nisi": 0,
    "nobis": 0,
    "nomen": 0,
    "nomine": 0,
    "noster": 0,
    "nostra": 0,
    "nostrum": 0,
    "nunc": 0,
    "omnipotentem": 0,
    "ora": 0,
    "orandi": 0,
    "orationi": 2,
    "otiositas": 0,
    "pace": 0,
    "pacem": 0,
    "panem": 0,
    "pater": 0,
    "patientes": 0,
    "patrem": 0,
    "patri": 0,
    "patris": 0,
    "pax": 0,
    "peccata": 2,
    "peccatoribus": 0,
    "per": 0,
    "plena": 0,
    "pleni": 0,
    "principio": 0,
    "principium": 0,
    "pro": 0,
    "proximum": 0,
    "prudentia": 0,
    "qui": 0,
    "quotidianum": 2,
    "regina": 2,
    "regnum": 0,
    "requiescat": 0,
    "sabaoth": 0,
    "saecula": 0,
    "saeculorum": 2,
    "salve": 0,
    "sancta": 0,
    "sancte": 0,
    "sancti": 0,
    "sanctificetur": 2,
    "sancto": 0,
    "sanctorum": 2,
    "sanctus": 0,
    "sapientia": 0,
    "sapientiæ": 0,
    "scientia": 0,
    "semper": 0,
    "sicut": 0,
    "spe": 0,
    "spes": 0,
    "spiritu": 0,
    "spiritui": 0,
    "spiritus": 0,
    "sum": 0,
    "sunt": 0,
    "te": 0,
    "tecum": 0,
    "teipsum": 0,
    "terra": 0,
    "timor": 0,
    "tollis": 0,
    "tollit": 0,
    "tota": 0,
    "toto": 0,
    "totus": 0,
    "tria": 0,
    "tribulatione": 2,
    "tu": 0,
    "tua": 0,
    "tuo": 0,
    "tuum": 0,
    "tuus": 0,
    "unum": 0,
    "veni": 0,
    "venit": 0,
    "veritas": 0,
    "via": 0,
    "vita": 0,
    "vobiscum": 0,
    "voluntas": 0,
    "voluntatis": 2
}
LATIN_RESPELLED = {
    "amen": "AH-men",
    "aqua": "AH-kwah",
    "caelum": "CHAY-loom",
    "caritas": "KAH-ree-tahs",
    "credo": "KREH-doh",
    "deus": "DEH-oos",
    "evangelium": "eh-vahn-GHEH-lee-oom",
    "fides": "FEE-dess",
    "gloria": "GLOH-ree-ah",
    "gratia": "GRAH-tsee-ah",
    "humilitas": "hoo-MEE-lee-tahs",
    "justitia": "yoo-STEE-tsee-ah",
    "lux": "looks",
    "misericordia": "mee-seh-ree-KOR-dee-ah",
    "pax": "pahks",
    "sapientia": "sah-pee-EN-tsee-ah",
    "spes": "spess",
    "terra": "TEH-rah",
    "testamentum": "tess-tah-MEN-toom",
    "verbum": "VEHR-boom",
    "veritas": "VEH-ree-tahs",
    "via": "VEE-ah",
    "vita": "VEE-tah"
}
GREEK_RESPELLED = {
    "agape": "ah-GAH-pay",
    "agapē": "ah-GAH-pay",
    "aletheia": "ah-LAY-thay-ah",
    "alētheia": "ah-LAY-thay-ah",
    "amen": "ah-MANE",
    "amēn": "ah-MANE",
    "basileia": "bah-si-LAY-ah",
    "charis": "KAH-ris",
    "christos": "chris-TOSS",
    "doxa": "DOX-ah",
    "eirene": "ay-RAY-nay",
    "eirēnē": "ay-RAY-nay",
    "ekklesia": "ek-klay-SEE-ah",
    "ekklēsia": "ek-klay-SEE-ah",
    "elpis": "el-PIS",
    "euangelion": "yoo-ang-GEL-ee-on",
    "hodos": "ho-DOSS",
    "koinonia": "koy-no-NEE-ah",
    "koinōnia": "koy-no-NEE-ah",
    "logos": "LOG-os",
    "martyria": "mar-too-REE-ah",
    "metanoia": "meh-TAH-noy-ah",
    "phos": "foce",
    "phōs": "foce",
    "pistis": "PIS-tis",
    "sophia": "so-FEE-ah",
    "theos": "theh-OSS",
    "zoe": "zo-AY",
    "zōē": "zo-AY"
}
LATIN_ENGLISH_TOO = frozenset([
    "a",
    "ad",
    "alleluia",
    "amen",
    "aqua",
    "ave",
    "corpus",
    "credo",
    "cum",
    "da",
    "dona",
    "ego",
    "ei",
    "es",
    "est",
    "ex",
    "fiat",
    "gloria",
    "hosanna",
    "in",
    "jesus",
    "lex",
    "lumen",
    "lux",
    "major",
    "maria",
    "mater",
    "me",
    "nemo",
    "pace",
    "pater",
    "pax",
    "per",
    "pro",
    "regina",
    "salve",
    "semper",
    "sum",
    "te",
    "terra",
    "tota",
    "toto",
    "tu",
    "veni",
    "via",
    "vita"
])
LATIN_SPANISH_TOO = frozenset([
    "a",
    "ad",
    "amen",
    "anima",
    "ave",
    "credo",
    "da",
    "de",
    "dona",
    "ego",
    "es",
    "ex",
    "fiat",
    "gloria",
    "in",
    "maria",
    "me",
    "mente",
    "ora",
    "pro",
    "salve",
    "se",
    "te",
    "tu",
    "via"
])
GREEK_ENGLISH_TOO = frozenset([
    "agape",
    "amen",
    "doxa",
    "logos",
    "sophia"
])
# endregion classical-words


# ── The pronunciation lexicon and learners' names ──────────────────────────
# Owner report 2026-12-10: "bullied" sounded like "bull-id", and a name ending
# in "ay-oh" lost its "oh". voice-service/lexicon.json holds words espeak-ng reads wrong,
# found by scripts/voice/pronunciation_audit.py against a reference dictionary
# and reviewed one by one: each entry is the reading Bede speaks, the reading
# espeak gave when it was measured, and why. An entry applies to a whole word
# only (case does not matter, a possessive "'s" is kept), never inside another
# word, and only to what is spoken; the text on screen is untouched. A word a
# context rule above settles (read, lead, wind...) keeps that rule.
#
# A learner's name can also be said the family's way: the API sends the name
# and a plain respelling a parent typed ("mah-TAY-oh") with each line
# (`names` in the request), and that name is said as the respelling. Nothing
# is kept after the line.

LEXICON_PATH = os.path.join(HERE, "lexicon.json")
_LEX_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)
#: A respelling a parent may type, and a name it applies to: letters, with
#: syllables split by hyphens and words by spaces (or an apostrophe in a name).
_NAME_TEXT = re.compile(r"^[^\W\d_]+(?:[- '’][^\W\d_]+)*$", re.UNICODE)
MAX_NAMES = 4
MAX_NAME_CHARS = 50
MAX_SAY_CHARS = 60


def read_lexicon(path: str = LEXICON_PATH) -> Dict[str, Dict[str, str]]:
    """locale ("en", "es") -> lowercased word -> phonemes. Missing or broken:
    an empty lexicon, never a voice that will not start."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        log.warning("the pronunciation lexicon could not be read; espeak's readings are used")
        return {}
    out: Dict[str, Dict[str, str]] = {}
    for locale in LOCALES:
        entries = data.get(locale) if isinstance(data, dict) else None
        if not isinstance(entries, dict):
            continue
        out[locale] = {word.lower(): entry["phonemes"] for word, entry in entries.items()
                       if isinstance(entry, dict) and isinstance(entry.get("phonemes"), str)
                       and entry["phonemes"].strip()}
    return out


LEXICON = read_lexicon()


def _with_possessive(phonemes: str) -> str:
    """The reading of "X's" from the reading of X."""
    core = phonemes.rstrip("ˈˌː")
    if core.endswith(("s", "z", "ʃ", "ʒ", "tʃ", "dʒ")):
        return phonemes + "ɪz"
    if core.endswith(("p", "t", "k", "f", "θ")):
        return phonemes + "s"
    return phonemes + "z"


def lexicon_spans(sentence: str, lang: str,
                  lexicon: Optional[Dict[str, Dict[str, str]]] = None) -> List[Tuple[int, int, str]]:
    """(start, end, phonemes) for every whole word the lexicon corrects."""
    table = (LEXICON if lexicon is None else lexicon).get(lang.split("-", 1)[0].lower(), {})
    if not table:
        return []
    out = []
    for m in _LEX_WORD.finditer(sentence):
        word = m.group(0).lower().replace("’", "'")
        if word in table:
            out.append((m.start(), m.end(), table[word]))
        elif word.endswith("'s") and word[:-2] in table:
            out.append((m.start(), m.end(), _with_possessive(table[word[:-2]])))
    return out


def clean_names(value) -> List[Tuple[str, str]]:
    """(name, respelling) pairs from a request's `names`; anything malformed
    is left out (the line is still spoken, the name as espeak reads it)."""
    if not isinstance(value, list):
        return []
    out = []
    for item in value[:MAX_NAMES]:
        if not isinstance(item, dict):
            continue
        name, say = item.get("name"), item.get("say")
        if not isinstance(name, str) or not isinstance(say, str):
            continue
        name, say = " ".join(name.split()), " ".join(say.split())
        if not (0 < len(name) <= MAX_NAME_CHARS and 0 < len(say) <= MAX_SAY_CHARS):
            continue
        if _NAME_TEXT.match(name) and _NAME_TEXT.match(say):
            out.append((name, say))
    return out


def name_phonemes(say: str, phonemize: Callable[[str], str], lang: str) -> str:
    """A parent's respelling of a name as phonemes. English: each syllable as
    English reads it, the capitalized one stressed (respelling_phonemes).
    Spanish, whose spelling already says how a word sounds: the syllables
    read in Spanish, the capitalized one stressed, or the whole word read as
    written when none is capitalized."""
    words = []
    for word in say.split():
        parts = [p for p in re.split(r"[-'’]", word) if p]
        if lang.startswith("en"):
            words.append(respelling_phonemes("-".join(parts), phonemize, separate_vowels=True))
            continue
        if not any(p.isupper() and len(p) >= 2 for p in parts):
            words.append(phonemize("".join(parts).lower()).strip(" .,;:"))
            continue
        syllables = []
        for part in parts:
            p = phonemize(part.lower()).strip(" .,;:").replace("ˈ", "").replace("ˌ", "")
            if part.isupper() and len(part) >= 2:
                m = _IPA_VOWEL.search(p)
                p = p[:m.start()] + "ˈ" + p[m.start():] if m else "ˈ" + p
            syllables.append(p)
        words.append("".join(syllables))
    return " ".join(w for w in words if w)


def name_spans(sentence: str, names: Sequence[Tuple[str, str]], phonemize: Callable[[str], str],
               lang: str) -> List[Tuple[int, int, str]]:
    """(start, end, phonemes) for every place a learner's name is said."""
    out: List[Tuple[int, int, str]] = []
    for name, say in names:
        words = normalize(name, lang).split()
        pattern = re.compile(r"(?<![^\W_])" + r"\s+".join(re.escape(w) for w in words)
                             + r"(?:['’]s)?(?![^\W_])", re.IGNORECASE | re.UNICODE)
        reading = None
        for m in pattern.finditer(sentence):
            if any(a < m.end() and m.start() < b for a, b, _ in out):
                continue
            if reading is None:
                reading = name_phonemes(say, phonemize, lang)
            if not reading:
                break
            said = reading
            if m.group(0).lower().endswith(("'s", "’s")):
                said = _with_possessive(reading)
            out.append((m.start(), m.end(), said))
    return out


def phonemes_with_overrides(sentence: str, phonemize: Callable[[str], str],
                            lang: str = "en-gb", names: Sequence[Tuple[str, str]] = (),
                            lexicon: Optional[Dict[str, Dict[str, str]]] = None) -> Optional[str]:
    """The phonemes to give Kokoro for `sentence` when a rule changes one of
    its words, or None to give Kokoro the text unchanged (no rule matched, or
    the placeholder could not be matched one for one). In order, the first to
    claim a word keeps it: a learner's name said the family's way (`names`),
    the Latin and Greek (classical_spans, both languages), the English context
    rules (English only), then the lexicon (lexicon.json, per language)."""
    found: List[Tuple[int, int, str]] = []

    def claim(spans) -> None:
        for start, end, reading in spans:
            if not any(a < end and start < b for a, b, _ in found):
                found.append((start, end, reading))

    if names:
        claim(name_spans(sentence, names, phonemize, lang))
    claim((start, end, respelling_phonemes(r[1], phonemize) if isinstance(r, tuple) else r)
          for start, end, r in classical_spans(sentence, lang))
    if lang.startswith("en"):
        claim(overrides(sentence))
    claim(lexicon_spans(sentence, lang, lexicon))
    found.sort()
    placeholder = placeholder_for(lang)
    if not found or placeholder in sentence.lower():
        return None
    swapped, at = [], 0
    for start, end, _ in found:
        swapped.append(sentence[at:start])
        swapped.append(placeholder)
        at = end
    swapped.append(sentence[at:])
    marker = phonemize(placeholder).strip(" .")
    phonemes = phonemize("".join(swapped))
    if not marker or phonemes.count(marker) != len(found):
        return None
    for _, _, reading in found:
        phonemes = phonemes.replace(marker, reading, 1)
    return phonemes


def synthesize_piece(model, piece: str, voice: str, speed: float, lang: str,
                     names: Sequence[Tuple[str, str]] = ()):
    """One piece through Kokoro: as text, or, when a pronunciation rule,
    the lexicon or a learner's name settles one of its words, as the phonemes
    of the whole piece with that word's reading put in. Same model, voice,
    speed and output either way."""
    if lang.startswith("en"):
        phonemes = phonemes_with_overrides(piece, lambda s: model.tokenizer.phonemize(s, lang), lang, names)
        if phonemes:
            return model.create(phonemes, voice=voice, speed=speed, lang=lang, is_phonemes=True)
    if lang == "es-419":
        phonemize = lambda s: model.tokenizer.phonemize(s, lang)
        changed = phonemes_with_overrides(piece, phonemize, lang, names)
        phonemes = changed or phonemize(piece)
        # espeak's Latin American Spanish doubles the "ll" between vowels
        # ("calle" -> kˈajje) where it reads "llena" as ʝˈena: one sound.
        if changed or "jj" in phonemes:
            return model.create(phonemes.replace("jj", "ʝ"), voice=voice, speed=speed, lang=lang,
                                is_phonemes=True)
    return model.create(piece, voice=voice, speed=speed, lang=lang)

def quiet_engine() -> None:
    """kokoro-onnx logs the phonemes of every line at DEBUG (and its logger
    follows a LOG_LEVEL environment variable), and phonemizer can log pieces
    of the text. Only their errors are kept, which this server never lets
    carry the text."""
    for name in ("kokoro_onnx", "phonemizer"):
        logging.getLogger(name).setLevel(logging.ERROR)


# ── Loudness ────────────────────────────────────────────────────────────────
# Kokoro's raw output measured about -24 dBFS RMS with peaks reaching 0 dBFS
# (owner report, 2026-11-30): quiet on a tablet speaker, and clipped on its
# loudest syllables. Every line is now brought to one loudness and held under
# a peak ceiling before it is encoded, after its sentence parts are joined,
# so one line never changes loudness partway through.
#
# The measure is a gated RMS in the manner of ITU-R BS.1770 (400 ms blocks
# with 75% overlap, an absolute gate at -70 dBFS and a relative gate 10 dB
# below the mean of what passed it), without the K-weighting filter: the
# gating is what keeps the pauses between sentences from dragging the measure
# down, and the filter would need scipy (pyloudnorm's dependency), which is a
# large addition to the voice image for a small difference on one voice's
# speech. numpy is already here.
TARGET_DBFS = -18.0         # typical speech loudness for playback on a device
CEILING_DBFS = -1.0         # no sample above this, so nothing clips
MAX_GAIN_DB = 24.0          # a near-silent line is never raised into noise
SILENT_BELOW_DBFS = -60.0   # quieter than this is treated as silence: left alone
_BLOCK_S, _HOP_S = 0.4, 0.1
_LIMITER_S = 0.005          # how far either side of a peak the limiter reaches


def loudness_dbfs(samples, rate: int = SAMPLE_RATE) -> float:
    """Gated RMS loudness of float samples in [-1, 1], in dBFS (-inf when
    silent). See the note above for the gating."""
    import numpy as np

    x = np.asarray(samples, dtype=np.float64)
    if x.size == 0:
        return float("-inf")
    block, hop = int(_BLOCK_S * rate), int(_HOP_S * rate)
    if x.size <= block:
        powers = np.array([np.mean(x * x)])
    else:
        sq = np.concatenate(([0.0], np.cumsum(x * x)))
        starts = np.arange(0, x.size - block + 1, hop)
        powers = (sq[starts + block] - sq[starts]) / block
    floor = 10 ** (-70 / 10)
    powers = powers[powers > floor]
    if powers.size == 0:
        return float("-inf")
    relative = np.mean(powers) * 10 ** (-10 / 10)
    kept = powers[powers > relative]
    return float(10 * np.log10(np.mean(kept if kept.size else powers)))


def _sliding_min(values, half: int):
    """Minimum over [i - half, i + half] for every i (van Herk/Gil-Werman,
    linear in the length of `values`)."""
    import numpy as np

    width = 2 * half + 1
    padded = np.concatenate((np.full(half, np.inf), values, np.full(half + width, np.inf)))
    blocks = padded[: (padded.size // width) * width].reshape(-1, width)
    prefix = np.minimum.accumulate(blocks, axis=1).ravel()
    suffix = np.minimum.accumulate(blocks[:, ::-1], axis=1)[:, ::-1].ravel()
    n = values.size
    return np.minimum(suffix[:n], prefix[width - 1: width - 1 + n])


def limit_peaks(samples, rate: int = SAMPLE_RATE, ceiling_dbfs: float = CEILING_DBFS):
    """A smooth peak limiter: wherever a sample would pass the ceiling, the
    gain is lowered over a few milliseconds either side of it (a minimum
    filter, then a moving average no wider than it, so the averaged gain at a
    peak is never above what that peak needs). Smooth gain rather than a hard
    clip keeps the waveform's shape, which is what keeps it free of the
    crackle clipping makes. A final clip at the ceiling only catches rounding."""
    import numpy as np

    x = np.asarray(samples, dtype=np.float32)
    ceiling = 10 ** (ceiling_dbfs / 20)
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak <= ceiling:
        return x
    need = np.minimum(1.0, ceiling / np.maximum(np.abs(x).astype(np.float64), 1e-9))
    half = max(1, int(_LIMITER_S * rate))
    floor = _sliding_min(need, half)
    width = 2 * half + 1
    csum = np.concatenate(([0.0], np.cumsum(np.pad(floor, half, mode="edge"))))
    gain = (csum[width:] - csum[:-width]) / width
    return np.clip(x * gain[: x.size].astype(np.float32), -ceiling, ceiling)


def level(samples, rate: int = SAMPLE_RATE, target_dbfs: float = TARGET_DBFS,
          ceiling_dbfs: float = CEILING_DBFS):
    """One spoken line at TARGET_DBFS gated loudness, with no peak above
    CEILING_DBFS. The limiter takes a little loudness off the loudest
    syllables, so the gain is corrected once more after it."""
    import numpy as np

    x = np.asarray(samples, dtype=np.float32)
    measured = loudness_dbfs(x, rate)
    if not np.isfinite(measured) or measured < SILENT_BELOW_DBFS:
        return limit_peaks(x, rate, ceiling_dbfs)
    total = 0.0
    out = x
    for _ in range(3):
        step = min(target_dbfs - measured, MAX_GAIN_DB - total)
        total += step
        out = limit_peaks(x * np.float32(10 ** (total / 20)), rate, ceiling_dbfs)
        measured = loudness_dbfs(out, rate)
        if abs(target_dbfs - measured) < 0.25 or total >= MAX_GAIN_DB:
            break
    return out


def to_wav(samples, rate: int = SAMPLE_RATE) -> bytes:
    """Float samples in [-1, 1] -> 16-bit PCM mono WAV bytes."""
    import numpy as np

    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767.0).astype("<i2")
    with io.BytesIO() as out:
        with wave.open(out, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(pcm.tobytes())
        return out.getvalue()


# ── Compressed audio, for the public demo only ─────────────────────────────
# WAV is about 48 KB for every second of speech. On a family's own network
# that costs nothing, so a product install keeps WAV. The public demo sends
# every line over the internet from one small Render instance (a 9.4-second
# line was 900 KB), so its API asks for AAC instead (`"format": "aac"`), the
# codec the earlier OpenAI path used and both apps already play, iOS Safari
# included: ADTS, mono, AAC_BITRATE. The encoder is PyAV (BSD-3-Clause, its
# wheel bundling an LGPL build of FFmpeg), installed only in the demo image's
# voice environment (requirements-demo.lock.txt, deploy/demo/Dockerfile); the
# product voice image does not carry it. Without it, or if encoding fails,
# the line is answered as WAV: a bigger line, never a silent one.
AAC_BITRATE = 56_000

# Encoder padding (measured 2026-12-02 on real Kokoro clips, decoded both by
# FFmpeg and by real Chromium's decodeAudioData; docs/VOICE_SETUP.md, "Keeping
# Bede's voice smooth on a slow connection"): AAC adds one frame of encoder
# priming, 1024 samples (42.7 ms at 24 kHz), of silence before the speech, and
# fills the last frame with up to 1024 more after it. A line spoken in
# several pieces hears that at every join, on top of the silence Kokoro itself
# leaves at each end of a clip. So before encoding, the samples at each end of
# a clip quieter than PAD_TRIM_DBFS (inaudible) are dropped, at most
# AAC_FRAME_SAMPLES at each end: the encoder's own padding then takes their
# place instead of adding to them. No sample at or above that level is
# touched, so the speech, the voice, its speed, the codec and the bitrate are
# what they were. A decoder that skips the priming (no ADTS signal tells one
# to) loses only silence. WAV (the product) is not changed.
AAC_FRAME_SAMPLES = 1024
PAD_TRIM_DBFS = -60.0


def trim_for_aac(pcm):
    """16-bit samples with the inaudible ends dropped, at most one AAC frame
    from each end. Returns the array unchanged when it is all quiet."""
    import numpy as np

    floor = 32768.0 * 10 ** (PAD_TRIM_DBFS / 20)
    loud = np.flatnonzero(np.abs(pcm.astype(np.int32)) > floor)
    if loud.size == 0:
        return pcm
    start = min(int(loud[0]), AAC_FRAME_SAMPLES)
    end = max(int(loud[-1]) + 1, pcm.size - AAC_FRAME_SAMPLES)
    return pcm[start:end]


def to_aac(wav: bytes) -> Optional[bytes]:
    """16-bit mono WAV bytes -> AAC in ADTS, or None when the encoder is not
    installed or fails (the caller then sends the WAV)."""
    try:
        import av
        import numpy as np

        with wave.open(io.BytesIO(wav)) as src:
            rate, channels, width = src.getframerate(), src.getnchannels(), src.getsampwidth()
            pcm = np.frombuffer(src.readframes(src.getnframes()), dtype="<i2")
        if channels != 1 or width != 2 or pcm.size == 0:
            return None
        pcm = trim_for_aac(pcm)
        out = io.BytesIO()
        with av.open(out, mode="w", format="adts") as container:
            stream = container.add_stream("aac", rate=rate, layout="mono")
            stream.bit_rate = AAC_BITRATE
            frame = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="s16", layout="mono")
            frame.sample_rate = rate
            for packet in stream.encode(frame):
                container.mux(packet)
            for packet in stream.encode(None):
                container.mux(packet)
        data = out.getvalue()
        return data or None
    except Exception as exc:  # noqa: BLE001 - no encoder, or it failed: send WAV
        log.warning("AAC encoding unavailable, sending WAV: %s", type(exc).__name__)
        return None


def read_manifest(path: str = MANIFEST) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def voice_files(manifest: dict, directory: str) -> Optional[Dict[str, str]]:
    """{name: path} for every file the manifest names, when all are present in
    `directory`; None otherwise (the voice was not kept, or not mounted)."""
    files = manifest.get("files") or {}
    if not files:
        return None
    paths = {name: os.path.join(directory, os.path.basename(spec.get("path", ""))) for name, spec in files.items()}
    return paths if all(os.path.isfile(p) for p in paths.values()) else None


class ClientGone(Exception):
    """The caller hung up before its line was finished: stop, say nothing."""


# The request being served on this thread, so a synthesizer can ask whether
# its caller is still there without every stand-in voice needing a new
# argument. Set by the handler around each synthesis.
_request = threading.local()

def caller_gone() -> bool:
    """True when this request's client has hung up. Anything the voice
    cannot tell (no request, no socket) is "still there": a line is never
    dropped on a guess."""
    check = getattr(_request, "gone", None)
    return bool(check and check())


def speak_line(text: str, lock, synth, pause, wrap) -> bytes:
    """One line, one piece at a time, behind the voice's one lock.

    The voice speaks one line at a time (memory, and espeak-ng is
    process-global), so lines wait in a queue. A caller that gave up
    (the browser aborted, the API's own timer ran out) must not still be
    served: that work is wasted, and every later line waits behind it. So the
    caller is looked at when the lock is won and again before every piece
    (a long line is several). A line nobody is waiting for is never begun.
    """
    with lock:
        parts = []
        for piece in pieces(text):
            if caller_gone():  # looked at again once the lock is ours, and between pieces
                raise ClientGone()
            samples = synth(piece)
            if parts:
                parts.append(pause())
            parts.append(samples)
        return wrap(parts)


def kokoro_voices(files: Dict[str, str], manifest: dict) -> Dict[str, Synthesizer]:
    """One Kokoro model, loaded once, speaking every language in the
    manifest with the same voice and speed."""
    # onnxruntime carries a telemetry client (its binary names a Microsoft
    # collector). The voice's network has no route out anyway; this turns it
    # off as well, before the first session is made.
    os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
    import onnxruntime  # imported here so tests need no Kokoro
    from kokoro_onnx import Kokoro

    onnxruntime.disable_telemetry_events()
    quiet_engine()
    # BEDE_VOICE_THREADS caps how many CPU threads one line may use, for a
    # machine where the voice shares the CPU with the API in one container
    # (the public demo). Unset or 0: onnxruntime's default, every core.
    threads = int(os.environ.get("BEDE_VOICE_THREADS", "0") or 0)
    if threads > 0:
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        session = onnxruntime.InferenceSession(files["model"], sess_options=options,
                                               providers=["CPUExecutionProvider"])
        model = Kokoro.from_session(session, files["voices"])
    else:
        model = Kokoro(files["model"], files["voices"])
    quiet_engine()  # kokoro_onnx sets its logger level when imported
    voice, speed = manifest["voice"], float(manifest["speed"])
    if voice not in model.voices:
        raise ValueError(f"voice {voice!r} is not in the voices file")
    lock = threading.Lock()  # one line at a time: memory, and espeak-ng is process-global

    def make(lang: str) -> Synthesizer:
        def speak(text: str, names: Sequence[Tuple[str, str]] = ()) -> bytes:
            import numpy as np

            state = {"rate": SAMPLE_RATE}

            def synth(piece: str):
                samples, state["rate"] = synthesize_piece(model, piece, voice, speed, lang, names)
                return np.asarray(samples, dtype=np.float32)

            def wrap(parts):
                # The whole line is levelled at once, after its parts are joined.
                return to_wav(level(np.concatenate(parts), state["rate"]), state["rate"])

            return speak_line(normalize(text, lang), lock, synth,
                              lambda: np.zeros(int(PAUSE_SECONDS * state["rate"]), dtype=np.float32), wrap)
        return speak

    return {locale: make(lang) for locale, lang in manifest["languages"].items() if locale in LOCALES}


def load_voices(env: Dict[str, str],
                factory: Callable[[Dict[str, str], dict], Dict[str, Synthesizer]] = kokoro_voices,
                manifest_path: str = MANIFEST) -> Dict[str, Synthesizer]:
    manifest = read_manifest(manifest_path)
    directory = env.get("BEDE_VOICE_DIR", "").strip() or BUILTIN_DIR
    files = voice_files(manifest, directory)
    if files is None:
        return {}
    try:
        return factory(files, manifest)
    except Exception as exc:  # noqa: BLE001 - a broken voice means text-first, not a restart loop
        log.error("the voice could not be loaded: %s", type(exc).__name__)
        return {}


def make_handler(voices: Dict[str, Synthesizer]) -> type:
    class Handler(BaseHTTPRequestHandler):
        server_version = "bede-voice"
        sys_version = ""

        def log_message(self, fmt: str, *args) -> None:  # never the body
            log.info("%s %s", self.command, self.path.split("?", 1)[0])

        def _caller_gone(self) -> bool:
            """True once the client has closed its end. Each request is its
            own connection (HTTP/1.0), so after the body is read, anything
            readable on the socket is either a close or nothing we expect;
            a close reads as an empty peek."""
            try:
                if not select.select([self.connection], [], [], 0)[0]:
                    return False
                return self.connection.recv(1, socket.MSG_PEEK) == b""
            except (OSError, ValueError):
                return True

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                # The caller left before the answer: nothing to tell it, and
                # nothing worth a traceback.
                log.info("the caller hung up before its answer")

        def _error(self, status: int, reason: str) -> None:
            self._send(status, json.dumps({"error": reason}).encode(), "application/json")

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send(200, json.dumps({"voices": sorted(voices)}).encode(), "application/json")
            else:
                self._error(404, "not_found")

        def do_POST(self) -> None:
            if self.path != "/synthesize":
                self._error(404, "not_found")
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length <= 0 or length > MAX_BODY_BYTES:
                self._error(413 if length > MAX_BODY_BYTES else 400, "bad_length")
                return
            try:
                data = json.loads(self.rfile.read(length))
                text = data.get("text") if isinstance(data, dict) else None
                locale = data.get("locale", "en") if isinstance(data, dict) else None
                fmt = data.get("format", "wav") if isinstance(data, dict) else None
                names = clean_names(data.get("names")) if isinstance(data, dict) else []
            except (ValueError, UnicodeDecodeError):
                self._error(400, "bad_json")
                return
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
                self._error(400, "bad_text")
                return
            if not isinstance(locale, str):
                self._error(400, "bad_locale")
                return
            if fmt not in ("wav", "aac"):
                self._error(400, "bad_format")
                return
            speak = voices.get(locale.split("-", 1)[0].lower())
            if speak is None:
                # No voice for this language: silence, never another language's voice.
                self._error(404, "no_voice_for_locale")
                return
            line = speakable(text)
            if not line:
                # Only Greek (or only punctuation): nothing is read aloud.
                self._error(422, "nothing_to_speak")
                return
            _request.gone = self._caller_gone
            try:
                # A learner's name said the family's way, for this line only.
                audio = speak(line, names=names) if names else speak(line)
            except ClientGone:
                # Nobody is waiting: the line was not (or not all) made.
                log.info("the caller hung up; the line was not finished")
                return
            except Exception as exc:  # noqa: BLE001 - report the type, never the text
                log.error("synthesis failed: %s", type(exc).__name__)
                self._error(500, "synthesis_failed")
                return
            finally:
                _request.gone = None
            if self._caller_gone():  # left while the last piece was made: nothing to encode or send
                log.info("the caller hung up; the line was not sent")
                return
            if fmt == "aac":
                compressed = to_aac(audio)
                if compressed:
                    self._send(200, compressed, "audio/aac")
                    return
            self._send(200, audio, "audio/wav")

    return Handler


def serve(host: str, port: int, voices: Dict[str, Synthesizer]) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(voices))


def main(env: Optional[Dict[str, str]] = None) -> None:
    env = dict(os.environ if env is None else env)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    quiet_engine()
    voices = load_voices(env)
    if not voices:
        # Not an error to exit on: the API reads an empty /health as "no
        # voice" and lessons are text-first.
        log.warning("No voice installed; Bede will be text-first. See bede-voice.json.")
    host = env.get("BEDE_VOICE_HOST", "0.0.0.0")
    port = int(env.get("BEDE_VOICE_PORT", "5000"))
    log.info("Bede's voice listening on %s:%d with voices %s", host, port, ", ".join(sorted(voices)) or "none")
    serve(host, port, voices).serve_forever()


if __name__ == "__main__":
    main()
