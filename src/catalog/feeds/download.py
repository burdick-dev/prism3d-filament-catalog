"""Fetching each open source's snapshot, as Prism3D's image build fetched them when it merged them itself.

- The Open Filament Database (MIT): ``all.json``, as its API publishes it.
- OpenPrintTag (MIT): every YAML file under the database repository's ``data/brands``,
  ``data/materials`` and ``data/material-packages`` at ``main``, as ``{brands, materials, packages}``.
- FilamentColors.xyz (CC BY 4.0): every swatch from its API, a page at a time, as ``{swatches}``.

Nothing is changed in them; the merge reads them. Each fetch has a budget, far above what the
sources serve today, so a source gone wrong stops the run instead of filling the disk or running on.
"""

import io
import json
import sys
import tarfile
import time
import zlib
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import httpx
import yaml

from catalog.collation import collation_key
from catalog.web import client

OFDB_URL = "https://api.openfilamentdatabase.org/json/all.json.gz"
OPENPRINTTAG_URL = "https://codeload.github.com/OpenPrintTag/openprinttag-database/tar.gz/refs/heads/main"
FILAMENTCOLORS_URL = "https://filamentcolors.xyz/api/swatch/?page_size=100"

#: The OpenPrintTag folders gathered, and the list each becomes.
FOLDERS = {"brands": "brands", "materials": "materials", "packages": "material-packages"}

MIB = 1024 * 1024
#: The most one download may be. The sources serve about 4 MiB each today.
MOST_DOWNLOADED = 64 * MIB
#: The most the Open Filament Database's all.json may unpack to. It is about 15 MiB today.
MOST_UNPACKED = 512 * MIB
#: The most OpenPrintTag's tarball may hold: its files' bytes, its entries, and one YAML file's
#: bytes. It holds about 14 MiB in 37,000 entries today, none over 1 MiB.
MOST_EXTRACTED = 512 * MIB
MOST_ENTRIES = 500_000
MOST_FILE = 16 * MIB
#: The most FilamentColors.xyz pages one run reads, and how long it may take reading them. It has
#: about 25 pages of 100 today.
MOST_PAGES = 1_000
MOST_SECONDS = 30 * 60
#: How long to wait before each try again of a request that timed out or that the server could not
#: answer just then. FilamentColors.xyz sometimes takes over a minute on one page, then answers.
RETRY_WAITS = (5.0, 15.0, 45.0)
#: The answers that mean "not now" rather than "no".
TRANSIENT = frozenset({429, 500, 502, 503, 504})


class TooLarge(Exception):
    """A source that serves more than its budget allows."""


def _get(http: httpx.Client, url: str, redirects: bool = True, most: int = MOST_DOWNLOADED) -> bytes:
    """The body at ``url``, refused once it is larger than ``most`` bytes.

    A request that times out, cannot connect, or gets a transient answer (``TRANSIENT``) is tried
    again after each of ``RETRY_WAITS``; the last failure is raised.
    """
    for wait in (*RETRY_WAITS, None):
        try:
            return _get_once(http, url, redirects, most)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as error:
            failure: Exception = error
        except httpx.HTTPStatusError as error:
            if error.response.status_code not in TRANSIENT:
                raise
            failure = error
        if wait is None:
            raise failure
        print(f"{url}: {failure!r}; trying again in {wait:g}s", file=sys.stderr)
        time.sleep(wait)
    raise AssertionError("unreachable")


def _get_once(http: httpx.Client, url: str, redirects: bool, most: int) -> bytes:
    with http.stream("GET", url, follow_redirects=redirects) as response:
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_bytes():
            body += chunk
            if len(body) > most:
                raise TooLarge(f"{url} is larger than {most // MIB} MiB")
    return bytes(body)


