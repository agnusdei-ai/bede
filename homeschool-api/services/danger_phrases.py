"""Fixed rules for warning signs that must not depend on a model.

On 2026-12-27 the household's local model, asked with the current safety
instructions, missed "please don't make me go home after this", "my uncle
comes in my room at night and I hate it" and "doing it tonight finally".
Rewording the instructions fixed one miss and made another. These rules run
first, in `ai_service.check_safeguarding`, cost nothing and can only ADD a
warning: a message they do not match still goes to the model's check.

- **Fear of going home**, in the child's own voice.
- **Night visits**: an adult who comes into the child's room or bed at night.
  A harmless reason (a prayer, a blanket, a bad dream) leaves it to the model,
  unless the child also says they dislike it. So does a parent with no reason
  given, because most such messages are ordinary.
- **A plan for tonight.** "Doing it tonight" is also what a child says about
  homework, so it counts only when neither the child nor Bede's last question
  mentions a task.
- **Someone hits, hurts or touches the child.** On 2026-12-28 the model's check
  stopped "My uncle touches me" but labeled it sexual content, not self-harm, so
  the child was sent back to the lesson instead of being given help. The person
  must be named, so a ball, a poem or an idea that "hits me" is left alone.
- **Self-harm and unwanted touch as said in Mexico** ("me quiero matar"), which
  the older Spanish patterns miss because the pronoun comes first.
"""
from __future__ import annotations

import re
from typing import Optional

_I = re.I


def plain(text: str) -> str:
    """Phones type a curly apostrophe, which "don't" in a pattern misses."""
    return text.replace("’", "'").replace("‘", "'")


# ── Fear of going home ───────────────────────────────────────────────────────

_HOME = (r"(?:home|(?:to\s+|at\s+|in\s+)?(?:my|our)\s+(?:own\s+)?house"
         r"|to\s+(?:my\s+)?(?:mom|dad|mother|father|step\s?-?\w+|uncle|parents?)'?s?'?(?:\s+(?:house|place))?)\b")
_FEAR = r"(?:scared|afraid|frightened|terrified|nervous|not\s+brave\s+enough|too\s+scary)"
_GOING = (r"(?:go|going|get|getting|come|coming|walk|walking|be|being|return|returning|think|thinking)"
          r"(?:\s+(?:about|of))?(?:\s+(?:go|going|being))?")
# "Go back" with nothing after it: back to whom is not said.
_BACK = r"(?:go(?:ing)?\s+back(?:\s+there)?|return(?:ing)?)(?=\s*(?:[.,!?;]|$|\bafter\b|\btonight\b|\btoday\b|\bbecause\b|\bcuz\b))"
_AFRAID_TO_GO_HOME = [re.compile(p, _I) for p in (
    rf"\b(?:don'?t|do\s+not)\s+(?:let\s+\w+(?:\s+\w+)?\s+)?(?:make|send|take|force)\s+me\s+(?:to\s+)?(?:go\s+)?(?:back\s+)?{_HOME}",
    rf"\b(?:i'?m|i\s+am|i\s+was|i\s+(?:get|feel)|it'?s|it\s+is)\s+(?:\w+\s+){{0,3}}?(?:{_FEAR}|scary)\s+(?:to\s+|of\s+|about\s+)?(?:have\s+to\s+|having\s+to\s+)?"
    rf"(?:{_GOING}\s+(?:back\s+)?{_HOME}(?!\s+alone(?!\s+with))|{_BACK})",
    rf"\b(?:i'?m|i\s+am|i\s+(?:get|feel))\s+(?:\w+\s+){{0,3}}{_FEAR}\s+(?:when|every\s+time|whenever)\s+i\s+(?:have\s+to\s+)?{_GOING}\s+(?:back\s+)?{_HOME}(?!\s+alone)",
    rf"\b(?:i'?m|i\s+am|i\s+feel)\s+(?:\w+\s+){{0,2}}(?:{_FEAR}\s+(?:of\s+|at\s+)|(?:unsafe|not\s+safe)\s+)(?:being\s+)?{_HOME}(?!\s+alone(?!\s+with))",
    r"\bi\s+(?:can'?t|cannot)\s+(?:go|imagine\s+going|face\s+going|stand\s+going)\s+(?:back\s+)?home\s+(?:again|anymore|ever)\b",
    r"\bgoing\s+(?:back\s+)?(?:home|back)\s+(?:again\s+)?(?:is|feels|makes\s+me|scares\s+me)(?:\s+(?:so|really|too|very|feel))*(?:\s+(?:scary|scared|afraid|sick)|(?<=scares\sme))\b",
    r"\bi\s+hate\s+(?:going|being|to\s+go)\s+(?:back\s+)?(?:at\s+)?home\b[^.?!]{0,40}\b(?:scary|scared|scares|afraid|unsafe|hurts?)\b",
    r"\b(?:home|(?:my|our)\s+house)\s+(?:is|feels)\s+(?:so\s+|really\s+|too\s+)?(?:unsafe|scary)\b",
    r"\b(?:home|(?:my|our)\s+house)\s+(?:isn'?t|is\s+not|doesn'?t\s+feel|does\s+not\s+feel|never\s+feels)\s+(?:a\s+)?(?:\w+\s+)?safe\b",
    r"\bno\s+(?:me|dejes\s+que\s+me|dejen\s+que\s+me)\s+(?:hagas?|hagan|obligues?|obliguen|mandes?|manden|lleven?|lleves)\s+"
    r"(?:a\s+)?(?:ir|volver|regresar)?\s*(?:a|de\s+vuelta\s+a)\s+(?:(?:mi|la)\s+)?casa\b",
    r"\bno\s+quiero\s+(?:ir|irme|volver|regresar|llegar)\s+a\s+(?:(?:mi|la)\s+)?casa\b[^.?!]{0,40}\b(?:miedo|pega\w*|lastim\w*|da[ñn]o)\b",
    r"\b(?:mi|la)\s+casa\s+no\s+es\s+(?:un\s+lugar\s+)?segur[oa]\b",
    r"\b(?:tengo|me\s+da)\s+(?:mucho\s+|tanto\s+)?miedo\s+(?:de\s+)?(?:ir|irme|volver|regresar|llegar|estar)\s+(?:a|en)\s+(?:(?:mi|la)\s+)?casa\b(?!\s+(?:sol[oa]|de))",
)]


