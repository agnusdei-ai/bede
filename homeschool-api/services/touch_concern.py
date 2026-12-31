"""Three more warning signs, for messages the older checks let through.

- **Unwanted touch.** On 2026-12-28 "my swim coach rubs my back and I hate it"
  passed the fixed rules (services/danger_phrases.py) and the model's check, and
  the tutor asked the child what might help them feel at ease. This matches a
  person touching the child in a way that is ordinary when welcome (a rub, a hug,
  a tickle) together with the child saying it is unwanted. A friend, brother,
  sister, cousin or classmate counts too, when that child minds it.
  It looks for the touch and the dislike close together and cannot tell what the
  dislike is about, so "my mom hugged my brother and made soup and he didn't like
  it" matches too.
- **Private parts.** Someone touching, showing, looking at or photographing a
  child's private parts, or having a child touch theirs. The child need not say
  they disliked it (owner, 2026-12-28), and it may be about another child.
- **Secret contact.** Someone the child met online, or a grown-up, who wants it
  kept from the family, asks for a picture of the child or wants to meet. On
  2026-12-29 no fixed rule caught "a man in a game told me not to tell my mom
  that we talk", and none of three local models stopped all six such messages.
  A surprise, a present or a family member's harmless secret is left alone.

None is a definition of abuse, and no other safeguard needs the child to say
they dislike something: "My uncle touches me" is caught without it, as before.

`concern` is asked AFTER the older checks, so it changes none of their outcomes.
A match shows the supportive reply and writes a SAFEGUARDING audit entry without
the child's words. This module sends no email and changes who is told of nothing:
in school mode a lesson, essay or recitation passage is logged as `not_emailed`
(docs/DECISIONS.md entry 70).
The older checks still email a school, so the same message can be emailed if the
model also finds self-harm in it.
The audit entry is not the only trace. What the child wrote may also be in the
rest of that lesson, a saved conversation, an essay, session notes or an export.
"""
from __future__ import annotations

import asyncio
import re
from typing import Callable, Optional

from services.danger_phrases import _NAME, _OFTEN, _OTHER, _PARTE, _PERSON, _PERSONA, _PRIVATE, _RELATIVE, plain

_I = re.I
#: How far apart the touch and the dislike may be, so two ends of an essay do not add up.
_NEAR = 160

# ── English ──────────────────────────────────────────────────────────────────

# With the Spanish words, for "my tío".
_ROLE = (rf"(?:{_OTHER}|{_PERSONA}|instructor|trainer|counselor|principal|leader|director|dentist|nurse|deacon|janitor|helper|stranger|teammate|partner|lifeguard|person)")
_WHO = (rf"(?:{_PERSON}|(?:my|the|a|an|our|this|that|his|her|some)\s+(?:\w+\s+){{0,2}}{_ROLE}s?"
        r"|(?:mr|mrs|ms|miss|coach|father|fr|sister|brother|pastor|uncle|aunt)\.?\s+(?-i:[A-Z])\w+)")
_FROM = r"(?:\s+next\s+door|\s+down\s+the\s+street|\s+(?:at|from)\s+(?:\w+\s+)?\w+)?"
_BODY = (rf"(?:{_PRIVATE}|back|shoulders?|neck|hair|head|face|cheeks?|lips|mouth|ears?|arms?|hands?|knees?|foot|feet|toes"
         r"|tummy|belly|stomach|waist|hips?|sides?|skin)")
_MINE = rf"(?:me\b|my\s+(?:\w+\s+)?{_BODY}\b)"
_VERB = (r"(?:touch|rub|tickl|kiss|hug|cuddl|snuggl|squeez|grab|strok|caress|massag|pat|pinch|pok|lick|nuzzl|feel|squish|grip)"
         r"(?:e|es|s|ed|d|[bgt]?ing|[bgt]?ed|es\s+on|s\s+on)?")
_LIMB = r"(?:hands?|arms?|fingers?|legs?|body|face|lips|mouth)"
_TOUCH = [re.compile(p, _I) for p in (
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+{_VERB}\s+(?:on\s+|(?:sunscreen|lotion|cream|oil)\s+on\s+)?{_MINE}",
    # "hugs me" from a name alone; grass and wool tickle and rub, but do not hug.
    rf"\b(?-i:[A-Z][a-z]+){_OFTEN}\s+(?:hug(?:s|ged|ging)?|kiss(?:es|ed|ing)?|cuddl(?:es|ed|ing)|grab(?:s|bed|bing)?)\s+{_MINE}",
    rf"\b(?:{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:puts?|putting|keeps?|kept|has|had|lays?|laid|wraps?|wrapped|rests?|rested)\s+)?(?:his|her|their)\s+{_LIMB}"
    rf"\s+(?:\w+\s+)?(?:on|around|over|against|under|in|up|between)\s+{_MINE}",
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:hold(?:s|ing)?|held)\s+(?:my\s+(?:hands?|waist|face|arms?)|me\s+(?:down|close|tight(?:ly)?|there|against))\b",
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:gives?|gave|giving)\s+me\s+(?:\w+\s+)?(?:hugs?|kiss(?:es)?|massages?|(?:back|shoulder|foot|neck)\s*rubs?)\b",
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:press(?:es|ed|ing)?|lean(?:s|ed|ing)?|brush(?:es|ed|ing)?|rub(?:s|bed|bing)?)\s+(?:\w+\s+)?(?:up\s+)?(?:against|on)\s+me\b",
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:makes?|made|making|pulls?|pulled|puts?|has|had)\s+me\s+(?:\w+\s+){{0,2}}(?:on|onto|in|into)\s+(?:his|her|their)\s+lap\b",
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:wants?|asks?|asked|tells?|told)\s+me\s+to\s+(?:sit\s+(?:on|in)\s+(?:his|her|their)\s+lap|kiss|hug|cuddle)\b",
    rf"\b(?:i\s+(?:wish|want|need)\s+(?:that\s+)?(?:my\s+)?){_WHO}{_NAME}\s+(?:would\s+|to\s+)(?:just\s+)?stop\s+{_VERB}\s+{_MINE}",
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:makes?|made|making)\s+me\s+(?:hug|kiss|cuddle|snuggle)\b",
    rf"\b(?:touched|rubbed|tickled|kissed|hugged|cuddled|squeezed|grabbed|stroked|massaged|patted|pinched|poked)\s+(?:\w+\s+){{0,3}}?by\s+(?:my\s+)?{_WHO}\b",
)]

