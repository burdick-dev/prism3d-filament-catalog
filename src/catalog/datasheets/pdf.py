"""Fetching a sheet and reading its text.

A sheet is a PDF, or a maker's store page read as one (catalog.datasheets.page). A fetched sheet is
kept under .cache/sheets by its fingerprint, so checking the published records again does not fetch
what is already here.

A fetch follows a redirect to any public HTTPS address (:func:`followable`), as a maker's site that
moved its files to a file host's (Nobufil's, from nobufil.com to Wix's filesusr.com) does, and reads
at most ``MOST_DOWNLOADED`` bytes, the budget the sources' snapshots have too (catalog.web): a sheet
that leads to plain HTTP or a private address, or is larger, is not fetched. What it leads to is
still checked as the sheet: its reader must read it, and every quote must be in it. Off the site
first given, only a file is taken, not a web page: a store page another site serves is not the
maker's (:func:`_answer`). A busy answer there stops only that host for the run, not every tenant of
a file host (:func:`_busy_key`). A sheet given at a plain HTTP address is asked for over HTTPS
(:func:`_over_https`), as a redirect must lead, and one a maker shares on Google Drive is asked for
from Drive's download address rather than its viewer page (:func:`_asked_at`).

Requests to one site are ``SITE_PAUSE`` seconds apart, so a run that checks a store's many pages
does not hurry it; asked ``slow``ly, as collect's checks are, a site that limits more tightly than
that is asked as far apart as ``SLOW_SITES`` says. A site that answers "not now" (``BUSY``) is asked
again after the wait it names, at most ``MOST_WAIT`` seconds, ``RETRIES`` times; one still busy then
is not asked again in this run, so a store that turns us away costs a run a few minutes, not one
wait per page.
"""

import email.utils
import hashlib
import io
import ipaddress
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
import pdfplumber

from catalog.datasheets.ocr import ocr_text
from catalog.datasheets.page import is_page, page_text
from catalog.web import MIB, MOST_DOWNLOADED, client, is_public

CACHE = Path(".cache/sheets")


def _worth_saying(record: logging.LogRecord) -> bool:
    """Whether a warning of pdfminer's is worth a line of a run's log: not that a font leaves out its
    bounding box, which it says for every such font of a sheet, and reads the sheet all the same."""
    return not record.getMessage().startswith("Could not get FontBBox from font descriptor")


logging.getLogger("pdfminer.pdffont").addFilter(_worth_saying)

#: The most redirects one fetch follows.
MOST_REDIRECTS = 10
#: Seconds between two requests to one site (:func:`site`).
SITE_PAUSE = 5.0
#: Seconds between two requests to a site to be asked more gently than ``SITE_PAUSE`` allows, by
#: collect's checks: ELEGOO's store, on Shopify, whose bot protection is quick to answer 429. (The 429s
#: collect met came from its OpenSSL 3.0's TLS handshake, not its pace: see collect.yml.)
SLOW_SITES: dict[str, float] = {"elegoo.com": 75.0}
#: The answers that mean "not now": too many requests, or unavailable for the moment.
BUSY = frozenset({429, 503})
#: How many times a busy answer is asked again, and the waits between when the site names none.
RETRIES = (10.0, 30.0)
#: The longest wait a site's Retry-After is taken for.
MOST_WAIT = 60.0

#: The clock and the sleep pacing uses: a test replaces them.
clock: Callable[[], float] = time.monotonic
sleep: Callable[[float], None] = time.sleep
#: When each site was last asked, and the sites still busy after every retry, in this run.
_asked: dict[str, float] = {}
_busy: set[str] = set()
#: Held while a request's turn at its site is taken, so sites checked at once (catalog.datasheets.refresh)
#: never share a turn, even when one filament's pages lead to a site another is checking.
_turns = threading.Lock()
#: Second-level labels under which a country's domains are registered, as "co.uk" or "com.cn": a site
#: there is three labels long.
_SECOND_LEVELS = frozenset({"ac", "co", "com", "edu", "gov", "net", "org"})


def site(host: str) -> str:
    """The domain a host is registered under: "eu.elegoo.com" is "elegoo.com", "www.example.co.uk"
    is "example.co.uk"."""
    labels = host.lower().rstrip(".").split(".")
    long = len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVELS
    return ".".join(labels[-3:] if long else labels[-2:])


#: Domains whose hosts many owners share, such as each S3 bucket's, each Shopify store's or each Wix
#: site's files: a host there is a site of its own (:func:`_scope`).
SHARED = frozenset(
    {"amazonaws.com", "cloudfront.net", "googleapis.com", "shopify.com", "myshopify.com", "filesusr.com"}
    | {"github.io", "githubusercontent.com", "azureedge.net", "windows.net", "r2.dev"}
)


