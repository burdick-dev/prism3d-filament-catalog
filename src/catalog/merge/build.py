"""Builds the merged catalog: the Open Filament Database's filaments with OpenPrintTag merged in and
makers' data sheets over them (ADR 0016), each color with an id that keeps naming it
(catalog.merge.ids).
"""

from dataclasses import dataclass, field

from catalog.datasheets.record import DatasheetRecord
from catalog.feeds import ofdb as ofdb_feed
from catalog.feeds import openprinttag
from catalog.merge import maker, ofdb
from catalog.merge.combine import merge
from catalog.merge.discontinued import Discontinued, mark
from catalog.merge.filament_types import Type, placement
from catalog.merge.filament_types.values import TypeValue, table, type_values
from catalog.merge.ids import History, aliases_of, claim_ids
from catalog.merge.model import Brand, Filament
from catalog.merge.offers import openprinttag_offers
from catalog.sources import MAKER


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
    #: Ids that named a different color in an earlier run, to the id their color took instead.
    moved: dict[str, str] = field(default_factory=dict)
    #: Every filament type, and each one's defaults and usual ranges (issue #49).
    types: list[Type] = field(default_factory=list)
    type_values: list[TypeValue] = field(default_factory=list)
    #: Materials named in no list of catalog.merge.filament_types, whose filaments get no type.
    unknown_materials: list[str] = field(default_factory=list)
    #: What discontinued.json has that can go (catalog.merge.discontinued).
    notes: list[str] = field(default_factory=list)

    def listed(self, source: str) -> set[str]:
        """Every color id ``source`` gave: its own colors' ids and its aliases."""
        own = {color.id for filament in self.filaments for color in filament.colors if color.origin == source}
        return own | {alias for alias, (_, given) in self.aliases.items() if given == source}


def build(
    snapshot: ofdb_feed.Snapshot,
    tags: openprinttag.Snapshot | None,
    records: list[DatasheetRecord],
    history: History | None = None,
    discontinued: list[Discontinued] | None = None,
) -> Merged:
    """The catalog merged from each source given. Only the Open Filament Database is required.
    ``history`` is what catalog.db already has, whose ids keep naming the colors they named, and
    ``discontinued`` the filaments we found discontinued ourselves."""
    history = history or History()
    # A filament id listed twice is one filament before anything is merged into it, so offers and
    # data sheets land on the filament that is kept.
    filaments = _one_per_id(ofdb.filaments(snapshot))
    used = merge(filaments, openprinttag_offers(tags) if tags is not None else [], ofdb.brands(snapshot))
    # The open sources fill what they can first; a maker's sheet then replaces what it states.
    taken, strays = maker.apply(filaments, records)
    if taken:
        used.add(MAKER)
    filaments.sort(key=_place)
    filaments = _one_per_id(filaments)
    notes = mark(filaments, discontinued or [])
    moved: dict[str, str] = {}
    dropped = claim_ids(filaments, history, moved)
    brands = _with_their_brands(ofdb.brands(snapshot), filaments)
    aliases = aliases_of(filaments, history, moved)
    merged = Merged(brands, filaments, aliases, used, strays, dropped, moved, notes=notes)
    _type(merged)
    return merged


def _type(merged: Merged) -> None:
    """Places each filament in its type, and works out each type's values from the table and them."""
    listed = placement()
    placed: list[tuple[Type, Filament]] = []
    for filament in merged.filaments:
        type = listed.place(filament.material, [color.traits for color in filament.colors])
        filament.type_id = None if type is None else type.id
        if type is not None:
            placed.append((type, filament))
    merged.types = listed.types()
    merged.type_values = type_values(merged.types, placed, table())
    merged.unknown_materials = listed.unknown(filament.material for filament in merged.filaments)


def _place(filament: Filament) -> tuple[str, str]:
    """Where a filament stands in the catalog: by brand, then name."""
    return filament.brand.name.lower(), filament.name.lower()


def _one_per_id(filaments: list[Filament]) -> list[Filament]:
    """One filament per id, where the first of them stood: of the filaments given one id, the one that
    stands first in the catalog is kept and takes the others' colors."""
    given: dict[str, list[Filament]] = {}
    for filament in filaments:
        given.setdefault(filament.id, []).append(filament)
    kept: list[Filament] = []
    for same in given.values():
        first, *rest = sorted(same, key=_place)
        for other in rest:
            first.colors.extend(other.colors)
        kept.append(first)
    return kept


def _with_their_brands(brands: list[Brand], filaments: list[Filament]) -> list[Brand]:
    """``brands``, then each brand only another source's filaments have, in the order they are found."""
    known = {brand.id for brand in brands}
    for filament in filaments:
        if filament.brand.id not in known:
            known.add(filament.brand.id)
            brands.append(filament.brand)
    return brands
