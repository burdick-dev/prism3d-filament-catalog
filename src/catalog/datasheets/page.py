"""A maker's web page, read as its sheet: a store page's specifications, or a data sheet's page, as text.

Some makers publish no data sheet, but list the same values on each product's page in their own
store. ELEGOO's Shopify pages hold them in a ``<script type="application/json">`` inside the
"specification-wrapper", as ``{category: {title: value}}``. The page's text is the product's name
on its first line, then each category on a line of its own and each specification under it as
"title: value", in the page's order, with any run of whitespace in a title or value closed up:

    ABS
    Physical Properties
    Density: 1.05 g/cm³
    Mechanical Properties
    Tensile Strength (X-Y): 35 ± 1.5 MPa

It is made from the page's bytes alone, the same every time, so the checks quote it as they quote
a PDF's text and ``catalog-verify`` makes it again from the cached page. The rest of the page, its
prices, reviews and stock, changes daily, so a page is pinned by the sha256 of this text, not of
its bytes (catalog.datasheets.pdf.fingerprint).

Amolen's Shopify pages list them under tabs instead: each a button, "Physical Properties", then
a panel of "• title: value" lines apart by ``<br/>``, or a paragraph, such as its "Testing Conditions
Note". Their text is made the same way, the name from the page's ``og:title``, then each tab's title
on a line and each of its lines under it, the bullet dropped. The tabs show the specifications a
second time, as accordions for a narrow screen, so only the tabs inside an ``<x-tabs>`` are read, in
one pass, none that a script or template holds. A page is read so only when it is neither a store
page with a "specification-wrapper" nor a data sheet's page, so their text is as it was.

Other makers publish their data sheets themselves as web pages: Siraya Tech's "Fibreheart ABS-GF
Filament TDS". A page whose own heading says it is a data sheet is read as one: its text is that
heading, then everything after it in the page's ``<main>``, each paragraph a line and each table's
row a line, its cells apart by " | ":

    Fibreheart ABS-GF Filament TDS
    3. Property Data
    Mechanical Properties | Measure | Method | Processed
    Elongation at Break(%) | 3 | ASTM D638 | Tested on X/Y axis
"""

import html
import json
import re
from html.parser import HTMLParser

#: The specifications' JSON, inside the "specification-wrapper".
_specifications = re.compile(
    r"""<div\b[^>]*\bclass="[^"]*\bspecification-wrapper\b[^"]*"[^>]*>\s*"""
    r"""<script\b[^>]*\btype="application/json"[^>]*>(.*?)</script>""",
    re.DOTALL,
)
_og_title = re.compile(r"""<meta\b[^>]*\bproperty="og:title"[^>]*\bcontent="([^"]*)\"""")
#: A page's title, of at most 2000 characters, so a page without its end is searched no further.
_title = re.compile(r"<title\b[^>]{0,1000}>(.{0,2000}?)</title>", re.DOTALL | re.IGNORECASE)


def is_page(data: bytes) -> bool:
    """Whether fetched bytes are a web page rather than a PDF."""
    start = data[:1024].lstrip().lower()
    return start.startswith((b"<!doctype html", b"<html"))


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def page_text(data: bytes) -> str | None:
    """A store page's specifications as text, or a data sheet page's, or ``None`` when it is neither."""
    page = data.decode("utf-8", errors="replace")
    return _store_text(page) or _sheet_text(page) or _tabs_text(page)


def _store_text(page: str) -> str | None:
    """A store page's specifications as text, or ``None`` when it has none."""
    found = _specifications.search(page)
    if found is None:
        return None
    try:
        specifications = json.loads(found[1])
    except ValueError:
        return None
    if not isinstance(specifications, dict):
        return None
    lines: list[str] = []
    for category, entries in specifications.items():
        if not isinstance(entries, dict):
            continue
        given = [(title, value) for title, value in entries.items() if isinstance(value, str) and value.strip()]
        if given:
            lines.append(_plain(category))
            lines.extend(f"{_plain(title)}: {_plain(value)}" for title, value in given)
    if not lines:
        return None
    named = _og_title.search(page) or _title.search(page)
    title = "" if named is None else _plain(html.unescape(named[1]))
    return "\n".join([title, *lines])


