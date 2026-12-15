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
"""

import re

from catalog.merge.filament_types import placement, support_base, support_code

#: Materials that are supports of their own, dissolved or broken away, and are named as themselves.
OWN = frozenset({"PVA", "BVOH", "HIPS"})

#: A name that says its product is a support: "Support", "PolySupport", "Breakaway".
_SUPPORT = re.compile(r"support|break-?away", re.IGNORECASE)

#: The material a support is for, as its name gives it: "for PLA", "for PA/PET" (PA, the first).
_FOR = re.compile(r"\bfor\s+([A-Za-z0-9+]+)", re.IGNORECASE)


def material_of(name: str, material: str) -> str:
    """The material a filament named ``name`` is listed as: a breakaway support's code, such as
    ``PLA-S``; any other's ``material`` as given."""
    if support_base(material) is not None or not _SUPPORT.search(name):
        return material
    listed = placement()
    named = _FOR.search(name)
    if named is not None:
        word = named[1].lower()
        spelled = next((known for known in [*listed.bases, *listed.names] if known.lower() == word), None)
        based = listed.base_of(spelled)
        if based is not None:
            return support_code(based[0])
    based = listed.base_of(material)
    if based is None or based[0] in OWN or material in OWN:
        return material
    return support_code(based[0])


def is_support(material: str) -> bool:
    """Whether ``material`` is a breakaway support's code."""
    return support_base(material) is not None


def kin(material: str, other: str) -> bool:
    """Whether a filament of ``material`` can hold a color of ``other``: a support only another of
    the same code, and any other filament only a color that is no support."""
    return material == other if is_support(material) or is_support(other) else True
