"""Any web page's visible text, for the guides values.toml quotes."""

from catalog.datasheets.page import html_text, page_text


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
