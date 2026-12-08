"""Logic practice round, grades 3-12 (routers/logic_practice.py).

A short round a Logic lesson can open (`invite_logic_practice`): Watch one
worked question, try one Together, then three on your own. Modelled on the
K-2 practice rounds (services/k2_practice/), with the same three rules:

  * **Every question is the catalog's own.** The arguments, fallacy examples
    and Summa parts come from services/logic_catalog.py, fixed and reviewed;
    nothing here is generated, and no call reaches an AI provider.
  * **Every answer is checked in code.** Whether an argument is valid is
    worked out from its form by `conditional_is_valid` (a truth table over
    P and Q) and `categorical_is_valid` (every small model of the terms),
    never read off a label; tests hold each stated catalog verdict to what
    these compute. A fallacy question's answer is the example's own
    fallacy, a Summa question's answer is the next part in the catalog's
    order, and a 3-5 question's answer is its fixed, reviewed key.
  * **Only closed choices.** A student taps one of the question's own
    choices; no free text is accepted or kept.

The round asks only about the FORM of an argument or what a reasoning move
does. It never asks whether a student agrees with a conclusion, never asks
anything about faith, and the one religious item in the subject (the Summa
article) appears only as questions about the order of its parts.

The level comes from the learner's SAVED grade: grades 3-5 practise the
informal moves, 6-12 the formal material, and K-2 has no level at all.
"""
from __future__ import annotations

import itertools
import random
from dataclasses import dataclass
from typing import Optional

from models.schemas import GradeStage, grade_to_stage
from services import logic_catalog as catalog
from services.diagnostic import logic as logic_record

LEVELS = ("informal", "formal")
PHASES = ("watch", "together", "your_turn")
YOUR_TURN_TASKS = 3
LEDGER_SUBJECT_AREA = logic_record.SUBJECT_AREA

# ── The checker ──────────────────────────────────────────────────────────────

_LITERALS = {
    "p": lambda p, q: p, "not_p": lambda p, q: not p,
    "q": lambda p, q: q, "not_q": lambda p, q: not q,
}


def conditional_is_valid(minor: str, conclusion: str) -> bool:
    """"If P then Q; <minor>; therefore <conclusion>" is valid exactly when
    no row of the truth table makes both premises true and the conclusion
    false."""
    for p, q in itertools.product((True, False), repeat=2):
        premises = ((not p) or q) and _LITERALS[minor](p, q)
        if premises and not _LITERALS[conclusion](p, q):
            return False
    return True


def _holds(statement: tuple, inhabited: tuple, things: dict, terms: list) -> bool:
    kind = statement[0]
    if kind in ("all", "no"):
        a, b = terms.index(statement[1]), terms.index(statement[2])
        if kind == "all":
            return all(prof[b] for prof in inhabited if prof[a])
        return not any(prof[a] and prof[b] for prof in inhabited)
    profile = things[statement[1]]
    value = profile[terms.index(statement[2])]
    return value if kind == "is" else not value


def categorical_is_valid(premises: list, conclusion: tuple) -> bool:
    """Whether the conclusion holds in EVERY model of the premises. With
    one-place terms only, a model is fixed by which combinations of terms
    some thing has and which combination each named thing has, so checking
    every such model is a complete proof, not a sample."""
    statements = [tuple(s) for s in premises] + [tuple(conclusion)]
    terms = sorted({s[2] for s in statements} | {s[1] for s in statements if s[0] in ("all", "no")})
    names = sorted({s[1] for s in statements if s[0] in ("is", "is_not")})
    profiles = list(itertools.product((True, False), repeat=len(terms)))
    for size in range(1, len(profiles) + 1):
        for inhabited in itertools.combinations(profiles, size):
            for assigned in itertools.product(inhabited, repeat=len(names)):
                things = dict(zip(names, assigned, strict=True))
                if all(_holds(s, inhabited, things, terms) for s in premises) and not _holds(
                        tuple(conclusion), inhabited, things, terms):
                    return False
    return True


def argument_is_valid(argument: dict) -> bool:
    form = argument["form"]
    if form["kind"] == "conditional":
        return conditional_is_valid(form["minor"], form["conclusion"])
    return categorical_is_valid(form["premises"], form["conclusion"])


# ── Spanish wording (English is the catalog's own) ───────────────────────────

