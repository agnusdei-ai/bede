# Spanish devotions: brief for a professional translator

Status: nothing in this brief has been translated or bundled. Bede ships these
prayers in English only. This file is the package for a **professional human
translator who is a native Catholic Spanish speaker**.

## Who must do this work, and what must not be done

- The translation must be done by a professional human translator who is a
  native Spanish speaker, practising Catholic, and familiar with Mexican
  devotional and liturgical Spanish. A priest or catechist reviews it afterwards
  (checklist below).
- **No machine translation, and no translation by the people building the
  software, may be used or bundled.** A text produced that way will be rejected.
- **Where an approved Spanish text already exists** (for example the Compendio
  del Catecismo de la Iglesia Católica, Apéndice "Oraciones comunes", which has
  the Ángelus, Salve, Bajo tu amparo and Acordaos), prefer citing it, **but only
  if written permission to reuse it in a commercial product is obtained first.**
  Its Terms of Use (vatican.va/content/vatican/en/legal-notes.html, section 7)
  do not allow reproducing or commercially exploiting its content without
  express written authorization from the Dicastery for Communication. Without
  that permission, a translator must produce an independent translation and may
  not copy the Compendio.

## Target

- Mexican Spanish (the app's `es` locale is deliberately Mexican, not
  pan-Hispanic neutral), in the traditional devotional and liturgical register a
  Mexican parish uses, so that a child hears the prayer as prayed at home and at
  Mass. Keep stage directions, versicles and responses (V./R.) and the "Let us
  pray" form that the English has.
- Conventions already in the app: the Hail Mary opens "Dios te salve, María"
  (not a word-for-word "Salve, María"), and the Spanish text is the prayer as the
  Spanish-speaking Church prays it, not a literal rendering.
- **Question for the reviewer: second-person form of the Memorare.** The catalog's
  Spanish Memorare is in the second person plural ("vuestra protección",
  "vuestro socorro", "desechéis", "escuchadlas", "acogedlas", "vos"). The
  Vatican Compendio's Spanish "Acordaos" is in the singular ("tu protección",
  "tu socorro", "deseches", "escúchalas", "acógelas", "ti"), and has "aunque" and
  "humildes" where the catalog does not. Which form should a Mexican family hear,
  and should the new prayers (which address Mary directly: Salve Regina, Sub tuum,
  the litanies) use "tú" or "vos/vuestro"? Please state the choice and keep every
  new prayer consistent with it.

## Deliverables (each prayer, with its record)

For every prayer: the Spanish text, plus **translator name and credentials,
date, reviewer (name and role), and a rights statement** that is either a
work-for-hire or assignment to the project's owner, or a licence that expressly
allows bundling the text in a commercial software product. Without all of these
the text cannot be used: the catalog refuses an entry with any of them missing
(`SPANISH_DEVOTIONS` in `homeschool-api/services/devotions_catalog.py`).

## Review checklist (native speaker and priest/catechist)

- [ ] Wording is the prayer as prayed in Mexican parishes, not a literal translation
- [ ] Second-person form is decided and consistent across all prayers
- [ ] Doctrine is accurate (intercession of Mary and the saints; the novena is
      prayer for a good end, with no promised result)
- [ ] Versicles, responses and the closing prayers are complete
- [ ] Spelling, accents and punctuation are correct and suitable to read aloud
- [ ] The text can be read aloud by a child's voice without ambiguity (Bede's
      voice reads these lines)
- [ ] Translator record, date and rights statement are complete

## English source texts

Each English text below is copied from a public-domain book, compared with a
fresh download of that book, and is the text to translate. Hail Mary and Memorare
are not in this list: they already have a Spanish text in the catalog.


### Salve Regina (Hail, Holy Queen)

Source: Albert A. Lings, Our Monthly Devotions (Benziger, 1899), Project Gutenberg #50739; Lings 1899 (Gutenberg #50739), "The Salve Regina". URL: https://www.gutenberg.org/cache/epub/50739/pg50739.txt

