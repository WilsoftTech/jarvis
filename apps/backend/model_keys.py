"""Windows generic credentials for reviewed desktop questions. Never return key material to the view."""

import asyncio
import ctypes as c
import sys
from ctypes import wintypes as w

from . import emergency

GENERIC = 1
LOCAL_MACHINE = 2
NOT_FOUND = 1168


class Credential(c.Structure):
    _fields_ = [
        ("Flags", w.DWORD),
        ("Type", w.DWORD),
        ("TargetName", w.LPWSTR),
        ("Comment", w.LPWSTR),
        ("LastWritten", w.FILETIME),
        ("CredentialBlobSize", w.DWORD),
        ("CredentialBlob", c.c_void_p),
        ("Persist", w.DWORD),
        ("AttributeCount", w.DWORD),
        ("Attributes", c.c_void_p),
        ("TargetAlias", w.LPWSTR),
        ("UserName", w.LPWSTR),
    ]


def _target(provider: str) -> str:
    from .cloud import ENDPOINTS

    if provider not in ENDPOINTS:
        raise ValueError
    return "WilsoftLabs.Jarvis/" + provider


def _api() -> c.WinDLL:
    api = c.WinDLL("Advapi32.dll", use_last_error=True)
    api.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.POINTER(c.POINTER(Credential))]
    api.CredWriteW.argtypes = [c.POINTER(Credential), w.DWORD]
    api.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
    api.CredFree.argtypes = [c.c_void_p]
    api.CredFree.restype = None
    return api


def _checked(key: str) -> str:
    if not 8 <= len(key) <= 2048 or not key.isascii() or not key.isprintable() or " " in key:
        raise ValueError
    return key


def read_key(provider: str) -> str | None:
    target = _target(provider)
    api = _api()
    ptr = c.POINTER(Credential)()
    if not api.CredReadW(target, GENERIC, 0, c.byref(ptr)):
        if c.get_last_error() == NOT_FOUND:
            return None
        raise OSError
    try:
        item = ptr.contents
        if not item.CredentialBlob or not 8 <= item.CredentialBlobSize <= 2048:
            raise ValueError
        return _checked(c.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("ascii"))
    finally:
        api.CredFree(ptr)


def manage(provider: str, action: str, key: str, model: str = "") -> str:
    target = _target(provider)
    if action == "status" and not key:
        return "saved" if read_key(provider) else "missing"
    if action == "remove" and not key:
        if not _api().CredDeleteW(target, GENERIC, 0) and c.get_last_error() != NOT_FOUND:
            raise OSError
        return "missing"
    if action not in ("check", "save", "use") or (action == "use" and key):
        raise ValueError
    from .model_check import verify

    candidate = _checked(key) if key else read_key(provider)
    if not candidate or (action == "save" and not key):
        return "missing"
    result = asyncio.run(emergency.guarded(verify(provider, candidate)))
    if action == "check" or not result.startswith("valid\n"):
        return result
    if model not in result.splitlines()[1:]:
        return "unavailable"
    emergency.require_clear()
    if action == "use":
        return "saved"
    blob = c.create_string_buffer(candidate.encode("ascii"))
    entry = Credential(
        Type=GENERIC,
        TargetName=target,
        UserName=provider,
        Persist=LOCAL_MACHINE,
        CredentialBlob=c.addressof(blob),
        CredentialBlobSize=len(key),
    )
    if not _api().CredWriteW(c.byref(entry), 0):
        raise OSError
    return "saved"


if __name__ == "__main__":
    try:
        emergency.require_clear()
        provider, action, model, key = sys.stdin.buffer.read(2300).decode("ascii").split("\n")
        print(manage(provider, action, key, model))
    except (OSError, ValueError, emergency.EmergencyActive):
        raise SystemExit(1) from None