def followable(to: str) -> str | None:
    """Why a redirect to ``to`` is not followed, or ``None`` when it may be: it must be HTTPS, to a
    host with a name or a public address, not this machine's or a private network's."""
    try:
        parts = urlsplit(to)
        host = parts.hostname
    except ValueError:
        return "not an address"
    if parts.scheme != "https":
        return "not HTTPS"
    if not host:
        return "no host"
    return "a private address" if _private(host) else None


def _private(host: str) -> bool:
    """Whether ``host`` is this machine or on a private network: "localhost", a ".local" or
    ".internal" name, or an address that is not a public one."""
    name = host.lower().rstrip(".")
    if name == "localhost" or name.endswith((".localhost", ".local", ".internal")):
        return True
    try:
        return not is_public(ipaddress.ip_address(name))
    except ValueError:
        return False


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(data: bytes) -> str:
    """What pins a sheet, so a later run can tell whether it changed: a PDF's sha256, or a store page's
    specifications' sha256, since the rest of the page changes daily. A page with no specifications
    is pinned by its bytes."""
    text = page_text(data) if is_page(data) else None
    return sha256(data if text is None else text.encode("utf-8"))


def _copy(known: str) -> bytes | None:
    """The cached sheet with this fingerprint, a PDF or a store page, when its bytes still have it.

    A store page's copy is kept by its specifications' fingerprint, so it is the page as it was
    read: what catalog-verify checks a record against. Whether the store has changed the page since
    is collect's to find, when it checks the sheet again (catalog.datasheets.refresh), not each
    pull request's."""
    path = CACHE / f"{known}.pdf"
    if not path.exists():
        return None
    data = path.read_bytes()
    return data if fingerprint(data) == known else None


def cached_copy(known: str) -> bytes | None:
    """The cached sheet with this fingerprint; ``None`` when it is not there, no longer has it, or cannot
    be read, so a caller that reads only the cache passes over it as it would a missing copy."""
    try:
        return _copy(known)
    except OSError:
        return None


def cached(known: str) -> bool:
    """Whether the sheet with this fingerprint is already in the cache."""
    return _copy(known) is not None


def fetch_sheet(url: str, known: str | None = None, *, redirects: bool = True, slow: bool = False) -> bytes | str:
    """A sheet's bytes, from the cache when ``known`` names a sheet there. A string says why not.

    A sheet the maker does not serve is unavailable, and that is a string; so is one that redirects
    to plain HTTP or a private address (:func:`followable`), or more than ``MOST_REDIRECTS`` times, and one larger than
    ``MOST_DOWNLOADED``. A transfer that breaks after the maker answered is not: it raises, so a
    check cannot pass without the sheet it checks. The copy is kept by its fingerprint, taken from
    the bytes as fetched. Without ``redirects``, no redirect is followed: it is unavailable, and
    the string names where it leads. ``slow``, a site in ``SLOW_SITES`` is asked as far apart as it
    says there: collect's checks are, catalog-verify's on GitHub's runners need not be.
    """
    copy = _copy(known) if known else None
    if copy is not None:
        return copy
    at = _asked_at(url)
    ask = _Ask(at, at)
    with client() as http:
        while isinstance(answer := _exchange(http, ask, redirects, slow), _Ask):
            ask = answer
    if isinstance(answer, bytes):
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / f"{fingerprint(answer)}.pdf").write_bytes(answer)
    return answer


@dataclass(frozen=True)
class _Ask:
    """A request to make: where, after how many busy answers and redirects, from the address first given."""

    first: str
    at: str
    tries: int = 0
    hops: int = 0


def _exchange(http: httpx.Client, ask: _Ask, redirects: bool, slow: bool = False) -> bytes | str | _Ask:
    """One request, paced, and what its answer comes to (:func:`_answer`): or why a site is not asked."""
    busy = _busy_site(ask)
    if busy is None:
        _pace(ask.at, slow)
        # Another site's worker may have found where this goes busy while this one waited its turn.
        busy = _busy_site(ask)
    if busy is not None:
        return busy
    try:
        response = http.send(http.build_request("GET", ask.at), stream=True, follow_redirects=False)
    except httpx.HTTPError as error:
        return str(error) or type(error).__name__
    try:
        return _answer(response, ask, redirects)
    finally:
        response.close()


