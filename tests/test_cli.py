import datetime as dt
import gzip
import hashlib
import json
import shutil
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from catalog.datasheets.record import DatasheetRecord, as_record, reading
from catalog.datasheets.targets import Snapshot
from catalog.gather import main as gather
from catalog.guard import main as guard
from catalog.publish import main as publish
from catalog.scrape import main as scrape
from catalog.storage.dolt import commit, open_catalog, put_record, read_committed
from catalog.verify import main as verify
from catalog.web import client
from tests.helpers import pdf as make_pdf

VERSION = "2026.12.12"
BRAND = "Bambu Lab"
FILAMENT = "bambu-abs"
SHEET_URL = "https://example.test/abs.pdf"
QUOTE = "Melt Index 34.2 g/10 min"


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def sheet() -> bytes:
    # \267 is the bullet in Helvetica's standard PDF encoding.
    lines = (
        "Technical Data Sheet V3.0",
        "ABS",
        r"\267 Recommended Printing Settings",
        "Nozzle Size 0.4 mm",
        r"\267 Properties",
        QUOTE,
    )
    return make_pdf("BT /F1 11 Tf 16 TL 20 170 Td " + " T* ".join(f"({line}) Tj" for line in lines) + " ET")


@pytest.fixture
def sheet_record(sheet: bytes) -> DatasheetRecord:
    read = reading("ABS", "V3.0")
    read["measurements"] = [
        {
            "property": "melt_flow_rate",
            "direction": None,
            "value": 34.2,
            "plus_minus": None,
            "unit": "g/10 min",
            "standard": None,
            "conditioning": None,
            "source_quote": QUOTE,
        }
    ]
    return as_record(read, FILAMENT, BRAND, "ABS", SHEET_URL, hashlib.sha256(sheet).hexdigest(), "2026-12-11")


@pytest.fixture
def catalog_path(workspace: Path, sheet_record: DatasheetRecord) -> Path:
    path = workspace / "catalog.db"
    with closing(open_catalog(str(path))) as db:
        put_record(db, sheet_record)
        commit(db, "Read the ABS sheet")
    return path


@pytest.fixture
def snapshot() -> Snapshot:
    return {
        "brands": [{"id": "bambu", "name": BRAND}],
        "filaments": [
            {"id": FILAMENT, "name": "ABS", "material": "ABS", "brand_id": "bambu", "data_sheet_url": SHEET_URL}
        ],
    }


def serve(monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]) -> None:
    monkeypatch.setattr("catalog.datasheets.pdf.client", lambda: client(httpx.MockTransport(handler)))


