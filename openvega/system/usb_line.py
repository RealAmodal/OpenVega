# SPDX-License-Identifier: GPL-3.0-only
"""A serial line over USB, the same on Linux, Windows and macOS: the ESP32-S3, the root helper and a running custom OS.

On Linux it needs nothing. On Windows and macOS it uses pyserial. The Custom OS repository has the same file."""
import os
import sys
from pathlib import Path

LINUX = sys.platform.startswith("linux")


def find(vendor, product="", serial=""):
    """The lines of these USB devices, such as /dev/ttyACM0 or COM5. Four letters each, as in "1d6b"."""
    found = []
    if not LINUX:
        from serial.tools import list_ports
        for port in list_ports.comports():
            if port.vid is not None and f"{port.vid:04x}" == vendor and product in ("", f"{port.pid:04x}") and serial in ("", port.serial_number):
                found.append(port.device.replace("/dev/tty.", "/dev/cu."))  # macOS: the other name waits for a modem
        return sorted(found)
    for path in sorted(Path("/sys/class/tty").glob("ttyACM*")):
        device = (path / "device").resolve().parent
        try:
            said = [(device / name).read_text().strip() if want else "" for name, want in (("idVendor", vendor), ("idProduct", product), ("serial", serial))]
        except OSError:  # just pulled out
            continue
        if said == [vendor, product, serial]:
            found.append(f"/dev/{path.name}")
    return found


class Line:
    """One that is open. PermissionError: Linux doesn't let you use it. Any other OSError: it isn't there, or not any more."""

    def __init__(self, path, speed=115200):
        self.path, self.closed = str(path), False
        if LINUX:
            self.open_linux(speed)
        else:
            import serial
            try:
                self.port = serial.Serial(self.path, speed, timeout=0, write_timeout=30)
            except serial.SerialException as why:  # Windows says "denied" when another program has it open
                raise OSError(str(why))

    def open_linux(self, speed):
        import fcntl
        import termios
        self.port = os.open(self.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            mode = termios.tcgetattr(self.port)
            mode[0], mode[1], mode[3] = 0, 0, 0
            mode[2] = termios.CS8 | termios.CREAD | termios.CLOCAL  # and not HUPCL, so closing it does not restart an ESP32-S3
            mode[4] = mode[5] = getattr(termios, f"B{speed}")
            termios.tcsetattr(self.port, termios.TCSANOW, mode)
            fcntl.ioctl(self.port, termios.TIOCEXCL)  # or Linux may try whether it is a modem
        except termios.error as why:
            os.close(self.port)
            raise OSError(str(why))

    def read(self, seconds=1):
        """What has come in, after waiting for it this long. Nothing yet: b"". OSError once it is gone."""
        if not LINUX:
            self.port.timeout = seconds
            first = self.port.read(1)  # pyserial's own errors are OSErrors
            return first and first + self.port.read(self.port.in_waiting)
        import select
        if self.closed:
            raise OSError("closed")
        if not select.select([self.port], [], [], seconds)[0]:
            return b""
        try:
            data = os.read(self.port, 65536)
        except BlockingIOError:
            return b""
        if not data:
            raise OSError("The USB connection stopped.")
        return data

    def write(self, data, seconds=30):
        """How much of it went out. TimeoutError when the other side takes nothing for this long."""
        if not LINUX:
            import serial
            try:
                return self.port.write(bytes(data[:4096]))
            except serial.SerialTimeoutException:
                raise TimeoutError("The other side takes no data.")
        import select
        while True:
            if self.closed:
                raise OSError("closed")
            if not select.select([], [self.port], [], seconds)[1]:
                raise TimeoutError("The other side takes no data.")
            try:
                return os.write(self.port, data)
            except BlockingIOError:
                continue

    def clear(self):
        """Forget what came in or was still going out."""
        if LINUX:
            import termios
            termios.tcflush(self.port, termios.TCIOFLUSH)
        else:
            self.port.reset_input_buffer()
            self.port.reset_output_buffer()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if LINUX:
            import fcntl
            import termios
            try:
                fcntl.ioctl(self.port, termios.TIOCNXCL)
            except (OSError, termios.error):  # pulled out
                pass
            os.close(self.port)
        else:
            self.port.close()
