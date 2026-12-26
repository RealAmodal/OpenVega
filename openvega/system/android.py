"""OpenVega on Android. What each of these is for: __init__.py.

usb is the app's own side of it, android/app/src/main/java/.../Usb.kt: an Android app may use what is plugged into the phone once you allow it, and nothing else of the
network. So sticks join over a USB Ethernet adapter or the ESP32-S3, and both go through OpenVega's own network. The phone doesn't need root."""
import json
import os
from pathlib import Path

from openvega.core import adb_client
from openvega.core.names import ADAPTER, BOARD, ETHERNET

usb = None  # set by core/bridge.py before anything else
FLASH = False  # whether it can put OpenVega's firmware on an ESP32-S3
PLUG = "Waiting for the Fire Stick…", "Waiting for the Fire Stick…"  # to root it: ADB goes over the same cable, so there is nothing to plug in
NOTHING = "Plug in a USB Ethernet adapter or an ESP32-S3."
EMPTY = NOTHING  # when there is no adapter at all
NAME, OWN, QUIET = "Android", (BOARD, ETHERNET), {}
ANSWER_ON, REFUSED, ADB = None, {}, adb_client.run


def data():
    return Path(os.environ.get("OPENVEGA_DATA") or Path.home() / "openvega")


def door():
    return ""


def ready():
    """Nothing: it is all in the app."""


def can_install():
    return False


def install_command(name):
    raise NotImplementedError("Nothing is installed on Android")


def packages():
    return set()


def remember(added):
    """Nothing is installed on Android."""


def missing(kind):
    return []


def program(name):
    return None


# network adapters
def adapters():
    """The USB Ethernet adapter that is plugged into the phone, and an ESP32-S3 board."""
    found = [{"name": one["name"], "kind": ETHERNET, "internet": False, "usb": True} for one in json.loads(usb.adapters())]
    if boards():
        found.append({"name": ADAPTER, "kind": ETHERNET, "internet": False})
    return found


def made_by(name):
    return next((one["made"] for one in json.loads(usb.adapters()) if one["name"] == name), "")


def speed(name):
    return 0


def cable(name):
    return bool(usb.cable(name))


def hardware(ip):
    return ""  # our own network knows


def hotspot(loop, adapter, gateway, mac, wifi, heard, ended):
    raise NotImplementedError("Every network here is our own: see OWN")


class Frames:
    """A USB Ethernet adapter as whole frames. The driver is in the app."""

    def __init__(self, adapter, heard):
        self.wire = usb.frames(adapter, heard)

    def write(self, frame):
        self.wire.write(frame)

    def cable(self, on):
        self.wire.cable(on)

    def address(self, wanted):
        """Not every adapter takes another hardware address than its own."""
        return str(self.wire.address(wanted))

    def close(self):
        self.wire.close()


remote = None  # this computer as a Bluetooth remote: the ESP32-S3 is the remote here


# the ESP32-S3
def boards():
    return [Path(name) for name in json.loads(usb.boards())]


def allowed(port):
    """Did you let OpenVega use it? Android forgets that when it is unplugged, unless you ticked its box."""
    return bool(usb.allowed(str(port)))


def unlock(port):
    raise NotImplementedError("Android asks in its own window: see core/bridge.py")


class Line:
    """Its serial line."""

    def __init__(self, path, speed):
        if not allowed(path):
            raise PermissionError("Android doesn't let OpenVega use it yet.")
        try:
            self.line = usb.line(str(path), speed)
        except Exception as why:  # Java's own
            raise OSError(str(why))
        if self.line is None:
            raise OSError("It could not be opened.")

    def read(self, seconds=1):
        try:
            return bytes(self.line.read(int(seconds * 1000)))
        except Exception as why:
            raise OSError(str(why))

    def write(self, data, seconds=30):
        try:
            return self.line.write(bytes(data[:16384]))
        except Exception as why:
            raise OSError(str(why))

    def close(self):
        self.line.close()


class allow_line:
    def __init__(self, serial):
        raise PermissionError("Not on Android.")

    def close(self):
        pass
