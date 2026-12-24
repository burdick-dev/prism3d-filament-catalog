"""The catalog's tables in catalog.db: the merged catalog, the data sheet records it reads, and when
each source and each sheet was last checked.

Each row of ``filaments``, ``colors`` and ``sizes`` names the source of each of its values in
``sources``, a JSON object keyed by the value's name (``nozzle`` for ``nozzle_min`` and ``nozzle_max``,
``lab`` for ``lab_l``, ``lab_a`` and ``lab_b``). Lists, such as
``hexes`` and ``traits``, are JSON arrays.
"""

from collections.abc import Iterator, Set
from dataclasses import dataclass
from typing import TYPE_CHECKING

from catalog.storage.sql import identifier, identifiers

if TYPE_CHECKING:
    from sqlite3 import Connection

Column = tuple[str, str]
_COLUMN_TYPES = frozenset(
    {"text", "text not null", "real", "real not null", "integer", "integer not null", "integer not null default 0"}
)


def _column_sql(name: str, kind: str, *, nullable: bool = False) -> str:
    if kind not in _COLUMN_TYPES:
        raise ValueError("invalid catalog SQL column declaration")
    return f"{identifier(name)} {kind.replace(' not null', '') if nullable else kind}"


@dataclass(frozen=True)
class Table:
    name: str
    columns: list[Column]
    key: list[str]
    #: Whether a row its source stops listing stays, marked with ``missing_since``, or is removed.
    kept: bool

    def create(self) -> str:
        columns = ",\n  ".join(_column_sql(name, kind) for name, kind in self.columns)
        key = identifiers(self.key)
        return f"create table if not exists {identifier(self.name)} (\n  {columns},\n  primary key ({key}))"


