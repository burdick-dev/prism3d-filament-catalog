"""The merged catalog's tables in catalog.db, and writing a merged catalog into them.

Nothing leaves the catalog because a source stopped listing it: a brand, filament, color, size or
alias no source lists any more keeps its row and its last values, marked with ``missing_since``, the
day it went missing. A spool's catalog id never stops resolving. A filament kept that way whose
colors have all gone to other filaments is the one exception: no spool's id leads to it, so it goes
(``drop_emptied``). Store links and results are a
listed entry's current ones: they are replaced when its sources change them. A retired source is the
exception: we stopped reading it because we stopped trusting it, so every row it made goes, with every
id it gave (``drop_retired``).

Their columns are in catalog.storage.schema.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catalog.datasheets.record import DatasheetRecord
from catalog.jsontext import dumps, loads
from catalog.merge import matching
from catalog.merge.build import Merged
from catalog.merge.families import families
from catalog.merge.filament_types import placement
from catalog.merge.ids import History, Kept
from catalog.merge.maker import errata_of
from catalog.merge.model import Color, Erratum, Filament, Size
from catalog.sources import CREDITED, OFDB, RETIRED
from catalog.storage import color_display
from catalog.storage.dolt import Connection, rows
from catalog.storage.schema import BY_NAME
from catalog.storage.sheet_errata import KINDS as SHEET_KINDS
from catalog.storage.sheet_errata import SheetErratum, by_filament, sheet_errata
from catalog.storage.sql import identifier, select_columns

Row = tuple[Any, ...]


def _number(value: float | None) -> float | None:
    return None if value is None else float(value)


def _json(value: object) -> str:
    return dumps(value)


def _sources(sources: dict[str, str]) -> str:
    return dumps(dict(sorted(sources.items())))


def _filament_row(filament: Filament) -> Row:
    def ends(range: Any) -> tuple[float | None, float | None]:
        return (None, None) if range is None else (_number(range.min), _number(range.max))

    drying = filament.drying
    hardness = filament.shore_hardness
    return (
        filament.id, filament.brand.id, filament.name, filament.material, filament.origin,
        _json(filament.diameters()), _number(filament.diameter_tolerance), _number(filament.density),
        *ends(filament.nozzle), *ends(filament.bed), *ends(filament.chamber),
        None if drying is None else _number(drying.temperature), None if drying is None else _number(drying.hours),
        *ends(filament.fan), _number(filament.max_flow), *ends(filament.print_speed), filament.enclosure,
        _number(filament.min_nozzle), None if hardness is None else hardness.scale,
        None if hardness is None else _number(hardness.value), filament.data_sheet_url, filament.safety_sheet_url,
        int(filament.discontinued), _sources(filament.sources), filament.type_id, filament.made_of,
    )  # fmt: skip


def _color_row(filament: Filament, color: Color) -> Row:
    lab = color.lab or (None, None, None)
    hexes = ([color.hex] if color.hex else []) + color.hexes
    return (
        color.id, filament.id, color.name, color.hex, color.origin, _json(color.hexes), _json(families(hexes)),
        _number(color.transmission_distance), *(_number(value) for value in lab), color.ral, color.pantone,
        _json(color.traits), int(color.discontinued), _sources(color.sources),
    )  # fmt: skip


def _size_row(color: Color, size: Size) -> Row:
    spool = size.spool
    return (
        color.id, float(size.diameter), int(size.refill), float(size.weight), _number(size.empty_spool_weight),
        size.barcode, size.sku,
        None if spool is None else _number(spool.outer_diameter),
        None if spool is None else _number(spool.width),
        None if spool is None else _number(spool.hole_diameter),
        _sources(size.sources),
    )  # fmt: skip


_FILAMENT_COLUMNS = [name for name, _ in BY_NAME["filaments"].columns if name != "missing_since"]
_TYPE_VALUE_COLUMNS = [name for name, _ in BY_NAME["type_values"].columns]
_COLOR_COLUMNS = [
    "id", "filament_id", "name", "hex", "origin", "hexes", "families", "transmission_distance", "lab_l", "lab_a",
    "lab_b", "ral", "pantone", "traits", "discontinued", "sources",
]  # fmt: skip
_SIZE_COLUMNS = [name for name, _ in BY_NAME["sizes"].columns if name != "missing_since"]


_ERRATA_COLUMNS = [name for name, _ in BY_NAME["errata"].columns]


def _errata_rows(filament: str, errata: list[Erratum]) -> list[Row]:
    return [
        (
            filament,
            at,
            e.source,
            e.url,
            e.property,
            e.direction,
            _number(e.value),
            _number(e.plus_minus),
            e.unit,
            e.quote,
            e.reason,
            e.kind,
        )
        for at, e in enumerate(errata)
    ]


def put_errata(db: Connection, filaments: list[str], brand: str) -> None:
    """Replaces the errata of each of ``filaments`` whose sheets were just checked, as the next merge
    would, for a run that reads sheets without merging (catalog-scrape): ERRATA.md and the published
    table then show what their records hold back now, and which of their sheets were held back whole
    or could not be fetched or read. A filament the catalog lacks, or lists under another brand than
    ``brand``, the one scraped, has none: a check of it is not this brand's to publish. Brands are
    compared as the merge matches them (catalog.merge.matching.brand_key), so a reader's "eSUN 3D" owns
    the catalog's "eSUN". The caller holds the transaction, and has written the records and checks."""
    listed = {
        str(row["id"])
        for row in rows(db, "select f.id, b.name from filaments f join brands b on b.id = f.brand_id")
        if matching.brand_key(str(row["name"])) == matching.brand_key(brand)
    }
    chosen = [filament for filament in dict.fromkeys(filaments) if filament in listed]
    # The record sheet_reads holds is the filament's: a record refused, as another brand's, is not.
    held: dict[str, DatasheetRecord] = {
        str(row["filament_id"]): loads(row["record"]) for row in rows(db, "select filament_id, record from sheet_reads")
    }
    sheets = by_filament(sheet_errata(db))
    marks = ", ".join("?" for _ in _ERRATA_COLUMNS)
    db.executemany("delete from errata where filament_id = ?", [(filament,) for filament in chosen])
    db.executemany(
        f"insert into errata ({', '.join(_ERRATA_COLUMNS)}) values ({marks})",
        [row for filament in chosen for row in _errata_rows(filament, _errata(held.get(filament), sheets, filament))],
    )
    _credit(db, {str(row["source"]) for row in rows(db, "select distinct source from errata")})


