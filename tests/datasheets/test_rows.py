"""Rows as different makers' data sheets write them, read by the one shared reader."""

import pytest

from catalog.datasheets import rows
from catalog.datasheets.record import Direction, Measurement
from catalog.datasheets.rows import _conditions, _load_of, _standards, _without_method, _without_units, read_row
from catalog.datasheets.text import UNSURE


def one(row: str, columns: list[Direction] | None = None) -> Measurement:
    """The one measurement a row gives."""
    taken = read_row(row, columns=columns)
    assert isinstance(taken, list), f"{row} → {taken}"
    assert len(taken) == 1, f"{row} → {taken}"
    return taken[0]


def brief(m: Measurement) -> list[object]:
    return [m["property"], m["direction"], m["value"], m["plus_minus"], m["unit"]]


class TestWhateverOrderARowsColumnsComeIn:
    def test_label_method_unit_value(self) -> None:
        assert brief(one("Tensile Strength, Break ISO 527 MPa 58")) == ["tensile_strength", None, 58, None, "MPa"]
        assert one("Tensile Strength, Break ISO 527 MPa 58")["standard"] == "ISO 527"

    def test_label_method_value_unit(self) -> None:
        assert brief(one("Tensile strength (X-Y) ISO 527, GB/T 1040 25.1 ± 0.5 (MPa)")) == [
            "tensile_strength",
            "XY",
            25.1,
            0.5,
            "MPa",
        ]

    def test_label_with_its_unit_value_method(self) -> None:
        assert brief(one("Density [g/cm3] 1.07 ISO 1183")) == ["density", None, 1.07, None, "g/cm³"]

    def test_direction_first_then_a_label_in_two_languages(self) -> None:
        row = "拉伸强度(X-Y) Tensile Strength ISO 527/2 50 mm/min MPa 31.4±4"
        assert brief(one(row)) == ["tensile_strength", "XY", 31.4, 4, "MPa"]
        assert one(row)["standard"] == "ISO 527/2 50 mm/min"

    def test_a_direction_written_as_an_axis_and_mpa_written_mpa(self) -> None:
        assert brief(one("Tensile strength (XY axis) GB/T 1040 57 MPa")) == ["tensile_strength", "XY", 57, None, "MPa"]
        assert brief(one("Flexural Strength (Z) GB/T 9341 30.1 Mpa")) == ["flexural_strength", "Z", 30.1, None, "MPa"]
        assert one("Tensile strength (Z axis) GB/T 1040 30 MPa")["direction"] == "Z"

    def test_a_direction_run_into_the_label(self) -> None:
        row = "Elongation at breakX-Z 50mm/min GB/T 1040.2 % 1.8"
        assert brief(one(row)) == ["elongation_at_break", "Z", 1.8, None, "%"]
        assert one(row)["source_quote"] == row

    def test_a_direction_before_the_unit_in_one_bracket(self) -> None:
        assert brief(one("Tensile strength (Z, MPa) 27.2±0.3")) == ["tensile_strength", "Z", 27.2, 0.3, "MPa"]
        assert brief(one("Tensile strength (X-Y, MPa) 40.4±0.86")) == ["tensile_strength", "XY", 40.4, 0.86, "MPa"]


