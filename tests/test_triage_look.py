"""What catalog-triage finds on the makers' own pages for a sheet to check. No test touches the network."""

import json
from pathlib import Path

import httpx
import pytest

from catalog.storage.dolt import Connection, open_catalog
from catalog.triage import SUSPECT, WRONG_SHEET, Cause, Finding, Item
from catalog.triage_look import MOST_SECONDS, Look, page_of
from catalog.triage_model import LocalModel
from tests.helpers import pdf

SHOP = "https://maker.test/products/matte-pla"
CDN = "https://cdn.test/files/"
SHEET = CDN + "Maker_PLA_TDS.pdf?v=1"


def sheet(title: str) -> bytes:
    return pdf(f"BT /F1 9 Tf 20 20 Td ({title}) Tj ET")


def shop(*links: str) -> bytes:
    return ("<!doctype html><p>" + "".join(links)).encode()


def a(url: str, words: str = "TDS") -> str:
    return f'<a href="{url}">{words}</a>'


@pytest.fixture
def db(tmp_path: Path) -> Connection:
    """A catalog of one maker's one filament, sold on one page of its store and one of another's."""
    made = open_catalog(str(tmp_path / "catalog.db"))
    made.execute("insert into brands (id, name, origin) values ('b', 'Maker', 'ofdb')")
    made.execute(
        "insert into filaments (id, brand_id, name, material, origin, diameters, sources)"
        " values ('f', 'b', 'Matte PLA', 'PLA', 'ofdb', '[1.75]', '{}')"
    )
    made.execute("insert into colors (id, filament_id, name, origin, sources) values ('c', 'f', 'Red', 'ofdb', '{}')")
    for store, url in (("Maker Store", SHOP + "?variant=1"), ("Reseller", "https://reseller.test/p")):
        made.execute(
            "insert into store_links (color_id, diameter, refill, weight, store, url, source)"
            " values ('c', 1.75, 0, 1000, ?, ?, 'ofdb')",
            (store, url),
        )
    return made


def looked(
    db: Connection, there: dict[str, bytes], cause: Cause = WRONG_SHEET, ask: LocalModel | None = None
) -> tuple[list[str] | None, list[str]]:
    """What is found with ``there`` the pages and sheets to be had, and what was asked for."""
    asked: list[str] = []

    def fetch(url: str) -> bytes | str:
        asked.append(url)
        return there.get(url, "HTTP 404")

    item = Item(SHEET, 'the sheet is for "PLA"; held back', None, ["Matte PLA"], ["f"])
    found = Look(db, fetch, ask=ask)(Finding("b", "Maker", cause, {(SHEET, item.reason, None): item}), item, "today")
    assert found is None or (found.looked, found.asked) == ("today", ask is not None and not ask.down)
    return None if found is None else list(found.lines), asked


def test_the_makers_page_linking_the_same_sheet_is_said_whichever_upload_it_links(db: Connection) -> None:
    said, asked = looked(db, {SHOP: shop(a(SHEET.replace("v=1", "v=2")))})
    assert said == [f"[the maker's page](<{SHOP}>) links this sheet too"]
    # The reseller's page is not the maker's word.
    assert not any("reseller" in url for url in asked)


def test_a_sheet_there_that_is_the_filaments_is_suggested(db: Connection) -> None:
    own, safety = CDN + "Maker_Matte_PLA.pdf", CDN + "Maker_Matte_PLA_SDS.pdf"
    said, asked = looked(db, {SHOP: shop(a(SHEET), a(safety), a(own)), own: sheet("Matte PLA")})
    assert said == [
        f"[the maker's page](<{SHOP}>) links this sheet too",
        f"suggested: `Matte PLA` <{own}>, from [the maker's page](<{SHOP}>)",
    ]
    assert safety not in asked


def test_a_sheet_that_is_not_the_filaments_is_said_and_not_suggested(db: Connection) -> None:
    other = CDN + "rev2-pla.pdf"
    said, _ = looked(db, {SHOP: shop(a(other)), other: sheet("PLA CF")})
    assert said == [f"[the maker's page](<{SHOP}>) links another sheet: <{other}>"]


@pytest.mark.parametrize("linked", [True, False], ids=["linked", "where a store usually has it"])
def test_the_makers_page_of_data_sheets_is_read_too(db: Connection, linked: bool) -> None:
    index = "https://maker.test/pages/" + ("data-sheets" if linked else "tds")
    own = CDN + "PLA_Matte_TDS_Maker.pdf"
    there = {SHOP: shop(a(index, "Data sheets") if linked else ""), index: shop(a(own)), own: sheet("PLA Matte")}
    assert looked(db, there)[0] == [f"suggested: `PLA Matte` <{own}>, from [the maker's page](<{index}>)"]