#: Every table, in the order rows are written. The first columns of brands, filaments and colors are
#: those catalog.db had before the merge, so a migrated file and a new one have the same columns.
TABLES = [
    Table(
        "sources",
        [
            ("id", "text not null"),
            ("name", "text not null"),
            ("license", "text not null"),
            ("url", "text not null"),
            ("credit", "text not null"),
        ],
        ["id"],
        kept=False,
    ),
    Table(
        "brands",
        [("id", "text not null"), ("name", "text not null"), ("origin", "text"), ("missing_since", "text")],
        ["id"],
        kept=True,
    ),
    Table(
        "filaments",
        [
            ("id", "text not null"),
            ("brand_id", "text not null"),
            ("name", "text not null"),
            ("material", "text"),
            ("origin", "text"),
            ("diameters", "text"),
            ("diameter_tolerance", "real"),
            ("density", "real"),
            ("nozzle_min", "real"),
            ("nozzle_max", "real"),
            ("bed_min", "real"),
            ("bed_max", "real"),
            ("chamber_min", "real"),
            ("chamber_max", "real"),
            ("drying_temp", "real"),
            ("drying_hours", "real"),
            ("fan_min", "real"),
            ("fan_max", "real"),
            ("max_flow", "real"),
            ("print_speed_min", "real"),
            ("print_speed_max", "real"),
            ("enclosure", "text"),
            ("min_nozzle", "real"),
            ("shore_scale", "text"),
            ("shore_value", "real"),
            ("data_sheet_url", "text"),
            ("safety_sheet_url", "text"),
            ("discontinued", "integer"),
            ("sources", "text"),
            ("missing_since", "text"),
            # Its filament type (catalog.merge.filament_types), or null when its material names no base.
            ("type_id", "text"),
            # What its maker's data sheet says it is made of, or null when no sheet says.
            ("made_of", "text"),
        ],
        ["id"],
        kept=True,
    ),
    Table(
        "colors",
        [
            ("id", "text not null"),
            ("filament_id", "text not null"),
            ("name", "text"),
            ("hex", "text"),
            ("missing_since", "text"),
            ("origin", "text"),
            ("hexes", "text"),
            ("families", "text"),
            ("transmission_distance", "real"),
            ("lab_l", "real"),
            ("lab_a", "real"),
            ("lab_b", "real"),
            ("ral", "text"),
            ("pantone", "text"),
            ("traits", "text"),
            ("discontinued", "integer"),
            ("sources", "text"),
        ],
        ["id"],
        kept=True,
    ),
    Table(
        "color_aliases",
        [
            ("alias", "text not null"),
            ("color_id", "text not null"),
            ("source", "text not null"),
            ("missing_since", "text"),
        ],
        ["alias"],
        kept=True,
    ),
    Table(
        "color_names",
        [
            ("color_id", "text not null"),
            ("locale", "text not null"),
            ("name", "text not null"),
            ("provenance", "text not null"),
            ("url", "text"),
        ],
        ["color_id", "locale"],
        kept=False,
    ),
    Table(
        "color_swatches",
        [("color_id", "text not null"), ("hex", "text not null")],
        ["color_id"],
        kept=False,
    ),
    Table(
        "sizes",
        [
            ("color_id", "text not null"),
            ("diameter", "real not null"),
            ("refill", "integer not null"),
            ("weight", "real not null"),
            ("empty_spool_weight", "real"),
            ("barcode", "text"),
            ("sku", "text"),
            ("spool_outer_diameter", "real"),
            ("spool_width", "real"),
            ("spool_hole_diameter", "real"),
            ("sources", "text"),
            ("missing_since", "text"),
        ],
        ["color_id", "diameter", "refill", "weight"],
        kept=True,
    ),
    Table(
        "store_links",
        [
            ("color_id", "text not null"),
            ("diameter", "real not null"),
            ("refill", "integer not null"),
            ("weight", "real not null"),
            ("store", "text not null"),
            ("url", "text not null"),
            ("product_id", "text"),
            ("source", "text not null"),
        ],
        ["color_id", "diameter", "refill", "weight", "store"],
        kept=False,
    ),
    Table(
        "measurements",
        [
            ("filament_id", "text not null"),
            ("position", "integer not null"),
            ("property", "text not null"),
            ("direction", "text"),
            # Null for a range or a bound, whose ends low and high give.
            ("value", "real"),
            ("plus_minus", "real"),
            ("unit", "text not null"),
            ("standard", "text"),
            ("source", "text not null"),
            ("low", "real"),
            ("high", "real"),
            # 1 when the source gives the value as approximate.
            ("approximate", "integer not null default 0"),
            # How the test pieces were made: printed, moulded or annealed; null when the source does
            # not say, or the result does not depend on them.
            ("made", "text"),
        ],
        ["filament_id", "position"],
        kept=False,
    ),
    # Every value a source states that the catalog held back, one per value, with why: the errata.
    Table(
        "errata",
        [
            ("filament_id", "text not null"),
            ("position", "integer not null"),
            ("source", "text not null"),
            ("url", "text not null"),
            ("property", "text"),
            ("direction", "text"),
            ("value", "real"),
            ("plus_minus", "real"),
            ("unit", "text"),
            ("quote", "text"),
            ("reason", "text not null"),
            ("kind", "text not null"),
        ],
        ["filament_id", "position"],
        kept=False,
    ),
    # The filament types (issue #49), and each one's default and usual range per setting.
    Table(
        "types",
        [("id", "text not null"), ("name", "text not null"), ("base", "text not null"), ("trait", "text")],
        ["id"],
        kept=False,
    ),
    Table(
        "type_values",
        [
            ("type_id", "text not null"),
            ("property", "text not null"),
            ("low", "real"),
            ("high", "real"),
            ("usual_low", "real"),
            ("usual_high", "real"),
            ("from_type", "text not null"),
            ("source", "text not null"),
            ("url", "text"),
            ("count", "integer"),
            # A level's default, such as enclosure's "recommended"; null for a number's.
            ("level", "text"),
        ],
        ["type_id", "property"],
        kept=False,
    ),
]

BY_NAME = {table.name: table for table in TABLES}

#: What Prism3D's search and pages look rows up by.
INDEXES = """
create index if not exists filaments_brand on filaments (brand_id);
create index if not exists filaments_material on filaments (material);
create index if not exists colors_filament on colors (filament_id);
create index if not exists color_aliases_color on color_aliases (color_id);
"""

OTHER_TABLES = """
create table if not exists sheet_reads (
  filament_id text not null, sha256 text not null, url text not null, record text not null,
  primary key (filament_id, sha256));
-- When each source was last checked, so a run can tell what is stale.
create table if not exists checks (source text primary key, checked_at text not null);
-- When each filament's sheet was last fetched, the sha256 it had and, when it could not be fetched or
-- read, why: a run fetches only the stale ones, and reads again only those that changed. held_back is
-- why a sheet was held back whole, no value read from it, as ERRATA.md lists it. unlinked is the day
-- a snapshot stopped linking the sheet while too many others went with it: the check is kept, but
-- publishes no erratum, until the sheet is linked again or the next run forgets it. held_sha256 is
-- the sha256 of a sheet held back whole, so a run reads it again from the cache with the readers it
-- has then (catalog.datasheets.refresh), while sha256 stays the one the filament's record was read from.
create table if not exists sheet_checks (
  filament_id text not null, url text not null, checked_at text not null, sha256 text, failure text,
  held_back text, unlinked text, held_sha256 text, primary key (filament_id, url));
-- Every id a retired source gave, a color's own or an alias, kept when its rows were removed: no
-- color takes one again, so a spool saved with it finds nothing rather than another color.
create table if not exists retired_ids (id text primary key, source text not null);
"""