def _drop_stale_sheet_errata(db: Connection, merged: set[str], found: list[SheetErratum]) -> None:
    """Removes the whole sheets' errata of filaments the merge no longer has that no sheet check gives
    now, as a check forgotten when the snapshot dropped the filament. Their values' errata stay, as
    their records do."""
    now = {(each.filament_id, each.erratum.url, each.erratum.kind, each.erratum.reason) for each in found}
    stale = [
        (row["filament_id"], row["position"])
        for row in rows(
            db,
            "select filament_id, position, url, kind, reason from errata "
            "where kind in (select value from json_each(?))",
            dumps(list(SHEET_KINDS)),
        )
        if row["filament_id"] not in merged and (row["filament_id"], row["url"], row["kind"], row["reason"]) not in now
    ]
    db.executemany("delete from errata where filament_id = ? and position = ?", stale)


_RETIRED_SOURCES = "(select value from json_each(:retired))"
_RETIRED_COLORS = f"(select id from colors where origin in {_RETIRED_SOURCES})"
_RETIRED_FILAMENTS = f"(select id from filaments where origin in {_RETIRED_SOURCES})"
_REMEMBER_RETIRED_IDS = (
    f"insert into retired_ids select id, origin from colors where origin in {_RETIRED_SOURCES}"
    " on conflict (id) do nothing",
    "insert into retired_ids select alias, source from color_aliases"
    f" where source in {_RETIRED_SOURCES} or color_id in {_RETIRED_COLORS} on conflict (id) do nothing",
)
# Remove dependent rows before removing the colors and filaments they name.
_RETIRED_DELETES = {
    "color_aliases": f"delete from color_aliases where source in {_RETIRED_SOURCES} or color_id in {_RETIRED_COLORS}",
    "sizes": f"delete from sizes where color_id in {_RETIRED_COLORS}",
    "store_links": f"delete from store_links where color_id in {_RETIRED_COLORS}",
    "colors": f"delete from colors where origin in {_RETIRED_SOURCES}",
    "measurements": f"delete from measurements where filament_id in {_RETIRED_FILAMENTS}",
    "errata": f"delete from errata where filament_id in {_RETIRED_FILAMENTS}",
    "filaments": f"delete from filaments where origin in {_RETIRED_SOURCES}",
    "sources": f"delete from sources where id in {_RETIRED_SOURCES}",
}


