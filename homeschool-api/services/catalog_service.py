"""
Catalog service — loads Mater Amabilis Year 1-8 book lists from JSON seed files
at import time. Static in-memory data; no database required.

Functions:
  get_years()                               -> list of available year numbers
  get_books(year, subject=None)             -> books for a year, optionally filtered
  get_book(book_id)                         -> single book dict or None
  search_books(query)                       -> full-text search across title/author/tags
  get_catalog_note(year, subject)           -> brief context note for the AI subject prompt
  get_science_scope(year)                   -> the science domains a year teaches (its science_scope)
  get_upper_school_scope(area, grade)       -> the grades 9-12 Science/Nature Study/reading domains a grade's courses teach
  get_catechism_note(grade)                 -> Faith and Life grade-level orientation for `saints`
  get_bible_translation_permission(code)    -> sourced copyright-permission data for a translation
"""

import json
import logging
from pathlib import Path

log = logging.getLogger(__name__)

# ── Load catalog JSON files at import time ────────────────────────────────────

_DATA_DIR = Path(__file__).parent.parent / "data" / "catalog"
_VISUAL_AIDS_FILE = Path(__file__).parent.parent / "data" / "visual_aids.json"
_CATECHISM_FILE = Path(__file__).parent.parent / "data" / "catechism" / "faith_and_life.json"
_COMPOSER_CATALOG_FILE = Path(__file__).parent.parent / "data" / "composer_catalog.json"
_BIBLE_PERMISSIONS_FILE = Path(__file__).parent.parent / "data" / "bible_translations" / "copyright_permissions.json"
UPPER_SCHOOL_SCOPE_FILE = Path(__file__).parent.parent / "data" / "curriculum" / "upper-observational-scope.json"
GRADE8_COURSE_SCOPE_FILE = Path(__file__).parent.parent / "data" / "curriculum" / "grade8-course-scope.json"

# _CATALOG: year (int) -> {"year": int, "description": str, "books": list[dict]}
_CATALOG: dict[int, dict] = {}

# _BOOK_INDEX: book_id (str) -> book dict (with "year" injected)
_BOOK_INDEX: dict[str, dict] = {}

# _VISUAL_AIDS: visual_aid id (str) -> entry dict
_VISUAL_AIDS: dict[str, dict] = {}

# _CATECHISM: grade (str, e.g. "1".."8") -> {"book_title": str, "theme": str, "topics": list[str]}
_CATECHISM: dict[str, dict] = {}

# _COMPOSER_WORKS: work id (str) -> composer/work entry dict (see data/composer_catalog.json)
_COMPOSER_WORKS: dict[str, dict] = {}

# _BIBLE_PERMISSIONS: translation code (str, e.g. "ESV") -> {"publisher": str,
# "free_quote_verses" or "free_quote_words": int, "conditions": str, "source": str, ...}
_BIBLE_PERMISSIONS: dict[str, dict] = {}


def _load_catalog() -> None:
    """Load all year*.json files from the data/catalog directory."""
    if not _DATA_DIR.exists():
        log.warning("Catalog data directory not found: %s — catalog endpoints will return empty", _DATA_DIR)
        return

    files_found = 0
    for json_file in sorted(_DATA_DIR.glob("year*.json")):
        try:
            with json_file.open("r", encoding="utf-8") as f:
                data = json.load(f)
            year = int(data["year"])
            _CATALOG[year] = data
            for book in data.get("books", []):
                enriched = {**book, "year": year}
                _BOOK_INDEX[book["id"]] = enriched
            files_found += 1
            log.info("Catalog loaded: %s (%d books)", json_file.name, len(data.get("books", [])))
        except (json.JSONDecodeError, KeyError, ValueError) as exc:
            log.warning("Failed to load catalog file %s: %s", json_file, exc)

    if files_found == 0:
        log.warning("No catalog JSON files found in %s", _DATA_DIR)
    else:
        log.info("Catalog ready: %d years, %d books total", len(_CATALOG), len(_BOOK_INDEX))


def _load_visual_aids() -> None:
    """Load the curated picture-study/map/artifact catalog for show_visual_aid."""
    if not _VISUAL_AIDS_FILE.exists():
        log.warning("Visual aids file not found: %s — show_visual_aid will have nothing to offer", _VISUAL_AIDS_FILE)
        return
    try:
        with _VISUAL_AIDS_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        for entry in data.get("visual_aids", []):
            _VISUAL_AIDS[entry["id"]] = entry
        log.info("Visual aids loaded: %d entries", len(_VISUAL_AIDS))
    except (json.JSONDecodeError, KeyError) as exc:
        log.warning("Failed to load visual aids file: %s", exc)


