"""Hotspots Fire Sticks join, over Wi-Fi or Ethernet. Each one stays up, and can hold many sticks at once.

Two programs run for each: one that makes the adapter a hotspot (system.hotspot, as administrator) and responder.py, which answers the sticks (as you).
The first one says these lines, on every system:
  link off, link on      it takes the link down, and up
  ready                  sticks can join
  joined IP MAC NAME     one did
  left MAC               one is gone
and takes these: "reconnect", and "replug GATEWAY MAC" with - for the adapter's own hardware address. It puts everything back when its input closes.

Where the system has no way to do that (system.OWN), there is no first program: the frames go straight to responder.py, which has a network of its own in ethernet.py."""
import base64
import json
import secrets
import sys
import time

from openvega import HOME
from openvega.core.loop import Signal
from openvega.core.names import ADAPTER, BOARD, ETHERNET, PASSWORD, WIFI
from openvega.system import here as system

CERT, KEY = HOME / "responder/https/arcus-uswest.amazon.com.fullchain.pem", HOME / "responder/https/arcus-uswest.amazon.com.key.pem"  # the publicly known certificate, the same as in the Setup Bypass tool


def port(adapter, every=None):
    """What to call an adapter, so it is clear where to plug in."""
    name = lambda a: BOARD if a["name"] == ADAPTER else "USB Ethernet" if a["kind"] == ETHERNET and a.get("usb") else a["kind"]
    alike = [a for a in (every if every is not None else system.adapters()) if name(a) == name(adapter)]
    return name(adapter) + (f" {adapter['name']}" if len(alike) > 1 else "")


