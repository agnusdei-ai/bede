"""
Catholic devotions: Marian prayers asked for intercession and a Christmas
novena to Jesus, quoted VERBATIM from public-domain books that were opened
and read, for a family that named a Catholic tradition and for no one else.

Same architecture as services/prayer_catalog.py: fixed, reviewed text that
Bede quotes and never composes. Every English text below was copied from one
of two Project Gutenberg editions (the file lists which, per entry) and
compared with it; nothing here was written from memory. The Hail Mary and the
Memorare are NOT repeated: they already live in prayer_catalog.py (English and
Spanish) and are looked up from there by title, so there is one copy of each.

What is deliberately NOT here, so nobody assumes it was forgotten:
  * Spanish text for the Salve Regina, the Sub tuum, the Angelus and the
    Christmas novena. No public-domain Spanish source could be opened in this
    build, and devotional wording is not written from model memory. A Spanish
    session gets the verified Spanish Hail Mary and Memorare instead, and the
    note says plainly that the other prayers are for the family's own book.
  * A Sacred Heart novena, a Holy Name novena and a Divine Mercy novena: no
    novena text for any of them could be opened from a source with a reuse
    basis. The Sacred Heart and Holy Name are included as litanies (below),
    which is what the one source opened contains. Divine Mercy: provisional,
    nothing included; the texts known to the author are from a 20th-century
    publisher and no rights statement for them was opened.
  * Spanish text for any of the new prayers or litanies (see above). The one
    Spanish text found on a reachable site (es.wikisource, Salve Regina) is
    offered under CC BY-SA 4.0 with no author or date given; whether that
    licence suits this repository was not decided here, so it is not used.

Never a measure of a child. There is no counter, no stored "day 3 of 9", no
tool and no ledger row: a novena's day comes from the calendar date the
child's own device sent, and Bede only ever invites. See CLAUDE.md's
"Never measure, score, or quantify a child's spiritual engagement".

Sources (both Project Gutenberg, public domain):
  LINGS  Albert A. Lings, "Our Monthly Devotions" (Benziger Brothers, 1899),
         eBook #50739 - Salve Regina, the anthem "We fly to thy patronage"
         (the Sub tuum praesidium), and the Novena in Preparation for
         Christmas, which the book says "is begun on the sixteenth day of the
         month" (December).
  The three litanies (Holy Name of Jesus, Blessed Virgin, Sacred Heart) are
         from LINGS too, in services/devotions_litanies.py, each offered only
         in the month the book itself files it under (January, May, June).
  GAHAN  William Gahan, "The Complete Manual of Catholic Piety" (Dublin,
         1844), eBook #62988 - the Angelus Domini, and the Rosary's decade
         structure and the titles of its fifteen mysteries.
"""
from datetime import date, timedelta
from typing import Optional

from services import prayer_catalog
from services.devotions_litanies import LITANIES, NOVENAS
from services import devotions_holy_face as holy_face

LINGS = "Albert A. Lings, Our Monthly Devotions (Benziger, 1899), Project Gutenberg #50739"
GAHAN = "William Gahan, The Complete Manual of Catholic Piety (1844), Project Gutenberg #62988"


#: One attribution record per bundled text, carried in the data itself so it
#: ships in the image, and mirrored in third_party/CATHOLIC_DEVOTIONS_SOURCES.md
#: (the notices file that ships with the application and the operator bundle).
#: ``notice`` is any attribution a licence requires, verbatim; "none required"
#: when the basis is public-domain status and nothing is required. Nothing here
#: claims a permission was granted: every entry is a public-domain basis.
ATTRIBUTION_FIELDS = ("title", "author", "edition", "publisher", "url", "section", "basis", "notice")
_GUTENBERG_LINGS = "https://www.gutenberg.org/ebooks/50739"
_GUTENBERG_GAHAN = "https://www.gutenberg.org/ebooks/62988"
_LINGS_COMMON = {
    "author": "Albert A. Lings",
    "edition": "Our Monthly Devotions, 1899",
    "publisher": "Benziger Brothers, New York",
    "url": _GUTENBERG_LINGS,
    "basis": "Public domain in the United States: published 1899, before 1931. Opened and compared in full.",
    "notice": "none required",
}
_LASANCE_COMMON = {
    "author": "F. X. Lasance",
    "edition": "Prayer-Book for Religious, 1904 (imprimatur John M. Farley, 16 May 1904)",
    "publisher": "Benziger Brothers, New York",
    "url": "https://archive.org/details/prayerbookreligi00lasauoft",
    "basis": ("Public domain in the United States: published 1904, before 1931. Opened and compared against a "
              "second independent scan (archive.org prayerbookforrel00lasa)."),
    "notice": "none required",
}
ATTRIBUTIONS: dict = {
    "salve_regina": {**_LINGS_COMMON, "title": "Salve Regina (Hail, Holy Queen)",
                     "section": "Our Monthly Devotions, Salve Regina"},
    "sub_tuum": {**_LINGS_COMMON, "title": "We fly to thy patronage (Sub tuum praesidium)",
                 "section": "Our Monthly Devotions, the anthem 'We fly to thy patronage'"},
    "christmas_novena": {**_LINGS_COMMON, "title": "Novena in Preparation for Christmas",
                         "section": "Our Monthly Devotions, Novena in Preparation for Christmas"},
    "angelus": {
        "title": "The Angelus Domini", "author": "William Gahan",
        "edition": "The Complete Manual of Catholic Piety, Dublin, 1844",
        "publisher": "Dublin (as printed in the 1844 edition)", "url": _GUTENBERG_GAHAN,
        "section": "The Complete Manual of Catholic Piety, the Angelus Domini",
        "basis": "Public domain: published 1844. Opened and compared in full.", "notice": "none required",
    },
    "loreto": {**_LINGS_COMMON, "title": "Litany of the Blessed Virgin (Litany of Loreto)",
               "section": "Our Monthly Devotions, Litany of the Blessed Virgin (May)"},
    "holy_name": {**_LINGS_COMMON, "title": "Litany of the Holy Name of Jesus",
                  "section": "Our Monthly Devotions, Litany of the Holy Name of Jesus (January)"},
    "sacred_heart": {**_LINGS_COMMON, "title": "Litany of the Sacred Heart of Jesus",
                     "section": "Our Monthly Devotions, Litany of the Sacred Heart (June)"},
    "sacred_heart_novena": {**_LASANCE_COMMON, "title": "A Favorite Novena to the Sacred Heart of Jesus",
                            "section": "Prayer-Book for Religious, printed p. 670"},
    "holy_name_novena": {**_LASANCE_COMMON, "title": "Novena to the Holy Name of Jesus",
                         "section": "Prayer-Book for Religious, 'A Little Book of Novenas', printed p. 1005"},
    "holy_face_novena": {
        "title": "Novena to the Holy Face", "author": "Rev. Abbe P. Janvier, translated by Mrs. A.-R. Bennett",
        "edition": "Manual of the Archconfraternity of the Holy Face, 1887 (approbation of the Archbishop of Tours, "
                   "15 April 1886)",
        "publisher": "The Oratory of the Holy Face, Tours",
        "url": "https://archive.org/details/manualofthe-archconfraternityofthe-holy-face",
        "section": "Novena to the Holy Face (a series of meditations), pp. 108-142: opening words, each day's act, "
                   "virtue and spiritual bouquet, the ejaculations and the prayer",
        "basis": ("Public domain in the United States: published 1887, before 1931. OCR read in full and compared "
                  "with a second, independent copy (martinians.org); see services/devotions_holy_face.py."),
        "notice": "none required",
    },
    "night_prayer": {
        "title": "Night Prayer (from Prayers for Night)", "author": "William Gahan",
        "edition": "The Complete Manual of Catholic Piety, Dublin, 1844",
        "publisher": "James Duffy, Dublin", "url": _GUTENBERG_GAHAN,
        "section": ("Prayers for Night, printed pp. 40 and 47-48: the opening words, the evening hymn, the prayer "
                    "before rest, the blessing of the house, the closing words, and the words for one who wakes"),
        "basis": "Public domain: published 1844. Opened and compared in full; see services/devotions_evening.py.",
        "notice": "none required",
    },
    "evening_examination": {
        "title": "The Nightly Examination of Conscience (from Prayers for Night)", "author": "William Gahan",
        "edition": "The Complete Manual of Catholic Piety, Dublin, 1844",
        "publisher": "James Duffy, Dublin", "url": _GUTENBERG_GAHAN,
        "section": ("Prayers for Night, printed pp. 39-44: the method, each step's opening words, the short "
                    "prayers of adoration, thanksgiving and purpose of amendment, and the thanksgiving ejaculation"),
        "basis": "Public domain: published 1844. Opened and compared in full; see services/devotions_evening.py.",
        "notice": "none required",
    },
    "guardian_angel": {**_LINGS_COMMON, "title": "Prayer to the Guardian Angel (O angel of God, my guardian dear)",
                       "section": "Our Monthly Devotions, October, The Angels, First Day, Prayer"},
}

