"""Reads Protopasta's two templates of "Technical Data Sheet".

- Its first, "Technical Data Sheet Rev. 1": the product's name, its material properties, and print
  settings for one profile. Its density, glass transition and melting point are each "approx.", so
  none is one exact result.
- Its conductive and static dissipative filaments': no heading, only a first sentence naming the
  product; electrical measurements, which the catalog does not keep; and "Recommended Printing
  Parameters". Its speed is a volume flow, "Up to 12 mm3/s".

No sheet gives a mechanical or thermal result from a test piece.
"""

import re

from catalog.datasheets.record import Drying, Range, Reading, reading
from catalog.datasheets.results import pass_over
from catalog.datasheets.text import normalize, range_of

#: Why a property is not taken from the first template.
APPROXIMATE = "the sheet gives it as approximate"

_heading = re.compile(r"^Technical Data Sheet Rev[ .]*1\.?\n(.+)$", re.MULTILINE)
#: The sentence naming the product: "Proto-pasta Rustable Magnetic Iron Metal PLA Composite is …".
_sentence = re.compile(r"^Proto-?pasta (.+?) is (?:an? |actually )", re.MULTILINE)
_approximate = re.compile(r"^(?:Density|Glass transition|Melt point) .*\bapprox\. .+$", re.MULTILINE)
_drying = re.compile(r"^Drying .+\. (\d+) °C for (\d+) hrs$", re.MULTILINE)
_nozzle_size = re.compile(r"^Nozzle (\.\d+) mm or larger$", re.MULTILINE)


def read_protopasta(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is neither template."""
    # The first template sets a zero-width space, often on a line of its own, around its links and units.
    text = re.sub("\n?\u200b\n?", " ", normalize(text)).strip()
    text = re.sub(r" +", " ", text)
    if "Recommended Printing Parameters" in text:
        return _parameters(text)
    return _profile(text) if "Print Settings" in text else None


def _parameters(text: str) -> Reading | None:
    """A conductive or static dissipative filament's."""
    named = _sentence.search(text)
    if named is None:
        return None
    read = reading(named[1], None)
    read["nozzle"] = _setting(text, "Print Temperature")
    read["bed"] = _setting(text, "Build Plate temperature")
    read["drying"] = _drying_of(text)
    size = _nozzle_size.search(text)
    read["min_nozzle"] = None if size is None else float(size[1])
    return read


def _profile(text: str) -> Reading | None:
    """The first template's: named by its heading, or by its first sentence where that says more."""
    heading = _heading.search(text)
    if heading is None:
        return None
    named = _sentence.search(text)
    read = reading(max(heading[1], "" if named is None else named[1], key=len), "Rev. 1")
    read["nozzle"] = _setting(text, r"Nozzle Temperature \[°C\]")
    read["bed"] = _setting(text, r"Heated Bed Temperature \[°C\]")
    read["print_speed"] = _setting(text, r"Print Speed \[mm/s\]")
    for row in _approximate.findall(text):
        pass_over(read, row, APPROXIMATE, values=False)
    return read


def _setting(text: str, label: str) -> Range | None:
    found = re.search(rf"^{label} (.+)$", text, re.MULTILINE)
    return None if found is None else range_of(found[1])


def _drying_of(text: str) -> Drying | None:
    found = _drying.search(text)
    return None if found is None else {"temperature": int(found[1]), "hours": int(found[2])}
