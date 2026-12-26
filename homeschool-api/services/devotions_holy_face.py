"""
The Novena to the Holy Face, the parts Bede gives word for word, in
services/devotions_catalog.py.

Edition: Rev. Abbe P. Janvier, "Manual of the Archconfraternity of the Holy
Face", translated from the French by Mrs. A.-R. Bennett (Tours: The Oratory of
the Holy Face, 1887; approbation of the Archbishop of Tours, 15 April 1886),
"Novena to the Holy Face (a series of meditations)", pp. 108-142. Scan:
https://archive.org/details/manualofthe-archconfraternityofthe-holy-face (OCR
text read in full, 2026-12-13). Reuse basis: published 1887, public domain in
the United States. Compared word for word with a second, independent copy,
https://www.martinians.org/novena-to-the-holy-face: 27 differences, all
spelling or punctuation, each resolved to the book's reading. Not checked
against the page images: the end of the p. 111 prayer, "all powerful" without a
hyphen, and the Day 6 "holy Face" capital.

Only the opening words, each day's act, virtue and spiritual bouquet, the
ejaculations and the prayer are bundled. The long meditations are not; `theme`
is Bede's own one-line summary of each day's meditation, never quotation. The
book prints the ejaculations and prayer twice in slightly different words: p.
111 (used for days 1-8) and p. 142 (after day 9). The book's guillemets are
straight quotes and its long dashes hyphens here.
"""
# p. 108, "At the commencement say:" (Days 2-9 refer back to p. 108)
HOLY_FACE_OPENING = (
    "Lord, I desire to seek thy Face; do not Thou repel me far from it on "
    "account of my sins; do not remove Thy Holy Spirit from me.\n\n"
    "Let the light of Thy Face shine upon me; teach me in the way of Thy "
    "commandments."
)

# p. 111, headed "EJACULATIONS" in the book (Days 2-8: "Ejaculations and
# prayer, see p. 111").
HOLY_FACE_ASPIRATIONS = (
    "I have called upon thy Face with my whole heart; have pity on me "
    "according to Thy promises.\n\n"
    "Let the light of Thy Face shine upon me. Save me in thy mercy; Lord, I "
    "shall not be confounded because I have called upon Thee."
)

# p. 111, "Prayer."  (The scan's OCR reads "Heaven, Through"; the full stop
# follows the second copy and the capital T. See the md file.)
HOLY_FACE_CLOSING = (
    "God all powerful and merciful, grant we entreat Thee, that, venerating "
    "the Face of Thy Christ, disfigured in his Passion because of our sins, "
    "we may deserve to contemplate it eternally in the splendour of the "
    "glory of Heaven. Through the same Jesus Christ. Amen."
)

# p. 142: the Ninth Day prints its own, differently worded, ejaculations and
# prayer instead of referring back to p. 111.
HOLY_FACE_ASPIRATIONS_DAY9 = (
    "I have entreated Thy Face with my whole heart; have pity on me according "
    "to thy promise. Make the light of Thy Face to shine upon me; save me in "
    "Thy mercy; Lord, I shall not be confounded, because I have called upon "
    "Thee."
)
HOLY_FACE_CLOSING_DAY9 = (
    "Almighty and merciful God, grant, we beg of Thee, that whilst venerating "
    "the Face of Thy Christ, disfigured in the Passion because of our sins, we "
    "may merit to contemplate it eternally in the splendour of its heavenly "
    "glory. Through the same Jesus Christ our Lord. Amen."
)

