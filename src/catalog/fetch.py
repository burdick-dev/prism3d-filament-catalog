"""Fetching each open source's snapshot, as Prism3D's image build fetched them when it merged them itself.

- The Open Filament Database (MIT): ``all.json``, as its API publishes it.
- OpenPrintTag (MIT): every YAML file under the database repository's ``data/brands``,
  ``data/materials`` and ``data/material-packages`` at ``main``, as ``{brands, materials, packages}``.
- FilamentColors.xyz (CC BY 4.0): every swatch from its API, a page at a time, as ``{swatches}``.

Nothing is changed in them; the merge reads them.
"""

import gzip
import io
import json
import tarfile
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import httpx
import yaml

from catalog.sheets import client
from catalog.targets import collation_key

OFDB_URL = "https://api.openfilamentdatabase.org/json/all.json.gz"
OPENPRINTTAG_URL = "https://codeload.github.com/OpenPrintTag/openprinttag-database/tar.gz/refs/heads/main"
FILAMENTCOLORS_URL = "https://filamentcolors.xyz/api/swatch/?page_size=100"

#: The OpenPrintTag folders gathered, and the list each becomes.
FOLDERS = {"brands": "brands", "materials": "materials", "packages": "material-packages"}


def _get(http: httpx.Client, url: str, redirects: bool = True) -> bytes:
    response = http.get(url, follow_redirects=redirects)
    response.raise_for_status()
    return response.content


def ofdb(http: httpx.Client | None = None) -> dict[str, Any]:
    """The Open Filament Database snapshot."""
    with http or client() as session:
        data: dict[str, Any] = json.loads(gzip.decompress(_get(session, OFDB_URL)))
    return data


def openprinttag_from_tarball(data: bytes) -> dict[str, list[Any]]:
    """The OpenPrintTag database in a tarball of its repository, each folder's files in name order."""
    gathered: dict[str, list[Any]] = {name: [] for name in FOLDERS}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        files: list[tuple[str, tuple[str, ...], tarfile.TarInfo]] = []
        for member in tar.getmembers():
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
    the next address, and the run asks only the swatch API.
    """
    origin = urlsplit(first)[:2]
    swatches: list[Any] = []
    seen: set[str] = set()
    with http or client() as session:
        url: str | None = first
        while url:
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
