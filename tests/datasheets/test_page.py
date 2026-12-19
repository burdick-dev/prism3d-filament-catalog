"""Any web page's visible text, for the guides values.toml quotes."""

from catalog.datasheets.page import html_text, page_text
from catalog.datasheets.pdf import fingerprint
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


def astro_page(properties: str) -> bytes:
    """A page whose ``<astro-island>`` holds a product named "FILAMENT 3D PLA" with ``properties``,
    each in Astro's form, the whole escaped as an attribute is."""
    props = '{"product":[0,{"name":[0,"FILAMENT 3D PLA"],"properties":[1,[' + properties + "]]}]}"
    escaped = props.replace("&", "&amp;").replace('"', "&quot;").encode()
    return b'<!doctype html><astro-island uid="1" props="' + escaped + b'"></astro-island>'


def astro_property(name: str, *values: str) -> str:
    listed = ",".join(f'[0,"{value}"]' for value in values)
    return f'[0,{{"name":[0,"{name}"],"value":[0,{{"dataList":[1,[{listed}]]}}]}}]'


class TestTheTextOfARosa3dPage:
    def test_is_its_name_then_its_settings_then_its_rows(self) -> None:
        text = page_text((FIXTURES / "rosa3d-petg-hs.html").read_bytes())
        assert text is not None
        lines = text.split("\n")
        assert lines[:7] == [
            "FILAMENT 3D PETG Standard HS Black (1kg / 1.75mm)",
            "3D printing temperature [C]: 220-250",
            "Heated bed [C]: 60-80",
            "Cooling fan [%]: 0-60",
            "Drying conditions [C/h]: 60/4",
            "tds-datem: 14.07.2025",
            "Density | 1.29 | g/cm3 | -",
        ]
        # The SKU is no setting a reader reads; a script's or template's island is not the product's.
        assert not any(line.startswith(("SKU", "hidden")) for line in lines)

    def test_writes_a_temperatures_unit_as_degrees(self) -> None:
        page = astro_page(
            ",".join(
                (
                    astro_property("parametr_nazwa_1", "VICAT"),
                    astro_property("wartosc_1", "120"),
                    astro_property("jednostka_1", "stC"),
                    astro_property("norma_1", "ISO 306"),
                    astro_property("parametr_2", "Charpy impact strength"),
                    astro_property("wartosc_2", "8,7"),
                    astro_property("jednostka_2", "kJ/m2"),
                    astro_property("norma_2", "ISO 179/1 (23 C)"),
                )
            )
        )
        assert page_text(page) == (
            "FILAMENT 3D PLA\nVICAT | 120 | °C | ISO 306\nCharpy impact strength | 8,7 | kJ/m2 | ISO 179/1 (23°C)"
        )

    def test_leaves_out_a_row_without_a_value(self) -> None:
        page = astro_page(
            ",".join(
                (
                    astro_property("parametr_nazwa_1", "Odor"),
                    astro_property("parametr_nazwa_2", "Density"),
                    astro_property("wartosc_2", "1,24"),
                )
            )
        )
        assert page_text(page) == "FILAMENT 3D PLA\nDensity | 1,24 |  | "

    def test_is_none_for_a_product_with_no_row(self) -> None:
        page = astro_page(astro_property("Heated bed [C]", "40-60"))
        assert page_text(page) is None
        assert page_text(astro_page(astro_property("parametr_nazwa_1", "Odor") + ',[0,{"wartosc_1":[0,1]}]')) is None

    def test_is_none_for_props_that_are_not_json(self) -> None:
        assert page_text(b'<!doctype html><astro-island props="{wartosc_1"></astro-island>') is None

    def test_takes_no_row_numbered_beyond_six_digits(self) -> None:
        long = "9" * 5000
        page = astro_page(astro_property(f"parametr_{long}", "Density") + "," + astro_property(f"wartosc_{long}", "1"))
        assert page_text(page) is None

    def test_writes_a_lone_surrogate_so_the_text_encodes(self) -> None:
        page = astro_page(astro_property("parametr_1", "Density \\ud800") + "," + astro_property("wartosc_1", "1,24"))
        text = page_text(page)
        assert text == "FILAMENT 3D PLA\nDensity ? | 1,24 |  | "
        assert fingerprint(page)

    def test_is_none_for_props_nested_deeper_than_can_be_read(self) -> None:
        deep = b"[" * 100_000 + b"]" * 100_000
        page = b'<!doctype html><astro-island props="{&quot;wartosc_1&quot;:' + deep + b'}"></astro-island>'
        assert page_text(page) is None
