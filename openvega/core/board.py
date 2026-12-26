"""An ESP32-S3 board: a USB keyboard and a USB Ethernet adapter in one, for the stick it is plugged into. esp32-s3/main/main.c is what runs on it."""
import os
import queue
import re
import struct
import threading
import time
import traceback
import zlib

from openvega import HOME
from openvega.core import log
from openvega.core.loop import Signal
from openvega.core.names import BOARD, USB
from openvega.core.presses import Presses
from openvega.core.tools import FAILED, WORKING, Doing
from openvega.system import here as system

IMAGE = HOME.parent / "esp32-s3/openvega-esp32-s3.bin"  # OpenVega's firmware for it
SPEED = 2000000  # also in main.c
VERSION = 5  # of its firmware, which says it
PINS = 1, 2, *range(4, 19), 21, *range(38, 43), 47  # the GPIOs that can be its CEC pin. Also in cec.c


def plugged():
    """The one OpenVega uses: the first."""
    return next(iter(system.boards()), None)


def pack(kind, data):
    """One message to the board. main.c says how they look."""
    whole = kind + data
    whole += struct.pack("<I", zlib.crc32(whole))
    return b"\xc0" + whole.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc") + b"\xc0"


def unpack(piece):
    """What was between two 0xC0, or nothing if it was damaged on the way."""
    whole = piece.replace(b"\xdb\xdc", b"\xc0").replace(b"\xdb\xdd", b"\xdb")
    good = len(whole) > 4 and struct.unpack("<I", whole[-4:])[0] == zlib.crc32(whole[:-4])
    return (whole[:1], whole[1:-4]) if good else (b"", b"")


class Cable:
    """The serial line to the board. It is read and written beside the loop, because either can take a while."""

    def __init__(self, loop, path, heard, gone):
        self.line, self.loop, self.heard, self.gone, self.over = system.Line(path, SPEED), loop, heard, gone, False
        self.out, self.waiting = queue.Queue(), 0  # waiting: bytes that still have to go out
        for work in (self.read, self.write):
            threading.Thread(target=work, daemon=True).start()

    def read(self):
        try:
            while not self.over:
                data = self.line.read(.5)
                if data:
                    self.loop.soon(lambda data=data: self.over or self.heard(data))
        except (OSError, ValueError):  # pulled out
            self.loop.soon(lambda: self.over or self.gone())

    def write(self):
        try:
            while (data := self.out.get()) is not None:
                view = memoryview(data)
                while view and not self.over:
                    view = view[self.line.write(view):]
                self.waiting -= len(data)
        except (OSError, ValueError):
            self.loop.soon(lambda: self.over or self.gone())

    def send(self, data):
        self.waiting += len(data)
        self.out.put(data)

    def close(self):
        self.over = True
        self.out.put(None)
        self.line.close()


