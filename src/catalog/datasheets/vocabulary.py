"""What makers call each result, and the names the Open Filament Database gives them.

Checked in order: the first pattern that matches a row names it, so narrower names come first.
"""

import re
from dataclasses import dataclass
from typing import Literal

#: ``thermal`` results are in °C; any other number with °C in their row is a test condition.
Kind = Literal["thermal", "other"]


@dataclass(frozen=True)
class Term:
    pattern: re.Pattern[str]
    property: str | None
    kind: Kind = "other"


def _term(pattern: str, property: str | None, kind: Kind = "other") -> Term:
    return Term(re.compile(pattern, re.IGNORECASE), property, kind)


vocabulary: list[Term] = [
    # Rows that look like results but are not ones the catalog keeps.
    _term(r"deflection at|hardness|rockwell|shore|\bodou?r\b|composition|\bcolou?r\b|resistivity|conductivity", None),
    # An elastomer's stress at a set elongation, as in "Stress at 100% elongation" or Mitsubishi's
    # "Tensile Strength at 100%": neither result.
    _term(r"(stress|strength)\s*at\s*\d+\s*%", None),
    # Where the force peaks, before the piece breaks: neither yield nor break.
    _term(r"elongation\s*at\s*max", None),
    _term(r"melt\s*(mass[- ]?flow|flow|volume)?\s*(rate|index)|\bMF[RI]\b", "melt_flow_rate"),
    # Nebula's sheets are in Polish.
    _term(r"glass\s*transition|\bTg\b|temperatura\s*zeszklenia", "glass_transition", "thermal"),
    # Polymaker writes "Crystalization temp." and "Melting temp.".
    _term(r"crystall?i[sz]ation", "crystallization_temperature", "thermal"),
    _term(r"melt(ing)?\s*(temp(erature)?\b|point)|\bTm\b|temperatura\s*topnienia", "melting_temperature", "thermal"),
    _term(r"vica[tr]|\bVST\b|temperatura\s*mięknięcia", "vicat_softening", "thermal"),
    _term(
        r"heat\s*(deflection|distortion)|\bHDT\b|deflection\s*temperature|temperatura\s*(od|znie)kształcenia",
        "heat_deflection",
        "thermal",
    ),
    # Spectrum writes "Absortpion" on two sheets.
    _term(r"(water|moisture)\s*absor(ption|tpion)", "water_absorption"),
    # Not "gęstość nasypowa", the density of a heap of pellets.
    _term(r"density|specific\s*gravity|ciężar\s*właściwy|gęstość(?!\s*nasypowa)", "density"),
    _term(r"(flexural|flexular|bending)\s*(e-)?modulus", "flexural_modulus"),
    _term(r"(flexural|flexular|bending)\s*strength|wytrzymałość\s*na\s*zginanie", "flexural_strength"),
    _term(
        r"(young'?s|tensile|elastic|e-)\s*modulus|modulus\s*of\s*elasticity|moduł\s*(sprężystości\s*przy\s*)?rozciągani[au]",
        "tensile_modulus",
    ),
    # Francofil writes "elongation at yield strength", the strain where the piece yields.
    _term(r"elongation\s*at\s*yield\s*strength", "elongation_at_yield"),
    # 3DXTech writes "Tensile Strength, Yield" and "Tensile Elongation, Yield" beside their ", Break" rows.
    _term(r"yield\s*strength|strength\s*[,(]?\s*(@|at)?\s*yield|tensile\s*yield", "tensile_strength_yield"),
    # Siraya Tech writes "Tensile Stress at Break" and "Tensile Breaking Strength"; Francofil "tensile strenght".
    _term(
        r"tensile\s*(breaking\s*)?stre(ngth|nght)|tensile\s*stress\s*at\s*break|wytrzymałość\s*na\s*rozciąganie",
        "tensile_strength",
    ),
    _term(r"elongation\s*[,(]?\s*(@|at)?\s*yield|strain\s*at\s*yield", "elongation_at_yield"),
    _term(r"elongation|strain\s*at\s*break|wydłużenie", "elongation_at_break"),
    _term(r"izod", "izod_impact_strength"),
    _term(r"charpy|impact\s*stre(ngth|nght)", "impact_strength"),
]


@dataclass(frozen=True)
class Named:
    """The term naming a row, and where its label sits."""

    term: Term
    start: int
    end: int


def term_of(row: str) -> Named | None:
    """The term naming a row, and where its label ends; ``None`` when none does."""
    for candidate in vocabulary:
        match = candidate.pattern.search(row)
        if match:
            return Named(candidate, match.start(), match.end())
    return None


#: Properties of the plastic itself, measured on pellets or a melt, not on a test piece. Every other
#: result depends on how its test piece was made, and is kept only from printed pieces.
_material = frozenset(
    {
        "density",
        "melt_flow_rate",
        "glass_transition",
        "crystallization_temperature",
        "melting_temperature",
        "water_absorption",
    }
)


def needs_printed_specimen(property: str) -> bool:
    """Whether a result is kept only when its test pieces were printed."""
    return property not in _material
