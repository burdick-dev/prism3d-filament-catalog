"""Makers' own technical data sheets over the open sources: each value a sheet record has replaces the
catalog's and names the sheet as its source (ADR 0016, Amendment 1).

A record names the Open Filament Database filament it is for. A record whose filament the merged
catalog does not have is left out, and reported.
"""

from catalog.datasheets.record import MATERIAL_PROPERTIES, DatasheetRecord
from catalog.datasheets.record import Measurement as SheetResult
from catalog.datasheets.record import Range as Ends
from catalog.merge.model import Drying, Erratum, Filament, Measurement, Range
from catalog.sources import MAKER


def apply(filaments: list[Filament], records: list[DatasheetRecord]) -> tuple[bool, list[str]]:
    """Puts each record's values into its filament. Answers whether any record was used, and the
    filaments named that the catalog does not have."""
    by_id = {filament.id: filament for filament in filaments}
    used = False
    strays: list[str] = []
    for record in records:
        filament = by_id.get(record["filament"])
        if filament is None:
            strays.append(record["filament"])
            continue
        _take(filament, record)
        used = True
    return used, strays


def _range(ends: Ends | None) -> Range | None:
    return None if ends is None else Range.of(ends.get("min"), ends.get("max"))


def _take(filament: Filament, record: DatasheetRecord) -> None:
    sources = filament.sources
    filament.density = sources.claim("density", filament.density, record.get("density"), MAKER)
    filament.nozzle = sources.claim("nozzle", filament.nozzle, _range(record.get("nozzle")), MAKER)
    filament.bed = sources.claim("bed", filament.bed, _range(record.get("bed")), MAKER)
    filament.chamber = sources.claim("chamber", filament.chamber, _range(record.get("chamber")), MAKER)
    drying = record.get("drying")
    filament.drying = sources.claim(
        "drying", filament.drying, None if drying is None else Drying.of(drying["temperature"], drying["hours"]), MAKER
    )
    filament.fan = sources.claim("fan", filament.fan, _range(record.get("fan")), MAKER)
    filament.print_speed = sources.claim("print_speed", filament.print_speed, _range(record.get("print_speed")), MAKER)
    filament.min_nozzle = sources.claim("min_nozzle", filament.min_nozzle, record.get("min_nozzle"), MAKER)
    filament.made_of = sources.claim("made_of", filament.made_of, record.get("made_of"), MAKER)
    filament.data_sheet_url = sources.claim("data_sheet_url", filament.data_sheet_url, record["sheet"]["url"], MAKER)
    _results(filament, record)
    filament.errata = errata_of(record)


def errata_of(record: DatasheetRecord) -> list[Erratum]:
    """The values ``record`` holds back, as its filament's errata."""
    return [
        Erratum(
            held["property"],
            held["direction"],
            held["value"],
            held["plus_minus"],
            held["unit"],
            held["source_quote"],
            held["reason"],
            held["kind"],
            MAKER,
            record["sheet"]["url"],
        )
        for held in record.get("held_back") or []
    ]


def measurement(result: SheetResult) -> Measurement:
    """A sheet's result as the catalog keeps it. One read before results were labelled was kept only
    from printed pieces, so one that depends on its test piece is labelled printed."""
    made = result.get("made", "printed" if result["property"] not in MATERIAL_PROPERTIES else None)
    return Measurement(
        result["property"],
        result["direction"],
        result["value"],
        result["plus_minus"],
        result["unit"],
        result["standard"],
        MAKER,
        result.get("low"),
        result.get("high"),
        result.get("approximate", False),
        made,
    )


def _results(filament: Filament, record: DatasheetRecord) -> None:
    """The sheet's results, then each result the catalog already had for a property and direction the
    sheet does not give."""
    offered = [measurement(result) for result in record.get("measurements") or []]
    if not offered:
        return
    given = {(result.property, result.direction) for result in offered}
    kept = [result for result in filament.datasheet if (result.property, result.direction) not in given]
    filament.datasheet = offered + kept
    filament.sources["datasheet"] = MAKER
