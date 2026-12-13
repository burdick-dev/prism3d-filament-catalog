from catalog.merge.model import Size, Spool, StoreLink, add_size
from catalog.sources import MAKER, OFDB, OPENPRINTTAG


def offered(
    diameter: float, weight: float, source: str, *, barcode: str | None = None, spool: Spool | None = None
) -> Size:
    size = Size(weight, diameter, False)
    size.offer(source, None, barcode, None, spool)
    return size


def test_sizes_are_kept_one_per_diameter_refill_and_weight_in_that_order() -> None:
    sizes: list[Size] = []
    for diameter, weight in [(2.85, 750), (1.75, 1000), (1.75, 250), (1.75, 1000)]:
        add_size(sizes, offered(diameter, weight, OFDB))
    assert [(size.diameter, size.weight) for size in sizes] == [(1.75, 250), (1.75, 1000), (2.85, 750)]


def test_a_value_is_taken_from_the_source_that_wins_whatever_order_the_sources_come_in() -> None:
    for order in ([OPENPRINTTAG, OFDB], [OFDB, OPENPRINTTAG]):
        sizes: list[Size] = []
        for source in order:
            add_size(sizes, offered(1.75, 1000, source, barcode=f"{source}-gtin"))
        assert (sizes[0].barcode, sizes[0].sources["barcode"]) == (f"{OFDB}-gtin", OFDB)


def test_a_value_only_one_offer_has_is_kept_with_its_source_and_a_maker_beats_the_rest() -> None:
    sizes: list[Size] = []
    add_size(sizes, offered(1.75, 1000, OFDB, barcode="123"))
    add_size(sizes, offered(1.75, 1000, OPENPRINTTAG, spool=Spool(200, 60, 52)))
    add_size(sizes, offered(1.75, 1000, MAKER, barcode="456"))
    (size,) = sizes
    assert (size.barcode, size.spool) == ("456", Spool(200, 60, 52))
    assert size.sources == {"barcode": MAKER, "spool": OPENPRINTTAG}


def test_a_store_link_is_added_once_per_store_in_the_order_the_source_lists_them() -> None:
    sizes: list[Size] = []
    first, second = offered(1.75, 1000, OFDB), offered(1.75, 1000, OFDB)
    first.stores += [StoreLink("shop", "https://a"), StoreLink("other", "https://b")]
    second.stores += [StoreLink("shop", "https://c"), StoreLink("third", "https://d")]
    add_size(sizes, first)
    add_size(sizes, second)
    assert [(link.store, link.url) for link in sizes[0].stores] == [
        ("shop", "https://a"),
        ("other", "https://b"),
        ("third", "https://d"),
    ]
