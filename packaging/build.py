#!/usr/bin/env python3
"""Builds the download for a system, from any computer:  python3 packaging/build.py windows | mac-arm64 | mac-intel | linux

Nothing of OpenVega itself is compiled: a download is Python, Qt and OpenVega's own files, the same ones for every system. What is not ours is in parts.json, each
with its checksum. Two builds of the same files are the same, byte for byte."""
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT, OUT = HERE.parent, HERE.parent / "build"
KEPT = Path(os.environ.get("OPENVEGA_PARTS") or OUT / "parts")
VERSION = re.search(r'^VERSION = "(.+)"', (ROOT / "openvega/__init__.py").read_text(encoding="utf-8"), re.M)[1]
PARTS = json.loads((HERE / "parts.json").read_text())
QT = "QtCore", "QtGui", "QtWidgets", "QtNetwork", "QtSvg"  # what the window uses of Qt, and what Qt needs for that
STAMP = (2026, 1, 1, 0, 0, 0)  # every file gets this time, or two builds would never be the same
NOT_NEEDED = r"(^|/)(test|tests|idlelib|tkinter|turtledemo|ensurepip|lib2to3|pydoc_data|pip|pip-.*|setuptools|setuptools-.*|config-3.*|tcl.*|tk.*|_tkinter.*|include|libs|share|Scripts|__pycache__)(/|$)"


def part(system, name):
    """One thing that isn't ours, from last time or downloaded now."""
    url, wanted = PARTS[system][name]
    path = KEPT / wanted[:12] / urllib.parse.unquote(url.rsplit("/", 1)[1])
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        draft = path.with_name(path.name + ".part")
        print("Downloading", path.name, flush=True)
        urllib.request.urlretrieve(url, draft)
        draft.replace(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != wanted:
        path.unlink()
        sys.exit(f"{path.name} is not the file that belongs here. Try again.")
    return path


def unpack_python(system, to):
    to.mkdir(parents=True)
    with tarfile.open(part(system, "python")) as whole:
        for one in whole:
            one.name = one.name.removeprefix("python").lstrip("/")
            if one.name and not re.search(NOT_NEEDED, one.name):
                whole.extract(one, to, filter="tar")


def unpack_wheels(system, to, keep):
    """keep: which files of PyQt5 and Qt are used."""
    for name in ("PyQt5", "Qt", "sip", "pyserial"):
        with zipfile.ZipFile(part(system, name)) as whole:
            for one in whole.infolist():
                if one.is_dir() or name in ("PyQt5", "Qt") and ".dist-info/" not in one.filename and not keep(one.filename):
                    continue
                path = to / one.filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(whole.read(one))
                if one.external_attr >> 16 & 0o111:
                    path.chmod(0o755)


def ours(to):
    """OpenVega itself, the same for every system."""
    shutil.copytree(ROOT / "openvega", to / "openvega", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "source", "build.sh"))
    (to / "esp32-s3").mkdir()
    shutil.copy(ROOT / "esp32-s3/openvega-esp32-s3.bin", to / "esp32-s3")


def papers(to):
    for name in ("LICENSE", "THIRD-PARTY.md"):
        shutil.copy(ROOT / name, to / name)


