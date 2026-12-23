"""What the makers' own pages say of a sheet catalog-triage asks a person to check.

For a filament whose linked sheet is not taken, its pages in its maker's own store are read
(``store_links``), as a person would: whether they link the same sheet, and whether they, or the
maker's page of data sheets they lead to, link one whose title or file name is the filament's. What
is found is a hint on the issue, as is what our own model makes of the page and the sheet, where there
is one to ask (catalog.triage_model). Nothing here changes a link, the catalog or any source.
"""

from catalog.storage.dolt import Connection, rows  # isort: skip  (loads DoltLite first)

import html
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import unquote, urljoin, urlsplit

from catalog.datasheets.layout import items_of
from catalog.datasheets.page import is_page
from catalog.datasheets.pdf import fetch_sheet, site_of, text_of
from catalog.datasheets.readers import READERS
from catalog.datasheets.record import Columns
from catalog.datasheets.sheet import column_for
from catalog.datasheets.targets import Target, for_filament, other_product
from catalog.export.errata import _link
from catalog.triage import WRONG_SHEET, Context, Finding, Item, code, plain
from catalog.triage_model import LocalModel, Question

#: The most filaments of one item, pages of one filament and sheets of one page that are opened.
MOST_FILAMENTS = 3
MOST_PAGES = 2
MOST_SHEETS = 4
#: How long a run looks things up, in seconds; what is left waits for the next.
MOST_SECONDS = 30 * 60.0

#: Where a store keeps its page of data sheets when no page of its products links it, as Siddament's.
USUAL_INDEX = "/pages/tds"

#: A document that is no technical data sheet, by its name or its link's words.
_other_document = re.compile(
    r"\bm?sds\b|safety|rohs|reach\b|svhc|compliance|declaration|certif|warranty|manual|profile|\biso ?\d", re.IGNORECASE
)
#: A link to a maker's page of data sheets, by its address or its words.
_sheets_page = re.compile(r"\btds\b|data ?sheets?|technical[ -]data", re.IGNORECASE)
_pdf = re.compile(r"""(?:https?:)?//[^"'\\<>\s]+?\.pdf(?:\?[^"'\\<>\s]*)?""", re.IGNORECASE)

#: Gives an address's bytes, or why not.
Fetch = Callable[[str], bytes | str]


@dataclass(frozen=True)
class Page:
    """A maker's page: the PDFs it links and the pages of data sheets it leads to, each with its link's words."""

    url: str
    sheets: dict[str, str]
    indexes: list[str]
    #: Its words, without its scripts.
    text: str = ""
    #: The name it gives its product.
    title: str = ""


class _Links(HTMLParser):
    """Each link of a page and its words, and the name the page gives its product."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[tuple[str, str]] = []
        self._at: str | None = None
        self._words: list[str] = []
        self._named: str | None = None
        self._title: list[str] = []
        self._in_title = False

    @property
    def title(self) -> str:
        """The name it gives where it is shared, else its title; "" when it has neither."""
        return " ".join((self._named or "".join(self._title)).split())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.handle_endtag(tag)
            self._at, self._words = dict(attrs).get("href"), []
        elif tag == "title":
            # Only the first: a drawing in the page may have one too.
            self._in_title = not self._title
        elif tag == "meta" and self._named is None and dict(attrs).get("property") == "og:title":
            self._named = dict(attrs).get("content")

    def handle_data(self, data: str) -> None:
        self._words.append(data)
        if self._in_title:
            self._title.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._at:
            self.found.append((self._at, " ".join(" ".join(self._words).split())))
            self._at = None
        elif tag == "title":
            self._in_title = False


def page_of(url: str, data: bytes) -> Page:
    text = data.decode("utf-8", "replace")
    parser = _Links()
    parser.feed(text)
    parser.close()
    sheets: dict[str, str] = {}
    indexes: list[str] = []
    for href, words in parser.found:
        try:
            to = urljoin(url, href.strip())
            path = urlsplit(to).path
        except ValueError:
            continue
        if path.lower().endswith(".pdf"):
            sheets[to] = words
        elif site_of(to) == site_of(url) and _sheets_page.search(f"{_named(path)} {words}"):
            indexes.append(to.split("#")[0])
    # A store's page may keep a file's address in its data alone, behind a button.
    for found in _pdf.findall(html.unescape(text).replace("\\/", "/")):
        sheets.setdefault(urljoin(url, found), "")
    return Page(url, sheets, [each for each in dict.fromkeys(indexes) if each != url], _shown(text), parser.title)


def _shown(page: str) -> str:
    """The words a page shows, from its main part when it marks one: a store's menus come first."""
    page = re.sub(r"(?is)<(script|style|noscript|svg|template)\b.*?</\1>", " ", page)
    main = re.search(r"(?is)<main\b.*", page)
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", main[0] if main else page)).split())


