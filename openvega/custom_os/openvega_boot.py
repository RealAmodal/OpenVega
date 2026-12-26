#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Starts a custom OS on a rooted Fire Stick over USB. Nothing is installed.

  openvega_boot.py check FILE                  look at an image or chainloader file
  openvega_boot.py boot CHAINLOADER IMAGE      start an image
  openvega_boot.py remote                      use this keyboard as the remote
  openvega_boot.py shell COMMAND               run a command as root in the running system

The chainloader belongs to the Vega OS version on the stick. The image is the
system to start. Any image in the format of docs/image-format.md works.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shlex
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

try:
    from openvega.custom_os import devicetree  # inside OpenVega
    from openvega.system import usb_line
except ImportError:
    import devicetree
    import usb_line

IMAGE, CHAINLOADER = "openvega-image-1", "openvega-chainloader-1"
LIMITS = {"kernel": 64 << 20, "initramfs": 128 << 20}  # what the chainloader accepts
USB = ("1d6b", "0104")
PLACE = "/tmp/openvega-boot"  # in the stick's memory, gone after a restart
SETTLE = 110  # seconds after power-on. Starting earlier often gets stuck
KEYS = ("up", "down", "left", "right", "ok", "back", "home", "menu", "playpause", "volup", "voldown", "mute")


class Failed(Exception):
    """What went wrong, in words for the person using it."""


class Package:
    """A zip file with a description and files whose checksums are checked before use."""

    def __init__(self, path, about, kind):
        try:
            self.zip = zipfile.ZipFile(path)
            self.about = json.loads(self.zip.read(about))
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            raise Failed(f"{Path(path).name} is not an OpenVega file of this kind.")
        if self.about.get("format") != kind:
            raise Failed(f"{Path(path).name} needs a different version of this tool.")
        self.files = self.about["files"]
        if not set(self.files) <= {"module", "client", "kernel", "initramfs", "filesystem"}:
            raise Failed(f"{Path(path).name} is not an OpenVega file of this kind.")

    def unpack(self, name, folder):
        """Writes one file into a folder and returns its path."""
        entry, target, digest, size = self.files[name], Path(folder, name), hashlib.sha256(), 0
        with self.zip.open(entry["path"]) as source, target.open("wb") as out:
            while block := source.read(1 << 20):
                digest.update(block)
                size += len(block)
                out.write(block)
        if (size, digest.hexdigest()) != (entry["size"], entry["sha256"]):
            raise Failed("The download is damaged. Download it again.")
        return target


class Image(Package):
    def __init__(self, path):
        super().__init__(path, "image.json", IMAGE)
        if not {"kernel", "initramfs"} <= set(self.files):
            raise Failed("The image has no kernel or startup files.")
        for name, limit in LIMITS.items():
            if not 0 < self.files[name]["size"] <= limit:
                raise Failed(f"The image's {name} is too big for the chainloader.")


class Chainloader(Package):
    def __init__(self, path):
        super().__init__(path, "chainloader.json", CHAINLOADER)


def fnv(path):
    """The checksum the chainloader reports for what it holds in memory."""
    value = 2166136261
    for byte in Path(path).read_bytes():
        value = (value ^ byte) * 16777619 & 0xFFFFFFFF
    return f"{value:08x}"


