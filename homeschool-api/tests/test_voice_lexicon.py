"""
Bede's pronunciation lexicon, learners' names, and the pronunciation harness
(owner report 2026-12-10: "bully versus bull-ed", and a name ending in "ay-oh" said
"Ma-tee-yo"; docs/VOICE_SETUP.md, "The pronunciation harness").

1. voice-service/lexicon.json: every entry records the reading Bede speaks,
   what espeak-ng said when it was measured, its kind and why; every symbol
   is one Kokoro keeps.
2. The server applies an entry to a whole word only (any case, a possessive
   kept), never inside another word, after the context rules and Latin and
   Greek, and only to what is spoken.
3. A learner's name said the family's way: the respelling a parent typed is
   cleaned, never rejected, travels from the saved plan to /tutor/speak to the
   voice for that line only, and never reaches a prompt.
4. The harness itself (scripts/voice/pronunciation_audit.py): its word
   sources are Bede's real files, its inflections and its comparison find the
   happy-vowel defect and forgive the British accent.
5. With the real phonemizer (kokoro-onnx's own, skipped where it is not
   installed; CI has none, the pull request records the run): every lexicon
   entry, every measured case, and a name respelling through the real speak
   route.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import sys
import threading
import types
from pathlib import Path

import pytest

import services.voice_synthesis as vs
from core.config import settings
from models.schemas import SessionConfig, SpeakRequest, clean_name_pronunciation

np = pytest.importorskip("numpy")

REPO = Path(__file__).resolve().parents[2]
SERVER_PY = REPO / "voice-service" / "server.py"
LEXICON_JSON = REPO / "voice-service" / "lexicon.json"
AUDIT_PY = REPO / "scripts" / "voice" / "pronunciation_audit.py"
MANIFEST = REPO / "voice-service" / "bede-voice.json"
LEXICON = json.loads(LEXICON_JSON.read_text(encoding="utf-8"))
RATE = 24000

#: The symbols Kokoro's tokenizer keeps (kokoro-onnx 0.6.1's config.json
#: vocab); anything else is dropped silently. The real-phonemizer test below
#: checks this copy against the installed one.
KOKORO_VOCAB = set(' !"(),.:;?AIOQSTWYabcdefhijklmnopqrstuvwxyzæçðøŋœɐɑɒɔɕɖəɚɛɜɟɡɣɤɥɨɪɯɰɲɳɴɸɹɻɽɾʁʂʃʈʊʋʌʎʒʔʝʣʤʥʦʧʨʰʲˈˌː̃βθχᵊᵝᵻ—“”…→↓↗↘ꭧ')


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load(SERVER_PY, "bede_voice_server_lexicon")
audit = _load(AUDIT_PY, "bede_pronunciation_audit")


def stand_in(table):
    """A phonemizer that knows only `table` (lowercased word -> phonemes) and
    marks any other word <word>, keeping punctuation, like the real one."""
    def phonemize(text: str) -> str:
        out = []
        for token in text.split():
            core = token.strip(".,!?;:\"'")
            tail = token[len(token.rstrip(".,!?;:\"'")):]
            out.append((table.get(core.lower()) or f"<{core.lower()}>") + tail)
        return " ".join(out)
    return phonemize


ESPEAK = {"zigzag": "zˈɪɡzaɡ", "zigzas": "sˈiɣsas", "the": "ðə", "bully": "bˈʊlɪ", "bullied": "bˈʊlɪd",
          "him": "hˈɪm", "bull": "bˈʊl", "bulled": "bˈʊld", "mateo": "mɐtˈeɪəʊ", "mah": "mˈɑː",
          "tay": "tˈeɪ", "poh": "pˈəʊ", "good": "ɡˈʊd", "morning": "mˈɔːnɪŋ"}
phonemize = stand_in(ESPEAK)


# ── 1. The lexicon file ────────────────────────────────────────────────────

ENTRIES = [(locale, word, entry) for locale in ("en", "es") for word, entry in LEXICON[locale].items()]


def test_the_lexicon_carries_the_owner_s_words_and_names():
    en = LEXICON["en"]
    assert {"bully", "bullied", "bullies", "bullying", "mateo", "catechism", "aquinas", "hast"} <= set(en)
    assert en["bullied"]["phonemes"] == "bˈʊlid" and en["bullied"]["espeak"] == "bˈʊlɪd"
    assert en["bully"]["phonemes"] == "bˈʊli"
    assert en["mateo"]["phonemes"] == "matˈeɪˌəʊ" and en["mateo"]["espeak"] == "mɐtˈeɪəʊ"
    # bulled is not in the lexicon: espeak already says bˈʊld, which differs from bˈʊlid.
    assert "bulled" not in en
    assert len(en) > 200 and len(LEXICON["es"]) >= 5


@pytest.mark.parametrize("locale,word,entry", ENTRIES, ids=[f"{l}-{w}" for l, w, _ in ENTRIES])
def test_every_entry_records_what_was_wrong_what_bede_says_and_why(locale, word, entry):
    assert set(entry) == {"phonemes", "espeak", "kind", "why"}
    assert word == word.lower() and re.fullmatch(r"[^\W\d_]+(?:'[^\W\d_]+)?", word)
    assert entry["kind"] in ("word", "proper_name", "given_name")
    assert len(entry["why"]) > 10
    assert entry["phonemes"] != entry["espeak"], "an entry that changes nothing"
    assert set(entry["phonemes"]) <= KOKORO_VOCAB, "a symbol Kokoro would drop"
    assert entry["phonemes"].count("ˈ") >= 1


def test_the_server_reads_the_file_it_ships_with():
    assert mod.LEXICON["en"]["bullied"] == "bˈʊlid"
    assert set(mod.LEXICON) == {"en", "es"}
    assert all(len(mod.LEXICON[k]) == len(LEXICON[k]) for k in ("en", "es"))


def test_a_missing_or_broken_lexicon_is_empty_not_a_voice_that_will_not_start(tmp_path):
    assert mod.read_lexicon(str(tmp_path / "absent.json")) == {}
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    assert mod.read_lexicon(str(broken)) == {}


def test_both_images_ship_the_lexicon():
    """The voice image and the demo image copy server.py's files one by one."""
    assert "lexicon.json" in (REPO / "voice-service" / "Dockerfile").read_text()
    demo = (REPO / "deploy" / "demo" / "Dockerfile").read_text()
    assert "voice-service/lexicon.json" in demo


