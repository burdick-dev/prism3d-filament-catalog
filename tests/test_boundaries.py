"""The package's areas depend on each other one way only, so a new maker's reader, a new source or a
change to storage stays in its own area.

- ``datasheets``: PDF extraction, makers' readers, shared row reading and the checks. A reader
  imports no other maker's reader.
- ``feeds``: downloading the open sources and checking their shapes.
- ``merge``: matching, precedence, stable ids and aliases. It reads the feeds' typed records and the
  data sheet record, and imports neither an HTTP client nor SQLite.
- ``storage``: the DoltLite catalog. It writes the merge's result.
- ``export``: the published files, read from storage.
- The shared modules at the root (``sources``, ``web``, ``collation``, ``jsontext``) import no area.
"""

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import catalog

PACKAGE = Path(catalog.__file__).parent

#: What each area may import from the package, as module names or their prefixes.
ALLOWED = {
    "catalog.datasheets": ("catalog.datasheets", "catalog.web", "catalog.collation"),
    "catalog.feeds": ("catalog.feeds", "catalog.sources", "catalog.web", "catalog.collation"),
    "catalog.merge": (
        "catalog.merge",
        "catalog.sources",
        "catalog.datasheets.record",
        "catalog.feeds.ofdb",
        "catalog.feeds.openprinttag",
        "catalog.feeds.filamentcolors",
        "catalog.feeds.shape",
    ),
    "catalog.storage": (
        "catalog.storage",
        "catalog.merge",
        "catalog.sources",
        "catalog.datasheets.record",
        "catalog.collation",
        "catalog.jsontext",
    ),
    "catalog.export": ("catalog.export", "catalog.storage", "catalog.sources", "catalog.jsontext"),
    "catalog.sources": (),
    "catalog.web": (),
    "catalog.collation": (),
    "catalog.jsontext": (),
}


def _module(path: Path) -> str:
    parts = path.relative_to(PACKAGE.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imports(path: Path) -> set[str]:
    """The package's modules ``path`` imports, as written, relative imports resolved against its package."""
    module = _module(path)
    package = module if path.stem == "__init__" else module.rpartition(".")[0]
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # ``from . import x`` in catalog.merge.build names catalog.merge.x; each further dot goes up one.
                base = ".".join(package.split(".")[: len(package.split(".")) - node.level + 1])
                source = f"{base}.{node.module}" if node.module else base
            else:
                source = node.module or ""
            # ``from catalog.merge import matching`` imports the module catalog.merge.matching.
            found.update(f"{source}.{alias.name}" for alias in node.names)
            found.add(source)
    return {name for name in found if name == "catalog" or name.startswith("catalog.")}


def _within(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == prefix or name.startswith(f"{prefix}.") for prefix in prefixes)


MODULES = sorted(PACKAGE.rglob("*.py"))


@pytest.mark.parametrize("path", MODULES, ids=_module)
def test_each_area_imports_only_what_it_depends_on(path: Path) -> None:
    module = _module(path)
    area = next((area for area in ALLOWED if _within(module, (area,))), None)
    if area is None:
        # The commands at the root put the areas together.
        return
    allowed = ALLOWED[area]
    # ``from catalog.merge import matching`` also names catalog.merge itself, the package: allowed when
    # one of its modules is.
    wrong = sorted(
        name
        for name in _imports(path)
        if not _within(name, allowed) and not any(prefix.startswith(f"{name}.") for prefix in allowed)
    )
    assert not wrong, f"{module} imports {', '.join(wrong)}"


READERS = sorted((PACKAGE / "datasheets" / "readers").glob("[!_]*.py"))


@pytest.mark.parametrize("path", READERS, ids=lambda path: path.stem)
def test_a_reader_imports_no_other_makers_reader(path: Path) -> None:
    maker = path.stem.split("_")[0]
    readers = {
        name
        for name in _imports(path)
        if name.startswith("catalog.datasheets.readers.") and name != "catalog.datasheets.readers"
    }
    # catalog.datasheets.readers.<module>, and what is imported from it; a module's maker is its name's
    # first word, so bambu_tds is Bambu's.
    others = sorted(name for name in readers if name.split(".")[3].split("_")[0] != maker)
    assert not others, f"the {maker} reader imports {', '.join(others)}"


def test_the_merge_loads_no_http_client_or_database() -> None:
    """Importing every merge module, in a fresh interpreter, loads no HTTP client, SQLite, DoltLite,
    PDF reader, or storage module."""
    merge = sorted(_module(path) for path in (PACKAGE / "merge").glob("*.py"))
    script = (
        "import importlib, json, sys\n"
        f"for name in {merge!r}: importlib.import_module(name)\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    env = {key: value for key, value in os.environ.items() if key not in ("DYLD_INSERT_LIBRARIES", "LD_PRELOAD")}
    out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, check=True)
    loaded = set(json.loads(out.stdout))
    forbidden = ("httpx", "sqlite3", "_sqlite3", "doltlite", "pdfplumber", "catalog.storage", "catalog.web")
    assert not sorted(name for name in loaded if _within(name, forbidden))
    assert "catalog.feeds.download" not in loaded
