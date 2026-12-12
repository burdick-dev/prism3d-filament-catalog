"""Builds the merged catalog: the Open Filament Database's filaments with OpenPrintTag and
FilamentColors.xyz merged in and makers' data sheets over them (ADR 0016).

Ids are those Prism3D gave when it merged the sources itself, so a spool saved then still finds its
color: the Open Filament Database's own ids, OpenPrintTag's UUIDs, and UUIDv5s made from a source's
own key for anything else. An id names one color. Colors claim their own ids in the order their
sources win, and aliases come after every own id, so no other source's record takes an id a color
already has.

An id also keeps naming the color it named in earlier runs. When a color, or another source's id for
one, comes with an id catalog.db already gives a different color (a source that reused an id after
dropping the color it had), it takes the id made from its source's own key instead, and the earlier
color keeps its id and its sizes. Colors are told apart as the merge tells them apart.
"""

import builtins
from dataclasses import dataclass, field
from typing import Any

from catalog import datasheets, matching, ofdb
from catalog.matching import Words
from catalog.merge import merge
from catalog.model import Brand, Color, Filament
from catalog.offers import filamentcolors_offers, id, openprinttag_offers
from catalog.record import DatasheetRecord
from catalog.sources import MAKER, rank


@dataclass(frozen=True)
class Kept:
    """A color catalog.db already has, as the merge tells it from another."""

    id: str
    filament_id: str
    #: Its brand's name, as brands are compared.
    brand: str
    #: Its filament's name and material and its own name, as colors are compared.
    words: Words
    hex: str | None
    #: The source that listed it.
    origin: str
    #: Whether no source lists it any more.
    missing: bool


@dataclass
class History:
    """The colors catalog.db already has, and the other sources' ids for them."""

    colors: dict[str, Kept] = field(default_factory=dict)
    #: Each alias, to the id of the color it names.
    aliases: dict[str, str] = field(default_factory=dict)

    def finds(self, id: str) -> Kept | None:
        """The color a spool saved with ``id`` finds today: through the aliases first, then the colors."""
        return self.colors.get(self.aliases.get(id, id))

    def other(self, id: str, source: str, filament: Filament, color: Color) -> bool:
        """Whether ``id``, as ``source`` gives it for ``color``, already names a different color. A
        source's own id for a color it still listed is its to keep: a color it renames or moves keeps
        its id. An id that names a color no source lists any more, or one from another source, is
        another color's unless the merge would match the two."""
        kept = self.finds(id)
        if kept is None or (not kept.missing and kept.origin == source):
            return False
        return not _same(kept, filament, color)


def _same(kept: Kept, filament: Filament, color: Color) -> bool:
    """Whether ``color`` is the color ``kept`` is: in the same filament with a close hex, or of the same
    brand with the same words, or with one's words within the other's and a close hex."""
    distance = None if kept.hex is None or color.hex is None else matching.distance(kept.hex, color.hex)
    close = distance is not None and distance < matching.CLOSE
    if kept.filament_id == filament.id and close:
        return True
    if kept.brand != matching.brand_key(filament.brand.name):
        return False
    words = matching.words([filament.name, filament.material, color.name], filament.brand.name)
    return words == kept.words or (close and (words <= kept.words or kept.words <= words))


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
    snapshot: dict[str, Any],
    openprinttag: dict[str, Any] | None,
    filamentcolors: dict[str, Any] | None,
    records: list[DatasheetRecord],
    history: History | None = None,
) -> Merged:
    """The catalog merged from each source given. Only the Open Filament Database is required.
    ``history`` is what catalog.db already has, whose ids keep naming the colors they named."""
    history = history or History()
    # A filament id listed twice is one filament before anything is merged into it, so offers and
    # data sheets land on the filament that is kept.
    filaments = _one_per_id(ofdb.filaments(snapshot))
    offers = [
        *(openprinttag_offers(openprinttag) if openprinttag is not None else []),
        *(filamentcolors_offers(filamentcolors) if filamentcolors is not None else []),
    ]
    used = merge(filaments, offers)
    # The open sources fill what they can first; a maker's sheet then replaces what it states.
    taken, strays = datasheets.apply(filaments, records)
    if taken:
        used.add(MAKER)
    filaments.sort(key=_place)
    filaments = _one_per_id(filaments)
    moved: dict[str, str] = {}
    dropped = _claim_ids(filaments, history, moved)
    brands = ofdb.brands(snapshot)
    known = {brand.id for brand in brands}
    for filament in filaments:
        if filament.brand.id not in known:
            known.add(filament.brand.id)
            brands.append(filament.brand)
    aliases = _aliases(filaments, history, moved)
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


def _in_claim_order(filaments: list[Filament]) -> list[tuple[Filament, Color]]:
    """Every color, in the order they claim ids: by the source that lists them, then where they stand."""
    colors = [(filament, color) for filament in filaments for color in filament.colors]
    return sorted(colors, key=lambda pair: rank(pair[1].origin))


def _claim_ids(filaments: list[Filament], history: History, moved: dict[str, str]) -> list[str]:
    """Gives each color an id no other has. A color whose id an earlier one claims takes its fallback;
    one with no free fallback is left out. A color whose id names a different color in ``history``
    takes its fallback too, or, with none free, an id made from the reused id and its own place, and
    is recorded in ``moved``. Answers the ids left out."""
    claimed: set[str] = set()
    dropped: set[int] = set()
    left_out: list[str] = []

    def free(candidate: str | None, filament: Filament, color: Color) -> bool:
        return (
            candidate is not None
            and candidate not in claimed
            and not history.other(candidate, color.origin, filament, color)
        )

    for filament, color in _in_claim_order(filaments):
        if color.id in claimed:
            if not free(color.fallback_id, filament, color):
                dropped.add(builtins.id(color))
                left_out.append(color.id)
                continue
            assert color.fallback_id is not None
            color.id, color.fallback_id = color.fallback_id, None
        elif history.other(color.id, color.origin, filament, color):
            reused = color.id
            candidates = [color.fallback_id, id(f"reused:{reused}:{filament.id}:{color.name}")]
            found = next((candidate for candidate in candidates if free(candidate, filament, color)), None)
            if found is None:
                dropped.add(builtins.id(color))
                left_out.append(reused)
                continue
            color.id, color.fallback_id = found, None
            moved[reused] = found
        claimed.add(color.id)
    for filament in filaments:
        filament.colors = [color for color in filament.colors if builtins.id(color) not in dropped]
    return left_out


def _aliases(filaments: list[Filament], history: History, moved: dict[str, str]) -> dict[str, tuple[str, str]]:
    """Every other source's id for a color, to that color. An alias never hides a color's own id, and an
    id names the first color, in claim order, that has it. An alias that names a different color in
    ``history`` gives way to the id made from its source's own key, and is recorded in ``moved``."""
    order = _in_claim_order(filaments)
    own = {color.id for _, color in order}
    aliases: dict[str, tuple[str, str]] = {}

    def unclaimed(alias: str) -> bool:
        return alias not in own and alias not in aliases

    for filament, color in order:
        for alias, source in color.aliases.items():
            if not unclaimed(alias):
                continue
            if not history.other(alias, source, filament, color):
                aliases[alias] = (color.id, source)
                continue
            fallback = color.alias_fallbacks.get(alias)
            if fallback is not None and unclaimed(fallback) and not history.other(fallback, source, filament, color):
                aliases[fallback] = (color.id, source)
                moved[alias] = fallback
    return aliases