class TestNumbersThatAreNotTheResult:
    def test_an_astm_method_by_its_number_alone(self) -> None:
        assert brief(one("Specific Gravity 1.24 g/cm3 D 792")) == ["density", None, 1.24, None, "g/cm³"]
        assert one("Glass Transition Temperature 80°C D3418")["standard"] == "D3418"

    def test_a_test_pieces_size_and_how_it_was_made(self) -> None:
        row = "Charpy impact strength (sample 80x10x4 mm) Notched, 3D printing 3.5 kJ/m2 ISO 179-1eA"
        assert brief(one(row)) == ["impact_strength_notched", None, 3.5, None, "kJ/m2"]

    def test_a_load_in_meganewtons(self) -> None:
        assert brief(one("Heat Deflection Temperature 0.45mn/m2* 84°C ISO 75")) == [
            "heat_deflection_045",
            None,
            84,
            None,
            "°C",
        ]

    def test_gpa_written_gpa(self) -> None:
        assert brief(one("Tensile Modulus 3.5 Gpa D 882")) == ["tensile_modulus", None, 3500, None, "MPa"]

    def test_a_test_conditions_temperature_rate_load_or_energy_is_part_of_the_method(self) -> None:
        assert brief(one("Density ISO 1183 23℃ g/cm3 1.02")) == ["density", None, 1.02, None, "g/cm³"]
        assert brief(one("Vicat Softening Temp. ISO 306 5kg, 50℃/h ℃ 86")) == [
            "vicat_softening",
            None,
            86,
            None,
            "°C",
        ]
        assert brief(one("Charpy Impact strenght 2.75J GB/T 1843 kJ/m2 15.2")) == [
            "impact_strength",
            None,
            15.2,
            None,
            "kJ/m2",
        ]
        assert one("Melt Index 260 °C, 2.16 kg 34.2 ± 3.8 g/10 min")["standard"] == "260 °C, 2.16 kg"
        assert one("Melt Mass-flow Rate ISO 1133 220℃/10 kg g/10 min 20±10")["value"] == 20
        assert brief(one("Glass transition temperature oC -30")) == ["glass_transition", None, -30, None, "°C"]
        assert one("Density ISO 1183, GB/T 1033 1.15 (g/cm3 at 21.4˚C)")["value"] == 1.15
        assert one("Notched impact strength ASTM D256 kj/m² 140 @ 23°C")["value"] == 140

    def test_a_load_restated_in_psi(self) -> None:
        taken = one("Deflection Temperature at 0.45 MPa (66psi) ISO 75 °C 76")
        assert brief(taken) == ["heat_deflection_045", None, 76, None, "°C"]
        assert taken["standard"] == "0.45 MPa (66psi) ISO 75"

    def test_footnote_marks_and_decimal_commas(self) -> None:
        assert one("VICAT A (VST) ASTM D1525 °C 96*")["value"] == 96
        assert brief(one("Tensile strength ASTM D638 MPa 62,2 ±3")) == ["tensile_strength", None, 62.2, 3, "MPa"]
        assert one("Tensile Strength @ Yield ISO 527 MPa 27,8")["value"] == 27.8

    def test_units_as_makers_spell_them(self) -> None:
        assert one("Charpy Impact Strength (Notched) @ 23 ℃ ISO 179 kJ/m 2 18")["unit"] == "kJ/m2"
        assert one("Notched Charpy impact strength (X-Y) ISO 179, GB/T 1043 2.6 ± 0.4 (kJ/㎡)")["unit"] == "kJ/m2"
        assert one("Izod Impact, Notched ISO 180 KJ/M2 8")["unit"] == "kJ/m2"
        assert one("Specific Density ISO 1183 g/cm 3 1.05")["unit"] == "g/cm³"
        assert one("Density ISO 1183 g/cc 1.09")["unit"] == "g/cm³"

    def test_a_standards_year_after_its_colon_and_a_space(self) -> None:
        vicat = one("Vicat softening temp. ISO 306: 2022 148.3°C (as printed)")
        assert [vicat["value"], vicat["standard"]] == [148.3, "ISO 306: 2022"]
        assert one("Melt index ISO 1133-1: 2022 24.43 g/10min")["value"] == 24.43

    def test_gpa_is_written_as_mpa(self) -> None:
        assert brief(one("Tensile Modulus [GPa] 1.6 ± 0.1 ISO 527-1")) == ["tensile_modulus", None, 1600, 100, "MPa"]

    @pytest.mark.parametrize(
        ("row", "property", "value", "unit"),
        [
            # Kilograms-force, to as many digits as the sheet gives and at least three; thousands
            # written with a point, a space or a comma.
            ("Tensile strength at yield (50mm/min) 630 kg/cm2 ASTM D 638", "tensile_strength_yield", 61.8, "MPa"),
            ("Tensile Strength @ Yield ASTM D638 Kgf/cm2 455", "tensile_strength_yield", 44.6, "MPa"),
            ("Flexural Modulus (15mm/min) 24.000 kg/cm2 ASTM D 790", "flexural_modulus", 2350, "MPa"),
            ("Flexural Modulus, 3.2mm (15mm/min) | 25 000 kg/cm2 | D 790", "flexural_modulus", 2450, "MPa"),
            ("Flexural Modulus ASTM D790 Kgf/cm2 22,000", "flexural_modulus", 2160, "MPa"),
            ("Tensile modulus 22100 kg / cm² ASTM D790", "tensile_modulus", 2170, "MPa"),
            # Foot-pounds per square inch, and joules per square centimetre.
            (
                "Charpy notched impact strength, 23°C 2.57 ft.lb/in2 ISO 179/1eU",
                "impact_strength_notched",
                5.4,
                "kJ/m2",
            ),
            (
                "Impact strength | 2,09 J/cm2 | ISO 79 | 3D printed horizontal (XY axis)",
                "impact_strength",
                20.9,
                "kJ/m2",
            ),
            # N/mm² is MPa, written beside it or not.
            ("Tensile strength DIN EN ISO 527 MPa (N/mm²) 79", "tensile_strength", 79, "MPa"),
        ],
    )
    def test_a_unit_the_records_do_not_use_is_converted(self, row: str, property: str, value: float, unit: str) -> None:
        taken = one(row.replace(" | ", " "))
        assert [taken["property"], taken["value"], taken["unit"]] == [property, value, unit]

    @pytest.mark.parametrize(
        ("row", "property", "value"),
        [
            ("Notched Izod Impact 16 J/m D 256", "izod_impact_strength_notched", 16),
            ("Résilience Izod entaillé ASTM D256 J/m 16", "izod_impact_strength_notched", 16),
            # A value after its unit is no power of it.
            ("Résilience Izod entaillé ASTM D256 J/m 26", "izod_impact_strength_notched", 26),
            ("Izod notched ASTM D256 J/m 240", "izod_impact_strength_notched", 240),
            ("Kerbschlagzähigkeit (Izod) 324 J/m ASTM D256 23 °C, 3,2 mm", "izod_impact_strength_notched", 324),
            ("Notched Izod impact strength (3.2mm, 23°C) 435 J/m ASTM D256", "izod_impact_strength_notched", 435),
            ("Izod Impact Strength, Notched, 3.2mm, 450 J/m D 256", "izod_impact_strength_notched", 450),
            ("Notched Izod Impact 142 Jm-1", "izod_impact_strength_notched", 142),
        ],
    )
    def test_an_izod_result_per_metre_of_notch_is_kept_in_the_sheets_unit(
        self, row: str, property: str, value: float
    ) -> None:
        taken = one(row)
        assert [taken["property"], taken["value"], taken["unit"]] == [property, value, "J/m"]

    @pytest.mark.parametrize("unit", ["J/m2", "J/m²", "J/m^2", "J/m 2", "J / m ²"])
    def test_joules_per_area_are_not_per_metre(self, unit: str) -> None:
        assert read_row(f"Notched Izod Impact 16 {unit} ASTM D256") is None
        assert read_row(f"Notched Izod Impact ASTM D256 {unit} 16") is None

    def test_a_load_or_a_pieces_thickness_is_no_unit_to_convert(self) -> None:
        # A Vicat load in kilograms per centimetre, with no power, is no kilograms-force per area.
        assert read_row("TEMPERATURA MIĘKNIĘCIA VICAT ASTM D1525 5Kg /cm 1Kg /cm 94 103 OC OC") is None
        # Notched Izod per inch of notch is J/m, not per area.
        assert one("Notched Izod Impact, ft-lb/in (J/m) (160) D256")["unit"] == "J/m"
        assert (
            one("Tensile Strength at Yield, 3.2mm (50mm/min) | 460 kg/cm2 | D 638".replace(" | ", " "))["standard"]
            == "3.2mm (50mm/min), D 638"
        )


