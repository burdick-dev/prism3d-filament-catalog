import re

from catalog.datasheets.text import rows_of


def test_wrapped_rows_keep_their_fragments_in_order_and_leave_out_the_preamble() -> None:
    lines = ["preamble", "Density", "ISO 1183", "", "1.24 g/cm³", "Melting Temperature DSC", "200 °C"]
    labels = [re.compile(r"^Density"), re.compile(r"^Melting Temperature")]

    assert rows_of(lines, labels) == ["Density ISO 1183 1.24 g/cm³", "Melting Temperature DSC 200 °C"]
    assert rows_of(["preamble", ""], labels) == []
