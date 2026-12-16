"""Where a catalog-verify run's time goes."""

import pytest

from catalog import verify as verifying
from catalog.verify import Timings, _sheet


def test_timings_sum_each_sites_fetches_slowest_first() -> None:
    timings = Timings(cached=3, checking=1.24, pausing=4.0)
    assert timings.fetched("https://www.elegoo.com/a", 60.04) == "fetched https://www.elegoo.com/a in 60.0 s"
    timings.fetched("https://cdn.example.com/b.pdf", 1.0)
    timings.fetched("https://www.elegoo.com/c", 30.0)
    assert timings.summary() == (
        "3 sheets from the cache, 3 fetched (elegoo.com 2 in 90.0 s, example.com 1 in 1.0 s);"
        " reading and checking 1.2 s; pauses 4.0 s"
    )
    assert Timings().summary() == "0 sheets from the cache, 0 fetched; reading and checking 0.0 s; pauses 0.0 s"


def test_a_cached_sheet_is_counted_and_a_fetched_one_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(verifying, "fetch_sheet", lambda url, known: b"%PDF")
    timings = Timings()
    monkeypatch.setattr(verifying, "cached", lambda known: True)
    assert _sheet("ABS", "https://a.example/abs.pdf", "abc", timings) == (False, b"%PDF")
    assert (timings.cached, capsys.readouterr().out) == (1, "")
    monkeypatch.setattr(verifying, "cached", lambda known: False)
    assert _sheet("ABS", "https://a.example/abs.pdf", "abc", timings) == (True, b"%PDF")
    assert capsys.readouterr().out.startswith("ABS: fetched https://a.example/abs.pdf in ")
    assert timings.fetches == {"a.example": 1}
