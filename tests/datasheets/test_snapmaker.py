from catalog.datasheets.checks import check
from catalog.datasheets.readers.snapmaker import read_snapmaker
from catalog.datasheets.record import Reading
from tests.helpers import as_printed, fixture, made, record_of, values


def read(name: str) -> Reading:
    reading = read_snapmaker(fixture(name))
    assert reading is not None
    return reading


ABS = read("snapmaker-abs.txt")
PETG = read("snapmaker-petg-hf.txt")
TPU = read("snapmaker-tpu-90a.txt")


def directed(reading: Reading) -> dict[str, float | None]:
    """Each result from printed pieces, or of the plastic itself, by its property and direction."""
    return {
        f"{result['property']}:{result['direction']}": result["value"]
        for result in reading["measurements"]
        if as_printed(result)
    }


class TestASnapmakerDataSheet:
    def test_names_its_product_and_version(self) -> None:
        assert (ABS["title"], ABS["version"]) == ("ABS", "V1.0.2")

    def test_gives_the_recommended_settings_not_the_specimens(self) -> None:
        assert ABS["nozzle"] == {"min": 240, "max": 280}
        assert ABS["bed"] == {"min": 90, "max": 100}
        # On the table's second page, after the printing tips.
        assert ABS["chamber"] == {"min": 60, "max": 70}
        assert ABS["print_speed"] == {"min": 50, "max": 200}
        assert ABS["drying"] == {"temperature": 80, "hours": 6}
        assert ABS["min_nozzle"] == 0.2
        # "Cooling Fan OFF" gives no number.
        assert ABS["fan"] is None
        assert ABS["density"] == 1.04

    def test_quotes_how_its_test_pieces_were_printed(self) -> None:
        specimen = ABS["specimen"]
        assert specimen is not None
        assert specimen["source_quote"] == (
            "Specimen Printing Conditions; Nozzle Temperature 260°C; Bed Temperature 90°C; Printing Speed 50 mm/s; "
            "Infill Density 100%; Based on 0.4 mm nozzle. Printing conditions may vary with different nozzle "
            "diameters.; Tensile Testing Specimen; ISO 527, GB/T 1040; Flexural Testing Specimen; "
            "ISO 178, GB/T 9341; Impact Testing Specimen; ISO 179, GB/T 1043"
        )

    def test_keeps_each_direction_apart_and_reads_a_wrapped_notched_impact(self) -> None:
        assert directed(ABS) == {
            # "9-14 g/10 min".
            "melt_flow_rate:None": None,
            "glass_transition:None": 101,
            "water_absorption:None": 0.35,
            "tensile_modulus:XY": 2246.6,
            "tensile_modulus:Z": 2080.9,
            "tensile_strength:XY": 33.4,
            "tensile_strength:Z": 29.7,
            "elongation_at_break:XY": 17.9,
            "elongation_at_break:Z": 3.1,
            "flexural_modulus:XY": 2127.2,
            "flexural_strength:XY": 56.2,
            # "Impact Strength (X-Y) ISO 179, GB/T 1043", then "18.0 ± 0.9 kJ/m²", then "(Notched)".
            "impact_strength_notched:XY": 18,
        }
        melt = ABS["measurements"][0]
        assert (melt["property"], melt.get("low"), melt.get("high")) == ("melt_flow_rate", 9, 14)
        assert ABS["unparsed"] == []

    def test_labels_results_from_pieces_the_specimen_page_does_not_show_as_not_said(self) -> None:
        assert made(ABS) == {
            "Vicat Softening Temperature ISO 306, GB/T 1633 104°C": None,
            "Heat Deflection Temperature ISO 75, 1.8 MPa 98°C": None,
            "Heat Deflection Temperature ISO 75, 0.45 MPa 100°C": None,
        }
        assert ABS["excluded"] == []

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(ABS, "Snapmaker"), fixture("snapmaker-abs.txt")) == []


