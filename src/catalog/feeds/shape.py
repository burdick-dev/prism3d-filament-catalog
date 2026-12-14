"""Checking a snapshot against the typed records that describe it, at the edge, before the merge
reads it.

A source's records are TypedDicts: a key without ``NotRequired`` must be there, every key given must
hold its type, and keys the catalog does not read are let through, so a new field in a source changes
nothing. ``float`` is any number, ``int`` a whole one, and neither is ``true`` or ``false``. A record
that does not fit stops the run with a :class:`FeedError` naming its source and where it is. Records
the catalog leaves out by a rule of its own (a resin and its packages) are left out here
unchecked (:func:`check_each`), so they cannot stop a run either.
"""

import functools
import types
from collections.abc import Callable
from typing import Any, Union, cast, get_args, get_origin, get_type_hints, is_typeddict

from catalog.sources import SOURCES


class FeedError(ValueError):
    """A snapshot that is not the shape its source publishes."""

    def __init__(self, source: str, where: str, problem: str) -> None:
        super().__init__(f"{SOURCES[source].name}: {where or 'the snapshot'} {problem}")
        self.source = source
        self.where = where
        self.problem = problem


def check[T](source: str, value: object, kind: type[T], where: str = "") -> T:
    """``value`` as ``kind``, once it is checked to be one; else a :class:`FeedError` for ``source``."""
    _check(source, value, kind, where)
    return cast(T, value)


def check_each[S, T](source: str, items: list[S], kind: type[T], where: str, wanted: Callable[[S], bool]) -> list[T]:
    """The items ``wanted`` keeps, each checked to be a ``kind``. The others are left out unchecked: a
    record the catalog does not read, such as a resin, cannot stop a run. ``items`` are already checked
    for what ``wanted`` reads."""
    return [check(source, item, kind, _item(where, at, item)) for at, item in enumerate(items) if wanted(item)]


@functools.cache
def _fields(kind: type) -> tuple[dict[str, Any], frozenset[str]]:
    hints = get_type_hints(kind)
    required = frozenset(cast(frozenset[str], getattr(kind, "__required_keys__", frozenset())))
    return hints, required


def _describe(kind: Any) -> str:
    if kind is float:
        return "a number"
    if kind is int:
        return "a whole number"
    if kind is str:
        return "text"
    if kind is bool:
        return "true or false"
    if kind is type(None):
        return "null"
    if is_typeddict(kind):
        return "an object"
    origin = get_origin(kind)
    if origin is list:
        return "a list"
    if origin is dict:
        return "an object"
    if origin in (Union, types.UnionType):
        named = [_describe(arg) for arg in get_args(kind)]
        return f"{', '.join(named[:-1])} or {named[-1]}"
    return str(kind)


def _shown(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, dict):
        return "an object"
    if isinstance(value, list):
        return "a list"
    text = repr(value)
    return text if len(text) <= 40 else f"{text[:37]}..."


def _item(where: str, at: int | str, value: object) -> str:
    """Where a list's item or an object's value is, with the record's own id when it has one."""
    place = f"{where}[{at}]" if isinstance(at, int) else f"{where}.{at}" if where else at
    if isinstance(value, dict):
        for key in ("id", "slug"):
            own = value.get(key)
            if isinstance(own, str | int) and not isinstance(own, bool):
                return f"{place} ({key} {own!r})"
    return place


def _check(source: str, value: object, kind: Any, where: str) -> None:
    if kind is Any or kind is object:
        return
    if kind is float:
        return _check_number(source, value, where)
    if kind is int or kind is str or kind is bool:
        return _check_scalar(source, value, kind, where)
    if kind is type(None):
        return _check_null(source, value, where)
    if is_typeddict(kind):
        return _check_record(source, value, kind, where)
    origin = get_origin(kind)
    if origin in (Union, types.UnionType):
        return _check_union(source, value, kind, where)
    if origin is list:
        return _check_list(source, value, kind, where)
    if origin is dict:
        return _check_map(source, value, kind, where)
    raise TypeError(f"{kind!r} is not a kind a snapshot is checked against")


def _check_number(source: str, value: object, where: str) -> None:
    if not isinstance(value, int | float) or isinstance(value, bool):
        raise FeedError(source, where, f"is {_shown(value)}, not a number")


def _check_scalar(source: str, value: object, kind: type, where: str) -> None:
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise FeedError(source, where, f"is {_shown(value)}, not {_describe(kind)}")


def _check_null(source: str, value: object, where: str) -> None:
    if value is not None:
        raise FeedError(source, where, f"is {_shown(value)}, not null")


def _check_record(source: str, value: object, kind: Any, where: str) -> None:
    if not isinstance(value, dict):
        raise FeedError(source, where, f"is {_shown(value)}, not an object")
    hints, required = _fields(kind)
    missing = sorted(required - value.keys())
    if missing:
        raise FeedError(source, where, f"has no {missing[0]}")
    for key, hint in hints.items():
        if key in value:
            _check(source, value[key], hint, _item(where, key, value[key]))


def _check_union(source: str, value: object, kind: Any, where: str) -> None:
    options = get_args(kind)
    if value is None and type(None) in options:
        return
    rest = [option for option in options if option is not type(None)]
    if len(rest) == 1:
        return _check(source, value, rest[0], where)
    for option in rest:
        try:
            _check(source, value, option, where)
        except FeedError:
            continue
        return
    raise FeedError(source, where, f"is {_shown(value)}, not {_describe(kind)}")


def _check_list(source: str, value: object, kind: Any, where: str) -> None:
    if not isinstance(value, list):
        raise FeedError(source, where, f"is {_shown(value)}, not a list")
    (item,) = get_args(kind)
    for at, found in enumerate(value):
        _check(source, found, item, _item(where, at, found))


def _check_map(source: str, value: object, kind: Any, where: str) -> None:
    if not isinstance(value, dict):
        raise FeedError(source, where, f"is {_shown(value)}, not an object")
    _, item = get_args(kind)
    for key, found in value.items():
        if not isinstance(key, str):
            raise FeedError(source, where, f"has the key {_shown(key)}, not text")
        _check(source, found, item, _item(where, key, found))
