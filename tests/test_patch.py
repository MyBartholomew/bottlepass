from __future__ import annotations

import importlib.util
import struct
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("bottlepass", ROOT / "scripts" / "bottlepass.py")
assert SPEC and SPEC.loader
bp = importlib.util.module_from_spec(SPEC)
import sys
sys.modules[SPEC.name] = bp
SPEC.loader.exec_module(bp)

X86_OFFSET = 0x4000
ARM64_OFFSET = 0x30000
SLICE_SIZE = 0x22000


def make_fixture() -> bytes:
    """Create a small, synthetic universal Mach-O carrying the real patch sites."""
    data = bytearray(ARM64_OFFSET + SLICE_SIZE)
    struct.pack_into(">II", data, 0, bp.FAT_MAGIC, 2)
    struct.pack_into(">IIIII", data, 8, bp.CPU_TYPE_X86_64, 3, X86_OFFSET, SLICE_SIZE, 14)
    struct.pack_into(">IIIII", data, 8 + 20, bp.CPU_TYPE_ARM64, 0, ARM64_OFFSET, SLICE_SIZE, 14)
    for cpu, offset in ((bp.CPU_TYPE_X86_64, X86_OFFSET), (bp.CPU_TYPE_ARM64, ARM64_OFFSET)):
        spec = bp.PATCHES[cpu]
        at = offset + spec.rel_offset
        data[at:at + len(spec.original)] = spec.original
    return bytes(data)


class PatchFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="bottlepass-test-")
        self.path = Path(self.tmp.name) / "CrossOver"
        self.data = make_fixture()
        self.path.write_bytes(self.data)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_detects_original_state(self) -> None:
        rows = bp.inspect_binary(self.path)
        self.assertEqual({bp.CPU_NAMES[sl.cputype] for sl, _, _ in rows}, {"x86_64", "arm64"})
        self.assertTrue(all(state == "original" for _, _, state in rows))

    def test_dry_run_changes_nothing(self) -> None:
        msgs = bp.patch_binary(self.path, dry_run=True)
        self.assertEqual(len(msgs), 2)
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_patch_changes_only_expected_bytes(self) -> None:
        bp.patch_binary(self.path)
        patched = self.path.read_bytes()
        self.assertEqual(len(patched), len(self.data))
        changed = {i for i, (a, b) in enumerate(zip(self.data, patched)) if a != b}
        allowed: set[int] = set()
        for cpu, offset in ((bp.CPU_TYPE_X86_64, X86_OFFSET), (bp.CPU_TYPE_ARM64, ARM64_OFFSET)):
            spec = bp.PATCHES[cpu]
            start = offset + spec.rel_offset
            allowed.update(range(start, start + len(spec.original)))
        self.assertTrue(changed)
        self.assertTrue(changed <= allowed)
        self.assertTrue(all(state == "patched" for _, _, state in bp.inspect_binary(self.path)))

    def test_already_patched_source_is_reported(self) -> None:
        bp.patch_binary(self.path)
        with self.assertRaisesRegex(bp.BottlePassError, "already patched"):
            bp.patch_binary(self.path)

    def test_unknown_build_is_rejected_without_writing(self) -> None:
        data = bytearray(self.data)
        at = X86_OFFSET + bp.PATCHES[bp.CPU_TYPE_X86_64].rel_offset
        data[at] ^= 0xFF
        self.path.write_bytes(data)
        with self.assertRaisesRegex(bp.BottlePassError, "unexpected bytes"):
            bp.patch_binary(self.path)
        self.assertEqual(self.path.read_bytes(), data)

    def test_missing_architecture_is_rejected(self) -> None:
        data = bytearray(self.data)
        # Remove the arm64 record from the fat header.
        struct.pack_into(">IIIII", data, 28, 0, 0, 0, 0, 0)
        self.path.write_bytes(data)
        with self.assertRaisesRegex(bp.BottlePassError, "missing architecture"):
            bp.inspect_binary(self.path)

    def test_non_fat_input_is_rejected(self) -> None:
        self.path.write_bytes(b"\xcf\xfa\xed\xfe" + b"\x00" * 60)
        with self.assertRaisesRegex(bp.BottlePassError, "not a universal Mach-O"):
            bp.inspect_binary(self.path)


if __name__ == "__main__":
    unittest.main()
