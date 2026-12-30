"""
Words spelled alike and said differently, settled one occurrence at a time
(owner direction 2026-12-02; docs/VOICE_SETUP.md, "Words spelled alike and
said differently"), and the AAC padding at each join (same section's
neighbor, "Keeping Bede's voice smooth on a slow connection").

Diagnosis, recorded in voice-service/pronunciation_cases.json: Kokoro is fed
espeak-ng's phonemes. espeak reads "live" right in a whole sentence and wrong
only once Bede's old chunker cut the sentence before it (fixed in
speechPieces.ts, not here); it reads past "read", metal "lead" and "wind" a
clock wrong even in a whole sentence. voice-service/server.py settles those
three by a local rule, per occurrence, in the string handed to the
synthesizer only.

1. The rules on the shared fixture: a word espeak already reads right is left
   alone; one it reads wrong gets the fixture's reading; nothing else moves.
2. No global replacement: a rule reads the neighboring words, and the same
   word elsewhere in the sentence is left to espeak.
3. Invocation: the synthesizer the server builds feeds Kokoro the corrected
   phonemes, for the product's WAV and the demo's AAC alike, through the real
   /tutor/speak route, while the text sent (what the child sees) is unchanged.
4. AAC padding: only inaudible samples at a clip's ends are dropped before
   encoding, never more than one AAC frame, and to_aac really does it.

These run with a stand-in phonemizer and Kokoro (CI has neither); the real
espeak and real Kokoro check is scripts/voice/check_pronunciation.py, run by
hand, whose results are in the pull request.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import threading
import types
from pathlib import Path

import pytest

import services.voice_synthesis as vs
from core.config import settings

np = pytest.importorskip("numpy")

REPO = Path(__file__).resolve().parents[2]
SERVER_PY = REPO / "voice-service" / "server.py"
MANIFEST = REPO / "voice-service" / "bede-voice.json"
CASES = json.loads((REPO / "voice-service" / "pronunciation_cases.json").read_text())["cases"]
RATE = 24000


def _load_server():
    spec = importlib.util.spec_from_file_location("bede_voice_server_pron", SERVER_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load_server()

# What espeak-ng says for each word, as measured (the wrong readings
# included): a stand-in that behaves like the real phonemizer for these words.
# A word espeak reads differently by sentence takes each case's own measured
# reading (fake_for), since the stand-in cannot read context.
_ESPEAK = {c["word"]: None for c in CASES}
_ESPEAK.update({"read": "ɹˈiːd", "lead": "lˈiːd", "wind": "wˈɪnd", "live": "lˈɪv", "record": "ɹˈɛkɔːd",
                "zigzag": "zˈɪɡzaɡ"})


def _phonemizer(table):
    def phonemize(text: str) -> str:
        out = []
        for token in text.split():
            core = token.strip(".,!?;:\"'")
            tail = token[len(token.rstrip(".,!?;:\"'")):]
            out.append((table.get(core.lower()) or f"<{core.lower()}>") + tail)
        return " ".join(out)
    return phonemize


fake_phonemize = _phonemizer(_ESPEAK)


def fake_for(case):
    return _phonemizer({**_ESPEAK, case["word"].lower(): case["espeak_whole_sentence"]})


def _span(case):
    """Where the case's word is in its sentence (its first whole-word match)."""
    import re
    m = re.search(rf"\b{case['word']}\b", case["text"], re.IGNORECASE)
    assert m, case["id"]
    return m.start(), m.end()


# ── 1. The rules on the shared fixture ─────────────────────────────────────

def test_the_fixture_covers_the_owner_s_cases_and_each_word_both_ways():
    texts = {c["text"] for c in CASES}
    assert {"We went to a live show.", "This is how I like to live.", "This is where I live.",
            "And lead us not into temptation, but deliver us from evil.", "Lead is a soft gray metal.",
            "Blessed art thou among women."} <= texts
    for word in ("read", "lead", "wind", "record", "close", "bow", "wound", "present", "blessed"):
        readings = {c["reading"] for c in CASES if c["word"] == word}
        assert len(readings) == 2, f"{word} needs a sentence for each reading"
    assert len(CASES) >= 250
    assert len({c["id"] for c in CASES}) == len(CASES)


