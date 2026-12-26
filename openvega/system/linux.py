"""OpenVega on Linux. What each of these is for: __init__.py."""
import getpass
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path

from openvega import HOME
from openvega.core.names import ADAPTER, BLUETOOTH, ETHERNET, WIFI
from openvega.system import usb_line

FLASH = True  # whether it can put OpenVega's firmware on an ESP32-S3
PLUG = "Plug it straight into this computer by USB", "Plug it into this computer by USB"  # to root it: when an adapter or board is in the way, and when nothing is
NOTHING = "No free adapter found. Plug in a Wi-Fi or USB Ethernet adapter."
EMPTY = "No adapter found."  # when there is no adapter at all
ADB, Line = None, usb_line.Line  # ADB: what does the work of the adb program where there is none
NAME, OWN, QUIET = "Linux", (), {}
ANSWER_ON = None  # the ports the responder listens on. None: its own, where linux-network.sh leads
MINE = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
INSTALLED = MINE / "openvega/installed.txt"  # packages OpenVega added to this PC
LOGO = HOME / "logo/OpenVega-Rounded.svg"
HERE = Path(__file__).resolve().parent
NEEDS = {WIFI: ["hostapd", "dnsmasq", "nft"], ETHERNET: ["dnsmasq", "nft"], BLUETOOTH: ["bluetoothctl"]}  # commands each kind of hotspot runs, and the Bluetooth remote
PACKAGES = {"hostapd": "hostapd", "dnsmasq": "dnsmasq-base", "nft": "nftables", "bluetoothctl": "bluez"}
PORTS = ("/dev/serial/by-id", "usb-1a86_*")  # the ESP32-S3 board's USB chip
REFUSED = {126: "Password prompt cancelled.", 127: "Not authorized."}  # what pkexec returns when its window is closed, or the password is wrong


def data():
    return MINE / "openvega"


def door():
    return str(data() / "open.socket")


# as administrator
def admin(*command):
    """Run as admin: directly if this PC's admin needs no password, else through the system password window."""
    try:
        free = subprocess.run(["sudo", "-n", "true"], stdin=subprocess.DEVNULL, capture_output=True).returncode == 0
    except OSError:
        free = False
    return [*(["sudo", "-n"] if free else ["pkexec"]), *command]


def can_install():
    return bool(shutil.which("apt-get"))


def install_command(name):
    return admin("sh", "-c", "apt-get update; apt-get install -y " + name)


def packages():
    try:
        out = subprocess.run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev} ${binary:Package}\n"], capture_output=True, text=True).stdout
    except OSError:
        return set()
    return {line.split()[1] for line in out.splitlines() if line.startswith("ii")}


def remember(added):
    if added:
        INSTALLED.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with INSTALLED.open("a") as f:
            f.write("\n".join(sorted(added)) + "\n")


def program(name):
    return shutil.which(name) or (shutil.which("esptool.py") if name == "esptool" else None)


# before the window opens
def add_to_menu():
    """Put OpenVega in the desktop's app menu, so nobody has to start it from a terminal."""
    program = re.sub(r'(["`$\\])', r"\\\1", str(HOME.parent / "openvega_gui.py")).replace("\\", "\\\\").replace("%", "%%")
    entry = f"""[Desktop Entry]
Type=Application
Name=OpenVega
Comment=Manage your Fire Sticks
Exec=python3 "{program}"
Icon={str(LOGO).replace(chr(92), chr(92) * 2)}
Categories=Utility;
"""
    path = MINE / "applications/openvega.desktop"
    if not path.exists() or path.read_text() != entry:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry)