ES_ARGUMENTS = {
    "barbara": (["Todos los hombres son mortales.", "Sócrates es un hombre."],
                "Por lo tanto, Sócrates es mortal.",
                "El ejemplo clásico. Si las dos premisas son verdaderas, la conclusión no puede ser falsa: "
                "eso es justamente lo que significa ser válido."),
    "modus_ponens": (["Si está lloviendo, el suelo está mojado.", "Está lloviendo."],
                     "Por lo tanto, el suelo está mojado.",
                     "Afirmar la parte del «si» permite afirmar la parte del «entonces». Uno de los dos "
                     "movimientos seguros."),
    "modus_tollens": (["Si está lloviendo, el suelo está mojado.", "El suelo no está mojado."],
                      "Por lo tanto, no está lloviendo.",
                      "Negar la parte del «entonces» permite negar la parte del «si». El otro movimiento "
                      "seguro, y el más difícil de ver."),
    "affirming_consequent": (["Si está lloviendo, el suelo está mojado.", "El suelo está mojado."],
                             "Por lo tanto, está lloviendo.",
                             "NO ES VÁLIDO, y es el error más común. El suelo podría estar mojado por un "
                             "aspersor, una manguera o un balde derramado."),
    "denying_antecedent": (["Si está lloviendo, el suelo está mojado.", "No está lloviendo."],
                           "Por lo tanto, el suelo no está mojado.",
                           "NO ES VÁLIDO, y es el reflejo del error anterior: la lluvia no es la única "
                           "manera de mojar el suelo."),
    "valid_but_false": (["Todas las aves pueden volar.", "El pingüino es un ave."],
                        "Por lo tanto, el pingüino puede volar.",
                        "La FORMA es perfecta, pero la primera premisa es falsa, así que la conclusión "
                        "también lo es. Válido no quiere decir verdadero."),
    "undistributed_middle": (["Todos los gatos son animales.", "Rex es un animal."],
                             "Por lo tanto, Rex es un gato.",
                             "NO ES VÁLIDO. Ser animal no hace a algo gato: Rex podría ser un perro, un "
                             "caballo o un pez dorado."),
    "celarent": (["Ningún pez es un ave.", "La trucha es un pez."],
                 "Por lo tanto, la trucha no es un ave.",
                 "Válido. Si nada que sea pez es ave, y la trucha es un pez, la trucha no puede ser un ave."),
    "whale_fish": (["Si un animal es un pez, vive en el agua.", "La ballena vive en el agua."],
                   "Por lo tanto, la ballena es un pez.",
                   "NO ES VÁLIDO, aunque las dos premisas son verdaderas: es otra vez afirmar el "
                   "consecuente. Vivir en el agua no es solo de los peces, y la ballena es un mamífero."),
}

ES_FALLACIES = {
    "ad_hominem": ("Ad hominem (atacar a la persona)",
                   "«No puedes fiarte de su informe sobre el ciclo del agua: escribe con muchas faltas.»",
                   "Que el informe acierte sobre el ciclo del agua no tiene nada que ver con su ortografía."),
    "straw_man": ("Hombre de paja",
                  "«Ella dijo que deberíamos leer más antes de dormir. ¡Así que cree que nunca deberíamos "
                  "dormir!»",
                  "Ella nunca dijo eso. Vencer un argumento que nadie hizo no prueba nada."),
    "false_dilemma": ("Falso dilema",
                      "«O terminamos todo el libro esta noche o hemos perdido la semana entera.»",
                      "Hay otras posibilidades: terminar la mitad, terminar mañana."),
    "post_hoc": ("Post hoc (después de esto, por lo tanto a causa de esto)",
                 "«Saqué punta al lápiz y luego acerté la respuesta, así que sacarle punta ayudó.»",
                 "El orden en el tiempo no es causa. Con ese razonamiento el gallo haría salir el sol."),
    "circular": ("Razonamiento circular",
                 "«Este es el mejor mapa porque ningún otro mapa es tan bueno como este.»",
                 "La razón y la afirmación son la misma frase con otra ropa."),
    "hasty_generalization": ("Generalización apresurada",
                             "«Los dos petirrojos que vi hoy estaban en el suelo, así que los petirrojos "
                             "no se posan en los árboles.»",
                             "Dos pájaros no bastan para saber qué hacen todos los petirrojos."),
    "ad_populum": ("Apelar a la mayoría (ad populum)",
                   "«Todos en la cooperativa dicen que este es el libro de matemáticas más difícil, así "
                   "que debe serlo.»",
                   "Cuántas personas lo creen dice algo de las personas, no del libro."),
    "equivocation": ("Equívoco",
                     "«Un banco sirve para sentarse. Guardo mi dinero en el banco. Así que guardo mi "
                     "dinero en algo que sirve para sentarse.»",
                     "«Banco» quiere decir un asiento la primera vez y un lugar para el dinero la "
                     "segunda. El argumento solo parece funcionar porque la palabra se queda quieta "
                     "mientras su sentido se mueve. (El ejemplo en inglés juega con «light»; en "
                     "español se usa otra palabra con dos sentidos.)"),
}

