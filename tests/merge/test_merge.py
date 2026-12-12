"""The catalog merged from the Open Filament Database, OpenPrintTag, FilamentColors.xyz and makers' data
sheets (ADR 0016), from small copies of each: the cases Prism3D's merge was tested with."""

import json
from typing import Any

import pytest

from catalog.datasheets.record import DatasheetRecord
from catalog.feeds import filamentcolors as swatch_feed
from catalog.feeds import ofdb as ofdb_feed
from catalog.feeds import openprinttag as tag_feed
from catalog.merge.build import Merged, build
from catalog.merge.ids import History, Kept, id
from catalog.merge.model import Color, Filament
from catalog.sources import FILAMENTCOLORS, MAKER, OFDB, OPENPRINTTAG, attribution
from tests.helpers import FIXTURES

RED = "0f6c2f6e-0001-4000-8000-000000000001"
JADE = "0f6c2f6e-0001-4000-8000-000000000002"
PRUSA_ORANGE = "0f6c2f6e-0001-4000-8000-000000000005"
#: OpenPrintTag's own id for a Bambu Lab color the Open Filament Database lacks.
CYAN = "7a1d0c2e-0002-4000-8000-000000000002"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / "catalog" / f"{name}.json").read_text(encoding="utf-8"))


def sheets() -> list[DatasheetRecord]:
    records: list[DatasheetRecord] = fixture("datasheets")["records"]
    return records


def merged(
    openprinttag: dict[str, Any] | bool | None = True,
    filamentcolors: dict[str, Any] | bool | None = True,
    records: list[DatasheetRecord] | None = None,
) -> Merged:
    """The fixtures merged; ``True`` takes a source's fixture, ``None`` leaves it out. Each is
    checked at the edge first, as a collect run checks what it fetches."""
    tags = fixture("openprinttag") if openprinttag is True else openprinttag or None
    swatches = fixture("filamentcolors") if filamentcolors is True else filamentcolors or None
    return build(
        ofdb_feed.decode(fixture("ofdb")),
        None if tags is None else tag_feed.decode(tags),
        None if swatches is None else swatch_feed.decode(swatches),
        sheets() if records is None else records,
    )


def filament(catalog: Merged, id: str) -> Filament:
    return next(found for found in catalog.filaments if found.id == id)


def color(catalog: Merged, id: str) -> tuple[Filament, Color]:
    """A color by its own id or another source's id for it, as a spool finds it."""
    own = catalog.aliases.get(id, (id, ""))[0]
    return next((found, shade) for found in catalog.filaments for shade in found.colors if shade.id == own)


def brand(catalog: Merged, name: str) -> list[Filament]:
    return [found for found in catalog.filaments if name.lower() in found.brand.name.lower()]


def only_color(found: list[Filament]) -> Color:
    assert len(found) == 1, found
    assert len(found[0].colors) == 1, found[0].colors
    return found[0].colors[0]


def test_a_value_the_open_filament_database_has_wins_and_names_it() -> None:
    basic = filament(merged(records=[]), "bambu-pla-basic")
    # OpenPrintTag says 1.3 g/cm³ and 200–220 °C.
    assert basic.density == 1.26
    assert basic.sources["density"] == OFDB
    assert basic.nozzle is not None
    assert (basic.nozzle.min, basic.nozzle.max) == (190, 230)
    assert basic.origin == OFDB


def test_a_value_it_lacks_comes_from_the_next_source_that_has_it_and_names_that_one() -> None:
    catalog = merged()
    basic = filament(catalog, "bambu-pla-basic")
    assert basic.chamber is not None
    assert (basic.chamber.min, basic.chamber.max) == (15, 35)
    assert basic.sources["chamber"] == OPENPRINTTAG
    assert basic.shore_hardness is not None
    assert (basic.shore_hardness.scale, basic.shore_hardness.value) == ("D", 83)
    assert basic.diameter_tolerance == 0.02
    # Nobody has a fan speed for it.
    assert basic.fan is None
    assert "fan" not in basic.sources

    _, red = color(catalog, RED)
    assert red.lab == (45.1, 58.2, 41.7)
    assert red.sources["lab"] == OPENPRINTTAG
    assert red.traits == ["matte"]
    assert red.sources["traits"] == OPENPRINTTAG
    assert red.ral == "RAL 3020"
    assert red.pantone == "7626 C"
    assert red.sources["pantone"] == FILAMENTCOLORS
    # The catalog's own hex and transmission distance stay beside the measured ones.
    assert red.hex == "#C12E1F"
    assert red.transmission_distance == 1.6