def zipped(folder, path):
    """In a fixed order, with fixed times. Links, and what may be run, stay as they are."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as whole:
        for one in sorted(folder.rglob("*")):
            if one.is_dir() and not one.is_symlink():
                continue
            entry = zipfile.ZipInfo(one.relative_to(folder.parent).as_posix(), STAMP)
            entry.create_system, entry.compress_type = 3, zipfile.ZIP_DEFLATED
            entry.external_attr = (0o120777 if one.is_symlink() else 0o100755 if os.access(one, os.X_OK) else 0o100644) << 16
            whole.writestr(entry, os.readlink(one) if one.is_symlink() else one.read_bytes())
    print(f"{path.name}  {path.stat().st_size / 1e6:.0f} MB  {hashlib.sha256(path.read_bytes()).hexdigest()}")


def empty(name):
    folder = OUT / name
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    return folder


def picture(size):
    """OpenVega's logo as a PNG. For this the computer that builds needs PyQt5."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtCore import QBuffer
    from PyQt5.QtGui import QGuiApplication, QIcon
    picture.app = QGuiApplication.instance() or QGuiApplication([])
    image, buffer = QIcon(str(ROOT / "openvega/logo/OpenVega-Rounded.svg")).pixmap(size, size).toImage(), QBuffer()
    if image.width() != size:
        sys.exit("Qt could not draw the logo.")
    buffer.open(QBuffer.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


# Linux
def linux():
    """Only OpenVega's own files: every Linux has Python, and OpenVega asks to install PyQt5 when it isn't there."""
    to = empty(f"OpenVega-{VERSION}-Linux")
    ours(to)
    shutil.copy(ROOT / "openvega_gui.py", to)
    (to / "openvega_gui.py").chmod(0o755)
    papers(to)
    sums(to)
    zipped(to, OUT / f"{to.name}.zip")


def sums(to):
    """Write SHA256SUMS for the package, so the updater can detect locally modified files. To verify by hand: sha256sum -c SHA256SUMS"""
    lines = [f"{hashlib.sha256(one.read_bytes()).hexdigest()}  {one.relative_to(to).as_posix()}\n" for one in sorted(to.rglob("*")) if one.is_file()]
    (to / "SHA256SUMS").write_text("".join(lines), encoding="utf-8")


# Windows
def ico(path):
    sizes = 16, 24, 32, 48, 64, 128, 256
    images, rows, at = [picture(size) for size in sizes], b"", 6 + 16 * len(sizes)
    for size, image in zip(sizes, images):
        rows += bytes([size % 256, size % 256, 0, 0, 1, 0, 32, 0]) + len(image).to_bytes(4, "little") + at.to_bytes(4, "little")
        at += len(image)
    path.write_bytes(b"\0\0\1\0" + len(sizes).to_bytes(2, "little") + rows + b"".join(images))


def launcher(to, made):
    """OpenVega.exe"""
    ico(made / "openvega.ico")
    number = ",".join((VERSION.split(".") + ["0"] * 4)[:4])
    (made / "openvega.rc").write_text(f'''1 ICON "openvega.ico"
1 24 "openvega.manifest"
1 VERSIONINFO FILEVERSION {number} PRODUCTVERSION {number}
{{ BLOCK "StringFileInfo" {{ BLOCK "040904B0" {{ VALUE "FileDescription", "OpenVega"
VALUE "ProductName", "OpenVega"
VALUE "ProductVersion", "{VERSION}" }} }}
BLOCK "VarFileInfo" {{ VALUE "Translation", 0x409, 1200 }} }}
''')
    shutil.copy(ROOT / "windows/launcher/openvega.manifest", made)
    dll = next((to / "python").glob("python3??.dll")).name
    subprocess.run(["x86_64-w64-mingw32-windres", "openvega.rc", "-O", "coff", "-o", "openvega.res"], cwd=made, check=True)
    subprocess.run(["x86_64-w64-mingw32-gcc", "-municode", "-mwindows", "-O2", "-s", "-Wl,--no-insert-timestamp", f'-DPYTHON_DLL=L"{dll}"', "-o", str(to / "OpenVega.exe"),
                    str(ROOT / "windows/launcher/openvega.c"), "openvega.res"], cwd=made, check=True)


def windows():
    to, made = empty(f"OpenVega-{VERSION}-Windows"), empty("windows")
    unpack_python("windows", to / "python")
    for name in ("python.exe", "pythonw.exe"):  # OpenVega.exe is the only one to start
        (to / "python" / name).unlink()
    dlls = {f"Qt5{name[2:]}.dll" for name in QT} | {"libEGL.dll", "libGLESv2.dll", "d3dcompiler_47.dll", "msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"}
    plugins = {"platforms/qwindows.dll", "platforms/qoffscreen.dll", "imageformats/qsvg.dll", "iconengines/qsvgicon.dll", "styles/qwindowsvistastyle.dll"}

    def keep(name):
        inside = name.removeprefix("PyQt5/")
        if inside.startswith("Qt5/bin/"):
            return inside.rsplit("/", 1)[1] in dlls
        return inside.removeprefix("Qt5/plugins/") in plugins or inside in {"__init__.py", *(f"{one}.pyd" for one in QT)}
    unpack_wheels("windows", to / "python/Lib/site-packages", keep)
    ours(to)
    programs = to / "programs"
    programs.mkdir()
    with zipfile.ZipFile(part("windows", "adb")) as whole:
        for name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "NOTICE.txt"):
            (programs / name.replace("NOTICE", "adb-NOTICE")).write_bytes(whole.read("platform-tools/" + name))
    helper = ROOT / "windows/hotspot"
    subprocess.run(["cargo", "build", "--release", "--locked", "--quiet", "--target", "x86_64-pc-windows-gnu"], cwd=helper, check=True,
                   env={**os.environ, "RUSTFLAGS": f"--remap-path-prefix={Path.home()}=/build"})  # or this computer's folder names are in it
    shutil.copy(helper / "target/x86_64-pc-windows-gnu/release/openvega-hotspot.exe", programs)
    launcher(to, made)
    papers(to)
    zipped(to, OUT / f"OpenVega-{VERSION}-Windows.zip")