HOLY_FACE_DAYS = (
    {   # p. 108
        "title": "The Holy Face at Bethlehem.",
        "act_label": "Act of love",
        "act": "If the child Jesus loves you, if his Holy Face gives you the "
               "proof of it, what is it that holds you back? Render to him "
               "love for love.",
        "virtue": "Detach yourself, at least in heart, from all earthly "
                  "things; let Jesus be your treasure!",
        "bouquet": "Dry that first tear; carry away with you that first kind "
                   "smile of the Holy Face, lay it in the deepest part of your "
                   "soul, as a ray of hope, as a spark of love, and say with "
                   "the prophet: \"The light of Thy Face has been shed upon "
                   "us, oh Lord; Thou hast given joy to our heart.\"",
        "theme": "The newborn Christ's Face in the manger gives us its first "
                 "prayer, its first tears and its first smile.",
    },
    {   # p. 112
        "title": "The Holy Face in the midst of the people of Judea.",
        "act_label": "Act of confidence",
        "act": "Everywhere that it showed itself upon earth, the Holy Face "
               "blessed, pardoned, cured, did good. I will call upon it; "
               "wherefore should I not be heard?",
        "virtue": "Be docile to the impressions of grace; - a grace is a "
                  "glance of the Face of Jesus which solicits and urges you. "
                  "Give yourself up to its heavenly influence.",
        "bouquet": "My beloved, show me Thy Face; make Thy voice resound in my "
                   "ears; Thy voice is as sweet as Thy Face is lovely; I "
                   "desire at the same time to see and to hear Thee.",
        "theme": "In His public life Christ's Face drew the crowds, called "
                 "the apostles, and showed mercy to all.",
    },
    {   # p. 116
        "title": "The Holy Face on Tabor.",
        "act_label": "Act of hope",
        "act": "Yes, I know it; my Redeemer is living: I shall see him one "
               "day with my eyes, in his glory, myself and not another; this "
               "is the hope which is laid up in my bosom.",
        "virtue": "Fidelity in obeying the divine commandments. \"Speak, "
                  "Lord, Thy servant hearkens.\"",
        "bouquet": "\"It is good for us to be here.\" Say these words in "
                   "presence of the Tabernacle, at the foot of the altar; "
                   "there is your Tabor, for the immortal and glorious Face of "
                   "Jesus is, through the Eucharist, present to the eyes of "
                   "your faith; make it the object of your delights and of "
                   "your joys.",
        "theme": "At the Transfiguration the Face shines in glory, Moses and "
                 "Elias speak with Him, and the Father commands: hear Him.",
    },
    {   # p. 121
        "title": "The Holy Face in the garden of Olives.",
        "act_label": "Act of abandonment",
        "act": "Offer yourself wholly to God in order never to do aught save "
               "his adorable will; make the offering in union with Jesus "
               "praying in the garden.",
        "virtue": "Do penance; excite yourself to contrition for your own "
                  "sins and for those of others; accept, in a spirit of "
                  "expiation the trials of life and the bitter sorrows it may "
                  "please God to send you.",
        "bouquet": "My food, that is to say, my joy and my delight, are to do "
                   "the will of my Father who is in heaven.",
        "theme": "In the agony in the garden the sorrowful Face bows to the "
                 "ground, an angel comforts Him, and we learn to offer "
                 "ourselves to God's will.",
    },
    {   # p. 124
        "title": "The Holy Face in the house of Caiphas.",
        "act_label": "Act of contrition",
        "act": "Lord, turn away Thy Face from my sins, and blot out all my "
               "iniquities. I detest them and desire to make reparation for "
               "them.",
        "virtue": "Have the courage of your faith, do not fear the eyes and "
                  "the words of men, when there is a question of a duty to be "
                  "fulfilled or of a fault to be avoided.",
        "bouquet": "\"Jesus looked at Peter, and Peter wept bitterly.\"",
        "theme": "On the night of the Passion the Face is struck and mocked, "
                 "and one look from it brings Peter to repentance.",
    },
    {   # p. 128
        "title": "The Holy Face at the praetorium of Pilate.",
        "act_label": "Act of offering",
        "act": "Oh Jesus, my king and my God, behold my mind with its "
               "thoughts, my heart with its affections, my will with its "
               "tendencies, behold my soul and my body; I put them wholly and "
               "entirely under the empire of Thy Holy Face, reign over me for "
               "evermore.",
        "virtue": "Make all the desires and ill regulated movements of your "
                  "heart and mind which may offend the holy Face and renew "
                  "its sufferings, to die in you by means of mortification.",
        "bouquet": "Can a member be fastidious and sensual under a Head that "
                   "is crowned with thorns?",
        "theme": "Scourged, crowned with thorns and shown to the crowd, the "
                 "Face suffers humiliation and is owed our honor.",
    },
    {   # p. 132
        "title": "The Holy Face on the path to Calvary.",
        "act_label": "Act of charity",
        "act": "Love the Holy Face and have compassion on the outrages it was "
               "made to suffer; love your wandering brethren, and pray to God "
               "to spare and convert them.",
        "virtue": "Let zeal for reparation inflame you; exercise it by "
                  "communions, by your prayers, by your words, by your "
                  "example, by all the means with which the sight of evil "
                  "committed ought to inspire you.",
        "bouquet": "\"I want Veronicas,\" said our Lord to Marie de Saint "
                   "Pierre. - \"My daughter, take my Face as a precious coin "
                   "wherewith to pay to my Father the debts of His justice.\"",
        "theme": "On the way of the Cross Veronica wipes the Face, a pattern "
                 "for making reparation to it.",
    },
    {   # p. 135
        "title": "The Holy Face on the Cross.",
        "act_label": "Act of generous love",
        "act": "My God, I forget the injuries which have been inflicted on "
               "me; I pardon all those who have offended me in any way "
               "whatever; I love them sincerely, I pray for them, and I "
               "entreat thee to save them.",
        "virtue": "Bear the injuries inflicted on you and the coldness shown "
                  "you by your neighbour, accept all that is painful in them "
                  "to your heart and mind in reparation for what the Holy "
                  "Face has suffered.",
        "bouquet": "God our protector, cast Thine eyes upon the Face of Thy "
                   "Christ.",
        "theme": "On the Cross the Face asks the Father's pardon for us, "
                 "pleads for mercy, and teaches us to forgive.",
    },
    {   # p. 139
        "title": "The Holy Face on the day of the Resurrection.",
        "act_label": "Act of desire",
        "act": "When shall I go and appear before the Face of my God? When "
               "shall I see him face to face?",
        "virtue": "Detach yourself, little by little, from the deceptive and "
                  "passing joys of this world; seek the treasures of Heaven "
                  "where the risen Jesus awaits you.",
        "bouquet": "May I expire thirsting with an ardent thirst to see the "
                   "desirable Face of our Lord, Jesus Christ. (Last words of "
                   "Mr Dupont.)",
        "theme": "The risen Face shines in glory, gives joy to the apostles, "
                 "and will be praised for ever in heaven.",
    },
)
