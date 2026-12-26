"""What makes one OpenVega possible: core knows no window and no kind of computer, and nothing is written twice."""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "openvega"
ONLY_ONE = {"termios", "tty", "fcntl", "pty", "grp", "pwd", "winreg", "msvcrt", "resource", "curses"}  # modules that only some computers have


def imports(path):
    """Every module a file needs as soon as it is used, and the ones it only needs inside a function."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for one in ast.walk(tree):
        if isinstance(one, ast.Import):
            yield from (a.name for a in one.names)
        elif isinstance(one, ast.ImportFrom):
            yield one.module or ""
            yield from (f"{one.module}.{a.name}" for a in one.names)


class Layers(unittest.TestCase):
    def test_core_knows_no_window_and_no_kind_of_computer(self):
        for folder in ("core", "root"):
            for path in (APP / folder).glob("*.py"):
                for name in imports(path):
                    self.assertFalse(name.startswith(("PyQt", "openvega.desktop", "openvega.system.linux", "openvega.system.windows", "openvega.system.mac", "openvega.system.android")), f"{path.name}: {name}")
                    self.assertNotIn(name.split(".")[0], ONLY_ONE, path.name)

    def test_only_the_system_files_ask_which_computer_it_is(self):
        for path in APP.rglob("*.py"):
            if path.parent.name == "system" or path.name == "report.py":  # a report says it
                continue
            text = re.sub(r"#.*", "", path.read_text(encoding="utf-8"))
            for words in ("sys.platform", "os.name ==", "platform.system"):
                if path.name == "openvega_boot.py" and words == "os.name ==":  # also runs on its own
                    continue
                self.assertNotIn(words, text, path.name)

    def test_text_files_are_read_the_same_everywhere(self):
        """Windows would otherwise read and write another alphabet."""
        for path in APP.rglob("*.py"):
            if path.name == "linux.py":
                continue
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"\.(read|write)_text\(", line) and "encoding" not in line and "/sys/" not in line and 'device / name' not in line:
                    self.fail(f"{path.name}:{n} has no encoding: {line.strip()[:90]}")
                if re.search(r"%-[a-zA-Z]", line) and "strftime" in line + "{:" and re.search(r":[^}]*%-[a-zA-Z]", line):
                    self.fail(f"{path.name}:{n} has a date Windows can't write: {line.strip()[:90]}")

    def test_one_version(self):
        version = re.search(r'^VERSION = "(.+)"', (APP / "__init__.py").read_text(encoding="utf-8"), re.M)[1]
        self.assertIn(f'version = "{version}"', (ROOT / "windows/hotspot/Cargo.toml").read_text(encoding="utf-8"))

    def test_no_em_dashes_and_nothing_private(self):
        for path in ROOT.rglob("*"):
            if path.is_file() and path.suffix in (".py", ".md", ".json", ".rs", ".c", ".kt", ".kts", ".toml", ".sh", ".txt", ".xml", ".yml", ".csv") and not {"build", "target", ".git", ".gradle"} & set(path.relative_to(ROOT).parts):
                text = path.read_text(encoding="utf-8", errors="replace")
                self.assertNotIn(chr(0x2014), text, path.name)
                self.assertIsNone(re.search(r"/home/(?!you\b)[a-z]+/|192\.168\.1\.\d", text), path.name)


if __name__ == "__main__":
    unittest.main()
