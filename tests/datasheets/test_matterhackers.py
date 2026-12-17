import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.matterhackers import read_matterhackers
from catalog.datasheets.record import Reading
from catalog.datasheets.specimens import NOT_SAID
from tests.helpers import fixture, record_of, values


def read(name: str) -> Reading:
    reading = read_matterhackers(fixture(f"matterhackers-{name}.txt"))
    assert reading is not None
    return reading


class TestAMatterHackersSheet:
    @pytest.mark.parametrize(
        ("name", "title", "density", "kept"),
        [
            # Its density is among the filament's specifications.
            ("ryno", "PRO Series Ryno", 1.27, {"glass_transition": 80}),
            # Written a column at a time; its density has no unit.
            ("pro-nylon", "PRO Series Nylon", 1.14, {}),
            ("pro-tpu", "PRO Series TPU", 1.14, {}),
        ],
    )
    def test_keeps_the_plastics_own_properties(
        self, name: str, title: str, density: float, kept: dict[str, float]
    ) -> None:
        reading = read(name)
        assert (reading["title"], reading["density"]) == (title, density)
        assert values(reading) == kept
        assert NOT_SAID in {each["reason"] for each in reading["held_back"]}
        assert check(record_of(reading, "MatterHackers"), fixture(f"matterhackers-{name}.txt")) == []

    def test_a_column_at_a_time_pairs_each_label_with_its_value(self) -> None:
        held = {each["source_quote"] for each in read("pro-nylon")["held_back"]}
        assert "Tensile Elongation | 34%" in held

    @pytest.mark.parametrize(
        ("name", "nozzle", "bed", "speed", "drying"),
        [
            ("ryno", {"min": 240, "max": 240}, {"min": 65, "max": 65}, None, {"temperature": 50, "hours": None}),
            (
                "pro-nylon",
                {"min": 240, "max": 260},
                {"min": 65, "max": 65},
                {"min": 30, "max": 150},
                {"temperature": 75, "hours": 8},
            ),
            ("pro-tpu", {"min": 220, "max": 240}, {"min": 60, "max": 80}, None, {"temperature": 90, "hours": None}),
        ],
    )
    def test_gives_its_settings(self, name: str, nozzle: object, bed: object, speed: object, drying: object) -> None:
        reading = read(name)
        assert (reading["nozzle"], reading["bed"], reading["print_speed"], reading["drying"]) == (
            nozzle,
            bed,
            speed,
            drying,
        )

    def test_is_not_another_template(self) -> None:
        assert read_matterhackers(fixture("matterhackers-ryno.txt").replace("TEST METHOD", "")) is None
