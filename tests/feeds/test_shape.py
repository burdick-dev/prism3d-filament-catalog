"""Each open source's snapshot is checked at the edge: a record that is not its source's shape stops
the run with an error naming the source and where the record is, before the merge reads it."""

import json
from typing import Any

import pytest

from catalog.feeds import ofdb, openprinttag
from catalog.feeds.shape import FeedError, check
from tests.helpers import FIXTURES


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / "catalog" / f"{name}.json").read_text(encoding="utf-8"))


def test_a_snapshot_of_the_right_shape_is_itself() -> None:
    snapshot = fixture("ofdb")
    assert ofdb.decode(snapshot) is snapshot


def test_openprinttag_keeps_its_filaments_and_leaves_its_resins_out() -> None:
    snapshot = fixture("openprinttag")
    decoded = openprinttag.decode(snapshot)
    assert decoded == {**snapshot, "materials": [m for m in snapshot["materials"] if m["class"] == "FFF"]}
    assert len(decoded.get("materials") or []) == len(snapshot["materials"]) - 1


def test_a_record_the_catalog_leaves_out_cannot_stop_a_run() -> None:
    # A resin is never read, so what it lacks does not matter.
    tags = fixture("openprinttag")
    tags["materials"].append({"class": "SLA", "name": 7})
    assert openprinttag.decode(tags) == openprinttag.decode(fixture("openprinttag"))


@pytest.mark.parametrize("feed", [ofdb, openprinttag], ids=lambda feed: feed.__name__)
def test_an_empty_snapshot_has_the_right_shape(feed: Any) -> None:
    # A snapshot given as a file is used whatever it holds; the collect run's own checks refuse it.
    assert feed.decode({}) == {}


def test_a_field_of_the_wrong_type_names_its_source_and_record() -> None:
    snapshot = fixture("ofdb")
    snapshot["filaments"][1]["min_print_temperature"] = "hot"
    filament = snapshot["filaments"][1]["id"]
    with pytest.raises(FeedError) as raised:
        ofdb.decode(snapshot)
    assert str(raised.value) == (
        f"Open Filament Database: filaments[1] (id {filament!r}).min_print_temperature is 'hot', not a number"
    )


def test_a_missing_field_the_merge_needs_is_refused() -> None:
    snapshot = fixture("openprinttag")
    del snapshot["materials"][0]["slug"]
    with pytest.raises(FeedError, match=r"^OpenPrintTag: materials\[0\] has no slug$"):
        openprinttag.decode(snapshot)


def test_true_is_not_a_number() -> None:
    snapshot = fixture("openprinttag")
    snapshot["materials"][0]["properties"] = {"density": True}
    with pytest.raises(
        FeedError, match=r"^OpenPrintTag: materials\[0\] \(slug '[^']+'\)\.properties\.density is true, not a number$"
    ):
        openprinttag.decode(snapshot)


def test_a_snapshot_that_is_not_an_object_is_refused() -> None:
    with pytest.raises(FeedError, match=r"^Open Filament Database: the snapshot is a list, not an object$"):
        ofdb.decode([])


def test_a_list_of_records_that_is_not_a_list_is_refused() -> None:
    with pytest.raises(FeedError, match=r"^OpenPrintTag: packages is 'none', not a list$"):
        openprinttag.decode({"packages": "none"})


def test_a_null_record_id_is_refused_even_when_optional_fields_accept_null() -> None:
    snapshot = {"variants": [{"id": "acme-pla-red", "name": None}, {"id": None}]}
    with pytest.raises(FeedError, match=r"^Open Filament Database: variants\[1\]\.id is null, not text$"):
        ofdb.decode(snapshot)


@pytest.mark.parametrize(
    ("traits", "detail"),
    [
        pytest.param(["silk"], " is a list, not an object", id="not-a-map"),
        pytest.param({1: True}, " has the key 1, not text", id="non-text-key"),
        pytest.param({"silk": {"enabled": True}}, ".silk is an object, not true or false", id="non-boolean-value"),
    ],
)
def test_variant_traits_must_map_names_to_booleans(traits: object, detail: str) -> None:
    with pytest.raises(FeedError) as raised:
        ofdb.decode({"variants": [{"id": "acme-pla-red", "traits": traits}]})
    assert str(raised.value) == f"Open Filament Database: variants[0] (id 'acme-pla-red').traits{detail}"


def test_fields_the_catalog_does_not_read_are_let_through() -> None:
    snapshot = fixture("ofdb")
    snapshot["filaments"][0]["slicer_settings"] = {"anything": ["at", 1, None]}
    snapshot["unknown"] = 3
    assert ofdb.decode(snapshot) is snapshot


def test_a_code_may_be_text_or_a_whole_number() -> None:
    # YAML reads a GTIN without quotes as a number.
    material = {"slug": "acme-pla-red", "brand": {"slug": "acme"}, "class": "FFF"}

    def sold(gtin: object) -> object:
        return {"materials": [material], "packages": [{"material": {"slug": "acme-pla-red"}, "gtin": gtin}]}

    assert openprinttag.decode(sold(4012345678901))
    assert openprinttag.decode(sold("4012345678901"))
    with pytest.raises(FeedError, match=r"packages\[0\]\.gtin is 1\.5, not text, a whole number or null$"):
        openprinttag.decode(sold(1.5))


def test_a_resins_packages_are_left_out_unchecked() -> None:
    tags = fixture("openprinttag")
    resin = next(material for material in tags["materials"] if material["class"] != "FFF")
    tags["packages"].append({"material": {"slug": resin["slug"]}, "filament_diameter": "n/a"})
    assert openprinttag.decode(tags) == openprinttag.decode(fixture("openprinttag"))
    # A package of a filament is checked.
    tags["packages"].append({"material": {"slug": tags["materials"][0]["slug"]}, "filament_diameter": "n/a"})
    with pytest.raises(FeedError, match=r"filament_diameter is 'n/a', not a number$"):
        openprinttag.decode(tags)


def test_a_key_yaml_reads_as_a_number_is_let_through() -> None:
    tags = fixture("openprinttag")
    tags["materials"].append({"class": "SLA", 1: "ignored"})
    tags["materials"][0][2] = "ignored"
    assert openprinttag.decode(tags)


def test_what_decides_a_records_scope_is_checked() -> None:
    # A change of type there would otherwise leave colors out without a word.
    tags = fixture("openprinttag")
    tags["materials"][0]["class"] = 1
    with pytest.raises(FeedError, match=r"materials\[0\] \(slug '[^']+'\)\.class is 1, not text$"):
        openprinttag.decode(tags)


def test_a_value_of_no_particular_kind_is_let_through() -> None:
    value: object = {"anything": [1, None]}
    assert check("ofdb", value, Any) is value
    assert check("ofdb", value, object) is value


def test_a_value_that_is_not_null_is_refused_as_null() -> None:
    with pytest.raises(FeedError, match=r"^Open Filament Database: here is 3, not null$"):
        check("ofdb", 3, type(None), "here")


def test_a_kind_a_snapshot_is_not_checked_against_is_a_mistake_in_the_code() -> None:
    with pytest.raises(TypeError, match="is not a kind a snapshot is checked against"):
        check("ofdb", 3, tuple[int, int])
