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
def test_blend_is_the_old_inline_arithmetic(prior, observed, weight):
    assert mastery._blend(prior, observed, weight) == max(0.0, min(1.0, prior + weight * (observed - prior)))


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