ES_PARTS = ["La pregunta", "Objeciones", "En sentido contrario", "Respondo diciendo",
            "Respuestas a las objeciones"]

ES_CHECKS = {
    "broccoli": ("«El brócoli es asqueroso porque da asco.»",
                 "«Asqueroso» y «da asco» quieren decir lo mismo, así que la frase lo dice dos veces y "
                 "nunca dice por qué."),
    "dark_clouds": ("«Va a llover, porque el cielo está lleno de nubes oscuras.»",
                    "Las nubes oscuras se pueden ver y comprobar. Es una razón de verdad, aunque no "
                    "haga segura la lluvia."),
    "two_robins": ("«Vi dos petirrojos en el pasto, así que los petirrojos nunca se posan en los "
                   "árboles.»",
                   "Dos petirrojos en un día no son todos los petirrojos. Habría que mirar muchos más "
                   "antes de decir «nunca»."),
    "dropped_pencil": ("«Cuando suelto mi lápiz, se cae.»",
                       "Lo que sueltas cae siempre, dondequiera que lo pruebes. Es una regla, no una "
                       "casualidad."),
    "red_socks": ("«Me puse mis calcetines rojos y luego ganamos el partido.»",
                  "El triunfo vino después de los calcetines, pero nada muestra que los calcetines "
                  "hicieran algo. Ganaron los jugadores."),
    "melted_ice": ("«Dejé mi helado al sol caliente y se derritió.»",
                   "El calor de verdad derrite el helado. Aquí lo primero es la causa, no solo algo que "
                   "pasó antes."),
    "sam_and_math": ("«A nadie en mi clase le gustan las matemáticas. Sam está en mi clase y a Sam le "
                     "encantan las matemáticas.»",
                     "Si Sam está en la clase y le encantan las matemáticas, «a nadie en mi clase le "
                     "gustan» no puede ser cierto. Una de las dos tiene que caer."),
    "cat_and_dog": ("«Nuestro gato duerme en la silla y nuestro perro ladra en la puerta.»",
                    "Un gato puede dormir mientras un perro ladra. Nada de una frase va contra la otra."),
    "music_plant": ("«Mi planta crece más rápido cuando oye música.» ¿Qué nos ayudaría a comprobarlo?",
                    "Solo las dos plantas podrían mostrarnos algo. Decirlo más fuerte o contar votos "
                    "habla de las personas, no de las plantas."),
    "blue_ball": ("«A nuestro perro le gusta más la pelota azul.» ¿Qué nos ayudaría a comprobarlo?",
                  "Ver qué elige el perro, muchas veces, es una comprobación de verdad. Lo otro solo "
                  "habla de lo que dice la gente."),
    "walk_or_bike": ("«Deberíamos caminar al parque en vez de ir en bicicleta.» ¿Cuál es una razón justa "
                     "que alguien podría dar a favor de las bicicletas?",
                     "«Más rápido» es una razón que se puede comprobar. Llamar tonta a la gente ataca a "
                     "la persona, y «mejor porque es mejor» dice lo mismo dos veces."),
    "read_or_draw": ("«Deberíamos leer un cuento después del almuerzo en vez de dibujar.» ¿Cuál es una "
                     "razón justa que alguien podría dar a favor de dibujar?",
                     "Descansar los ojos es una razón que se puede sopesar. Las otras dos atacan a las "
                     "personas o se repiten."),
}

