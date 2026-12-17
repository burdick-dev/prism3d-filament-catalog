"""Merges OpenPrintTag into the Open Filament Database's filaments (ADR 0016).

Sources are merged in the order they win. An offer that matches a color already in the catalog
fills that color's and its filament's missing values. One that matches nothing is added as a new
color, to the filament its name belongs to, or to a new filament. Each color added joins the index,
so later sources match it instead of adding it again.
"""

from dataclasses import dataclass, field

from catalog.merge import matching, supports
from catalog.merge.ids import id
from catalog.merge.matching import Words
from catalog.merge.model import Brand, Color, Filament, add_size
from catalog.merge.offers import Offer


@dataclass
class _Known:
    """A color the catalog has, as it is matched."""

    filament: int
    color: int
    words: Words
    hex: str | None


@dataclass
class _Shelf:
    """A brand's filaments and colors, as they are matched."""

    brand: Brand
    #: Each filament's place and the words of its name and material.
    filaments: list[tuple[int, Words]] = field(default_factory=list)
    colors: list[_Known] = field(default_factory=list)


class _Index:
    """Every brand in the catalog, by its compared name."""

    def __init__(self, filaments: list[Filament], brands: list[Brand]) -> None:
        self.brands: dict[str, _Shelf] = {}
        #: Each filament's material, by its place.
        self.materials: dict[int, str] = {}
        #: Each filament's name, by its place.
        self.names: dict[int, str] = {}
        for at, filament in enumerate(filaments):
            self.shelve(at, filament)
            for color_at in range(len(filament.colors)):
                self.know(filaments, at, color_at)
        # A brand with no filaments yet keeps its name, so another source's filament of it joins it
        # instead of making a second brand.
        for brand in brands:
            self.shelf(brand)

    def shelf(self, brand: Brand) -> _Shelf:
        return self.brands.setdefault(matching.brand_key(brand.name), _Shelf(brand))

    def shelve(self, at: int, filament: Filament) -> None:
        words = matching.words([filament.name, filament.material], filament.brand.name)
        self.shelf(filament.brand).filaments.append((at, words))
        self.materials[at] = filament.material
        self.names[at] = filament.name

    def support_of(self, shelf: _Shelf, offer: Offer) -> int | None:
        """The brand's support filament the offer's name names (catalog.merge.supports.named_support)."""
        listed = [(at, words, self.materials[at], self.names[at]) for at, words in shelf.filaments]
        return supports.named_support(listed, offer.material, offer.words, offer.product)

    def know(self, filaments: list[Filament], at: int, color_at: int) -> None:
        filament = filaments[at]
        color = filament.colors[color_at]
        words = matching.words([filament.name, filament.material, color.name], filament.brand.name)
        self.shelf(filament.brand).colors.append(_Known(at, color_at, words, color.hex))

    def take(self, filaments: list[Filament], offer: Offer) -> bool:
        """Takes one offer in. Answers whether it gave the catalog anything."""
        key = matching.brand_key(offer.brand)
        if not key or not offer.words:
            return False
        found = self.find(key, offer) or self.add(filaments, key, offer)
        if found is None:
            return False
        at, color_at = found
        _give(filaments[at], color_at, offer)
        # The offer can give a color its first hex; later offers are matched against it.
        for known in self.brands[key].colors:
            if (known.filament, known.color) == (at, color_at):
                known.hex = filaments[at].colors[color_at].hex
                break
        return True

    def find(self, key: str, offer: Offer) -> tuple[int, int] | None:
        """The color an offer is: the same words, or one's words within the other's and a close hex.
        The closest hex wins among several; the first listed among equals."""
        shelf = self.brands.get(key)
        if shelf is None:
            return None
        colors = self._colors_for(shelf, offer)
        best = _same(colors, offer) or _near(colors, offer)
        return None if best is None else (best.filament, best.color)

    def _colors_for(self, shelf: _Shelf, offer: Offer) -> list[_Known]:
        """The brand's colors the offer can be: a support's are only those of the support its name
        names, and no other filament's."""
        home = self.support_of(shelf, offer) if supports.is_support(offer.material) else None
        return [
            known
            for known in shelf.colors
            if supports.holds(known.filament, home, self.materials[known.filament], offer.material)
        ]

    def add(self, filaments: list[Filament], key: str, offer: Offer) -> tuple[int, int] | None:
        """Adds the offer as a new color: to the brand's filament whose name's words it has the most of,
        or to a new filament named for its product. One that names no product and fits no filament is
        left out."""
        shelf = self.brands.get(key)
        home = None if shelf is None else self._home(shelf, offer)
        if home is None:
            home = self._new_filament(filaments, shelf, offer)
        if home is None:
            return None
        return home, self._new_color(filaments, home, offer)

    def _home(self, shelf: _Shelf, offer: Offer) -> int | None:
        """The brand's filament a new color of the offer joins: the support its name names, or the
        filament whose name's words it has the most of."""
        if supports.is_support(offer.material):
            return self.support_of(shelf, offer)
        fits = [
            (at, words)
            for at, words in shelf.filaments
            if words and words <= offer.words and supports.kin(self.materials[at], offer.material)
        ]
        if not fits:
            return None
        # The last of the longest, as Rust's max_by_key picks it.
        most = max(len(words) for _, words in fits)
        return [at for at, words in fits if len(words) == most][-1]

    def _new_filament(self, filaments: list[Filament], shelf: _Shelf | None, offer: Offer) -> int | None:
        """A new filament named for the offer's product, by its place; ``None`` when it names none."""
        product = matching.words([offer.product, offer.material], offer.brand)
        if not product:
            return None
        # Ids are made from the brand's whole name, so a brand compared another way keeps them.
        named = matching.id_key(offer.brand)
        brand = shelf.brand if shelf is not None else Brand(id(f"brand:{named}"), offer.brand, offer.source)
        name = " ".join(sorted(product))
        filament = Filament(id(f"filament:{named}:{name}"), offer.source, brand, offer.product, offer.material)
        filaments.append(filament)
        at = len(filaments) - 1
        self.shelve(at, filament)
        return at

    def _new_color(self, filaments: list[Filament], home: int, offer: Offer) -> int:
        """The offer as a new color of the filament at ``home``, by its place."""
        filament = filaments[home]
        own = matching.words([filament.name, filament.material], filament.brand.name)
        color = Color(offer.id, offer.source, color_name(offer.name, own))
        if offer.fallback_id != offer.id:
            color.fallback_id = offer.fallback_id
        color.hex = color.sources.fill("hex", color.hex, offer.hex, offer.source)
        filament.colors.append(color)
        color_at = len(filament.colors) - 1
        self.know(filaments, home, color_at)
        return color_at


