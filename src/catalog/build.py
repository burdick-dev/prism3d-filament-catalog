"""Builds the merged catalog: the Open Filament Database's filaments with OpenPrintTag and
FilamentColors.xyz merged in and makers' data sheets over them (ADR 0016).

Ids are those Prism3D gave when it merged the sources itself, so a spool saved then still finds its
color: the Open Filament Database's own ids, OpenPrintTag's UUIDs, and UUIDv5s made from a source's
own key for anything else. An id names one color. Colors claim their own ids in the order their
sources win, and aliases come after every own id, so no other source's record takes an id a color
already has.
"""

from dataclasses import dataclass, field
from typing import Any

from catalog import datasheets, ofdb
from catalog.merge import merge
from catalog.model import Brand, Color, Filament
from catalog.offers import filamentcolors_offers, openprinttag_offers
from catalog.record import DatasheetRecord
from catalog.sources import MAKER, rank


@dataclass
class Merged:
    """The merged catalog, ready to write."""

    #: Every brand: the Open Filament Database's, whether or not they have filaments, then those
    #: only another source has.
    brands: list[Brand]
    #: Ordered by brand, then name.
    filaments: list[Filament]
    #: Another source's id for a color, to the color's own id and that source.
    aliases: dict[str, tuple[str, str]]
    #: The sources the catalog took something from.
    used: set[str]
    #: The filaments a data sheet record names that the catalog does not have.
    strays: list[str] = field(default_factory=list)
    #: Colors left out because their id and their fallback were both another color's.
    dropped: list[str] = field(default_factory=list)

    def listed(self, source: str) -> set[str]:
        """Every color id ``source`` gave: its own colors' ids and its aliases."""
        own = {color.id for filament in self.filaments for color in filament.colors if color.origin == source}
        return own | {alias for alias, (_, given) in self.aliases.items() if given == source}


def build(
    snapshot: dict[str, Any],
    openprinttag: dict[str, Any] | None,
    filamentcolors: dict[str, Any] | None,
    records: list[DatasheetRecord],
) -> Merged:
    """The catalog merged from each source given. Only the Open Filament Database is required."""
    filaments = ofdb.filaments(snapshot)
    offers = [
        *(openprinttag_offers(openprinttag) if openprinttag is not None else []),
        *(filamentcolors_offers(filamentcolors) if filamentcolors is not None else []),
    ]
    used = merge(filaments, offers)
    # The open sources fill what they can first; a maker's sheet then replaces what it states.
    taken, strays = datasheets.apply(filaments, records)
    if taken:
        used.add(MAKER)
    filaments.sort(key=lambda filament: (filament.brand.name.lower(), filament.name.lower()))
    filaments = _one_per_id(filaments)
    dropped = _claim_ids(filaments)
    brands = ofdb.brands(snapshot)
    known = {brand.id for brand in brands}
    for filament in filaments:
        if filament.brand.id not in known:
            known.add(filament.brand.id)
            brands.append(filament.brand)
    return Merged(brands, filaments, _aliases(filaments), used, strays, dropped)


def _one_per_id(filaments: list[Filament]) -> list[Filament]:
    """One filament per id: a second filament given an id already taken hands its colors to the first."""
    first: dict[str, Filament] = {}
    kept: list[Filament] = []
    for filament in filaments:
        if filament.id in first:
            first[filament.id].colors.extend(filament.colors)
        else:
            first[filament.id] = filament
            kept.append(filament)
    return kept


def _in_claim_order(filaments: list[Filament]) -> list[Color]:
    """Every color, in the order they claim ids: by the source that lists them, then where they stand."""
    colors = [color for filament in filaments for color in filament.colors]
    return sorted(colors, key=lambda color: rank(color.origin))


def _claim_ids(filaments: list[Filament]) -> list[str]:
    """Gives each color an id no other has. A color whose id an earlier one claims takes its fallback;
    one with no free fallback is left out. Answers the ids left out."""
    claimed: set[str] = set()
    dropped: set[int] = set()
    left_out: list[str] = []
    for color in _in_claim_order(filaments):
        if color.id in claimed:
            if color.fallback_id is None or color.fallback_id in claimed:
                dropped.add(id(color))
                left_out.append(color.id)
                continue
            color.id, color.fallback_id = color.fallback_id, None
        claimed.add(color.id)
    for filament in filaments:
        filament.colors = [color for color in filament.colors if id(color) not in dropped]
    return left_out


def _aliases(filaments: list[Filament]) -> dict[str, tuple[str, str]]:
    """Every other source's id for a color, to that color. An alias never hides a color's own id, and an
    id names the first color, in claim order, that has it."""
    order = _in_claim_order(filaments)
    own = {color.id for color in order}
    aliases: dict[str, tuple[str, str]] = {}
    for color in order:
        for alias, source in color.aliases.items():
            if alias not in own and alias not in aliases:
                aliases[alias] = (color.id, source)
    return aliases
