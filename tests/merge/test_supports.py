"""Breakaway supports listed by the material they support (catalog.merge.supports), and kept apart
from the filaments they support when sources are merged."""

from typing import Any

import pytest

from catalog.feeds import ofdb as ofdb_feed
from catalog.feeds import openprinttag as tag_feed
from catalog.merge.build import Merged, build
from catalog.merge.ids import id
from catalog.merge.model import Filament
from catalog.merge.supports import _of_product, holds, is_support, kin, material_of, named_support, product_of
from catalog.sources import OFDB, OPENPRINTTAG
from tests.merge.test_merge import fixture


@pytest.mark.parametrize(
    ("name", "material", "listed"),
    [
        # The Open Filament Database calls every one of these PVA; OpenPrintTag "Support".
        ("Support for PLA", "PVA", "PLA-S"),
        ("Support for PLA/PETG", "PVA", "PLA-S"),
        ("Support for ABS", "PVA", "ABS-S"),
        ("Support for PA/PET", "PVA", "PA-S"),
        ("Support for PA/PET Green", "Support", "PA-S"),
        ("PolySupport™ for PLA Pearl White", "Support", "PLA-S"),
        ("PVA PolySupport for PA12", "PVA", "PA12-S"),
        ("Breakaway Support for PLA", "PLA", "PLA-S"),
        ("Support for nylon", "Support", "PA-S"),
        # Named for no material: the material its sources give.
        ("Industrial PET Support Natural - RFID", "PET", "PET-S"),
        ("PA12 S-White Support", "PA12", "PA12-S"),
        # Soluble supports and HIPS are materials of their own.
        ("Atlas Support Red", "PVA", "PVA"),
        ("PROTEOS Breakaway Support", "HIPS", "HIPS"),
        ("Stützmaterial PSflex", "HIPS", "HIPS"),
        ("Support for HIPS", "Support", "Support"),
        ("Breakaway Support for PVA", "PVA", "PVA"),
        # Named for no material, but one its maker says it is for.
        ("ThermaX HTS1 Natural", "Support", "PEI-S"),
        ("THERMAX HTS2", "Support", "PEI-S"),
        ("ThermaX MTS1 Black", "Support", "PC-S"),
        # Neither a material nor a support named: as given.
        ("Acme XS1 Natural", "Support", "Support"),
        ("Support for everything", "Support", "Support"),
        # No support, or one already listed by its code.
        ("PLA Basic", "PLA", "PLA"),
        ("TPU for AMS", "TPU", "TPU"),
        ("Support for PLA", "PLA-S", "PLA-S"),
    ],
)
def test_a_support_is_listed_by_the_material_it_supports(name: str, material: str, listed: str) -> None:
    assert material_of(name, material) == listed


def test_only_a_support_of_the_same_code_holds_a_supports_colors() -> None:
    assert is_support("PLA-S")
    assert not is_support("PLA")
    assert not is_support("-S")
    assert kin("PLA-S", "PLA-S")
    assert not kin("PLA-S", "PA-S")
    assert not kin("PLA", "PLA-S")
    assert not kin("PLA-S", "PLA")
    assert kin("PLA", "PETG")


def _acme() -> dict[str, Any]:
    """The Open Filament Database's fixture with Acme's PLA and its PLA support, which it calls PVA,
    both white, and a PA12 support whose name has a word the other source's lacks."""
    ofdb: dict[str, Any] = fixture("ofdb")
    ofdb["brands"].append({"id": "brand-acme", "name": "Acme"})
    for key, name in [("acme-pla", "PLA"), ("acme-support", "Support for PLA"), ("acme-pa12", "PVA Support for PA12")]:
        ofdb["filaments"].append(
            {"id": key, "name": name, "brand_id": "brand-acme", "material": "PVA" if "Support" in name else "PLA"}
        )
        ofdb["variants"].append({"id": f"{key}-white", "filament_id": key, "name": "White", "color_hex": "#FFFFFF"})
    return ofdb


def _tag(slug: str, name: str, kind: dict[str, str], hex: str) -> dict[str, Any]:
    return {
        "slug": slug,
        "brand": {"slug": "acme"},
        "name": name,
        "class": "FFF",
        **kind,
        "primary_color": {"color_rgba": hex},
        "properties": {},
    }


def _merged(*materials: dict[str, Any]) -> Merged:
    tags = {"brands": [{"slug": "acme", "name": "Acme"}], "materials": list(materials), "packages": []}
    return build(ofdb_feed.decode(_acme()), tag_feed.decode(tags), [])


def _acme_filament(catalog: Merged, name: str) -> Filament:
    return next(found for found in catalog.filaments if found.brand.name == "Acme" and found.name == name)


def test_the_open_filament_databases_supports_are_listed_by_what_they_support() -> None:
    catalog = _merged()
    assert _acme_filament(catalog, "Support for PLA").material == "PLA-S"
    assert _acme_filament(catalog, "Support for PLA").type_id == "pla-support"
    assert _acme_filament(catalog, "PVA Support for PA12").material == "PA12-S"
    assert _acme_filament(catalog, "PLA").material == "PLA"