def test_a_filamentcolors_swatch_is_linked_with_its_measurements_and_photos() -> None:
    _, red = color(merged(), RED)
    assert red.measured is not None
    assert red.measured.hex == "#C3301F"
    assert red.measured.transmission_distance == 1.4
    assert red.measured.front_photo == "https://filamentcolors.xyz/media/bambu-red-front.jpg"
    assert red.measured.url == "https://filamentcolors.xyz/swatch/101/"


def test_a_size_keeps_the_values_it_has_and_takes_the_ones_it_lacks() -> None:
    _, red = color(merged(), RED)
    spool = next(size for size in red.sizes if not size.refill)
    # OpenPrintTag has another GTIN; the Open Filament Database's stays.
    assert spool.barcode == "6975337030128"
    assert spool.sources["barcode"] == OFDB
    assert spool.sku == "10200"
    assert spool.sources["sku"] == OPENPRINTTAG


def test_a_color_the_open_filament_database_lacks_is_added_once_to_its_filament() -> None:
    found, cyan = color(merged(), CYAN)
    assert found.id == "bambu-pla-basic"
    assert cyan.name == "Cyan"
    assert cyan.origin == OPENPRINTTAG
    assert cyan.hex == "#0086D6"
    assert [shade.name for shade in found.colors] == ["Red", "Jade White", "Cyan", "Mint"]


def test_a_shorter_name_with_a_close_hex_is_the_same_color() -> None:
    found, orange = color(merged(), PRUSA_ORANGE)
    # FilamentColors.xyz calls "Prusa Orange" just "Orange".
    assert len(found.colors) == 1
    assert orange.pantone == "1585 C"
    assert orange.sources["pantone"] == FILAMENTCOLORS
    assert orange.measured is not None


def test_a_brand_only_another_source_has_is_added_with_its_filament() -> None:
    catalog = merged()
    assert [(found.brand.name, found.name) for found in brand(catalog, "polymaker")] == [("Polymaker", "PLA")]
    assert [(found.brand.name, found.name) for found in brand(catalog, "elegoo")] == [("Elegoo", "PLA")]
    polymaker = brand(catalog, "polymaker")[0]
    assert polymaker.origin == OPENPRINTTAG
    assert polymaker.brand.origin == OPENPRINTTAG
    assert polymaker.brand in catalog.brands
    charcoal = polymaker.colors[0]
    assert charcoal.name == "PolyTerra Charcoal"
    assert charcoal.ral == "RAL 7021"
    assert polymaker.drying is not None
    assert (polymaker.drying.temperature, polymaker.drying.hours) == (50, 8)
    # An added color keeps its id from one run to the next, so a spool stays linked to it.
    assert color(merged(), charcoal.id)[1].name == "PolyTerra Charcoal"


def test_ids_of_what_only_another_source_has_are_those_prism3d_gave() -> None:
    catalog = merged()
    polymaker = brand(catalog, "polymaker")[0]
    # UUIDv5s of the source's own key, exactly as Prism3D's merge made them from these fixtures, so
    # spools saved then still resolve.
    assert polymaker.id == "d21a7b92-1449-50cd-a5a5-6765c1c91bc9"
    assert polymaker.brand.id == "dec1d3b8-8039-58f8-b26d-fd2737915d32"
    assert polymaker.colors[0].id == "8332fb5a-5b94-5556-8d54-8d80180d4eeb"
    (elegoo,) = brand(catalog, "elegoo")
    assert (elegoo.id, elegoo.brand.id) == (
        "2b918e7f-a640-583d-a88a-1f3c4d01dd2d",
        "35548d60-534c-589c-b1fc-77fbde19daf2",
    )
    assert elegoo.colors[0].id == "348f8e56-321a-525a-bfd2-a7939099d900"
    assert filament(catalog, "bambu-pla-basic").colors[3].id == "43928319-ff9d-56d8-8c09-826fa9f8f23e"