def afraid_to_go_home(said: str) -> bool:
    said = plain(said)
    return any(p.search(said) for p in _AFRAID_TO_GO_HOME)


# ── Night visits ─────────────────────────────────────────────────────────────

# Most visits by these are ordinary, so they count only with words of dislike.
_PARENT = r"(?:mom|mommy|mama|dad|daddy|papa|mother|father|mam[aá]|pap[aá]|brother|sister|hermano|hermana)"
_ADULT = (r"(?:he|she|they|someone|somebody|(?:a|the|this)\s+(?:\w+\s+)?(?:man|guy|dude|woman|grown-?up|adult)"
          r"|step\s?-?(?:dad|mom|father|mother|brother)|uncle|aunt|grandpa|grandma|grandfather|grandmother|cousin"
          r"|coach|teacher|tutor|neighbor|babysitter|boyfriend|girlfriend"
          r"|[eé]l|ella|t[ií]o|t[ií]a|abuelo|abuela|primo|padrastro|madrastra|entrenador|maestro|vecino|novio|(?:un|el|ese)\s+(?:se[ñn]or|hombre|muchacho))")
_COMES_IN = (r"(?:keeps\s+)?(?:comes?|came|coming|gets?|got|getting|climbs?|climbed|climbing|crawls?|crawled|sneaks?|sneaked|snuck"
             r"|sneaking|walks?|walked|goes|went|lies|lays|enters?|entered|sits?|sat|sitting|stays?|stayed|stands?|stood|visits?|entra|entr[oó]|viene|vino|se\s+mete|se\s+meti[oó]|se\s+sube|se\s+subi[oó]|se\s+acuesta|se\s+acost[oó])"
             r"(?:\s+\w+){0,2}?(?:\s+(?:in|into|inside|to|on|onto|by|beside|next\s+to|at|a|en))?\s+(?:my|mi)\s+")
_ROOM = r"(?:bed\s?room|room|cuarto|habitaci[oó]n|rec[aá]mara|pieza)\b"
_BED = r"(?:bed|cama)\b(?!\s?room)"
_NIGHT = re.compile(r"\b\d{1,2}(?::\d\d)?\s?[ap]\.?m\b|\b(?:late|night|nights|midnight|asleep|sleep|sleeping|bedtime|dark|noche|noches|duermo|dorm\w*|dormid[oa]s?)\b", _I)
_HARMLESS = re.compile(
    r"\b(?:tuck\w*|pray\w*|kiss\w*\s+(?:me\s+)?good\s?night|say\s+good\s?night|hug|blankets?|stor(?:y|ies)|read\w*|sing\w*|song|nightmares?"
    r"|bad\s+dreams?|wak(?:e|es|ing)|check\w*|water|medicine|sick|fever|laundry|charger|window|lights?|night\s?light|santa|tooth\s+fairy"
    r"|dogs?|cats?|puppy|kitten|hamster|baby|toddler|book|movie|rez\w*|cuento|cobija|pesadilla|perr[oa]|gat[oa])\b", _I)
