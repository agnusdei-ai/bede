#!/usr/bin/env python3
"""
Bede's pronunciation harness: every word Bede is likely to say, read through
the SAME phonemizer path voice-service/server.py uses, compared with a
reference pronunciation dictionary. Run by hand (it needs the voice service's
own environment, kokoro-onnx with espeak-ng, and the `cmudict` package for
its data); not part of CI, which has neither. Owner report 2026-12-10: Bede
read "bullied" like "bull-id" and a name ending in "ay-oh" without its "oh"; one-off rules had
caught only the words someone happened to hear, so this checks them all.

What it reads (word sources, `SOURCES`): Bede's own catalogs (poetry,
prayers, Shakespeare passages and scenes, the Latin, Greek, Aquinas and logic
catalogs' English, the year plans and book lists, picture study, composer
study), the K-2 word lists (phonics, handwriting, maps, Number Time), and
the app's English strings, plus every inflected form (-s, -es, -ies, -ed,
-ied, -ing, -er, -est) of every word found there that the reference
dictionary knows.

The reference is the CMU Pronouncing Dictionary (CMUdict, BSD-2-Clause
style licence, Carnegie Mellon University; read from the data file the PyPI
`cmudict` package ships, whose Python wrapper is GPL-3.0-or-later and is not
called). CMUdict is American; Bede's voice is British (en-gb), so both sides
are first reduced to one shared phoneme set and the differences between the
two accents are forgiven by the comparison itself (`ACCENT_EQUIVALENT`, the
non-rhotic r, a schwa next to a vowel): what is left is a word espeak-ng
reads as a different word, not a different accent. Stress is ignored.

The happy vowel is kept apart on purpose: CMUdict's unstressed IY (the "y"
of "bully", "carry") must come out as espeak's i, and espeak's lax ɪ there
("bʊlɪd" for "bullied") is exactly the defect that made "bullied" sound like
"bull-id". That one pattern is reported as its own kind, `happy_vowel`.

Each word is reported with espeak's raw reading and the reading Bede now
speaks (`spoken`, after server.py's rules and voice-service/lexicon.json), so
a word the lexicon already corrects is shown as fixed. Corrections go into
voice-service/lexicon.json by review, one word at a time, never as a global
replacement here.

Usage:
  python pronunciation_audit.py [--lang en-gb] [--words a,b,c] [--json OUT]
                                [--markdown OUT] [--all]
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

REPO = Path(__file__).resolve().parents[2]
SERVER_PY = REPO / "voice-service" / "server.py"
API = REPO / "homeschool-api"

#: Where the words Bede says come from. Python modules are read for their
#: string constants only (never identifiers); JSON files for every string.
SOURCES: Tuple[Tuple[str, str], ...] = (
    ("poetry", "homeschool-api/services/poetry_catalog.py"),
    ("prayer", "homeschool-api/services/prayer_catalog.py"),
    ("shakespeare", "homeschool-api/services/shakespeare_catalog.py"),
    ("shakespeare", "homeschool-api/services/shakespeare_scenes.py"),
    ("shakespeare", "homeschool-api/data/shakespeare/passages.json"),
    ("latin", "homeschool-api/services/latin_catalog.py"),
    ("greek", "homeschool-api/services/greek_catalog.py"),
    ("aquinas", "homeschool-api/services/aquinas_catalog.py"),
    ("logic", "homeschool-api/services/logic_catalog.py"),
    ("year_plans", "homeschool-api/data/catalog/year1.json"),
    ("year_plans", "homeschool-api/data/catalog/year2.json"),
    ("year_plans", "homeschool-api/data/catalog/year3.json"),
    ("year_plans", "homeschool-api/data/catalog/year4.json"),
    ("year_plans", "homeschool-api/data/catalog/year5.json"),
    ("year_plans", "homeschool-api/data/catalog/year6.json"),
    ("year_plans", "homeschool-api/data/catalog/year7.json"),
    ("year_plans", "homeschool-api/data/catalog/year8.json"),
    ("picture_study", "homeschool-api/data/visual_aids.json"),
    ("composer_study", "homeschool-api/data/composer_catalog.json"),
    ("k2_phonics", "homeschool-api/services/k2_practice/phonics.py"),
    ("k2_handwriting", "homeschool-api/services/k2_practice/handwriting.py"),
    ("k2_math", "homeschool-api/services/k2_practice/practical_math.py"),
    ("k2_maps", "homeschool-api/services/map_practice.py"),
    ("app_strings", "homeschool-tutor/src/i18n/locales/en.json"),
)

_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


# ── Word sources ────────────────────────────────────────────────────────────

def _strings_in_python(path: Path) -> Iterable[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value


def _strings_in_json(value) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings_in_json(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings_in_json(v)


def strings_in(path: Path) -> Iterable[str]:
    if path.suffix == ".py":
        return _strings_in_python(path)
    return _strings_in_json(json.loads(path.read_text(encoding="utf-8")))


def words_in(text: str) -> Iterable[str]:
    """Plain words of a string: letters, an inner apostrophe kept; snake_case
    identifiers and {placeholders} are not words a voice says."""
    text = re.sub(r"\{\{?[^}]*\}?\}", " ", text)
    for token in text.split():
        if "_" in token or "/" in token or "=" in token:
            continue
        for m in _WORD.finditer(token):
            w = m.group(0)
            if len(w) >= 2 or w.lower() in ("a", "i", "o"):
                yield w


def source_words(sources: Sequence[Tuple[str, str]] = SOURCES) -> Dict[str, Set[str]]:
    """lowercased word -> the source labels it appears in."""
    found: Dict[str, Set[str]] = defaultdict(set)
    for label, rel in sources:
        path = REPO / rel
        for s in strings_in(path):
            for w in words_in(s):
                found[w.lower()].add(label)
    return dict(found)


# ── Inflections ─────────────────────────────────────────────────────────────

_VOWELS = "aeiou"


def inflections(base: str) -> Set[str]:
    """The regular -s, -ed, -ing, -er and -est forms of `base` by English
    spelling rules (carry -> carries, carried; hope -> hoped, hoping; stop
    -> stopped). Over-generates on purpose: only forms the reference knows
    are kept, so a made-up form is dropped there."""
    w = base.lower()
    out: Set[str] = set()
    if len(w) < 2 or not w.isalpha():
        return out
    cons_y = w.endswith("y") and len(w) > 2 and w[-2] not in _VOWELS
    sibilant = w.endswith(("s", "x", "z", "ch", "sh"))
    if cons_y:
        stem = w[:-1]
        out |= {stem + "ies", stem + "ied", stem + "ier", stem + "iest", w + "ing"}
    else:
        out.add(w + ("es" if sibilant else "s"))
        if w.endswith("e"):
            out |= {w + "d", w[:-1] + "ing", w + "r", w + "st"}
        else:
            out |= {w + "ed", w + "ing", w + "er", w + "est"}
            if (len(w) >= 3 and w[-1] not in _VOWELS + "wxy" and w[-2] in _VOWELS
                    and w[-3] not in _VOWELS):
                d = w + w[-1]
                out |= {d + "ed", d + "ing", d + "er", d + "est"}
    out.discard(w)
    return out


# ── The reference: CMUdict ─────────────────────────────────────────────────

def load_cmudict(path: Optional[Path] = None) -> Dict[str, List[List[str]]]:
    """word -> its pronunciations, each a list of ARPAbet phones. Read from
    the data file the `cmudict` package ships (BSD licence; its wrapper code
    is not called)."""
    if path is None:
        spec = importlib.util.find_spec("cmudict")
        if spec is None or not spec.submodule_search_locations:
            raise SystemExit("pip install cmudict (its data file is the reference)")
        path = Path(list(spec.submodule_search_locations)[0]) / "data" / "cmudict.dict"
    out: Dict[str, List[List[str]]] = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        word, *phones = line.split()
        word = re.sub(r"\(\d+\)$", "", word)
        out[word].append(phones)
    return dict(out)


# ── One phoneme set for both sides ─────────────────────────────────────────
# Each side becomes a list of tokens from one shared inventory. "ə" is any
# reduced vowel (CMUdict AH0/IH0/ER0, espeak ə ɐ ᵻ and an unstressed ɪ is NOT
# folded here: KIT stays ɪ and the comparison forgives ɪ~ə instead, so the
# happy vowel i is never forgiven against ɪ).

_ARPA_VOWEL = {"AA": "ɑ", "AE": "æ", "AO": "ɔ", "AW": "aʊ", "AY": "aɪ", "EH": "ɛ",
               "EY": "eɪ", "IY": "i", "OW": "oʊ", "OY": "ɔɪ", "UH": "ʊ", "UW": "u"}
_ARPA_CONS = {"B": "b", "CH": "tʃ", "D": "d", "DH": "ð", "F": "f", "G": "ɡ", "HH": "h",
              "JH": "dʒ", "K": "k", "L": "l", "M": "m", "N": "n", "NG": "ŋ", "P": "p",
              "R": "r", "S": "s", "SH": "ʃ", "T": "t", "TH": "θ", "V": "v", "W": "w",
              "Y": "j", "Z": "z", "ZH": "ʒ"}


def arpa_tokens(phones: Sequence[str]) -> List[str]:
    out: List[str] = []
    for ph in phones:
        base, stress = ph.rstrip("012"), ph[len(ph.rstrip("012")):]
        if base == "AH":
            out.append("ʌ" if stress == "1" else "ə")
        elif base == "IH":
            out.append("ɪ")
        elif base == "ER":
            out += ["ɜ" if stress == "1" else "ə", "r"]
        elif base in _ARPA_VOWEL:
            # An unstressed vowel is marked "0" so it may be said reduced.
            out.append(_ARPA_VOWEL[base] + ("" if stress == "1" else "0"))
        elif base in _ARPA_CONS:
            out.append(_ARPA_CONS[base])
    return out


# espeak symbols, longest first.
_ESPEAK_UNITS = (
    ("aɪə", ["aɪ", "ə"]), ("aʊə", ["aʊ", "ə"]),
    ("eɪ", ["eɪ"]), ("aɪ", ["aɪ"]), ("aʊ", ["aʊ"]), ("ɔɪ", ["ɔɪ"]), ("əʊ", ["oʊ"]),
    ("oʊ", ["oʊ"]), ("tʃ", ["tʃ"]), ("dʒ", ["dʒ"]), ("ɪə", ["ɪ", "ə"]), ("eə", ["ɛ", "ə"]),
    ("ɛə", ["ɛ", "ə"]), ("ʊə", ["ʊ", "ə"]), ("iə", ["i", "ə"]),
    ("ɚ", ["ə", "r"]), ("ɝ", ["ɜ", "r"]),
    ("ʧ", ["tʃ"]), ("ʤ", ["dʒ"]),
    ("A", ["eɪ"]), ("I", ["aɪ"]), ("W", ["aʊ"]), ("Y", ["ɔɪ"]), ("O", ["oʊ"]), ("Q", ["oʊ"]),
    ("ɹ", ["r"]), ("r", ["r"]), ("ɾ", ["t"]), ("ʔ", ["t"]), ("ɐ", ["ə"]), ("ᵻ", ["ɪ"]), ("ᵊ", ["ə"]),
    ("a", ["æ"]), ("æ", ["æ"]), ("ɒ", ["ɑ"]), ("ɑ", ["ɑ"]), ("ɔ", ["ɔ"]), ("e", ["ɛ"]),
    ("ɛ", ["ɛ"]), ("ɜ", ["ɜ"]), ("ə", ["ə"]), ("ʌ", ["ʌ"]), ("ɪ", ["ɪ"]), ("i", ["i"]),
    ("ʊ", ["ʊ"]), ("u", ["u"]), ("o", ["oʊ"]),
    ("b", ["b"]), ("d", ["d"]), ("ð", ["ð"]), ("f", ["f"]), ("ɡ", ["ɡ"]), ("g", ["ɡ"]),
    ("h", ["h"]), ("j", ["j"]), ("k", ["k"]), ("l", ["l"]), ("m", ["m"]), ("n", ["n"]),
    ("ŋ", ["ŋ"]), ("p", ["p"]), ("s", ["s"]), ("ʃ", ["ʃ"]), ("t", ["t"]), ("θ", ["θ"]),
    ("v", ["v"]), ("w", ["w"]), ("z", ["z"]), ("ʒ", ["ʒ"]), ("x", ["k"]),
)
_IGNORED = set("ˈˌː .,;:!?-'\"()")


def espeak_tokens(ipa: str) -> List[str]:
    out: List[str] = []
    i = 0
    while i < len(ipa):
        if ipa[i] in _IGNORED:
            i += 1
            continue
        if ipa.startswith("iə", i) and i > 0 and ipa[i - 1] in "ˈˌ":
            out += ["NEAR", "ə"]  # stressed iə is British NEAR (dear, query): CMU IH R or IY R
            i += 2
            continue
        for unit, toks in _ESPEAK_UNITS:
            if ipa.startswith(unit, i):
                out += toks
                i += len(unit)
                break
        else:
            out.append(ipa[i])
            i += 1
    return out


# ── Comparison ─────────────────────────────────────────────────────────────
# Differences between American and British English, and ordinary vowel
# reduction, that are not a misread. A reference vowel marked unstressed
# ("æ0") may come out reduced; the happy vowel "i0" never may.
ACCENT_EQUIVALENT = [
    {"ɑ", "ɔ"},            # LOT/THOUGHT (CMU AA, AO; espeak ɒ, ɔː)
    {"æ", "ɑ"},            # BATH (dance, path)
    {"ʌ", "ə"}, {"ɪ", "ə"},  # reduced vowels, either way
    {"ʊ", "u"}, {"ʊ", "ə"}, {"u", "ə"},  # to, into, -ful
    {"ɜ", "ə"},            # unstressed -er
    {"t", "d"},            # the American flap
    {"s", "z"},            # absorb, -ism: either voicing is heard as the word
    {"tʃ", "t"}, {"dʒ", "d"}, {"ʒ", "ʃ"},  # British "tj", "dj" (posture, module), version
    {"oʊ", "ɑ"}, {"oʊ", "ɔ"},  # GOAT/LOT in a few loanwords (pro-, -ology)
    {"ɛ", "æ"},            # marry/merry
    {"j", "i"},
    {"NEAR", "ɪ"}, {"NEAR", "i"},  # the NEAR vowel (espeak's stressed iə)
]
_EQUIV = {frozenset(p) for p in ACCENT_EQUIVALENT}
_VOWEL_TOKENS = {"ɑ", "æ", "ɔ", "aʊ", "aɪ", "ɛ", "eɪ", "i", "oʊ", "ɔɪ", "ʊ", "u", "ʌ", "ə", "ɪ", "ɜ", "NEAR"}
_REDUCED = {"ə", "ɪ", "ʊ"}

#: One-way allowances, (reference, espeak): a reduced vowel espeak says as
#: the full i ("beautiful" bjˈuːtifəl). Never the other way round: espeak's
#: ɪ for the reference's i is the happy-vowel defect, judged on its own below.
ONE_WAY = {("ə", "i")}

#: What may follow the happy vowel at the end of a word and still count as
#: that word's ending: bully, bullied, bullies, bullying, bullier, bulliest.
HAPPY_ENDINGS = ([], ["d"], ["z"], ["s"], ["ɪ", "ŋ"], ["ə", "r"], ["ə"], ["ɪ", "s", "t"], ["ə", "s", "t"])


def _base(tok: str) -> str:
    return tok[:-1] if tok.endswith("0") else tok


def _sub_cost(a: str, b: str) -> float:
    """a is a reference token (maybe marked unstressed "0"), b an espeak one."""
    if a == "i0" and b == "ɪ":
        return 0.0  # judged by _happy_steps after alignment, by position
    base = _base(a)
    if base == b or frozenset((base, b)) in _EQUIV or (base, b) in ONE_WAY:
        return 0.0
    if a.endswith("0") and base != "i" and b in _REDUCED:
        return 0.0  # an unstressed vowel said reduced
    return 1.0


def _free_ref_deletion(ref: Sequence[str], i: int) -> bool:
    """A reference phone British English drops: r not before a vowel."""
    if ref[i] != "r":
        return False
    nxt = _base(ref[i + 1]) if i + 1 < len(ref) else None
    return nxt is None or nxt not in _VOWEL_TOKENS


def _free_insertion(seq: Sequence[str], j: int) -> bool:
    """A schwa (or a glide) beside a vowel or a liquid (centring diphthongs,
    fire, -ble): free on either side."""
    if _base(seq[j]) not in ("ə", "j", "w"):
        return False
    near = {_base(x) for x in (seq[j - 1] if j > 0 else None, seq[j + 1] if j + 1 < len(seq) else None) if x}
    return bool(near & (_VOWEL_TOKENS | {"l", "r", "n", "m"}))


def distance(ref: Sequence[str], hyp: Sequence[str]) -> Tuple[float, List[Tuple[Optional[int], Optional[str], Optional[str]]]]:
    """Edit distance with the accent allowances, and the alignment's steps
    that are not free: (reference index, reference token, espeak token), a
    None for a gap. An i0 said ɪ is always listed (free here, judged after)."""
    n, m = len(ref), len(hyp)
    INF = float("inf")
    d = [[INF] * (m + 1) for _ in range(n + 1)]
    back: List[List[Optional[Tuple[int, int]]]] = [[None] * (m + 1) for _ in range(n + 1)]
    d[0][0] = 0.0
    for i in range(n + 1):
        for j in range(m + 1):
            if i == 0 and j == 0:
                continue
            best, step = INF, None
            if i > 0 and j > 0:
                c = d[i - 1][j - 1] + _sub_cost(ref[i - 1], hyp[j - 1])
                if c < best:
                    best, step = c, (i - 1, j - 1)
            if i > 0:
                cost = 0.0 if (_free_ref_deletion(ref, i - 1) or _free_insertion(ref, i - 1)) else 1.0
                c = d[i - 1][j] + cost
                if c < best:
                    best, step = c, (i - 1, j)
            if j > 0:
                c = d[i][j - 1] + (0.0 if _free_insertion(hyp, j - 1) else 1.0)
                if c < best:
                    best, step = c, (i, j - 1)
            d[i][j], back[i][j] = best, step
    steps: List[Tuple[Optional[int], Optional[str], Optional[str]]] = []
    i, j = n, m
    while (i, j) != (0, 0):
        pi, pj = back[i][j]
        a = ref[pi] if pi < i else None
        b = hyp[pj] if pj < j else None
        if a is not None and b is not None:
            if a == "i0" and b == "ɪ":
                steps.append((pi, a, b))
            elif _sub_cost(a, b):
                steps.append((pi, a, b))
        elif a is None:
            if not _free_insertion(hyp, pj):
                steps.append((None, None, b))
        elif not (_free_ref_deletion(ref, pi) or _free_insertion(ref, pi)):
            steps.append((pi, a, None))
        i, j = pi, pj
    return d[n][m], list(reversed(steps))


def _is_word_final_happy(ref: Sequence[str], idx: int) -> bool:
    tail = [_base(t) for t in ref[idx + 1:]]
    return tail in HAPPY_ENDINGS


def compare(espeak_ipa: str, references: Sequence[Sequence[str]]) -> Tuple[float, str, List]:
    """The closest reference pronunciation: (distance, kind, differing steps).
    kind is "match"; "happy_vowel" when the only difference is espeak's lax ɪ
    for the unstressed i at the END of the word (bully, bullied, bullies,
    bullying), which is what makes "bullied" sound like "bull-id"; or
    "different". The same ɪ inside a word (British "re-", "pre-", "-ial") is
    an accent, not a misread, and is forgiven."""
    hyp = espeak_tokens(espeak_ipa)
    best = None
    for phones in references:
        ref = arpa_tokens(phones)
        cost, steps = distance(ref, hyp)
        happy = [s for s in steps if s[1] == "i0" and s[2] == "ɪ"]
        final = [s for s in happy if _is_word_final_happy(ref, s[0])]
        cost += len(final)
        other = [s for s in steps if s not in happy]
        kept = other + final
        if best is None or cost < best[0]:
            best = (cost, kept, final, other)
    cost, kept, final, other = best
    if cost == 0:
        return 0.0, "match", []
    kind = "happy_vowel" if final and not other else "different"
    return cost, kind, [(_base(a) if a else None, b) for _, a, b in kept]


# ── Phonemizing through the voice service's own path ──────────────────────

def load_server():
    spec = importlib.util.spec_from_file_location("bede_voice_server_audit", SERVER_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_phonemizer(lang: str):
    """kokoro-onnx's own Tokenizer.phonemize: what server.py's synthesize_piece
    calls (model.tokenizer.phonemize(s, lang)). The tokenizer needs no model
    files."""
    from kokoro_onnx.tokenizer import Tokenizer

    tok = Tokenizer()
    return lambda s: tok.phonemize(s, lang)


def spoken(word: str, phonemize, server, lang: str) -> str:
    """What Bede feeds Kokoro for this word said on its own."""
    return server.phonemes_with_overrides(word, phonemize, lang) or phonemize(word)


def audit(words: Iterable[str], phonemize, server, cmu: Dict[str, List[List[str]]],
          lang: str = "en-gb", origin: Optional[Dict[str, Set[str]]] = None) -> List[dict]:
    rows = []
    for w in sorted(set(words)):
        if w not in cmu:
            continue
        raw = phonemize(w)
        said = spoken(w, phonemize, server, lang)
        cost, kind, steps = compare(raw, cmu[w])
        if kind == "match":
            continue
        s_cost, s_kind, _ = compare(said, cmu[w])
        rows.append({"word": w, "espeak": raw, "spoken": said, "kind": kind, "distance": cost,
                     "differs": [f"{a or '∅'}→{b or '∅'}" for a, b in steps],
                     "reference": [" ".join(p) for p in cmu[w]],
                     "fixed": s_kind == "match",
                     "sources": sorted((origin or {}).get(w, ()))})
    return rows


_HAPPY_FINAL = re.compile(r"ɪ(?=(?:d|z|s|ɪŋ|ə|ɪst|əst)?$)")


def happy_correction(espeak_ipa: str) -> Optional[str]:
    """espeak's reading with the lax ɪ of a word-final -y (and of -ied, -ies,
    -ying, -ier, -iest) made the happy vowel i: bˈʊlɪd -> bˈʊlid. None when
    the reading has no such ɪ. A proposal for review, never applied here."""
    fixed, n = _HAPPY_FINAL.subn("i", espeak_ipa)
    return fixed if n == 1 else None


LEXICON_JSON = REPO / "voice-service" / "lexicon.json"


def kokoro_vocab() -> Set[str]:
    """The symbols Kokoro's tokenizer keeps (any other is silently dropped)."""
    import kokoro_onnx

    config = json.loads((Path(kokoro_onnx.__file__).parent / "config.json").read_text(encoding="utf-8"))
    return set(config["vocab"])


