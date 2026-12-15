"""Breakaway supports, by the material they support: Bambu Lab's "Support for PLA" is PLA-S, as Bambu
Lab's printers name it, whatever the sources call it.

The open sources disagree about these: the Open Filament Database calls every Bambu Lab and Polymaker
breakaway support PVA, which none of them is, and OpenPrintTag calls them "Support". The product's
name says which material it is for, so that is its material here: "Support for PA/PET" is PA-S,
"PolySupport for PA12" PA12-S. A support named for no material is for the material its sources give,
as Raise3D's "Industrial PET Support" is PET-S.

Soluble supports and HIPS are materials of their own and keep them: PVA, BVOH and HIPS are what
people search for and print with, and a "PVA Support" is PVA. What a support is made of, when its
data sheet says, is the filament's ``made_of`` (catalog.datasheets).

A support whose sources name no material, only "Support", is a product of its own, named for itself:
3DXTech's ThermaX HTS1, HTS2 and MTS1 are three supports, not three colors of one (``product_of``).
Where its maker says what it is for, ``FOR_PRODUCT`` gives that material.
"""

import re
from collections.abc import Iterable
from functools import cache

from catalog.merge import matching
from catalog.merge.families import FAMILIES
from catalog.merge.filament_types import placement, support_base, support_code
from catalog.merge.matching import Words

#: Materials that are supports of their own, dissolved or broken away, and are named as themselves.
OWN = frozenset({"PVA", "BVOH", "HIPS"})

#: A name that says its product is a support: "Support", "PolySupport", "Breakaway".
_SUPPORT = re.compile(r"support|break-?away", re.IGNORECASE)

#: The material a support is for, as its name gives it: "for PLA", "for PA/PET" (PA, the first).
_FOR = re.compile(r"\bfor\s+([A-Za-z0-9+]+)", re.IGNORECASE)


#: Words that name a color rather than a product, at the end of a support's name: "ThermaX HTS1
#: Natural" is ThermaX HTS1 in Natural.
_COLOR_WORDS = frozenset({*FAMILIES, "grey", "natural", "clear", "transparent", "translucent"})


#: The material each support its sources call only "Support" is for, by its product's name in any
#: case, as its maker's page says. 3DXTech's ThermaX HTS1 and HTS2 are breakaway supports for ULTEM
#: PEI (and PEEK, PEKK, PPSU, PSU and PPS), sold by the ULTEM grade they are for, 1010 and 9085;
#: ThermaX MTS1 is one "for PC model materials" (https://www.3dxtech.com/products/thermax-mts1-1).
FOR_PRODUCT = {"thermax hts1": "PEI", "thermax hts2": "PEI", "thermax mts1": "PC"}


def product_of(name: str, material: str) -> str:
    """The product a source's color of ``material`` is a color of, named ``name``: for a support the
    source names no material for, only "Support", the name without the color words it ends with, as
    "ThermaX HTS1" for "ThermaX HTS1 Natural", even once ``FOR_PRODUCT`` lists it by a code; for any
    other, its material, whose colors all share one product."""
    product = _uncolored(name) or material
    if material.casefold() == "support" or material == _known(product):
        return product
    return material


def _uncolored(name: str) -> str:
    """``name`` without the color words it ends with, keeping its first word."""
    words = name.split()
    while len(words) > 1 and words[-1].casefold() in _COLOR_WORDS:
        words.pop()
    return " ".join(words)


def _known(product: str) -> str | None:
    """The code ``FOR_PRODUCT`` lists the support ``product`` by, if it lists it."""
    base = FOR_PRODUCT.get(product.casefold())
    return None if base is None else support_code(base)


def material_of(name: str, material: str) -> str:
    """The material a filament named ``name`` is listed as: a breakaway support's code, such as
    ``PLA-S``; any other's ``material`` as given. A support for a material of its own (PVA, BVOH,
    HIPS) has no code, and keeps ``material``. A support given only as "Support" is for the material
    ``FOR_PRODUCT`` names for its product, when it names one."""
    known = _known(_uncolored(name)) if material.casefold() == "support" else None
    if known is not None:
        return known
    if is_support(material) or not _SUPPORT.search(name):
        return material
    named = _named_base(name)
    base = named if named is not None else _given_base(material)
    return material if base is None or base in OWN else support_code(base)


def _named_base(name: str) -> str | None:
    """The base of the material a support's name says it is for, after "for", in any case."""
    named = _FOR.search(name)
    if named is None:
        return None
    listed = placement()
    word = named[1].lower()
    spelled = next((known for known in [*listed.bases, *listed.names] if known.lower() == word), None)
    based = listed.base_of(spelled)
    return None if based is None else based[0]


def _given_base(material: str) -> str | None:
    """The base of the material a support's sources give; ``None`` for a support of its own, such as
    PVA, which is no breakaway support of another material."""
    based = placement().base_of(material)
    return None if based is None or material in OWN else based[0]


def is_support(material: str) -> bool:
    """Whether ``material`` is a breakaway support's code."""
    return support_base(material) is not None


def kin(material: str, other: str) -> bool:
    """Whether a filament of ``material`` can hold a color of ``other``: a support only another of
    the same code, and any other filament only a color that is no support."""
    return material == other if is_support(material) or is_support(other) else True


@cache
def material_words() -> frozenset[str]:
    """The words of every material the types name, as names are compared: "pva", "pla", "petg"."""
    listed = placement()
    return matching.words([*listed.bases, *listed.names], "")


def named_support(
    filaments: Iterable[tuple[int, Words, str, str]], material: str, words: Words, product: str | None = None
) -> int | None:
    """Of ``filaments`` (each its place, its name's words, its material and its name), the support of
    ``material`` that a color named ``words`` names: every word of the filament's name is the
    color's, but words that name a material, which one source can add, as the Open Filament
    Database's "PVA PolySupport for PA12" does. A support named only by its code, such as the
    "PA12-S" a color named for no support of its brand made, comes after every other; then the
    fewest material words the color lacks win, then the most words shared, then the last. ``None``
    when none is named, so the color is a filament of its own. A color of a ``product`` other than
    its material, such as ThermaX HTS1 listed as PEI-S (``FOR_PRODUCT``), is only that product's."""
    named = [
        (name == theirs, len(own - words), -len(own & words), at)
        for at, own, theirs, name in filaments
        if theirs == material and own - words <= material_words() and _of_product(name, material, product)
    ]
    if not named:
        return None
    best = min(found[:3] for found in named)
    return [at for *rank, at in named if tuple(rank) == best][-1]


def _of_product(name: str, material: str, product: str | None) -> bool:
    """Whether the support filament ``name`` can hold a color of ``product``: any, for a color whose
    product is its ``material``; else only the filament named for that product."""
    return product is None or product == material or name.casefold() == product.casefold()


def holds(filament: int, home: int | None, theirs: str, material: str) -> bool:
    """Whether the filament at ``filament``, of material ``theirs``, can hold a color of ``material``:
    for a support, only ``home``, the support its name names; for any other, a filament that is no
    support."""
    return filament == home if is_support(material) else kin(theirs, material)