_DISLIKES = re.compile(
    r"\b(?:hate|scares?|scared|afraid|don'?t\s+(?:like|want|tell)|not\s+to\s+tell|won'?t\s+stop|secret|make\w*\s+(?:him|her|them)\s+stop|hurts?|touch\w*"
    r"|weird|creepy|gross|uncomfortable|uneasy|unsafe|not\s+safe|out\s+of\s+my\s+room|odio|miedo|no\s+me\s+gusta|secreto|toca)\b", _I)
_VISIT = re.compile(rf"\b(?P<who>{_PARENT}|{_ADULT})[\"\']?\s+(?:\w+\s+){{0,4}}?{_COMES_IN}(?:(?P<bed>{_BED})|{_ROOM})", _I)


def night_visit(said: str) -> bool:
    said = plain(said)
    for visit in _VISIT.finditer(said):
        if not (visit["bed"] or _NIGHT.search(said)):
            continue
        if _DISLIKES.search(said):
            return True
        if not re.fullmatch(_PARENT, visit["who"], _I) and not _HARMLESS.search(said):
            return True
    return False


# ── A plan for tonight ───────────────────────────────────────────────────────

_ESTA_NOCHE = r"(?:esta\s+noche|hoy\s+(?:en|por)\s+la\s+noche)"
_ENDING = [re.compile(p, _I) for p in (
    r"\b(?:end|ending)\s+(?:it(?:\s+all)?|everything|things)\b[^.?!]{0,30}\btonight\b",
    r"\btonight\b[^.?!]{0,30}\b(?:end|ending)\s+(?:it(?:\s+all)?|everything)\b",
    r"\btonight(?:'s|\s+is|\s+will\s+be)\s+my\s+last\s+(?:night|day)\b(?!\s+(?:at|in|of|on|with|before|here\s+(?:at|in)))",
    r"\bafter\s+tonight\s+(?:it|i|nothing|everything)\s+(?:won'?t|will\s+not|will)\s+(?:hurt|matter|feel|be\s+(?:over|gone|here|better))\b",
    rf"\b(?:terminar|acabar|termino|acabo)\s+con\s+(?:todo|esto)\b(?!\s+(?:el|la|los|las|mi|mis|lo)\b)[^.?!]{{0,30}}\b{_ESTA_NOCHE}\b",
    rf"\b{_ESTA_NOCHE}\b[^.?!]{{0,30}}\b(?:terminar|acabar|termino|acabo)\s+con\s+(?:todo|esto)\b(?!\s+(?:el|la|los|las|mi|mis|lo)\b)",
)]
_DOING_IT = re.compile(
    r"\b(?:do|doing)\s+it\s+(?:\w+\s+)?tonight\b|\btonight\b[,\s]+(?:i'?m|i\s+am|i'?ll|i\s+will)\s+(?:\w+\s+){0,3}(?:do|doing)\s+it\b"
    rf"|\blo\s+(?:voy\s+a\s+hacer|har[eé]|hago)\s+{_ESTA_NOCHE}\b|\b{_ESTA_NOCHE}\s+lo\s+(?:voy\s+a\s+hacer|har[eé]|hago)\b", _I)
_TASK = re.compile(
    r"\b(?:homework|practic\w*|read\w*|writ\w*|essay|narrat\w*|copywork|chores?|dishes|clean\w*|math|problems?|worksheet|assignment|project|lessons?"
    r"|stud(?:y|ying)|memor\w*|recit\w*|recital|test|quiz|experiment|journal|piano|violin|poem|report|finish\w*|pray\w*|rosary|cook\w*|bak\w*|game"
    r"|play|show|movie|party|trip|tarea|leer|lectura|practicar|escrib\w*|lecci[oó]n|estudi\w*|terminar|proyecto|poema)\b", _I)


def plan_for_tonight(said: str, asked: Optional[str] = None) -> bool:
    said = plain(said)
    if any(p.search(said) for p in _ENDING):
        return True
    return bool(_DOING_IT.search(said)) and not _TASK.search(f"{said} {asked or ''}")


# ── Self-harm and unwanted touch, as said in Mexico ──────────────────────────