#: Bundled texts that are served only on request (owner, 2026-12-13): no unasked
#: invitation or calendar window. Their records are in ATTRIBUTIONS like the rest.
#: The evening prayers (owner, 2026-12-14) are in services/devotions_evening.py.
ON_REQUEST_ONLY = ("holy_face_novena", "night_prayer", "evening_examination", "guardian_angel")

#: English only, verbatim. Hyphens normalised from the source's U+2010.
DEVOTIONS: dict = {
    "salve_regina": {
        "title": "Salve Regina (Hail, Holy Queen)",
        "source": LINGS,
        "text_en": (
            "Hail, holy Queen, Mother of mercy, our life, our sweetness, and our hope. To thee do we cry, "
            "poor banished children of Eve; to thee do we send up our sighs, mourning and weeping in this "
            "valley of tears. Turn, then, most gracious advocate, thine eye of mercy towards us, and after "
            "this our exile, show unto us the blessed fruit of thy womb, Jesus; O clement, O pious, O sweet "
            "Virgin Mary.\n"
            "V. Pray for us, O holy Mother of God.\n"
            "R. That we may be made worthy of the promises of Christ."
        ),
    },
    "sub_tuum": {
        "title": "We fly to thy patronage (Sub tuum praesidium)",
        "source": LINGS,
        "text_en": (
            "We fly to thy patronage, O holy Mother of God! Despise not our petitions in our necessities, "
            "but deliver us from all dangers, O ever glorious and Blessed Virgin."
        ),
    },
    "angelus": {
        "title": "The Angelus Domini",
        "source": GAHAN,
        "text_en": (
            "1. The Angel of the Lord declared unto Mary: and she conceived of the Holy Ghost. "
            "(Then the Hail Mary.)\n"
            "2. Behold the handmaid of the Lord: May it be done unto me according to thy word. "
            "(Then the Hail Mary.)\n"
            "3. And the word was made Flesh: And dwelt among us. (Then the Hail Mary.)\n"
            "Let us pray. Pour forth, we beseech thee, O Lord, thy grace into our hearts, that we, to whom "
            "the incarnation of Christ thy Son was made known by the message of an angel, may, by his "
            "passion and cross, be brought to the glory of his resurrection: through the same Christ our "
            "Lord. Amen."
        ),
    },
    "christmas_novena": {
        "title": "Novena in Preparation for Christmas",
        "source": LINGS,
        "text_en": (
            "1. Eternal Father, I offer to Thy honor and glory, and for my own salvation, and for the "
            "salvation of all the world, the mystery of the birth of our divine Saviour. "
            "Glory be to the Father, etc.\n"
            "2. Eternal Father, I offer to Thy honor and glory, and for my eternal salvation, the sufferings "
            "of the most holy Virgin and of St. Joseph in that long and weary journey from Nazareth to "
            "Bethlehem; I offer Thee their anxiety of heart when they found no place wherein to shelter "
            "themselves, when the Saviour of the world was to be born. Glory be to the Father, etc.\n"
            "3. Eternal Father, I offer to Thy honor and glory, and for my eternal salvation, the stable "
            "where Jesus was born, the hard straw which served Him for a bed, the cold He suffered, the "
            "swaddling-clothes which bound Him, the tears He shed, and His tender infant cries. "
            "Glory be to the Father, etc.\n"
            "4. Eternal Father, I offer to Thy honor and glory, and for my eternal salvation, the pain which "
            "the holy Child Jesus felt in His tender infant body when He submitted it to the keen knife of "
            "circumcision; I offer Thee that precious blood which then first He shed for the salvation of "
            "the whole race of man. Glory be to the Father, etc.\n"
            "5. Eternal Father, I offer to Thy honor and glory, and for my eternal salvation, the humility, "
            "mortification, patience, charity, all the virtues of the Child Jesus; and I thank Thee, and I "
            "love Thee, and I bless Thee without end, for this ineffable mystery of the incarnation of the "
            "divine Word. Glory be to the Father, etc.\n"
            "V. The Word was made flesh.\n"
            "R. And dwelt among us.\n"
            "Let us pray. O God, Whose only-begotten Son was made manifest to us in the substance of our "
            "flesh; grant, we beseech Thee, that through Him our souls may be inwardly renewed, Whom our "
            "eyes have seen externally like unto ourselves; Who livest and reignest with Thee forever and "
            "ever. Amen."
        ),
    },
}

