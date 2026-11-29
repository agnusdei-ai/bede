# The K-12 science spine

This is the scope and sequence for Science from kindergarten through grade 12,
written as the contract every weekly science lesson follows. It states, for
each year, which content strands are taught and at what depth, which
scientific practices the year has introduced, which books carry it, and the
safety rules its hands-on work keeps.

The spine lives in three places that are checked against each other, so this
document, the prompt Bede is given and the evidence Bede may record cannot
drift apart:

| Where | What it holds |
|---|---|
| `homeschool-api/data/catalog/yearN.json`, `science_scope` | The domains the year teaches, in the science engine's ids. The only copy of the map. |
| the same file, `subject_plans.science` | The year's plan, term by term, which Bede reads in every Science lesson. |
| the same file, `books` with `"subject": "science"` | The year's science books, each naming the strands it teaches (`science_domains`). |

`homeschool-api/tests/test_science_spine.py` fails if the plan names a domain
the scope does not declare (or misses one it does), if a book teaches a strand
outside its year, if the practices are introduced out of order or withdrawn, or
if a book chosen for this curriculum has no provenance record. Catalog Year 1
is kindergarten and grade 1; from Year 2 on, Year N is grade N.

## How a weekly lesson uses the spine

1. **Teach the term's strand.** Each year covers all three content strands
   in the order the year's plan gives: through Year 7 one strand is each
   term's emphasis, and Year 8 follows the week order of the Grade 8 course.
2. **Read the year's books inside that strand.** A book's `terms` say when it
   is read; a book that runs through the year is read alongside every term.
3. **Practice only what the year has introduced.** The practices arrive one
   at a time and stay once they arrive. A lesson may use an earlier year's
   practice more deeply; it does not reach ahead to a later one.
4. **Keep Science and Nature Study distinct.** Nature Study is the child's own
   outdoor observation and notebook, with its own books. Science asks how and
   why, and reads its own books. A science lesson never borrows the nature
   notebook or a Nature Study book.
5. **Keep every hands-on step safe.** Only ordinary things already meant for
   a child to handle: paper, pencils, rulers, blocks, books, a toy car, a
   bowl of water, a cup over the sink. No fire or heat, no sharp or breakable
   things, no chemicals beyond what is safe in a kitchen, no electricity
   beyond a flashlight, no climbing or heights, nothing tasted that is not
   food. An adult does any cutting. Where a book describes a demonstration
   with flame, acid or gas, it is read about and never repeated.
6. **Gather evidence from ordinary conversation.** What the child noticed,
   measured, tested or explained is recorded only for the domains the year
   teaches, and never from an exercise invented to produce it.

## The practices, year by year

| Practice (engine id) | Introduced | Depth as the years go on |
|---|---|---|
| Observing and asking questions (`observation_and_questions`) | Year 1 (K-1) | Saying what was seen before what it means; by Years 7-8, an observation recorded precisely enough for someone else to check. |
| Measuring and reading data (`measurement_and_data`) | Year 2 | A ruler and a weather tally; a table of results (3-4); standard units (5); repeated trials and a graph (6); the average of repeated trials (7); units, resolution and uncertainty (8). |
| Fair tests, changing one thing at a time (`fair_tests`) | Year 3 | Introduced with a ramp; planned by the child before trying (4); naming what changed, what stayed the same and what was watched (5-6); a prediction stated beforehand (7); with replication (8). |
| Explaining with evidence (`explaining_with_evidence`) | Year 4 | "How do you know?" answered with something seen or read (4); in written narration (5); an explanation that fits every measurement (6); weighing evidence on both sides (7); a claim weighed against more than one line of evidence, its limits said plainly (8). |

## Year by year

### Year 1 (kindergarten and grade 1): the science of noticing

- **Term 1, Living things:** living and non-living; what plants and animals
  need; the parts of a plant; a seed waking up.
- **Term 2, Earth and sky:** day and night; the sun's warmth in sun and
  shade; weather from the window.
- **Term 3, Matter, forces and energy:** floating and sinking in a bowl of
  water; rough and smooth, hard and soft; pushing and pulling a toy.
- **Practices:** observing and asking questions.
- **Books:** *Seed-Babies*, Margaret Warner Morley (1896), Term 1.

### Year 2 (grade 2): habitats and simple systems

- **Term 1, Living things:** where animals live and how they are suited to
  it; life cycles of the butterfly, frog and bean; a bean sprouted in a jar.
- **Term 2, Earth and sky:** the seasons; the sun as light and warmth; the
  constellations one at a time, looked for with an adult after dark.
- **Term 3, Matter, forces and energy:** materials and their properties;
  pushes, pulls and rolling.
- **Practices:** observing; measuring (the bean plant with a ruler each week,
  a weather tally).
- **Books:** *The Star People*, Gaylord Johnson (1921), Term 2.

### Year 3 (grade 3): how animals are grouped, how things roll, the night sky

- **Term 1, Living things:** the animal groups of North America; what makes
  a mammal; how teeth and feet suit a way of life.
- **Term 2, Matter, forces and energy:** ramps and rolling; magnets (kept
  away from younger children); light and shadow with a flashlight.
