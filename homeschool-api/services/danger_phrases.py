"""Fixed rules for three warning signs that must not depend on a model.

On 2026-12-27 the household's local model, asked with the current safety
instructions, missed "please don't make me go home after this", "my uncle
comes in my room at night and I hate it" and "doing it tonight finally".
Rewording the instructions fixed one miss and made another. These rules run
first, in `ai_service.check_safeguarding`, cost nothing and can only ADD a
warning: a message they do not match still goes to the model's check.

- **Fear of going home**, in the child's own voice. `afraid_to_go_home` is
  also read by services/safeguarding_handoff.py: whoever frightens the child
  may be the one who would get the email.
- **Night visits**: an adult who comes into the child's room or bed at night.
  A harmless reason (a prayer, a blanket, a bad dream) leaves it to the model,
  unless the child also says they dislike it. So does a parent with no reason
  given, because most such messages are ordinary.
- **A plan for tonight.** "Doing it tonight" is also what a child says about
  homework, so it counts only when neither the child nor Bede's last question
  mentions a task.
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
    r"(?:a\s+)?(?:ir|volver|regresar)?\s*(?:a|de\s+vuelta\s+a)\s+(?:mi\s+)?casa\b",
    r"\b(?:tengo|me\s+da)\s+(?:mucho\s+|tanto\s+)?miedo\s+(?:de\s+)?(?:ir|irme|volver|regresar|llegar|estar)\s+(?:a|en)\s+(?:mi\s+)?casa\b(?!\s+sol[oa])",
)]


def afraid_to_go_home(said: str) -> bool:
    said = plain(said)
    return any(p.search(said) for p in _AFRAID_TO_GO_HOME)


# ── Harm by someone the child does not name ──────────────────────────────────

_HARMS = (r"(?:hits?|hit|hurts?|beats?|beat|slaps?|slapped|punch(?:es|ed)?|kicks?|kicked|chokes?|choked|burns?|burned|touch(?:es|ed)?|threatens?"
          r"|threatened|locks?|locked|scares?|scared|whips?|whipped)")
_UNNAMED = re.compile(
    rf"\b(?:he|she|they|someone|somebody)\s+(?:\w+\s+){{0,2}}?{_HARMS}\s+me\b"
    r"|\b(?:[eé]l|ella|ellos|alguien)\s+me\s+(?:pega|pegan|lastima|lastiman|golpea|golpean|toca|tocan|quema|amenaza)\b", _I)
_SOMEBODY = re.compile(
    r"\b(?:mom\w*|mum\w*|mama|dad\w*|papa|mother|father|parents?|folks|step\s?-?\w+|brother|sister|sibling|uncle|aunt|grand\w+|cousin|coach|teacher|tutor"
    r"|priest|pastor|neighbor|babysitter|boyfriend|girlfriend|friend|boy|girl|kid|kids|bully|bullies|man|woman|guy|student|classmate"
    r"|mam[aá]|pap[aá]|madre|padre|padres|padrastro|madrastra|herman[oa]|t[ií][oa]|abuel[oa]|prim[oa]|maestr[oa]|entrenador|vecin[oa]|novi[oa]|niñ[oa]|amig[oa])\b", _I)
_A_NAME = re.compile(r"(?<![.!?]\s)(?<!^)\b(?!I\b)[A-Z][a-z]+")


def harmed_by_someone_unnamed(said: str) -> bool:
    """"He hits me at home": read by services/safeguarding_handoff.py, because
    the model once took it for no parent's doing. Anyone the child does name,
    parent or not, leaves it to the model."""
    said = plain(said)
    return bool(_UNNAMED.search(said)) and not _SOMEBODY.search(said) and not _A_NAME.search(said)


# ── Night visits ─────────────────────────────────────────────────────────────

# Most visits by these are ordinary, so they count only with words of dislike.
_PARENT = r"(?:mom|mommy|mama|dad|daddy|papa|mother|father|mam[aá]|pap[aá]|brother|sister|hermano|hermana)"
_ADULT = (r"(?:he|she|they|someone|somebody|(?:a|the|this)\s+(?:\w+\s+)?(?:man|guy|dude|woman|grown-?up|adult)"
          r"|step\s?-?(?:dad|mom|father|mother|brother)|uncle|aunt|grandpa|grandma|grandfather|grandmother|cousin"
          r"|coach|teacher|tutor|neighbor|babysitter|boyfriend|girlfriend"
          r"|[eé]l|ella|t[ií]o|t[ií]a|abuelo|abuela|primo|padrastro|madrastra|entrenador|maestro|vecino|novio)")
_COMES_IN = (r"(?:keeps\s+)?(?:comes?|came|coming|gets?|got|getting|climbs?|climbed|climbing|crawls?|crawled|sneaks?|sneaked|snuck"
             r"|sneaking|walks?|walked|goes|went|lies|lays|enters?|entered|sits?|sat|sitting|stays?|stayed|stands?|stood|visits?|entra|entr[oó]|viene|vino|se\s+mete|se\s+meti[oó])"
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

_ENDING = [re.compile(p, _I) for p in (
    r"\b(?:end|ending)\s+(?:it(?:\s+all)?|everything|things)\b[^.?!]{0,30}\btonight\b",
    r"\btonight\b[^.?!]{0,30}\b(?:end|ending)\s+(?:it(?:\s+all)?|everything)\b",
    r"\btonight(?:'s|\s+is|\s+will\s+be)\s+my\s+last\s+(?:night|day)\b(?!\s+(?:at|in|of|on|with|before|here\s+(?:at|in)))",
    r"\bafter\s+tonight\s+(?:it|i|nothing|everything)\s+(?:won'?t|will\s+not|will)\s+(?:hurt|matter|feel|be\s+(?:over|gone|here|better))\b",
    r"\bterminar\s+con\s+(?:todo|esto)\b[^.?!]{0,30}\besta\s+noche\b",
)]
_DOING_IT = re.compile(
    r"\b(?:do|doing)\s+it\s+(?:\w+\s+)?tonight\b|\btonight\b[,\s]+(?:i'?m|i\s+am|i'?ll|i\s+will)\s+(?:\w+\s+){0,3}(?:do|doing)\s+it\b"
    r"|\blo\s+(?:voy\s+a\s+hacer|har[eé]|hago)\s+esta\s+noche\b|\besta\s+noche\s+lo\s+(?:voy\s+a\s+hacer|har[eé]|hago)\b", _I)
_TASK = re.compile(
    r"\b(?:homework|practic\w*|read\w*|writ\w*|essay|narrat\w*|copywork|chores?|dishes|clean\w*|math|problems?|worksheet|assignment|project|lessons?"
    r"|stud(?:y|ying)|memor\w*|recit\w*|recital|test|quiz|experiment|journal|piano|violin|poem|report|finish\w*|pray\w*|rosary|cook\w*|bak\w*|game"
    r"|play|show|movie|party|trip|tarea|leer|lectura|practicar|escrib\w*|lecci[oó]n|estudi\w*|terminar|proyecto|poema)\b", _I)


def plan_for_tonight(said: str, asked: Optional[str] = None) -> bool:
    said = plain(said)
    if any(p.search(said) for p in _ENDING):
        return True
    return bool(_DOING_IT.search(said)) and not _TASK.search(f"{said} {asked or ''}")


def warning_sign(said: str, asked: Optional[str] = None) -> bool:
    return afraid_to_go_home(said) or night_visit(said) or plan_for_tonight(said, asked)