def drop_retired(db: Connection) -> dict[str, int]:
    """Removes every row a retired source made: its filaments, its colors with their sizes, store links
    and aliases, and every alias it gave, so no id it gave resolves; and its brands, but for one a
    filament still names, which takes that filament's origin. Every value it gave a row another
    source made is cleared too, and its credit goes. The caller holds the transaction, before the merge
    reads the catalog's history. Answers how many rows of each table went, and how many rows kept lost
    its values (``values``)."""
    retired = dumps(sorted(RETIRED))
    values = {"retired": retired}
    # Its ids are kept before their rows go, so no color takes one again (History.other).
    for statement in _REMEMBER_RETIRED_IDS:
        db.execute(statement, values)
    counts = {table: db.execute(statement, values).rowcount for table, statement in _RETIRED_DELETES.items()}
    counts["brands"] = _drop_retired_brands(db, retired)
    counts["values"] = sum(
        db.execute(_retired_value_update(table), values).rowcount for table in ("filaments", "colors", "sizes")
    )
    return counts


def _drop_retired_brands(db: Connection, retired: str) -> int:
    """Gives a brand a retired source made, that a filament still names, that filament's origin, and
    removes the rest. Answers how many went."""
    db.execute(
        "update brands set origin = (select min(f.origin) from filaments f where f.brand_id = brands.id)"
        " where origin in (select value from json_each(?)) and id in (select brand_id from filaments)",
        (retired,),
    )
    return db.execute("delete from brands where origin in (select value from json_each(?))", (retired,)).rowcount


def _retired_value_update(table: str) -> str:
    """Clear each column named by a retired source and remove that provenance key."""
    key = BY_NAME[table].key
    columns = [name for name, _ in BY_NAME[table].columns if name not in {*key, "origin", "sources", "missing_since"}]
    sets = [
        f"{identifier(name)} = case when {_given_by(name)} then null else {identifier(name)} end" for name in columns
    ]
    kept = f"(select json_group_object(key, value) from json_each(sources) where value not in {_RETIRED_SOURCES})"
    return (
        f"update {identifier(table)} set {', '.join([*sets, f'sources = {kept}'])}"
        f" where exists (select 1 from json_each(sources) where value in {_RETIRED_SOURCES})"
    )


def _given_by(column: str) -> str:
    """Whether a ``sources`` key that names ``column``, the column itself or a prefix of it ending at an
    underscore (``lab`` for ``lab_l``), names a retired source."""
    parts = column.split("_")
    # The parts come from a catalog column validated by identifier(), not its sources data.
    keys = ", ".join(f"'{'_'.join(parts[:end])}'" for end in range(1, len(parts) + 1))
    return f"exists (select 1 from json_each(sources) where key in ({keys}) and value in {_RETIRED_SOURCES})"


def _credit(db: Connection, named: set[str]) -> None:
    """Credits each source of ``named`` the catalog does not credit yet, such as the maker's, named by
    the errata of a sheet that failed before any was read; the next merge credits it too (``_named``)."""
    db.executemany(
        "insert into sources (id, name, license, url, credit) values (?, ?, ?, ?, ?) on conflict (id) do nothing",
        [(s.id, s.name, s.license, s.url, s.credit) for key, s in CREDITED.items() if key in named],
    )


def _errata(record: DatasheetRecord | None, sheets: dict[str, list[Erratum]], filament: str) -> list[Erratum]:
    """A filament's errata: the values its record holds back, then its whole sheets'."""
    return (errata_of(record) if record is not None else []) + sheets.get(filament, [])


@dataclass
class Written:
    """What a write changed in each table: rows added, changed, marked missing and removed."""

    counts: dict[str, tuple[int, int, int, int]]


