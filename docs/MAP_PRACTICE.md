# Map practice (K-12)

Short map-reading practice that Bede offers inside a lesson. For the
youngest learners (K-2) it is "home geography": where things are, what a
map is, and how to read a simple one, offered during History, Nature Study
or Living Books. From grade 3 (owner direction 2026-12-08) the same routine
carries on into the map skills older grades are ready for, offered during
History & Geography: grid references, directions and bearings, scale and
distance, a map key, and latitude and longitude.

## What each grade practises

The levels are kept distinct. A child gets the level for the grade saved in
Parent Setup, never one chosen in the request.

| Grade | Level | What it practises | What the map looks like |
| --- | --- | --- | --- |
| K | K | Position words (above, below, left of, right of, next to). A map is a picture seen from above. Following a path on a picture map. | A small picture map, no grid lines, no compass. |
| 1 | 1 | Symbols and a key. The four directions: north, south, east, west. Placing a thing on a map. | A 4 by 4 map with a key and a compass. |
| 2 | 2 | The compass rose and two-step routes. Simple grids ("the well is in square B2"). Land and water. | A 5 by 5 map with lettered columns and numbered rows. |
| 3-5 | 3 | Letter and number grid references on a bigger grid (tap D5, which square is the well in, what is in C2). The eight directions (northeast, southwest...). A scale bar: how far apart two things are. Reading a key: counting the symbols for one thing. | A 6 by 6 map; a compass with all eight points in Together; a scale bar ("1 square = 100 m") or a key. |
| 6-8 | 6 | Four-figure grid references, eastings first, then northings (which grow northward, up the page). Compass bearings in degrees (045°, 270°). Distance along a two-leg route using the scale. Latitude and longitude on a grid ten degrees apart in one hemisphere. | A 6 or 7 square map with numbered columns and rows, a scale bar, or a latitude and longitude grid. |
| 9-12 | 9 | Bearings and back bearings. Ratio scales ("1:50,000, each square is 2 cm on the map"). Latitude and longitude on a grid fifteen degrees apart that crosses the equator and the prime meridian, and how many degrees of latitude separate two places. | A 5 or 7 square map with a ratio scale or a latitude and longitude grid. |

The likely mistakes are among the wrong answers on purpose (reading the row
before the column, giving the northing first, measuring a bearing the wrong
way round, reading the map's centimetres as kilometres, adding latitudes on
either side of the equator), so a right answer means the skill, not a lucky
guess between two odd options.

Continents, oceans and maps of real places in history stay in ordinary
lessons, where Bede uses the sourced picture catalogue. They are never
practice maps.

## The routine: Watch, Together, Your turn

1. **Watch.** The scene tilts from a side view to a view from above, and
   one answer is shown.
2. **Together.** Two questions with hints on screen (a highlighted row,
   column or route, a compass with all its letters). A miss shows the answer
   straight away. Nothing is recorded.
3. **Your turn.** Three questions on new maps with no hints (the compass
   shows north only). The child taps a square or picks an answer. Two
   tries, then the answer is shown and the child moves on.

The frame for the three steps (`components/routine/RoutineShell.tsx`) holds
no lesson logic, so other practice can reuse it.

## How it starts

Bede offers it with the `invite_map_practice` tool, at most once a session,
when a lesson reaches a place, a route or a map. The card and its wording
are written by the server, not the model. The server refuses the tool, both
when it writes the prompt and again when the call arrives:

- K-2: outside History, Nature Study and Living Books.
- Grades 3-12: outside History & Geography.
- A second time in one session, and always in the public demo.

The child can close it at any time and reopen it from the card. Each
question is read aloud in Bede's own voice, the same one as the chat, and
the reading stops when the child closes the practice. With Bede's voice
turned off, nothing is read aloud. See `docs/K2_PRACTICE.md` §7.

## Three rules

1. **No real places.** Bede never asks for a child's street, address or
   neighbourhood. A practice map has no place names, and the answer routes
   accept only a tapped square, one of the offered choices, or spoken words
   matched against those same choices. Nothing typed or said is kept. A
   latitude and longitude grid is a practice grid of numbered lines with the
   same farm symbols on it, not a map of anywhere.
2. **Maps are drawn by code.** `services/map_practice.py` builds every map
   from ten fixed symbols (house, tree, pond, gate, well, barn, bridge,
   rock, flower, bench) plus water, a path, a compass, a scale and grid
   labels, and works out every answer. No model draws a map or decides
   whether an answer is right.
3. **K-2: no map score. Grades 3-12: a geography estimate.**
   - K-2: a "Your turn" question answered correctly adds one row to the work
     ledger (subject area `map_skills`), once. A question that ended with the
     answer shown adds nothing. There is no mastery estimate for K-2 maps.
   - Grades 3-12 follow the K-2 practice rounds' rules (decision 40(b), the
     same as Sound Time and Number Time): right on the first try is one
     ledger row (subject area `geography`, unaided, source `practice_round`)
     and an observation for that skill at weight 0.5 in the geography
     estimate (`services/diagnostic/geography.py`); right on the second try,
     a ledger row (with a hint) and 0.25; answer shown, nothing. No
     early-evidence boost, so no single answer makes a skill secure; two
     right first tries can. One recorded round per sign-in, at most three
     recorded answers in it; "Another map" is practice only.
     With `RETAIN_MASTERY_PROFILES` off, only the ledger rows are written.

   One deliberate difference from Sound Time and Number Time: geography's
   practice answers DO count toward the estimate's evidence count, because
   geography has no in-lesson check-in to wait for. The parent's row says
   "still getting to know" until six recorded answers (two rounds, so at
   least two sittings).

## What is stored

Only the work-ledger rows and, for grades 3-12, the geography row in the
existing encrypted `mastery_profiles` table. No new table. A lesson is
rebuilt from its id each time an answer is checked; the id names the level,
skill, a random number and the day, and is signed for one learner, so it
works for that learner today and tomorrow and for nobody else. Misses within
a lesson, and which round recorded in a sign-in, are held in memory for up
to six hours and never written down.

## What a parent sees

On the Progress page, a K-2 child's map practice appears in the work notes.
From grade 3 there is also a **Geography** row, one line per map skill of
the child's grade band, in teaching order. It never names a place and never
asks where the child lives.

## Routes

- `GET /map-practice/{student}/lesson` returns a new lesson.
- `POST /map-practice/{student}/lessons/{lesson_id}/answers` checks one answer.

Both need a signed-in parent or child with access to that learner and a
consent record for the learner. The demo cannot reach them; the demo's own
Map Practice rounds (`routers/k2_practice.py`'s `/demo/maps` routes) stay
K-2 and record nothing.

## Not built

- Answering by voice inside the practice screen. The server accepts a
  spoken answer; the screen does not yet record one.
- Grades 3-12 in the public demo. Changes there need the owner's sign-off.
- Marketing copy for grades 3-12 Map Practice on the site (needs sign-off).

Tests: `homeschool-api/tests/test_map_practice.py`,
`homeschool-api/tests/diagnostic/test_history_and_geography.py` (the rounds
at grades 3, 6 and 10 over real HTTP), and
`homeschool-tutor/src/components/MapPractice.test.tsx`.
