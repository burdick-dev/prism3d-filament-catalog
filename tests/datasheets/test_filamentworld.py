from catalog.datasheets.checks import check
from catalog.datasheets.readers.filamentworld import read_filamentworld
from catalog.datasheets.vocabulary import BELOW_FREEZING
from tests.helpers import fixture, record_of, unprinted


def test_labels_abs_results_moulded_and_reads_rows_up_to_their_standard() -> None:
    text = fixture("filamentworld-abs.txt")
    reading = read_filamentworld(text)
    assert reading is not None
    assert (reading["title"], reading["version"], reading["density"]) == ("ABS", "11/2026", 1.05)
    assert unprinted(reading) == {
        "tensile_strength_yield": (45, "moulded"),
        # "> 10 %", a lower bound.
        "elongation_at_break": (None, "moulded"),
        "flexural_strength": (73, "moulded"),
        "flexural_modulus": (2450, "moulded"),
        "vicat_softening": (93, "moulded"),
        # Per metre of notch, at 23 °C: the one at −30 °C is held back.
        "izod_impact_strength_notched": (324, "moulded"),
    }
    assert (reading["nozzle"], reading["bed"]) == ({"min": 220, "max": 240}, {"min": 100, "max": 100})
    assert (reading["fan"], reading["print_speed"]) == ({"min": 0, "max": 25}, {"min": 40, "max": 100})
    assert check(record_of(reading, "Filamentworld"), text) == []


def test_an_impact_strength_below_freezing_is_not_the_ordinary_one() -> None:
    text = fixture("filamentworld-abs.txt")
    warm = "Kerbschlagzähigkeit (Izod) 324 J/m ASTM D256 23 °C, 3,2 mm\n"
    cold = "Kerbschlagzähigkeit (Izod) 157 J/m ASTM D256 −30 °C, 3,2 mm\n"
    assert warm + cold in text
    for rows, kept in ((warm + cold, 324), (cold + warm, 324), (cold, None)):
        reading = read_filamentworld(text.replace(warm + cold, rows))
        assert reading is not None
        assert unprinted(reading).get("izod_impact_strength_notched", (None,))[0] == kept
        assert [each["value"] for each in reading["held_back"] if each["reason"] == BELOW_FREEZING] == [157]


def test_reads_a_table_written_a_column_at_a_time() -> None:
    text = fixture("filamentworld-petg.txt")
    reading = read_filamentworld(text)
    assert reading is not None
    assert (reading["title"], reading["density"]) == ("PETG", 1.27)
    assert unprinted(reading)["tensile_modulus"] == (1940, None)
    assert (reading["nozzle"], reading["bed"]) == ({"min": 200, "max": 260}, {"min": 65, "max": 75})
    # "2147,6 GPa" for its flexural modulus is no plastic's.
    problems = check(record_of(reading, "Filamentworld"), text)
    assert [problem.field for problem in problems] == ["flexural_modulus"]


def test_another_template_is_none() -> None:
    assert read_filamentworld(fixture("mosaic-pla.txt")) is None


def test_a_column_table_cut_short_is_none() -> None:
    text = fixture("filamentworld-petg.txt")
    # Without its settings' labels, before its values, or past its values.
    assert read_filamentworld(text.replace("Empf. Drucktemperatur", "Empfohlen")) is None
    assert read_filamentworld(text[: text.index("1,27 g/cm³")]) is None
    assert read_filamentworld(text[: text.index("ASTM D790")]) is None
