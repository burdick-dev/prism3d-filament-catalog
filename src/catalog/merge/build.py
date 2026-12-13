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
from catalog.merge.ids import History, aliases_of, claim_ids, retired_aliases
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

    def listed(self, source: str) -> set[str]:
        """Every color id ``source`` gave: its own colors' ids and its aliases."""
        own = {color.id for filament in self.filaments for color in filament.colors if color.origin == source}
        return own | {alias for alias, (_, given) in self.aliases.items() if given == source}


def build(
    snapshot: ofdb_feed.Snapshot,
    tags: openprinttag.Snapshot | None,
    records: list[DatasheetRecord],
    history: History | None = None,
) -> Merged:
    """The catalog merged from each source given. Only the Open Filament Database is required.
    ``history`` is what catalog.db already has, whose ids keep naming the colors they named."""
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
    moved: dict[str, str] = {}
    dropped = claim_ids(filaments, history, moved)
    brands = _with_their_brands(ofdb.brands(snapshot), filaments)
    aliases = aliases_of(filaments, history, moved)
    aliases |= retired_aliases(filaments, history, aliases)
    return Merged(brands, filaments, aliases, used, strays, dropped, moved)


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