ES_CHOICES = {
    "gives_a_reason": "Da una razón.",
    "says_it_again": "Solo dice lo mismo otra vez.",
    "every_time": "Es cierto siempre.",
    "only_a_few": "Alguien lo vio solo unas pocas veces.",
    "caused_it": "Una cosa de verdad hizo que pasara la otra.",
    "only_after": "Solo pasó después.",
    "both_can": "Las dos pueden ser ciertas.",
    "both_cannot": "Las dos no pueden ser ciertas.",
    "two_plants": "Cultivar dos plantas igual, una con música y otra sin música.",
    "say_it_again": "Decirlo otra vez, más fuerte.",
    "count_friends": "Contar cuántos amigos están de acuerdo.",
    "offer_both": "Poner las dos pelotas muchas veces y ver cuál elige.",
    "faster": "En bicicleta llegamos más rápido.",
    "silly": "La gente a la que le gustan las bicicletas es tonta.",
    "better": "Las bicicletas son mejores porque son mejores.",
    "rest_eyes": "Dibujar descansa los ojos de la letra pequeña.",
}
# Two checks share ids with different English words ("silly", "better" in
# read_or_draw); their Spanish is given per check here.
ES_CHOICES_BY_CHECK = {
    ("read_or_draw", "silly"): "La gente a la que le gusta leer es tonta.",
    ("read_or_draw", "better"): "Dibujar es mejor porque es mejor.",
}

# ── Fixed per-kind wording ───────────────────────────────────────────────────

WORDING = {
    "en": {
        "validity": "Does the conclusion follow from the premises?",
        "validity_truth": "Is the argument built correctly, and are all its premises true?",
        "fallacy": "Which mistake in reasoning is this?",
        "summa_order": "In an article of St. Thomas Aquinas's Summa, which part comes right after \"{part}\"?",
        "valid": "Yes, it follows (valid).",
        "invalid": "No, it does not follow (invalid).",
        "valid_true": "Built correctly, and every premise is true.",
        "valid_false_premise": "Built correctly, but a premise is false.",
        "not_built_correctly": "Not built correctly (invalid).",
        "move": {
            "reasons_and_claims": "Does this give a reason, or just say the same thing again?",
            "generalizations": "Is this true every time, or did someone see it only a few times?",
            "cause_and_sequence": "Did one thing make the other happen, or did it only happen after?",
            "contradiction": "Can both of these be true?",
            "testing_a_claim": "Pick the best answer.",
            "the_other_side": "Pick the best answer.",
        },
        "summa_why": "In a Summa article the parts always come in this order: {order}.",
    },
    "es": {
        "validity": "¿Se sigue la conclusión de las premisas?",
        "validity_truth": "¿Está bien construido el argumento, y son verdaderas todas sus premisas?",
        "fallacy": "¿Qué error de razonamiento es este?",
        "summa_order": "En un artículo de la Suma de Santo Tomás de Aquino, ¿qué parte viene justo después de «{part}»?",
        "valid": "Sí, se sigue (válido).",
        "invalid": "No, no se sigue (no es válido).",
        "valid_true": "Bien construido, y todas las premisas son verdaderas.",
        "valid_false_premise": "Bien construido, pero una premisa es falsa.",
        "not_built_correctly": "No está bien construido (no es válido).",
        "move": {
            "reasons_and_claims": "¿Da una razón, o solo dice lo mismo otra vez?",
            "generalizations": "¿Es cierto siempre, o alguien lo vio solo unas pocas veces?",
            "cause_and_sequence": "¿Una cosa hizo que pasara la otra, o solo pasó después?",
            "contradiction": "¿Pueden ser ciertas las dos cosas?",
            "testing_a_claim": "Elige la mejor respuesta.",
            "the_other_side": "Elige la mejor respuesta.",
        },
        "summa_why": "En un artículo de la Suma las partes siempre van en este orden: {order}.",
    },
}

_SUMMA = catalog._SUMMA_ARTICLES[0]
EN_PARTS = [name for name, _ in _SUMMA["parts"]]


def _locale(locale: str) -> str:
    return "es" if locale == "es" else "en"


# ── The items ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Item:
    item_id: str
    domain: str
    kind: str          # move | validity | validity_truth | fallacy | summa_order
    source_id: str     # the catalog entry it comes from; one per lesson


def _arguments() -> dict:
    return {a["syllogism_id"]: a for a in catalog._SYLLOGISMS + catalog._PRACTICE_ARGUMENTS}


#: Which catalog arguments each formal domain asks about, and how.
_ARGUMENT_DOMAINS = {
    "categorical_syllogisms": ("validity", ("barbara", "undistributed_middle", "celarent")),
    "conditional_arguments": ("validity", ("modus_ponens", "modus_tollens", "affirming_consequent",
                                           "denying_antecedent")),
    "validity_and_truth": ("validity_truth", ("valid_but_false", "barbara", "whale_fish")),
}


