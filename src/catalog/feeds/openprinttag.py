"""The OpenPrintTag database (MIT), as typed records: its ``data/brands``, ``data/materials`` and
``data/material-packages`` YAML files, gathered as ``{brands, materials, packages}``. Only the fields
the catalog reads are typed; others are let through and not read.
"""

from typing import NotRequired, TypedDict, cast

from catalog.feeds.shape import check, check_each
from catalog.sources import OPENPRINTTAG


class Brand(TypedDict):
    slug: str
    name: NotRequired[str | None]


class Reference(TypedDict):
    """Another file named by its slug."""

    slug: str


class PackageMaterial(TypedDict):
    slug: NotRequired[str | None]


class Package(TypedDict):
    """A way a material is sold."""

    material: NotRequired[PackageMaterial | None]
    nominal_netto_full_weight: NotRequired[float | None]
    filament_diameter: NotRequired[float | None]
    filament_diameter_tolerance: NotRequired[float | None]
    #: YAML reads a GTIN without quotes as a number.
    gtin: NotRequired[str | int | None]
    brand_specific_id: NotRequired[str | int | None]


class Color(TypedDict):
    color_rgba: NotRequired[str | None]
    color_lab: NotRequired[list[float] | None]
    color_ral: NotRequired[str | None]


class Properties(TypedDict):
    density: NotRequired[float | None]
    min_print_temperature: NotRequired[float | None]
    max_print_temperature: NotRequired[float | None]
    min_bed_temperature: NotRequired[float | None]
    max_bed_temperature: NotRequired[float | None]
    chamber_temperature: NotRequired[float | None]
    min_chamber_temperature: NotRequired[float | None]
    max_chamber_temperature: NotRequired[float | None]
    drying_temperature: NotRequired[float | None]
    #: Minutes.
    drying_time: NotRequired[float | None]
    hardness_shore_a: NotRequired[float | None]
    hardness_shore_d: NotRequired[float | None]


#: A material: one color of one product. ``class`` is a Python keyword, so it is declared this way.
Material = TypedDict(
    "Material",
    {
        "slug": str,
        "brand": Reference,
        "class": NotRequired[str | None],
        "uuid": NotRequired[str | None],
        "name": NotRequired[str | None],
        "type": NotRequired[str | None],
        "abbreviation": NotRequired[str | None],
        "primary_color": NotRequired[Color | None],
        "secondary_colors": NotRequired[list[Color] | None],
        "tags": NotRequired[list[str] | None],
        "properties": NotRequired[Properties | None],
    },
)


class Snapshot(TypedDict):
    brands: NotRequired[list[Brand] | None]
    #: Filament materials only: the database's resins are left out.
    materials: NotRequired[list[Material] | None]
    packages: NotRequired[list[Package] | None]


#: What decides whether the catalog reads a material: its class.
_MaterialScope = TypedDict("_MaterialScope", {"class": NotRequired[str | None]})


class _PackageScope(TypedDict):
    """What decides whether the catalog reads a package: the material it is a package of."""

    material: NotRequired[PackageMaterial | None]


class _Listed(TypedDict):
    """The database before its materials and packages are checked: only filaments' are."""

    brands: NotRequired[list[Brand] | None]
    materials: NotRequired[list[_MaterialScope] | None]
    packages: NotRequired[list[_PackageScope] | None]


def is_filament(material: _MaterialScope) -> bool:
    """Whether a material is a filament (``FFF``), not a resin: the only ones the catalog reads."""
    return material.get("class") == "FFF"


def decode(raw: object) -> Snapshot:
    """``raw``, as downloaded or read from a file, checked to be the OpenPrintTag database, with its
    filament materials and their packages only. A resin's material and packages are left out
    unchecked; what decides that, a material's class and a package's material, is checked."""
    listed = check(OPENPRINTTAG, raw, _Listed)
    decoded: dict[str, object] = dict(listed)
    filaments: set[str] = set()
    if "materials" in listed and listed["materials"] is not None:
        materials = check_each(OPENPRINTTAG, listed["materials"], Material, "materials", is_filament)
        filaments = {material["slug"] for material in materials}
        decoded["materials"] = materials
    if "packages" in listed and listed["packages"] is not None:

        def sold_as_filament(package: _PackageScope) -> bool:
            return (package.get("material") or {}).get("slug") in filaments

        decoded["packages"] = check_each(OPENPRINTTAG, listed["packages"], Package, "packages", sold_as_filament)
    return cast(Snapshot, decoded)
