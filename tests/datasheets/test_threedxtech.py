import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.threedxtech import _tables_of, read_threedxtech
from catalog.datasheets.record import Reading
from tests.helpers import fixture, made, record_of, values


def read(name: str) -> Reading:
    reading = read_threedxtech(fixture(name))
    assert reading is not None
    return reading


CF = read("3dxtech-abs-cf.txt")


def test_wrapped_rows_keep_their_fragments_without_crossing_table_boundaries() -> None:
    assert _tables_of(
        [
            "Thermal Properties Standard Unit Metric",
            "Glass Transition Temperature",
            "(Tg) DSC",
            "°C 105",
            "Deflection Temperature at 0.45",
            "MPa (66psi) ISO 75",
            "°C 76",
            "(see notes)",
            "Melting Temperature DSC °C 220",
            "",
            "not a continuation",
            "Melting Temperature DSC °C 221",
            "Physical Properties Standard Unit Metric",
            "not a continuation",
            "Density ISO 1183 g/cm³ 1.11",
            "Disclaimer",
            "also not a continuation",
        ]
    ) == [
        [
            "Glass Transition Temperature (Tg) DSC °C 105",
            "Deflection Temperature at 0.45 MPa (66psi) ISO 75 °C 76 (see notes)",
            "Melting Temperature DSC °C 220",
            "Melting Temperature DSC °C 221",
        ],
        ["Density ISO 1183 g/cm³ 1.11"],
    ]


@pytest.mark.parametrize("marker", ["N/A", "/", "-"])
def test_a_wrapped_no_result_marker_completes_a_row_without_a_digit(marker: str) -> None:
    assert _tables_of(
        [
            "Thermal Properties Standard Unit Metric",
            "Glass Transition Temperature",
            "(Tg) DSC",
            f"°C {marker}",
            "Deflection Temperature at 0.45 MPa ISO 75 °C 76",
        ]
    ) == [
        [
            f"Glass Transition Temperature (Tg) DSC °C {marker}",
            "Deflection Temperature at 0.45 MPa ISO 75 °C 76",
        ]
    ]


class TestA3DXTechDataSheet:
    def test_names_its_product_and_revision(self) -> None:
        assert CF["title"] == "CarbonX™ Carbon Fiber ABS 3D Printing Filament"
        assert CF["version"] == "Rev 3.0"

    def test_reads_every_table_including_a_row_whose_label_wraps(self) -> None:
        assert CF["density"] == 1.11
        assert values(CF) == {
            "tensile_strength": 46,
            "tensile_modulus": 5210,
            "elongation_at_break": 2,
            "flexural_strength": 76,
            "flexural_modulus": 5260,
            "glass_transition": 105,
            # "Deflection Temperature at 0.45" / "MPa (66psi) ISO 75 °C 76": the psi is the load restated.
            "heat_deflection_045": 76,
        }
        assert CF["unparsed"] == []

    def test_quotes_how_its_test_pieces_were_printed(self) -> None:
        specimen = CF["specimen"]
        assert specimen is not None
        assert specimen["source_quote"] == (
            "Printed Specimen Conditions; Printer: Open Source FDM/FFF; Nozzle: 0.4mm; Layer Height: 0.25mm; "
            "Infill: 100%, +/- 45°; Extrusion Temp: 230°C; Bed Temp: 110°C; Specimen Orientation: XY Flat"
        )
        # The orientation is the list's, not a row's, so no result claims one.
        assert all(result["direction"] is None for result in CF["measurements"])

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(CF, "3DXTech"), fixture("3dxtech-abs-cf.txt")) == []


