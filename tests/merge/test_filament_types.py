"""Filament types (issue #49): placing a filament in one, and each type's defaults and usual ranges."""

from typing import Any

import pytest

from catalog.merge.filament_types import (
    ORDER,
    SUPPORT,
    TRAITS,
    Placement,
    Type,
    placement,
    support_base,
    support_code,
    supported_base,
    type_id,
    type_name,
)
from catalog.merge.filament_types.values import (
    CATALOG,
    ENCLOSURE,
    LEVELS,
    OVERRIDE_FROM,
    PROPERTIES,
    TABLE,
    TypeValue,
    _base_of,
    _catalog_level,
    _covering,
    _empty,
    _enclosure,
    _in_order,
    _level_of,
    _overrides,
    _replaces,
    _resolve,
    _stated,
    _table_level,
    _well_founded,
    table,
    type_values,
)
from catalog.merge.model import Brand, Drying, Filament, Measurement, Range

PLACEMENT = Placement(
    {"PLA": ["CF", "HF", "Silk", "Matte", "Glow", "Additive"], "PETG": ["CF"], "TPU": []},
    {"rPLA": ("PLA", None), "Silk PLA": ("PLA", "Silk"), "PETG Carbon Fiber": ("PETG", "CF")},
    frozenset({"TPU / TPE"}),
)


def _place(material: str | None, *colors: list[str]) -> str | None:
    found = PLACEMENT.place(material, list(colors))
    return None if found is None else found.name


def test_place_gives_the_type_with_its_base_and_trait() -> None:
    assert PLACEMENT.place("rPLA", [["contains_carbon_fiber"]]) == Type("pla-cf", "PLA-CF", "PLA", "CF")
    assert PLACEMENT.place("PLA", []) == Type("pla", "PLA", "PLA", None)
    assert PLACEMENT.place("TPU / TPE", [["silk"]]) is None


def test_names_put_prefix_traits_before_the_base_and_the_rest_after() -> None:
    assert [type_name("PLA", t) for t in [None, "CF", "Silk", "LW", "Glow", "Additive"]] == [
        "PLA", "PLA-CF", "Silk PLA", "LW-PLA", "Glow PLA", "PLA-Additive",
    ]  # fmt: skip
    assert [type_id("PLA", t) for t in [None, "CF", "Silk", "LW"]] == ["pla", "pla-cf", "silk-pla", "lw-pla"]


def test_a_filament_takes_the_trait_most_of_its_colors_share() -> None:
    assert _place("PLA", ["silk"], ["silk", "neon"], ["translucent"]) == "Silk PLA"
    assert _place("PLA", ["silk"], ["translucent"]) == "PLA"
    assert _place("PLA", ["translucent", "neon"]) == "PLA"
    assert _place("PLA") == "PLA"


def test_the_first_trait_in_order_wins() -> None:
    assert _place("PLA", ["matte", "high_speed"], ["matte", "high_speed"]) == "PLA-HF"
    assert _place("PLA", ["glitter", "silk"]) == "PLA-Additive"
    assert _place("PLA", ["matte", "contains_carbon_fiber"]) == "PLA-CF"


def test_both_glow_traits_and_both_speed_traits_are_one() -> None:
    assert _place("PLA", ["glow_in_the_dark"]) == "Glow PLA"
    assert _place("PLA", ["glow"]) == "Glow PLA"
    assert _place("PLA", ["high_speed"]) == "PLA-HF"


def test_a_trait_with_no_type_for_the_base_is_passed_over() -> None:
    assert _place("PETG", ["silk"]) == "PETG"
    assert _place("PETG", ["silk", "contains_carbon_fiber"]) == "PETG-CF"
    assert _place("TPU", ["contains_carbon_fiber"]) == "TPU"
    # Carbon powder is not fiber.
    assert _place("PLA", ["contains_carbon"]) == "PLA"


