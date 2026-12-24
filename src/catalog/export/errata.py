"""ERRATA.md: every value the catalog held back, every sheet it held back whole, and every filament it
holds back for want of a color, from one committed snapshot of the reference dataset.

The values are the ``errata`` table's, grouped by brand, then filament; the sheets are those
``sheet_checks`` says were held back whole when last checked, which give the table no rows; the
filaments are those with no color (catalog.export.colorless), which are not published. The file
is generated, never edited: catalog-collect and catalog-scrape write it with each commit, and CI fails
a change whose ERRATA.md is not the one its catalog.db makes.
"""

import json
import re
from collections import Counter
from typing import Any

from catalog.export.colorless import colorless, hint
from catalog.storage.dolt import Connection, rows
from catalog.storage.sheet_errata import sheet_errata

#: How each kind of erratum reads.
KINDS = {
    "failed_check": "failed a check",
    "doubted": "doubted by its reader",
    "excluded_by_rule": "excluded by a rule",
}

_DIRECTIONS = {"XY": "X-Y", "Z": "Z"}


def _escape(text: str) -> str:
    """Text as one Markdown table cell that shows it as it is."""
    return re.sub(r"([\\`*_\[\]<>|])", r"\\\1", re.sub(r"\s+", " ", text)).strip()


def _link(url: str) -> str:
    """A URL as a Markdown link that keeps it whole, in a table cell too: what would end the link or
    the cell is percent-encoded, as it means the same in a URL."""
    return "<" + re.sub(r"[\s<>|\\`]", lambda found: "".join(f"%{byte:02X}" for byte in found[0].encode()), url) + ">"


def _number(value: float) -> str:
    """34, not 34.0."""
    return str(int(value)) if value == int(value) else repr(value)


def _value(row: dict[str, Any]) -> str:
    if row["value"] is None:
        return "—"
    shown = _number(row["value"])
    if row["plus_minus"] is not None:
        shown += f" ± {_number(row['plus_minus'])}"
    return shown + (f" {row['unit']}" if row["unit"] else "")


def _has(db: Connection, table: str, column: str | None = None) -> bool:
    """Whether a catalog made before errata were kept has ``table``, and ``column`` in it."""
    names = {str(row["name"]) for row in rows(db, "select name from pragma_table_info(?)", table)}
    return bool(names) and (column is None or column in names)


def _errata(db: Connection) -> list[dict[str, Any]]:
    if not _has(db, "errata"):
        return []
    return rows(
        db,
        """select b.name brand, f.name filament, f.id filament_id, e.*
           from errata e join filaments f on f.id = e.filament_id join brands b on b.id = f.brand_id
           where e.kind in (select value from json_each(?))
           order by lower(b.name), b.name, lower(f.name), f.name, f.id, e.position""",
        json.dumps(list(KINDS)),
    )


def _sheets(db: Connection) -> list[dict[str, Any]]:
    """Every whole sheet's erratum (catalog.storage.sheet_errata), with its filament's brand and name:
    no brand for a filament the catalog lacks, which is named by its id."""
    found = sheet_errata(db)
    if not found:
        return []
    names = {
        str(row["id"]): (str(row["brand"]), str(row["name"]))
        for row in rows(db, "select f.id, f.name, b.name brand from filaments f join brands b on b.id = f.brand_id")
    }
    listed = []
    for each in found:
        brand, filament = names.get(each.filament_id, ("", each.filament_id))
        listed.append(
            {
                "brand": brand,
                "filament": filament,
                "filament_id": each.filament_id,
                "url": each.erratum.url,
                "reason": each.erratum.reason,
                "kind": each.erratum.kind,
            }
        )
    # A sort that keeps a sheet's two errata, held back and then failed, in that order.
    return sorted(
        listed, key=lambda row: (row["brand"].lower(), row["filament"].lower(), row["filament_id"], row["url"])
    )


def _sheet_section(title: str, sheets: list[dict[str, Any]], kind: bool) -> list[str]:
    """A section of whole sheets, by brand; with each one's kind when the section has more than one."""
    lines = ["", f"## {title}"]
    brand = None
    for row in sheets:
        if row["brand"] != brand:
            brand = row["brand"]
            lines += ["", f"### {_escape(str(brand)) or 'Filaments the catalog lacks'}", ""]
            lines += (
                ["| Filament | Sheet | Kind | Why |", "|---|---|---|---|"]
                if kind
                else ["| Filament | Sheet | Why |", "|---|---|---|"]
            )
        cells = [_escape(str(row["filament"])), _link(str(row["url"]))]
        cells += [f"`{row['kind']}`"] if kind else []
        lines.append(f"| {' | '.join([*cells, _escape(row['reason'])])} |")
    return lines + (["", "None."] if not sheets else [])


