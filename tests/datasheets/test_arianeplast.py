from catalog.datasheets.checks import check
from catalog.datasheets.readers.arianeplast import read_arianeplast
from tests.helpers import fixture, record_of, unprinted


def test_reads_the_plastics_own_values_in_french() -> None:
    text = fixture("arianeplast-pla.txt")
    reading = read_arianeplast(text)
    assert reading is not None
    assert (reading["title"], reading["version"], reading["density"]) == ("Filament PLA+", "1.0", 1.24)
    kept = {each["property"]: each for each in reading["measurements"]}
    assert (kept["melting_temperature"].get("low"), kept["melting_temperature"].get("high")) == (145, 160)
    assert kept["tensile_modulus"]["value"] == 3600
    assert kept["heat_deflection_045"]["value"] == 55
    assert set(unprinted(reading, by="source_quote").values()) >= {(53, None)}
    assert (reading["nozzle"], reading["bed"]) == ({"min": 190, "max": 230}, {"min": 50, "max": 70})
    # As the sheet gives it, per metre of notch.
    izod = kept["izod_impact_strength_notched"]
    assert (izod["value"], izod["unit"]) == (16, "J/m")
    assert check(record_of(reading, "Arianeplast", name="PLA"), text) == []


def test_labels_injection_moulded_results_and_quotes_a_row_with_its_property() -> None:
    text = fixture("arianeplast-pla-cf.txt")
    reading = read_arianeplast(text)
    assert reading is not None
    assert reading["density"] == 1.26
    moulded = unprinted(reading)
    assert moulded["impact_strength"] == (45, "moulded")
    assert moulded["impact_strength_notched"] == (4, "moulded")
    assert moulded["tensile_modulus"] == (3500, "moulded")
    assert moulded["heat_deflection_18"] == (60, "moulded")
    quotes = [each["source_quote"] for each in reading["measurements"]]
    assert "Résistance au choc CHARPY | Entaillé, 23°C, injection plastique ISO 179-1eA 4,0 kJ/m²" in quotes
    assert reading["drying"] == {"temperature": 60, "hours": None}
    assert check(record_of(reading, "Arianeplast", name="PLA CF"), text) == []


def test_another_template_is_none() -> None:
    assert read_arianeplast(fixture("mosaic-pla.txt")) is None


def test_a_sheet_without_either_table_is_none() -> None:
    text = fixture("arianeplast-pla.txt").replace("Propriété Méthode", "Propriété")
    assert read_arianeplast(text) is None
