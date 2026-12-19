#!/usr/bin/env python3
"""BottlePass - build an independently runnable local copy for playing Windows games on a Mac.

The tool patches only the two architecture slices of the main executable's
-[CXApplication isDemo] getter, then ad-hoc signs the generated copy.
The source bundle is never modified.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

__version__ = "1.0.0"

SUPPORTED_APP_VERSION = "26.3.0.39832"
SUPPORTED_MAIN_SHA256 = "1d245f2f9f52bd56a120616fede8b1eb9cca9fa228319de04a2cbeabd8de7174"
SEARCH_DIRS = (Path("/Applications"), Path.home() / "Applications")
DEFAULT_OUTPUT = Path.home() / "Applications" / "BottlePass.app"
FAT_MAGIC = 0xCAFEBABE
FAT_CIGAM = 0xBEBAFECA
CPU_TYPE_X86_64 = 0x01000007
CPU_TYPE_ARM64 = 0x0100000C


class BottlePassError(RuntimeError):
    """User-facing build or verification error."""


@dataclass(frozen=True)
class SlicePatch:
    rel_offset: int
    original: bytes
    replacement: bytes
    label: str


@dataclass(frozen=True)
class FatSlice:
    cputype: int
    cpusubtype: int
    offset: int
    size: int
    align: int


# Verified against the universal 26.3.0.39832 main executable.
PATCHES = {
    CPU_TYPE_X86_64: SlicePatch(
        0x1EB75,
        bytes.fromhex("554889e5488b0568d40a000fbe04075dc3"),
        bytes.fromhex("31c0c3") + b"\x90" * 14,
        "x86_64 -[CXApplication isDemo]  ->  xor eax,eax; ret; nop...",
    ),
    CPU_TYPE_ARM64: SlicePatch(
        0x1D078,
        bytes.fromhex("48050090081985b900686838c0035fd6"),
        bytes.fromhex("00008052c0035fd61f2003d51f2003d5"),
        "arm64  -[CXApplication isDemo]  ->  mov w0,#0; ret; nop; nop",
    ),
}

CPU_NAMES = {CPU_TYPE_X86_64: "x86_64", CPU_TYPE_ARM64: "arm64"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_slices(data: bytes) -> list[FatSlice]:
    if len(data) < 8:
        raise BottlePassError("file is too small to be a universal Mach-O")
    magic, count = struct.unpack_from(">II", data, 0)
    if magic != FAT_MAGIC:
        if magic == FAT_CIGAM:
            raise BottlePassError("byte-swapped fat Mach-O is not supported")
        raise BottlePassError("main executable is not a universal Mach-O (fat header missing)")
    if not 1 <= count <= 32 or 8 + count * 20 > len(data):
        raise BottlePassError("invalid fat header")
    slices: list[FatSlice] = []
    for i in range(count):
        cputype, cpusubtype, offset, size, align = struct.unpack_from(">IIIII", data, 8 + i * 20)
        if offset + size > len(data):
            raise BottlePassError(f"fat slice {i} extends beyond end of file")
        slices.append(FatSlice(cputype, cpusubtype, offset, size, align))
    return slices


def inspect_binary(binary: Path) -> list[tuple[FatSlice, SlicePatch, str]]:
    """Return (slice, patch, state) where state is 'original' or 'patched'."""
    data = binary.read_bytes()
    slices = read_slices(data)
    by_cpu = {s.cputype: s for s in slices}
    missing = [CPU_NAMES[cpu] for cpu in PATCHES if cpu not in by_cpu]
    if missing:
        raise BottlePassError("missing architecture slice(s): " + ", ".join(missing))

    result = []
    for cpu, spec in PATCHES.items():
        sl = by_cpu[cpu]
        at = sl.offset + spec.rel_offset
        if at < sl.offset or at + len(spec.original) > sl.offset + sl.size:
            raise BottlePassError(f"{CPU_NAMES[cpu]}: patch site outside slice")
        cur = data[at:at + len(spec.original)]
        if cur == spec.original:
            state = "original"
        elif cur == spec.replacement:
            state = "patched"
        else:
            raise BottlePassError(
                f"{CPU_NAMES[cpu]}: unexpected bytes at thin offset {spec.rel_offset:#x}\n"
                f"  found:    {cur.hex()}\n"
                f"  expected: {spec.original.hex()}\n"
                "This build is not a supported 26.3.0.39832 main executable "
                "or was already modified by another tool."
            )
        result.append((sl, spec, state))
    return result


def patch_binary(binary: Path, dry_run: bool = False) -> list[str]:
    data = bytearray(binary.read_bytes())
    slices = read_slices(data)
    by_cpu = {s.cputype: s for s in slices}
    missing = [CPU_NAMES[cpu] for cpu in PATCHES if cpu not in by_cpu]
    if missing:
        raise BottlePassError("missing architecture slice(s): " + ", ".join(missing))

    messages: list[str] = []
    for cpu, spec in PATCHES.items():
        sl = by_cpu[cpu]
        at = sl.offset + spec.rel_offset
        if at < sl.offset or at + len(spec.original) > sl.offset + sl.size:
            raise BottlePassError(f"{CPU_NAMES[cpu]}: patch site outside slice")
        cur = bytes(data[at:at + len(spec.original)])
        if cur != spec.original:
            if cur == spec.replacement:
                raise BottlePassError(
                    f"{CPU_NAMES[cpu]} is already patched in the source bundle; "
                    "pass the original application bundle instead."
                )
            raise BottlePassError(
                f"{CPU_NAMES[cpu]}: unexpected bytes at thin offset {spec.rel_offset:#x}; "
                "unsupported original application build.\n"
                f"  found:    {cur.hex()}\n"
                f"  expected: {spec.original.hex()}"
            )
        if not dry_run:
            data[at:at + len(spec.replacement)] = spec.replacement
        messages.append(
            f"{'would patch' if dry_run else 'patched'} {spec.label} "
            f"(thin {spec.rel_offset:#x}, fat {at:#x})"
        )
    if not dry_run:
        binary.write_bytes(data)
    return messages


def run(cmd: list[str], *, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, text=True, capture_output=capture)
    if check and proc.returncode != 0:
        raise BottlePassError(
            f"command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"{proc.stdout or ''}{proc.stderr or ''}".rstrip()
        )
    return proc


def require_macos() -> None:
    if sys.platform != "darwin":
        raise BottlePassError("build and verify require macOS")


def source_version(app: Path) -> str | None:
    try:
        with (app / "Contents" / "Info.plist").open("rb") as fh:
            info = plistlib.load(fh)
        return str(info.get("CFBundleVersion", ""))
    except Exception:
        return None


def main_executable(app: Path) -> Path:
    """Locate the bundle's main executable without depending on its name."""
    try:
        with (app / "Contents" / "Info.plist").open("rb") as fh:
            info = plistlib.load(fh)
        name = info.get("CFBundleExecutable")
        if name:
            candidate = app / "Contents" / "MacOS" / str(name)
            if candidate.is_file():
                return candidate
    except Exception:
        pass
    macos = app / "Contents" / "MacOS"
    if macos.is_dir():
        for candidate in sorted(macos.iterdir()):
            if candidate.is_file():
                try:
                    with candidate.open("rb") as fh:
                        if fh.read(4) == b"\xca\xfe\xba\xbe":
                            return candidate
                except OSError:
                    pass
    raise BottlePassError(f"source application executable not found in: {app}")