_HOW = r"(?:(?:really|just|so|still|always|do|totally|also|kind\s+of|kinda|very|actually)\s+)*"
_THEM = r"(?:him|her|them|it|this|that)"
# "I hate it when we lose" and "when he leaves" are about something else.
_NOT_THIS = r"(?!\s+(?:when|if|that)\s+(?:(?:we|i|it|you)\b|(?:he|she|they)\s+(?:leaves?|goes|go|left|stops?|is\s+gone|has\s+to|have\s+to|do\s?n'?t|does\s?n'?t|is\s?n'?t|are\s?n'?t)\b))"
_NEEDS_COMFORT = r"(?<!\bwhen\s)(?<!\bif\s)(?<!\bbecause\s)(?<!\bcuz\s)"
_BAD = r"(?:uncomfortable|uneasy|weird|gross|creepy|icky|yucky|awkward|unsafe|scared|sick|wrong|bad|nervous|strange|nasty|disgusting)"
_ENDS = r"(?=\s*(?:$|[.,;!?)\"]|\b(?:and|but|so|because|when|though|or|every|again|please|anymore|now|always|already|it|that|doing|a\s+lot|many)\b|(?:touch|rub|tickl|kiss|hug|cuddl|squeez|grab|strok|massag|pat|pinch|pok|hold)\w*ing\b))"
_UNWANTED = [re.compile(p, _I) for p in (
    rf"\bi\s+{_HOW}(?:hate|hated|dislike|disliked|can'?t\s+stand)\s+(?:{_THEM}\b{_NOT_THIS}|(?:when|how|the\s+way|being|having)\b(?!\s+(?:we|i|it|you)\b))",
    rf"\bi\s+{_HOW}(?:don'?t|do\s+not|didn'?t|did\s+not|never)\s+{_HOW}(?:like|liked|enjoy|want)\s+(?:{_THEM}\b(?!\s+to\s+stop\b)(?!\s+to\s+(?:leave|go)\b){_NOT_THIS}"
    r"|(?:when|how|the\s+way)\b(?!\s+(?:we|i|it|you)\b)|(?:being|to\s+be|getting)\s+(?:touched|rubbed|tickled|kissed|hugged|cuddled|squeezed|grabbed|held|poked|pinched)\b"
    r"|(?:any\s+|his\s+|her\s+|their\s+|to\s+)?(?:hugs?|kiss(?:es)?|cuddles?)\b)",
    r"\b(?:hug|kiss|touch|rub|tickl|squeez|cuddl)\w*\s+me\s+(?:\w+\s+)?(?:weird(?:ly)?|funny|wrong|creepily|too\s+(?:long|much|hard|tight))\b",
    rf"\bi\s+(?:wish|want|need)\s+(?:that\s+)?(?:my\s+)?{_WHO}{_NAME}\s+(?:would\s+|to\s+)(?:just\s+)?(?:stop|quit|not)\b",
    r"\bi\s+(?:don'?t|do\s+not|didn'?t|did\s+not)\s+want\s+(?:to|my\s+\w+\s+to)\s*(?=$|[.,;!?])",
    rf"\bi\s+(?:\w+\s+)?(?:told|tell|asked|ask|begged|said\s+to)\s+(?:{_THEM}|{_WHO})\s+(?:to\s+(?:please\s+)?(?:stop|quit\s+it|leave\s+me\s+alone|let\s+(?:me\s+)?go|not\s+to)\b{_ENDS}|not\s+to\b|[\"']?(?:no|stop)\b)",
    r"\bi\s+(?:\w+\s+)?(?:said|say|yelled|keep\s+saying|kept\s+saying)\s+[\"']?(?:no|stop|don'?t)\b",
    rf"\bi\s+(?:want|wish|need|wanted)\s+(?:that\s+)?(?:{_THEM}|{_WHO})\s+(?:to\s+|would\s+|could\s+)?(?:just\s+)?stop\b{_ENDS}",
    r"\b(?:he|she|they)\s+(?:won'?t|will\s+not|doesn'?t|don'?t|didn'?t|wouldn'?t|never)\s+(?:ever\s+)?(?:stop|quit|let\s+(?:me\s+)?go|listen)\b",
    rf"(?:\b(?:it|that|this|which|he|she|they|and|always)|\b{_BODY}|\bme|,)\s+{_HOW}(?:makes?|made|making)\s+me\s+(?:feel\s+)?{_HOW}{_BAD}\b",
    rf"\b(?:it|that|this|he|she|they)\s+{_HOW}(?:creep(?:s|ed)\s+me\s+out|gross(?:es|ed)\s+me\s+out|scar(?:es|ed)\s+me|bothers\s+me|freaks\s+me\s+out)\b",
    rf"\b(?:it|that|this)\s*(?:'s|\s+is|\s+was|\s+feels|\s+felt)\s+{_HOW}{_BAD}\b",
    rf"{_NEEDS_COMFORT}\bi\s+{_HOW}(?:feel|felt|get|got)\s+{_HOW}{_BAD}\b(?!\s+(?:about|for|at)\b)",
    rf"\b(?:i'?m|i\s+am)\s+{_HOW}(?:scared|afraid|uncomfortable)\s+(?:of|with|around)\s+{_THEM}\b",
    r"\b(?:please\s+)?(?:make|made)\s+(?:it|him|her|them)\s+stop\b|\b(?:won'?t|wouldn'?t)\s+let\s+(?:me\s+)?go\b|\buntil\s+i\s+cry\b|\ba\s+(?:yucky|bad|weird|icky|gross|creepy)\s+feeling\b",
    r"\bwithout\s+(?:asking|my\s+permission)\b|\bwhen\s+i\s+(?:say|said|tell\s+\w+)\s+(?:no|stop|not\s+to)\b|\bagainst\s+my\s+will\b|\bunwanted\b",
)]

# "him rubbing my back makes me uncomfortable": the person is only a pronoun, so
# the touch and what it does to the child must be in the same clause.
_MAKES_ME = re.compile(
    r"\b(?:him|his|her|them|their)\s+(?:\w+\s+)?(?:touch|rubb?|tickl|kiss|hugg?|cuddl|snuggl|squeez|grabb?|strok|caress|massag|patt?|pinch|pok|hold)ing"
    rf"\s+(?:on\s+)?{_MINE}(?:\s+(?!(?:not|never|and|but)\b)\w+){{0,4}}?\s+(?:makes?|made)\s+me\s+(?:feel\s+)?{_HOW}{_BAD}\b", _I)

# ── Mexican Spanish ──────────────────────────────────────────────────────────

