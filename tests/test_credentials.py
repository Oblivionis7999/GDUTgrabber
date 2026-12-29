"""CredentialStore with a fake in-memory keyring backend."""

from __future__ import annotations

import pytest

from gdutgrabber.credentials import SERVICE_NAME, CredentialStore


class MemoryBackend:
    """A usable fake keyring backend. Never touches a real system vault."""

    priority = 1

    def __init__(self, initial: dict[tuple[str, str], str] | None = None) -> None:
        self.data: dict[tuple[str, str], str] = dict(initial or {})
        self.set_calls: list[tuple[str, str, str]] = []
        self.delete_calls: list[tuple[str, str]] = []
        self.get_calls: list[tuple[str, str]] = []

    def get_keyring(self):
        return self

    def get_password(self, service: str, username: str) -> str | None:
        self.get_calls.append((service, username))
        return self.data.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.set_calls.append((service, username, password))
        self.data[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.delete_calls.append((service, username))
        if (service, username) not in self.data:
            raise KeyError(username)
        del self.data[(service, username)]


class BrokenBackend:
    """get_keyring() fails, like a machine without any usable vault."""

    priority = 1

    def get_keyring(self):
        raise RuntimeError("no keyring available")

    def get_password(self, service, username):
        raise AssertionError("must not be called when the backend is unavailable")

    def set_password(self, service, username, password):
        raise AssertionError("must not be called when the backend is unavailable")

    def delete_password(self, service, username):
        raise AssertionError("must not be called when the backend is unavailable")


class WriteErrorBackend(MemoryBackend):
    def set_password(self, service, username, password):
        raise RuntimeError("vault is locked")


class ReadErrorBackend(MemoryBackend):
    def __init__(self) -> None:
        super().__init__({(SERVICE_NAME, "u"): "stored"})

    def get_password(self, service, username):
        raise RuntimeError("vault is locked")


class NullBackend(MemoryBackend):
    """The name contains 'null', so it must be treated as insecure."""


class ZeroPriorityBackend(MemoryBackend):
    priority = 0


def test_remember_true_persists_to_backend_and_survives_restart():
    backend = MemoryBackend()
    store = CredentialStore(backend=backend)

    assert store.available is True
    assert store.describe() == {"available": True, "backend": "MemoryBackend"}
    assert store.save_password("20240001", "s3cret", remember=True) is True

    assert backend.data == {(SERVICE_NAME, "20240001"): "s3cret"}
    assert store.get_password("20240001") == "s3cret"
    assert backend.get_calls == []  # served from this session's memory cache

    restarted = CredentialStore(backend=backend)
    assert restarted.get_password("20240001") == "s3cret"
    assert restarted.describe() == {"available": True, "backend": "MemoryBackend"}


def test_remember_false_keeps_password_in_memory_and_deletes_old_entry():
    backend = MemoryBackend({(SERVICE_NAME, "20240001"): "old-secret"})
    store = CredentialStore(backend=backend)

    assert store.save_password("20240001", "new-secret", remember=False) is False

    assert store.get_password("20240001") == "new-secret"
    assert backend.set_calls == []
    assert backend.data == {}
    assert backend.delete_calls == [(SERVICE_NAME, "20240001")]

    restarted = CredentialStore(backend=backend)
    assert restarted.get_password("20240001") is None


def test_unavailable_backend_never_persists_but_keeps_session_password():
    store = CredentialStore(backend=BrokenBackend())

    assert store.available is False
    assert store.describe() == {"available": False, "backend": "未检测到"}
    assert store.save_password("20240001", "s3cret", remember=True) is False
    assert store.get_password("20240001") == "s3cret"
    assert store.save_password("20240002", "other", remember=False) is False
    assert store.get_password("20240002") == "other"


def test_backend_write_failure_falls_back_to_session_memory():
    backend = WriteErrorBackend()
    store = CredentialStore(backend=backend)

    assert store.save_password("20240001", "s3cret", remember=True) is False

    assert store.get_password("20240001") == "s3cret"
    assert store.available is False
    assert backend.data == {}


def test_backend_read_failure_is_swallowed_and_marks_backend_unavailable():
    backend = ReadErrorBackend()
    store = CredentialStore(backend=backend)

    assert store.available is True
    assert store.get_password("20240001") is None
    assert store.available is False


def test_delete_password_removes_memory_and_backend_entry():
    backend = MemoryBackend()
    store = CredentialStore(backend=backend)
    store.save_password("20240001", "s3cret", remember=True)
    store.save_password("20240002", "memory-only", remember=False)
    backend.delete_calls.clear()  # remember=False already asked the backend to forget it

    store.delete_password("20240001")
    store.delete_password("20240002")

    assert store.get_password("20240001") is None
    assert store.get_password("20240002") is None
    assert backend.data == {}
    assert backend.delete_calls == [
        (SERVICE_NAME, "20240001"),
        (SERVICE_NAME, "20240002"),
    ]


def test_deleting_a_password_that_does_not_exist_is_harmless():
    backend = MemoryBackend()
    store = CredentialStore(backend=backend)

    store.delete_password("nobody")  # backend raises KeyError; must be swallowed

    assert store.get_password("nobody") is None
    assert backend.delete_calls == [(SERVICE_NAME, "nobody")]


@pytest.mark.parametrize(
    "backend_factory",
    [NullBackend, ZeroPriorityBackend, BrokenBackend],
    ids=["null-backend", "zero-priority", "probe-raises"],
)
def test_insecure_or_broken_single_backends_are_reported_unavailable(backend_factory):
    store = CredentialStore(backend=backend_factory())

    assert store.available is False
    assert store.save_password("20240001", "s3cret", remember=True) is False
    assert store.get_password("20240001") == "s3cret"


def test_chainer_backend_is_available_only_with_a_usable_inner_backend():
    class ChainedBackend(MemoryBackend):
        def __init__(self, backends):
            super().__init__()
            self.backends = backends

    all_insecure = CredentialStore(backend=ChainedBackend([NullBackend(), ZeroPriorityBackend()]))
    mixed = CredentialStore(backend=ChainedBackend([NullBackend(), MemoryBackend()]))

    assert all_insecure.available is False
    assert mixed.available is True


def test_custom_service_name_is_used_for_all_operations():
    backend = MemoryBackend()
    store = CredentialStore(backend=backend, service="CustomService")

    store.save_password("20240001", "s3cret", remember=True)
    store.delete_password("20240001")

    assert backend.set_calls == [("CustomService", "20240001", "s3cret")]
    assert backend.delete_calls == [("CustomService", "20240001")]
