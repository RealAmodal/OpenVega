"""Every kind of computer has the same functions, with the same words, so the rest of OpenVega never has to ask which one it is on."""
import ast
import re
import unittest
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "openvega/system"
NAMES = [path.stem for path in FOLDER.glob("*.py") if path.stem not in ("__init__", "usb_line", "mac-frames", "linux_bluetooth")]


def inside(name):
    """{name: what it takes} of everything in one file that others use."""
    found = {}
    for one in ast.parse((FOLDER / f"{name}.py").read_text(encoding="utf-8")).body:
        if isinstance(one, ast.FunctionDef):
            found[one.name] = [a.arg for a in one.args.args]
        elif isinstance(one, ast.ClassDef):
            start = next((f for f in one.body if isinstance(f, ast.FunctionDef) and f.name == "__init__"), None)
            found[one.name] = [a.arg for a in start.args.args[1:]] if start else []
        elif isinstance(one, ast.Assign):
            for target in one.targets:
                found.update({n.id: None for n in ast.walk(target) if isinstance(n, ast.Name)})
    return found


def used():
    """Everything OpenVega asks of the computer it is on."""
    found = set()
    for path in FOLDER.parent.rglob("*.py"):
        if path.parent.name not in ("system", "custom_os"):
            found |= set(re.findall(r"(?<![\w.])system\.([A-Za-z_]+)", re.sub(r'"[^"\n]*"', "", path.read_text(encoding="utf-8"))))
    return found - {"here", "usb"}  # usb: only on Android, and only core/bridge.py asks for it


class Same(unittest.TestCase):
    def test_every_system_has_all_that_is_used(self):
        for name in NAMES:
            have = inside(name)
            missing = {one for one in used() if one not in have and not (one == "Tap" and name != "linux") and not (one == "Frames" and "ETHERNET" not in str(own(name)))}
            self.assertEqual(missing, set(), name)

    def test_they_take_the_same(self):
        first = inside("linux")
        for name in NAMES:
            for one, words in inside(name).items():
                if words is not None and first.get(one) is not None and one in used():
                    extra = first[one][len(words):] if len(first[one]) > len(words) else words[len(first[one]):]
                    self.assertEqual(words[:len(first[one])], first[one][:len(words)], f"{name}.{one}")
                    self.assertLessEqual(set(extra), {"admin"}, f"{name}.{one}")  # Linux takes how to become administrator, for the checks


def own(name):
    text = (FOLDER / f"{name}.py").read_text(encoding="utf-8")
    return re.search(r"OWN.*", text)[0]


if __name__ == "__main__":
    unittest.main()
