"""This PC's Bluetooth as a Fire TV remote, through BlueZ, which is what Linux has for Bluetooth. OpenVega runs it beside itself, and it ends when its input closes.

python -m openvega.system.linux_bluetooth ADDRESS,...|-     the sticks it was paired with before
in    PAIR 0|1, FORGET address, BLE address keys media app ms    like the ESP32-S3: see esp32-s3/main/main.c
out   ready, REMOTE pairing=0|1 remotes=address,..., OK or ERR after a button"""
import os
import select
import sys
import time

from jeepney import DBusAddress, HeaderFields, MessageType, new_error, new_method_call, new_method_return, new_signal
from jeepney.io.blocking import open_dbus_connection

from openvega.core.bluetooth import MAKER, NAME, PRODUCT, REPORTS, VERSION

BLUEZ, OURS = "org.bluez", "/org/openvega/remote"
SERVICE, VALUE, DESCRIPTION = BLUEZ + ".GattService1", BLUEZ + ".GattCharacteristic1", BLUEZ + ".GattDescriptor1"
ADAPTER, DEVICE, ADVERT, AGENT = BLUEZ + ".Adapter1", BLUEZ + ".Device1", BLUEZ + ".LEAdvertisement1", BLUEZ + ".Agent1"
PROPERTIES, OBJECTS = "org.freedesktop.DBus.Properties", "org.freedesktop.DBus.ObjectManager"
PAIRING = 60  # seconds
INPUT, OUTPUT = ["secure-read", "notify"], ["secure-read", "secure-write", "write-without-response"]
KEYS, MEDIA, APPS = (f"{OURS}/service0/char{n}" for n in (4, 7, 8))
SERVICES = [  # (service, [(value, flags, what is in it, (report, 1 in or 2 out))])
    ("1812", [("2a4e", ["read", "write-without-response"], b"\x01", None), ("2a4a", ["read"], b"\x11\x01\x00\x02", None), ("2a4c", ["write-without-response"], b"\x00", None),
              ("2a4b", ["read"], REPORTS, None), ("2a4d", INPUT, bytes(3), (0x01, 1)), ("2a4d", INPUT, bytes(80), (0xF0, 1)), ("2a4d", OUTPUT, b"\x00", (0xF2, 2)),
              ("2a4d", INPUT, bytes(4), (0x02, 1)), ("2a4d", INPUT, bytes(3), (0xEF, 1))]),
    ("180f", [("2a19", ["read", "notify"], b"\x64", None)]),
    ("180a", [("2a29", ["read"], b"Amazon", None), ("2a24", ["read"], NAME.encode(), None),
              ("2a50", ["read"], b"\x01" + b"".join(n.to_bytes(2, "little") for n in (MAKER, PRODUCT, VERSION)), None)])]


def tree():
    """{path: {interface: {name: value}}}: the remote, the way BlueZ wants to be told."""
    made = {}
    for n, (service, values) in enumerate(SERVICES):
        at = f"{OURS}/service{n}"
        made[at] = {SERVICE: {"UUID": ("s", service), "Primary": ("b", True)}}
        for m, (kind, flags, data, report) in enumerate(values):
            made[f"{at}/char{m}"] = {VALUE: {"Service": ("o", at), "UUID": ("s", kind), "Flags": ("as", flags), "Value": ("ay", data)}}
            if report:
                made[f"{at}/char{m}/desc0"] = {DESCRIPTION: {"Characteristic": ("o", f"{at}/char{m}"), "UUID": ("s", "2908"), "Flags": ("as", ["read"]), "Value": ("ay", bytes(report))}}
    return made


