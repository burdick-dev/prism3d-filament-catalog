"""A data sheet's results as the merge keeps them."""

from catalog.datasheets.record import Measurement as SheetResult
from catalog.merge.maker import measurement
from catalog.sources import MAKER


def result(property: str, **more: object) -> SheetResult:
    found: SheetResult = {
        "property": property,
        "direction": None,
        "value": 50,
        "plus_minus": None,
        "unit": "MPa",
        "standard": None,
        "source_quote": "Tensile Strength 50 MPa",
        "conditioning": None,
    }
    found.update(more)  # type: ignore[typeddict-item]
    return found


def test_a_result_keeps_its_ends_and_label() -> None:
    kept = measurement(result("tensile_strength", value=None, low=40, high=50, approximate=False, made="annealed"))
    assert (kept.value, kept.low, kept.high, kept.approximate, kept.made, kept.source) == (
        None,
        40,
        50,
        False,
        "annealed",
        MAKER,
    )
    assert measurement(result("tensile_strength", made=None)).made is None


def test_a_result_read_before_labels_is_printed_unless_a_property_of_the_plastic_itself() -> None:
    assert measurement(result("tensile_strength")).made == "printed"
    assert measurement(result("melting_temperature", unit="°C")).made is None
