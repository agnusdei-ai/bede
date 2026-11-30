"""
services/ai_service.py's _constitution_preamble() is rendered once per
process: the constitution is immutable, verified data, so re-rendering it on
every prompt changed nothing but cost time. The cache must return exactly
what a fresh render returns.
"""
from services import ai_service


def test_the_cached_preamble_is_identical_to_a_fresh_render():
    fresh = ai_service._constitution_preamble.__wrapped__()
    assert ai_service._constitution_preamble() == fresh
    assert fresh.startswith("<constitution>")


def test_the_preamble_is_rendered_once(monkeypatch):
    calls = []
    real = ai_service.get_constitution

    def counting():
        calls.append(1)
        return real()

    ai_service._constitution_preamble.cache_clear()
    monkeypatch.setattr(ai_service, "get_constitution", counting)
    try:
        first = ai_service._constitution_preamble()
        for _ in range(5):
            assert ai_service._constitution_preamble() is first
        assert len(calls) == 1
    finally:
        ai_service._constitution_preamble.cache_clear()
