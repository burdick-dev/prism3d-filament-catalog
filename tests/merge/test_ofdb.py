from typing import Any

import pytest

from catalog.datasheets.record import MATERIAL_PROPERTIES
from catalog.feeds import ofdb as feed
from catalog.merge.model import Spool, StoreLink
from catalog.merge.ofdb import _links_by_size, _spool_of, brands, filaments, made, property_of
from catalog.sources import OFDB


def snapshot(**fields: Any) -> feed.Snapshot:
    return fields  # type: ignore[return-value]


def test_a_brand_is_shown_by_the_name_the_maker_gives_itself_and_by_its_id_when_it_has_none() -> None:
    found = brands(snapshot(brands=[{"id": "e", "name": "Esun"}, {"id": "a", "name": "Acme"}, {"id": "n"}]))
    assert [(brand.id, brand.name, brand.origin) for brand in found] == [
        ("e", "eSUN", OFDB),
        ("a", "Acme", OFDB),
        ("n", "n", OFDB),
    ]


def test_a_size_has_the_links_of_the_stores_the_snapshot_lists_and_none_of_the_others() -> None:
    links = _links_by_size(
        snapshot(
            stores=[{"id": "s1", "name": "Shop"}],
            purchase_links=[
                {"size_id": "z", "store_id": "s1", "url": "https://shop/z"},
                {"size_id": "z", "store_id": "unknown", "url": "https://elsewhere/z"},
                {"size_id": "y", "store_id": None, "url": "https://nowhere/y"},
            ],
        )
    )
    assert links == {"z": [StoreLink("Shop", "https://shop/z")]}


def test_a_spool_needs_all_three_of_its_measurements() -> None:
    whole: Any = {
        "id": "s",
        "container_outer_diameter": 200,
        "container_width": 60,
        "container_hole_diameter": 52,
    }
    assert _spool_of(whole) == Spool(200, 60, 52)
    without_width: Any = {**whole, "container_width": None}
    assert _spool_of(without_width) is None
    assert _spool_of({"id": "s"}) is None


def test_a_result_is_labelled_with_how_its_pieces_were_made_unless_a_property_of_the_plastic_itself() -> None:
    def result(property: str, process: str | None, conditioning: str | None = None) -> feed.Result:
        specimen = {"process": process, "conditioning": conditioning}
        found: Any = {"property": property, "value": 1.0, "unit": "x", "specimen": specimen}
        return found  # type: ignore[no-any-return]

    assert made(result("tensile_strength", "printed")) == "printed"
    assert made(result("tensile_strength", "injection_moulded")) == "moulded"
    assert made(result("tensile_strength", None)) is None
    assert made(result("tensile_strength", None, "annealed and dried at 80 °C for 12 h")) == "annealed"
    assert made(result("tensile_strength", "printed", "not annealed")) == "printed"
    for unannealed in ["non-annealed", "unannealed", "no annealing", "without annealing", "Un-annealed"]:
        assert made(result("tensile_strength", "printed", unannealed)) == "printed"
    assert all(made(result(name, "injection_moulded")) is None for name in MATERIAL_PROPERTIES)


@pytest.mark.parametrize(
    ("given", "quote", "name"),
    [
        ("yield_strength", "Tensile Strength @ Yield ISO 527 MPa 45", "tensile_strength_yield"),
        ("impact_strength", "IZOD Impact Strength GB/T 1843 29 kJ/m2", "izod_impact_strength"),
        ("impact_strength_notched", "Notched Izod Impact D256 16 J/m", "izod_impact_strength_notched"),
        # A Charpy row with an Izod standard, as Eryone's sheets print it, is read as Charpy.
        ("impact_strength", "CharpyImpactstrenght 2.75J GB/T1843 kJ/m2 14.3", "impact_strength"),
        ("impact_strength_notched", None, "impact_strength_notched"),
        ("tensile_strength", "Tensile Strength ISO 527 MPa 45", "tensile_strength"),
    ],
)
def test_a_result_has_the_name_our_readers_give_its_property(given: str, quote: str | None, name: str) -> None:
    result: Any = {"property": given, "value": 1.0, "unit": "x", "source_quote": quote}
    assert property_of(result) == name


def test_a_filament_whose_brand_the_snapshot_lacks_is_left_out_and_each_has_its_colors_and_sizes() -> None:
    found = filaments(
        snapshot(
            brands=[{"id": "b", "name": "Acme"}],
            filaments=[
                {"id": "f1", "brand_id": "b", "name": "PLA", "material": "PLA"},
                {"id": "f2", "brand_id": "missing", "name": "ABS", "material": "ABS"},
                {"id": "f3", "brand_id": None, "name": "PETG", "material": "PETG"},
            ],
            variants=[{"id": "v1", "filament_id": "f1", "name": "Red"}],
            sizes=[{"id": "z1", "variant_id": "v1", "filament_weight": 1000, "diameter": 1.75}],
        )
    )
    assert [filament.id for filament in found] == ["f1"]
    (color,) = found[0].colors
    assert (color.id, color.name) == ("v1", "Red")
    assert [(size.weight, size.diameter, size.refill) for size in color.sizes] == [(1000, 1.75, False)]