def has_window():
    return bool(shutil.which("zenity") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")))


def show(kind, text):
    """Ask or tell without PyQt5, in a small window or in the terminal."""
    if has_window():
        text = text.replace("&", "&amp;").replace("<", "&lt;")
        buttons = ["--ok-label=Install", "--cancel-label=Quit"] if kind == "--question" else []
        return subprocess.run(["zenity", kind, "--title=OpenVega", "--width=300", "--text=" + text, *buttons]).returncode == 0
    print(text)
    return kind == "--question" and sys.stdin.isatty() and input("Install? [y/N] ").strip().lower() == "y"


def run_admin(text, command):
    """Run an admin command with a progress window. Returns why it failed, or an empty string."""
    if not has_window() and command[0] == "pkexec":
        command[0] = "sudo"  # asks in the terminal
    busy = has_window() and subprocess.Popen(["zenity", "--progress", "--pulsate", "--auto-close", "--no-cancel",
                                              "--title=OpenVega", "--text=" + text], stdin=subprocess.PIPE)
    done = subprocess.run(command, capture_output=has_window(), text=True)
    if busy:
        busy.communicate()
    if done.returncode == 0:
        return ""
    return REFUSED.get(done.returncode) or "\n".join((done.stderr or "").strip().splitlines()[-3:]) or "Unknown error."


def ready():
    """The window needs PyQt5. If it is missing, ask to install it, then start again."""
    add_to_menu()
    if find_spec("PyQt5"):
        return
    if not can_install():
        show("--error", "OpenVega requires PyQt5. Install it with your package manager.")
    elif show("--question", "OpenVega requires PyQt5."):
        before = packages()
        problem = run_admin("Installing PyQt5...", install_command("python3-pyqt5"))
        remember(packages() - before)
        if not problem:
            os.execv(sys.executable, [sys.executable, *sys.argv])
        show("--error", "PyQt5 install failed.\n\n" + problem)
    sys.exit(1)


# network adapters
def adapters():
    """This PC's Ethernet and Wi-Fi adapters, and an ESP32-S3 board."""
    routes = subprocess.run(["ip", "-j", "route", "show", "default"], capture_output=True, text=True).stdout
    online, found = [r.get("dev") for r in sorted(json.loads(routes or "[]"), key=lambda r: r.get("metric", 0))], []
    for p in sorted(Path("/sys/class/net").iterdir()):
        if (p / "device").exists():
            kind = WIFI if (p / "wireless").exists() else ETHERNET
            # Ethernet that leads to a router is never free, or OpenVega would hand out addresses there. Wi-Fi is, unless the internet goes through it
            found.append({"name": p.name, "kind": kind, "internet": p.name in (online if kind == ETHERNET else online[:1]),
                          "usb": "/usb" in str((p / "device").resolve())})
    if boards():
        found.append({"name": ADAPTER, "kind": ETHERNET, "internet": False})
    return found


@lru_cache(None)
def made_by(name):
    """The maker and model of an adapter, as Linux knows them."""
    try:
        said = subprocess.run(["udevadm", "info", "-q", "property", "-p", f"/sys/class/net/{name}"], capture_output=True, text=True).stdout
    except OSError:
        return ""
    said = dict(line.split("=", 1) for line in said.splitlines() if "=" in line)
    maker, model = (said.get(f"ID_{what}_FROM_DATABASE") or said.get(f"ID_{what}_ENC", "").encode().decode("unicode_escape") for what in ("VENDOR", "MODEL"))
    return f"{maker.split(' ')[0]} {model}".strip()


def speed(name):
    """Mb/s, of a cable that is plugged in."""
    try:
        return max(0, int(Path(f"/sys/class/net/{name}/speed").read_text()))
    except (OSError, ValueError):
        return 0


def cable(name):
    try:
        return Path(f"/sys/class/net/{name}/carrier").read_text().strip() == "1"
    except OSError:
        return False


def missing(kind):
    """Packages to install before this kind of hotspot can start, or the Bluetooth remote."""
    path = os.environ.get("PATH", "") + ":/usr/sbin:/sbin"
    return [PACKAGES[c] for c in NEEDS[kind] if not shutil.which(c, path=path)] + ["python3-jeepney"] * (kind == BLUETOOTH and not find_spec("jeepney"))


def hardware(ip):
    """The hardware address this PC really sees behind an IP address."""
    try:
        rows = [line.split() for line in Path("/proc/net/arp").read_text().splitlines()[1:]]
    except OSError:
        return ""
    return next((row[3] for row in rows if row[0] == ip and row[3] != "00:00:00:00:00:00"), "")


def hotspot(loop, adapter, gateway, mac, wifi, heard, ended, admin=admin):
    """network.sh as administrator, for as long as the hotspot is on."""
    return loop.run(admin("bash", str(HERE / "linux-network.sh"), adapter, gateway, mac or "-", *wifi), heard, ended)


# this PC as a Bluetooth remote
class remote:
    """Two programs: linux-bluetooth.sh as administrator, unless this PC is set up for it already, and then linux_bluetooth.py. Used like one."""

    def __init__(self, loop, known, heard, ended, admin=admin, settings=Path("/etc/bluetooth/main.conf")):
        self.loop, self.known, self.heard, self.told_end, self.error, self.code = loop, known, heard, ended, "", None
        self.program = self.helper = None
        try:
            ready = re.search(r"^\s*DeviceID\s*=\s*\w+:0171:042f", settings.read_text(encoding="utf-8", errors="replace"), re.M | re.I)
        except OSError:
            ready = None
        if ready:
            self.start()
        else:
            self.helper = loop.run(admin("bash", str(HERE / "linux-bluetooth.sh")), lambda line: line == "ready" and self.start(), self.ended)

    def start(self):
        self.program = self.loop.run([sys.executable, "-m", "openvega.system.linux_bluetooth", ",".join(self.known) or "-"], self.heard, self.ended)

    def ended(self, child):
        if self.code is None:
            self.error, self.code = child.error, child.code or 0
            self.close()
            self.told_end(self)

    def write(self, data):
        if self.program:
            self.program.write(data)

    def close(self):
        """The program first: it puts this PC's Bluetooth name back."""
        self.code = self.code or 0
        for one in (self.program, self.helper):
            if one:
                one.close()


# USB
def boards():
    """The serial ports of the ESP32-S3 boards plugged into this PC."""
    folder = Path(PORTS[0])
    return sorted(folder.glob(PORTS[1])) if folder.is_dir() else []


def allowed(port):
    """Were you given this one with Allow? Linux takes it back when it is unplugged."""
    try:
        return port.stat().st_uid == os.getuid()
    except OSError:  # just pulled out
        return False


def unlock(port, admin=admin):
    """Linux only lets an administrator use the board. The command that lets you use it too."""
    return admin("chown", getpass.getuser(), str(port.resolve()))


class allow_line:
    """Linux only lets some users use a USB serial line. This asks for permission first, so that it doesn't get in the way once the custom OS is starting."""

    def __init__(self, serial, admin=admin):
        import grp
        self.process = None
        if os.getuid() == 0 or any(group.gr_name == "dialout" and group.gr_gid in os.getgroups() for group in grp.getgrall()):
            return
        self.process = subprocess.Popen(admin("bash", str(HERE / "linux-allow.sh"), getpass.getuser(), serial), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        if self.process.stdout.readline().strip() != "ready":
            self.process.wait()
            raise PermissionError("Password prompt cancelled.")

    def close(self):
        if self.process:
            self.process.stdin.close()


class Tap:
    """The ESP32-S3's network adapter on this PC, which linux-network.sh made. Whole Ethernet frames go in and out."""

    def __init__(self, loop, heard):
        import fcntl
        self.file, self.loop, self.heard = os.open("/dev/net/tun", os.O_RDWR | os.O_NONBLOCK), loop, heard
        fcntl.ioctl(self.file, 0x400454CA, struct.pack("16sH22x", ADAPTER.encode(), 0x1002))  # TUNSETIFF: whole frames, and nothing in front of them
        self.end, self.wake = os.pipe()
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        import select
        while True:
            ready = select.select([self.file, self.end], [], [])[0]
            if self.end in ready:
                os.close(self.end)
                os.close(self.file)
                return
            try:
                frame = os.read(self.file, 2048)
            except BlockingIOError:
                continue
            except OSError:  # network.sh took the adapter away, or it is down
                select.select([self.end], [], [], .1)
                continue
            self.loop.soon(lambda frame=frame: self.heard(frame))

    def write(self, frame):
        try:
            os.write(self.file, frame)
        except OSError:  # it is down for a moment
            pass

    def cable(self, on):
        """Whether the PC sees a cable in it."""
        import fcntl
        try:
            fcntl.ioctl(self.file, 0x400454E2, struct.pack("i", on))  # TUNSETCARRIER
        except OSError:
            pass

    def close(self):
        os.close(self.wake)