#: Columns added to the tables outside ``TABLES`` since they were made: (table, column, type).
OTHER_COLUMNS = [
    ("sheet_checks", "held_back", "text"),
    ("sheet_checks", "unlinked", "text"),
    ("sheet_checks", "held_sha256", "text"),
]

#: Columns a table had and has no more: (table, column). FilamentColors.xyz's swatches, a printed
#: sample's hex, transmission distance, photos and page, which no source gives since it was retired.
DROPPED_COLUMNS = [
    ("colors", column)
    for column in (
        "measured_hex",
        "measured_transmission_distance",
        "measured_front_photo",
        "measured_back_photo",
        "measured_url",
    )
]

SCHEMA = ";\n".join(table.create() for table in TABLES) + ";\n" + OTHER_TABLES + INDEXES


def statements() -> list[str]:
    """``SCHEMA`` one statement at a time, so it runs inside a transaction a caller holds."""
    return [statement.strip() for statement in SCHEMA.split(";") if statement.strip()]


def migrate(db: Connection) -> None:
    """Brings a catalog.db made before the merge to these tables: renames the column that marked what
    the Open Filament Database stopped listing, adds every new column and table, drops the columns
    ``DROPPED_COLUMNS`` names, and names the Open Filament Database as the origin of every row it had.
    Does nothing to a catalog already migrated."""
    for table in TABLES:
        _migrate_table(db, table)
    for statement in statements():
        db.execute(statement)
    _other_columns(db)


def _migrate_table(db: Connection, table: Table) -> None:
    """Brings one of ``TABLES`` that a catalog.db has to its columns; nothing for one it lacks."""
    have = _columns(db, table.name)
    if not have:
        return
    for statement in _column_migrations(table, have):
        db.execute(statement)
    _loosen(db, table)


def _column_migrations(table: Table, have: Set[str]) -> Iterator[str]:
    name_sql = identifier(table.name)
    if "missing_from_ofdb_since" in have:
        yield f"alter table {name_sql} rename column missing_from_ofdb_since to missing_since"
        have = (have - {"missing_from_ofdb_since"}) | {"missing_since"}
    for name, kind in table.columns:
        if name in have:
            continue
        yield f"alter table {name_sql} add column {_column_sql(name, kind, nullable=True)}"
        if name == "origin":
            yield f"update {name_sql} set origin = 'ofdb' where origin is null"


def _loosen(db: Connection, table: Table) -> None:
    """Rebuilds a table whose catalog.db copy holds a column ``not null`` that may now be null, as
    measurements' value became for a range: SQLite cannot alter a column's constraint in place."""
    strict = {
        str(row["name"])
        for row in db.execute('select name, "notnull" from pragma_table_info(?)', (table.name,)).fetchall()
        if row["notnull"]
    }
    if not strict & {name for name, kind in table.columns if "not null" not in kind}:
        return
    have = _columns(db, table.name)
    name_sql, old_sql = identifier(table.name), identifier(f"{table.name}_before")
    columns = identifiers(name for name, _ in table.columns if name in have)
    for statement in (
        f"alter table {name_sql} rename to {old_sql}",
        table.create(),
        f"insert into {name_sql} ({columns}) select {columns} from {old_sql}",
        f"drop table {old_sql}",
    ):
        db.execute(statement)


def _other_columns(db: Connection) -> None:
    """Adds ``OTHER_COLUMNS`` a catalog.db lacks, and drops the ``DROPPED_COLUMNS`` it still has."""
    for statement in _other_column_migrations(db):
        db.execute(statement)


def _other_column_migrations(db: Connection) -> Iterator[str]:
    for name, column, kind in OTHER_COLUMNS:
        if column not in _columns(db, name):
            yield f"alter table {identifier(name)} add column {_column_sql(column, kind)}"
    for name, column in DROPPED_COLUMNS:
        if column in _columns(db, name):
            yield f"alter table {identifier(name)} drop column {identifier(column)}"


def _columns(db: Connection, table: str) -> set[str]:
    return {str(row["name"]) for row in db.execute("select name from pragma_table_info(?)", (table,)).fetchall()}
