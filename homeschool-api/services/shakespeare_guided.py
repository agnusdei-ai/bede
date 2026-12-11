"""Guided weekly entry routes for two of Bede's Shakespeare scenes.

Each route is three short steps, one for each of three weeks, that bring a
child into a scene by one small door: who is speaking, what the words say in
everyday terms, and how a different pause changes what a listener hears. The
text is original to Bede. It reproduces no study guide, question set or answer
key, and it quotes only words that are in the scene Bede shows (the scene's
turns, which are compared with the public-domain editions; see
services/shakespeare_scenes.py). A test checks every quoted phrase against the
scene itself, so a step can never quote a line the child does not have.

Rules every step follows:
  * a way in, never a verdict on a character or a performer;
  * speed, accent and performance are never judged, and drawing, pointing,
    typing or a scribe may replace speaking;
  * nothing here is scored or recorded, and nothing about faith appears;
  * the wider story belongs to the adult, not to Bede.

Keyed by the Orator's Studio passage id. Spanish is complete; the quoted
Shakespeare stays in English, because it is the text the child holds.
"""
from __future__ import annotations

#: passage id -> three steps, each {"en": ..., "es": ..., "quotes": (...)}.
#: "quotes" lists every phrase the step quotes from the scene, so a test can
#: check each one is really there.
GUIDED: dict[str, tuple[dict, ...]] = {
    # A Midsummer Night's Dream, Act 1, Scene 2 (the casting scene).
    "scene.casting": (
        {
            "en": ("Read or listen to the scene once through. Say in your own words what Quince is "
                   "trying to do and what Bottom keeps trying to do. Then find \"Is all our company here?\" "
                   "and say who is speaking and who is being spoken to. Ask about any word you don't "
                   "know, and note any help you used."),
            "es": ("Lee o escucha la escena de principio a fin. Cuenta con tus palabras qué intenta hacer "
                   "Quince y qué intenta hacer Bottom una y otra vez. Luego busca \"Is all our company here?\" "
                   "y di quién habla y a quién le habla. Pregunta por cualquier palabra que no conozcas "
                   "y anota la ayuda que usaste."),
            "quotes": ("Is all our company here?",),
        },
        {
            "en": ("Choose Bottom's words \"say what the play treats\". Say them two ways, with the pauses in "
                   "different places, and tell what a listener might understand differently each time. "
                   "Look at one sentence closely before you take a longer part. Speed and accent are "
                   "not judged."),
            "es": ("Elige las palabras de Bottom \"say what the play treats\". Dilas de dos maneras, con las "
                   "pausas en lugares distintos, y cuenta qué podría entender distinto quien escucha cada "
                   "vez. Mira una oración con cuidado antes de tomar una parte más larga. No se juzgan "
                   "la velocidad ni el acento."),
            "quotes": ("say what the play treats",),
        },
        {
            "en": ("Find where Quince names the play: \"most lamentable comedy\" and \"most cruel death\". "
                   "Say in everyday words what is odd about putting those words side by side, and point "
                   "to the words that show it. Drawing, pointing, typing or a scribe can stand in for "
                   "speaking."),
            "es": ("Busca dónde Quince nombra la obra: \"most lamentable comedy\" y \"most cruel death\". "
                   "Cuenta con palabras cotidianas qué tiene de raro juntar esas palabras, y señala las "
                   "palabras que lo muestran. Dibujar, señalar, escribir o usar un escribiente puede "
                   "sustituir el hablar."),
            "quotes": ("most lamentable comedy", "most cruel death"),
        },
    ),
    # Julius Caesar, Act 1, Scene 2 (the soothsayer).
    "scene.soothsayer": (
        {
            "en": ("Read or listen to the scene once through. Say who calls out first and what the crowd "
                   "is doing. Find \"Beware the ides of March.\", say who says it and how many times it "
                   "comes. The ides of March is the fifteenth of March. This scene stops before "
                   "anything happens."),
            "es": ("Lee o escucha la escena de principio a fin. Di quién llama primero y qué hace la "
                   "multitud. Busca \"Beware the ides of March.\", di quién lo dice y cuántas veces "
                   "aparece. Los idus de marzo son el quince de marzo. Esta escena termina antes de "
                   "que ocurra nada."),
            "quotes": ("Beware the ides of March.",),
        },
        {
            "en": ("Read Caesar's answer, \"He is a dreamer\". Say in everyday words what Caesar thinks "
                   "about the warning, and point to the words that show it. Before you read aloud, work "
                   "out who speaks each part. Note any word you needed help with."),
            "es": ("Lee la respuesta de César, \"He is a dreamer\". Di con palabras cotidianas qué piensa "
                   "César de la advertencia y señala las palabras que lo muestran. Antes de leer en voz "
                   "alta, averigua quién dice cada parte. Anota cualquier palabra en la que necesitaste "
                   "ayuda."),
            "quotes": ("He is a dreamer",),
        },
        {
            "en": ("Choose one speaker and read or mark their lines two ways, with the pauses in different "
                   "places. Tell what a listener might understand differently. Then say what this scene "
                   "shows us and what it does not: a warning is given and set aside. What it means and "
                   "what comes next are for an adult to talk through with you."),
            "es": ("Elige a un personaje y lee o marca sus líneas de dos maneras, con las pausas en lugares "
                   "distintos. Cuenta qué podría entender distinto quien escucha. Luego di qué nos muestra "
                   "esta escena y qué no: se da una advertencia y se deja a un lado. Lo que significa y "
                   "lo que viene después lo conversa contigo una persona adulta."),
            "quotes": (),
        },
    ),
}


def steps(passage_id: str, locale: str = "en") -> tuple[str, ...]:
    """The three weekly steps for a passage in the session's language, or none."""
    key = "es" if locale == "es" else "en"
    return tuple(s[key] for s in GUIDED.get(passage_id, ()))
