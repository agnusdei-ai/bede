"""
K-12 mathematics skill map — the DAG (domain -> skill -> sub-skill) that
grounds the Diagnostic Engine's KST fringe computation (runtime-loop step
S1, see docs/diagnostic/DIAGNOSTIC_LOOP.md). Pure data + accessors: no DB,
no LLM, no third-party dependency (stdlib dataclasses/enum only), per
docs/diagnostic/DIAGNOSTIC_BUILD_LOOP.md's hard rules for Phase 1.

Band values mirror models.schemas.GradeStage exactly (foundations="K-2",
core_mastery="3-5", independent="6-8") rather than the frontend timer's
K-3 split (homeschool-tutor/src/utils/gradeTimer.ts) — per the design
doc's §2.1 decision to stay consistent with grade_to_stage().

The prerequisite edges are the KST surmise relation: a skill's
`prerequisites` are presumed mastered before the skill itself. This is a
representative, extensible skeleton (~40 skills across all 11 CCSS-aligned
domains from the design doc's §2.2) — structural correctness matters more
than exhaustive coverage; a parent/operator can extend SKILL_MAP without
touching engine logic elsewhere in this package.
"""

from dataclasses import dataclass, field
from enum import Enum


class GradeBand(str, Enum):
    """Mirrors models.schemas.GradeStage's values exactly."""
    K_2 = "K-2"
    THREE_5 = "3-5"
    SIX_8 = "6-8"
    # Grades 9-12 (owner ruling 2026-11-29: mastery measurement for upper
    # school starts with mathematics). models.schemas.GradeStage has no 9-12
    # member — grade_to_stage files 9-12 under `independent` ("6-8") — so the
    # math band cannot be read off grade_stage for these grades. Use
    # band_for_grade() below, never GradeBand(config.grade_stage.value).
    NINE_12 = "9-12"


#: The grades whose math band is 9-12. Mirrors models.schemas.DEMO_UPPER_GRADES
#: (asserted equal by tests/diagnostic/test_upper_school_math.py); copied
#: rather than imported so this module stays stdlib-only and import-cycle
#: free, per the Phase 1 hard rules in the module docstring.
UPPER_SCHOOL_GRADES: tuple[str, ...] = ("9", "10", "11", "12")


def band_for_grade(grade: str, grade_stage: str) -> str:
    """The math skill-map band for a learner: "9-12" for grades 9-12,
    otherwise the grade stage's own value ("K-2", "3-5", "6-8"). Every
    caller that hands a band to the diagnostic engine goes through this,
    so a 10th grader is measured against the 9-12 band rather than the
    6-8 band grade_to_stage files them under."""
    if (grade or "").strip() in UPPER_SCHOOL_GRADES:
        return GradeBand.NINE_12.value
    return grade_stage


@dataclass(frozen=True)
class Skill:
    id: str
    label: str
    domain: str
    band: GradeBand
    prerequisites: tuple[str, ...] = field(default_factory=tuple)


def _s(
    id_: str,
    label: str,
    domain: str,
    band: GradeBand,
    prerequisites: tuple[str, ...] = (),
) -> Skill:
    return Skill(id=id_, label=label, domain=domain, band=band, prerequisites=prerequisites)