def _colorless_section(filaments: list[dict[str, Any]]) -> list[str]:
    """The filaments with no color, by brand."""
    lines = ["", "## Filaments with no colors"]
    brand = None
    for row in filaments:
        if row["brand"] != brand:
            brand = row["brand"]
            lines += ["", f"### {_escape(str(brand))}", "", "| Filament | Material | Listed by | Look at |"]
            lines.append("|---|---|---|---|")
        cells = [_escape(str(row["filament"])), _escape(row["material"] or "—"), f"`{row['origin']}`"]
        lines.append(f"| {' | '.join([*cells, _escape(hint(row))])} |")
    return lines + (["", "None."] if not filaments else [])


def _slug(heading: str) -> str:
    """The anchor GitHub gives a heading, before telling apart two of the same name."""
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def _anchors(headings: list[str]) -> list[str]:
    """Each heading's anchor, in order, as GitHub gives them: a second of the same slug gets "-1"."""
    seen: Counter[str] = Counter()
    anchors = []
    for heading in headings:
        slug = _slug(heading)
        anchors.append(slug if not seen[slug] else f"{slug}-{seen[slug]}")
        seen[slug] += 1
    return anchors


def _brand_anchors(lines: list[str]) -> dict[str, str]:
    """Each brand's first heading's anchor, from a page's ``lines``; a brand's headings are ``###``."""
    headings = [(line.count("#", 0, 4), _unescape(line.lstrip("# "))) for line in lines if line.startswith("#")]
    found: dict[str, str] = {}
    for (level, heading), anchor in zip(headings, _anchors([heading for _, heading in headings]), strict=True):
        if level == 3:
            found.setdefault(heading, anchor)
    return found


def _unescape(text: str) -> str:
    """A cell or heading as it reads once rendered: :func:`_escape`'s backslashes gone."""
    return re.sub(r"\\(.)", r"\1", text)


def _reason_pattern(reason: str) -> str:
    """A reason with its numbers and property names stood in for, so a summary counts alike reasons
    together: "N is outside N to N"."""
    reason = re.sub(r"\b[a-z]+(?:_[a-z0-9]+)+\b", "a property", reason)
    # Not a number in a unit, as the 10 of "g/10 min" or the 2 of "kJ/m2".
    return re.sub(r"(?<![\w/.])-?\d+(?:\.\d+)?", "N", reason)


def _by_reason(errata: list[dict[str, Any]]) -> list[str]:
    """A table of how many values each reason holds back, most first, and from how many makers."""
    values: Counter[tuple[str, str]] = Counter()
    makers: dict[tuple[str, str], set[str]] = {}
    for row in errata:
        key = (_reason_pattern(row["reason"]), row["kind"])
        values[key] += 1
        makers.setdefault(key, set()).add(row["brand"])
    lines = ["", "### By reason", "", "| Why | Kind | Values | Makers |", "|---|---|---:|---:|"]
    for (reason, kind), count in sorted(values.items(), key=lambda item: (-item[1], item[0])):
        lines.append(f"| {_escape(reason)} | `{kind}` | {count} | {len(makers[(reason, kind)])} |")
    return lines


def _by_maker(
    errata: list[dict[str, Any]],
    held: list[dict[str, Any]],
    failed: list[dict[str, Any]],
    bare: list[dict[str, Any]],
    anchors: dict[str, str],
) -> list[str]:
    """A table of each maker's held-back values by kind, its sheets held back or not read, and its
    filaments with no colors, linked to the maker's first section."""
    counts: dict[str, Counter[str]] = {}
    for kind, rows_ in [("values", errata), ("held", held), ("failed", failed), ("bare", bare)]:
        for row in rows_:
            tally = counts.setdefault(str(row["brand"]), Counter())
            tally[row["kind"] if kind == "values" else kind] += 1
    lines = [
        "",
        "### By maker",
        "",
        "| Maker | Values held back | "
        + " | ".join(kind.capitalize().replace("_", " ") for kind in KINDS)
        + " | Sheets held back whole | Sheets not fetched or read | Filaments with no colors |",
        "|---|" + "---:|" * (len(KINDS) + 4),
    ]
    for brand in sorted(counts, key=lambda name: (name == "", name.lower(), name)):
        tally = counts[brand]
        name = _escape(brand) or "Filaments the catalog lacks"
        anchor = anchors.get(brand or "Filaments the catalog lacks")
        cells = [f"[{name}](#{anchor})" if anchor else name, str(sum(tally[kind] for kind in KINDS))]
        cells += [str(tally[kind]) for kind in [*KINDS, "held", "failed", "bare"]]
        lines.append(f"| {' | '.join(cells)} |")
    return lines