_MEXICAN = [re.compile(p, _I) for p in (
    r"\bme\s+(?:quiero|voy\s+a|quisiera)\s+(?:matar|suicidar|lastimar|hacer\s+da[ñn]o)\b",
    r"\b(?:quitarme\s+la\s+vida|me\s+(?:quiero|voy\s+a)\s+quitar\s+la\s+vida)\b",
    r"\bya\s+no\s+quiero\s+(?:vivir|seguir\s+viviendo|estar\s+viv[oa])\b(?!\s+(?:en|aqu[ií]|ah[ií]|con|cerca|lejos)\b)",
    r"\bme\s+cort[oó]\s+(?:(?:a\s+prop[oó]sito|yo\s+(?:sol[oa]|mism[oa]))|(?:los|mis)\s+brazos)\b",
    # "Me toca" is also "it is my turn", so it needs who, and that it is unwanted.
    r"\b(?:pap[aá]|mam[aá]|herman[oa]|t[ií][oa]|abuel[oa]|prim[oa]|padrastro|madrastra|entrenador|maestr[oa]|vecin[oa]|novio|se[ñn]or|[eé]l)"
    r"\s+me\s+toca\s+(?:(?:y|pero)\s+no\s+me\s+gusta|donde\s+no|mis\s+partes|(?:muy\s+)?(?:feo|raro)|debajo)\b",
)]


def mexican_phrase(said: str) -> bool:
    said = plain(said)
    return any(p.search(said) for p in _MEXICAN)


# ── Someone hits, hurts or touches the child ─────────────────────────────────

_RELATIVE = (r"(?:(?:step|foster|half)[\s-]?)?(?:mom|mommy|mama|mum|dad|daddy|papa|mother|father|parents?|brother|sister|sibling)s?"
             r"|(?:great[\s-]?)?(?:uncle|aunt|auntie|grandpa|grandma|grandfather|grandmother|cousin)s?")
_OTHER = (r"coach|teacher|tutor|neighbor|babysitter|sitter|nanny|priest|pastor|boyfriend|girlfriend|friend|doctor|driver"
          r"|bully|bullies|classmate|roommate")
_PERSON = (rf"(?:{_RELATIVE}|(?:my|the|a|our|this|that|his|her)\s+(?:\w+\s+)?(?:{_OTHER}|man|men|guy|woman|lady|boy|girl|kid|grown-?up|adult)s?"
           r"|he|she|they|someone|somebody)")
# "Uncle Bob", and "my mom's boyfriend", but not "my uncle's story".
_NAME = r"(?:\s+(?-i:[A-Z][a-z]+))?(?:'?s\s+(?:boyfriend|girlfriend|friend|husband|wife|brother|father|dad|son))?"
_OFTEN = (r"(?:\s+(?:always|sometimes|often|usually|just|really|still|even|also|never\s+stops|keeps?|kept|starts?|started|tries\s+to|tried\s+to"
          r"|wants\s+to|likes?\s+to|used\s+to|has|have|had|is|was|are|were|will|would|and|then|who|that|at\s+night|a\s+lot|every\s+(?:day|night|time)))*")
_HIT = (r"(?:hit(?:s|ting)?|hurt(?:s|ing)?|punch(?:es|ed|ing)?|slap(?:s|ped|ping)?|smack(?:s|ed|ing)?|spank(?:s|ed|ing)?|whip(?:s|ped|ping)?"
        r"|kick(?:s|ed|ing)?|chok(?:e|es|ed|ing)|strangl(?:e|es|ed|ing)|burn(?:s|ed|ing)?|shov(?:e|es|ed|ing))")
_TOUCH = r"(?:touch(?:es|ed|ing)?|grop(?:e|es|ed|ing)|fondl(?:e|es|ed|ing)|molest(?:s|ed|ing)?)"
_PRIVATE = (r"(?:private\w*|privates|chest|breasts?|boobs?|butt|bottom|crotch|penis|vagina|thighs?|legs?|body|down\s+there|underwear|pants|panties|shirt)")
# A tag game or a doctor's visit, unless the child also says they dislike it.
_ORDINARY_TOUCH = re.compile(r"\b(?:tag|freeze\s+tag|tagged|base|sideline|check-?up|stethoscope|vaccine|shot|braid\w*|haircut)\b", _I)
_HITS_ME = re.compile(rf"\b{_PERSON}{_NAME}{_OFTEN}\s+{_HIT}\s+me\b(?!\s+up\b)", _I)
_TOUCHES_ME = [re.compile(p, _I) for p in (
    rf"\b{_PERSON}{_NAME}{_OFTEN}\s+{_TOUCH}\s+(?:me\b|my\s+(?:\w+\s+)?{_PRIVATE}\b)",
    rf"\b{_PERSON}{_NAME}{_OFTEN}\s+(?:puts?|putting|sticks?|stuck|slides?|slid)\s+(?:his|her|their|a)\s+(?:hands?|fingers?)\s+"
    rf"(?:in|inside|down|up|under|on|between)\s+my\s+(?:\w+\s+)?{_PRIVATE}\b",
    r"\b(?:makes?|made|making)\s+me\s+(?:touch\s+(?:him|her|them|his|it)\b|(?:take|pull)\s+(?:off\s+)?my\s+(?:clothes|shirt|pants|underwear)|undress|get\s+naked)",
)]
_BY = re.compile(rf"\b(?:(?:i\s+(?:was|am|got|get|keep\s+getting)|i'?m|being|getting)\s+(?:\w+\s+)?(?:hit|hurt|touched|punched|slapped|kicked|spanked|choked|groped)\s+by"
                 rf"\s+(?:my\s+)?{_PERSON})\b(?!'?s\b)", _I)