def _answer(response: httpx.Response, ask: _Ask, redirects: bool) -> bytes | str | _Ask:
    """What a response comes to: the sheet's bytes, why it is not to be had, or the next request to make,
    after the wait a busy answer names or at where a redirect leads."""
    if response.status_code in BUSY:
        return _busy_answer(response, ask)
    if response.has_redirect_location:
        return _redirect_answer(response, ask, redirects)
    if not response.is_success:
        return f"HTTP {response.status_code}"
    data = _body(response)
    if data is None:
        return f"larger than {MOST_DOWNLOADED // MIB} MiB; not fetched"
    if _elsewhere(ask) and is_page(data):
        # A file moved to a file host is the maker's own; a page another site serves is not its store page.
        return f"a web page on another site, {_scope(ask.at)}; not read"
    return data


def _busy_answer(response: httpx.Response, ask: _Ask) -> str | _Ask:
    """A "not now": the request again after the wait the site names, or, after every retry, why its
    site is not asked again in this run."""
    if ask.tries == len(RETRIES):
        _busy.add(_busy_key(ask))
        return (
            f"HTTP {response.status_code} after {ask.tries + 1} tries{_busy_detail(response)}; "
            "its site is not asked again this run"
        )
    sleep(_wait(response.headers.get("retry-after"), RETRIES[ask.tries]))
    return replace(ask, tries=ask.tries + 1)


#: The headers a busy answer is described by, so a run's log shows what the site asked for and which
#: of its front ends answered: its wait, a Cloudflare challenge or block, and the request's ids.
BUSY_HEADERS = ("retry-after", "cf-mitigated", "cf-ray", "x-request-id")
# What a busy header's value may be to be kept: a number, an HTTP date, a word or an id, short and on
# one line. It goes to the public log and to sheet_checks.failure, so anything else is named only.
PLAIN_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ,:.-]{0,63}")


def _busy_detail(response: httpx.Response) -> str:
    """The last busy answer's telling headers, as " (retry-after 30, cf-ray 1a2b)"; nothing without any."""
    given = [_header(name, response.headers[name]) for name in BUSY_HEADERS if name in response.headers]
    return f" ({', '.join(given)})" if given else ""


def _header(name: str, value: str) -> str:
    """A busy header as "name value", or "name (unreadable)" when its value is not plain."""
    return f"{name} {value}" if PLAIN_VALUE.fullmatch(value) else f"{name} (unreadable)"


def _redirect_answer(response: httpx.Response, ask: _Ask, redirects: bool) -> str | _Ask:
    """A redirect: the request at where it leads, or why it is not followed."""
    to = _join(ask.at, response.headers["location"])
    if not redirects:
        return f"HTTP {response.status_code}, a redirect to <{to}> not followed"
    refused = followable(to)
    if refused is not None:
        return f"HTTP {response.status_code}, a redirect to <{to}>, {refused}; not followed"
    if ask.hops + 1 > MOST_REDIRECTS:
        return f"more than {MOST_REDIRECTS} redirects; not followed"
    return replace(ask, at=to, hops=ask.hops + 1)


def site_of(url: str) -> str:
    """The site an address is on, or the address itself when it has no host."""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        host = None
    return site(host) if host else url


def _busy_site(ask: _Ask) -> str | None:
    """Why ``ask`` is not made, when where it goes was still busy after every retry in this run."""
    # Where it goes is busy whether its site (or shared domain's host) was found busy when asked
    # directly or the host itself after a redirect, however this request reaches it.
    where = next((key for key in (_scope(ask.at), _host_key(ask.at)) if key in _busy), None)
    return f"{where.removeprefix(_HOST)} was busy earlier in this run; not asked again" if where else None


def _scope(url: str) -> str:
    """Whose an address is: its site, or its host on a domain whose hosts many owners share
    (``SHARED``), where each host is a tenant of its own, as maker.github.io and other.github.io."""
    where = site_of(url)
    if where not in SHARED:
        return where
    try:
        return (urlsplit(url).hostname or url).rstrip(".")
    except ValueError:
        return url


def _elsewhere(ask: _Ask) -> bool:
    """Whether a redirect has led ``ask`` off the site, or shared domain's host, first given."""
    return _scope(ask.at) != _scope(ask.first)


#: What a busy host's key starts with, so it never matches a site's: a busy host example.com off
#: the site first given does not stop www.example.com asked directly.
_HOST = "host "


def _busy_key(ask: _Ask) -> str:
    """What a busy answer to ``ask`` stops asking: its site (or shared domain's host), or only its
    host once a redirect has led off the site first given, so a file host's busy tenant does not stop
    its others, as two makers' sheets on Wix's filesusr.com."""
    return _host_key(ask.at) if _elsewhere(ask) else _scope(ask.at)