class TestOther3DXTechLayouts:
    def test_reads_tables_headed_metric_and_a_label_wrapped_onto_tg(self) -> None:
        peek = read("3dxtech-peek.txt")
        assert {k: values(peek)[k] for k in ("tensile_strength", "glass_transition", "heat_deflection_045")} == {
            "tensile_strength": 100,
            "glass_transition": 143,
            "heat_deflection_045": 140,
        }
        assert peek["unparsed"] == []
        assert check(record_of(peek, "3DXTech"), fixture("3dxtech-peek.txt")) == []

    def test_a_row_with_no_result_does_not_take_the_next_row(self) -> None:
        sheet = fixture("3dxtech-abs-cf.txt").replace("(Tg) DSC °C 105", "(Tg) DSC °C N/A")
        reading = read_threedxtech(sheet)
        assert reading is not None
        assert "glass_transition" not in values(reading)
        assert values(reading)["heat_deflection_045"] == 76

    def test_reads_iso_180_a_as_izods_notched_test(self) -> None:
        assert values(read("3dxtech-pctg.txt"))["izod_impact_strength_notched"] == 8

    def test_another_makers_sheet_is_not_3dxtechs(self) -> None:
        assert read_threedxtech(fixture("bambu-v3.txt")) is None
        unsigned = fixture("3dxtech-pes.txt").replace("www.3dxtech.com", "www.example.com")
        assert read_threedxtech(unsigned) is None

    def test_the_makers_address_may_share_its_line(self) -> None:
        shared = fixture("3dxtech-pes.txt").replace("www.3dxtech.com", "3DXTech Advanced Materials | www.3dxtech.com")
        assert values(read_threedxtech(shared)) == {"glass_transition": 225}


class TestA3DXTechSheetWithNoPrintedSpecimenConditions:
    def test_labels_results_from_test_pieces_as_not_said(self) -> None:
        pes = read("3dxtech-pes.txt")
        assert (pes["title"], pes["version"], pes["specimen"]) == ("THERMAX™ PES 3D Printing Filament", "Rev 1.0", None)
        assert pes["density"] == 1.37
        assert values(pes) == {"glass_transition": 225}
        assert made(pes) == {
            "Tensile Strength, Yield ISO 527 MPa 86": None,
            "Tensile Modulus ISO 527 MPa 2640": None,
            "Tensile Elongation, Yield ISO 527 % 6.9": None,
            "Flexural Strength ISO 178 MPa 86": None,
            "Flexural Modulus ISO 178 MPa 2370": None,
            "Deflection Temperature at 1.80 MPa (260psi) ISO 75 °C 205": None,
        }
        assert pes["excluded"] == []
        assert pes["unparsed"] == []
        assert check(record_of(pes, "3DXTech"), fixture("3dxtech-pes.txt")) == []

    def test_reads_a_melting_temperature_and_takes_no_print_recommendation_as_a_specimen(self) -> None:
        pa6 = read("3dxtech-wearx-pa6.txt")
        assert pa6["specimen"] is None
        assert pa6["density"] == 1.18
        assert values(pa6) == {"melting_temperature": 198, "glass_transition": 76}
        assert made(pa6)["Deflection Temperature at 0.45 MPa (66psi) ISO 75 °C 143"] is None
        assert pa6["unparsed"] == []
        assert check(record_of(pa6, "3DXTech"), fixture("3dxtech-wearx-pa6.txt")) == []


class TestASheetGivingEachResultsOrientation:
    ESD = read("3dxtech-esd-pla.txt")

    def results(self) -> dict[tuple[str, str | None], float | None]:
        return {(r["property"], r["direction"]): r["value"] for r in self.ESD["measurements"]}

    def test_names_its_product_and_revision(self) -> None:
        assert (self.ESD["title"], self.ESD["version"], self.ESD["density"]) == ("ESD-PLA", "Rev 1.0", 1.26)

    def test_says_how_its_pieces_were_printed_in_its_printer_table(self) -> None:
        assert self.ESD["specimen"] == {
            "process": "printed",
            "source_quote": "Printer Nozzle Temp (°C) Bed Temp (°C) Print Speed (mm/s) Layer Height (mm) Infill; "
            "Bambu P1S 240 55 246 0.20 Solid",
        }

    def test_reads_vertical_as_z_and_flat_and_edge_as_x_y(self) -> None:
        assert self.results() == {
            ("tensile_strength", "Z"): 23,
            ("tensile_modulus", "Z"): 2500,
            ("tensile_strength", "XY"): 41,
            ("tensile_modulus", "XY"): 3100,
            ("flexural_strength", "XY"): 51.4,
            ("flexural_modulus", "XY"): 2800,
            ("izod_impact_strength", "XY"): 8.21,
            ("glass_transition", None): 60,
            ("heat_deflection_045", None): 55,
        }
        # Edge's tensile results repeat Flat's direction.
        assert self.ESD["unparsed"] == [
            "(repeated) Tensile Strength ASTM D638 Edge MPa 38.7",
            "(repeated) Tensile Modulus ASTM D638 GPa 2.9 | Edge",
        ]

    def test_quotes_the_orientation_a_modulus_row_shares_with_its_strength_row(self) -> None:
        quotes = {r["property"]: r["source_quote"] for r in self.ESD["measurements"] if r["direction"] == "Z"}
        assert quotes["tensile_modulus"] == "Tensile Modulus ASTM D638 GPa 2.5 | Vertical"
        # Glass transition, by another method under Izod's "Flat", takes no orientation.
        assert ("glass_transition", "XY") not in self.results()

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(self.ESD, "3DXTech"), fixture("3dxtech-esd-pla.txt")) == []