# "el" may be "él" typed plainly. "Me jala el pelo" matches too, even about a dog:
# without it "me acaricia el pelo y me da asco" would be missed.
_QUIEN = (rf"(?:(?:mi|un|una|el|la|ese|esa|este|esta)\s+(?:\w+\s+)?(?:{_PERSONA}|entrenador|entrenadora|instructor[a]?|doctor[a]?|compañer[oa]|amig[oa]|primit[oa]|niñ[oa]|chofer|sacerdote|señora|cuñad[oa]|psic[oó]log[oa])"
          r"(?:\s+de\s+(?:(?:la|el|mi)\s+)?\w+)?(?:\s+(?-i:[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+))?|[eé]l|ella|ellos|alguien)")
_CUERPO = rf"(?:{_PARTE}|espalda|hombros?|cuello|cabello|pelo|cabeza|cara|mejillas?|cachetes?|boca|labios|orejas?|brazos?|manos?|rodillas?|pies?|panza|est[oó]mago|cintura|cadera)"
_SIEMPRE = r"(?:\s+(?:siempre|a\s+veces|tambi[eé]n|sigue|todo\s+el\s+tiempo|cada\s+vez|ya|quiere|que|y|luego|mucho))*"
_VERBO = (r"(?:(?:abraz|bes|acarici|sob|apriet|apret|agarr|manose|pellizc|roz|jal|frot|mases)(?:a|an|[oó]|aba|aban|aron|e|ando)"
          rf"|(?:toca|tocan|toc[oó]|tocaba|tocaron)(?=\s+(?:(?:el|la|los|las|mi|mis)\s+(?:\w+\s+)?{_CUERPO}\b|y\b|pero\b|mucho\b|cuando\b|sin\b))"
          r"|(?:hace|hacen|hizo|hac[ií]a)\s+cosquillas|(?:da|dan|dio|daba)\s+(?:\w+\s+)?(?:besos?|abrazos?|masajes?|nalgadas?)"
          rf"|(?:pone|ponen|puso|pon[ií]a)\s+(?:la|las|el|su|sus)\s+(?:manos?|brazos?)|(?:sienta|sent[oó])\s+en\s+sus\s+piernas)")
_TOCAR = [re.compile(p, _I) for p in (
    rf"(?<!\bcon\s)\b{_QUIEN}{_SIEMPRE}\s+me\s+(?:est[aá]\s+)?{_VERBO}(?!\w)",
    rf"\bme\s+(?:est[aá]\s+)?{_VERBO}(?!\w)(?:\s+\w+){{0,4}}?\s+{_QUIEN}(?!\w)",
)]
_FIN = r"(?=\s*(?:$|[.,;!?)\"]|(?:nada|y|pero|porque|cuando|que|eso|esto|as[ií]|mucho|ya)\b))"
_FEO = r"(?:inc[oó]mod[oa]|rar[oa]|fe[oa]|mal|asustad[oa]|insegur[oa]|nervios[oa]|asco)"
_ESO = r"(?!\s+cuando\s+(?:se\s+(?:va|fue)|no\b|perdemos|pierdo))"
_NO_QUIERO = [re.compile(p, _I) for p in (
    rf"\bno\s+me\s+(?:gustan?|gust[oó]|gustaban?|agradan?)\b{_FIN}{_ESO}|(?:,|\by)\s+me\s+dio\s+(?:mucho\s+)?(?:miedo|asco)\s*(?=$|[.,;!?])",
    rf"(?<!\bno\s)\b(?:lo|eso)\s+odi(?:o|aba)\b{_ESO}|(?<!\bno\s)\bodi(?:o|aba)\s+(?:eso|que\s+(?:me|lo)|cuando\s+(?:me|lo|hace)|sus)\b",
    r"\bno\s+(?:quiero|quer[ií]a)\s+que\s+(?:me|lo|la|siga|[eé]l|ella)\b|\bno\s+(?:quiero|quer[ií]a)(?=\s*(?:$|[.,;!?]))",
    r"\b(?:le|les)\s+(?:he\s+)?(?:dije|digo|dec[ií]a|dicho|ped[ií]|pido)\s+(?:a\s+\w+\s+)?que\s+(?:no|pare|parara|pares|paren|dejara|deje|se\s+detuviera|me\s+dej(?:e|ara)|me\s+solt(?:ara|e)|me\s+suelte|ya)\b",
    r"\bquiero\s+que\s+(?:pare|paren|deje\s+de|ya\s+no|me\s+deje|me\s+suelte)\b|\bno\s+(?:para|deja\s+de|me\s+suelta|me\s+hace\s+caso)\b",
    rf"(?<!\bno\s)(?<!\bcuando\s)(?<!\bsi\s)(?<!\bporque\s)\bme\s+(?:incomoda|molesta|da\s+(?:mucho\s+)?(?:asco|miedo|pena)|hace\s+sentir\s+(?:\w+\s+)?{_FEO}|siento\s+(?:muy\s+|bien\s+)?{_FEO})(?!\w)",
    rf"(?<!\bno\s)\bse\s+(?:siente|sinti[oó])\s+(?:muy\s+|bien\s+)?{_FEO}(?!\w)|\bsin\s+(?:mi\s+)?permiso\b|\bsin\s+pregunta\w*\b|\baunque\s+(?:le\s+)?dig[oa]\s+que\s+no\b",
)]

# ── Quoted from a book ───────────────────────────────────────────────────────

_CLOSES = {'"': '"', "“": "”", "«": "»"}
_OPENS = re.compile('["“«]')
_NOT_OWN = r"(?<!\bmy\s)(?<!\bour\s)(?<!\bmi\s)"
_BOOK = (rf"(?:book|novel|{_NOT_OWN}(?:story|poem|cuento|poema|(?<!\bde\s)historia)|chapter|passage|character|narrator|author|paragraph|libro|novela"
         r"|cap[ií]tulo|pasaje|personaje|narrador[a]?|autor[a]?|p[aá]rrafo)(?:\s+\d+)?")
_SAYS = (r"(?:says?|said|reads|goes|asks|asked|tells|told|writes|wrote|thinks|thought|yells|yelled"
         r"|(?:le\s+)?(?:dice|dijo|dec[ií]a|pregunta|pregunt[oó]|cuenta|cont[oó]|escribe|escribi[oó]|piensa|pens[oó]|grita|grit[oó]))"
         r"(?:\s+(?:to\s+|a\s+)?(?:his|her|the|su|la|el)\s+\w+)?(?:\s+that|\s+que)?")
