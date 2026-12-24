"""Reviewed presentation data for canonical colors, kept outside the source merge and matching."""

import re
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from catalog.jsontext import loads
from catalog.storage.dolt import Connection, Row, rows

NAMES_FILE = "color-names.toml"
SWATCHES_FILE = "color-swatches.toml"

# The locale profile used for reviewed entries: language, optional script, optional region,
# in BCP 47 casing. Extensions and private-use tags are not catalog display locales.
_LOCALE = re.compile(r"[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2}|-[0-9]{3})?")
_PROVENANCE = ("manufacturer", "catalog_translation")
_NAME_FIELDS = {"color_id", "locale", "name", "provenance", "url"}
_SWATCH_FIELDS = {"color_id", "hex", "why", "url"}
_HEX = re.compile(r"#[0-9A-F]{6}")

NameRow = tuple[str, str, str, str, str | None]
SwatchRow = tuple[str, str]


def _entries(path: Path, key: str) -> list[dict[str, object]]:
    try:
        with path.open("rb") as file:
            document = tomllib.load(file)
    except FileNotFoundError:
        return []
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path}: {error}") from error
    entries = document.get(key, [])
    if document.keys() - {key} or not isinstance(entries, list) or not all(isinstance(row, dict) for row in entries):
        raise ValueError(f"{path}: expected [[{key}]] entries")
    return entries


def _text(entry: dict[str, object], key: str, context: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value or value != value.strip() or not value.isprintable():
        raise ValueError(f"{context}: expected nonblank {key}")
    return value


def _color(db: Connection, color_id: str, context: str) -> Row:
    found = rows(db, "select name, hex, hexes from colors where id = ?", color_id)
    if not found:
        raise ValueError(f"{context}: {color_id} is not a canonical color ID")
    return found[0]


def _url(value: str, context: str) -> str:
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ("http", "https") and parsed.hostname and not any(c.isspace() for c in value):
            return value
    except ValueError:
        pass
    raise ValueError(f"{context}: expected an HTTP(S) source URL")


def _name_row(db: Connection, entry: dict[str, object], context: str) -> NameRow:
    color_id = _text(entry, "color_id", context)
    locale = _text(entry, "locale", context)
    name = _text(entry, "name", context)
    provenance = _text(entry, "provenance", context)
    if not _LOCALE.fullmatch(locale):
        raise ValueError(f"{context}: invalid display locale {locale!r}; use language[-Script][-REGION]")
    if provenance not in _PROVENANCE:
        raise ValueError(f"{context}: invalid name provenance {provenance!r}")
    url = entry.get("url")
    if url is not None or provenance == "manufacturer":
        url = _url(_text(entry, "url", context), context)
    _color(db, color_id, context)
    return color_id, locale, name, provenance, url


def name_rows(db: Connection, path: Path) -> list[NameRow]:
    """Validate the reviewed candidates; a maker's name wins over a translation for the same locale."""
    winners: dict[tuple[str, str], NameRow] = {}
    seen: set[tuple[str, str, str]] = set()
    for i, entry in enumerate(_entries(path, "names"), start=1):
        context = f"{path} name #{i}"
        if unknown := entry.keys() - _NAME_FIELDS:
            raise ValueError(f"{context}: unknown fields {', '.join(sorted(unknown))}")
        row = _name_row(db, entry, context)
        color_id, locale, _, provenance, _ = row
        if (color_id, locale, provenance) in seen:
            raise ValueError(f"{context}: duplicate {provenance} name for {color_id} ({locale})")
        seen.add((color_id, locale, provenance))
        key = color_id, locale
        if key not in winners or provenance == "manufacturer":
            winners[key] = row
    return [winners[key] for key in sorted(winners)]


def check_names(db: Connection) -> None:
    """Refuse invalid committed names at publication as well as on collect."""
    seen: set[tuple[str, str]] = set()
    for entry in rows(db, "select color_id, locale, name, provenance, url from color_names"):
        context = f"color_names: {entry['color_id']} ({entry['locale']})"
        color_id, locale, _, _, _ = _name_row(db, entry, context)
        key = color_id, locale
        if key in seen:
            raise ValueError(f"{context}: duplicate localized name")
        seen.add(key)


def _swatch(db: Connection, entry: dict[str, object], context: str) -> tuple[SwatchRow, bool]:
    color_id = _text(entry, "color_id", context)
    hex_code = _text(entry, "hex", context)
    if not _HEX.fullmatch(hex_code):
        raise ValueError(f"{context}: expected an uppercase #RRGGBB display swatch")
    color = _color(db, color_id, context)
    if not isinstance(color["name"], str) or not color["name"].strip():
        raise ValueError(f"{context}: {color_id} is not a named color")
    sourced = bool(color["hex"] or (color["hexes"] and loads(color["hexes"])))
    return (color_id, hex_code), sourced


def swatch_rows(db: Connection, path: Path) -> list[SwatchRow]:
    """Keep an approximation only while the named color lacks both kinds of sourced HEX."""
    found: list[SwatchRow] = []
    seen: set[str] = set()
    for i, entry in enumerate(_entries(path, "swatches"), start=1):
        context = f"{path} swatch #{i}"
        if unknown := entry.keys() - _SWATCH_FIELDS:
            raise ValueError(f"{context}: unknown fields {', '.join(sorted(unknown))}")
        _text(entry, "why", context)
        if "url" in entry:
            _url(_text(entry, "url", context), context)
        swatch, sourced = _swatch(db, entry, context)
        color_id, _ = swatch
        if color_id in seen:
            raise ValueError(f"{context}: duplicate display swatch for {color_id}")
        seen.add(color_id)
        if not sourced:
            found.append(swatch)
    return sorted(found)


def check_swatches(db: Connection) -> None:
    """Refuse an approximation that would compete with a sourced swatch or has no named color."""
    for entry in rows(db, "select color_id, hex from color_swatches"):
        context = f"color_swatches: {entry['color_id']}"
        _, sourced = _swatch(db, entry, context)
        if sourced:
            raise ValueError(f"{context}: a display swatch cannot accompany sourced HEX")
