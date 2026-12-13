"""Fetching a sheet and reading its text.

A sheet is a PDF, or a maker's store page read as one (catalog.datasheets.page). A fetched sheet is
kept under .cache/sheets by its fingerprint, so checking the published records again does not fetch
what is already here.
"""

import hashlib
import io
from pathlib import Path

import httpx
import pdfplumber

from catalog.datasheets.page import is_page, page_text
from catalog.web import client

CACHE = Path(".cache/sheets")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(data: bytes) -> str:
    """What pins a sheet, so a later run can tell whether it changed: a PDF's sha256, or a store page's
    specifications' sha256, since the rest of the page changes daily. A page with no specifications
    is pinned by its bytes."""
    text = page_text(data) if is_page(data) else None
    return sha256(data if text is None else text.encode("utf-8"))


def _copy(known: str) -> bytes | None:
    """The cached PDF with this fingerprint. A store page is never taken from the cache: its copy
    holds the specifications it had, and only fetching it again shows whether they changed."""
    path = CACHE / f"{known}.pdf"
    if not path.exists():
        return None
    data = path.read_bytes()
    return None if is_page(data) else data


def cached(known: str) -> bool:
    """Whether the sheet with this fingerprint is a PDF already in the cache."""
    return _copy(known) is not None


def fetch_sheet(url: str, known: str | None = None, *, redirects: bool = True) -> bytes | str:
    """A sheet's bytes, from the cache when ``known`` names a PDF there; a store page is always
    fetched again. A string says why not.

    A sheet the maker does not serve is unavailable, and that is a string. A transfer that breaks
    after the maker answered is not: it raises, so a check cannot pass without the sheet it checks.
    The copy is kept by its fingerprint, taken from the bytes as fetched. Without ``redirects``, a
    redirect is not followed: it is unavailable, and the string names where it leads.
    """
    copy = _copy(known) if known else None
    if copy is not None:
        return copy
    with client() as http:
        try:
            response = http.send(http.build_request("GET", url), stream=True, follow_redirects=redirects)
        except httpx.HTTPError as error:
            return str(error) or type(error).__name__
        try:
            if response.is_redirect and not redirects and "location" in response.headers:
                return f"HTTP {response.status_code}, a redirect to <{response.headers['location']}> not followed"
            if not response.is_success:
                return f"HTTP {response.status_code}"
            data = response.read()
        finally:
            response.close()
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{fingerprint(data)}.pdf").write_bytes(data)
    return data


def sheet_text(data: bytes) -> str | None:
    """A sheet's text: a PDF's (:func:`text_of`), or a store page's specifications, ``None`` when the page
    has none."""
    return page_text(data) if is_page(data) else text_of(data)


def text_of(data: bytes) -> str:
    """A PDF's text, every page in order.

    The text is in the order the page draws it, as PDF.js reads it, so a table cell the sheet wraps
    stays beside its row. A gap of a point between letters is a space: many sheets draw no space
    characters.
    """
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(page.extract_text(x_tolerance=1, use_text_flow=True) or "" for page in pdf.pages)
