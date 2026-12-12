"""FilamentColors.xyz's swatches (CC BY 4.0), as typed records: only the fields the catalog reads;
others are let through and not read.
"""

from typing import NotRequired, TypedDict, cast

from catalog.feeds.shape import check, check_each
from catalog.sources import FILAMENTCOLORS


class Named(TypedDict):
    name: str


class Code(TypedDict):
    code: NotRequired[str | None]


class Swatch(TypedDict):
    """A printed sample of one color, measured and photographed."""

    id: int | str
    published: NotRequired[bool | None]
    manufacturer: Named
    filament_type: Named
    color_name: str
    hex_color: NotRequired[str | None]
    lab_l: NotRequired[float | None]
    lab_a: NotRequired[float | None]
    lab_b: NotRequired[float | None]
    closest_ral_1: NotRequired[Code | None]
    closest_pms_1: NotRequired[Code | None]
    #: HueForge's transmission distance.
    td: NotRequired[float | None]
    image_front: NotRequired[str | None]
    image_back: NotRequired[str | None]


class Snapshot(TypedDict):
    #: Published swatches only.
    swatches: NotRequired[list[Swatch] | None]


class _Scope(TypedDict):
    """What decides whether the catalog reads a swatch."""

    published: NotRequired[bool | None]


class _Listed(TypedDict):
    """The swatches before each is checked: only published ones are."""

    swatches: NotRequired[list[_Scope] | None]


def is_published(swatch: _Scope) -> bool:
    """Whether a swatch is published: the only ones the catalog reads. One that does not say is."""
    return swatch.get("published", True) is True


def decode(raw: object) -> Snapshot:
    """``raw``, as downloaded or read from a file, checked to be FilamentColors.xyz's swatches, with its
    published ones only. An unpublished swatch is left out unchecked; whether it is published, true or
    false, is checked."""
    listed = check(FILAMENTCOLORS, raw, _Listed)
    swatches = listed.get("swatches")
    if swatches is None:
        return cast(Snapshot, listed)
    published = check_each(FILAMENTCOLORS, swatches, Swatch, "swatches", is_published)
    return cast(Snapshot, {**listed, "swatches": published})