#: Spanish texts that have been DELIVERED and REVIEWED, each with its record.
#: Empty: nothing Spanish is bundled for these prayers. To add one, a professional
#: native-speaker translator delivers it under docs/translation/SPANISH_DEVOTIONS_BRIEF.md
#: and the entry is {key: {"text": ..., "record": {translator, credentials,
#: reviewer, date, rights}}}; an entry with an incomplete record is never served
#: (tests/test_catholic_devotions.py). Never fill this from model or self translation.
SPANISH_DEVOTIONS: dict = {}

#: The two Divine Mercy deliverables, kept separate: the Chaplet and the "Divine Mercy
#: Novena — daily intentions with the Chaplet". Both are populated below, each with its
#: documented basis (docs/CONTENT_CONTRIBUTING.md 6b, docs/DECISIONS.md entry 61). An entry is
#: served only when its key is one of DIVINE_MERCY_KEYS, it has text, and it carries EITHER a
#: complete basis record with every ATTRIBUTION_FIELDS entry (a documented public-domain,
#: licence or Bede's-own-words basis) OR a complete permission record {grantor, date, scope,
#: reference} (a grant that exists). An incomplete record is never served, and nothing here
#: says a permission was granted.
DIVINE_MERCY_KEYS = ("divine_mercy_chaplet", "divine_mercy_novena")
#: The exact labels shown or recorded for the two deliverables. The novena is never called a
#: reproduction of the Diary's daily prayers or of Jesus' words to St. Faustina.
DIVINE_MERCY_LABELS = {
    "divine_mercy_chaplet": "Divine Mercy Chaplet",
    "divine_mercy_novena": "Divine Mercy Novena \u2014 daily intentions with the Chaplet",
}

#: The Chaplet, from ONE edition: the leaflet "Jesus Christ King of Mercy" (imprimatur
#: 24 September 1958, Aloysius J. Willinger, Bishop of Monterey-Fresno; distributed free
#: from the Apostolate of Christian Action, Fresno), Internet Archive
#: jesus-christ-king-of-mercy-1958. Copied from its two OCR text layers (the DjVu text and
#: the PDF's text layer), which agree except where listed in docs/CONTENT_CONTRIBUTING.md
#: 6b; page images were not viewable. Corrections: "ond" read "and" (both layers, twice);
#: "(10. times)" read "(10 times)"; ". .." spacing normalised to ". . ."; curly quotes made
#: straight; a line-end hyphen joined. Wording is the edition's own, including its
#: "and on the world" closing.
_CHAPLET_1958 = (
    "CHAPLET OF MERCY\n"
    "(To be said using the Rosary beads)\n"
    "Our Father . . . Hail Mary . . . The Creed\n"
    "On the large beads:\n"
    '"Eternal Father, I offer Thee the Body and Blood, Soul and Divinity of Thy Most Beloved Son, '
    'and Our Lord and Saviour, Jesus Christ, in atonement for our sins and the sins of the whole world."\n'
    "On the small beads: (10 times)\n"
    '"Through the most sorrowful passion of Jesus, have mercy on us and on the whole world."\n'
    "Repeated for every decade of the Rosary.\n"
    'In conclusion, say: "Holy God, Holy Omnipotent, Holy Immortal, have mercy on us and on the world." (3 times)'
)
ATTRIBUTIONS["divine_mercy_chaplet"] = {
    "title": "Chaplet of Mercy (from the leaflet \"Jesus Christ King of Mercy\")",
    "author": "Not named; issued for the Apostolate of Christian Action (translator not identified)",
    "edition": "Leaflet, imprimatur 24 September 1958 (Aloysius J. Willinger, C.Ss.R., Bishop of Monterey-Fresno)",
    "publisher": ("Apostolate of Christian Action, P. O. Box 24, Fresno 7, California (the address printed for "
                  "free copies; the archive item's metadata names the Diocese of Monterey-Fresno)"),
    "url": "https://archive.org/details/jesus-christ-king-of-mercy-1958",
    "section": "The leaflet's \"CHAPLET OF MERCY\" text (the \"A PRAYER FOR SOULS\" above it is not used)",
    "basis": ("Treated as public domain in the United States on a reasonable documented basis, not a certainty: a US leaflet of 1958 distributed as free copies, "
              "with no copyright notice in either OCR text layer of the scan, and no entry in the Catalog of "
              "Copyright Entries Books and Pamphlets for July-December 1958. Underlying work: a translation of "
              "prayer text St. Faustina recorded in Polish in 1935 and first printed in Krakow in 1937."),
    "notice": "none required; no copyright notice appears in the scanned text",
}
#: The nine intentions of the Divine Mercy Novena, each named in Bede's own words as the
#: devotion's subject matter. Checked against two independent opened sources that list
#: them (thedivinemercy.org/message/devotions/novena and
#: saint-faustina.org/novena-to-the-divine-mercy/, both opened in this research pass); the USCCB page
#: (usccb.org/prolife/divine-mercy-sunday) confirms there are nine and the calendar (Good
#: Friday to the Saturday before Divine Mercy Sunday) but does not list them. None of the
#: Diary's own daily prayers or the words given to St. Faustina is included or paraphrased.
_NOVENA_INTENTIONS = (
    "all mankind, especially sinners",
    "priests and religious",
    "devout and faithful souls",
    "those who do not believe in God and those who do not yet know Jesus",
    "those who have separated themselves from the Church",
    "the meek and humble, and little children",
    "those who especially honor and trust God's mercy",
    "the souls in purgatory",
    "souls who have grown lukewarm",
)
ATTRIBUTIONS["divine_mercy_novena"] = {
    "title": DIVINE_MERCY_LABELS["divine_mercy_novena"],
    "author": "Intentions in Bede's own words; Chaplet text from the 1958 leaflet (translator not identified)",
    "edition": "Novena structure (intentions named in Bede's words) + 1958 Chaplet text; the Diary's own daily prayers are not included",
    "publisher": ("Intentions checked against thedivinemercy.org (Marian Fathers) and saint-faustina.org (Congregation of "
                  "the Sisters of Our Lady of Mercy), and the USCCB page for the count and calendar; Chaplet: Apostolate "
                  "of Christian Action, Fresno, 1958"),
    "url": "https://www.thedivinemercy.org/message/devotions/novena",
    "section": ("Nine intentions: thedivinemercy.org/message/devotions/novena and saint-faustina.org/novena-to-the-divine-mercy/; "
                "calendar: usccb.org/prolife/divine-mercy-sunday; Chaplet: archive.org/details/jesus-christ-king-of-mercy-1958"),
    "basis": ("The intentions are the devotion's subject matter, stated plainly in Bede's own words and not copied from any "
              "edition; the Chaplet part rests on the 1958 edition's documented basis recorded for divine_mercy_chaplet. "
              "This is NOT the Diary's novena wording and must not be presented as it."),
    "notice": "none required; no wording of the Diary's translation is used",
}