def test_a_supports_color_joins_its_support_and_not_the_filament_it_supports() -> None:
    catalog = _merged(
        _tag("acme-support-white", "Support for PLA White", {"abbreviation": "Support"}, "#FAFAFAff"),
        _tag("acme-support-pa12", "Support for PA12 Grey", {"abbreviation": "Support"}, "#808080ff"),
        _tag("acme-pla-white", "PLA White", {"type": "PLA"}, "#FAFAFAff"),
    )
    acme = [found for found in catalog.filaments if found.brand.name == "Acme"]
    assert sorted(found.name for found in acme) == ["PLA", "PVA Support for PA12", "Support for PLA"]
    support = _acme_filament(catalog, "Support for PLA")
    # OpenPrintTag's white is the support's own white, under its id, and not the PLA's white.
    assert [color.origin for color in support.colors] == [OFDB]
    assert catalog.aliases[id("openprinttag:acme-support-white")] == (support.colors[0].id, OPENPRINTTAG)
    pla_white = _acme_filament(catalog, "PLA").colors[0]
    assert catalog.aliases[id("openprinttag:acme-pla-white")] == (pla_white.id, OPENPRINTTAG)
    # The PA12 support's grey joins it, though its name lacks the other source's "PVA".
    pa12 = _acme_filament(catalog, "PVA Support for PA12")
    assert [color.name for color in pa12.colors] == ["White", "Grey"]
    assert [color.origin for color in _acme_filament(catalog, "PLA").colors] == [OFDB]


def test_a_support_no_filament_of_its_code_has_is_a_filament_of_its_own() -> None:
    catalog = _merged(_tag("acme-pet-support", "PET Support Natural", {"type": "PET"}, "#F0F0F0ff"))
    found = _acme_filament(catalog, "PET-S")
    assert found.material == "PET-S"
    assert found.type_id == "pet-support"


def test_a_supports_color_joins_the_support_its_name_names_not_another_of_its_code() -> None:
    ofdb = _acme()
    for at, name in [("acme-plapetg", "Support for PLA/PETG")]:
        ofdb["filaments"].append({"id": at, "name": name, "brand_id": "brand-acme", "material": "PVA"})
    tags = {
        "brands": [{"slug": "acme", "name": "Acme"}],
        "materials": [
            _tag("acme-plapetg-black", "Support for PLA/PETG Black", {"abbreviation": "Support"}, "#000000ff"),
            _tag("acme-pla-black", "Support for PLA Black", {"abbreviation": "Support"}, "#000000ff"),
            # A PLA support no Acme support's name names is a filament of its own.
            _tag("acme-breakaway", "Breakaway for PLA Grey", {"abbreviation": "Support"}, "#808080ff"),
        ],
        "packages": [],
    }
    catalog = build(ofdb_feed.decode(ofdb), tag_feed.decode(tags), [])
    assert [c.name for c in _acme_filament(catalog, "Support for PLA/PETG").colors] == ["Black"]
    assert [c.name for c in _acme_filament(catalog, "Support for PLA").colors] == ["White", "Black"]
    own = _acme_filament(catalog, "PLA-S")
    assert [c.name for c in own.colors] == ["Breakaway for Grey"]
    assert own.type_id == "pla-support"


def test_named_support_takes_the_support_whose_name_the_color_names_closest() -> None:
    def words(*each: str) -> frozenset[str]:
        return frozenset(each)

    pla = (0, words("support", "for", "pla", "s"), "PLA-S", "Support for PLA")
    plapetg = (1, words("support", "for", "pla", "petg", "s"), "PLA-S", "Support for PLA/PETG")
    pa12 = (2, words("pva", "polysupport", "for", "pa12", "s"), "PA12-S", "PVA PolySupport for PA12")
    every = [pla, plapetg, pa12]
    assert named_support(every, "PLA-S", words("support", "for", "pla", "s", "white")) == 0
    assert named_support(every, "PLA-S", words("support", "for", "pla", "petg", "s", "black")) == 1
    # A material word the other source adds is let through; any other word is not.
    assert named_support(every, "PA12-S", words("polysupport", "for", "pa12", "s", "grey")) == 2
    assert named_support(every, "PLA-S", words("breakaway", "for", "pla", "s")) is None
    assert named_support(every, "ABS-S", words("support", "for", "abs", "s")) is None
    # Equals: the last.
    twin = (3, words("support", "for", "pla", "s"), "PLA-S", "Support for PLA")
    assert named_support([pla, twin], "PLA-S", words("support", "for", "pla", "s")) == 3
    # A support named only by its code comes after any named one, though its name lacks nothing.
    bare = (4, words("pa12", "s"), "PA12-S", "PA12-S")
    assert named_support([pa12, bare], "PA12-S", words("polysupport", "for", "pa12", "s", "white")) == 2
    assert named_support([pa12, bare], "PA12-S", words("breakaway", "for", "pa12", "s", "grey")) == 4
    # A color of a product of its own, listed by a code, is only that product's.
    pei = (5, words("pei", "s"), "PEI-S", "PEI-S")
    hts1 = (6, words("thermax", "hts1", "pei", "s"), "PEI-S", "ThermaX HTS1")
    color = words("thermax", "hts1", "pei", "s", "natural")
    assert named_support([pei], "PEI-S", color) == 5
    assert named_support([pei], "PEI-S", color, "ThermaX HTS1") is None
    assert named_support([pei, hts1], "PEI-S", color, "THERMAX HTS1") == 6
    assert named_support([pei, hts1], "PEI-S", words("pei", "s", "black"), "PEI-S") == 5


