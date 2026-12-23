"""FormFutura's data sheets: its own of two generations, and LEHVOSS's for LUVOCOM."""

import json

import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.layout import Item
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.formfutura import read_formfutura
from catalog.datasheets.record import Drying, Reading
from catalog.datasheets.rows import SEVERAL_NUMBERS
from tests.helpers import FIXTURES, fixture, made, record_of, values

NAMES = ["apollox", "apollox-foaming", "kratos-pc", "styx-pa6-cf15", "luvocom-paht-9936"]


def items_of(name: str) -> list[Item]:
    path = FIXTURES / f"formfutura-{name}.items.json"
    items: list[Item] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    return items


def read(name: str) -> Reading:
    reading = read_formfutura(fixture(f"formfutura-{name}.txt"), items_of(name))
    assert reading is not None
    return reading


def sheet(*lines: str) -> Reading:
    reading = read_formfutura("\n".join(["TECHNICAL DATA SHEET", "Test PLA", *lines]), [])
    assert reading is not None
    return reading


def why(reading: Reading) -> dict[str | None, str]:
    return {held["source_quote"]: held["reason"] for held in reading["held_back"]}


class TestAFormFuturaSheet:
    def test_is_titled_by_its_product_and_dated_or_versioned(self) -> None:
        assert [(read(name)["title"], read(name)["version"]) for name in NAMES] == [
            ("ApolloX™", "v1"),
            ("ApolloX Foaming", "25-07-2025"),
            ("Kratos PC", "15-08-2024"),
            ("STYX PA6-CF15", "1.0"),
            ("LUVOCOM® 3F PAHT 9936 BK", None),
        ]

    def test_keeps_what_the_plastic_itself_is(self) -> None:
        assert [read(name)["density"] for name in NAMES] == [1.11, 1.07, 1.2, 1.18, 1.25]
        assert [values(read(name)) for name in NAMES] == [
            {"melt_flow_rate": 45},
            {"melt_flow_rate": 5},
            {},
            {"water_absorption": 8},
            # Its water absorption is a bound, "<0,3".
            {"water_absorption": None, "melt_flow_rate": 5.5},
        ]

    def test_labels_results_from_pieces_no_sheet_says_were_printed_as_not_said(self) -> None:
        for name in NAMES:
            assert read(name)["specimen"] is None
        assert made(read("styx-pa6-cf15"))["Elongation at break (23°C, 50mm/min) 4% ISO 527-1"] is None
        assert made(read("apollox"))["Tensile modulus | 2020 Mpa | ISO 527 | 1mm/min"] is None

    def test_takes_water_absorption_at_saturation_not_in_humid_air(self) -> None:
        assert why(read("styx-pa6-cf15"))["Moisture Absortpion (23 ºC / 50% r.h.) 2,5% ISO 62"] == SEVERAL_NUMBERS

    @pytest.mark.parametrize("name", NAMES)
    def test_passes_the_checks(self, name: str) -> None:
        text = fixture(f"formfutura-{name}.txt")
        assert check(record_of(read(name), "FormFutura"), text, None, None, items_of(name)) == []

    def test_is_read_for_its_brand(self) -> None:
        reading = READERS["FormFutura"](fixture("formfutura-kratos-pc.txt"), [])
        assert reading == read("kratos-pc")

    def test_is_none_for_any_other_text(self) -> None:
        assert read_formfutura("SAFETY DATA SHEET\nKratos PC", []) is None
        assert read_formfutura("TECHNICAL DATA SHEET\nKratos PC\nNo table", []) is None
        assert read_formfutura("Material properties Typical value Test Method\nDensity 1.2 g/cm3", []) is None

    def test_of_2016_is_none_when_its_table_is_not_on_the_page(self) -> None:
        assert read_formfutura(fixture("formfutura-apollox.txt"), []) is None


class TestItsTable:
    def test_continues_over_a_page_break(self) -> None:
        reading = sheet(
            "Material properties Typical value Test Method",
            "Density 1.2 g/cm3 ISO 1183",
            "2/2",
            "TECHNICAL DATA SHEET",
            "Test PLA",
            "Thermal properties",
            "Glass Transition Temperature 58°C ISO 11357-1",
        )
        assert (reading["density"], values(reading)) == (1.2, {"glass_transition": 58})

    def test_ends_at_the_next_heading(self) -> None:
        reading = sheet("Material Properties", "Storage and handling", "Melting point 170 °C DSC")
        assert reading["measurements"] == []


