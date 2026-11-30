#!/usr/bin/env python3
"""Build a ZIP with stable order, timestamps, permissions and compression."""

from pathlib import Path
import stat
import sys
import zipfile


def entry_name(root: Path, path: Path) -> str:
    relative = path.relative_to(root.parent).as_posix()
    return relative + "/" if path.is_dir() else relative


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit("usage: deterministic_zip.py SOURCE_DIRECTORY OUTPUT.zip")
    root = Path(sys.argv[1]).resolve()
    output = Path(sys.argv[2]).resolve()
    if not root.is_dir():
        raise SystemExit(f"source directory not found: {root}")
    paths = [root, *sorted(root.rglob("*"), key=lambda path: path.as_posix())]
    with zipfile.ZipFile(
        output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9,
    ) as archive:
        for path in paths:
            if path.is_symlink():
                raise SystemExit(f"symlinks are not allowed in the release: {path}")
            info = zipfile.ZipInfo(entry_name(root, path), (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            mode = path.stat().st_mode
            info.external_attr = (mode & 0xFFFF) << 16
            if path.is_dir():
                info.external_attr |= 0x10
                archive.writestr(info, b"")
            elif stat.S_ISREG(mode):
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
            else:
                raise SystemExit(f"unsupported release entry: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