# ── 2. Applied to whole words, only to what is spoken ──────────────────────

def test_bully_and_bulled_come_out_different():
    fed = mod.phonemes_with_overrides("The bully bullied him.", phonemize)
    assert fed == "ðə bˈʊli bˈʊlid hˈɪm."
    # "bulled" is left to espeak, which says it as one syllable: bˈʊld.
    fed = mod.phonemes_with_overrides("The bull bulled him.", phonemize)
    assert fed is None


def test_any_case_and_a_possessive_and_never_inside_another_word():
    line = "Bully, BULLIED, the bully's coat, bullyish, abully"
    spans = mod.lexicon_spans(line, "en")
    assert [(line[s:e], r) for s, e, r in spans] == \
        [("Bully", "bˈʊli"), ("BULLIED", "bˈʊlid"), ("bully's", "bˈʊliz")]


def test_a_possessive_takes_the_sound_the_name_ends_in():
    assert mod._with_possessive("hˈast") == "hˈasts"
    assert mod._with_possessive("matˈeɪˌəʊ") == "matˈeɪˌəʊz"
    assert mod._with_possessive("θˈiːəs") == "θˈiːəsɪz"


def test_a_context_rule_keeps_its_word_over_the_lexicon():
    """If the lexicon ever held a heteronym, the rule that reads the sentence wins."""
    table = {"en": {"read": "ɹˈɔːd"}}
    fake = stand_in({**ESPEAK, "yesterday": "jˈɛstədeɪ", "i": "ˈaɪ", "read": "ɹˈiːd"})
    fed = mod.phonemes_with_overrides("Yesterday I read.", fake, "en-gb", lexicon=table)
    assert mod.READ_PAST in fed and "ɹˈɔːd" not in fed