def _load_catechism() -> None:
    """Load the Faith and Life grade-level orientation data. See
    data/catechism/faith_and_life.json's own _comment for the sourcing and
    scope disclaimer (thematic orientation, not a claimed-exhaustive chapter
    list, never the book's actual text)."""
    if not _CATECHISM_FILE.exists():
        log.info("Catechism data file not found: %s — saints subject won't get Faith and Life context", _CATECHISM_FILE)
        return
    try:
        with _CATECHISM_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        _CATECHISM.update(data.get("grades", {}))
        log.info("Catechism catalog loaded: %d grades", len(_CATECHISM))
    except (json.JSONDecodeError, KeyError) as exc:
        log.warning("Failed to load catechism file %s: %s", _CATECHISM_FILE, exc)


def _load_composer_works() -> None:
    """Load the curated composer/music-listening catalog for art_music's
    'one composer at a time' study. See data/composer_catalog.json's own
    _comment for scope — metadata and original listening notes only, no
    audio."""
    if not _COMPOSER_CATALOG_FILE.exists():
        log.info(
            "Composer catalog file not found: %s — art_music won't get composer-study context",
            _COMPOSER_CATALOG_FILE,
        )
        return
    try:
        with _COMPOSER_CATALOG_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        for entry in data.get("composer_works", []):
            _COMPOSER_WORKS[entry["id"]] = entry
        log.info("Composer catalog loaded: %d entries", len(_COMPOSER_WORKS))
    except (json.JSONDecodeError, KeyError) as exc:
        log.warning("Failed to load composer catalog file %s: %s", _COMPOSER_CATALOG_FILE, exc)


def _load_bible_permissions() -> None:
    """Load the researched, sourced Bible-translation copyright-permission
    data. See data/bible_translations/copyright_permissions.json's own
    _comment for the sourcing standard and what this is/isn't (a licensing
    policy's stated numbers, never the translations' own copyrighted
    text)."""
    if not _BIBLE_PERMISSIONS_FILE.exists():
        log.info(
            "Bible translation permissions file not found: %s — _bible_translation_note "
            "won't have real per-publisher figures", _BIBLE_PERMISSIONS_FILE,
        )
        return
    try:
        with _BIBLE_PERMISSIONS_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        _BIBLE_PERMISSIONS.update(data.get("translations", {}))
        log.info("Bible translation permissions loaded: %d translations", len(_BIBLE_PERMISSIONS))
    except (json.JSONDecodeError, KeyError) as exc:
        log.warning("Failed to load Bible translation permissions file: %s", exc)


_load_catalog()
_load_visual_aids()
_load_catechism()
_load_composer_works()
_load_bible_permissions()


# ── Public API ────────────────────────────────────────────────────────────────

def get_years() -> list[int]:
    """Return sorted list of available curriculum years."""
    return sorted(_CATALOG.keys())


def get_books(year: int, subject: str | None = None) -> list[dict]:
    """
    Return all books for a given year.
    If subject is provided, filter to that subject only.
    Returns empty list for unknown years.
    """
    year_data = _CATALOG.get(year)
    if year_data is None:
        return []

    books = [
        {**book, "year": year}
        for book in year_data.get("books", [])
    ]

    if subject:
        books = [b for b in books if b.get("subject") == subject]

    return books


def get_book(book_id: str) -> dict | None:
    """Return a single book by its unique id slug, or None if not found."""
    return _BOOK_INDEX.get(book_id)


def search_books(query: str) -> list[dict]:
    """
    Case-insensitive search across title, author, and concept_tags.
    Returns all matching books across all years, sorted by year then title.
    """
    if not query or not query.strip():
        return []

    q = query.strip().lower()
    results = []

    for book in _BOOK_INDEX.values():
        # Search title
        if q in book.get("title", "").lower():
            results.append(book)
            continue
        # Search author
        if q in book.get("author", "").lower():
            results.append(book)
            continue
        # Search concept_tags
        if any(q in tag.lower() for tag in book.get("concept_tags", [])):
            results.append(book)
            continue
        # Search notes
        if q in book.get("notes", "").lower():
            results.append(book)
            continue

    results.sort(key=lambda b: (b.get("year", 0), b.get("title", "")))
    return results


