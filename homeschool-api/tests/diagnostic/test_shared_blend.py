"""
The single-domain blend (prior + weight * (observed - prior), clamped to
[0, 1]) lives once, in services/diagnostic/mastery.py's _blend, and every
sibling engine uses it. Results must be identical to the arithmetic each
engine carried inline before.
"""
import ast
from pathlib import Path

import pytest

from services.diagnostic import (
    classical_languages, composition, language_exposure, literacy, logic, mastery, music, nature_study, phonics, science,
)

ENGINES = (classical_languages, composition, language_exposure, literacy, logic, music, nature_study, phonics, science)


@pytest.mark.parametrize("prior", [0.0, 0.1, 0.5, 0.73, 1.0])
@pytest.mark.parametrize("observed", [0.0, 0.25, 0.5, 0.875, 1.0])
@pytest.mark.parametrize("weight", [0.0, 0.12, 0.35, 0.5, 1.0, 1.5])
def test_blend_is_the_old_inline_arithmetic_up_to_the_observation(prior, observed, weight):
    # weight 1 or less: the old inline formula exactly; above 1: stops at the observation
    expected = observed if weight > 1 else max(0.0, min(1.0, prior + weight * (observed - prior)))
    assert mastery._blend(prior, observed, weight) == pytest.approx(expected)


@pytest.mark.parametrize("engine", ENGINES, ids=lambda m: m.__name__.rsplit(".", 1)[-1])
def test_every_engine_uses_the_shared_blend_and_keeps_no_copy(engine):
    assert engine._blend is mastery._blend
    tree = ast.parse(Path(engine.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        # The old copy: prior + w * (observed - prior)
        if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
                and isinstance(node.right, ast.BinOp) and isinstance(node.right.op, ast.Mult)
                and isinstance(node.right.right, ast.BinOp) and isinstance(node.right.right.op, ast.Sub)):
            pytest.fail(f"{engine.__name__} line {node.lineno} carries its own blend; use mastery._blend")


def test_a_cold_start_weight_never_passes_what_was_observed():
    from services.diagnostic.mastery import _blend, classify_level

    assert _blend(0.5, 0.65, 2.0) == pytest.approx(0.65)
    assert classify_level(_blend(0.5, 0.65, 2.0)) == "developing"
    assert _blend(1.0, 0.65, 1.8) == pytest.approx(0.65)  # one partial no longer reads a secure skill as a gap
    assert _blend(0.5, 1.0, 2.0) == 1.0 and _blend(0.5, 0.0, 2.0) == 0.0