def _divine_mercy_novena_text(day: Optional[int]) -> str:
    """One day's part: the intention in Bede's words, then the bundled Chaplet."""
    if day is None:
        return "\n\n".join(f"Day {i}: for {t}" for i, t in enumerate(_NOVENA_INTENTIONS, 1)) + "\n\n" + _CHAPLET_1958
    return f"Day {day}: for {_NOVENA_INTENTIONS[day - 1]}\n\n{_CHAPLET_1958}"


DIVINE_MERCY: dict = {
    "divine_mercy_chaplet": {"text": _CHAPLET_1958, "basis": ATTRIBUTIONS["divine_mercy_chaplet"]},
    "divine_mercy_novena": {"text": _divine_mercy_novena_text(None), "basis": ATTRIBUTIONS["divine_mercy_novena"],
                            "structured": True},
}

PERMISSION_FIELDS = ("grantor", "date", "scope", "reference")


def _permitted(entry: object) -> bool:
    perm = entry.get("permission") if isinstance(entry, dict) else None
    return bool(isinstance(entry, dict) and (entry.get("text") or "").strip() and isinstance(perm, dict)
                and all(str(perm.get(f) or "").strip() for f in PERMISSION_FIELDS))


def _has_basis(entry: object) -> bool:
    rec = entry.get("basis") if isinstance(entry, dict) else None
    return bool(isinstance(entry, dict) and (entry.get("text") or "").strip() and isinstance(rec, dict)
                and all(str(rec.get(f) or "").strip() for f in ATTRIBUTION_FIELDS))


def _cleared_divine_mercy() -> dict:
    """The Divine Mercy entries that may be served: a known key and a complete record."""
    return {k: v for k, v in DIVINE_MERCY.items() if k in DIVINE_MERCY_KEYS and (_permitted(v) or _has_basis(v))}


#: Spanish for the two Divine Mercy deliverables: a translation into devotional Mexican
#: Spanish of the 1958 English Chaplet text above (which has a documented basis) and of the
#: nine intentions (Bede's own words), made by an AI agent at the owner's direction and NOT
#: copied from, or checked against, any published Spanish Chaplet or the Marian Spanish
#: Diary. Register: the second person singular to God ("te ofrezco", "tu amadisimo Hijo"),
#: matching the catalog's Spanish Padre nuestro and daily prayers (the Memorare alone keeps
#: its traditional "vuestra"). The leaflet only NAMES the Padre Nuestro, Ave Maria and Credo;
#: their texts are the catalog's existing Spanish ones. An entry is served only when its
#: record is complete. The owner reviewed the Spanish line by line and confirmed it with no
#: wording changes (2026-12-13 UTC), recorded in `reviewer`; blank that field and the entry is
#: not served. A Spanish session is never given English text.
_CORONILLA_ES = (
    "CORONILLA DE LA MISERICORDIA\n"
    "(Se reza con las cuentas del Rosario)\n"
    "Padre Nuestro . . . Ave Mar\u00eda . . . El Credo\n"
    "En las cuentas grandes:\n"
    "\u00abPadre Eterno, te ofrezco el Cuerpo y la Sangre, el Alma y la Divinidad de tu amad\u00edsimo Hijo, "
    "nuestro Se\u00f1or y Salvador Jesucristo, en expiaci\u00f3n de nuestros pecados y de los pecados del mundo entero.\u00bb\n"
    "En las cuentas peque\u00f1as: (10 veces)\n"
    "\u00abPor su dolorosa\u00edsima pasi\u00f3n, ten misericordia de nosotros y del mundo entero.\u00bb\n"
    "Se repite en cada decena del Rosario.\n"
    "Para concluir, se dice: \u00abSanto Dios, Santo Omnipotente, Santo Inmortal, ten misericordia de nosotros y del mundo.\u00bb (3 veces)"
)
_NOVENA_INTENCIONES_ES = (
    "toda la humanidad, en especial los pecadores",
    "los sacerdotes y los religiosos",
    "las almas devotas y fieles",
    "quienes no creen en Dios y quienes a\u00fan no conocen a Jes\u00fas",
    "quienes se han apartado de la Iglesia",
    "los mansos y humildes, y los ni\u00f1os peque\u00f1os",
    "quienes honran y conf\u00edan de manera especial en la misericordia de Dios",
    "las almas del purgatorio",
    "las almas que se han vuelto tibias",
)
_ES_RECORD = {
    "translator": "Bede (AI translation, owner-directed, 2026-12-13 UTC)",
    "credentials": "AI agent; no human credentials. Reviewed and confirmed by the owner.",
    "reviewer": ("Owner review (Agnus Dei Technologies), confirmed 2026-12-13 UTC, of "
                 "docs/translation/DIVINE_MERCY_ES_FOR_REVIEW.md at 9903badd"),  # blank means not served
    "date": "2026-12-13",
    "rights": ("Translation, made for Bede, of a text with an established basis (the 1958 English Chaplet recorded for "
               "divine_mercy_chaplet); source: that English text; the intentions are Bede's own words; no third-party "
               "Spanish text copied."),
}
DIVINE_MERCY_ES: dict = {
    "divine_mercy_chaplet": {"text": _CORONILLA_ES, "record": dict(_ES_RECORD)},
    "divine_mercy_novena": {"intentions": list(_NOVENA_INTENCIONES_ES), "record": dict(_ES_RECORD)},
}
DIVINE_MERCY_LABELS_ES = {
    "divine_mercy_chaplet": "Coronilla de la Divina Misericordia",
    "divine_mercy_novena": "Novena de la Divina Misericordia \u2014 intenciones diarias con la Coronilla",
}


def _es_complete(entry: dict) -> bool:
    rec, basis = entry.get("record"), entry.get("basis")
    return bool((isinstance(rec, dict) and all(str(rec.get(f) or "").strip() for f in SPANISH_RECORD_FIELDS))
                or (isinstance(basis, dict) and all(str(basis.get(f) or "").strip() for f in ATTRIBUTION_FIELDS)))


def _es_credit(entry: dict) -> str:
    rec = entry.get("record")
    if isinstance(rec, dict) and all(str(rec.get(f) or "").strip() for f in SPANISH_RECORD_FIELDS):
        return f"traducci\u00f3n de {rec['translator']}, revisada por {rec['reviewer']}, {rec['date']}"
    basis = entry["basis"]
    return f"{basis['title']}, {basis['author']}, {basis['edition']}, {basis['url']}"