class TestWhatAResultIsCalled:
    def test_yield_and_break_are_different_results(self) -> None:
        assert one("Tensile Strength @ Yield ISO 527 MPa 45")["property"] == "tensile_strength_yield"
        assert one("Tensile Yield Strength for Filament [MPa] 40 ± 1 ISO 527")["property"] == "tensile_strength_yield"
        assert one("Elongation @ Yield ISO 527 % 2.5")["property"] == "elongation_at_yield"
        # 3DXTech's way: the result, a comma, then which.
        assert one("Tensile Strength, Yield ISO 527 MPa 86")["property"] == "tensile_strength_yield"
        assert one("Tensile Elongation, Yield ISO 527 % 6.9")["property"] == "elongation_at_yield"
        assert one("Tensile Strength, Break ISO 527 MPa 68")["property"] == "tensile_strength"
        assert one("Tensile Elongation, Break ISO 527 % 3.8")["property"] == "elongation_at_break"
        assert one("Nominal elongation at break ASTM D638 % 20")["property"] == "elongation_at_break"

    def test_names_and_misspellings_for_the_same_result(self) -> None:
        assert one("Elastic modulus X-Y 50mm/min GB/T 1040.1-2006 MPa 1203.9")["property"] == "tensile_modulus"
        assert one("Young's Modulus (Z) ISO 527, GB/T 1040 1960 ± 110 MPA")["property"] == "tensile_modulus"
        assert one("Flexular Modulus ISO 178 MPa 2300")["property"] == "flexural_modulus"
        assert one("Flexural modulus (E-Modulus) ASTM D790 MPa 3500 ±200")["property"] == "flexural_modulus"
        assert one("Bending strength 2mm/min GB/T 9341 MPa 50.1")["property"] == "flexural_strength"
        assert one("Melt Temperature DSC °C 343")["property"] == "melting_temperature"
        assert one("Melting Point (Tm) DSC °C 343")["property"] == "melting_temperature"
        assert one("Melting temp. DSC, 10°C/min 158.9°C")["property"] == "melting_temperature"
        assert one("Crystalization temp. DSC, 10°C/min 113.3°C")["property"] == "crystallization_temperature"

    def test_notched_unnotched_and_izod_impact_are_different_results(self) -> None:
        notched = "Notched Charpy impact strength (X-Y) ISO 179, GB/T 1043 2.6 ± 0.4 (kJ/㎡)"
        assert one(notched)["property"] == "impact_strength_notched"
        assert one("Unnotched impact strength ASTM D256 kj/m² 29 @ -30°C")["property"] == "impact_strength"
        izod = "Izod Impact Strength (Notched) @ 23 ℃ ISO 180 kJ/m 2 17,6"
        assert one(izod)["property"] == "izod_impact_strength_notched"
        assert one("Un-notched charpy impact strength (X-Y) ISO 179 51.7 ± 4.58 kJ/m2")["property"] == "impact_strength"

    def test_iso_180_a_is_izods_notched_test(self) -> None:
        assert one("Izod Impact ISO 180/A kJ/m2 8")["property"] == "izod_impact_strength_notched"
        assert one("Izod Impact ISO 180/1A kJ/m2 8")["property"] == "izod_impact_strength_notched"
        assert one("Izod Impact ISO 180/U kJ/m2 30")["property"] == "izod_impact_strength"
        assert one("Izod Impact ISO 180/A kJ/m2 8")["standard"] == "ISO 180/A"
        assert one("Izod Impact ISO 180/1A kJ/m2 8")["standard"] == "ISO 180/1A"

    def test_heat_deflection_is_named_by_its_load_wherever_the_load_is_written(self) -> None:
        assert one("Heat Distortion Temperature @ 1.8 MPa ISO 75 °C 100*")["property"] == "heat_deflection_18"
        assert one("Heat Deflection Temperature (0.45 MPa) [°C] 93 ISO 75")["property"] == "heat_deflection_045"
        assert one("(X-Y) Heat Distortion (HDT) ISO 75 0.45 MPa ℃ 95±5")["property"] == "heat_deflection_045"
        assert one("HDT/B ASTM D648 °C 96")["property"] == "heat_deflection_045"
        # Its method and its load, which say the same; but not two loads.
        assert one("HDT @ 1.80 MPa (℃) | 69 | Method A")["property"] == "heat_deflection_18"
        assert read_row("HDT (℃) 69 Method A 0.45 MPa") is None

    def test_siraya_techs_way_of_writing_a_row(self) -> None:
        tensile = one("Tensile Stress at Break (MPa) | 49.9 | ASTM D638 | Tested on X/Y axis")
        assert (tensile["property"], tensile["direction"], tensile["value"]) == ("tensile_strength", "XY", 49.9)
        assert one("Tensile Stress at Break Z | 35 MPa | ASTM D638")["direction"] == "Z"
        assert one("Charpy impact strength (KJ/m^2) | 8.2 | ASTM D6110")["unit"] == "kJ/m2"
        # The test's temperature and the standard's method are no results.
        izod = one("IZOD Impact (Notched 72F) (J/m) | 15 | ASTM D256")
        assert (izod["property"], izod["value"]) == ("izod_impact_strength_notched", 15)
        assert one("Water Absorption | 0.5% | ISO 62 Method 1")["value"] == 0.5

    def test_how_long_a_piece_was_soaked_is_a_condition(self) -> None:
        # FormFutura's PPSU.
        assert one("Water Absorption (24h) 0.37% ASTM D570")["value"] == 0.37

    def test_a_heat_deflection_load_in_kilograms_force_names_its_method(self) -> None:
        # AURAPOL's ASA: 4.6 kgf/cm² is 0.45 MPa, 18.6 kgf/cm² 1.8 MPa.
        low = one("Heat deflection temperature ASTM D648 (4.6 kg) 96°C")
        assert (low["property"], low["value"]) == ("heat_deflection_045", 96)
        high = one("Heat deflection temperature ASTM D648 (18.6 kg/cm²) 86°C")
        assert (high["property"], high["value"]) == ("heat_deflection_18", 86)
        # Not the end of another number, nor a melt flow's load.
        assert read_row("Heat deflection temperature ASTM D648 (14.6 kg) 96°C") is None
        assert one("Melt Flow Index ASTM D1238 (220°C/10 kg) 6 g/10 min")["property"] == "melt_flow_rate"
        # Francofil's row gives both loads, so it names neither.
        assert _load_of('TEMPERATURA (UNANNEALED),1/4" ASTM D648 18.56Kg /cm 4.6Kg /cm 81 94') is None

    def test_a_tensile_impact_strength_is_not_kept(self) -> None:
        assert read_row("Tensile Impact Strength (3.18mm) 399 kJ/m2 ASTM D1822") == "skip"

    def test_a_pieces_thickness_in_brackets_is_no_part_of_what_the_row_measures(self) -> None:
        # AURAPOL's ASA, whose "(3.2mm/yield)" rows are yield results.
        assert one("Tensile strenght (3.2mm/yield) ASTM D638 (50mm/min) 40 Mpa")["property"] == "tensile_strength_yield"
        assert one("Tensile elongation (3.2 mm/yield) ASTM D638 (50mm/min) 5 %")["property"] == "elongation_at_yield"
        assert one("Tensile elongation (3.2 mm/break) ASTM D638 (50mm/min) 35 %")["property"] == "elongation_at_break"
        assert one("Tensile modulus (3.2mm) ASTM D638 (1mm/min) 1726 Mpa")["value"] == 1726

    def test_a_load_in_capital_kg_is_a_condition(self) -> None:
        # FormFutura's ApolloX.
        assert one("Melt flow rate | 45 g/10min | ISO 1133 | 260° C/5Kg")["value"] == 45

    def test_a_method_keeps_no_bracket_it_does_not_open(self) -> None:
        assert one("Melting temperature (DSC), 10°C/min 185°C ISO 3146")["standard"] == "DSC, 10°C/min, ISO 3146"
        assert one("Melt Flow Index (220°C, 10kg) 5 g/10min ASTM D1238")["standard"] == "220°C, 10kg, ASTM D1238"
        assert one("Melting Point (C) | 250 | ASTM D3418")["unit"] == "°C"

    def test_the_upright_specimen_is_z_however_the_maker_writes_it(self) -> None:
        assert one("Tensile strength X-Z 50mm/min GB/T 1843 MPa 22.7")["direction"] == "Z"


