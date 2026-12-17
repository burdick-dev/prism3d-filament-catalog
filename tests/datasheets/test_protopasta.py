import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.protopasta import APPROXIMATE, read_protopasta
from catalog.datasheets.record import Reading
from tests.helpers import fixture, record_of


def read(name: str) -> Reading:
    reading = read_protopasta(fixture(f"protopasta-{name}.txt"))
    assert reading is not None
    return reading


class TestAProtopastaSheetWithAProfile:
    @pytest.mark.parametrize(
        ("name", "title", "nozzle", "speed"),
        [
            ("carbon-fiber", "Carbon Fiber Composite HTPLA", 205, (20, 40)),
            # Headed "Magnetic Iron PLA"; its first sentence says more.
            ("iron", "Rustable Magnetic Iron Metal PLA Composite", 192, (20, 30)),
        ],
    )
    def test_gives_its_settings(self, name: str, title: str, nozzle: int, speed: tuple[int, int]) -> None:
        reading = read(name)
        assert (reading["title"], reading["version"]) == (title, "Rev. 1")
        assert reading["nozzle"] == {"min": nozzle, "max": nozzle}
        assert reading["bed"] == {"min": 60, "max": 60}
        assert reading["print_speed"] == {"min": speed[0], "max": speed[1]}
        assert check(record_of(reading, "Protopasta"), fixture(f"protopasta-{name}.txt")) == []

    def test_leaves_out_what_it_gives_as_approximate(self) -> None:
        reading = read("iron")
        assert reading["density"] is None
        assert reading["measurements"] == []
        # "Glass transition (Tg) onset N/A" says nothing.
        assert {each["source_quote"]: each["reason"] for each in reading["held_back"]} == {
            "Density approx. 1.85 g/cc": APPROXIMATE,
            "Melt point (Tm) onset approx. 155 deg C (310 deg F)": APPROXIMATE,
        }

    @pytest.mark.parametrize("missing", ["Technical Data Sheet", "Print Settings"])
    def test_is_not_another_template(self, missing: str) -> None:
        assert read_protopasta(fixture("protopasta-carbon-fiber.txt").replace(missing, "")) is None


class TestAProtopastaSheetOfAStaticDissipativeFilament:
    def test_gives_its_settings(self) -> None:
        reading = read("esd-petg")
        assert (reading["title"], reading["version"]) == ("Static Dissipative PETG", None)
        assert reading["nozzle"] == {"min": 250, "max": 290}
        assert reading["bed"] == {"min": 70, "max": 80}
        assert reading["drying"] == {"temperature": 65, "hours": 6}
        assert reading["min_nozzle"] == 0.4
        # "Up to 8 mm3/s" is a volume flow, not a speed.
        assert reading["print_speed"] is None
        assert reading["measurements"] == []
        assert check(record_of(reading, "Protopasta"), fixture("protopasta-esd-petg.txt")) == []

    def test_a_setting_it_does_not_give_is_none(self) -> None:
        text = fixture("protopasta-esd-petg.txt")
        for label in ("Print Temperature", "Drying", "Nozzle .4"):
            text = text.replace(f"\n{label}", "\n")
        reading = read_protopasta(text)
        assert reading is not None
        assert (reading["nozzle"], reading["drying"], reading["min_nozzle"]) == (None, None, None)

    def test_names_its_product(self) -> None:
        assert read_protopasta(fixture("protopasta-esd-petg.txt").replace("Protopasta Static", "Static")) is None
