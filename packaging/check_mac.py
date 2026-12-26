#!/usr/bin/env python3
"""Looks at a Mac download without a Mac: is everything for the right kind of Mac, does every program and library find what it needs, in the app or in macOS itself,
and is it signed?   check_mac.py OpenVega.app arm64 | x86_64"""
import plistlib
import struct
import sys
from pathlib import Path

KINDS = {"arm64": 0x0100000C, "x86_64": 0x01000007}
LIBRARY, WEAK, ALSO, OWN_NAME, RPATH, SIGNATURE, MINIMUM, OLD_MINIMUM = 0xC, 0x80000018, 0x8000001F, 0xD, 0x8000001C, 0x1D, 0x32, 0x24


def piece(data, kind):
    """The part of a file that is for this kind of Mac, or nothing."""
    if data[:4] == b"\xca\xfe\xba\xbe":  # several in one
        for n in range(struct.unpack_from(">I", data, 4)[0]):
            which, _, at, size, _ = struct.unpack_from(">5I", data, 8 + 20 * n)
            if which == KINDS[kind]:
                return data[at:at + size]
        return None
    return data if struct.unpack_from("<I", data, 4)[0] == KINDS[kind] else None


def look(data):
    """What it needs, where it looks for that, whether it is signed, and the oldest macOS it runs on."""
    needs, rpaths, signed, oldest, at = [], [], False, "", 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        text = lambda: data[at + struct.unpack_from("<I", data, at + 8)[0]:at + size].split(b"\0")[0].decode()
        if command in (LIBRARY, ALSO):
            needs.append(text())
        elif command == RPATH:
            rpaths.append(text())
        elif command == SIGNATURE:
            signed = True
        elif command in (MINIMUM, OLD_MINIMUM):
            number = struct.unpack_from("<I", data, at + (12 if command == MINIMUM else 8))[0]
            oldest = f"{number >> 16}.{number >> 8 & 255}"
        at += size
    return needs, rpaths, signed, oldest


app, kind = Path(sys.argv[1]).resolve(), sys.argv[2]
wrong, count, newest = [], 0, (0, 0)
for path in sorted(p for p in app.rglob("*") if p.is_file() and not p.is_symlink()):
    data = path.read_bytes()
    if data[:4] not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
        continue
    count += 1
    data, name = piece(data, kind), path.relative_to(app)
    if data is None:
        wrong.append(f"{name} is not for {kind}")
        continue
    needs, rpaths, signed, oldest = look(data)
    newest = max(newest, tuple(map(int, oldest.split("."))) if oldest else (0, 0))
    here = lambda text: Path(text.replace("@loader_path", str(path.parent)).replace("@executable_path", str(app / "Contents/MacOS")))
    for need in needs:
        if need.startswith(("/usr/lib/", "/System/Library/")):
            continue
        places = [here(r) / need.removeprefix("@rpath/") for r in rpaths] if need.startswith("@rpath/") else [here(need)]
        if not any(place.exists() for place in places):
            wrong.append(f"{name} needs {need}")
    if not signed and kind == "arm64":  # those Macs run nothing that isn't
        wrong.append(f"{name} is not signed")
about = plistlib.loads((app / "Contents/Info.plist").read_bytes())
if not (app / "Contents/MacOS" / about["CFBundleExecutable"]).exists():
    wrong.append("Info.plist names a program that isn't there")
if newest > tuple(map(int, about["LSMinimumSystemVersion"].split("."))):
    wrong.append(f"A part needs macOS {newest[0]}.{newest[1]}, but the app says {about['LSMinimumSystemVersion']}")
if not (app / "Contents/_CodeSignature/CodeResources").exists():
    wrong.append("The app is not signed as a whole")
print(f"{count} files for {kind} looked at")
print("\n".join(wrong) or "everything they need is there")
sys.exit(bool(wrong))
