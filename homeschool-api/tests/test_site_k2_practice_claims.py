"""The site's kindergarten-to-grade-2 practice copy is a claim about the product.

`site/homeschool/index.html` and `site/faq/index.html` tell a family what
Sound Time, Number Time and Map Practice are, when Bede offers them, what an
adult controls and what is kept. A static page is where such text goes stale
silently, so each claim is held against the code that decides it.

What is enforced is agreement between the copy and the code, never whether the
copy is persuasive. It also refuses naming a practice
area that is not built.
"""
import html
import inspect
import re
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "homeschool-api"))

from models.schemas import Subject, SUBJECT_LABELS  # noqa: E402
from routers import k2_practice as k2_router  # noqa: E402
from services import ai_service  # noqa: E402
from services.k2_practice import AREA_SUBJECTS, ENABLED_AREAS  # noqa: E402

FAMILY = (ROOT / "site/homeschool/index.html").read_text()
FAQ = (ROOT / "site/faq/index.html").read_text()


def _text(markup: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup))).strip()


def _block(page: str, start: str, end: str) -> str:
    chunk = page[page.index(start):]
    return chunk[: chunk.index(end)]


EARLY_YEARS = _text(_block(FAMILY, '<section class="classical-section" id="early-years"', "</section>"))
PRACTICE_FAQ = _text(_block(FAQ, '<details id="early-years-practice"', "</details>"))
BOTH = EARLY_YEARS + " " + PRACTICE_FAQ


def test_the_copy_names_exactly_the_four_areas_that_are_built():
    # Phonics, handwriting and math are the enabled areas of the shared
    # invitation; map practice is the fourth, with its own tool.
    assert ENABLED_AREAS == {"phonics", "handwriting", "math"}
    for name in ("Sound Time", "Letter Time", "Number Time", "Map Practice"):
        assert name in EARLY_YEARS and name in PRACTICE_FAQ, name
    assert "four short practice rounds" in PRACTICE_FAQ


def test_the_copy_names_no_practice_area_that_is_not_built():
    # Spelling and copy-a-sentence are specified, not built.
    for unbuilt in ("spelling", "copy a sentence", "copying a sentence", "recitation"):
        assert unbuilt not in BOTH.lower(), f"the K-2 copy names {unbuilt!r}, which is not built"


def test_the_letter_time_copy_names_the_styles_and_never_promises_a_check():
    """The FAQ names the handwriting styles a parent can pick, in the code's
    order with the default first, and says the writing is never checked or
    scored, which is what routers/k2_practice.py's handwriting routes do."""
    from models.schemas import HANDWRITING_SCRIPTS

    letter = PRACTICE_FAQ[PRACTICE_FAQ.index("Letter Time (handwriting)"):]
    letter = letter[: letter.index("The shape of a round")]
    names = {"pre_cursive": "pre-cursive (the default)", "ball_and_stick": "ball-and-stick",
             "continuous_stroke": "continuous stroke"}
    assert set(names) == set(HANDWRITING_SCRIPTS)
    positions = [letter.index(names[s]) for s in HANDWRITING_SCRIPTS]
    assert positions == sorted(positions)
    assert "never checks or scores your child’s writing" in letter
    assert "stays on the device" in letter
    body = inspect.getsource(k2_router.HandwritingDone)
    assert 'extra="forbid"' in body and "written: int" in body


def test_each_area_is_offered_in_the_subjects_the_copy_says():
    def label_list(subjects):
        return {SUBJECT_LABELS[s] for s in subjects}

    sound = PRACTICE_FAQ[PRACTICE_FAQ.index("Sound Time (phonics)"):]
    sound = sound[: sound.index("Number Time (math)")]
    for label in label_list(AREA_SUBJECTS["phonics"]):
        assert label in sound, label

    number = PRACTICE_FAQ[PRACTICE_FAQ.index("Number Time (math)"):]
    number = number[: number.index("Map Practice.")]
    for label in label_list(AREA_SUBJECTS["math"]):
        assert label in number, label

    maps = PRACTICE_FAQ[PRACTICE_FAQ.index("Map Practice."):]
    maps = maps[: maps.index("Letter Time (handwriting)")]
    for label in label_list(ai_service._MAP_PRACTICE_SUBJECTS):
        assert label in maps, label

    letter = PRACTICE_FAQ[PRACTICE_FAQ.index("Letter Time (handwriting)"):]
    letter = letter[: letter.index("The shape of a round")]
    for label in label_list(AREA_SUBJECTS["handwriting"]):
        assert label in letter, label
    for other in set(SUBJECT_LABELS.values()) - label_list(AREA_SUBJECTS["handwriting"]):
        assert other not in letter, other


def test_the_recorded_answer_limit_is_the_one_in_the_code():
    assert k2_router.MAX_RECORDED_ANSWERS == 3
    assert "at most three answers" in PRACTICE_FAQ