class Port:
    """The USB serial line of a running custom OS."""

    def __init__(self, serial, log=None):
        self.path = self.find(serial)
        if not self.path:
            raise Failed("No custom OS found on USB.")
        try:
            self.line = usb_line.Line(self.path)
        except PermissionError:
            raise Failed(f"This computer does not let you use {self.path}. Add yourself to the dialout group, then log in again.")
        except OSError as why:
            raise Failed(f"Could not open {self.path}: {why.strerror or why}")
        self.text, self.gone, self.more = "", False, threading.Condition()
        self.log = open(log, "ab") if log else None
        threading.Thread(target=self._read, daemon=True).start()

    @staticmethod
    def find(serial):
        return next(iter(usb_line.find(*USB, serial)), None)

    def _read(self):
        try:
            while True:
                data = self.line.read(1)
                if not data:
                    continue
                if self.log:
                    self.log.write(data)
                    self.log.flush()
                with self.more:
                    self.text = (self.text + data.decode("utf-8", "replace"))[-(4 << 20):]
                    self.more.notify_all()
        except (OSError, ValueError):
            pass
        with self.more:
            self.gone = True
            self.more.notify_all()

    def wait(self, wanted, seconds, stop=None):
        """The match of `wanted` in everything received so far, or None when time is up."""
        end = time.monotonic() + seconds
        with self.more:
            while True:
                if stop and re.search(stop, self.text):
                    raise Failed("The custom OS could not unpack its files. Unplug the Fire Stick, then try again.")
                if found := re.search(wanted, self.text):
                    return found
                left = end - time.monotonic()
                if left <= 0:
                    return None
                if self.gone:
                    raise Failed("The USB connection stopped. Check the cable, then try again.")
                self.more.wait(left)

    def send(self, blocks, total, progress):
        done = 0
        for block in blocks:
            block = memoryview(block)
            while block:
                try:
                    count = 0 if self.gone else self.line.write(block)
                except TimeoutError:
                    count = 0
                except OSError:
                    raise Failed("The USB connection stopped. Check the cable, then try again.")
                if not count:
                    raise Failed("The Fire Stick stopped taking data. Unplug it, then try again.")
                block, done = block[count:], done + count
                progress(min(done / total, 1))

    def close(self):
        self.line.close()

    def key(self, name):
        if name in KEYS:
            self.line.write(f"echo {name} > /dev/callie-remote\n".encode())

    def shell(self, command, seconds=30):
        """Runs a command as root and returns what it printed. The system log shares the line and is left out."""
        mark = f"Q{time.monotonic_ns()}"
        self.line.write(f"echo {mark}-S; ( {command} ) 2>&1; echo {mark}-E\n".encode())
        said = self.wait(rf"(?ms)^{mark}-S\r*\n(.*?)^{mark}-E\r*$", seconds)
        if not said:
            raise Failed("The command did not finish.")
        lines = said[1].replace("\r", "").splitlines()
        return "\n".join(line for line in lines if not re.match(r"\d+,\d+,\d+,|  ?(SUBSYSTEM|DEVICE)=", line))


def check(stick, loader, image):
    """Refuses anything this chainloader and image were not made for."""
    model = re.search(r'PRODUCT_MODEL="?(\w+)', stick.shell("cat /etc/platform-info")[1])
    version = stick.shell("cat /etc/os-release")[1]
    if not model or model[1] != loader.about["model"] or model[1] not in image.about["models"]:
        raise Failed("This Fire Stick model is not supported.")
    if not any(fingerprint in version for fingerprint in loader.about["firmware"].values()):
        raise Failed(f"This chainloader is only for Vega OS {', '.join(loader.about['firmware'])}.")
    if "uid=0" not in stick.root("/usr/bin/id")[1]:
        raise Failed("The Fire Stick needs root first.")


