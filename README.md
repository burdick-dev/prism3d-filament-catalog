# Prism3D filament catalog

[![Codecov](https://codecov.io/gh/burdick-dev/prism3d-filament-catalog/graph/badge.svg?branch=main)](https://codecov.io/gh/burdick-dev/prism3d-filament-catalog)
[![Semgrep](https://github.com/burdick-dev/prism3d-filament-catalog/actions/workflows/semgrep.yml/badge.svg)](https://github.com/burdick-dev/prism3d-filament-catalog/actions/workflows/semgrep.yml)
[![repowise: Ask this codebase](https://api.repowise.dev/badge/wiki/burdick-dev/prism3d-filament-catalog.svg?label=ask)](https://repowise.dev/repo/burdick-dev/prism3d-filament-catalog?src=badge_ask)

The filament catalog [Prism3D](https://github.com/burdick-dev/prism3d) reads: every brand, filament
and color the open filament catalogs list, merged into one, with makers' own technical data sheets
over them. Data sheets give what the open catalogs lack: print settings, density and test results
such as tensile strength and heat deflection. Every value names the source it came from.

## The data

`catalog.db` is the catalog's reference dataset: a [DoltLite](https://github.com/dolthub/doltlite)
file, SQLite with Dolt's commits. A run writes in one transaction and one Dolt commit, and the file
keeps no other commit but its creation: **git is its history.** Every version merged to main is in
git, so `git show <rev>:catalog.db > then.db` gives the catalog as it was then, to query with SQL.

A run squashes after it commits (`catalog.storage.dolt.squash`): it writes the rows its commit holds
to a new file, checks that every table holds the same rows, and puts it in `catalog.db`'s place, in
about a second. A Dolt commit never changes the ones before it, so a file that kept them would keep
every version of every row, about 4 KB a changed row, with removing rows adding a version rather than
freeing one. Kept so, the file had grown to 61 MB by 2026-12-15, for 21 MB of rows. Git keeps each
squashed version as a delta of the one before, tens of kilobytes for a day's changes.
`uv run catalog-rebuild` squashes a catalog a person committed to by hand.

### Sources

Only openly licensed sources are used. When more than one has a value, the first listed here wins
([ADR 0016](https://github.com/burdick-dev/prism3d/blob/main/docs/adr/0016-merged-filament-catalog.md)):

| Source | `sources` id | License | What is read |
|---|---|---|---|
| Makers' technical data sheets | `maker` | MIT | the sheets the Open Filament Database links, and those in `targets/`, for every brand with a reader (below); for a filament with neither, the "Specifications" of its page in the maker's own store, for a brand whose store pages are read; read into `sheet_reads` |
| [Open Filament Database](https://openfilamentdatabase.org) | `ofdb` | MIT | `all.json` from its API |
| [OpenPrintTag](https://openprinttag.org) | `openprinttag` | MIT | every YAML file in its database repository's `data/brands`, `data/materials` and `data/material-packages` |

The Open Filament Database is the base. OpenPrintTag fills the values it lacks and adds the colors it
lacks; a maker's sheet then replaces each value it states. A maker's store page is read as its sheet
only for a filament that has no sheet, so a maker's PDF data sheet ranks first, then its store page,
then the Open Filament Database, then OpenPrintTag. A sheet's results are taken one property
and direction at a time. The Open Filament Database's results are first given the names our readers
use: its `yield_strength` is `tensile_strength_yield`, and its `impact_strength` is
`izod_impact_strength` where the row it quotes says Izod.

**Retired sources.** [FilamentColors.xyz](https://filamentcolors.xyz) (`filamentcolors`) was read
until 2026-12-12. Its swatches name a brand, a material and a color, but no product, so the merge
made up a filament named for the bare material for most of them, such as Bambu Lab "PLA", which no
maker sells. We retire a source because we stopped trusting it, so nothing it made is kept: every
brand, filament and color it made, with their sizes and store links, and every id it gave, an alias
included, is removed (`catalog.storage.tables.drop_retired`), unlike what a source we still read
stops listing. A value it gave a row another source made is cleared, and a brand it made that such
a filament names takes that filament's source. Nothing it gave is published: no swatch photos, and
no credit. Collect and scrape both remove it before they write, and `catalog-publish` refuses a
catalog that still holds any of it. The ids it gave are kept in `retired_ids`, so none names a color
again: a source that later gives one of them for a color takes its own key's id instead.

The same color is recognized across sources as Prism3D recognized it when it merged them itself:
brands by their letters and digits, without a last word "3D", "Filament" or "Filaments" ("eSUN 3D" is
"eSUN"; "Raise3D" keeps its "3D"); colors by the words of their material, product and color names
(lower case, "grey" as "gray", without the brand's words or words such as "filament" and "1.75mm"),
or by one's words being within the other's and their hexes within 60 of each other, summed over the
three channels. A color that matches nothing is added to the filament whose name it fits best, or to
a new filament. A brand the Open Filament Database lists with no filaments still takes another
source's filaments of it. The ids of what only another source has are made from the brand's whole
name, so the ending dropped for matching changes none. eSUN is named "eSUN", as it names itself,
not "eSUN 3D". Resins are left out.

Stock and price are never stored: they change by the hour and differ by store and region. Store
links are kept, so they can be looked up live.

### Errata

Every value the catalog held back from a maker's sheet is published, never dropped: one row per
value in the `errata` table, which ships in `catalog.sqlite`, and in [ERRATA.md](ERRATA.md), grouped
by brand, then filament. Each names its filament, the sheet or store page it came from (`url`, and
`source`, `maker`), the property, direction (`XY`, `Z` or none), value, ± and unit when the row
could be read (a bound such as "> 650%" has none), the sheet's row word for word as `quote` (none
for a setting, which keeps no quote), why in `reason`, and its `kind`:

| `kind` | Held back because | Such as |
|---|---|---|
| `failed_check` | it failed a check (below, *Every value is checked*) | a quote not in the sheet, a value not in its quote, a value outside what the property can be, a ± larger than its value, a result the Open Filament Database gives otherwise; a setting out of range, such as a 600 °C nozzle |
| `doubted` | its reader doubts the sheet's statement it depends on (`DOUBTS` in `src/catalog/datasheets/readers/__init__.py`) | Overture's ABS results, whose pieces the sheet says were printed at 205 °C, outside its own 245–265 °C |
| `excluded_by_rule` | a rule leaves it out | Prusament's Vertical xz results; another product's table; a repeated row; a row that is not one result, such as a value without its unit; a row whose numbers its reader cannot tell apart |

A row the shared row reader takes no result from says why (`why_unread` in
`src/catalog/datasheets/rows.py`): the piece did not break, the row gives no number, no unit or no
load, its unit is one the reader does not take, its number has a gap in it, or it gives several
numbers, units or loads. A row held back before that, as "not one result: …", says so until its sheet
is read again.

A record keeps them as `held_back` (one per value, beside the `unparsed` and `excluded` notes it
always had), set as the sheet is read: the reader, the row reader and the checks each add the values
they hold back, with why. A record read before held-back values were kept has none until its sheet
is checked again (a run by hand with `stale-days` 0 reaches every sheet at once). The `errata` rows
are the records' `held_back` for the filaments the merge has, replaced when a record is (by `catalog-scrape` too, for the records it reads, so ERRATA.md never waits for the next collect); a value the
merge itself passes over, such as a sheet's value that another source's beats, is not an erratum.

A whole sheet gives one row of its own, after its filament's values, with no property, value or
quote: its `url`, why in `reason`, and one of three kinds. The record the filament had before is kept,
its values still in the catalog, so `reason` ends by saying so, and from what sheet and day.

| `kind` | The sheet | Such as |
|---|---|---|
| `sheet_held_back` | was held back whole, no value read from it, as `sheet_checks.held_back` records it | no text layer, a brochure for several products or a template no reader knows, its title another product's, a store page with no specifications |
| `not_fetched` | could not be fetched when last checked (`sheet_checks.failure`) | a 404, a transfer that broke, a store that was busy |
| `not_read` | was fetched, but its reader failed on it | a reader that raised on an odd layout |

A check that fails keeps why the sheet was held back before, so one sheet may give both. A sheet that
fails again the same way, not fetched or not read, keeps the words of its first failure until a check
clears it, since a failure's words vary from run to run (which of a busy site's sheets was asked
first); a sheet beginning or ceasing to fail, or failing the other way, is committed on its own, and
so is one the site now says is gone (HTTP 404 or 410) after it failed to answer, as a timeout. A
collect, `--no-sheets` too, forgets the checks of sheets no filament links any more, as one whose link
moved to our own entry (`targets/`), so no erratum names a sheet that is not the filament's; a current
sheet the run did not reach keeps its check; a snapshot that would unlink more than a quarter of the
checked sheets before the run, and more than ten, is more likely broken, and forgets none, with a
warning: it marks their checks `unlinked` instead, which keeps them but publishes no erratum from
them, until their sheets are linked again or a later run forgets them. A filament the merge no
longer has loses the whole sheets' errata no check gives now, and keeps its values' errata, as it
keeps its record. A scrape publishes the errata of only the filaments the catalog lists under the
brand it scraped, compared as the merge matches brands (a reader's "eSUN 3D" is the catalog's
"eSUN"). A failure's words are published without any address's query or fragment, whatever its
scheme, and cut at 300 characters, since a site chooses some of them (where a refused
redirect led, an error's message); `sheet_checks` keeps them whole. They come
from `catalog.storage.sheet_errata`, which ERRATA.md lists apart, under *Sheets held back whole* and
*Sheets not fetched or read*, the filaments the catalog lacks included; the table has rows only for
the filaments it has. A scrape replaces the errata of every filament whose sheets it checked. They
are what a workflow reads to open an issue for a broken link or a sheet no reader can read. Prism3D
refuses an `errata.kind` it does not know, so the Prism3D that first pins a catalog with these kinds
must know them.

ERRATA.md ends with the filaments no source lists a color of, by brand, which are held back from what is
published (below, *Publishing*). They are not in the `errata` table: that holds what a maker's sheet
states, and it ships to Prism3D, which these do not reach. Each says what to look at first, by a fixed
rule: colors its source is missing, an entry that may repeat another of its brand's filaments of the same
material, or one named for a color. They are what to send to the source that lists them (#164), and
`catalog-triage` opens no issue for them.

ERRATA.md is generated, never edited by hand: `catalog-collect` and `catalog-scrape` write it from
the catalog they leave, so each collect pull request carries it with `catalog.db`, and CI's `guard`
job runs `uv run catalog-errata --check`, which fails a change whose ERRATA.md is not the one its
`catalog.db` makes. `uv run catalog-errata` writes it again. A catalog of another name, such as `other.db`, has its own report beside it, `other.ERRATA.md`.

Most errata are held back on purpose. `uv run catalog-triage` sorts out the ones a person could act
on, by fixed rules: a link to check, a suspect value to review, or a reader to improve. Each finding
is one maker and one cause, under a key that does not change from run to run. A cause that is only a
few of a maker's rows is listed apart, and what is held back on purpose is counted by reason, so a
reason sorted wrongly shows. [triage.yml](.github/workflows/triage.yml) runs it each week and puts
the report in the run's summary. It changes neither the catalog nor any source.

With `--issues` it also keeps one issue of this repository for each finding, labelled `errata`, as
Dependabot keeps one pull request for each update:

- An open issue is brought up to date in place. Its ticks are kept, and it gets a comment only when
  something new is on it. It is closed when nothing on it is left.
- Close one as **not planned** to settle what it lists for good. Only something new for that maker
  and cause opens another.
- Close one as **completed** when it is fixed. It is reopened if an item is still there once its sheet
  was read again, or if a new one comes.
- Five are open at most: a run opens or reopens one only where there is room, links first, then
  values, then readers. The rest wait until one is closed. Only the workflow's own issues count.

With `--look` too, as the workflow runs it, a link to check comes with what the maker's own pages say,
under it. The filament's pages in the maker's store are read, and the page of data sheets they lead to:

- whether they link the same sheet, or which other one they link;
- **suggested**, a sheet there whose title or file name is the filament's, matched as a collect does.

These are hints: open the page before using one. A maker linking a sheet does not make it the
filament's (see [Decided by hand](#reading-sheets)). What was found is kept in the issue,
and looked up again after 30 days. Pages are asked for at collect's pace, for 30 minutes a run at most.

Where the runner has our own language model (`LLM_ROUTER_URL`, `LLM_ROUTER_API_KEY` and
`LLM_ROUTER_CA_FILE`, on the aurora runners), it is given the filament's page and its sheet, and asked
whether they are the same material (`src/catalog/triage_model.py`). Its guess is shown as one, and only
with quotes that are in the page or the sheet word for word, whichever hyphens and quotation marks it
writes; without any it is dropped, and the run's log says so. It decides nothing: an entry in
`decisions/` does. It is not asked about a page whose title names another material or filler than the
filament's, as a carbon fiber PLA's linked for a plain one: the issue says so instead. No paid model is
asked in its place: when ours does not answer, the issue comes without a guess, and the next run asks
again.

`--dry-run` says what it would do to the issues, and does none of it.

To look into one of these issues with a coding agent, have it follow the
[investigate-issue](.agents/skills/investigate-issue/SKILL.md) skill for the issue's number. It posts the
evidence and a suggested resolution for each item as a comment on the issue, for a person to decide on, and
keeps their decision there. It changes nothing else.

Two more carry out what they decide, when asked: [record-decision](.agents/skills/record-decision/SKILL.md) puts
it in `decisions/`, `targets/` or `discontinued.json`, and
[contribute-upstream](.agents/skills/contribute-upstream/SKILL.md) sends values and corrections to the Open Filament
Database (#164).

The weekly [upstream workflow](.github/workflows/upstream.yml) sends the clear values by itself: empty
fields only, one pull request a maker, from the operator's account. A value counts as clear by the rules of
[clear.py](.agents/skills/contribute-upstream/scripts/clear.py), which were tried on the results a person had checked
before. The others are listed in an issue here. It needs an environment named `upstream`, limited to `main`, with the
secret `UPSTREAM_TOKEN`: a classic token of the operator's with only the `public_repo` scope, since GitHub's narrower
tokens cannot open a pull request on a repository their owner is no member of. Started by hand, it opens nothing
unless `dry-run` is turned off, and then one pull request unless `most` says more. The scheduled run sends as many as
the repository variable `UPSTREAM_SCHEDULED` says, and none without it. A week has at most ten (`WEEKLY` in the workflow), runs started by
hand and pull requests still open included.

### Filament types

Each filament is placed in a type, so a gap in its settings can be filled with its type's default and
a value far from its type's usual range can be marked (#49). A type is a base material plus the one
printing trait that changes how it prints most: PLA, PLA-CF, Silk PLA, LW-PLA, PETG-HF, Glow TPU,
PLA Support.

- **The types** are listed by hand in [types.toml](src/catalog/merge/filament_types/types.toml):
  each base, and the traits that make a type with it. The first list took a base, and a base plus
  one trait, when at least 3 catalog filaments fit it; a type is added or removed there by hand.
- **The traits** come from the colors' `traits`, taking those more than half of a filament's colors
  share: CF (`contains_carbon_fiber`), GF (`contains_glass_fiber`), Wood (`contains_wood`), LW
  (`foaming`), Glow (`glow`, `glow_in_the_dark`), Additive (`glitter`, `imitates_marble`,
  `imitates_stone`), HF (`high_flow`, `high_speed`), Silk and Matte. Traits that only change the
  look, and `contains_carbon` (powder, not fibers), make none. With several, the first in that order
  wins, so "Matte High Speed PLA" is PLA-HF; a trait that makes no type with the base is passed
  over, down to the base's own type.
- **Materials** that mean a base without being one, such as rPLA, ePLA, PLA+, "PETG Carbon Fiber" or
  Nylon, are listed in [materials.toml](src/catalog/merge/filament_types/materials.toml), with the
  trait the name says, if any. Names that mean no one base (A350, "TPU / TPE", Support) are listed
  there as untyped, and their filaments get no type. A material in no list is untyped too, and
  `catalog-collect` names it, so the collect pull request shows it. The type is only a placement:
  `material` stays as the sources give it, but for breakaway supports.
- **Breakaway supports** are listed by the material they support, as Bambu Lab's printers name them:
  `material` is that material's code with `-S`, and the type is its base with the Support trait.
  Bambu Lab's Support for PLA is PLA-S and PLA Support; Support for PA/PET is PA-S; Polymaker's
  PolySupport for PA12 is PA12-S. The name says the material, after "for"; a support whose name
  says none, such as Raise3D's Industrial PET Support, is for the material its sources give. This
  takes the place of what the sources say, which is wrong for these: the Open Filament Database
  calls every Bambu Lab and Polymaker support PVA, and OpenPrintTag "Support". PVA, BVOH and HIPS
  stay materials of their own. Each support's colors stay with it: a support's color joins only the
  brand's support of the same code whose name it names (every word of that name but words naming a
  material, as the Open Filament Database's "PVA" in "PVA PolySupport for PA12"), the closest name
  first, or else a filament of its own; no other filament takes them
  ([supports.py](src/catalog/merge/supports.py)).
- **What a filament is made of** is `made_of`, when its maker's data sheet says: Bambu Lab's Support
  for ABS is ABS-S, made of HIPS. Bambu Lab's and Snapmaker's sheets say it in their Composition
  row, and Prusament's in its Chemical Name row; the chemical name is given as the material it
  names, "Polylactic acid" as PLA, fillers left out, and a name that names none as the sheet writes
  it ([composition.py](src/catalog/datasheets/composition.py)).

`type_values` holds each type's default and usual range for `nozzle`, `bed`, `chamber`,
`print_speed`, `drying_temp`, `drying_hours`, `density`, `glass_transition` and
`melting_temperature`, and whether it needs an enclosure (`enclosure`, whose default is a `level`:
`required`, `recommended` or `not_needed`); never strength or other results. Each comes, first
found, from:

1. the hand-written table, [values.toml](src/catalog/merge/filament_types/values.toml), for the type,
   each value naming the page that states it (`source` `table`, and `url`) and quoting it, the
   quote stating each number the entry gives (a test checks that). [The quotes
   workflow](.github/workflows/quotes.yml) runs `catalog-quotes` weekly: it fetches each page
   and keeps one issue open while a quote is no longer on its page, or a page cannot be fetched;
   it never changes the table;
2. the type's own filaments: the median of each end as the default, and the middle 95% of their
   values as the usual range (`source` `catalog`, and `count`, how many filaments state it);
3. the same two for the type's base, so PLA-Wood without a drying value takes PLA's.

A trait type's own value replaces its base's only when it comes from the table, or from at least
three of its filaments, and never takes away what the base has: PLA-CF's few filaments do not move
PLA's bed temperature, and an ABS-CF table or catalog saying an enclosure is `not_needed`, or a
setting none, leaves ABS's `recommended` or value. A trait type's own value from fewer filaments
still fills a property its base has nothing for.

An enclosure's catalog default is the level most of the type's filaments that state one give, the
strictest on a tie.

`from_type` names the type the value was taken for, so it reads "default for PLA". A table entry
without a usual range takes the catalog's, widened to cover the table's default, so a type's own
default is never unusual for it. A range the table gives for a single value (drying, density, glass
transition, melting point), such as PLA's density of 1.21–1.43 g/cm³, widens the catalog's usual
range to cover it, and the default is the catalog's median (`source` `catalog`, with the table's
`url`): a reference's narrow range never marks more makers' values unusual than the catalog would.
The table can say a setting is not needed, such as a heated chamber for PLA, or that a plastic has
none, such as ABS's melting point: a row with no `low`, `high` or usual range.

A filament no source lists any more keeps its type, placed from its material and colors as they
were last listed; its values stay out of the types' defaults.

For hardness and mechanical strength, see the [type-reference evidence and proposal](docs/mechanical-type-references.md).

### Tables

| Table | One row per | Holds |
|---|---|---|
| `sources` | source the catalog took something from | `name`, `license`, `url`, and `credit`, the text to show wherever its data is shown |
| `brands` | brand | `name`, `origin` (the source that lists it), `missing_since` |
| `filaments` | filament | `brand_id`, `name`, `material`, `origin`, `diameters`, `diameter_tolerance`, `density`, `nozzle_min`/`max`, `bed_min`/`max`, `chamber_min`/`max`, `drying_temp`, `drying_hours`, `fan_min`/`max`, `max_flow`, `print_speed_min`/`max`, `enclosure`, `min_nozzle`, `shore_scale`, `shore_value`, `data_sheet_url`, `safety_sheet_url`, `discontinued`, `sources`, `missing_since`, `type_id` (its filament type, or none), `made_of` (what its data sheet says it is made of, or none) |
| `colors` | color | `filament_id`, `name`, `hex`, `hexes`, `families`, `transmission_distance`, `lab_l`/`a`/`b`, `ral`, `pantone`, `traits`, `discontinued`, `origin`, `sources`, `missing_since` |
| `color_aliases` | id another source gives a color | `alias`, `color_id`, `source`, `missing_since` |
| `color_names` | reviewed display name for a color and locale | `color_id`, `locale`, `name`, `provenance` (`manufacturer` or `catalog_translation`), `url` |
| `color_swatches` | reviewed display swatch for a named color with no sourced HEX | `color_id`, `hex` (approximate `#RRGGBB`, display only) |
| `sizes` | way a color is sold | keyed by `color_id`, `diameter`, `refill`, `weight`; `empty_spool_weight`, `barcode`, `sku`, `spool_outer_diameter`, `spool_width`, `spool_hole_diameter`, `sources`, `missing_since` |
| `store_links` | store selling a size | the size's key, `store`, `url`, `product_id` (the store's own id, when a source gives it), `source` |
| `measurements` | test result of a filament | `filament_id`, `position`, `property`, `direction`, `value` (null for a range or a bound), `plus_minus`, `unit`, `standard`, `source`, `low` and `high` (a range's ends, or a bound's one), `approximate` (1 for "~160 °C"), `made` (`printed`, `moulded`, `annealed`, or null when the source does not say, or the result does not depend on its test piece) |
| `errata` | value a sheet states that the catalog held back, or a whole sheet held back or not fetched or read | `filament_id`, `position`, `source` and `url` (the sheet or store page it came from), `property`, `direction`, `value`, `plus_minus` and `unit` (when the row could be read), `quote` (the sheet's row, word for word), `reason` and `kind` (below) |
| `types` | filament type | `id` (such as `pla-cf`), `name` (`PLA-CF`), `base` (`PLA`), `trait` (`CF`, or none for the base's own) |
| `type_values` | type's setting or property | `type_id`, `property`, `low` and `high` (the default: a range's ends, or one value twice), `usual_low`/`usual_high`, `from_type`, `source` (`table` or `catalog`), `url` (the table's), `count` (the catalog's), `level` (`enclosure`'s default) |
| `sheet_reads` | data sheet record | `filament_id`, the sheet's `sha256` and `url`, and the `record` as JSON |
| `checks` | source | `checked_at`, the day a committed collect run last fetched it |
| `sheet_checks` | filament's sheet | `filament_id`, `url`, `checked_at` (the day a committed run last fetched it), the `sha256` it had then, `failure`, why it could not be fetched or read that day, and `held_back`, why it was held back whole when last read |
| `retired_ids` | id a retired source gave | `id`, `source`; none names a color again (above, *Retired sources*) |

A data sheet record names the Open Filament Database filament it is for and the sheet it came from
(address, title, version, SHA-256 and the day it was read), and every result keeps the row it was
read from as `source_quote`. Property names, units and directions follow the Open Filament
Database's `mechanical` entries, so a record can go upstream as it is. A record whose filament the
merged catalog lacks is left out of the merge and reported.

Temperatures are °C, sizes and diameters millimeters, weights grams, speeds mm/s, flow mm³/s, fan
percent, density g/cm³ and drying hours. `sources` is a JSON object naming each value's source by the
value's name: `nozzle` for `nozzle_min` and `nozzle_max`, `drying` for both drying columns,
`shore_hardness` for both Shore columns, `lab` for the three Lab columns and `datasheet` for the
filament's measurements. `diameters`, `hexes`,
`families` and `traits` are JSON arrays. `families` are the broad colors of `hex` and `hexes`
(red, orange, yellow, green, blue, purple, black, white, gray), for a color filter. Indexes cover
filaments by `brand_id` and `material`, colors by `filament_id` and aliases by `color_id`.

**Ids never stop resolving**, except those a retired source gave (above). A color keeps the id
Prism3D gave it: the Open Filament Database's own id, OpenPrintTag's UUID, or a UUIDv5 of the
source's own key for anything else, the same in every run. When another source also lists a color, its id for it is kept in `color_aliases`, so a spool
saved while only that source had the color still finds it. An id names one color: colors claim
their own ids in the order their sources win, and an alias never hides an id a listed color has as
its own. An id also keeps naming the color it first named: a color, or another source's id for one,
that comes with an id the catalog already gives a different color (one a source dropped, or another
source's) takes the UUIDv5 of its source's own key instead, and the earlier color keeps its id and
sizes. An alias whose color becomes an alias itself follows it to the color that has the id now. A
color whose id becomes an alias gives its row up, with its sizes and store links: an id is never
both an alias and a color's own, which Prism3D refuses, and the alias still finds the color. Look
an id up in `color_aliases` first, then in `colors`:

```sql
select * from colors where id = coalesce((select color_id from color_aliases where alias = :id), :id)
```

**Localized display names.** Collect reads the reviewed [color-names.toml](color-names.toml) beside
`catalog.db`. An entry names a canonical `colors.id`, never an alias or a color name, and a
locale in BCP 47 `language[-Script][-REGION]` form with standard casing (such as `en`,
`pt-BR` or `zh-Hant-TW`). For a color and locale, a `manufacturer` name with its source URL
wins over a `catalog_translation` (whose optional URL points to evidence for the original
name). Duplicate entries of either provenance or references to unknown IDs stop a collect.
If an ID becomes an alias, review its entry against the new canonical color rather than
copying the text automatically. The SQLite table gives only the winning names; colors without
an entry remain valid. The original `colors.name`, matching, aliases and JSONL are unchanged.

**Display-only swatches.** Collect also reads the reviewed [color-swatches.toml](color-swatches.toml)
beside `catalog.db`: one entry per canonical named color ID, with an uppercase `#RRGGBB`, a reason
(`why`) and optionally a supporting `url`. They are chosen for display, not measured, published by
the manufacturer, or derived from translations. If a source gives either `colors.hex` or a nonempty
`colors.hexes`, the review entry stays inactive and no `color_swatches` row is published. Render the
sourced colors first, then a display swatch (“Approximate swatch · No published color code”), then a
neutral placeholder. The approximation never changes the source color data, Lab, filters, matching,
or JSONL, and never creates a color for a filament with no variants.

**Nothing is removed because a source dropped it.** A brand, filament, color, size or alias that no
source lists any more keeps its row and its last values, with `missing_since` set to the day it went
missing; it clears when a source lists it again. A retired source is the exception: what it made is
removed (above). So is a filament no source lists whose colors have all gone to other filaments, as
when a source moves its colors to filaments of their own: a spool names a color, never a filament, so
no id that resolved stops resolving, and kept, it would be a filament of no colors. Store links and measurements are a listed
filament's current ones, replaced when its sources change them.

**Discontinued filaments.** `discontinued` is the Open Filament Database's, or ours for a filament it
does not mark: a maker seldom says it has stopped one, but drops it from its site. Ours are in
[discontinued.json](discontinued.json), each with `why`, the maker's page as `evidence`, word for word,
and the day it was `seen`, reviewed as a pull request (`src/catalog/merge/discontinued.py`). The next
collect marks the filament and leaves its values and colors as they are. It warns when an entry can go:
when the database marks the filament too, or no source lists it any more.

### Collecting

```sh
uv run catalog-collect                      # fetch every source and the stale sheets, merge, and commit catalog.db
uv run catalog-collect --ofdb all.json      # read a source from a file instead of fetching it
uv run catalog-collect --save snapshots/    # keep each snapshot fetched
uv run catalog-collect --no-sheets          # fetch no sheet; merge the records sheet_reads has
uv run catalog-collect --stale-days 30 --sheet-budget 40 --store-budget 8   # the defaults: which sheets are due, and how many a run fetches
```

A collect run fetches the Open Filament Database and OpenPrintTag, checks the makers' sheets that are due against that Open Filament Database snapshot (below), merges them with
the data sheet records in `sheet_reads`, and writes the merged catalog into the tables in one
transaction and one Dolt commit, squashes the file to that commit (see The data), then writes ERRATA.md from it (see Errata). It writes only the rows that changed. It refuses a source
whose snapshot lists no colors, or drops more than 2% (and more than 50) of the colors it gave
before, and writes nothing. A source given as a file is read from it, whatever it holds. Every
snapshot, fetched or given, is checked against the fields the catalog reads and their types before
anything is merged: a record that does not fit stops the run with an error naming its source and
where the record is, and `--save` still keeps the snapshot to look at. Records the catalog leaves out
anyway, resins, are not checked, so they cannot stop a run. A fetch stops at a budget far above what
the sources serve: 64 MiB a download and 512 MiB unpacked. A catalog.db made before these tables is
migrated in the same commit.
A merge rule changed in the code takes effect on the next collect run, which fetches every source
again.

**Which sheets a run fetches.** Every sheet a filament links is checked again once `sheet_checks`
says it was last checked 30 days ago or more (`--stale-days`); a sheet never checked is due at once,
and a record read before `sheet_checks` existed counts as checked the day it was read. A run fetches
at most 40 of them (`--sheet-budget`), the longest unchecked first (a store page that lists no specifications fetches its filament's next page of its own too, one more fetch each; see Store pages), and at most 8 pages of one brand's store (`--store-budget`; its PDF sheets count only against `--sheet-budget`), so the whole set is spread over the days. Each site's sheets are fetched one at a time with a pause of
two seconds between them, and the sites at once, so a store asked slowly does not hold up the rest. Every sheet fetched is read again by its maker's reader, and every value runs through the checks, as `catalog-scrape` does. When the reading is the filament's record apart from the day it was read, the record is left as it is and only `checked_at` changes; otherwise the reading replaces the record. A store page's prices and reviews change daily, so it is pinned by the sha256 of its specifications' text (below). A sheet that cannot be fetched, a 404 or a transfer that breaks, or that its reader trips on, is skipped and listed at the end of the run with why, and the record it had is kept: a sheet that went missing is never deleted. Such a failure is often passing, a site that was down or asked us to slow down, so the sheet is due again on the next run rather than in 30 days; it comes after every sheet that is due anyway, so one that fails every day takes only what the budget leaves. A sheet that was held back keeps its record and the sha256 it had. Fetched sheets are kept under `.cache/sheets`
by their sha256, not in `catalog.db`.

**Every other record is read and checked again each run.** A changed reader or a stricter check would
otherwise reach a record only when its sheet is next due, up to 30 days on, and a stricter check would
fail `verify` on every collect pull request until then. So each run also reads every published record
whose sheet it did not fetch again from `.cache/sheets`, with the readers and checks as they are now
(`catalog.datasheets.recheck`). A reading that differs replaces the record, which keeps the day its
sheet was fetched. Nothing is fetched for it. A sheet its reader now trips on or holds back whole, or
that no filament links now, keeps its record, and a value of it that now fails a check is held back.
A record whose sheet is not in the cache is left for its next reading: some checks need the sheet's
text, such as whether it says the filament is filled.

**Every sheet held back whole is read again each run.** A reader or OCR that came since may read a
sheet held back as a template no reader knew, or as an image with no text layer. So a check that holds
a sheet back whole keeps the sha256 of its bytes (`sheet_checks.held_sha256`), and each run reads
every such sheet it did not fetch again from `.cache/sheets` with the readers as they are now
(`catalog.datasheets.refresh.reread_held`). A sheet now read gets its record, dated the day the sheet
was fetched, and its check keeps that day, so the sheet is still fetched again when due. Nothing is
fetched: a copy gone from the cache waits for the sheet's fetch. A sheet still held back, or read as
the record it has, is left as it was, its record checked again as every other is; and older bytes
never replace a record read since they were held back. A sheet held back by a check from before
those bytes were kept is due again, and its next fetch keeps them. A store page keeps none: the page
it held back may be another of its filament's pages than the one its check is kept under.

**A run that only checked things commits nothing.** When nothing changed but `checks` and
`sheet_checks`, besides why a sheet was held back whole, which ERRATA.md lists, and the bytes it
held back, which the next run reads again, the run rolls its transaction back and leaves `catalog.db` as it was, so the
workflow finds no change and opens no pull request. The next run that changes something records
its own day for every source and sheet it checked. The sheets a run that committed nothing checked
are due again the next day; sheets last checked on the same day are taken in an order that changes
daily, so those days still spread over the whole set rather than fetching the same sheets again.

`collect.yml` runs it every six hours on the aurora runners and opens a pull request, with `catalog.db` and ERRATA.md, that merges itself once `check`, `verify` and
`guard` pass. `guard` compares the rows main's `catalog.db` and the change's hold, by key, not their
Dolt commits. It fails a change that removes a brand,
filament or color (unless the color's id is now an alias, the filament's colors all went to other
filaments, or a retired source made the row, which it warns of), leaves a filament without its data sheet record, makes an id a retired source gave find a
color again, or leaves an id that resolved on main, other than one a retired source gave, resolving to nothing: every color's own id and every alias that found a color by the lookup
above must still find one. An alias may become a color's own id, or follow its color to the id it
has now. It warns, without failing, of sizes, store links, measurements, aliases or sources removed,
and of entries a source stopped listing.

Run by hand (`gh workflow run collect.yml -f stale-days=0 -f sheet-budget=400 -f store-budget=400`),
`collect.yml` takes `stale-days`, `sheet-budget` and `store-budget`, so one run can fetch every sheet
at once (a changed reader or a stricter check needs no such run), through the same pull request and checks as the daily run.
Without `store-budget`, the store limit of 8 still applies. ELEGOO's store is asked 75 seconds apart,
so its pages add about a minute and a quarter each, and at that pace a run may meet its 429s again.

[collect-watch](.github/workflows/collect-watch.yml) checks daily that collect still updates the catalog.
It opens one issue when no run has succeeded for a day, or a collect pull request has been open that
long, and closes it once collect works again. Closed as **not planned**, the issue stays closed until
collect has run and stopped again. A sheet that cannot be fetched or read fails no run: the weekly triage
lists it (above).

### Publishing

A `catalog-<version>` tag publishes the catalog to `ghcr.io/burdick-dev/filament-catalog` as an OCI
artifact of type `application/vnd.burdick-dev.filament-catalog.v10`. A version is `YYYY.M.R`, as
Prism3D's are: the year and month in UTC, and the release's number within the month, from 0, such as
`2027.1.0`. Every release is a stable one; there are no alphas. Catalogs were numbered 1, 2, 3… before
that, and the first four were named for their date, such as `2026.12.12.4`; Prism3D's Dependabot ignores
those four.

The daily [release workflow](.github/workflows/release.yml) pushes that tag for `main` when `catalog.db`
has changed since the last release, and does nothing when it has not. Run it by hand to release sooner.
When the published format has changed (the schema below or the artifact type), it fails instead of
tagging: prepare Prism3D for the new format first, then push the tag yourself.

- `catalog.sqlite.gz`: a plain SQLite file with exactly the schema in [src/catalog/export/catalog.sqlite.sql](src/catalog/export/catalog.sqlite.sql), holding the rows of those tables from `catalog.db`, without Dolt history. The repository's own bookkeeping, such as `sheet_checks`, is not published. `catalog-publish` refuses to publish when a published table's columns in `catalog.db` differ from that file. Prism3D reads that schema exactly, so a change to it goes with the matching change to Prism3D's `crates/filament/src/catalog/schema.sql`.
  Prism3D reads this.
- `index.jsonl.gz`: one JSON-LD line per color, enough to match a spool: its brand, filament, hexes,
  aliases, and whether it is discontinued or missing.
- `brands/<id>.jsonl.gz`: each brand's filaments as JSON-LD lines with every merged value, their
  colors with sizes and store links, results, data sheet records and `sources`.
- `context.jsonld`: the lines' `@context`: schema.org for products (`ProductGroup`, `Product`,
  `Brand`) and `Discontinued`, QUDT units in each `QuantitativeValue`'s `unitCode`, and this
  catalog's own vocabulary, the terms named in this README, for the rest. A reader that ignores
  `@context` reads plain JSON. Each line names the same file at its release's tag, served by
  jsDelivr as `application/ld+json`, so a later change on `main` never changes how a release reads.
- `manifest.json`: the version, the license, the credit line, each source's credit, and each file's
  sha256.

**A filament with no color is not published,** nor are its results and errata, nor a brand left with
no filament (`src/catalog/export/colorless.py`). A spool names a color, so nothing could be matched to it.
`catalog.db` keeps it, and the first release after a source lists a color of it publishes it.

Every file is written from one Dolt commit, `catalog.db`'s HEAD when the run starts, read in one
read-only transaction: a commit made during the run reaches none of them. `catalog-publish`,
`catalog-gather`, `catalog-verify` and `catalog-guard` read a catalog this way, and refuse a missing
or empty file, or one with uncommitted changes, rather than create or migrate it; only
`catalog-collect` and `catalog-scrape` create or migrate one.

Version 3 changed `catalog.sqlite`'s tables from version 2's three Open Filament Database tables to
the merged tables above. Version 4 adds the `errata` table, and changes nothing else: Prism3D reads
exactly one schema, so a table added is a new artifact type. A catalog.db made before it has no
`errata` table until a collect run migrates it, and `catalog-publish` refuses it until then.
Version 5 adds the filament types: the `types` and `type_values` tables and `filaments.type_id`.
Version 6 removes FilamentColors.xyz's swatch columns. Version 7 adds `filaments.made_of`, and lists
breakaway supports by the material they support (PLA-S), not as PVA. Version 8 adds
`type_values.level`, for each type's enclosure. Version 9 keeps results whatever their test pieces,
labelled with how they were made (`measurements.made`), and results given as a range, a bound or an
approximate value (`measurements.low`, `high`, `approximate`, with `value` null for a range or a
bound). Version 10 adds `color_names` and `color_swatches` for reviewed localized display names and
display-only swatches.

`uv run catalog-gather dist/datasheets.json` gathers every data sheet record into one file:
`{version, license, records}`. [schema/record.schema.json](schema/record.schema.json) describes a
record.

## Reading sheets

The code is Python 3.14, run with [uv](https://docs.astral.sh/uv/). DoltLite takes the place of
the library behind Python's `sqlite3`, so it needs a Python that links libsqlite3 dynamically, such
as Homebrew's, Nix's, a Linux distribution's or `actions/setup-python`'s; uv's own downloads link it
in, so the project asks uv for a system Python. Point `UV_PYTHON` at one if uv finds none.

```sh
uv sync
uv run catalog-scrape path/to/ofdb/all.json "Bambu Lab"  # read every one of a brand's sheets again, now
git show main:catalog.db > ../base.db && uv run catalog-guard ../base.db
uv run catalog-collect                               # fetch and merge every source into catalog.db
uv run catalog-publish dist/catalog 2027.1.0         # the files a catalog-* tag publishes
uv run catalog-errata                                # write ERRATA.md from catalog.db (--check: fail if it differs)
uv run catalog-triage                                # sort the errata into what a person could act on
uv run catalog-rebuild                               # squash catalog.db to one commit after committing to it by hand
uv run catalog-tidy                                  # drop our entries the Open Filament Database now has
uv run catalog-quotes                                # check values.toml's quotes are still on their pages
uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest
```

[CI](.github/workflows/ci.yml) runs the catalog tests with coverage on pull requests and uploads the
report to Codecov. [Main coverage](.github/workflows/main-coverage.yml) sends that report to Codecov
and Repowise on pushes to `main`. Codecov targets at least 95% line coverage for the whole catalog
and at least 95% for the lines a pull request adds or changes. To generate the report locally:

```sh
uv run --locked pytest --cov --cov-report=lcov:coverage.lcov
```

[Attribution](.github/workflows/attribution.yml) checks the pull request description and new commit
messages for agent credits on opening, reopening, editing or pushing to a pull request. Keep human
co-author and data source credits. CodeRabbit puts its summary in the walkthrough comment.

[Dependabot](.github/dependabot.yml) proposes an update once its release is a week old.
[dependabot-merge](.github/workflows/dependabot-merge.yml) runs daily and lets its minor and patch
updates merge themselves once their checks pass. Major updates wait for a person, as do DoltLite's,
since it writes `catalog.db`. An update to a GitHub Action waits too, unless the collect App has the
Workflows permission.

[Semgrep](.github/workflows/semgrep.yml) scans pull requests, pushes to `main`, and daily. Set the
`SEMGREP_APP_TOKEN` Actions secret to use the organization's Semgrep policies and dashboard. Runs
without that secret, including fork pull requests, use the Python and GitHub Actions registry
rules and fail on findings.

Only authenticated scans of `main` file GitHub issues. High and critical Code security findings
and dependency vulnerabilities Semgrep marks blocking become **Bug** issues with `semgrep` and a
severity label. Code issues show an excerpt from the scanned commit; dependency issues show the
lockfile, package, installed version, advisory and any reported fixed versions. The report does
not publish secrets or raw dataflow traces. Code issues are deduplicated by Semgrep fingerprint
and dependency issues by ecosystem, package and advisory, even if the issue was closed or the
finding moved to a different line.

Sheets are read with [pdfplumber](https://github.com/jsvine/pdfplumber): its text in the order the
page draws it, and each piece of text with where it sits. A sheet whose text layer has no word, its
words drawn as pictures, is read by OCR instead (below).

The sheets are the ones the Open Filament Database links, and those we found on the maker's own
site, listed in `targets/<brand>.json` with the page each was found on, so the link can be sent
upstream. A sheet we found wins over the database's link, for a filament it links no sheet for or
a page that is not one, as it links Polymaker's wiki page for PolySupport for PLA. Once the database
links the same sheet, collect warns that our entry can go, unless the entry gives `named` (below),
which only our list can give. The weekly [tidy workflow](.github/workflows/tidy.yml) opens a pull request
that drops such entries, and those in `discontinued.json` whose filament the database marks too, and that
merges itself once its checks pass; it stops if a sheet the catalog reads would change. A sheet we found passes the same checks,
and is held back the same way when it is not the filament's: when its title and file name do not
name the filament, the entry's `named`, the name the page it was found on gives it, may (the
PolySupport sheet is titled just "PolySupport™", and the wiki names it "PolySupport™ for PLA").

**Decided by hand.** Some sheets only a person can place: a "Translucent PETG" that links the maker's
"PETG" sheet may be the same material or another. Such a decision is an entry in
`decisions/<brand>.json`: the filament, the sheet and its sha256, whether it `covers` the filament,
`why`, and the `evidence`, each quote word for word with the page or sheet it is on. For a sheet with
a column per product, `column` says which is the filament's. A maker's page linking the sheet is not
enough by itself: Siddament's Matte PLA pages link its plain PLA sheet, though it has a matte one.

- A sheet that covers the filament is read whatever its title says, and every value still passes the
  checks.
- One that does not is held back as reviewed, and `catalog-triage` no longer asks about it. A record
  already published from it is kept: a decision stops a sheet from being read, and removes nothing.
- A decision is for the sheet with that sha256. When the maker changes the sheet, it is matched by its
  title again, and the question comes back.
- Leave out what the evidence does not settle. The sheet stays held back, and stays on the list.

The next collect follows a new decision from the sheet's cached copy, without waiting for the sheet to
be due.

Each site's sheets are fetched one at a time with a
pause between them. A run replaces a filament's record when its sheet is read, and keeps the old
record when it is not, so a site being down loses nothing. A run is one Dolt commit.

**What a fetch follows.** A sheet given at a plain HTTP address, as OFDB gives a few, is asked for over
HTTPS; on collect's runner, OFDB's http://fiberthree.com links timed out each run rather than answering. A sheet or store page, fetched to read it or by `catalog-verify` to check
it, follows a redirect over HTTPS to any public host, as a maker that moved its files to a file
host's does (Nobufil's lead from nobufil.com to Wix's filesusr.com), but not to plain HTTP, nor to
this machine or a private network's address (`src/catalog/datasheets/pdf.py`, `followable`). Nor
does any download connect to a name that resolves to one, wherever its address came from: the name is
resolved once, every address it gives must be public, and the connection is made to that address,
while TLS checks the certificate against the name (`src/catalog/web.py`). An IPv6 address that carries
an IPv4 one (mapped, IPv4-compatible, 6to4, Teredo, or NAT64's well-known 64:ff9b::/96) is public only
when that IPv4 address is too. Where a network routes a public address, as a NAT64 gateway with a
prefix of its own, the code cannot see: keeping the runner's egress off private networks is the
runner's part. What a
redirect leads to is still checked as the sheet: its reader must read it and every quote must be in
it. It follows at most 10, and reads at most 64 MiB, the budget the sources' snapshots have. A sheet
that leads to plain HTTP or a private address, redirects too often or is larger is not fetched: it is a failure naming where it led or why, listed at the end of the run, and the
record it had is kept. Requests to one site are five seconds apart (on a domain many owners share, as
Wix's filesusr.com or GitHub Pages, to one host), besides the two-second pause
between sheets, so a store's many pages are not fetched in a rush; collect asks ELEGOO's store 75 seconds apart
(`SLOW_SITES`), a precaution for a Shopify store, while `catalog-verify`, on GitHub's runners, asks it
at the usual pace. ELEGOO's store answers 429 to every request whose TLS handshake is that of Ubuntu
24.04's OpenSSL 3.0, however slowly it is asked, and 200 to OpenSSL 3.5's from the same address, so
`collect.yml` runs `catalog-collect` with Debian trixie's OpenSSL 3.5 loaded first, pinned by sha256. A site that answers 429 or 503
is asked again after the wait its `Retry-After` names, at most a minute (10 s, then 30 s, when it
names none), twice; still busy then, it is a failure, and the site is not asked again in that run,
directly or by a redirect (a host a redirect led to, only that host),
so a store that turns the runner away costs a run a few minutes rather than a wait per page.

The scheduled collect run fetches and reads the stale sheets of every brand with a reader, and reads the
others again from its cache, so a changed reader reaches every sheet the cache holds in the next run
(see Collecting). `catalog-scrape` fetches and reads every sheet of one brand now: run it for a new
reader's first run, or to apply a reader's change at once.

**Store pages.** Some makers publish no data sheets but list the same values on each product's page
in their own store: ELEGOO's "Specifications". For a brand in `STORE_PAGES`
(`src/catalog/datasheets/targets.py`), a filament with no sheet is read from its page in the store
whose name is the brand's, taken from the Open Filament Database's store links without the query.
Only an HTTPS page on the brand's own website, or a host under it (`eu.elegoo.com` for
`elegoo.com`), is taken. A filament's page is the one the fewest of the brand's filaments link, so a
bundle or a large spool several filaments share is used only when a filament has no page of its
own, then the one most of its colors link. When that page lists no specifications, as ELEGOO's
elegoo.com page for PLA-CF does not, the filament's other pages that none of the brand's other
filaments link are tried in the same order, and the first that lists them is read; its record keeps
that page's address, so `catalog-verify` checks it against the page it was read from. Such a page is fetched without following a redirect, so it is the page the store links, not wherever it leads. A bundle or a
page another filament links is never tried this way: a sibling's page, such as PLA Basic's, may pass
for PLA's by its title. `src/catalog/datasheets/page.py` turns the
page into the text the reader and the checks read: the product's name, from its `og:title`, then
each category and each "title: value" a line, such as "Tensile Strength (X-Y): 38 ± 3 MPa". The
text is made from the page's bytes alone, so `catalog-verify` makes it again from the cached page,
and the record's `sha256` is the text's, not the page's. Its record is a `maker` record like a
sheet's, with no version.

**Data sheets that are web pages.** Siraya Tech publishes its data sheets as pages of its website. For
a brand in `SHEET_PAGES` (`src/catalog/datasheets/targets.py`), a page whose own heading says it is a
data sheet ("TDS") is read as one. `src/catalog/datasheets/page.py` turns it into text: its heading,
then each paragraph of its main content a line and each table's row a line, its cells apart by " | ".
As with a store page, the record's `sha256` is that text's, so a change to the menus or prices around
it is not a change to the sheet, and the page is taken only by its own title, or by the `named` of an
entry in `targets/`.

Amolen publishes no data sheets, and the Open Filament Database links none of its store's pages, so
`targets/amolen.json` lists each filament's page in Amolen's store, and Amolen is in `SHEET_PAGES`:
the page is its sheet. Its "Specifications" are tabs, each a title, "Physical Properties", over
"• title: value" lines; the page's text is its `og:title`, then each tab's title and lines, the
bullets dropped, and its "Disclaimer" left out, so rewording it is no change to the sheet. Only the
tabs from the page's "Specifications" heading to the first section of the page that is not one of
tabs are read, so no other part of the page lends the product its rows, and an Amolen page is read
only from Amolen's own website, amolen.com (`OWN_SITES`), whoever links it. The tabs show the same
lines again as accordions for a narrow screen, which are not read. A page whose title does not name its filament, such as "PLA Matte Dual Filament" for Dual
Color Matte PLA, is left out of the list.

ROSA3D's data sheets are pages too: each product's sheet, at `/en/product/pdf/<id>` on rosa3d.pl,
holds its values as an Astro component's properties, JSON in an `<astro-island>`'s `props`, not as
text. The page's text is the product's name, then the settings a reader reads ("3D printing
temperature [C]: 190-250", the drying "50/4" and the sheet's date, its version), then each numbered
row with a value as "label | value | unit | standard", a temperature's "stC" written "°C". ROSA3D is
in `SHEET_PAGES`, its sheets are read only from rosa3d.pl (`OWN_SITES`), and
the Open Filament Database links the 27 we found whose title names the filament; 13 more, named in the
database otherwise ("Pet G Hs PETG" for "PETG Standard HS", "Rosa Flex TPU" for "ROSA-Flex 96A"),
are left out.

A sheet is held back, and reported, when:
- it has no word to read, in its text layer or as OCR reads it, so no quote could be checked against it,
- it is a web page that lists no specifications, or a web page of a brand whose store pages are
  not read and whose data sheets are not web pages,
- its template is not one a reader knows,
- its title is not the filament it is linked from (the database sometimes links a sibling's
  sheet, such as PLA Basic's for PLA Basic Gradient).

**How the test pieces were made.** A result that depends on how its test piece was made (tensile,
flexural, impact, elongation, heat deflection, Vicat) is kept labelled with how, as `made`:
`printed` when the sheet or its table says the pieces were printed, and `specimen` quotes where it
says so, or when its row names the direction its piece was printed in, X-Y or Z, as only a printed
piece has one; `moulded` when the sheet says they were injection moulded, as eSUN's older sheets do;
`annealed` when it says they were annealed after printing, as most of Fiberon's tables and Bambu Lab's sheets do; and none
(`null`) when the sheet does not say, as ELEGOO's Vicat and heat deflection do not. Results from
moulded bars overstate what a printed part does, so a reader of the catalog can tell them apart. A direction proves nothing on a sheet that
says its pieces were injection moulded, or whose statement of how they were printed its reader
doubts, as Overture's ABS sheet, printed at PLA's temperature: those results are held back. The
checks ask the reader the same (`DOUBTS` in `src/catalog/datasheets/readers/__init__.py`), so
`catalog-verify` holds back what the reader held back however a record was made. Properties of the
plastic itself (density, melt flow, melting point, glass transition, crystallization, water
absorption) do not depend on a test piece and have no `made`. A record read before results were
labelled kept only printed ones, so a result without `made` is printed.

**Ranges and bounds.** A result the sheet gives as a range, such as "55-60 °C" or "2~4 %", is kept
with no `value` but its `low` and `high`; a bound, such as "< 0.3 %" or "> 124.8 kJ/m²", or "35 %
(Min)", with only the one end it gives; and an approximate value, such as "~160 °C", with
`approximate`. A row is left out, under `unparsed`, when it is not one of these: a value without a
unit, two values the row does not tell apart, or a repeated row. Nothing is guessed.

**Impact strength.** A result is in kJ/m². An Izod result a sheet gives per metre of notch, as ASTM D256
does, is kept in J/m, since kJ/m² cannot be told from it without the width of the piece; when a sheet gives
both, the one in kJ/m² is kept. A result below freezing is held back: its property does not say how cold it
was, so it would be read as the one at room temperature.

**Every value is checked, not by a person.** `src/catalog/datasheets/checks.py` runs on every value as it is read,
and again in CI on every pull request (`uv run catalog-verify path/to/ofdb/all.json`), against the
sheet as it was read: the copy CI keeps under the record's `sha256`, a PDF's or a store page's, or
the sheet fetched again when there is none. Whether a maker has changed a sheet since is for the
scheduled collect to find, when it checks the sheet again. A value that fails fails the run, except
on a pull request that leaves `catalog.db` as it is (`--data-unchanged`): there it is a stricter
check failing a published value, which only the next collect can hold back, so it is a warning:

1. A result's quote is in the sheet's text, word for word, and so is the specimen's.
2. The quote states the result: its value, ± and unit are one result of the row, taken apart from
   its label, standards and test conditions by the shared row reader (below), and its direction is
   in the row. A number that is only a condition, such as the 2.16 kg load in "Melt Index 210 °C,
   2.16 kg 34.2 g/10 min", is not a result.
3. Every value, settings included, and each end of a range, is within what that property can be
   for a filament, a range's lowest is not above its highest, and a ± is not larger than its value.
4. An exact result agrees with the Open Filament Database's where both have the same one.
5. A result that depends on its test piece is labelled as the sheet says its pieces were made:
   printed with the sheet's word, or the direction it was printed in, on a sheet that does not say
   its pieces were injection moulded; moulded or annealed on a sheet that says so; or not said.
6. What the filament is made of (`made_of`) is in one of the sheet's Composition rows, naming that
   material: on one line of its text, or in a row rebuilt from where its text sits on the page, so
   a sheet that sets the value in a column of its own is read by its row, never by the next line.
   Prusament's Chemical Name row is one, read from the next line when its list wraps a long value.
   Else it is held back, and without the sheet it is unchecked.
7. A print setting is the maker's for the filament, not one printer's. A sheet that says its settings
   are "(Based on Ultimaker s5 .15mm Profile)", as Protopasta's Rev. 1 sheets do, has its nozzle, bed
   and speed held back by this rule, and the Open Filament Database's are published instead.

A sheet that cannot be fetched again, or has changed since it was read, leaves its quotes
**unchecked**, and a record with no quotes, only settings, unchecked as a whole. That is not a pass: `catalog-verify` lists them apart from failures and exits 2 when
nothing failed but something is unchecked (1 when a value failed), so CI fails either way. Fetch it
again, or scrape a changed sheet again.

A result that fails moves to `unparsed` with why, such as "(held back: ± 1430 is larger than the
value)"; a setting that fails becomes `null`. Either is kept in the record's `held_back`, and
published as errata (above). In CI a failing value fails the run, so it never
reaches `main`. The checks do not depend on the reader that took the value, so they hold for
Claude's readings as well as a brand reader's. They catch a value that is not on the sheet, or not
where its quote says; they cannot catch a sheet that is itself wrong within bounds.

Some sheets' text reads a table a column at a time, or runs a chart's numbers into its rows.
`src/catalog/datasheets/layout.py` rebuilds those tables from where their text sits on the page: a table is found by
its header, a cell is text that starts where a header column starts, and a label the sheet wraps
is one row. Such a result's `source_quote` lists its cells apart by " | ", and each one must be in
the sheet's text.

A sheet is taken for a filament when its title names it, or when the maker's own file name does:
Bambu serves PLA Basic's sheet as `Bambu_PLA_Basic_Gradient_Technical_Data_Sheet.pdf`. A filler the
title spells out is the name's short form: "Prusament PP Carbon Fiber" is PP-CF, and "Glass Fiber" GF.
A store page is taken only by its own title, the product's name the page gives, and only when that
names every word of the filament's name, its material included: a page's address is not a name the
maker gave the product, so ABS is refused on a page titled "ASA" whatever its address says, and on a
page whose title names no material at all.

Every maker's results go through one shared row reader, `src/catalog/datasheets/rows.py`. It takes a row apart
wherever its columns sit: the label (named from `src/catalog/datasheets/vocabulary.py`), direction, test standards,
test conditions such as "50 mm/min" or "@ 23 °C", the unit, and what is left, which must be exactly
one result, or one per column where the maker's table has a column per direction. A brand's reader
only finds the sheet's tables and says how to read them; `src/catalog/datasheets/results.py` keeps
what each row states the same way for every maker.

Where the table says a reader keeps results only from printed pieces, or only the plastic's own
properties, it says which results it labels `printed`: since version 9 of the artifact, the others
are kept too, labelled `moulded`, `annealed` or not said, rather than left out.

| Brand | Reader | Templates |
|---|---|---|
| Bambu Lab | `src/catalog/datasheets/readers/bambu.py`, `src/catalog/datasheets/readers/bambu_tds.py` | Technical Data Sheet V1.0 to V4.0; the newer "TDS of Bambu …" sheets |
| Eryone | `src/catalog/datasheets/readers/eryone.py` | "Technical Data Sheet (TDS)" version 1.0, whose note says how its pieces were printed; no melt index from a row that states two test conditions, and no heat deflection from one that states two loads; ABS's older sheet, whose results are from injection-moulded pieces, so only density is kept |
| extrudr | `src/catalog/datasheets/readers/extrudr.py` | Technical Data Sheet, 2024 to 2026; no sheet says its pieces were printed, so only density, melt flow rate, glass transition and water absorption are kept; the drying temperature, not its range of hours |
| FormFutura | `src/catalog/datasheets/readers/formfutura.py` | its technical data sheets of 2022 to 2026; those of 2016 and 2017, whose table is rebuilt from where its text sits; LEHVOSS's for the LUVOCOM filaments; no sheet says its pieces were printed, so only density, melt flow rate, glass transition, melting temperature and water absorption are kept; drying from the settings or the sentence below the table, "≥12 hours" as 12, and not LUVOCOM's, which is for granulate |
| Fiberlogy | `src/catalog/datasheets/readers/fiberlogy.py` | Technical Data Sheet with a text layer; results only from its "3D printed" page |
| 3DXTech | `src/catalog/datasheets/readers/threedxtech.py` | TDS Rev 1.0 to 3.1; results from pieces only with "Printed Specimen Conditions", and keep no direction. Newer sheets, such as ESD-PLA's Rev 1.0, give each result's orientation, Vertical (Z), Flat or Edge (X-Y), which their results keep (a qualified one, as "Vertical xz", gives none), and how their pieces were printed in a "Printer Nozzle Temp …" table |
| Prusament | `src/catalog/datasheets/readers/prusament.py` | "Technical datasheet … by Prusa Polymers" (2021 to 2025); results from pieces only from its "3D printed testing specimens" table, whose footnote says how they were printed; its Horizontal column kept as X-Y, quoted with the table's header, its Vertical xz column excluded |
| eSUN 3D | `src/catalog/datasheets/readers/esun.py` | Technical Data Sheet Version 4.0 and its 2023–2024 Version 1.0, which say their results are from injection-moulded pieces, so only density is kept; the 2024–2026 sheets, with results only from their "Mechanical Properties" table, printed by eSUN; PLA-Metal's, with results only from its "Printing performance" table. Tables are rebuilt from where their text sits |
| Overture | `src/catalog/datasheets/readers/overture.py` | Technical Data Sheet Version 5.1 and 5.2; results from pieces only with "All testing specimens were printed under the following conditions"; another product's tables, such as "(Carbon Fiber)", are not read |
| Polymaker, and the brands it sells under: Fiberon, Panchroma, PolyFlex, PolyLite, PolyMide and PolySonic | `src/catalog/datasheets/readers/polymaker.py`, `src/catalog/datasheets/readers/polymaker_layout.py`, `src/catalog/datasheets/readers/polymaker_panchroma.py` | Technical Data Sheet V5.x; and the one-page sheets (ASA and PLA Pro V6.0, LW-PLA V7.0, HT-PLA Pro V1.0, PETG V3.0, PolyLite ABS V5.6, and all of Fiberon's), whose tables are rebuilt from where their text sits. Results from pieces only with "HOW TO MAKE SPECIMENS"; results keep X-Y and Z apart; dry results over wet; annealed results are excluded: HT-PLA Pro's rows marked so, and every table whose note says "All specimens were annealed", as CoPA's and most of Fiberon's mechanical tables do; PolySonic's classic-speed results over its high-speed ones, and its settings for both as one range; CosPLA's one file, a sheet for each of its Versions A and B, read as each; a ± drawn as "+" over "_" apart from its numbers (ASA, PETG) is not read. Not the HT-PLA, HT-PLA-GF or PA12-CF sheets, which draw their product's name and headings as pictures. Panchroma's V2 sheet, for the whole line, gives a column per finish (Basic, CoPE, Matte, Satin, Silk, Others): a filament takes the column its name holds, as "Dual Panchroma Matte PLA" takes Matte, and plain "Panchroma PLA" takes Basic; a filament the maker puts in "Others", by the list on Polymaker's wiki for its "Panchroma™ Others" printer profile (Glow, Neon, Starlight, Galaxy, Translucent, Luminous, Celestial, Metallic, UV Shift, "and others", taken to be Marble and Dual Special), takes Others; a name with a word no column has, as plain Gradient, is held back |
| Snapmaker | `src/catalog/datasheets/readers/snapmaker.py` | Technical Data Sheet V1.0.0 to V1.0.2; results from pieces only where the row cites a method its Specimen Test page shows a printed piece for (ISO 527, 178, 179), so no heat deflection or Vicat; impact only when marked "(Notched)" |
| Spectrum | `src/catalog/datasheets/readers/spectrum.py` | "TECHNICAL DATA SHEET" prepared 2022 to 2025, whose tables are rebuilt from where their text sits; results from pieces only where the row's label, or the footnote its stars point to, says the piece was printed: some of PLA Matt's, PLA Carbon's and PET-G Carbon's, and PLA Tough's, whose one footnote says its pieces were printed flat, X-Y; annealed and injection-moulded results are excluded; standard-speed and high-speed nozzle temperatures as one range; drying from its footnote, "at least 12h at 80", as 12 hours |
| The Filament, Spectrum's second brand | `src/catalog/datasheets/readers/spectrum.py` | Spectrum's tables across the whole page, 2024 and 2025; no sheet says its pieces were printed, so only density, melt flow rate and glass transition are kept, with the print settings |
| PrimaCreator, PrimaSelect and PrimaValue | `src/catalog/datasheets/readers/prima.py` | the "Select …" and "Value …" sheets made from Kexcelled's; density where it is one number, and the print settings; every mechanical result is a range, and heat deflection and Vicat are not said to be from printed pieces, so none is kept. Not PC-CF's, whose trade name and chemical name are PET CF10's |
| Siraya Tech | `src/catalog/datasheets/readers/siraya.py` | the "… TDS" pages of its website; results from pieces only where the row names its direction, X-Y or Z, so no heat deflection or Vicat; annealed results are excluded, and so is every result of a foaming filament (Flex TPU Air, Rebound PEBA Air, Roamr), given for each temperature it was printed at; settings from the page's table, or its sentences where it has none; the drying temperature only when it is one number; a fan that is "Off" as 0% |
| Anycubic | `src/catalog/datasheets/readers/anycubic.py` | version 3.0, which says all its results are from printed test pieces; the print speeds High Speed PLA gives for each range of nozzle temperatures as one range; the drying temperature and hours are always ranges, so not kept |
| Siddament | `src/catalog/datasheets/readers/siddament.py` | the first range's, whose pieces were injection-moulded, so only density is kept; V2's V1.0, whose rows name their direction, X-Y or Z; V2's Rev 2, with a column for each direction, each result quoted with the table's header; Nature3D ASA-CF's, whose pieces were printed; the plain "PLA Matte - Technical Datasheet" of 2025, which does not say how its pieces were made |
| Inslogic | `src/catalog/datasheets/readers/inslogic.py` | its sheets of 2024 and 2025; no sheet says its pieces were printed, so of the results from pieces only impact strength is kept, where its row names X-Y; the nozzle temperatures and speeds it gives together as one range each; the first of two ways to dry the filament; a fan that is "Off" as 0% |
| FiberThree | `src/catalog/datasheets/readers/fiberthree.py` | "technical datasheet" of December 2024 and 2025; results from pieces only where the row says "printed specimen", so no heat deflection and not the tensile strength a TPU's raw material has; of the tensile results with the piece's lines along the pull, across it and at 45°, the one along it; the quality grade beside each result is not read; thousands written "12.200" |
| Nebula | `src/catalog/datasheets/readers/nebula.py` | "KARTA TECHNICZNA", in Polish, and Colorfil PLA's, partly in English; no sheet says its pieces were printed, so only density, melt flow rate and glass transition are kept, with the nozzle and bed temperatures |
| Add-North | `src/catalog/datasheets/readers/add_north.py` | its one template, whose table is rebuilt from where its text sits; no sheet says its pieces were printed, so only density and glass transition are kept; the sheets give no print settings |
| Nobufil | `src/catalog/datasheets/readers/nobufil.py` | "Technical Datasheet" 23.12 to 25.02; only the results in its column for printed pieces, "FDM H", and not those under "Injection", each value's column found from where it sits; no direction, for the sheet does not say what its "H" stands for; "260°C ± 10" as 250 to 270 °C |
| 3DJAKE | `src/catalog/datasheets/readers/threedjake.py` | "Technical Data Sheet" 1.0 to 2.0; results from pieces only on the three sheets that say "Printed, non-injection molded"; decimals written "39,928 MPa" |
| Devil Design | `src/catalog/datasheets/readers/devil_design.py` | its "Product card"; no card says how its pieces were made, so only density and glass transition are kept, with the nozzle and bed temperatures |
| Protopasta | `src/catalog/datasheets/readers/protopasta.py` | "Technical Data Sheet Rev. 1", whose density, glass transition and melting point are each "approx." and so not kept, nor its print settings, which are one printer's profile's; and its conductive and static dissipative filaments' sheets, only print settings |
| Fillamentum | `src/catalog/datasheets/readers/fillamentum.py` | "Technical Data Sheet" of 03012019; no sheet says how its pieces were made; tensile strength told apart at yield and at break; the nozzle, bed and drying temperatures |
| Francofil | `src/catalog/datasheets/readers/francofil.py` | "Données techniques - Technical Data Sheet", in French and English, rows in either order; results from pieces on the sheets that list "specimen printing settings"; "tensile strenght" as tensile strength |
| 3D Fuel | `src/catalog/datasheets/readers/threedfuel.py` | Tough Pro PLA+'s columns per orientation, "XY Axis" as X-Y and "ZX Axis" as Z (ISO/ASTM 52921), not "YX" nor annealed pieces; Standard PLA's table, whose pieces were printed; Pro PCTG's and Pro PETG's, from moulded and printed pieces without saying which, so only their density and glass transition |
| NinjaTek | `src/catalog/datasheets/readers/ninjatek.py` | "Technical Specifications"; each row's metric result, not its imperial one; results from pieces on the sheets that say "All printed specimens" |
| MatterHackers | `src/catalog/datasheets/readers/matterhackers.py` | "Technical Data Sheet", its table of rows or the one the PDF wrote a column at a time; no sheet says how its pieces were made, so only density and glass transition are kept, with the nozzle, bed, speed and drying settings |
| Proteor Print | `src/catalog/datasheets/readers/proteor.py` | "Technical Data Sheet", PET-G's rows and Mitsubishi Chemical's table written a column at a time; only density and melt flow, with PET-G's nozzle temperature |
| Mosaic | `src/catalog/datasheets/readers/mosaic.py` | "Technical Data Sheet" revised 11/2025; only density, with the nozzle and drying settings |
| 3D Printing Canada | `src/catalog/datasheets/readers/threedpc.py` | "Technical Data Sheet" Rev 1.0; the plastic's own properties, and the layer adhesion impact strength its footnote says was printed in Z |
| Filamentive | `src/catalog/datasheets/readers/filamentive.py` | "Technical Data Sheet", its rows' labels wrapped onto lines of their own; no sheet says how its pieces were made; the ASA sheet's text is glyph codes and is not read; "gr/10 min" as g/10 min |
| kexcelled | `src/catalog/datasheets/readers/kexcelled.py` | "Technical Data Sheet", its results ranges, "20~30g/10min"; its tests' columns "X,Y-axis" as X-Y and "Z,X-axis" as Z, not the pieces printed on edge, "X,Z-axis", nor the flexural table's "Maximum force"; the heat deflection's load from its footnote |
| Voxel PLA | `src/catalog/datasheets/readers/voxel.py` | "Technical Data Sheet", whose pieces were printed with the "PRINTING SETTING" it gives; degrees written "72 C" and "240C/2.16KG" |
| Filamentworld | `src/catalog/datasheets/readers/filamentworld.py` | "Datenblatt", in German: ABS's rows, read up to their standard or test temperature, whose pieces were injection-moulded, and PETG's table written a column at a time |
| Arianeplast | `src/catalog/datasheets/readers/arianeplast.py` | "Fiche Technique", in French: PLA+'s table of the plastic's values, and PLA Carbone's, whose pieces were injection-moulded ("injection plastique") |
| American Filament | `src/catalog/datasheets/readers/americanfilament.py` | "Technical Data Sheet": Tough Pro PLA+'s columns by print orientation, from annealed pieces unless a row says "[amorphous]", as 3D-Fuel's Tough Pro; and PCTG's "Typical Properties", which do not say how their pieces were made |
| SUNLU, and its second brand JAYO | `src/catalog/datasheets/readers/sunlu.py` | "SL-TE-WI" sheets, in English or in Chinese and English; results from pieces only with note [1], which says how they were printed; the drying temperature only when it is one number |
| ELEGOO | `src/catalog/datasheets/readers/elegoo.py` | its store pages' "Specifications" (no data sheets); results that name their direction, X-Y or Z, as printed, so no Vicat or heat deflection; drying "50 ± 5 °C for 8h" as 50 °C for 8 hours; the smallest nozzle from "≥ 0.2 mm" |
| Amolen | `src/catalog/datasheets/readers/amolen.py` | its store pages' "Specifications" tabs (no data sheets): print settings, physical properties and "Mechanical Properties (XY Axis Values)", from pieces its "Testing Conditions Note" says were printed, each mechanical result quoting its tab for the direction; drying "65 ± 5 °C for 6–8 hours" as 65 °C for 6 hours; an "about" value, "~ 1.01 g/cm³", is listed, not kept |
| NOVTAU | `src/catalog/datasheets/readers/novtau.py` | "TECHNICAL DATA SHEET" Rev. 1.0, one page a filament, found on its own website (those the Open Filament Database does not link yet are in `targets/novtau.json`): nozzle and bed temperatures, print speed and drying, its lowest temperature and fewest hours; most publish no results ("test data on request"), and PETG Basic's rows, both directions each a range and its average, are listed, not read |
| ROSA3D | `src/catalog/datasheets/readers/rosa3d.py` | its sheets' pages, as their Astro properties: nozzle, bed and fan settings, drying "50/4" as 50 °C for 4 hours, and rows in Polish and English with decimal commas, which mostly do not say how their pieces were made; "XY axis" and "ZX axis" rows as printed X-Y and Z. Passed over: YX rows, impact strengths below 23 °C, results at one of two print temperatures, a label and standard of different tests, "Tensile modulus at Yield", a bare "Tensile Strain", and rows out of step |
| AURAPOL | `src/catalog/datasheets/readers/aurapol.py` | "DATA SHEET", shared on Google Drive (fetched from Drive's download address): its rows, with heat deflection loads in kilograms-force, "(4.6 kg)" and "(18.6 kg)", and its printing properties; ASA's sheet, untitled, takes the material its description names; ABS's, titled "ASA", is held back |

Some makers publish sheets that are pictures of text, with no text layer: 19 of Fiberlogy's 31,
the ones it updated in May and June 2025, in the same template as the rest, and 13 of the 49 the
database links for FormFutura. Those are read by OCR (`src/catalog/datasheets/ocr.py`), and its text
is the sheet's text everywhere: the maker's reader reads it, the checks check quotes against it, and
`catalog-verify` derives it again from the sheet's bytes, as it extracts a text layer again. So the
text comes out the same each time, everything that makes it is pinned: Tesseract 5.5.4, built into the
tesserocr wheel `uv.lock` pins; its English model, `src/catalog/datasheets/tessdata/eng.traineddata`,
from [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast) at commit 8741641 (Apache 2.0);
and each page drawn by pdfium at 300 dpi in grey and read as one block, which keeps a table's row on
one line as a text layer does. The text can differ between platforms in the noise read from a picture
beside a table, never yet in a row; the catalog's is Linux x86_64's, where collect and CI run.

A misread number would pass every check, as "31.6" for "37.6" does, so a word with a number in it,
as "43" or "250°C", is written as "�" (U+FFFD) unless Tesseract is at least 60 sure of it, out of
100, and reads the same number in the same place when the page is drawn again at 450 dpi. Tesseract
is sure of some misreads: AzureFilm's small type gives "376", "37.6" and "31.6" for 37.6 at 300, 450
and 600 dpi, so a number two drawings agree on is far less likely to be one. No table row with "�"
is read, nor a setting with one in or right after its range: what is left of "55 - 60" without its
"55" is not 60. Noise from a picture beside a setting, further along its line, leaves the setting as
it is. PDFium is not safe to call from two threads at once, and collect reads several sites' sheets
at once, so OCR reads one sheet at a time. Tesseract's "kJ/m?2", for a superscript 2, is written
"kJ/m2", and the 2 of a unit, or the 10 of "g/10", is no number.

Brands with many sheets get a reader of their own. The long tail, makers with a handful of sheets
each, will be read by Claude, and kept only where each value's `source_quote` appears word for word
in the sheet's text and holds that value. Both go through the same checks.

## Code layout

The package is `src/catalog`, in areas that depend on each other one way only
(`tests/test_boundaries.py` holds them to it):

| Area | Holds | Depends on |
|---|---|---|
| `datasheets/` | fetching a sheet and reading its text (`pdf`, `layout`, and a store page's, `page`), each maker's reader (`readers/`), the shared row reader (`rows`, `vocabulary`, `text`, `results`, `specimens`), the checks (`checks`), which sheets to read (`targets`), which are due and what checking each came to (`refresh`), and the record a sheet becomes (`record`) | nothing else |
| `feeds/` | downloading the open sources (`download`), and each one's typed records, checked at the edge (`ofdb`, `openprinttag`, `shape`) | `sources` |
| `merge/` | the in-memory catalog (`model`), matching (`matching`, `combine`), precedence (`precedence`, `maker`), stable ids and aliases (`ids`), filament types and their values (`filament_types`), the base from the Open Filament Database (`ofdb`), the other sources' offers (`offers`), and putting them together (`build`) | the feeds' typed records and the data sheet record; never an HTTP client or SQLite |
| `storage/` | catalog.db: DoltLite, transactions and committed snapshots (`dolt`), tables and migrations (`schema`), writing a merged catalog (`tables`), the guard's comparison and the digest of each table's rows (`compare`), and the plain SQLite copy, written in a process of its own (`plain`) | `merge` |
| `export/` | the published files (`artifact`), the rows as JSON-LD (`jsonld`), ERRATA.md (`errata`), and the filaments held back for want of a color (`colorless`) | `storage` |

`sources` (the sources, the order they win in, and the retired ones, whose rows are removed), `web` (the HTTP client),
`collation` and `jsontext` are shared by every area. `context.jsonld` stays at the package's root:
each published line names it there, at its release's tag.

The commands, `scrape`, `verify`, `collect`, `guard`, `publish`, `gather`, `errata` and `triage`, are thin `argparse`
entrypoints at the root that put the areas together. A new maker is a module in
`datasheets/readers/`, its entry in `READERS` there, and its fixtures; a new open source is its typed
records and download in `feeds/` and its offers in `merge/`.

## License

MIT, for this collection, its format and its code. The merged values keep their sources' licenses:
the Open Filament Database and OpenPrintTag are MIT. Show each
source's `credit` (in the `sources` table and `manifest.json`) wherever its data is shown. Data sheet
values are the makers' own published measurements; each record links the sheet it came from, and the
makers are credited wherever the data is shown.