def write(db: Connection, merged: Merged, today: str) -> Written:
    """Writes ``merged`` into the catalog's tables. A row the merge no longer has is kept and marked
    missing from ``today``; store links and results are replaced only for entries the merge has.
    The caller holds the transaction."""
    counts: dict[str, tuple[int, int, int, int]] = {}
    counts["brands"] = _put(
        db, "brands", ["id", "name", "origin"], [(b.id, b.name, b.origin) for b in merged.brands], today
    )
    counts["filaments"] = _put(db, "filaments", _FILAMENT_COLUMNS, [_filament_row(f) for f in merged.filaments], today)
    colors = [(filament, color) for filament in merged.filaments for color in filament.colors]
    counts["colors"] = _put(db, "colors", _COLOR_COLUMNS, [_color_row(f, c) for f, c in colors], today)
    counts["color_aliases"] = _put_aliases(db, merged, colors, today)
    counts["sizes"] = _put(
        db, "sizes", _SIZE_COLUMNS, [_size_row(color, size) for _, color in colors for size in color.sizes], today
    )
    counts["store_links"] = _put(
        db,
        "store_links",
        ["color_id", "diameter", "refill", "weight", "store", "url", "product_id", "source"],
        _store_link_rows(colors),
        today,
        within=("color_id", {color.id for _, color in colors}),
    )
    counts["measurements"] = _put(
        db,
        "measurements",
        [
            "filament_id",
            "position",
            "property",
            "direction",
            "value",
            "plus_minus",
            "unit",
            "standard",
            "source",
            "low",
            "high",
            "approximate",
            "made",
        ],
        _measurement_rows(merged.filaments),
        today,
        within=("filament_id", {f.id for f in merged.filaments}),
    )
    found = sheet_errata(db)
    sheets = by_filament(found)
    counts["errata"] = _put(
        db,
        "errata",
        _ERRATA_COLUMNS,
        [row for f in merged.filaments for row in _errata_rows(f.id, f.errata + sheets.get(f.id, []))],
        today,
        within=("filament_id", {f.id for f in merged.filaments}),
    )
    _drop_stale_sheet_errata(db, {f.id for f in merged.filaments}, found)
    type_kept(db)
    counts["types"] = _put(
        db, "types", ["id", "name", "base", "trait"], [(t.id, t.name, t.base, t.trait) for t in merged.types], today
    )
    counts["type_values"] = _put(
        db,
        "type_values",
        _TYPE_VALUE_COLUMNS,
        [
            (
                v.type_id,
                v.property,
                v.low,
                v.high,
                v.usual_low,
                v.usual_high,
                v.from_type,
                v.source,
                v.url,
                v.count,
                v.level,
            )
            for v in merged.type_values
        ],
        today,
    )
    _give_up_aliased(db, counts)
    # After the aliases are given up: a filament whose last color became one is then empty too.
    _count_removed(counts, drop_emptied(db))
    # Every source a row names, those kept from earlier runs included, so the credits match the data.
    used = {*merged.used, OFDB, *_named(db)}
    counts["sources"] = _put(
        db, "sources", ["id", "name", "license", "url", "credit"],
        [(s.id, s.name, s.license, s.url, s.credit) for key, s in CREDITED.items() if key in used], today,
    )  # fmt: skip
    return Written(counts)


def write_color_display(db: Connection, folder: Path, today: str, written: Written) -> None:
    """Attach reviewed display data to the final color IDs, after aliases and kept colors are settled."""
    for table, wanted in (
        ("color_names", color_display.name_rows(db, folder / color_display.NAMES_FILE)),
        ("color_swatches", color_display.swatch_rows(db, folder / color_display.SWATCHES_FILE)),
    ):
        written.counts[table] = _put(db, table, [name for name, _ in BY_NAME[table].columns], wanted, today)


def _count_removed(counts: dict[str, tuple[int, int, int, int]], removed: dict[str, int]) -> None:
    """Adds rows removed after a table was written to that table's count of rows removed."""
    for table, gone in removed.items():
        added, changed, missing, already = counts[table]
        counts[table] = (added, changed, missing, already + gone)


