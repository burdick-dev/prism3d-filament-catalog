"""The sources the merged catalog is built from, the order they win in, and their credits (ADR 0016).

When more than one source has a value, the one listed first in ``ORDER`` wins: a maker's own data
sheet, then the Open Filament Database, then OpenPrintTag, then FilamentColors.xyz. Only openly
licensed sources are used, and each is credited wherever its data is shown.
"""

from dataclasses import dataclass

MAKER = "maker"
OFDB = "ofdb"
OPENPRINTTAG = "openprinttag"
FILAMENTCOLORS = "filamentcolors"

#: Every source, in the order they win.
ORDER = (MAKER, OFDB, OPENPRINTTAG, FILAMENTCOLORS)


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
    FILAMENTCOLORS: Source(
        FILAMENTCOLORS,
        "FilamentColors.xyz",
        "CC BY 4.0",
        "https://filamentcolors.xyz",
        "FilamentColors.xyz (CC BY 4.0, https://filamentcolors.xyz)",
    ),
}


def rank(source: str) -> int:
    """Where a source stands in the order they win: lower wins."""
    return ORDER.index(source)


def attribution(used: set[str]) -> str:
    """The credit for every source the catalog took something from, the Open Filament Database first
    and always: the catalog starts from it."""
    named = (OFDB, MAKER, OPENPRINTTAG, FILAMENTCOLORS)
    credits = [SOURCES[source].credit for source in named if source == OFDB or source in used]
    listed = credits[0] if len(credits) == 1 else f"{', '.join(credits[:-1])} and {credits[-1]}"
    return (
        f"Catalog data from {listed}. Each value names the catalog it came from. "
        "Wrong color or setting? Correct it at that catalog."
    )
