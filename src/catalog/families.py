"""Color families: the broad colors a person picks from in a catalog's color filter. A hex belongs to
one family, worked out from the hex alone."""

#: In the order a color filter shows them.
FAMILIES = ("red", "orange", "yellow", "green", "blue", "purple", "black", "white", "gray")


def family(hex: str) -> str | None:
    """The family of a ``#RRGGBB`` color, or ``None`` when it is not one."""
    measured = _measure(hex)
    if measured is None:
        return None
    hue, chroma, lightness = measured
    if lightness < 0.18:
        return "black"
    if lightness > 0.85 and chroma < 0.12:
        return "white"
    if chroma < 0.08:
        return "gray"
    if not 15.0 <= hue < 345.0:
        return "red"
    if hue < 40.0:
        return "orange"
    if hue < 70.0:
        return "yellow"
    if hue < 170.0:
        return "green"
    if hue < 260.0:
        return "blue"
    return "purple"


def families(hexes: list[str]) -> list[str]:
    """Every family among ``hexes``, in the order a color filter shows them."""
    found = {family(hex) for hex in hexes}
    return [name for name in FAMILIES if name in found]


def _measure(hex: str) -> tuple[float, float, float] | None:
    """Hue in degrees, then chroma (how far the color is from gray) and lightness from 0 to 1."""
    if not hex.startswith("#") or len(hex) != 7:
        return None
    digits = hex[1:]
    if not all(c in "0123456789abcdefABCDEF" for c in digits):
        return None
    red, green, blue = (int(digits[at : at + 2], 16) / 255.0 for at in (0, 2, 4))
    high = max(red, green, blue)
    low = min(red, green, blue)
    lightness = (high + low) / 2.0
    spread = high - low
    if spread == 0.0:
        return 0.0, 0.0, lightness
    if high == red:
        sector = ((green - blue) / spread) % 6.0
    elif high == green:
        sector = (blue - red) / spread + 2.0
    else:
        sector = (red - green) / spread + 4.0
    return sector * 60.0, spread, lightness
