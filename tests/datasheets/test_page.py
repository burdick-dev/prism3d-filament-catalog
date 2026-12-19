"""Any web page's visible text, for the guides values.toml quotes."""

from catalog.datasheets.page import html_text, page_text
from tests.helpers import FIXTURES


def test_a_pages_text_is_what_a_reader_sees() -> None:
    page = (
        b"<!doctype html><html><head><style>p{color:red}</style><script>var a = '<b>no</b>';</script></head>"
        b"<body><p>Bed&nbsp;Temperature:<b>45-60</b> &deg;C</p><noscript>enable JS</noscript>"
        b"<table><tr><td>PLA</td><td>45 \xc2\xbaC</td></tr></table></body></html>"
    )
    assert html_text(page) == "Bed Temperature: 45-60 °C PLA 45 ºC"


def test_a_stray_end_tag_does_not_hide_the_rest() -> None:
    assert html_text(b"</script><p>shown</p>") == "shown"


class TestADataSheetsPage:
    def test_is_a_line_for_each_paragraph_and_row_of_its_main_content(self) -> None:
        page = (
            b"<!doctype html><html><body><h1>Sale</h1><p>Menu</p><main><p>Home</p><h1>Fibreheart <b>ABS-GF</b> TDS</h1>"
            b"<style>p{}</style><ul><li>Tough</li><li>Light<br>weight</li></ul>"
            b"<table><tr><th>Properties</th><th>Value</th></tr><tr><td><p>Melting</p><p>Point</p></td><td>250&deg;C</td>"
            b"</tr><tr><td></td><td>&nbsp;</td></tr></table>Contact us</main>Newsletter</body></html>"
        )
        assert page_text(page) == (
            "Fibreheart ABS-GF TDS\nTough\nLight\nweight\nProperties | Value\nMelting Point | 250\N{DEGREE SIGN}C\n"
            "Contact us"
        )

    def test_is_one_only_when_its_own_heading_says_so(self) -> None:
        assert page_text(b"<!doctype html><main><h1>ABS Technical Data Sheet</h1></main>") == "ABS Technical Data Sheet"
        assert page_text(b"<!doctype html><main><h1>ABS-GF Filament</h1><p>See its TDS</p></main>") is None
        assert page_text(b"<!doctype html><main><p>TDS</p></main>") is None
        assert page_text(b"<!doctype html><h1>ABS TDS</h1>") is None


def amolen_lines() -> list[str]:
    text = page_text((FIXTURES / "amolen-petg.html").read_bytes())
    assert text is not None
    return text.split("\n")


class TestTheTextOfAnAmolenPage:
    def test_is_its_name_then_each_tab_and_its_lines_without_their_bullets(self) -> None:
        lines = amolen_lines()
        assert lines[:4] == [
            "PETG Basic 1.75mm, 1KG/2.2LB",
            "Recommended Printing Settings",
            "Drying Settings: 65 ± 5 °C for 6–8 hours",
            "Bed Temperature (Varies by Printer and Plate Types): 30–65°C",
        ]
        assert "Mechanical Properties (XY Axis Values)" in lines
        assert "Impact Strength (unnotched, XY): 55 ± 5 kJ/m²" in lines
        assert lines[lines.index("Testing Conditions Note") + 1].startswith("All mechanical properties were measured")

    def test_reads_the_tabs_alone_not_the_same_specifications_again_in_the_accordions(self) -> None:
        lines = amolen_lines()
        assert lines.count("Recommended Printing Settings") == 1
        assert lines.count("Density: 1.27 ± 0.02 g/cm³") == 1

    def test_is_none_for_a_page_whose_tabs_hold_no_specifications(self) -> None:
        page = (
            b'<!doctype html><html><head><meta property="og:title" content="PLA Temperature"></head><body>'
            b'<button class="tabs-nav__button">Shipping</button><div role="tabpanel"><p>Free over $50</p></div>'
            b"</body></html>"
        )
        assert page_text(page) is None