def test_an_oriented_row_given_as_a_range_is_read_and_an_empty_one_passed_by() -> None:
    text = fixture("3dxtech-esd-pla.txt").replace("Flat\nMPa 41", "Flat\nMPa 41-43").replace("GPa 2.5", "GPa N/A")
    reading = read_threedxtech(text)
    assert reading is not None
    flat = next(r for r in reading["measurements"] if r["source_quote"] == "Tensile Strength ASTM D638 Flat MPa 41-43")
    assert (flat["direction"], flat["value"], flat.get("low"), flat.get("high")) == ("XY", None, 41, 43)
    assert not {r["property"] for r in reading["measurements"] if r["direction"] == "Z"} & {"tensile_modulus"}


def test_an_oriented_row_that_is_no_one_result_is_listed() -> None:
    reading = read_threedxtech(fixture("3dxtech-esd-pla.txt").replace("Flat\nMPa 41", "Flat\nMPa 41 43"))
    assert reading is not None
    assert "Tensile Strength ASTM D638 Flat MPa 41 43" in reading["unparsed"]


def test_a_printer_header_without_its_row_says_nothing_of_how_pieces_were_printed() -> None:
    text = fixture("3dxtech-esd-pla.txt").replace("Bambu P1S 240 55 246 0.20 Solid", "See the note below")
    reading = read_threedxtech(text)
    assert reading is not None
    assert reading["specimen"] is None


def test_a_printer_table_alone_does_not_make_another_makers_sheet_3dxtechs() -> None:
    assert read_threedxtech(fixture("3dxtech-esd-pla.txt").replace("3DXSTAT", "ACME")) is None


def esd(old: str, new: str) -> dict[tuple[str, str | None], str]:
    reading = read_threedxtech(fixture("3dxtech-esd-pla.txt").replace(old, new, 1))
    assert reading is not None
    return {(r["property"], r["direction"]): r["source_quote"] for r in reading["measurements"]}


def test_a_qualified_orientation_gives_no_direction_to_its_row_or_the_one_under_it() -> None:
    quotes = esd("Vertical\nMPa 23", "Vertical xz\nMPa 23")
    assert ("tensile_strength", "Z") not in quotes
    assert ("tensile_modulus", "Z") not in quotes


def test_a_modulus_row_does_not_take_the_orientation_of_a_row_in_another_table() -> None:
    header = "Mechanical Property Testing Standard Orientation Unit Typical Value"
    quotes = esd("MPa 23\nTensile Modulus", f"MPa 23\n{header}\nTensile Modulus")
    assert ("tensile_strength", "Z") in quotes
    assert ("tensile_modulus", "Z") not in quotes


def test_a_modulus_row_stating_its_own_direction_keeps_it() -> None:
    quotes = esd("Tensile Modulus ASTM D638 GPa 2.5", "Tensile Modulus ASTM D638 (X-Y) GPa 2.5")
    assert quotes[("tensile_modulus", "XY")] == "Tensile Modulus ASTM D638 (X-Y) GPa 2.5"
    assert ("tensile_modulus", "Z") not in quotes


def test_a_sheet_naming_its_product_above_tech_data_sheet_is_named_so() -> None:
    text = fixture("3dxtech-esd-pla.txt").replace("Technical Data Sheet: ESD-PLA", "ESD-PLA\nTech Data Sheet")
    reading = read_threedxtech(text)
    assert reading is not None
    assert reading["title"] == "ESD-PLA"
