"""catalog-triage: which errata ask for something, what they are grouped under, and the report."""

import sys
from pathlib import Path

import pytest

from catalog import triage, triage_issues
from catalog.datasheets import refresh, rows
from catalog.datasheets.readers import READERS, novtau
from catalog.datasheets.record import HeldBack
from catalog.storage.dolt import commit, open_catalog, read_committed
from tests.test_sheets import PLA_BASIC, pla_basic, with_record

OLD = "not one result: a value without its unit, or cells the sheet runs together"


@pytest.mark.parametrize(
    ("kind", "reason", "key"),
    [
        ("not_fetched", "not fetched: HTTP 404", "link/not-fetched"),
        ("not_read", "not read: ValueError", "reader/not-read"),
        ("sheet_held_back", 'the sheet is for "PLA"; held back', "link/wrong-sheet"),
        ("sheet_held_back", "the page lists no specifications; held back", "link/not-a-sheet"),
        ("sheet_held_back", "not a template this reader knows; held back", "reader/template"),
        ("sheet_held_back", "no text, in its text layer or as OCR reads it; held back", None),
        ("sheet_held_back", 'reviewed: not a sheet for "Translucent PETG"; held back', None),
        ("failed_check", "0 is outside 1 to 1000", "value/suspect"),
        ("failed_check", "elongation_at_break should be in %, not MPa", "value/suspect"),
        # The sheet's own unit, of another measure than the catalog's.
        ("failed_check", "izod_impact_strength_notched should be in kJ/m2, not J/m", None),
        (
            "failed_check",
            "the quote does not say X-Y; izod_impact_strength_notched should be in kJ/m2, not J/m",
            "value/suspect",
        ),
        ("doubted", "its reader doubts the sheet's word that they were printed", "value/suspect"),
        ("excluded_by_rule", rows.SEVERAL_NUMBERS, "reader/several-numbers"),
        ("excluded_by_rule", novtau.NOT_READ, "reader/both-directions"),
        ("excluded_by_rule", rows.NO_LOAD, None),
        ("excluded_by_rule", "repeated: the sheet's first result for it is kept", None),
    ],
)
def test_what_an_erratum_asks_for(kind: str, reason: str, key: str | None) -> None:
    cause = triage.cause_of(kind, reason)
    assert (None if cause is None else f"{cause.action}/{cause.slug}") == key


def test_a_unit_is_reader_work_only_when_it_converts() -> None:
    assert triage.cause_of("excluded_by_rule", rows.UNREAD_UNIT, "Tensile strength 7000 psi") == triage.CONVERTIBLE
    assert triage.cause_of("excluded_by_rule", rows.UNREAD_UNIT, "Izod notched 60 J/m") is None


def test_a_reason_from_before_causes_were_kept_is_found_from_its_quote() -> None:
    def reason(quote: str) -> str:
        return triage.reason_of({"kind": "excluded_by_rule", "reason": OLD, "quote": quote})

    assert reason("Melt Flow Index | GB/T 3682 | 16 (220°C/10KG)") == rows.NO_UNIT
    assert reason("Tensile strength | ISO 527 | 34 MPa") == triage.NOT_KNOWN


def test_a_kept_records_day_is_no_part_of_the_reason() -> None:
    reason = "not fetched: HTTP 404; the values read from https://example.test/a.pdf on 2026-11-01 are kept"
    assert triage.reason_of({"kind": "not_fetched", "reason": reason, "quote": None}) == "not fetched: HTTP 404"


