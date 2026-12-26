"""A small network of OpenVega's own, for where the system has none to give: whole Ethernet frames go in and out, and nothing else of the computer is needed.
No administrator, no driver, no open port, nothing for a firewall to ask about.

It is the gateway of one hotspot. A stick gets an address (DHCP), names (DNS) and the time (NTP) from it, and its web requests to any address end up at the
responder, just as system/linux-network.sh does it with the kernel. Everything else goes nowhere. connect() goes the other way: to a port on the stick.

One thread does all of it. Each connection of a stick is one end of a socket pair, so the servers in responder.py can't tell the difference."""
import collections
import random
import selectors
import socket
import struct
import threading
import time

ANYONE = b"\xff" * 6
ADDRESS = "02:4f:56:45:53:33"  # our hardware address until a new network is asked for, the same every time, like a real adapter
IPV4, ARP, TCP, UDP, ICMP = 0x0800, 0x0806, 6, 17, 1
FIN, SYN, RST, PSH, ACK = 1, 2, 4, 8, 16
MSS, ROOM = 1460, 65535  # bytes in one packet, and how much either side may be behind
MOST = 32 * MSS  # bytes on their way to a stick at once: what an ESP32-S3 has room for. Over a real Ethernet cable it's never what limits it
FIRST, LAST, LEASE = 20, 199, 3600  # addresses given out: .20 to .199, for an hour
SLOWEST, TRIES = 8, 8  # seconds between the last tries to send something again, and how many there are
LINGER = 5  # seconds a finished connection still answers, in case the last packet got lost


def mac(text):
    return bytes.fromhex(text.replace(":", ""))


def ip(text):
    return socket.inet_aton(text)


def checksum(data):
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def later(a, b):
    """Whether sequence number a comes after b. They start again at 0 after 4 GB."""
    return 0 < (a - b) & 0xFFFFFFFF < 0x80000000