```
Hail, holy Queen, Mother of mercy, our life, our sweetness, and our hope. To thee do we cry, poor banished children of Eve; to thee do we send up our sighs, mourning and weeping in this valley of tears. Turn, then, most gracious advocate, thine eye of mercy towards us, and after this our exile, show unto us the blessed fruit of thy womb, Jesus; O clement, O pious, O sweet Virgin Mary.
V. Pray for us, O holy Mother of God.
R. That we may be made worthy of the promises of Christ.
```

### We fly to thy patronage (Sub tuum praesidium)

Source: Albert A. Lings, Our Monthly Devotions (Benziger, 1899), Project Gutenberg #50739; Lings 1899 (#50739), the Anthem closing the Litany of the Blessed Virgin. URL: https://www.gutenberg.org/cache/epub/50739/pg50739.txt

```
We fly to thy patronage, O holy Mother of God! Despise not our petitions in our necessities, but deliver us from all dangers, O ever glorious and Blessed Virgin.
```

### The Angelus Domini

Source: William Gahan, The Complete Manual of Catholic Piety (1844), Project Gutenberg #62988; Gahan 1844 (Gutenberg #62988), "The Angelus Domini" (the Hail Marys, written "Hail, Mary, &c." in the book, are the existing Hail Mary). URL: https://www.gutenberg.org/cache/epub/62988/pg62988.txt

```
1. The Angel of the Lord declared unto Mary: and she conceived of the Holy Ghost. (Then the Hail Mary.)
2. Behold the handmaid of the Lord: May it be done unto me according to thy word. (Then the Hail Mary.)
3. And the word was made Flesh: And dwelt among us. (Then the Hail Mary.)
Let us pray. Pour forth, we beseech thee, O Lord, thy grace into our hearts, that we, to whom the incarnation of Christ thy Son was made known by the message of an angel, may, by his passion and cross, be brought to the glory of his resurrection: through the same Christ our Lord. Amen.
```

### Novena in Preparation for Christmas

Source: Albert A. Lings, Our Monthly Devotions (Benziger, 1899), Project Gutenberg #50739; Lings 1899 (#50739), "Novena in Preparation For Christmas" (prayed Dec 16 to 24). URL: https://www.gutenberg.org/cache/epub/50739/pg50739.txt

```
1. Eternal Father, I offer to Thy honor and glory, and for my own salvation, and for the salvation of all the world, the mystery of the birth of our divine Saviour. Glory be to the Father, etc.
2. Eternal Father, I offer to Thy honor and glory, and for my eternal salvation, the sufferings of the most holy Virgin and of St. Joseph in that long and weary journey from Nazareth to Bethlehem; I offer Thee their anxiety of heart when they found no place wherein to shelter themselves, when the Saviour of the world was to be born. Glory be to the Father, etc.
3. Eternal Father, I offer to Thy honor and glory, and for my eternal salvation, the stable where Jesus was born, the hard straw which served Him for a bed, the cold He suffered, the swaddling-clothes which bound Him, the tears He shed, and His tender infant cries. Glory be to the Father, etc.
4. Eternal Father, I offer to Thy honor and glory, and for my eternal salvation, the pain which the holy Child Jesus felt in His tender infant body when He submitted it to the keen knife of circumcision; I offer Thee that precious blood which then first He shed for the salvation of the whole race of man. Glory be to the Father, etc.
5. Eternal Father, I offer to Thy honor and glory, and for my eternal salvation, the humility, mortification, patience, charity, all the virtues of the Child Jesus; and I thank Thee, and I love Thee, and I bless Thee without end, for this ineffable mystery of the incarnation of the divine Word. Glory be to the Father, etc.
V. The Word was made flesh.
R. And dwelt among us.
Let us pray. O God, Whose only-begotten Son was made manifest to us in the substance of our flesh; grant, we beseech Thee, that through Him our souls may be inwardly renewed, Whom our eyes have seen externally like unto ourselves; Who livest and reignest with Thee forever and ever. Amen.
```

### Litany of the Holy Name of Jesus

Source: Albert A. Lings, Our Monthly Devotions (Benziger, 1899), Project Gutenberg #50739. URL: https://www.gutenberg.org/cache/epub/50739/pg50739.txt (offered in January)