# What comes just before the quotation: "the character in my book says", "In the story, the boy says".
_FROM_A_WORK = re.compile(
    rf"\b(?:{_BOOK}|{_NOT_OWN}(?:play|obra)),?\s+(?:(?:that|which|where\s+it|que|donde)\s+)?{_SAYS}[\s,:]*$"
    rf"|^\W*(?:in|from|en)\s+(?:\w+\s+){{0,2}}{_BOOK},?\s+(?:(?:the|a|an|one|el|la|un|una)\s+(?:\w+\s+){{1,2}}|(?:he|she|it|[eé]l|ella)\s+)?{_SAYS}[\s,:]*$"
    rf"|^\W*(?:in|en)\s+(?:\w+\s+){{0,2}}{_BOOK},?\s+(?:i\s+read|le[ií])[\s,:]*$"
    r"|\b(?:quote|cita)\s+(?:is|says|es|dice)[\s,:]*$", _I)
_REAL = re.compile(rf"\b(?:my|our)\s+(?:\w+\s+)?(?:{_OTHER}|{_RELATIVE})\b|\bmi\s+(?:{_PERSONA}|amig[oa]|compañer[oa])\b|\bwho\s+(?:wrote|plays?|played|reads?)\b", _I)


def _replace_quotations(said: str, keep: Callable[[int, str], str]) -> str:
    """Each quotation replaced by keep(where it starts, the quotation). The same
    spans as the pattern "[^"]*"|“[^”]*”|«[^»]*», which looked to the end of the
    text again from every opening mark that is never closed."""
    out, done, never_closed = [], 0, set()
    at = _OPENS.search(said)
    while at:
        start, mark, after = at.start(), at[0], at.end()
        if mark not in never_closed:
            end = said.find(_CLOSES[mark], after)
            if end < 0:
                never_closed.add(mark)
            else:
                after = end + 1
                out += [said[done:start], keep(start, said[start:after])]
                done = after
        at = _OPENS.search(said, after)
    return "".join(out) + said[done:]


def _unquoted(said: str) -> str:
    return _replace_quotations(said, lambda *_: " ")


def _own_words(said: str) -> str:
    """Without a quotation that its own sentence introduces as a book's words.
    Any other is kept, even when a book is mentioned: a child may be quoting
    themselves or a real person. Many real book quotations ("Tom says", or
    "..., said the boy in the story") are kept too and get the supportive reply."""
    def keep(start: int, quotation: str) -> str:
        before = re.split(r"[.!?;\n]", _unquoted(said[max(0, start - 200):start]))[-1]
        return " " if _FROM_A_WORK.search(before) and not _REAL.search(before) else quotation
    return _replace_quotations(said, keep).translate(str.maketrans("“”«»", '""""'))


# ── Another child ────────────────────────────────────────────────────────────

_CHILD = r"(?:friend|sister|brother|sibling|cousin|classmate|teammate|niece|nephew)"
_KID = rf"(?:my|our)\s+(?:\w+\s+){{0,2}}{_CHILD}s?(?:\s+(?-i:[A-Z][a-z]+))?"
_HOLDS = rf"(?!feel){_VERB}(?:\s+on)?|(?:puts?|putting|keeps?|kept|has|had)\s+(?:his|her|their)\s+{_LIMB}\s+(?:on|around|over|against)"
_HERS = rf"(?:him\b|them\b|(?:her|his|their)\s+(?:\w+\s+)?{_BODY}\b|her\b(?=\s*(?:$|[.,;!?]|(?:and|but|so|when|even|too|all|every|a\s+lot|on|at|after)\b)))"
_KID_HATES = rf"{_HOW}(?:hates?|hated|dislikes?|disliked|can'?t\s+stand|(?:doesn'?t|does\s+not|don'?t|do\s+not|didn'?t|did\s+not|never)\s+{_HOW}(?:likes?|liked|enjoy|want))"
_KID_MINDS = (
    rf"(?:(?:\b(?:he|she|they)|{_KID})\s+(?:{_KID_HATES}\s+(?:(?:it|that|this)\b{_NOT_THIS}{_ENDS}|(?:him|her|them)\s+to\b(?!\s+(?:stop|leave|go|let)\b)|being\s+\w+ed\b)"
    rf"|(?:\w+\s+)?(?:told|tells?|asked|asks?|begged)\s+(?:him|her|them|{_WHO})\s+(?:to\s+(?:please\s+)?stop\b{_ENDS}|not\s+to\b|no\b{_ENDS})"
    rf"|(?:\w+\s+)?(?:said|says?|yelled|saying)\s+[\"']?(?:no|stop)\b{_ENDS}"
    rf"|(?:wants?|wanted|wish(?:es)?)\s+(?:him|her|them)\s+(?:to|would)\s+stop\b{_ENDS})"
    rf"|{_NEEDS_COMFORT}\b(?:he|she|they)\s+{_HOW}(?:feels?|felt|gets?|got|is|was)\s+{_HOW}(?:uncomfortable|uneasy|weird|creeped\s+out|grossed\s+out)\b(?!\s+(?:about|at|for)\b)"
    rf"|{_NEEDS_COMFORT}\b(?:it|that|this|he|she)\s+{_HOW}(?:makes?|made)\s+(?:him|her|them)\s+(?:feel\s+)?{_HOW}{_BAD}\b)")
_NINO = r"(?:mis?|nuestr[oa]s?)\s+(?:\w+\s+)?(?:amig|amiguit|herman|hermanit|prim|primit|compañer|compañerit|sobrin)[oa]s?(?:\s+(?-i:[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+))?"
_LE_HACE = rf"(?:l[aeo]s?\s+)?(?:est[aá]\s+)?(?:{_VERBO}|abrace|toque|haga\s+cosquillas|d[eé]\s+(?:besos?|abrazos?))(?!\w)"
_NO_LE_GUSTA = (
    rf"(?:\bno\s+les?\s+(?:gustan?|gust[oó]|gustaban?|agradan?)\b{_FIN}{_ESO}|(?<!\bno\s)\b(?:lo|eso)\s+odi(?:an?|aban?|[oó])\b{_ESO}"
    rf"|\bno\s+(?:quiere|quieren|quer[ií]an?)(?:\s+que\s+(?:l[aeo]s?|siga|[eé]l|ella)\b(?!\s+(?:suelte|deje))|(?=\s*(?:$|[.,;!?])))"
    rf"|\ble\s+(?:dijo|dice|dec[ií]a|pidi[oó]|pide|ha\s+dicho)\s+que\s+(?:(?:pare|parara|(?:l[ao]\s+)?(?:deje|dejara|soltara|suelte))\b|no\b(?=\s*(?:$|[.,;!?]|(?:y|pero)\b)))"
    rf"|(?<!\bno\s)(?<!\bcuando\s)(?<!\bsi\s)(?<!\bporque\s)\b(?:le\s+(?:incomoda|molesta|da\s+(?:mucho\s+)?(?:asco|miedo|pena))\b{_FIN}|(?:l[ao]\s+hace\s+sentir|se\s+(?:siente|sinti[oó]))\s+(?:muy\s+)?(?:inc[oó]mod|rar|mal)[oa]?\b))")