def test_every_reading_a_rule_can_give_has_a_measured_sentence():
    """A rule with no case behind it was never measured against real espeak."""
    import re
    source = SERVER_PY.read_text()
    names = set(re.findall(r"return ([A-Z][A-Z_]+)\b", source)) - {"None", "True", "False"}
    readings = {getattr(mod, n) for n in names if isinstance(getattr(mod, n), str)}
    readings |= set(mod.VERB_READINGS.values())
    measured = {c["reading"] for c in CASES}
    assert readings - measured == set()
    assert len(readings) > 40


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_every_case_comes_out_with_its_reading(case):
    start, end = _span(case)
    settled = {(s, e): r for s, e, r in mod.overrides(case["text"])}
    # A word voice-service/lexicon.json corrects (bully, Ximena) is settled there.
    settled.update({(s, e): r for s, e, r in mod.lexicon_spans(case["text"], "en") if (s, e) not in settled})
    if (start, end) in settled:
        assert settled[(start, end)] == case["reading"], f"{case['id']}: the rule gives the wrong reading"
    else:
        assert case["espeak_whole_sentence"] == case["reading"], \
            f"{case['id']}: espeak reads it wrong and no rule settles it"


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_the_phonemes_fed_to_kokoro_carry_the_fixture_s_reading_and_nothing_else_moves(case):
    fake = fake_for(case)
    text = case["text"]
    # A word the lexicon (voice-service/lexicon.json) corrects may move too: "every".
    found = mod.overrides(text) + mod.lexicon_spans(text, "en")
    fed = mod.phonemes_with_overrides(text, fake)
    if not found:
        assert fed is None  # Kokoro is given the text, exactly as before
        return
    plain, fed = fake(text).split(), fed.split()
    assert len(plain) == len(fed)
    settled = {len(text[:s].split()) for s, _, _ in found}
    changed = {i for i, (x, y) in enumerate(zip(plain, fed)) if x != y}
    assert changed <= settled  # nothing a rule did not settle moves
    start, _ = _span(case)
    assert fed[len(text[:start].split())].strip(".,!?;:\"'") == case["reading"]


# ── 2. Local rules, no global replacement ──────────────────────────────────

@pytest.mark.parametrize("text", [
    "Yesterday I wanted to read the next chapter.",   # "to read": present, whatever the day
    "Please read it to me.",
    "Will you take the lead in the game?",
    "The wind is cold today.",
    "We can live in the city.",
    "Read the next page aloud.",
])
def test_a_reading_espeak_already_gets_right_is_left_alone(text):
    assert mod.overrides(text) == []


@pytest.mark.parametrize("text,word,reading", [
    ("Last week we read about the sea.", "read", mod.READ_PAST),
    ("I have read every page of it.", "read", mod.READ_PAST),
    ("A piece of lead is heavy.", "lead", mod.LEAD_METAL),
    ("Old lead pipes are not safe.", "lead", mod.LEAD_METAL),
    ("Wind it up and let it go.", "wind", mod.WIND_TURN),
    ("Can you wind the watch?", "wind", mod.WIND_TURN),
])
def test_each_rule_reads_its_neighboring_words(text, word, reading):
    assert [(text[s:e].lower(), r) for s, e, r in mod.overrides(text)] == [(word, reading)]


# ── 2b. "lead" the metal is said /led/, "lead" the verb /leed/ (owner report 2026-12-11) ─

def _lead_readings(text):
    return [(text[s:e].lower(), r) for s, e, r in mod.overrides(text) if text[s:e].lower() in ("lead", "leads")]