class TestRowsWithMoreThanOneValue:
    def test_a_table_with_a_column_per_direction(self) -> None:
        taken = read_row("Tensile Yield Strength [MPa] 42 ± 1 45 ± 2 ISO 527-1", columns=["XY", "Z"])
        assert isinstance(taken, list)
        assert [brief(m) for m in taken] == [
            ["tensile_strength_yield", "XY", 42, 1, "MPa"],
            ["tensile_strength_yield", "Z", 45, 2, "MPa"],
        ]

    def test_an_impact_row_giving_unnotched_then_notched(self) -> None:
        taken = read_row("Impact Strength (X-Y) ISO 179, GB/T 1043 19.2 ± 3.7 kJ/m²; 6.3 ± 1.5 (notched)")
        assert isinstance(taken, list)
        assert [brief(m) for m in taken] == [
            ["impact_strength", "XY", 19.2, 3.7, "kJ/m2"],
            ["impact_strength_notched", "XY", 6.3, 1.5, "kJ/m2"],
        ]


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            "Impact Strength (Z) ISO 179, GB/T 1043 25.9 ± 3.3 kJ/m² 18.6 ± 2.3 kJ/m² (Silver)",
            id="two values with no columns to give them",
        ),
        pytest.param("Melt Index 210 °C, 2.16 kg 39.4 ± 3.2 g/min", id="a unit it does not know"),
        pytest.param("Bending Modulus (Z) ISO 178, GB/T 9341 2150 ± 110", id="no unit"),
        pytest.param("Notched charpy impact strength (X-Y) ISO 179 10.1±1.3 kJ/m", id="kJ/m without its power"),
        pytest.param("Heat distortion temperature(° C) ASTM D648 1.8MPa 0.45MPa ℃ 73", id="two loads"),
    ],
)
def test_rows_left_for_a_person(row: str) -> None:
    assert read_row(row) is None