def held(quote: str, reason: str, kind: str = "excluded_by_rule") -> HeldBack:
    return {
        "property": "tensile_strength",
        "direction": None,
        "value": None,
        "plus_minus": None,
        "unit": None,
        "source_quote": quote,
        "reason": reason,
        "kind": kind,  # type: ignore[typeddict-item]
    }


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """A catalog whose one sheet holds back 30 rows of one cause, 1 of another, a suspect value and a
    repeated row."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(refresh, "READERS", {"Bambu Lab": READERS["Bambu Lab"]})
    path = str(tmp_path / "catalog.db")
    record = pla_basic("a" * 64, 1.24)
    record["held_back"] = [
        *(held(f"Tensile strength | {n}", rows.NO_UNIT) for n in range(30)),
        held("Tensile strength 3 4 MPa", rows.SPLIT_NUMBER),
        held("Tensile strength 9000 MPa", "9000 MPa is outside 1 to 400", "failed_check"),
        held("Tensile strength 34 MPa", "repeated: the sheet's first result for it is kept"),
        held("Tensile strength 35 MPa", OLD),
    ]
    with_record(path, record)
    return path


def test_the_report_lists_what_to_act_on_and_counts_the_rest(
    path: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["catalog-triage", "--catalog", path])
    triage.main()
    text = capsys.readouterr().out
    assert "2 findings.\n\n## Check a link (0)" in text
    assert "<summary>Bambu Lab: rows with no unit found (30)</summary>" in text
    # Why, once for a finding whose items share it.
    assert text.count(f"Why: {rows.NO_UNIT}") == 1
    assert "- and 5 more" in text
    assert f"- [ ] PLA Basic: `Tensile strength 9000 MPa` <{PLA_BASIC[1]}>" in text
    assert "- Bambu Lab: numbers have a gap in them (1)" in text
    assert "## Held back on purpose (1)" in text
    assert "## Cause not known yet (1)" in text
    assert f"| {triage.NOT_KNOWN} |" not in text

    monkeypatch.setattr(sys, "argv", ["catalog-triage", "--catalog", path, "--out", "report.md"])
    triage.main()
    assert Path("report.md").read_text(encoding="utf-8") == text


def test_a_findings_key_stays_when_its_items_and_its_brands_name_change(path: str) -> None:
    def keys() -> list[str]:
        with read_committed(path) as committed:
            return [finding.key for finding in triage.triage(committed.db)[0]]

    before = keys()
    assert len(set(before)) == 3
    db = open_catalog(path)
    db.execute("delete from errata where quote = 'Tensile strength | 0'")
    db.execute("update brands set name = 'Bambu'")
    commit(db, "An item gone and the brand renamed")
    db.close()
    assert keys() == before


def test_filaments_that_share_a_sheet_are_one_item() -> None:
    finding = triage.Finding("b", "B", triage.SUSPECT)
    for quote, reason in [("a", "x"), ("b", "y")]:
        finding.items[("u", reason, quote)] = triage.Item("https://example.test", reason, quote, ["One", "Two"])
    # Items held back for reasons of their own each say why.
    assert triage.body(list(finding.items.values())) == [
        "- [ ] One, Two: `a` (x) <https://example.test>",
        "- [ ] One, Two: `b` (y) <https://example.test>",
    ]


def test_a_sheets_words_mention_no_one() -> None:
    item = triage.Item("https://example.test", 'the sheet is for "PLA @home #1"', "HDT @0.45 `MPa`", ["PLA"])
    assert triage.line(item) == (
        'PLA: `` HDT @0.45 `MPa` `` (the sheet is for "PLA @<!-- -->home #<!-- -->1") <https://example.test>'
    )
    assert len(triage.line(triage.Item("u", "r", "x" * 2000, ["PLA"]))) < 400


def test_an_item_is_the_same_when_its_sheet_is_uploaded_again() -> None:
    def item(url: str) -> str:
        return triage.Item(url, "r", "q").id

    assert item("https://example.test/a.pdf?v=1747") == item("https://example.test/a.pdf?v=1845")
    assert item("https://example.test/a.pdf?id=1") != item("https://example.test/a.pdf?id=2")


def test_issues_are_kept_only_when_asked_and_the_report_says_what_was_done(
    path: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = []

    def gh(method: str, path: str, _: object) -> list[object]:
        asked.append((method, path))
        return []

    monkeypatch.setattr(triage_issues.keep, "__defaults__", (False, gh, None))
    monkeypatch.setattr(sys, "argv", ["catalog-triage", "--catalog", path])
    triage.main()
    assert not asked
    monkeypatch.setattr(sys, "argv", ["catalog-triage", "--catalog", path, "--issues", "o/r", "--dry-run"])
    triage.main()
    assert [method for method, _ in asked] == ["GET"]
    assert "- opened Review a suspect value: Bambu Lab: values fail a check" in capsys.readouterr().out
