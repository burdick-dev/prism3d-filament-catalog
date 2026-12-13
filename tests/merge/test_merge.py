"""The catalog merged from the Open Filament Database, OpenPrintTag and makers' data sheets (ADR 0016),
from small copies of each: the cases Prism3D's merge was tested with."""

import json
from dataclasses import replace
from typing import Any

import pytest

from catalog.datasheets.record import DatasheetRecord
from catalog.feeds import ofdb as ofdb_feed
from catalog.feeds import openprinttag as tag_feed
from catalog.merge import ofdb
from catalog.merge.build import Merged, build
from catalog.merge.ids import History, Kept, id
from catalog.merge.model import Color, Filament
from catalog.sources import MAKER, OFDB, OPENPRINTTAG, attribution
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
    records: list[DatasheetRecord] | None = None,
    history: History | None = None,
) -> Merged:
    """The fixtures merged; ``True`` takes OpenPrintTag's fixture, ``None`` leaves it out. Each is
    checked at the edge first, as a collect run checks what it fetches."""
    tags = fixture("openprinttag") if openprinttag is True else openprinttag or None
    return build(
        ofdb_feed.decode(fixture("ofdb")),
        None if tags is None else tag_feed.decode(tags),
        sheets() if records is None else records,
        history,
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
    # OpenPrintTag has no RAL code for it, and no source read now has a Pantone code.
    assert (red.ral, red.pantone) == (None, None)
    assert "ral" not in red.sources
    assert "pantone" not in red.sources
    assert red.hex == "#C12E1F"
    assert red.transmission_distance == 1.6


def test_a_size_keeps_the_values_it_has_and_takes_the_ones_it_lacks() -> None:
    _, red = color(merged(), RED)
    spool = next(size for size in red.sizes if not size.refill)
    # OpenPrintTag has another GTIN; the Open Filament Database's stays.
    assert spool.barcode == "6975337030128"
    assert spool.sources["barcode"] == OFDB
    assert spool.sku == "10200"
    assert spool.sources["sku"] == OPENPRINTTAG


def test_an_incomplete_package_does_not_make_up_a_size_or_hide_a_complete_one() -> None:
    tag = acme_tags([("acme-pla-orange", "PLA Orange", "#ff8000ff")])
    tag["packages"] = [
        {"material": {"slug": "acme-pla-orange"}, "nominal_netto_full_weight": 500},
        {"material": {"slug": "acme-pla-orange"}, "filament_diameter": 2.85},
        {"material": {"slug": "acme-pla-orange"}, "nominal_netto_full_weight": 1000, "filament_diameter": 1.75},
    ]
    orange = only_color(brand(merged(tag, []), "acme"))
    assert [size.key() for size in orange.sizes] == [(1.75, False, 1000)]


def test_openprinttag_shore_a_hardness_keeps_its_scale() -> None:
    tag = acme_tags([("acme-tpu-orange", "TPU Orange", "#ff8000ff")])
    material = tag["materials"][0]
    material["type"] = "TPU"
    material["properties"]["hardness_shore_a"] = 95
    (tpu,) = brand(merged(tag, []), "acme")
    assert tpu.shore_hardness is not None
    assert (tpu.shore_hardness.scale, tpu.shore_hardness.value) == ("A", 95)
    assert tpu.sources["shore_hardness"] == OPENPRINTTAG


def test_a_color_the_open_filament_database_lacks_is_added_once_to_its_filament() -> None:
    found, cyan = color(merged(), CYAN)
    assert found.id == "bambu-pla-basic"
    assert cyan.name == "Cyan"
    assert cyan.origin == OPENPRINTTAG
    assert cyan.hex == "#0086D6"
    assert [shade.name for shade in found.colors] == ["Red", "Jade White", "Cyan", "Mint"]


def test_a_shorter_name_with_a_close_hex_is_the_same_color() -> None:
    # The second record calls "Bright Red" just "Red".
    tag = acme_tags([("acme-pla-bright-red", "PLA Bright Red", "#ff0000ff"), ("acme-pla-red", "PLA Red", "#ff0101ff")])
    catalog = merged(tag, [])
    red = only_color(brand(catalog, "acme"))
    assert red.name == "Bright Red"
    assert catalog.aliases[id("openprinttag:acme-pla-red")] == (red.id, OPENPRINTTAG)


def test_a_brand_only_another_source_has_is_added_with_its_filament() -> None:
    catalog = merged()
    assert [(found.brand.name, found.name) for found in brand(catalog, "polymaker")] == [("Polymaker", "PLA")]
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
    assert filament(catalog, "bambu-pla-basic").colors[3].id == "43928319-ff9d-56d8-8c09-826fa9f8f23e"


def test_a_color_that_names_no_product_joins_the_filament_its_name_fits_or_is_left_out() -> None:
    catalog = merged()
    assert any(shade.name == "Mint" for shade in filament(catalog, "bambu-pla-basic").colors)
    assert brand(catalog, "nameless") == []
    assert not any("Mystery" in shade.name for found in catalog.filaments for shade in found.colors)


def test_resin_is_left_out() -> None:
    catalog = merged()
    # Prism3D's merge of these fixtures, in its order: by brand, then name.
    assert [found.name for found in catalog.filaments] == ["PLA Basic", "PLA Silk+", "PLA", "PETG"]
    assert not any("Resin" in shade.name for f in catalog.filaments for shade in f.colors)
    assert len({found.brand.id for found in catalog.filaments}) == 3


def test_the_credit_names_every_source_the_data_came_from() -> None:
    credit = attribution(merged().used)
    assert credit.startswith("Catalog data from the Open Filament Database (SimplyPrint, MIT"), credit
    for name in ["makers' own technical data sheets", "OpenPrintTag"]:
        assert name in credit
    assert "SpoolmanDB" not in credit
    # A retired source is credited only while a row still names it.
    assert "FilamentColors.xyz" not in credit
    assert "FilamentColors.xyz (CC BY 4.0" in attribution({"filamentcolors"})
    alone = attribution(merged(None, []).used)
    assert "OpenPrintTag" not in alone
    assert "data sheets" not in alone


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


def with_elegoo_sky() -> dict[str, Any]:
    """The Open Filament Database's fixture with Elegoo's Sky Blue, which OpenPrintTag's ``SKY_TAG`` has."""
    ofdb: dict[str, Any] = fixture("ofdb")
    ofdb["brands"].append({"id": "brand-elegoo", "name": "Elegoo"})
    ofdb["filaments"].append({"id": "elegoo-pla", "name": "PLA", "brand_id": "brand-elegoo", "material": "PLA"})
    ofdb["variants"].append(
        {"id": "elegoo-sky", "filament_id": "elegoo-pla", "name": "Sky Blue", "color_hex": "#7EC8E3"}
    )
    return ofdb


def test_a_spool_saved_with_one_sources_id_keeps_its_color_once_a_winning_source_has_it() -> None:
    before = merged(SKY_TAG, [])
    saved = only_color(brand(before, "elegoo")).id

    after = build(ofdb_feed.decode(with_elegoo_sky()), tag_feed.decode(SKY_TAG), [])
    found, sky = color(after, saved)
    assert sky.name == "Sky Blue"
    assert sky.origin == OFDB
    assert len(found.colors) == 1
    assert after.aliases[saved] == ("elegoo-sky", OPENPRINTTAG)


def test_another_sources_record_cannot_take_an_id_a_color_already_has() -> None:
    # An OpenPrintTag record that carries the Open Filament Database's id for Red, but is another color.
    tag = acme_tags([("acme-pla-teal", "PLA Teal", "#008080ff")])
    tag["materials"][0]["uuid"] = RED
    catalog = merged(tag, [])
    found, red = color(catalog, RED)
    assert (found.brand.name, red.name) == ("Bambu Lab", "Red")
    # The other record keeps a color of its own, under the id its own key makes.
    teal = only_color(brand(catalog, "acme"))
    assert teal.name == "Teal"
    assert teal.id != RED
    assert len({shade.id for f in catalog.filaments for shade in f.colors}) == sum(
        len(f.colors) for f in catalog.filaments
    )


def one_tag(brand: str, slug: str, name: str, hex: str) -> dict[str, Any]:
    """One OpenPrintTag PLA material of ``brand``'s."""
    return {
        "brands": [{"slug": "maker", "name": brand}],
        "materials": [
            {
                "slug": slug,
                "brand": {"slug": "maker"},
                "name": name,
                "class": "FFF",
                "type": "PLA",
                "primary_color": {"color_rgba": hex},
                "properties": {},
            }
        ],
        "packages": [],
    }


def test_a_brand_named_with_3d_after_it_is_the_brand_named_without() -> None:
    catalog = merged(one_tag("Bambu Lab 3D", "bambu-3d-red", "PLA Basic Red", "#c22e1fff"), [])
    assert catalog.aliases[id("openprinttag:bambu-3d-red")] == (RED, OPENPRINTTAG)
    assert [brand.name for brand in catalog.brands if "bambu" in brand.name.lower()] == ["Bambu Lab"]


def test_a_brand_with_no_filaments_yet_takes_another_sources_filament_of_it() -> None:
    catalog = merged(one_tag("Idle Brand", "idle-grey", "PLA Grey", "#808080ff"), [])
    (idle,) = brand(catalog, "idle")
    assert idle.brand.id == "brand-idle"
    assert [found.id for found in catalog.brands if found.name == "Idle Brand"] == ["brand-idle"]


def test_a_brand_only_another_source_has_keeps_the_id_its_whole_name_makes() -> None:
    (acme,) = brand(merged(one_tag("Acme 3D", "acme-red", "PLA Red", "#ff0000ff"), []), "acme")
    assert acme.brand.id == id("brand:acme3d")
    assert acme.id == id("filament:acme3d:pla")


def test_esun_is_named_as_the_maker_names_itself() -> None:
    snapshot = fixture("ofdb")
    snapshot["brands"].append({"id": "brand-esun", "name": "eSUN 3D"})
    found = {brand.id: brand.name for brand in ofdb.brands(ofdb_feed.decode(snapshot))}
    assert found["brand-esun"] == "eSUN"


def test_a_hex_one_record_gives_lets_a_later_sources_near_name_match() -> None:
    # Acme's red is added without a hex; a second record of it gives one.
    tag = acme_tags(
        [
            ("acme-pla-red", "PLA Red", None),
            ("acme-pla-red-again", "PLA Red", "#ff0000ff"),
            ("acme-pla-bright-red", "PLA Bright Red", "#ff0001ff"),
        ]
    )
    catalog = merged(tag, [])
    red = only_color(brand(catalog, "acme"))
    assert red.hex == "#FF0000"
    assert red.sources["hex"] == OPENPRINTTAG
    assert catalog.aliases[id("openprinttag:acme-pla-bright-red")] == (red.id, OPENPRINTTAG)


def test_a_diameter_in_a_color_name_does_not_make_it_another_color() -> None:
    tag = acme_tags([("acme-pla-red", "PLA Red", "#ff0000ff"), ("acme-pla-red-175", "PLA Red 1.75mm", None)])
    catalog = merged(tag, [])
    red = only_color(brand(catalog, "acme"))
    assert catalog.aliases[id("openprinttag:acme-pla-red-175")] == (red.id, OPENPRINTTAG)


def test_a_number_in_a_color_name_that_only_looks_like_a_diameter_keeps_its_colors_apart() -> None:
    tag = acme_tags([("acme-pla-red-11", "PLA Red 11.75", None), ("acme-pla-red-1175", "PLA Red 1175", None)])
    (acme,) = brand(merged(tag, []), "acme")
    assert len(acme.colors) == 2


def test_a_multicolor_filament_lists_its_primary_color_first() -> None:
    tag = acme_tags([("acme-pla-dual", "PLA Dual", "#ff0000ff")])
    tag["materials"][0]["secondary_colors"] = [{"color_rgba": "#0000ffff"}]
    dual = only_color(brand(merged(tag, []), "acme"))
    assert dual.hex == "#FF0000"
    assert dual.hexes == ["#FF0000", "#0000FF"]


def test_a_filament_shows_its_colors_settings_and_where_to_buy_each_size() -> None:
    catalog = merged(None, [])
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
    catalog = build(ofdb_feed.decode(ofdb), None, sheets())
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
    assert len(catalog.filaments) == 4


@pytest.mark.parametrize(
    ("source", "count"),
    [(OFDB, 5), (OPENPRINTTAG, 4)],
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
    catalog = build(ofdb_feed.decode(fixture("ofdb")), tag_feed.decode(tag), [], teal_history())
    orange = only_color(brand(catalog, "acme"))
    assert orange.id == id("openprinttag:acme-pla-orange")
    assert catalog.moved == {REUSED: orange.id}
    assert REUSED not in catalog.aliases


def test_a_new_color_is_left_out_rather_than_taking_another_colors_id() -> None:
    tag = acme_tags([("acme-pla-orange", "PLA Orange", "#ff8000ff")])
    tag["materials"][0]["uuid"] = REUSED
    history = teal_history()
    with_fallback = merged(tag, [], history)
    fallback = only_color(brand(with_fallback, "acme")).id
    history.colors[fallback] = replace(history.colors[REUSED], id=fallback)
    with_generated_id = merged(tag, [], history)
    generated = only_color(brand(with_generated_id, "acme")).id
    assert generated not in {REUSED, fallback}
    history.colors[generated] = replace(history.colors[REUSED], id=generated)

    catalog = merged(tag, [], history)
    assert not any(filament.colors for filament in brand(catalog, "acme"))
    assert catalog.dropped == [REUSED]
    assert catalog.moved == {}
    assert not {REUSED, fallback, generated}.intersection(catalog.aliases)


def test_the_same_color_returning_keeps_its_id() -> None:
    tag = acme_tags([("acme-pla-teal", "PLA Teal", "#008282ff")])
    tag["materials"][0]["uuid"] = REUSED
    catalog = build(ofdb_feed.decode(fixture("ofdb")), tag_feed.decode(tag), [], teal_history())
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
    catalog = build(ofdb_feed.decode(fixture("ofdb")), tag_feed.decode(tag), [], teal_history())
    fallback = id("openprinttag:bambu-lab-pla-basic-jade-white")
    assert REUSED not in catalog.aliases
    assert catalog.aliases[fallback] == (JADE, OPENPRINTTAG)
    assert catalog.moved == {REUSED: fallback}


#: A color FilamentColors.xyz, since retired, added to a filament it made up: Bambu Lab "PLA".
PLACEHOLDER = id("filamentcolors:201")


def placeholder(name: str, material: str = "PLA", filament_origin: str = "filamentcolors") -> History:
    """catalog.db with one color a retired source gave, marked missing, on a filament ``filament_origin``
    gave."""
    kept = Kept(
        PLACEHOLDER,
        "fc-bambu-pla",
        "bambulab",
        frozenset({material.lower(), *name.lower().split()}),
        None,
        "filamentcolors",
        missing=True,
        name=name,
        material=material,
        filament_origin=filament_origin,
    )
    return History({PLACEHOLDER: kept}, {})


class TestARetiredSourcesMadeUpFilament:
    def test_gives_its_color_to_the_listed_color_of_the_same_name(self) -> None:
        catalog = merged(records=[], history=placeholder("JADE WHITE"))
        assert catalog.aliases[PLACEHOLDER] == (JADE, "filamentcolors")

    def test_keeps_a_color_no_listed_filament_has(self) -> None:
        catalog = merged(records=[], history=placeholder("Lava Gray"))
        assert PLACEHOLDER not in catalog.aliases

    def test_gives_a_color_several_filaments_have_to_the_one_of_its_material(self) -> None:
        tag = acme_tags([("acme-pla-red", "PLA Red", "#ff0000ff"), ("acme-petg-red", "PETG Red", "#ff0000ff")])
        tag["materials"][1]["type"] = "PETG"
        (petg,) = [found for found in brand(merged(tag, []), "acme") if found.material == "PETG"]
        history = placeholder("Red", "PETG")
        history.colors[PLACEHOLDER] = replace(history.colors[PLACEHOLDER], brand="acme")
        assert merged(tag, [], history).aliases[PLACEHOLDER] == (petg.colors[0].id, "filamentcolors")

    def test_keeps_a_color_several_filaments_have_when_none_is_of_its_material(self) -> None:
        tag = acme_tags([("acme-pla-red", "PLA Red", "#ff0000ff"), ("acme-petg-red", "PETG Red", "#ff0000ff")])
        tag["materials"][1]["type"] = "PETG"
        history = placeholder("Red", "ABS")
        history.colors[PLACEHOLDER] = replace(history.colors[PLACEHOLDER], brand="acme")
        assert PLACEHOLDER not in merged(tag, [], history).aliases

    def test_leaves_a_color_it_added_to_a_real_filament_as_it_is(self) -> None:
        catalog = merged(records=[], history=placeholder("Jade White", filament_origin=OFDB))
        assert PLACEHOLDER not in catalog.aliases
