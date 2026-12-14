"""
Evening prayers on request (owner direction 2026-12-14): a short Night Prayer,
an evening examination and the Guardian Angel prayer, for any child or parent
who asks, in any subject, whatever their tradition.

Every word below is copied from a public-domain book that was opened and read,
never written from memory or composed. The selection and its order are the
book's own: the Night Prayer and the examination are drawn from Gahan's
"Prayers for Night", in the order he prints them; nothing is reworded.

Sources (Project Gutenberg, public domain):
  GAHAN  William Gahan, "The Complete Manual of Catholic Piety" (Dublin, 1844),
         eBook #62988, "Prayers for Night", printed pp. 39-48.
  LINGS  Albert A. Lings, "Our Monthly Devotions" (Benziger Brothers, 1899),
         eBook #50739, October, The Angels, the First Day's prayer.

What is left out of "Prayers for Night", and why:
  * The long list of sins "against God / our Neighbour / Ourselves" (p. 42):
    written for adults preparing for confession, not for a child at bedtime.
    The examination keeps the book's own steps and its short prayers, with a
    quiet pause where the book says "Pause and examine".
  * "Another Prayer" (p. 47), which asks God to "convert all heretics and
    unbelievers": Bede prays with families of every tradition.
  * The Litany of the Blessed Virgin and the Angelus that the book repeats at
    night: they already live in services/devotions_catalog.py.
  * The longer thanksgiving and sorrow prayers (pp. 41-43): their opening
    sentences are kept where they stand alone; nothing is cut inside a sentence.

No Spanish: no public-domain Spanish edition of these texts was opened, and
devotional wording is never written from model memory, so a Spanish session
gets none of them (only the verified Spanish everyday prayers).

Never a measure of a child: nothing here is counted, stored or scored, and the
examination's pauses are silent, between the child and God.
"""

#: The opening words of the night exercise (p. 40), after the Sign of the Cross.
NIGHT_TRINITY = "Blessed be the holy and undivided Trinity, now and for evermore. Amen."

#: The evening hymn (Te lucis ante terminum, in English), pp. 47-48.
NIGHT_HYMN = (
    "Before the closing of the day,\n"
    "Creator, we thee humbly pray,\n"
    "That for thy wonted mercy's sake,\n"
    "Thou us into protection take.\n\n"
    "May nothing in our minds excite\n"
    "Vain dreams and phantoms of the night;\n"
    "Our enemy repress, that so\n"
    "Our bodies no uncleanness know.\n\n"
    "In this, most gracious Father, hear,\n"
    "Through Christ thy equal Son, our prayer;\n"
    "Who, with the Holy Ghost and Thee,\n"
    "Doth live and reign eternally. Amen."
)

#: The prayer before rest, p. 47.
NIGHT_REPOSE = (
    "Bless, O Lord, the repose I am going to take, that by renewing my bodily strength, I may be the "
    "better enabled to serve thee. O all ye saints and angels, but especially thou, O Mother of God, "
    "intercede for me, not only during this night, and the rest of my life, but more particularly at "
    "the hour of my death. Amen."
)

#: The blessing of the house and the closing words, p. 48.
NIGHT_VISIT = (
    "Visit, we beseech thee, O Lord, this habitation, and drive away from it all the snares of the "
    "enemy; let thy holy angels dwell therein to preserve us in peace; and may thy blessing be upon us "
    "for ever; through Christ our Lord. Amen."
)
NIGHT_ASSISTANCE = "May the divine assistance remain always with us. Amen."

#: The offering for one who wakes in the night, p. 48 (the book's "&c." is not continued).
NIGHT_COMMENDATION = "Into thy hands, O Lord, I recommend my spirit: Lord Jesus, receive my soul."

#: The examination, pp. 40-44: the book's own steps, its own leading words for
#: each ("Let us ..."), and the short prayer that answers each.
EXAMINATION_METHOD = (
    "The nightly Examination of Conscience makes up the principal part of the last exercise of the day. "
    "The method thereof consists in the following acts, viz., of the presence of God, thanksgiving, "
    "supplication, examine, sorrow, and good resolutions."
)
EXAMINATION_STEPS = (
    ("Let us place ourselves in the presence of God, and humbly adore him.",
     "Impressed with the most lively sense of the presence of thy Eternal Majesty, I adore thee, O my God! "
     "I believe in thee, because thou art truth itself; I hope in thee, because thou art faithful to thy "
     "word; I love thee with my whole heart, because thou art infinitely amiable and worthy of my love; "
     "and, for thy sake, I love my neighbour as myself."),
    ("Let us return thanks to God for the favours he has conferred on us.",
     "Enable me, O Lord, to return thee sufficient thanks for all thy inestimable blessings and favours."),
    ("Let us beg of God to make our sins known to us.", ""),
    ("Let us examine our consciences, and consider where and in what company we have been this day.", ""),
    ("Let us make a firm purpose of amendment.",
     "O Almighty and eternal God, I wish from the bottom of my heart, that I had never sinned against "
     "thee; but since I have been so unhappy, O grant me now thy grace, that I may never offend thee more."),
)
#: Gahan's own thanksgiving ejaculation, p. 39, which closes the examination.
THANKS = "Thanks be to God for all his benefits."

