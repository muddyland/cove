"""Keep the catalog sync off the network in every test.

The catalog sync probes GitHub and calls the LinuxServer API; any test that
reaches it (directly, or through POST /api/images/sync) gets these fakes unless
it installs its own with monkeypatch (a later setattr wins).
"""

import pytest


class _NoNetwork(Exception):
    pass


@pytest.fixture(autouse=True)
def _no_catalog_network(monkeypatch):
    from server import catalog, catalog_sync
    from server.routers import images as images_router

    async def _no_fetch_text(_client, url):
        raise catalog_sync.ProbeError(f"network disabled in tests ({url})")

    async def _no_api():
        raise _NoNetwork("LinuxServer API disabled in tests")

    monkeypatch.setattr(catalog_sync, "_fetch_text", _no_fetch_text)
    monkeypatch.setattr(catalog, "fetch_linuxserver_images", _no_api)
    monkeypatch.setattr(images_router, "fetch_linuxserver_images", _no_api)
    # A probe that fails retries with backoff: no sleeping in tests.
    monkeypatch.setattr(catalog_sync, "PROBE_ATTEMPTS", 1)