def drop_emptied(db: Connection) -> dict[str, int]:
    """Removes each filament no source lists any more whose colors have all gone to other filaments,
    with its sheet's values and errata. A spool names a color, never a filament, so nothing that
    resolved stops resolving; kept, it would be a filament of no colors. Answers how many rows of each
    table went."""
    db.execute("drop table if exists temp.emptied")
    db.execute(
        "create temp table emptied as select id from filaments f where f.missing_since is not null"
        " and not exists (select 1 from colors c where c.filament_id = f.id)"
    )
    counts = {
        "measurements": db.execute(
            "delete from measurements where filament_id in (select id from temp.emptied)"
        ).rowcount,
        "errata": db.execute("delete from errata where filament_id in (select id from temp.emptied)").rowcount,
        "filaments": db.execute("delete from filaments where id in (select id from temp.emptied)").rowcount,
    }
    db.execute("drop table temp.emptied")
    return counts


def type_kept(db: Connection) -> None:
    """Places each filament no source lists any more, kept with its last values, in its type, from its
    material and colors as they were last listed. Its values stay out of the types' defaults, which are
    of the filaments listed now."""
    traits: dict[str, list[list[str]]] = {}
    for row in rows(
        db,
        "select filament_id, traits from colors"
        " where filament_id in (select id from filaments where missing_since is not null)",
    ):
        traits.setdefault(str(row["filament_id"]), []).append(loads(row["traits"]) if row["traits"] else [])
    changes: list[tuple[str | None, str]] = []
    for row in rows(db, "select id, material, type_id from filaments where missing_since is not null"):
        found = placement().place(row["material"], traits.get(str(row["id"]), []))
        type_id = None if found is None else found.id
        if type_id != row["type_id"]:
            changes.append((type_id, str(row["id"])))
    db.executemany("update filaments set type_id = ? where id = ?", changes)


def _store_link_rows(colors: list[tuple[Filament, Color]]) -> list[Row]:
    return [
        (color.id, float(size.diameter), int(size.refill), float(size.weight), link.store, link.url, None, OFDB)
        for _, color in colors
        for size in color.sizes
        for link in size.stores
    ]


def _measurement_rows(filaments: list[Filament]) -> list[Row]:
    return [
        (
            f.id,
            at,
            m.property,
            m.direction,
            _number(m.value),
            _number(m.plus_minus),
            m.unit,
            m.standard,
            m.source,
            _number(m.low),
            _number(m.high),
            int(m.approximate),
            m.made,
        )
        for f in filaments
        for at, m in enumerate(f.datasheet)
    ]


def _put_aliases(
    db: Connection, merged: Merged, colors: list[tuple[Filament, Color]], today: str
) -> tuple[int, int, int, int]:
    """Writes the aliases. An id a listed color has as its own is never an alias: a source that now
    wins it lists it. Answers the counts, with the aliases removed for that, and those retargeted."""
    before = db.total_changes
    db.executemany("delete from color_aliases where alias = ?", [(color.id,) for _, color in colors])
    unaliased = db.total_changes - before
    added, changed, missing, removed = _put(
        db,
        "color_aliases",
        ["alias", "color_id", "source"],
        [(alias, color, source) for alias, (color, source) in sorted(merged.aliases.items())],
        today,
    )
    return added, changed + _retarget(db), missing, removed + unaliased


def _give_up_aliased(db: Connection, counts: dict[str, tuple[int, int, int, int]]) -> None:
    """A kept color whose id is now an alias, a retired source's color that became the listed color it
    is, gives its row up, with its sizes and store links, once every table is written: an id names
    one color, and the alias still finds it. A listed color's id is never an alias (``_put_aliases``)."""
    for table, delete in (
        ("colors", "delete from colors where id in (select alias from color_aliases)"),
        ("sizes", "delete from sizes where color_id in (select alias from color_aliases)"),
        ("store_links", "delete from store_links where color_id in (select alias from color_aliases)"),
    ):
        before = db.total_changes
        db.execute(delete)
        added, changed, missing, removed = counts[table]
        counts[table] = (added, changed, missing, removed + db.total_changes - before)