- **Term 3, Earth and sky:** the constellations; the moon's phases charted
  for a month.
- **Practices:** observing; measuring with a table of results; fair tests,
  introduced with the ramp.
- **Books:** *The Burgess Animal Book for Children*, Thornton W. Burgess
  (1920), Term 1; *The Stars: A New Way to See Them*, H. A. Rey, Term 3.

### Year 4 (grade 4): the earth beneath our feet

- **Term 1, Earth and sky:** rocks and soil, earthquakes and volcanoes, how
  a stream carries sand and pebbles.
- **Term 2, Living things:** insects and other small creatures; how traits
  pass from parent plants to offspring, through Mendel's peas.
- **Term 3, Matter, forces and energy:** a ruler lever with coins; sound as
  vibration; how a shadow lengthens as a light is lowered.
- **Practices:** all four; explaining with evidence is introduced.
- **Books:** *Madam How and Lady Why* (first half), Charles Kingsley, all
  year; *The Storybook of Science*, Jean-Henri Fabre, Terms 2-3; *Gregor
  Mendel: The Friar Who Grew Peas*, Cheryl Bardoe, Term 2.

### Year 5 (grade 5): water, air and the living world

- **Term 1, Earth and sky:** how rain, rivers and ice carve the land; how
  soil is made; what coal records.
- **Term 2, Matter, forces and energy:** floating (Archimedes); levers and
  balance; air pressure with a cup and card over the sink; light, warmth and
  sound.
- **Term 3, Living things:** flowers and pollination; breathing, the heart
  and blood, food and rest.
- **Practices:** all four, with standard units and written narration.
- **Books:** *Madam How and Lady Why* (second half), Charles Kingsley, all
  year; *The Fairy-Land of Science*, Arabella B. Buckley (1878), all year in
  its own order; *Archimedes and the Door of Science*, Jeanne Bendick,
  Terms 2-3.

### Year 6 (grade 6): the telescope, the pendulum and the patient naturalist

- **Term 1, Earth and sky:** the moon, Jupiter's moons and the phases of
  Venus as Galileo saw them; the planets in order. Never look at the sun
  directly or through a lens.
- **Term 2, Living things:** insects, instinct and how living things are
  grouped; how Fabre tested an idea by changing one thing. Insects are
  watched, never caught or handled.
- **Term 3, Matter, forces and energy:** the pendulum; falling objects from
  hand height; a marble on a book ramp; speed as distance divided by time.
- **Practices:** all four, with repeated trials and a graph.
- **Books:** *Galileo and the Magic Numbers*, Sidney Rosen, all year;
  *Insect Life: Souvenirs of a Naturalist*, Jean-Henri Fabre (English
  translation 1901), Term 2.

### Year 7 (grade 7): matter, the invisible living world, and water

- **Term 1, Matter, forces and energy:** solids, liquids and gases; what air
  is made of; what burning produces; how breathing resembles burning. Read
  about, never repeated.
- **Term 2, Living things:** microbes and fermentation; the swan-neck flask;
  germs and vaccines.
- **Term 3, Earth and sky:** clouds, rain, snow crystals, lake ice and
  glaciers; an ice cube melting in a bowl, frost on a cold glass.
- **Practices:** all four, with averages, a stated prediction, and evidence
  weighed on both sides.
- **Books:** *The Chemical History of a Candle*, Michael Faraday (1861),
  Term 1; *The Story of Louis Pasteur*, all year; *The Forms of Water in
  Clouds and Rivers, Ice and Glaciers*, John Tyndall (1872), selected
  sections, Term 3.

### Year 8 (grade 8): the Grade 8 science course

Grade 8 is taught by the reviewed 36-week Grade 8 science course
(`homeschool-api/data/curriculum/grade8-student/science.json`), and Year 8's
plan follows its order rather than one strand per term.

- **Term 1, Matter, forces and energy:** three opening weeks on
  investigation (observation and inference, variables and replication,
  units and uncertainty), then particles and states, density, physical and
  chemical change, atoms and compounds, motion, forces and energy.
- **Term 2:** waves, light, sound and gravity finish the strand; then
  **Earth and sky** (the earth's layers, plate motion, the rock cycle, the
  water cycle, weather and climate, the seasons); then **Living things**
  begins with cells, photosynthesis and respiration, and ecosystems.
- **Term 3, Living things continues:** populations, inheritance,
  variation, natural selection, fossils and classification; then the year
  closes on investigation itself: a fair investigation designed on paper,
  graphs, models, engineering trade-offs, sources, and an independent
  portfolio.
- **Practices:** all four, with units, resolution, uncertainty and
  replication, and claims weighed against more than one line of evidence.
- **Safety:** paper, pencils, rulers, books and ordinary materials on a
  clear tabletop; chemical change is worked on paper with atom models, and
  nothing is heated, burned or mixed.
- **Books:** none in the catalog; the course carries the year.

## Grades 9-12: the high-school courses

