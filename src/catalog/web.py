"""The HTTP client every download uses: the open sources' snapshots and the makers' sheets alike.

It connects only to public addresses. An address comes from the Open Filament Database, which anyone
may edit, or from where a maker's redirect leads, and collect runs on a runner of our own: a name
that resolves to this machine or a private network's address (10.x, 127.x, 169.254.169.254, ::1) is
not connected to. The name is resolved once, every address it gives is checked, and the connection
is made to a checked address, so a second lookup cannot answer otherwise; TLS still checks the
certificate against the name.
"""

import ipaddress
import socket
from collections.abc import Iterable

import httpcore
import httpx

USER_AGENT = "prism3d-filament-catalog (+https://github.com/burdick-dev/prism3d-filament-catalog)"

MIB = 1024 * 1024
#: The most one download may be, a source's snapshot or a maker's sheet. The sources serve about
#: 4 MiB each today, and a sheet or store page a few MiB at most.
MOST_DOWNLOADED = 64 * MIB


#: Where NAT64 puts an IPv4 address in an IPv6 one (RFC 6052), as 64:ff9b::a9fe:a9fe for 169.254.169.254.
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
#: Where an IPv4-compatible address (RFC 4291, deprecated) puts one, as ::10.0.0.1.
_COMPAT = ipaddress.IPv6Network("::/96")


def is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Whether ``address`` is public, and so is any IPv4 address it carries: an IPv4-mapped, IPv4-compatible,
    NAT64, 6to4 or Teredo address leads to the IPv4 one inside it."""
    if not address.is_global:
        return False
    if isinstance(address, ipaddress.IPv4Address):
        return True
    inside = [address.ipv4_mapped, address.sixtofour, *(address.teredo or ())]
    if address in _NAT64 or address in _COMPAT:
        inside.append(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF))
    return all(each.is_global for each in inside if each is not None)


def public_addresses(host: str, port: int) -> list[str]:
    """The addresses to connect to for ``host``, in the order it resolves to them, when every one is public.
    Raises httpcore.ConnectError, which the client answers as httpx.ConnectError, when one is not, as
    for a numeric alias of 127.0.0.1 such as "2130706433", or when the name cannot be resolved."""
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as error:
        raise httpcore.ConnectError(f"{host} cannot be resolved ({error})") from error
    # A link-local IPv6 address names its interface after a "%"; the address is what comes before.
    addresses = [ipaddress.ip_address(str(info[4][0]).split("%")[0]) for info in found]
    # Which address is not named: the error reaches the public log and ERRATA.md.
    if not addresses or not all(is_public(address) for address in addresses):
        raise httpcore.ConnectError(f"{host} resolves to a private address")
    # One address may be given for two kinds of socket; each is tried once.
    return list(dict.fromkeys(str(address) for address in addresses))


class _PublicOnly(httpcore.SyncBackend):
    """Connects to a host only at a public address it resolves to (:func:`public_addresses`), each in
    turn until one answers, as a connection to the name would."""

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        refused: httpcore.ConnectError | None = None
        for address in public_addresses(host, port):
            try:
                return super().connect_tcp(address, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as error:
                refused = httpcore.ConnectError(f"{host} at {address}: {error}")
        assert refused is not None  # public_addresses gives at least one
        raise refused


def _public_transport() -> httpx.HTTPTransport:
    """httpx's own transport with its connection pool made over :class:`_PublicOnly`. httpx does not
    take a network backend, so its pool is replaced; test_web checks the client still goes through it."""
    transport = httpx.HTTPTransport()
    transport._pool = httpcore.ConnectionPool(ssl_context=httpx.create_ssl_context(), network_backend=_PublicOnly())
    return transport


def client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        headers={"user-agent": USER_AGENT},
        follow_redirects=True,
        timeout=60,
        transport=transport or _public_transport(),
        # A proxy from the environment would be connected to instead of the host, unchecked.
        trust_env=False,
    )