def check_lexicon(server, phonemizers: Dict[str, object], cmu: Optional[Dict[str, List[List[str]]]] = None,
                  vocab: Optional[Set[str]] = None, path: Path = LEXICON_JSON) -> List[str]:
    """Every lexicon entry, through the real phonemizer: espeak still gives the
    reading recorded as wrong (`espeak`), Bede now speaks the corrected one
    (`phonemes`) for the word alone and inside a sentence, every symbol is one
    Kokoro keeps, and an English word the reference knows matches it. Returns
    the problems found (empty when all hold)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    problems: List[str] = []
    frames = {"en": "Today {} came up in our lesson.", "es": "Hoy {} apareció en la lección."}
    for locale, lang in (("en", "en-gb"), ("es", "es-419")):
        phonemize = phonemizers[locale]
        for word, entry in data.get(locale, {}).items():
            measured = phonemize(word)
            if measured != entry["espeak"]:
                problems.append(f"{locale} {word}: espeak now says {measured}, recorded {entry['espeak']}")
            said = server.phonemes_with_overrides(word, phonemize, lang)
            if said != entry["phonemes"]:
                problems.append(f"{locale} {word}: spoken {said}, expected {entry['phonemes']}")
            in_line = server.phonemes_with_overrides(frames[locale].format(word), phonemize, lang) or ""
            if entry["phonemes"] not in in_line:
                problems.append(f"{locale} {word}: not corrected inside a sentence ({in_line})")
            if vocab is not None and set(entry["phonemes"]) - vocab:
                problems.append(f"{locale} {word}: symbols Kokoro drops: {sorted(set(entry['phonemes']) - vocab)}")
            if (cmu and locale == "en" and entry.get("kind") == "word" and word in cmu
                    and compare(entry["phonemes"], cmu[word])[1] != "match"):
                problems.append(f"en {word}: corrected reading still differs from the reference")
    return problems


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lang", default="en-gb")
    ap.add_argument("--words", help="comma-separated words instead of Bede's sources")
    ap.add_argument("--everything", action="store_true",
                    help="every alphabetic word in the reference dictionary instead of Bede's sources")
    ap.add_argument("--json", help="write every mismatch here")
    ap.add_argument("--markdown", help="write a review table here")
    ap.add_argument("--all", action="store_true", help="also list mismatches the lexicon already fixes")
    ap.add_argument("--suggest", help="write proposed lexicon entries for the happy-vowel words here (for review)")
    ap.add_argument("--check-lexicon", action="store_true",
                    help="check every lexicon.json entry with the real phonemizer and exit")
    args = ap.parse_args(argv)

    cmu = load_cmudict()
    if args.check_lexicon:
        server = load_server()
        problems = check_lexicon(server, {"en": make_phonemizer("en-gb"), "es": make_phonemizer("es-419")},
                                 cmu, kokoro_vocab())
        for p in problems:
            print("  " + p)
        entries = json.loads(LEXICON_JSON.read_text(encoding="utf-8"))
        total = sum(len(entries.get(k, {})) for k in ("en", "es"))
        print(f"{total} lexicon entries checked; {len(problems)} problems.")
        return 1 if problems else 0
    if args.words:
        origin = {w.strip().lower(): {"--words"} for w in args.words.split(",") if w.strip()}
    elif args.everything:
        origin = {w: {"cmudict"} for w in cmu if w.isalpha()}
    else:
        origin = source_words()
        for base in list(origin):
            for form in inflections(base):
                if form in cmu and form not in origin:
                    origin[form] = {"inflection of " + base}
    server = load_server()
    phonemize = make_phonemizer(args.lang)
    rows = audit(origin, phonemize, server, cmu, args.lang, origin)
    known = sum(1 for w in origin if w in cmu)
    open_rows = [r for r in rows if args.all or not r["fixed"]]
    happy = [r for r in open_rows if r["kind"] == "happy_vowel"]
    print(f"{len(origin)} words, {known} in the reference; {len(rows)} read differently by espeak, "
          f"{sum(r['fixed'] for r in rows)} already corrected; {len(open_rows)} listed "
          f"({len(happy)} happy-vowel).")
    for r in open_rows[:200] if not args.json else []:
        print(f"  {r['word']:18s} {r['kind']:12s} espeak={r['espeak']:16s} {', '.join(r['differs'])}")
    if args.json:
        Path(args.json).write_text(json.dumps(open_rows, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.markdown:
        lines = ["| word | kind | espeak | spoken | differs | reference | sources |", "|---|---|---|---|---|---|---|"]
        for r in open_rows:
            lines.append(f"| {r['word']} | {r['kind']} | {r['espeak']} | {r['spoken']} | {', '.join(r['differs'])} "
                         f"| {'; '.join(r['reference'])} | {', '.join(r['sources'])} |")
        Path(args.markdown).write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.suggest:
        proposals = {}
        for r in open_rows:
            fixed = happy_correction(r["espeak"]) if r["kind"] == "happy_vowel" else None
            if fixed and compare(fixed, cmu[r["word"]])[1] == "match":
                proposals[r["word"]] = {"phonemes": fixed, "espeak": r["espeak"], "kind": "word",
                                        "why": HAPPY_WHY}
        Path(args.suggest).write_text(json.dumps(proposals, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{len(proposals)} happy-vowel corrections proposed in {args.suggest} (review before adding).")
    return 0


HAPPY_WHY = ("happy vowel: espeak reads the final -y (and -ied, -ies, -ying, -ier, -iest) with the lax ɪ "
             "of 'bit', so 'bullied' sounded like 'bull-id'; the reference has the i of 'bee'")


if __name__ == "__main__":
    sys.exit(main())
