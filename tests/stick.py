"""A Fire Stick for the checks, in plain Python, so they run on every system: it sits on the other end of OpenVega's own network and does what a stick does. Only as much
of a network as that takes, and written apart from openvega/core/ethernet.py, so the one checks the other."""
import json
import queue
import socket
import ssl
import struct
import threading

FIN, SYN, RST, ACK = 1, 2, 4, 16


def total(data):
    data += b"\0" * (len(data) % 2)
    value = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while value >> 16:
        value = (value & 0xFFFF) + (value >> 16)
    return ~value & 0xFFFF


class Stick:
    def __init__(self, mac="02:11:22:33:44:55", name="firestick-aaaaaaaaaaaaaaaa", agent="Kepler 2.0; AFTCA002 user/70 Chrome/124.0.1.2", serial="DEMO0000000000AA"):
        self.mac, self.name, self.agent, self.serial = bytes.fromhex(mac.replace(":", "")), name, agent, serial
        self.frames, self.give, self.plugged = queue.Queue(), None, False  # give: where its frames go
        self.ip = self.gateway = b"\0" * 4
        self.router, self.found, self.port, self.flows, self.lose = b"\xff" * 6, threading.Event(), 40000, {}, lambda: False  # lose: whether the next frame gets lost
        threading.Thread(target=self.run, daemon=True).start()

    # its cable: what the driver of an adapter looks like to openvega/core/responder.py
    def write(self, frame):
        if self.plugged and not self.lose():
            self.frames.put(bytes(frame))

    def cable(self, on):
        self.plugged = on

    @staticmethod
    def address(wanted):
        return wanted

    def close(self):
        self.plugged = False

    # what comes in
    def run(self):
        while True:
            frame = self.frames.get()
            if frame[12:14] == b"\x08\x06" and frame[20:22] == b"\0\1" and frame[38:42] == self.ip:  # who has our address?
                self.send(frame[6:12], b"\x08\x06", struct.pack("!HHBBH", 1, 0x800, 6, 4, 2) + self.mac + self.ip + frame[22:32])
            if frame[12:14] == b"\x08\x06" and frame[20:22] == b"\0\2" and frame[28:32] == self.gateway:
                self.router = frame[6:12]
                self.found.set()
            if frame[12:14] != b"\x08\0" or total(frame[14:34]):
                continue
            size = int.from_bytes(frame[16:18], "big")
            sender, receiver, data = frame[26:30], frame[30:34], frame[34:14 + size]
            if total(sender + receiver + bytes([0, frame[23]]) + len(data).to_bytes(2, "big") + data):
                raise AssertionError("a wrong checksum")
            theirs, ours = struct.unpack("!HH", data[:4])
            box = self.flows.get((frame[23], theirs, ours))
            if box:
                box.put((sender, data))

    def send(self, to, kind, data):
        if self.plugged and self.give and not self.lose():
            self.give((to + self.mac + kind + data).ljust(60, b"\0"))

    def packet(self, kind, to, data, sender=None):
        sender = self.ip if sender is None else sender
        at = 6 if kind == 17 else 16
        value = total(sender + to + bytes([0, kind]) + len(data).to_bytes(2, "big") + data) or 0xFFFF
        data = data[:at] + value.to_bytes(2, "big") + data[at + 2:]
        head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(data), 1, 0x4000, 64, kind, 0, sender, to)
        self.send(self.router, b"\x08\0", head[:10] + total(head).to_bytes(2, "big") + head[12:] + data)

    def ask(self, port, data, ours=0, to=b"\xff" * 4, tries=6):
        """One UDP question, asked again until there is an answer."""
        self.port += 1
        ours = ours or self.port
        box = self.flows[17, port, ours] = queue.Queue()
        for _ in range(tries):
            self.packet(17, to, struct.pack("!HHHH", ours, port, 8 + len(data), 0) + data)
            try:
                return box.get(timeout=.5)[1][8:]
            except queue.Empty:
                pass
        raise TimeoutError(f"no answer from port {port}")

    # what it does
    def join(self):
        """Gets an address."""
        self.ip, self.router = b"\0" * 4, b"\xff" * 6

        def dhcp(kind, *options):
            head = b"\1\1\6\0" + b"abcd" + b"\0" * 20 + self.mac + b"\0" * 202 + b"\x63\x82\x53\x63"
            answer = self.ask(67, head + bytes([53, 1, kind, 12, len(self.name)]) + self.name.encode() + b"".join(options) + b"\xff", ours=68)
            found, at = {}, 240
            while answer[at] != 255:
                found[answer[at]] = answer[at + 2:at + 2 + answer[at + 1]]
                at += 2 + answer[at + 1]
            return answer[16:20], found
        offer, about = dhcp(1)
        address, about = dhcp(3, b"\x32\4" + offer, b"\x36\4" + about[54])
        self.ip, self.gateway = address, about[3]
        self.find_router()
        return socket.inet_ntoa(address)

    def find_router(self):
        """Asks who has the gateway's address."""
        self.found.clear()
        for _ in range(8):
            self.send(b"\xff" * 6, b"\x08\x06", struct.pack("!HHBBH", 1, 0x800, 6, 4, 1) + self.mac + self.ip + b"\0" * 6 + self.gateway)
            if self.found.wait(.4):
                return
        raise TimeoutError("nobody has the gateway's address")

    def name_of(self, name, kind=1, server=None):
        """The address behind a name."""
        asked = b"\0\1\1\0\0\1\0\0\0\0\0\0" + b"".join(bytes([len(part)]) + part.encode() for part in name.split(".")) + b"\0" + struct.pack("!HH", kind, 1)
        answer = self.ask(53, asked, to=server or self.gateway)
        return socket.inet_ntoa(answer[-4:]) if answer[6:8] != b"\0\0" else None

    def time(self):
        return struct.unpack("!I", self.ask(123, b"\x23" + b"\0" * 47, to=self.gateway)[40:44])[0] - 2208988800

    def connect(self, port, to="93.184.216.34"):
        """A connection, as an ordinary socket."""
        self.port += 1
        return Flow(self, socket.inet_aton(to), port, self.port).open()

    def web(self, host, path="/", body=None, tls=False):
        """Asks something of a web server. Its status, and what it said."""
        link = self.connect(443 if tls else 80)
        if tls:
            how = ssl.create_default_context()
            how.check_hostname, how.verify_mode = False, ssl.CERT_NONE
            link = how.wrap_socket(link, server_hostname=host)
        data = json.dumps(body).encode() if body is not None else b""
        link.sendall(f"{'POST' if data else 'GET'} {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: {self.agent}\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data)
        answer = b""
        while more := link.recv(65536):
            answer += more
        link.close()
        head, _, said = answer.partition(b"\r\n\r\n")
        return int(head.split()[1]), said

    def config(self, name):
        """One of the configs Amazon's servers would have for it."""
        status, said = self.web("arcus-uswest.amazon.com", body={"appConfigId": f"arn:aws:remote-config:us-west-2:1:appConfig:{name}", "clientAttributes": json.dumps({"DSN": self.serial})}, tls=True)
        said = json.loads(said)
        return json.loads(said["resultVariables"]) if status == 200 and said["updatedConfigurationAvailable"] else None


class Flow:
    """One connection of the stick. It sends one packet at a time, which is slow and simple."""

    def __init__(self, stick, to, theirs, ours):
        self.stick, self.to, self.theirs, self.ours = stick, to, theirs, ours
        self.box = stick.flows[6, theirs, ours] = queue.Queue()
        self.next, self.want, self.done = 1000, 0, False
        self.inside, self.outside = socket.socketpair()

    def send(self, flags, data=b""):
        self.stick.packet(6, self.to, struct.pack("!HHIIBBHHH", self.ours, self.theirs, self.next & 0xFFFFFFFF, self.want & 0xFFFFFFFF, 5 << 4, flags, 60000, 0, 0) + data)

    def take(self, timeout):
        """The next packet that is for us and not a repeat: its flags and what is in it."""
        _, data = self.box.get(timeout=timeout)
        seq, ack, size, flags = struct.unpack("!IIBB", data[4:14])
        return seq, ack, flags, data[(size >> 4) * 4:]

    def open(self):
        for _ in range(8):
            self.send(SYN)
            try:
                seq, _, flags, _ = self.take(.5)
            except queue.Empty:
                continue
            if flags & RST:
                raise ConnectionRefusedError("refused")
            self.next, self.want = self.next + 1, seq + 1
            self.send(ACK)
            threading.Thread(target=self.run, daemon=True).start()
            return self.outside
        raise TimeoutError("nobody answers")

    def run(self):
        waiting, ended, sent = b"", False, False
        self.inside.settimeout(.01)
        while not (self.done and sent):
            if not waiting and not ended:
                try:
                    waiting = self.inside.recv(1400)
                    ended = not waiting
                except TimeoutError:
                    pass
                except OSError:
                    ended = True
            if waiting:
                self.send(ACK, waiting)
            elif ended and not sent:
                self.send(FIN | ACK)
            try:
                while True:
                    seq, ack, flags, data = self.take(.15 if waiting or ended and not sent else .01)
                    if flags & RST:
                        return self.inside.close()
                    if waiting and ack == (self.next + len(waiting)) & 0xFFFFFFFF:
                        self.next, waiting = self.next + len(waiting), b""
                    elif ended and not sent and ack == self.next + 1:
                        self.next, sent = self.next + 1, True
                    if data or flags & FIN:
                        if seq == self.want & 0xFFFFFFFF:
                            self.want += len(data)
                            if data:
                                self.inside.settimeout(20)
                                self.inside.sendall(data)
                                self.inside.settimeout(.01)
                            if flags & FIN:
                                self.want, self.done = self.want + 1, True
                                self.inside.shutdown(socket.SHUT_WR)
                        self.send(ACK)
            except queue.Empty:
                pass
            except OSError:
                return
        self.inside.close()