def prepare(stick, loader, image, folder, say):
    """Copies everything into the stick's memory and lets the chainloader load it. Vega OS keeps running."""
    code, said = stick.root("base64 /sys/firmware/fdt", 30)
    try:
        running = base64.b64decode("".join(said.split()), validate=True) if code == 0 else b""
        kernel, startup = image.unpack("kernel", folder), image.unpack("initramfs", folder)
        tree = Path(folder, "devicetree")
        tree.write_bytes(devicetree.build(running, image.about, startup.stat().st_size))
    except ValueError as why:
        raise Failed(f"Could not read the Fire Stick's hardware description: {why}.")
    if struct.unpack_from("<I", kernel.read_bytes()[:64], 0x24)[0] != 0x016F2818:
        raise Failed("The image's kernel is not one this Fire Stick can run.")
    say("Copying to the Fire Stick")
    files = {name: loader.unpack(name, folder) for name in ("module", "client")} | {"kernel": kernel, "devicetree": tree, "initramfs": startup}
    if stick.shell(f"rm -rf {PLACE} && mkdir -m 0755 {PLACE}")[0]:
        raise Failed("Could not make room on the Fire Stick. Restart it, then try again.")
    for name, path in files.items():
        stick.push(path, f"{PLACE}/{name}")
    _, sums = stick.shell(f"chmod 0555 {PLACE}/client; cd {PLACE} && sha256sum {' '.join(files)}", 60)
    if dict(reversed(line.split()) for line in sums.splitlines() if len(line.split()) == 2) != {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()}:
        raise Failed("The files did not arrive in one piece. Try again.")
    if re.search(r"^callie_chainload\s", stick.root("/sbin/lsmod")[1], re.M):
        stick.root("/sbin/rmmod callie_chainload")
    code, said = stick.root(f"/sbin/insmod {PLACE}/module", 30)
    if code:
        raise Failed(f"The Fire Stick refused the chainloader: {said or code}")
    command = " ".join([f"{PLACE}/client", *(f"{PLACE}/{name}" for name in ("kernel", "devicetree", "initramfs")), *loader.about["addresses"]])
    code, said = stick.root(f"{command} --prepare-only", 60)
    want = "kernel={} fdt={} initrd={}".format(*(fnv(files[name]) for name in ("kernel", "devicetree", "initramfs")))
    if code or want not in said:
        stick.root("/sbin/rmmod callie_chainload")
        raise Failed("The chainloader could not load this image. Vega OS is still running.")
    return command


def boot(stick, loader, image, say=print, progress=lambda part: None, log=None):
    """Starts `image` and returns its Port once it is ready.

    `stick` needs three calls: shell(script, timeout) and root(script, timeout), which both return
    (exit code, output), and push(local, remote).
    """
    say("Checking the Fire Stick")
    check(stick, loader, image)
    before = stick.shell("cat /proc/sys/kernel/random/boot_id")[1]
    usb = image.about["usb"]
    with tempfile.TemporaryDirectory(prefix="openvega-") as folder:  # holds the stick's own hardware description, so it is deleted right after
        system = image.unpack("filesystem", folder) if "filesystem" in image.files else None
        up = float(stick.shell("cat /proc/uptime")[1].split()[0])
        if up < SETTLE:
            say("Waiting for the Fire Stick to finish starting")
            time.sleep(SETTLE - up)
        command = prepare(stick, loader, image, folder, say)
        say(f"Starting {image.about['name']}")
        try:
            code, said = stick.root(f"{command} --execute", 25)  # does not come back when it works
            if code not in (0, 255) and "PREPARED" not in said:
                raise Failed(f"The chainloader stopped: {said or code}")
        except Failed:
            raise
        except Exception:
            pass
        end = time.monotonic() + 60
        while not Port.find(usb["serial"]):
            if time.monotonic() > end:
                try:
                    now = stick.shell("cat /proc/sys/kernel/random/boot_id", 10)[1]
                except Exception:
                    now = ""
                if now == before:
                    raise Failed("The Fire Stick stayed in Vega OS. Unplug it for 10 seconds, then try again.")
                raise Failed("It did not start. Unplug the Fire Stick for 10 seconds, then try again.")
            time.sleep(.5)
        time.sleep(1)
        port = Port(usb["serial"], log)
        if system:
            size = system.stat().st_size
            ready = port.wait(r"payload-ready size=(\d+)", 60)
            if not ready:
                raise Failed("It got stuck while starting. Unplug the Fire Stick for 10 seconds, then try again.")
            if int(ready[1]) != size:
                raise Failed("The image's files do not belong together. Download it again.")
            time.sleep(5)  # programs on the computer that try out new serial ports are done by then
            say(f"Sending {image.about['name']}")
            with system.open("rb") as source:
                port.send(blocks(source), size + 16, progress)
    say(f"{image.about['name']} is starting")
    if not port.wait(usb["ready"], usb.get("seconds", 300), stop="CALLIE-PREINIT-FAILED"):
        raise Failed(f"{image.about['name']} did not start. Unplug the Fire Stick for 10 seconds, then try again.")
    say(f"{image.about['name']} is ready. Unplug the Fire Stick to go back to Vega OS.")
    return port


def blocks(source):
    yield b"CALLIEPAYLOAD01\n"
    while block := source.read(1 << 16):
        yield block


