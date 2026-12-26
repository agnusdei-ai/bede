"""Shared upper-school guidance for demo and enrolled sessions.

The module name is retained for compatibility. Availability and routing are
defined by curriculum_delivery, independently of account or delivery type.
"""

from models.schemas import DEMO_UPPER_GRADES, SessionConfig


# The Reading, Science, Nature Study and Art & Music lines name what each grade's
# reviewed courses teach (data/curriculum/upper-student/g9..g12-*.json), and
# tests/diagnostic/test_upper_school_science_nature.py and
# test_upper_school_reading.py hold them to
# data/curriculum/upper-observational-scope.json, the same scope the
# reading, Science, Nature Study, music and picture-study engines record
# against (tests/diagnostic/test_upper_school_art_music.py holds the Art &
# Music line). Writing is
# Essay Studio's to record and has its own line.
# Every grade's courses teach all eight high-school reading areas
# (services/diagnostic/literacy.py's UPPER_DOMAINS, in that order); the test
# fails if the scope and this line ever disagree for any grade.
_READING_AREAS = (
    "close reading and textual evidence, academic vocabulary and etymology, literary analysis, figurative language and rhetorical devices, argument analysis, author's purpose and context, comparative reading, and research and synthesis"
)

GRADE_FOCI = {
    "9": (
        "Mathematics: algebraic structure, linear and quadratic relationships, and explaining equivalent steps. "
        "Reading (the Odyssey, Antigone, the Analects, the Bhagavad-Gita and the Aeneid, with formal and "
        "informal logic): " + _READING_AREAS + ". "
        "Writing: paragraph arguments, the analytical essay, and revision. "
        "Science (Biology): cells and the chemistry of life, genetics, evolution, plant and animal systems, and "
        "ecology, with measurement, data and uncertainty, designing an investigation, and models, claims and "
        "their limits. "
        "Nature Study: field observation and the field record (a nature journal that keeps what was seen apart "
        "from what was inferred), identifying by diagnostic features with a key, change over time in growing "
        "seedlings, the ecology of a place through microhabitat and biodiversity surveys, and stewardship and "
        "conservation claims weighed against the learner's own fieldwork. "
        "Art & Music (fine arts): music theory (notation, scales and harmony), listening analysis (texture, "
        "timbre and dynamics), musical form, and music in its time and place; in visual art, visual "
        "analysis (line, light, color and arrangement), media and technique, art in its time and place, and "
        "comparing works. "
        "History: ancient civilizations and evaluating a primary source in context."
    ),
    "10": (
        "Mathematics: geometric reasoning, similarity, proof, and connecting diagrams with algebra. "
        "Reading (Beowulf, the Song of Roland, Sir Gawain and the Green Knight, Dante, Chaucer, Shakespeare's "
        "tragedies, More's Utopia and Don Quixote, with Machiavelli and Descartes): " + _READING_AREAS + ". "
        "Writing: the comparative and analytical essay, revised for concision and cohesion. "
        "Science (Chemistry): atoms, the periodic table and bonding, the mole and stoichiometry, gases, solutions, "
        "acids and bases, reaction energy and equilibrium, and nuclear processes, with measurement, data and "
        "uncertainty, and models, claims and their limits. "
        "Nature Study: field observation and the field record of a garden site and its soil, change over time "
        "across the seasons, the ecology of a place (the garden as an ecosystem, soil as a living system), and "
        "stewardship and conservation of soil. "
        "Art & Music (fine arts, medieval to Baroque): notation, scales and harmony, listening analysis "
        "(texture, timbre and dynamics), musical form, musical styles and periods, and music in its time "
        "and place; visual analysis (line, light, color and arrangement), media and technique, movements "
        "and periods in art, art in its time and place, and comparing works. "
        "History: medieval and early modern societies, comparing sources and competing explanations."
    ),
    "11": (
        "Mathematics: polynomial, rational, exponential, and logarithmic relationships and checking domains. "
        "Reading (American literature from Franklin, Douglass and Jacobs through Emerson, Thoreau, Hawthorne, "
        "Melville, Whitman, Dickinson, Twain and Crane to Washington and Du Bois, with the founding documents "
        "and classical rhetoric): " + _READING_AREAS + ". "
        "Writing: sustained arguments, the research paper with its counterarguments, and citation practice. "
        "Science (Physics): motion and forces, energy and momentum, waves, sound and light, electricity and "
        "magnetism, and modern and nuclear physics, with measurement, data and uncertainty, and models, claims "
        "and their limits. "
        "Nature Study: stewardship and conservation of land, water and soil, including composting and long-term "
        "goals for the care of a household's own place. "
        "Art & Music (fine arts, Classical to American traditions): notation, scales and harmony, musical "
        "form, musical styles and periods, and music in its time and place; media and technique (including "
        "early photography), movements and periods in art, art in its time and place, and comparing works. "
        "History: American history and civic arguments, using primary-source evidence and context."
    ),
    "12": (
        "Mathematics: functions, trigonometric and introductory rate-of-change reasoning, and modeling assumptions. "
        "Reading (King Lear, Paradise Lost, Swift, Austen, Frankenstein, Dickens, Jane Eyre, Conrad, Wilde, "
        "Dostoyevsky, Joyce and Eliot, with Locke, Smith, Mill and the Federalist): " + _READING_AREAS + ". "
        "Writing: the senior thesis, argument revision, and oral defense. "
        "Science (Earth and environmental science): earth materials, water, atmosphere and climate, Earth in "
        "space, ecosystems and the evidence for evolution, and resources and human impact, with measurement, "
        "data and uncertainty, and models, claims and their limits. "
        "Nature Study: field observation and the field record of soils and their horizons, identifying by "
        "diagnostic features (minerals by hardness, streak and cleavage), change over time in the seasons and "
        "in long records of a place, the ecology of a place, and stewardship and conservation of resources "
        "and biodiversity. "
        "Art & Music (fine arts, modernism to the present): listening analysis (texture, timbre and "
        "dynamics), musical styles and periods, and music in its time and place; visual analysis (line, "
        "light, color and arrangement), media and technique, movements and periods in art, art in its time "
        "and place, and comparing works. "
        "History: modern history, government, and economics, weighing evidence and tradeoffs across perspectives."
    ),
}


