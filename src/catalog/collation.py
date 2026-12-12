"""Sorting names as a person reads them, so every list the catalog writes is in the same order."""

import unicodedata


def collation_key(text: str) -> tuple[str, str]:
    """A key that sorts names much as a person's locale does: by letter first, then by case."""
    folded = unicodedata.normalize("NFKD", text).casefold()
    return (folded, text.swapcase())