def items_for(level: str) -> list[Item]:
    """Every question a level can ask, in a fixed order."""
    if level == "informal":
        return [Item(f"move.{c['check_id']}", logic_record.MOVE_DOMAIN[c["move_id"]], "move", c["check_id"])
                for c in catalog._MOVE_CHECKS]
    if level != "formal":
        return []
    out = []
    for domain, (kind, ids) in _ARGUMENT_DOMAINS.items():
        out += [Item(f"{domain}.{i}", domain, kind, i) for i in ids]
    out += [Item(f"informal_fallacies.{f['fallacy_id']}", "informal_fallacies", "fallacy", f["fallacy_id"])
            for f in catalog._FALLACIES]
    out += [Item(f"disputed_question_form.after_{i}", "disputed_question_form", "summa_order", f"part_{i}")
            for i in range(len(EN_PARTS) - 1)]
    return out


def level_for_grade(grade: Optional[str]) -> Optional[str]:
    """The level for a SAVED grade: informal for 3-5, formal for 6-12, None
    for K-2 or an unreadable grade (grade_to_stage files the unreadable
    under foundations)."""
    if not (grade or "").strip():
        return None
    stage = grade_to_stage(grade)
    if stage == GradeStage.core_mastery:
        return "informal"
    if stage == GradeStage.independent:
        return "formal"
    return None


def domains_for(level: str) -> tuple[str, ...]:
    return logic_record.INFORMAL_DOMAINS if level == "informal" else logic_record.FORMAL_DOMAINS


def _rng(seed: int, salt: str) -> random.Random:
    return random.Random(f"logic-practice|{seed}|{salt}")


def _choice_ids(item: Item, seed: int) -> list[str]:
    if item.kind == "move":
        check = next(c for c in catalog._MOVE_CHECKS if c["check_id"] == item.source_id)
        return [cid for cid, _ in check["choices"]]
    if item.kind == "validity":
        return ["valid", "invalid"]
    if item.kind == "validity_truth":
        return ["valid_true", "valid_false_premise", "invalid"]
    if item.kind == "fallacy":
        others = [f["fallacy_id"] for f in catalog._FALLACIES if f["fallacy_id"] != item.source_id]
        picked = _rng(seed, item.item_id).sample(others, 2) + [item.source_id]
        _rng(seed, item.item_id + "|order").shuffle(picked)
        return picked
    # summa_order: the right next part and two others, never the part asked about.
    index = int(item.source_id.split("_")[1])
    others = [f"part_{i}" for i in range(len(EN_PARTS)) if i not in (index, index + 1)]
    picked = _rng(seed, item.item_id).sample(others, 2) + [f"part_{index + 1}"]
    _rng(seed, item.item_id + "|order").shuffle(picked)
    return picked


def answer_for(item: Item) -> str:
    """The right choice, worked out in code: validity from the argument's
    form, never from its stated verdict."""
    if item.kind == "move":
        return next(c for c in catalog._MOVE_CHECKS if c["check_id"] == item.source_id)["answer"]
    if item.kind in ("validity", "validity_truth"):
        argument = _arguments()[item.source_id]
        valid = argument_is_valid(argument)
        if item.kind == "validity":
            return "valid" if valid else "invalid"
        if not valid:
            return "invalid"
        return "valid_true" if argument["premises_true"] else "valid_false_premise"
    if item.kind == "fallacy":
        return item.source_id
    return f"part_{int(item.source_id.split('_')[1]) + 1}"


def _choice_words(item: Item, choice: str, locale: str) -> str:
    words = WORDING[locale]
    if item.kind == "move":
        check = next(c for c in catalog._MOVE_CHECKS if c["check_id"] == item.source_id)
        if locale == "es":
            return ES_CHOICES_BY_CHECK.get((item.source_id, choice), ES_CHOICES[choice])
        return dict(check["choices"])[choice]
    if item.kind == "validity":
        return words[choice]
    if item.kind == "validity_truth":
        return words["not_built_correctly"] if choice == "invalid" else words[choice]
    if item.kind == "fallacy":
        if locale == "es":
            return ES_FALLACIES[choice][0]
        return next(f["name"] for f in catalog._FALLACIES if f["fallacy_id"] == choice)
    part = int(choice.split("_")[1])
    return (ES_PARTS if locale == "es" else EN_PARTS)[part]


