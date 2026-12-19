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

    def test_keeps_a_line_the_pages_source_wraps_as_one(self) -> None:
        page = (
            b'<!doctype html><meta property="og:title" content="PLA"><p class="h2">Specifications</p><x-tabs>'
            b'<button class="tabs-nav__button">Physical Properties</button>'
            b'<div role="tabpanel"><p>\xe2\x80\xa2 Heat Deflection Temperature: 55\n  \xc2\xb0C<br/>'
            b"\xe2\x80\xa2 Density: 1.24 g/cm\xc2\xb3</p>"
            b"</div></x-tabs>"
        )
        assert page_text(page) == "PLA\nPhysical Properties\nHeat Deflection Temperature: 55 °C\nDensity: 1.24 g/cm³"

    def test_is_none_when_its_specification_tabs_are_empty(self) -> None:
        page = (
            b'<!doctype html><meta property="og:title" content="PLA"><p class="h2">Specifications</p><x-tabs>'
            b'<button class="tabs-nav__button">Physical Properties</button><div role="tabpanel"><p> </p></div>'
            b"</x-tabs>"
        )
        assert page_text(page) is None

    def test_reads_no_tab_a_template_holds_or_outside_its_tabs(self) -> None:
        tab = (
            b'<button class="tabs-nav__button">Physical Properties</button>'
            b'<div role="tabpanel"><p>Density: 9 g/cm3</p></div>'
        )
        page = (
            b'<!doctype html><meta property="og:title" content="PLA"><p class="h2">Specifications</p>'
            + tab
            + b"<x-tabs><template>"
            + tab
            + b"</template></x-tabs>"
        )
        assert page_text(page) is None

    def test_leaves_out_the_disclaimer_and_breaks_no_line_for_a_template_in_a_panel(self) -> None:
        page = (
            b'<!doctype html><meta property="og:title" content="PLA"><p class="h2">Specifications</p><x-tabs>'
            b'<button class="tabs-nav__button">Physical Properties</button>'
            b'<div role="tabpanel"><p>Density: 1.24<template><p></p><br></template> g/cm3</p></div>'
            b'<button class="tabs-nav__button">Disclaimer</button><div role="tabpanel"><p>For reference only.</p></div>'
            b"</x-tabs>"
        )
        assert page_text(page) == "PLA\nPhysical Properties\nDensity: 1.24 g/cm3"

    def test_is_none_when_only_a_tab_of_no_specifications_has_text(self) -> None:
        page = (
            b'<!doctype html><meta property="og:title" content="PLA"><p class="h2">Specifications</p><x-tabs>'
            b'<button class="tabs-nav__button">Physical Properties</button><div role="tabpanel"></div>'
            b'<button class="tabs-nav__button">Other Information</button><div role="tabpanel"><p>Odor: low</p></div>'
            b"</x-tabs>"
        )
        assert page_text(page) is None

    def test_counts_no_div_a_template_holds_toward_the_panels_end(self) -> None:
        page = (
            b'<!doctype html><meta property="og:title" content="PLA"><p class="h2">Specifications</p><x-tabs>'
            b'<button class="tabs-nav__button">Physical Properties</button>'
            b'<div role="tabpanel"><p>Density: 1.24 g/cm3</p><template><div></template>'
            b"<template></div></div></template><p>Melt Index: 5 g/10 min</p></div>"
            b"</x-tabs>"
        )
        assert page_text(page) == "PLA\nPhysical Properties\nDensity: 1.24 g/cm3\nMelt Index: 5 g/10 min"

    def test_reads_only_the_tabs_from_the_specifications_heading_to_the_next_section_of_another_kind(self) -> None:
        tab = (
            b'<x-tabs><button class="tabs-nav__button">Physical Properties</button>'
            b'<div role="tabpanel"><p>Density: %s g/cm3</p></div></x-tabs>'
        )
        page = (
            b'<!doctype html><meta property="og:title" content="PLA">'
            + tab % b"9.0"
            + b'<div id="shopify-section-a" class="shopify-section shopify-section--tabs">'
            + b'<p class="h2"><span>Specifications</span></p>'
            + tab % b"1.24"
            + b'</div><div id="shopify-section-b" class="shopify-section shopify-section--tabs">'
            + tab % b"1.25"
            + b'</div><div id="shopify-section-c" class="shopify-section shopify-section--related">'
            + tab % b"8.0"
            + b"</div>"
        )
        assert page_text(page) == (
            "PLA\nPhysical Properties\nDensity: 1.24 g/cm3\nPhysical Properties\nDensity: 1.25 g/cm3"
        )

    def test_is_none_without_a_specifications_heading(self) -> None:
        page = (
            b'<!doctype html><meta property="og:title" content="PLA"><p class="h2">Reviews</p><x-tabs>'
            b'<button class="tabs-nav__button">Physical Properties</button>'
            b'<div role="tabpanel"><p>Density: 1.24 g/cm3</p></div></x-tabs>'
        )
        assert page_text(page) is None

    def test_counts_no_x_tabs_a_template_holds(self) -> None:
        page = (
            b'<!doctype html><meta property="og:title" content="PLA"><p class="h2">Specifications</p>'
            b"<template><x-tabs></template>"
            b'<button class="tabs-nav__button">Physical Properties</button>'
            b'<div role="tabpanel"><p>Density: 9 g/cm3</p></div>'
        )
        assert page_text(page) is None