def test_spanish_uses_its_own_entries_and_its_own_placeholder():
    """Spanish softens a final g before a vowel, so the English placeholder
    "zigzag" would not be found again; "zigzas" is used."""
    table = {"es": {"ximena": "ximˈena"}}
    fake = stand_in({**ESPEAK, "hoy": "ˈoɪ", "ximena": "simˈena", "lee.": "lˈee."})
    fed = mod.phonemes_with_overrides("Hoy Ximena lee.", fake, "es-419", lexicon=table)
    assert fed == "ˈoɪ ximˈena <lee>."
    assert mod.placeholder_for("es-419") == "zigzas" and mod.placeholder_for("en-gb") == "zigzag"
    # The English lexicon never applies to a Spanish line.
    assert mod.lexicon_spans("The bully.", "es-419") == []


def test_the_built_synthesizer_feeds_kokoro_the_lexicon_reading_and_the_text_is_untouched(voices):
    line = "Nobody likes being bullied."
    voices["en"](line)
    (seen,) = FakeKokoro.seen
    assert seen["is_phonemes"] is True and "bˈʊlid" in seen["input"]
    assert line == "Nobody likes being bullied."


# ── 3. Learners' names ─────────────────────────────────────────────────────

@pytest.mark.parametrize("typed,kept", [
    ("JAH-nee", "JAH-nee"),
    ("  mah--TAY - oh ", "mah-TAY oh"),
    ("<JAH>-nee{}!?", "JAH-nee"),
    ("ma-TE-o", "ma-TE-o"),
    ("Mary GRACE", "Mary GRACE"),
    ("123", ""),
    (None, ""),
    ("x" * 200, "x" * 60),
])
def test_a_respelling_is_cleaned_never_rejected(typed, kept):
    assert clean_name_pronunciation(typed) == kept
    config = SessionConfig(student_name="Johnny", grade="3", grade_stage="3-5", subjects=["mathematics"],
                           name_pronunciation=typed)
    assert config.name_pronunciation == kept


def test_the_speak_request_cleans_both_and_defaults_to_nothing():
    plain = SpeakRequest(text="Hello.")
    assert (plain.name, plain.name_pronunciation) == ("", "")
    req = SpeakRequest(text="Hello.", name="  Johnny<script> ", name_pronunciation="JAH-nee!!")
    assert (req.name, req.name_pronunciation) == ("Johnnyscript", "JAH-nee")


def test_the_voice_drops_a_malformed_name_and_keeps_at_most_four():
    good = {"name": "Johnny", "say": "JAH-nee"}
    assert mod.clean_names([good]) == [("Johnny", "JAH-nee")]
    assert mod.clean_names("Johnny") == []
    assert mod.clean_names([{"name": "Johnny", "say": "<x>"}, {"name": 3, "say": "a"}, "x"]) == []
    assert mod.clean_names([{"name": "Johnny", "say": "a" * 61}]) == []
    assert len(mod.clean_names([good] * 9)) == mod.MAX_NAMES


def test_a_respelled_name_keeps_its_last_syllable_its_own():
    """"mah-TAY-oh": the oh is marked as its own syllable, so the voice does
    not run the "ay" into it (the "Ma-tee-yo" the owner heard)."""
    said = mod.name_phonemes("mah-TAY-oh", phonemize, "en-gb")
    assert said == "mɑːtˈeɪˌəʊ"
    # The classical respellings (Latin, Greek) are unchanged by this.
    assert mod.respelling_phonemes("mah-TAY-oh", phonemize) == "mɑːtˈeɪəʊ"
    # Only after a diphthong; an unstressed "uh" is the schwa of "sofa".
    fake = stand_in({**ESPEAK, "sah": "sˈɑː", "fee": "fˈiː", "uh": "ˈʌ"})
    assert mod.name_phonemes("sah-FEE-uh", fake, "en-gb") == "sɑːfˈiːə"