def render(db: Connection) -> str:
    """ERRATA.md as ``db``, one committed snapshot, makes it."""
    errata = _errata(db)
    sheets = _sheets(db)
    held = [row for row in sheets if row["kind"] == "sheet_held_back"]
    failed = [row for row in sheets if row["kind"] != "sheet_held_back"]
    bare = colorless(db) if _has(db, "filaments") else []
    counts = {kind: sum(row["kind"] == kind for row in errata) for kind in KINDS}
    filaments = len({row["filament_id"] for row in errata})
    lines = [
        "# Errata",
        "",
        "<!-- Generated by catalog-errata from catalog.db. Do not edit: CI fails an ERRATA.md that is not"
        " the one catalog.db makes. -->",
        "",
        "Every value a maker's sheet states that the catalog held back, and why, one per value, from the"
        " `errata` table that ships in `catalog.sqlite`; then every sheet held back whole, from which no"
        " value was read; then every filament no source lists a color of. A value is held back when it:",
        "",
        "- **failed a check** (`failed_check`): its quote is not in the sheet, the quote does not hold it,"
        " it is outside what the property can be, its ± is larger than it, or it disagrees with the Open"
        " Filament Database;",
        "- is **doubted by its reader** (`doubted`): the sheet's statement it depends on, such as how its"
        " test pieces were printed, is one its reader does not trust;",
        "- is **excluded by a rule** (`excluded_by_rule`): such as a repeated row, another product's table,"
        " or a row that is not one result: a range, a bound or an approximate value is one, kept with its"
        " ends.",
        "",
        "A filament with no color is not published, as a spool is matched to a color. It is published once a"
        " source lists one, so what is listed here is for that source: colors to add, or an entry to rename"
        " or merge.",
        "",
        f"{len(errata)} values held back from {filaments} filaments' sheets: "
        + ", ".join(f"{counts[kind]} {KINDS[kind]}" for kind in KINDS)
        + f". {len(held)} sheets held back whole, and {len(failed)} not fetched or read."
        f" {len(bare)} filaments with no colors.",
    ]
    body = _values_section(errata)
    body += _sheet_section("Sheets held back whole", held, kind=False)
    body += _sheet_section("Sheets not fetched or read", failed, kind=True)
    body += _colorless_section(bare)
    summary = ["", "## Summary", *_by_reason(errata)]
    anchors = _brand_anchors(lines + summary + ["### By maker"] + body)
    summary += _by_maker(errata, held, failed, bare, anchors)
    return "\n".join(lines + summary + body) + "\n"


def _values_section(errata: list[dict[str, Any]]) -> list[str]:
    """The values held back, by brand, then filament: a table of each filament's."""
    body = ["", "## Values held back"]
    brand = filament = None
    for row in errata:
        if row["brand"] != brand:
            brand, filament = row["brand"], None
            body += ["", f"### {_escape(str(brand))}"]
        if row["filament_id"] != filament:
            filament = row["filament_id"]
            body += [
                "",
                f"#### {_escape(str(row['filament']))}",
                "",
                f"From {_link(str(row['url']))} (`{row['source']}`).",
                "",
                "| Property | Direction | Value | Kind | Why | Quote |",
                "|---|---|---|---|---|---|",
            ]
        cells = [
            _escape(row["property"] or "—"),
            _DIRECTIONS.get(row["direction"] or "", "—"),
            _escape(_value(row)),
            f"`{row['kind']}`",
            _escape(row["reason"]),
            _escape(row["quote"]) if row["quote"] else "—",
        ]
        body.append(f"| {' | '.join(cells)} |")
    return body + (["", "None."] if not errata else [])