def test_a_supports_code_gives_its_base_with_the_support_trait() -> None:
    listed = Placement({"PLA": ["Support", "CF"], "PETG": []}, {}, frozenset())
    assert listed.place("PLA-S", [["contains_carbon_fiber"]]) == Type("pla-support", "PLA Support", "PLA", "Support")
    # A base listed without the trait takes its own type; a code for no base is unknown.
    assert listed.place("PETG-S", []) == Type("petg", "PETG", "PETG", None)
    assert listed.place("ASA-S", []) is None
    assert listed.unknown(["PLA-S", "ASA-S", "-S"]) == ["-S", "ASA-S"]
    assert listed.base_of("PLA-S") == ("PLA", "Support")
    assert listed.base_of("ASA-S") is None
    assert listed.base_of(None) is None
    assert supported_base("PA12-S", ["PA12"]) == ("PA12", "Support")
    assert supported_base("PA12-S", ["PLA"]) is None
    assert supported_base("PA12", ["PA12"]) is None
    assert (support_code("PA12"), support_base("PA12-S"), support_base("PA12"), support_base("-S")) == (
        "PA12-S",
        "PA12",
        None,
        None,
    )
    assert type_name("PLA", SUPPORT) == "PLA Support"
    assert type_id("PLA", SUPPORT) == "pla-support"


def test_a_material_name_gives_its_base_and_the_trait_it_says() -> None:
    assert _place("rPLA", ["matte"]) == "Matte PLA"
    assert _place("Silk PLA") == "Silk PLA"
    assert _place("PETG Carbon Fiber") == "PETG-CF"
    # A trait the colors share that comes first still wins over the name's.
    assert _place("Silk PLA", ["contains_carbon_fiber"]) == "PLA-CF"
    assert PLACEMENT.base_of("PLA") == ("PLA", None)
    assert PLACEMENT.base_of("Silk PLA") == ("PLA", "Silk")
    assert PLACEMENT.base_of("TPU / TPE") is None


def test_a_material_that_names_no_base_gets_no_type() -> None:
    assert _place("TPU / TPE") is None
    assert _place("Adura™") is None
    assert _place(None) is None
    assert PLACEMENT.unknown(["PLA", "rPLA", "TPU / TPE", "Adura™", None, "Adura™"]) == ["Adura™"]


def test_the_lists_hold_together() -> None:
    listed = placement()
    for base, traits in listed.bases.items():
        assert set(traits) <= set(ORDER), base
    for name, (base, trait) in listed.names.items():
        assert base in listed.bases, name
        assert trait is None or trait in ORDER, name
        assert name not in listed.bases, name
    assert not (set(listed.names) & listed.untyped)
    assert not (set(listed.bases) & listed.untyped)
    # Support comes from a support's material code (catalog.merge.supports), never a color's traits.
    assert set(TRAITS.values()) | {SUPPORT} == set(ORDER)
    ids = [t.id for t in listed.types()]
    assert len(ids) == len(set(ids))


def test_every_table_entry_names_a_type_and_a_property() -> None:
    assert set(table()) <= {t.id for t in placement().types()}
    assert {property for entries in table().values() for property in entries} <= {p.name for p in PROPERTIES} | {
        ENCLOSURE
    }
    assert all(entries[ENCLOSURE]["value"] in LEVELS for entries in table().values() if ENCLOSURE in entries)


def test_every_table_entry_names_its_source_and_gives_something() -> None:
    entries = [entry for entries in table().values() for entry in entries.values()]
    assert all(str(entry["source"]).startswith("https://") for entry in entries)
    assert all(entry.get("none") or {"value", "low", "high"} & set(entry) for entry in entries)


BRAND = Brand("b", "B", "ofdb")
PLA = Type("pla", "PLA", "PLA", None)
PLA_CF = Type("pla-cf", "PLA-CF", "PLA", "CF")
PLA_WOOD = Type("pla-wood", "PLA-Wood", "PLA", "Wood")


def _filament(id: str, **values: Any) -> Filament:
    return Filament(id, "ofdb", BRAND, id, "PLA", **values)