def test_map_practice_has_no_parent_setting_as_the_faq_says():
    """The adult setting (`practice_offers`) governs Sound Time and Number
    Time. If map practice ever reads it, the FAQ's "no setting of its own"
    and the family page's wording must change with it."""
    assert "Map Practice has no setting of its own" in PRACTICE_FAQ
    assert "practice_offers" not in inspect.getsource(ai_service._map_practice_allowed)
    assert "Sound Time, Letter Time, and Number Time" in EARLY_YEARS


def test_the_adult_setting_choices_are_the_ones_the_copy_lists():
    from models.schemas import SessionConfig

    default = SessionConfig.model_fields["practice_offers"].default
    assert default == "todays_subjects"
    assert "(the default)" in PRACTICE_FAQ
    # off, only approved sets, today's subjects: the three the copy lists.
    for choice in ("no practice", "only practice you approved", "today’s subjects too"):
        assert choice in PRACTICE_FAQ, choice


def test_the_copy_makes_no_score_or_placement_claim_it_cannot_keep():
    lowered = BOTH.lower()
    assert "no score" in lowered
    # Two right first tries can mark a phonics step secure, so the copy must
    # not promise that practice never does. It says what the record is not.
    assert "does not mark a skill secure" not in lowered
    assert "never mark" not in lowered
    assert "not a placement, a level, or a test result" in lowered


def test_the_copy_says_nothing_about_narration():
    """How a round is spoken is changing (docs/DECISIONS.md entry 46), so no
    page promises a voice. Every Number Time question works from the picture."""
    for word in ("spoken", "narrat", "voice", "aloud", "hear "):
        assert word not in BOTH.lower(), f"the K-2 copy mentions {word!r}"


def test_the_demo_claim_matches_the_demo():
    """The copy says Sound Time, Number Time and Map Practice are in the public
    demo today, for kindergarten, grade 1 or grade 2, and that other areas
    will join as each is finished (docs/DECISIONS.md entry 40(g)). The demo's
    own buttons are shown only for those grades. A page may not say "will
    join" about something already there, nor omit something that is."""
    demo = (ROOT / "demo/src/App.tsx").read_text()
    assert "['K', '1', '2'].includes(grade)" in demo
    for opener in ("setShowNumberTime(true)", "setShowSoundTime(true)", "setShowMapPractice(true)"):
        assert opener in demo, opener
    claim = "Sound Time, Number Time, and Map Practice are in the public demo today"
    assert claim in PRACTICE_FAQ
    assert "kindergarten, grade 1, or grade 2" in PRACTICE_FAQ
    assert "will join the demo as each is finished" in PRACTICE_FAQ
    assert claim in EARLY_YEARS
    assert "will join them as each is finished" in EARLY_YEARS


def test_llms_txt_matches_what_an_adult_can_switch():
    """Map Practice has no setting, so no page may say an adult can switch it."""
    text = (ROOT / "site/llms.txt").read_text()
    assert "an adult can switch off phonics and math practice" in text
    assert "switch on or off" not in text
    assert "Sound Time, Number Time, and Map Practice today" in text


def test_the_site_links_resolve_to_the_new_detail():
    assert 'id="early-years-practice"' in FAQ
    for page in ("site/index.html", "site/homeschool/index.html"):
        assert "/faq/#early-years-practice" in (ROOT / page).read_text(), page


#: Site lines held for the owner's batched site sign-off, in the same form as
#: tests/test_site_mastery_claims.py's SITE_LINE_PENDING (that dict is keyed
#: by mastery area, and the K-2 spelling step adds no new area: it records to
#: "literacy", which the site already names, so its pending line lives here,
#: beside the early-years practice copy it belongs to). Each entry carries a
#: date and must go in the same change as the site line that names it.
SITE_LINE_PENDING = {
    "k2_spelling_step": "2026-12-10: Sound Time's spelling step (kindergarten to grade 2); "
                        "early-years copy held for owner sign-off",
}


def test_the_spelling_step_is_a_step_of_sound_time_not_a_new_area():
    from routers import k2_practice as routes
    from services.k2_practice import phonics as k2_phonics

    assert "spelling" not in ENABLED_AREAS
    assert all(routes._spelling_open(level) for level in ("K", "1", "2"))
    assert not routes._spelling_open("3") and not routes._spelling_open(None)
    assert k2_phonics.SPELLING_SUBJECT_AREA == "literacy"


@pytest.mark.parametrize("key", sorted(SITE_LINE_PENDING))
def test_a_pending_site_line_is_removed_once_a_page_names_it(key):
    """An exemption is temporary: it carries a date, and once a page names
    the spelling step this fails until the entry is deleted and the copy
    guards above cover it."""
    assert SITE_LINE_PENDING[key][:10].count("-") == 2, "the exemption carries no date"
    pages = [ROOT / "site" / "faq" / "index.html", ROOT / "site" / "homeschool" / "index.html",
             ROOT / "site" / "index.html", ROOT / "site" / "llms.txt"]
    for page in pages:
        text = page.read_text().lower()
        assert "spell some words" not in text and "spelling step" not in text, (
            f"{page} now names the spelling step; delete SITE_LINE_PENDING[{key!r}].")
