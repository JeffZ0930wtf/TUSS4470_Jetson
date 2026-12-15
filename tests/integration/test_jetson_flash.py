"""Offline checks. A fake TI library records operations without touching USB."""
import ctypes
import hashlib
import importlib.util
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock

path = Path(__file__).resolve().parents[2] / "scripts" / "jetson_flash.py"
spec = importlib.util.spec_from_file_location("jetson_flash", path)
flash = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flash)


class FakeTI:
    def __init__(self):
        self.memory = bytearray(b"\xff" * 0x20000)
        self.memory[0xbbfe:0xbc00] = b"\x10\x48"
        self.erase = Mock(return_value=0)
        self.MSP430_Erase = self.erase
        self.corrupt = False

    def MSP430_Memory(self, address, buf, count, read):
        start = address - 0x4400
        assert 0 <= start and start + count <= len(self.memory)
        if read:
            ctypes.memmove(buf, bytes(self.memory[start:start+count]), count)
        else:
            self.memory[start:start+count] = ctypes.string_at(buf, count)
            if self.corrupt:
                self.memory[start] ^= 1
        return 0


class JetsonFlashTests(unittest.TestCase):
    def setUp(self):
        self.ti = FakeTI()
        self.before = bytes(self.ti.memory)
        self.after = b"\x42\x33" + self.before[2:]
        self.old_sha = hashlib.sha256(self.before).hexdigest()
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.backup = Path(self.tmp.name) / "before.bin"

    def test_backup_has_no_erase(self):
        flash.transfer(self.ti, self.backup, None, None)
        self.assertEqual(self.backup.read_bytes(), self.before)
        self.ti.erase.assert_not_called()

    def test_reject_bad_input_before_erase(self):
        for data in (b"short", b"\xff" * 0x20000):
            with self.assertRaises(ValueError):
                flash.validate_image(data, hashlib.sha256(data).hexdigest())
        with self.assertRaises(ValueError):
            flash.validate_image(self.after, self.old_sha)
        with self.assertRaises(RuntimeError):
            flash.transfer(self.ti, self.backup, self.after, "0" * 64)
        self.ti.erase.assert_not_called()

    def test_backup_failure_blocks_erase(self):
        self.backup.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            flash.transfer(self.ti, self.backup, self.after, self.old_sha)
        self.assertEqual(self.backup.read_bytes(), b"existing")
        self.ti.erase.assert_not_called()

    def test_main_only_and_exact_readback(self):
        flash.transfer(self.ti, self.backup, self.after, self.old_sha)
        self.ti.erase.assert_called_once_with(1, 0x4400, 0x20000)
        self.assertEqual(self.backup.read_bytes(), self.before)
        self.assertEqual(bytes(self.ti.memory), self.after)

    def test_mismatch_never_retries(self):
        self.ti.corrupt = True
        with self.assertRaisesRegex(RuntimeError, "readback"):
            flash.transfer(self.ti, self.backup, self.after, self.old_sha)
        self.ti.erase.assert_called_once()
        self.assertEqual(self.backup.read_bytes(), self.before)

    def test_wrong_fet_version_or_chip_blocks_writes(self):
        with self.assertRaises(RuntimeError):
            flash.check_version(-1)
        with self.assertRaises(RuntimeError):
            flash.check_target(bytes(184))