class TestItsSettings:
    def test_are_read_from_the_box(self) -> None:
        reading = read("apollox-foaming")
        assert reading["nozzle"] == {"min": 220, "max": 285}
        assert reading["bed"] == {"min": 50, "max": 90}
        assert reading["fan"] == {"min": 0, "max": 50}
        assert reading["print_speed"] == {"min": 10, "max": 200}
        assert reading["min_nozzle"] == 0.2
        assert reading["drying"] == {"temperature": 70, "hours": 12}

    def test_are_read_from_the_sentence_luvocom_wraps(self) -> None:
        reading = read("luvocom-paht-9936")
        assert reading["nozzle"] == {"min": 265, "max": 290}
        assert reading["bed"] == {"min": 50, "max": None}
        assert reading["print_speed"] == {"min": 40, "max": 60}
        # Its predrying is the granulate's.
        assert reading["drying"] is None

    def test_of_2016_are_only_the_print_temperature(self) -> None:
        reading = read("apollox")
        assert (reading["nozzle"], reading["bed"], reading["min_nozzle"]) == ({"min": 235, "max": 255}, None, None)

    def test_of_2016_may_leave_the_print_temperature_empty(self) -> None:
        items: list[Item] = [
            {**item, "text": "-"} if item["text"].startswith("± 235") else item for item in items_of("apollox")
        ]
        reading = read_formfutura(fixture("formfutura-apollox.txt"), items)
        assert reading is not None
        assert (reading["nozzle"], reading["density"]) == (None, 1.11)

    def test_dry_as_a_sentence_says(self) -> None:
        assert read("kratos-pc")["drying"] == {"temperature": 75, "hours": 24}

    @pytest.mark.parametrize(
        ("line", "drying"),
        [
            ("Drying: ≥12 hours at 70°C Drybox: Recommended", {"temperature": 70, "hours": 12}),
            ("Drying: 75°C / 24 hours Drybox: Recommended", {"temperature": 75, "hours": 24}),
            ("Drying: 4-6 hours @ 70-85°C Drybox: Recommended", None),
            ("Drying: Not necessary Drybox: Not necessary", None),
        ],
    )
    def test_dry_only_at_one_temperature_for_one_time(self, line: str, drying: Drying | None) -> None:
        assert sheet(line, "Material properties")["drying"] == drying


@pytest.mark.parametrize(
    ("name", "title", "settings"),
    [
        (
            "galaxy-pla-ocr",
            "Galaxy PLA",
            ({"min": 185, "max": 215}, {"min": 50, "max": 60}, {"min": 80, "max": 100}, {"min": 25, "max": 90}),
        ),
        (
            "titanx-ocr",
            "TitanX",
            ({"min": 245, "max": 270}, {"min": 100, "max": 110}, {"min": 0, "max": 50}, {"min": 60, "max": 80}),
        ),
    ],
)
def test_reads_a_sheet_drawn_as_pictures_from_its_ocr_text(name: str, title: str, settings: tuple[object, ...]) -> None:
    # These sheets have no text layer: their text is OCR's (catalog.datasheets.ocr) on Linux x86_64, with
    # the logo's words beside the title and the print settings without a colon.
    reading = read_formfutura(fixture(f"formfutura-{name}.txt"), [])
    assert reading is not None
    assert (reading["title"], reading["version"]) == (title, "23-8-2024")
    assert (reading["nozzle"], reading["bed"], reading["fan"], reading["print_speed"]) == settings


def test_reads_strenght_as_strength_and_converts_kg_per_cm2() -> None:
    reading = read_formfutura(fixture("formfutura-titanx-ocr.txt"), [])
    assert reading is not None
    kept = {each["property"]: each["value"] for each in reading["measurements"]}
    assert (kept["tensile_strength_yield"], kept["flexural_strength"]) == (45.1, 72.6)
    assert check(record_of(reading, "FormFutura", name="TitanX"), fixture("formfutura-titanx-ocr.txt")) == []