def test_the_name_is_said_the_family_s_way_everywhere_it_appears_and_wins_over_the_lexicon():
    names = [("Mateo", "mah-TAY-oh")]
    fed = mod.phonemes_with_overrides("Good morning, Mateo! Mateo's turn.", phonemize, "en-gb", names)
    assert fed.count("mɑːtˈeɪˌəʊ") == 2 and "mɑːtˈeɪˌəʊz" in fed
    assert "matˈeɪˌəʊ" not in fed.replace("mɑːtˈeɪˌəʊ", "")  # the lexicon's Mateo did not apply
    # Without the family's respelling, the lexicon's reading is used.
    assert "matˈeɪˌəʊ" in mod.phonemes_with_overrides("Good morning, Mateo!", phonemize)
    # A name inside another word is not touched.
    assert mod.name_spans("Mateos and Mateosa", names, phonemize, "en-gb") == []


def test_a_spanish_respelling_is_read_in_spanish():
    fake = stand_in({"su": "sˈu", "sa": "sˈa", "na": "nˈa", "susana": "susˈana"})
    assert mod.name_phonemes("su-SA-na", fake, "es-419") == "susˈana"
    assert mod.name_phonemes("susana", fake, "es-419") == "susˈana"


class FakeKokoro:
    """Stands in for kokoro_onnx.Kokoro: records what it is given."""
    seen: list = []
    phonemizer = staticmethod(lambda text, lang: phonemize(text))

    def __init__(self, model=None, voices=None):
        self.voices = {"bm_fable": object()}
        self.tokenizer = types.SimpleNamespace(phonemize=FakeKokoro.phonemizer)

    def create(self, text, voice, speed, lang, is_phonemes=False):
        FakeKokoro.seen.append({"input": text, "is_phonemes": is_phonemes, "lang": lang})
        t = np.arange(int(0.3 * RATE)) / RATE
        return (0.2 * np.sin(2 * np.pi * 200 * t)).astype(np.float32), RATE


def _build_voices():
    fake_kokoro = types.ModuleType("kokoro_onnx")
    fake_kokoro.Kokoro = FakeKokoro
    fake_ort = types.ModuleType("onnxruntime")
    fake_ort.disable_telemetry_events = lambda: None
    saved = {k: sys.modules.get(k) for k in ("kokoro_onnx", "onnxruntime")}
    sys.modules.update(kokoro_onnx=fake_kokoro, onnxruntime=fake_ort)
    try:
        return mod.kokoro_voices({"model": "m", "voices": "v"}, json.loads(MANIFEST.read_text()))
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


@pytest.fixture
def voices():
    built = _build_voices()
    FakeKokoro.seen = []
    return built


@pytest.fixture
def served():
    started = []

    def start(voices):
        httpd = mod.serve("127.0.0.1", 0, voices)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append(httpd)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    yield start
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


def _speak_through_the_route(monkeypatch, url, **fields):
    from routers.tutor import speak

    monkeypatch.setattr(settings, "tts_provider", "local")
    monkeypatch.setattr(settings, "local_tts_url", url)
    monkeypatch.setattr(settings, "bede_deployment", "")
    vs._http_client = None
    request = SpeakRequest(**fields)
    try:
        return asyncio.run(speak(request, auth={"role": "child", "locale": "en"})), request
    finally:
        asyncio.run(vs.aclose_http_client())


def test_the_real_speak_route_carries_the_name_to_the_voice_for_that_line_only(monkeypatch, voices, served):
    url = served(voices)
    text = "Good morning, Mateo!"
    resp, request = _speak_through_the_route(monkeypatch, url, text=text, name="Mateo",
                                             name_pronunciation="mah-TAY-oh")
    assert resp.status_code == 200 and request.text == text
    assert "mɑːtˈeɪˌəʊ" in FakeKokoro.seen[-1]["input"]
    # The next line, sent without it, gets the lexicon's reading: nothing was kept.
    resp, _ = _speak_through_the_route(monkeypatch, url, text=text)
    assert resp.status_code == 200
    assert "matˈeɪˌəʊ" in FakeKokoro.seen[-1]["input"] and "mɑːtˈeɪˌəʊ" not in FakeKokoro.seen[-1]["input"]