@pytest.mark.parametrize(
    ("row", "property", "direction", "low", "high"),
    [
        pytest.param("Peak Melt Temperature, °C 165-180 D3418", "melting_temperature", None, 165, 180, id="a range"),
        pytest.param(
            "Melting temperature ISO 3146-C °C 180-200",
            "melting_temperature",
            None,
            180,
            200,
            id="a range after its standard",
        ),
        pytest.param(
            "Water absorption, 23°C/24h < 0.3% ISO 62", "water_absorption", None, None, 0.3, id="an upper bound"
        ),
        pytest.param("Impact Strength (X-Y): > 124.8 kJ/m²", "impact_strength", "XY", 124.8, None, id="a lower bound"),
        pytest.param(
            "Breaking Elongation Rate (Z) ISO 527, GB/T 1040 > 350%",
            "elongation_at_break",
            "Z",
            350,
            None,
            id="a lower bound after its standard",
        ),
        pytest.param("Melting temperature from 160 °C", "melting_temperature", None, 160, None, id="a bound in words"),
        pytest.param(
            "Tensile elongation at break, (23°C, 50mm/min, 3.2mm) 35% (Min) ASTM D638",
            "elongation_at_break",
            None,
            35,
            None,
            id="a bound marked as the least",
        ),
    ],
)
def test_ranges_and_bounds_are_read_as_their_ends(
    row: str, property: str, direction: Direction | None, low: float | None, high: float | None
) -> None:
    result = one(row)
    assert (result["property"], result["direction"], result["value"]) == (property, direction, None)
    assert (result.get("low"), result.get("high")) == (low, high)


@pytest.mark.parametrize(
    "row",
    [
        pytest.param("Water absorption < 0.3 % < 0.5 %", id="two bounds"),
        pytest.param("Elongation at break > 50 ± 2 %", id="a bound with a plus-minus"),
        pytest.param("Elongation at break > 50 % (Min)", id="a bound written twice"),
    ],
)
def test_a_bound_that_is_not_one_bound_is_not_read(row: str) -> None:
    assert read_row(row) is None


def test_an_approximate_value_is_read_and_marked_so() -> None:
    result = one("Melting temperature ~160°C")
    assert (result["property"], result["value"], result["unit"], result.get("approximate")) == (
        "melting_temperature",
        160,
        "°C",
        True,
    )


@pytest.mark.parametrize(
    "row",
    [
        pytest.param("Melting temperature DSC, 10°C/min N/A", id="an empty result"),
        pytest.param("(X-Y) Young's Modulus ISO 527/2 1 mm/min MPa /", id="an empty result written as a slash"),
        pytest.param(
            "Deflection at Flexural Strength [mm] 9.0 ± 0.1 9.0 ± 1.0 ISO 178", id="a result the catalog does not keep"
        ),
        pytest.param("Elongation at max. force 14,50% D638", id="elongation where the force peaks"),
        pytest.param("Elongation @Fmax. dry, @50 mm/min ISO 527 ISO 3167 A % 1", id="elongation at Fmax"),
        pytest.param("Elongation at strength ISO 527 % 4", id="elongation at strength"),
        pytest.param("Elongation at strenght ISO 527 % 2.8", id="elongation at strength, misspelt"),
        pytest.param(
            "Tensile Elongation (Indentation Depth) ISO 527-2 % 5.0", id="elongation at strength, as an indentation"
        ),
        pytest.param("Hardness Rockwell ASTM D785 R-Skala 105", id="hardness"),
        pytest.param("Odor Odorless", id="not a result"),
    ],
)
def test_rows_that_are_not_kept(row: str) -> None:
    assert read_row(row) == "skip"


