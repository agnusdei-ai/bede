"""Latin, Greek and respellings in Bede's voice (voice-service/server.py).

Measured 2026-12-06 with the real espeak-ng: read by the English voice, Latin
came out as English ("Fides" as "fydz"), the Greek terms as English words
("agapē" as "AG-ape"), and the respellings Bede gives ("say it: ah-GAH-pay")
letter by letter, because espeak spells a capitalized syllable. The voice now
says a respelling as its syllables, a catalog term as the catalog's own
respelling, and other Latin in Church pronunciation (latin_ipa), and leaves
ordinary English and Spanish words alone.

What the voice knows comes from Bede's own catalogs, copied into a generated
block in server.py by scripts/voice/build_classical_words.py; the first test
fails when that block goes stale. These run with a stand-in phonemizer (CI has
no espeak); the real check is scripts/voice/check_pronunciation.py and the
probe lines in the pull request.
"""
from __future__ import annotations

import importlib.util
import re
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SERVER_PY = REPO / "voice-service" / "server.py"
BUILD = REPO / "scripts" / "voice" / "build_classical_words.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load(SERVER_PY, "bede_voice_server_classical")
build = _load(BUILD, "bede_build_classical_words")


# ── The generated block is the catalogs' ───────────────────────────────────

def test_the_classical_words_block_matches_the_catalogs():
    """If this fails, a catalog or the build script changed: run
    `cd homeschool-api && python3 ../scripts/voice/build_classical_words.py`."""
    text = SERVER_PY.read_text(encoding="utf-8")
    block = text[text.index(build.START):text.index(build.END) + len(build.END) + 1]
    assert block == build.render(build.collect())


def test_every_catalog_term_and_vocabulary_word_has_its_respelling():
    from services import greek_catalog as g, latin_catalog as la
    for t in la._TERMS:
        if " " not in t["latin"]:
            assert mod.LATIN_RESPELLED[t["latin"].lower()] == t["pronunciation"]
    for words in la._VOCABULARY.values():
        for latin, _english, spoken in words:
            assert mod.LATIN_RESPELLED[latin.lower()] == spoken
    for t in g._TERMS:
        assert mod.GREEK_RESPELLED[t["transliteration"].lower()] == t["pronunciation"]
    for words in g._VOCABULARY.values():
        for _greek, translit, _english, spoken in words:
            assert mod.GREEK_RESPELLED[translit.lower()] == spoken


def test_every_latin_word_the_catalog_quotes_is_known():
    from services import latin_catalog as la
    texts = [t["anchor_latin"] for t in la._TERMS] + [la.GREAT_COMMANDMENT["first_latin"],
                                                       la.GREAT_COMMANDMENT["second_latin"]]
    for text in texts:
        for word in re.findall(r"[A-Za-zæœ]+", text):
            assert word.lower() in mod.LATIN_WORDS, word


def test_scripts_voice_is_in_the_ci_change_filter():
    """Without it, an edit to the build script alone skips the test above."""
    workflow = (REPO / ".github" / "workflows" / "test.yml").read_text()
    grep = next(line for line in workflow.splitlines() if "grep -qE '^(homeschool-api/" in line)
    assert "|scripts/voice/|" in grep
    assert "      - 'scripts/voice/**'" in workflow


# ── Church Latin ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("word,stress,ipa", [
    ("Agnus", 0, "ˈaɲus"),            # gn: AH-nyoos
    ("caeli", 0, "tʃˈɛli"),           # c before ae: CHAY-lee
    ("excelsis", 0, "ɛksʃˈɛlsis"),    # xc before e: ek-SHEL-sis
    ("ecce", 0, "ˈɛttʃɛ"),            # ET-che
    ("gratia", 0, "ɡrˈatsia"),        # ti before a vowel: GRAH-tsee-ah
    ("nunc", 0, "nunk"),              # a final c is k
    ("hæc", 0, "ɛk"),                 # h is silent
    ("mihi", 0, "mˈiki"),
    ("Dominum", 0, "dˈɔminum"),       # antepenult by the ordinary rule
    ("peccata", 2, "pɛkːˈata"),       # long a nothing shows: from the stress list
    ("Regina", 2, "rɛdʒˈina"),
    ("Magnificat", 0, "maɲˈifikat"),
    ("qui", 0, "kwi"),
])
def test_latin_is_said_in_church_pronunciation(word, stress, ipa):
    assert mod.latin_ipa(word, stress) == ipa


def test_the_stress_list_only_names_words_some_text_uses():
    assert set(build.LATIN_STRESS) <= set(mod.LATIN_WORDS)
    assert all(mod.LATIN_WORDS[w] == s for w, s in build.LATIN_STRESS.items())


# ── Finding Latin and Greek in a line, and leaving ordinary words alone ────

def _spans(text, lang="en-gb"):
    return [(text[s:e], r) for s, e, r in mod.classical_spans(text, lang)]