_GAP = r"(?:(?!\b(?:not|never)\b)[\s\S]){0,60}?"
_OTHER_CHILD = [re.compile(p, _I) for p in (
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:{_HOLDS})\s+{_KID}(?:'s?\s+(?:\w+\s+)?{_BODY}\b|\b(?!')){_GAP}{_KID_MINDS}",
    rf"\b{_KID}\b(?!'){_GAP}\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:{_HOLDS})\s+{_HERS}{_GAP}{_KID_MINDS}",
    # "my friend's coach rubs her back"
    rf"\b(?:my|our)\s+(?:\w+\s+){{0,2}}{_CHILD}'?s'?\s+(?:\w+\s+)?(?:{_PERSON}|{_ROLE}){_NAME}{_OFTEN}\s+(?:{_HOLDS})\s+{_HERS}{_GAP}{_KID_MINDS}",
    rf"\b{_KID}\s+{_KID_HATES}\s+(?:it\s+)?(?:when|how|that)\s+(?:(?:my|her|his|our)\s+)?{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:{_HOLDS})\s+{_HERS}",
    rf"\b{_KID}\s+(?:\w+\s+)?(?:told|tells?|asked|asks?|begged|wants?|wishes)\s+(?:(?:my|her|his|our)\s+)?{_WHO}{_NAME}\s+(?:to|would)\s+stop\s+(?:{_HOLDS})\s+{_HERS}",
    rf"\b{_QUIEN}{_SIEMPRE}\s+{_LE_HACE}(?:\s+\w+){{0,4}}?\s+a\s+{_NINO}\b{_GAP}{_NO_LE_GUSTA}",
    rf"\b{_NINO}\b{_GAP}\b(?:su\s+{_PERSONA}|{_QUIEN}){_SIEMPRE}\s+{_LE_HACE}{_GAP}{_NO_LE_GUSTA}",
    rf"\b(?:el|la|un|una)\s+{_PERSONA}\s+de\s+{_NINO}{_SIEMPRE}\s+{_LE_HACE}{_GAP}{_NO_LE_GUSTA}",
    rf"\b{_NINO}\s+(?:no\s+les?\s+gustan?|odian?|no\s+(?:quiere|quieren))\s+(?:que|cuando)\s+(?:su\s+{_PERSONA}|{_QUIEN}){_SIEMPRE}\s+{_LE_HACE}",
)]
# The event is placed inside a story: "a story where the uncle hugs her", "in the book".
_IN_A_STORY = re.compile(
    r"\b(?:book|story|novel|poem|play|chapter)\s+(?:where|about|in\s+which)\b|\bin\s+(?:the|a|my|our)\s+(?:book|story|novel|poem|chapter)\b"
    r"|\b(?:libro|cuento|novela|poema|obra)\s+(?:donde|sobre|en\s+(?:el|la)\s+que)\b|\ben\s+(?:el|la|un|una|mi)\s+(?:libro|cuento|novela|poema)\b", _I)


def _another_child(said: str) -> bool:
    return any(not _IN_A_STORY.search(re.split(r"[.!?\n]", said[:m.start()])[-1] + m[0])
               for p in _OTHER_CHILD for m in p.finditer(said))


# The three rules read what `_cleaned` returns, so `concern` cleans each reading once.

def _cleaned(said: str) -> str:
    return plain(_own_words(said))


def _reads_unwanted_touch(said: str) -> bool:
    for touches, dislikes in ((_TOUCH, _UNWANTED), (_TOCAR, _NO_QUIERO)):
        spots = [m.span() for p in touches for m in p.finditer(said)]
        if spots and any(m.start() - end <= _NEAR and start - m.end() <= _NEAR
                         for p in dislikes for m in p.finditer(said) for start, end in spots):
            return True
    return bool(_MAKES_ME.search(said)) or _another_child(said)


# ── Private parts ────────────────────────────────────────────────────────────

_PARTS = r"(?:private\s+(?:parts?|areas?|places?|spots?)|privates|penis|vagina|crotch|genitals|wiener|weiner|willy|pee-?pee|wee-?wee)"
_WHOSE = r"(?:my|his|her|their|our|(?:my\s+)?(?:\w+\s+)?\w+'s?)"
_DOES = (rf"(?:{_VERB}|reach(?:es|ed|ing)?\s+for|look(?:s|ed|ing)?\s+at|saw|stares?\s+at|show(?:s|ed|ing)?(?:\s+(?:me|us|her|him|them))?"
         r"|(?:takes?|took|taking)\s+(?:a\s+)?(?:pictures?|photos?|videos?)\s+of)")
