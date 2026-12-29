"""Shared fixtures for the GDUTgrabber backend test suite.

The suite is hermetic: no real network, no real system keyring and no real
account is ever touched.  The autouse fixture also removes proxy variables
inherited from the host, because httpx reads ``NO_PROXY`` when a client is
constructed and a developer's ``NO_PROXY=[::1]`` would otherwise make test
results depend on the machine.
"""

from __future__ import annotations

import os

import pytest

_PROXY_VARIABLES = frozenset(
    {"http_proxy", "https_proxy", "all_proxy", "no_proxy", "socks_proxy"}
)


@pytest.fixture(autouse=True)
def _isolate_proxy_environment(monkeypatch: pytest.MonkeyPatch):
    for name in list(os.environ):
        if name.lower() in _PROXY_VARIABLES:
            monkeypatch.delenv(name, raising=False)
    yield
