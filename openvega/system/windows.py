"""OpenVega on Windows. What each of these is for: __init__.py. Everything it needs comes with it, so nothing is ever installed."""
import ctypes
import getpass
import os
import secrets
import socket
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path

from openvega import HOME
from openvega.core.names import ADAPTER, BOARD, ETHERNET, WIFI
from openvega.system import usb_line

FLASH = True  # whether it can put OpenVega's firmware on an ESP32-S3
PLUG = "Plug it straight into this computer by USB", "Plug it into this computer by USB"  # to root it: when an adapter or board is in the way, and when nothing is
NOTHING = "No free adapter found. Plug in a Wi-Fi or USB Ethernet adapter."
EMPTY = "No adapter found."  # when there is no adapter at all
ADB, Line = None, usb_line.Line  # ADB: what does the work of the adb program where there is none
NAME, OWN = "Windows", (BOARD,)  # Windows can't make an adapter up without a driver, so the ESP32-S3 goes through our own network
QUIET = {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
ANSWER_ON = {"dns": 53, "ntp": 123, "http": 80, "https": 443}  # Windows lets every program listen on these. The firewall lets sticks in: see windows/hotspot
STOPPED = 126  # its permission window was closed, or answered with no
REFUSED = {STOPPED: "Permission refused."}
PROGRAMS = HOME.parent / "programs"  # what comes with OpenVega


def data():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "OpenVega"


def door():
    return "OpenVega-" + getpass.getuser()


def ready():
    """Nothing: it is all in the download."""


def can_install():
    return True


def install_command(name):
    return [sys.executable, "-m", "openvega.core.bring", name]


def packages():
    return set()


def remember(added):
    """Nothing is installed on this PC: what is fetched stays in OpenVega's own folder."""


def missing(kind):
    return []


def program(name):
    return next((str(path) for path in (PROGRAMS / f"{name}.exe", data() / f"programs/{name}.exe") if path.exists()), None)


# network adapters
class Row(ctypes.Structure):
    """MIB_IF_ROW2: everything Windows knows about one adapter."""
    _fields_ = [("luid", ctypes.c_uint64), ("index", wintypes.ULONG), ("guid", ctypes.c_byte * 16), ("alias", ctypes.c_wchar * 257), ("description", ctypes.c_wchar * 257),
                ("hardware_size", wintypes.ULONG), ("hardware", ctypes.c_ubyte * 32), ("own_hardware", ctypes.c_ubyte * 32), ("mtu", wintypes.ULONG), ("type", wintypes.ULONG),
                ("tunnel", ctypes.c_int), ("media", ctypes.c_int), ("physical", ctypes.c_int), ("access", ctypes.c_int), ("direction", ctypes.c_int), ("flags", ctypes.c_ubyte),
                ("up", ctypes.c_int), ("admin", ctypes.c_int), ("connected", ctypes.c_int), ("network", ctypes.c_byte * 16), ("connection", ctypes.c_int),
                ("out_speed", ctypes.c_uint64), ("in_speed", ctypes.c_uint64), ("counts", ctypes.c_uint64 * 18)]


class Table(ctypes.Structure):
    _fields_ = [("count", wintypes.ULONG), ("rows", Row * 1)]


class Route(ctypes.Structure):
    """MIB_IPFORWARDROW: one way out."""
    _fields_ = [(name, wintypes.DWORD) for name in ("to", "mask", "policy", "next", "index", "type", "proto", "age", "next_as", "metric", "m2", "m3", "m4", "m5")]


def rows():
    """The real adapters: not the ones programs and Windows itself make up."""
    helper, table = ctypes.WinDLL("iphlpapi"), ctypes.POINTER(Table)()
    if helper.GetIfTable2(ctypes.byref(table)):
        return []
    try:
        every = (Row * table.contents.count).from_address(ctypes.addressof(table.contents.rows))
        return [Row.from_buffer_copy(row) for row in every if row.type in (6, 71) and row.flags & 1 and not row.flags & 2]  # Ethernet and Wi-Fi, HardwareInterface, not a FilterInterface
    finally:
        helper.FreeMibTable(table)


def ways_out():
    """The index of each adapter that leads to the internet, the one that is used first."""
    helper, size = ctypes.WinDLL("iphlpapi"), wintypes.ULONG(0)
    helper.GetIpForwardTable(None, ctypes.byref(size), False)
    room = ctypes.create_string_buffer(size.value or 4)
    if helper.GetIpForwardTable(room, ctypes.byref(size), False):
        return []
    count = wintypes.DWORD.from_buffer(room).value
    found = [route for route in (Route * count).from_buffer(room, 4) if not route.to and not route.mask]
    return [route.index for route in sorted(found, key=lambda route: route.metric)]


def adapters():
    """This PC's Ethernet and Wi-Fi adapters, and an ESP32-S3 board."""
    online, found = ways_out(), []
    for row in rows():
        kind = WIFI if row.type == 71 else ETHERNET
        # Ethernet that leads to a router is never free, or OpenVega would hand out addresses there. Wi-Fi is, unless the internet goes through it
        found.append({"name": row.alias, "kind": kind, "internet": row.index in (online if kind == ETHERNET else online[:1]), "usb": "usb" in row.description.lower()})
    if boards():
        found.append({"name": ADAPTER, "kind": ETHERNET, "internet": False})
    return found


def row(name):
    return next((row for row in rows() if row.alias == name), None)


def made_by(name):
    found = row(name)
    return found.description if found else ""


def speed(name):
    found = row(name)
    return found.out_speed // 1_000_000 if found and found.up == 1 and found.out_speed < 1 << 40 else 0


def cable(name):
    found = row(name)
    return bool(found) and found.connected == 1


def hardware(ip):
    """The hardware address this PC really sees behind an IP address. Windows asks for it when it doesn't know."""
    found, size = (ctypes.c_ubyte * 8)(), wintypes.ULONG(6)
    try:
        wanted = int.from_bytes(socket.inet_aton(ip), sys.byteorder)
    except (OSError, TypeError):
        return ""
    return bytes(found[:6]).hex(":") if ctypes.WinDLL("iphlpapi").SendARP(wanted, 0, found, ctypes.byref(size)) == 0 and size.value == 6 else ""


# the hotspot
class Start(ctypes.Structure):
    """SHELLEXECUTEINFOW"""
    _fields_ = [("size", wintypes.DWORD), ("mask", wintypes.ULONG), ("window", wintypes.HWND), ("verb", wintypes.LPCWSTR), ("file", wintypes.LPCWSTR), ("words", wintypes.LPCWSTR),
                ("folder", wintypes.LPCWSTR), ("show", ctypes.c_int), ("instance", wintypes.HINSTANCE), ("list", ctypes.c_void_p), ("name", wintypes.LPCWSTR), ("key", wintypes.HKEY),
                ("hotkey", wintypes.DWORD), ("icon", wintypes.HANDLE), ("process", wintypes.HANDLE)]


def start_as_admin(file, words):
    """Windows asks for permission first. The process, or None when it was refused."""
    shell, about = ctypes.WinDLL("shell32", use_last_error=True), Start(verb="runas", file=str(file), words=subprocess.list2cmdline(words), mask=0x40, show=0)  # 0x40: keep the process
    about.size = ctypes.sizeof(about)
    ctypes.windll.ole32.CoInitializeEx(None, 0x2)
    return about.process if shell.ShellExecuteExW(ctypes.byref(about)) else None


class Helper:
    """programs/openvega-hotspot.exe, as administrator. Nothing can be read from such a program, so it connects back to us, and shows the key it was given."""

    def __init__(self, loop, words, heard, ended):
        self.loop, self.words, self.heard, self.told_end, self.error, self.code, self.link, self.over = loop, words, heard, ended, "", None, None, threading.Event()
        self.key, self.door = secrets.token_hex(16), socket.create_server(("127.0.0.1", 0))
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            process = start_as_admin(PROGRAMS / "openvega-hotspot.exe", ["--to", str(self.door.getsockname()[1]), "--key", self.key, "--allow", sys.executable, *self.words])
            if not process:
                self.code = STOPPED
                return
            self.door.settimeout(30)
            while self.link is None:
                link = self.door.accept()[0]
                link.settimeout(5)
                if link.recv(len(self.key) + 1) == self.key.encode() + b"\n":
                    link.settimeout(None)
                    self.link = link
            for line in self.link.makefile("r", encoding="utf-8", errors="replace"):
                kind, _, words = line.rstrip("\n").partition(" ")
                if kind == "error":
                    self.error = words
                elif kind != "note":
                    self.loop.soon(lambda line=line.rstrip("\n"): self.heard(line))
        except OSError as why:
            self.error = self.error or ("The hotspot did not start." if self.link is None else str(why) if self.running() else "")
        finally:
            self.door.close()
            self.code = self.code if self.code is not None else 1 if self.error else 0
            self.over.set()
            self.loop.soon(lambda: self.told_end(self))

    def running(self):
        return not self.over.is_set()

    def write(self, data):
        try:
            self.link.sendall(data)
        except (OSError, AttributeError):  # it is over, or was never there
            pass

    def close(self, wait=20):
        """It puts everything back once this closes, and is done when it closes its own side."""
        if self.link:
            try:
                self.link.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            self.over.wait(wait)


def hotspot(loop, adapter, gateway, mac, wifi, heard, ended):
    return Helper(loop, [adapter, gateway, mac or "-", *wifi], heard, ended)


remote = None  # this computer as a Bluetooth remote: Windows keeps the part that says who made a device for itself, and a stick only takes a remote from Amazon


# USB
def boards():
    """The serial ports of the ESP32-S3 boards plugged into this PC."""
    return [Path(port) for port in usb_line.find("1a86")]


def allowed(port):
    """Windows lets everyone use a port, so that says nothing about whether this one is meant for OpenVega."""
    return False


def unlock(port):
    return [sys.executable, "-c", ""]  # there is nothing to ask for


class allow_line:
    """Windows lets everyone use a USB serial line."""

    def __init__(self, serial):
        pass

    def close(self):
        pass
