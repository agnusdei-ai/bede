# Catholic devotions: sources and notices

Every prayer, litany and novena Bede can quote in the Catholic devotions feature
is listed here with where it came from and why it may be reused. The same
records are in `services/devotions_catalog.py` (`ATTRIBUTIONS`), which ships in
the application image. A test fails if a bundled text has no record here or
there.

All fifteen entries are in English. Thirteen are public domain in the United States by
their date of publication (1844, 1887, 1899, 1904); the Divine Mercy Chaplet is
treated as public domain on a documented but less certain basis, stated in its record.
None needs a licence notice. No text here was used because of a permission: nothing
was requested or granted.

Not included, on purpose: the Diary's own nine daily novena prayers (the Marian wording has
no established reuse basis), the long meditations of the Holy Face novena (Bede
gives each day's theme in its own words), and any Spanish prayer text beyond the
Hail Mary and the Memorare already in `prayer_catalog.py` and the reviewed Spanish
Divine Mercy texts recorded in `devotions_catalog.py`. See `docs/CONTENT_CONTRIBUTING.md`
section 6b.

## Salve Regina (Hail, Holy Queen)

- Key: `salve_regina`
- Author: Albert A. Lings
- Edition: Our Monthly Devotions, 1899
- Publisher: Benziger Brothers, New York
- Source: https://www.gutenberg.org/ebooks/50739
- Section: Our Monthly Devotions, Salve Regina
- Reuse basis: Public domain in the United States: published 1899, before 1931. Opened and compared in full.
- Notice required by a licence: none required

## We fly to thy patronage (Sub tuum praesidium)

- Key: `sub_tuum`
- Author: Albert A. Lings
- Edition: Our Monthly Devotions, 1899
- Publisher: Benziger Brothers, New York
- Source: https://www.gutenberg.org/ebooks/50739
- Section: Our Monthly Devotions, the anthem 'We fly to thy patronage'
- Reuse basis: Public domain in the United States: published 1899, before 1931. Opened and compared in full.
- Notice required by a licence: none required

## Novena in Preparation for Christmas

- Key: `christmas_novena`
- Author: Albert A. Lings
- Edition: Our Monthly Devotions, 1899
- Publisher: Benziger Brothers, New York
- Source: https://www.gutenberg.org/ebooks/50739
- Section: Our Monthly Devotions, Novena in Preparation for Christmas
- Reuse basis: Public domain in the United States: published 1899, before 1931. Opened and compared in full.
- Notice required by a licence: none required

## The Angelus Domini

- Key: `angelus`
- Author: William Gahan
- Edition: The Complete Manual of Catholic Piety, Dublin, 1844
- Publisher: Dublin (as printed in the 1844 edition)
- Source: https://www.gutenberg.org/ebooks/62988
- Section: The Complete Manual of Catholic Piety, the Angelus Domini
- Reuse basis: Public domain: published 1844. Opened and compared in full.
- Notice required by a licence: none required

## Litany of the Blessed Virgin (Litany of Loreto)

- Key: `loreto`
- Author: Albert A. Lings
- Edition: Our Monthly Devotions, 1899
- Publisher: Benziger Brothers, New York
- Source: https://www.gutenberg.org/ebooks/50739
- Section: Our Monthly Devotions, Litany of the Blessed Virgin (May)
- Reuse basis: Public domain in the United States: published 1899, before 1931. Opened and compared in full.
- Notice required by a licence: none required

## Litany of the Holy Name of Jesus

- Key: `holy_name`
- Author: Albert A. Lings
- Edition: Our Monthly Devotions, 1899
- Publisher: Benziger Brothers, New York
- Source: https://www.gutenberg.org/ebooks/50739
- Section: Our Monthly Devotions, Litany of the Holy Name of Jesus (January)
- Reuse basis: Public domain in the United States: published 1899, before 1931. Opened and compared in full.
- Notice required by a licence: none required

## Litany of the Sacred Heart of Jesus

- Key: `sacred_heart`
- Author: Albert A. Lings
- Edition: Our Monthly Devotions, 1899
- Publisher: Benziger Brothers, New York
- Source: https://www.gutenberg.org/ebooks/50739
- Section: Our Monthly Devotions, Litany of the Sacred Heart (June)
- Reuse basis: Public domain in the United States: published 1899, before 1931. Opened and compared in full.
- Notice required by a licence: none required

## A Favorite Novena to the Sacred Heart of Jesus

- Key: `sacred_heart_novena`
- Author: F. X. Lasance
- Edition: Prayer-Book for Religious, 1904 (imprimatur John M. Farley, 16 May 1904)
- Publisher: Benziger Brothers, New York
- Source: https://archive.org/details/prayerbookreligi00lasauoft
- Section: Prayer-Book for Religious, printed p. 670
- Reuse basis: Public domain in the United States: published 1904, before 1931. Opened and compared against a second independent scan (archive.org prayerbookforrel00lasa).
- Notice required by a licence: none required

## Novena to the Holy Name of Jesus

- Key: `holy_name_novena`
- Author: F. X. Lasance
- Edition: Prayer-Book for Religious, 1904 (imprimatur John M. Farley, 16 May 1904)
- Publisher: Benziger Brothers, New York
- Source: https://archive.org/details/prayerbookreligi00lasauoft
- Section: Prayer-Book for Religious, 'A Little Book of Novenas', printed p. 1005
- Reuse basis: Public domain in the United States: published 1904, before 1931. Opened and compared against a second independent scan (archive.org prayerbookforrel00lasa).
- Notice required by a licence: none required

## Chaplet of Mercy (from the leaflet "Jesus Christ King of Mercy")

- Key: `divine_mercy_chaplet`
- Author: Not named; issued for the Apostolate of Christian Action (translator not identified)
- Edition: Leaflet, imprimatur 24 September 1958 (Aloysius J. Willinger, C.Ss.R., Bishop of Monterey-Fresno)
- Publisher: Apostolate of Christian Action, P. O. Box 24, Fresno 7, California (the address printed for free copies; the archive item's metadata names the Diocese of Monterey-Fresno)
- Source: https://archive.org/details/jesus-christ-king-of-mercy-1958
- Section: The leaflet's "CHAPLET OF MERCY" text (the "A PRAYER FOR SOULS" above it is not used)
- Reuse basis: Treated as public domain in the United States on a reasonable documented basis, not a certainty: a US leaflet of 1958 distributed as free copies, with no copyright notice in either OCR text layer of the scan, and no entry in the Catalog of Copyright Entries Books and Pamphlets for July-December 1958. Underlying work: a translation of prayer text St. Faustina recorded in Polish in 1935 and first printed in Krakow in 1937.
- Notice required by a licence: none required; no copyright notice appears in the scanned text

## Divine Mercy Novena — daily intentions with the Chaplet

- Key: `divine_mercy_novena`
- Author: Intentions in Bede's own words; Chaplet text from the 1958 leaflet (translator not identified)
- Edition: Novena structure (intentions named in Bede's words) + 1958 Chaplet text; the Diary's own daily prayers are not included
- Publisher: Intentions checked against thedivinemercy.org (Marian Fathers) and saint-faustina.org (Congregation of the Sisters of Our Lady of Mercy), and the USCCB page for the count and calendar; Chaplet: Apostolate of Christian Action, Fresno, 1958
- Source: https://www.thedivinemercy.org/message/devotions/novena
- Section: Nine intentions: thedivinemercy.org/message/devotions/novena and saint-faustina.org/novena-to-the-divine-mercy/; calendar: usccb.org/prolife/divine-mercy-sunday; Chaplet: archive.org/details/jesus-christ-king-of-mercy-1958
- Reuse basis: The intentions are the devotion's subject matter, stated plainly in Bede's own words and not copied from any edition; the Chaplet part rests on the 1958 edition's documented basis recorded for divine_mercy_chaplet. This is NOT the Diary's novena wording and must not be presented as it.
- Notice required by a licence: none required; no wording of the Diary's translation is used

## Novena to the Holy Face

- Key: `holy_face_novena`
- Author: Rev. Abbe P. Janvier, translated by Mrs. A.-R. Bennett
- Edition: Manual of the Archconfraternity of the Holy Face, 1887 (approbation of the Archbishop of Tours, 15 April 1886)
- Publisher: The Oratory of the Holy Face, Tours
- Source: https://archive.org/details/manualofthe-archconfraternityofthe-holy-face
- Section: Novena to the Holy Face (a series of meditations), pp. 108-142: opening words, each day's act, virtue and spiritual bouquet, the ejaculations and the prayer
- Reuse basis: Public domain in the United States: published 1887, before 1931. OCR read in full and compared with a second, independent copy (martinians.org); 27 spelling and punctuation differences, each resolved to the book's reading. Not checked against the page images: three small points listed in `services/devotions_holy_face.py`.
- Notice required by a licence: none required

## Night Prayer (from Prayers for Night)

- Key: `night_prayer`
- Author: William Gahan
- Edition: The Complete Manual of Catholic Piety, Dublin, 1844 (James Duffy, Dublin)
- Source: https://www.gutenberg.org/ebooks/62988
- Section: Prayers for Night, printed pp. 40 and 47-48: the opening words, the evening hymn, the prayer before rest, the blessing of the house, the closing words, and the words for one who wakes. Left out, with reasons in `services/devotions_evening.py`: "Another Prayer" (p. 47) and the parts already bundled elsewhere.
- Reuse basis: Public domain: published 1844. Opened and compared in full.
- Notice: none required

## The Nightly Examination of Conscience (from Prayers for Night)

- Key: `evening_examination`
- Author: William Gahan
- Edition: The Complete Manual of Catholic Piety, Dublin, 1844 (James Duffy, Dublin)
- Source: https://www.gutenberg.org/ebooks/62988
- Section: Prayers for Night, printed pp. 39-44: the method, each step's opening words, the short prayers of adoration, thanksgiving and purpose of amendment, and the thanksgiving ejaculation. The adult list of sins (p. 42) is left out; the book's "Pause and examine" is kept as a moment of quiet.
- Reuse basis: Public domain: published 1844. Opened and compared in full.
- Notice: none required

## Prayer to the Guardian Angel (O angel of God, my guardian dear)

- Key: `guardian_angel`
- Author: Albert A. Lings
- Edition: Our Monthly Devotions, 1899 (Benziger Brothers, New York)
- Source: https://www.gutenberg.org/ebooks/50739
- Section: Our Monthly Devotions, October, The Angels, First Day, Prayer
- Reuse basis: Public domain in the United States: published 1899, before 1931. Opened and compared in full.
- Notice: none required