def _host_key(url: str) -> str:
    """The busy key of the host ``url`` names, kept apart from sites' keys by ``_HOST``."""
    try:
        return _HOST + (urlsplit(url).hostname or url)
    except ValueError:
        return _HOST + url


def _pace(url: str, slow: bool = False) -> None:
    """Takes ``url``'s site's next turn, its pause (``SITE_PAUSE``, or ``slow``, the site's in
    ``SLOW_SITES``) after the last one taken, and waits for it. Each host on a shared domain
    (``_scope``) takes turns of its own, so one tenant does not hold up another."""
    where = _scope(url)
    with _turns:
        now = clock()
        last = _asked.get(where)
        pause = SLOW_SITES.get(where, SITE_PAUSE) if slow else SITE_PAUSE
        turn = now if last is None else max(now, last + pause)
        _asked[where] = turn
    if turn > now:
        sleep(turn - now)


def _wait(retry_after: str | None, otherwise: float) -> float:
    """How long to wait before asking again: the seconds or the time ``retry_after`` names, at most
    ``MOST_WAIT``, or ``otherwise`` when it names neither."""
    if retry_after is None:
        return otherwise
    try:
        seconds = float(retry_after)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(retry_after)
        except TypeError, ValueError:
            return otherwise
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        seconds = (when - datetime.now(UTC)).total_seconds()
    return min(max(seconds, 0.0), MOST_WAIT)


def _join(at: str, location: str) -> str:
    """Where a redirect's ``location`` leads from ``at``; as it is written when it cannot be read, so
    :func:`followable` refuses it."""
    try:
        return urljoin(at, location)
    except ValueError:
        return location


def _body(response: httpx.Response) -> bytes | None:
    """A response's body, or ``None`` when it is larger than ``MOST_DOWNLOADED``: refused before it is
    read when it says so, and otherwise before a chunk past the budget is kept."""
    try:
        if int(response.headers.get("content-length", "0")) > MOST_DOWNLOADED:
            return None
    except ValueError:
        pass
    body = bytearray()
    for chunk in response.iter_bytes():
        if len(body) + len(chunk) > MOST_DOWNLOADED:
            return None
        body += chunk
    return bytes(body)


def sheet_text(data: bytes) -> str | None:
    """A sheet's text: a PDF's (:func:`text_of`), or a store page's specifications, ``None`` when the page
    has none."""
    return page_text(data) if is_page(data) else text_of(data)


#: A word of two letters: a text layer without one draws its words as pictures.
_WORD = re.compile(r"[^\W\d_]{2}")


def has_words(text: str) -> bool:
    """Whether ``text`` has a word in it, not only numbers, marks or nothing."""
    return _WORD.search(text) is not None


def text_of(data: bytes) -> str:
    """A PDF's text, every page in order: its text layer's, or, when that has no word, as OCR reads
    its pages (catalog.datasheets.ocr).

    The text layer's is in the order the page draws it, as PDF.js reads it, so a table cell the
    sheet wraps stays beside its row. A gap of a point between letters is a space: many sheets draw
    no space characters.
    """
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        text = "\n".join(page.extract_text(x_tolerance=1, use_text_flow=True) or "" for page in pdf.pages)
    return text if has_words(text) else ocr_text(data)


def _over_https(url: str) -> str:
    """``url`` asked over HTTPS when it names plain HTTP, as a redirect is followed only to HTTPS. On
    collect's runner, OFDB's http://fiberthree.com links timed out each run over plain HTTP rather than
    answering the 404 they answer over HTTPS. HTTP's own port, 80, is dropped, so HTTPS's is asked;
    any other port is kept."""
    try:
        parts = urlsplit(url)
        default = parts.port == 80  # however it is written, as ":080"
    except ValueError:
        return url
    if parts.scheme != "http":
        return url
    # A port comes after the last colon, past any IPv6 address's brackets.
    netloc = parts.netloc.rpartition(":")[0] if default else parts.netloc
    return urlunsplit(parts._replace(scheme="https", netloc=netloc))


#: A file Google Drive shows in its viewer, "https://drive.google.com/file/d/<id>/view?usp=sharing".
_DRIVE_VIEW = re.compile(r"^https://drive\.google\.com/file/d/([\w-]+)(?:/(?:view|edit|preview))?/?(?:[?#].*)?$")


def _asked_at(url: str) -> str:
    """Where ``url``'s sheet is asked for: over HTTPS (:func:`_over_https`), and a Google Drive file at
    its download address, since the viewer page AURAPOL links is a web page with no sheet in it."""
    url = _over_https(url)
    drive = _DRIVE_VIEW.match(url)
    return f"https://drive.google.com/uc?export=download&id={drive[1]}" if drive else url