class Board(Presses):
    """The one that is plugged in, and how it is."""
    letter = "A"  # each board keeps its own

    def __init__(self, loop, unlock=None):
        super().__init__(loop)
        self.changed, self.frame = Signal(), Signal()  # frame: one Ethernet frame from the stick
        self.unlock_with = unlock or system.unlock
        self.port = self.cable = None
        self.locked = self.known = self.ready = self.awake = False  # known: it runs OpenVega's firmware. ready: it is in a stick
        self.link = False  # whether the stick sees a cable in its Ethernet adapter
        self.pin = self.cec = 0  # pin: for CEC. cec: where the stick is on that wire
        self.opened = self.heard = self.since = self.version = 0  # since: when it was put in a stick
        self.doing = Doing()  # its firmware going on: "firmware"
        self.rest, self.beat = b"", None

    def label(self):
        """Its whole name."""
        return f"{BOARD}-{self.letter}"

    def mark(self):
        """What is on its icon: the end of that."""
        return f"S3-{self.letter}"

    def look(self):
        """Use the board that is plugged in. It says every second how it is."""
        port = plugged()
        if not port and not self.working():
            self.doing.end("firmware")
        if self.working() or (port == self.port and (self.cable is not None or not port)):
            return
        if port == self.port and self.locked and not os.access(port, os.R_OK | os.W_OK):
            return
        self.close()
        self.port = port
        if port:
            self.open()

    def open(self):
        try:
            self.cable = Cable(self.loop, self.port, self.read, self.close)
        except PermissionError:
            log.changed("esp32-s3", "open", traceback.format_exc().rstrip())
            return self.show(locked=True)
        except OSError:
            log.changed("esp32-s3", "open", traceback.format_exc().rstrip())
            return
        log.write("esp32-s3", f"opened {self.port}")
        self.opened = time.monotonic()
        self.beat = self.loop.every(1, self.every_second)
        self.every_second()

    def show(self, **now):
        before = [getattr(self, name) for name in now]
        if now.get("ready") and not self.ready:
            self.since = time.monotonic()
        self.__dict__.update(now)
        if before != list(now.values()):
            self.changed.emit()

    def working(self):
        return self.doing.state("firmware") == WORKING

    def says(self):
        """How far its firmware is, while that goes on."""
        return f"{WORKING} {self.doing.why('firmware')}".strip() if self.working() else ""

    def state(self):
        """What to do before it can be used: "allow", "wait", "install" or nothing."""
        failed = self.doing.state("firmware") == FAILED
        if self.known and not failed:
            return ""
        return "allow" if self.locked else "wait" if self.working() or not failed and (self.cable is None or time.monotonic() - self.opened < 3) else "install"

    def close(self):
        if self.beat:
            self.beat.stop()
            self.beat = None
        if self.cable is not None:
            self.cable.close()
        self.cable, self.port, self.rest = None, None, b""
        self.finish(False)
        self.show(known=False, ready=False, awake=False, locked=False, cec=0, pairing=False, remotes=[])

    def every_second(self):
        if self.known and time.monotonic() - self.heard > 4:
            log.write("esp32-s3", f"nothing heard from it for {time.monotonic() - self.heard:.1f} s")
            self.show(known=False, ready=False, awake=False, cec=0, pairing=False, remotes=[])
        elif not self.known and 3 <= time.monotonic() - self.opened < 4.5:
            self.changed.emit()  # it has had its time to answer
        self.say(f"LINK {int(self.link)}")  # without this it takes the link down

    def say(self, text):
        if self.cable is not None:
            (log.changed if text.startswith("LINK ") else lambda source, _, words: log.write(source, words))("esp32-s3", "to", "< " + text)
        self.send(b"T", text.encode())

    def send(self, kind, data):
        if self.cable is not None:
            self.cable.send(pack(kind, data))

    def read(self, data):
        *pieces, self.rest = (self.rest + data).split(b"\xc0")
        self.rest = self.rest[-4096:]  # a board with other firmware may never send one
        for piece in pieces:
            kind, data = unpack(piece)
            if kind == b"E":
                self.frame.emit(data)
            elif kind == b"T":
                self.told(data.decode(errors="replace"))

    def told(self, text):
        (log.changed if text.startswith("BOARD ") else lambda source, _, words: log.write(source, words))("esp32-s3", "from", text)
        if text.startswith("BOARD "):
            _, version, *words = text.split()
            now = {"pin": "0", "cec": "0", "pairing": "0", "remotes": "-", **dict(word.split("=") for word in words)}  # older firmware doesn't say all of it
            self.heard, self.version = time.monotonic(), int(version)
            self.show(known=True, ready=now["mounted"] == "1", awake=now["awake"] == "1", pin=int(now["pin"]), cec=int(now["cec"]), pairing=now["pairing"] == "1",
                      remotes=[a for a in now["remotes"].split(",") if a != "-"])
        elif text in ("OK", "ERR"):
            self.finish(text == "OK")

    # its Ethernet
    def set_link(self, on):
        self.link = on
        self.say(f"LINK {int(on)}")

    def give(self, frame):
        """One Ethernet frame for the stick."""
        if self.link and self.cable is not None and self.cable.waiting < 60000:  # it is slower than this computer. Whoever sent it sends it again
            self.send(b"E", frame)

    def renew(self):
        """Another hardware address, so the stick sees an adapter it does not know."""
        self.say("NEW")

    # its buttons
    def can_send(self):
        return self.cable is not None and (self.ready or self.way != USB)

    def use_pin(self, pin):
        """The GPIO that HDMI CEC is on. It remembers that itself."""
        self.say(f"PIN {pin}")

    # getting it ready
    def unlock(self):
        """The command that lets you use it, where the system wants an administrator for that."""
        return self.unlock_with(self.port)

    def install(self):
        """Put OpenVega's firmware on it."""
        port, tool, said = self.port, system.program("esptool"), []
        self.doing.go("firmware", WORKING)  # first, or the port is opened again as soon as it is closed
        self.close()

        def read(line):
            said.append(line)
            far = re.findall(r"(\d+)(?:\.\d+)? ?%", "\n".join(said))
            if far and self.doing.why("firmware") != f"{far[-1]}%":
                self.doing.go("firmware", WORKING, f"{far[-1]}%")
                self.changed.emit()

        def ended(child):
            if not self.working():
                return
            words = "\n".join(said)
            wrong = "" if child.code == 0 else f"This is not an {BOARD}." if "This chip is" in words else (
                f"The {BOARD} did not answer. Hold its BOOT button and try again." if "Failed to connect" in words else "The firmware was not installed.")
            self.doing.go("firmware", FAILED, wrong) if wrong else self.doing.end("firmware")
            self.look()
            self.changed.emit()
        self.changed.emit()
        # --no-stub: Ubuntu's esptool comes without the helper program for this chip
        self.loop.run([tool, "--chip", "esp32s3", "--port", str(port), "--baud", "921600", "--no-stub", "write_flash", "0x0", str(IMAGE)], read, ended, together=True)