```
Lord, have mercy on us.
Christ, have mercy on us.
Lord, have mercy on us.
Jesus, hear us.
Jesus, graciously hear us.
God the Father of heaven, Have mercy on us.
God the Son, Redeemer of the world, Have mercy on us.
God the Holy Ghost, Have mercy on us.
Holy Trinity, one God, Have mercy on us.
Jesus, Son of the living God, Have mercy on us.
Jesus, splendor of the Father, Have mercy on us.
Jesus, brightness of eternal light, Have mercy on us.
Jesus, king of glory, Have mercy on us.
Jesus, sun of justice, Have mercy on us.
Jesus, Son of the Virgin Mary, Have mercy on us.
Jesus amiable, Have mercy on us.
Jesus admirable, Have mercy on us.
Jesus, the powerful God, Have mercy on us.
Jesus, father of the world to come, Have mercy on us.
Jesus, angel of the great council, Have mercy on us.
Jesus, most powerful, Have mercy on us.
Jesus, most patient, Have mercy on us.
Jesus, most obedient, Have mercy on us.
Jesus, meek and humble of heart, Have mercy on us.
Jesus, lover of chastity, Have mercy on us.
Jesus, lover of us, Have mercy on us.
Jesus, God of peace, Have mercy on us.
Jesus, author of life, Have mercy on us.
Jesus, model of all virtues, Have mercy on us.
Jesus, zealous for souls, Have mercy on us.
Jesus, our God, Have mercy on us.
Jesus, our refuge, Have mercy on us.
Jesus, father of the poor, Have mercy on us.
Jesus, treasure of the faithful, Have mercy on us.
Jesus, good shepherd, Have mercy on us.
Jesus, true light, Have mercy on us.
Jesus, eternal wisdom, Have mercy on us.
Jesus, infinite goodness, Have mercy on us.
Jesus, our way and our life, Have mercy on us.
Jesus, joy of the angels, Have mercy on us.
Jesus, king of the patriarchs, Have mercy on us.
Jesus, master of the apostles, Have mercy on us.
Jesus, teacher of the Evangelists, Have mercy on us.
Jesus, strength of martyrs, Have mercy on us.
Jesus, light of confessors, Have mercy on us.
Jesus, purity of virgins, Have mercy on us.
Jesus, crown of all saints, Have mercy on us.
Be merciful. Spare us, O Jesus!
Be merciful, Deliver us, O Jesus.
From all evil, Deliver us, O Jesus.
From all sin, Deliver us, O Jesus.
From Thy wrath, Deliver us, O Jesus.
From the snares of the devil, Deliver us, O Jesus.
From the spirit of fornication, Deliver us, O Jesus.
From eternal death, Deliver us, O Jesus.
From the neglect of Thy inspirations, Deliver us, O Jesus.
Through the mystery of Thy holy incarnation, Graciously hear us, O Jesus!
Through Thy nativity, Deliver us, O Jesus.
Through Thy infancy, Deliver us, O Jesus.
Through Thy most divine life, Deliver us, O Jesus.
Through Thy labors, Deliver us, O Jesus.
Through Thy agony and Passion, Deliver us, O Jesus.
Through Thy cross and dereliction, Deliver us, O Jesus.
Through Thy languors, Deliver us, O Jesus.
Through Thy death and burial, Deliver us, O Jesus.
Through Thy resurrection, Deliver us, O Jesus.
Through Thy ascension, Deliver us, O Jesus.
Through Thy joys, Deliver us, O Jesus.
Through Thy glory, Deliver us, O Jesus.
Lamb of God, Who takest away the sins of the world, Spare us, O Jesus!
Lamb of God, Who takest away the sins of the world, Graciously hear us, O Jesus!
Lamb of God, Who takest away the sins of the world, Have mercy on us, O Jesus!
Jesus, hear us.
Jesus, graciously hear us!
Let Us Pray.
O Lord Jesus Christ, Who hast said, “Ask, and it shall be given you: seek, and you shall find: knock, and it shall be opened to you,” grant, we beseech Thee, to us who ask the gift of Thy divine love, that we may love Thee with our whole heart, in word and work, and never cease from showing forth Thy praise.
Grant, O Lord, that we may have a perpetual fear and love of Thy holy name, for Thou never failest to direct and govern those whom Thou hast instructed in Thy true and solid love, through the same Christ, Our Lord. Amen.
```