class TestTakingARowApart:
    def test_standards_and_conditions_are_blanked_out_and_listed_as_the_method(self) -> None:
        rest, method = _without_method("Melt Index 210 °C, 2.16 kg ISO 1133 34.2", [_standards, *_conditions])
        assert [piece.text for piece in method] == ["ISO 1133", "210 °C, 2.16 kg"]
        assert rest.split() == ["Melt", "Index", "34.2"]
        assert len(rest) == len("Melt Index 210 °C, 2.16 kg ISO 1133 34.2")

    def test_each_unit_is_blanked_out_and_listed_once_in_the_order_found(self) -> None:
        rest, units = _without_units("33 MPa 20 MPa 4 %")
        assert units == ["MPa", "%"]
        assert rest.split() == ["33", "20", "4"]

    def test_a_row_with_no_unit_or_two_units_is_left_out(self) -> None:
        assert read_row("Density ISO 1183 1.24") is None
        assert read_row("Tensile Strength ISO 527 33 MPa 4 %") is None

    def test_a_temperature_is_a_condition_only_right_after_its_at(self) -> None:
        results = read_row("Heat Deflection Temperature at 0.45 MPa ISO75 55.8 °C")
        assert isinstance(results, list)
        assert [(each["property"], each["value"]) for each in results] == [("heat_deflection_045", 55.8)]
        impact = read_row("Izod Impact Strength ISO 180 at 23 °C 5 kJ/m2")
        assert isinstance(impact, list)
        assert [each["value"] for each in impact] == [5]

    def test_a_unit_written_with_a_caret_and_a_direction_written_with_spaces(self) -> None:
        density = read_row("Density 1.12±0.02 g/cm^3 ASTM D 792")
        impact = read_row("Izod Impact Strength, Notched (X - Y, 23 °C) ISO180 11.2 kJ/m2")
        assert isinstance(density, list)
        assert isinstance(impact, list)
        assert (density[0]["value"], density[0]["unit"]) == (1.12, "g/cm³")
        assert (impact[0]["value"], impact[0]["direction"]) == (11.2, "XY")

    @pytest.mark.parametrize(
        ("row", "value", "standard"),
        [
            ("Modulus of Elasticity x-y (0°) * DIN EN ISO 527-2 Typ 1A * MPa (N/mm²) 12.200", 12200, "ISO 527-2"),
            ("Tensile strength x-y (+ 45°/-45°) * DIN EN ISO 527-2 Typ 1A * MPa (N/mm²) 32,68", 32.68, "ISO 527-2"),
            ("Water absorption (after 24h) DIN ISO 62 % 0,3", 0.3, "ISO 62"),
            ("MFR, G/10 MIN 6 D1238", 6, "D1238"),
        ],
    )
    def test_a_number_that_is_no_result_and_thousands_written_the_german_way(
        self, row: str, value: float, standard: str
    ) -> None:
        taken = read_row(row)
        assert isinstance(taken, list)
        (result,) = taken
        assert result["value"] == value
        assert standard in str(result["standard"])
        assert result["direction"] == ("XY" if "x-y" in row else None)

    @pytest.mark.parametrize(
        ("row", "value"),
        [
            # 3DJAKE's decimals, which read as thousands would be more than any plastic's.
            ("Tensile strength at Yield 39,928 MPa ISO 527", 39.928),
            ("E-Modulus 411,583 MPa ISO 527", 411.583),
            ("Strain at yield 10,166% ISO 527", 10.166),
            ("Impact strength 3,309 kJ/ m² ISO 179", 3.309),
            ("Specific gravity 1,224 g/cc ISO 1183", 1.224),
            ("Strain at yield 2,500% ISO 527", 2.5),
            ("Strain at break 2,500% ISO 527", 2.5),
            ("Impact strength 0,512 kJ/ m² ISO 179", 0.512),
            ("HDT at 0,455 MPa ISO 75 76 °C", 76),
            # Thousands.
            ("E-Modulus 2,650 MPa ISO 527", 2650),
            ("Flexural E-Modulus 12,500 MPa ISO 178", 12500),
            ("Elongation at break 1,020 % ISO 527", 1020),
        ],
    )
    def test_a_comma_before_three_digits_is_a_decimal_point_only_where_it_must_be(self, row: str, value: float) -> None:
        taken = read_row(row)
        assert isinstance(taken, list)
        assert [each["value"] for each in taken] == [value]

    @pytest.mark.parametrize(
        ("row", "property", "standard"),
        [
            ("Flexural E-Modulus 2650 MPa ISO 178", "flexural_modulus", "ISO 178"),
            ("Strain at break 20,4% ISO 527", "elongation_at_break", "ISO 527"),
            ("Tensile strength 55 MPa ASTM D-412", "tensile_strength", "ASTM D-412"),
            ("MFR 9 g/10 min ASTM-D-1238", "melt_flow_rate", "ASTM-D-1238"),
            ("HDT A 72 °C ISO 75", "heat_deflection_18", "HDT A, ISO 75"),
        ],
    )
    def test_labels_and_standards_as_3djake_and_nobufil_write_them(
        self, row: str, property: str, standard: str
    ) -> None:
        taken = read_row(row)
        assert isinstance(taken, list)
        assert [(each["property"], each["standard"]) for each in taken] == [(property, standard)]