class Stick:
    """A stick over ADB, with root through OpenVega's helper."""
    HELPERS = ("/tmp/openvega-roothelper", "/var/lib/developer/openvega-roothelper")

    def __init__(self, adb="adb", device=""):
        self.start, self.helper = [adb, *(["-s", device] if device else [])], ""

    def run(self, *words, timeout=60):
        try:
            done = subprocess.run([*self.start, *words], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
        except FileNotFoundError:
            raise Failed(f"{self.start[0]} was not found.")
        except subprocess.TimeoutExpired:
            return 255, ""
        return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace")

    def shell(self, script, timeout=60):
        said = self.run("shell", f'{script}\necho "\nEXIT=$?"', timeout=timeout)[1]
        found = re.search(r"^EXIT=(\d+)\s*$", said, re.M)
        return (int(found[1]), said[:found.start()].strip()) if found else (255, said.strip())

    def root(self, script, timeout=60):
        for helper in [self.helper] if self.helper else self.HELPERS:
            said = self.run("shell", f"{helper} {shlex.quote(script)}", timeout=timeout)[1]
            if found := re.search(r"^OPENVEGA_EXIT=(\d+)\s*$", said, re.M):
                self.helper = helper
                return int(found[1]), said[:found.start()].strip()
        return 255, said.strip()

    def push(self, local, remote):
        if self.run("push", str(local), remote, timeout=120)[0]:
            raise Failed("Could not copy to the Fire Stick.")


def remote():
    port = Port("CALLIEAOSP01")
    if os.name == "nt":
        raise Failed("Not on Windows yet: use OpenVega's remote.")
    import termios
    import tty
    names = {"\x1b[A": "up", "\x1b[B": "down", "\x1b[C": "right", "\x1b[D": "left", "\r": "ok", "\n": "ok", "\x7f": "back", "\x1b": "back",
             "h": "home", "m": "menu", " ": "playpause", "+": "volup", "=": "volup", "-": "voldown"}
    print("Arrows, Enter: OK, Backspace: Back, H: Home, M: Menu, Space: Play/Pause, + and -: Volume, Q: Quit")
    before = termios.tcgetattr(0)
    try:
        tty.setcbreak(0)
        while (pressed := os.read(0, 8).decode("utf-8", "replace")) not in ("q", ""):
            port.key(names.get(pressed, ""))
    finally:
        termios.tcsetattr(0, termios.TCSADRAIN, before)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    todo = parser.add_subparsers(dest="todo", required=True)
    look = todo.add_parser("check")
    look.add_argument("file")
    start = todo.add_parser("boot")
    start.add_argument("chainloader")
    start.add_argument("image")
    start.add_argument("--adb", default="adb", help="the ADB program, when it is not installed")
    start.add_argument("--device", default="", help="which stick, when there are several")
    start.add_argument("--log", help="save the USB log. It contains your stick's addresses")
    todo.add_parser("remote")
    todo.add_parser("shell").add_argument("command")
    chosen = parser.parse_args()
    try:
        if chosen.todo == "check":
            names = zipfile.ZipFile(chosen.file).namelist() if zipfile.is_zipfile(chosen.file) else []
            package = (Chainloader if "chainloader.json" in names else Image)(chosen.file)
            with tempfile.TemporaryDirectory(prefix="openvega-") as folder:
                for name in package.files:
                    package.unpack(name, folder)
            print(f"{package.about['name']}: all files are complete.")
        elif chosen.todo == "remote":
            remote()
        elif chosen.todo == "shell":
            print(Port("CALLIEAOSP01" if Port.find("CALLIEAOSP01") else "OPENVEGA001").shell(chosen.command))
        else:
            shown = [-1]

            def progress(part):
                if int(part * 100) != shown[0]:
                    shown[0] = int(part * 100)
                    print(f"\r{shown[0]}%", end="\n" if part == 1 else "", flush=True)
            boot(Stick(chosen.adb, chosen.device), Chainloader(chosen.chainloader), Image(chosen.image), progress=progress, log=chosen.log)
    except Failed as why:
        sys.exit(str(why))
    except KeyboardInterrupt:
        sys.exit(1)


if __name__ == "__main__":
    main()