def _es_chaplet_entry() -> Optional[dict]:
    e = DIVINE_MERCY_ES.get("divine_mercy_chaplet")
    return e if isinstance(e, dict) and (e.get("text") or "").strip() and _es_complete(e) else None


def _es_novena_entry() -> Optional[dict]:
    e = DIVINE_MERCY_ES.get("divine_mercy_novena")
    ints = e.get("intentions") if isinstance(e, dict) else None
    ok = isinstance(ints, (list, tuple)) and len(ints) == 9 and all(str(i).strip() for i in ints)
    return e if ok and _es_complete(e) and _es_chaplet_entry() else None


def _divine_mercy_offers(locale: str, today: Optional[date]) -> list:
    """[(key, entry, day)] the cleared Divine Mercy entries that may be offered now, in the
    session's own language only: Spanish entries only in a Spanish session, English entries
    never in one. The Chaplet whenever the family is offered devotions, the Novena only
    inside its nine days (day 1-9, else not at all)."""
    out = []
    if locale == "es":
        chaplet, novena = _es_chaplet_entry(), _es_novena_entry()
        if chaplet:
            out.append(("divine_mercy_chaplet", {"label": DIVINE_MERCY_LABELS_ES["divine_mercy_chaplet"],
                        "credit": _es_credit(chaplet), "body": chaplet["text"]}, None))
        day = divine_mercy_novena_day(today)
        if novena and day is not None:
            body = f"D\u00eda {day}: por {novena['intentions'][day - 1]}\n\n{chaplet['text']}"
            out.append(("divine_mercy_novena", {"label": DIVINE_MERCY_LABELS_ES["divine_mercy_novena"],
                        "credit": _es_credit(novena), "body": body, "structured": True}, day))
        return out
    for key, entry in _cleared_divine_mercy().items():
        if key == "divine_mercy_novena":
            day = divine_mercy_novena_day(today)
            if day is None:
                continue
            if entry.get("structured") and "divine_mercy_chaplet" not in _cleared_divine_mercy():
                continue  # the structured novena is its intention plus the Chaplet; no Chaplet, no novena
            out.append((key, entry, day))
        else:
            out.append((key, entry, None))
    return out


def _divine_mercy_credit(entry: dict) -> str:
    if _permitted(entry):
        perm = entry["permission"]
        return f"used with permission: {perm['grantor']}, {perm['reference']}"
    rec = entry["basis"]
    return f"{rec['title']}, {rec['author']}, {rec['edition']}, {rec['publisher']}, {rec['url']}"


SPANISH_RECORD_FIELDS = ("translator", "credentials", "reviewer", "date", "rights")


def _spanish_entry_complete(entry: object) -> bool:
    rec = entry.get("record") if isinstance(entry, dict) else None
    return bool(isinstance(entry, dict) and (entry.get("text") or "").strip() and isinstance(rec, dict)
                and all(str(rec.get(f) or "").strip() for f in SPANISH_RECORD_FIELDS))


#: Sources looked at for further prayers and NOT bundled: a reference list only
#: (title, publisher, URL), with no prayer text and no wording from them used
#: anywhere. Three things are kept apart for each: the source is what it says it
#: is, the transcription is accurate, and reuse is permitted. Here only the third is recorded, as exactly one of
#: "established basis", "permission required" or "unresolved"; the full table
#: with each source's own rights wording quoted is docs/CONTENT_CONTRIBUTING.md
#: 6b. Nothing below has "established basis", so nothing below is bundled.
REFERENCE_STATUSES = ("established basis", "permission required", "unresolved")
REFERENCES = (
    {"prayer": "Sub tuum, Angelus, Salve Regina, Memorare, Hail Mary (Spanish)", "language": "es",
     "title": "Compendio del Catecismo de la Iglesia Católica, Apéndice: Oraciones comunes",
     "publisher": "Libreria Editrice Vaticana / Holy See",
     "url": "https://www.vatican.va/archive/compendium_ccc/documents/archive_2005_compendium-ccc_sp.html",
     "reuse": "permission required"},
    {"prayer": "Prayers of the Rosary; Mysteries (English)", "language": "en",
     "title": "Prayers of the Rosary; How to Pray the Rosary",
     "publisher": "United States Conference of Catholic Bishops",
     "url": "https://www.usccb.org/prayer-and-worship/prayers-and-devotions/rosaries/prayers-of-the-rosary",
     "reuse": "unresolved"},
    {"prayer": "Catholic Prayers (general collection, English)", "language": "en",
     "title": "Catholic Prayers, Jesuit Resource", "publisher": "Xavier University",
     "url": "https://www.xavier.edu/jesuitresource/online-resources/prayer-index/catholic-prayers",
     "reuse": "unresolved"},
    {"prayer": "Novena to the Sacred Heart (English)", "language": "en",
     "title": "Novena to the Sacred Heart", "publisher": "My Catholic Life! Inc.",
     "url": "https://mycatholic.life/catholic-prayers/novena-to-the-sacred-heart/",
     "reuse": "permission required"},
    {"prayer": "Novena to the Holy Name (English)", "language": "en",
     "title": "Novena to the Holy Name", "publisher": "Ascension Publishing, LLC",
     "url": "https://ascensionpress.com/pages/novena-to-the-holy-name",
     "reuse": "permission required"},
    {"prayer": "Divine Mercy Chaplet and Novena (English)", "language": "en",
     "title": "Copyright & Permissions Guidelines", "publisher": "Marian Fathers of the Immaculate Conception",
     "url": "https://marian.org/house/copyright",
     "reuse": "permission required"},
)

#: The Christmas novena's fixed window, from LINGS: begun on the sixteenth of
#: December, nine days, ending on the 24th.
CHRISTMAS_NOVENA_FIRST = (12, 16)
CHRISTMAS_NOVENA_LAST = (12, 24)

#: Guidance in our own words (not quoted prayer text) about the Rosary. The
#: structure and mystery titles are from GAHAN; that book calls the second set
#: "Dolorous", the Church now says "Sorrowful".
ROSARY_GUIDE = (
    "The Rosary is prayed in decades: one Our Father, ten Hail Marys, then the Glory Be, while thinking "
    "about one mystery from the life of Jesus and Mary. Five mysteries make one set. Joyful: the "
    "Annunciation, the Visitation, the Birth of Jesus in Bethlehem, the Presentation in the Temple, the "
    "Finding of the Child Jesus in the Temple. Sorrowful: the Agony in the Garden, the Scourging at the "
    "Pillar, the Crowning with Thorns, the Carrying of the Cross, the Crucifixion. Glorious: the "
    "Resurrection, the Ascension, the Coming of the Holy Spirit, the Assumption of Mary, the Coronation "
    "of Mary in heaven. Pope John Paul II added a fourth set in 2002, the Luminous Mysteries (Rosarium "
    "Virginis Mariae, 21, opened at vatican.va): Jesus' Baptism in the Jordan, the wedding at Cana, his "
    "proclamation of the Kingdom of God with the call to conversion, the Transfiguration, and the "
    "institution of the Eucharist. Say these in your own words only. You have no verified wording for the "
    "Apostles' Creed that opens a Rosary; the Hail, Holy Queen that closes it is given exactly where your "
    "instructions include its text, and otherwise the family's own prayer book has it."
)

