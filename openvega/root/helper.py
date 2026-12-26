"""Talks to the early boot root helper on a Fire Stick, over USB or the network, for when ADB or normal root doesn't work.

From a terminal:  python3 -m openvega.root.helper ADDRESS   or   usb"""
import hashlib
import hmac
import re
import secrets
import shlex
import socket
import time

from openvega.core import log
from openvega.root.rooting import Failed, key
from openvega.system import usb_line

PORT, USB = 58585, ("1949", "2138")  # the stick's own USB ids
END = re.compile(r"^OPENVEGA_(EXIT|SIGNAL)=(\d+)\s*$")
LOST = "Lost the connection to the Fire Stick."


class Helper:
    stopped = False

    def root(self, command, timeout=None, heard=None):
        """The exit code and output of a command run as root. Like ssh, a command takes as long as it needs: timeout
        only limits a wait with nothing coming back. heard gets each line as it comes."""
        lines, blank = [], 0  # empty lines wait for what comes next: the ones before the exit code are not output

        log.write("root helper", "$ " + command)

        def keep(line):
            log.write("root helper", line)
            lines.append(line)
            if heard:
                heard(line)
        answer = self.ask("EXEC " + command, timeout)
        try:
            for line in answer:
                found = END.match(line)
                if found:
                    return int(found[2]) + (128 if found[1] == "SIGNAL" else 0), "\n".join(lines).strip()
                if not line:
                    blank += 1
                    continue
                for _ in range(blank):
                    keep("")
                blank = 0
                keep(line)
        finally:
            answer.close()
        if self.stopped:
            raise Failed("")
        if not lines:
            raise Failed("The root helper did not answer.")
        if not heard:
            raise Failed("\n".join(lines).strip())
        raise Failed("" if lines[-1].startswith(("ERROR", "DENIED")) else LOST)

    def stop(self):
        """Stops waiting for the answer."""
        self.stopped = True


def keep_alive(link):
    """Like ssh's ServerAliveInterval: a Fire Stick that was switched off or left the network is noticed in about
    30 seconds, while a quiet command still runs as long as it needs."""
    link.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    for name, value in (("TCP_KEEPIDLE", 15), ("TCP_KEEPINTVL", 5), ("TCP_KEEPCNT", 3), ("TCP_USER_TIMEOUT", 30000)):
        try:
            link.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
        except (AttributeError, OSError):
            pass


class Network(Helper):
    def __init__(self, address, password=""):
        self.address, self.password, self.link = address, password, None

    def ask(self, line, timeout):
        try:
            link = socket.create_connection((self.address, PORT), timeout=5)
        except OSError as why:
            raise Failed(f"Could not reach the root helper: {why}")
        with link, link.makefile("rwb") as file:
            try:
                hello = file.readline(256).decode("ascii", "replace").split()
                if len(hello) != 4 or hello[0] != "OPENVEGA_AUTH":
                    raise Failed("This is not OpenVega's root helper.")
                ours = key(self.password, bytes.fromhex(hello[3]))
                file.write(f"AUTH {hmac.new(ours, bytes.fromhex(hello[1]), hashlib.sha256).hexdigest()}\n".encode())
                file.flush()
                if file.readline(64) != b"OPENVEGA_AUTH_OK\n":
                    raise Failed("Wrong password.")
            except (OSError, ValueError) as why:
                raise Failed(f"Could not reach the root helper: {why}")
            keep_alive(link)
            link.settimeout(timeout)
            self.link = link
            try:
                if self.stopped:
                    return
                file.write(line.encode() + b"\n")
                file.flush()
                for raw in file:
                    yield raw.decode("utf-8", "replace").rstrip("\r\n")
            except OSError:
                if not self.stopped:
                    raise Failed(LOST)
            finally:
                self.link = None

    def stop(self):
        super().stop()
        link = self.link
        if link:
            try:
                link.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Usb(Helper):
    """The USB line carries one command at a time. Each one is marked, so what is left of an earlier one, if OpenVega
    stopped waiting for it, is never taken for the answer."""

    def __init__(self, port):
        self.port = port

    def ask(self, line, timeout):
        try:
            port = usb_line.Line(self.port)
        except OSError as why:
            raise Failed(f"Could not open {self.port}: {why.strerror or why}")
        mark = "OPENVEGA_BEGIN_" + secrets.token_hex(6)
        if line.startswith("EXEC "):
            line = f"EXEC echo {mark}; eval {shlex.quote(line[5:])}"
        try:
            port.clear()
            port.write(line.encode() + b"\n")
            waiting, ours, last = b"", not line.startswith("EXEC "), time.monotonic()
            while not self.stopped:
                more = port.read(.2)
                if not more:
                    if timeout is not None and time.monotonic() - last > timeout:
                        raise Failed("The root helper did not answer.")
                    continue
                waiting, last = waiting + more, time.monotonic()
                *complete, waiting = waiting.split(b"\n")
                for raw in complete:
                    text = raw.decode("utf-8", "replace").rstrip("\r")
                    if ours:
                        yield text
                    elif text == mark:
                        ours = True
                    elif text.startswith("ERROR "):  # the helper could not reach the root program
                        yield text
                        return
        except OSError as why:
            raise Failed(f"The USB connection stopped: {why.strerror or why}")
        finally:
            port.close()


def usb_ports():
    """Sticks with the root helper on a USB cable."""
    return usb_line.find(*USB)


def main(args):
    import getpass
    if len(args) != 1:
        return "python3 -m openvega.root.helper ADDRESS   or   usb"
    if args[0] == "usb":
        ports = usb_ports()
        if not ports:
            return "No Fire Stick with the root helper on USB."
        way = Usb(str(ports[0]))
    else:
        way = Network(args[0], getpass.getpass("Password: "))
    while True:
        try:
            line = input("# ")
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if line.strip():
            try:
                code, _ = way.root(line, heard=print)
            except Failed as why:
                if str(why) == "Wrong password.":
                    return str(why)
                if str(why):
                    print(why)
                continue
            except KeyboardInterrupt:
                print("\nStopped waiting.")
                continue
            if code:
                print(f"exit {code}")


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