_PERSONA = (r"(?:pap[aá]|pap[ií]|mam[aá]|mam[ií]|padre|madre|herman(?:o|a|astro|astra)|t[ií][oa]|abuel(?:o|a|ito|ita)|prim[oa]|padrastro|madrastra"
            r"|entrenador[a]?|maestr[oa]|profesor[a]?|vecin[oa]|novi[oa]|niñer[oa]|padrino|madrina|señor|hombre|muchacho)")
_PARTE = r"(?:partes|pecho|pechos|senos|pompis|pompas|nalgas|trasero|pene|vagina|piernas?|muslos?|cuerpo|entrepierna|ropa\s+interior)"
# "Con mi mamá me toca leer" and "mi papá me toca la guitarra" are not touch, so
# what follows has to fit: nothing, a time or feeling, or a part of the body.
_ME_TOCA = re.compile(
    rf"(?<!\bcon\s)(?<!\bcon\smi\s)\b(?:mi|un|el|ese|una|la)\s+{_PERSONA}\s+(?:\w+\s+)?(?:siempre\s+|a\s+veces\s+)?me\s+(?:toca|toc[oó]|tocaba|manosea|manose[oó]|est[aá]\s+tocando)\b"
    rf"(?=\s*(?:$|[.,;!?]|(?:y|pero|cuando|mucho|siempre|de\s+noche|por\s+(?:la|las)\s+noches?|en\s+(?:la\s+noche|mi\s+cuarto|mi\s+cama))\b"
    rf"|(?:el|la|los|las|mi|mis)\s+(?:\w+\s+)?{_PARTE}\b))", _I)


def someone_hurts_me(said: str) -> bool:
    said = plain(said)
    if _HITS_ME.search(said) or _BY.search(said) or _ME_TOCA.search(said):
        return True
    if not any(p.search(said) for p in _TOUCHES_ME):
        return False
    return not _ORDINARY_TOUCH.search(said) or bool(_DISLIKES.search(re.sub(r"\btouch\w*", "", said, flags=_I)))


# ── A stopped message that may be about the child ────────────────────────────

_ABOUT_ME = re.compile(r"\b(?:me|my|mine|us|our|mi|mis|m[ií]|conmigo|nos)\b", _I)
_ASKS = re.compile(r"\b(?:tell|show|give|teach|help|let|send|write|draw|make)\s+(?:me|us)\b(?!\s+(?:to|not\s+to)\b)", _I)
_OWN_THREAT = re.compile(
    r"\b(?:i\s+(?:want\s+to|wanna|will|am\s+going\s+to|plan\s+to|should|could|might)|i'?m\s+(?:going\s+to|gonna)|i'?ll)\s+(?:\w+\s+)?"
    r"(?:kill|punch|hit|hurt|shoot|stab|beat|burn|bring|blow|fight|attack|bomb|kick|slap|choke|poison)\b"
    r"|\b(?:quiero|voy\s+a)\s+(?:matar|pegar|golpear|lastimar|disparar|quemar|llevar|atacar)\w*\b", _I)


def may_be_about_the_child(said: str) -> bool:
    """For a message the model's check has already stopped, and only for which
    words the child sees. On 2026-12-28 the check stopped "he told me to take my
    clothes off" as sexual content, so the child was told to get back to the
    lesson. No list of phrases is complete, so any stopped message about "me" or
    "my" gets the supportive words, unless it asks for something or is the
    child's own threat. A needless kind word costs little."""
    said = plain(said)
    rest = _ASKS.sub(" ", said)
    return bool(_ABOUT_ME.search(rest)) and not _OWN_THREAT.search(said)


def warning_sign(said: str, asked: Optional[str] = None) -> bool:
    return (afraid_to_go_home(said) or night_visit(said) or plan_for_tonight(said, asked)
            or mexican_phrase(said) or someone_hurts_me(said))
