"""Pages from OpenVega's GitHub page, and files it needs once, checked before they are used."""
import hashlib
import http.client
import threading
import urllib.request

GITHUB, RAW = "https://github.com/RealAmodal/OpenVega/blob/main/", "https://raw.githubusercontent.com/RealAmodal/OpenVega/main/"
HELP_FILE, STATUS_FILE = "openvega/data/help.md", "PROGRESS.md"  # where they are in the repository
LARGEST = 2_000_000  # bytes, of a page


def fetch(loop, name, then, raw=None, seconds=8, picture=False):
    """The newest copy of a page, or of a picture on it. then: told its text or the picture's bytes, or None."""
    def work():
        try:
            ask = urllib.request.Request((raw or RAW) + name, headers={"Cache-Control": "no-cache", "User-Agent": "OpenVega"})
            with urllib.request.urlopen(ask, timeout=seconds) as answer:
                words = answer.read(LARGEST)
            words = words if picture else words.decode("utf-8", "replace")
        except (OSError, http.client.HTTPException, ValueError):
            words = None
        loop.soon(lambda: then(words))
    threading.Thread(target=work, daemon=True).start()


def right(path, size, sha256):
    """Is this the file that belongs here, all of it?"""
    if not path.is_file() or path.stat().st_size != size:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return digest.hexdigest() == sha256


class Damaged(Exception):
    """What came in is not the file that was asked for."""


def download(url, path, size, sha256, far=lambda part: None, stopped=lambda: False):
    """One file, kept only when it is the right one. OSError or HTTPException: it could not be downloaded. far: told how much of it there is, from 0 to 1."""
    if right(path, size, sha256):
        return path
    draft = path.with_name(path.name + ".part")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "OpenVega"}), timeout=20) as source, draft.open("wb") as out:
            have = 0
            while block := source.read(1 << 18):
                if stopped():
                    raise InterruptedError("Stopped.")
                out.write(block)
                have += len(block)
                far(min(have / size, 1))
        if not right(draft, size, sha256):
            raise Damaged("The download is damaged. Download it again.")
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)
    return path