@pytest.mark.parametrize(
    ("row", "property", "value"),
    [
        # A load in psi beside its MPa, and a test temperature without its degree sign, are conditions.
        ("Heat Deflection Temperature (HDT) @ 66psi/ 0.45 MPa | ASTM D648 | 49° C", "heat_deflection_045", 49),
        ("Impact Strength (notched Izod, 23C) | ASTM D256 | 19.1 kJ/m2", "izod_impact_strength_notched", 19.1),
        ("Moisture Absorption - 24 hours | ASTM D570 | 0.18 %", "water_absorption", 0.18),
        # Francofil's strain at yield, and its spelling of strength.
        (
            "ISO 527 2,1 % Allongement à la limite d'élasticité - elongation at yield strength",
            "elongation_at_yield",
            2.1,
        ),
        ("ISO 527 51 MPa Contrainte de rupture à la traction - tensile strenght", "tensile_strength", 51),
    ],
)
def test_ninjateks_and_francofils_rows(row: str, property: str, value: float) -> None:
    taken = read_row(row)
    assert isinstance(taken, list)
    assert [(each["property"], each["value"]) for each in taken] == [(property, value)]


@pytest.mark.parametrize(
    ("row", "property"),
    [
        ("Heat deflection temperature (HDT) @ 66 psi 100.5°C ISO 75", "heat_deflection_045"),
        ("Heat deflection temperature (HDT) @ 264psi 95°C ISO 75", "heat_deflection_18"),
        ("Heat Deflection Temperature 71°C ASTM D648 at 66 PSI", "heat_deflection_045"),
    ],
)
def test_a_heat_deflections_load_in_psi_names_its_method(row: str, property: str) -> None:
    assert one(row)["property"] == property


def test_a_heat_deflection_at_neither_load_is_not_taken() -> None:
    assert read_row("Heat Deflection Temperature (HDT) @ 10.75psi/ 0.07 MPa | ASTM D648 | 74° C") is None


@pytest.mark.parametrize(
    "row",
    [
        "Heat Deflection Temperature (HDT) @ 10.66 psi | ASTM D648 | 74° C",
        "HDT @ 1.264 psi | 74 °C",
        "HDT @ 10,66 psi | 74 °C",
    ],
)
def test_a_pressure_that_only_ends_in_a_methods_digits_does_not_name_it(row: str) -> None:
    assert _load_of(row) is None


@pytest.mark.parametrize("row", ["Tensile Strength at 100% | 1600 psi", "Flexural Modulus - 1% Secant | 58000 psi"])
def test_mitsubishis_strength_at_a_stretch_and_secant_strain_are_no_results(row: str) -> None:
    assert read_row(row) == "skip"


@pytest.mark.parametrize(
    ("row", "property", "value"),
    [
        # Voxel PLA's degrees without their sign, and its load in capitals.
        ("Melt Flow Index GB/T 3682 (240C/2.16KG) 20 g/10 min", "melt_flow_rate", 20),
        # Filamentive's "gr/10 min", and its "D12386" for ASTM D1238.
        ("Melt Flow Rate ISO 1133 6.4 gr/10 min", "melt_flow_rate", 6.4),
        ("Melt Flow Rate (210°C, 2.16kg) D12386 6 g/10min", "melt_flow_rate", 6),
        # Arianeplast's speed "(5 mm/Min)", and how long a piece soaked, "après 24 Heures".
        (
            "Contrainte en traction A la rupture (5 mm/Min), 23°C, injection plastique ISO 527 50 MPa",
            "tensile_strength",
            50,
        ),
        ("Reprise d'humidité (dans l'air) après 24 Heures ISO 62-4 0,04 %", "water_absorption", 0.04),
        # Filamentworld's and Arianeplast's labels, in German and French.
        ("Biege-E-Modul | 2450 MPa | ASTM D790", "flexural_modulus", 2450),
        ("Zugfestigkeit (Streckgrenze) 45 MPa ASTM D638", "tensile_strength_yield", 45),
        ("Dichte 1,05 g/cm³ ASTM D792", "density", 1.05),
        ("Module en flexion ASTM D790 GPa 3,8", "flexural_modulus", 3800),
        ("Température de fléchissement sous 0,45 MPa ASTM E2092 °C 55", "heat_deflection_045", 55),
        # kexcelled's "Emodulus" and "Notch impact strength".
        ("Emodulus (Mpa) 1700", "tensile_modulus", 1700),
        ("Notch impact strength (KJ/m2) 8", "impact_strength_notched", 8),
        ("Résistance au choc CHARPY | Entaillé, 23°C ISO 179-1eA 4,0 kJ/m²", "impact_strength_notched", 4),
        ("Résistance au choc CHARPY | Non entaillé, 23°C ISO 179-1eU 45,0 kJ/m²", "impact_strength", 45),
    ],
)
def test_rows_of_filamentives_kexcelleds_voxels_filamentworlds_and_arianeplasts(
    row: str, property: str, value: float
) -> None:
    taken = read_row(row)
    assert isinstance(taken, list)
    assert [(each["property"], each["value"]) for each in taken] == [(property, value)]