def test_a_fake_synthesizer_without_names_still_works_when_none_are_sent(served):
    """Older stand-ins take the text alone; the server only passes names when there are some."""
    import httpx

    calls = []
    url = served({"en": lambda text: calls.append(text) or b"RIFF"})
    resp = httpx.post(f"{url}/synthesize", json={"text": "Hello.", "locale": "en"})
    assert resp.status_code == 200 and calls == ["Hello."]
    resp = httpx.post(f"{url}/synthesize", json={"text": "Hello.", "locale": "en", "names": [{"name": "x", "say": "<"}]})
    assert resp.status_code == 200 and calls == ["Hello.", "Hello."]


def test_a_cloud_voice_is_never_sent_the_name():
    src = Path(vs.__file__).read_text()
    openai_body = src.split("async def _synthesize_openai", 1)[1].split("async def synthesize_speech", 1)[0]
    assert "name" not in re.sub(r"#.*", "", openai_body).replace("model_name", "")


def test_the_respelling_never_reaches_a_prompt():
    """Only the voice path may read it: the speak route, the schema, and the
    voice service. A prompt that carried it would tell the model something
    about the child it has no use for."""
    allowed = {"models/schemas.py", "routers/tutor.py", "services/voice_synthesis.py"}
    api = REPO / "homeschool-api"
    readers = set()
    for folder in ("core", "services", "routers", "models"):
        for path in (api / folder).rglob("*.py"):
            if "name_pronunciation" in path.read_text(encoding="utf-8"):
                readers.add(str(path.relative_to(api)))
    assert readers <= allowed, readers - allowed
    tutor = (api / "routers" / "tutor.py").read_text()
    uses = [line for line in tutor.splitlines() if "name_pronunciation" in line]
    assert uses and all("synthesize_speech" in line or "name_pronunciation=req.name_pronunciation" in line
                        for line in uses)


# ── 4. The harness ─────────────────────────────────────────────────────────

def test_the_harness_reads_bede_s_own_sources():
    found = audit.source_words()
    for word, source in [("catechism", None), ("valley", "picture_study"), ("chorale", None),
                         ("copied", None), ("bless", None)]:
        assert word in found, word
        if source:
            assert source in found[word]
    for label, rel in audit.SOURCES:
        assert (REPO / rel).is_file(), rel
    assert {"poetry", "prayer", "shakespeare", "latin", "greek", "year_plans", "picture_study",
            "composer_study", "k2_phonics", "k2_handwriting", "k2_math", "k2_maps", "app_strings"} \
        <= {label for label, _ in audit.SOURCES}
    # Identifiers and placeholders are not words a voice says.
    assert list(audit.words_in("{student} said snake_case and hello")) == ["said", "and", "hello"]


@pytest.mark.parametrize("base,forms", [
    ("bully", {"bullied", "bullies", "bullying", "bullier", "bulliest"}),
    ("hope", {"hoped", "hoping", "hopes"}),
    ("stop", {"stopped", "stopping", "stops"}),
    ("wish", {"wishes", "wished", "wishing"}),
    ("play", {"played", "playing", "plays"}),
])
def test_inflections_follow_english_spelling(base, forms):
    assert forms <= audit.inflections(base)


CMU = {
    "bully": [["B", "UH1", "L", "IY0"]],
    "bullied": [["B", "UH1", "L", "IY0", "D"]],
    "bullying": [["B", "UH1", "L", "IY0", "IH0", "NG"]],
    "carried": [["K", "AE1", "R", "IY0", "D"]],
    "remove": [["R", "IY0", "M", "UW1", "V"]],
    "plato": [["P", "L", "EY1", "T", "OW0"]],
    "dance": [["D", "AE1", "N", "S"]],
    "car": [["K", "AA1", "R"]],
    "dear": [["D", "IH1", "R"]],
    "hast": [["HH", "AE1", "S", "T"]],
}