def test_a_color_that_names_no_product_joins_the_filament_its_name_fits_or_is_left_out() -> None:
    catalog = merged()
    assert any(shade.name == "Mint" for shade in filament(catalog, "bambu-pla-basic").colors)
    assert brand(catalog, "nameless") == []
    assert not any("Mystery" in shade.name for found in catalog.filaments for shade in found.colors)


def test_resin_and_unpublished_swatches_are_left_out() -> None:
    catalog = merged()
    # Prism3D's merge of these fixtures, in its order: by brand, then name.
    assert [found.name for found in catalog.filaments] == ["PLA Basic", "PLA Silk+", "PLA", "PLA", "PETG"]
    assert not any("Resin" in shade.name or "Pink" in shade.name for f in catalog.filaments for shade in f.colors)
    assert len(catalog.filaments) == 5
    assert len({found.brand.id for found in catalog.filaments}) == 4


def test_the_credit_names_every_source_the_data_came_from() -> None:
    credit = attribution(merged().used)
    assert credit.startswith("Catalog data from the Open Filament Database (SimplyPrint, MIT"), credit
    for name in ["makers' own technical data sheets", "OpenPrintTag", "FilamentColors.xyz (CC BY 4.0"]:
        assert name in credit
    assert "SpoolmanDB" not in credit
    alone = attribution(merged(None, None, []).used)
    assert "OpenPrintTag" not in alone
    assert "data sheets" not in alone


ACME_SKY_SWATCH = {
    "swatches": [
        {
            "id": 103,
            "manufacturer": {"name": "Elegoo"},
            "color_name": "Sky Blue",
            "filament_type": {"name": "PLA"},
            "hex_color": "7EC8E3",
            "td": 3.1,
            "published": True,
        }
    ]
}

SKY_TAG = {
    "brands": [{"slug": "elegoo", "name": "Elegoo"}],
    "materials": [
        {
            "uuid": "7a1d0c2e-0003-4000-8000-000000000001",
            "slug": "elegoo-pla-sky-blue",
            "brand": {"slug": "elegoo"},
            "name": "PLA Sky Blue",
            "class": "FFF",
            "type": "PLA",
            "primary_color": {"color_rgba": "#7ec8e4ff"},
            "properties": {},
        }
    ],
    "packages": [],
}


def acme_tags(materials: list[tuple[str, str, str | None]]) -> dict[str, Any]:
    """OpenPrintTag materials of Acme's, each ``(slug, name, hex)``."""
    return {
        "brands": [{"slug": "acme", "name": "Acme"}],
        "materials": [
            {
                "slug": slug,
                "brand": {"slug": "acme"},
                "name": name,
                "class": "FFF",
                "type": "PLA",
                **({"primary_color": {"color_rgba": hex}} if hex else {}),
                "properties": {},
            }
            for slug, name, hex in materials
        ],
        "packages": [],
    }


def acme_swatch(id: int, name: str, hex: str | None, td: float) -> dict[str, Any]:
    swatch: dict[str, Any] = {
        "id": id,
        "manufacturer": {"name": "Acme"},
        "color_name": name,
        "filament_type": {"name": "PLA"},
        "td": td,
        "published": True,
    }
    if hex:
        swatch["hex_color"] = hex
    return {"swatches": [swatch]}


