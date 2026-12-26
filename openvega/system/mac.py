"""OpenVega on macOS. What each of these is for: __init__.py. Everything it needs comes with it, so nothing is ever installed.

Apple gives programs no way to make a Wi-Fi hotspot, so here sticks join over Ethernet or the ESP32-S3. Both go through OpenVega's own network."""
import array
import fcntl
import json
import os
import re
import secrets
import shlex
import socket
import struct
import subprocess
import sys
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

from openvega import HOME
from openvega.core.names import ADAPTER, BOARD, ETHERNET
from openvega.system import usb_line

FLASH = True  # whether it can put OpenVega's firmware on an ESP32-S3
PLUG = "Plug it straight into this computer by USB", "Plug it into this computer by USB"  # to root it: when an adapter or board is in the way, and when nothing is
NOTHING = "No free adapter found. Plug in a USB Ethernet adapter."
EMPTY = NOTHING  # when there is no adapter at all
ADB, Line = None, usb_line.Line  # ADB: what does the work of the adb program where there is none
NAME, OWN, QUIET = "macOS", (BOARD, ETHERNET), {}
ANSWER_ON = None  # nothing here listens on a port
REFUSED = {126: "Password prompt cancelled."}
PROGRAMS = HOME.parent / "programs"  # what comes with OpenVega
HERE = Path(__file__).resolve().parent
ASK = "/usr/bin/osascript"  # macOS's own password window


def data():
    return Path.home() / "Library/Application Support/OpenVega"


def door():
    return str(data() / "open.socket")


def ready():
    """Nothing: it is all in the download."""


def can_install():
    return True


def install_command(name):
    return [sys.executable, "-m", "openvega.core.bring", name]


def packages():
    return set()


def remember(added):
    """Nothing is installed on this Mac: what is fetched stays in OpenVega's own folder."""


def missing(kind):
    return []


def program(name):
    return next((str(path) for path in (PROGRAMS / name, data() / "programs" / name) if path.exists()), None)


def said(*command):
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=10).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return ""


# network adapters
def ports():
    """{en7: what macOS calls it, such as "USB 10/100/1000 LAN"}"""
    return dict((device, name) for name, device in re.findall(r"Hardware Port: (.+)\nDevice: (\S+)", said("/usr/sbin/networksetup", "-listallhardwareports")))


def ways_out():
    """The adapters that lead to the internet."""
    return re.findall(r"^default\s+\S+\s+\S+\s+(\S+)", said("/usr/sbin/netstat", "-rn", "-f", "inet"), re.M)


def adapters():
    """This Mac's Ethernet adapters, and an ESP32-S3 board. Not its Wi-Fi, which can't be a hotspot, and not what isn't a real adapter."""
    online, found = ways_out(), []
    for device, name in ports().items():
        if not re.search(r"Wi-Fi|AirPort|Bluetooth|Thunderbolt Bridge|Thunderbolt \d|iPhone|iPad|VLAN|Modem", name) and re.fullmatch(r"en\d+", device):
            found.append({"name": device, "kind": ETHERNET, "internet": device in online, "usb": "USB" in name})
    if boards():
        found.append({"name": ADAPTER, "kind": ETHERNET, "internet": False})
    return found


@lru_cache(None)
def made_by(name):
    return ports().get(name, "")


def speed(name):
    """Mb/s, of a cable that is plugged in."""
    found = re.search(r"media: .*?\((\d+)(G?)base", said("/sbin/ifconfig", name), re.I)
    return int(found[1]) * (1000 if found[2] else 1) if found else 0


def cable(name):
    return "status: active" in said("/sbin/ifconfig", name)


def hardware(ip):
    return ""  # our own network knows


def hotspot(loop, adapter, gateway, mac, wifi, heard, ended):
    raise NotImplementedError("Every network here is our own: see OWN")


def pieces(data):
    """The frames in one read. Each has a head: when (8 bytes), how much of the frame is here, how long it was, and how long this head is."""
    at = 0
    while at + 18 <= len(data):
        have, _, head = struct.unpack_from("=IIH", data, at + 8)
        yield data[at + head:at + head + have]
        at += (head + have + 3) & ~3


class Frames:
    """An Ethernet adapter as whole frames, through macOS's packet filter. Only an administrator can open that, so a small helper does, and hands it over: mac-frames.py.
    It also keeps macOS itself off the adapter meanwhile, and puts it back once this ends."""

    def __init__(self, adapter, heard):
        self.heard, folder = heard, tempfile.mkdtemp(prefix="openvega-")
        door, path = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM), folder + "/door"
        door.bind(path)
        os.chmod(path, 0o600)
        door.listen(1)
        key = secrets.token_hex(16)
        words = " ".join(map(shlex.quote, [sys.executable, str(HERE / "mac-frames.py"), path, key, adapter]))
        # what is started as administrator can't be talked to, so it knocks on our door
        asked = subprocess.Popen([ASK, "-e", f'do shell script {json.dumps(words + " >/dev/null 2>&1 &")} with prompt "OpenVega wants to use the Ethernet adapter." with administrator privileges'],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if asked.wait():
            sys.exit("Password prompt cancelled." if b"-128" in asked.stderr.read() else "The Ethernet adapter could not be opened.")
        door.settimeout(20)
        try:
            self.link = door.accept()[0]  # stays open: it puts everything back when this closes
            self.link.settimeout(20)
            words, given, _, _ = self.link.recvmsg(4096, socket.CMSG_SPACE(4))
        except TimeoutError:
            sys.exit("The Ethernet adapter could not be opened.")
        finally:
            door.close()
            os.unlink(path)
            os.rmdir(folder)
        shown, _, why = words.decode("utf-8", "replace").partition(" ")
        if shown != key or not given:
            sys.exit(why or "The Ethernet adapter could not be opened.")
        self.file = array.array("i", given[0][2][:4])[0]
        self.room = struct.unpack("I", fcntl.ioctl(self.file, 0x40044266, b"\0" * 4))[0]  # BIOCGBLEN: it has to be read this much at a time
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        while True:
            try:
                data = os.read(self.file, self.room)
            except OSError:  # the adapter was pulled out
                data = b""
            if not data:
                os._exit(0)
            for frame in pieces(data):
                self.heard(frame)

    def write(self, frame):
        try:
            os.write(self.file, frame)
        except OSError:  # it is down for a moment
            pass

    @staticmethod
    def address(wanted):
        """It takes everything that is sent to it, so any will do."""
        return wanted

    def cable(self, on):
        """Take the adapter down, or bring it up: the stick sees its cable go."""
        self.link.sendall(b"1" if on else b"0")
        self.link.recv(1)  # done


remote = None  # this computer as a Bluetooth remote: macOS lets no program be a Bluetooth keyboard


# USB
def boards():
    """The serial ports of the ESP32-S3 boards plugged into this Mac."""
    return [Path(port) for port in usb_line.find("1a86")]


def allowed(port):
    """macOS lets everyone use a port, so that says nothing about whether this one is meant for OpenVega."""
    return False


def unlock(port):
    return ["/usr/bin/true"]  # there is nothing to ask for


class allow_line:
    """macOS lets everyone use a USB serial line."""

    def __init__(self, serial):
        pass

    def close(self):
        pass
