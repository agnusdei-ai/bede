#!/usr/bin/env python3
"""Write the classical-words block in voice-service/server.py from Bede's catalogs.

The voice service is its own image and cannot import the backend, so what it
needs to know about Latin and Greek is copied into server.py between
"# region classical-words" and "# endregion classical-words", generated here
from the single sources: services/latin_catalog.py and services/greek_catalog.py
(each term's and vocabulary word's own respelling, "FEE-dess", "ah-GAH-pay",
which is what Bede is told to teach), every Latin word in the Latin catalog's
texts, and the common liturgical words below. homeschool-api's
tests/test_voice_classical.py fails when the block no longer matches this
script's output, and says to run it again:

    cd homeschool-api && python3 ../scripts/voice/build_classical_words.py

Stress is not in the spelling. LATIN_STRESS records, from the accents printed
in liturgical books (Regína, labóra, María), the words whose stressed syllable
the ordinary rule gets wrong: a long vowel in the next-to-last syllable that
nothing in the spelling shows. Every other word takes the ordinary rule
(server.py's latin_ipa): the next-to-last syllable when it is heavy, else the
one before it.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SERVER = REPO / "voice-service" / "server.py"
sys.path.insert(0, str(REPO / "homeschool-api"))
os.environ.setdefault("SECRET_KEY", "voice-build-" + "x" * 32)
os.environ.setdefault("MASTER_SECRET", "voice-build-" + "y" * 32)
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/build")

START, END = "# region classical-words", "# endregion classical-words"

# Common Latin of the Mass and of prayer a lesson may quote (the Gloria Patri,
# Pater Noster, Ave Maria, Agnus Dei, Gloria, Sanctus, Credo, Salve Regina,
# Regina Caeli, Magnificat, and a few phrases).
LITURGICAL = """
Gloria Patri et Filio et Spiritui Sancto sicut erat in principio et nunc et semper
et in saecula saeculorum Amen Pater noster qui es in caelis sanctificetur nomen tuum
adveniat regnum tuum fiat voluntas tua sicut in caelo et in terra panem nostrum
quotidianum da nobis hodie Ave Maria gratia plena Dominus tecum benedicta tu in
mulieribus Sancta Maria Mater Dei ora pro nobis peccatoribus Agnus Dei qui tollis
peccata mundi miserere nobis dona nobis pacem Gloria in excelsis Deo et in terra pax
hominibus bonae voluntatis Sanctus Dominus Deus Sabaoth pleni sunt caeli et terra
gloria tua Hosanna in excelsis Benedictus qui venit in nomine Domini Dominus vobiscum
et cum spiritu tuo Deo gratias Ite missa est In nomine Patris et Filii et Spiritus
Sancti Credo in unum Deum Patrem omnipotentem Salve Regina Mater misericordiae vita
dulcedo et spes nostra salve Regina caeli laetare alleluia Magnificat anima mea
Dominum Te Deum laudamus Veni Sancte Spiritus Ecce Agnus Dei ecce qui tollit peccata
mundi Lumen Christi Corpus Christi Requiescat in pace Ad maiorem Dei gloriam Totus
tuus Lex orandi lex credendi Kyrie eleison Christe eleison
"""

# The stressed syllable, counted from the end, where the ordinary rule is wrong
# (a long vowel in the next-to-last syllable). From the printed accents.
LATIN_STRESS = {
    "regina": 2, "labora": 2, "maria": 2, "inimica": 2, "laetare": 2, "orationi": 2,
    "tribulatione": 2, "sanctorum": 2, "saeculorum": 2, "sanctificetur": 2,
    "quotidianum": 2, "miserere": 2, "voluntatis": 2, "dulcedo": 2, "alleluia": 2,
    "laudamus": 2, "maiorem": 2, "peccata": 2,
}

# Latin words that are also ordinary English (or names): alone in an English
# line they are left to English; beside other Latin they are Latin.
ENGLISH_TOO = {
    "a", "ad", "alleluia", "amen", "aqua", "ave", "corpus", "credo", "cum", "da", "ego", "ex",
    "fiat", "gloria", "hosanna", "in", "lumen", "major", "maria", "mater", "me", "nemo", "pace",
    "pater", "pax", "per", "pro", "regina", "salve", "sum", "te", "terra", "toto", "tu", "via",
    "vita", "lux", "veni",
    # Names and abbreviations as well: Jesus, Lex, Dona, "Semper Fi", "est.", "et al."
    "jesus", "lex", "dona", "semper", "est", "es", "ei", "tota",
}
# The same for Spanish lines, where Latin and Spanish share many words.
SPANISH_TOO = {
    "a", "ad", "amen", "anima", "ave", "credo", "da", "de", "dona", "ego", "es", "ex", "fiat",
    "gloria", "in", "maria", "me", "mente", "ora", "pro", "salve", "se", "te", "tu", "via",
}
# Greek transliterations that are also English words: read as Greek only in a
# line about Greek (another classical word, or the word "Greek").
GREEK_ENGLISH_TOO = {"agape", "logos", "sophia", "amen", "doxa"}


def _strip_marks(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def collect() -> dict:
    from services import greek_catalog as g, latin_catalog as la

    respelled: dict[str, str] = {}
    for t in la._TERMS:
        if " " not in t["latin"]:
            respelled[t["latin"].lower()] = t["pronunciation"]
    for words in la._VOCABULARY.values():
        for latin, _english, spoken in words:
            respelled[latin.lower()] = spoken
    greek: dict[str, str] = {}
    for t in g._TERMS:
        for form in {t["transliteration"], t["term_id"]}:
            greek[_strip_marks(form).lower()] = t["pronunciation"]
            greek[form.lower()] = t["pronunciation"]
    for words in g._VOCABULARY.values():
        for _greek, translit, _english, spoken in words:
            greek[_strip_marks(translit).lower()] = spoken
            greek[translit.lower()] = spoken

    texts = [t["latin"] for t in la._TERMS] + [t["anchor_latin"] for t in la._TERMS]
    texts += [v for k, v in la.GREAT_COMMANDMENT.items() if k.endswith("latin") or k == "short_form"]
    catalog_words = {w.lower() for t in texts for w in re.findall(r"[A-Za-zæœÆŒ]+", t)}
    liturgical = {w.lower() for w in re.findall(r"[A-Za-z]+", LITURGICAL)}
    latin = {w: LATIN_STRESS.get(w, 0) for w in sorted(catalog_words | liturgical)}
    missing = set(LATIN_STRESS) - set(latin)
    assert not missing, f"stress given for words no text uses: {sorted(missing)}"
    return {"LATIN_WORDS": latin, "LATIN_RESPELLED": dict(sorted(respelled.items())),
            "GREEK_RESPELLED": dict(sorted(greek.items())),
            "LATIN_ENGLISH_TOO": sorted(ENGLISH_TOO), "LATIN_SPANISH_TOO": sorted(SPANISH_TOO),
            "GREEK_ENGLISH_TOO": sorted(GREEK_ENGLISH_TOO)}


def render(data: dict) -> str:
    import json
    lines = [START, "# Generated by scripts/voice/build_classical_words.py from Bede's Latin and",
             "# Greek catalogs. Do not edit by hand: change the catalogs or the script, then run it."]
    for name, value in data.items():
        body = json.dumps(value, ensure_ascii=False, indent=4, sort_keys=isinstance(value, dict))
        if isinstance(value, list):
            lines.append(f"{name} = frozenset({body})")
        else:
            lines.append(f"{name} = {body}")
    lines.append(END)
    return "\n".join(lines) + "\n"


def write(server: Path = SERVER) -> None:
    text = server.read_text(encoding="utf-8")
    start, end = text.index(START), text.index(END) + len(END) + 1
    server.write_text(text[:start] + render(collect()) + text[end:], encoding="utf-8")


if __name__ == "__main__":
    write()
    print(f"wrote the classical-words block in {SERVER}")
