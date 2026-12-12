"""FilamentColors.xyz's swatches (CC BY 4.0), as typed records: only the fields the catalog reads;
others are let through and not read.
"""

from typing import NotRequired, TypedDict

from catalog.feeds.shape import check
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
    swatches: NotRequired[list[Swatch] | None]


def decode(raw: object) -> Snapshot:
    """``raw``, as downloaded or read from a file, checked to be FilamentColors.xyz's swatches."""
    return check(FILAMENTCOLORS, raw, Snapshot)
