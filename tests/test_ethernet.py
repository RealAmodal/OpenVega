"""OpenVega's own network, with a stick on it. The same on every system."""
import hashlib
import os
import random
import socket
import threading
import time
import unittest

from openvega.core.ethernet import Ethernet
from openvega.core.responder import NTP, dns_reply
from tests.stick import Stick


class Network(unittest.TestCase):
    def setUp(self):
        self.stick, self.said, self.took = Stick(), [], []
        self.net = Ethernet("10.89.73.1", "02:4f:56:45:53:33", self.stick.write, {80: self.serve}, lambda asked: dns_reply(asked, "10.89.73.1"), NTP.reply, lambda *said: self.said.append(said)).start()
        self.stick.give, self.stick.plugged = self.net.feed, True
        self.addCleanup(self.net.stop)

    def serve(self, link, who):
        """Says back how much came in, and what it was."""
        def work():
            link.settimeout(30)
            digest, size = hashlib.sha256(), 0
            while data := link.recv(65536):
                digest.update(data)
                size += len(data)
                if data.endswith(b"!"):
                    break
            link.sendall(f"{who[0]} {size} {digest.hexdigest()} ".encode() + b"x" * size)
            link.close()
        threading.Thread(target=work, daemon=True).start()

    def talk(self, size):
        data, link, said = os.urandom(size - 1).replace(b"!", b"?") + b"!", self.stick.connect(80), b""  # ! is the end, so only there
        link.settimeout(30)
        link.sendall(data)
        while more := link.recv(65536):
            said += more
        who, count, digest, rest = said.split(b" ", 3)
        self.assertEqual((who.decode(), int(count), digest.decode(), rest), (socket.inet_ntoa(self.stick.ip), size, hashlib.sha256(data).hexdigest(), b"x" * size))

    def test_a_stick_joins(self):
        address = self.stick.join()
        self.assertEqual(self.said, [("joined", address, "02:11:22:33:44:55", "firestick-aaaaaaaaaaaaaaaa")])
        self.assertEqual(self.net.hardware(address), "02:11:22:33:44:55")
        self.assertEqual(self.stick.join(), address)  # the same one again

    def test_names_and_time(self):
        self.stick.join()
        self.assertEqual(self.stick.name_of("firetvcaptiveportal.com"), "10.89.73.1")
        self.assertIsNone(self.stick.name_of("firetvcaptiveportal.com", 28))
        self.assertEqual(self.stick.name_of("x.com", server=socket.inet_aton("8.8.8.8")), "10.89.73.1")
        self.assertLess(abs(self.stick.time() - time.time()), 3)

    def test_connections(self):
        self.stick.join()
        for size in (1, 1460, 70_000):
            self.talk(size)
        with self.assertRaises(ConnectionRefusedError):
            self.stick.connect(8443)

    def test_frames_get_lost(self):
        self.stick.join()
        chance = random.Random(5)
        self.stick.lose = lambda: chance.random() < .04
        self.talk(40_000)

    def test_nobody_there(self):
        started = time.monotonic()
        with self.assertRaises(OSError):
            self.net.connect("10.89.73.77", 5555, 1)
        self.assertLess(time.monotonic() - started, 3)


if __name__ == "__main__":
    unittest.main()