Grades 9-12 are taught by the reviewed 36-week courses in
`homeschool-api/data/curriculum/upper-student/` (`g9-science.json` through
`g12-science.json`): **Biology** in grade 9, **Chemistry** in grade 10,
**Physics** in grade 11, and **Earth and environmental science** in grade 12.
Those files are hash-pinned by the release manifest and are never edited for
the spine. What each grade teaches, in the science engine's high-school ids
(every one prefixed `hs_`), lives in one place:

| Where | What it holds |
|---|---|
| `homeschool-api/data/curriculum/upper-observational-scope.json`, `science` | Every high-school domain, the course weeks that teach it in each grade, and each course's review and synthesis weeks. The only copy of the map. |
| `homeschool-api/services/demo_upper_school.py`, `GRADE_FOCI` | The grade's Science line, which Bede reads in every grade 9-12 Science lesson. |

`homeschool-api/tests/diagnostic/test_upper_school_science_nature.py` reads
each cited week from the pinned course and fails if its own teaching text does
not teach the domain, if any course week is left unmapped (other than its
review weeks), if a domain is taught nowhere, or if a Science line names a
practice the grade's course does not teach (or misses one it does). The engine
records only what the grade's course teaches.

| Grade | Course | Content strands | Practices |
|---|---|---|---|
| 9 | Biology | Cells and the chemistry of life (weeks 2-8), genetics and heredity (10-16), evolution and classification (17-19), how plants and animals are built and work (20-23, 25-26), ecology (24, 28-31) | Measurement, data and uncertainty (1, 2, 32); designing an investigation (22, 32, 35); models, claims and their limits (16, 18, 26, 33) |
| 10 | Chemistry | Atoms, the periodic table and bonding (3-8, 10, 34), the mole and stoichiometry (11-15, 20, 32), gases, solutions, acids and bases (16-17, 19-22), reaction energy, rates and equilibrium (23-26, 28-29), nuclear processes (30-31) | Measurement, data and uncertainty (1, 2, 33); models, claims and their limits (33) |
| 11 | Physics | Motion and forces (1-8), energy and momentum (10-14), waves, sound and light (15-17, 25-26), electricity and magnetism (19-24), modern physics (28-30, 33-35), nuclear processes (31-32) | Measurement, data and uncertainty (1); models, claims and their limits (30) |
| 12 | Earth and environmental science | Earth materials and processes (1-4, 17), water, atmosphere and climate (5-8, 10-13), Earth in space (15-16), resources and human impact (21-24, 28-31, 33-35), ecology (14, 20, 32), evolution and classification (19) | Measurement, data and uncertainty (25, 26); models, claims and their limits (12, 25) |

Designing an investigation is taught in the grade 9 course and nowhere after
it, so a grade 10-12 learner is never recorded on it. Each course's quarter
synthesis, review and assessment weeks gather what came before and are not
cited for any one domain. A learner promoted from grade 8 keeps every value
already recorded; the high-school domains are added beside them and the
Progress page shows the high-school picture.

## Nature Study, grades 9-12

The release teaches Nature Study through its practical arts course (which it
files under Nature Study) and through the field weeks of the science courses.
`upper-observational-scope.json`'s `nature_study` section cites the weeks of
both for each of the five high-school nature-study domains, and each grade's
Nature Study line in `GRADE_FOCI` names exactly the domains its weeks teach.

| Grade | Field observation and the field record | Identifying by diagnostic features | Change over time | The ecology of a place | Stewardship and conservation |
|---|---|---|---|---|---|
| 9 | Practical arts 1, 3, 5; science 1, 24 | Practical arts 5; science 19, 20 | Practical arts 21 | Practical arts 19; science 24, 28, 31 | Science 33 |
| 10 | Practical arts 11, 22 | | Practical arts 22 | Practical arts 10, 22, 31 | Practical arts 31 |
| 11 | | | | | Practical arts 14, 16, 28, 31 |
| 12 | Science 4 | Science 3 | Science 12, 15 | Science 14, 20 | Science 21, 32 |

The field record is judged on its accuracy (labels, scale, date and place,
what was seen kept apart from what was inferred), never on how it looks as a
picture.

## The books chosen for this curriculum

Seven of the science books above are this curriculum's own choices rather
than titles from the Mater Amabilis lists: *Seed-Babies*, *The Star People*,
*The Burgess Animal Book for Children*, *The Fairy-Land of Science*, *Insect
Life*, *The Chemical History of a Candle* and *The Forms of Water*. Each is
marked `"selected_by": "bede"` in its year file, so Bede is told it was chosen
for this curriculum and never that Mater Amabilis lists it. Every one was
first published in 1930 or earlier and is in the public domain in the United
States, with a free full text at Project Gutenberg or the Internet Archive;
`homeschool-api/data/catalog/bede_selections_provenance.json` records the
title, author, first publication and the pages each fact was checked against.

## Changing the spine

Change the year file (or, for grades 9-12, `upper-observational-scope.json`)
and this document in the same pull request. Adding a
domain to a year's `science_scope` means naming it in that year's plan and
teaching it; the test will say which side is missing. A new science book
names its `science_domains`, and a book chosen for this curriculum also needs
its provenance entry. See `docs/CONTENT_CONTRIBUTING.md` for the sourcing
standard.