class Remote:
    def __init__(self, known):
        self.bus = open_dbus_connection(bus="SYSTEM")
        self.waiting, self.tree, self.devices, self.listening = {}, tree(), {}, set()  # listening: the reports a stick has switched on
        self.known, self.adapter, self.before, self.shown = set(known), None, {}, None  # known: devices that use this remote. before: how the adapter was
        self.rest = b""  # of a line that has not come in whole
        self.until, self.at_start, self.advert = 0, (), False  # until: pairing goes on until then. at_start: who was there or known when it began

    # talking to BlueZ
    def call(self, path, interface, method, kinds="", words=(), then=lambda *answer: None, to=BLUEZ, wrong=lambda why: None):
        serial = next(self.bus.outgoing_serial)
        self.waiting[serial] = then, wrong
        self.bus.send(new_method_call(DBusAddress(path, to, interface), method, kinds or None, tuple(words)), serial=serial)

    def set(self, path, interface, name, kind, value):
        self.call(path, PROPERTIES, "Set", "ssv", (interface, name, (kind, value)))

    def pump(self, seconds, until=lambda: False, lines=None):
        """Answer BlueZ for this long. lines: also take what OpenVega says, until it closes."""
        end = time.monotonic() + seconds
        while not until():
            try:
                self.came(self.bus.receive(timeout=0))
                continue
            except TimeoutError:
                pass
            left = end - time.monotonic()
            if left <= 0:
                return
            if sys.stdin in select.select([self.bus.sock] + ([sys.stdin] if lines else []), [], [], left)[0]:
                return lines()

    def came(self, message):
        head = message.header
        about, kind = head.fields, head.message_type
        if kind in (MessageType.method_return, MessageType.error):
            then, wrong = self.waiting.pop(about.get(HeaderFields.reply_serial), (None, None))
            if then:
                then(*message.body) if kind == MessageType.method_return else wrong(str((message.body or [about[HeaderFields.error_name]])[0]))
        elif kind == MessageType.signal:
            self.news(about.get(HeaderFields.path), about[HeaderFields.member], message.body)
        elif kind == MessageType.method_call:
            try:
                kinds, words = self.answer(about[HeaderFields.path], about.get(HeaderFields.interface), about[HeaderFields.member], message.body)
                self.bus.send(new_method_return(message, kinds or None, words))
            except PermissionError:
                self.bus.send(new_error(message, BLUEZ + ".Error.Rejected"))
            except KeyError:
                self.bus.send(new_error(message, BLUEZ + ".Error.NotSupported"))

    def news(self, path, member, body):
        if member == "InterfacesAdded" and DEVICE in body[1]:
            self.devices[body[0]] = {k: v[1] for k, v in body[1][DEVICE].items()}
        elif member == "InterfacesRemoved" and DEVICE in body[1]:
            self.devices.pop(body[0], None)
        elif member == "PropertiesChanged" and body[0] == DEVICE:
            self.devices.setdefault(path, {}).update({k: v[1] for k, v in body[1].items()})

    # what BlueZ asks for
    def answer(self, path, interface, member, body):
        if member == "GetManagedObjects":
            return "a{oa{sa{sv}}}", (self.tree,)
        if member == "GetAll":
            return "a{sv}", (self.advert_says() if body[0] == ADVERT else self.tree[path][body[0]],)
        if interface in (VALUE, DESCRIPTION):
            if member == "ReadValue":
                options, data = body[0], self.tree[path][interface]["Value"][1]
                if data is REPORTS and "device" in options:  # only something that wants to use the remote reads this
                    self.known.add(self.address(options["device"][1]))
                return "ay", (data[options["offset"][1] if "offset" in options else 0:],)
            if member in ("StartNotify", "StopNotify"):
                (self.listening.add if member == "StartNotify" else self.listening.discard)(path)
                return "", ()
            if member == "WriteValue":  # the stick switches the microphone on and off, or sleeps. There is nothing to do
                return "", ()
        if interface == AGENT:
            if member.startswith("Request") or member == "AuthorizeService":
                if not self.pairing():
                    raise PermissionError
                self.set(body[0], DEVICE, "Trusted", "b", True)
            return {"RequestPinCode": ("s", ("0000",)), "RequestPasskey": ("u", (0,))}.get(member, ("", ()))
        if member == "Release":
            return "", ()
        raise KeyError(member)

    def advert_says(self):
        return {"Type": ("s", "peripheral"), "ServiceUUIDs": ("as", ["1812"]), "LocalName": ("s", NAME), "Appearance": ("q", 0x03C0),
                "ManufacturerData": ("a{qv}", {MAKER: ("ay", PRODUCT.to_bytes(2, "big"))}), "Includes": ("as", ["tx-power"])}

    # the sticks
    def address(self, path):
        return self.devices.get(path, {}).get("Address", path[-17:].replace("_", ":")).replace(":", "")

    def here(self):
        """{address: path} of the sticks that are connected and take buttons."""
        both = {KEYS, MEDIA} <= self.listening
        return {self.address(path): path for path, d in self.devices.items() if both and d.get("Connected") and d.get("Paired") and self.address(path) in self.known}

    def pairing(self):
        return time.monotonic() < self.until

    def pair(self, on):
        if on == bool(self.until):
            if on:
                self.until = time.monotonic() + PAIRING
            return
        self.until, self.at_start = time.monotonic() + PAIRING if on else 0, self.known | set(self.here())
        manager = "/org/bluez", BLUEZ + ".AgentManager1"
        if on:  # only now, so that this PC asks you as always at any other time
            self.call(*manager, "RegisterAgent", "os", (OURS + "/agent", "KeyboardDisplay"))
            self.call(*manager, "RequestDefaultAgent", "o", (OURS + "/agent",))
        else:
            self.call(*manager, "UnregisterAgent", "o", (OURS + "/agent",))
        for name in ("Pairable", "Discoverable"):
            self.set(self.adapter, ADAPTER, name, "b", on or self.before[name])

    def look(self):
        """Several times a second: be found, or stop that, and say how it is."""
        here = self.here()
        if self.until and (not self.pairing() or set(here) - set(self.at_start)):
            self.pair(False)
        away = any(d.get("Paired") and not d.get("Connected") and self.address(path) in self.known for path, d in self.devices.items())
        if self.advert != (self.pairing() or away):
            self.advert = not self.advert
            manager = self.adapter, BLUEZ + ".LEAdvertisingManager1"
            self.call(*manager, "RegisterAdvertisement", "oa{sv}", (OURS + "/advert", {})) if self.advert else self.call(*manager, "UnregisterAdvertisement", "o", (OURS + "/advert",))
        says = f"REMOTE pairing={int(self.pairing())} remotes={','.join(sorted(here)) or '-'}"
        if says != self.shown:
            self.shown = says
            print(says, flush=True)

    # buttons
    def report(self, path, data):
        self.bus.send(new_signal(DBusAddress(path, interface=PROPERTIES), "PropertiesChanged", "sa{sv}as", (VALUE, {"Value": ("ay", data)}, [])))

    def press(self, address, keys, media, app, ms):
        for other, path in self.here().items():  # BlueZ tells every stick that listens, so only this one may be there
            if other != address:
                self.call(path, DEVICE, "Disconnect")
        self.pump(1.5, lambda: set(self.here()) <= {address})
        if set(self.here()) != {address}:
            return False
        keys, media = [int(k) for k in keys.split(",")], [int(m) for m in media.split(",")]
        for path, pressed, _ in ((KEYS, bytes((keys + [0, 0])[:3]), 3), (MEDIA, b"".join(m.to_bytes(2, "little") for m in (media + [0])[:2]), 4), (APPS, bytes([int(app), 0, 0]), 3)):
            if any(pressed):
                self.report(path, pressed)
        self.pump(int(ms) / 1000)
        for path, pressed, size in ((KEYS, any(keys), 3), (MEDIA, any(media), 4), (APPS, app != "0", 3)):
            if pressed:
                self.report(path, bytes(size))
        return True

    # starting and ending
    def start(self):
        for rule in (f"type='signal',sender='{BLUEZ}',member='PropertiesChanged',arg0='{DEVICE}'", f"type='signal',sender='{BLUEZ}',interface='{OBJECTS}'"):
            self.call("/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s", (rule,), to="org.freedesktop.DBus")

        def found(objects):
            for path, interfaces in objects.items():
                if DEVICE in interfaces:
                    self.devices[path] = {k: v[1] for k, v in interfaces[DEVICE].items()}
                if BLUEZ + ".LEAdvertisingManager1" in interfaces and not self.adapter:
                    self.adapter, self.before = path, {k: v[1] for k, v in interfaces[ADAPTER].items()}
        for _ in range(10):  # it was just restarted
            self.call("/", OBJECTS, "GetManagedObjects", then=found, wrong=lambda why: None)
            self.pump(.5, lambda: self.adapter)
            if self.adapter:
                break
        else:
            sys.exit("No Bluetooth adapter found.")
        done = []
        self.call(self.adapter, PROPERTIES, "Set", "ssv", (ADAPTER, "Powered", ("b", True)), then=lambda: done.append(""), wrong=done.append)
        self.pump(5, lambda: done)
        if done != [""]:
            sys.exit("Bluetooth is off.")
        self.set(self.adapter, ADAPTER, "Alias", "s", NAME)
        done.clear()
        self.call(self.adapter, BLUEZ + ".GattManager1", "RegisterApplication", "oa{sv}", (OURS, {}), then=lambda: done.append(""), wrong=done.append)
        self.pump(10, lambda: done)
        if done != [""]:
            sys.exit(f"Bluetooth did not take the remote. {''.join(done)}".strip())
        print("ready", flush=True)

    def told(self):
        data = os.read(sys.stdin.fileno(), 4096)
        if not data:
            return "over"
        *lines, self.rest = (self.rest + data).split(b"\n")
        for line in lines:
            what, *more = line.decode().split()
            if what == "PAIR":
                self.pair(more == ["1"])
            elif what == "FORGET":
                self.known.discard(more[0])
                for path in [path for path in self.devices if self.address(path) == more[0]]:
                    self.call(self.adapter, ADAPTER, "RemoveDevice", "o", (path,))
            elif what == "BLE":
                print("OK" if self.press(*more) else "ERR", flush=True)

    def end(self):
        self.until and self.pair(False)
        name = self.before.get("Alias", "")
        self.set(self.adapter, ADAPTER, "Alias", "s", "" if name == NAME else name)  # empty: this PC's own
        self.pump(.3)

    def run(self):
        self.start()
        try:
            while self.pump(.1, lines=self.told) != "over":
                self.look()
        finally:
            self.end()


if __name__ == "__main__":
    try:
        Remote([a for a in sys.argv[1].split(",") if a != "-"]).run()
    except (OSError, KeyboardInterrupt) as why:
        sys.exit(f"Bluetooth stopped. {why}")
