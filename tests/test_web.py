"""The client connects only to public addresses."""

import ipaddress
import socket

import httpcore
import httpx
import pytest

from catalog.web import _PublicOnly, client, is_public, public_addresses


def resolving(monkeypatch: pytest.MonkeyPatch, *addresses: str) -> list[str]:
    """Makes every name resolve to ``addresses``, and answers the names asked."""
    asked: list[str] = []

    def getaddrinfo(host: str, port: int, *_: object, **__: object) -> list[tuple[object, ...]]:
        asked.append(host)
        family = socket.AF_INET6 if ":" in addresses[0] else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (address, port)) for address in addresses]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return asked


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.1.2.3", "169.254.169.254", "192.168.0.9", "::1", "fe80::1%en0", "64:ff9b::a9fe:a9fe"],
)
def test_a_name_that_resolves_to_a_private_address_is_not_connected_to(
    monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    resolving(monkeypatch, address)
    with pytest.raises(httpcore.ConnectError, match="resolves to a private address"):
        public_addresses("files.maker.test", 443)


def test_one_private_address_among_public_ones_is_enough_to_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    resolving(monkeypatch, "93.184.215.14", "10.0.0.1")
    # Which address is not named: the error reaches the public log and ERRATA.md.
    with pytest.raises(httpcore.ConnectError, match=r"^files.maker.test resolves to a private address$"):
        public_addresses("files.maker.test", 443)


def test_a_public_name_is_connected_to_at_the_address_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = resolving(monkeypatch, "93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c")
    assert public_addresses("files.maker.test", 443) == ["93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c"]
    assert asked == ["files.maker.test"]


def test_a_name_that_cannot_be_resolved_is_not_connected_to(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object, **__: object) -> list[tuple[object, ...]]:
        raise socket.gaierror("Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    with pytest.raises(httpcore.ConnectError, match="cannot be resolved"):
        public_addresses("nowhere.test", 443)


def test_the_client_goes_through_the_check(monkeypatch: pytest.MonkeyPatch) -> None:
    # The numeric alias of 127.0.0.1 a resolver accepts, which no syntactic check of the address sees.
    resolving(monkeypatch, "127.0.0.1")
    with client() as http, pytest.raises(httpx.ConnectError, match="2130706433 resolves to a private address"):
        http.get("https://2130706433/a.pdf")


def test_each_checked_address_is_tried_until_one_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    resolving(monkeypatch, "93.184.215.14", "93.184.215.15")
    tried: list[str] = []

    def connect(_: object, host: str, *__: object) -> str:
        tried.append(host)
        if host == "93.184.215.14":
            raise httpcore.ConnectError("refused")
        return "stream"

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect)
    assert _PublicOnly().connect_tcp("files.maker.test", 443) == "stream"  # type: ignore[comparison-overlap]
    # The name is not resolved again: each address checked is tried, and none other.
    assert tried == ["93.184.215.14", "93.184.215.15"]
    tried.clear()
    resolving(monkeypatch, "93.184.215.14")
    with pytest.raises(httpcore.ConnectError, match=r"files.maker.test at 93.184.215.14: refused"):
        _PublicOnly().connect_tcp("files.maker.test", 443)


def test_an_address_carrying_a_private_ipv4_one_is_not_public() -> None:
    # NAT64 to 169.254.169.254 looks global as IPv6; what it leads to is not.
    assert not is_public(ipaddress.ip_address("64:ff9b::a9fe:a9fe"))
    assert not is_public(ipaddress.ip_address("2002:0a00:0001::1"))  # 6to4 from 10.0.0.1
    assert not is_public(ipaddress.ip_address("::10.0.0.1"))  # IPv4-compatible
    assert not is_public(ipaddress.ip_address("::127.0.0.1"))
    assert is_public(ipaddress.ip_address("64:ff9b::5db8:d70e"))  # NAT64 to 93.184.215.14
    assert is_public(ipaddress.ip_address("2606:2800:21f:cb07:6820:80da:af6b:8b2c"))