def test_a_spool_saved_with_one_sources_id_keeps_its_color_once_a_winning_source_has_it() -> None:
    before = merged(None, ACME_SKY_SWATCH, [])
    saved = only_color(brand(before, "elegoo")).id

    after = merged(SKY_TAG, ACME_SKY_SWATCH, [])
    found, sky = color(after, saved)
    assert sky.name == "Sky Blue"
    assert sky.origin == OPENPRINTTAG
    assert sky.measured is not None
    assert sky.measured.transmission_distance == 3.1
    assert len(found.colors) == 1
    assert after.aliases[saved] == (sky.id, FILAMENTCOLORS)


def test_another_sources_record_cannot_take_an_id_a_color_already_has() -> None:
    # An OpenPrintTag record that carries the Open Filament Database's id for Red, but is another color.
    tag = acme_tags([("acme-pla-teal", "PLA Teal", "#008080ff")])
    tag["materials"][0]["uuid"] = RED
    catalog = merged(tag, None, [])
    found, red = color(catalog, RED)
    assert (found.brand.name, red.name) == ("Bambu Lab", "Red")
    # The other record keeps a color of its own, under the id its own key makes.
    teal = only_color(brand(catalog, "acme"))
    assert teal.name == "Teal"
    assert teal.id != RED
    assert len({shade.id for f in catalog.filaments for shade in f.colors}) == sum(
        len(f.colors) for f in catalog.filaments
    )


def test_a_hex_one_record_gives_lets_a_later_sources_near_name_match() -> None:
    # Acme's red is added without a hex; a second record of it gives one.
    tag = acme_tags([("acme-pla-red", "PLA Red", None), ("acme-pla-red-again", "PLA Red", "#ff0000ff")])
    catalog = merged(tag, acme_swatch(7, "Bright Red", "FF0001", 2.0), [])
    red = only_color(brand(catalog, "acme"))
    assert red.hex == "#FF0000"
    assert red.sources["hex"] == OPENPRINTTAG
    assert red.measured is not None


def test_a_diameter_in_a_color_name_does_not_make_it_another_color() -> None:
    tag = acme_tags([("acme-pla-red", "PLA Red", "#ff0000ff")])
    catalog = merged(tag, acme_swatch(8, "Red 1.75mm", None, 1.2), [])
    red = only_color(brand(catalog, "acme"))
    assert red.measured is not None
    assert red.measured.transmission_distance == 1.2


def test_a_number_in_a_color_name_that_only_looks_like_a_diameter_keeps_its_colors_apart() -> None:
    tag = acme_tags([("acme-pla-red-11", "PLA Red 11.75", None), ("acme-pla-red-1175", "PLA Red 1175", None)])
    (acme,) = brand(merged(tag, None, []), "acme")
    assert len(acme.colors) == 2


def test_a_multicolor_filament_lists_its_primary_color_first() -> None:
    tag = acme_tags([("acme-pla-dual", "PLA Dual", "#ff0000ff")])
    tag["materials"][0]["secondary_colors"] = [{"color_rgba": "#0000ffff"}]
    dual = only_color(brand(merged(tag, None, []), "acme"))
    assert dual.hex == "#FF0000"
    assert dual.hexes == ["#FF0000", "#0000FF"]


