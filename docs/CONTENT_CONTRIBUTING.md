# Adding curated content to Bede

Bede does not train on new material — it's Claude, prompted, plus a set of
curated static content files this repo owns and version-controls. "Updating
Bede's content" always means editing one of the files below and opening a
PR; there is no live scraping, no fine-tuning, no automatic ingestion. This
doc is the map for doing that consistently, so ongoing contributions (new
saints/feast material, more living books, more poetry, richer per-grade
guidance) stay easy to review and don't quietly drift from the sourcing
standard the existing content already holds itself to.

## The one hard rule: never store copyrighted text

Two very different patterns exist in this codebase — know which one you're
in before you add anything:

- **Metadata only, never the text itself** — the book catalog
  (`data/catalog/year*.json`) and the catechism catalog
  (`data/catechism/faith_and_life.json`) store titles, authors, themes, and
  *broad* topic threads, never excerpts or chapter-by-chapter contents of a
  copyrighted work. See `data/catechism/faith_and_life.json`'s own
  `_comment` field for the exact reasoning — it's the model to imitate.
- **Full verbatim text, because it's confirmed public domain** —
  `services/poetry_catalog.py` is the one place that stores complete texts,
  and only because every poem in it predates 1929 (US public domain) and
  was checked against a primary source. This is the exception, not the
  default — don't extend the "verbatim text" pattern to a catalog entry for
  a copyrighted book.

If you're not sure which bucket something falls into, default to metadata
+ citation, not full text.

## Sourcing standard

Every factual or "exact" claim (a title, a publication date, an exact
quoted line, a scope-and-sequence topic list) needs a real source behind
it, not an LLM's recollection. The precedent already in this repo:

- `data/catechism/faith_and_life.json`'s `_comment` cites Ignatius Press's
  own product pages (`loc.ignatius.com/faithandlife`) and is explicit about
  what it does and doesn't claim (topics are "broad thematic threads, NOT
  a claimed-exhaustive chapter-by-chapter table of contents").
