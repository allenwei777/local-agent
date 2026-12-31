"""Local, per-user system credential stores. No file or roaming fallback."""

from __future__ import annotations

import ctypes as c
import sys
from contextlib import contextmanager
from ctypes import wintypes as w
from typing import Protocol

SERVICE = "local-agent.chat-providers"


class DeviceCredentialError(Exception):
    """The native store did not complete the operation."""


class DeviceCredentialStore(Protocol):
    name: str

    def read(self, account: str) -> str | None: ...
    def write(self, account: str, secret: str) -> None: ...
    def remove(self, account: str) -> None: ...


def bind(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


class MacKeychain:
    name = "macos"
    _missing = -25300

    def __init__(self):
        root = "/System/Library/Frameworks/"
        cf = c.CDLL(root + "CoreFoundation.framework/CoreFoundation")
        security = c.CDLL(root + "Security.framework/Security")
        ptr = c.c_void_p
        size = c.c_long
        self._symbol = lambda name: ptr.in_dll(cf if name.startswith("kCF") else security, name)
        self._key_callbacks = c.c_byte.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")
        self._value_callbacks = c.c_byte.in_dll(cf, "kCFTypeDictionaryValueCallBacks")
        self._dict = bind(
            cf, "CFDictionaryCreate", ptr, ptr, c.POINTER(ptr), c.POINTER(ptr), size, ptr, ptr
        )
        self._string = bind(cf, "CFStringCreateWithCString", ptr, ptr, c.c_char_p, c.c_uint32)
        self._data = bind(cf, "CFDataCreate", ptr, ptr, c.c_char_p, size)
        self._length = bind(cf, "CFDataGetLength", size, ptr)
        self._bytes = bind(cf, "CFDataGetBytePtr", ptr, ptr)
        self._release = bind(cf, "CFRelease", None, ptr)
        self._copy = bind(security, "SecItemCopyMatching", c.c_int32, ptr, c.POINTER(ptr))
        self._add = bind(security, "SecItemAdd", c.c_int32, ptr, ptr)
        self._update = bind(security, "SecItemUpdate", c.c_int32, ptr, ptr)
        self._delete = bind(security, "SecItemDelete", c.c_int32, ptr)

    def _item(self, account):
        return {
            "kSecClass": self._symbol("kSecClassGenericPassword"),
            "kSecAttrService": SERVICE,
            "kSecAttrAccount": account,
            "kSecAttrSynchronizable": self._symbol("kCFBooleanFalse"),
        }

    @contextmanager
    def _dictionary(self, values):
        keys, objects, owned = [], [], []
        try:
            for key, value in values.items():
                keys.append(self._symbol(key))
                if isinstance(value, str):
                    value = self._string(None, value.encode(), 0x08000100)
                    if not value:
                        raise DeviceCredentialError
                    owned.append(value)
                elif isinstance(value, bytes):
                    value = self._data(None, value, len(value))
                    if not value:
                        raise DeviceCredentialError
                    owned.append(value)
                objects.append(value)
            array = c.c_void_p * len(keys)
            dictionary = self._dict(
                None,
                array(*keys),
                array(*objects),
                len(keys),
                c.byref(self._key_callbacks),
                c.byref(self._value_callbacks),
            )
            if not dictionary:
                raise DeviceCredentialError
            owned.append(dictionary)
            yield dictionary
        finally:
            for ref in reversed(owned):
                self._release(ref)

    def read(self, account):
        query = {
            **self._item(account),
            "kSecReturnData": self._symbol("kCFBooleanTrue"),
            "kSecUseAuthenticationUI": self._symbol("kSecUseAuthenticationUIFail"),
        }
        result = c.c_void_p()
        with self._dictionary(query) as item:
            status = self._copy(item, c.byref(result))
        if status == self._missing:
            return None
        if status or not result:
            raise DeviceCredentialError
        try:
            return c.string_at(self._bytes(result), self._length(result)).decode("ascii")
        except UnicodeError:
            raise DeviceCredentialError from None
        finally:
            self._release(result)

    def write(self, account, secret):
        item = self._item(account)
        data = {"kSecValueData": secret.encode("ascii")}
        with self._dictionary(item) as query, self._dictionary(data) as update:
            status = self._update(query, update)
        if status == self._missing:
            with self._dictionary({**item, **data}) as attributes:
                status = self._add(attributes, None)
        if status:
            raise DeviceCredentialError

    def remove(self, account):
        with self._dictionary(self._item(account)) as query:
            if self._delete(query) not in (0, self._missing):
                raise DeviceCredentialError


class WindowsCredential(c.Structure):
    _fields_ = [
        ("Flags", w.DWORD),
        ("Type", w.DWORD),
        ("TargetName", w.LPWSTR),
        ("Comment", w.LPWSTR),
        ("LastWritten", w.FILETIME),
        ("CredentialBlobSize", w.DWORD),
        ("CredentialBlob", c.POINTER(w.BYTE)),
        ("Persist", w.DWORD),
        ("AttributeCount", w.DWORD),
        ("Attributes", c.c_void_p),
        ("TargetAlias", w.LPWSTR),
        ("UserName", w.LPWSTR),
    ]


class WindowsCredentialManager:
    name = "windows"
    _generic = 1
    _local_machine = 2
    _missing = 1168

    def __init__(self):
        library = c.WinDLL("Advapi32", use_last_error=True)
        ptr = c.POINTER(WindowsCredential)
        self._read = bind(library, "CredReadW", w.BOOL, w.LPCWSTR, w.DWORD, w.DWORD, c.POINTER(ptr))
        self._write = bind(library, "CredWriteW", w.BOOL, ptr, w.DWORD)
        self._delete = bind(library, "CredDeleteW", w.BOOL, w.LPCWSTR, w.DWORD, w.DWORD)
        self._free = bind(library, "CredFree", None, c.c_void_p)

    def read(self, account):
        result = c.POINTER(WindowsCredential)()
        if not self._read(f"{SERVICE}/{account}", self._generic, 0, c.byref(result)):
            if c.get_last_error() == self._missing:
                return None
            raise DeviceCredentialError
        try:
            item = result.contents
            if item.Persist != self._local_machine:
                raise DeviceCredentialError
            return c.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("ascii")
        except UnicodeError:
            raise DeviceCredentialError from None
        finally:
            self._free(result)

    def write(self, account, secret):
        data = secret.encode("ascii")
        if len(data) > 2560:
            raise DeviceCredentialError
        item = WindowsCredential(
            Type=self._generic,
            TargetName=f"{SERVICE}/{account}",
            CredentialBlobSize=len(data),
            CredentialBlob=c.cast(c.c_char_p(data), c.POINTER(w.BYTE)),
            Persist=self._local_machine,
            UserName=SERVICE,
        )
        if not self._write(c.byref(item), 0):
            raise DeviceCredentialError

    def remove(self, account):
        if (
            not self._delete(f"{SERVICE}/{account}", self._generic, 0)
            and c.get_last_error() != self._missing
        ):
            raise DeviceCredentialError


def platform_credential_store() -> DeviceCredentialStore | None:
    try:
        if sys.platform == "darwin":
            return MacKeychain()
        if sys.platform == "win32":
            return WindowsCredentialManager()
    except (OSError, AttributeError, ValueError):
        return None
    return None