class Network:
    """One adapter."""

    def __init__(self, loop, adapter, gateway):
        self.changed, self.link = Signal(), Signal()  # link: the adapter goes down or comes up. An ESP32-S3 has to be told
        self.joined, self.left = Signal(), Signal()  # joined: network, IP, MAC, name. left: network, MAC
        self.said = Signal()  # network, one line from the responder
        self.frame = Signal()  # with a network of our own: one Ethernet frame for the stick
        self.loop, self.board = loop, adapter["name"] == ADAPTER
        self.adapter, self.kind, self.gateway = adapter["name"], adapter["kind"], gateway
        self.own = (BOARD if self.board else self.kind) in system.OWN
        self.state, self.replugged = "off", 0  # off, starting, on or replugging, and when it last came back from that
        self.message, self.sticks = "", {}  # MAC: IP
        self.cable, self.out = False, 0  # whether a stick was on the other end the last time we looked, and since when it is not
        self.extra = {}  # more addresses a stick asked for. IP: the end of its MAC
        self.network = self.responder = None
        self.mac = ""  # made up, once a new network is asked for. Kept when the hotspot is turned off and on
        self.ahead = 0  # seconds the clock given to sticks is ahead of the real time
        self.number = 1  # Wi-Fi and Ethernet are each counted from 1
        self.called = BOARD  # the ESP32-S3, with its letter
        self.ways = {}  # with a network of our own: {(IP, port): where it is on this computer}

    @property
    def name(self):
        """What the Wi-Fi is called on the stick. Ethernet has no name."""
        return f"wifi-{self.number}" if self.kind == WIFI else ""

    def start(self):
        if self.state != "off":
            return
        self.message = ""
        self.state = "starting"
        if self.own:
            self.start_responder()
        else:
            self.network = self.open_link([self.name, PASSWORD] if self.kind == WIFI else [])
        self.changed.emit()

    def open_link(self, wifi):
        return system.hotspot(self.loop, self.adapter, self.gateway, self.mac, wifi, self.from_network, self.ended)

    def command(self):
        """What answers the sticks, on this network."""
        own = ["--own", "frames" if self.board else self.adapter, "--mac", self.mac or "-"] if self.own else []
        return [sys.executable, "-m", "openvega.core.responder", "--bind", self.gateway, "--cert", str(CERT), "--key", str(KEY), "--ahead", str(self.ahead), *own]

    def start_responder(self):
        self.responder = self.loop.run(self.command(), self.from_responder, self.ended)

    def from_network(self, line):
        what, *rest = line.split(" ", 3)
        if what == "ready":
            self.start_responder()
        elif what == "link":
            self.link.emit(rest[0] == "on")
        elif what == "joined":
            ip, mac, name = (rest + ["", ""])[:3]
            if int(mac[:2], 16) & 1:  # no real device has an odd first byte: a stick made this one up from its own
                self.extra[ip] = mac[9:]
                return
            self.sticks[mac] = ip
            self.joined.emit(self, ip, mac, name)
            self.changed.emit()
        elif what == "left" and self.sticks.pop(rest[0], None):
            self.left.emit(self, rest[0])
            self.changed.emit()

    def from_responder(self, line):
        said = json.loads(line)
        if "ready" in said:
            self.replugged = time.monotonic() if self.state == "replugging" else 0
            self.state = "on"
            self.changed.emit()
        elif "ahead" in said:
            self.ahead = said["ahead"]  # so it stays when the hotspot restarts
        elif "frame" in said:
            self.frame.emit(base64.b64decode(said["frame"]))
        elif "line" in said:  # what the first program would have said
            self.from_network(said["line"])
        elif "way" in said:
            self.ways[tuple(said["way"][:2])] = said["way"][2]
        elif said.get("network"):
            self.network.write(b"reconnect\n")
        else:
            peer = said.get("peer")
            mac, end = said.get("mac") or system.hardware(peer), self.extra.get(peer)
            said["peer"] = self.sticks.get(mac) or next((ip for m, ip in self.sticks.items() if m[9:] == end), peer)
            if mac and mac not in self.sticks and said["peer"] == peer and peer not in self.sticks.values():
                self.from_network(f"joined {peer} {mac} ")  # it kept its address from last time, so it never asked for one
            self.said.emit(self, said)

    def replug(self, later=0, gateway=""):
        """No link for 3 seconds, like pulling the cable. Another gateway makes it a network the stick has not seen."""
        self.state, self.ahead = "replugging", self.ahead + later
        if gateway:
            self.gateway, self.mac = gateway, "02:" + secrets.token_bytes(5).hex(":")
        again = f"replug {self.gateway} {self.mac or '-'}"  # says "ready" again when it is done
        if self.own:
            self.tell(f"ahead {self.ahead}")
            self.tell(again)
        else:
            responder, self.responder = self.responder, None
            if responder:
                responder.close()
            self.network.write((again + "\n").encode())
        self.forget()
        self.changed.emit()

    def forget(self):
        self.extra.clear()
        self.ways.clear()
        for mac in list(self.sticks):
            del self.sticks[mac]
            self.left.emit(self, mac)

    def tell(self, text):
        if self.responder:
            self.responder.write((text + "\n").encode())

    def give(self, frame):
        """With a network of our own: one Ethernet frame from the stick."""
        self.tell("frame " + base64.b64encode(frame).decode())

    def ended(self, child):
        if self.state != "off" and child in (self.network, self.responder):
            why = system.REFUSED.get(child.code) if child is self.network else ""
            self.stop(why or (child.error.splitlines()[-1] if child.error else f"{self.label()} stopped."))

    def stop(self, message=""):
        self.state, self.message = "off", message
        for child in (self.responder, self.network):
            if child:
                child.close()  # both clean up and end when their input closes
        self.network = self.responder = None
        self.forget()
        self.changed.emit()

    def label(self):
        """The Wi-Fi name to join, or the port to plug into."""
        return self.name or (self.called if self.board else f"Ethernet {self.number}")

    def says(self):
        """What is going on, if anything is."""
        busy = {"starting": "Starting…", "replugging": "Restarting…"}
        return busy.get(self.state) or "No cable" * (self.kind == ETHERNET and not self.board and not self.cabled())  # the ESP32-S3's icon shows that

    def cabled(self):
        return system.cable(self.adapter)
