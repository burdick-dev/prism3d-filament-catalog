# Prism3D filament catalog

Filament values taken from makers' own technical data sheets: print settings, density and test
results such as tensile strength and heat deflection. It fills what the open filament databases
lack. [Prism3D](https://github.com/burdick-dev/prism3d) reads it, and ranks a maker's own sheet
above every open catalog.

## The data

`catalog.db` is the catalog's reference dataset: a [DoltLite](https://github.com/dolthub/doltlite)
file, SQLite with Dolt's commits, branches and diffs. It holds what the
[Open Filament Database](https://openfilamentdatabase.org) lists, kept even when OFDB stops listing
it, and one data sheet record per filament, keyed by its OFDB id. Every change to it is a Dolt
commit, so `dolt_log`, `dolt_diff_<table>` and `dolt_history_<table>` answer what was known and
when. Each record names the sheet it came
from (address, title, version, SHA-256 and the day it was read), and every result keeps the row it
was read from as `source_quote`. Property names, units and directions follow the Open Filament
Database's `mechanical` entries, so a record can go upstream as it is.

`uv run catalog-gather dist/datasheets.json` gathers every data sheet record into the one file
Prism3D's current image build reads: `{version, license, records}`.
[schema/record.schema.json](schema/record.schema.json) describes a record.

A `catalog-<version>` tag publishes the catalog to `ghcr.io/burdick-dev/filament-catalog`:
`catalog.sqlite.gz`, a plain SQLite copy without Dolt history, and the same catalog as gzipped
JSONL of JSON-LD records (`index.jsonl.gz`, `brands/<id>.jsonl.gz`), with a `manifest.json` of
hashes.

`collect.yml` refreshes OFDB into `catalog.db` and opens a pull request that merges itself once
`check`, `verify` and `guard` pass. `guard` fails a change that does not descend from main's Dolt
commit or removes a brand, filament or color.

## Reading sheets

The code is Python 3.13, run with [uv](https://docs.astral.sh/uv/). DoltLite takes the place of
the library behind Python's `sqlite3`, so it needs a Python that links libsqlite3 dynamically, such
as Homebrew's, Nix's, a Linux distribution's or `actions/setup-python`'s; uv's own downloads link it
in, so the project asks uv for a system Python. Point `UV_PYTHON` at one if uv finds none.

```sh
uv sync
uv run catalog-scrape path/to/ofdb/all.json "Bambu Lab"
git show main:catalog.db > ../base.db && uv run catalog-guard ../base.db
uv run catalog-collect path/to/ofdb/all.json        # refresh OFDB into catalog.db
uv run catalog-publish dist/catalog 2026.12.12       # the files a catalog-* tag publishes
uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest
```

Sheets are read with [pdfplumber](https://github.com/jsvine/pdfplumber): its text in the order the
page draws it, and each piece of text with where it sits.

The sheets are the ones the Open Filament Database links, and, for a filament it links none for,
one we found on the maker's own site, listed in `targets/<brand>.json` with the page it was found
on, so the link can be sent upstream. The database's link wins once it has one. A sheet we found
passes the same checks, and is held back the same way when its title is not the filament's. They are fetched one at a time with a
pause between them. A run replaces a filament's record when its sheet is read, and keeps the old
record when it is not, so a site being down loses nothing. A run is one Dolt commit.

A sheet is held back, and reported, when:
- its template is not one a reader knows,
- its title is not the filament it is linked from (the database sometimes links a sibling's
  sheet, such as PLA Basic's for PLA Basic Gradient).

**Only printed test pieces.** Results from injection-molded bars are not kept: they overstate what
a printed part does. A result that depends on how its test piece was made (tensile, flexural,
impact, elongation, heat deflection, Vicat) is kept only when the sheet or its table says the
pieces were printed, and `specimen` quotes where it says so. Otherwise it is listed under
`excluded`. Properties of the plastic itself (density, melt flow, melting point, glass transition,
crystallization, water absorption) do not depend on a test piece and are kept either way.

A row is left out, under `unparsed`, when it is not an exact result: a bound such as
"> 650%", a value without a unit, or a repeated row. Nothing is guessed.

**Every value is checked, not by a person.** `src/catalog/checks.py` runs on every value as it is read,
and again in CI on every pull request (`uv run catalog-verify path/to/ofdb/all.json`), against the
sheet fetched again:

1. A result's quote is in the sheet's text, word for word, and so is the specimen's.
2. The quote holds the result: its value, its ±, its unit, and its direction when it has one.
3. Every value, settings included, is within what that property can be for a filament, and a
   ± is not larger than its value.
4. A result agrees with the Open Filament Database's where both have the same one.

A result that fails moves to `unparsed` with why, such as "(held back: ± 1430 is larger than the
value)"; a setting that fails becomes `null`. In CI a failing value fails the run, so it never
reaches `main`. The checks do not depend on the reader that took the value, so they hold for
Claude's readings as well as a brand reader's. They catch a value that is not on the sheet, or not
where its quote says; they cannot catch a sheet that is itself wrong within bounds.

Some sheets' text reads a table a column at a time, or runs a chart's numbers into its rows.
`src/catalog/layout.py` rebuilds those tables from where their text sits on the page: a table is found by
its header, a cell is text that starts where a header column starts, and a label the sheet wraps
is one row. Such a result's `source_quote` lists its cells apart by " | ", and each one must be in
the sheet's text.

A sheet is taken for a filament when its title names it, or when the maker's own file name does:
Bambu serves PLA Basic's sheet as `Bambu_PLA_Basic_Gradient_Technical_Data_Sheet.pdf`.

Every maker's results go through one shared row reader, `src/catalog/rows.py`. It takes a row apart
wherever its columns sit: the label (named from `src/catalog/vocabulary.py`), direction, test standards,
test conditions such as "50 mm/min" or "@ 23 °C", the unit, and what is left, which must be exactly
one result, or one per column where the maker's table has a column per direction. A brand's reader
only finds the sheet's tables and says how to read them.

| Brand | Reader | Templates |
|---|---|---|
| Bambu Lab | `src/catalog/bambu.py`, `src/catalog/bambu_tds.py` | Technical Data Sheet V1.0 to V4.0; the newer "TDS of Bambu …" sheets |
| Fiberlogy | `src/catalog/fiberlogy.py` | Technical Data Sheet with a text layer; results only from its "3D printed" page |
| 3DXTech | `src/catalog/threedxtech.py` | TDS Rev 1.0 to 3.1 with "Printed Specimen Conditions"; results keep no direction |

Some makers publish sheets that are pictures of text, with no text layer: 19 of Fiberlogy's 30.
No reader can take values from those yet; they are left for the long tail.

Brands with many sheets get a reader of their own. The long tail, makers with a handful of sheets
each, will be read by Claude, and kept only where each value's `source_quote` appears word for word
in the sheet's text and holds that value. Both go through the same checks.

## License

MIT, for this collection, its format and its code. The values are the makers' own published
measurements; each record links the sheet it came from, and the makers are credited wherever the
data is shown.