def find_source_app(explicit: str | None) -> Path:
    """Return the explicitly supplied app or auto-detect a supported original app."""
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("BOTTLEPASS_SOURCE")
    if env:
        return Path(env).expanduser()
    candidates: list[Path] = []
    for root in SEARCH_DIRS:
        if not root.is_dir():
            continue
        for app in sorted(root.glob("*.app")):
            try:
                if source_version(app) != SUPPORTED_APP_VERSION:
                    continue
                rows = inspect_binary(main_executable(app))
                if all(state == "original" for _, _, state in rows):
                    candidates.append(app)
            except Exception:
                continue
    if not candidates:
        raise BottlePassError(
            f"未找到受支持的原始应用（版本 {SUPPORTED_APP_VERSION}）；"
            "请用 --source 指定 .app 路径"
        )
    return candidates[0]


def copy_bundle(src: Path, dst: Path) -> None:
    try:
        run(["cp", "-cR", str(src), str(dst)])
    except BottlePassError:
        if dst.exists():
            shutil.rmtree(dst)
        run(["cp", "-a", str(src), str(dst)])


def sign_copy(out: Path, binary: Path) -> None:
    entitlements = ""
    proc = subprocess.run(
        ["codesign", "-d", "--entitlements", ":-", str(binary)],
        text=True, capture_output=True,
    )
    if proc.returncode == 0 and "<?xml" in proc.stdout:
        entitlements = proc.stdout

    with tempfile.TemporaryDirectory(prefix="bottlepass-") as td:
        ent_file = Path(td) / "entitlements.plist"
        if entitlements:
            ent_file.write_text(entitlements, encoding="utf-8")

        # Remove the original vendor signature and apply an ad-hoc signature to
        # the modified executable first.
        run(["codesign", "--force", "--sign", "-", str(binary)])

        cmd = ["codesign", "--force", "--options", "runtime"]
        if entitlements:
            cmd += ["--entitlements", str(ent_file)]
        cmd += ["--sign", "-", str(out)]
        try:
            run(cmd)
        except BottlePassError as exc:
            msg = str(exc)
            if "detritus" in msg.lower() or "resource fork" in msg.lower():
                msg += (
                    "\nHint: this usually happens when the output is inside an "
                    "iCloud/FileProvider-synced folder such as ~/Documents. "
                    "Use the default ~/Applications/BottlePass.app location."
                )
            raise BottlePassError(msg) from None

    run(["codesign", "--verify", "--deep", "--strict", str(out)])


