"""How an entry in one source is recognized as a brand, filament or color in another (ADR 0016).

Names are compared as sets of words: lower case, letters and digits only, British and American
spellings alike, and without the words that say nothing about the product, such as "filament" or
"1.75mm". The brand's own words are left out too, since the brand is matched first.
"""

import re

Words = frozenset[str]

#: Words that appear in product names without telling one product from another.
NOISE = frozenset({"filament", "filaments", "1.75", "1.75mm", "2.85", "2.85mm", "mm", "1kg", "3d"})

#: Hexes closer than this, summed over the three channels, are the same color for matching.
CLOSE = 60

_SPELLINGS = {"grey": "gray", "colour": "color"}
_NOT_WORD = re.compile(r"[^A-Za-z0-9+.]")


def _is_ascii_alnum(char: str) -> bool:
    return char.isascii() and char.isalnum()


def is_diameter(word: str) -> bool:
    """A whole word that is a filament diameter, such as "1.75" or "2.85mm". Only these keep their
    point; any other point splits a word."""
    word = word.lower()
    number = word.removesuffix("mm")
    return number in ("1.75", "2.85")


#: Words a maker's name ends with in one source and not in another, such as "eSUN 3D" and "eSUN", or
#: "Ambrosia Filament" and "Ambrosia". Only a word of its own: "Raise3D" keeps its "3D".
BRAND_ENDINGS = frozenset({"3d", "filament", "filaments"})


def brand_key(name: str) -> str:
    """A brand's name as it is compared: lower case, letters and digits only, and without a last word
    in ``BRAND_ENDINGS`` when other words come before it."""
    parts = [part for part in re.split(r"[^A-Za-z0-9]+", name) if part]
    if len(parts) > 1 and parts[-1].lower() in BRAND_ENDINGS:
        parts.pop()
    return id_key(" ".join(parts))


def id_key(name: str) -> str:
    """A brand's name as the ids of what only another source has are made from it: lower case,
    letters and digits only, as Prism3D made them."""
    return "".join(char.lower() for char in name if _is_ascii_alnum(char))


def split(text: str) -> list[str]:
    """The words of ``text`` as they are compared.

    A diameter such as "1.75mm" stays one word, so its point does not split it into "1" and "75mm".
    Any other number keeps its parts: "11.75" is "11" and "75", never "1175". A "+" is the word "plus".
    A point that ends or starts a word is punctuation, so "1.75mm." is a diameter too.
    """
    out: list[str] = []
    for piece in _NOT_WORD.split(text):
        word = piece.strip(".")
        parts = [word] if is_diameter(word) else re.split(r"[.+]", word)
        if "+" in word:
            parts.append("plus")
        for part in parts:
            if not part:
                continue
            lower = part.lower()
            lower = _SPELLINGS.get(lower, lower)
            if lower not in NOISE:
                out.append(lower)
    return out


def words(parts: list[str], brand: str) -> Words:
    """The words of every part given, without ``brand``'s own words."""
    own = set(split(brand))
    return frozenset(word for part in parts for word in split(part) if word not in own)


def _channels(hex: str) -> tuple[int, int, int] | None:
    digits = hex.lstrip("#")

    def channel(at: int) -> int | None:
        pair = digits[at : at + 2]
        if len(pair) != 2 or not all(c in "0123456789abcdefABCDEF" for c in pair):
            return None
        return int(pair, 16)

    red, green, blue = channel(0), channel(2), channel(4)
    if red is None or green is None or blue is None:
        return None
    return red, green, blue


def distance(a: str, b: str) -> int | None:
    """How far apart two hexes are: the sum of the three channels' differences, 0 to 765. ``None``
    when either is not a hex."""
    first, second = _channels(a), _channels(b)
    if first is None or second is None:
        return None
    return sum(abs(x - y) for x, y in zip(first, second, strict=True))


def hex(text: str) -> str | None:
    """A hex as the catalog shows it, ``#RRGGBB``, from ``rrggbb``, ``#rrggbb`` or ``#rrggbbaa``."""
    channels = _channels(text)
    if channels is None:
        return None
    return "#{:02X}{:02X}{:02X}".format(*channels)
