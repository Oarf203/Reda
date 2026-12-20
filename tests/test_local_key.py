"""Offline checks for the standalone local key module."""

import base64
import ctypes
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

_URL = "https://api.example.invalid/v1"
_KEY = "fake-key-\u6d4b\u8bd5-\U0001f512"


def _load_module():
    # Exercise import on different platforms without starting the application.
    path = Path(__file__).resolve().parents[1] / "reda" / "model" / "local_key.py"
    spec = importlib.util.spec_from_file_location("local_key", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


local_key = _load_module()


class LocalKeyTests(unittest.TestCase):
    def test_non_windows_import_and_calls(self):
        with patch.object(sys, "platform", "linux"), patch.object(
            ctypes, "WinDLL", create=True
        ) as loader:
            module = _load_module()
            for operation in (module.protect, module.unprotect):
                with self.assertRaisesRegex(RuntimeError, "Windows DPAPI"):
                    operation(_KEY, _URL)
            loader.assert_not_called()

    @patch.object(sys, "platform", "win32")
    def test_rejects_invalid_inputs_before_dpapi(self):
        with patch.object(local_key, "_load_dpapi") as loader:
            for value in (None, 123, b"fake", "", " \t", _KEY + "\0", _KEY + "\ud800"):
                for operation in (local_key.protect, local_key.unprotect):
                    with self.assertRaises(ValueError) as caught:
                        operation(value, _URL)
                    self.assertNotIn(_KEY, str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)
            for url in (
                None, b"url", "", " ", "relative", "https://", _URL + "\n",
                "https://example.invalid:bad", _URL + "\ud800",
            ):
                for operation in (local_key.protect, local_key.unprotect):
                    with self.assertRaisesRegex(ValueError, "base URL") as caught:
                        operation(_KEY, url)
                    self.assertNotIn(_URL, str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)
            loader.assert_not_called()

    @patch.object(sys, "platform", "win32")
    def test_missing_dpapi_fails_closed(self):
        module = _load_module()
        blob = module._pack(b"fake ciphertext")
        with patch.object(ctypes, "WinDLL", side_effect=OSError("unavailable"), create=True):
            for operation, value in ((module.protect, _KEY), (module.unprotect, blob)):
                with self.assertRaisesRegex(RuntimeError, "DPAPI is unavailable"):
                    operation(value, _URL)

    @patch.object(sys, "platform", "win32")
    def test_no_plaintext_fallback_or_error_disclosure(self):
        failure = Mock(return_value=0)
        functions = (failure, failure, Mock())
        with patch.object(local_key, "_load_dpapi", return_value=functions):
            blob = local_key._pack(b"fake ciphertext")
            operations = ((local_key.protect, _KEY), (local_key.unprotect, blob))
            for operation, value in operations:
                with self.assertRaises(RuntimeError) as caught:
                    operation(value, _URL)
                for sensitive in (_KEY, _URL, blob):
                    self.assertNotIn(sensitive, str(caught.exception))
            self.assertEqual(failure.call_count, 2)

    @patch.object(sys, "platform", "win32")
    def test_native_flags_entropy_and_cleanup_even_on_bad_utf8(self):
        allocation = ctypes.create_string_buffer(b"\xfffake")
        pointer = ctypes.addressof(allocation)
        blob_pointer = ctypes.POINTER(local_key._DataBlob)

        def native(source, description, entropy, reserved, prompt, flags, output):
            self.assertEqual(flags, 0x01)  # UI forbidden, current user only.
            self.assertIsNone(description)
            self.assertIsNone(reserved)
            self.assertIsNone(prompt)
            binding = ctypes.cast(entropy, blob_pointer).contents
            actual = ctypes.string_at(binding.pbData, binding.cbData)
            self.assertEqual(actual, _URL.encode())
            result = ctypes.cast(output, blob_pointer).contents
            result.pbData = pointer
            result.cbData = len(allocation) - 1
            return 1

        def check_free(address):
            self.assertEqual(address, pointer)
            self.assertEqual(allocation.raw, bytes(len(allocation)))

        free = Mock(side_effect=check_free)
        with patch.object(local_key, "_load_dpapi", return_value=(native, native, free)):
            blob = local_key.protect(_KEY, _URL)
            free.assert_called_once_with(pointer)
            allocation.value = b"\xfffake"
            with self.assertRaises(ValueError) as caught:
                local_key.unprotect(blob, _URL)
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(free.call_count, 2)


@unittest.skipUnless(sys.platform == "win32", "Requires current-user Windows DPAPI")
class WindowsDPAPITests(unittest.TestCase):
    def test_round_trip(self):
        for url in (_URL, "http://127.0.0.1:8080/v1"):
            blob = local_key.protect(_KEY, url)
            self.assertIsInstance(blob, str)
            raw = base64.b64decode(blob, validate=True)
            self.assertNotIn(_KEY.encode(), raw)
            self.assertNotIn(url.encode(), raw)
            self.assertEqual(local_key.unprotect(blob, url), _KEY)

    def test_wrong_base_url(self):
        blob = local_key.protect(_KEY, _URL)
        for wrong in (
            "https://other.example.invalid/v1",
            "https://api.example.invalid/v2",
        ):
            with self.assertRaises(RuntimeError) as caught:
                local_key.unprotect(blob, wrong)
            for sensitive in (_KEY, blob, wrong, _URL):
                self.assertNotIn(sensitive, str(caught.exception))

    def test_damaged_blob(self):
        blob = local_key.protect(_KEY, _URL)
        raw = base64.b64decode(blob)
        changed = raw[:-1] + bytes([raw[-1] ^ 1])
        for damaged in (b"\x02" + raw[1:], changed, raw[:-1], raw + b"x"):
            with self.assertRaises(ValueError):
                local_key.unprotect(base64.b64encode(damaged).decode("ascii"), _URL)
        for malformed in (blob + "\n", "!" + blob, "AAAA", _KEY):
            with self.assertRaises(ValueError):
                local_key.unprotect(malformed, _URL)
        # A valid outer checksum cannot replace DPAPI authentication.
        with self.assertRaises(RuntimeError):
            local_key.unprotect(local_key._pack(changed[local_key._HEADER_SIZE:]), _URL)


if __name__ == "__main__":
    unittest.main()
