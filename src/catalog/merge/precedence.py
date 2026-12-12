"""Which source each value of the merged catalog came from, and which wins when more than one has it
(ADR 0016): the first in catalog.sources.ORDER, a maker's own data sheet over every open source.
"""

from typing import TypeVar

from catalog.sources import rank

T = TypeVar("T")


class Sources(dict[str, str]):
    """Which source each value came from, by the value's field name. A value no source has is not listed."""

    def fill(self, field: str, value: T | None, offered: T | None, source: str) -> T | None:
        """``offered`` when ``value`` has nothing yet, recording where it came from; else ``value``."""
        if value is None and offered is not None:
            self[field] = source
            return offered
        return value

    def claim(self, field: str, value: T | None, offered: T | None, source: str) -> T | None:
        """``offered`` whatever ``value`` holds, recording where it came from. For the source that wins
        every value it has: a maker's own data sheet."""
        if offered is not None:
            self[field] = source
            return offered
        return value

    def prefer(self, field: str, value: T | None, offered: T | None, source: str) -> T | None:
        """``offered`` when ``value`` has nothing yet or came from a source that wins less often. For
        values gathered in no particular source order, such as a filament's sizes across its colors."""
        known = self.get(field)
        better = value is None or (known is not None and rank(source) < rank(known))
        if better and offered is not None:
            self[field] = source
            return offered
        return value

    def fill_list(self, field: str, value: list[T], offered: list[T], source: str) -> list[T]:
        """``offered`` when ``value`` is empty, recording where it came from."""
        if not value and offered:
            self[field] = source
            return offered
        return value