@pytest.mark.parametrize("text", [
    "The pencil lead is made of graphite.",
    "The lead in a pencil is really graphite.",
    "The lead in your pencil broke.",
    "A lead sinker pulls the line down.",
    "Lead pipes can poison water.",
    "Old toys had lead in the paint.",
    "Plumbers once used lead to join pipes.",
    "The window was set in lead.",
    "Graphite, not lead, is in a pencil.",
    "Be careful, lead can make people sick.",
    "Lead is a metal.",
    "The lead in the soil harms plants.",
    "A lead bar is heavy.",
])
def test_lead_the_metal_or_the_pencil_s_core_is_said_led(text):
    assert _lead_readings(text) == [("lead", mod.LEAD_METAL)]


@pytest.mark.parametrize("text", ["Pencil leads are thin.", "Mechanical pencils use thin leads."])
def test_pencil_leads_are_said_ledz(text):
    assert _lead_readings(text) == [("leads", mod.LEADS_METAL)]


@pytest.mark.parametrize("text", [
    "Lead us in prayer.",
    "Let us lead the way.",
    "She wants to lead the class.",
    "He will lead them home.",
    "You lead and we follow.",
    "The lead actor bowed.",
    "He took the lead in the race.",
    "The lead singer began.",
    "The lead is two points.",
    "The runner in the lead is tired.",
    "Lead the children to paint the pipes.",
    "He used to lead the choir.",
    "Lead a class on graphite and pencils.",
    "The lead guitar in a heavy metal band was loud.",
    "He will lead paint crews to the site.",
    "The dog leads the sheep.",
    "Which road leads to town?",
])
def test_the_lead_that_leads_is_left_said_leed(text):
    assert _lead_readings(text) == []


def test_lead_free_joined_by_a_hyphen_is_still_found():
    """espeak runs "zigzag-free" into one word; the placeholder is still found in it."""
    text = "The paint is lead-free."
    merged = lambda s: fake_phonemize(s.replace("-", " ")).replace("zˈɪɡzaɡ ", "zˈɪɡzaɡ")
    fed = mod.phonemes_with_overrides(text, merged)
    assert fed and mod.LEAD_METAL + "<free>" in fed


def test_only_the_occurrence_the_rule_matches_is_changed():
    text = "I had read it before, and now I read it again."
    found = mod.overrides(text)
    assert len(found) == 1 and found[0][0] == text.index("read")
    fed = mod.phonemes_with_overrides(text, fake_phonemize)
    assert fed.split().count(mod.READ_PAST) == 1
    assert fed.split().count("ɹˈiːd") == 1


def test_two_words_settled_in_one_sentence_each_keep_their_own_reading():
    text = "Please close the door and take a bow."
    assert [r for _, _, r in mod.overrides(text)] == [mod.CLOSE_SHUT, mod.BOW_BEND]
    fed = mod.phonemes_with_overrides(text, fake_phonemize).split()
    assert fed[1] == mod.CLOSE_SHUT and fed[-1].rstrip(".") == mod.BOW_BEND


def test_nothing_changes_when_the_placeholder_cannot_be_matched_one_for_one():
    text = "Yesterday I read the whole chapter."
    # A phonemizer that runs the placeholder into its neighbor.
    merged = lambda s: fake_phonemize(s).replace("zˈɪɡzaɡ ", "zˈɪɡzaɡ")
    assert mod.phonemes_with_overrides(text, lambda s: merged(s) + " zˈɪɡzaɡ") is None
    # Text that already holds the placeholder word is left to espeak.
    assert mod.phonemes_with_overrides("Yesterday I read about a zigzag.", fake_phonemize) is None


# ── 3. Invocation: the synthesizer the server builds, through /tutor/speak ──

class FakeKokoro:
    """Stands in for kokoro_onnx.Kokoro: records what it is given."""
    seen: list = []

    def __init__(self, model=None, voices=None):
        self.voices = {"bm_fable": object()}
        self.tokenizer = types.SimpleNamespace(phonemize=lambda text, lang: fake_phonemize(text))

    def create(self, text, voice, speed, lang, is_phonemes=False):
        FakeKokoro.seen.append({"input": text, "is_phonemes": is_phonemes, "voice": voice, "speed": speed, "lang": lang})
        t = np.arange(int(0.6 * RATE)) / RATE
        return (0.2 * np.sin(2 * np.pi * 200 * t)).astype(np.float32), RATE