def test_nothing_is_said_when_nothing_is_there_and_it_waits_when_the_page_cannot_be_had(db: Connection) -> None:
    assert looked(db, {SHOP: shop()})[0] == []
    assert looked(db, {})[0] is None


def test_a_filament_the_maker_sells_on_no_page_has_nothing_to_look_up(db: Connection) -> None:
    db.execute("delete from store_links")
    assert looked(db, {}) == ([], [])


def test_only_a_link_is_looked_up(db: Connection) -> None:
    assert looked(db, {SHOP: shop(a(SHEET))}, SUSPECT) == (None, [])


def test_a_run_stops_looking_after_its_time(db: Connection) -> None:
    times = iter([0.0, 0.0, MOST_SECONDS + 1])
    look = Look(db, lambda _: shop(a(SHEET)), lambda: next(times))
    item = Item(SHEET, "why", None, ["Matte PLA"], ["f"])
    finding = Finding("b", "Maker", WRONG_SHEET, {(SHEET, "why", None): item})
    assert look(finding, item, "today")
    assert look(finding, item, "today") is None


def test_what_the_local_model_makes_of_the_page_and_the_sheet_is_said_as_a_guess(db: Connection) -> None:
    given: list[dict[str, str]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        given.append(json.loads(json.loads(request.content)["messages"][1]["content"]))
        said = {
            "answer": "different",
            "why": "It has a matting agent, @someone.",
            "quotes": [{"from": "page", "text": "A matting agent gives it a soft look"}],
        }
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(said)}}]})

    page = shop(
        "<nav>Menu</nav><main><h1>Matte PLA</h1> A matting agent gives it a soft look<script>x</script>", a(SHEET)
    )
    there = {SHOP: page, SHEET: sheet("PLA technical data")}
    ask = LocalModel("https://router.test/v1", "key", httpx.MockTransport(handle))
    said, _ = looked(db, there, ask=ask)
    assert said is not None
    assert said[-1] == (
        "a local model's guess, to check: the sheet looks to be for another material. It has a matting agent, "
        "@<!-- -->someone. Quotes: page `A matting agent gives it a soft look`"
    )
    assert given == [
        {
            "maker": "Maker",
            "filament": "Matte PLA",
            "sheet": "PLA technical data",
            "page": "Matte PLA A matting agent gives it a soft look TDS",
        }
    ]


def test_a_page_for_another_product_is_said_and_the_model_is_not_asked_about_it(db: Connection) -> None:
    asked: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(503)

    page = shop("<title>Maker PLA Carbon Fiber Filament</title>", a(CDN + "Maker_PLA-CF.pdf"))
    ask = LocalModel("https://router.test/v1", "key", httpx.MockTransport(handle))
    said, _ = looked(db, {SHOP: page, SHEET: sheet("PLA technical data")}, ask=ask)
    assert said == [
        f"[the maker's page](<{SHOP}>) the catalog links looks to be another product's: "
        "`Maker PLA Carbon Fiber Filament`"
    ]
    assert not asked


@pytest.mark.parametrize(
    ("head", "title"),
    [
        ('<meta content="PLA &amp; PETG" property="og:title"><title>Shop</title>', "PLA & PETG"),
        ("<title>\n Matte PLA </title><svg><title>Cart</title></svg>", "Matte PLA"),
        ("<p>no name", ""),
        # A page that would take a search for its title hours is only read through.
        ("<meta " * 50_000, ""),
    ],
)
def test_a_page_gives_the_name_of_its_product(head: str, title: str) -> None:
    assert page_of(SHOP, shop(head)).title == title


def test_a_model_that_is_down_leaves_what_the_pages_say(db: Connection) -> None:
    down = LocalModel("https://router.test/v1", "key", httpx.MockTransport(lambda _: httpx.Response(503)))
    there = {SHOP: shop(a(SHEET)), SHEET: sheet("PLA technical data")}
    assert looked(db, there, ask=down)[0] == [f"[the maker's page](<{SHOP}>) links this sheet too"]


def test_a_page_gives_a_sheet_it_keeps_in_its_data_and_only_its_own_sites_data_sheets() -> None:
    page = page_of(
        SHOP,
        shop(
            '<script>{"tds":"https:\\/\\/cdn.test\\/files\\/a.pdf?v=1"}</script>',
            a("/pages/tds#top", "Downloads"),
            a("https://elsewhere.test/tds"),
            a("https://[broken"),
            '<a href="/files/b.pdf"><b>Technical</b> sheet</a>',
        ),
    )
    assert page.sheets == {
        "https://maker.test/files/b.pdf": "Technical sheet",
        "https://cdn.test/files/a.pdf?v=1": "",
    }
    assert page.indexes == ["https://maker.test/pages/tds"]