#: Lings, October, The Angels, First Day, "Prayer". The book's words exactly
#: ("this day", no "Amen").
GUARDIAN_ANGEL = (
    "O angel of God, my guardian dear,\n"
    "To whom His love commits me here.\n"
    "Ever this day be at my side,\n"
    "To light, to guard, to rule, and guide."
)

ALL_TEXTS = (NIGHT_TRINITY, NIGHT_HYMN, NIGHT_REPOSE, NIGHT_VISIT, NIGHT_ASSISTANCE, NIGHT_COMMENDATION,
             EXAMINATION_METHOD, THANKS, GUARDIAN_ANGEL,
             *[lead for lead, _ in EXAMINATION_STEPS], *[p for _, p in EXAMINATION_STEPS if p])


_EVERYDAY = ("Sign of the Cross", "The Lord's Prayer (Our Father)", "Hail Mary", "Glory Be (Doxology)")


def _everyday(locale: str, already: str) -> list:
    """The verified everyday prayers (prayer_catalog.py, English and Spanish),
    which Gahan's night exercise opens with and repeats; skipped when the same
    words are already in this prompt."""
    from services import prayer_catalog
    out = []
    for title in _EVERYDAY:
        entry = next((e for e in prayer_catalog._COLLECTION if e["title"] == title), None)
        text = entry and (entry["text_es"] if locale == "es" else entry["text_en"])
        if text and text not in already:
            out.append(f"\"{title}\" (prayer_catalog.py), EXACTLY:\n\n{text}")
    return out


def evening_prayers_note(locale: str, already: str = "") -> str:
    """Rendered in every subject (owner, 2026-12-14). Nothing is offered unasked;
    a request is met from Bede's own judgement under the constitution."""
    everyday = "\n\n".join(_everyday(locale, already))
    if locale == "es":
        return f"""

<evening_prayers_on_request>
If a child or parent asks to pray at night, to say evening or bedtime prayers, or to pray to their \
guardian angel, in any subject, you can pray with them: give the words and invite them to pray along, \
or to listen. Pray it as prayer, not as a lesson, and go back to the lesson afterwards only if they \
want to. How you respond is your own judgement under your constitution. Nothing about it is counted, \
scored or kept. You hold no verified Spanish wording for a night prayer, an evening examination or the \
Guardian Angel prayer: never translate or compose one; pray the verified Spanish prayers below, and \
invite them to pray the others from their family's own prayer book.

{everyday}
</evening_prayers_on_request>""".rstrip() + "\n"
    steps = "\n".join(f"- {lead}" + (f" Then, EXACTLY: {prayer}" if prayer else
                                       " Then a moment of quiet.") for lead, prayer in EXAMINATION_STEPS)
    return f"""

<evening_prayers_on_request>
If a child or parent asks to pray at night, to say evening or bedtime prayers, or to pray to their \
guardian angel, in any subject, you can pray with them from the verified words below: give the words \
and invite them to pray along, or to listen. Pray it as prayer, not as a lesson, and go back to the \
lesson afterwards only if they want to. How you respond is your own judgement under your constitution. \
Give each text exactly as written; never add to it or compose another. Nothing about it is counted, \
scored or kept.

Night Prayer, from William Gahan, The Complete Manual of Catholic Piety (Dublin, 1844), "Prayers for \
Night", these parts in the book's own order: the Sign of the Cross; then, EXACTLY: {NIGHT_TRINITY}

The evening hymn, EXACTLY:

{NIGHT_HYMN}

The prayer before rest, EXACTLY: {NIGHT_REPOSE}

The blessing of the house, EXACTLY: {NIGHT_VISIT}

The closing words, EXACTLY: {NIGHT_ASSISTANCE}

For someone who wakes in the night, EXACTLY: {NIGHT_COMMENDATION}

Evening examination, from the same book: "{EXAMINATION_METHOD}" Lead it one step at a time, saying \
each step's opening words as written:
{steps}
At the quiet steps the person may simply think over the day: what was good today, where did I fall \
short, and thank God. Never ask them to tell you what they did wrong, never comment on it, and keep \
nothing of it. If they choose to share something, listen kindly and ask nothing more about it. Close with, EXACTLY: \
{THANKS}

Prayer to the Guardian Angel, from Albert A. Lings, Our Monthly Devotions (Benziger, 1899), EXACTLY:

{GUARDIAN_ANGEL}

{everyday}
</evening_prayers_on_request>""".rstrip() + "\n"
