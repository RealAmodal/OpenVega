"""A Fire TV remote over Bluetooth: what a stick reads from it, and this computer being one. The ESP32-S3 can be one too, and has the same in esp32-s3/main/bluetooth.c."""
from openvega.core.presses import Presses
from openvega.core.loop import Signal
from openvega.system import here as system

NAME = "Amazon Fire TV Remote"
MAKER, PRODUCT, VERSION = 0x0171, 0x042F, 0x007C  # Amazon's. A stick only takes its own remotes by itself
REPORTS = bytes.fromhex(
    "05010906a1010507850195037508150025ff190029ff8100c0"  # 1: three keys
    "050c0901a1018502950275101500269c0219002a9c028100c0"  # 2: two media buttons
    "06ff000900a10185f095507508150025ff8100"  # Amazon's own, for the microphone, the lights and the app buttons
    "85f19503750809008102" "85f29501750809009102" "85f3950a750809009102"
    "85ef95037508150025ff190029ff09018100c0"
    "050c0901a10185030501""0906a102050609201500266400750895018102c0c0")  # 3: the battery


class Radio(Presses):
    """This computer's own Bluetooth, as the remote of one stick at a time. It says and takes the same lines as the ESP32-S3."""

    def __init__(self, loop):
        super().__init__(loop)
        self.changed = Signal()
        self.child, self.ready, self.why = None, False, ""  # why: it stopped by itself

    def on(self):
        return self.child is not None

    def start(self, known, then):
        """known: the sticks it was paired with. then: once it is on."""
        self.why = ""
        self.child = system.remote(self.loop, known, lambda line: self.told(line, then), self.ended)
        self.changed.emit()

    def told(self, line, then):
        if line == "ready":
            self.ready = True
            then()
        elif line in ("OK", "ERR"):
            self.finish(line == "OK")
        elif line.startswith("REMOTE "):
            words = dict(word.split("=") for word in line.split()[1:])
            self.pairing, self.remotes = words["pairing"] == "1", [a for a in words["remotes"].split(",") if a != "-"]
            self.changed.emit()

    def ended(self, child):
        if child is not self.child:
            return
        self.why = system.REFUSED.get(child.code) or child.error.splitlines()[-1:] and child.error.splitlines()[-1] or ""
        self.child, self.ready, self.remotes, self.pairing = None, False, [], False
        self.finish(False)
        self.changed.emit()

    def stop(self):
        if self.child:
            child, self.child = self.child, None
            child.close()
        self.ready, self.remotes, self.pairing = False, [], False

    def say(self, text):
        if self.child:
            self.child.write((text + "\n").encode())

    def can_send(self):
        return self.ready
