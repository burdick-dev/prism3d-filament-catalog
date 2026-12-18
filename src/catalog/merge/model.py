"""The merged catalog as the merge builds it: each filament with its brand, settings, results and
colors, each color with its sizes and store links, and each value naming its source (ADR 0016).

The merge works on these; catalog.storage.tables writes them to catalog.db.
"""

from dataclasses import dataclass, field

from catalog.merge.precedence import Sources


@dataclass(frozen=True)
class Brand:
    id: str
    name: str
    #: The source that lists this brand: the Open Filament Database unless only another has it.
    origin: str


@dataclass(frozen=True)
class Range:
    """The lowest and highest of a setting. Either end can be missing."""

    min: float | None
    max: float | None

    @staticmethod
    def of(min: float | None, max: float | None) -> Range | None:
        """``None`` when neither end is known."""
        return None if min is None and max is None else Range(min, max)


@dataclass(frozen=True)
class Drying:
    #: °C.
    temperature: float | None
    hours: float | None

    @staticmethod
    def of(temperature: float | None, hours: float | None) -> Drying | None:
        return None if temperature is None and hours is None else Drying(temperature, hours)


@dataclass(frozen=True)
class Hardness:
    """Shore hardness, on the A scale for soft filaments and the D scale for harder ones."""

    scale: str
    value: float

    @staticmethod
    def of(a: float | None, d: float | None) -> Hardness | None:
        if a is not None:
            return Hardness("A", a)
        if d is not None:
            return Hardness("D", d)
        return None


@dataclass(frozen=True)
class Measurement:
    """One test result, such as tensile strength along X-Y."""

    #: Such as ``tensile_strength`` or ``vicat_softening``.
    property: str
    #: ``XY``, ``Z``, or ``None`` when the source does not say.
    direction: str | None
    #: ``None`` for a range or a bound, which ``low`` and ``high`` give.
    value: float | None
    plus_minus: float | None
    unit: str
    #: The test standard, such as ``ISO 527``.
    standard: str | None
    #: Each property and direction is taken from the source that wins it.
    source: str
    #: The ends of a range, or the one end of a bound, the source gives instead of a value.
    low: float | None = None
    high: float | None = None
    #: Whether the source gives the value as approximate.
    approximate: bool = False
    #: How its test pieces were made, ``printed``, ``moulded`` or ``annealed``, for a result that
    #: depends on them; ``None`` when the source does not say, or it does not depend on them.
    made: str | None = None


@dataclass(frozen=True)
class Erratum:
    """One value a source states that the catalog held back, and why: published as errata.

    ``kind`` is ``failed_check``, ``doubted`` or ``excluded_by_rule`` (catalog.datasheets.record.Kind)
    for a value; or, for a whole sheet, which names no property or value, ``sheet_held_back``,
    ``not_fetched`` or ``not_read`` (catalog.storage.sheet_errata).
    """

    property: str | None
    direction: str | None
    value: float | None
    plus_minus: float | None
    unit: str | None
    #: The source's own words, such as a sheet's row; ``None`` for a setting, which keeps none.
    quote: str | None
    reason: str
    kind: str
    #: The source it came from, such as ``maker``, and the address of the sheet or page.
    source: str
    url: str


@dataclass(frozen=True)
class Spool:
    """The empty spool's size, millimeters."""

    outer_diameter: float
    width: float
    hole_diameter: float


@dataclass(frozen=True)
class StoreLink:
    store: str
    url: str


@dataclass
class Size:
    """A way a color is sold."""

    #: Grams of filament.
    weight: float
    #: Millimeters.
    diameter: float
    #: Sold without a spool.
    refill: bool
    #: Grams.
    empty_spool_weight: float | None = None
    #: The GTIN on the packaging.
    barcode: str | None = None
    #: The maker's own number for this size.
    sku: str | None = None
    spool: Spool | None = None
    #: One link per store, in the order the source lists them.
    stores: list[StoreLink] = field(default_factory=list)
    sources: Sources = field(default_factory=Sources)

    def key(self) -> tuple[float, bool, float]:
        return self.diameter, self.refill, self.weight

    def offer(
        self,
        source: str,
        empty_spool_weight: float | None,
        barcode: str | None,
        sku: str | None,
        spool: Spool | None,
    ) -> None:
        """Takes what a source knows about this size into the values not yet known."""
        self.empty_spool_weight = self.sources.fill(
            "empty_spool_weight", self.empty_spool_weight, empty_spool_weight, source
        )
        self.barcode = self.sources.fill("barcode", self.barcode, barcode, source)
        self.sku = self.sources.fill("sku", self.sku, sku, source)
        self.spool = self.sources.fill("spool", self.spool, spool, source)