class TestASheetWhoseUnitsWrapOntoTheirOwnLines:
    def test_reads_settings_and_a_melt_index_whose_degree_sign_wraps(self) -> None:
        assert PETG["title"] == "PETG HF"
        assert PETG["nozzle"] == {"min": 240, "max": 260}
        assert PETG["drying"] == {"temperature": 65, "hours": 6}
        assert PETG["fan"] == {"min": 20, "max": 40}
        assert PETG["print_speed"] == {"min": None, "max": 300}
        assert values(PETG)["melt_flow_rate"] == 16.3

    def test_reads_the_notched_impact_alone_and_none_that_is_not_marked(self) -> None:
        assert directed(PETG)["impact_strength_notched:XY"] == 4.95
        assert "impact_strength" not in values(PETG)
        assert PETG["unparsed"] == [
            "(only the notched result is read) Impact Strength (X-Y) ISO 179, GB/T 1043 4.95 ± 0.55 kJ/m² (Notched); "
            "20.24 ± 3.95 kJ/m²",
            "(not read: the row does not say whether its pieces were notched) "
            "Impact Strength (Z) ISO 179, GB/T 1043 15.74 ± 3.91 kJ/m²",
        ]

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(PETG, "Snapmaker"), fixture("snapmaker-petg-hf.txt")) == []


class TestASheetWhoseResultsCiteAnotherMethod:
    def test_labels_results_whose_method_has_no_printed_piece_as_not_said_and_skips_stress_at_elongation(
        self,
    ) -> None:
        assert TPU["density"] == 1.12
        assert values(TPU) == {"melt_flow_rate": 6.1, "water_absorption": 0.67}
        assert made(TPU) == {
            "Tensile Strength (Z) ISO 37, GB/T 528 30.1 ± 2.4 MPa": None,
            "Breaking Elongation Rate (X-Y) ISO 37, GB/T 528 592.1 ± 32.9%": None,
        }
        assert TPU["excluded"] == []
        assert TPU["unparsed"] == []
        assert check(record_of(TPU, "Snapmaker"), fixture("snapmaker-tpu-90a.txt")) == []


def test_another_makers_sheet_is_not_snapmakers() -> None:
    assert read_snapmaker(fixture("bambu-v3.txt")) is None
    assert read_snapmaker(fixture("fiberlogy-abs.txt")) is None
    unsigned = fixture("snapmaker-abs.txt").replace("www.snapmaker.com", "www.example.com")
    assert read_snapmaker(unsigned) is None


def test_a_sheet_with_no_printing_conditions_labels_printed_only_results_whose_row_names_a_direction() -> None:
    sheet = fixture("snapmaker-abs.txt").replace("Specimen Printing Conditions", "Specimen Conditions")
    reading = read_snapmaker(sheet)
    assert reading is not None
    assert reading["specimen"] is None
    assert directed(reading)["tensile_strength:XY"] == 33.4
    assert made(reading) == {
        "Vicat Softening Temperature ISO 306, GB/T 1633 104°C": None,
        "Heat Deflection Temperature ISO 75, 1.8 MPa 98°C": None,
        "Heat Deflection Temperature ISO 75, 0.45 MPa 100°C": None,
    }
    assert reading["excluded"] == []
    assert check(record_of(reading, "Snapmaker"), sheet) == []


def test_a_note_that_never_closes_gives_no_specimen_rather_than_the_rest_of_the_sheet() -> None:
    sheet = fixture("snapmaker-abs.txt").replace("different nozzle diameters.", "different nozzles")
    reading = read_snapmaker(sheet)
    assert reading is not None
    assert reading["specimen"] is None
    assert made(reading)["Heat Deflection Temperature ISO 75, 1.8 MPa 98°C"] is None
    assert check(record_of(reading, "Snapmaker"), sheet) == []


def test_gives_what_the_composition_row_says_it_is_made_of() -> None:
    assert PETG["made_of"] == "Thermoplastic Polyester"
    assert TPU["made_of"] == "TPU"
    # Its table sets "Composition" on a line of its own, apart from its value: read by no next line.
    assert ABS["made_of"] is None