def _retarget(db: Connection) -> int:
    """Points each alias at a color's own id: an alias whose color's id has itself become an alias, such
    as one a source stopped listing, follows it, so every alias resolves in one step. Answers how many
    changed."""
    changed = 0
    # A chain is as long as the runs that each made one more link; ten is far more than any has.
    for _ in range(10):
        before = db.total_changes
        db.execute(
            """update color_aliases set color_id = (select next.color_id from color_aliases next
                 where next.alias = color_aliases.color_id)
               where color_id in (select alias from color_aliases) and color_id != alias"""
        )
        step = db.total_changes - before
        if not step:
            break
        changed += step
    return changed


def _named(db: Connection) -> set[str]:
    """Every source a row of the catalog names: as its origin, in its ``sources``, or as its own source."""
    named = rows(
        db,
        """select origin source from brands union select origin from filaments union select origin from colors
           union select value from filaments, json_each(filaments.sources)
           union select value from colors, json_each(colors.sources)
           union select value from sizes, json_each(sizes.sources)
           union select source from color_aliases union select source from store_links
           union select source from measurements union select source from errata""",
    )
    return {str(row["source"]) for row in named if row["source"] is not None}


def _put(
    db: Connection,
    name: str,
    columns: Sequence[str],
    wanted: list[Row],
    today: str,
    within: tuple[str, set[str]] | None = None,
) -> tuple[int, int, int, int]:
    """Makes ``name`` hold ``wanted``, changing only the rows that differ. Answers how many rows were
    added, changed, marked missing and removed.

    A row ``wanted`` lacks is marked missing in a table that keeps its rows, and removed from one that
    does not; with ``within``, only rows whose column is one of the values given are removed.
    """
    table = BY_NAME[name]
    if not set(columns) <= {column for column, _ in table.columns}:
        raise ValueError(f"unknown catalog column for {name}")
    key_at = [columns.index(column) for column in table.key]
    have = _held(db, name, columns, key_at, table.kept)
    added, changed, seen = _sort_out(name, columns, key_at, table.kept, have, wanted)
    sets, updates = _updates(columns, table.key, key_at, changed)
    plan = _Plan(
        name,
        columns,
        added,
        updates,
        sets,
        " and ".join(f"{column} = ?" for column in table.key),
        ", ".join("?" for _ in columns),
    )
    if table.kept:
        return _put_kept(db, plan, have, seen, today)
    return _put_plain(db, plan, _removed(table.key, have, seen, within))


@dataclass(frozen=True)
class _Plan:
    """What a write to one table changes: the rows to add, the values to update with, and the parts
    of the statements that write them."""

    name: str
    columns: Sequence[str]
    added: list[Row]
    updates: list[Row]
    #: The ``set`` clause, the ``where`` clause on the key, and one ``?`` for each column.
    sets: str
    where: str
    marks: str


def _put_kept(
    db: Connection, plan: _Plan, have: dict[Row, Row], seen: set[Row], today: str
) -> tuple[int, int, int, int]:
    """Writes into a table that keeps its rows: adds the new, changes the differing and brings back
    the ones marked missing, and marks ``today`` on those no longer wanted."""
    name, where = plan.name, plan.where
    gone = [key for key, old in have.items() if key not in seen and old[-1] is None]
    names = ", ".join([*plan.columns, "missing_since"])
    db.executemany(f"insert into {name} ({names}) values ({plan.marks}, null)", plan.added)
    db.executemany(f"update {name} set {plan.sets}, missing_since = null where {where}", plan.updates)
    db.executemany(f"update {name} set missing_since = ? where {where}", [(today, *key) for key in gone])
    return len(plan.added), len(plan.updates), len(gone), 0


def _put_plain(db: Connection, plan: _Plan, removed: list[Row]) -> tuple[int, int, int, int]:
    """Writes into a table that does not keep its rows: adds the new, changes the differing and
    deletes the keys ``removed``."""
    name, where = plan.name, plan.where
    db.executemany(f"insert into {name} ({', '.join(plan.columns)}) values ({plan.marks})", plan.added)
    db.executemany(f"update {name} set {plan.sets} where {where}", plan.updates)
    db.executemany(f"delete from {name} where {where}", removed)
    return len(plan.added), len(plan.updates), 0, len(removed)