def test_a_latin_line_in_an_english_lesson_is_latin():
    words = [w for w, _ in _spans("Agnus Dei, qui tollis peccata mundi.")]
    assert words == ["Agnus", "Dei", "qui", "tollis", "peccata", "mundi"]


def test_a_catalog_term_alone_is_said_as_its_catalog_respelling():
    assert _spans("Our word this week is Caritas.") == [("Caritas", ("respell", "KAH-ree-tahs"))]
    assert _spans("The Greek word agapē means self-giving love.") == [("agapē", ("respell", "ah-GAH-pay"))]


def test_a_respelling_is_found_and_an_ordinary_hyphenated_word_is_not():
    assert _spans("Say it: ah-GAH-pay.") == [("ah-GAH-pay", ("respell", "ah-GAH-pay"))]
    for text in ("A T-shirt and an X-RAY.", "A well-known self-giving love.", "COVID-19 rules."):
        assert _spans(text) == []


@pytest.mark.parametrize("text", [
    "I'll be back in a minute.",
    "We drove via the bridge.",
    "Maria went to the store.",
    "Her credo is simple: be kind.",
    "The salve helped his cut.",
    "My mouth was agape with surprise.",
    "Their logos were on the shirts.",
    "He paid ten dollars per day.",
    "Toto ran after Dorothy.",
    "The major said hello.",
    "Jesus blessed the bread.",
    "Semper Fi, said the Marine.",
    "Lex was late again.",
])
def test_ordinary_english_is_left_alone(text):
    assert _spans(text) == []


@pytest.mark.parametrize("text", [
    "Ora por nosotros, Santa María.",
    "La mente de un niño es curiosa.",
    "Vamos a la escuela vía el parque.",
    "El ave voló sobre el árbol.",
    "Dios te salve, María.",
])
def test_ordinary_spanish_is_left_alone(text):
    assert _spans(text, "es-419") == []


def test_latin_in_a_spanish_lesson_is_latin():
    words = [w for w, _ in _spans("Hoy rezamos: Agnus Dei, qui tollis peccata mundi.", "es-419")]
    assert words == ["Agnus", "Dei", "qui", "tollis", "peccata", "mundi"]


def test_a_greek_word_that_is_also_english_is_greek_only_in_a_line_about_greek():
    assert _spans("My mouth was agape.") == []
    assert [w for w, _ in _spans("In Greek, agape means love.")] == ["agape"]


# ── Respellings into phonemes ──────────────────────────────────────────────
# A stand-in for espeak on single syllables, with its real habits: a vowel-
# first syllable spelled out, "eh" read as "ay", a soft g, a final s voiced.
_SYLLABLES = {"pah": "pˈɑː", "gah": "ɡˈɑː", "pay": "pˈeɪ", "kah": "kˈɑː", "ree": "ɹˈiː", "tahs": "tˈɑːz",
              "log": "lˈɒɡ", "os": "ˌəʊˈɛs", "pos": "pˈɒs", "deh": "dˈeɪ", "poos": "pˈuːs", "ghel": "ɡˈɛl",
              "gel": "dʒˈɛl"}


def _fake(text: str) -> str:
    return " ".join(_SYLLABLES.get(t, f"<{t}>") for t in text.split())


@pytest.mark.parametrize("respelling,phonemes", [
    ("ah-GAH-pay", "ɑːɡˈɑːpeɪ"),
    ("KAH-ree-tahs", "kˈɑːɹiːtɑːs"),    # the final s stays s
    ("LOG-os", "lˈɒɡɒs"),               # "os" not spelled out
    ("DEH-oos", "dˈɛuːs"),              # "eh" is the e of "bed"
    ("GEL", "ɡˈɛl"),                    # a respelling's g is hard
])
def test_a_respelling_becomes_its_syllables_stressed_where_it_is_capitalized(respelling, phonemes):
    assert mod.respelling_phonemes(respelling, _fake) == phonemes


def test_the_voice_hands_kokoro_the_latin_in_church_pronunciation():
    """Invocation: synthesize_piece, the function the server's speak() calls."""
    seen = []
    model = types.SimpleNamespace(
        tokenizer=types.SimpleNamespace(phonemize=lambda text, lang: " ".join(
            "zˈɪɡzaɡ" if w.strip(",.") == "zigzag" else f"<{w}>" for w in text.split())),
        create=lambda text, **kw: seen.append((text, kw.get("is_phonemes"))) or ([0.0], 24000))
    mod.synthesize_piece(model, "Agnus Dei", "bm_fable", 0.8, "en-gb")
    assert seen == [("ˈaɲus dˈɛi", True)]
    seen.clear()
    mod.synthesize_piece(model, "Agnus Dei", "bm_fable", 0.8, "es-419")
    assert seen == [("ˈaɲus dˈɛi", True)]
