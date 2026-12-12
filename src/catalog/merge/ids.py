"""Stable ids and aliases: which id each color of the merged catalog has, and which ids other sources
give it.

Ids are those Prism3D gave when it merged the sources itself, so a spool saved then still finds its
color: the Open Filament Database's own ids, OpenPrintTag's UUIDs, and UUIDv5s made from a source's
own key for anything else (:func:`id`). An id names one color. Colors claim their own ids in the
order their sources win, and aliases come after every own id, so no other source's record takes an id
a color already has.

An id also keeps naming the color it named in earlier runs. When a color, or another source's id for
one, comes with an id catalog.db already gives a different color (a source that reused an id after
dropping the color it had), it takes the id made from its source's own key instead, and the earlier
color keeps its id and its sizes. Colors are told apart as the merge tells them apart.

A color a retired source added to a filament it made up itself, one named for a bare material such
as Bambu Lab "PLA", names no product. Its id becomes an alias of the color of the same brand and name
that a listed filament has, when there is one such color, or one among several whose filament is the
same material (:func:`retired_aliases`).
"""

import builtins
import uuid
from dataclasses import dataclass, field

from catalog.collation import collation_key
from catalog.merge import matching
from catalog.merge.matching import Words
from catalog.merge.model import Color, Filament
from catalog.sources import RETIRED, rank


def id(name: str) -> str:
    """A stable id for something only another source has, the same in every run: a UUIDv5 of the
    name, as Prism3D made them when it merged the sources itself."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"prism3d:catalog:{name}"))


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
    #: Its own name, its filament's material, and the source that listed its filament.
    name: str = ""
    material: str = ""
    filament_origin: str = ""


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


def _in_claim_order(filaments: list[Filament]) -> list[tuple[Filament, Color]]:
    """Every color, in the order they claim ids: by the source that lists them, then where they stand."""
    colors = [(filament, color) for filament in filaments for color in filament.colors]
    return sorted(colors, key=lambda pair: rank(pair[1].origin))


def claim_ids(filaments: list[Filament], history: History, moved: dict[str, str]) -> list[str]:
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


def aliases_of(filaments: list[Filament], history: History, moved: dict[str, str]) -> dict[str, tuple[str, str]]:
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


def retired_aliases(
    filaments: list[Filament], history: History, aliases: dict[str, tuple[str, str]]
) -> dict[str, tuple[str, str]]:
    """The ids of colors a retired source added to filaments of its own making, each to the listed
    color it is: the one color of the same brand with the same name, collated, or, among several, the
    one whose filament is of the same material. A color with none, or with several still, is left as
    it is, marked missing, and its id keeps finding it. An id ``aliases`` or a listed color already has
    is left alone."""
    own = {color.id for filament in filaments for color in filament.colors}
    named: dict[tuple[str, str], list[tuple[Filament, Color]]] = {}
    for filament in filaments:
        for color in filament.colors:
            key = (matching.brand_key(filament.brand.name), collation_key(color.name)[0])
            named.setdefault(key, []).append((filament, color))
    found: dict[str, tuple[str, str]] = {}
    for kept in history.colors.values():
        if kept.origin not in RETIRED or kept.filament_origin not in RETIRED:
            continue
        if kept.id in own or kept.id in aliases:
            continue
        same = named.get((kept.brand, collation_key(kept.name)[0]), [])
        if len(same) > 1:
            material = matching.words([kept.material], "")
            same = [
                (filament, color) for filament, color in same if matching.words([filament.material], "") == material
            ]
        if len(same) == 1:
            found[kept.id] = (same[0][1].id, kept.origin)
    return found
