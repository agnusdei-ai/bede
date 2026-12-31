"""The owner-approved public wording about what a membership includes.

Messaging and a family portal are not part of 1.0, so no public page or sales
sheet may offer them, and the approved replacement sentences stay as written.
"""
import html
import re
from pathlib import Path

import pytest
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]

PAGES = sorted(
    [*ROOT.glob("site/**/*.html"), *ROOT.glob("site/**/*.txt"),
     *ROOT.glob("demo/public/*.html"), *ROOT.glob("docs/marketing/*.html")]
)
SHEETS = sorted(ROOT.glob("docs/marketing/*.pdf"))

NOT_OFFERED = ("locuto", "family portal", "co-op portal")

APPROVED = {
    "site/homeschool/index.html": [
        "One yearly membership for your household, for up to six children, with tutoring and parent tools.",
        "The Bede tutor and parent tools for planning and reviewing your children's work, for up to six children.",
    ],
    "site/faq/index.html": [
        "Parent tools Set each child's plan and see the work they've done.",
        "It has no notion of who is related to whom. Anyone with the parent sign-in can see every "
        "child's records, so each family should have its own Bede.",
    ],
    "demo/public/launch.html": [
        "Parent tools Where you set each child's plan and see what they actually finished.",
        "Bede Tutor Parent tools and oversight",
        "Every membership includes the Bede tutor and the parent tools for setting each child's plan "
        "and reviewing their work. One membership covers up to six children in your household, at one price.",
        "Bede doesn't run sports or clubs. Your family arranges those as you always have.",
        "These aren't part of Bede, and we don't run them.",
        "Can strangers reach my child?",
        "Bede has no feed, no directory and no messaging, so nobody can contact your child through it.",
    ],
}


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(text)).replace("\u00a0", " ").strip()


def _visible(source: str) -> str:
    return _flat(re.sub(r"<[^>]+>", " ", source))


def _offered(*texts: str) -> list[str]:
    lowered = " ".join(texts).lower()
    return [phrase for phrase in NOT_OFFERED if phrase in lowered]


@pytest.mark.parametrize("path", PAGES, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_public_page_offers_messaging_or_a_portal(path):
    source = path.read_text(encoding="utf-8")
    # Raw as well as visible: a meta description lives inside a tag.
    assert not _offered(_flat(source), _visible(source))


@pytest.mark.parametrize("path", SHEETS, ids=lambda p: p.name)
def test_no_sales_sheet_pdf_offers_messaging_or_a_portal(path):
    text = " ".join(page.extract_text() for page in PdfReader(path).pages)
    assert "Bede Tutor" in _flat(text), "the sheet's text could not be read"
    assert not _offered(_flat(text))


@pytest.mark.parametrize("page", APPROVED)
def test_the_approved_wording_is_on_the_page(page):
    visible = _visible((ROOT / page).read_text(encoding="utf-8"))
    for sentence in APPROVED[page]:
        assert sentence in visible, sentence


def test_ci_runs_this_guard_for_a_change_to_a_page_it_reads():
    workflow = (ROOT / ".github/workflows/test.yml").read_text(encoding="utf-8")
    pattern = re.search(r"grep -qE '\^\((.*)\)'", workflow).group(1).split("|")
    for needed in ("site/", "demo/public/launch\\.html", "docs/marketing/"):
        assert needed in pattern