@pytest.fixture
def voices():
    fake_kokoro = types.ModuleType("kokoro_onnx")
    fake_kokoro.Kokoro = FakeKokoro
    fake_ort = types.ModuleType("onnxruntime")
    fake_ort.disable_telemetry_events = lambda: None
    saved = {k: sys.modules.get(k) for k in ("kokoro_onnx", "onnxruntime")}
    sys.modules.update(kokoro_onnx=fake_kokoro, onnxruntime=fake_ort)
    try:
        built = mod.kokoro_voices({"model": "m", "voices": "v"}, json.loads(MANIFEST.read_text()))
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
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


def test_the_built_synthesizer_feeds_kokoro_the_corrected_phonemes(voices):
    voices["en"]("Please wind the clock before bed. The wind blew the leaves away.")
    first, second = FakeKokoro.seen
    assert first["is_phonemes"] is True and mod.WIND_TURN in first["input"]
    # The sentence with no rule to apply goes in as text, exactly as before.
    assert second == {"input": "The wind blew the leaves away.", "is_phonemes": False,
                      "voice": "bm_fable", "speed": 0.8, "lang": "en-gb"}
    # Voice and speed are the manifest's, whichever way it went in.
    assert (first["voice"], first["speed"], first["lang"]) == ("bm_fable", 0.8, "en-gb")


def test_spanish_is_never_changed(voices):
    voices["es"]("Yesterday I read the whole chapter.")
    assert FakeKokoro.seen[0]["is_phonemes"] is False


@pytest.mark.parametrize("deployment,media", [("", "audio/wav"), ("public_demo", None)])
def test_the_real_speak_route_reaches_the_rule_and_leaves_the_text_alone(monkeypatch, voices, served, deployment, media):
    from models.schemas import SpeakRequest
    from routers.tutor import speak

    monkeypatch.setattr(settings, "tts_provider", "local")
    monkeypatch.setattr(settings, "local_tts_url", served(voices))
    monkeypatch.setattr(settings, "bede_deployment", deployment)
    vs._http_client = None
    if deployment:
        # The demo asks for AAC; stand in for the encoder where PyAV is absent.
        monkeypatch.setattr(mod, "to_aac", lambda wav: b"\xff\xf1AAC")
    text = "Yesterday I read the whole chapter. The old pipes were made of lead."
    request = SpeakRequest(text=text)
    try:
        resp = asyncio.run(speak(request, auth={"role": "child", "locale": "en"}))
    finally:
        asyncio.run(vs.aclose_http_client())
    assert resp.status_code == 200
    assert resp.media_type == (media or "audio/aac")
    fed = [s["input"] for s in FakeKokoro.seen]
    assert all(s["is_phonemes"] for s in FakeKokoro.seen)
    assert mod.READ_PAST in fed[0] and mod.LEAD_METAL in fed[1]
    # The text itself (what the chat shows and the transcript keeps) is untouched.
    assert request.text == text


# ── 4. AAC padding ─────────────────────────────────────────────────────────

def _pcm(lead, speech, trail, quiet=10):
    rng = np.random.default_rng(3)
    edge = lambda n: rng.integers(-quiet, quiet + 1, n).astype("<i2")
    loud = np.where(np.arange(speech) % 2 == 0, 8000, -8000).astype("<i2")
    return np.concatenate([edge(lead), loud, edge(trail)])


