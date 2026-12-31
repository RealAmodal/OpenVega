"""Permanent Setup Bypass: install, uninstall and failure."""
import unittest

from openvega.root import rooting


class Stick(rooting.Stick):
    def __init__(self, works=True):
        super().__init__("adb", "test")
        self.value, self.works, self.ran = "false", works, []

    def root(self, script, timeout=60):
        self.ran.append(script)
        words = script.splitlines()[-1].split()
        if words[:2] == ["vdcm", "set"] and self.works:
            self.value = words[3]
        return (0, f"'{words[2]}' = '{self.value}'") if self.works else (1, "Could not set value")

    def boot_id(self):
        return "same"


class PermanentSetupBypass(unittest.TestCase):
    def test_install_and_uninstall(self):
        stick = Stick()
        self.assertFalse(rooting.setup.installed(stick))
        self.assertEqual(rooting.install(stick, [rooting.setup]), {})
        self.assertTrue(rooting.setup.installed(stick))
        self.assertTrue(any("vlcm launch-app" in script for script in stick.ran))
        rooting.setup.remove(stick)
        self.assertFalse(rooting.setup.installed(stick))

    def test_failure_is_returned(self):
        self.assertIn("setup", rooting.install(Stick(works=False), [rooting.setup]))

    def test_has_no_files_to_verify(self):
        stick = Stick()
        self.assertEqual(rooting.version(stick, rooting.setup), "current")
        self.assertEqual(stick.ran, [])


if __name__ == "__main__":
    unittest.main()