### Litany of the Blessed Virgin (the Litany of Loreto)

Source: Albert A. Lings, Our Monthly Devotions (Benziger, 1899), Project Gutenberg #50739. URL: https://www.gutenberg.org/cache/epub/50739/pg50739.txt (offered in May)

```
Lord, have mercy on us.
Christ, have mercy on us.
Lord have mercy on us.
Christ hear us.
Christ, graciously hear us.
God, the Father of heaven, Have mercy on us.
God the Son, Redeemer of the world, Have mercy on us.
God, the Holy Ghost, Have mercy on us.
Holy Trinity, one God, Have mercy on us.
Holy Mary, Pray for us.
Holy Mother of God, Pray for us.
Holy Virgin of virgins, Pray for us.
Mother of Christ, Pray for us.
Mother of divine grace, Pray for us.
Mother most pure, Pray for us.
Mother most chaste, Pray for us.
Mother inviolate, Pray for us.
Mother undefiled, Pray for us.
Mother most amiable, Pray for us.
Mother most admirable, Pray for us.
Mother of our Creator, Pray for us.
Mother of our Saviour, Pray for us.
Virgin most prudent, Pray for us.
Virgin most venerable, Pray for us.
Virgin most renowned, Pray for us.
Virgin most powerful, Pray for us.
Virgin most merciful, Pray for us.
Virgin most faithful, Pray for us.
Mirror of justice, Pray for us.
Seat of wisdom, Pray for us.
Cause of our joy, Pray for us.
Spiritual vessel, Pray for us.
Vessel of honor, Pray for us.
Vessel of singular devotion, Pray for us.
Mystical rose, Pray for us.
Tower of David, Pray for us.
Tower of ivory, Pray for us.
House of gold, Pray for us.
Ark of the covenant, Pray for us.
Gate of heaven, Pray for us.
Morning star, Pray for us.
Health of the sick, Pray for us.
Refuge of sinners, Pray for us.
Comforter of the afflicted, Pray for us.
Help of Christians, Pray for us.
Queen of angels, Pray for us.
Queen of patriarchs, Pray for us.
Queen of prophets, Pray for us.
Queen of apostles, Pray for us.
Queen of martyrs, Pray for us.
Queen of confessors, Pray for us.
Queen of virgins, Pray for us.
Queen of all saints, Pray for us.
Queen conceived without original sin, Pray for us.
Queen of the most holy Rosary, Pray for us.
Lamb of God, Who takest away the sins of the world, Spare us, O Lord!
Lamb of God, Who takest away the sins of the world, Graciously hear us, O Lord!
Lamb of God, Who takest away the sins of the world, Have mercy on us, O Lord!
Anthem. We fly to thy patronage, O holy Mother of God! Despise not our petitions in our necessities, but deliver us from all dangers, O ever glorious and Blessed Virgin.
V. Pray for us, O holy Mother of God.
R. That we may be made worthy of the promises of Christ.
Let Us Pray.
Pour forth, we beseech Thee, O Lord, Thy grace into our hearts, that we, to whom the incarnation of Christ, Thy Son, was made known by the message of an angel, may, by His Passion and cross, be brought to the glory of His resurrection. Through the same Christ Our Lord. Amen.
```

### Litany of the Sacred Heart of Jesus

Source: Albert A. Lings, Our Monthly Devotions (Benziger, 1899), Project Gutenberg #50739. URL: https://www.gutenberg.org/cache/epub/50739/pg50739.txt (offered in June)

