"""The upper-school grades (9-12), defined once.

Bede accepts K-12, but several instruments are K-8 and decline for these
grades rather than report K-8 results as high-school mastery (see CLAUDE.md,
"Grades: the server accepts K-12"). Every path that asks "is this a 9-12
grade?" reads it from here: models/schemas.py's DEMO_UPPER_GRADES, the math
skill map, the reading, science and nature-study engines, and the upper
curriculum service.

Standard library only and imports nothing from this codebase, so the
diagnostic skill map (stdlib-only by its own rule) and models/schemas.py can
both import it without a cycle.
"""
from __future__ import annotations

from typing import Optional

UPPER_SCHOOL_GRADES: tuple[str, ...] = ("9", "10", "11", "12")


def is_upper_school_grade(grade: Optional[str]) -> bool:
    """Grades 9-12, read from the grade itself and never from grade_stage,
    which files these grades under "6-8"."""
    return (grade or "").strip() in UPPER_SCHOOL_GRADES


#: Kindergarten to grade 2 (the foundations stage), read from the grade
#: itself. "0" is accepted as kindergarten, as grade_to_stage does.
EARLY_GRADES: tuple[str, ...] = ("K", "0", "1", "2")

#: The early grades whose own spelling is recorded: kindergarten's early
#: sound-to-letter spelling (owner requirement 2026-12-10) and grades 1 and 2.
#: Spelling is recorded for grades K through 8; 9-12 is intentionally not
#: assessed (owner decision 2026-12-08).
EARLY_SPELLING_GRADES: tuple[str, ...] = ("K", "0", "1", "2")


def is_early_grade(grade: Optional[str]) -> bool:
    """Kindergarten to grade 2, read from the grade itself."""
    return (grade or "").strip().upper() in EARLY_GRADES
