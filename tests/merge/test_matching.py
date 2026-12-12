import pytest

from catalog.merge import matching
from catalog.merge.families import families, family
from catalog.merge.ids import id


def test_names_are_compared_as_words_without_the_brand_and_noise() -> None:
    assert matching.words(["PLA Basic", "Matte Grey 1.75mm Filament"], "Bambu Lab") == {
        "pla",
        "basic",
        "matte",
        "gray",
    }
    assert matching.words(["Bambu Lab PLA"], "Bambu Lab") == {"pla"}
    assert matching.words(["PLA+ Colour"], "") == {"pla", "plus", "color"}


def test_only_a_diameter_keeps_its_point() -> None:
    assert matching.words(["Red 1.75mm"], "") == {"red"}
    assert matching.words(["Red 11.75"], "") == {"red", "11", "75"}
    assert matching.words(["Red 1175"], "") == {"red", "1175"}


def test_a_diameter_ending_a_sentence_is_still_a_diameter() -> None:
    assert matching.words(["Red 1.75mm."], "") == matching.words(["Red 1.75,"], "") == {"red"}
    assert matching.words(["Red 11.75."], "") == {"red", "11", "75"}


def test_a_brand_is_compared_by_its_letters_and_digits() -> None:
    assert matching.brand_key("Bambu Lab") == matching.brand_key("bambu-lab") == "bambulab"


@pytest.mark.parametrize(
    ("one", "other"), [("eSUN 3D", "eSUN"), ("Ambrosia Filament", "Ambrosia"), ("Fusion Filaments", "Fusion")]
)
def test_a_brand_is_the_same_with_or_without_a_last_word_that_says_what_it_makes(one: str, other: str) -> None:
    assert matching.brand_key(one) == matching.brand_key(other)


@pytest.mark.parametrize(
    ("name", "key"), [("Raise3D", "raise3d"), ("R3D", "r3d"), ("3D", "3d"), ("Filament", "filament")]
)
def test_an_ending_that_is_part_of_the_name_is_kept(name: str, key: str) -> None:
    assert matching.brand_key(name) == key


def test_a_brands_ending_is_not_a_word_of_its_colors() -> None:
    assert matching.words(["Fusion Filaments PLA Red"], "Fusion") == matching.words(["PLA Red"], "Fusion Filaments")


def test_ids_are_made_from_a_brands_whole_name() -> None:
    assert matching.id_key("eSUN 3D") == "esun3d"


def test_a_hex_is_written_one_way_and_measured_by_its_channels() -> None:
    assert matching.hex("c22e1fff") == "#C22E1F"
    assert matching.hex("#c22e1f") == "#C22E1F"
    assert matching.hex("#c22") is None
    assert matching.hex("#GG0000") is None
    assert matching.distance("#FF0000", "#FF0001") == 1
    assert matching.distance("#000000", "#FFFFFF") == 765
    assert matching.distance("#000000", "nope") is None


def test_an_id_for_what_only_another_source_has_is_a_uuidv5_of_its_key() -> None:
    assert id("openprinttag:polymaker-polyterra-pla-charcoal") == "8332fb5a-5b94-5556-8d54-8d80180d4eeb"
    assert id("filamentcolors:103") == id("filamentcolors:103")


@pytest.mark.parametrize(
    ("hex", "name"),
    [
        ("#E53935", "red"),
        ("#FF6A13", "orange"),
        ("#FDD835", "yellow"),
        ("#00AE42", "green"),
        ("#8BD8C5", "green"),
        ("#0A5BD6", "blue"),
        ("#5AABB1", "blue"),
        ("#7B3FBF", "purple"),
        ("#F06292", "purple"),
        ("#000000", "black"),
        ("#1A1A1A", "black"),
        ("#FFFFFF", "white"),
        ("#F5F0E6", "white"),
        ("#8A8A8A", "gray"),
        ("#5A3825", "orange"),
    ],
)
def test_names_the_family_a_person_would_pick(hex: str, name: str) -> None:
    assert family(hex) == name


@pytest.mark.parametrize("hex", ["", "#FFF", "000000", "#GG0000", "#12345678"])
def test_a_hex_that_is_not_one_has_no_family(hex: str) -> None:
    assert family(hex) is None


def test_a_multicolor_filaments_families_are_in_the_filters_order() -> None:
    assert families(["#0A5BD6", "#E53935", "#0A5BD7"]) == ["red", "blue"]
