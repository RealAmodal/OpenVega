"""Fetches a program OpenVega only needs now and then:  python3 -m openvega.core.bring esptool

Linux installs it as a package. Windows and macOS get the one its makers publish, which is only kept when it is exactly the one named here."""
import io
import platform
import stat
import sys
import tarfile
import zipfile

from openvega.core import web
from openvega.system import here as system

ESPTOOL = "https://github.com/espressif/esptool/releases/download/v5.7.0/esptool-v5.7.0-"
FILES = {  # {program: {computer: (address, bytes, sha256)}}
    "esptool": {"windows": (ESPTOOL + "windows-amd64.zip", 64863105, "c97911246149141eab535b3a6dd5367cd3c16ba17098bce27ac6af780708c9e9"),
                "mac-arm64": (ESPTOOL + "macos-arm64.tar.gz", 62882130, "91ed98320f1f591ba9c2895bf3b85bdda1a64542447fc314547dbd67cd43623c"),
                "mac-intel": (ESPTOOL + "macos-amd64.tar.gz", 62205477, "a4774eb68d458e8159e3035fd0c4a18542b7fca5bd06482cf258b33f587a77a9")}}


def computer():
    return "windows" if system.NAME == "Windows" else "mac-arm64" if platform.machine() == "arm64" else "mac-intel"


def place(name):
    """Where it goes, and where it is looked for."""
    return system.data() / "programs" / (name + ".exe" * (system.NAME == "Windows"))


def bring(name):
    address, size, sha256 = FILES[name][computer()]
    to = place(name)
    packed = web.download(address, to.parent / address.rsplit("/", 1)[1], size, sha256)
    if packed.suffix == ".zip":
        with zipfile.ZipFile(packed) as whole:
            data = whole.read(next(one for one in whole.namelist() if one.endswith("/" + to.name)))
    else:
        with tarfile.open(packed) as whole:
            data = whole.extractfile(next(one for one in whole if one.isfile() and one.name.endswith("/" + to.name))).read()
    draft = to.with_suffix(".new")
    with io.FileIO(draft, "w") as out:
        out.write(data)
    draft.chmod(draft.stat().st_mode | stat.S_IXUSR)
    draft.replace(to)
    packed.unlink()


if __name__ == "__main__":
    for word in sys.argv[1:]:
        bring(word)