def test_only_inaudible_samples_are_dropped_and_never_more_than_one_frame():
    pcm = _pcm(600, 5000, 900)
    out = mod.trim_for_aac(pcm)
    assert out.size == 5000 and np.array_equal(out, pcm[600:5600])
    long_quiet = _pcm(3000, 5000, 3000)
    out = mod.trim_for_aac(long_quiet)
    assert out.size == 5000 + 2 * (3000 - mod.AAC_FRAME_SAMPLES)
    floor = 32768 * 10 ** (mod.PAD_TRIM_DBFS / 20)
    dropped = np.concatenate([long_quiet[:mod.AAC_FRAME_SAMPLES], long_quiet[-mod.AAC_FRAME_SAMPLES:]])
    assert np.max(np.abs(dropped.astype(int))) <= floor
    silent = np.zeros(4000, dtype="<i2")
    assert np.array_equal(mod.trim_for_aac(silent), silent)


def test_a_soft_start_to_the_speech_is_kept():
    """A breath or a soft consonant at -50 dBFS is quiet but audible: it stays."""
    rng = np.random.default_rng(5)
    quiet = rng.integers(-10, 11, 400).astype("<i2")
    soft = np.where(np.arange(300) % 2 == 0, 100, -100).astype("<i2")  # about -50 dBFS
    loud = np.where(np.arange(3000) % 2 == 0, 8000, -8000).astype("<i2")
    pcm = np.concatenate([quiet, soft, loud])
    out = mod.trim_for_aac(pcm)
    assert np.array_equal(out, pcm[400:])


def test_a_clip_that_starts_loud_loses_nothing():
    pcm = _pcm(0, 5000, 0)
    assert np.array_equal(mod.trim_for_aac(pcm), pcm)


def test_to_aac_encodes_the_trimmed_samples(monkeypatch):
    """A stand-in encoder records what it is handed: the clip less its
    inaudible ends, so the real encoder's padding replaces them."""
    handed = []

    class Stream:
        bit_rate = None

        def encode(self, frame=None):
            return []

    class Container:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def add_stream(self, *a, **k):
            return Stream()

        def mux(self, p):
            pass

    fake_av = types.ModuleType("av")
    fake_av.open = lambda out, **k: (out.write(b"\xff\xf1x"), Container())[1]

    class AudioFrame:
        @staticmethod
        def from_ndarray(arr, **k):
            handed.append(arr.size)
            return types.SimpleNamespace(sample_rate=None)

    fake_av.AudioFrame = AudioFrame
    monkeypatch.setitem(sys.modules, "av", fake_av)
    pcm = _pcm(700, 4000, 800)
    wav = mod.to_wav(pcm.astype(np.float32) / 32768.0)
    assert mod.to_aac(wav)
    assert handed == [4000]


# ── 5. Sound Time's letter sounds ──────────────────────────────────────────
# espeak read the held sounds as letter names ("sss" -> "ess ess ess") and
# three vowel cues as other vowels, so a child tapping a letter heard the
# wrong sound. The cues are Sound Time's own (phonics.py).

def _phonics_cues():
    from services.k2_practice import phonics
    cues = set(phonics.LETTER_SOUNDS.values())
    for words in phonics.DECODABLE.values():
        for _word, graphemes in words:
            cues |= {sound for _letters, sound in graphemes if sound}
    return cues


# What espeak-ng says for each cue on its own (measured 2026-12-06), and the
# sound it must be.
_CUE_ESPEAK = {"sss": "ˌɛsˌɛsˈɛs", "mmm": "ˌɛmˌɛmˈɛm", "nnn": "ˌɛnˌɛnˈɛn", "fff": "ˌɛfˌɛfˈɛf",
               "zzz": "zˌɛdzˌɛdzˈɛd", "shh": "ˌɛsˌeɪtʃˈeɪtʃ", "lll": "ˌɛlˌɛlˈɛl", "rrr": "ˌɑːɹˌɑːɹˈɑː",
               "vvv": "vˌiːvˌiːvˈiː", "ks": "kˌeɪˈɛs", "ih": "ˈaɪ", "ah": "ˈɑː", "aw": "ˈɔː",
               "eh": "ˈeɪ", "ay": "ˈaɪ"}
_CUE_RIGHT = {"kuh", "buh", "duh", "puh", "guh", "tuh", "huh", "wuh", "juh", "yuh", "kwuh", "uh",
              "oh", "ee", "eye", "you"}