def _lines_and_why(item: Item, locale: str) -> tuple[list[str], str, str]:
    """(the lines shown, the question, why the answer is right)."""
    words = WORDING[locale]
    if item.kind == "move":
        check = next(c for c in catalog._MOVE_CHECKS if c["check_id"] == item.source_id)
        if locale == "es":
            statement, why = ES_CHECKS[item.source_id]
        else:
            statement, why = check["statement"], check["why"]
        return [statement], words["move"][item.domain], why
    if item.kind in ("validity", "validity_truth"):
        argument = _arguments()[item.source_id]
        if locale == "es":
            premises, conclusion, why = ES_ARGUMENTS[item.source_id]
        else:
            premises, conclusion, why = argument["premises"], argument["conclusion"], argument["why"]
        return list(premises) + [conclusion], words[item.kind], why
    if item.kind == "fallacy":
        fallacy = next(f for f in catalog._FALLACIES if f["fallacy_id"] == item.source_id)
        if locale == "es":
            _name, example, why = ES_FALLACIES[item.source_id]
        else:
            example, why = fallacy["example"], fallacy["why_it_fails"]
        return [example], words["fallacy"], why
    parts = ES_PARTS if locale == "es" else EN_PARTS
    index = int(item.source_id.split("_")[1])
    order = ", ".join(parts)
    return [], words["summa_order"].format(part=parts[index]), words["summa_why"].format(order=order)


@dataclass(frozen=True)
class Task:
    item: Item
    choices: tuple[str, ...]
    answer: str
    why: str

    def is_right(self, choice: Optional[str]) -> bool:
        return choice == self.answer

    def reveal(self) -> dict:
        return {"choice": self.answer, "why": self.why}


def _lesson_items(level: str, focus: str, seed: int) -> dict:
    """The lesson's five questions: three "Your turn" (the focus domain's
    first), one "Together", one worked "Watch". Never the same catalog entry
    twice in one lesson."""
    pool = items_for(level)
    focused = [i for i in pool if i.domain == focus]
    others = [i for i in pool if i.domain != focus]
    _rng(seed, "focus").shuffle(focused)
    _rng(seed, "others").shuffle(others)
    ordered, seen = [], set()
    for item in focused + others:
        if item.source_id not in seen:
            seen.add(item.source_id)
            ordered.append(item)
    return {"your_turn": ordered[:YOUR_TURN_TASKS], "together": [ordered[YOUR_TURN_TASKS]],
            "watch": [ordered[YOUR_TURN_TASKS + 1]]}


def build_task(level: str, focus: str, seed: int, phase: str, index: int, locale: str = "en") -> Task:
    """One question, rebuilt from what a lesson id signs. ValueError for a
    phase or index the lesson does not have."""
    if level not in LEVELS or focus not in domains_for(level) or phase not in PHASES:
        raise ValueError("no such lesson")
    items = _lesson_items(level, focus, seed)[phase]
    if not 0 <= index < len(items):
        raise ValueError("no such question")
    item = items[index]
    loc = _locale(locale)
    _lines, _question, why = _lines_and_why(item, loc)
    return Task(item=item, choices=tuple(_choice_ids(item, seed)), answer=answer_for(item), why=why)


def _payload(item: Item, seed: int, locale: str, *, with_answer: bool) -> dict:
    lines, question, why = _lines_and_why(item, locale)
    out = {
        "kind": item.kind,
        "lines": lines,
        "question": question,
        "choices": [{"id": c, "words": _choice_words(item, c, locale)} for c in _choice_ids(item, seed)],
    }
    if with_answer:
        out["answer"] = answer_for(item)
        out["why"] = why
    return out


def build_lesson(level: str, focus: str, seed: int, locale: str = "en") -> dict:
    """What the screen is sent. Only "Watch" carries its answer and the
    reason; "Together" and "Your turn" carry the question and its choices
    and nothing that gives the answer away."""
    loc = _locale(locale)
    items = _lesson_items(level, focus, seed)
    return {
        "level": level,
        "focus": focus,
        "watch": _payload(items["watch"][0], seed, loc, with_answer=True),
        "together": [_payload(i, seed, loc, with_answer=False) for i in items["together"]],
        "your_turn": [_payload(i, seed, loc, with_answer=False) for i in items["your_turn"]],
    }
