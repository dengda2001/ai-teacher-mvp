"""Read-only review suggestions based on chapter-specific cues in English prompts."""

import re
import sqlite3

from app.bank_links import COLLECTIONS

_ANSWER = re.compile(
    r"\[0\]|check answer|show solution|your answer|\b(?:answer|solution|explanation)\s*[:：]",
    re.I,
)

# Explicit teaching anchors only. More specific cues precede general ones.
_RULES = {
    "1-vectors-and-scalars-zdone": {
        "components": "components", "adding": "resultant", "basics": "classify|scalar",
    },
    "2-speed-displacement-velocity": {
        "graphs": "velocity from .*graph|plot .*displacement",
        "speed-velocity": "constant velocity|scalar and vector",
    },
    "5-density-pressure-gravity": {
        "fields": "field strength", "escape": "escape velocity",
        "universal-gravity": "kepler|mass of saturn",
    },
    "6-work-energy-power": {
        "work": "work done", "conservation": "conservation",
        "power": "efficiency|power output", "forms": "kinetic energy|potential energy",
    },
    "heat": {
        "u-value": "u[- ]value", "heat-transfer": "heat transfer|conduction|convection",
        "sustainability": "solar", "heating-curves": "temperature against added heat|ice at 0",
        "specific-heat": "specific heat capacity", "latent-heat": "latent heat",
    },
    "chem-chemical-equilibrium": {
        "shifts": "compression|increasing temperature|catalyst|extra scn|le chatelier",
        "calculations": "reactant concentration fall|calculate .*equilibrium constant",
        "kc": r"\bkc\b|equilibrium constant", "equilibrium": "dynamic equilibrium|closed system",
    },
    "maths-1-real-numbers": {
        "factors": "prime numbers|common multiple", "number-line": "inequalit|number line",
        "accuracy": "scientific notation", "roots": "irrational|perfect square|√",
        "proportion": "exchange rate|scale drawing|percentage|ratio of|%|proportion",
    },
    "maths-2-algebra-higher-level": {
        "expand": "multiply out", "polynomials": "is a factor of|cubic",
        "linear": "rearrange", "inequalities": "inequalit|≤|≥",
        "binomial": "descending powers|binomial", "quadratics": "quadratic|discriminant",
        "simultaneous": "simultaneous",
    },
    "maths-3-length-area-volume": {
        "cuts": "frustum|upper part removed|spherical cap",
        "nets": r"\bnet\b|joined to a hemisphere|consists of a hemisphere",
        "trapezoids": "trapezoidal|equal intervals",
        "solids": "cylinder|cone|sphere|pyramid|volume",
        "circles": "circle|sector|arc length", "length-area": "area of a trapezium",
    },
    "maths-4-functions": {
        "inverse": "inverse|one-to-one", "composition": "composite|symmetry",
        "quadratic": "quadratic", "periodic": "periodic",
    },
    "maths-5-indices-and-logarithms-revised": {
        "half-life": "half-life|radioactive", "change-base": "change of base",
        "log-laws": "logarithm laws", "functions": "−log|logarithmic function",
        "models": "growth|population", "same-base": "same base",
        "fractional-indices": "fractional indices|rational exponent",
    },
    "didnt-check-maths-7-financial-maths": {"loans": "loan|repayment"},
    "didnt-check-maths-8-differential-calculus": {
        "first-principles": "first principles", "motion": "velocity|acceleration",
        "related-rates": "rate of change of .*with respect to time",
        "tangents": "tangent|normal to", "curve-shape": "turning point|stationary|inflection",
        "optimisation": "maximum|minimum|greatest|least possible",
    },
    "didnt-check-maths-10-probability-and-statistics": {
        "tests": "hypothesis|significance level", "intervals": "confidence interval|margin of error",
        "correlation": "correlation|scatter|line of best fit", "normal": "normally distributed|normal distribution",
        "summaries": "median|interquartile|standard deviation", "expectation": "expected value|expected gain",
        "waiting": "first success", "binomial": "binomial|independent trials",
        "conditional": "given that|without replacement|tree diagram",
        "arrangements": "arrange|permutation", "selections": "committee|how many ways .*select",
        "samples": "sampling|bias", "displays": "histogram|box plot",
    },
    "didnt-check-maths-11-geometry": {
        "similarity": "similar triangles", "congruence": "congruent|parallelogram",
        "tangents": "tangent", "circle-angles": "circumcentre",
    },
    "didnt-check-maths-12-trigonometry": {
        "radians": "arc length|sector", "spatial": "angle of elevation|angle of depression",
        "general-equations": "general solution|all real solutions",
        "finite-equations": r"solve.{0,65}(?:≤|interval|<)",
        "identities": "identity|identities", "graphs": "amplitude|period of",
        "sine-rule": "sine rule|area of .*triangle", "cosine-rule": "cosine rule",
    },
    "didnt-check-maths-13-coordinate-geometry-line": {
        "centers": "centroid|orthocent", "distance": "perpendicular distance",
        "angles": "angle between", "intersections": "intersection", "slopes": "slope",
    },
    "didnt-check-maths-14-coordinate-geometry-circle": {
        "two-circles": "touch externally|touch internally", "point-tangent": "tangent at",
    },
    "didnt-check-maths-15-complex-numbers": {
        "induction": "induction", "unity": "roots of unity|roots of 1",
        "roots": "cube roots|square roots|distinct roots", "argand": "argand",
        "polar": "polar form|modulus|argument of", "operations": "conjugate",
    },
    "didnt-check-maths-17-proof-by-induction": {
        "demoivre": "moivre", "divisibility": "divisible|multiple of",
        "recurrence": "recurrence|recursively", "factorials": "factorial|n!",
        "geometric": "geometric series",
    },
}


