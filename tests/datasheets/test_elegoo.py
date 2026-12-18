"""ELEGOO's store pages, read as its sheets: the page's specifications as text, and ELEGOO's reader."""

from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from catalog.datasheets import pdf, refresh
from catalog.datasheets.checks import check
from catalog.datasheets.page import is_page, page_text
from catalog.datasheets.pdf import cached, fetch_sheet, fingerprint, sha256, sheet_text
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.elegoo import read_elegoo
from catalog.datasheets.record import DatasheetRecord, Reading
from catalog.datasheets.sheet import page_names, read_fetched
from catalog.datasheets.targets import Target, for_filament
from catalog.web import client
from tests.helpers import FIXTURES, as_printed, made, record_of
from tests.helpers import pdf as make_pdf


def page(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def text_of_page(data: bytes) -> str:
    found = page_text(data)
    assert found is not None
    return found


def text(name: str) -> str:
    return text_of_page(page(name))


def read(name: str) -> Reading:
    reading = read_elegoo(text(name))
    assert reading is not None
    return reading


ABS = read("elegoo-abs.html")
PAHT_CF = read("elegoo-paht-cf.html")
TPU = read("elegoo-rapid-tpu-95a.html")

TARGET = Target("elegoo-abs", "ELEGOO", "ABS", "ABS", "https://eu.elegoo.com/products/abs-filament-1-75mm-colored-1kg")


def directed(reading: Reading) -> dict[str, float | None]:
    """Each exact result from printed pieces, or of the plastic itself, by its property and direction."""
    return {
        f"{result['property']}:{result['direction']}": result["value"]
        for result in reading["measurements"]
        if as_printed(result) and result["value"] is not None
    }


class TestAStorePagesText:
    def test_is_the_products_name_then_each_category_and_its_specifications_a_line_each(self) -> None:
        lines = text("elegoo-abs.html").split("\n")
        assert lines[:4] == [
            "ABS",
            "Preparation Before Printing",
            "Drying Settings before Printing: 70 ± 5 °C for 8h",
            "Drying before Use: Recommended",
        ]
        assert "Mechanical Properties" in lines
        assert "Tensile Strength (X-Y): 35 ± 1.5 MPa" in lines
        # A value written over several lines is one line.
        assert lines[-1] == (
            "Key Features: Water and heat-resistant, engineered for industrial use "
            "Tough, impact-resistant, and built to last"
        )

    def test_is_none_for_a_page_without_specifications(self) -> None:
        bare = b"<!doctype html><html><head><title>OrangeStorm Giga</title></head><body></body></html>"
        assert is_page(bare)
        assert page_text(bare) is None
        broken = bare.replace(
            b"<body>", b'<body><div class="specification-wrapper"><script type="application/json">{"a":</script>'
        )
        assert page_text(broken) is None
        assert page_text(broken.replace(b'{"a":', b'["a"]')) is None
        assert page_text(broken.replace(b'{"a":', b'{"a": {"b": ""}}')) is None
        assert page_text(broken.replace(b'{"a":', b'{"a": "b"}')) is None

    def test_names_the_product_by_its_page_title_when_it_has_no_og_title(self) -> None:
        titled = page("elegoo-abs.html").replace(
            b'<meta property="og:title" content="ABS">', b"<title> ABS &amp; more </title>"
        )
        assert text_of_page(titled).split("\n")[0] == "ABS & more"

    def test_a_pdf_is_not_a_page(self) -> None:
        assert not is_page(make_pdf("BT /F1 9 Tf 20 100 Td (ABS) Tj ET"))
        assert sheet_text(make_pdf("BT /F1 9 Tf 20 100 Td (ABS) Tj ET")) == "ABS"


class TestAStorePagesFingerprint:
    def test_is_of_its_specifications_so_a_page_whose_prices_changed_is_unchanged(self) -> None:
        data = page("elegoo-abs.html")
        assert fingerprint(data) == sha256(text("elegoo-abs.html").encode("utf-8"))
        assert fingerprint(data.replace(b"</body>", b"<p>Now 19.99</p></body>")) == fingerprint(data)
        assert fingerprint(data.replace(b"35 \xc2\xb1 1.5 MPa", b"36 \xc2\xb1 1.5 MPa")) != fingerprint(data)

    def test_is_of_its_bytes_for_a_pdf_or_a_page_without_specifications(self) -> None:
        bare = b"<!doctype html><html></html>"
        assert fingerprint(bare) == sha256(bare)
        sheet = make_pdf("BT /F1 9 Tf 20 100 Td (ABS) Tj ET")
        assert fingerprint(sheet) == sha256(sheet)

    def test_keeps_a_fetched_page_by_it_and_hands_that_copy_back(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        served = [page("elegoo-abs.html")]
        asked = serve(monkeypatch, tmp_path, served)
        first = fetch_sheet(TARGET.url)
        assert (tmp_path / f"{fingerprint(served[0])}.pdf").read_bytes() == first
        assert cached(fingerprint(first))
        # The store changed the page since: the copy as it was read is what a record is checked against.
        served[0] = changed()
        assert fetch_sheet(TARGET.url, fingerprint(first)) == first
        assert len(asked) == 1
        # Without a fingerprint, as collect asks, the page is fetched again.
        assert fetch_sheet(TARGET.url) == served[0]

    def test_a_copy_whose_bytes_lost_their_fingerprint_is_not_handed_back(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        serve(monkeypatch, tmp_path, [page("elegoo-abs.html")])
        known = fingerprint(page("elegoo-abs.html"))
        (tmp_path / f"{known}.pdf").write_bytes(changed())
        assert not cached(known)


def changed() -> bytes:
    """ABS's page with its X-Y tensile strength changed."""
    return page("elegoo-abs.html").replace(b"35 \xc2\xb1 1.5 MPa", b"36 \xc2\xb1 1.5 MPa")


def serve(monkeypatch: pytest.MonkeyPatch, cache: Path, served: list[bytes]) -> list[str]:
    """Serves ``served[0]`` for every request through the real fetch, its cache in ``cache``."""
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(200, content=served[0])

    monkeypatch.setattr(pdf, "CACHE", cache)
    monkeypatch.setattr(pdf, "client", lambda: client(httpx.MockTransport(handler)))
    return asked


class TestAnElegooStorePage:
    def test_names_its_product_and_has_no_version(self) -> None:
        assert (ABS["title"], ABS["version"]) == ("ABS", None)
        assert PAHT_CF["title"] == "Elegoo PAHT-CF High Temp Carbon Fiber Nylon 3D Filament"

    def test_gives_the_recommended_settings(self) -> None:
        assert ABS["nozzle"] == {"min": 240, "max": 280}
        assert ABS["bed"] == {"min": 90, "max": 100}
        assert ABS["chamber"] == {"min": 45, "max": 60}
        # "< 220 mm/s" is only the fastest.
        assert ABS["print_speed"] == {"min": None, "max": 220}
        assert ABS["fan"] is None
        assert ABS["min_nozzle"] == 0.2
        # "70 ± 5 °C for 8h".
        assert ABS["drying"] == {"temperature": 70, "hours": 8}
        assert ABS["density"] == 1.05

    def test_reads_the_smallest_nozzle_after_the_kind_it_must_be(self) -> None:
        # "Hardened Steel Nozzle, ≥ 0.4 mm".
        assert PAHT_CF["min_nozzle"] == 0.4
        assert PAHT_CF["drying"] == {"temperature": 80, "hours": 8}

    def test_keeps_each_direction_apart_as_printed_and_labels_results_naming_none_as_not_said(self) -> None:
        assert ABS["specimen"] is None
        assert directed(ABS) == {
            "melt_flow_rate:None": 8.8,
            "melting_temperature:None": 216,
            "tensile_strength:XY": 35,
            "tensile_strength:Z": 29,
            "elongation_at_break:XY": 7.2,
            "elongation_at_break:Z": 6.9,
            "flexural_strength:XY": 68,
            "flexural_strength:Z": 53,
            "flexural_modulus:XY": 2484,
            "flexural_modulus:Z": 2133,
            "impact_strength:XY": 54.9,
            "impact_strength:Z": 9.6,
        }
        # They depend on their test piece and name no direction: the page does not say they were printed.
        assert made(ABS) == {
            "Vicat Softening Temperature: 86 °C": None,
            "Heat Deflection Temperature (0.45 MPa): 85 °C": None,
        }
        assert ABS["excluded"] == []
        assert ABS["unparsed"] == []

    def test_passes_over_empty_results_and_reads_bounds_as_their_lowest(self) -> None:
        assert directed(TPU) == {
            "melt_flow_rate:None": 48.3,
            "melting_temperature:None": 190,
            "tensile_strength:XY": 13,
            "tensile_strength:Z": 8,
        }
        bounds = {
            result["source_quote"]: (result.get("low"), result.get("high"), result.get("made"))
            for result in TPU["measurements"]
            if result["value"] is None
        }
        assert bounds == {
            "Elongation at Break (X-Y): > 500%": (500, None, "printed"),
            "Elongation at Break (Z): > 300%": (300, None, "printed"),
            "Impact Strength (X-Y): > 124.8 kJ/m²": (124.8, None, "printed"),
        }
        assert TPU["unparsed"] == []
        assert TPU["excluded"] == []

    def test_passes_every_check(self) -> None:
        for name, reading in (
            ("elegoo-abs.html", ABS),
            ("elegoo-paht-cf.html", PAHT_CF),
            ("elegoo-rapid-tpu-95a.html", TPU),
        ):
            assert check(record_of(reading, "ELEGOO"), text(name)) == []

    def test_is_not_a_page_without_settings_or_properties(self) -> None:
        assert read_elegoo("ABS\nKey Feature\nKey Features: Tough") is None


class TestAStorePageReadAsASheet:
    def test_is_read_checked_and_pinned_by_its_specifications(self) -> None:
        data = page("elegoo-abs.html")
        record = read_fetched(TARGET, READERS["ELEGOO"], None, "2026-12-12", data)
        assert isinstance(record, dict)
        assert record["sheet"]["sha256"] == fingerprint(data)
        assert record["sheet"]["title"] == "ABS"
        assert len(record["measurements"]) == 14

    def test_without_specifications_is_held_back(self) -> None:
        bare = b"<!doctype html><html><head><title>OrangeStorm Giga</title></head></html>"
        assert read_fetched(TARGET, READERS["ELEGOO"], None, "2026-12-12", bare) == (
            "the page lists no specifications; held back"
        )

    def test_of_a_brand_whose_store_pages_are_not_read_is_held_back(self) -> None:
        target = Target("polysupport", "Polymaker", "PolySupport", "PVA", "https://wiki.test/polysupport")
        assert read_fetched(target, READERS["Polymaker"], None, "2026-12-12", page("elegoo-abs.html")) == (
            "a web page, not a sheet, and Polymaker's store pages are not read; held back"
        )

    def test_for_another_product_is_held_back(self) -> None:
        target = Target("elegoo-asa", "ELEGOO", "ASA", "ASA", TARGET.url)
        assert read_fetched(target, READERS["ELEGOO"], None, "2026-12-12", page("elegoo-abs.html")) == (
            'the sheet is for "ABS"; held back'
        )


def test_a_page_is_fetched_fresh_and_replaces_its_record_only_when_its_specifications_changed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    served = [page("elegoo-abs.html")]
    asked = serve(monkeypatch, tmp_path, served)
    (first,) = refresh.check_sheets([TARGET], {}, {}, "2026-12-12")
    assert first.record is not None
    last = {refresh.key(TARGET): refresh.LastCheck("2026-12-12", first.sha256)}
    # Its prices changed, not its specifications.
    served[0] = served[0].replace(b"</body>", b"<p>Now 19.99</p></body>")
    (same,) = refresh.check_sheets([TARGET], last, {}, "2027-01-11", held={TARGET.filament: first.record})
    assert (same.note, same.record) == (refresh.UNCHANGED, None)
    # Its specifications changed, while its old copy is still in the cache.
    served[0] = changed()
    (again,) = refresh.check_sheets([TARGET], last, {}, "2027-02-10", held={TARGET.filament: first.record})
    assert again.record is not None
    assert again.sha256 == fingerprint(served[0]) != first.sha256
    assert len(asked) == 3


def test_a_page_whose_specifications_did_not_change_keeps_its_record(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    data = page("elegoo-abs.html")
    (first,) = refresh.check_sheets([TARGET], {}, {}, "2026-12-12", fetch=lambda _: data)
    assert first.record is not None
    assert first.sha256 == fingerprint(data)
    # The next day its prices and reviews changed, but not its specifications.
    later = data.replace(b"</body>", b"<p>Now 19.99, 1,204 reviews</p></body>")
    last = {refresh.key(TARGET): refresh.LastCheck("2026-12-12", first.sha256)}
    (again,) = refresh.check_sheets(
        [TARGET], last, {}, "2027-01-11", held={TARGET.filament: first.record}, fetch=lambda _: later
    )
    assert (again.note, again.record) == (refresh.UNCHANGED, None)


class TestAStorePageWithoutSpecifications:
    """ELEGOO's elegoo.com page for PLA-CF lists none, while its eu.elegoo.com page does."""

    BARE = b"<!doctype html><html><head><title>ABS</title></head><body>Sold out</body></html>"
    US = "https://elegoo.com/products/abs"
    # Addresses that do not name the filament, so only the page's own title can.
    EU = "https://eu.elegoo.com/products/filament-1kg"
    LAST = "https://elegoo.com/products/filament-2"
    TARGET = Target("elegoo-abs", "ELEGOO", "ABS", "ABS", US, (EU, LAST))

    def check(self, served: dict[str, bytes], monkeypatch: pytest.MonkeyPatch) -> tuple[refresh.Checked, list[str]]:
        monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
        asked: list[str] = []

        def fetch(url: str) -> bytes | str:
            asked.append(url)
            return served.get(url, "HTTP 404")

        (checked,) = refresh.check_sheets([self.TARGET], {}, {}, "2026-12-12", fetch=fetch)
        return checked, asked

    def test_gives_way_to_the_filaments_next_page_whose_address_its_record_keeps(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data = page("elegoo-abs.html")
        checked, asked = self.check({self.US: self.BARE, self.EU: data}, monkeypatch)
        # The next page lists them, so the one after it is not fetched.
        assert asked == [self.US, self.EU]
        assert checked.record is not None
        assert checked.record["sheet"]["url"] == self.EU
        assert checked.sha256 == checked.record["sheet"]["sha256"] == fingerprint(data)
        assert checked.note == f"14 results <{self.EU}>"
        # The check is kept under the page the filament links first, as the next run looks it up.
        assert refresh.key(checked.target) == ("elegoo-abs", self.US)
        # Read again from the same pages, it is the record it had.
        monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
        served = {self.US: self.BARE, self.EU: data}
        (again,) = refresh.check_sheets(
            [self.TARGET], {}, {}, "2027-01-11", held={"elegoo-abs": checked.record}, fetch=lambda url: served[url]
        )
        assert (again.note, again.sha256) == (refresh.UNCHANGED, checked.sha256)

    def test_is_read_from_its_first_page_when_that_lists_them(self, monkeypatch: pytest.MonkeyPatch) -> None:
        checked, asked = self.check({self.US: page("elegoo-abs.html")}, monkeypatch)
        assert asked == [self.US]
        assert checked.record is not None
        assert checked.record["sheet"]["url"] == self.US

    def test_is_held_back_when_no_page_lists_them(self, monkeypatch: pytest.MonkeyPatch) -> None:
        last = self.LAST
        checked, asked = self.check(dict.fromkeys((self.US, self.EU, last), self.BARE), monkeypatch)
        assert asked == [self.US, self.EU, last]
        assert (checked.record, checked.sha256, checked.failure) == (None, None, None)
        assert checked.note == f"the page lists no specifications; held back <{last}>"

    def test_stops_at_a_page_held_back_for_another_reason(self, monkeypatch: pytest.MonkeyPatch) -> None:
        asa = "https://eu.elegoo.com/products/asa-filament"
        self.TARGET = replace(self.TARGET, fallbacks=(asa, self.LAST))
        served = {self.US: self.BARE, asa: page("elegoo-abs.html").replace(b"ABS", b"ASA")}
        checked, asked = self.check(served, monkeypatch)
        assert asked == [self.US, asa]
        assert checked.note == f'the sheet is for "ASA"; held back <{asa}>'

    def test_whose_reader_trips_on_it_is_a_failure_naming_the_page(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def trips(text: str, items: object) -> Reading | None:
            if "Preparation Before Printing" in text:
                raise ValueError("a table it did not expect")
            return None

        monkeypatch.setitem(READERS, "ELEGOO", trips)
        checked, asked = self.check({self.US: self.BARE, self.EU: page("elegoo-abs.html")}, monkeypatch)
        assert asked == [self.US, self.EU]
        assert (checked.record, checked.sha256) == (None, None)
        assert checked.failure == f"not read <{self.EU}>: a table it did not expect"
        assert checked.note == f"not read <{self.EU}>: a table it did not expect; its record is kept"

    def test_given_way_to_is_not_followed_where_it_redirects(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        # The eu page redirects to a sibling's page: it is not fetched, so its title cannot pass for ABS's.
        sibling = "https://eu.elegoo.com/products/abs-like-sibling"
        asked: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            asked.append(str(request.url))
            if str(request.url) == self.US:
                return httpx.Response(200, content=self.BARE)
            if str(request.url) == self.EU:
                return httpx.Response(301, headers={"location": sibling})
            return httpx.Response(200, content=page("elegoo-abs.html"))

        monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
        monkeypatch.setattr(pdf, "CACHE", tmp_path)
        monkeypatch.setattr(pdf, "client", lambda: client(httpx.MockTransport(handler)))
        (checked,) = refresh.check_sheets([self.TARGET], {}, {}, "2026-12-12")
        assert asked == [self.US, self.EU]
        assert checked.record is None
        assert checked.failure == f"HTTP 301, a redirect to <{sibling}> not followed <{self.EU}>"

    def test_that_cannot_be_fetched_is_a_failure_naming_the_page(self, monkeypatch: pytest.MonkeyPatch) -> None:
        checked, asked = self.check({self.US: self.BARE}, monkeypatch)
        assert asked == [self.US, self.EU]
        assert checked.failure == f"HTTP 404 <{self.EU}>"
        assert checked.note == f"not fetched <{self.EU}> (HTTP 404); its record is kept"


class TestAStorePagesTitle:
    """A store page passes for a filament only by its own title, never by its address."""

    NAMELESS = "https://eu.elegoo.com/products/filament-1kg"

    def read(self, url: str, data: bytes) -> DatasheetRecord | str:
        target = Target("elegoo-abs", "ELEGOO", "ABS", "ABS", url)
        return read_fetched(target, READERS["ELEGOO"], None, "2026-12-12", data)

    def test_titled_for_another_material_is_refused_whatever_its_address(self) -> None:
        asa = page("elegoo-abs.html").replace(b'og:title" content="ABS"', b'og:title" content="ASA"')
        assert self.read(self.NAMELESS, asa) == 'the sheet is for "ASA"; held back'
        # An address naming the filament does not make the page its.
        assert self.read(TARGET.url, asa) == 'the sheet is for "ASA"; held back'

    def test_titled_without_a_material_is_refused(self) -> None:
        bare = page("elegoo-abs.html").replace(b'og:title" content="ABS"', b'og:title" content="ELEGOO Filament 1KG"')
        assert self.read(self.NAMELESS, bare) == 'the sheet is for "ELEGOO Filament 1KG"; held back'
        assert self.read(TARGET.url, bare) == 'the sheet is for "ELEGOO Filament 1KG"; held back'

    def test_titled_for_the_filament_passes_whatever_its_address(self) -> None:
        record = self.read(self.NAMELESS, page("elegoo-abs.html"))
        assert isinstance(record, dict)
        assert record["sheet"]["title"] == "ABS"

    def test_a_pdf_keeps_its_file_name_and_its_own_materials_absence(self) -> None:
        target = Target("abs", "ELEGOO", "ABS", "ABS", "https://example.test/ELEGOO_ABS_TDS.pdf")
        assert for_filament(target, "Technical Data Sheet")
        assert not page_names(target, "Technical Data Sheet")