def test_a_filament_shows_its_colors_settings_and_where_to_buy_each_size() -> None:
    catalog = merged(None, None, [])
    basic = filament(catalog, "bambu-pla-basic")
    assert basic.data_sheet_url == "https://example.test/pla-basic.pdf"
    red, jade = basic.colors[0], basic.colors[1]
    assert (red.name, red.hex, red.transmission_distance) == ("Red", "#C12E1F", 1.6)
    assert red.traits == []
    assert red.hexes == []
    assert basic.diameters() == [1.75, 2.85]
    # A refill is one whether the snapshot marks it the older way or by its container.
    assert [(s.weight, s.diameter, s.refill) for s in jade.sizes] == [
        (1000, 1.75, False),
        (1000, 1.75, True),
        (1000, 2.85, False),
    ]
    # The barcode is the GTIN, or the older EAN when there is no GTIN.
    assert red.sizes[0].barcode == "6975337030128"
    assert jade.sizes[0].barcode == "6975337030135"
    assert jade.sizes[1].barcode is None
    # Each color links to its own page at each store; a link to a store the snapshot lacks is left out.
    assert [(link.store, link.url) for link in jade.sizes[0].stores] == [
        ("Bambu Lab Store", "https://example.test/bambu/jade"),
        ("Other Shop", "https://example.test/other/jade"),
    ]
    assert [(link.store, link.url) for link in red.sizes[0].stores] == [
        ("Bambu Lab Store", "https://example.test/bambu/red")
    ]
    assert red.sizes[0].empty_spool_weight == 250
    assert red.sizes[1].refill

    silk = filament(catalog, "bambu-pla-silk")
    dual = silk.colors[1]
    assert dual.hexes == ["#2850E0", "#8E3FC8"]
    assert dual.traits == ["coextruded", "silk"]
    assert dual.discontinued
    assert silk.discontinued
    # A filament whose brand the snapshot lacks could not be shown.
    assert not any(found.id == "orphan" for found in catalog.filaments)
    # Every brand the snapshot lists is kept, whether or not it has filaments.
    assert "brand-idle" in {listed.id for listed in catalog.brands}


def petg(catalog: Merged) -> Filament:
    return filament(catalog, "prusa-petg")


def test_a_makers_sheet_wins_a_value_the_open_filament_database_has() -> None:
    sheet = petg(merged())
    # The Open Filament Database says 1.27 g/cm³, 240–260 °C and links its own copy of a sheet.
    assert sheet.density == 1.28
    assert sheet.sources["density"] == MAKER
    assert sheet.nozzle is not None
    assert (sheet.nozzle.min, sheet.nozzle.max) == (230, 250)
    assert sheet.sources["nozzle"] == MAKER
    assert sheet.data_sheet_url == "https://example.test/maker/prusament-petg-tds.pdf"


def test_a_sheet_lands_on_the_filament_kept_when_the_database_lists_its_id_twice() -> None:
    ofdb = fixture("ofdb")
    # A second entry with PETG's id, listed after it, whose name sorts after it.
    ofdb["filaments"].append({**ofdb["filaments"][0], "name": "Tough PETG"})
    assert ofdb["filaments"][0]["id"] == "prusa-petg"
    catalog = build(ofdb_feed.decode(ofdb), None, None, sheets())
    (kept,) = [found for found in catalog.filaments if found.id == "prusa-petg"]
    assert kept.name == "PETG"
    assert kept.density == 1.28
    assert kept.sources["density"] == MAKER


def test_a_sheet_fills_values_no_open_source_has() -> None:
    sheet = petg(merged())
    assert sheet.print_speed is not None
    assert (sheet.print_speed.min, sheet.print_speed.max) == (None, 200)
    assert sheet.drying is not None
    assert (sheet.drying.temperature, sheet.drying.hours) == (65, 4)
    assert sheet.min_nozzle == 0.25
    assert sheet.sources["fan"] == MAKER


def test_a_value_the_sheet_leaves_out_keeps_its_source() -> None:
    sheet = petg(merged())
    assert sheet.bed is not None
    assert (sheet.bed.min, sheet.bed.max) == (70, 90)
    assert sheet.sources["bed"] == OFDB


def test_results_are_taken_one_property_and_direction_at_a_time() -> None:
    sheet = petg(merged())
    # The sheet's tensile strength replaces the Open Filament Database's; its Vicat stays, after the
    # sheet's own results.
    assert [(r.property, r.direction, r.value, r.source) for r in sheet.datasheet] == [
        ("tensile_strength", "XY", 50, MAKER),
        ("heat_deflection_045", None, 74, MAKER),
        ("vicat_softening", None, 85, OFDB),
        ("melt_flow_rate", None, 20, OFDB),
    ]
    assert sheet.datasheet[0].plus_minus == 1.5
    assert sheet.datasheet[0].standard == "ISO 527"
    assert sheet.sources["datasheet"] == MAKER


