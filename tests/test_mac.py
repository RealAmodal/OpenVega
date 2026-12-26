"""The Ethernet adapter on macOS, on any computer with Unix sockets: the real helper, with only Apple's own calls stood in for."""
import os
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

if sys.platform == "win32":
    raise unittest.SkipTest("Windows has no Unix sockets in Python")

from openvega.system import mac

HELPER = Path(mac.HERE) / "mac-frames.py"
FAKE = """
import importlib.util, os, socket, sys, array
spec = importlib.util.spec_from_file_location("frames", {helper!r}); frames = importlib.util.module_from_spec(spec); spec.loader.exec_module(frames)
log = open({log!r}, "a", buffering=1)
frames.run = lambda *command: print(*command, file=log)
frames.leads_out = lambda adapter: adapter == "en0"
frames.open_frames = lambda adapter: os.open({pipe!r}, os.O_RDWR)
frames.main(*sys.argv[1:4]); print("over", file=log)
"""


def framed(*frames):
    """What macOS gives in one read."""
    data = b""
    for frame in frames:
        data += (struct.pack("=iiIIH", 0, 0, len(frame), len(frame), 18) + frame)
        data += b"\0" * (-len(data) % 4)
    return data


class Mac(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.log, self.pipe, self.ask, script = folder / "log", folder / "pipe", folder / "osascript", folder / "fake.py"
        self.log.touch()
        os.mkfifo(self.pipe)
        script.write_text(FAKE.format(helper=str(HELPER), log=str(self.log), pipe=str(self.pipe)))
        # what macOS does with it: run the words as administrator, in the background
        self.ask.write_text(f"""#!{sys.executable}
import json, re, subprocess, sys
words = json.loads(re.match(r'do shell script (".*?[^\\\\]") with prompt', sys.argv[2])[1])
assert "with administrator privileges" in sys.argv[2]
subprocess.run(words.replace({str(HELPER)!r}, {str(script)!r}), shell=True, check=True)
""")
        self.ask.chmod(0o755)
        self.heard = []
        self.patches = [mock.patch.object(mac, "ASK", str(self.ask)), mock.patch.object(mac.fcntl, "ioctl", lambda *_: struct.pack("I", 4096))]
        [p.start() for p in self.patches]
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    def wait(self, look):
        end = time.time() + 5
        while time.time() < end and not look():
            time.sleep(.01)
        return look()

    def test_frames_of_one_read_are_taken_apart(self):
        self.assertEqual(list(mac.pieces(framed(b"a" * 60, b"b" * 61, b"c" * 1514))), [b"a" * 60, b"b" * 61, b"c" * 1514])
        self.assertEqual(list(mac.pieces(b"")), [])

    def test_it_is_handed_over_and_given_back(self):
        frames = mac.Frames("en7", self.heard.append)
        with open(self.pipe, "wb", buffering=0) as wire:
            wire.write(framed(b"x" * 60, b"y" * 99))
            self.assertTrue(self.wait(lambda: len(self.heard) == 2), self.heard)
        self.assertEqual(self.heard, [b"x" * 60, b"y" * 99])
        frames.cable(False)
        frames.cable(True)
        said = self.log.read_text().splitlines()
        self.assertEqual([line for line in said if "ifconfig" in line], [f"/sbin/ifconfig en7 {how}" for how in ("up", "down", "up")])
        self.assertIn("/usr/sbin/ipconfig set en7 NONE", said)
        frames.link.close()
        self.assertTrue(self.wait(lambda: "over" in self.log.read_text()))
        self.assertEqual(self.log.read_text().splitlines()[-2:], ["/usr/sbin/ipconfig set en7 DHCP", "over"])

    def test_the_internet_connection_is_never_taken(self):
        with self.assertRaises(SystemExit) as why:
            mac.Frames("en0", self.heard.append)
        self.assertEqual(str(why.exception), "en0 is this Mac's internet connection.")
        self.assertNotIn("ifconfig", self.log.read_text())

    def test_no_password(self):
        self.ask.write_text("#!/bin/sh\necho 'execution error: User canceled. (-128)' >&2\nexit 1\n")
        with self.assertRaises(SystemExit) as why:
            mac.Frames("en7", self.heard.append)
        self.assertEqual(str(why.exception), "Password prompt cancelled.")

    def test_only_real_ethernet_is_offered(self):
        ports = """
Hardware Port: Ethernet
Device: en0
Ethernet Address: 00:00:00:00:00:00

Hardware Port: Wi-Fi
Device: en1
Ethernet Address: 00:00:00:00:00:01

Hardware Port: Thunderbolt Bridge
Device: bridge0
Ethernet Address: 00:00:00:00:00:02

Hardware Port: USB 10/100/1000 LAN
Device: en7
Ethernet Address: 00:00:00:00:00:03

VLAN Configurations
===================
"""
        routes = "Internet:\nDestination        Gateway            Flags               Netif Expire\ndefault            10.0.0.1           UGScg                 en0\n"
        with mock.patch.object(mac, "said", lambda *c: ports if "networksetup" in c[0] else routes), mock.patch.object(mac, "boards", lambda: []):
            self.assertEqual([(a["name"], a["internet"], a["usb"]) for a in mac.adapters()], [("en0", True, False), ("en7", False, True)])


if __name__ == "__main__":
    unittest.main()