```
Lord, have mercy on us.
Christ, have mercy on us.
Lord, have mercy on us.
Christ, hear us.
Christ, graciously hear us.
God the Father of heaven, Have mercy on us.
God the Son, Redeemer of the world, Have mercy on us.
God the Holy Ghost, Have mercy on us.
Holy Trinity one God, Have mercy on us.
Heart of Jesus, Have mercy on us.
Heart of Jesus, hypostatically united with the Word of God, Have mercy on us.
Heart of Jesus, sanctuary of the divinity, Have mercy on us.
Heart of Jesus, temple of the Holy Trinity, Have mercy on us.
Heart of Jesus, abyss of wisdom, Have mercy on us.
Heart of Jesus, ocean of goodness, Have mercy on us.
Heart of Jesus, throne of mercy, Have mercy on us.
Heart of Jesus, treasure inexhaustible, Have mercy on us.
Heart of Jesus, whose plenitude is diffused in us, Have mercy on us.
Heart of Jesus, our peace and reconciliation, Have mercy on us.
Heart of Jesus, model of all virtues, Have mercy on us.
Heart of Jesus, infinitely amiable and most worthy of being loved, Have mercy on us.
Heart of Jesus, fountain of living water springing up to eternal life, Have mercy on us.
Heart of Jesus, love of the celestial Father, Have mercy on us.
Heart of Jesus, atonement for our sins, Have mercy on us.
Heart of Jesus, full of bitterness for our sakes, Have mercy on us.
Heart of Jesus, sad unto death in the Garden, Have mercy on us.
Heart of Jesus, wrung with ignominy, Have mercy on us.
Heart of Jesus, wounded from love, Have mercy on us.
Heart of Jesus, pierced with a lance, Have mercy on us.
Heart of Jesus, drained of Thy blood on the cross, Have mercy on us.
Heart of Jesus, broken with grief on account of our sins, Have mercy on us.
Heart of Jesus, still outraged by ungrateful men in the Most Holy Sacrament of love, Have mercy on us.
Heart of Jesus, refuge of sinners, Have mercy on us.
Heart of Jesus, strength of the weak, Have mercy on us.
Heart of Jesus, comfort of the afflicted, Have mercy on us.
Heart of Jesus, perseverance of the just, Have mercy on us.
Heart of Jesus, salvation of those who hope in Thee, Have mercy on us.
Heart of Jesus, hope of those who die in Thee, Have mercy on us.
Heart of Jesus, sweet support of Thy adorers, Have mercy on us.
Heart of Jesus, delight of all the saints, Have mercy on us.
Heart of Jesus, help in our afflictions, Have mercy on us.
Lamb of God, Who takest away the sins of the world, Spare us, O Jesus!
Lamb of God, Who takest away the sins of the world, Hear us, O Jesus!
Lamb of God, Who takest away the sins of the world, Have mercy on us, O Jesus!
Christ, hear us.
Christ, graciously hear us.
V. Jesus, meek and humble of Heart.
R. Make my heart like unto Thine.
Let Us Pray.
O Lord, almighty Father, eternal God, cast Thine eyes upon Thy beloved Son; accept, we beseech Thee, the satisfaction He offers Thee; be appeased by His divine homage, and mercifully protect us, through the same Christ, Thy Son, Who, being God, livest and reignest with Thee in the unity of the Holy Ghost. Amen.
```

### Rosary guidance (own words, not a source text)

`ROSARY_GUIDE` in `devotions_catalog.py` is guidance written for the tutor in the
project's own words, covering the 15 traditional mysteries (Gahan 1844) and the
five Luminous Mysteries (titles from Rosarium Virginis Mariae 21, not quoted). It
is an instruction to Bede, not text shown to a child; a native speaker should
confirm the mystery names as Mexican families say them (for example "Misterios
Dolorosos" for the Sorrowful Mysteries).

## Existing Spanish texts, for reference (already in the app)

Hail Mary:

```
Dios te salve, María, llena eres de gracia, el Señor es contigo; bendita tú eres entre todas las mujeres, y bendito es el fruto de tu vientre, Jesús. Santa María, Madre de Dios, ruega por nosotros, pecadores, ahora y en la hora de nuestra muerte. Amén.
```

Memorare:

```
Acordaos, oh piadosísima Virgen María, que jamás se ha oído decir que ninguno de los que han acudido a vuestra protección, implorando vuestra asistencia y reclamando vuestro socorro, haya sido abandonado de vos. Animado con esta confianza, a vos también acudo, oh Madre, Virgen de las vírgenes, y gimiendo bajo el peso de mis pecados me atrevo a comparecer ante vuestra presencia soberana. No desechéis mis súplicas, oh Madre del Verbo divino, antes bien escuchadlas y acogedlas benignamente. Amén.
```
