from catalog.datasheets.checks import check
from catalog.datasheets.readers.proteor import read_proteor
from catalog.datasheets.record import Reading
from tests.helpers import fixture, made, record_of, values


def read(name: str) -> Reading:
    reading = read_proteor(fixture(f"proteor-print-{name}.txt"))
    assert reading is not None
    return reading


class TestAProteorPrintSheet:
    def test_reads_its_rows(self) -> None:
        reading = read("petg")
        assert (reading["title"], reading["density"]) == ("PET-G", 1.27)
        assert values(reading) == {"melt_flow_rate": 6.4}
        assert reading["nozzle"] == {"min": 230, "max": 250}
        assert check(record_of(reading, "Proteor Print"), fixture("proteor-print-petg.txt")) == []

    def test_pairs_the_labels_and_values_it_wrote_a_column_at_a_time(self) -> None:
        reading = read("cpx-pp")
        assert (reading["title"], reading["density"]) == ("CPX-PP", 0.889)
        assert values(reading) == {"melt_flow_rate": 8}
        # The sheet does not say how its pieces were made.
        assert made(reading) == {"Elongation at Yield | 20%": None, "Elongation at Break | 637%": None}
        # A result in psi, a unit the row reader does not know, is not read.
        held = {each["source_quote"]: each["value"] for each in reading["held_back"]}
        assert held == {"Tensile Strength at Yield | 2400 psi": None}
        assert check(record_of(reading, "Proteor Print"), fixture("proteor-print-cpx-pp.txt")) == []

    def test_is_not_another_template(self) -> None:
        assert read_proteor(fixture("mosaic-pla.txt")) is None
