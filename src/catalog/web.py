"""The HTTP client every download uses: the open sources' snapshots and the makers' sheets alike."""

import httpx

USER_AGENT = "prism3d-filament-catalog (+https://github.com/burdick-dev/prism3d-filament-catalog)"


def client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(headers={"user-agent": USER_AGENT}, follow_redirects=True, timeout=60, transport=transport)