def get_catalog_note(year: int | None, subject: str | None) -> str | None:
    """
    Return a brief catalog context note for the AI subject prompt, given a year and subject.
    Used by ai_service._build_subject_prompt() to guide Bede on what books are in scope.

    Returns None if year or subject is unknown, so the caller can skip injection gracefully.
    """
    if year is None or subject is None:
        return None

    books = get_books(year, subject)
    # A book marked "selected_by": "bede" was chosen for this curriculum and
    # is NOT on the Mater Amabilis lists, so it never renders under the
    # "Mater Amabilis Year N" heading: presenting our own selection as though
    # that published curriculum had made it is the misattribution
    # tests/test_catalog_coverage.py already refuses for the authored plans.
    # Each selection's provenance is data/catalog/bede_selections_provenance.json.
    listed = [b for b in books if b.get("selected_by") != "bede"]
    selected = [b for b in books if b.get("selected_by") == "bede"]

    label = subject.replace("_", " ").title()
    parts: list[str] = []
    listed_lines = _book_lines(listed)
    if listed_lines:
        parts.append(" ".join([f"Mater Amabilis Year {year} — {label} books:", *listed_lines]))
    selected_lines = _book_lines(selected)
    if selected_lines:
        parts.append(" ".join([f"Year {year} — {label} books {SELECTED_HEADING}:", *selected_lines]))
    if not parts:
        return None
    return ". ".join(parts)


#: The heading every "selected_by": "bede" book renders under, exported so a
#: test can split a rendered note at it and prove no selection ever falls
#: under the Mater Amabilis heading.
SELECTED_HEADING = "chosen for this curriculum (not from the Mater Amabilis lists)"


def _book_lines(books: list[dict]) -> list[str]:
    """The core / supplemental / reference lines for one group of books."""
    spine_books = [b for b in books if b.get("type") == "spine"]
    supplemental_books = [b for b in books if b.get("type") == "supplemental"]
    # "reference" is a real third type in the catalog (5 entries — the
    # Handbook of Nature Study across several years), and it used to be
    # dropped on the floor here: only spine/supplemental were collected, so
    # a year whose ONLY entry for a subject was a reference book returned
    # None and the subject silently fell back to grade-agnostic guidance.
    # That was exactly the case for nature_study in Years 4-7 — a book was
    # sitting in the catalog for each of them and never reached the prompt.
    # Found by tests/test_catalog_coverage.py.
    reference_books = [b for b in books if b.get("type") == "reference"]

    lines: list[str] = []

    if spine_books:
        titles = ", ".join(
            f"{b['title']} ({b['author']})" for b in spine_books[:4]
        )
        lines.append(f"Core reading: {titles}")

    if supplemental_books:
        titles = ", ".join(
            f"{b['title']}" for b in supplemental_books[:3]
        )
        lines.append(f"Supplemental: {titles}")

    if reference_books:
        # Named distinctly from core/supplemental: a reference is something
        # the parent consults and draws from, not something the child reads
        # straight through, and Bede should treat it that way.
        titles = ", ".join(f"{b['title']}" for b in reference_books[:3])
        lines.append(f"Reference (for the parent to draw on, not read aloud whole): {titles}")

    return lines


def get_visual_aids(subject: str) -> list[dict]:
    """
    Return curated visual aids (picture study art, historical maps/artifacts)
    available for a subject — only "art_music" and "history" have entries today.
    Used by ai_service._get_visual_aids_context() to tell Bede which ids are
    valid to reference for show_visual_aid, so it never invents one.
    """
    return [v for v in _VISUAL_AIDS.values() if v.get("subject") == subject]


def get_visual_aid(visual_aid_id: str) -> dict | None:
    """
    Server-side authoritative lookup for a single visual aid by id.
    Always resolve show_visual_aid's tool input through this — never pass a
    model-supplied id (or any other field it invents) straight to the client.
    """
    return _VISUAL_AIDS.get(visual_aid_id)


