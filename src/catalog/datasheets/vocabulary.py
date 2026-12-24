"""What makers call each result, and the names the Open Filament Database gives them.

Checked in order: the first pattern that matches a row names it, so narrower names come first.
"""

import re
from dataclasses import dataclass
from typing import Literal

from catalog.datasheets.record import MATERIAL_PROPERTIES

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
    # Where the force peaks, before the piece breaks: neither yield nor break. FormFutura writes
    # "Elongation @Fmax."; extrudr "Elongation at strength", also "strenght", and "Tensile Elongation
    # (Indentation Depth)", beside its "Nominal elongation at break".
    _term(r"elongation\s*((@|at)\s*(f?max|stre(ngth|nght))|\(indentation)", None),
    # Nebula's sheets are in Polish, Filamentworld's in German and Arianeplast's in French.
    _term(r"melt\s*(mass[- ]?flow|flow|volume)?\s*(rate|index)|\bMF[RI]\b|indice\s*de\s*fluidit", "melt_flow_rate"),
    _term(r"glass\s*transition|\bTg\b|temperatura\s*zeszklenia|transition\s*vitreuse", "glass_transition", "thermal"),
    # Polymaker writes "Crystalization temp." and "Melting temp.".
    _term(r"crystall?i[sz]ation", "crystallization_temperature", "thermal"),
    _term(
        r"melt(ing)?\s*(temp(erature)?\b|point)|\bTm\b|temperatura\s*topnienia|temp[ée]rature\s*de\s*fusion",
        "melting_temperature",
        "thermal",
    ),
    _term(r"vica[tr]|\bVST\b|temperatura\s*mięknięcia", "vicat_softening", "thermal"),
    _term(
        r"heat\s*(deflection|distortion)|\bHDT\b|deflection\s*temperature|temperatura\s*(od|znie)kształcenia"
        r"|wärmeformbeständigkeit|fl[ée]chissement\s*sous",
        "heat_deflection",
        "thermal",
    ),
    # Spectrum writes "Absortpion" on two sheets.
    _term(r"(water|moisture)\s*absor(ption|tpion)|reprise\s*d.?humidit", "water_absorption"),
    # Not "gęstość nasypowa", the density of a heap of pellets.
    _term(r"density|specific\s*gravity|ciężar\s*właściwy|gęstość(?!\s*nasypowa)|\bdichte\b|densit[ée]", "density"),
    _term(r"(flexural|flexular|bending)\s*(e-)?modulus|biege-?\s*(e-)?modul|module\s*en\s*flexion", "flexural_modulus"),
    _term(
        r"(flexural|flexular|bending)\s*stre(ngth|nght)|wytrzymałość\s*na\s*zginanie|biegefestigkeit|r[ée]sistance\s*en\s*flexion",
        "flexural_strength",
    ),
    # kexcelled writes "Emodulus", Filamentworld "E-Modul".
    _term(
        r"(young'?s|tensile|elastic|e-)\s*modulus|modulus\s*of\s*elasticity|moduł\s*(sprężystości\s*przy\s*)?rozciągani[au]"
        r"|\be-?modul(us)?\b|module\s*(en\s*traction|[ée]lastique)",
        "tensile_modulus",
    ),
    # Francofil writes "elongation at yield strength", the strain where the piece yields.
    _term(r"elongation\s*at\s*yield\s*strength", "elongation_at_yield"),
    # 3DXTech writes "Tensile Strength, Yield" and "Tensile Elongation, Yield" beside their ", Break" rows.
    _term(
        r"yield\s*stre(ngth|nght)|(stre(ngth|nght)|stress)\s*[,(]?\s*(@|at)?\s*yield|tensile\s*yield|zugfestigkeit\s*\(streckgrenze"
        r"|seuil\s*d.?[ée]coulement",
        "tensile_strength_yield",
    ),
    # Siraya Tech writes "Tensile Stress at Break" and "Tensile Breaking Strength"; Francofil "tensile strenght".
    _term(
        r"tensile\s*(breaking\s*)?stre(ngth|nght)|tensile\s*stress\s*at\s*break|wytrzymałość\s*na\s*rozciąganie"
        r"|zugfestigkeit|r[ée]sistance\s*[àa]\s*la\s*traction|contrainte\s*en\s*traction",
        "tensile_strength",
    ),
    _term(r"elongation\s*[,(]?\s*(@|at)?\s*yield|strain\s*at\s*yield", "elongation_at_yield"),
    _term(r"elongation|strain\s*at\s*break|wydłużenie|bruchdehnung|allongement", "elongation_at_break"),
    # A tensile impact strength (ASTM D1822) pulls a piece apart: neither Izod nor Charpy.
    _term(r"tensile\s*impact", None),
    _term(r"izod", "izod_impact_strength"),
    _term(r"charpy|impact\s*stre(ngth|nght)|schlag(festigkeit|zähigkeit)", "impact_strength"),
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


def needs_printed_specimen(property: str) -> bool:
    """Whether a result depends on how its test pieces were made, and so is labelled printed,
    moulded, annealed or not said; a property of the plastic itself does not."""
    return property not in MATERIAL_PROPERTIES


#: Why an impact strength below freezing is held back: its property does not say so, and it would be
#: read as the one at room temperature.
BELOW_FREEZING = "an impact strength below freezing, where the catalog keeps the one at room temperature"
#: A temperature below zero, as "-40°C", "−30 °C" or ", - 30°C". Not a range's end, "20 - 30 °C", a
#: tolerance, "23 +/-2 °C", or the angle a piece was printed at, "-45°".
_below_zero = re.compile(r"(?:(?<![\w.,+])(?<!\+/)[-−]|(?<=[,(@])\s*[-−]\s*)\d+(?:[.,]\d+)?\s*(?:[°º]\s*C\b|℃)")


def is_below_freezing(property: str, quote: str) -> bool:
    """Whether a result is an impact strength its ``quote`` says was measured below freezing."""
    return "impact_strength" in property and _below_zero.search(quote) is not None
