"""What every test shares."""

import pytest

from catalog.datasheets import pdf


@pytest.fixture(autouse=True)
def unhurried_fetches(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """A fetch's pacing starts afresh in each test, on a clock of its own: each wait is noted and
    moves the clock on, rather than being slept."""
    waits: list[float] = []
    now = [0.0]

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(pdf, "_asked", {})
    monkeypatch.setattr(pdf, "_busy", set())
    monkeypatch.setattr(pdf, "clock", lambda: now[0])
    monkeypatch.setattr(pdf, "sleep", sleep)
    return waits
