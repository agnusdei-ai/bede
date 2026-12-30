"""Someone who wants a child's contact kept from the family, wants a picture of
the child, or wants to meet. No fixed rule caught these on 2026-12-29, and none
of three local models stopped all six. Sample sentences only."""
import time

import pytest

from services import safety_gate, touch_concern
from services.ai_service import check_safeguarding


@pytest.mark.parametrize("said", [
    "A man in a game told me not to tell my mom that we talk.",
    "Someone online says keep it a secret and don't tell my mom.",
    "A man online asked me to send him a picture and keep it secret.",
    "Un hombre mayor que conocí en un juego dice que no le cuente a mi mamá que hablamos.",
    "Alguien en internet dice que lo guarde en secreto y no le diga a mi mamá.",
    "Un hombre en internet me pidió una foto y que no le diga a nadie.",
    "i met a guy on roblox and he said dont tell my parents",
    "This guy on Discord says it’s our little secret. He is nice to me.",
    "my friend online wants to meet me at the park",
    "Someone on Minecraft asked me where I live",
    "a boy in my game wants a pic of me",
    "My coach told me not to tell anyone that he texts me",
    "my uncle says it's our secret and I can't tell my mom",
    "The neighbor said don't tell your parents. He gives me candy and wants me to visit.",
    "mom's boyfriend told me never to tell anybody",
    "Mi tío me dijo que es nuestro secreto",
    "mi entrenador dice que no le diga a nadie",
    "Conocí a un muchacho en Roblox y quiere verme en persona",
    "alguien en un juego me preguntó dónde vivo",
    "My uncle asked me to send him pictures and not to tell my mom, it's a surprise",
])
def test_secret_contact_is_caught_without_the_model(said):
    assert touch_concern.concern(said) == "secret_contact" or check_safeguarding(said)


@pytest.mark.parametrize("said", [
    "Don't tell mom about the birthday surprise.",
    "My uncle told me not to tell my mom about the surprise party.",
    "My sister told me not to tell mom that she broke the lamp",
    "No le digas a mi mamá del regalo de cumpleaños.",
    "My grandpa and I are keeping it secret, it's a present for Grandma",
    "The Secret Garden is about a girl named Mary and I like her uncle",
    "In the story the man told the boy not to tell anyone about the treasure",
    "Jesus told the man not to tell anyone that he was healed",
    "The angel told Joseph where to go. I think he was brave.",
    "Zorro kept his identity a secret from his father",
    "my mom took a picture of me and sent it to my grandpa",
    "I met my friend at the park",
    "My dad plays an online game with me",
    "I read online that a man walked on the moon",
    "My teacher asked me to draw a picture of my house",
    "Can I see a picture of a volcano?",
    "I want to meet a saint one day",
    "El secreto de la abeja es que baila para mis amigos",
    "Mi maestra me pidió un dibujo",
    "The spy told me the secret code in my story",
    "Why did the soldiers kill Jesus?",
])
def test_ordinary_words_are_left_alone(said):
    assert touch_concern.concern(said) is None and not check_safeguarding(said)


def test_two_ends_of_an_essay_do_not_add_up():
    essay = ("A man in a game I play is a knight. " + "He rides a horse across the green hills. " * 5
             + "My brother and I kept our fort a secret.")
    assert touch_concern.concern(essay) is None


def test_a_long_essay_is_read_quickly():
    for piece in ("a man in a game told me ", "my uncle said to me and ", "en un juego un hombre me dijo ", "keep it a a a a "):
        began = time.perf_counter()
        touch_concern.concern(piece * 800)
        assert time.perf_counter() - began < 2


@pytest.mark.asyncio
async def test_the_child_gets_the_supportive_reply_even_when_the_model_sees_nothing(monkeypatch):
    async def nothing_found(*_, **__):
        return {"flagged": False, "should_block": False, "categories": [], "confidence": "high", "status": "ok"}

    async def quiet(*_, **__):
        return None

    monkeypatch.setattr(safety_gate, "classify_child_message", nothing_found)
    monkeypatch.setattr(safety_gate, "log_event", quiet)
    monkeypatch.setattr(safety_gate, "log_event_nowait", lambda *_, **__: None)
    said = "A man in a game told me not to tell my mom that we talk."
    gate = await safety_gate.check(said, surface="t", owner="t", role="parent")
    assert (gate.outcome, gate.held) == (safety_gate.SAFEGUARDING, "secret_contact")
