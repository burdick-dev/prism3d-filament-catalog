"""The HTTP client every download uses: the open sources' snapshots and the makers' sheets alike."""

import httpx

USER_AGENT = "prism3d-filament-catalog (+https://github.com/burdick-dev/prism3d-filament-catalog)"

MIB = 1024 * 1024
#: The most one download may be, a source's snapshot or a maker's sheet. The sources serve about
#: 4 MiB each today, and a sheet or store page a few MiB at most.
MOST_DOWNLOADED = 64 * MIB


def client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(headers={"user-agent": USER_AGENT}, follow_redirects=True, timeout=60, transport=transport)
