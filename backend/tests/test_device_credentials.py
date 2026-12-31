"""Native adapter contract tests with injected Windows calls."""

import ctypes as c
from ctypes import wintypes as w

from app.store.device_credentials import (
    SERVICE,
    WindowsCredential,
    WindowsCredentialManager,
)


def test_windows_uses_local_machine_persistence_and_frees_read_buffer():
    store = WindowsCredentialManager.__new__(WindowsCredentialManager)
    value = b"synthetic-windows-secret"
    captured = {}

    def write(raw_item, flags):
        item = c.cast(raw_item, c.POINTER(WindowsCredential)).contents
        captured.update(target=item.TargetName, persist=item.Persist, flags=flags)
        assert c.string_at(item.CredentialBlob, item.CredentialBlobSize) == value
        return True

    store._write = write
    store.write("scoped-account", value.decode())
    assert captured == {"target": SERVICE + "/scoped-account", "persist": 2, "flags": 0}

    blob = c.create_string_buffer(value)
    native = WindowsCredential(
        Persist=2,
        CredentialBlob=c.cast(blob, c.POINTER(w.BYTE)),
        CredentialBlobSize=len(value),
    )
    ref = c.pointer(native)
    released = []

    def read(target, kind, flags, output):
        assert (target, kind, flags) == (SERVICE + "/scoped-account", 1, 0)
        c.cast(output, c.POINTER(type(ref)))[0] = ref
        return True

    store._read = read
    store._free = released.append
    assert store.read("scoped-account") == value.decode()
    assert len(released) == 1