# macOS
LLD = next((path for path in ("ld64.lld", *(f"/usr/lib/llvm-{n}/bin/ld64.lld" for n in range(30, 13, -1))) if shutil.which(path)), "ld64.lld")


def icns(path):
    images = b""
    for kind, size in (("ic11", 32), ("ic12", 64), ("ic07", 128), ("ic08", 256), ("ic09", 512), ("ic10", 1024)):
        image = picture(size)
        images += kind.encode() + (len(image) + 8).to_bytes(4, "big") + image
    path.write_bytes(b"icns" + (len(images) + 8).to_bytes(4, "big") + images)


def mac(system):
    kind = {"mac-arm64": "arm64", "mac-intel": "x86_64"}[system]
    folder, made = empty(f"OpenVega-{VERSION}-{'Mac' if kind == 'arm64' else 'Mac-Intel'}"), empty(system)
    inside = folder / "OpenVega.app/Contents"
    resources, programs = inside / "Resources", inside / "Resources/programs"
    (inside / "MacOS").mkdir(parents=True)
    unpack_python(system, resources / "python")
    shutil.rmtree(resources / "python/bin")  # MacOS/OpenVega is the only one to start
    libraries = {f"{name}.framework" for name in (*QT, "QtDBus", "QtPrintSupport")}  # the last two: macOS's own part of Qt wants them
    plugins = {"platforms/libqcocoa.dylib", "platforms/libqoffscreen.dylib", "imageformats/libqsvg.dylib", "iconengines/libqsvgicon.dylib", "styles/libqmacstyle.dylib"}

    def keep(name):
        file = name.removeprefix("PyQt5/")
        if file.startswith("Qt5/lib/"):
            return file.split("/")[2] in libraries and "/Headers/" not in file
        return file.removeprefix("Qt5/plugins/") in plugins or file in {"__init__.py", *(f"{one}.abi3.so" for one in QT)}
    unpack_wheels(system, next((resources / "python/lib").glob("python3.*")) / "site-packages", keep)
    ours(resources)
    programs.mkdir()
    with zipfile.ZipFile(part(system, "adb")) as whole:
        for name in ("adb", "NOTICE.txt"):
            (programs / name.replace("NOTICE", "adb-NOTICE")).write_bytes(whole.read("platform-tools/" + name))
    (programs / "adb").chmod(0o755)
    icns(resources / "openvega.icns")
    (inside / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "OpenVega", "CFBundleDisplayName": "OpenVega", "CFBundleExecutable": "OpenVega", "CFBundleIdentifier": "io.github.realamodal.openvega", "CFBundleIconFile": "openvega",
        "CFBundlePackageType": "APPL", "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION, "LSMinimumSystemVersion": "11.0", "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False, "LSApplicationCategoryType": "public.app-category.utilities"}))
    library = next((resources / "python/lib").glob("libpython3.*.dylib")).stem.removeprefix("lib")
    subprocess.run(["clang", "-target", f"{kind}-apple-macos11", "-ffreestanding", "-fno-stack-protector", "-O2", f'-DPYTHON_LIBRARY="{library}"', "-c", str(ROOT / "mac/openvega.c"), "-o", str(made / "openvega.o")], check=True)
    subprocess.run([LLD, "-arch", kind, "-platform_version", "macos", "11.0", "14.0", "-o", str(inside / "MacOS/OpenVega"), str(made / "openvega.o"), str(ROOT / "mac/libsystem.tbd")], check=True)
    papers(resources)
    sign(folder / "OpenVega.app")
    zipped(folder / "OpenVega.app", OUT / f"{folder.name}.zip")


def sign(app):
    """Without a paid Apple account nobody vouches for the app, so macOS asks people to allow it once. It only offers that when the app is signed as a whole."""
    tool = shutil.which("codesign")
    command = [tool, "--force", "--deep", "--sign", "-", str(app)] if tool else [shutil.which("rcodesign") or "rcodesign", "sign", str(app)]
    try:
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except FileNotFoundError:
        print("Not signed: it needs codesign, or rcodesign (cargo install apple-codesign). macOS will call this app damaged.")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    {"linux": linux, "windows": windows, "mac-arm64": lambda: mac("mac-arm64"), "mac-intel": lambda: mac("mac-intel")}[sys.argv[1]]()
