"""Run by the Python inside a finished download, on its own system: the same checks, with nothing but what is in it."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # for the checks. OpenVega itself comes from the download
import openvega

print("Trying", openvega.__file__, "with", sys.version)
suite = unittest.defaultTestLoader.loadTestsFromNames(["tests.test_ethernet", "tests.test_flow", "tests.test_cards"])
result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
sys.exit(not result.wasSuccessful())