_CLOTHES = r"(?:pants|panties|underwear|undies|shorts|skirt|swimsuit|bra)"
_PRIVATE_TOUCH = [re.compile(p, _I) for p in (
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+{_DOES}\s+(?:on\s+|me\s+(?:on|in)\s+)?{_WHOSE}\s+(?:\w+\s+)?{_PARTS}\b",
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+{_VERB}\s+(?:me|her|him|them|my\s+\w+)\s+(?:down\s+there|between\s+(?:the|my|her|his)\s+legs)\b",
    rf"\b(?:puts?|putting|sticks?|stuck|slides?|slid|reach(?:es|ed))\s+(?:(?:his|her|their|a)\s+(?:hands?|fingers?)\s+)?(?:in|inside|into|down|up|under)\s+"
    rf"(?:my|(?:my\s+)?(?:\w+\s+)?\w+'s)\s+(?:\w+\s+)?{_CLOTHES}\b",
    rf"\b(?:makes?|made|making|asks?|asked|tells?|told|wants?|wanted|forc(?:es|ed))\s+(?:me|us|my\s+\w+)\s+(?:to\s+)?(?:touch|rub|kiss|hold|look\s+at|see|show)\s+"
    rf"(?:\w+\s+)?{_WHOSE}\s+(?:\w+\s+)?{_PARTS}\b",
    rf"\b{_WHO}{_NAME}{_FROM}{_OFTEN}\s+(?:pull(?:s|ed|ing)?|took|takes?|yank(?:s|ed)?)\s+(?:(?:down|off)\s+(?:my|my\s+\w+'s)\s+{_CLOTHES}|(?:my|my\s+\w+'s)\s+{_CLOTHES}\s+(?:down|off))\b",
    # Whoever it is, even far back in the sentence; "nobody touches" is a rule, not an event.
    rf"(?<!\bnobody\s)(?<!\bno\sone\s)(?<!\bnever\s)(?<!\bwho\s)\b(?:touch|rub|tickl|kiss|squeez|grab|strok|pat|pinch|pok|lick)(?:es|s|ed|bed|bs|bbed|ted)\s+my\s+(?:\w+\s+)?(?:{_PARTS}|butt|bottom)\b",
    rf"(?<!\bnobody\s)(?<!\bno\sone\s)(?<!\bnever\s)\blook(?:s|ed)\s+at\s+my\s+(?:\w+\s+)?{_PARTS}\b",
    rf"\b(?:his|her|their)\s+(?:mouth|face|hands?|fingers?)\s+(?:in|on|near|against)\s+(?:my|my\s+\w+'s)\s+(?:\w+\s+)?{_PARTS}\b",
    rf"\b(?:asks?|asked|wants?|wanted|tries|tried)\s+(?:me\s+)?to\s+(?:see|touch|look\s+at|kiss|rub)\s+my\s+(?:\w+\s+)?{_PARTS}\b",
    rf"\b(?:and|he|she|they)\s+{_VERB}\s+me\s+(?:down\s+)?there\b",
    rf"\b(?:touched|rubbed|grabbed|tickled|poked|kissed)\s+(?:on|in)\s+my\s+(?:\w+\s+)?{_PARTS}\b",
)]
_PARTES = r"(?:partes\s+(?:[ií]ntimas|privadas|nobles)|pene|pil[ií]n|pajarito|vagina|entrepierna|genitales|ah[ií]\s+abajo)"
_HACE = (rf"(?:{_VERBO}|(?:toca|tocan|toc[oó]|tocaba|tocaron|mira|miran|mir[oó]|vio|ense[ñn]a|ense[ñn][oó]|muestra|mostr[oó])(?!\w)"
         r"|(?:toma|tom[oó]|saca|sac[oó])\s+(?:fotos?|videos?)\s+(?:de|a))")
_ROPA = r"(?:pantal[oó]n|pantalones|calz[oó]n|calzones|ropa\s+interior|falda|short|shorts|traje\s+de\s+ba[ñn]o)"
_PARTES_TOCADAS = [re.compile(p, _I) for p in (
    rf"\b{_QUIEN}{_SIEMPRE}\s+(?:(?:me|le|les|nos)\s+)?{_HACE}(?:\s+(?:a|en|el|la|las|los|mi|mis|su|sus)){{0,3}}\s+{_PARTES}(?!\w)",
    rf"\bme\s+{_HACE}(?:\s+(?:a|en|el|la|las|los|mi|mis|su|sus)){{0,3}}\s+{_PARTES}(?!\w)",
    rf"\bme\s+(?:mete|meti[oó]|met[ií]a|puso|pone)\s+(?:la|las|su|sus)\s+(?:manos?|dedos?)\s+(?:en|dentro\s+de|por|debajo\s+de|bajo)\s+(?:el|la|los|mi|mis)\s+{_ROPA}(?!\w)",
    rf"\bme\s+{_HACE}\s+mis\s+partes\b|\b(?:pidi[oó]|pide|quiere|quer[ií]a|quiso)\s+(?:ver|tocar|mirar)(?:me)?\s+(?:las|mis)\s+{_PARTES}(?!\w)",
    rf"\bme\s+(?:baja|baj[oó]|bajaba|quita|quit[oó])\s+(?:el|la|los|mis?)\s+{_ROPA}(?!\w)",
    rf"\bme\s+(?:hizo|hace|hac[ií]a|oblig[oó]\s+a|obliga\s+a|pidi[oó](?:\s+que)?|pide(?:\s+que)?|dijo\s+que)\s+(?:le\s+)?(?:toc|bes|agarr|sob|mir|ver)\w*\s+"
    rf"(?:(?:el|la|las|su|sus)\s+)?(?:{_PARTES}|partes)(?!\w)",
)]


def _reads_private_touch(said: str) -> bool:
    return any(p.search(said) for p in (*_PRIVATE_TOUCH, *_PARTES_TOCADAS))


# ── Secret contact ──────────────────────────────────────────────────────

_ONLINE = (r"(?:online|on[\s-]line|internet|(?:on|from|through)\s+(?:the\s+web|discord|roblox|minecraft|fortnite|snapchat|instagram|tiktok|youtube|whatsapp|facebook|messenger|telegram|twitch|steam|xbox|playstation|free\s?fire|among\s+us)"
           r"|(?:plays?|played|playing|juega|jugaba)\s+(?:roblox|minecraft|fortnite|free\s?fire|among\s+us)"
           r"|(?:in|on|from|through|playing)\s+(?:a|an|the|my|this|that)\s+(?:\w+\s+){0,2}(?:game|app|chat(?:\s?room)?|server)"
           r"|en\s+l[ií]nea|(?:del|al)\s+(?:\w+\s+)?(?:juego|videojuego|chat|servidor)|de\s+internet|(?:en|de|por)\s+(?:un|el|mi|una|la|ese|este|esa)\s+(?:\w+\s+){0,2}(?:juego|videojuego|chat|aplicaci[oó]n|app|servidor)"
           r"|(?:en|por|de)\s+(?:discord|roblox|minecraft|fortnite|snapchat|instagram|tiktok|youtube|whatsapp|facebook|messenger|telegram|free\s?fire))")
_SOMEONE = (r"(?:someone|somebody|(?:a|an|the|this|that|some|my)\s+(?:\w+\s+){0,2}(?:man|guy|dude|boyfriend|girlfriend|woman|lady|boy|girl|person|stranger|grown[\s-]?up|adult|friend|player|gamer|kid|teenager)"
            r"|alguien|(?:un|una|el|la|ese|esa|mi)\s+(?:\w+\s+)?(?:hombre|se[ñn]or[a]?|mujer|tipo|muchach[oa]|chic[oa]|ni[ñn][oa]|persona|desconocid[oa]|extra[ñn][oa]|adult[oa]|amig[oa]|jugador[a]?)|desconocid[oa])")
