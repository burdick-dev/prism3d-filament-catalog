"""What a data sheet says a filament is made of, as the material it names: Bambu Lab's sheets give a
chemical name in their Composition row, such as "Polylactic acid" or "Nylon 6, carbon fiber".

The first component is the plastic; what follows a comma, such as a filler, is left out, since the
filament's type says it. A name this list does not know, such as "Thermoplastic Polyester", is kept
as the sheet writes it rather than guessed at.
"""

import re

#: Chemical and trade names of plastics, as compared (lower case, words single-spaced), to the
#: material each is.
NAMES = {
    "polylactic acid": "PLA",
    "recycled polylactic acid": "PLA",
    "polyethylene terephthalate": "PET",
    "polyethylene terephthalate glycol": "PETG",
    "polyethylene terephthalate glycol copolymer": "PETG",
    "acrylonitrile butadiene styrene": "ABS",
    "acrylonitrile styrene acrylate": "ASA",
    "high impact polystyrene": "HIPS",
    "polycarbonate": "PC",
    "thermoplastic polyurethane": "TPU",
    "polyvinyl alcohol": "PVA",
    "polyvinyl butyral": "PVB",
    "polyetherimide": "PEI",
    "polyphenylene sulfide": "PPS",
    "polypropylene": "PP",
    "nylon": "PA",
    "polyamide": "PA",
    "nylon 6": "PA6",
    "polyamide 6": "PA6",
    "nylon 12": "PA12",
    "polyamide 12": "PA12",
    "pa 12": "PA12",
    "pa 6": "PA6",
    "semi aromatic nylon": "PPA",
}

#: Materials a sheet may name by their own code, as compared.
CODES = frozenset(
    {"pla", "petg", "pet", "abs", "asa", "hips", "pc", "tpu", "pva", "pvb", "pei", "pps", "pp", "pa", "pa6", "pa12"}
)


def _compared(text: str) -> str:
    """Lower case, hyphens and runs of space as one space: "acrylonitrile - styrene - acrylate"."""
    return re.sub(r"[\s\-]+", " ", text).strip().lower()


def composition(text: str) -> str | None:
    """The material a Composition row's text names: "HIPS", "PLA" for "Polylactic Acid (PLA), Wood
    Powder", "PA12" for "PA 12 and other long-chain PA, carbon fiber"; the plastic's name as written
    when it names none this knows; ``None`` for no text."""
    first = re.split(r",| and ", text, maxsplit=1)[0].strip()
    if not first:
        return None
    coded = re.search(r"\(([A-Za-z0-9 ]+)\)\s*$", first)
    if coded and _compared(coded[1]).replace(" ", "") in CODES:
        return coded[1].replace(" ", "").upper()
    name = _compared(first)
    if name in NAMES:
        return NAMES[name]
    if name.replace(" ", "") in CODES:
        return name.replace(" ", "").upper()
    return first