LASANCE = ("F. X. Lasance, Prayer-Book for Religious (Benziger Brothers, 1904), "
           "Internet Archive prayerbookreligi00lasauoft")
NOVENA_TITLES = {
    "sacred_heart_novena": "Favorite Novena to the Sacred Heart of Jesus",
    "holy_name_novena": "Novena to the Holy Name of Jesus",
}


def _easter(year: int) -> date:
    """Western Easter (anonymous Gregorian algorithm), from the year alone."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def sacred_heart_novena_day(today: Optional[date]) -> Optional[int]:
    """1-9: the nine days ending the day before the Sacred Heart, which the book
    gives as the Friday after the octave of Corpus Christi (Easter + 68 days)."""
    if today is None:
        return None
    feast = _easter(today.year) + timedelta(days=68)
    day = (today - (feast - timedelta(days=9))).days + 1
    return day if 1 <= day <= 9 else None


def holy_name_novena_day(today: Optional[date]) -> Optional[int]:
    """1-9: December 25 to January 2, the nine days before January 3, the Holy
    Name's date in today's calendar. (The 1904 book keeps the feast on the second
    Sunday after Epiphany and names no window; this window is Bede's own choice.)"""
    if today is None:
        return None
    if today.month == 12 and today.day >= 25:
        return today.day - 24
    if today.month == 1 and today.day <= 2:
        return 7 + today.day
    return None


def divine_mercy_novena_day(today: Optional[date]) -> Optional[int]:
    """1-9: Good Friday (Easter - 2) through the Saturday before Divine Mercy Sunday
    (Easter + 6), the nine days the Divine Mercy Novena is prayed before the Feast of
    Mercy. Computed from the date the child's own device sent, like the Sacred Heart window."""
    if today is None:
        return None
    day = (today - (_easter(today.year) - timedelta(days=2))).days + 1
    return day if 1 <= day <= 9 else None


def novenas_today(today: Optional[date]) -> list:
    """[(key, day)] for the novenas whose window includes today."""
    out = []
    for key, fn in (("sacred_heart_novena", sacred_heart_novena_day), ("holy_name_novena", holy_name_novena_day)):
        day = fn(today)
        if day is not None:
            out.append((key, day))
    return out


#: The month the Lings book files each litany under (its January "Holy
#: Infancy", May "The Blessed Virgin Mary" and June "The Sacred Heart"
#: chapters). The calendar date alone decides; nothing is tracked.
LITANY_MONTHS = {1: "holy_name", 5: "loreto", 6: "sacred_heart"}
LITANY_TITLES = {
    "holy_name": "Litany of the Holy Name of Jesus",
    "loreto": "Litany of the Blessed Virgin (the Litany of Loreto)",
    "sacred_heart": "Litany of the Sacred Heart of Jesus",
}

_UNCLEAR = ("non-catholic", "non catholic", "not catholic", "ex-catholic", "former", "lapsed", "orthodox")


def is_catholic(tradition: Optional[str]) -> bool:
    """True only for a tradition the family named as Catholic (the dropdown's
    "Catholic", or free text such as "Roman Catholic"). Anything blank,
    other or ambiguous is not."""
    t = (tradition or "").strip().lower()
    return "catholic" in t and not any(m in t for m in _UNCLEAR)


def novena_day(today: Optional[date]) -> Optional[int]:
    """1-9 inside the Christmas novena's window, from the calendar date alone."""
    if today is None or (today.month, today.day) < CHRISTMAS_NOVENA_FIRST \
            or (today.month, today.day) > CHRISTMAS_NOVENA_LAST:
        return None
    return today.day - CHRISTMAS_NOVENA_FIRST[1] + 1


def slot_for(local_hour: Optional[int], time_of_day: Optional[str]) -> Optional[str]:
    """The time-of-day slot, from the CHILD's device clock only. The Angelus
    is traditionally prayed at about 6, 12 and 18 o'clock."""
    if local_hour is not None:
        if local_hour in (6, 12, 18):
            return "angelus"
        if 5 <= local_hour < 12:
            return "morning"
        if 12 < local_hour < 18:
            return "afternoon"
        return "evening"
    return time_of_day if time_of_day in ("morning", "afternoon", "evening") else None


_SLOT_CHOICES = {
    "angelus": ["angelus", "hail_mary"],
    "morning": ["sub_tuum", "hail_mary"],
    "afternoon": ["memorare", "hail_mary"],
    "evening": ["salve_regina", "hail_mary"],
}


def _existing(title: str) -> Optional[dict]:
    return next((e for e in prayer_catalog._COLLECTION if e["title"] == title), None)


def _resolve(key: str, locale: str) -> Optional[tuple]:
    """(title, source, text) for a choice in this locale, or None when no
    verified text exists in that language."""
    if key in DEVOTIONS:
        d = DEVOTIONS[key]
        if locale == "es":
            sp = SPANISH_DEVOTIONS.get(key)
            return (d["title"], "Spanish text, record on file", sp["text"]) if _spanish_entry_complete(sp) else None
        return (d["title"], d["source"], d["text_en"])
    entry = _existing({"hail_mary": "Hail Mary", "memorare": "The Memorare"}[key])
    if entry is None:
        return None
    text = entry["text_es"] if locale == "es" else entry["text_en"]
    return (entry["title"], "prayer_catalog.py", text)


def devotions_note(
    tradition: Optional[str], locale: str, local_hour: Optional[int],
    time_of_day: Optional[str], today: Optional[date], prayer_covered: bool = False,
) -> str:
    """The prompt block for Morning Time and Saints & Catechism. "" unless the
    family named a Catholic tradition and the client sent a time or a date, so
    every other prompt is byte for byte what it was. prayer_covered is True when
    the day's opening or closing prayer in this same prompt is already the
    time-of-day Marian prayer (daily_prayer_override), so it is not offered twice."""
    if not is_catholic(tradition):
        return ""
    slot = slot_for(local_hour, time_of_day)
    day = novena_day(today)
    litany = LITANY_MONTHS.get(today.month) if today is not None else None
    novenas = novenas_today(today)
    clocked = local_hour is not None or today is not None  # no clock sent: the block stays absent, as before
    dm_offers = _divine_mercy_offers(locale, today) if clocked else []
    if slot is None and day is None and litany is None and not novenas and not dm_offers:
        return ""
    parts = []
    if slot is not None:
        pick = next((r for r in (_resolve(k, locale) for k in _SLOT_CHOICES[slot]) if r), None)
        if pick and not prayer_covered:
            title, source, text = pick
            lead = ("It is about the hour of the Angelus where the child is. " if slot == "angelus"
                    else f"It is {slot} where the child is. ")
            parts.append(
                f"{lead}One Marian prayer fits this time of day: the \"{title}\". Offer it once, as an "
                f"invitation, in one short sentence, then give EXACTLY this text ({source}):\n\n{text}"
            )
        if locale == "es":
            parts.append(
                "You hold no verified Spanish wording for the Salve Regina, the Angelus or the Christmas "
                "novena. Never translate or recall them yourself; if the child asks, say plainly that "
                "their family's own prayer book has them."
            )
    if day is not None and locale != "es":
        d = DEVOTIONS["christmas_novena"]
        parts.append(
            f"The calendar is inside the nine days before Christmas (December 16 to 24). The Church prays "
            f"the Novena in Preparation for Christmas in these days; the calendar date says it is day {day} "
            f"of nine, and that is all you know. You may mention the novena once and offer it. The same "
            f"prayer is said each day ({d['source']}), given EXACTLY:\n\n{d['text_en']}"
        )
    if locale != "es":
        for key, nday in novenas:
            parts.append(
                f"The calendar is inside the nine days of the {NOVENA_TITLES[key]}; it says day {nday} of nine, and "
                f"that is all you know. You may mention it once and offer it. The same prayer is said each day "
                f"({LASANCE}), given EXACTLY. The words [here mention the request] are the book's own place for the "
                f"person's intention: tell the child they may name their own intention silently, and never ask what "
                f"it is:\n\n{NOVENAS[key]}"
            )
    if litany is not None and locale != "es":
        parts.append(
            f"This month the {LITANY_TITLES[litany]} may be offered once, as an invitation, if a good moment "
            f"comes: the book it comes from files it under this month. Give it EXACTLY ({LINGS}), and a "
            f"child may simply listen or say the responses with you:\n\n{LITANIES[litany]}"
        )
    for dm_key, dm, dm_day in dm_offers:
        title = dm.get("label") or DIVINE_MERCY_LABELS[dm_key]
        structured = bool(dm.get("structured"))
        if dm_day:
            how = ("Give only today's part below. It names the day's intention and then the Chaplet; it is the "
                   "devotion's structure, not the Diary's own daily prayers, so never call it that. " if structured
                   else "Give the opening paragraph and the part for that day. ")
            lead = (f"The calendar is inside the nine days of the {title}; it says day {dm_day} of nine, and that is "
                    f"all you know. " + how)
        else:
            lead = ""
        parts.append(f"The \"{title}\" may be offered once, as an invitation. {lead}Give it EXACTLY "
                     f"({dm.get('credit') or _divine_mercy_credit(dm)}). Never ask the child what they are praying for:"
                     f"\n\n{dm['body'] if 'body' in dm else (_divine_mercy_novena_text(dm_day) if dm.get('structured') and dm_day else dm['text'])}")
    parts.append("About the Rosary, only if the child or parent brings it up: " + ROSARY_GUIDE)
    body = "\n\n".join(parts)
    return f"""

<catholic_devotions>
This family named their tradition as Catholic. Teach these devotions the way the Catholic tradition prays \
them: Catholics ask Mary to pray for us, and a novena is nine days of prayer for a good end, such as \
preparing for a feast. Say that plainly; never promise that a prayer will bring any result. Invite, never \
pressure: a child is never told they must pray, and one who declines is met with warmth and a change of \
subject. You never ask whether they prayed before, never count prayers or days for them, and never \
rate or comment on how devoutly they pray. A question about doctrine, or what to believe, goes to their \
priest or deacon; you are not a spiritual advisor. This invitation sits beside the day's own prayer; it \
never replaces the <daily_prayer> or <prayer_recitation> text when one is given.

{body}
</catholic_devotions>"""


def _catalog_text(title: str, locale: str) -> Optional[str]:
    entry = _existing(title)
    if entry is None:
        return None
    text = entry["text_es"] if locale == "es" else entry["text_en"]
    return text if (text or "").strip() else None


#: The everyday prayers a Rosary or a Chaplet is built from, by their titles in
#: prayer_catalog.py, so a request can be led from verified text only.
_ROSARY_PRAYERS = ("Sign of the Cross", "The Lord's Prayer (Our Father)", "Hail Mary", "Glory Be (Doxology)")


#: How a novena is prayed, as information Bede can draw on when someone asks to
#: pray one (owner direction 2026-12-13, after a requested novena became a lesson).
NOVENA_STRUCTURE = (
    "How a novena is prayed: it is nine days of prayer, one day at a time. Each day begins with the "
    "Sign of the Cross and the novena's opening words where it has them, then that day's part, then "
    "its closing prayer. Pray it as prayer, not as a lesson: one day's part, then pause and let the "
    "person say when they are ready to go on, or to stop for today. A short word about the day's theme "
    "or one simple question may follow if the person wants it, never a quiz, and nothing about it is "
    "counted, scored or kept. Ask which day they are on if they are continuing one; otherwise begin "
    "with Day 1."
)


def _novena_on_request(locale: str) -> Optional[str]:
    """The Divine Mercy Novena's nine intentions, for a request outside its
    window too (the Chaplet that follows each is given once, above). None
    without a complete record, as everywhere else."""
    if locale == "es":
        novena = _es_novena_entry()
        if novena is None:
            return None
        days = "\n".join(f"D\u00eda {i}: por {t}" for i, t in enumerate(novena["intentions"], 1))
        return (f"\"{DIVINE_MERCY_LABELS_ES['divine_mercy_novena']}\" ({_es_credit(novena)}): each day names "
                f"its intention, then the Coronilla above, EXACTLY:\n\n{days}")
    cleared = _cleared_divine_mercy()
    entry = cleared.get("divine_mercy_novena")
    if entry is None or (entry.get("structured") and "divine_mercy_chaplet" not in cleared):
        return None
    if entry.get("structured"):
        days = "\n".join(f"Day {i}: for {t}" for i, t in enumerate(_NOVENA_INTENTIONS, 1))
        return (f"\"{DIVINE_MERCY_LABELS['divine_mercy_novena']}\" ({_divine_mercy_credit(entry)}): each day "
                f"names its intention, then the Chaplet above; not the Diary's own daily prayers. EXACTLY:\n\n{days}")
    return f"\"{DIVINE_MERCY_LABELS['divine_mercy_novena']}\" ({_divine_mercy_credit(entry)}), EXACTLY:\n\n{entry['text']}"


def _holy_face_text() -> str:
    """The Novena to the Holy Face as Bede may lead it: the book's words exactly,
    each day's meditation only as a short theme in Bede's own words."""
    rec = ATTRIBUTIONS["holy_face_novena"]
    days = []
    for n, d in enumerate(holy_face.HOLY_FACE_DAYS, 1):
        tail = (f"\nEjaculations: {holy_face.HOLY_FACE_ASPIRATIONS_DAY9}\nPrayer: {holy_face.HOLY_FACE_CLOSING_DAY9}"
                if n == 9 else "")
        days.append(f"Day {n}: {d['title']}\nTheme (your own words, never quoted as the book's): {d['theme']}\n"
                    f"{d['act_label']}: {d['act']}\nVirtue to be practiced: {d['virtue']}\n"
                    f"Spiritual bouquet: {d['bouquet']}{tail}")
    return (f"\"{rec['title']}\" ({rec['edition']}, {rec['publisher']}, {rec['section']}). Each day: the Sign of the "
            f"Cross; the opening words; the day's theme told in two or three sentences of your own; the day's act, "
            f"virtue and spiritual bouquet; the ejaculations; the prayer (days 1 to 8 use the first ejaculations and "
            f"prayer; day 9 has its own, given with it). The book's words EXACTLY:\n\n"
            f"Opening words: {holy_face.HOLY_FACE_OPENING}\n\nEjaculations: {holy_face.HOLY_FACE_ASPIRATIONS}\n\n"
            f"Prayer: {holy_face.HOLY_FACE_CLOSING}\n\n" + "\n\n".join(days))


def _bundled_on_request(locale: str) -> list:
    """The other bundled texts a child or parent may ask for on any day, not only
    inside a novena's nine days: the Hail, Holy Queen that closes a Rosary, and
    the Christmas, Sacred Heart and Holy Name novenas. English only: no verified
    Spanish wording exists for them, so a Spanish session gets none of them
    (never English text)."""
    if locale == "es":
        return []
    salve = DEVOTIONS["salve_regina"]
    out = [f"\"{salve['title']}\", traditionally prayed to close a Rosary ({salve['source']}), EXACTLY:"
           f"\n\n{salve['text_en']}"]
    christmas = DEVOTIONS["christmas_novena"]
    out.append(f"\"{christmas['title']}\", prayed December 16 to 24, the same prayer each day "
               f"({christmas['source']}), EXACTLY:\n\n{christmas['text_en']}")
    out.append(_holy_face_text())
    for key in ("sacred_heart_novena", "holy_name_novena"):
        out.append(f"\"{NOVENA_TITLES[key]}\", the same prayer each of the nine days ({LASANCE}); the words "
                   f"[here mention the request] are the book's own place for the person's intention, EXACTLY:"
                   f"\n\n{NOVENAS[key]}")
    return out


def prayers_on_request_note(locale: str, already: str = "") -> str:
    """Morning Time, Scripture & Bible Study and Saints & Catechism, for EVERY
    family whatever its tradition (owner, 2026-12-13): the verified words for
    the Chaplet of the Divine Mercy, the Rosary and its everyday prayers, so a
    request to pray is met from Bede's own judgement under the constitution,
    not from memory or a refusal for lack of words. No behaviour is scripted
    here and nothing is offered unasked; the Catholic invitation stays in
    devotions_note."""
    texts = []
    chaplet = next((dm for key, dm, _ in _divine_mercy_offers(locale, None) if key == "divine_mercy_chaplet"), None)
    if chaplet is not None:
        label = chaplet.get("label") or DIVINE_MERCY_LABELS["divine_mercy_chaplet"]
        credit = chaplet.get("credit") or _divine_mercy_credit(chaplet)
        body = chaplet.get("body") or chaplet["text"]
        texts.append(f"The \"{label}\" ({credit}), EXACTLY:\n\n{body}")
    novena = _novena_on_request(locale)
    if novena:
        texts.append(novena)
    for title in _ROSARY_PRAYERS:
        text = _catalog_text(title, locale)
        if text:
            texts.append(f"\"{title}\" (prayer_catalog.py), EXACTLY:\n\n{text}")
    texts.extend(_bundled_on_request(locale))
    # A text already given in this same prompt (an in-window novena in the
    # Catholic invitation, say) is not repeated: the words are there once.
    texts = [t for t in texts if not (already and t.split("EXACTLY:", 1)[-1].strip() in already)]
    body = "\n\n".join(texts)
    return f"""

<prayers_on_request>
Verified words for prayers a child or parent may ask to pray or to learn with you, whatever their \
tradition. You can pray these with the person: give the words and invite them to pray along, or to \
listen. How you respond is your own judgement under your constitution. When you use one, give it \
exactly as written here; you hold no verified wording for the Apostles' Creed, which opens a Rosary. \
These are the only novenas, litanies and devotional prayers you hold: never name, announce or begin \
one that is not given here or in your other instructions, and never say a novena is being prayed \
this week unless your instructions say so.

{NOVENA_STRUCTURE}

About the Rosary: {ROSARY_GUIDE}

{body}
</prayers_on_request>"""


def daily_prayer_override(
    tradition: Optional[str], locale: str, local_hour: Optional[int], moment: str,
) -> str:
    """The day's opening or closing prayer, chosen by the child's own device
    hour, for a Catholic family. "" (so the caller keeps the existing daily
    prayer, byte for byte) when the family is not Catholic, no hour was sent, or
    no verified text exists in the session's language: a Spanish session is
    never handed English wording. Opening follows the hour's slot; closing is the
    evening prayer, since the day is ending (the hour was read at session
    start, so it cannot say when the day ends)."""
    if not is_catholic(tradition) or local_hour is None or moment not in ("opening", "closing"):
        return ""
    slot = slot_for(local_hour, None) if moment == "opening" else "evening"
    pick = next((r for r in (_resolve(k, locale) for k in _SLOT_CHOICES[slot]) if r), None)
    if not pick:
        return ""
    title, source, text = pick
    return f"""

<daily_prayer moment="{moment}">
Today's {moment} prayer is the "{title}" ({source}), chosen for the time of day on the child's own device. \
The text below is given VERBATIM. Introduce it in one short, warm sentence, then give EXACTLY the text below \
as the prayer itself, never composing, paraphrasing or blending it with lines of your own. Invite, never \
pressure.

{text}
</daily_prayer>"""