#: A tab that holds specifications: a page whose tabs hold none of these is no store page's.
_specification_tab = re.compile(r"^(Physical|Mechanical) Properties\b|^Recommended Printing Settings$")
#: A tab no reader reads, left out so that rewording it is no change to the sheet.
_unread_tab = re.compile(r"^Disclaimer$")


def _tabs_text(page: str) -> str | None:
    """A store page's specifications from its tabs, or ``None`` when no tab holds any."""
    reader = _Tabs()
    reader.feed(page)
    reader.close()
    if not any(_specification_tab.search(title) and given for title, given in reader.tabs):
        return None
    return "\n".join([_name_of(page), *_tab_lines(reader.tabs)])


def _tab_lines(tabs: list[tuple[str, list[str]]]) -> list[str]:
    """Each tab with lines, but one no reader reads: its title, then its lines."""
    kept = [(title, given) for title, given in tabs if title and given and not _unread_tab.search(title)]
    return [line for title, given in kept for line in (title, *given)]


def _name_of(page: str) -> str:
    """The page's name: its ``og:title``, or its ``<title>``; empty when it has neither."""
    named = _og_title.search(page) or _title.search(page)
    return "" if named is None else _plain(html.unescape(named[1]))


#: Elements whose content a reader never sees as text.
_unseen = frozenset({"script", "style", "noscript", "template"})


class _Text(HTMLParser):
    """A page's visible text: every element a break between words, and what ``_unseen`` holds dropped."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.hidden += tag in _unseen
        self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        self.hidden -= tag in _unseen and self.hidden > 0
        self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


#: The heading of a product's specifications: Amolen's "Specifications", in a ``<p class="h2">``.
_specifications_heading = re.compile(r"\bSpecifications$")


class _Tabs(HTMLParser):
    """The tabs of a page's specifications: each button's title, then the lines of the panel after
    it, a line for each paragraph and each ``<br>``, the bullet before each dropped. Only the tabs
    inside an ``<x-tabs>`` from the page's "Specifications" heading on are read, up to the first
    section of the page that is not one of tabs, so no other part of the page lends its rows to the
    product. What a script or a template holds is not read; read in one pass."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tabs: list[tuple[str, list[str]]] = []
        self.parts: list[str] = []
        self.lines: list[str] = []
        self.title = ""
        #: What is being read: a tab's title, its panel, or neither.
        self.reading: str | None = None
        self.depth = 0
        self.in_tabs = 0
        self.hidden = 0
        #: Where the page is, by its specifications: before their heading, in them, or past them.
        self.region = "before"

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.hidden += tag in _unseen
        self.in_tabs += tag == "x-tabs" and not self.hidden
        if self.reading == "panel":
            self._inside_panel(tag)
        elif not self.hidden:
            self._outside_panel(tag, dict(attrs))

    def _outside_panel(self, tag: str, attrs: dict[str, str | None]) -> None:
        classes = (attrs.get("class") or "").split()
        if tag == "p" and "h2" in classes and self.region == "before":
            self.reading, self.parts = "heading", []
        elif tag == "div" and (attrs.get("id") or "").startswith("shopify-section-") and self.region == "in":
            self.region = "in" if "shopify-section--tabs" in classes else "past"
        elif self.in_tabs and self.region == "in":
            self._start(tag, attrs)

    def _start(self, tag: str, attrs: dict[str, str | None]) -> None:
        if tag == "button" and "tabs-nav__button" in (attrs.get("class") or "").split():
            self.reading, self.parts = "title", []
        elif tag == "div" and attrs.get("role") == "tabpanel":
            self.reading, self.depth, self.parts, self.lines = "panel", 1, [], []

    def _inside_panel(self, tag: str) -> None:
        self.depth += tag == "div" and not self.hidden
        if tag in ("br", "p") and not self.hidden:
            self._line()

    def handle_endtag(self, tag: str) -> None:
        self.hidden -= tag in _unseen and self.hidden > 0
        self.in_tabs -= tag == "x-tabs" and self.in_tabs > 0 and not self.hidden
        if self.reading == "heading" and tag == "p" and not self.hidden:
            heading = _specifications_heading.search(_plain("".join(self.parts)))
            self.region, self.reading = ("in" if heading else "before"), None
        elif self.reading == "title" and tag == "button" and not self.hidden:
            self.title, self.reading = _plain("".join(self.parts)), None
        elif self.reading == "panel":
            self._end_in_panel(tag)

    def _end_in_panel(self, tag: str) -> None:
        if tag == "p" and not self.hidden:
            self._line()
        self.depth -= tag == "div" and not self.hidden
        if self.depth == 0:
            self._line()
            self.tabs.append((self.title, self.lines))
            self.reading, self.title = None, ""

    def handle_data(self, data: str) -> None:
        if self.reading and not self.hidden:
            self.parts.append(data)

    def _line(self) -> None:
        line = _plain(re.sub(r"^\s*•\s*", "", "".join(self.parts)))
        self.parts = []
        if line:
            self.lines.append(line)