@pytest.mark.parametrize("removed", [False, True], ids=["kept", "removed"])
def test_guard_appends_its_report_and_exits_with_the_guard_result(
    catalog_path: Path, removed: bool, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    base = shutil.copyfile(catalog_path, "base.db")
    if removed:
        with closing(open_catalog(str(catalog_path))) as db:
            db.execute("delete from sheet_reads where filament_id = ?", (FILAMENT,))
            commit(db, "Remove the ABS sheet")

    summary = Path("summary.md")
    summary.write_text("# Existing CI notes\n", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["catalog-guard", str(base), str(summary)])
    with pytest.raises(SystemExit) as exited:
        guard()

    assert exited.value.code == int(removed)
    output = capsys.readouterr()
    assert output.err == ""
    assert "Changes since " in output.out
    assert (f"data sheet records removed for {FILAMENT}" if removed else "All guards pass.") in output.out
    assert summary.read_text(encoding="utf-8") == f"# Existing CI notes\n{output.out.rstrip()}\n"


def test_guard_reports_an_unknown_base_commit_on_stderr_without_touching_the_summary(
    catalog_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    base = shutil.copyfile(catalog_path, "base.db")
    with closing(open_catalog(str(base))) as db:
        db.execute("delete from sheet_reads")
        base_commit = commit(db, "A commit not in the catalog being checked")
    assert base_commit is not None

    monkeypatch.setattr("sys.argv", ["catalog-guard", str(base), "summary.md"])
    with pytest.raises(SystemExit) as exited:
        guard()

    assert exited.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert f"the change does not descend from the base's Dolt commit {base_commit}" in output.err
    assert not Path("summary.md").exists()


@pytest.mark.parametrize("version", [VERSION, None], ids=["explicit-version", "utc-default"])
@pytest.mark.usefixtures("catalog_path")
def test_gather_writes_the_committed_records_with_the_requested_or_default_version(
    version: str | None, sheet_record: DatasheetRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = Path("datasheets.json")
    monkeypatch.setattr("sys.argv", ["catalog-gather", str(out), *([version] if version else [])])
    before = dt.datetime.now(dt.UTC).date()
    gather()
    after = dt.datetime.now(dt.UTC).date()

    written = out.read_text(encoding="utf-8")
    data = json.loads(written)
    expected_versions = {version} if version is not None else {day.strftime("%Y.%m.%d") for day in (before, after)}
    assert data["version"] in expected_versions
    assert data["license"] == "MIT"
    assert data["records"] == [sheet_record]
    assert written.endswith("\n")


@pytest.mark.usefixtures("catalog_path")
def test_publish_reports_the_file_count_and_writes_a_versioned_manifest(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = Path("dist/catalog")
    monkeypatch.setattr("sys.argv", ["catalog-publish", str(out), VERSION])
    publish()

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    files = manifest["files"]
    assert manifest["version"] == VERSION
    assert files.keys() == {"catalog.sqlite.gz", "index.jsonl.gz", "context.jsonld"}
    assert files == {name: hashlib.sha256((out / name).read_bytes()).hexdigest() for name in files}
    assert gzip.decompress((out / "catalog.sqlite.gz").read_bytes()).startswith(b"SQLite format 3\x00")
    assert capsys.readouterr().out == "3 files\n"


@pytest.mark.parametrize(("case", "status"), [("matches", 0), ("disagrees", 1), ("changed", 2)])
@pytest.mark.usefixtures("catalog_path")
def test_verify_distinguishes_passing_failed_and_unchecked_values(
    case: str,
    status: int,
    sheet: bytes,
    sheet_record: DatasheetRecord,
    snapshot: Snapshot,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    snapshot["filaments"][0]["mechanical"] = [
        {
            "property": "melt_flow_rate",
            "direction": None,
            "value": 45 if case == "disagrees" else 34.2,
            "unit": "g/10 min",
        }
    ]
    path = Path("all.json")
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    if case != "changed":
        cache = Path(".cache/sheets")
        cache.mkdir(parents=True)
        (cache / f"{sheet_record['sheet']['sha256']}.pdf").write_bytes(sheet)
    requested: list[str] = []

    def maker(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, content=sheet.replace(b"34.2", b"38.2"))

    serve(monkeypatch, maker)
    monkeypatch.setattr("catalog.verify.PAUSE_SECONDS", 0)
    monkeypatch.setattr("sys.argv", ["catalog-verify", str(path)])
    with pytest.raises(SystemExit) as exited:
        verify()

    assert exited.value.code == status
    assert requested == ([SHEET_URL] if case == "changed" else [])
    output = capsys.readouterr().out
    if case == "changed":
        assert "the sheet has changed since it was read; scrape it again" in output
        assert "no value failed, but 1 quotes are unchecked" in output
    elif case == "disagrees":
        assert "ABS: melt_flow_rate: the Open Filament Database gives 45 g/10 min" in output
        assert f"\n    {QUOTE}\n" in output
        assert output.endswith("1 problems\n")
    else:
        assert output == "every published value passed\n"


@pytest.mark.usefixtures("workspace")
def test_scrape_defaults_to_bambu_and_keeps_the_record_when_the_sheet_is_unavailable(
    sheet: bytes, snapshot: Snapshot, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = Path("all.json")
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["catalog-scrape", str(path)])
    # Unavailable however often it is asked.
    replies = iter([httpx.Response(200, content=sheet), *(httpx.Response(503) for _ in range(6))])

    def maker(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == SHEET_URL
        return next(replies)

    serve(monkeypatch, maker)
    scrape()

    with read_committed() as committed:
        first = committed.commit
        assert committed.db.execute("select filament_id, sha256 from sheet_reads").fetchall() == [
            {"filament_id": FILAMENT, "sha256": hashlib.sha256(sheet).hexdigest()}
        ]
    output = capsys.readouterr().out
    assert "Bambu Lab ABS: 1 results" in output
    assert output.endswith(f"committed {first}\n")

    scrape()

    # The failure is an erratum, so it is committed; the record is kept.
    output = capsys.readouterr().out
    assert f"failed: Bambu Lab ABS <{SHEET_URL}>: HTTP 503 after 3 tries" in output
    with read_committed() as committed:
        failed = committed.commit
        assert failed != first
        assert output.endswith(f"committed {failed}\n")
        assert committed.db.execute("select count(*) n from sheet_reads").fetchall() == [{"n": 1}]
        # The catalog lists no filaments here, so the failure is ERRATA.md's alone, not a table row.
        assert committed.db.execute("select failure from sheet_checks").fetchall() == [
            {"failure": "HTTP 503 after 3 tries; its site is not asked again this run"}
        ]
    assert "| `not_fetched` | not fetched: HTTP 503 after 3 tries;" in Path("ERRATA.md").read_text(encoding="utf-8")

    # The same failure again is only a date.
    scrape()
    assert capsys.readouterr().out.endswith("nothing changed\n")
    with read_committed() as committed:
        assert committed.commit == failed


@pytest.mark.usefixtures("workspace")
def test_scrape_rejects_an_unknown_brand_without_creating_a_catalog(
    snapshot: Snapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = Path("all.json")
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["catalog-scrape", str(path), "Unknown Maker"])
    with pytest.raises(SystemExit, match="no reader for Unknown Maker; known: Bambu Lab"):
        scrape()
    assert not Path("catalog.db").exists()