@pytest.mark.parametrize("word,espeak,kind", [
    ("bully", "bˈʊlɪ", "happy_vowel"),
    ("bullied", "bˈʊlɪd", "happy_vowel"),
    ("bullying", "bˈʊlɪɪŋ", "happy_vowel"),
    ("bullied", "bˈʊlid", "match"),       # the corrected reading
    ("carried", "kˈaɹid", "match"),       # espeak's own happy vowel
    ("remove", "ɹɪmˈuːv", "match"),       # British "ri-", an accent not a misread
    ("dance", "dˈɑːns", "match"),         # British BATH
    ("car", "kˈɑː", "match"),             # no r after a vowel
    ("dear", "dˈiə", "match"),            # the NEAR vowel
    ("plato", "plˈɑːtəʊ", "different"),   # "PLAH-toe"
    ("hast", "hˈeɪst", "different"),      # "haste"
])
def test_the_comparison_finds_misreads_and_forgives_the_accent(word, espeak, kind):
    assert audit.compare(espeak, CMU[word])[1] == kind


def test_the_happy_vowel_correction_touches_only_the_word_s_ending():
    assert audit.happy_correction("bˈʊlɪ") == "bˈʊli"
    assert audit.happy_correction("bˈʊlɪd") == "bˈʊlid"
    assert audit.happy_correction("bˈʊlɪɪŋ") == "bˈʊliɪŋ"
    assert audit.happy_correction("ˈɜːlɪɪst") == "ˈɜːliɪst"
    assert audit.happy_correction("ɹɪmˈuːv") is None


def test_the_audit_reports_a_word_the_lexicon_corrects_as_fixed():
    raw = {"bullied": "bˈʊlɪd", "plato": "plˈɑːtəʊ"}
    rows = audit.audit(["bullied", "plato", "unknownword"], lambda w: raw.get(w, w), mod, CMU)
    by_word = {r["word"]: r for r in rows}
    assert by_word["bullied"]["fixed"] is True and by_word["bullied"]["spoken"] == "bˈʊlid"
    assert by_word["plato"]["fixed"] is True  # the lexicon says plˈeɪtəʊ
    assert "unknownword" not in by_word


# ── 5. With the real phonemizer ────────────────────────────────────────────

def _real():
    pytest.importorskip("kokoro_onnx", reason="needs the voice service's environment (kokoro-onnx)")
    return audit.make_phonemizer("en-gb"), audit.make_phonemizer("es-419")


def test_real_every_lexicon_entry_is_still_wrong_in_espeak_and_right_in_bede():
    en, es = _real()
    cmu = None
    if importlib.util.find_spec("cmudict"):
        cmu = audit.load_cmudict()
    assert audit.check_lexicon(mod, {"en": en, "es": es}, cmu, audit.kokoro_vocab()) == []


def test_real_kokoro_vocab_matches_this_copy():
    _real()
    assert audit.kokoro_vocab() == KOKORO_VOCAB


def test_real_the_lexicon_cases_come_out_right_and_no_other_case_loses_its_reading():
    en, _ = _real()
    cases = json.loads((REPO / "voice-service" / "pronunciation_cases.json").read_text())["cases"]
    lexicon_cases = [c for c in cases if c["source"].startswith("lexicon")]
    assert len(lexicon_cases) >= 20
    for case in cases:
        fed = mod.phonemes_with_overrides(case["text"], en) or en(case["text"])
        if case in lexicon_cases:
            assert case["reading"] in fed, (case["id"], fed)
            assert en(case["text"]).count(case["espeak_whole_sentence"]) >= 1, "espeak's reading has moved"
        else:
            before = mod.phonemes_with_overrides(case["text"], en, lexicon={}) or en(case["text"])
            assert (case["reading"] in fed) == (case["reading"] in before), case["id"]


def test_real_the_name_respelling_through_the_real_speak_route(monkeypatch, served):
    en, _ = _real()
    FakeKokoro.phonemizer = staticmethod(lambda text, lang: en(text))
    try:
        built = _build_voices()
        FakeKokoro.seen = []
        url = served(built)
        resp, _ = _speak_through_the_route(monkeypatch, url, text="Good morning, Mateo!", name="Mateo",
                                           name_pronunciation="mah-TAY-oh")
    finally:
        FakeKokoro.phonemizer = staticmethod(lambda text, lang: phonemize(text))
    assert resp.status_code == 200
    assert "mɑːtˈeɪˌəʊ" in FakeKokoro.seen[-1]["input"]