def html_text(data: bytes) -> str:
    """Any web page's visible text, with each run of whitespace closed up: for a guide that quotes
    a page, such as values.toml's sources."""
    reader = _Text()
    reader.feed(data.decode("utf-8", errors="replace"))
    reader.close()
    return _plain("".join(reader.parts))


#: What a page's heading calls a data sheet.
_data_sheet = re.compile(r"\bTDS\b|\btechnical data ?sheet\b", re.IGNORECASE)
#: Elements that start a line of their own, outside a table's cell.
_lines = frozenset(
    {"h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "section", "main", "ul", "ol", "li", "br", "table", "tr"}
)
_cells = frozenset({"td", "th"})


class _Sheet(HTMLParser):
    """The text of a page's ``<main>``, a line for each paragraph and each table's row, and which line
    is its heading."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        #: Where the page's ``<h1>`` is in ``lines``.
        self.heading: int | None = None
        self.parts: list[str] = []
        #: The cells read so far of the row being read; ``None`` outside one.
        self.row: list[str] | None = None
        self.inside = False
        self.in_cell = False
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.hidden += tag in _unseen
        self.inside = self.inside or tag == "main"
        self._break(tag)
        if tag == "h1" and self.heading is None and self.inside:
            self.heading = len(self.lines)
        if tag == "tr":
            self.row = []
        self.in_cell = self.in_cell or (tag in _cells and self.row is not None)

    def handle_endtag(self, tag: str) -> None:
        self.hidden -= tag in _unseen and self.hidden > 0
        if tag in _cells and self.in_cell and self.row is not None:
            self.row.append(self._taken())
            self.in_cell = False
        self._break(tag)
        if tag == "tr":
            self._end_row()
        self.inside = self.inside and tag != "main"

    def handle_data(self, data: str) -> None:
        if self.inside and not self.hidden:
            self.parts.append(data)

    def _break(self, tag: str) -> None:
        """What an element that starts a line does: in a cell, only parts two words."""
        if tag not in _lines:
            return
        if self.in_cell:
            self.parts.append(" ")
        elif line := self._taken():
            self.lines.append(line)

    def _end_row(self) -> None:
        if self.row and any(self.row):
            self.lines.append(" | ".join(self.row))
        self.row = None

    def _taken(self) -> str:
        """The text since the last break."""
        text = _plain("".join(self.parts))
        self.parts = []
        return text


def _sheet_text(page: str) -> str | None:
    """A data sheet page's text from its heading on, or ``None`` when its heading does not say it is one."""
    reader = _Sheet()
    reader.feed(page)
    reader.close()
    lines = [] if reader.heading is None else reader.lines[reader.heading :]
    return "\n".join(lines) if lines and _data_sheet.search(lines[0]) else None