_SKILLS: tuple[Skill, ...] = (
    # ── Counting & Cardinality ────────────────────────────────────────────
    _s("cc.rote_count_20", "Rote counts to 20", "Counting & Cardinality", GradeBand.K_2),
    _s("cc.count_objects_20", "Counts a set of up to 20 objects", "Counting & Cardinality",
       GradeBand.K_2, ("cc.rote_count_20",)),
    _s("cc.compare_quantities", "Compares two quantities", "Counting & Cardinality",
       GradeBand.K_2, ("cc.count_objects_20",)),

    # ── Operations & Algebraic Thinking ───────────────────────────────────
    _s("oa.add_within_20", "Adds within 20", "Operations & Algebraic Thinking",
       GradeBand.K_2, ("cc.count_objects_20",)),
    _s("oa.subtract_within_20", "Subtracts within 20", "Operations & Algebraic Thinking",
       GradeBand.K_2, ("oa.add_within_20",)),
    _s("oa.multiplication_facts", "Knows multiplication facts", "Operations & Algebraic Thinking",
       GradeBand.THREE_5, ("oa.add_within_20",)),
    _s("oa.division_facts", "Knows division facts", "Operations & Algebraic Thinking",
       GradeBand.THREE_5, ("oa.multiplication_facts",)),
    _s("oa.numeric_patterns", "Extends and explains numeric patterns",
       "Operations & Algebraic Thinking", GradeBand.THREE_5, ("oa.multiplication_facts",)),

    # ── Number & Operations in Base Ten ───────────────────────────────────
    _s("nbt.place_value_tens", "Understands place value to tens",
       "Number & Operations in Base Ten", GradeBand.K_2, ("cc.count_objects_20",)),
    _s("nbt.place_value_hundreds", "Understands place value to hundreds",
       "Number & Operations in Base Ten", GradeBand.THREE_5, ("nbt.place_value_tens",)),
    _s("nbt.add_within_100", "Adds within 100", "Number & Operations in Base Ten",
       GradeBand.K_2, ("oa.add_within_20", "nbt.place_value_tens")),
    _s("nbt.subtract_within_100", "Subtracts within 100", "Number & Operations in Base Ten",
       GradeBand.K_2, ("oa.subtract_within_20", "nbt.place_value_tens")),
    _s("nbt.standard_multiplication", "Multi-digit multiplication (standard algorithm)",
       "Number & Operations in Base Ten", GradeBand.THREE_5,
       ("oa.multiplication_facts", "nbt.place_value_hundreds")),
    _s("nbt.long_division", "Long division", "Number & Operations in Base Ten",
       GradeBand.THREE_5, ("nbt.standard_multiplication",)),

    # ── Number & Operations — Fractions ───────────────────────────────────
    _s("fr.unit_fractions", "Understands unit fractions", "Number & Operations — Fractions",
       GradeBand.THREE_5, ("oa.division_facts",)),
    _s("fr.equivalent_fractions", "Finds equivalent fractions", "Number & Operations — Fractions",
       GradeBand.THREE_5, ("fr.unit_fractions",)),
    _s("fr.add_subtract_fractions", "Adds and subtracts fractions",
       "Number & Operations — Fractions", GradeBand.THREE_5, ("fr.equivalent_fractions",)),
    _s("fr.multiply_fractions", "Multiplies fractions", "Number & Operations — Fractions",
       GradeBand.THREE_5, ("fr.add_subtract_fractions",)),

    # Decimals depend on both base-ten place value and fraction equivalence.
    _s("nbt.place_value_decimals", "Understands decimal place value",
       "Number & Operations in Base Ten", GradeBand.THREE_5,
       ("nbt.place_value_hundreds", "fr.equivalent_fractions")),

    # ── Measurement & Data ─────────────────────────────────────────────────
    _s("md.measure_length", "Measures length with standard units", "Measurement & Data",
       GradeBand.K_2, ("cc.count_objects_20",)),
    _s("md.tell_time", "Tells time to the hour/minute", "Measurement & Data",
       GradeBand.K_2, ("cc.count_objects_20",)),
    _s("md.read_bar_graphs", "Reads and interprets bar graphs", "Measurement & Data",
       GradeBand.K_2, ("cc.compare_quantities",)),
    _s("md.area_perimeter", "Computes area and perimeter", "Measurement & Data",
       GradeBand.THREE_5, ("nbt.standard_multiplication",)),
    _s("md.convert_units", "Converts between measurement units", "Measurement & Data",
       GradeBand.THREE_5, ("nbt.place_value_decimals",)),

    # ── Geometry ───────────────────────────────────────────────────────────
    _s("geo.identify_shapes", "Identifies basic 2D/3D shapes", "Geometry", GradeBand.K_2),
    _s("geo.classify_shapes_by_attributes", "Classifies shapes by attributes", "Geometry",
       GradeBand.K_2, ("geo.identify_shapes",)),
    _s("geo.coordinate_plane", "Plots points on the coordinate plane", "Geometry",
       GradeBand.THREE_5, ("cc.compare_quantities", "nbt.place_value_tens")),
    _s("geo.area_of_polygons", "Finds the area of polygons", "Geometry",
       GradeBand.THREE_5, ("md.area_perimeter",)),
    _s("geo.volume", "Finds the volume of solids", "Geometry",
       GradeBand.SIX_8, ("geo.area_of_polygons",)),

    # ── Ratios & Proportional Relationships ───────────────────────────────
    _s("rp.ratio_concept", "Understands the concept of a ratio",
       "Ratios & Proportional Relationships", GradeBand.SIX_8, ("fr.equivalent_fractions",)),
    _s("rp.unit_rate", "Computes unit rates", "Ratios & Proportional Relationships",
       GradeBand.SIX_8, ("rp.ratio_concept",)),
    _s("rp.percent", "Solves percent problems", "Ratios & Proportional Relationships",
       GradeBand.SIX_8, ("rp.unit_rate", "fr.multiply_fractions")),

    # ── The Number System ─────────────────────────────────────────────────
    _s("ns.integers", "Operates with positive and negative integers", "The Number System",
       GradeBand.SIX_8, ("nbt.subtract_within_100", "nbt.long_division")),
    _s("ns.rational_operations", "Operates with rational numbers", "The Number System",
       GradeBand.SIX_8, ("ns.integers", "fr.multiply_fractions")),

    # ── Expressions & Equations ───────────────────────────────────────────
    _s("ee.evaluate_expressions", "Evaluates algebraic expressions", "Expressions & Equations",
       GradeBand.SIX_8, ("oa.numeric_patterns", "ns.rational_operations")),
    _s("ee.one_step_equations", "Solves one-step equations", "Expressions & Equations",
       GradeBand.SIX_8, ("ee.evaluate_expressions",)),
    _s("ee.two_step_equations", "Solves two-step equations", "Expressions & Equations",
       GradeBand.SIX_8, ("ee.one_step_equations",)),

    # ── Statistics & Probability ──────────────────────────────────────────
    _s("sp.mean_median_mode", "Computes mean, median, and mode", "Statistics & Probability",
       GradeBand.SIX_8, ("nbt.standard_multiplication", "oa.division_facts")),
    _s("sp.data_distribution", "Describes the distribution of a data set",
       "Statistics & Probability", GradeBand.SIX_8, ("sp.mean_median_mode",)),
    _s("sp.basic_probability", "Computes basic probabilities", "Statistics & Probability",
       GradeBand.SIX_8, ("fr.equivalent_fractions",)),

    # ── Functions ──────────────────────────────────────────────────────────
    _s("fn.function_concept", "Understands a function as a rule", "Functions",
       GradeBand.SIX_8, ("ee.two_step_equations", "rp.unit_rate")),
    _s("fn.linear_functions", "Works with linear functions", "Functions",
       GradeBand.SIX_8, ("fn.function_concept",)),

    # ══════════════════════════════════════════════════════════════════════
    # PREPARATORY-SCHOOL EXTENSION
    #
    # The original 42 skills tracked a conventional public-school K-8 scope.
    # Held against what an independent/classical preparatory school actually
    # expects, the top of the map stopped roughly at two-step equations and
    # a first look at linear functions — while a prep-school 8th grader is
    # normally FINISHING ALGEBRA I. (Singapore's Dimensions Math 7-8, which
    # classical and prep schools commonly use, covers pre-algebra plus
    # Algebra I with an introduction to geometry across those two years.)
    #
    # Everything below is ADDITIVE. Not one existing skill id, label, band,
    # or prerequisite tuple changed — stored MasteryProfile vectors
    # reference these ids by name, so renaming or removing one would orphan
    # a real family's history. New skills are backfilled into an existing
    # vector at their cold-start prior by mastery.ensure_complete().
    #
    # The three bands now target:
    #   K-2  — number sense deep enough to carry multiplication later
    #          (number bonds, skip counting, equal groups), not just
    #          counting and adding.
    #   3-5  — the arithmetic a prep school assumes is finished before
    #          pre-algebra: order of operations, factors and primes,
    #          all four decimal operations, division of fractions.
    #   6-8  — genuine Algebra I: multi-step and literal equations,
    #          inequalities, systems, exponent laws, radicals, polynomial
    #          arithmetic, factoring, quadratics by factoring, slope and
    #          slope-intercept form, plus the Pythagorean theorem and
    #          transformational geometry.
    # ══════════════════════════════════════════════════════════════════════

    # ── K-2: number sense that multiplication will later stand on ─────────
    _s("cc.skip_count_2_5_10", "Skip counts by 2s, 5s, and 10s", "Counting & Cardinality",
       GradeBand.K_2, ("cc.rote_count_20",)),
    _s("cc.number_bonds", "Decomposes a number into parts (number bonds)",
       "Counting & Cardinality", GradeBand.K_2, ("cc.count_objects_20",)),
    _s("oa.fact_fluency_20", "Recalls addition and subtraction facts within 20 fluently",
       "Operations & Algebraic Thinking", GradeBand.K_2, ("oa.subtract_within_20",)),
    _s("oa.even_odd", "Distinguishes even and odd numbers", "Operations & Algebraic Thinking",
       GradeBand.K_2, ("cc.skip_count_2_5_10",)),
    _s("oa.arrays_equal_groups", "Sees equal groups and arrays as repeated addition",
       "Operations & Algebraic Thinking", GradeBand.K_2,
       ("oa.add_within_20", "cc.skip_count_2_5_10")),
    _s("oa.one_step_word_problems", "Solves one-step word problems",
       "Operations & Algebraic Thinking", GradeBand.K_2,
       ("oa.subtract_within_20", "cc.number_bonds")),
    _s("nbt.compare_three_digit", "Compares three-digit numbers",
       "Number & Operations in Base Ten", GradeBand.K_2,
       ("nbt.place_value_tens", "cc.compare_quantities")),
    _s("md.money", "Counts and makes amounts of money", "Measurement & Data",
       GradeBand.K_2, ("nbt.add_within_100", "cc.skip_count_2_5_10")),
    _s("md.measure_mass_capacity", "Measures mass and capacity", "Measurement & Data",
       GradeBand.K_2, ("md.measure_length",)),
    _s("fr.halves_fourths", "Partitions shapes into halves and fourths",
       "Number & Operations — Fractions", GradeBand.K_2,
       ("geo.classify_shapes_by_attributes",)),
    _s("geo.compose_shapes", "Composes and decomposes shapes", "Geometry",
       GradeBand.K_2, ("geo.identify_shapes",)),

    # ── 3-5: the arithmetic pre-algebra assumes is already finished ───────
    _s("oa.order_of_operations", "Applies the order of operations",
       "Operations & Algebraic Thinking", GradeBand.THREE_5,
       ("oa.multiplication_facts", "oa.division_facts")),
    _s("oa.factors_multiples", "Finds factors and multiples",
       "Operations & Algebraic Thinking", GradeBand.THREE_5, ("oa.division_facts",)),
    _s("oa.primes_composites", "Identifies primes and composites, and factors fully",
       "Operations & Algebraic Thinking", GradeBand.THREE_5, ("oa.factors_multiples",)),
    _s("oa.multi_step_word_problems", "Solves multi-step word problems",
       "Operations & Algebraic Thinking", GradeBand.THREE_5,
       ("oa.one_step_word_problems", "nbt.standard_multiplication")),
    _s("nbt.rounding_estimation", "Rounds and estimates to check reasonableness",
       "Number & Operations in Base Ten", GradeBand.THREE_5, ("nbt.place_value_hundreds",)),
    _s("nbt.decimal_operations", "Adds, subtracts, multiplies, and divides decimals",
       "Number & Operations in Base Ten", GradeBand.THREE_5,
       ("nbt.place_value_decimals", "nbt.long_division")),
    _s("fr.compare_fractions", "Compares and orders fractions",
       "Number & Operations — Fractions", GradeBand.THREE_5, ("fr.equivalent_fractions",)),
    _s("fr.mixed_numbers", "Converts between mixed numbers and improper fractions",
       "Number & Operations — Fractions", GradeBand.THREE_5, ("fr.add_subtract_fractions",)),
    _s("fr.divide_fractions", "Divides fractions", "Number & Operations — Fractions",
       GradeBand.THREE_5, ("fr.multiply_fractions",)),
    _s("md.angle_measure", "Measures and draws angles", "Measurement & Data",
       GradeBand.THREE_5, ("geo.classify_shapes_by_attributes",)),
    _s("md.volume_rectangular", "Finds the volume of a rectangular prism",
       "Measurement & Data", GradeBand.THREE_5, ("md.area_perimeter",)),
    _s("md.line_plots", "Represents data on a line plot", "Measurement & Data",
       GradeBand.THREE_5, ("md.read_bar_graphs", "fr.unit_fractions")),
    _s("geo.classify_2d_hierarchy", "Classifies two-dimensional figures in a hierarchy",
       "Geometry", GradeBand.THREE_5, ("geo.classify_shapes_by_attributes", "md.angle_measure")),

    # ── 6-8: genuine Algebra I ────────────────────────────────────────────
    _s("ns.absolute_value", "Understands absolute value", "The Number System",
       GradeBand.SIX_8, ("ns.integers",)),
    _s("ns.exponent_laws", "Applies the laws of integer exponents", "The Number System",
       GradeBand.SIX_8, ("ns.rational_operations", "oa.order_of_operations")),
    _s("ns.square_cube_roots", "Evaluates square and cube roots", "The Number System",
       GradeBand.SIX_8, ("ns.exponent_laws",)),
    _s("ns.scientific_notation", "Works in scientific notation", "The Number System",
       GradeBand.SIX_8, ("ns.exponent_laws", "nbt.decimal_operations")),
    _s("ns.irrational_numbers", "Distinguishes rational from irrational numbers",
       "The Number System", GradeBand.SIX_8, ("ns.square_cube_roots",)),

    _s("rp.proportional_relationships", "Recognizes and uses proportional relationships",
       "Ratios & Proportional Relationships", GradeBand.SIX_8, ("rp.unit_rate",)),
    _s("rp.scale_similar_figures", "Uses scale drawings and similar figures",
       "Ratios & Proportional Relationships", GradeBand.SIX_8,
       ("rp.proportional_relationships",)),

    _s("ee.distributive_expand", "Expands expressions using the distributive property",
       "Expressions & Equations", GradeBand.SIX_8, ("ee.evaluate_expressions",)),
    _s("ee.multi_step_equations", "Solves multi-step equations", "Expressions & Equations",
       GradeBand.SIX_8, ("ee.two_step_equations", "ee.distributive_expand")),
    _s("ee.variables_both_sides", "Solves equations with variables on both sides",
       "Expressions & Equations", GradeBand.SIX_8, ("ee.multi_step_equations",)),
    _s("ee.literal_equations", "Rearranges a formula to solve for a chosen variable",
       "Expressions & Equations", GradeBand.SIX_8, ("ee.multi_step_equations",)),
    _s("ee.inequalities", "Solves and graphs linear inequalities", "Expressions & Equations",
       GradeBand.SIX_8, ("ee.multi_step_equations",)),
    _s("ee.factor_expressions", "Factors linear and simple quadratic expressions",
       "Expressions & Equations", GradeBand.SIX_8,
       ("ee.distributive_expand", "oa.primes_composites")),
    _s("ee.polynomial_arithmetic", "Adds, subtracts, and multiplies polynomials",
       "Expressions & Equations", GradeBand.SIX_8,
       ("ee.factor_expressions", "ns.exponent_laws")),
    _s("ee.quadratic_by_factoring", "Solves quadratic equations by factoring",
       "Expressions & Equations", GradeBand.SIX_8,
       ("ee.polynomial_arithmetic", "ns.square_cube_roots")),
    _s("ee.systems_of_equations", "Solves systems of linear equations",
       "Expressions & Equations", GradeBand.SIX_8,
       ("ee.variables_both_sides", "fn.linear_functions")),

    _s("fn.slope", "Finds and interprets slope as a rate of change", "Functions",
       GradeBand.SIX_8, ("fn.linear_functions", "rp.proportional_relationships")),
    _s("fn.slope_intercept_form", "Writes and graphs a line in slope-intercept form",
       "Functions", GradeBand.SIX_8, ("fn.slope", "geo.coordinate_plane")),
    _s("fn.compare_functions", "Compares functions given in different representations",
       "Functions", GradeBand.SIX_8, ("fn.slope_intercept_form",)),
    _s("fn.linear_modeling", "Models a real situation with a linear function",
       "Functions", GradeBand.SIX_8, ("fn.slope_intercept_form",)),

    _s("geo.angle_relationships", "Uses angle relationships to find unknown angles",
       "Geometry", GradeBand.SIX_8, ("md.angle_measure",)),
    _s("geo.pythagorean", "Applies the Pythagorean theorem", "Geometry",
       GradeBand.SIX_8, ("ns.square_cube_roots", "geo.area_of_polygons")),
    _s("geo.transformations", "Performs and describes transformations", "Geometry",
       GradeBand.SIX_8, ("geo.coordinate_plane",)),
    _s("geo.congruence_similarity", "Reasons about congruence and similarity", "Geometry",
       GradeBand.SIX_8, ("geo.transformations", "rp.scale_similar_figures")),
    _s("geo.surface_area", "Finds the surface area of solids", "Geometry",
       GradeBand.SIX_8, ("geo.area_of_polygons", "md.volume_rectangular")),

    _s("sp.scatter_plots", "Reads and constructs scatter plots", "Statistics & Probability",
       GradeBand.SIX_8, ("geo.coordinate_plane", "sp.data_distribution")),
    _s("sp.line_of_best_fit", "Fits and interprets a line of best fit",
       "Statistics & Probability", GradeBand.SIX_8,
       ("sp.scatter_plots", "fn.slope_intercept_form")),
    _s("sp.two_way_tables", "Interprets two-way tables", "Statistics & Probability",
       GradeBand.SIX_8, ("sp.data_distribution",)),
    _s("sp.compound_probability", "Computes probabilities of compound events",
       "Statistics & Probability", GradeBand.SIX_8,
       ("sp.basic_probability", "fr.multiply_fractions")),

    # ══════════════════════════════════════════════════════════════════════
    # UPPER-SCHOOL EXTENSION (grades 9-12), owner ruling 2026-11-29.
    #
    # The 6-8 band already ends at a full Algebra I year, so the 9-12 band
    # starts where a prep-school 9th grader starts: Geometry, then Algebra
    # II, then the precalculus foundations (the unit circle, trigonometric
    # functions, composition and inverses), with a high-school statistics
    # and probability strand alongside. Calculus is deliberately absent: it
    # is a course a family chooses rather than one every 12th grader takes,
    # and every skill in the band is a row on every 9-12 summary.
    #
    # STRICTLY ADDITIVE, exactly as the preparatory-school extension above
    # was: no existing id, label, band, or prerequisite changed. Every id
    # below uses a new namespace (hsg./alg2./pc./hsp.), so nothing can
    # collide with an id already inside a stored vector.
    #
    # These skills are carried in a vector only for a 9-12 learner (see
    # mastery.vector_skill_ids), so a K-8 learner's profile does not grow
    # dozens of high-school "gaps" at an above-band prior simply because
    # the map got bigger.
    # ══════════════════════════════════════════════════════════════════════

    # ── Geometry ──────────────────────────────────────────────────────────
    _s("hsg.proof_basics", "Writes a logical proof from definitions and postulates",
       "Geometry (high school)", GradeBand.NINE_12, ("geo.angle_relationships",)),
    _s("hsg.parallel_lines", "Proves angle relationships for parallel lines",
       "Geometry (high school)", GradeBand.NINE_12, ("hsg.proof_basics",)),
    _s("hsg.triangle_congruence", "Proves triangles congruent (SSS, SAS, ASA, AAS, HL)",
       "Geometry (high school)", GradeBand.NINE_12,
       ("hsg.proof_basics", "geo.congruence_similarity")),
    _s("hsg.quadrilateral_properties", "Proves properties of parallelograms and other quadrilaterals",
       "Geometry (high school)", GradeBand.NINE_12,
       ("hsg.triangle_congruence", "hsg.parallel_lines", "geo.classify_2d_hierarchy")),
    _s("hsg.triangle_similarity", "Proves triangles similar and uses similarity to find lengths",
       "Geometry (high school)", GradeBand.NINE_12,
       ("hsg.triangle_congruence", "rp.scale_similar_figures")),
    _s("hsg.right_triangle_trig", "Uses sine, cosine, and tangent ratios in right triangles",
       "Geometry (high school)", GradeBand.NINE_12,
       ("hsg.triangle_similarity", "geo.pythagorean")),
    _s("hsg.special_right_triangles", "Uses 30-60-90 and 45-45-90 triangle relationships",
       "Geometry (high school)", GradeBand.NINE_12,
       ("hsg.triangle_similarity", "geo.pythagorean", "ns.irrational_numbers")),
    _s("hsg.circle_angles_arcs", "Relates angles, arcs, and chords in a circle",
       "Geometry (high school)", GradeBand.NINE_12, ("hsg.proof_basics",)),
    _s("hsg.arc_length_sector_area", "Finds arc length and sector area",
       "Geometry (high school)", GradeBand.NINE_12,
       ("hsg.circle_angles_arcs", "geo.area_of_polygons", "rp.proportional_relationships")),
    _s("hsg.distance_midpoint", "Uses the distance and midpoint formulas",
       "Geometry (high school)", GradeBand.NINE_12, ("geo.pythagorean", "geo.coordinate_plane")),
    _s("hsg.coordinate_proof", "Proves geometric properties with coordinates",
       "Geometry (high school)", GradeBand.NINE_12,
       ("hsg.distance_midpoint", "hsg.proof_basics", "fn.slope")),
    _s("hsg.circle_equations", "Writes and graphs the equation of a circle",
       "Geometry (high school)", GradeBand.NINE_12,
       ("hsg.distance_midpoint", "alg2.complete_square")),
    _s("hsg.solid_volume", "Finds the volume of cylinders, cones, pyramids, and spheres",
       "Geometry (high school)", GradeBand.NINE_12, ("geo.volume", "geo.surface_area")),
    _s("hsg.scaling_area_volume", "Explains how area and volume change when a figure is scaled",
       "Geometry (high school)", GradeBand.NINE_12,
       ("hsg.solid_volume", "hsg.triangle_similarity")),

    # ── Algebra II ────────────────────────────────────────────────────────
    _s("alg2.domain_range", "Uses function notation and finds domain and range",
       "Algebra II", GradeBand.NINE_12, ("fn.function_concept", "ee.inequalities")),
    _s("alg2.function_transformations", "Shifts, stretches, and reflects graphs of functions",
       "Algebra II", GradeBand.NINE_12, ("alg2.domain_range", "geo.transformations")),
    _s("alg2.piecewise_absolute", "Graphs piecewise and absolute-value functions",
       "Algebra II", GradeBand.NINE_12, ("alg2.function_transformations", "ns.absolute_value")),
    _s("alg2.complete_square", "Completes the square and writes a quadratic in vertex form",
       "Algebra II", GradeBand.NINE_12, ("ee.quadratic_by_factoring", "ns.square_cube_roots")),
    _s("alg2.quadratic_formula", "Uses the quadratic formula and the discriminant",
       "Algebra II", GradeBand.NINE_12, ("alg2.complete_square",)),
    _s("alg2.quadratic_graphs", "Graphs quadratics from standard, vertex, or intercept form",
       "Algebra II", GradeBand.NINE_12, ("alg2.complete_square", "alg2.function_transformations")),
    _s("alg2.complex_numbers", "Operates with complex numbers",
       "Algebra II", GradeBand.NINE_12, ("alg2.quadratic_formula", "ee.polynomial_arithmetic")),
    _s("alg2.polynomial_division", "Divides polynomials, including by a linear factor (x - a)",
       "Algebra II", GradeBand.NINE_12, ("ee.polynomial_arithmetic", "nbt.long_division")),
    _s("alg2.polynomial_zeros", "Finds polynomial zeros with the factor theorem",
       "Algebra II", GradeBand.NINE_12, ("alg2.polynomial_division", "ee.factor_expressions")),
    _s("alg2.polynomial_graphs", "Sketches a polynomial graph from its zeros and end behavior",
       "Algebra II", GradeBand.NINE_12, ("alg2.polynomial_zeros", "alg2.domain_range")),
    _s("alg2.rational_expressions", "Simplifies and operates on rational expressions",
       "Algebra II", GradeBand.NINE_12, ("ee.factor_expressions", "fr.divide_fractions")),
    _s("alg2.rational_equations", "Solves rational equations, checking extraneous roots",
       "Algebra II", GradeBand.NINE_12, ("alg2.rational_expressions", "ee.multi_step_equations")),
    _s("alg2.rational_exponents", "Rewrites radicals with rational exponents",
       "Algebra II", GradeBand.NINE_12, ("ns.exponent_laws", "ns.square_cube_roots")),
    _s("alg2.radical_equations", "Solves radical equations and checks for extraneous solutions",
       "Algebra II", GradeBand.NINE_12, ("alg2.rational_exponents", "ee.quadratic_by_factoring")),
    _s("alg2.exponential_functions", "Models growth and decay with exponential functions",
       "Algebra II", GradeBand.NINE_12, ("ns.exponent_laws", "alg2.domain_range", "rp.percent")),
    _s("alg2.logarithms", "Uses logarithms and their properties",
       "Algebra II", GradeBand.NINE_12, ("alg2.exponential_functions",)),
    _s("alg2.exp_log_equations", "Solves exponential and logarithmic equations",
       "Algebra II", GradeBand.NINE_12, ("alg2.logarithms",)),
    _s("alg2.sequences", "Writes arithmetic and geometric sequences",
       "Algebra II", GradeBand.NINE_12,
       ("oa.numeric_patterns", "fn.linear_functions", "ns.exponent_laws")),
    _s("alg2.series", "Sums arithmetic and geometric series",
       "Algebra II", GradeBand.NINE_12, ("alg2.sequences",)),
    _s("alg2.nonlinear_systems", "Solves a system of a linear and a nonlinear equation",
       "Algebra II", GradeBand.NINE_12, ("ee.systems_of_equations", "alg2.quadratic_formula")),
    _s("alg2.three_variable_systems", "Solves a system of three linear equations",
       "Algebra II", GradeBand.NINE_12, ("ee.systems_of_equations",)),
    _s("alg2.inequality_systems", "Graphs systems of linear inequalities",
       "Algebra II", GradeBand.NINE_12, ("ee.inequalities", "ee.systems_of_equations")),

    # ── Precalculus foundations ───────────────────────────────────────────
    _s("pc.function_composition", "Composes functions",
       "Precalculus", GradeBand.NINE_12, ("alg2.domain_range",)),
    _s("pc.inverse_functions", "Finds and verifies inverse functions",
       "Precalculus", GradeBand.NINE_12, ("pc.function_composition", "ee.literal_equations")),
    _s("pc.rational_function_graphs", "Graphs rational functions with their asymptotes",
       "Precalculus", GradeBand.NINE_12, ("alg2.rational_expressions", "alg2.polynomial_graphs")),
    _s("pc.radian_measure", "Converts between degrees and radians",
       "Precalculus", GradeBand.NINE_12, ("md.angle_measure", "hsg.arc_length_sector_area")),
    _s("pc.unit_circle", "Uses the unit circle to find exact trigonometric values",
       "Precalculus", GradeBand.NINE_12,
       ("pc.radian_measure", "hsg.special_right_triangles", "hsg.right_triangle_trig")),
    _s("pc.trig_graphs", "Graphs trigonometric functions (amplitude, period, shift)",
       "Precalculus", GradeBand.NINE_12, ("pc.unit_circle", "alg2.function_transformations")),
    _s("pc.trig_identities", "Proves and applies basic trigonometric identities",
       "Precalculus", GradeBand.NINE_12, ("pc.unit_circle", "alg2.rational_expressions")),
    _s("pc.inverse_trig", "Uses inverse trigonometric functions",
       "Precalculus", GradeBand.NINE_12, ("pc.inverse_functions", "pc.unit_circle")),
    _s("pc.law_of_sines_cosines", "Uses the laws of sines and cosines in any triangle",
       "Precalculus", GradeBand.NINE_12, ("hsg.right_triangle_trig",)),

    # ── Statistics & probability ──────────────────────────────────────────
    _s("hsp.standard_deviation", "Compares spread with standard deviation",
       "Statistics & Probability (high school)", GradeBand.NINE_12,
       ("sp.data_distribution", "ns.square_cube_roots")),
    _s("hsp.normal_distribution", "Uses the normal distribution and z-scores",
       "Statistics & Probability (high school)", GradeBand.NINE_12, ("hsp.standard_deviation",)),
    _s("hsp.study_design", "Judges study design and spots bias",
       "Statistics & Probability (high school)", GradeBand.NINE_12, ("sp.data_distribution",)),
    _s("hsp.sampling_margin_of_error", "Estimates from a sample with a margin of error",
       "Statistics & Probability (high school)", GradeBand.NINE_12,
       ("hsp.study_design", "hsp.normal_distribution")),
    _s("hsp.correlation_causation", "Interprets correlation and distinguishes it from causation",
       "Statistics & Probability (high school)", GradeBand.NINE_12, ("sp.line_of_best_fit",)),
    _s("hsp.conditional_probability", "Computes conditional probability and tests for independence",
       "Statistics & Probability (high school)", GradeBand.NINE_12,
       ("sp.compound_probability", "sp.two_way_tables")),
    _s("hsp.counting_methods", "Counts outcomes with permutations and combinations",
       "Statistics & Probability (high school)", GradeBand.NINE_12,
       ("sp.compound_probability", "oa.multiplication_facts")),
    _s("hsp.expected_value", "Computes expected value to weigh a decision",
       "Statistics & Probability (high school)", GradeBand.NINE_12,
       ("hsp.counting_methods", "ns.rational_operations")),
)

