from catalog.datasheets.checks import check
from catalog.datasheets.readers.threedxtech import read_threedxtech
from catalog.datasheets.record import Reading
from tests.helpers import fixture, record_of, values


def read(name: str) -> Reading:
    reading = read_threedxtech(fixture(name))
    assert reading is not None
    return reading


CF = read("3dxtech-abs-cf.txt")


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

    def test_a_sheet_without_printed_specimen_conditions_is_not_this_template(self) -> None:
        molded = fixture("3dxtech-abs-cf.txt").replace("Printed Specimen Conditions", "Specimen Conditions")
        assert read_threedxtech(molded) is None
        assert read_threedxtech(fixture("bambu-v3.txt")) is None