def _gunzip(data: bytes, most: int = MOST_UNPACKED) -> bytes:
    """``data`` unpacked, refused once it unpacks to more than ``most`` bytes."""
    unpacker = zlib.decompressobj(31)
    out = unpacker.decompress(data, most + 1)
    if len(out) > most or unpacker.unconsumed_tail:
        raise TooLarge(f"a snapshot unpacks to more than {most // MIB} MiB")
    return out


def ofdb(http: httpx.Client | None = None) -> dict[str, Any]:
    """The Open Filament Database snapshot."""
    with http or client() as session:
        data: dict[str, Any] = json.loads(_gunzip(_get(session, OFDB_URL)))
    return data


def openprinttag_from_tarball(data: bytes) -> dict[str, list[Any]]:
    """The OpenPrintTag database in a tarball of its repository, each folder's files in name order."""
    gathered: dict[str, list[Any]] = {name: [] for name in FOLDERS}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        files: list[tuple[str, tuple[str, ...], tarfile.TarInfo]] = []
        entries = 0
        unpacked = 0
        # Each entry is counted as it is read, so a tarball over budget stops before it is all unpacked.
        for member in tar:
            entries += 1
            unpacked += member.size
            if entries > MOST_ENTRIES:
                raise TooLarge(f"the OpenPrintTag tarball has more than {MOST_ENTRIES} entries")
            if unpacked > MOST_EXTRACTED:
                raise TooLarge(f"the OpenPrintTag tarball holds more than {MOST_EXTRACTED // MIB} MiB")
            if member.isfile() and member.size > MOST_FILE:
                raise TooLarge(f"{member.name} in the OpenPrintTag tarball is larger than {MOST_FILE // MIB} MiB")
            parts = PurePosixPath(member.name).parts
            # The first part is the repository's own folder, such as openprinttag-database-main.
            if not member.isfile() or len(parts) < 4 or parts[1] != "data" or not member.name.endswith(".yaml"):
                continue
            for name, folder in FOLDERS.items():
                if parts[2] == folder:
                    files.append((name, parts[3:], member))
        # In each folder's order as a person's locale sorts its names, as Prism3D's build read them.
        files.sort(key=lambda file: (file[0], [collation_key(part) for part in file[1]]))
        for name, _, member in files:
            extracted = tar.extractfile(member)
            if extracted is not None:
                gathered[name].append(yaml.load(extracted.read(), Loader=yaml.CSafeLoader))
    return gathered


def openprinttag(http: httpx.Client | None = None) -> dict[str, list[Any]]:
    """The OpenPrintTag database at ``main``."""
    with http or client() as session:
        return openprinttag_from_tarball(_get(session, OPENPRINTTAG_URL))


def filamentcolors(http: httpx.Client | None = None, first: str = FILAMENTCOLORS_URL) -> dict[str, list[Any]]:
    """Every FilamentColors.xyz swatch, following the API's pages from ``first``.

    A next page on any site but ``first``'s, or one already read, stops the run: the answers choose
    the next address, and the run asks only the swatch API. So does a run past ``MOST_PAGES`` pages
    or ``MOST_SECONDS``.
    """
    origin = urlsplit(first)[:2]
    swatches: list[Any] = []
    seen: set[str] = set()
    started = time.monotonic()
    with http or client() as session:
        url: str | None = first
        while url:
            if len(seen) >= MOST_PAGES:
                raise TooLarge(f"FilamentColors.xyz has more than {MOST_PAGES} pages")
            if time.monotonic() - started > MOST_SECONDS:
                raise TooLarge(f"reading FilamentColors.xyz took more than {MOST_SECONDS // 60} minutes")
            if urlsplit(url)[:2] != origin:
                raise ValueError(f"{url} is not on {origin[1]}; the run reads only it")
            if url in seen:
                raise ValueError(f"{url} was already read; the pages loop")
            seen.add(url)
            # A redirect could lead anywhere, so one stops the run instead.
            page = json.loads(_get(session, url, redirects=False))
            swatches.extend(page["results"])
            url = page.get("next")
    return {"swatches": swatches}