SKILL_MAP: dict[str, Skill] = {s.id: s for s in _SKILLS}

# Directed edges: skill -> its direct prerequisites. Suitable for KST
# surmise-closure computation (services/diagnostic/kst.py, unit 1.5).
PREREQUISITES: dict[str, tuple[str, ...]] = {s.id: s.prerequisites for s in _SKILLS}


def _build_dependents_index() -> dict[str, tuple[str, ...]]:
    """Inverse of PREREQUISITES: skill -> the skills that list it as a direct
    prerequisite. Precomputed once at module load (per design doc §4.1) so
    kst.py (unit 1.5) doesn't need to rebuild a reverse-adjacency map itself
    to walk 'up' the DAG."""
    index: dict[str, list[str]] = {skill_id: [] for skill_id in SKILL_MAP}
    for skill in _SKILLS:
        for prereq_id in skill.prerequisites:
            index.setdefault(prereq_id, []).append(skill.id)
    return {skill_id: tuple(dependents) for skill_id, dependents in index.items()}


DEPENDENTS: dict[str, tuple[str, ...]] = _build_dependents_index()


def get_skill(skill_id: str) -> Skill | None:
    return SKILL_MAP.get(skill_id)


def prerequisites_of(skill_id: str) -> list[str]:
    """Direct prerequisites only — not the transitive surmise closure
    (that's kst.surmise_closure, unit 1.5)."""
    return list(PREREQUISITES.get(skill_id, ()))


def dependents_of(skill_id: str) -> list[str]:
    """Direct dependents only — the skills that list skill_id as one of
    their own direct prerequisites. Inverse of prerequisites_of."""
    return list(DEPENDENTS.get(skill_id, ()))


def skills_in_band(band: GradeBand) -> list[str]:
    return [s.id for s in _SKILLS if s.band == band]


def skills_in_domain(domain: str) -> list[str]:
    return [s.id for s in _SKILLS if s.domain == domain]


def all_skill_ids() -> list[str]:
    return [s.id for s in _SKILLS]


def k8_skill_ids() -> list[str]:
    """Every skill outside the 9-12 band: what a K-8 learner's vector holds
    (see mastery.vector_skill_ids)."""
    return [s.id for s in _SKILLS if s.band != GradeBand.NINE_12]