def cmd_doctor(args: argparse.Namespace) -> int:
    print(f"BottlePass {__version__}")
    print(f"platform: {sys.platform}")
    require_macos()

    src = find_source_app(args.source)
    binary = main_executable(src)
    print(f"source: {src}")

    version = source_version(src)
    print(f"source version: {version or 'unknown'} (supported: {SUPPORTED_APP_VERSION})")
    if version != SUPPORTED_APP_VERSION:
        raise BottlePassError("unsupported source application version")

    digest = sha256_file(binary)
    print(f"main SHA-256: {digest}")
    print(f"reference:    {SUPPORTED_MAIN_SHA256} ({'match' if digest == SUPPORTED_MAIN_SHA256 else 'different'})")

    for sl, spec, state in inspect_binary(binary):
        print(f"{CPU_NAMES[sl.cputype]:>6}: {state} at thin offset {spec.rel_offset:#x}")

    proc = run(["codesign", "--verify", "--deep", "--strict", str(src)], check=False)
    print("source signature:", "valid" if proc.returncode == 0 else "not valid")
    print("codesign tool:", shutil.which("codesign") or "missing")
    print(f"default output: {DEFAULT_OUTPUT}")
    print("ready" if all(s == 'original' for _, _, s in inspect_binary(binary)) else "source is already patched")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    require_macos()
    src = find_source_app(args.source)
    out = Path(args.output).expanduser()
    src_binary = main_executable(src)
    binary_rel = src_binary.relative_to(src)
    try:
        same = src.resolve() == out.resolve()
    except OSError:
        same = False
    if same:
        raise BottlePassError("output path conflicts with source; choose a separate destination")

    version = source_version(src)
    if version != SUPPORTED_APP_VERSION:
        raise BottlePassError(
            f"unsupported source application version: {version or 'unknown'} "
            f"(expected {SUPPORTED_APP_VERSION})"
        )

    print(f"[1/4] checking source: {src}")
    for sl, spec, state in inspect_binary(src_binary):
        if state != "original":
            raise BottlePassError(f"{CPU_NAMES[sl.cputype]} source is already patched")
        print(f"      {CPU_NAMES[sl.cputype]}: original getter bytes verified")

    if args.dry_run:
        patch_binary(src_binary, dry_run=True)
        print(f"[dry-run] would create {out}")
        return 0

    if out.exists():
        if not args.force:
            raise BottlePassError(f"output exists: {out} (use --force to replace it)")
        print(f"[2/4] replacing existing output: {out}")
        shutil.rmtree(out)
    else:
        print(f"[2/4] copying bundle to: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    copy_bundle(src, out)

    out_binary = out / binary_rel
    try:
        os.chmod(out_binary, out_binary.stat().st_mode | 0o200)
    except OSError:
        pass
    # Clone/copy inside iCloud-managed folders can attach FinderInfo/fileprovider
    # xattrs, which codesign rejects as detritus. Clear them before signing.
    subprocess.run(["xattr", "-cr", str(out)], capture_output=True)

    print("[3/4] patching isDemo gate")
    for line in patch_binary(out_binary):
        print("      " + line)

    print("[4/4] ad-hoc signing and verifying")
    sign_copy(out, out_binary)
    print()
    print(f"ready: {out}")
    print(f"binary SHA-256: {sha256_file(out_binary)}")
    print(f"launch: open -na {out}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    require_macos()
    app = Path(args.app).expanduser()
    binary = main_executable(app)

    rows = inspect_binary(binary)
    for sl, spec, state in rows:
        print(f"{CPU_NAMES[sl.cputype]:>6}: {state} @ thin {spec.rel_offset:#x}")
        if state != "patched":
            raise BottlePassError(f"{CPU_NAMES[sl.cputype]} getter is not patched")
    run(["codesign", "--verify", "--deep", "--strict", str(app)])
    print("signature: valid")
    print(f"SHA-256: {sha256_file(binary)}")
    print("OK")
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    out = Path(args.app).expanduser()
    if not out.exists():
        print(f"nothing to remove: {out}")
        return 0
    if not args.yes:
        raise BottlePassError(f"refusing to delete {out} without --yes")
    shutil.rmtree(out)
    print(f"removed: {out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bottlepass",
        description="Build an independently runnable local copy for playing Windows games on a Mac.",
    )
    parser.add_argument("--version", action="version", version=f"BottlePass {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", help="check source bundle and environment")
    p.add_argument("--source", default=None, help="original application bundle (auto-detected when omitted)")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("build", help="create patched, ad-hoc signed copy")
    p.add_argument("--source", default=None, help="original application bundle (auto-detected when omitted)")
    p.add_argument("--output", default=str(DEFAULT_OUTPUT), help="where to create BottlePass.app")
    p.add_argument("--force", action="store_true", help="replace an existing output bundle")
    p.add_argument("--dry-run", action="store_true", help="only validate source and patch plan")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("verify", help="verify patched instructions and signature")
    p.add_argument("--app", default=str(DEFAULT_OUTPUT))
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("remove", help="delete a generated BottlePass.app")
    p.add_argument("--app", default=str(DEFAULT_OUTPUT))
    p.add_argument("--yes", action="store_true", help="confirm deletion")
    p.set_defaults(func=cmd_remove)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except BottlePassError as exc:
        print(f"bottlepass: error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("bottlepass: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
