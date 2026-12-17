"""The rules each step of combining an offer into the catalog keeps, apart from a whole merge."""

from catalog.merge.combine import _Index, _Known, _near, _same, merge
from catalog.merge.model import Brand, Filament
from catalog.merge.offers import Facts, Offer, Shade

ACME = Brand("brand-acme", "Acme", "ofdb")


def offer(words: set[str], hex: str | None = None, material: str = "PLA", product: str = "PLA") -> Offer:
    return Offer(
        "openprinttag", "c-new", "c-new", "Acme", material, product, "Red", frozenset(words), hex, Facts(), Shade(), []
    )


def known(filament: int, words: set[str], hex: str | None) -> _Known:
    return _Known(filament, 0, frozenset(words), hex)


def test_of_colors_with_the_same_words_the_closest_hex_wins_and_the_first_among_equals() -> None:
    colors = [known(0, {"pla", "red"}, None), known(1, {"pla", "red"}, "#FF0000"), known(2, {"pla", "red"}, "#FF0000")]
    assert _same(colors, offer({"pla", "red"}, "#FE0000")) is colors[1]
    # Without a hex of its own, the offer is as far from each: the first listed wins.
    assert _same(colors, offer({"pla", "red"})) is colors[0]
    assert _same(colors, offer({"pla", "blue"})) is None


def test_a_color_whose_words_are_within_the_offers_matches_only_with_a_close_hex() -> None:
    colors = [known(0, {"pla"}, "#000000"), known(1, {"pla", "red"}, "#F00000"), known(2, {"pla"}, None)]
    assert _near(colors, offer({"pla", "red", "matte"}, "#FF0000")) is colors[1]
    # Far from every hex, or without one, the offer is near none.
    assert _near(colors, offer({"pla", "red", "matte"}, "#00FF00")) is None
    assert _near(colors, offer({"pla", "red", "matte"})) is None


def test_a_new_color_joins_the_last_of_the_filaments_whose_names_it_has_the_most_words_of() -> None:
    filaments = [
        Filament("f-pla", "ofdb", ACME, "PLA", "PLA"),
        Filament("f-matte", "ofdb", ACME, "PLA Matte", "PLA"),
        Filament("f-matte-2", "ofdb", ACME, "Matte PLA", "PLA"),
    ]
    index = _Index(filaments, [ACME])
    assert index.add(filaments, "acme", offer({"pla", "matte", "red"})) == (2, 0)
    assert [color.name for color in filaments[2].colors] == ["Red"]


def test_a_new_color_that_fits_no_filament_gets_one_named_for_its_product_or_is_left_out() -> None:
    filaments = [Filament("f-petg", "ofdb", ACME, "PETG", "PETG")]
    assert merge(filaments, [offer({"pla", "red"})], [ACME]) == {"openprinttag"}
    assert [(each.name, each.brand) for each in filaments] == [("PETG", ACME), ("PLA", ACME)]
    nameless = offer({"red"}, material="", product="")
    assert merge(filaments, [nameless], [ACME]) == set()