def test_every_sound_time_cue_is_one_espeak_gets_right_or_one_the_voice_settles():
    """A cue added to phonics.py must be measured and either be right in
    espeak or have a reading here."""
    for cue in _phonics_cues():
        assert cue in _CUE_RIGHT or cue in mod.SOUND_CUES or cue in mod.VOWEL_CUES, cue
    assert set(_CUE_ESPEAK) == set(mod.SOUND_CUES) | set(mod.VOWEL_CUES)


@pytest.mark.parametrize("cue", sorted(set(mod.SOUND_CUES) | set(mod.VOWEL_CUES)))
def test_a_cue_tapped_on_its_own_gets_its_sound(cue):
    expected = {**mod.SOUND_CUES, **mod.VOWEL_CUES}[cue]
    assert [r for _, _, r in mod.overrides(cue)] == [expected]
    fake = _phonemizer({**_ESPEAK, cue: _CUE_ESPEAK[cue]})
    assert mod.phonemes_with_overrides(cue, fake) == expected


def test_the_watch_lines_speak_each_sound_not_its_letter_names():
    import json as _json
    en = _json.loads((REPO / "homeschool-tutor" / "src" / "i18n" / "locales" / "en.json").read_text())
    watch = en["k2Phonics"]["watch"]
    from services.k2_practice import phonics
    for word, graphemes in phonics.DECODABLE["cvc_blending"] + phonics.DECODABLE["blends_digraphs"]:
        sounds = ", ".join(s for _, s in graphemes if s)
        line = watch["read_word_choice"].replace("{{sounds}}", sounds).replace("{{word}}", word)
        settled = {line[s:e].lower(): r for s, e, r in mod.overrides(line)}
        for _letters, sound in graphemes:
            if sound in _CUE_ESPEAK:
                assert settled.get(sound) == {**mod.SOUND_CUES, **mod.VOWEL_CUES}[sound], (word, sound, line)
    line = watch["first_sound_choice"].replace("{{word}}", "sun").replace("{{sound}}", "sss").replace("{{letter}}", "s")
    assert [(line[s:e], r) for s, e, r in mod.overrides(line)] == [("sss", "sss")]


@pytest.mark.parametrize("text", [
    "Ah, I see what you mean.",
    "They say eh in Canada.",
    "Aw, that was close.",
    "Oh, look at the bird!",
])
def test_a_vowel_cue_in_an_ordinary_sentence_is_left_alone(text):
    assert mod.overrides(text) == []


# ── 6. Math signs, fractions, abbreviations, and Spanish ───────────────────
# Measured 2026-12-06 with the real espeak-ng: "3 x 4" was "three ex four",
# "1/2" "one slash two", "Mt." letter by letter; in Spanish "×" and "÷" were
# dropped ("tres cuatro igual doce") and "Sto." was not expanded. The voice
# speaks Latin American Spanish (es-419): the app's Spanish is Mexican, and
# espeak's "es" gave the Spain "th" in cielo, gracia and López.

@pytest.mark.parametrize("lang,text,said", [
    ("en-gb", "3 x 4 = 12", "3 times 4 = 12"),
    ("en-gb", "3 × 4 = 12", "3 times 4 = 12"),
    ("en-gb", "12 ÷ 3 = 4", "12 divided by 3 = 4"),
    ("en-gb", "Half is 1/2, and 3/4 is more than 2/3.", "Half is one half, and three fourths is more than two thirds."),
    ("en-gb", "We climbed Mt. Sinai.", "We climbed Mount Sinai."),
    ("es-419", "3 × 4 = 12", "3 por 4 = 12"),
    ("es-419", "12 ÷ 3 = 4", "12 entre 3 = 4"),
    ("es-419", "La mitad es 1/2 y 3/4 es más que 2/3.", "La mitad es un medio y tres cuartos es más que dos tercios."),
    ("es-419", "Sto. Tomás y Sta. María.", "Santo Tomás y Santa María."),
    ("es-419", "Oaxaca, Xalapa, Xavier y Texas.", "Uajaca, Jalapa, Javier y Tejas."),
])
def test_signs_fractions_and_abbreviations_are_said_in_words(lang, text, said):
    assert mod.normalize(text, lang) == said