def _values(placed: list[tuple[Type, Filament]], listed: dict[str, Any] | None = None) -> dict[tuple[str, str], Any]:
    found = type_values([PLA, PLA_CF, PLA_WOOD], placed, listed or {})
    return {(v.type_id, v.property): v for v in found}


def test_a_catalog_default_is_the_median_of_each_end() -> None:
    placed = [
        (PLA, _filament("a", nozzle=Range(190, 220))),
        (PLA, _filament("b", nozzle=Range(200, 230))),
        (PLA, _filament("c", nozzle=Range(210, None))),
    ]
    value = _values(placed)["pla", "nozzle"]
    # The medians are of the filaments that give both ends; every end counts for the usual range.
    assert (value.low, value.high) == (195, 225)
    assert (value.source, value.from_type, value.count, value.url) == (CATALOG, "pla", 3, None)
    assert value.usual_low == 190
    assert value.usual_high == 230


def test_ends_from_different_filaments_never_make_an_upside_down_range() -> None:
    placed = [(PLA, _filament("a", print_speed=Range(100, None))), (PLA, _filament("b", print_speed=Range(None, 50)))]
    value = _values(placed)["pla", "print_speed"]
    assert (value.low, value.high, value.usual_low, value.usual_high, value.count) == (50, 100, 50, 100, 2)


def test_stated_keeps_filaments_that_give_either_end() -> None:
    filaments = [_filament("a", bed=Range(55, None)), _filament("b"), _filament("c", bed=Range(None, 65))]
    assert _stated(PROPERTIES[1], filaments) == [(55, None), (None, 65)]
    assert _in_order(65, 55) == (55, 65)
    assert _in_order(None, 55) == (None, 55)


def test_a_usual_range_from_the_catalog_covers_the_tables_default() -> None:
    placed = [(PLA, _filament("a", drying=Drying(120, None))), (PLA, _filament("b", drying=Drying(148, None)))]
    listed = {"pla": {"drying_temp": {"value": 150, "source": "https://example.com/dry"}}}
    drying = _values(placed, listed)["pla", "drying_temp"]
    assert (drying.low, drying.usual_low, drying.usual_high) == (150, 121, 150)
    assert _covering((None, None), (150, 150)) == (None, None)
    assert _covering((10, 20), (None, 25)) == (10, 25)


def test_single_values_and_results_are_defaulted() -> None:
    glass = Measurement("glass_transition", None, 60, None, "°C", None, "maker")
    placed = [
        (PLA, _filament("a", density=1.24, drying=Drying(50, 6))),
        (PLA, _filament("b", density=1.25, datasheet=[glass])),
    ]
    values = _values(placed)
    density = values["pla", "density"]
    assert density.low == density.high == pytest.approx(1.245, abs=0.006)
    assert (values["pla", "drying_temp"].low, values["pla", "drying_hours"].low) == (50, 6)
    assert values["pla", "glass_transition"].low == 60
    assert ("pla", "tensile_strength") not in values
    assert ("pla", "print_speed") not in values


def test_a_type_without_values_takes_its_bases() -> None:
    placed = [(PLA, _filament("a", bed=Range(55, 65)))]
    placed += [(PLA_CF, _filament(f"b{i}", bed=Range(60, 70))) for i in range(OVERRIDE_FROM)]
    values = _values(placed)
    assert values["pla-cf", "bed"].low == 60
    wood = values["pla-wood", "bed"]
    assert (wood.type_id, wood.low, wood.from_type, wood.source) == ("pla-wood", 55, "pla", CATALOG)