def _data_sheets(page: Page) -> dict[str, str]:
    """The sheets a page links, without the documents that are no technical data sheet by their names."""
    return {
        url: words for url, words in page.sheets.items() if not _other_document.search(f"{_named(_file(url))} {words}")
    }


def _named(path: str) -> str:
    return re.sub(r"[-_+.]+", " ", unquote(path))


def _file(url: str) -> str:
    """A sheet's file name, which is the same wherever the store serves it from, and whichever upload."""
    return unquote(PurePosixPath(urlsplit(url).path).name).lower()


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+|\d+", _named(text).lower()))


@dataclass
class Look:
    """Looks up what a finding's items ask, each address fetched once in a run, for ``MOST_SECONDS``."""

    db: Connection
    fetch: Fetch = fetch_sheet
    clock: Callable[[], float] = time.monotonic
    ask: LocalModel | None = None
    _had: dict[str, bytes | None] = field(default_factory=dict)
    _started: float | None = None

    @property
    def asks(self) -> bool:
        return self.ask is not None and not self.ask.down

    def __call__(self, finding: Finding, item: Item, today: str) -> Context | None:
        """What to say under an item, in Markdown; nothing when nothing was found, and ``None`` when it
        could not be looked up now."""
        if finding.cause.action != "link" or self._out_of_time():
            return None
        each = [self._of(finding, item, filament) for filament in item.filament_ids[:MOST_FILAMENTS]]
        said = [lines for lines in each if lines is not None]
        lines = tuple(dict.fromkeys(line for lines in said for line in lines))
        return Context(today, lines, asked=self.asks) if said else None

    def _of(self, finding: Finding, item: Item, filament: str) -> list[str] | None:
        """What to say of one of an item's filaments; ``None`` when none of its pages can be had now."""
        target = self._target(finding.brand, filament, item.url)
        urls = self._pages(finding.brand, filament)
        pages = self._open(urls)
        if urls and not pages:
            return None
        of = f"{code(target.name)}: " if len(item.filament_ids) > 1 else ""
        # A page for another product says nothing of this one, and the model is not asked about it.
        others = [page for page in pages if other_product(target.name, page.title, target.brand, target.material)]
        own = [page for page in pages if page not in others]
        said = [
            f"{of}[the maker's page]({_link(page.url)}) the catalog links looks to be another product's: "
            f"{code(page.title)}"
            for page in others
        ] + self._says(target, own, of)
        return said + self._reads(target, own, of) if finding.cause is WRONG_SHEET else said

    def _reads(self, target: Target, pages: list[Page], of: str) -> list[str]:
        """What the local model makes of the filament's page and its sheet, with its quotes."""
        if self.ask is None or self.ask.down or not pages:
            return []
        sheet = self._words_of(target.url)
        read = self.ask(Question(target.brand, target.name, sheet, pages[0].text)) if sheet else None
        if read is None:
            return []
        quotes = "; ".join(f"{source} {code(text)}" for source, text in read.quotes)
        return [f"{of}a local model's guess, to check: {read.answer}. {plain(read.why)} Quotes: {quotes}"]

    def _words_of(self, url: str) -> str | None:
        """The text of the sheet at ``url``; ``None`` when none can be had, and it is for a person."""
        data = self._get(url)
        try:
            return None if data is None or is_page(data) else text_of(data)
        except Exception:  # as a file that is no PDF
            return None

    def _out_of_time(self) -> bool:
        """Whether the run has looked things up for long enough; the first look starts its time."""
        self._started = self.clock() if self._started is None else self._started
        return self.clock() - self._started > MOST_SECONDS

    def _open(self, urls: list[str]) -> list[Page]:
        """The pages of ``urls`` that can be had."""
        return [page_of(url, data) for url in urls if (data := self._get(url)) is not None and is_page(data)]

    def _says(self, target: Target, pages: list[Page], of: str) -> list[str]:
        said = []
        same = next((page for page in pages if _file(target.url) in map(_file, page.sheets)), None)
        if same is not None:
            said.append(f"{of}[the maker's page]({_link(same.url)}) links this sheet too")
        for page in [*pages, *self._indexes(pages)]:
            if (found := self._sheet_on(page, target)) is not None:
                url, title = found
                said.append(f"{of}suggested: {code(title)} {_link(url)}, from [the maker's page]({_link(page.url)})")
                return said
        if same is None:
            other = next(((page, url) for page in pages for url in _data_sheets(page)), None)
            if other is not None:
                said.append(f"{of}[the maker's page]({_link(other[0].url)}) links another sheet: {_link(other[1])}")
        return said

    def _indexes(self, pages: list[Page]) -> list[Page]:
        """The first of the maker's pages of data sheets that ``pages`` lead to, or the one a store
        usually has when they lead to none."""
        usual = (urljoin(page.url, USUAL_INDEX) for page in pages)
        to = next((url for page in pages for url in page.indexes), next(usual, None))
        return [] if to is None else self._open([to])

    def _sheet_on(self, page: Page, target: Target) -> tuple[str, str] | None:
        """The first sheet ``page`` links that is ``target``'s, and its title, the likeliest by name first."""
        named = _words(target.name)
        there = {
            url: named & (_words(_file(url)) | _words(words))
            for url, words in _data_sheets(page).items()
            if _file(url) != _file(target.url)
        }
        likely = sorted((url for url, shared in there.items() if shared), key=lambda url: -len(there[url]))
        return next(
            ((url, title) for url in likely[:MOST_SHEETS] if (title := self._title_for(url, target)) is not None), None
        )

    def _title_for(self, url: str, target: Target) -> str | None:
        """The title of the sheet at ``url`` when it is ``target``'s, matched as a collect does; else ``None``."""
        there = Target(target.filament, target.brand, target.name, target.material, url)
        read = self._read(url, target.brand)
        if isinstance(read, Columns):
            return None if (column := column_for(there, read)) is None else column["title"]
        return read if read and for_filament(there, read) else None

    def _read(self, url: str, brand: str) -> Columns | str | None:
        """The title of the sheet at ``url``, or its columns when it is a product line's."""
        data = self._get(url)
        if data is None or is_page(data):
            return None
        try:
            text = text_of(data)
            read = READERS[brand](text, items_of(data)) if brand in READERS else None
        except Exception:  # any reader may trip on a sheet that is not its own
            return None
        if read is None:
            # In a layout its reader does not know, a sheet's first line is most likely its title.
            return next((line.strip() for line in text.splitlines() if line.strip()), None)
        return read if isinstance(read, Columns) else read["title"]

    def _get(self, url: str) -> bytes | None:
        if url not in self._had:
            try:
                data = self.fetch(url)
            except Exception:  # a transfer that breaks is one page's, not the run's
                data = ""
            self._had[url] = data if isinstance(data, bytes) else None
        return self._had[url]

    def _target(self, brand: str, filament: str, url: str) -> Target:
        (row,) = rows(self.db, "select name, material from filaments where id = ?", filament)
        return Target(filament, brand, str(row["name"]), row["material"], url)

    def _pages(self, brand: str, filament: str) -> list[str]:
        """The filament's pages in its maker's own store, the one most of its colors link first."""
        counted: dict[str, int] = {}
        for row in rows(
            self.db,
            """select l.store, l.url from store_links l join colors c on c.id = l.color_id
               where c.filament_id = ? order by l.url""",
            filament,
        ):
            url = str(row["url"]).split("?")[0].split("#")[0]
            if _store(str(row["store"])) == _store(brand) and url.startswith("https://"):
                counted[url] = counted.get(url, 0) + 1
        return sorted(counted, key=lambda url: -counted[url])[:MOST_PAGES]


def _store(name: str) -> str:
    """A store's name as its brand's: "Bambu Lab Store" is Bambu Lab's."""
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(official|store|shop)\b", "", name.lower()))
