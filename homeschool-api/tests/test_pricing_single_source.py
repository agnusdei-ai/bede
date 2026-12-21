"""Every web page that states a price or a license term states the figure in
license-server/src/pricing.json, the one source (owner rule, 2026-12-20:
prices and licensing terms "should fetch from a single centralized repo
source").

The license server reads pricing.json directly. The website (site/), the
published demo pages (demo/public/), the marketing sheet (docs/marketing/) and
the operator bundle's pages (packaging/bundle/) are static HTML that cannot
read a file when a visitor opens them, so this test binds them to it instead:
change a figure in pricing.json and every page that still states the old one
fails here."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRICING = json.loads((ROOT / "license-server/src/pricing.json").read_text(encoding="utf-8"))
TERMS = PRICING["license_terms"]
PLANS = {p["id"]: p for p in PRICING["plans"]}
WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]

# Static pages a visitor or a school reads. Fixtures of old pages are not pages.
WEB_PAGES = sorted(
    p for pattern in ("site/**/*.html", "demo/public/**/*.html", "docs/marketing/*.html", "packaging/bundle/*.html")
    for p in ROOT.glob(pattern)
)


def dollars(cents: int) -> str:
    return f"${cents // 100:,}" if cents % 100 == 0 else f"${cents / 100:,.2f}"


def word(n: int) -> str:
    return WORDS[n] if 0 <= n < len(WORDS) else str(n)


def text(path: Path) -> str:
    """The page without comments, scripts or styles: what a reader sees."""
    raw = path.read_text(encoding="utf-8")
    raw = re.sub(r"<!--.*?-->|<script\b.*?</script>|<style\b.*?</style>", " ", raw, flags=re.S | re.I)
    return re.sub(r"<[^>]+>", " ", raw)


def priced_figures() -> set[str]:
    """Every dollar figure pricing.json gives a page a reason to print."""
    monthly, annual = PLANS["family_monthly"]["amount_cents"], PLANS["family_annual"]["amount_cents"]
    figures = {dollars(p["amount_cents"]) for p in PLANS.values()}
    figures |= {dollars(monthly * 12), dollars(monthly * 12 - annual)}
    # The marketing sheet's "divided by household size" table.
    figures |= {dollars(round(monthly / n)) for n in range(1, PLANS["family_monthly"]["children"] + 1)}
    return figures


# The operator bundle's business case is a calculator: its other dollar
# figures are a school's own inputs (hours, hardware, power), not Bede prices.
CALCULATOR = ROOT / "packaging/bundle/Valor-Executive-Business-Case.html"


def test_the_pages_exist():
    assert ROOT / "site/index.html" in WEB_PAGES and ROOT / "docs/marketing/membership-pricing.html" in WEB_PAGES


def test_every_price_on_a_page_comes_from_pricing_json():
    allowed = priced_figures()
    wrong = []
    for page in WEB_PAGES:
        if page == CALCULATOR:
            continue
        for figure in re.findall(r"\$\d[\d,]*(?:\.\d{2})?", text(page)):
            if figure not in allowed:
                wrong.append(f"{page.relative_to(ROOT)}: {figure}")
    assert not wrong, "prices not in license-server/src/pricing.json: " + ", ".join(wrong)


def test_the_household_cap_is_the_signed_one():
    cap = PLANS["family_annual"]["children"]
    assert cap == PLANS["family_monthly"]["children"] == TERMS["trial"]["children"]
    seen = 0
    for page in WEB_PAGES:
        for found in re.findall(r"\bup to (\w+) children\b", text(page), re.I):
            seen += 1
            assert found.lower() in (word(cap), str(cap)), f"{page.relative_to(ROOT)} says up to {found} children"
    assert seen, "no page states the household cap; the test has stopped looking at the right pages"


def test_the_trial_length_is_the_signed_one():
    days = TERMS["trial"]["days"]
    seen = 0
    for page in WEB_PAGES:
        body = text(page)
        for found in re.findall(r"\b(\d+) days at no charge\b|\b(\d+)-day (?:free )?trial\b", body):
            seen += 1
            n = int(next(x for x in found if x))
            assert n == days, f"{page.relative_to(ROOT)} names a {n}-day trial, pricing.json says {days}"
    assert seen, "no page states the trial length; the test has stopped looking at the right pages"


def test_the_coop_offer_matches_its_plan():
    coop = PLANS["coop_family"]
    sheet = text(ROOT / "docs/marketing/membership-pricing.html")
    assert coop["price_is_from"] and re.search(r"from\s+" + re.escape(dollars(coop["amount_cents"])) + r"\s*/family/month", sheet)
    assert f"{word(coop['minimum_units']).capitalize()}-family minimum" in sheet


def test_the_business_case_starts_from_the_founding_campus_price():
    founding = PLANS["school_location_founding"]["amount_cents"]
    page = CALCULATOR.read_text(encoding="utf-8")
    field = re.search(r'id="license"[^>]*\bvalue="(\d+)"', page)
    assert field and int(field.group(1)) * 100 == founding, "the calculator's monthly campus subscription is not pricing.json's founding-campus price"
    soft = re.search(r'id="soft">\$([\d,]+)<', page)
    assert soft and int(soft.group(1).replace(",", "")) * 100 == founding * 12, "the calculator's prefilled yearly software cost does not follow"


def test_the_api_campus_quote_uses_the_campus_plans():
    """core/campus_pricing.py ships in the API image, whose build context is
    homeschool-api/ alone, so it cannot open pricing.json at runtime; this
    holds its figures to the file instead."""
    from decimal import Decimal

    from core import campus_pricing

    assert campus_pricing.CAMPUS_LOCATION_MONTH_USD * 100 == Decimal(PLANS["school_location"]["amount_cents"])
    assert campus_pricing.INDIVIDUAL_LEARNER_MONTH_USD * 100 == Decimal(PLANS["school_learner"]["amount_cents"])
    assert PLANS["school_location"]["unit"] == "location" and PLANS["school_learner"]["unit"] == "learner"
    assert campus_pricing.BREAKEVEN_LEARNERS * PLANS["school_learner"]["amount_cents"] == PLANS["school_location"]["amount_cents"]
    assert campus_pricing.CAMPUS_LOCATION.unlimited_enrolled_learners is (PLANS["school_location"]["learner_scope"] == "unlimited_at_location")
    assert campus_pricing.CAMPUS_LOCATION.hardware_included is PLANS["school_location"]["hardware_included"]


def test_the_signed_campus_tier_matches_the_campus_terms():
    from core import licensing

    campus = TERMS["campus"]
    source = (ROOT / "homeschool-api/core/licensing.py").read_text(encoding="utf-8")
    assert f'"{campus["signed_tier"]}"' in source and f'"{campus["learner_scope"]}"' in source
    assert licensing is not None