def test_the_table_wins_and_takes_the_catalogs_usual_range_when_it_gives_none() -> None:
    placed = [(PLA, _filament("a", nozzle=Range(190, 220))), (PLA, _filament("b", nozzle=Range(200, 230)))]
    listed = {
        "pla": {
            "nozzle": {"low": 200, "high": 220, "source": "https://example.com/pla"},
            "chamber": {"none": True, "source": "https://example.com/pla"},
            "drying_temp": {"value": 50, "usual": [40, 60], "source": "https://example.com/dry"},
        }
    }
    values = _values(placed, listed)
    nozzle = values["pla", "nozzle"]
    assert (nozzle.low, nozzle.high, nozzle.source, nozzle.url, nozzle.count) == (
        200,
        220,
        TABLE,
        "https://example.com/pla",
        None,
    )
    assert (nozzle.usual_low, nozzle.usual_high) == (190, 230)
    chamber = values["pla", "chamber"]
    assert (chamber.low, chamber.high, chamber.usual_low, chamber.source) == (None, None, None, TABLE)
    # A setting the table says is not needed has no usual range, even where the catalog has values.
    placed.append((PLA, _filament("c", chamber=Range(20, 45))))
    assert _values(placed, listed)["pla", "chamber"].usual_low is None
    drying = values["pla", "drying_temp"]
    assert (drying.low, drying.high, drying.usual_low, drying.usual_high) == (50, 50, 40, 60)
    # The base's table entry reaches a type with nothing of its own, named for the base.
    wood = values["pla-wood", "chamber"]
    assert (wood.type_id, wood.from_type, wood.source) == ("pla-wood", "pla", TABLE)


def test_a_trait_types_catalog_values_beat_its_bases_table_only_from_enough_filaments() -> None:
    listed = {"pla": {"bed": {"low": 55, "high": 60, "source": "https://example.com/pla"}}}
    placed = [(PLA_CF, _filament(f"f{i}", bed=Range(60, 70))) for i in range(OVERRIDE_FROM)]
    bed = _values(placed, listed)["pla-cf", "bed"]
    assert (bed.low, bed.source, bed.from_type) == (60, CATALOG, "pla-cf")
    thin = _values(placed[:-1], listed)["pla-cf", "bed"]
    assert (thin.low, thin.source, thin.from_type) == (55, TABLE, "pla")
    # Where the base has nothing, a trait type's few filaments still fill the gap.
    assert _values(placed[:1])["pla-cf", "bed"].from_type == "pla-cf"


def test_a_trait_type_takes_nothing_away_from_its_base() -> None:
    listed = {
        "pla": {
            "chamber": {"low": 20, "high": 30, "source": "https://example.com/pla"},
            ENCLOSURE: {"value": "recommended", "source": "https://example.com/pla"},
        },
        "pla-cf": {
            "chamber": {"none": True, "source": "https://example.com/cf"},
            ENCLOSURE: {"value": "not_needed", "source": "https://example.com/cf"},
        },
    }
    values = _values([], listed)
    assert (values["pla-cf", "chamber"].low, values["pla-cf", "chamber"].from_type) == (20, "pla")
    assert (values["pla-cf", ENCLOSURE].level, values["pla-cf", ENCLOSURE].from_type) == ("recommended", "pla")
    # A base with nothing needed lets the trait type's need stand.
    stricter = {"pla": {ENCLOSURE: {"value": "not_needed", "source": "https://example.com/pla"}}}
    stricter["pla-cf"] = {ENCLOSURE: {"value": "required", "source": "https://example.com/cf"}}
    assert _values([], stricter)["pla-cf", ENCLOSURE].level == "required"


def _value(low: float | None = None, *, source: str = CATALOG, count: int | None = 1, **rest: Any) -> TypeValue:
    fields: dict[str, Any] = {"url": None, "level": None} | rest
    return TypeValue("pla-cf", "bed", low, low, None, None, "pla-cf", source, count=count, **fields)


def test_resolve_keeps_a_well_founded_value_that_takes_nothing_away() -> None:
    thin, sure, base = _value(60), _value(60, count=OVERRIDE_FROM), _value(55, source=TABLE, count=None)
    assert _resolve(thin, base) is base
    assert _resolve(sure, base) is sure
    assert _resolve(_value(source=TABLE, count=None), base) is base
    assert _resolve(thin, None) is thin
    assert _resolve(None, base) is base
    assert _resolve(None, None) is None


