"""NO_PROXY normalization (and its httpx regression)."""

from __future__ import annotations

import os

import httpx

from gdutgrabber.proxy import normalize_no_proxy, normalize_proxy_env


def test_strips_brackets_dedupes_and_preserves_order():
    env = {"NO_PROXY": " localhost , [::1],example.com,::1,  [2001:db8::1] "}

    normalize_no_proxy(env)

    assert env["NO_PROXY"] == "localhost,::1,example.com,2001:db8::1"


def test_merges_case_variant_keys_and_writes_the_same_value():
    env = {"NO_PROXY": "[::1],localhost", "no_proxy": "[::1],127.0.0.1"}

    normalize_no_proxy(env)

    assert set(env) == {"NO_PROXY", "no_proxy"}
    assert env["NO_PROXY"] == "::1,localhost,127.0.0.1"
    assert env["no_proxy"] == env["NO_PROXY"]


def test_does_nothing_when_no_no_proxy_variable_exists():
    env = {"PATH": "/usr/bin"}

    normalize_no_proxy(env)

    assert env == {"PATH": "/usr/bin"}


def test_empty_and_whitespace_only_values_become_an_empty_string():
    env = {"no_proxy": "", "NO_PROXY": " , "}
    normalize_no_proxy(env)
    assert env == {"no_proxy": "", "NO_PROXY": ""}


def test_normalize_proxy_env_cleans_the_process_environment(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "[::1],[::1]")

    normalize_proxy_env()

    assert os.environ["NO_PROXY"] == "::1"


def test_httpx_client_can_be_created_after_normalizing_bracketed_ipv6(monkeypatch):
    """Regression: httpx 0.28/0.29 raises InvalidURL for ``NO_PROXY=[::1]``."""
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1,::1,[::1]")

    normalize_proxy_env()

    assert os.environ["NO_PROXY"] == "localhost,127.0.0.1,::1"
    with httpx.Client() as client:  # used to raise httpx.InvalidURL
        assert client is not None
