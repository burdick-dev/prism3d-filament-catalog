from catalog.feeds import openprinttag as tag_feed
from catalog.merge.offers import (
    _brand_names,
    _hexes,
    _packages_by_material,
    _shade,
    _sizes,
    _tolerance,
    openprinttag_offers,
)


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


def test_a_brand_is_named_by_its_slug_where_it_has_no_name() -> None:
    database: tag_feed.Snapshot = {"brands": [{"slug": "acme", "name": "Acme"}, {"slug": "bare"}], "materials": []}
    assert _brand_names(database) == {"acme": "Acme", "bare": "bare"}
    assert _brand_names({"materials": []}) == {}


def test_packages_are_grouped_by_their_materials_slug_and_one_with_no_material_is_left_out() -> None:
    first, second, other = (
        package(material={"slug": "pla"}),
        package(material={"slug": "pla"}),
        package(material={"slug": "abs"}),
    )
    database: tag_feed.Snapshot = {"materials": [], "packages": [first, other, package(), package(material={}), second]}
    assert _packages_by_material(database) == {"pla": [first, second], "abs": [other]}
    assert _packages_by_material({"materials": []}) == {}


def test_the_tolerance_is_the_first_a_package_gives_as_a_number() -> None:
    assert _tolerance([]) is None
    assert _tolerance([package(filament_diameter_tolerance=True), package(filament_diameter_tolerance="0.1")]) is None
    assert (
        _tolerance([package(), package(filament_diameter_tolerance=0.03), package(filament_diameter_tolerance=0.05)])
        == 0.03
    )


def test_a_shade_is_the_other_colors_the_lab_when_it_has_three_numbers_the_ral_and_the_tags() -> None:
    material: tag_feed.Material = {
        "slug": "m",
        "brand": {"slug": "b"},
        "secondary_colors": [{"color_rgba": "#00ff00ff"}],
        "tags": ["glow"],
    }
    shade = _shade(material, {"color_lab": [1, 2, 3], "color_ral": "RAL 3020"}, "#ff0000")
    assert (shade.hexes, shade.lab, shade.ral, shade.traits) == (
        ["#ff0000", "#00FF00"],
        (1, 2, 3),
        "RAL 3020",
        ["glow"],
    )
    bare = _shade({"slug": "m", "brand": {"slug": "b"}}, {"color_lab": [1, 2]}, None)
    assert (bare.hexes, bare.lab, bare.ral, bare.traits) == ([], None, None, [])
