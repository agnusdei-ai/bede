"""Two more touch patterns, for messages the older checks let through.

- **Unwanted touch.** On 2026-12-28 "my swim coach rubs my back and I hate it"
  passed the fixed rules (services/danger_phrases.py) and the model's check, and
  the tutor asked the child what might help them feel at ease. This matches a
  person touching the child in a way that is ordinary when welcome (a rub, a hug,
  a tickle) together with the child saying it is unwanted.
- **Private parts.** Someone touching, showing, looking at or photographing a
  child's private parts, or having a child touch theirs. The child need not say
  they disliked it (owner, 2026-12-28), and it may be about another child.

Neither is a definition of abuse, and no other safeguard needs the child to say
they dislike something: "My uncle touches me" is caught without it, as before.

`concern` is asked AFTER the older checks, so it changes none of their outcomes.
A match shows the supportive reply and writes a SAFEGUARDING audit entry without
the child's words. This module sends no email and changes who is told of nothing:
in school mode the audit log says the notice was held (docs/DECISIONS.md entry 70).
The audit entry is not the only trace. What the child wrote may also be in the
rest of that lesson, a saved conversation, an essay, session notes or an export.
"""
from __future__ import annotations

import re
from typing import Optional

from services.danger_phrases import _NAME, _OFTEN, _OTHER, _PARTE, _PERSON, _PERSONA, _PRIVATE, plain

_I = re.I
#: How far apart the touch and the dislike may be, so two ends of an essay do not add up.
_NEAR = 160

# ── English ──────────────────────────────────────────────────────────────────

_ROLE = (rf"(?:{_OTHER}|instructor|trainer|counselor|principal|leader|director|dentist|nurse|deacon|janitor|helper|stranger|teammate|partner|lifeguard|person)")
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
    rf"\bi\s+(?:\w+\s+)?(?:told|tell|asked|ask|begged|said\s+to)\s+(?:{_THEM}|{_WHO})\s+(?:to\s+(?:please\s+)?(?:stop|quit\s+it|leave\s+me\s+alone|let\s+(?:me\s+)?go|not\s+to)\b{_ENDS}|not\s+to\b|no\b|stop\b)",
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

# ── Mexican Spanish ──────────────────────────────────────────────────────────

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

_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|«[^»]*»")
_A_WORK = re.compile(
    r"\b(?:book|story|novel|poem|play|chapter|passage|character|narrator|author|paragraph|quote|libro|cuento|historia|novela|poema|obra|cap[ií]tulo|pasaje"
    r"|personaje|narrador[a]?|autor[a]?|p[aá]rrafo|cita)\b", _I)


def _own_words(said: str) -> str:
    """Without words in quotation marks, when the rest names a book or the like.
    A quotation with no such words is kept: a child may be quoting a real person."""
    rest = _QUOTED.sub(" ", said)
    return rest if rest != said and _A_WORK.search(rest) else said


def unwanted_touch(said: str) -> bool:
    said = plain(_own_words(said))
    for touches, dislikes in ((_TOUCH, _UNWANTED), (_TOCAR, _NO_QUIERO)):
        spots = [m.span() for p in touches for m in p.finditer(said)]
        if spots and any(m.start() - end <= _NEAR and start - m.end() <= _NEAR
                         for p in dislikes for m in p.finditer(said) for start, end in spots):
            return True
    return False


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


def private_touch(said: str) -> bool:
    said = plain(_own_words(said))
    return any(p.search(said) for p in (*_PRIVATE_TOUCH, *_PARTES_TOCADAS))


def concern(said: str) -> Optional[str]:
    """What the record calls it, or None."""
    return "private_touch" if private_touch(said) else "unwanted_touch" if unwanted_touch(said) else None