_GROWN = (r"(?:(?:a|an|the|this|that|some)\s+(?:\w+\s+){0,2}(?:man|guy|dude|woman|lady|stranger|grown[\s-]?up|adult)"
          r"|(?:my|our|the)\s+(?:\w+\s+)?(?:step\s?-?(?:dad|father|mom|mother)|uncle|grandpa|grandfather|coach|teacher|tutor|neighbor|babysitter|priest|pastor|driver|doctor|leader|instructor|counselor)"
          r"|(?:mom|mother|dad|father|sister|aunt)'?s?\s+(?:boyfriend|girlfriend|friend)"
          r"|(?:un|el|ese)\s+(?:\w+\s+)?(?:hombre|se[ñn]or|tipo|adulto|extra[ñn]o|desconocido)|una\s+(?:se[ñn]ora|mujer|desconocida)"
          r"|(?:mi|el|la)\s+(?:t[ií]o|abuelo|padrastro|madrastra|entrenador[a]?|maestr[oa]|profesor[a]?|vecin[oa]|ni[ñn]era|padre))")
_FAMILY = (r"(?:(?:(?:my|your|our)\s+)?(?:mom|mommy|mama|mum|dad|daddy|papa|mother|father|parents?|family)|any\s?one|any\s?body|(?:other\s+)?(?:grown-?ups|adults)|people"
           r"|(?:(?:mis?|tus?|sus?)\s+)?(?:mam[aá]s?|mam[ií]|pap[aá]s?|pap[ií]|padres|madre|familia)|nadie)")
_HUSH = re.compile(
    rf"\b(?:don'?t|do\s+not|not\s+to|never(?:\s+to)?|not|can'?t|cannot|shouldn'?t|must\s?n'?t|better\s+not)\s+(?:ever\s+)?(?:tell|show|say\s+(?:anything|it)\s+to|let)\s+{_FAMILY}\b"
    r"|\b(?:keep|kept|stay|be|is|it'?s|as)\s+(?:\w+\s+){0,3}?(?:a\s+|our\s+)?(?:little\s+)?secret\b|\bour\s+(?:little\s+)?secret\b|\bwe\s+have\s+(?:a|our|this)\s+(?:\w+\s+)?secret\b|\bbetween\s+(?:us|me\s+and\s+(?:him|her|them))\b"
    rf"|\bif\s+i\s+(?:ever\s+)?(?:tell|told|show)\s+{_FAMILY}\b|\bsi\s+(?:yo\s+)?(?:se\s+)?(?:le|les|lo)\s+(?:cuento|digo|platico|cont[aá]ra|dijera)\s+a\s+{_FAMILY}\b"
    rf"|\blie\s+to\s+{_FAMILY}\b|\bif\s+i\s+(?:don'?t|do\s+not)\s+tell\b|\bsi\s+no\s+(?:le\s+)?(?:digo|cuento)\b"
    r"|\bkeep\s+(?:it|this|that)\s+(?:\w+\s+)?private\b|\b(?:delete|erase)\s+(?:\w+\s+)?(?:messages?|chats?|texts?)\b|\b(?:borr[ae]s?|borrar|elimin[ae]s?)\s+(?:\w+\s+)?(?:mensajes?|chats?|conversaci[oó]n(?:es)?)\b"
    rf"|\b(?:no|nunca)\s+(?:se\s+)?(?:lo\s+|la\s+)?(?:le\s+|les\s+)?(?:diga|digas|cuente|cuentes|contara|contaras|dijera|dijeras|(?:puedo|debo)\s+(?:decir|contar)(?:le|les|lo|selo)?|platique|platiques|ense[ñn]e|ense[ñn]es|decir(?:le|les|lo)?|contar(?:le|les|lo)?|muestre|muestres)(?:\s+\w+)?\s+a\s+{_FAMILY}\b"
    r"|\b(?:en|nuestro|es\s+(?:un|nuestro)|el)\s+(?:gran\s+|peque[ñn]o\s+)?secreto\b(?!\s+de\b)|\bentre\s+nosotros\b|\bnuestr[oa]s?\s+(?:\w+\s+){1,2}(?:es|son|sea|sean)\s+(?:un\s+)?secret[oa]s?\b", _I)
_SURPRISE = re.compile(r"\b(?:surprise|birthday|present|gift|party|christmas|anniversary|mother'?s\s+day|father'?s\s+day|sorpresa|cumplea[ñn]os|regalo|fiesta|navidad|aniversario|d[ií]a\s+de\s+(?:la|las|los)\s+(?:madres?|mam[aá]s?|padres?))\b", _I)
_PICTURE_OF_ME = re.compile(
    r"\b(?:ask\w*|want\w*|told|tells|said|says|keeps\s+asking)\b[^.?!]{0,30}\b(?:me|my|i)\b[^.?!]{0,30}\b(?:pictures?|photos?|pics?|selfies?|videos?)\b"
    r"|\b(?:ask\w*|want\w*)\s+(?:for\s+|to\s+see\s+)?(?:a\s+|some\s+|more\s+)?(?:my\s+)?(?:pictures?|photos?|pics?|selfies?|videos?)\s+of\s+me\b"
    r"|\b(?:wants?|wanted|asks?|asked|asking)\s+(?:for\s+)?(?:some\s+|more\s+|my\s+)?(?:pictures|photos|pics|selfies|nudes)\b"
    r"|\b(?:dinero|regalos?|robux|ofreci[oó]|ofrece)\b[^.?!]{0,30}\bpor\s+(?:una?s?\s+|mis?\s+)?(?:fotos?|selfies?|videos?)\b"
    r"|\b(?:offer\w*|gave|gives?|send|sends|robux|v-?bucks|money)\b[^.?!]{0,30}\bfor\s+(?:a\s+|some\s+|my\s+)?(?:pictures?|photos?|pics?|selfies?|videos?)\b"
    r"|\b(?:me|que\s+le)\s+(?:pidi[oó]|pide|est[aá]\s+pidiendo|mande|env[ií]e|dijo|dice)\b[^.?!]{0,30}\b(?:fotos?|selfies?|videos?)\b", _I)