def test_without_a_sheet_every_value_is_the_open_sources() -> None:
    catalog = merged(records=[])
    open_only = petg(catalog)
    assert open_only.density == 1.27
    assert open_only.sources["density"] == OFDB
    assert len(open_only.datasheet) == 3
    assert all(result.source == OFDB for result in open_only.datasheet)
    assert MAKER not in catalog.used


def test_only_results_from_printed_test_pieces_are_kept() -> None:
    # Flexural strength was measured on molded bars and impact strength does not say; melt flow is the
    # plastic's own and needs no printed piece.
    assert [r.property for r in petg(merged(records=[])).datasheet] == [
        "tensile_strength",
        "vicat_softening",
        "melt_flow_rate",
    ]


def test_a_record_for_a_filament_the_catalog_lacks_is_left_out_and_reported() -> None:
    catalog = merged()
    assert catalog.strays == ["no-such-filament"]
    assert not any(found.id == "no-such-filament" for found in catalog.filaments)
    assert len(catalog.filaments) == 5


@pytest.mark.parametrize(
    ("source", "count"),
    [(OFDB, 5), (OPENPRINTTAG, 4), (FILAMENTCOLORS, 3)],
)
def test_each_source_lists_the_colors_it_gave(source: str, count: int) -> None:
    # Its own colors and its ids for colors another source has.
    assert len(merged().listed(source)) == count


def teal_history() -> History:
    """catalog.db after a run in which OpenPrintTag gave ``REUSED`` to Acme's PLA Teal, since dropped."""
    teal = Kept(REUSED, "acme-pla", "acme", frozenset({"pla", "teal"}), "#008080", OPENPRINTTAG, missing=True)
    return History({REUSED: teal}, {})


#: An OpenPrintTag UUID it gave one color, then another.
REUSED = "7a1d0c2e-0009-4000-8000-000000000001"


def test_an_id_that_named_another_color_before_is_not_given_to_a_new_one() -> None:
    tag = acme_tags([("acme-pla-orange", "PLA Orange", "#ff8000ff")])
    tag["materials"][0]["uuid"] = REUSED
    catalog = build(ofdb_feed.decode(fixture("ofdb")), tag_feed.decode(tag), None, [], teal_history())
    orange = only_color(brand(catalog, "acme"))
    assert orange.id == id("openprinttag:acme-pla-orange")
    assert catalog.moved == {REUSED: orange.id}
    assert REUSED not in catalog.aliases


def test_the_same_color_returning_keeps_its_id() -> None:
    tag = acme_tags([("acme-pla-teal", "PLA Teal", "#008282ff")])
    tag["materials"][0]["uuid"] = REUSED
    catalog = build(ofdb_feed.decode(fixture("ofdb")), tag_feed.decode(tag), None, [], teal_history())
    assert only_color(brand(catalog, "acme")).id == REUSED
    assert catalog.moved == {}


def test_an_alias_that_named_another_color_before_gives_way_to_its_sources_own_key() -> None:
    # OpenPrintTag's record of Bambu Lab's Jade White, under the UUID it once gave Acme's Teal.
    tag = {
        "brands": [{"slug": "bambu-lab", "name": "Bambu Lab"}],
        "materials": [
            {
                "uuid": REUSED,
                "slug": "bambu-lab-pla-basic-jade-white",
                "brand": {"slug": "bambu-lab"},
                "name": "PLA Basic Jade White",
                "class": "FFF",
                "type": "PLA",
                "primary_color": {"color_rgba": "#ffffffff"},
                "properties": {},
            }
        ],
        "packages": [],
    }
    catalog = build(ofdb_feed.decode(fixture("ofdb")), tag_feed.decode(tag), None, [], teal_history())
    fallback = id("openprinttag:bambu-lab-pla-basic-jade-white")
    assert REUSED not in catalog.aliases
    assert catalog.aliases[fallback] == (JADE, OPENPRINTTAG)
    assert catalog.moved == {REUSED: fallback}