def get_composer_works(subject: str) -> list[dict]:
    """
    Return curated composer/music-listening entries (see
    data/composer_catalog.json) — only "art_music" has entries today.
    Used by ai_service._get_composer_context() to give Bede real,
    sourced facts about the composer/work of the week instead of
    reciting details from model memory (the same reasoning behind
    services/poetry_catalog.py's verbatim text — a model can misstate a
    date or an instrumentation detail it wasn't given verbatim).
    """
    return [w for w in _COMPOSER_WORKS.values() if w.get("subject") == subject]


#: Hosts a recording link may point at: free, public-domain or openly licensed
#: archives only. Never a commercial or streaming service. The child's device
#: opens the link in a new tab on its own, so nothing here fetches from them.
RECORDING_HOSTS = frozenset({
    "commons.wikimedia.org",
    "archive.org",
    "musopen.org",
    "imslp.org",
    "www.loc.gov",
})
#: Words a free licence note may open with (data/composer_catalog.json).
RECORDING_LICENCE_PREFIXES = ("public domain", "CC0", "CC BY")


def recording_is_showable(rec: object) -> bool:
    """True only for a recording a screen may offer: verified by a person who
    opened it, https, an allowed host that the url really points at, and a free
    licence stated. Anything else (verified false, a missing field, another
    host) never reaches a child or a prompt."""
    if not isinstance(rec, dict) or rec.get("verified") is not True:
        return False
    url = rec.get("url")
    host = rec.get("host")
    if not isinstance(url, str) or not isinstance(host, str):
        return False
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != host or host not in RECORDING_HOSTS:
        return False
    licence = rec.get("licence")
    if not isinstance(licence, str) or not licence.startswith(RECORDING_LICENCE_PREFIXES):
        return False
    return bool(rec.get("checked_on")) and bool(rec.get("title"))


def get_showable_recording(work: dict | None) -> dict | None:
    """The first recording of a work that recording_is_showable accepts, as a
    small copy with only the fields a screen needs, else None."""
    for rec in (work or {}).get("recordings") or []:
        if recording_is_showable(rec):
            return {k: rec.get(k) for k in ("title", "performer", "year", "url", "host", "licence")}
    return None


def get_readings(book_id: str) -> list[dict]:
    """
    A book's ordered reading list, when its catalog entry carries one
    (`readings`: [{"title", "theme"}]). Empty for every book that does not.
    Titles and parent-facing themes only, never the text itself, like every
    other catalog field.
    """
    book = _BOOK_INDEX.get(book_id) or {}
    return [dict(r) for r in book.get("readings", [])]


def get_subject_plan(year: int | None, subject: str) -> str | None:
    """
    Return the term plan for a non-book-list subject (mathematics, art_music,
    language_arts, morning_time) for a given year, or None if unavailable.
    Used by ai_service._get_catalog_context() the same way get_catalog_note()
    is used for the book-list subjects, and alongside the book note for
    science, whose plan is the year's scope and sequence rather than a
    fallback for a year with no books.
    """
    if year is None:
        return None
    year_data = _CATALOG.get(year)
    if year_data is None:
        return None
    return year_data.get("subject_plans", {}).get(subject)


def get_science_scope(year: int | None) -> dict | None:
    """
    The science domains a curriculum year teaches, as its year file's
    `science_scope` declares them: {"practices": [...], "content": [...]},
    in services/diagnostic/science.py's domain ids. None for a year that
    declares none. This is the one copy of the year-to-domains map: the
    science engine's record gate (science.taught_domains) reads it, and
    tests/test_science_spine.py checks it against that year's plan and books.
    """
    if year is None:
        return None
    scope = _CATALOG.get(year, {}).get("science_scope")
    if scope is None:
        return None
    return {"practices": list(scope["practices"]), "content": list(scope["content"])}


def _load_upper_school_scope() -> dict:
    try:
        with UPPER_SCHOOL_SCOPE_FILE.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Grades 9-12 science, nature study and reading scope unavailable: %s", exc)
        return {}


_UPPER_SCHOOL_SCOPE: dict = _load_upper_school_scope()