def suggest_skills(db: sqlite3.Connection) -> dict[str, list[dict]]:
    """Return up to two suggestions per unassigned item. Scores rank cues, not probabilities."""
    skills = {(chapter, anchor): (sid, title) for chapter, anchor, sid, title in
              db.execute("SELECT chapter_id, anchor, id, title FROM skill") if anchor not in COLLECTIONS}
    result = {}
    for qid, chapter, stem in db.execute(
        "SELECT id, chapter_id, stem FROM candidate WHERE skill_id IS NULL ORDER BY id"
    ):
        prompt = _ANSWER.split(stem or "", maxsplit=1)[0]
        candidates = result[qid] = []
        for anchor, pattern in _RULES.get(chapter, {}).items():
            skill = skills.get((chapter, anchor))
            match = re.search(pattern, prompt, re.I)
            if skill and match:
                sid, title = skill
                candidates.append({
                    "skill_id": sid,
                    "reason": f"题干中的「{match.group()[:60]}」对应本章「{title}」。",
                    "score": 0.8 if not candidates else 0.6,
                })
                if len(candidates) == 2:
                    break
    return result


def add_review_annotations(db: sqlite3.Connection, annotations, suggestions: dict) -> int:
    """Accept source-bound draft links only for records with no rule-based proposal."""
    import hashlib

    accepted = 0
    for row in annotations:
        key, sid = row["id"], row["skill_id"]
        match = db.execute(
            """SELECT c.stem,s.anchor FROM candidate c
               JOIN skill s ON c.chapter_id=s.chapter_id
               WHERE c.skill_id IS NULL AND c.id=? AND s.id=?""", (key, sid)
        ).fetchone()
        reason = row["reason"]
        if (not match or match[1] in COLLECTIONS or suggestions.get(key) != []
                or hashlib.sha256(match[0].encode()).hexdigest() != row["stem_sha256"]
                or not isinstance(reason, str) or not reason.strip()):
            raise ValueError(f"Invalid, duplicate or outdated skill suggestion: {key}")
        suggestions[key] = [dict(skill_id=sid, reason=reason.strip(), method="agent", score=None)]
        accepted += 1
    return accepted