def test_a_degree_written_c_at_the_rows_end_is_a_temperature() -> None:
    taken = read_row("Vicat Softening GB/T 1633 72 C")
    assert isinstance(taken, list)
    assert [(each["value"], each["unit"]) for each in taken] == [(72, "°C")]


@pytest.mark.parametrize(("heading", "direction"), [("X,Y-axis", "XY"), ("Z,X-axis", "Z")])
def test_kexcelleds_column_headings_name_a_direction(heading: str, direction: Direction) -> None:
    taken = read_row(f"Tensile strength (Mpa) 32~36 {heading}")
    assert isinstance(taken, list)
    assert [(each["direction"], each.get("low"), each.get("high")) for each in taken] == [(direction, 32, 36)]


@pytest.mark.parametrize(
    ("row", "property", "value", "standard"),
    [
        # American Filament lists a standard's parts, and gives Vicat's method with its load.
        ("Tensile Stress at yield ISO 527 -1/- 2 MPa 50", "tensile_strength_yield", 50, "ISO 527 -1/- 2"),
        ("Vicat Softening Temperature ISO 306/A50 ºC 79", "vicat_softening", 79, "ISO 306/A50"),
        ("Heat Deflection Temperature ISO 75-1/-2 | 1.80 MPa ºC 61", "heat_deflection_18", 61, "ISO 75-1/-2, 1.80 MPa"),
    ],
)
def test_a_standards_listed_parts_and_numbered_method_are_the_standard(
    row: str, property: str, value: float, standard: str
) -> None:
    taken = one(row)
    assert (taken["property"], taken["value"], taken["standard"]) == (property, value, standard)


@pytest.mark.parametrize(
    ("row", "why"),
    [
        (f"Vicat softening temperature {UNSURE} °C ISO 306", rows.OCR_UNSURE),
        ("Charpy impact strength (KJ/m^2) Did not break ISO 179", rows.NO_BREAK),
        ("CHARPY impact strength Unnotched NB kJ/m2 ISO 179-1eU", rows.NO_BREAK),
        ("Young's modulus (Z) ISO 527, GB/T 1040 2200.1 ± 5 2.4 (MPa)", rows.SPLIT_NUMBER),
        ("Charpy impact strength (Z) ISO 179, GB/T 1043 15.7 ± 3 .9 (kJ/㎡ )", rows.SPLIT_NUMBER),
        ("Tensile modulus (23°C, 1mm/min) 2 900 MPa ISO 527-1/-2", rows.SPLIT_NUMBER),
        ("Notched Izod Impact 16 kJ/m D 256", rows.UNREAD_UNIT),
        ("Izod Notched Impact Strength (23°C) 70 kg∙cm/cm ASTM D 256", rows.UNREAD_UNIT),
        ("Tensile Strength at Break 955 psi", rows.UNREAD_UNIT),
        ("Melt volume index 9,5 cm3/10 min ISO 1133 200 °C, 5 kg", rows.UNREAD_UNIT),
        ("Melt Index 210 °C, 2.16 kg 39.4 ± 3.2 g/min", rows.UNREAD_UNIT),
        ("Elongation at break > 50 % (Min)", rows.UNCLEAR_BOUND),
        ("Elongation at break > 50 ± 2 %", rows.UNCLEAR_BOUND),
        ("Water absorption < 0.3 % < 0.5 %", rows.SEVERAL_NUMBERS),
        ("Density", rows.NO_NUMBER),
        ("Bending modulus (X-Y) ISO 178, GB/T 9341", rows.NO_NUMBER),
        ("Heat deflection temperature", rows.NO_NUMBER),
        ("Heat Deflection Temperature 70°C D 648", rows.NO_LOAD),
        ("Heat distortion temperature(° C) ASTM D648 1.8MPa 0.45MPa °C 53", rows.SEVERAL_LOADS),
        # One load in its label and another beside it.
        ("HDT B (1.81mn/m2) 129°C ASTM D 648", rows.SEVERAL_LOADS),
        # Its number is missing before its load is.
        ("Heat deflection temperature 1.8 MPa 0.45 MPa ISO 75", rows.NO_NUMBER),
        ("HDT 8 0. 5 °C 0.45 MPa", rows.SPLIT_NUMBER),
        ("HDT Method B 101 0.45 MPa", rows.NO_UNIT),
        ("Melt Flow Index GB/T 3682 4.8 (190°C/2.16kg)", rows.NO_UNIT),
        ("Tensile Strength ISO 527 33 MPa 4 %", rows.SEVERAL_UNITS),
        ("Tensile Strength (Z) ISO 527 37.3 ± 0.7 MPa 32.4 ± 0.4 MPa", rows.SEVERAL_NUMBERS),
        ("Tensile Strength 40 MPa ISO 527", None),
        ("Tensile Strength N/A", None),
        ("Colour Black", None),
    ],
)
def test_why_a_row_is_not_read(row: str, why: str | None) -> None:
    assert rows.why_unread(row) == why
    # A cause is given exactly for the rows the reader takes nothing from.
    assert (rows.read_row(row) is None) == (why is not None)