- A prior session verified every poem in `poetry_catalog.py`'s original
  secular rotation against a primary source (e.g. UPenn's digital
  facsimile of Rossetti's 1872 *Sing-Song*) via WebSearch, and caught a
  real transcription error doing so ("By a fountain's brink" → "By the
  fountain's brink"). That rotation was later replaced with a Catholic
  poetry/hymn-text collection (per-entry sourcing is cited in each
  `_entry(...)` call's `source` argument) — verified the same way, via
  WebSearch cross-checked across multiple independent results per poem,
  since direct WebFetch access to primary-source sites (Poetry Foundation,
  Wikisource, sacred-texts.com, even Wikipedia) 403'd across the board in
  that session's environment. Anything that couldn't be corroborated
  consistently across sources was left out rather than guessed — favor a
  short, well-attested excerpt over a longer passage nobody could verify.

When you bring new source material, cite it (a `_comment` field in JSON, a
docstring/comment in Python) the same way, and verify anything presented as
exact against a primary source before merging — don't trust a single
LLM's memory for a quoted line or a specific date.

## Where each content type lives, and its schema

### 1. Living-books catalog — `data/catalog/year{1-8}.json`

One file per Mater Amabilis year (currently Years 1–8 exist). Loaded by
`services/catalog_service.py`'s `_load_catalog()` at import time; consumed
by `get_catalog_note()`/`get_subject_plan()`, which feed
`ai_service._get_catalog_context()`.

```json
{
  "id": "y1-aesop",                 // unique across ALL years — used as a lookup key
  "title": "Aesop's Fables",
  "author": "Aesop",
  "subject": "living_books",        // must match a Subject enum value (models/schemas.py)
  "type": "spine",                  // "spine" (core reading), "supplemental", or "reference"
  "difficulty": 1,                  // 1-3, roughly maps to grade band within the year
  "terms": [1, 2, 3],               // which of the year's 3 terms this is read in
  "concept_tags": ["virtue", "wisdom", "..."],
  "anti_twaddle": true,             // Charlotte Mason term — confirms this isn't diluted/condescending content
  "notes": "Oral narration focus. One fable per sitting. ..."
}
```

A book entry may also carry an ordered `"readings"` list of
`{"title", "theme"}` objects plus a `"readings_note"` explaining where the
list came from. `y1-aesop` is the first: a 33-fable Year 1 set list, written
for this project (not taken from Mater Amabilis). `get_readings()` returns
it, and `ai_service._fable_of_the_week_note()` turns it into a
`<fable_of_the_week>` block for Year 1 Living Books: the list is split
evenly across the year's terms (11 per trimester term, or four near-equal
quarters), one fable per ISO calendar week, plus one "choice week" per term
when the child picks a favourite to retell. The `theme` is for Bede's own
guidance only; the prompt forbids stating it or the moral to the child.
The note is off unless `CURRICULUM_ENGINE_ENABLED` is set. A parent's own
`current_unit` suppresses it, as it does the rest of the catalog. Fable titles only, never fable text: the family reads from
their own copy. `tests/test_aesop_set_list.py` pins the list and its
wiring.

A year file can also carry a top-level `"subject_plans"` object (year1.json
onward) for non-book-list subjects (`mathematics`, `art_music`,
`language_arts`, `morning_time`) — see `get_subject_plan()`. A book-list
subject's plan is otherwise only the fallback for a year with no books, with
one exception: Science's plan is its year's scope and sequence, and renders
alongside its books (`ai_service._PLAN_WITH_BOOKS_SUBJECTS`).

#### Science: the spine, its scope, and books chosen for this curriculum

Science from kindergarten through grade 8 (catalog Years 1-8) follows the
spine in [`docs/SCIENCE_SPINE.md`](SCIENCE_SPINE.md). Each of those year
files carries three things that must agree, and
`tests/test_science_spine.py` checks that they do:

- a top-level `"science_scope"`: `{"practices": [...], "content": [...]}` in
  `services/diagnostic/science.py`'s domain ids. This is the only copy of
  which domains the year teaches; the science engine records evidence only
  for these, and Bede's check-in note lists only these.
- `subject_plans.science`: the term-by-term plan, which must name every
  taught domain by its `DOMAIN_LABELS` text ("Living things", "Earth and
  sky", "Matter, forces and energy", "Observing and asking questions",
  "Measuring and reading data", "Fair tests (changing one thing at a time)",
  "Explaining with evidence") and must not name one the scope leaves out.
  Practices arrive in that order, one at a time, and are never withdrawn.
- every `"subject": "science"` book carries `"science_domains"`: the
  content strands it teaches, all inside the year's scope. From grade 6,
  every strand the year teaches has a book behind it. Year 8 lists no
  science books: grade 8 is taught by the reviewed 36-week Grade 8 science
  course (`data/curriculum/grade8-student/`), and Year 8's plan takes the
  strands in that course's order, which the test also checks.

Hands-on steps in a plan or a book's notes keep to
`_physical_safety_guardrails()`: ordinary things a child already handles,
an adult for any cutting, and any flame, acid or gas demonstration in a book
read about rather than repeated. Keep Science and Nature Study apart: a
Nature Study book is never listed as a science book, and a science plan
never borrows the nature notebook.

A book that is **not** on the Mater Amabilis lists carries
`"selected_by": "bede"`. `get_catalog_note` renders it under its own heading
("chosen for this curriculum (not from the Mater Amabilis lists)") and never
under "Mater Amabilis Year N", and it needs an entry in
`data/catalog/bede_selections_provenance.json` giving its title, author,
first publication year and publisher, its public-domain basis, and the pages
those were checked against (a full-text scan or transcription at Project
Gutenberg or the Internet Archive, plus a library record where the scan does
not show the first-publication year). Only a book first published in 1930 or
earlier, and so in the public domain in the United States, is added this way.
A book you could not verify is left out.

### 2. Catechism orientation — `data/catechism/faith_and_life.json`

One entry per grade (`"1"`–`"8"`; the series doesn't cover kindergarten,
and `get_catechism_note()` correctly returns `None` for `"K"`). Feeds the
`saints` subject.

```json
"5": {
  "book_title": "Credo: I Believe",
  "theme": "One sentence describing the grade's overall arc.",
  "topics": ["Broad thematic thread 1", "Broad thematic thread 2", "..."]
}
```

### 3. Visual aids — `data/visual_aids.json`

Picture study (`art_music`) and history maps/artifacts. No image hosting —
`wiki_title` is resolved client-side against Wikipedia's REST summary API.

**How picture study rotates, and what that asks of the catalog.** One artist
per term, one of that artist's works per calendar week. The artist is
`services/ai_service.py`'s `_TERM_ARTISTS` indexed by grade *and* term
(`_term_rotation_index`: a trimester year walks three consecutive names, a
quarterly year four, and the next grade picks up where the last stopped),
so every name in the list is reached by some grade and none repeats within
a year. The week's picture is that artist's entries **in this file's order**
(`_this_weeks_pick`, ISO week salted by `current_term`), marked
`[THIS WEEK'S PICTURE]` in the prompt and listed first; the rest of the term
stays listed behind it so Bede can compare or revisit. Two consequences for
contributors, both pinned by `tests/test_catalog_data_integrity.py`:

- **Every rotation artist needs at least `MIN_WORKS_PER_ROTATION_ARTIST`
  (5) works**, or a nine-week quarter cycles the same picture too soon.
  Adding an artist is appending the name to `_TERM_ARTISTS` and its works
  here — nothing else — but the floor applies from the first commit.
- **`creator` must match the `_TERM_ARTISTS` string exactly.** The match
  is literal; a stray accent or initial silently drops the whole artist
  (the code falls back to the whole catalog rather than an empty list).

**Sculpture is picture study too.** Rodin (d. 1917, long public domain) is
the first: the card shows a photograph of the work, and the `description`
must say plainly that it is a statue, a bronze, a bust — so Bede's usual
"what do you notice in this painting?" never calls a sculpture a painting.
A test scans every Rodin entry for that wording. Choose works a child in
K-12 can look at unprompted: the catalog deliberately carries The Thinker,
The Burghers of Calais, Monument to Balzac, The Cathedral, and the Bust of
Victor Hugo, and leaves out the nude studies and The Gates of Hell.

**Title verification.** Wikipedia is not reachable from every sandbox this
repository is edited in; when it isn't, confirm each `wiki_title` through
a search engine's canonical `en.wikipedia.org/wiki/…` URL rather than from
memory, and prefer the article's own title over a redirect (the summary
API follows redirects, but a canonical title survives a redirect's later
retargeting). A wrong title fails silently as a captioned card, which is
exactly why the pinned-URL check matters.

**That client-side resolution is a Content-Security-Policy dependency, and
it takes two directives, not one.** The lookup is a `fetch()` to
`en.wikipedia.org` (`connect-src`); the thumbnail it returns is served from
`upload.wikimedia.org` (`img-src`). Both `site/_headers` and
`homeschool-tutor/nginx.conf` must permit both, or the card degrades to its
captioned fallback with no visible error — which is exactly how this
shipped broken once, every picture blank on the public demo, because a CSP
refusal produces the same bare `TypeError` as any other failed fetch.
Allowing only `connect-src` is the trap: the lookup then succeeds and the
image is still blocked, rendering the identical fallback.
`homeschool-api/tests/test_picture_study_csp.py` pins all four places
against each other, and reads the lookup origin out of `VisualAidCard.tsx`
rather than restating it. Adding an aid needs no CSP change; repointing the
component at a different endpoint does.

```json
{
  "id": "vermeer_girl_pearl",       // unique — this is what show_visual_aid references
  "subject": "art_music",           // only "art_music" and "history" have entries today
  "category": "picture_study",
  "title": "Girl with a Pearl Earring",
  "creator": "Johannes Vermeer",    // for a rotation artist: byte-identical to the _TERM_ARTISTS entry
  "year": "c. 1665",
  "wiki_title": "Girl with a Pearl Earring",   // must be the EXACT Wikipedia article title
  "description": "A luminous portrait study — notice the light on her face..."
}
```

### 4. Composer / music-listening catalog — `data/composer_catalog.json`

Composer study (`art_music`), alongside picture study above — Mater
Amabilis's "one composer at a time" practice. Metadata and original
descriptive listening notes only, **never audio itself**: Bede has no
audio output, and `services/ai_service.py`'s `_get_composer_context()`
(which renders this into the prompt) explicitly tells Bede never to claim
it's playing music. Which composer is featured is the one the K-8 year plan
names (`_YEAR_COMPOSERS` in `ai_service.py`; grades 9-12 rotate per term
through `_term_rotation_index`), so a new composer means a year-plan change
too, and `tests/test_composer_study.py` fails until the map, the year plans
and at least three sourced works agree; which of that composer's works comes
up rotates weekly off the calendar (`_this_weeks_pick`, shared with picture
study), same mechanism as poetry/prayer below.

**A public-domain composition is not a public-domain recording, and this is
the trap to check before naming any source.** Every composer in scope here
died long enough ago that the *work* is unquestionably public domain, which
makes it easy to assume a recording of it is too. It is not: a modern
performance carries its own copyright in the recording, independent of the
composition. A page proving the *score* is free (an IMSLP entry, say) proves
nothing about audio, and at least one archive.org item surfaced while
researching this catalog is a transfer of a 1981 commercial LP. So never name
a specific recording unless its own licence has been read, and keep Bede
pointing families at whatever recording they already have — which the prompt
block already does, and which is the safe default rather than a limitation.
See `docs/DECISIONS.md` entry 33.

**Recordings: a link, never audio (owner decision 2026-12-11).** A work may carry
a `recordings` list, each entry a link to a free recording that the child's own
device opens in a new tab, the way picture study's pictures come from
Wikimedia: Bede hosts no audio, plays none and is not the voice. The Art & Music
screen shows one plain "Listen to a free recording" link for the week's work;
the prompt tells Bede it exists and never lets it read out an address.

```json
"recordings": [{
  "title": "Brandenburg Concerto No. 3, first movement",   // what the page names
  "performer": "Name as the page gives it",                  // optional
  "year": "2019",                                            // optional, only if the page says
  "url": "https://commons.wikimedia.org/wiki/File:...",      // the LANDING PAGE, https only
  "host": "commons.wikimedia.org",                           // must equal the url's host
  "licence": "CC BY 4.0",                                    // starts "public domain", "CC0" or "CC BY"
  "verified": true,                                          // see the rule below
  "checked_on": "2026-12-12"                                 // the day a person opened it
}]
```

The rule: **`verified: true` only for a page someone opened that day and read
three things on: it loads, it names this work (and movement), and it states a
free licence for the recording itself, not only for the score.** A composition
that is public domain says nothing about a performance (see the trap above),
and a Commons file credited to the composer is not a licence for the
performance either. Link the landing page, never a bare audio file. Hosts are
free archives only (`RECORDING_HOSTS` in `services/catalog_service.py`:
Wikimedia Commons, the Internet Archive, Musopen, IMSLP, the Library of
Congress); never a commercial or streaming service, and never a copyrighted
performance. If a host cannot be opened, or a page does not say what you need,
leave the link out: no link is better than a guessed one. `verified: false`
entries may be kept as notes, but no screen and no prompt ever sees them.
`tests/test_composer_recordings.py` holds the schema, the host list and that
rule.

`listening_notes` is one general note shared by every grade; `stage_notes`
is where grade-by-grade progression actually lives — three required keys,
one per `GradeStage` **member name** (`foundations`/`core_mastery`/
`independent` — not the enum's `"K-2"`/`"3-5"`/`"6-8"` *value*, which
`_get_composer_context` deliberately does not key by), each pitched at
that stage's depth the same way `_STAGE_GUIDANCE` already frames every
subject: foundations stays concrete and sensory (fast/slow, loud/soft,
"can you tap the beat?"), core_mastery adds structure and "why" ("why a
slow tempo here?"), independent adds vocabulary, history, and comparison
across the term's other works. The same piece is used at every stage —
the depth of what Bede asks about it is what evolves, not the piece
itself, since a Baroque chamber movement's tempo/character doesn't need
gating by grade the way, say, sensitive book content might.

```json
{
  "id": "vivaldi_rv93_ii_largo",      // unique — mirrors visual_aids.json's id convention
  "subject": "art_music",             // only "art_music" has entries today
  "composer": "Antonio Vivaldi",
  "composer_dates": "1678-1741",
  "work_title": "Lute Concerto in D major, RV 93",
  "movement": "II. Largo",
  "era": "Baroque (composed c. 1730-1731)",
  "forces": "solo lute (often played on classical guitar today), two violins, and basso continuo",
  "composer_bio": "...",              // shared verbatim across a composer's entries
  "listening_notes": "...",           // original prose Bede teaches from — not a quoted source
  "stage_notes": {                    // REQUIRED — all three GradeStage member names, all non-empty
    "foundations": "...",             // K-2: concrete, sensory
    "core_mastery": "...",            // 3-5: structure, "why"
    "independent": "..."              // 6-8: vocabulary, history, comparison
  }
}
```

To add a work, add an entry under an existing `composer` value. To add a
composer, add entries with a new `composer` value and name them in the K-8
year plan (`subject_plans.art_music`) and in `_YEAR_COMPOSERS` in
`ai_service.py`; `tests/test_composer_study.py` fails until the map, the year
plans and at least three works agree. Check each date, catalogue number,
instrumentation and biographical sentence against an opened page, and leave out
or word down any claim the page does not confirm.

### 5. Bible translation copyright permissions — `data/bible_translations/copyright_permissions.json`

Publisher-stated permission-to-quote limits for the nine modern,
copyrighted translations in `models.schemas.BIBLE_TRANSLATIONS` (KJV and
Douay-Rheims are public domain and not listed here). A licensing-metadata
file, same "metadata only, never the text itself" category as the
catechism catalog above — it stores each publisher's own stated numbers
(verses or words, plus conditions), never any Bible text. Feeds
`services/catalog_service.py`'s `get_bible_translation_permission()`,
consumed by `services/ai_service.py`'s `_bible_translation_note`.

```json
"ESV": {
  "publisher": "Crossway",
  "free_quote_verses": 500,
  "conditions": "not more than half of any one Bible book, nor 25% or more of the quoting work; not permitted in a commentary or other biblical reference work",
  "source": "https://www.crossway.org/permissions/"
}
```

Sourced via WebSearch directly against each publisher's own
permissions/copyright page (cross-checked against an independent
secondary source where the primary page wasn't directly fetchable); see
the file's own `_comment` for the full sourcing note and dated
`researched_on` field. NABRE's entry uses `free_quote_words` instead of
`free_quote_verses` since the USCCB states its own threshold in words, not
verses — don't convert one to the other; keep the field name that matches
what the publisher actually states.

### 6. Poetry — `services/poetry_catalog.py`

Verbatim public-domain Catholic poems/hymn-texts — see the sourcing
standard above before adding here. Rotates weekly off the calendar (ISO
week number), not a parent-set field — see the module docstring for why.
Each entry is tagged with the specific grade(s) ("K"–"8") it fits via the
`_entry(title, poet, source, grades, text)` helper; `GradeStage` is
derived automatically from that grade set (never hand-maintained
separately) and used only as a fallback when a session has a stage but no
specific grade.

### 6b. Catholic devotions — `services/devotions_catalog.py`, `services/devotions_litanies.py`

Marian prayers, three litanies and a Christmas novena, shown only when BOTH
are true: the track is Catholic (Saints & Catechism is in the child's saved
plan) and the selection is Catholic (`faith_tradition`), in Morning Time and
Saints & Catechism. Either alone enables nothing.
The prayer is chosen by the child's own device hour (Angelus about 6, 12 and
18) and calendar date (novena Dec 16 to 24; litanies by the month the source
files them under). When the hour is sent, the day's opening prayer is the hour's
prayer and the closing prayer is the evening one; with no hour, or for any
other family or subject, the existing daily prayer is used unchanged. English
text only; a Spanish session is never given English wording (it gets the
existing Spanish Hail Mary and Memorare, or the existing daily prayer).

**Asked for, on any day, by any family (owner, 2026-12-13).** The unasked invitation above
stays as it is. Separately, `prayers_on_request_note` gives Morning Time, Scripture & Bible
Study and Saints & Catechism, for every family, the verified words of every bundled novena
(Christmas, Sacred Heart, Holy Name, Divine Mercy and the Holy Face) outside their nine days
too, the Hail, Holy Queen that closes a Rosary, and `NOVENA_STRUCTURE`: how a novena is prayed,
one day at a time, as prayer and not a lesson. Bede is told these are the only novenas and
devotional prayers it holds and never to name or begin another. **The Holy Face novena** is
served on request only (`ON_REQUEST_ONLY`): the 1887 *Manual of the Archconfraternity of the
Holy Face* (Janvier, translated by Mrs. A.-R. Bennett, Tours; archive.org
`manualofthe-archconfraternityofthe-holy-face`), pp. 108-142, read in full from the OCR and
compared word for word with an independent copy (martinians.org): 27 spelling and
punctuation differences, each resolved to the book; three small points not checked against
page images are listed in `services/devotions_holy_face.py`. Only the opening words, each
day's act, virtue and spiritual bouquet, the ejaculations and the prayer are bundled; the
long meditations are not, and each day's theme is Bede's own one-line summary. Modern
presentations (Ascension Press, Hallow, Pray More Novenas) were reference only.

**Evening prayers, in every subject (owner, 2026-12-14).** `services/devotions_evening.py`
holds a Night Prayer and the nightly examination from William Gahan, *The Complete Manual of
Catholic Piety* (Dublin, 1844; Project Gutenberg #62988), "Prayers for Night", printed pp.
39-48, and the Guardian Angel prayer from Albert A. Lings, *Our Monthly Devotions* (1899;
#50739), October, First Day. Each text was copied from the opened book and compared with it;
the selection and order are the book's own. Left out, with reasons in the module: the adult
list of sins (p. 42), "Another Prayer" (p. 47; it asks for the conversion of "heretics"), the
long thanksgiving and sorrow prayers, and the Litany and Angelus already bundled. Records:
`night_prayer`, `evening_examination`, `guardian_angel` (`ON_REQUEST_ONLY`). English only.

**Divine Mercy: current status (#1065).** Two separate deliverables, both required for 1.0 (owner). The **Divine Mercy Chaplet** is the 1958 edition's text (basis below). The **Divine Mercy Novena — daily intentions with the Chaplet** is the nine days' intentions named in Bede's own words, each followed by that Chaplet, Good Friday through the Saturday before Divine Mercy Sunday; the owner accepted this format as the complete novena deliverable (2026-12-13 UTC (December 12, 10:32 PM CST)). It is never called a reproduction of the Diary's daily prayers or of Jesus' words to St. Faustina, and none of that wording is used.

**What each text is** (every one opened 2026-12-13 at the URL shown, and the
catalog string re-compared with a fresh download of that file, line by line
after removing markup and whitespace: no differences).

| Text | Edition | Section | URL opened | Reuse basis |
|---|---|---|---|---|
| Salve Regina; "We fly to thy patronage" (Sub tuum); Novena in Preparation for Christmas; Litany of the Holy Name of Jesus; Litany of the Blessed Virgin (Loreto); Litany of the Sacred Heart of Jesus | Albert A. Lings, *Our Monthly Devotions* (New York: Benziger Brothers, 1899; imprimatur and copyright line 1899), Project Gutenberg eBook #50739 | "The Salve Regina", the Anthem closing the Litany of the Blessed Virgin, "Novena in Preparation For Christmas", and the three litanies in their month chapters (January, May, June) | https://www.gutenberg.org/cache/epub/50739/pg50739.txt | Published 1899: public domain in the United States by date; the Project Gutenberg file states it is not protected by U.S. copyright |
| The Angelus Domini; Rosary structure and the titles of the fifteen mysteries | William Gahan, *The Complete Manual of Catholic Piety* (Dublin: J. M. O'Toole, 1844), Project Gutenberg eBook #62988 | "The Angelus Domini"; "The Rosary Of The Blessed Virgin" | https://www.gutenberg.org/cache/epub/62988/pg62988.txt | Published 1844: public domain by date; Gutenberg file states the same |
| Favorite Novena to the Sacred Heart of Jesus (p. 670); Novena to the Holy Name of Jesus ("A Little Book of Novenas", p. 1005) | F. X. Lasance, *Prayer-Book for Religious* (New York: Benziger Brothers, 1904; imprimatur John M. Farley, May 16, 1904), Internet Archive prayerbookreligi00lasauoft; second independent scan: archive.org/details/prayerbookforrel00lasa (printing of 1904, 1914, 1921) | the two novenas named | https://archive.org/stream/prayerbookreligi00lasauoft/prayerbookreligi00lasauoft_djvu.txt (opened 2026-12-13 with a research fetch tool that returns the whole file) | Published 1904 to 1921: public domain in the United States by date |
| Luminous Mysteries (titles and Gospel basis, in our own words, not quoted) | Pope John Paul II, *Rosarium Virginis Mariae* (2002), para. 21 | Chapter II | https://www.vatican.va/content/john-paul-ii/en/apost_letters/2002/documents/hf_jp-ii_apl_20021016_rosarium-virginis-mariae.html | Not reused: the page is Libreria Editrice Vaticana copyright, so only the five titles (facts) are stated in Bede's own words |

**Four separate statuses per text, translation and edition.** Authenticity of
the source, accuracy of our copy, the basis for reusing it, and pastoral review
are recorded apart, and none is inferred from another (the reuse basis does not
vouch for the transcription, a clean transcription does not vouch for the reuse
basis, and so on). Pastoral review is "not required (owner standing rule)" for
every text and is never a gate.

| Text (edition) | Source authenticity | Transcription accuracy | Reuse basis | Pastoral review |
|---|---|---|---|---|
| Salve Regina; Sub tuum; Christmas novena; three litanies (Lings, *Our Monthly Devotions*, Benziger 1899, Gutenberg #50739) | Opened at the Gutenberg file; title, author, publisher, imprimatur and copyright line 1899 read in the file | Catalog strings compared with a fresh download of the file, line by line, markup and whitespace removed: no differences | Public domain in the United States by date (published 1899); the Gutenberg file states the same | Not required (owner standing rule) |
| The Angelus Domini; Rosary structure and mystery titles (Gahan, *Complete Manual of Catholic Piety*, Dublin 1844, Gutenberg #62988) | Opened at the Gutenberg file; title, author and imprint read in the file | Compared with a fresh download, same method: no differences | Public domain by date (published 1844); the Gutenberg file states the same | Not required (owner standing rule) |
| Sacred Heart novena (p. 670) and Holy Name novena (p. 1005) (Lasance, *Prayer-Book for Religious*, Benziger 1904) | Opened on archive.org (two scans, `prayerbookreligi00lasauoft`, `prayerbookforrel00lasa`); title page, imprimatur (Farley, 16 May 1904) and 1904 copyright line read in the OCR | Two OCR texts compared word for word; corrections listed below; page images not read, so OCR noise in both scans at the same place is not excluded | Public domain in the United States by date (published 1904, before 1931) | Not required (owner standing rule) |
| Hail Mary and Memorare, English and Spanish (existing `prayer_catalog.py` entries) | Unchanged by this work | Unchanged; Spanish cross-checked with the Vatican Compendio below, differences reported | Unchanged by this work | Not required (owner standing rule) |
| Rosary guidance and Luminous Mysteries (our own words) | Not a quotation: facts from *Rosarium Virginis Mariae* 21 | Not applicable (no quoted text) | Not reused text: only facts are stated in our own words | Not required (owner standing rule) |

The Hail Mary and Memorare are not copied: they are looked up from
`prayer_catalog.py`. Only markup was changed in the copies (italics marks, line
breaks, U+2010 hyphens, the book's bracketed indulgence notes); the Angelus's
"Hail, Mary, &c." is written "(Then the Hail Mary.)".

**Rosary guidance** covers the fifteen traditional mysteries plus the five
Luminous Mysteries as guidance. It is not a complete Rosary: the opening and
closing prayers are deliberately not included.

**Not included, with evidence.** Spanish for the Salve Regina, Sub tuum, Angelus,
Christmas novena and litanies: the only Spanish text found on a reachable host
(es.wikisource.org, "Salve Regina") is offered under CC BY-SA 4.0 with no author
or date, so a public-domain basis was not established and share-alike terms were
not accepted here; no Spanish prayer book was found on Project Gutenberg (searches
for catecismo, devocionario, oraciones, rosario, novena, Ripalda, Astete returned
nothing relevant). **Provisional:** this says what was found, not that nothing
exists; a Spanish source with a clear basis would unblock it. The Sacred Heart and Holy
Name *novenas* are bundled (see the table and the OCR corrections below).
The Diary's own Divine Mercy daily prayers are not used (their 1987 English wording has no reuse basis found). The Divine Mercy Chaplet and the novena format are implemented in #1065: see "Divine Mercy" below. Spanish: Project Gutenberg has no pre-1930 Spanish
devotional; the one archive.org candidate opened (Ripalda, *Catecismo y breve
exposición de la doctrina cristiana*, Guatemala 1826, archive.org/details/catecismo1826guat)
has one noisy scan ("Dios te Salve Reyna", broken lines), archaic spelling and
no second scan, so it could not be cleaned to a diff that can be defended, and
nothing Spanish is bundled.

**Novena texts: complete diff and OCR corrections.** Both scans were read in full
as text. Sacred Heart: scan 1 (`prayerbookreligi00lasauoft`) and scan 2
(`prayerbookforrel00lasa`) agree on every word except OCR noise. Holy Name: the
same two scans agree except two OCR marks. Corrections made, all unambiguous:
`ani mated`, `communi cates` (hyphenation lost in scan 1) joined to `animated`,
`communicates`; `loo)` (both scans) to `look`; `Hea; t` / `Hea t` to `Heart`;
`rnoti e` / `moti e` to `motive`; `mdy` to `may`; `Thoit` to `Thou`; `fcr` to
`for`; `granted..` to `granted.`; `you/'` to `you,"`; `-we` to `we`; `wTith` to
`with`; the trailing footnote asterisk and the page's running head `and the Sacred
Heart. 671` dropped. The drop-capital opening word of the Sacred Heart prayer is
garbled in scan 2 (`hpVlVINE`) and missing in scan 1, and is restored as `Divine`
(the shape of the garble). One genuine disagreement: scan 1 `favors, O Jesus!`,
scan 2 `favors. O Jesus!`; scan 1 (comma) is used. Not independent of OCR, so
read against the page images if a defect is reported. Cross-check: *My Prayer
Book* (Lasance, Benziger 1908, archive.org MyPrayerBookHappinessInGoodness, p. 531)
has a Holy Name novena that is a later edited version (35 word-level
differences from the 1904 text, genuine edition changes rather than OCR), so the
1904 text is the one bundled. The Sacred Heart novena is not in that book. The
windows are Bede's own choice: the Sacred Heart's nine days end the day before the
feast (the book: Friday after the octave of Corpus Christi, Easter + 68 days),
and the Holy Name's are December 25 to January 2.

**Reference-only sources (not bundled).** Looked at 2026-12-13 through a
research fetch tool that returns page excerpts (direct requests to vatican.va
are blocked from the build sandbox), so **no complete text of any of these was
compared programmatically**, and none was copied. They sit in
`devotions_catalog.REFERENCES` as title, publisher and URL only. The four
statuses are kept apart for each: authenticity (is the source what it says it is:
"Opened" below, and only that the page was identified), transcription (is a copy
accurate: "Complete text diffed", all "No"), reuse (may we reuse this exact
wording and edition: the rights column) and pastoral review (not required, owner
standing rule, never a gate). Only "reuse" is judged in this table, per wording,
translation and edition and never from the hosting site alone, and only an
"established basis" (public domain by date or author, a licence that covers this
use, or another documented lawful basis) may be bundled. Classifications are
quotations and a reading, not legal advice, and none says a permission was
granted.

| Prayer, language | Source, publisher | Opened | Complete text diffed | Reuse (the source's own words) | Open questions |
|---|---|---|---|---|---|
| Sub tuum ("Bajo tu amparo"), Ángelus, Salve, Acordaos, Ave María (es) | Compendio del Catecismo de la Iglesia Católica, Apéndice "Oraciones comunes", vatican.va/archive/compendium_ccc/documents/archive_2005_compendium-ccc_sp.html (Libreria Editrice Vaticana) | Yes, excerpts; the page's own footer was not retrieved | No. Hail Mary and Memorare only were word-compared with the existing Spanish catalog entries (see below) | **Permission required.** Vatican Terms of Use (vatican.va/content/vatican/en/legal-notes.html) §7: "The User is not authorized to modify, publish, transmit, share, assign for use in any capacity, reproduce (beyond the limits specified below), reprocess, distribute, perform, give access to or commercially exploit in any way the Content or services ... of this Portal even in part, in the absence of express written authorization from the DPC." The "limits specified below" allow only social-media sharing and "no commercial exploitation". The catechism index page of the same site reads "Copyright © Libreria Editrice Vaticana". Reading: restricts commercial reuse without written authorization. | Is a written authorization from the Dicastery for Communication / LEV to be sought? |
| Prayers of the Rosary; Rosary mysteries (en) | USCCB, usccb.org/prayer-and-worship/prayers-and-devotions/rosaries/prayers-of-the-rosary and /how-to-pray-the-rosary | Yes, excerpts | No | **Unresolved.** The pages carry only "©2026 United States Conference of Catholic Bishops" and no reuse statement. USCCB's separate liturgical-texts page says "Typically, permission is not granted to post the liturgical texts online"; that page is about liturgical texts and was not read as covering these. Its Hail Holy Queen is a modern wording unlike the 1899 text we hold. | Does USCCB state a rule for prayers (as opposed to liturgical texts)? |
| Catholic Prayers collection (en) | Xavier University, Jesuit Resource, xavier.edu/jesuitresource/online-resources/prayer-index/catholic-prayers | Yes, excerpts | No | **Unresolved.** No rights or terms statement was seen in the excerpts. The page's contents (Sign of the Cross, Our Father, Hail Mary, Creeds, Guardian Angel) are mostly prayers we carry already. | Is there a site terms page, and who is the maintainer of the collection? |
| Novena to the Sacred Heart (en) | My Catholic Life! Inc., mycatholic.life/catholic-prayers/novena-to-the-sacred-heart/ ("Attributed to St. Margaret Mary Alacoque") | Yes, excerpts | No | **Permission required.** mycatholic.life/copyright-permission: "Permission is granted to use content ... to Catholic organizations and to other Christian organizations ... up to 5,000 words ... If your organization/website is for profit or if you use ads on your website, please contact us before use for permission" and "Content may not be sold or distributed for profit in any way without written permission of My Catholic Life! Inc." and "This permission does not authorize ... public display of our works ... including through AI-generated outputs." Separately: "All prayers and quotes on this site are in the public domain, have been used with permission, or have been written by contributors to this site", which does not say which this one is. | Who wrote the text, and is the attribution to St. Margaret Mary reliable? |
| Novena to the Holy Name (en) | Ascension Publishing, LLC, ascensionpress.com/pages/novena-to-the-holy-name | Yes, excerpts | No | **Permission required.** Terms of Service §3: "the content may only be used for personal, educational, or noncommercial purposes; ... none of the content may be altered or modified"; Permissions page: permission not required for "excerpts ... less than 300 words" of "our study programs or books", which this page is not shown to be. | Origin and approval of the text; is it Ascension's own composition? |
| Divine Mercy Chaplet and Novena (en) | Marian Fathers of the Immaculate Conception, marian.org/house/copyright | Yes, full page | n/a, not bundled | **Permission required.** "Written permission is required for all other digital uses other than one-time use by Parishes, for use of the Divine Mercy images, or any content from Marian publications in any digital application or platform." The route: a Permissions Request Form (CopyrightRequestForm.doc, linked from that page), "Allow ten (10) business days for a response." The USCCB's own chaplet page carries Diary excerpts, which the Marians say they control. | Which texts exactly (Chaplet, Novena), which edition of the Diary, and is an application use covered. |

**Spanish Hail Mary and Memorare, cross-check (comparison only; the existing
entries in `prayer_catalog.py` are unchanged).** Word-compared with the
Compendio's wording as retrieved: the Hail Mary differs only in punctuation and
capital ("gracia," / "gracia;", "contigo; bendita tú" / "contigo. Bendita Tú",
final "Amén." / "Amén"). **The Memorare differs in wording**: the catalog is in
the second person plural ("vuestra protección", "vuestro socorro", "desechéis",
"escuchadlas", "acogedlas", "vos"), the Compendio in the singular ("tu
protección", "tu socorro", "deseches", "escúchalas", "acógelas", "ti"), and the
catalog omits "aunque" and "humildes" (the Compendio has "y aunque gimiendo bajo
el peso de mis pecados" and "No deseches mis humildes súplicas"). The owner decides,
with the translator, which form the app should use.

**Divine Mercy: research record (historical; December 2026).** The owner's acceptance of the nine-day format (2026-12-13 UTC (December 12, 10:32 PM CST)) changed the required format; it did not establish rights in the excluded Diary translations. What follows records what was searched and is not a release blocker.
This section is the historical record of the search for the Diary's own wording, made before the owner accepted the intentions-and-Chaplet format. Nothing was sent to anyone, and nothing is marked granted. What has been
researched (opened during this research pass, December 2026):

| Wording / edition | Where opened | Imprint or rights language (verbatim) | Reuse basis |
|---|---|---|---|
| The Chaplet (Diary 474-476), the Novena of Chaplets (Diary 796) and the nine-day Novena with a daily intention (Diary 1209-1229), numbers from thedivinemercy.org/articles/difference-between-chaplet-and-novena | thedivinemercy.org/message/devotions/novena; /articles/day-1-divine-mercy-novena | "The Marian Fathers of the Immaculate Conception of the B.V.M. control copyrights for: 1. The English and Spanish language versions of the Diary of Saint Maria Faustina Kowalska; ... 3. All titles published by Marian Press" | Not a basis: this is the rights holder's own statement for the current English Diary wording |
| Current Marian guidelines for reuse | thedivinemercy.org/house/copyright; marian.org/house/copyright | "No written permission is required for one-time use of excerpts from the Diary ( under 1000 words ) for use in non-profit Parish-based bulletins, worship aids, or cenacle/prayer group handouts." and "Written permission is required for all other digital uses other than one-time use by Parishes, for use of the Divine Mercy images, or any content from Marian publications in any digital application or platform." | Requires written permission for this use (a self-hosted digital application is not a one-time parish handout) |
| Third-party sites printing the Diary wording (divinemercyforamerica.org "Word for Word from the Diary", scosmu.org PDF, divinemercy.net.au) | the pages named | No licence statement seen; they reproduce the Diary wording | Not a basis: public readability is not a grant, and a copy cannot give more than the source has |
| 1944 leaflet "Corona of Mercy" (Chaplet only; 4 scanned leaves, 600 ppi) | archive.org/details/corona-of-mercy-1944 (metadata and `_djvu.txt` opened) | OCR: "Imp.*. Detroit. 6. IV. 1944 (*F) Edward Mooney / Mercy of God Apostolate / The Marian Fathers / Stockbridge, Massachusetts, U.S.A."; no "(c)" or "Copyright" line in the OCR; the item's metadata has no rights field | Unresolved (see below) |
| 1944 leaflet "Jesus, I Trust in Thee!" (picture promises and one prayer; no Chaplet, no novena; 2 leaves) | archive.org/details/jesus-i-trust-in-thee-1944 | OCR: "Imp.: Detroit. 6. IV. 1944 (-) Edward Mooney / Congregation of Marian Fathers / Eden Hill Stockbridge, Mass."; no copyright line in the OCR | Unresolved; not the novena |

Findings that matter. (1) The 1944 Chaplet wording is a different English translation from the current Marian one (compared by eye in all three prayer lines of the Chaplet; the differences are in word choice and in the closing line), so it is a separate edition with its own basis, and it holds the Chaplet only. (2) The page images could not be viewed with the tools
available, so a copyright line printed on a cover or fold would not show in the OCR;
the scan data (`_scandata.xml`: 4 and 2 leaves) and the page-number file (a "1944"
printing mark on leaf 3 of the Chaplet leaflet) show nothing more. A US work
published in 1944 without a notice would be public domain, but that is not
established until the images are read. (3) The Catalog of Copyright Entries was
searched for the Marian Fathers, "Mercy of God", "Corona of Mercy", "Novena to the
Mercy of God", "Chaplet" (as a devotion), "Divine Mercy", "Faustina", "Eden Hill"
and "Congregation of Marian": no entry in the full text of Books 1944 (`catalogofcopyrig41lib`),
Books 1943 (`catalogofcopyrig40libr`), Books 1945 (`catalogofcopyrig42libr`),
Pamphlets 1943 (`catalogofcopyrig401libr`), Pamphlets 1944 (`catalogofcopyrig411libr`)
and Pamphlets 1945 (`catalogofcopyrig421libr`). An absence in OCR text is not proof
that nothing was registered. (4) The renewal volumes for 1971 and 1972
(`catalogofco1971325112libr`, `catalogofcop197132511l`, `catalogofco1972326112libr`,
`catalogofco1972326112lib`) were too large for the research tool to return, and the
Stanford renewal database would not load, so renewal status was not checked.
Renewals for a 1943 or 1944 work fall in 1971 or 1972, so this is the open check.
(5) The earliest English text of the complete nine-day Novena (Diary 1209-1229) and
the 1943 "Novena to the Mercy of God" (50,000 copies, per marian.org/divine-mercy/marian-connection)
were not found as an openable text; archive.org searches for creator "Marian Fathers"
(1935-1960) and for "divine mercy" or "novena mercy" titles (1930-1964) returned only
the two 1944 leaflets and two unrelated modern items. (6) No standing grant was found:
no Creative Commons or other licence statement on a Marian, Holy See or USCCB page.

Classification: the current English wording of the Chaplet and the nine-day Novena
**requires written permission** for this use (the guidelines say so for digital
applications). The 1944 Chaplet wording is **unresolved**. The nine-day Novena in any
older edition is **not found**. Nothing is established, so nothing is bundled.
Historical note, the shortest lawful path to the Diary wording (an unused alternative, not a release dependency): (a) read the 1944 leaflets' page images for a notice, then the
1971-1972 renewal volumes and the Stanford database for the Marian Fathers; if a
notice-free, unrenewed 1944 edition is confirmed it is a documented basis for that
Chaplet wording only; (b) find an older printing that contains the complete nine-day
Novena and run the same checks on it; (c) otherwise written permission from the
Marian Fathers for the exact wording, using the completed form in
`docs/permissions/DIVINE_MERCY_PERMISSION_REQUEST.md` (archived, unsent). The `DIVINE_MERCY` permission-record gate takes a text only with a complete
grantor, date, scope and reference.

**Divine Mercy, second pass (historical research record): the owner's five sources and three
legal-basis questions.** Facts only; nothing here is a legal conclusion, nothing is
marked granted, nothing was sent, and nothing is bundled. Each source was
retrieved with the research fetch tool in full and read from the saved file.
Pastoral review is "not required (owner standing rule)" for every row.

| Source and edition | Authenticity | Transcription | Reuse basis |
|---|---|---|---|
| (1) saint-faustina.org/novena-to-the-divine-mercy/ (Congregation of the Sisters of Our Lady of Mercy; page dated 19 Jan 2015, retrieved in this research pass, the full nine-day novena on one page) | The page cites "Diary 796" and "(1209-1229)"; no translator or edition credit anywhere on it; footer only "© Congregation of the Sisters of Our Lady of Mercy · ISMM New website". No terms or licence page was found; the footer links lead to a privacy policy and cookie policy only. | Compared by eye against the 1987 Marian wording (below): the same English translation with edits (it leaves out the verse stanzas between the prayers and changes a few words and the closing of some days). It is therefore a modified copy, not a distinct translation. Not diffed word for word. | Unresolved, leaning on the Marian rights claim: the page states the Congregation's copyright for the site, says nothing about reuse of text, and its wording derives from the Marian translation. Image permissions (the page's picture) are separate and not at issue. |
| (2) marian.org/house/copyright and thedivinemercy.org/house/copyright (retrieved 2026-12-13) | The rights holder's own statement | n/a | Unchanged from the table above. Added detail: "Written permission is required to use content from Marian print publications, prayer cards, pamphlets and books (including St. Faustina's Diary) greater than 10% of the total content of your print publication" and, above 50%, "we will NOT grant permission under any circumstances" (these are print rules; Bede's use falls under the digital-application rule quoted above). |
| (3) catholicnovenaapp.com/novenas/divine-mercy-novena/ (retrieved in this research pass) | Cites "Diary, Saint Maria Faustina Kowalska, Divine Mercy in My Soul (c) 1987 Congregation of Marians of the Immaculate Conception, Stockbridge, MA 01263. All rights reserved." | Not compared | Its own statement: "I am grateful to the Marians of the Immaculate Conception who have given me permission to have this novena in the Pray Catholic Novena app." That is a grant to that app only. It shows the rights holder gives permission for this wording, and is provenance, not a licence for Bede. |
| (4) usccb.org/prolife/divine-mercy-sunday (retrieved 2026-12-09 by the fetch tool) | USCCB page; links to thedivinemercy.org for the novena | Not compared | Structure facts only: "Jesus gave St. Faustina nine intentions for which to pray the Chaplet beginning on Good Friday and ending on the Saturday before Divine Mercy Sunday"; the Chaplet is Diary 474-476 and 687, the Novena of Chaplets Diary 796. The page carries no novena or Chaplet text of its own and no reuse statement was seen; not bundled and not needed. |
| (5) archive.org/details/St.FaustinaKowalskaDiary (retrieved in this research pass; metadata JSON, item page and `_djvu.txt` opened) | The scanned book is the Marian Press edition: title page "Diary of Saint Maria Faustina Kowalska, Divine Mercy in My Soul, Marian Press, Stockbridge, MA 01263, 2005". Its preface (Rev. Richard J. Drabik, M.I.C., Eden Hill, 19 March 1987) credits the translation: first, a literal translation by Adam and Danuta Pasicki; re-translated in part by Archbishop George Pearce, S.M.; reviewed by Fr. Seraphim Michalenko, M.I.C., and others; and finished in 1987. | The OCR text (about 1.3 million characters) was read for the Chaplet (Diary 476) and the whole Novena (1209-1229); used above as the 1987 wording | Unresolved as to the mark, and not approved from it. The item's metadata says `licenseurl: http://creativecommons.org/publicdomain/mark/1.0/` ("Public Domain Mark 1.0"), uploaded 2015-09-23 by the user `kerrysky2014`. No stated basis for the mark appears in the metadata, the description ("Diary of St Faustina Kowalska - Divine Mercy in My Soul") or the scanned copyright pages as OCR'd (no copyright line was found by searching the whole text for "copyright", "reserved" and "1987"). The Marians' own pages claim copyright in this translation. An uploader's mark does not settle that, so it is recorded as a conflict, not a basis. |

Findings that follow. (i) The three Marian-wording sources above (1, the 1987 Diary
and catholicnovenaapp) are one translation, the 1987 Marian Press one; the Marians
state they hold its copyright. The Diary's own preface says "the final translation
thus becomes a personal choice of style and expression on the part of the
translator". (ii) The 1944 leaflets are a different, earlier English text of the
Chaplet and no more. Where they overlap with the 1987 Diary 476 the wording
differs in all three prayer lines. The 1944
text holds no novena.

Legal-basis questions, each kept separate. (a) The Polish original: St. Faustina
died on 5 October 1938. The first printed edition of the complete Polish Diary
appeared in Rome in 1981, prepared as the critical edition for the beatification
process (faustyna.pl/zmbm/dzienniczek, retrieved in this research pass: "Po raz pierwszy
Dzienniczek w języku polskim ukazał się w druku w 1981 roku w Rzymie"; the 1987
preface to the English edition says the Marians "published a critical Polish
edition" after bringing the typescript out of Poland in 1979). Short extracts were
published earlier in booklets: Fr. Sopoćko's 1936 pamphlet *Miłosierdzie Boże*
(imprimatur 30 June 1936, per the Diary's own footnote 136) and the 1937 booklet
with the Chaplet. A rights statement accompanying the Polish text was not found. The
English translations all date from after 1943, and the only pre-1964 English
publications found are the two 1944 leaflets (the Chaplet and one prayer). The
nine-day novena in any pre-1964 edition, Polish or English, was not found.
(b) The Holy See: the Apostolic Penitentiary's decree of 29 June 2002 on indulgences
(vatican.va, retrieved in this research pass) attaches indulgences to devotions in honour of
Divine Mercy and quotes only a short invocation ("Merciful Jesus, I trust in you!");
it does not print the Chaplet or the Novena. No official publication or licensed
liturgical book that carries the Chaplet or Novena wording with stated reuse terms was
found, and vatican.va's own terms were already recorded above as restricting
reproduction. (c) Catalog of Copyright Entries and renewals: the NYPL renewals data
(github.com/NYPL/cce-renewals, `data/1971-1.tsv`, 7,065 rows, and `data/1972-1.tsv`,
6,831 rows, full text read, retrieved in this research pass) holds no row for the Marian
Fathers, Mercy of God Apostolate, Divine Mercy, Faustina, Stockbridge or Eden Hill;
the only matches for "Marian" and "Mercy" are given names and an unrelated book. The
registration volumes searched earlier (Books 1943-1945, Pamphlets 1943-1945) also
hold no entry. The renewal files cover books and pamphlets; their completeness for
pamphlets is stated by NYPL only as "essentially the same sources" as Stanford's
database, which would not load here. A work published with no notice in 1944 needs
no renewal search at all, so the open question for the 1944 leaflets is still the
notice on the physical printing. The leaflets' page images could not be viewed with
the tools available. What can be said from the metadata: the Chaplet leaflet is 4
scanned leaves and the other 2 (scandata), the item metadata has no rights field,
and the OCR of leaf 3 carries "Imp.*. Detroit. 6. IV. 1944 (*F) Edward Mooney /
Mercy of God Apostolate / The Marian Fathers / Stockbridge, Massachusetts, U.S.A."
with no "(c)" or "Copyright" line.

Result. No source above gives the complete nine-day Novena an established reuse
basis for Bede's use. Every opened full text of it is the 1987 Marian translation or
a copy of it, and the Marians' guidelines require written permission for a digital
application. The only independent text found is the 1944 Chaplet, and its basis is
unresolved pending the page images. For the Diary's own 1987 wording the only route found is written
permission from the Marian Fathers (the archived, unsent request in
`docs/permissions/DIVINE_MERCY_PERMISSION_REQUEST.md`), or, for the Chaplet alone,
reading the 1944 leaflets' page images for a notice. The nine-day novena has no older
edition found, so permission is the only route to the Diary's own novena wording; the accepted format does not use it.

**Divine Mercy, third pass (historical research record): two separate requirements, separate rows.**
*Research record only (historical). The owner's acceptance of the nine-day format (2026-12-13 UTC (December 12, 10:32 PM CST)) changed the required format; it did not establish rights in the excluded Diary translations, and the "requires written permission" and "unresolved" statuses below are not release blockers (see "Implemented deliverables and their bases").*
The Chaplet and the complete nine-day novena are two separate required 1.0 deliverables (owner); clearing one never satisfies the other.
Findings below are research leads and are not bundled. Pastoral review is "not
required (owner standing rule)" in every row.

| Requirement | Wording and edition | Authenticity | Transcription | Reuse basis | Status |
|---|---|---|---|---|---|
| The Chaplet (Diary 474-476), required deliverable 1 | 1987 Marian Press wording (also on thedivinemercy.org and saint-faustina.org, same wording; the Congregation's page adds "Imprimatur: Franciszek Cardinal Macharski, Cracow, August 1, 1994") | Opened (Diary text, two websites) | Not diffed against anything bundled; nothing is bundled | Marian rights claim; written permission for digital applications | Requires written permission |
| The Chaplet, required deliverable 1 | 1944 leaflet "Corona of Mercy" (a different English translation) | Opened (see the edition record below) | OCR read, not diffed | Unresolved: see "what the basis needs" below | Unresolved |
| The complete nine-day novena (Diary 1209-1229), required deliverable 2 | 1987 Marian Press wording, and copies of it (saint-faustina.org with edits) | Opened | Not diffed against anything bundled | Marian rights claim; the Congregation's site gives no reuse terms | Requires written permission, or an independent translation (not commissioned) |
| The complete nine-day novena | any pre-1964 edition | Not found | n/a | n/a | No source found |

**The 1944 leaflet, as a specific edition.** Title: "CORONA OF MERCY" (the Chaplet,
"For private recitation upon the Rosary beads"). Imprimatur line as OCR'd: "Imp.:
Detroit. 6. IV. 1944 (F) Edward Mooney" (6 April 1944, Archbishop Edward Mooney of
Detroit). Imprint: "Mercy of God Apostolate / The Marian Fathers / Stockbridge,
Massachusetts, U.S.A." Archive.org identifier `corona-of-mercy-1944`, metadata
creator "The Marian Fathers", date 1944, uploaded 2020-07-24 by the user
`Mr.Short94`, 4 scanned leaves at 600 ppi; a companion item `jesus-i-trust-in-thee-1944`
(2 leaves, one prayer and the picture promises, no Chaplet or novena) has the same
imprimatur and the imprint "Congregation of Marian Fathers, Eden Hill, Stockbridge,
Mass." Neither item's metadata states any rights.

**The 1944 leaflet: applicable basis, research questions and findings.** This is
not a legal test and the leaflet is not approved. The basis that could apply to this
particular edition is US public-domain status of a 1944 publication, which depends on
the facts of that edition, not on a scan showing no notice. Research questions for
this edition, with what has been found:

- **Publication and notice.** Was it published in the US in 1944, and did the
  authorised copies carry a notice? Found: a Stockbridge imprint and a Detroit
  imprimatur dated 6 April 1944; one scan, OCR only, no notice in the OCR; page
  images not viewed; no other printing seen. Open.
- **Registration and renewal records.** Found: no entry for the Marian Fathers in the
  OCR of the Catalog of Copyright Entries book and pamphlet volumes for 1943-1945, and
  no row in the NYPL renewal data for 1971 and 1972 (the Stanford database would not
  load). These are findings, and OCR is imperfect.
- **Underlying work.** The leaflet's text is an English translation of prayer text
  that St. Faustina recorded in Polish (the Chaplet dated 13-14 September 1935,
  Diary 474-476). What rights attach to the Polish text, and whether any attach to
  this translation, is not established. Who made the 1944 translation is not known:
  no translator is named; the publisher is the Marian Fathers (Mercy of God
  Apostolate, Stockbridge).
- **Result.** Candidate for the Chaplet, edition-specific assessment still open (see the additions below). It does nothing for the nine-day novena.

**More early English Chaplet editions found (historical research record), as separate editions.**

| Edition | Evidence | What it adds |
|---|---|---|
| "Jesus Christ King of Mercy", archive.org `jesus-christ-king-of-mercy-1958`, full OCR opened | Description "Divine Mercy Chaplet"; creator field "Diocese of Monterey-Fresno, CA", date 1958-09-24; OCR: "Imprimatur: (September 24, 1958) Aloysius J. Willinger, C.Ss.R., D.D., Bishop of Monterey-Fresno, California / For more free copies write to Apostolate of Christian Action, P. O. Box 24, Fresno 7, California." No copyright line in the OCR. Uploaded by the same user as the 1944 items. | A US edition from a non-Marian publisher (the Apostolate of Christian Action), 1958, with its own English wording of the Chaplet. Its basis is its own, independent of the Marians' claim over the 1987 translation. "For more free copies" is a distribution invitation, not a licence. Page images not viewed. |
| The Grail (St. Meinrad, Indiana), August 1949, archive.org `sim_marriage-family_1949-08_31_8` | Named by a secondary page (1765sanctumco.com, a retail site) as the source of a small-bead line; the issue exists on archive.org but its text was not opened here | A lead only; the retail page's claim that its text is "word for word" the 1944 card, checked "against her Polish", is not a source and carries no licence |
| Marian history, saint-faustina.org | "Even during the Second World War, the text of the Chaplet of Divine Mercy was published in large editions by the Felician Sisters and Marian Fathers in the USA in Polish and English" | Confirms US wartime publication by the Marians and the Felician Sisters; no statement about copyright |

Neither the 1944 nor the 1958 edition contains the nine-day novena.

**Implemented deliverables and their bases.**

| Deliverable | What is served | Basis |
|---|---|---|
| Divine Mercy Chaplet | The 1958 leaflet's "CHAPLET OF MERCY" text (English) | The reasoned basis recorded above (US leaflet of 1958, free copies, no notice in the scan, no CCE entry found); a reasoned basis, not a certainty |
| Divine Mercy Novena — daily intentions with the Chaplet | For each of nine days, that day's intention in Bede's words, then the Chaplet above; Good Friday through the Saturday before Divine Mercy Sunday | Intentions are the devotion's subject matter in Bede's own words, checked against thedivinemercy.org and saint-faustina.org; the Chaplet part rests on the basis above. The Diary's daily prayers are not included. |

Product boundaries for both: Catholic selection AND Saints & Catechism in the saved plan; Morning Time or Saints & Catechism only; English text never in a Spanish session; an invitation, never pressure or a promised outcome; Bede never asks for private intentions; no tracking or scoring of prayer. `tests/test_divine_mercy_plumbing.py` holds them.

**Spanish (reviewed and live).** The Chaplet and the nine intentions are served in Spanish sessions from `DIVINE_MERCY_ES`: an AI translation, owner-directed, of the 1958 English text and Bede's own intentions, reviewed line by line and confirmed by the owner with no wording changes on 2026-12-13 UTC (`docs/translation/DIVINE_MERCY_ES_FOR_REVIEW.md`, recorded in each entry's `reviewer`). Same gates as English; never English in a Spanish session or Spanish in an English one.

**Chaplet: bundled from the 1958 edition.** Edition: the leaflet "Jesus Christ King of Mercy" (imprimatur 24 September 1958, Aloysius J. Willinger, C.Ss.R., Bishop of Monterey-Fresno; free copies from the Apostolate of Christian Action, P. O. Box 24, Fresno 7, California; the archive item's metadata names the Diocese of Monterey-Fresno); Internet Archive `jesus-christ-king-of-mercy-1958`; 2 scanned leaves. Reused text: the "CHAPLET OF MERCY" section only (the "A PRAYER FOR SOULS" above it is not used). Checked: two OCR text layers of the scan (the DjVu text and the PDF's text layer; both derive from the same images, so they are not independent) agree except for "(10. times)" against "(10 times)" and spacing of ". . ."; both read "and" as "ond" (twice), corrected; curly quotes made straight; a line-end hyphen joined. No copyright line in either layer. The Catalog of Copyright Entries, Third Series, Books and Pamphlets July-December 1958 (`catalogofcopyrig3121libr`, full text, 6.4 million characters) has no entry for the title, "King of Mercy", "Christian Action" as a claimant, or "Mercy of God"; the 1986 renewal records were not reached, and a notice-free unregistered 1958 leaflet would need none. Page images were not viewable. Why it is a reasonable basis: a US leaflet of 1958 distributed as free copies, with no notice in the scanned text and no registration found. Underlying-work note: the prayer is a translation of text St. Faustina recorded in Polish in 1935, first printed in Krakow in 1937; this edition's translator is not named. Not a certainty, and it covers this edition's wording only. It does nothing for the Novena. The 1944 "Corona of Mercy" is not used: its wording is a different edition from a Marian publisher and the 1958 edition is the stronger basis (non-Marian publisher, free distribution).

Status after this change: the **Divine Mercy Chaplet** is bundled (English only, with the existing devotions gates). The **Divine Mercy Novena — daily intentions with the Chaplet** is bundled as the devotion's structure: the nine intentions named in Bede's own words, each followed by the Chaplet, with the calendar computed from Easter. It is not the Diary's novena wording. The nine intentions were checked against two independent opened sources (thedivinemercy.org/message/devotions/novena and saint-faustina.org/novena-to-the-divine-mercy/, opened in this research pass); the USCCB page (usccb.org/prolife/divine-mercy-sunday) confirms there are nine and the Good Friday to Saturday calendar but does not list them. The novena is offered only when the Chaplet entry is also cleared. `docs/permissions/DIVINE_MERCY_PERMISSION_REQUEST.md` is archived, unsent, not needed for the accepted 1.0 format.

**Standing grants and licences searched (historical research record).** None found.

| Where | Verbatim language | Reading |
|---|---|---|
| thedivinemercy.org/house/copyright | "E-books and digital applications for sale or for free distribution require permission and may require a license and royalty payment." | A permission and possible royalty is expected for exactly this use |
| thedivinemercy.org/app (the official Divine Mercy App page) | "Copyright (c) 2026 Marian Fathers of the Immaculate Conception of the B.V.M. All rights reserved." | No open-use statement; the app offers the Chaplet and "Novena to Divine Mercy" to its own users |
| thedivinemercy.org Chaplet PDF | "Reprinted from TheDivineMercy.org. (c) Marian Fathers of The Immaculate Conception." | A copyright line on a reprint sheet; no licence |
| thedivinemercy.org/house/fair-use-policy | Could not be read (the site returned a verification wall) | Not assessed |
| saint-faustina.org Chaplet and Novena pages, privacy policy | Footer "(c) Congregation of the Sisters of Our Lady of Mercy"; Chaplet page ends "Translated by Iwona Franceschini"; privacy policy opened, no reuse statement; no terms or legal page found | No licence; the Chaplet wording equals the 1987 Marian wording |
| vatican.va, Apostolic Penitentiary decree of 29 June 2002 | Quotes only "Merciful Jesus, I trust in you!" | Does not print the Chaplet or Novena |
| A Creative Commons or other open licence on a diocesan or other site | None found in the searches run | Not found |

**Spanish.** Nothing Spanish is bundled for the new prayers. The package for a
professional native-speaker translator is `docs/translation/SPANISH_DEVOTIONS_BRIEF.md`.
A delivered, reviewed text is added to `SPANISH_DEVOTIONS` with its translator,
credentials, reviewer, date and rights record; an entry missing any of them is
never served (tested). **Facts worth knowing, not gates:** the English texts are
1844 and 1899 translations in "thee/thy" wording; the hour-to-prayer mapping,
the closing-prayer choice, the litany-by-month choice and the invitation wording
in the prompt are Bede's own design choices, not from a source.

**Attribution.** Every bundled text carries an attribution record in the data
itself (`ATTRIBUTIONS` in `services/devotions_catalog.py`: title, author, edition,
publisher, source URL, section or page, reuse basis, required notice) and is listed
in `homeschool-api/third_party/CATHOLIC_DEVOTIONS_SOURCES.md`, which ships in the
image with the rest of the API folder. A test fails when a text lacks either.
Any notice a licence requires is carried there verbatim; the public-domain texts
require none.

Rules for adding a prayer: only from a source you opened, record its edition,
section, URL, date and the four statuses (authenticity, transcription, reuse basis,
pastoral review, none inferred from another) in the tables above, add no Spanish text
without an opened Spanish source, and never add a counter, tool or record of a
child's prayer. `tests/test_catholic_devotions.py` holds the structure; it does
not prove the transcription or that the selection is appropriate.

### 7. Classical languages — `services/latin_catalog.py`, `services/greek_catalog.py`

Verbatim Vulgate anchors and the six foundational terms behind
`Subject.latin` (Fides, Spes, Caritas, Sapientia, Veritas, Ora et Labora),
plus per-stage shared-Christian vocabulary. Same weekly calendar rotation
as poetry. Three rules specific to this file, all of them enforced by
`tests/test_latin_catalog.py`:

- **Every Latin text must be checked against a published Vulgate edition
  before it lands here** — a stricter bar than the rest of this doc's
  sourcing standard, and stricter than `prayer_catalog.py` was actually
  held to (its docstring records that its texts came from model knowledge
  because a reference site wasn't reachable at the time). Latin is
  inflected: a wrong ending is a wrong meaning, and neither the child nor
  the parent is positioned to catch it. Readings here are the Clementine
  Vulgate's; the two known edition variants are recorded in the module
  docstring so a future editor doesn't "fix" one into the other.
- **Nothing specific to one Christian tradition goes in.** This subject
  exists so a family that holds none of the distinctively Catholic
  doctrines can still teach Latin rooted in the faith; `Subject.saints` is
  where tradition-specific content belongs. Ave Maria, Salve Regina, the
  Sanctus, and the Confiteor are all deliberately absent and should stay
  that way.
- **Attribution gets stated honestly even when it's less tidy.** The
  `ora_et_labora` entry says outright that the motto is a 19th-century
  formulation (Maurus Wolter, 1880) rather than a phrase from St.
  Benedict's Rule, and supplies the sentence that *is* from the Rule to
  quote instead. Anything similar — a beloved phrase whose usual
  attribution doesn't survive checking — gets the same treatment rather
  than a smoothing-over.

Greek adds three rules of its own, on top of all of the above:

- **Never quote a passage where the manuscript traditions differ.** Greek
  has a live and denominationally charged textual divide the Vulgate does
  not: the Textus Receptus (behind the KJV/NKJV) against the modern
  critical text (behind the ESV/NIV/NASB/CSB). A K-12 subject must not
  adjudicate it. Every anchor in `greek_catalog.py` was chosen because both
  traditions read it identically at the phrase quoted — verify that before
  adding a new one, and if a passage has a real variant, pick a different
  passage. Same instinct as Latin's psalm-numbering decision.
- **Transliteration and English are mandatory, never optional.** Any Greek
  a child sees must carry both. Latin needs no equivalent rule; its script
  is already the child's own.
- **Pronunciation is Erasmian and is labelled as a convention, not a
  reconstruction.** Modern and Byzantine pronunciation are closer to the
  living tradition, and an Orthodox or Greek-heritage child may well say
  these words the way their own parish does. The instruction never to
  correct them is load-bearing, not politeness.

Two mappings in `services/ai_service.py` carry the wiring, and they are
deliberately different sets:

- `_CATALOG_NOTE_SUBJECTS` — every subject with its own weekly,
  stage-filtered catalog block (Latin, Greek, Logic), mapped to its
  renderer. All share the signature `(grade, stage, week_salt, today) -> str`.
- `_CLASSICAL_LANGUAGE_SUBJECTS` — the subset that teaches a *language*,
  mapped to its `language_exposure` id. This is what gates the
  Bible-translation note and the own-language-only evidence check.

`Subject.logic` is in the first and not the second, which is the whole
reason they're two mappings rather than one. Adding a language means a row
in both plus a catalog module; adding a non-language catalog subject means
a row in the first only — never another branch in three functions.

### 7b. Logic — `services/logic_catalog.py`

Same fixed-content discipline as the language catalogs, for a sharper
reason: a model asked to invent a syllogism will sometimes produce an
invalid one and label it valid, and catching that error is exactly what
the student is still learning to do. Every syllogism and fallacy example
is fixed, worked out, and carries an explicit verdict.

Three rules specific to this subject, all enforced by
`tests/test_logic_catalog.py`:

- **Nothing here renders for K-2, and the gate is real in four places** —
  `SessionConfig._validate_logic_stage` (drops the subject),
  `subjectsForStage` in `ParentSetup.tsx` (never offers the card),
  `logic_note` (returns `""`), and the absent year-1/2 plans (asserted by
  `tests/test_catalog_coverage.py`). Prompt text alone would not have been
  a gate.
- **Examples stay deliberately dull** — weather, animals, chores,
  homework. An example with real stakes teaches the stakes rather than the
  form, and a family-shaped example teaches a child to audit their
  parents. A test scans every fallacy example for politically, religiously,
  or family-charged material and fails on a hit.
- **The charity guardrails are content, not decoration.** Logic serves
  truth and never winning; Bede never coaches a child in arguing against
  their own parents; Bede rules on no contested political, moral, or
  religious dispute. Each guarantee travels in both the prompt block and
  every year plan, so softening one doesn't quietly soften the feature.

### 7c. Shakespeare recitation — `services/shakespeare_catalog.py`

Passages a parent picks for Art & Music's recitation. Shakespeare's words are in
the public domain; the stored text is the Moby edition as published by MIT
(shakespeare.mit.edu), read line by line, and every passage is compared word for
word with a second edition (Project Gutenberg #100) before it lands. Where the
editions differ in spelling the matcher already treats them as one word; where
they differ in **words**, record the other reading in `variants` (line index to
the whole line) so a child taught from either is never marked as forgetting a
word; where the base text has an evident slip (a stray full stop, two lines run
together), fix it and say so in `corrections`. `min_grade` is the lowest grade
the passage is offered to. Leave out anything a child should not be asked to say
aloud without the play around it, and say why in the module docstring, as it
does for "To be, or not to be" and "Once more unto the breach" (whose "Hold hard
the breath" is an instruction to the speaker's own body).

Most passages now live in `homeschool-api/data/shakespeare/passages.json`, which
`homeschool-api/scripts/build_shakespeare_passages.py` generates. **To add one,
add a row to that script's `SPEECHES` (or `SONNETS`) and run it**
(`python scripts/build_shakespeare_passages.py --cache /some/dir`); never edit the
JSON by hand, since `tests/test_shakespeare_complete.py` fails on any passage the
script did not select. A row names the first and last line by their opening
words, so the line numbers in the output are the edition's own. The script reads
the MIT page, checks every line belongs to the named speaker (a song's singer
goes in `SONGS`, because the MIT pages file a song under the previous speaker's
heading), compares with Gutenberg (#1537 for Pericles), writes each word
difference as a variant, and stops when the editions disagree by more. A slip in
the base text goes in `SLIPS` with its reason; a comparison reading that is
itself a slip goes in `DROPPED_VARIANTS`. Review the printed comparison before
committing. The same test requires a passage from each of the 37 plays, so
removing a play's only passage fails it.

### 7d. Shakespeare scenes — `services/shakespeare_scenes.py`

Short scenes with several speakers for Orator's Studio, where a child takes one
part and Bede reads the others. Same sourcing as 7c: the Moby edition (MIT) is
the stored text, with its speakers and line numbers, compared word for word with
Project Gutenberg #100. A word difference goes in that turn's `variants`; a
difference in who speaks a line is kept as Moby prints it and written in `note`.
Every scene must give at least two parts something to say, and stops where the
next line would ask a child to say something unfit to say aloud on its own (the
casting scene stops before Pyramus is described as a lover "that kills
himself"). The other passages Orator's Studio offers come from 7c, the poetry
and prayer catalogs, and `latin_catalog.py`'s Great Commandment; nothing is
written for the studio itself.

**Guided weekly routes — `services/shakespeare_guided.py`.** Three short steps,
one for each of three weeks, for the Midsummer casting scene and the Julius
Caesar soothsayer scene, in English and Spanish, written for Bede and not taken
from any study guide, question set or answer key. Keyed by the studio passage
id and sent to the screen as `guided` in the passage's full payload (in the
session's language). A step may quote only words that are in the scene's own
turns, and must list each quotation in `quotes`; `tests/test_shakespeare_guided.py`
checks each one against the scene and fails on a quotation mark that is not
declared. Steps never judge a character or a performer, never score or record
anything, and never mention faith; speed and accent are not judged, and
drawing, pointing, typing or a scribe may replace speaking. To add a route for
another scene, add its three steps (both languages) under that scene's
`scene.<id>`. 
**Reading-order guidance — `services/shakespeare_reading_order.py`.** Six plays
carry "the whole play is usually read around grade N" (Midsummer 5, Julius
Caesar 6, The Merchant of Venice 8, Macbeth 10, The Tempest 10, Henry V 11),
sent as `usually_read_around_grade` and a one-sentence `reading_order_note`
(English and Spanish) on each passage and scene of those plays. It is guidance
only: it never changes what is offered (a passage's or scene's own `min_grade`
is the only gate, so a short Macbeth scene is still offered early), and it is
worded as a guide, never a requirement. Provenance: a common reading order,
owner-approved wording; not tied to any school or program. Name no source.

**Reading map — `services/reading_map.py`.** For each turn of a Shakespeare
passage or scene the studio sends `map`: the lines laid out as lines, where
punctuation marks a pause (comma short; semicolon, colon or dash medium; full
stop, question or exclamation long), a line that ends with no mark marked
"run on, keep going", an approximate syllable count per line (one fixed rule,
always labelled approximate), and for grades 6 and up lines whose last letters
match (a spelling check, so it can miss a rhyme that sounds alike). Prose,
told from verse by how it is printed, gets sentence and clause pauses only. A
pace aid (`pace`) gives breath groups and a steady count the child sets; there
is no timer, target speed or score. The compare route adds `pause_help`: where
the text pauses next to where the attempt's own punctuation did, shown only
when the attempt has punctuation, with no count or verdict. Everything is
computed from the catalog's lines; nothing is typed in per passage, there is no
stress or scansion claim, and no dependency. K-2 depth is breathing at the
stops, grades 3-5 add run-on lines and approximate counts, grades 6 and up add
the line-end letters; the studio itself opens in grade 3, so K-2 is for
lesson screens that reuse the map.

### 8. Subject/stage guidance — `services/ai_service.py`

Not a data file — plain Python dicts that are part of the system prompt:

- `_SUBJECT_CONTEXT` (per-`Subject` teaching approach and tone)
- `_STAGE_GUIDANCE` (per-`GradeStage`: foundations/core_mastery/independent)
- `_GRADE_DESCRIPTORS` (per-grade string like "3rd grade")

These are prose, not structured data — editing them is a normal code PR,
same review bar as anything else in that file.

## The curation gate — run it before you open the PR

Everything in this document used to be a paragraph a reviewer had to
remember. `homeschool-api/services/content_curation.py` now enforces the
mechanical parts of it:

```bash
python homeschool-api/scripts/curate_content.py my-submission.json
```

It exits non-zero if anything is blocked, so it drops into a pre-commit hook
or a CI step for a content PR.

What it checks, and where each rule comes from:

| Rule | Comes from |
|---|---|
| Verbatim text must cite a primary source | the sourcing standard above; the constitution's "never fabricate certainty" |
| Verbatim text must be public domain | the one hard rule above |
| Known misattributions are flagged | a real finding — see `ora_et_labora` in `services/latin_catalog.py` |
| Living books must declare `anti_twaddle` | the catalog schema; Charlotte Mason |
| Logic content may not target K-2 | the stage gate enforced in four other places |
| Activities may not involve hazards | `_physical_safety_guardrails()` |
| `scripture`/`latin`/`greek` stay tradition-neutral | those subjects' own inclusivity guarantees |
| No faith-engagement metric, in any field | the constitution's faith rule |
| Declared skills must already exist | see below |
| Ids must be unique within the batch | `tests/test_catalog_data_integrity.py` checks this after commit; this catches it before |

**Passing is not the same as being good content.** The gate catches what a
rule can catch. Whether a book is worth a child's year is a judgment it
cannot make, and a human still reviews that.

### Saying what your content teaches

Every candidate must declare which existing diagnostic skills it exercises,
or state explicitly that it exercises none:

```json
{ "skills": ["oa.multiplication_facts"] }
{ "exercises_no_tracked_skill": true }
```

An empty `skills` list on its own is refused, because it is
indistinguishable from a field nobody filled in.

This is what lets the library grow without the diagnostic drifting away from
it. If content is added freely while the skill maps stand still, Bede ends up
teaching one thing and measuring another — and what a parent actually sees is
their child appearing to fail at material Bede never taught. That is not
hypothetical: it is the drift `tests/diagnostic/test_prep_school_scope.py`
was written for, when the math scope and the year plans had come apart.

**Content may not invent a skill id.** `MasteryProfile` stores
`encrypt_json({skill_id: probability})`, and this codebase has no
`ALTER TABLE` path, so those ids are the only link to a family's accumulated
history. Growing a skill map is a deliberate, separately reviewed change with
its own strictly-additive discipline — never a side effect of adding a poem.

## Adding something — the checklist

1. Confirm which bucket you're in (metadata-only vs. verbatim-public-domain)
   and match its existing schema exactly — copy a neighboring entry as a
   template rather than inventing new fields.
2. Cite your source in a comment/`_comment`, and verify any exact quote,
   date, or title against that primary source, not memory alone.
3. Keep IDs unique (`tests/test_catalog_data_integrity.py`, added alongside
   this doc, checks this in CI — see below).
4. Run the backend test suite: `cd homeschool-api && python -m pytest tests/ -q`.
5. If you added or changed a `Subject`-scoped file (catalog, catechism,
   visual aids, composer works), sanity-check it actually surfaces where
   expected —
   `_get_catalog_context`/`_get_visual_aids_context`/`_get_composer_context`/`_build_subject_prompt`
   in `services/ai_service.py` are the wiring to trace if something added
   doesn't show up in a session.
6. Open a PR — same flow as any other change in this repo (see the root
   `CLAUDE.md`).

## Automated safety net

`tests/test_catalog_data_integrity.py` runs on every push/PR (same CI as
the rest of the backend test suite) and checks, across every catalog file:
every book/visual-aid/composer-work ID is globally unique, every entry has
its required fields non-empty, every `subject` value is a real `Subject`
enum member, every catechism grade key is a plausible `"1"`–`"8"` string,
and every composer-work entry has all three `stage_notes` (`foundations`/
`core_mastery`/`independent`) present and non-empty — so a content PR that
adds a work but forgets one grade band's discussion depth fails in CI
instead of silently falling back to the generic `listening_notes` for that
stage. It exists so a future content PR — from you, or a future Claude
Code session — fails loudly in CI on a malformed entry instead of silently
shipping a broken lookup.