class Flow:
    """One TCP connection. The names of its numbers are the ones in RFC 9293."""

    def __init__(self, net, theirs, ours, opened=None):
        self.net, self.theirs, self.ours, self.opened = net, theirs, ours, opened  # opened: told this one once it is connected, or the error, when we started it
        self.inside, self.outside = socket.socketpair()
        self.inside.setblocking(False)
        self.next = self.una = random.getrandbits(32)  # SND.NXT and SND.UNA
        self.want = 0  # RCV.NXT
        self.window, self.mss = MSS, 536
        self.out, self.into = bytearray(), bytearray()  # out: not acknowledged yet, from una on. into: for the program, which isn't taking it yet
        self.early = {}  # packets that came before the one they follow
        self.state = "new"  # new, syn sent, syn received, open, over
        self.done_in = self.done_out = self.fin_sent = False  # the stick sent all it has, the program did, and the stick was told so
        self.crowd, self.limit, self.same = 10 * MSS, MOST, 0  # congestion window, slow start threshold, repeated acknowledgements
        self.lost = None  # everything before this has to arrive before the last loss is dealt with
        self.wait, self.tries, self.due = 1.0, 0, None  # until something is sent again
        self.timed = None  # (sequence number, when): to learn how long the stick takes
        self.watched = 0

    # what goes out
    def send(self, flags, data=b"", at=None, options=b""):
        self.net.send_tcp(self, self.next if at is None else at, flags, data, options)

    def pump(self):
        """Send what fits, then say how much there is room for."""
        if self.state != "open":
            return
        sent = (self.next - self.una) & 0xFFFFFFFF
        room = min(self.window, self.crowd)
        while sent < len(self.out) and sent < room:
            piece = bytes(self.out[sent:sent + min(self.mss, room - sent)])
            self.send(ACK | PSH, piece)
            if self.timed is None:
                self.timed = self.next, time.monotonic()
            self.next = (self.next + len(piece)) & 0xFFFFFFFF
            sent += len(piece)
        if self.done_out and not self.fin_sent and sent == len(self.out):
            self.send(FIN | ACK)
            self.next = (self.next + 1) & 0xFFFFFFFF
            self.fin_sent = True
        if self.next != self.una and self.due is None:
            self.due = time.monotonic() + self.wait
        elif not self.window and len(self.out) > sent and self.due is None:  # the stick has no room: ask again later
            self.due = time.monotonic() + self.wait

    def again(self):
        """Nothing was acknowledged in time."""
        self.tries += 1
        if self.tries > TRIES:
            return self.fail(TimeoutError("The Fire Stick stopped answering."))
        self.wait, self.timed, self.lost = min(self.wait * 2, SLOWEST), None, self.next
        self.limit, self.crowd = max(2 * self.mss, self.crowd // 2), 2 * self.mss
        self.due = time.monotonic() + self.wait
        self.repeat()

    def repeat(self):
        """Send the oldest packet that was not acknowledged once more."""
        if self.state == "syn sent":
            self.send(SYN, at=self.una, options=struct.pack("!BBH", 2, 4, MSS))
        elif self.state == "syn received":
            self.send(SYN | ACK, at=self.una, options=struct.pack("!BBH", 2, 4, MSS))
        elif self.out:
            piece = bytes(self.out[:self.mss if self.window else 1])
            self.send(ACK | PSH, piece, at=self.una)
            if (self.next - self.una) & 0xFFFFFFFF < len(piece):
                self.next = (self.una + len(piece)) & 0xFFFFFFFF
        elif self.fin_sent and self.next != self.una:
            self.send(FIN | ACK, at=self.una)

    # what comes in
    def take(self, seq, ack, flags, window, data, options):
        if flags & RST:
            if self.state == "syn sent" and not (flags & ACK and ack == self.next):
                return
            return self.fail(ConnectionRefusedError("The Fire Stick refused the connection.") if self.state == "syn sent" else ConnectionResetError("The Fire Stick closed the connection."))
        if flags & SYN:
            self.mss = min(MSS, options.get(2, 536))
        if self.state == "new":  # the stick opens it
            self.want, self.state, self.window = (seq + 1) & 0xFFFFFFFF, "syn received", window
            self.repeat()
            self.next, self.due = (self.una + 1) & 0xFFFFFFFF, time.monotonic() + self.wait
            return
        if self.state == "syn sent":
            if flags & (SYN | ACK) != SYN | ACK or ack != self.next:
                return
            self.want, self.una, self.window = (seq + 1) & 0xFFFFFFFF, ack, window
            self.connected()
            self.send(ACK)
            return self.pump()
        if flags & SYN:  # our answer got lost
            return self.repeat() if self.state == "syn received" else self.send(ACK)
        if flags & ACK:
            if self.state == "syn received" and ack == self.next:
                self.una = ack
                self.connected()
            self.acknowledged(ack, window, bool(data))
        if data or flags & FIN:
            self.arrived(seq, data, bool(flags & FIN))
        self.pump()
        self.finish()

    def finish(self):
        """Once both sides have said everything and it all arrived."""
        if self.state == "open" and self.fin_sent and self.una == self.next and self.done_in and not self.into:
            self.over()

    def connected(self):
        self.state, self.due, self.tries, self.wait = "open", None, 0, 1.0
        if self.opened:
            self.opened(self)
        else:
            self.net.servers[self.ours[1]](self.outside, (socket.inet_ntoa(self.theirs[0]), self.theirs[1]))
        self.net.watch(self)

    def acknowledged(self, ack, window, has_data):
        new = (ack - self.una) & 0xFFFFFFFF
        if later(ack, self.una) and new <= (self.next - self.una) & 0xFFFFFFFF:
            if self.timed and later(ack, self.timed[0]):
                took, self.timed = time.monotonic() - self.timed[1], None
                self.wait = min(max(2 * took + .2, .4), SLOWEST)
            del self.out[:min(new, len(self.out))]
            self.una, self.tries, self.same = ack, 0, 0
            if self.lost is not None and later(self.lost, ack):  # another one of the same moment is missing: send it at once
                self.repeat()
            else:
                self.lost = None
                self.crowd = min(MOST, self.crowd + (self.mss if self.crowd < self.limit else max(1, self.mss * self.mss // self.crowd)))
            self.due = time.monotonic() + self.wait if self.next != self.una else None
            self.net.watch(self)  # there is room again
        elif ack == self.una and self.next != self.una and not has_data and window == self.window:
            self.same += 1
            if self.same == 3 and self.lost is None:  # the stick is missing one
                self.limit = self.crowd = max(2 * self.mss, self.crowd // 2)
                self.lost, self.timed = self.next, None
                self.repeat()
        if window and not self.window:
            self.due = None
        self.window = window

    def arrived(self, seq, data, last):
        behind = (self.want - seq) & 0xFFFFFFFF
        if later(seq, self.want):  # one before it is still missing
            if len(self.early) < 64:
                self.early[seq] = data, last
            return self.send(ACK)
        if behind > len(data) or (behind == len(data) and not last):  # we had it
            return self.send(ACK)
        self.keep(data[behind:], last)
        while self.want in self.early:
            self.keep(*self.early.pop(self.want))
        self.send(ACK)

    def keep(self, data, last):
        room = ROOM - len(self.into)
        if len(data) > room:
            data, last = data[:room], False
        self.want = (self.want + len(data)) & 0xFFFFFFFF
        self.into += data
        if last and not self.done_in:
            self.want, self.done_in = (self.want + 1) & 0xFFFFFFFF, True
        self.hand_over()

    def hand_over(self):
        """Give the program what came in, as far as it takes it."""
        was_full = ROOM - len(self.into) < MSS
        try:
            while self.into:
                del self.into[:self.inside.send(self.into)]
        except BlockingIOError:
            pass
        except OSError:  # it is gone, so nobody wants the rest
            return self.drop()
        if self.done_in and not self.into:
            try:
                self.inside.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        if was_full and ROOM - len(self.into) >= MSS and self.state == "open":
            self.send(ACK)  # there is room again
        self.net.watch(self)

    def ready(self, events):
        """The program wrote something, or takes something."""
        if events & selectors.EVENT_WRITE:
            self.hand_over()
        if events & selectors.EVENT_READ and self.state == "open":
            try:
                data = self.inside.recv(16384)
            except BlockingIOError:
                return
            except OSError:
                data = b""
            if data:
                self.out += data
            else:
                self.done_out = True
            self.net.watch(self)
            self.pump()
        self.finish()

    def wants(self):
        """What to wait for on the program's side."""
        if self.state != "open":
            return 0
        return (selectors.EVENT_READ if not self.done_out and len(self.out) < ROOM else 0) | (selectors.EVENT_WRITE if self.into else 0)

    # its end
    def over(self):
        self.state, self.due = "over", time.monotonic() + LINGER
        self.net.watch(self)
        self.inside.close()

    def fail(self, why):
        if self.state == "syn sent":
            self.opened(why)
        self.net.forget(self)

    def drop(self):
        """OpenVega wants nothing more of it."""
        if self.state in ("open", "syn received"):
            self.send(RST | ACK)
        self.net.forget(self)


class Ethernet:
    def __init__(self, gateway, address, send, servers, names, clock, said):
        """gateway: our address, such as 10.89.73.1. address: our hardware address. send: told each frame for the stick.
        servers: {port: told (socket, (IP, port)) for each connection a stick makes to that port}. names, clock: the answer to a DNS and an NTP request.
        said: told ("joined", IP, hardware address, name) when a stick gets an address."""
        self.gateway, self.mac, self.send_frame, self.servers, self.names, self.clock, self.said = gateway, mac(address), send, servers, names, clock, said
        self.ours, self.net = ip(gateway), ip(gateway)[:3]
        self.known, self.leases = {}, {}  # known: {IP: hardware address} of everything seen. leases: {hardware address: IP}
        self.flows, self.frames, self.jobs = {}, collections.deque(), collections.deque()
        self.poll, self.count, self.stopping = selectors.DefaultSelector(), random.randrange(65536), False
        self.woken, self.wake = socket.socketpair()
        self.woken.setblocking(False)
        self.wake.setblocking(False)
        self.poll.register(self.woken, selectors.EVENT_READ)

    # from any thread
    def feed(self, frame):
        """One frame from the stick."""
        if len(self.frames) < 2000:
            self.frames.append(frame)
            self.nudge()

    def nudge(self):
        try:
            self.wake.send(b"x")
        except OSError:  # it is full, so it wakes anyway, or it is over
            pass

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="Ethernet").start()
        return self

    def stop(self):
        self.stopping = True
        self.nudge()

    def connect(self, peer, port, timeout=5):
        """Like socket.create_connection, but to a stick on this network."""
        done, said = threading.Event(), []
        self.jobs.append(lambda: self.open((ip(peer), port), lambda why: (said.append(why), done.set())))
        self.nudge()
        if not done.wait(timeout) or not said:
            raise TimeoutError("The Fire Stick did not answer.")
        if isinstance(said[0], Exception):
            raise said[0]
        said[0].outside.settimeout(timeout)
        return said[0].outside

    def hardware(self, peer):
        """The hardware address behind an address."""
        found = self.known.get(ip(peer))
        return found.hex(":") if found else ""

    # the thread
    def run(self):
        while not self.stopping:
            due = [flow.due for flow in self.flows.values() if flow.due is not None]
            for key, events in self.poll.select(max(0, min(due) - time.monotonic()) if due else 5):
                if key.data:
                    key.data.ready(events)
                else:
                    try:
                        self.woken.recv(4096)
                    except OSError:
                        pass
            while self.jobs:
                self.jobs.popleft()()
            while self.frames:
                self.take(self.frames.popleft())
            now = time.monotonic()
            for flow in [flow for flow in self.flows.values() if flow.due is not None and flow.due <= now]:
                self.forget(flow) if flow.state == "over" else flow.again()
        for flow in list(self.flows.values()):
            flow.drop()
        self.poll.close()
        self.woken.close()
        self.wake.close()

    def take(self, frame):
        try:
            source, kind = frame[6:12], int.from_bytes(frame[12:14], "big")
            if source == self.mac or frame[:6] not in (self.mac, ANYONE):
                return
            if kind == ARP:
                self.take_arp(source, frame[14:42])
            elif kind == IPV4:
                self.take_ip(source, frame[14:])
        except (IndexError, struct.error):  # not a whole one
            pass

    def frame(self, to, kind, data):
        self.send_frame((to + self.mac + kind.to_bytes(2, "big") + data).ljust(60, b"\0"))

    # addresses
    def take_arp(self, source, data):
        what, sender, wanted = int.from_bytes(data[6:8], "big"), data[14:18], data[24:28]
        if len(data) < 28:
            return
        if any(sender) and sender != self.ours:
            self.known[sender] = source
        if what == 1 and wanted == self.ours:
            self.arp(2, source, sender)

    def arp(self, what, to, address):
        """what: 1 asks who has this address, 2 says that we have ours."""
        self.frame(to if what == 2 else ANYONE, ARP, struct.pack("!HHBBH", 1, IPV4, 6, 4, what) + self.mac + self.ours + (to if what == 2 else b"\0" * 6) + address)

    # packets
    def take_ip(self, source, packet):
        size, whole = (packet[0] & 15) * 4, int.from_bytes(packet[2:4], "big")
        if packet[0] >> 4 != 4 or size < 20 or whole < size or whole > len(packet) or checksum(packet[:size]) or int.from_bytes(packet[6:8], "big") & 0x3FFF:
            return  # broken, or only a piece: nothing here needs pieces
        sender, to, data = packet[12:16], packet[16:20], packet[size:whole]
        if any(sender) and sender[:3] == self.net:
            self.known[sender] = source
        if packet[9] == UDP and len(data) >= 8:
            self.take_udp(source, sender, to, data)
        elif packet[9] == TCP and len(data) >= 20:
            self.take_tcp(source, sender, to, data)
        elif packet[9] == ICMP and to == self.ours and data[:1] == b"\x08" and not checksum(data):  # ping
            self.packet(source, to, sender, ICMP, b"\0\0" + ((int.from_bytes(data[2:4], "big") + 0x0800) % 0xFFFF).to_bytes(2, "big") + data[4:])

    def packet(self, to, sender, receiver, kind, data):
        self.count = (self.count + 1) & 0xFFFF
        head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(data), self.count, 0x4000, 64, kind, 0, sender, receiver)
        self.frame(to, IPV4, head[:10] + checksum(head).to_bytes(2, "big") + head[12:] + data)

    def take_udp(self, source, sender, to, data):
        theirs, ours, size = struct.unpack("!HHH", data[:6])
        asked = data[8:size]
        if ours == 67:
            return self.take_dhcp(source, asked)
        if sender[:3] != self.net:
            return
        answer = self.names(asked) if ours == 53 else self.clock(asked, socket.inet_ntoa(sender)) if ours == 123 else None
        if answer:
            self.udp(source, to, ours, sender, theirs, answer)  # from the address it asked, whichever that was

    def udp(self, to, sender, ours, receiver, theirs, data):
        head = struct.pack("!HHHH", ours, theirs, 8 + len(data), 0)
        total = checksum(sender + receiver + struct.pack("!BBH", 0, UDP, 8 + len(data)) + head + data) or 0xFFFF
        self.packet(to, sender, receiver, UDP, head[:6] + total.to_bytes(2, "big") + data)

    # an address for each stick
    def take_dhcp(self, source, asked):
        if len(asked) < 240 or asked[0] != 1 or asked[236:240] != b"\x63\x82\x53\x63":
            return
        options, at = {}, 240
        while at < len(asked) and asked[at] != 255:
            if asked[at]:
                options[asked[at]] = asked[at + 2:at + 2 + asked[at + 1]]
                at += 1 + asked[at + 1]
            at += 1
        what, client, address = options.get(53, b"\0")[0], asked[28:34], self.lease(asked[28:34])
        if what == 1:
            self.dhcp(source, asked, 2, address)
        elif what == 3:
            wanted = options.get(50) or asked[12:16]
            if options.get(54, self.ours) != self.ours:  # it took another one's offer
                return
            if wanted != address:  # from another network: it has to ask again
                return self.dhcp(source, asked, 6, b"\0" * 4)
            self.dhcp(source, asked, 5, address)
            self.known[address] = source
            name = options.get(12, b"").decode("ascii", "replace").strip("\0")
            self.said("joined", socket.inet_ntoa(address), client.hex(":"), name if name.isprintable() and " " not in name else "")
        elif what == 8:  # it has an address and only asks for the rest
            self.dhcp(source, asked, 5, b"\0" * 4)

    def lease(self, client):
        """The same address for the same stick, as long as this network is the same."""
        if client not in self.leases:
            used, start = set(self.leases.values()), sum(byte * 31 ** n for n, byte in enumerate(client)) % (LAST - FIRST + 1)
            self.leases[client] = next(address for n in range(LAST - FIRST + 1) if (address := self.net + bytes([FIRST + (start + n) % (LAST - FIRST + 1)])) not in used)
        return self.leases[client]

    def dhcp(self, source, asked, what, address):
        options = bytes([53, 1, what, 54, 4]) + self.ours
        if what != 6:
            options += b"".join(bytes([code, len(value)]) + value for code, value in (
                (51, struct.pack("!I", LEASE)), (58, struct.pack("!I", LEASE // 2)), (59, struct.pack("!I", LEASE * 7 // 8)),
                (1, b"\xff\xff\xff\0"), (28, self.net + b"\xff"), (3, self.ours), (6, self.ours), (42, self.ours)) if any(address) or code not in (51, 58, 59))
        reply = bytes([2, 1, 6, 0]) + asked[4:12] + asked[12:16] + address + self.ours + asked[24:44] + b"\0" * 192 + b"\x63\x82\x53\x63" + options + b"\xff"
        direct = any(asked[12:16]) and what == 5  # it has its address, so it can be answered there
        self.udp(source if direct or not asked[10] & 0x80 else ANYONE, self.ours, 67, asked[12:16] if direct else b"\xff" * 4, 68, reply.ljust(300, b"\0"))

    # connections
    def take_tcp(self, source, sender, to, data):
        theirs, ours, seq, ack, size, flags, window = struct.unpack("!HHIIBBH", data[:16])
        size = (size >> 4) * 4
        if size < 20 or size > len(data) or sender[:3] != self.net or checksum(sender + to + struct.pack("!BBH", 0, TCP, len(data)) + data):
            return
        options, at = {}, 20
        while at < size and data[at]:
            if data[at] == 1:
                at += 1
                continue
            if at + 1 >= size or data[at + 1] < 2:
                break
            if data[at] == 2 and data[at + 1] == 4:
                options[2] = int.from_bytes(data[at + 2:at + 4], "big") or 536
            at += data[at + 1]
        key = sender, theirs, to, ours
        flow = self.flows.get(key)
        if flow and flow.state == "over" and flags & SYN:  # the same numbers, for a new one
            self.forget(flow)
            flow = None
        if flow is None and flags & (SYN | ACK | RST) == SYN and ours in self.servers:
            flow = self.flows[key] = Flow(self, (sender, theirs), (to, ours))
        if flow is None:
            if not flags & RST:
                self.refuse(source, sender, theirs, to, ours, seq, ack, flags, len(data) - size)
        elif flow.state == "over":
            flow.send(ACK)
        else:
            flow.take(seq, ack, flags, window, data[size:], options)

    def refuse(self, source, sender, theirs, to, ours, seq, ack, flags, size):
        seen = (seq + size + bool(flags & SYN) + bool(flags & FIN)) & 0xFFFFFFFF
        self.tcp(source, to, ours, sender, theirs, ack if flags & ACK else 0, 0 if flags & ACK else seen, RST | (0 if flags & ACK else ACK), 0, b"", b"")

    def send_tcp(self, flow, seq, flags, data, options):
        to = self.known.get(flow.theirs[0])
        if to:
            self.tcp(to, *flow.ours, *flow.theirs, seq, flow.want if flags & ACK else 0, flags, max(0, ROOM - len(flow.into)), options, data)
        else:  # it is asked for again when this is sent again
            self.arp(1, ANYONE, flow.theirs[0])

    def tcp(self, to, sender, ours, receiver, theirs, seq, ack, flags, window, options, data):
        head = struct.pack("!HHIIBBHHH", ours, theirs, seq, ack, (20 + len(options)) // 4 << 4, flags, window, 0, 0) + options
        total = checksum(sender + receiver + struct.pack("!BBH", 0, TCP, len(head) + len(data)) + head + data)
        self.packet(to, sender, receiver, TCP, head[:16] + total.to_bytes(2, "big") + head[18:] + data)

    def open(self, theirs, opened):
        """Start a connection to the stick."""
        ours = self.ours, next(port for port in iter(lambda: random.randrange(32768, 60999), 0) if (*theirs, self.ours, port) not in self.flows)
        flow = self.flows[*theirs, *ours] = Flow(self, theirs, ours, opened)
        flow.state = "syn sent"
        flow.repeat()
        flow.next, flow.due = (flow.una + 1) & 0xFFFFFFFF, time.monotonic() + (flow.wait if theirs[0] in self.known else .2)  # sooner again when its hardware address had to be asked first

    def watch(self, flow):
        wants = flow.wants()
        if wants != flow.watched:
            if not flow.watched:
                self.poll.register(flow.inside, wants, flow)
            elif wants:
                self.poll.modify(flow.inside, wants, flow)
            else:
                self.poll.unregister(flow.inside)
            flow.watched = wants

    def forget(self, flow):
        self.flows.pop((*flow.theirs, *flow.ours), None)
        if flow.watched:
            self.poll.unregister(flow.inside)
            flow.watched = 0
        if flow.state in ("new", "syn sent", "syn received"):  # nobody has the other end yet
            flow.outside.close()
        flow.state, flow.due = "gone", None
        flow.inside.close()