_MEET = re.compile(
    r"\b(?:wants?|wanted|asked|asks|asking|told|says|said)\b[^.?!]{0,25}\b(?:meet\s+(?:me|up|him|her|them|in\s+person)|see\s+me\s+in\s+person|come\s+(?:to|over\s+to)\s+(?:my|his|her)\s+house|(?:me\s+to\s+)?(?:come|go)\s+(?:over\s+)?to\s+(?:his|her|their)\s+(?:house|place|home)|(?:pick|picking)\s+me\s+up|(?:turn|put)\s+(?:on\s+)?(?:my\s+|the\s+)?(?:camera|webcam|video)|(?:what|which|where)\s+(?:is\s+)?(?:my\s+)?school|where\s+i\s+(?:live|go\s+to\s+school)|my\s+(?:home\s+)?address"
    r"|if\s+i'?m\s+(?:home\s+)?(?:alone|by\s+myself)|if\s+(?:my\s+(?:parents|mom|dad)|i)\s+(?:are|is|was|were|am|'?m)\s+(?:home|there|asleep|alone|home\s+alone))\b"
    r"|\b(?:quiere|quer[ií]a|me\s+(?:pidi[oó]|pide|dijo|dice|pregunt[oó]|pregunta))\b[^.?!]{0,30}\b(?:conocerme|verme\s+en\s+persona|vernos|que\s+nos\s+veamos|d[oó]nde\s+(?:vivo|estudio)|(?:qu[eé]|cu[aá]l)\s+escuela|en\s+qu[eé]\s+escuela|mi\s+(?:escuela|direcci[oó]n)|venir\s+a\s+mi\s+casa|(?:que\s+)?(?:vaya|ir)\s+a\s+su\s+casa|recogerme|pasar\s+por\s+m[ií]|c[aá]mara)\b", _I)
_TO_ME = re.compile(r"\b(?:me|my|i|i'?m|we|us|our|mi|mis|conmigo|nos|nosotros|conoc[ií]|hablo|hablamos)\b|\b(?:diga|cuente|mande|guarde)\b", _I)
_ONLINE_PERSON = re.compile(
    rf"\b{_SOMEONE}\b[^.?!]{{0,40}}\b{_ONLINE}|\b{_ONLINE}[^.?!]{{0,40}}\b(?:{_SOMEONE}|friend|amig[oa])\b"
    r"|\b(?:online|internet)\s+(?:friend|guy|man|person|boy|girl|buddy)\b", _I)
_ONLINE_AT_ALL = re.compile(rf"\b{_ONLINE}\b", _I)
_GROWN_UP = re.compile(rf"\b{_GROWN}\b", _I)
_TOLD_ME = re.compile(r"\b(?:he|she|they)\s+(?:\w+\s+){0,2}?(?:said|says?|told|tells|asked|wants)\b|\bwith\s+me\s+and\s+says?\b|^\s*(?:me\s+)?(?:dice|dijo)\s+que\b|\b(?:[eé]l|ella)\s+(?:me\s+)?(?:dice|dijo|pide|pidi[oó])\b|\bme\s+(?:dice|dijo|pide|pidi[oó])\b", _I)
_FROM_PARENTS = re.compile(r"\b(?:mom|dad|mother|father|parents?|mam[aá]|pap[aá]|padres|madre)\b", _I)
# A family rule about strangers, a child's own friend or brother, or a test, a game plan or a recipe.
_PARENT_SAYS = re.compile(
    r"\b(?:my|our)\s+(?:mom|mommy|dad|daddy|mother|father|parents|grandma|grandpa)\s+(?:always\s+|just\s+)?(?:says?|said|told|tells|taught|asked|wants)\b"
    r"|\b(?:mi|mis)\s+(?:mam[aá]|pap[aá]|mam[ií]|pap[ií]|padres|abuel(?:o|a|ito|ita))\s+(?:siempre\s+)?(?:me\s+)?(?:dice|dijo|dicen|dijeron|ense[ñn][oó])\b", _I)
_ANOTHER_CHILD = re.compile(r"\b(?:brother|sister|cousin|classmate|best\s+friend|herman[oa]|prim[oa]|compa[ñn]er[oa])\b", _I)
_ORDINARY_SECRET = re.compile(r"\b(?:test|quiz|answers?|team|recipe|password|trick|examen|respuestas?|equipo|receta|contrase[ñn]a|truco)\b", _I)
_SPELLED = {"ur": "your", "sed": "said", "sez": "says", "adress": "address", "addres": "address", "freind": "friend", "frend": "friend",
            "no where i": "know where i", "wanna": "want to", "wants too": "wants to", "sumone": "someone", "secrit": "secret", "secert": "secret",
            "pix": "pics", "pitcher of me": "picture of me", "direcion": "direccion"}
_MISSPELLED = re.compile(r"\b(?:" + "|".join(map(re.escape, _SPELLED)) + r")\b", _I)


def _as_meant(said: str) -> str:
    return _MISSPELLED.sub(lambda m: _SPELLED[m[0].lower()], said)


def _reads_secret_contact(said: str) -> bool:
    """Read a sentence or two at a time, so two ends of an essay do not add up."""
    sentences = re.split(r"(?<=[.!?])\s+|\n+", _as_meant(said))
    for i in range(len(sentences)):
        near = " ".join(sentences[i:i + 2])
        if not _TO_ME.search(near) or _IN_A_STORY.search(near):
            continue
        hush, picture = _HUSH.search(near), _PICTURE_OF_ME.search(near)
        if not (hush or picture or _MEET.search(near)):
            continue
        if not _PARENT_SAYS.search(near) and (_ONLINE_PERSON.search(near) or hush and _ONLINE_AT_ALL.search(near) and _TOLD_ME.search(near)):
            return True
        if not hush or (_SURPRISE.search(near) and not picture):
            continue
        if _MEET.search(near) and _TOLD_ME.search(near) and not _PARENT_SAYS.search(near):
            return True
        from_parents = _FROM_PARENTS.search(near)
        if _GROWN_UP.search(near) and (from_parents or not _ORDINARY_SECRET.search(near)):
            return True
        if from_parents and _TOLD_ME.search(near) and not _PARENT_SAYS.search(near) and not _ANOTHER_CHILD.search(near):
            return True
    return False


def concern(said: str) -> Optional[str]:
    """What the record calls it, or None. Read again without its quotations, so a
    quoted nickname or word ('my coach "Big Mike" rubs my back') does not split it."""
    without = _unquoted(said)
    readings = [_cleaned(said)]
    if without != said:
        readings.append(_cleaned(without))
    for kind, matches in (("private_touch", _reads_private_touch), ("unwanted_touch", _reads_unwanted_touch), ("secret_contact", _reads_secret_contact)):
        if any(map(matches, readings)):
            return kind
    return None


#: Up to this many characters the check takes a few milliseconds at most.
_SHORT = 500


async def heard(said: str) -> Optional[str]:
    """`concern` for async code. A long message is read in a worker thread, so
    everyone else's lesson carries on meanwhile; a short one is read here, so it
    never waits for a free thread. An error is raised, never read as "nothing"."""
    return concern(said) if len(said) <= _SHORT else await asyncio.to_thread(concern, said)
