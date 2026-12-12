"""Fetching a sheet and reading its text.

A fetched sheet is kept under .cache/sheets by its sha256, so checking the published records again
does not fetch what is already here.
"""

import hashlib
import io
from pathlib import Path

import httpx
import pdfplumber

USER_AGENT = "prism3d-filament-catalog (+https://github.com/burdick-dev/prism3d-filament-catalog)"
CACHE = Path(".cache/sheets")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def cached(known: str) -> bool:
    """Whether the sheet with this sha256 is already in the cache."""
    return (CACHE / f"{known}.pdf").exists()


def client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(headers={"user-agent": USER_AGENT}, follow_redirects=True, timeout=60, transport=transport)


def fetch_sheet(url: str, known: str | None = None) -> bytes | str:
    """A sheet's bytes, from the cache when ``known`` names a copy there. A string says why not.

    A sheet the maker does not serve is unavailable, and that is a string. A transfer that breaks
    after the maker answered is not: it raises, so a check cannot pass without the sheet it checks.
    The copy is kept by the sha256 of its bytes, taken before anything reads them.
    """
    if known and cached(known):
        return (CACHE / f"{known}.pdf").read_bytes()
    with client() as http:
        try:
            response = http.send(http.build_request("GET", url), stream=True)
        except httpx.HTTPError as error:
            return str(error) or type(error).__name__
        try:
            if not response.is_success:
                return f"HTTP {response.status_code}"
            data = response.read()
        finally:
            response.close()
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{sha256(data)}.pdf").write_bytes(data)
    return data


def text_of(data: bytes) -> str:
    """A PDF's text, every page in order.

    The text is in the order the page draws it, as PDF.js reads it, so a table cell the sheet wraps
    stays beside its row. A gap of a point between letters is a space: many sheets draw no space
    characters.
    """
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(page.extract_text(x_tolerance=1, use_text_flow=True) or "" for page in pdf.pages)