def get_upper_school_scope(area: str, grade: str | None) -> dict[str, list[dict]] | None:
    """
    The Science (`area="science"`), Nature Study (`area="nature_study"`),
    reading (`area="literacy"`), History (`area="history"`), music
    knowledge (`area="music_knowledge"`) or picture study
    (`area="picture_study"`) domains a grade 9-12 learner's courses
    teach, read from data/curriculum/upper-observational-scope.json: {domain_id: [{"strand":
    ..., "week": ...}, ...]}, the course weeks that teach each domain. Only
    domains with at least one cited week for this grade appear. None for a
    grade outside 9-12 or an unknown area.

    This is the one copy of the grade-to-domains map for grades 9-12, the
    counterpart of `get_science_scope` for K-8: the engines' record gates
    (science.taught_domains, nature_study.taught_domains,
    literacy.taught_domains, history.taught_domains, music.taught_domains,
    picture_study.taught_domains) read it, and
    tests/diagnostic/test_upper_school_science_nature.py,
    test_upper_school_reading.py and test_upper_school_art_music.py check
    every cited week against the hash-pinned course files.
    """
    grade = (grade or "").strip()
    section = _UPPER_SCHOOL_SCOPE.get(area)
    if section is None or grade not in ("9", "10", "11", "12"):
        return None
    taught: dict[str, list[dict]] = {}
    for domain, spec in section["domains"].items():
        cited = [
            {"strand": strand, "week": week}
            for strand, weeks in spec["weeks"].get(grade, {}).items()
            for week in weeks
        ]
        if cited:
            taught[domain] = cited
    return taught


#: The three Grade 8 course areas get_grade8_course_scope answers for.
GRADE8_COURSE_AREAS = ("spanish_course", "computing", "health_literacy")


def _load_grade8_course_scope() -> dict:
    try:
        with GRADE8_COURSE_SCOPE_FILE.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Grade 8 course scope (Spanish, Computing, Movement & Health) unavailable: %s", exc)
        return {}


_GRADE8_COURSE_SCOPE: dict = _load_grade8_course_scope()


def get_grade8_course_scope(area: str, grade: str | None) -> dict[str, list[dict]] | None:
    """
    The domains the accepted Grade 8 release's Spanish (`area="spanish_course"`),
    Computing & Research (`area="computing"`) or Movement & Health Literacy
    (`area="health_literacy"`) course teaches, read from
    data/curriculum/grade8-course-scope.json: {domain_id: [{"strand": ...,
    "week": ...}, ...]}, the course weeks that teach each domain. Only domains
    with at least one cited week appear.

    None for any grade other than 8 (these engines record only the grade 8
    courses) or an unknown area. An empty dict when the file cannot be read,
    so the engines record nothing rather than everything.
    tests/diagnostic/test_grade8_course_engines.py checks every cited week
    against the hash-pinned course files.
    """
    if area not in GRADE8_COURSE_AREAS or (grade or "").strip() != "8":
        return None
    section = _GRADE8_COURSE_SCOPE.get(area)
    if not isinstance(section, dict):
        return {}
    taught: dict[str, list[dict]] = {}
    for domain, spec in section.get("domains", {}).items():
        cited = [
            {"strand": strand, "week": week}
            for strand, weeks in spec.get("weeks", {}).items()
            for week in weeks
        ]
        if cited:
            taught[domain] = cited
    return taught


def get_catechism_note(grade: str | None) -> str | None:
    """
    Return a brief Faith and Life (Ignatius Press) grade-level orientation
    note for the `saints` subject, given a grade like "3" or "K". Returns
    None for an unrecognized/ungraded value (e.g. "K", which the series
    doesn't cover — it starts at grade 1) so the caller can skip it
    gracefully, same contract as get_catalog_note(). See data/catechism/
    faith_and_life.json's _comment for what this is and isn't (thematic
    orientation, never the book's actual copyrighted text).
    """
    if not grade:
        return None
    grade = grade.strip()
    entry = _CATECHISM.get(grade)
    if entry is None:
        return None
    topics = "; ".join(entry.get("topics", []))
    return (
        f"Faith and Life Grade {grade} — \"{entry['book_title']}\" ({entry['theme']}). "
        f"This grade's topics include: {topics}."
    )


def get_bible_translation_permission(translation: str) -> dict | None:
    """
    Return the researched, sourced copyright-permission entry for a
    copyrighted Bible translation code (e.g. "ESV", "NABRE") — see
    data/bible_translations/copyright_permissions.json. Returns None for a
    public-domain translation (KJV, Douay-Rheims — not in this file at
    all) or an unrecognized code, same "caller skips gracefully" contract
    as get_catechism_note(). Raw dict, not prose — services/ai_service.py's
    _bible_translation_note is what turns this into prompt text.
    """
    if not translation:
        return None
    return _BIBLE_PERMISSIONS.get(translation.strip())