@pytest.mark.parametrize("lang,text", [
    ("en-gb", "Born on 12/25/2026 at 3:30."),
    ("en-gb", "Solve 2x + 3 = 11."),
    ("en-gb", "The fox ran fast."),
    ("es-419", "El 12/12/1531."),
    ("en-gb", "The play is on 3/4/2026."),   # a date, not three fourths
    ("es-419", "Nació el 1/2/2020."),
    ("es-419", "México y Xochimilco."),
    ("en-gb", "Oaxaca is in Mexico."),     # English keeps espeak's own reading
])
def test_dates_algebra_and_ordinary_words_are_left_alone(lang, text):
    assert mod.normalize(text, lang) == text


def test_normalizing_happens_before_the_line_is_split_so_sto_stays_with_its_name():
    assert mod.pieces(mod.normalize("Sto. Tomás de Aquino escribió mucho.", "es-419")) == \
        ["Santo Tomás de Aquino escribió mucho."]


# A full stop after a title or initial cut the line and was a pause in the voice
# ("mister", silence, "Tumnus"; owner report 2026-12-28).

@pytest.mark.parametrize("lang,text,said", [
    ("en-gb", "Imagine Mr. Tumnus helps the children feel safe.",
     "Imagine Mister Tumnus helps the children feel safe."),
    ("en-gb", "Mrs. Beaver met Ms. Lee and Dr. Luke.", "Mrs Beaver met Miz Lee and Doctor Luke."),
    ("en-gb", "St. Francis and Fr. Brown spoke.", "St Francis and Father Brown spoke."),
    ("en-gb", "C. S. Lewis knew J.R.R. Tolkien.", "C S Lewis knew J R R Tolkien."),
    ("en-gb", "A. A. Milne wrote it.", "Eigh Eigh Milne wrote it."),
    ("en-gb", "John F. Kennedy led the U.S. Navy.", "John F Kennedy led the U S Navy."),
    ("en-gb", "Martin Luther King Jr. spoke at 5 p.m. today.",
     "Martin Luther King Junior spoke at 5 p m today."),
    ("en-gb", "Pick a tool, e.g. a saw.", "Pick a tool, for example a saw."),
    ("es-419", "El Sr. Pérez y la Sra. Ruiz.", "El Señor Pérez y la Señora Ruiz."),
    ("es-419", "Ud. conoce al Dr. Luna.", "usted conoce al Doctor Luna."),
])
def test_a_title_or_initial_does_not_break_a_name_in_two(lang, text, said):
    assert mod.normalize(text, lang) == said
    assert mod.pieces(mod.normalize(text, lang)) == [said]


@pytest.mark.parametrize("text", [
    "The bus came at 5 p.m. Then we ate.",
    "Lemons have Vitamin C. Oranges do too.",
    "We chose Plan B. Then it rained.",
    "Shakespeare wrote Henry V. Actors love it.",
    "The answer is B. Paris is in France.",
    "It is 5 ft. Then measure again.",
    "He was called Junior. Everyone knew King Jr. Then he spoke.",
])
def test_a_real_sentence_end_keeps_its_pause(text):
    assert mod.normalize(text, "en-gb") == text
    assert len(mod.pieces(text)) == text.count(". ") + 1


def test_spanish_is_latin_american_and_the_double_l_is_one_sound():
    assert json.loads(MANIFEST.read_text())["languages"]["es"] == "es-419"
    seen = []
    model = types.SimpleNamespace(
        tokenizer=types.SimpleNamespace(phonemize=lambda text, lang: "en la kˈajje."),
        create=lambda text, **kw: seen.append((text, kw.get("is_phonemes"))) or ([0.0], RATE))
    mod.synthesize_piece(model, "en la calle.", "bm_fable", 0.8, "es-419")
    assert seen == [("en la kˈaʝe.", True)]