def test_a_well_founded_value_overrides_unless_it_takes_away() -> None:
    sure, base = _value(60, count=OVERRIDE_FROM), _value(55, source=TABLE, count=None)
    assert _replaces(sure, base)
    assert not _replaces(_value(60), base)
    assert not _replaces(_value(source=TABLE, count=None), base)
    assert _replaces(_value(source=TABLE, count=None), _value())
    assert _replaces(_value(level="required", count=OVERRIDE_FROM), _value(level="not_needed"))
    assert _overrides(_value(60), None)
    assert not _overrides(None, base)
    assert not _overrides(None, None)
    assert _overrides(sure, base)
    assert not _overrides(_value(60), base)


def test_a_value_is_well_founded_from_the_table_or_enough_filaments() -> None:
    assert _well_founded(_value(1, source=TABLE, count=None))
    assert _well_founded(_value(1, url="https://example.com/cf"))
    assert _well_founded(_value(1, count=OVERRIDE_FROM))
    assert not _well_founded(_value(1, count=OVERRIDE_FROM - 1))


def test_a_value_is_empty_when_nothing_is_needed() -> None:
    assert _empty(_value())
    assert _empty(_value(level="not_needed"))
    assert not _empty(_value(level="recommended"))
    assert not _empty(_value(1))


def test_a_level_of_a_candidate_is_named_for_the_type() -> None:
    members = {"pla": [_filament("a", enclosure="required")]}
    found = _level_of(PLA_CF, PLA, members, {})
    assert found is not None
    assert (found.type_id, found.from_type, found.level, found.count) == ("pla-cf", "pla", "required", 1)
    assert _level_of(PLA_CF, PLA_CF, members, {}) is None


def test_a_range_the_table_gives_for_a_single_value_is_its_usual_range() -> None:
    placed = [(PLA, _filament("a", density=1.24)), (PLA, _filament("b", density=1.26))]
    listed = {
        "pla": {
            "density": {"low": 1.21, "high": 1.43, "source": "https://example.com/pla"},
            "drying_hours": {"low": 4, "high": 8, "source": "https://example.com/dry"},
        }
    }
    values = _values(placed, listed)
    density = values["pla", "density"]
    assert (density.low, density.high, density.usual_low, density.usual_high) == (1.25, 1.25, 1.21, 1.43)
    # A range narrower than the catalog's own only widens it.
    narrow = {"pla": {"density": {"low": 1.245, "high": 1.25, "source": "https://example.com/pla"}}}
    assert (
        _values(placed, narrow)["pla", "density"].usual_low,
        _values(placed, narrow)["pla", "density"].usual_high,
    ) == (1.24, 1.26)
    assert (density.source, density.url, density.count, density.from_type) == (
        CATALOG,
        "https://example.com/pla",
        2,
        "pla",
    )
    # With nothing in the catalog, the table's range is the default.
    drying = values["pla", "drying_hours"]
    assert (drying.low, drying.high, drying.source) == (4, 8, TABLE)
    # A trait type with none of its own takes its base's median, with the table's range.
    wood = values["pla-wood", "density"]
    assert (wood.low, wood.usual_high, wood.from_type, wood.source) == (1.25, 1.43, "pla", CATALOG)