#: The values of a size that come from a source, each recorded with the source it came from.
_SIZE_VALUES = ("empty_spool_weight", "barcode", "sku", "spool")


def add_size(sizes: list[Size], offered: Size) -> None:
    """Adds a size to a list that keeps one entry per weight, diameter and refill, each store once,
    ordered by diameter, then refill, then weight. A value already known is kept unless the offer's
    source wins over the one it came from, so sizes follow source order whatever order they come in."""
    size = next((size for size in sizes if size.key() == offered.key()), None)
    if size is None:
        size = Size(offered.weight, offered.diameter, offered.refill)
        at = next((at for at, known in enumerate(sizes) if known.key() > offered.key()), len(sizes))
        sizes.insert(at, size)
    for name in _SIZE_VALUES:
        if (from_ := offered.sources.get(name)) is not None:
            setattr(size, name, size.sources.prefer(name, getattr(size, name), getattr(offered, name), from_))
    for link in offered.stores:
        if not any(known.store == link.store for known in size.stores):
            size.stores.append(link)


@dataclass
class Color:
    id: str
    #: The source that lists this color: the Open Filament Database unless only another has it.
    origin: str
    name: str
    #: ``#RRGGBB``, as the source states it.
    hex: str | None = None
    #: Every hex of a multicolor filament; empty for a single color.
    hexes: list[str] = field(default_factory=list)
    #: HueForge's transmission distance, as the source states it.
    transmission_distance: float | None = None
    #: CIE L*a*b*.
    lab: tuple[float, float, float] | None = None
    #: Such as ``RAL 5012``.
    ral: str | None = None
    #: Such as ``2985 C``.
    pantone: str | None = None
    #: Such as ``silk``, in the source's own words.
    traits: list[str] = field(default_factory=list)
    discontinued: bool = False
    sizes: list[Size] = field(default_factory=list)
    sources: Sources = field(default_factory=Sources)
    #: The ids other sources give this color, each with its source. A spool saved with one of them
    #: while that source alone had the color still finds it once a source that wins has it too.
    aliases: dict[str, str] = field(default_factory=dict)
    #: The id this color takes instead when another color already claims ``id``: the one made from
    #: its source's own key. ``None`` for a color whose source's ids are its own.
    fallback_id: str | None = None
    #: For an alias, the id made from its source's own key, used instead when the alias once named
    #: a different color.
    alias_fallbacks: dict[str, str] = field(default_factory=dict)

    def alias(self, id: str, source: str, fallback: str | None = None) -> None:
        """Records another source's id for this color, and the one made from that source's own key."""
        if id != self.id and id not in self.aliases:
            self.aliases[id] = source
            if fallback is not None and fallback != id:
                self.alias_fallbacks[id] = fallback


@dataclass
class Filament:
    id: str
    #: The source that lists this filament: the Open Filament Database unless only another has it.
    origin: str
    brand: Brand
    name: str
    material: str
    #: Millimeters, plus or minus.
    diameter_tolerance: float | None = None
    #: g/cm³.
    density: float | None = None
    #: °C.
    nozzle: Range | None = None
    bed: Range | None = None
    chamber: Range | None = None
    drying: Drying | None = None
    #: Part-cooling fan, percent.
    fan: Range | None = None
    #: The highest volumetric flow, mm³/s.
    max_flow: float | None = None
    #: mm/s.
    print_speed: Range | None = None
    #: ``required``, ``recommended`` or ``not_needed``.
    enclosure: str | None = None
    #: The smallest nozzle, millimeters.
    min_nozzle: float | None = None
    shore_hardness: Hardness | None = None
    data_sheet_url: str | None = None
    safety_sheet_url: str | None = None
    #: Test results, each with the source it came from.
    datasheet: list[Measurement] = field(default_factory=list)
    #: The values its sources state that the catalog held back.
    errata: list[Erratum] = field(default_factory=list)
    discontinued: bool = False
    sources: Sources = field(default_factory=Sources)
    colors: list[Color] = field(default_factory=list)
    #: Its filament type's id (catalog.merge.filament_types), or ``None`` when its material names no base.
    type_id: str | None = None
    #: What its maker's data sheet says it is made of, such as ``HIPS`` for a support listed as ABS-S.
    made_of: str | None = None

    def diameters(self) -> list[float]:
        """Millimeters, from its colors' sizes, smallest first."""
        return sorted({size.diameter for color in self.colors for size in color.sizes})