#: Farther than any two hexes are, so a color without one is matched last.
_FAR = 2**32 - 1


def _distance(known: _Known, offer: Offer) -> int | None:
    """How far a known color's hex is from the offer's; ``None`` when either has none."""
    if known.hex is None or offer.hex is None:
        return None
    return matching.distance(known.hex, offer.hex)


def _same(colors: list[_Known], offer: Offer) -> _Known | None:
    """Of the colors with the offer's very words, the closest by hex; the first listed among equals."""
    same = [known for known in colors if known.words == offer.words]
    if not same:
        return None
    return min(same, key=lambda known: d if (d := _distance(known, offer)) is not None else _FAR)


def _near(colors: list[_Known], offer: Offer) -> _Known | None:
    """Of the colors whose words are within the offer's, or the offer's within theirs, the closest
    whose hex is close; the first listed among equals."""
    near = [
        (d, known)
        for known in colors
        if known.words <= offer.words or offer.words <= known.words
        if (d := _distance(known, offer)) is not None and d < matching.CLOSE
    ]
    if not near:
        return None
    _, best = min(near, key=lambda pair: pair[0])
    return best


def merge(filaments: list[Filament], offers: list[Offer], brands: list[Brand]) -> set[str]:
    """Merges every offer into ``filaments`` and ``brands``' filaments, in the order given, and answers
    which sources gave something."""
    index = _Index(filaments, brands)
    used: set[str] = set()
    for offer in offers:
        if index.take(filaments, offer):
            used.add(offer.source)
    return used


def color_name(name: str, filament: Words) -> str:
    """The color's name without the words its filament's name already says, such as "Matte Black" in
    "PLA Matte" becoming "Black". The whole name when nothing would be left."""
    kept = [word for word in name.split() if not (words := matching.words([word], "")) or not words <= filament]
    return " ".join(kept) if kept else name


def _give(filament: Filament, color_at: int, offer: Offer) -> None:
    """Fills a color's and its filament's missing values from an offer."""
    source = offer.source
    facts = offer.filament
    sources = filament.sources
    filament.density = sources.fill("density", filament.density, facts.density, source)
    filament.diameter_tolerance = sources.fill(
        "diameter_tolerance", filament.diameter_tolerance, facts.diameter_tolerance, source
    )
    filament.nozzle = sources.fill("nozzle", filament.nozzle, facts.nozzle, source)
    filament.bed = sources.fill("bed", filament.bed, facts.bed, source)
    filament.chamber = sources.fill("chamber", filament.chamber, facts.chamber, source)
    filament.drying = sources.fill("drying", filament.drying, facts.drying, source)
    filament.shore_hardness = sources.fill("shore_hardness", filament.shore_hardness, facts.shore_hardness, source)
    color = filament.colors[color_at]
    color.alias(offer.id, source, offer.fallback_id)
    shade = offer.color
    sources = color.sources
    color.hex = sources.fill("hex", color.hex, offer.hex, source)
    color.hexes = sources.fill_list("hexes", color.hexes, shade.hexes, source)
    color.transmission_distance = sources.fill(
        "transmission_distance", color.transmission_distance, shade.transmission_distance, source
    )
    color.lab = sources.fill("lab", color.lab, shade.lab, source)
    color.ral = sources.fill("ral", color.ral, shade.ral, source)
    color.pantone = sources.fill("pantone", color.pantone, shade.pantone, source)
    color.traits = sources.fill_list("traits", color.traits, shade.traits, source)
    for size in offer.sizes:
        add_size(color.sizes, size)
