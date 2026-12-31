"""Updater: which release is offered on which track, and replacing the files."""
import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openvega.core import update


def release(version, early):
    return {"tag_name": "v" + version, "prerelease": early, "assets": [{"name": f"OpenVega-{version}-Linux.zip"}]}


def offered(mine, *releases):
    with mock.patch.object(update, "VERSION", mine):
        return tuple(r and r["tag_name"][1:] for r in update.newer(list(releases)))


class Offer(unittest.TestCase):
    old, normal, early = release("0.2.0", True), release("0.3.0", False), release("0.4.0", True)

    def test_offer_on_pre_release(self):
        self.assertEqual(offered("0.2.0", self.old), (None, None))
        self.assertEqual(offered("0.2.0", self.normal, self.old), ("0.3.0", None))
        self.assertEqual(offered("0.2.0", self.early, self.normal, self.old), ("0.4.0", None))

    def test_offer_on_stable_release(self):
        self.assertEqual(offered("0.3.0", self.early, self.normal, self.old), (None, "0.4.0"))
        self.assertEqual(offered("0.3.0", release("0.10.0", False), self.early, self.normal), ("0.10.0", None))

    def test_release_without_linux_asset(self):
        self.assertEqual(offered("0.2.0", {**self.normal, "assets": []}, self.old), (None, None))


class Swap(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.app = Path(self.folder.name)
        for path, text in (("openvega/a", "old"), ("LICENSE", "old"), ("mine", "mine"), (".update-new/OpenVega/openvega/a", "new"), (".update-new/OpenVega/LICENSE", "new")):
            (self.app / path).parent.mkdir(parents=True, exist_ok=True)
            (self.app / path).write_text(text, encoding="utf-8")
        for name, folder in (("APP", ""), ("NEW", ".update-new"), ("OLD", ".update-old"), ("SUMS", "SHA256SUMS"), ("BACKUP", "backup-0.2.0")):
            patch = mock.patch.object(update, name, self.app / folder)
            patch.start()
            self.addCleanup(patch.stop)

    def there(self):
        return {str(p.relative_to(self.app)): p.read_text(encoding="utf-8") for p in self.app.rglob("*") if p.is_file()}

    def test_update_replaces_install(self):
        update.put()
        self.assertEqual(self.there(), {"openvega/a": "new", "LICENSE": "new", "mine": "mine"})

    def test_modified_install_is_backed_up(self):
        (self.app / "SHA256SUMS").write_text(f"{'0' * 64}  openvega/a\n{hashlib.sha256(b'old').hexdigest()}  LICENSE\n", encoding="utf-8")
        sums = (self.app / "SHA256SUMS").read_text(encoding="utf-8")
        update.put()
        self.assertEqual(self.there(), {"openvega/a": "new", "LICENSE": "new", "mine": "mine", "SHA256SUMS": sums, "backup-0.2.0/openvega/a": "old", "backup-0.2.0/LICENSE": "old"})

    def test_rollback_on_failure(self):
        real, moved = Path.rename, []

        def rename(path, to):
            moved.append(path)
            if len(moved) == 4:  # fail on the last move
                raise OSError("disk full")
            return real(path, to)
        with mock.patch.object(Path, "rename", rename), self.assertRaises(OSError):
            update.put()
        self.assertEqual(self.there(), {"openvega/a": "old", "LICENSE": "old", "mine": "mine"})


class Changed(unittest.TestCase):
    """Detecting locally modified files before an update."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = Path(folder.name)
        for path in ("openvega/core/a.py", "openvega/data/help.md", "openvega_gui.py"):
            (self.app / path).parent.mkdir(parents=True, exist_ok=True)
            (self.app / path).write_text(path, encoding="utf-8")
        spec = importlib.util.spec_from_file_location("build", Path(__file__).resolve().parent.parent / "packaging/build.py")
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        build.sums(self.app)  # the same way the package is built
        for name, path in (("APP", self.app), ("SUMS", self.app / "SHA256SUMS")):
            patch = mock.patch.object(update, name, path)
            patch.start()
            self.addCleanup(patch.stop)

    def test_unmodified_install(self):
        (self.app / "openvega/core/__pycache__").mkdir()
        (self.app / "openvega/core/__pycache__/a.pyc").write_text("made by Python", encoding="utf-8")
        (self.app / "notes.txt").write_text("beside OpenVega, so it stays", encoding="utf-8")
        self.assertEqual(update.changed(), [])

    def test_modified_and_added_files(self):
        (self.app / "openvega/core/a.py").write_text("my own fix", encoding="utf-8")
        (self.app / "openvega/core/mine.py").write_text("my own file", encoding="utf-8")
        (self.app / "openvega/data/help.md").unlink()  # a deleted file is not listed: the update restores it
        self.assertEqual(update.changed(), ["openvega/core/a.py", "openvega/core/mine.py"])

    def test_install_without_sha256sums(self):
        (self.app / "SHA256SUMS").unlink()
        (self.app / "openvega/core/a.py").write_text("my own fix", encoding="utf-8")
        self.assertEqual(update.changed(), [])


if __name__ == "__main__":
    unittest.main()
