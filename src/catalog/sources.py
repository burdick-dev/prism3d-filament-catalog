"""The sources the merged catalog is built from, the order they win in, and their credits (ADR 0016).

When more than one source has a value, the one listed first in ``ORDER`` wins: a maker's own data
sheet, then the Open Filament Database, then OpenPrintTag. Only openly licensed sources are used, and
each is credited wherever its data is shown.

A source the catalog no longer reads is ``RETIRED``: it is fetched and merged no more, but the rows it
gave are kept, marked missing, with their last values, so its credit stays wherever a row names it.
"""

from dataclasses import dataclass

MAKER = "maker"
OFDB = "ofdb"
OPENPRINTTAG = "openprinttag"

#: Every source, in the order they win.
ORDER = (MAKER, OFDB, OPENPRINTTAG)


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    license: str
    url: str
    #: Who keeps it, its license and where to find it, as the catalog's credit names it.
    credit: str


SOURCES = {
    MAKER: Source(
        MAKER,
        "Makers' technical data sheets",
        "MIT",
        "https://github.com/burdick-dev/prism3d-filament-catalog",
        "makers' own technical data sheets, each linked from its filament (gathered by burdick-dev, MIT, "
        "https://github.com/burdick-dev/prism3d-filament-catalog)",
    ),
    OFDB: Source(
        OFDB,
        "Open Filament Database",
        "MIT",
        "https://openfilamentdatabase.org",
        "the Open Filament Database (SimplyPrint, MIT, https://openfilamentdatabase.org)",
    ),
    OPENPRINTTAG: Source(
        OPENPRINTTAG,
        "OpenPrintTag",
        "MIT",
        "https://openprinttag.org",
        "OpenPrintTag (Prusa Research, MIT, https://openprinttag.org)",
    ),
}

#: Sources the catalog read once and reads no more, by the id their rows name. We retire a source
#: because we stopped trusting it, so every row it made is removed, with every id it gave
#: (catalog.storage.tables.drop_retired), and the catalog credits it no more. FilamentColors.xyz's
#: swatches named no product, so most of the filaments it added were the bare material, such as
#: Bambu Lab "PLA"; it was retired on 2026-12-12.
RETIRED = {
    "filamentcolors": Source(
        "filamentcolors",
        "FilamentColors.xyz",
        "CC BY 4.0",
        "https://filamentcolors.xyz",
        "FilamentColors.xyz (CC BY 4.0, https://filamentcolors.xyz)",
    ),
}

#: Every source a row can name, read or retired, in the order their credits are listed.
CREDITED = {**SOURCES, **RETIRED}


def rank(source: str) -> int:
    """Where a source stands in the order they win: lower wins."""
    return ORDER.index(source)


def attribution(used: set[str]) -> str:
    """The credit for every source the catalog took something from, the Open Filament Database first
    and always: the catalog starts from it."""
    named = (OFDB, MAKER, OPENPRINTTAG, *RETIRED)
    credits = [CREDITED[source].credit for source in named if source == OFDB or source in used]
    listed = credits[0] if len(credits) == 1 else f"{', '.join(credits[:-1])} and {credits[-1]}"
    return (
        f"Catalog data from {listed}. Each value names the catalog it came from. "
        "Wrong color or setting? Correct it at that catalog."
    )
