"""In-app updater: finds a newer release on GitHub, downloads it and replaces this install. User data (device names, saved devices, settings) is stored outside the install folder and is not touched."""
import hashlib
import http.client
import json
import os
import re
import shutil
import threading
import zipfile

from openvega import HOME, VERSION
from openvega.core import web

APP = HOME.parent
NEW, OLD = APP / ".update-new", APP / ".update-old"
API = "https://api.github.com/repos/RealAmodal/OpenVega/"
SUMS = APP / "SHA256SUMS"  # SHA-256 of every file as shipped, written by packaging/build.py
BACKUP = APP / f"backup-{VERSION}"  # where the current install is moved when it has local changes and gets updated


def number(release):
    return [int(n) for n in re.findall(r"\d+", release["tag_name"])]


def download(release):
    """Return the Linux asset of a release, or None."""
    return next((a for a in release["assets"] if a["name"].endswith("-Linux.zip")), None)


def newer(releases):
    """Return (release to offer, pre-release to list in Settings only). An install that is itself a pre-release is offered pre-releases; a stable install is only offered stable releases."""
    mine = next((r for r in releases if r["tag_name"] == "v" + VERSION), {"prerelease": True})
    found = sorted((r for r in releases if number(r) > number({"tag_name": VERSION}) and download(r)), key=number)
    offered = [r for r in found if mine["prerelease"] or not r["prerelease"]]
    rest = [r for r in found if r not in offered and (not offered or number(r) > number(offered[-1]))]
    return offered[-1] if offered else None, rest[-1] if rest else None


def look(loop, then):
    if not (APP / ".git").exists():  # a Git checkout is updated with Git instead
        web.fetch(loop, "releases", lambda words: words and then(*newer(json.loads(words))), API)


def get(loop, release, then):
    """Download, verify and unpack a release into NEW on a worker thread. Calls then(error) when done; error is empty on success."""
    def work():
        try:
            shutil.rmtree(NEW, ignore_errors=True)
            NEW.mkdir()
            about = download(release)
            packed = web.download(about["browser_download_url"], NEW / about["name"], about["size"], about["digest"].removeprefix("sha256:"))
            with zipfile.ZipFile(packed) as files:
                for one in files.infolist():
                    path = files.extract(one, NEW)
                    if one.external_attr >> 16:  # zipfile does not restore file permissions, such as the executable bit
                        os.chmod(path, one.external_attr >> 16)
            wrong = ""
        except (OSError, http.client.HTTPException, web.Damaged, zipfile.BadZipFile) as why:
            wrong = str(why)
        loop.soon(lambda: then(wrong))
    threading.Thread(target=work, daemon=True).start()


def changed():
    """Return the files of this install that were modified or added since it was built. An update replaces all of them."""
    if not SUMS.exists():
        return []
    came = dict(line.split("  ", 1)[::-1] for line in SUMS.read_text(encoding="utf-8").splitlines())
    tops = [APP / top for top in {name.split("/")[0] for name in came}]
    here = [one for top in tops for one in ([top] if top.is_file() else top.rglob("*")) if one.is_file() and "__pycache__" not in one.parts]
    return sorted(name for one in here if came.get(name := one.relative_to(APP).as_posix()) != hashlib.sha256(one.read_bytes()).hexdigest())


def put():
    """Swap the unpacked release into place. If any file cannot be moved, everything is rolled back. An install with local changes is kept in BACKUP."""
    keep = changed()
    shutil.rmtree(OLD, ignore_errors=True)
    OLD.mkdir()
    parts = [(new, APP / new.name, OLD / new.name) for folder in NEW.iterdir() if folder.is_dir() for new in folder.iterdir()]
    try:
        for new, here, old in parts:
            if here.exists():
                here.rename(old)
            new.rename(here)
        if keep:
            shutil.rmtree(BACKUP, ignore_errors=True)
            OLD.rename(BACKUP)
    except OSError:
        for new, here, old in parts:
            if here.exists() and not new.exists():
                here.rename(new)
            if old.exists():
                old.rename(here)
        raise
    finally:
        shutil.rmtree(NEW, ignore_errors=True)
        shutil.rmtree(OLD, ignore_errors=True)