def test_holds_keeps_a_supports_colors_on_its_own_support() -> None:
    assert holds(2, 2, "PLA-S", "PLA-S")
    assert not holds(1, 2, "PLA-S", "PLA-S")
    assert not holds(1, None, "PLA", "PLA-S")
    assert holds(1, None, "PLA", "PLA")
    assert not holds(1, None, "PLA-S", "PLA")


def test_a_later_color_of_a_named_support_is_not_drawn_to_one_named_by_its_code() -> None:
    catalog = _merged(
        _tag("acme-breakaway-pa12", "Breakaway for PA12 Grey", {"abbreviation": "Support"}, "#808080ff"),
        _tag("acme-support-pa12-white", "Support for PA12 White", {"abbreviation": "Support"}, "#FFFFFFff"),
    )
    named = _acme_filament(catalog, "PVA Support for PA12")
    assert [c.name for c in named.colors] == ["White"]
    assert catalog.aliases[id("openprinttag:acme-support-pa12-white")] == (named.colors[0].id, OPENPRINTTAG)
    assert [c.name for c in _acme_filament(catalog, "PA12-S").colors] == ["Breakaway for Grey"]


@pytest.mark.parametrize(
    ("name", "material", "product"),
    [
        ("ThermaX HTS1 Natural", "Support", "ThermaX HTS1"),
        ("THERMAX MTS1", "Support", "THERMAX MTS1"),
        ("Support Black White", "support", "Support"),
        ("Natural", "Support", "Natural"),
        # A filament of a material, a support's code among them, is one product whatever its colors.
        ("PLA Matte Natural", "PLA", "PLA"),
        ("PET Support Natural", "PET-S", "PET-S"),
        # A support listed by the code its maker's page gives is still a product of its own.
        ("ThermaX HTS2 Natural", "PEI-S", "ThermaX HTS2"),
        ("Acme PEI Support Natural", "PEI-S", "PEI-S"),
    ],
)
def test_a_support_of_no_named_material_is_a_product_of_its_own(name: str, material: str, product: str) -> None:
    assert product_of(name, material) == product


def test_supports_that_name_no_material_are_filaments_of_their_own_not_colors_of_one() -> None:
    catalog = _merged(
        _tag("acme-hts1-natural", "ThermaX HTS1 Natural", {"abbreviation": "Support"}, "#FADCA4ff"),
        _tag("acme-hts2", "ThermaX HTS2", {"abbreviation": "Support"}, "#F0E0C0ff"),
        _tag("acme-mts1", "THERMAX MTS1", {"abbreviation": "Support"}, "#000000ff"),
    )
    hts1 = _acme_filament(catalog, "ThermaX HTS1")
    assert (hts1.material, [color.name for color in hts1.colors]) == ("PEI-S", ["Natural"])
    assert _acme_filament(catalog, "ThermaX HTS2").material == "PEI-S"
    assert _acme_filament(catalog, "THERMAX MTS1").material == "PC-S"
    assert [color.name for color in _acme_filament(catalog, "ThermaX HTS2").colors] == ["ThermaX HTS2"]
    assert [color.name for color in _acme_filament(catalog, "THERMAX MTS1").colors] == ["THERMAX MTS1"]
    assert not [found for found in catalog.filaments if found.brand.name == "Acme" and found.name == "Support"]


def test_a_support_listed_by_its_makers_code_is_not_drawn_to_a_generic_one_of_that_code() -> None:
    catalog = _merged(
        _tag("acme-pei-support", "PEI Support Natural", {"type": "PEI"}, "#FADCA4ff"),
        _tag("acme-hts1-natural", "ThermaX HTS1 Natural", {"abbreviation": "Support"}, "#FADCA5ff"),
        _tag("acme-hts2", "ThermaX HTS2", {"abbreviation": "Support"}, "#F0E0C0ff"),
        _tag("acme-hts1-black", "ThermaX HTS1 Black", {"abbreviation": "Support"}, "#000000ff"),
    )
    assert [color.name for color in _acme_filament(catalog, "PEI-S").colors] == ["Support Natural"]
    assert [color.name for color in _acme_filament(catalog, "ThermaX HTS1").colors] == ["Natural", "Black"]
    assert [color.name for color in _acme_filament(catalog, "ThermaX HTS2").colors] == ["ThermaX HTS2"]


def test_of_product_keeps_a_product_of_its_own_to_its_filament() -> None:
    assert _of_product("PEI-S", "PEI-S", None)
    assert _of_product("PEI-S", "PEI-S", "PEI-S")
    assert not _of_product("PEI-S", "PEI-S", "ThermaX HTS1")
    assert _of_product("ThermaX HTS1", "PEI-S", "THERMAX HTS1")