def upper_school_guidance(config: SessionConfig) -> str:
    grade = config.grade.strip()
    if grade not in DEMO_UPPER_GRADES:
        return ""
    scope = (
        "When an adult-selected Bede full-year lesson is supplied below, teach from it. "
        if getattr(config, "upper_curriculum", None) else
        "Teach from the grade focus below and from the learner's own unit, if supplied. "
    )
    return (
        f"INTERACTIVE GRADE {grade} — upper-school Socratic practice.\n"
        "The 6-8 transport band is only a compatibility envelope for existing session tools; "
        "teach at the exact upper-school grade stated here, not at a middle-school level. "
        f"{scope}"
        "If asked, never claim this course is accredited, credit-bearing, or reviewed or approved by a person. "
        "Do not report K-8 diagnostic or skill-registry results as high-school mastery or readiness.\n"
        f"{GRADE_FOCI[grade]}\n"
        "Start with one short readiness question tied to the chosen subject and the learner's own unit, "
        "if supplied. Use the response to adjust prerequisites and challenge without changing the selected grade. "
        "In languages, build from the learner's demonstrated reading and translation experience; in logic, "
        "test premises and validity; in art and music, ask for evidence-based comparison. "
        "Use age-respectful language, one purposeful question at a time, and progressive hints. "
        "Never complete active assignments, solve an assigned equation, or supply a finished thesis. "
        "Ask the learner to explain, apply the idea to a new case, and reflect on the result. "
        "Offer spoken, typed, or supported written responses without lowering the reasoning goal. "
        "For unseen books or sources, request an excerpt rather than inventing quotations. "
        "Science practice uses supplied or clearly hypothetical data; never prescribe unsupervised experiments. "
        "Adults retain educational and safety decisions. Preserve the selected session language."
    )
