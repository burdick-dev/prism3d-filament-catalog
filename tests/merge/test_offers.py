from catalog.feeds import openprinttag as tag_feed
from catalog.merge.offers import _hexes, _sizes, openprinttag_offers


def package(**fields: object) -> tag_feed.Package:
    return fields  # type: ignore[return-value]


def test_a_package_with_a_weight_and_a_diameter_is_a_size_sold_under_its_codes() -> None:
    (size,) = _sizes(
        [package(nominal_netto_full_weight=1000, filament_diameter=1.75, gtin=123, brand_specific_id="X1")]
    )
    assert (size.weight, size.diameter, size.refill) == (1000, 1.75, False)
    assert (size.barcode, size.sku) == ("123", "X1")


def test_a_package_without_a_weight_or_a_diameter_or_with_a_boolean_for_one_is_no_size() -> None:
    assert _sizes([package(filament_diameter=1.75), package(nominal_netto_full_weight=1000)]) == []
    assert _sizes([package(nominal_netto_full_weight=True, filament_diameter=1.75)]) == []


def test_a_multicolor_filament_lists_the_primary_first_and_a_single_color_none() -> None:
    secondary: list[tag_feed.Color] = [{"color_rgba": "#00ff00ff"}, {"color_rgba": None}, {"color_rgba": "#0000ffff"}]
    assert _hexes("#ff0000", secondary) == ["#ff0000", "#00FF00", "#0000FF"]
    assert _hexes("#ff0000", []) == []
    assert _hexes(None, secondary) == ["#00FF00", "#0000FF"]


def test_only_fff_materials_are_offered_each_with_the_first_tolerance_its_packages_give() -> None:
    database: tag_feed.Snapshot = {
        "brands": [{"slug": "acme", "name": "Acme"}],
        "materials": [
            {"slug": "pla", "class": "FFF", "type": "PLA", "name": "Red", "brand": {"slug": "acme"}},
            {"slug": "resin", "class": "SLA", "type": "Resin", "name": "Clear", "brand": {"slug": "acme"}},
        ],
        "packages": [
            package(material={"slug": "pla"}, nominal_netto_full_weight=750, filament_diameter=1.75),
            package(
                material={"slug": "pla"},
                nominal_netto_full_weight=1000,
                filament_diameter=1.75,
                filament_diameter_tolerance=0.02,
            ),
        ],
    }
    (offer,) = openprinttag_offers(database)
    assert (offer.brand, offer.material, offer.name) == ("Acme", "PLA", "Red")
    assert offer.filament.diameter_tolerance == 0.02
    assert [size.weight for size in offer.sizes] == [750, 1000]
