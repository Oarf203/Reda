"""Current-user Windows DPAPI protection for one caller-normalized API base URL."""

import base64
import ctypes
import hashlib
import sys
from functools import lru_cache
from urllib.parse import urlsplit

_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x0800
_VERSION = b"\x01"
_HEADER_SIZE = len(_VERSION) + hashlib.sha256().digest_size


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.c_void_p)]

    @classmethod
    def wrap(cls, data: bytearray):
        if not 0 < len(data) <= 0xFFFFFFFF:
            raise ValueError("Invalid DPAPI input size")
        # Keep the backing bytearray pinned for the lifetime of the pointer.
        blob = cls()
        blob._buffer = ctypes.c_ubyte.from_buffer(data)
        blob.cbData = len(data)
        blob.pbData = ctypes.addressof(blob._buffer)
        return blob

    def clear(self):
        if self.pbData:
            ctypes.memset(self.pbData, 0, self.cbData)


@lru_cache(maxsize=1)
def _load_dpapi():
    try:
        from ctypes import wintypes

        crypt32 = ctypes.WinDLL("crypt32.dll", winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32)
        kernel32 = ctypes.WinDLL("kernel32.dll", winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32)
        encrypt = crypt32.CryptProtectData
        decrypt = crypt32.CryptUnprotectData
        free = kernel32.LocalFree
    except (AttributeError, ImportError, OSError):
        raise RuntimeError("Windows DPAPI is unavailable") from None

    blob = ctypes.POINTER(_DataBlob)
    for function, description in (
        (encrypt, wintypes.LPCWSTR),
        (decrypt, ctypes.POINTER(wintypes.LPWSTR)),
    ):
        function.argtypes = [
            blob,
            description,
            blob,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            blob,
        ]
        function.restype = wintypes.BOOL
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    return encrypt, decrypt, free


def _valid_text(value: str) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and not value.isspace()
        and not any(char in value for char in "\0\r\n")
    )


def _entropy(base_url: str) -> bytearray:
    if _valid_text(base_url) and not any(char.isspace() for char in base_url):
        try:
            url = urlsplit(base_url)
            if (
                url.scheme in ("http", "https")
                and url.hostname
                and url.username is None
                and url.port != 0
            ):
                return bytearray(base_url, "utf-8")
        except ValueError:
            pass
    raise ValueError("Invalid API base URL")


def _pack(ciphertext: bytes) -> str:
    # DPAPI can ignore trailing bytes. Check the entire serialized ciphertext
    # for accidental damage. DPAPI itself provides the security boundary.
    header = _VERSION + hashlib.sha256(ciphertext).digest()
    return base64.b64encode(header + ciphertext).decode("ascii")


def _unpack(blob: str) -> bytearray:
    if isinstance(blob, str) and blob:
        try:
            raw = base64.b64decode(blob, validate=True)
        except ValueError:
            pass
        else:
            ciphertext = raw[_HEADER_SIZE:]
            # Re-encoding checks the version, checksum and canonical Base64.
            if ciphertext and _pack(ciphertext) == blob:
                return bytearray(ciphertext)
    raise ValueError("Invalid protected key")


def _encode_key(key: str) -> bytearray:
    if _valid_text(key):
        try:
            return bytearray(key, "utf-8")
        except UnicodeEncodeError:
            pass
    raise ValueError("Invalid API key")


def _transform(value: str, base_url: str, *, decrypting: bool) -> str:
    if sys.platform != "win32":
        raise RuntimeError("Local key protection requires Windows DPAPI")
    binding = _DataBlob.wrap(_entropy(base_url))
    source = _DataBlob.wrap(_unpack(value) if decrypting else _encode_key(value))
    output = _DataBlob()
    try:
        encrypt, decrypt, free = _load_dpapi()
        function = decrypt if decrypting else encrypt
        # No description, prompt, or machine-scope flag in either direction.
        ok = function(
            ctypes.byref(source),
            None,
            ctypes.byref(binding),
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(output),
        )
        if not ok or not output.pbData or not output.cbData:
            raise RuntimeError("Windows DPAPI operation failed")
        buffer = (ctypes.c_ubyte * output.cbData).from_address(output.pbData)
        if not decrypting:
            return _pack(bytes(buffer))
        try:
            key = str(buffer, "utf-8")
        except UnicodeDecodeError:
            key = ""
        if not _valid_text(key):
            raise ValueError("Invalid protected key")
        return key
    finally:
        source.clear()
        binding.clear()
        if output.pbData:
            output.clear()
            free(output.pbData)


def protect(key: str, base_url: str) -> str:
    """Return a versioned Base64 blob bound to the exact normalized URL."""
    return _transform(key, base_url, decrypting=False)


def unprotect(blob: str, base_url: str) -> str:
    """Recover a key using exactly the same normalized base URL."""
    return _transform(blob, base_url, decrypting=True)