def test_an_enclosure_is_the_level_most_of_the_types_filaments_give() -> None:
    placed = [
        (PLA, _filament("a", enclosure="not_needed")),
        (PLA, _filament("b", enclosure="not_needed")),
        (PLA, _filament("c", enclosure="recommended")),
        (PLA, _filament("d")),
        (PLA_CF, _filament("e", enclosure="recommended")),
        (PLA_CF, _filament("f", enclosure="required")),
        (PLA_CF, _filament("g", enclosure="required")),
        (PLA_CF, _filament("h", enclosure="recommended")),
    ]
    values = _values(placed)
    pla = values["pla", ENCLOSURE]
    assert (pla.level, pla.source, pla.count, pla.low, pla.usual_low) == ("not_needed", CATALOG, 3, None, None)
    # A tie takes the strictest; a type with none of its own takes its base's.
    assert values["pla-cf", ENCLOSURE].level == "required"
    # From fewer filaments, the base's stands.
    assert _values(placed[:-2])["pla-cf", ENCLOSURE].level == "not_needed"
    wood = values["pla-wood", ENCLOSURE]
    assert (wood.level, wood.from_type) == ("not_needed", "pla")


def test_the_tables_enclosure_wins_and_reaches_a_type_with_none_of_its_own() -> None:
    placed = [(PLA, _filament("a", enclosure="required")), (PLA_CF, _filament("b", enclosure="not_needed"))]
    listed = {"pla": {ENCLOSURE: {"value": "recommended", "source": "https://example.com/pla"}}}
    values = _values(placed, listed)
    pla = values["pla", ENCLOSURE]
    assert (pla.level, pla.source, pla.url, pla.count) == ("recommended", TABLE, "https://example.com/pla", None)
    # A trait type's filaments do not take away the base's need.
    assert values["pla-cf", ENCLOSURE].level == "recommended"
    assert (values["pla-wood", ENCLOSURE].level, values["pla-wood", ENCLOSURE].source) == ("recommended", TABLE)


def test_a_type_no_one_says_the_enclosure_of_has_none() -> None:
    assert ("pla", ENCLOSURE) not in _values([(PLA, _filament("a"))])


def test_enclosure_looks_at_the_type_then_its_base() -> None:
    members = {"pla": [_filament("a", enclosure="recommended"), _filament("b", enclosure="unknown")]}
    found = _enclosure(PLA_CF, PLA, members, {})
    assert found is not None
    assert (found.type_id, found.level, found.from_type, found.count) == ("pla-cf", "recommended", "pla", 1)
    assert _enclosure(PLA, None, {}, {}) is None
    listed = {"pla-cf": {ENCLOSURE: {"value": "required", "source": "https://example.com/cf"}}}
    table_found = _enclosure(PLA_CF, PLA, members, listed)
    assert table_found is not None
    assert (table_found.level, table_found.source, table_found.from_type) == ("required", TABLE, "pla-cf")


def test_type_values_lists_the_numbers_then_the_enclosures() -> None:
    placed = [(PLA, _filament("a", nozzle=Range(200, 220), enclosure="not_needed"))]
    found = type_values([PLA, PLA_CF], placed, {})
    assert [(v.type_id, v.property) for v in found] == [
        ("pla", "nozzle"),
        ("pla-cf", "nozzle"),
        ("pla", ENCLOSURE),
        ("pla-cf", ENCLOSURE),
    ]
    assert type_values([PLA], [], {}) == []


def test_a_level_is_looked_for_in_the_table_then_the_filaments() -> None:
    listed = {"pla": {ENCLOSURE: {"value": "recommended", "source": "https://example.com/pla"}}}
    found_in_table = _table_level(PLA, listed)
    assert found_in_table is not None
    assert (found_in_table[0], found_in_table[1].source, found_in_table[1].url) == (
        "recommended",
        TABLE,
        "https://example.com/pla",
    )
    assert _table_level(PLA_CF, listed) is None
    tied = {"pla": [_filament("a", enclosure="not_needed"), _filament("b", enclosure="required")]}
    found = _catalog_level(PLA, tied)
    assert found is not None
    assert (found[0], found[1].count, found[1].source) == ("required", 2, CATALOG)
    assert _catalog_level(PLA_CF, tied) is None


def test_a_trait_types_base_is_found_by_id() -> None:
    by_id = {"pla": PLA, "pla-cf": PLA_CF}
    assert _base_of(PLA_CF, by_id) == PLA
    assert _base_of(PLA, by_id) is None
