"""Filament types (issue #49): a base material plus the one printing trait that changes how it
prints most, such as PLA-CF or Silk PLA. Each filament is placed in the most specific type it fits,
so it can take that type's defaults and be warned about when a value is unusual for it.

The types are listed by hand in types.toml; names that mean a base without being one, such as rPLA,
in materials.toml. A breakaway support's material is the code of the material it supports, such as
PLA-S for one "for PLA" (catalog.merge.supports); that code means its base with the Support trait.
Only the type is worked out here; a filament's material stays as its sources give it, or as that code.
"""

import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any

#: The color traits that change how a filament prints, each to the type trait it makes. Traits
#: that only change the look (translucent, neon…) and ``contains_carbon`` (carbon black or graphene
#: powder, not fibers) make none.
TRAITS: dict[str, str] = {
    "contains_carbon_fiber": "CF",
    "contains_glass_fiber": "GF",
    "contains_wood": "Wood",
    "foaming": "LW",
    # The Open Filament Database says glow, OpenPrintTag glow_in_the_dark: the same trait.
    "glow": "Glow",
    "glow_in_the_dark": "Glow",
    "glitter": "Additive",
    "imitates_marble": "Additive",
    "imitates_stone": "Additive",
    # Makers say high speed and high flow for the same thing: a filament that melts fast enough.
    "high_flow": "HF",
    "high_speed": "HF",
    "silk": "Silk",
    "matte": "Matte",
}

#: When a filament has more than one printing trait, the first here wins: a support is used apart from
#: what it is filled with; fillers change density, temperatures and the nozzle a filament needs; HF
#: its speed and temperature; silk and matte least.
ORDER: list[str] = ["Support", "CF", "GF", "Wood", "LW", "Glow", "Additive", "HF", "Silk", "Matte"]

#: Traits named before the base ("Silk PLA", "LW-PLA"); the rest follow it ("PLA-CF").
_BEFORE = {"Silk": " ", "Matte": " ", "Glow": " ", "LW": "-"}

#: Traits that follow the base as a word of their own ("PLA Support"), not joined to it.
_AFTER = {"Support": " "}

#: The trait a breakaway support's material code says, and the suffix that says it: PLA-S.
SUPPORT = "Support"
SUPPORT_SUFFIX = "-S"


@dataclass(frozen=True)
class Type:
    #: Such as ``pla-cf``.
    id: str
    #: Such as ``PLA-CF``.
    name: str
    #: The base material, such as ``PLA``.
    base: str
    #: One of ``ORDER``, or ``None`` for the base material's own type.
    trait: str | None


def type_name(base: str, trait: str | None) -> str:
    """``PLA-CF``, ``Silk PLA``, ``LW-PLA``, ``PLA Support``, or the base itself."""
    if trait is None:
        return base
    if trait in _BEFORE:
        return f"{trait}{_BEFORE[trait]}{base}"
    return f"{base}{_AFTER.get(trait, '-')}{trait}"


def type_id(base: str, trait: str | None) -> str:
    """``pla-cf``, ``silk-pla``, ``lw-pla``, ``pla-support``, ``pla``."""
    return type_name(base, trait).lower().replace(" ", "-").replace("+", "-plus")


@dataclass(frozen=True)
class Placement:
    """The types a filament can be placed in, as listed by hand."""

    #: Each base, to the traits that make a type with it.
    bases: dict[str, list[str]]
    #: Material names that mean a base: each to the base and the trait its name says, if any.
    names: dict[str, tuple[str, str | None]]
    #: Material names that mean no one base.
    untyped: frozenset[str]

    def types(self) -> list[Type]:
        """Every type, each base's own first, then its traits in ``ORDER``."""
        return [
            Type(type_id(base, trait), type_name(base, trait), base, trait)
            for base, traits in self.bases.items()
            for trait in [None, *sorted(traits, key=ORDER.index)]
        ]

    def base_of(self, material: str | None) -> tuple[str, str | None] | None:
        """The base ``material`` means, and the trait its name says; ``None`` when it means no base. A
        support's code, such as ``PLA-S``, means its base with the Support trait."""
        if material is None:
            return None
        if material in self.bases:
            return material, None
        return supported_base(material, self.bases) or self.names.get(material)

    def unknown(self, materials: Iterable[str | None]) -> list[str]:
        """The materials named in no list: neither a base, a name for one, nor untyped."""
        return sorted({m for m in materials if m is not None and self.base_of(m) is None} - self.untyped)

    def place(self, material: str | None, colors: Sequence[Iterable[str]]) -> Type | None:
        """The type a filament of ``material`` whose colors carry ``colors`` traits fits: its base
        with the first printing trait, in ``ORDER``, that most of its colors share or its material's
        name says, and that makes a type with the base; else the base's own type. ``None`` when its
        material means no base."""
        based = self.base_of(material)
        if based is None:
            return None
        base, named = based
        trait = self._trait(base, _shared(colors) | ({named} if named else set()))
        return Type(type_id(base, trait), type_name(base, trait), base, trait)

    def _trait(self, base: str, traits: set[str]) -> str | None:
        """The first of ``traits``, in ``ORDER``, that makes a type with ``base``."""
        return next((trait for trait in ORDER if trait in traits and trait in self.bases[base]), None)


def support_code(base: str) -> str:
    """The material code of a breakaway support for ``base``: ``PLA-S``."""
    return f"{base}{SUPPORT_SUFFIX}"


def support_base(material: str) -> str | None:
    """The material a support's code says it is for: ``PLA`` for ``PLA-S``; ``None`` for any other."""
    base = material.removesuffix(SUPPORT_SUFFIX)
    return base if base != material and base else None


def supported_base(material: str, bases: Iterable[str]) -> tuple[str, str] | None:
    """The base a support's code is for, with the Support trait, when it is one of ``bases``:
    ``("PLA", "Support")`` for ``PLA-S``."""
    base = support_base(material)
    return (base, SUPPORT) if base is not None and base in bases else None


def _shared(colors: Sequence[Iterable[str]]) -> set[str]:
    """The printing traits more than half of the colors carry."""
    each = [{TRAITS[t] for t in traits if t in TRAITS} for traits in colors]
    return {trait for trait in ORDER if sum(trait in own for own in each) * 2 > len(each)}


def _read(name: str) -> dict[str, Any]:
    return tomllib.loads(resources.files("catalog.merge.filament_types").joinpath(name).read_text("utf-8"))


@cache
def placement() -> Placement:
    """The types and names as listed in types.toml and materials.toml."""
    listed = _read("types.toml")
    materials = _read("materials.toml")
    bases = {base: list(entry.get("traits", [])) for base, entry in listed["types"].items()}
    names = {name: (entry["base"], entry.get("trait")) for name, entry in materials["names"].items()}
    return Placement(bases, names, frozenset(materials["untyped"]["names"]))
