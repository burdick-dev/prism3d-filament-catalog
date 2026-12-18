"""How each result's test pieces were made, as its sheet says."""

from typing import Any

from catalog.datasheets.record import Measurement, Reading, reading
from catalog.datasheets.specimens import _labelled, keep_printed, says_injected, says_moulded


def result(property: str, direction: str | None = None, **more: Any) -> Measurement:
    found: Any = {
        "property": property,
        "direction": direction,
        "value": 50,
        "plus_minus": None,
        "unit": "MPa",
        "standard": None,
        "source_quote": f"{property} {direction or ''} 50",
        "conditioning": None,
        **more,
    }
    return found  # type: ignore[no-any-return]


def sheet(*results: Measurement, printed: bool = False) -> Reading:
    read = reading("PLA", None, {"process": "printed", "source_quote": "printed"} if printed else None)
    read["measurements"] = list(results)
    return read


def labels(read: Reading) -> list[tuple[str, str | None]]:
    return [(each["property"], each.get("made", "-")) for each in read["measurements"]]


def test_labels_each_result_by_what_the_sheet_and_its_row_say() -> None:
    read = sheet(
        result("melting_temperature", unit="°C"),
        result("tensile_strength", "XY"),
        result("flexural_strength"),
        result("impact_strength", made="annealed"),
    )
    keep_printed(read)
    assert labels(read) == [
        ("melting_temperature", "-"),
        ("tensile_strength", "printed"),
        ("flexural_strength", None),
        ("impact_strength", "annealed"),
    ]
    assert read["held_back"] == []


def test_labels_every_result_printed_on_a_sheet_that_says_so() -> None:
    read = sheet(result("flexural_strength"), printed=True)
    keep_printed(read)
    assert labels(read) == [("flexural_strength", "printed")]


def test_on_a_moulded_sheet_a_direction_is_no_evidence() -> None:
    read = sheet(result("tensile_strength", "XY"), result("flexural_strength"))
    keep_printed(read, moulded=True)
    assert labels(read) == [("tensile_strength", "moulded"), ("flexural_strength", "moulded")]


def test_holds_back_what_needed_a_statement_its_reader_doubts_or_the_checks_failed() -> None:
    # A direction is no evidence on a sheet whose word on its pieces its reader doubts.
    doubted = sheet(result("tensile_strength", "XY"), result("melting_temperature", unit="°C"))
    keep_printed(doubted, doubt="printed at another temperature")
    assert labels(doubted) == [("melting_temperature", "-")]
    assert [(each["reason"], each["kind"]) for each in doubted["held_back"]] == [
        ("printed at another temperature", "doubted")
    ]
    # The checks drop a specimen whose quote failed before they label the results.
    failed = sheet(result("tensile_strength", "XY"), result("flexural_strength"))
    keep_printed(failed, failed="the quote is not in the sheet")
    # A direction still says its pieces were printed when only the sheet's word failed.
    assert labels(failed) == [("tensile_strength", "printed")]
    assert failed["excluded"] == ["flexural_strength  50"]
    assert [each["kind"] for each in failed["held_back"]] == ["failed_check"]


def test_a_result_is_labelled_or_held() -> None:
    evidence = (False, False)
    assert _labelled(result("flexural_strength"), evidence, False, True) is None
    assert _labelled(result("flexural_strength"), evidence, False, False) == {
        **result("flexural_strength"),
        "made": None,
    }
    assert _labelled(result("flexural_strength"), (True, False), False, True) == {
        **result("flexural_strength"),
        "made": "printed",
    }


def test_says_moulded_or_injected() -> None:
    assert says_moulded("specimens were injection molded")
    assert not says_moulded("Printed, non-injection molded")
    # In German and French.
    assert says_moulded("Typische Werte des Rohstoffs, gemessen an spritzgegossenen Prüfkörpern.")
    assert says_moulded("Non entaillé, 23°C, injection plastique")
    assert says_injected("Injection | Printed")
    assert not says_injected("Printed specimens")
