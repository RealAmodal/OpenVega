"""ADB without the adb program, for Android: just enough of it for what OpenVega does. A stick's own ADB asks for no key.

Google's description of it: https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/protocol.txt"""
import os
import stat
import struct
import threading
import time

CONNECT, AUTH, OPEN, READY, WRITE, CLOSE = (int.from_bytes(name, "little") for name in (b"CNXN", b"AUTH", b"OPEN", b"OKAY", b"WRTE", b"CLSE"))
LARGEST, PIECE = 1 << 18, 1 << 16  # bytes in one message, and in one piece of a file
sticks, lock = {}, threading.Lock()  # the names of the ones "connect" was asked for


class Lost(OSError):
    """The stick is gone, or never was there."""


class Line:
    """One connection to a stick, for one thing at a time."""

    def __init__(self, link, timeout):
        self.link, self.end = link, time.monotonic() + timeout
        self.most, self.theirs = 4096, 0
        self.send(CONNECT, 0x01000001, LARGEST, b"host::features=shell_v2,cmd\0")
        while True:
            kind, _, most, _ = self.take()
            if kind == CONNECT:
                self.most = min(most, LARGEST)
                return
            if kind == AUTH:
                raise Lost("The Fire Stick asks for a key.")

    def send(self, kind, first, second, data=b""):
        self.link.sendall(struct.pack("<6I", kind, first, second, len(data), sum(data) & 0xFFFFFFFF, kind ^ 0xFFFFFFFF) + data)

    def exactly(self, size):
        data = b""
        while len(data) < size:
            left = self.end - time.monotonic()
            if left <= 0:
                raise TimeoutError("The Fire Stick stopped answering.")
            self.link.settimeout(left)
            more = self.link.recv(min(size - len(data), 1 << 16))
            if not more:
                raise Lost("The Fire Stick closed the connection.")
            data += more
        return data

    def take(self):
        kind, first, second, size, _, check = struct.unpack("<6I", self.exactly(24))
        if check != kind ^ 0xFFFFFFFF or size > 1 << 20:
            raise Lost("That is not ADB.")
        return kind, first, second, self.exactly(size)

    def open(self, what):
        self.send(OPEN, 1, 0, what.encode() + b"\0")
        kind, self.theirs, _, _ = self.take()
        if kind != READY:
            raise Lost(f"The Fire Stick refused {what.partition(':')[0]}.")

    def read(self):
        """The next that comes in, or nothing at its end."""
        while True:
            kind, _, _, data = self.take()
            if kind == WRITE:
                self.send(READY, 1, self.theirs)
                return data
            if kind == CLOSE:
                return b""

    def write(self, data):
        """All of it. Each message waits until the stick has the one before. Gives back what the stick said meanwhile."""
        said = b""
        for at in range(0, len(data), self.most):
            self.send(WRITE, 1, self.theirs, data[at:at + self.most])
            while (taken := self.take())[0] != READY:
                if taken[0] == WRITE:
                    said += taken[3]
                    self.send(READY, 1, self.theirs)
                elif taken[0] == CLOSE:
                    raise Lost("The Fire Stick closed the connection.")
        return said

    def close(self):
        self.link.close()


def shell(line, command):
    """Its exit code, and what it printed."""
    line.open("shell,v2,raw:" + command)
    data, said, code = b"", b"", 255
    while more := line.read():
        data += more
        while len(data) >= 5 and len(data) >= 5 + (size := int.from_bytes(data[1:5], "little")):
            kind, piece, data = data[0], data[5:5 + size], data[5 + size:]
            if kind in (1, 2):
                said += piece
            elif kind == 3:
                code = piece[0]
    return code, said


def push(line, local, remote):
    line.open("sync:")
    about, said = os.stat(local), b""
    name = f"{remote},{stat.S_IFREG | about.st_mode & 0o777}".encode()
    said += line.write(b"SEND" + len(name).to_bytes(4, "little") + name)
    with open(local, "rb") as file:
        while piece := file.read(PIECE):
            said += line.write(b"DATA" + len(piece).to_bytes(4, "little") + piece)
    said += line.write(b"DONE" + int(about.st_mtime).to_bytes(4, "little"))
    while len(said) < 8 or said[:4] == b"FAIL" and len(said) < 8 + int.from_bytes(said[4:8], "little"):
        more = line.read()
        if not more:
            break
        said += more
    return (0, b"") if said[:4] == b"OKAY" else (1, said[8:] or b"The Fire Stick did not take the file.")


def pull(line, remote, local):
    line.open("sync:")
    name, data = remote.encode(), b""
    line.write(b"RECV" + len(name).to_bytes(4, "little") + name)

    def need(size):
        nonlocal data
        while len(data) < size:
            more = line.read()
            if not more:
                raise Lost("The Fire Stick closed the connection.")
            data += more
        piece, data = data[:size], data[size:]
        return piece
    with open(local, "wb") as file:
        while True:
            kind, size = need(4), int.from_bytes(need(4), "little")
            if kind == b"DATA":
                file.write(need(size))
            elif kind == b"DONE":
                return 0, b""
            else:
                return 1, need(size)


def run(words, timeout):
    """What the adb program would do with these words: its exit code, and what it says."""
    words, name = list(words), None
    if words[:1] == ["-s"]:
        name, words = words[1], words[2:]
    what, *rest = words
    if what == "devices":
        with lock:
            names = list(sticks)
        alive = [name for name in names if run(["-s", name, "shell", "true"], 6)[0] == 0]
        return 0, "".join(["List of devices attached\n", *(f"{name}\tdevice\n" for name in alive)]).encode()
    if what == "connect":
        with lock:
            sticks[rest[0]] = True
        code, said = run(["-s", rest[0], "shell", "true"], 8)
        if code:
            with lock:
                sticks.pop(rest[0], None)
            return 1, f"failed to connect to {rest[0]}: ".encode() + said
        return 0, f"connected to {rest[0]}".encode()
    line = None
    try:
        address, _, port = name.rpartition(":")
        line = Line(reach(address, int(port), min(timeout, 8)), timeout)
        if what == "shell":
            return shell(line, " ".join(rest))
        if what == "push":
            return push(line, rest[0], rest[1])
        if what == "pull":
            return pull(line, rest[0], rest[1])
        raise ValueError(what)
    except (OSError, ValueError, IndexError, struct.error) as why:
        if isinstance(why, TimeoutError) and line:
            raise
        return 1, f"error: device '{name}' not found ({why})".encode()
    finally:
        if line:
            line.close()


def reach(address, port, timeout):
    """A connection to the stick. The Android app puts its own way here, because there the sticks are on OpenVega's own network."""
    import socket
    return socket.create_connection((address, port), timeout)

