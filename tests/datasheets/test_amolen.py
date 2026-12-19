"""Amolen's store pages, read as its sheets: the specifications under the page's tabs, and Amolen's reader."""

import copy

from catalog.datasheets.checks import check
from catalog.datasheets.page import page_text
from catalog.datasheets.pdf import fingerprint
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.amolen import read_amolen
from catalog.datasheets.recheck import SheetText, sheet_of
from catalog.datasheets.record import Reading
from catalog.datasheets.sheet import read_fetched
from catalog.datasheets.targets import Target
from tests.helpers import FIXTURES, as_printed, made, record_of


def text(name: str) -> str:
    found = page_text((FIXTURES / name).read_bytes())
    assert found is not None
    return found


def read(name: str) -> Reading:
    reading = read_amolen(text(name))
    assert reading is not None
    return reading


PETG = read("amolen-petg.html")
PEBA = read("amolen-peba.html")


def directed(reading: Reading) -> dict[str, float | None]:
    """Each exact result from printed pieces, or of the plastic itself, by its property and direction."""
    exact = (result for result in reading["measurements"] if result["value"] is not None)
    return {f"{result['property']}:{result['direction']}": result["value"] for result in exact if as_printed(result)}


def ranges(reading: Reading) -> dict[str, tuple[float | None, float | None, str | None, str | None]]:
    """Each range's ends, direction and how its pieces were made, by its quote."""
    spans = (result for result in reading["measurements"] if result["value"] is None)
    return {r["source_quote"]: (r.get("low"), r.get("high"), r["direction"], r.get("made")) for r in spans}


def quoted_in_xy(reading: Reading) -> list[str]:
    return [result["source_quote"] for result in reading["measurements"] if result["direction"] == "XY"]


TARGET = Target("amolen-petg", "Amolen", "PETG", "PETG", "https://amolen.com/products/petg-basic")


class TestAnAmolenStorePage:
    def test_names_its_product_and_has_no_version(self) -> None:
        assert (PETG["title"], PETG["version"]) == ("PETG Basic 1.75mm, 1KG/2.2LB", None)

    def test_gives_the_recommended_settings(self) -> None:
        assert PETG["nozzle"] == {"min": 230, "max": 260}
        assert PETG["bed"] == {"min": 30, "max": 65}
        # "< 120 mm/s" is only the fastest; "On" is no speed.
        assert PETG["print_speed"] == {"min": None, "max": 120}
        assert PETG["fan"] is None
        # "65 ± 5 °C for 6–8 hours": the fewest hours.
        assert PETG["drying"] == {"temperature": 65, "hours": 6}
        assert PETG["density"] == 1.27

    def test_says_its_pieces_were_printed_and_its_mechanical_results_are_in_xy(self) -> None:
        assert PETG["specimen"] is not None
        assert PETG["specimen"]["process"] == "printed"
        assert PETG["specimen"]["source_quote"].startswith("All mechanical properties were measured using specimens")
        assert directed(PETG) == {
            "melt_flow_rate:None": 12,
            "tensile_strength:XY": 48,
            "elongation_at_break:XY": 7,
            "flexural_modulus:XY": 2000,
            "flexural_strength:XY": 70,
            "impact_strength:XY": 55,
        }
        # A range is kept as its ends, printed where it depends on its piece, with no direction.
        assert ranges(PETG)["Heat Deflection Temperature: 70 - 75 °C (at 0.45 MPa)"] == (70, 75, None, "printed")
        assert ranges(PETG)["Melting Temperature: 240 - 250 °C"] == (240, 250, None, None)
        # Each mechanical result quotes the tab that names its direction.
        assert quoted_in_xy(PETG)[0] == "Mechanical Properties (XY Axis Values) | Tensile Strength: 48 ± 3 MPa"
        assert made(PETG) == {}
        assert PETG["unparsed"] == []
        assert PETG["excluded"] == []

    def test_lists_a_value_that_is_only_about_or_only_words(self) -> None:
        assert PEBA["density"] is None
        assert PEBA["unparsed"] == [
            "Density: ~ 1.01 g/cm³",
            "Impact Strength (unnotched, XY): High impact resistance (data varies)",
        ]

    def test_passes_every_check(self) -> None:
        for name, reading in (("amolen-petg.html", PETG), ("amolen-peba.html", PEBA)):
            assert check(record_of(reading, "Amolen"), text(name)) == []

    def test_is_not_a_page_without_a_results_tab(self) -> None:
        assert read_amolen("PLA\nRecommended Printing Settings\nNozzle Temperature: 200 °C") is None


class TestAnAmolenPageReadAsASheet:
    def test_is_read_checked_and_pinned_by_its_specifications(self) -> None:
        data = (FIXTURES / "amolen-petg.html").read_bytes()
        record = read_fetched(TARGET, READERS["Amolen"], None, "2026-12-19", data)
        assert isinstance(record, dict)
        assert record["sheet"]["sha256"] == fingerprint(data)
        assert record["sheet"]["title"] == "PETG Basic 1.75mm, 1KG/2.2LB"

    def test_for_another_product_is_held_back(self) -> None:
        target = Target("amolen-tpu", "Amolen", "TPU", "TPU", TARGET.url)
        data = (FIXTURES / "amolen-petg.html").read_bytes()
        record = read_fetched(target, READERS["Amolen"], None, "2026-12-19", data)
        assert record == 'the sheet is for "PETG Basic 1.75mm, 1KG/2.2LB"; held back'

    def test_off_amolens_own_website_is_held_back(self) -> None:
        target = Target("amolen-petg", "Amolen", "PETG", "PETG", "https://amolen.example.com/products/petg-basic")
        data = (FIXTURES / "amolen-petg.html").read_bytes()
        assert read_fetched(target, READERS["Amolen"], None, "2026-12-19", data) == (
            "off Amolen's own website (amolen.com); held back"
        )

    def test_a_pdf_off_amolens_own_website_is_held_back_too(self) -> None:
        target = Target("amolen-petg", "Amolen", "PETG", "PETG", "https://cdn.example.com/petg.pdf")
        assert read_fetched(target, READERS["Amolen"], None, "2026-12-19", b"%PDF-1.7") == (
            "off Amolen's own website (amolen.com); held back"
        )

    def test_a_record_off_amolens_own_website_is_not_checked_against_its_sheet(self) -> None:
        data = (FIXTURES / "amolen-petg.html").read_bytes()
        record = read_fetched(TARGET, READERS["Amolen"], None, "2026-12-19", data)
        assert isinstance(record, dict)
        elsewhere = copy.deepcopy(record)
        elsewhere["sheet"]["url"] = "https://cdn.example.com/petg-basic"
        assert sheet_of(elsewhere, data) == SheetText(None, unchecked="off Amolen's own website")