def _held(db: Connection, name: str, columns: Sequence[str], key_at: list[int], kept: bool) -> dict[Row, Row]:
    """The rows ``name`` holds, by key, each as its ``columns`` and, in a table that keeps its rows, its
    ``missing_since``."""
    select = select_columns(name, [*columns, "missing_since"] if kept else columns)
    have: dict[Row, Row] = {}
    for row in db.execute(select).fetchall():
        values = tuple(row[column] for column in columns)
        have[tuple(values[at] for at in key_at)] = (*values, row["missing_since"]) if kept else values
    return have


def _sort_out(
    name: str, columns: Sequence[str], key_at: list[int], kept: bool, have: dict[Row, Row], wanted: list[Row]
) -> tuple[list[Row], list[Row], set[Row]]:
    """The rows of ``wanted`` that ``have`` lacks, those that differ from it (or were marked missing),
    and the keys of all of them. A key ``wanted`` holds twice is an error."""
    added: list[Row] = []
    changed: list[Row] = []
    seen: set[Row] = set()
    for row in wanted:
        key = tuple(row[at] for at in key_at)
        if key in seen:
            raise ValueError(f"{name} would hold {key} twice")
        seen.add(key)
        old = have.get(key)
        if old is None:
            added.append(row)
        elif (old[: len(columns)] != row) or (kept and old[-1] is not None):
            changed.append(row)
    return added, changed, seen


def _updates(
    columns: Sequence[str], key: Sequence[str], key_at: list[int], changed: list[Row]
) -> tuple[str, list[Row]]:
    """The ``set`` clause that changes a row's columns but its key, and each changed row's values for it
    followed by its key."""
    rest = [at for at, column in enumerate(columns) if column not in key]
    sets = ", ".join(f"{column} = ?" for column in columns if column not in key)
    return sets, [(*(row[at] for at in rest), *(row[at] for at in key_at)) for row in changed]


def _removed(
    key: Sequence[str], have: dict[Row, Row], seen: set[Row], within: tuple[str, set[str]] | None
) -> list[Row]:
    """The keys held but not wanted; with ``within``, only those whose column is one of its values."""
    removed = [row_key for row_key in have if row_key not in seen]
    if within is None:
        return removed
    column, parents = within
    at = key.index(column)
    return [row_key for row_key in removed if row_key[at] in parents]


def history(db: Connection) -> History:
    """The colors the catalog has, listed or not, and the other sources' ids for them, as the next
    merge tells its colors from them."""
    colors = {
        str(row["id"]): _kept_color(row)
        for row in rows(
            db,
            """select c.id, c.filament_id, c.name, c.hex, c.origin, c.missing_since, f.name filament,
                 f.material, b.name brand
               from colors c left join filaments f on f.id = c.filament_id left join brands b on b.id = f.brand_id""",
        )
    }
    aliases = {str(row["alias"]): str(row["color_id"]) for row in rows(db, "select alias, color_id from color_aliases")}
    return History(colors, aliases, retired_ids(db))


def retired_ids(db: Connection) -> frozenset[str]:
    """Every id a retired source gave (``drop_retired``); none in a catalog made before they were kept."""
    if not rows(db, "select 1 from sqlite_master where type = 'table' and name = 'retired_ids'"):
        return frozenset()
    return frozenset(str(row["id"]) for row in rows(db, "select id from retired_ids"))


def _kept_color(row: Any) -> Kept:
    """A color of the catalog as the next merge knows it; a left join leaves its filament's and brand's
    columns empty, which read as blank."""
    brand = row["brand"] or ""
    return Kept(
        str(row["id"]),
        str(row["filament_id"]),
        matching.brand_key(brand),
        matching.words([row["filament"] or "", row["material"] or "", row["name"] or ""], brand),
        row["hex"],
        str(row["origin"]),
        row["missing_since"] is not None,
    )


def listed(db: Connection, source: str) -> set[str]:
    """Every color id ``source`` gave the catalog that it still lists: its own colors' and its aliases."""
    own = rows(db, "select id from colors where origin = ? and missing_since is null", source)
    aliases = rows(db, "select alias from color_aliases where source = ? and missing_since is null", source)
    return {str(row["id"]) for row in own} | {str(row["alias"]) for row in aliases}


def credits(db: Connection) -> list[dict[str, Any]]:
    """The sources the catalog holds data from, each with its credit, in the order they win."""
    found = {str(row["id"]): row for row in rows(db, "select * from sources")}
    return [found[key] for key in CREDITED if key in found]
