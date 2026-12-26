"""A hotspot without a second program: the responder runs in this same one, for the Android app. Everything else about it is core/network.py."""
import queue
import threading

from openvega.core import log, responder
from openvega.core.names import BOARD
from openvega.core.network import CERT, KEY, Network
from openvega.system import here as system


class Inside:
    """Stands in for the program: takes the same lines, says the same lines."""

    def __init__(self, network, loop, heard, ended):
        self.loop, self.ended, self.error, self.code, self.over = loop, ended, "", None, False
        self.lines, self.wire = queue.Queue(), None
        responder.write = lambda line: loop.soon(lambda: self.over or (log.write("responder", line) if not line.startswith('{"frame"') else None, heard(line)))
        responder.raw = lambda text: log.write("responder", text)
        threading.Thread(target=self.work, args=(network.gateway, network.mac, network.ahead, None if network.board else network.adapter), daemon=True, name="Responder").start()

    def work(self, gateway, mac, ahead, adapter):
        answers = None
        try:
            responder.NTP.ahead, responder.NTP.told = ahead, {}
            self.wire = system.Frames(adapter, lambda frame: responder.OWN and responder.OWN.feed(bytes(frame))) if adapter else responder.Passed
            answers = responder.Responder(CERT, KEY, self.wire)
            answers.start(gateway, mac, 3 if adapter else 0)
            while (line := self.lines.get()) is not None:
                answers.obey(line)
        except (Exception, SystemExit) as why:  # the driver's own errors come from Java
            log.error("responder")
            self.error, self.code = str(why), 1
        finally:
            if answers:
                answers.stop()
            if adapter and self.wire:
                self.wire.close()
            self.code = self.code or 0
            if not self.over:
                self.over = True
                self.loop.soon(lambda: self.ended(self))

    def running(self):
        return not self.over

    def write(self, data):
        for line in data.decode().splitlines():
            if line.startswith("frame ") and responder.OWN:  # not behind something that takes long
                self.frame(line)
            else:
                self.lines.put(line)

    @staticmethod
    def frame(line):
        import base64
        net = responder.OWN
        if net:
            net.feed(base64.b64decode(line[6:]))

    def close(self, wait=4):
        self.over = True
        self.lines.put(None)


class InsideNetwork(Network):
    def start_responder(self):
        self.responder = Inside(self, self.loop, self.from_responder, self.ended)

    def label(self):
        return self.called if self.board else "Ethernet"

    def give(self, frame):
        """Straight in: nothing has to be written down for another program here."""
        if responder.OWN and self.responder:
            responder.OWN.feed(frame)
