"""Filament types (issue #49): placing a filament in one, and each type's defaults and usual ranges."""

from typing import Any

import pytest

from catalog.merge.filament_types import ORDER, TRAITS, Placement, Type, placement, type_id, type_name
from catalog.merge.filament_types.values import CATALOG, PROPERTIES, TABLE, table, type_values
from catalog.merge.model import Brand, Drying, Filament, Measurement, Range

PLACEMENT = Placement(
    {"PLA": ["CF", "HF", "Silk", "Matte", "Glow", "Additive"], "PETG": ["CF"], "TPU": []},
    {"rPLA": ("PLA", None), "Silk PLA": ("PLA", "Silk"), "PETG Carbon Fiber": ("PETG", "CF")},
    frozenset({"TPU / TPE"}),
)


def _place(material: str | None, *colors: list[str]) -> str | None:
    found = PLACEMENT.place(material, list(colors))
    return None if found is None else found.name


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


def test_a_material_name_gives_its_base_and_the_trait_it_says() -> None:
    assert _place("rPLA", ["matte"]) == "Matte PLA"
    assert _place("Silk PLA") == "Silk PLA"
    assert _place("PETG Carbon Fiber") == "PETG-CF"
    # A trait the colors share that comes first still wins over the name's.
    assert _place("Silk PLA", ["contains_carbon_fiber"]) == "PLA-CF"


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
    assert set(TRAITS.values()) == set(ORDER)
    ids = [t.id for t in listed.types()]
    assert len(ids) == len(set(ids))


def test_every_table_entry_names_a_type_a_property_and_its_source() -> None:
    ids = {t.id for t in placement().types()}
    names = {p.name for p in PROPERTIES}
    for type, entries in table().items():
        assert type in ids, type
        for property, entry in entries.items():
            assert property in names, (type, property)
            assert str(entry["source"]).startswith("https://"), (type, property)
            assert entry.get("none") or "value" in entry or "low" in entry or "high" in entry, (type, property)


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
    assert (value.low, value.high) == (200, 225)
    assert (value.source, value.from_type, value.count, value.url) == (CATALOG, "pla", 3, None)
    assert value.usual_low == 190
    assert value.usual_high == 230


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
    placed = [(PLA, _filament("a", bed=Range(55, 65))), (PLA_CF, _filament("b", bed=Range(60, 70)))]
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


def test_a_types_own_catalog_values_beat_its_bases_table() -> None:
    placed = [(PLA_CF, _filament("a", bed=Range(60, 70)))]
    listed = {"pla": {"bed": {"low": 55, "high": 60, "source": "https://example.com/pla"}}}
    bed = _values(placed, listed)["pla-cf", "bed"]
    assert (bed.low, bed.source, bed.from_type) == (60, CATALOG, "pla-cf")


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
