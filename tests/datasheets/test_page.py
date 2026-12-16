"""Any web page's visible text, for the guides values.toml quotes."""

from catalog.datasheets.page import html_text


def test_a_pages_text_is_what_a_reader_sees() -> None:
    page = (
        b"<!doctype html><html><head><style>p{color:red}</style><script>var a = '<b>no</b>';</script></head>"
        b"<body><p>Bed&nbsp;Temperature:<b>45-60</b> &deg;C</p><noscript>enable JS</noscript>"
        b"<table><tr><td>PLA</td><td>45 \xc2\xbaC</td></tr></table></body></html>"
    )
    assert html_text(page) == "Bed Temperature: 45-60 °C PLA 45 ºC"


def test_a_stray_end_tag_does_not_hide_the_rest() -> None:
    assert html_text(b"</script><p>shown</p>") == "shown"
