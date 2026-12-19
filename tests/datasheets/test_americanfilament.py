from catalog.datasheets.checks import check
from catalog.datasheets.readers.americanfilament import COLD, SECOND_FLAT, read_american_filament
from tests.helpers import fixture, record_of


def test_reads_tough_pro_plas_orientation_columns_from_annealed_pieces() -> None:
    text = fixture("american-filament-tough-pro-pla.txt")
    reading = read_american_filament(text)
    assert reading is not None
    assert (reading["title"], reading["density"]) == ("Tough Pro PLA+", 1.22)
    assert reading["specimen"] is not None
    assert reading["specimen"]["process"] == "printed"
    kept = {(each["property"], each["direction"]): each for each in reading["measurements"]}
    assert (kept["tensile_strength", "XY"]["value"], kept["tensile_strength", "XY"].get("made")) == (40, "annealed")
    assert (kept["tensile_modulus", "Z"]["value"], kept["tensile_modulus", "Z"].get("made")) == (2477, "annealed")
    # An "[amorphous]" row is from pieces left as printed, as the footnote's "unless otherwise noted" says.
    amorphous = next(each for each in reading["measurements"] if "[amorphous]" in each["source_quote"])
    assert amorphous.get("made") == "printed"
    deflection = kept["heat_deflection_045", None]
    assert (deflection.get("low"), deflection.get("high"), deflection.get("made")) == (75, 85, "annealed")
    assert {each["reason"] for each in reading.get("held_back", [])} == {SECOND_FLAT}
    assert (reading["nozzle"], reading["bed"]) == ({"min": 205, "max": 220}, {"min": 45, "max": 60})
    # Its melt flow rate is garbled in the text, and its notched Izod in J/m, which the records do not keep.
    problems = check(record_of(reading, "American Filament", name="Tough Pro PLA+"), text)
    assert {problem.field for problem in problems} == {"melt_flow_rate", "izod_impact_strength_notched"}


def test_reads_pctgs_typical_properties_under_their_headings() -> None:
    text = fixture("american-filament-pctg.txt")
    reading = read_american_filament(text)
    assert reading is not None
    assert (reading["title"], reading["density"], reading["specimen"]) == ("PCTG Filament", 1.27, None)
    kept = {each["property"]: each for each in reading["measurements"]}
    assert kept["tensile_strength_yield"]["standard"] == "ISO 527 -1/- 2"
    assert kept["vicat_softening"]["standard"] == "ISO 306/A50"
    assert (kept["heat_deflection_045"]["value"], kept["heat_deflection_18"]["value"]) == (71, 61)
    izod = kept["izod_impact_strength_notched"]
    assert (izod["value"], izod["source_quote"]) == (5.2, "Izod Impact Resistance | Notched ISO 178/A | 23ºC kJ/m2 5.2")
    # The sheet does not say how its pieces were made.
    assert {each.get("made") for each in reading["measurements"] if each["property"] == "tensile_modulus"} == {None}
    assert sum(each["reason"] == COLD for each in reading.get("held_back", [])) == 4
    assert reading["print_speed"] == {"min": 60, "max": 300}
    assert check(record_of(reading, "American Filament", name="PCTG"), text) == []


def test_reads_no_other_sheet() -> None:
    assert read_american_filament(fixture("arianeplast-pla.txt")) is None
    assert read_american_filament("AMERICAN FILAMENT\nPLA Technical Data Sheet\n") is None


def test_lists_a_column_it_cannot_read() -> None:
    row = "Elongation at Break, in (mm) 1 (2) 3 (4) 5 (6) D638"
    text = fixture("american-filament-tough-pro-pla.txt").replace(
        "Tensile Strength, psi", f"{row}\nTensile Strength, psi"
    )
    reading = read_american_filament(text)
    assert reading is not None
    assert "Elongation at Break, in (mm) | XY AXIS | (2) | D638" in reading["unparsed"]
