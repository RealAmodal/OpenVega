"""Everything OpenVega does with the sticks: which ones there are, what they ask and say, what each tool does to them.

A version of OpenVega is a Session with something to show it: the window (desktop/window.py) and the Android app (core/bridge.py) fill in the parts under
"what is shown". Nothing in here knows which one it is, so a change here is a change in all of them."""
import json
import platform
import re
import secrets
import time
import urllib.parse
from pathlib import Path

from openvega import DATA, VERSION
from openvega.core import board as boards
from openvega.core import bluetooth, configs, custom_os, firmware, log, network, report, tools
from openvega.core.adb import Watcher
from openvega.core.device import CUSTOM_OS, MODELS, USER, Device
from openvega.core.https import read_log, who_asked
from openvega.core.names import ADAPTER, BLUETOOTH, BOARD, CEC, ETHERNET, REPLUG, TURNSTILE, USB, WAYS, WIFI
from openvega.core.own_configs import every
from openvega.core.tools import FAILED, NO_ANSWER, ON, WAITING, WORKING
from openvega.core.work import Work
from openvega.root import rooting
from openvega.root.helper import Network as HelperNetwork
from openvega.root.helper import Usb as HelperUsb
from openvega.root.helper import usb_ports
from openvega.system import here as system

NEWER = firmware.patched()  # what a stick is once a client that took our certificate turns it down
SETTINGS = {"show_firmware": False, "advanced": False, "share": False, "own_bluetooth": False, "boards": []}  # boards: the ESP32-S3s used so far, A first. Until they are changed in Settings
PORTAL, REFUSED = "captive-portal", (401, 403)  # REFUSED: what Turnstile answers to a key it doesn't know
ASK = 15  # seconds in a stick before you can say which one it is
ARMED = 125  # the same for one that also waits for a restart
CHECKING = 60  # seconds until a tool says there is no answer yet. A later answer still counts
RESETTING = 180  # seconds after Reset was sent in which a stick that goes away is being factory reset
FROM_IT = {"exchange", "stick", "asked", "portal", "rejected"}  # what only a stick that is there can cause
OUT = 4  # seconds without a cable until a stick is gone. OpenVega takes it out itself for one or two
SLOW = 60  # seconds until a stick that has not said its serial is called not identified
OLD_KEY = "Restart the Fire Stick. It still has an old key."
FAR, FARTHEST = 330 * 24 * 3600, 700 * 24 * 3600  # seconds. Our certificate is good until the end of 2028
PAIRING = "Pairing… On the TV: Settings, Controllers & Bluetooth Devices, Amazon Fire TV Remotes, Add New Remote."
UNPAIRED = "Not paired.", "Not connected."  # with Pair beside it. Nothing pairs until you press that
ACTIONS = {"UP": "dpad_up", "DOWN": "dpad_down", "LEFT": "dpad_left", "RIGHT": "dpad_right", "SELECT": "select", "BACK": "back", "HOME": "home", "MENU": "menu",
           "Enter": "select", "Esc": "back"}  # all Turnstile takes, besides text


def read_csv(model, name):
    path = DATA / model / name
    return firmware.table(path) if path.exists() else []


def answer(d):
    """How the hotspot answers this stick's internet checks: captive (the portal opens), online, or off. Kept with the stick."""
    return d.configs.get("answer") or ("captive" if d.configs.get("internet", True) else "off")


def saved_settings():
    try:
        return {**SETTINGS, **json.loads((USER.parent / "settings.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError):  # none yet, or damaged
        return dict(SETTINGS)


class Session:
    def begin(self, loop, devices, save=True):
        self.loop, self.save, self.settings = loop, save, saved_settings() if save else dict(SETTINGS)
        if save:
            log.keep(USER.parent)
        log.write("openvega", f"OpenVega {VERSION} on {platform.platform()}, Python {platform.python_version()}")
        report.sharing = self.settings["share"]
        self.devices, self.networks = devices, []
        self.current = self.ask = None  # the stick that is open, and the one that went away
        self.works, self.asking, self.boots, self.keys = [], [], [], {}  # keys: root helper passwords, only while OpenVega is open
        self.starting = None  # the hotspot just started, until it is on
        self.waiting = False  # show the next stick that says who it is
        self.board_asked = self.board_started = False  # since the ESP32-S3 was plugged in
        self.waits = {}  # the newest wait of each stick's tools
        self.plugged, self.looking, self.closing = None, [], False
        self.board = boards.Board(loop)
        self.board.changed.connect(self.show_board)
        self.board.frame.connect(self.from_board)
        self.radio = bluetooth.Radio(loop) if system.remote else None  # this computer's own Bluetooth
        self.pairing = None  # the stick you want a Bluetooth remote for, the ones that had one before, and whether it has begun
        if self.radio:
            self.radio.changed.connect(self.show_remotes)
        self.watcher = Watcher(loop, self.on_seen, self.on_lost)

    def watch(self):
        """Look for sticks over ADB, and for adapters."""
        self.watcher.start()
        self.looking = [self.loop.every(3, self.look_at_adapters)]

    def end(self):
        """OpenVega closes: everything is put back."""
        self.closing = True
        for timer in self.looking:
            timer.stop()
        self.detach_board()
        self.board.close()
        if self.radio:
            self.radio.stop()
        for n in self.networks:
            n.stop()
        self.watcher.stop()
        self.watcher.wait(20)
        for one in self.asking + self.boots:
            one.stop()
            one.wait(3)

    # what is shown: each version fills these in
    def show_list(self, select=None):
        """Which sticks there are changed, or one of them did. select: show this one, or nothing."""

    def draw_networks(self):
        """A hotspot, an adapter or the ESP32-S3 changed."""

    def show_overview(self):
        """Something about the open stick changed."""

    def show_configs(self):
        """What the open stick has of its configs changed."""

    def show_ways(self):
        """How buttons can reach the open stick changed."""

    def show_https(self, d):
        """It made a request."""

    def show_found(self, d):
        """It just said who it is, or something new about itself."""
        self.show_list(d if d.model and (self.waiting or self.idle()) else self.current)

    def show_lost(self, d):
        """It stopped responding: ask what happened, with self.ask as the stick. Without one, stop asking."""

    def show_started(self):
        """The hotspot that was just started is on."""

    def pressed(self, d, status):
        """What became of a button that was sent over the network."""

    def problem(self, title, why="", report=None, more=""):
        """Anything that went wrong and isn't about one tool. Without a title it is over."""

    def confirm(self, question, yes, then):
        """Ask first. yes: what the button says. then: what to do after it."""
        then()

    def idle(self):
        """Nothing is open, so a stick that turns up can be shown."""
        return not self.current

    def close_shell(self):
        pass

    # sticks over ADB
    def on_seen(self, info):
        device = next((d for d in self.devices if d.serial == info["SERIAL"]), None)
        here = next((d for d in self.devices if d.network and not d.serial and info["ENDPOINT"].startswith(f"{d.ip}:")), None)  # on a hotspot too, where it has not said its serial yet
        new = device is None
        if here and new:
            device, here.model = here, info["PRODUCT_MODEL"]
            here.keep(info["SERIAL"]) if self.save else setattr(here, "serial", info["SERIAL"])
        elif here:
            device.network, device.ip, device.mac, device.host = here.network, here.ip, here.mac, here.host
            self.same_stick(here, device)
        elif new:
            device = Device(info["SERIAL"], info["PRODUCT_MODEL"], save=self.save, **({} if self.save else {"https": []}))
            self.devices.append(device)
        device.endpoint, device.root_helper = info["ENDPOINT"], info.get("ROOT_HELPER", "")
        short = re.search(r"/(\d+N):", info.get("BUILD_FINGERPRINT", ""))
        device.add("First seen" if new else "Connected", set={
            "Firmware": [f"{short[1] if short else 'Unknown'} ({info['VERSION_NUMBER']})", "Confirmed"],
            "Developer Mode": ["On", "Assumed"], "VDA shell": ["Available", "Confirmed"],
            "Root": ["Rooted" if device.root_helper else "No OpenVega root found", "Confirmed"]})
        if self.ask is device:
            self.ask = None
            self.show_lost(None)
        self.show_list(device if self.idle() else self.current)
        self.look_for_root(device)

    def on_lost(self, serial):
        device = next((d for d in self.devices if d.serial == serial), None)
        if device is None:  # deleted while it was connected
            return
        device.endpoint, device.patches = "", None
        if device.doing.state(CUSTOM_OS) in (WORKING, ON):  # Vega OS makes room for the custom OS
            return self.show_list(self.current)
        device.add("Connection lost")
        self.ask_lost(device)
        if device is self.current:
            self.close_shell()
        self.show_list(self.current)

    def ask_lost(self, device):
        if time.monotonic() - device.reset_sent < RESETTING:  # Reset was held from here, and now it is gone
            return device.factory_reset("Factory reset")
        self.ask = device
        self.show_lost(device)

    def answer(self, what):
        """What happened to the one that went away."""
        device, self.ask = self.ask, None
        self.show_lost(None)
        if what and device:
            device.add(what)
        self.show_list(self.current)

    # what you do
    def delete(self, device):
        again = " It is connected, so it will show up again as new." if device.network else ""
        self.confirm(f"Delete {device.called()} and its history?{again}", "Delete", lambda: self.deleted(device))

    def deleted(self, device):
        if device not in self.devices:
            return
        if device is self.current:
            self.close_shell()
            self.current = None
        if device is self.ask:
            self.ask = None
            self.show_lost(None)
        self.devices.remove(device)
        device.delete()
        self.show_list(self.current)

    def rename(self, d, name):
        if name.strip() != d.name:
            d.name = name.strip()
            d.write()
            self.show_list(self.current)

    def reset(self):
        d = self.current
        self.confirm(f"Mark {d.called()} as factory reset?", "Mark as factory reset", lambda: (d.factory_reset(), self.show_list(self.current)))

    def change_setting(self, name, value):
        self.settings[name] = value
        if name == "share":
            report.sharing = value
        if self.save:
            USER.mkdir(parents=True, exist_ok=True, mode=0o700)
            (USER.parent / "settings.json").write_text(json.dumps(self.settings), encoding="utf-8")
        self.show_list(self.current)

    def open_log(self, path):
        """An HTTPS log of the Setup Bypass tool. The stick it is about, and how many of its requests are new, or None."""
        exchanges = read_log(path)
        device, new = self.place(exchanges, "Opened an HTTPS log")
        if not exchanges or device is None:
            self.problem("HTTPS log not opened", "No requests found in that file." if not exchanges else "This log has no serial number.")
            return None, 0
        return device, new

    def place(self, exchanges, what):
        """Give requests to the stick that sent them, adding it to the list if it is new."""
        serial, version, said = who_asked(exchanges)
        if not serial:
            return None, 0
        model, short = next(((m, r["firmware"]) for m in MODELS for r in read_csv(m, "firmware.csv") if r["full_version"] == version), ("", ""))
        model = said or model  # another model can have the same firmware
        device = next((d for d in self.devices if d.serial == serial), None)
        found = device is None
        if found:
            device = Device(serial, model or "Unknown", save=self.save, https=[])
            self.devices.append(device)
        new, firmware = device.add_https(exchanges), f"{short} ({version})"
        if new and (found or what != "Responder" or (short and device.state()["Firmware"][0] != firmware)):
            device.add(f"{what}: {new} new requests" if what != "Responder" else "First seen" if found else device.new_firmware(firmware),
                       set={"Firmware": [firmware, "Confirmed"]} if short else {})
        return device, new

    # hotspots, and the sticks on them
    def look_at_adapters(self):
        """Notice when an adapter or its cable is plugged in or pulled out."""
        self.use_board()
        self.look_at_cables()
        now = [(a["name"], a["internet"], system.cable(a["name"])) for a in system.adapters()]
        if now != self.plugged:
            self.plugged = now
            self.show_networks()

    def look_at_cables(self):
        """On Ethernet and the ESP32-S3 a stick doesn't say that it goes: its cable goes out. What was waiting for it then stops."""
        for n in [n for n in self.networks if n.kind == ETHERNET and n.state == "on"]:
            here, before, n.cable = n.cabled(), n.cable, n.cabled()
            if here == before:
                continue
            log.write("openvega", f"{n.label()}: cable to the stick {'in' if here else 'out'}")
            if before:
                n.out = now = time.monotonic()
                self.loop.later(OUT, lambda n=n, now=now: self.cable_out(n, now))
            else:
                n.out = 0

    def cable_out(self, n, since):
        """It wasn't us restarting the connection, which only takes a moment."""
        if n.out != since or n.state != "on":
            return
        for d in [d for d in self.devices if d.network is n]:
            d.away = since
            self.drop(d, n)
        self.show_list(self.current)
        self.show_networks()

    def make_network(self, adapter, gateway):
        return network.Network(self.loop, adapter, gateway)

    def start_network(self, adapter):
        """Make this adapter a hotspot."""
        n = next((n for n in self.networks if n.adapter == adapter["name"]), None)
        if n is None:
            used = {n.gateway for n in self.networks}
            gateway = next(g for g in (f"10.89.{n}.1" for n in range(73, 255)) if g not in used)
            n = self.make_network(adapter, gateway)
            taken = {other.number for other in self.networks if (other.kind, other.board) == (n.kind, n.board)}
            n.number = next(k for k in range(1, 99) if k not in taken)
            n.changed.connect(self.show_networks)
            n.joined.connect(self.on_joined)
            n.left.connect(self.on_left)
            n.said.connect(self.on_said)
            if n.board:
                n.called = self.board.label()
                n.link.connect(self.set_link)
                n.frame.connect(self.board.give)
                if n.own:  # no adapter to ask: the board knows
                    n.cabled = lambda: self.board.awake
                n.changed.connect(lambda: n.state == "off" and self.detach_board())
            self.networks.append(n)
        self.starting, self.waiting = n, True
        self.set_clock(n)
        n.start()

    def show_networks(self):
        """After anything about a hotspot, an adapter or the ESP32-S3."""
        if not self.board.ready:
            self.inside = None  # it can go into another one now
        for n in self.networks:
            if n.message and n.state == "off":  # said once
                self.problem("Hotspot stopped", n.message)
                n.message = ""
        if self.starting and self.starting.state == "on":
            self.starting = None
            self.show_started()
        self.draw_networks()

    def groups(self):
        """The list of sticks: each hotspot that is on, the ESP32-S3, ADB only, then the ones seen before. [(network, board or title, sticks)]
        An ESP32-S3 that is only the keyboard of a stick is not in here: it hangs under that stick, see hanging()."""
        for d in self.devices:
            if d.known_again() and not d.number:
                d.number = 1 + max(other.number for other in self.devices)
                d.write()
        on, n, inside = [n for n in self.networks if n.state != "off"], self.board_network(), self.board_stick()
        found = [(one, [d for d in self.devices if d.network is one]) for one in on if one is not n]
        mine = []
        if (n or self.board.known) and not self.hanging():
            mine = [d for d in self.devices if n and d.network is n] or [d for d in [inside] if d]
            found.append((self.board, mine))
        rest = [d for d in self.devices if d.network not in on and d not in mine]
        found.append(("ADB only", [d for d in rest if d.cabled()]))
        old = [d for d in rest if not d.cabled()]
        return found + ([("Previously seen", old)] if old else [])

    def in_list(self, d):
        """Whether a stick is online, and its firmware if that is turned on in Settings."""
        there = d.network
        online = bool(d.cabled() or there and there.state == "on" and d.ip in there.sticks.values() or d is self.board_stick() and self.board.awake)
        return online, d.state()["Firmware"][0].split()[0].replace("Unknown", "") if self.settings["show_firmware"] else ""

    def replug(self, network, later, new):
        """Drop the link for 3 seconds. The hotspot stays in the panel, and so do its sticks."""
        self.waiting = False
        for device in self.devices:
            if device.network is network:
                device.add(f"{network.label()} restarted: " + next(words for words, *what in REPLUG if what == [later, new]))
        if network.board and new:
            self.board.renew()
        used = {n.gateway for n in self.networks}
        network.replug(later, secrets.choice([g for g in (f"10.89.{n}.1" for n in range(10, 250)) if g not in used]) if new else "")

    # an ESP32-S3
    def use_board(self):
        """One with OpenVega's firmware starts by itself. Anything else on a serial port is left alone until you pick it."""
        if self.closing:
            return
        port = boards.plugged()
        if self.board.known and self.board.port.name not in self.settings["boards"]:
            self.change_setting("boards", [*self.settings["boards"], self.board.port.name])
        if self.board.known:
            self.board.letter = chr(ord("A") + self.settings["boards"].index(self.board.port.name) % 26)
        if not port:
            self.board_asked = self.board_started = False
        mine = port and port.name == self.settings.get("board")
        if self.board.port or self.board_network() or mine or port and system.allowed(port):
            self.board.look()
        if mine and self.board.locked and not self.board_asked:
            self.board_asked = True
            if self.board.unlock()[0] == "sudo":  # needs no password window
                self.prepare_board()
        if self.board.known and self.board.doing.state("firmware") != FAILED and not self.board_started and not self.board_network() and not system.missing(ETHERNET):
            self.board_started, before = True, (self.starting, self.waiting)
            if not mine:
                self.change_setting("board", self.board.port.name)
            self.start_network({"name": ADAPTER, "kind": ETHERNET, "internet": False})
            self.starting, self.waiting = before  # you did not click anything, so stay on this page

    inside = None  # the stick the ESP32-S3 is in, once that is known

    def board_stick(self):
        """The stick the ESP32-S3 is in: the one on its Ethernet, or the one you chose. Its keyboard is on the same cable, so that is for the same stick."""
        n, chosen = self.board_network(), self.inside if self.inside in self.devices else None
        there = [d for d in self.devices if n and d.network is n]
        return chosen if chosen in there or self.board.ready and not there else next(iter(there), None)

    def hanging(self):
        """The stick the ESP32-S3 is only a keyboard for: it has another connection to OpenVega."""
        d = self.board_stick()
        return d if d and d.network is not self.board_network() and (d.cabled() or d.network and d.network.state != "off") else None

    def uses(self):
        """What a stick has of the ESP32-S3 now: its keyboard, and its Ethernet."""
        n = self.board_network()
        return ["keyboard"] * self.board.awake + ["ethernet"] * bool(n and n.state == "on" and self.board.awake and any(d.network is n and d.ip in n.sticks.values() for d in self.devices))

    def board_network(self):
        return next((n for n in self.networks if n.board and n.state != "off"), None)

    def set_link(self, on):
        n = self.board_network()
        if n and not n.own and self.tap is None:  # Linux: the board is a real adapter there
            self.tap = system.Tap(self.loop, self.board.give)
            self.tap.cable(self.board.awake)
        self.board.set_link(on)

    tap = None

    def detach_board(self):
        self.board.set_link(False)
        if self.tap:
            self.tap.close()
        self.tap = None

    def from_board(self, frame):
        """What the stick sends into its Ethernet adapter."""
        n = self.board_network()
        if self.tap:
            self.tap.write(frame)
        elif n and n.own:
            n.give(frame)

    def board_changed(self):
        """It was plugged in or pulled out, on this side or the stick's."""
        n = self.board_network()
        if self.tap:
            self.tap.cable(self.board.awake)
        self.look_at_cables()
        if n and self.board.cable is None and not boards.plugged():
            n.stop(f"{n.label()} unplugged.")
        self.use_board()
        if self.board.ready and time.monotonic() - self.board.since < ASK:
            self.loop.later(ASK + .5, self.show_networks)

    def show_board(self):
        self.board_changed()
        self.show_remotes()
        self.show_ways()
        self.show_networks()

    def prepare_board(self):
        """Do what it still needs: your permission, or OpenVega's firmware."""
        if self.board.state() == "allow":
            self.allow_board(self.board.look)
        else:
            self.install_board()

    def allow_board(self, then):
        self.loop.run(self.board.unlock(), lambda line: None, lambda child: then())

    def install_board(self):
        """Put OpenVega's firmware on it, whatever is on it now."""
        self.board.look()
        if self.board.locked:
            self.allow_board(lambda: (self.board.look(), self.board.locked or self.install_board()))
        elif self.board.port:  # not pulled out
            self.board.install()

    def on_joined(self, network, ip, mac, name=""):
        """A stick got an address. Work out which one it is, before it says its serial."""
        host, wifi = name if re.fullmatch("firestick-[0-9a-f]{16}", name) else "", network.kind == WIFI
        here = next((d for d in self.devices if d.network is network and d.ip == ip), None)
        if here and here.ip and host and here.host not in ("", host) and not wifi:  # another stick is on this Ethernet adapter now
            self.drop(here, network)
            here = None
        known = next((d for d in self.devices if host and d.host == host), None) or next(
            (d for d in self.devices if mac and d.mac == mac and (wifi or not (host and d.host))), None)
        if network.board and not here and not known:
            here = self.board_stick()  # you said which one it is
        if known and here and known is not here and not here.serial:
            known.renamed = here.host if here.host != known.host else ""  # a factory reset changes the hostname; the serial number later confirms whether it is the same device
            self.drop(here, network) if here.host not in ("", host) else self.same_stick(here, known)  # it was not known yet
            here = None
        device = here or known
        if device is None:
            device = Device("", "", save=False, https=[])
            self.devices.append(device)
            self.loop.later(SLOW + .5, lambda: self.still_unknown(device))
        back, before = device.network is None, (device.host, device.mac)
        device.away = 0
        device.network, device.ip, device.host = network, ip, host or device.host
        if network.board:
            self.inside = device
        if wifi or not device.mac:
            device.mac = mac or device.mac
        if self.save and device.known_again():
            device.keep()
        if device.known_again() and not device.events:
            device.new = True
            device.add("First seen")
        elif back and device.known_again():
            device.add(f"Joined {network.label()}")
        elif before != (device.host, device.mac):
            device.write()
        if back and answer(device) != "online" and self.wants_buttons(device):
            device.configs["answer"] = "online"  # it asks for its buttons only while it starts, and only if it finds internet then
            device.write()
        self.defaults(device)
        self.send_configs(device)
        self.show_list(self.current)
        self.show_networks()
        return device

    def could_be(self):
        """When the ESP32-S3 is in a stick that has not said which one it is: the ones it could be. Connected ones first."""
        n = self.board_network()
        there = next((d for d in self.devices if n and d.network is n), None)
        if not self.board.ready or time.monotonic() - self.board.since < ASK or there and there.serial:
            return []
        if there:  # on its Ethernet, so on nothing else
            return [d for d in self.devices if d.serial and not d.network]
        return sorted([d for d in self.devices if d.known_again() and d is not self.board_stick()], key=lambda d: not (d.network or d.cabled()))

    def link(self, known):
        """You said which stick the ESP32-S3 is in."""
        if known not in self.could_be():  # it said so itself in the meantime
            return
        n = self.board_network()
        device = next((d for d in self.devices if n and d.network is n), None)
        if device:
            known.network, known.ip, known.host, known.mac = n, device.ip, device.host or known.host, known.mac or device.mac
            self.same_stick(device, known)
            known.add(f"Joined {n.label()}")
        self.inside = known
        self.show_list(known)
        self.show_ways()
        self.show_networks()

    def same_stick(self, device, known):
        """It turned out to be one we already have."""
        known.take(device)
        self.devices.remove(device)
        device.delete()
        self.current = known if self.current is device else self.current
        self.inside = known if self.inside is device else self.inside

    def still_unknown(self, device):
        if device in self.devices and not device.serial:
            self.show_list(self.current)
            self.show_networks()

    def on_left(self, network, mac):
        self.show_list(self.current)
        for device in [d for d in self.devices if d.network is network and d.ip not in network.sticks.values()]:
            wait = 0 if network.state == "off" else 20  # it may only be reconnecting
            self.loop.later(wait, lambda device=device: self.gone(device, network))

    def gone(self, device, network):
        if device.network is not network or device.ip in network.sticks.values():
            return
        if network.state not in ("on", "off") or network.state == "on" and time.monotonic() - network.replugged < 60:  # it may still be coming back
            self.loop.later(20, lambda: self.gone(device, network))
            return
        self.drop(device, network)
        if device.known_again() and network.state == "on":
            self.ask_lost(device)
        self.show_list(self.current)
        self.show_networks()

    def drop(self, device, network):
        device.network, device.ip, device.turnstile = None, "", False
        device.doing.left({tool.id for tool in tools.switched() if tool.post} if network.state == "on" else ())  # those go on after its restart
        if device.known_again():
            device.add(f"Left {network.label()}")
        else:
            self.devices.remove(device)
        self.set_clock(network)

    def wants_buttons(self, d):
        """A tool that changes its buttons is on, and it has not asked for them yet."""
        return any(tool.data.get("binds") and "binds" not in d.configs["asked"].get(tool.id, {}) for tool in tools.switched() if tool.id in d.configs["on"])

    def set_clock(self, n):
        """What a stick has saved stays good for a day by its own clock, and that clock may have been far ahead before. So one that still has to ask for its buttons
        gets a time after all of that when it starts. It only takes the time from us then."""
        now, ahead = time.time(), n.ahead
        for d in self.devices:
            if d.network in (None, n) and self.wants_buttons(d):
                ahead = max(ahead, min(max(d.configs.get("clock", 0) + 25 * 3600, now + FAR) - now, FARTHEST))
        if ahead != n.ahead:
            n.ahead = int(ahead)
            if n.state == "on":
                n.tell(f"ahead {n.ahead}")

    def on_said(self, network, said):
        ip = said.get("peer")
        if not ip:
            return
        device = next((d for d in self.devices if d.network is network and d.ip == ip), None)
        if device is None:
            if not (said.keys() & FROM_IT or said.get("turnstile")):
                return  # about a stick that is gone, not from it
            device = self.on_joined(network, ip, "")
        if "exchange" in said:
            device.add_https([said["exchange"]], live=True)
            if device is self.current:
                self.show_https(device)
            return
        if "turnstile" in said:
            device.turnstile = said["turnstile"]
            return self.show_ways()
        if "pressed" in said:
            if device is self.current:
                self.pressed(device, said["pressed"])
            return
        if "portal" in said:  # its captive portal page opened or closed on the TV
            is_open = said["portal"] == "open"
            device.doing.go(PORTAL, ON) if is_open else device.doing.end(PORTAL)
            device.add(f"{tools.one(PORTAL).short} {'open' if is_open else 'closed'}")
            self.show_list(self.current)
            return
        if "rejected" in said:  # a client that took our certificate turned it down: the stick is 534N or newer
            if device.version() != NEWER and not firmware.within(device.version(), "534N-"):
                device.add("Rejects our certificate", set={"Firmware": [NEWER, "Assumed"]})
                self.show_list(self.current)
            return
        if "log" in said:
            if "clock" in said:
                device.configs["clock"] = max(device.configs.get("clock", 0), int(time.time() + said["clock"]))  # the latest time it ever had from us
            device.add(said["log"])
            if device is self.current:
                self.show_overview()
            return
        if "stick" in said:
            device = self.learn(device, said["stick"])
        if "asked" in said:
            return self.config_asked(device, said["asked"])
        if "posting" in said:  # also when it was started from the page on the TV
            self.armed(device, said["posting"][0])
            device.asked_now.clear()
        if "restart" in said:  # it has another key. With the clock ahead it asks for ours, once it has restarted
            name = next((tool.id for tool in tools.switched() if tool.post and device.doing.state(tool.id) == WAITING), "")
            if name:
                self.armed(device, name, OLD_KEY)
                self.show_list(self.current)
        if "posted" in said:
            return self.post_answered(device, *said["posted"])
        if device is self.current:
            self.show_overview()

    # the configs of a stick
    def defaults(self, d):
        """The tools that are on by default, once for each stick, so one you switch off stays off. True if that changed anything."""
        fit = [tool for tool in tools.switched() if tool.fits(d.model, d.version())]
        new = [tool for tool in fit if tool.default and tool.id not in d.configs.setdefault("default", []) and not tool.finished(d.state())]
        for tool in new:
            d.configs["default"].append(tool.id)
            others = [one.data for one in every(d.own_configs()) if one.id in d.configs["on"] and one.id != tool.id]
            if tool.id not in d.configs["on"] and not any(configs.touches(tool.data) & configs.touches(other) for other in others):
                d.configs["on"].append(tool.id)
        if any(tool.parts for tool in new) and not any(tool.post for tool in fit) and answer(d) == "captive":
            d.configs["answer"] = "online"  # it only asks while it thinks it is online. One that still has to open Settings gets there with that
        if new:
            d.write()
        return bool(new)

    def send_configs(self, d):
        """The responder only ever uses what is on for this one stick."""
        if d.network and d.ip:
            on = [{"id": one.id, "folder": str(one.folder), "config": one.data} for one in every(d.own_configs()) if one.id in d.configs["on"] and not one.wrong]
            short = d.version().split()[0]
            d.network.tell(f"configs {d.ip} " + json.dumps({"on": on, "newer": d.configs["loads"], "answer": answer(d), "model": d.model or None,
                                                            "build": short if re.fullmatch(r"\d+N", short) else None}))

    def set_answer(self, d, value):
        """Captive portal, Online or No internet, kept with the stick. It takes effect at its next internet check."""
        d.configs["answer"] = value
        d.configs.pop("internet", None)
        d.write()
        self.send_configs(d)
        self.show_list(self.current)

    def restart(self, d, tool):
        """The stick only asks again when its network changes: the restart that is in the tool's file. The hotspot says it is restarting, the tool that it waits."""
        d.doing.go(tool.id, WAITING)
        self.replug(d.network, *next(what for words, *what in REPLUG if words == tool.restart))
        mine = self.waits[id(d), tool.id] = object()  # a newer try has its own wait
        self.loop.later(CHECKING, lambda: self.waits[id(d), tool.id] is mine and self.timed_out(d, tool))

    def timed_out(self, d, tool):
        if d.doing.state(tool.id) == WAITING:
            d.doing.go(tool.id, NO_ANSWER)
            d.add(f"{tool.short}: no answer yet")
            self.show_list(self.current)

    def open_portal(self, d, opening):
        """Open: captive answers, then the stick checks again. Close: the page closes itself; if it is still open, online answers and it checks again."""
        tool = tools.one(PORTAL)
        if not d.network:
            return
        if opening:
            self.set_answer(d, "captive")
            self.restart(d, tool)
        else:
            d.doing.go(PORTAL, WAITING)
            d.network.tell(f"close-portal {d.ip}")
            self.loop.later(4, lambda: d.doing.state(PORTAL) == WAITING and d.network and (self.set_answer(d, "online"), self.restart(d, tool), self.show_list(self.current)))
        self.show_list(self.current)

    def config(self, id):
        return next(one for one in every(self.current.own_configs()) if one.id == id)

    def send_tool(self, tool):
        """Send what this tool has to send, once its config is on."""
        d, one = self.current, self.config(tool.id)
        if one.id not in d.configs["on"]:
            self.turn_config(one, True, d)
        self.armed(d, tool.id)
        self.send_post(one, 0)
        self.show_list(d)

    def armed(self, d, name, why=""):
        """It is sent once the stick can take it, also after a restart. That needs the stick to think it is online, and it stays that way."""
        d.doing.go(name, WAITING, why)
        if answer(d) != "online":
            d.configs["answer"] = "online"
            d.write()
            self.send_configs(d)
        mine, tool = object(), tools.one(name)
        self.waits[id(d), name] = mine
        if tool:
            self.loop.later(ARMED, lambda: self.waits[id(d), name] is mine and self.timed_out(d, tool))

    def binds_changed(self, d):
        """The stick has to ask for all of its buttons again."""
        d.configs["loads"] += 1
        for asked in d.configs["asked"].values():
            asked.pop("binds", None)

    def turn_config(self, one, on, d=None):
        d = d or self.current
        have, changed = d.configs, [one]
        if on:
            for other in every(d.own_configs()):  # only one of them can do the same thing
                if other.id != one.id and other.id in have["on"] and configs.touches(other.data) & configs.touches(one.data):
                    have["on"].remove(other.id)
                    changed.append(other)
        for other in changed:
            d.doing.end(other.id)
        have["on"] = [name for name in have["on"] if name != one.id] + [one.id] * on  # what it asked for stays: the stick still has it until a factory reset
        if any(other.data.get("binds") for other in changed):
            self.binds_changed(d)
        if on and configs.answers(one.data):
            have["answer"] = "online"  # it only asks while it thinks it is online
        d.write()
        self.send_configs(d)
        tool = tools.one(one.id)
        if on and tool and tool.restart and d.network and d.network.state == "on":
            self.restart(d, tool)
        self.show_list(self.current)

    def config_edited(self, one):
        d = self.current
        d.configs["asked"].pop(one.id, None)
        if one.id in d.configs["on"]:
            self.binds_changed(d)
        d.write()
        self.send_configs(d)
        self.show_configs()

    def config_asked(self, d, what):
        """The stick asked for these parts, each "CONFIG PART"."""
        for name, _, part in (one.partition(" ") for one in what):
            d.asked_now.add(name)
            if name != "*":
                d.configs["asked"].setdefault(name, {})[part] = time.strftime("%Y-%m-%d %H:%M")
                if name not in d.used and name in configs.BUILT_IN:  # the stick took it: the tool worked
                    d.used.add(name)
                    report.tool(d, name, "ok")
            else:  # it has the newest buttons now
                now = {f"key:{key}": [does, "Assumed"] for key, does in self.binds(d).items()}
                old = {key: ["Stock", "Assumed"] for key, does in d.state().items() if key.startswith("key:") and key not in now and does[0] != "Stock"}
                if old or any(d.state().get(key, [""])[0] != does[0] for key, does in now.items()):
                    d.add("Binds loaded", set={**now, **old})
        for tool in tools.switched():
            if d.doing.state(tool.id) in (WAITING, NO_ANSWER) and tool.id in d.configs["on"] and all(part in d.configs["asked"].get(tool.id, {}) for part in tool.parts):
                self.tool_on(d, tool)
        d.write()
        self.show_list(self.current) if d is self.current else None

    def tool_on(self, d, tool):
        """The stick has it now, so it is known what that means for the stick."""
        d.doing.go(tool.id, ON) if tool.post else d.doing.end(tool.id)  # what it asked for is kept with the stick
        d.add(f"{tool.short} on", set={field: [value, "Assumed"] for field, value in tool.sets.items()})

    def binds(self, d):
        return {bind["key"]: bind.get("name") or bind["opens"] for one in every(d.own_configs()) if one.id in d.configs["on"] for bind in one.data.get("binds", ())}

    def send_post(self, one, n):
        d = self.current
        if d.network and d.ip:
            d.network.tell(f"post {d.ip} {one.id} {n}")

    def post_answered(self, d, name, n, status):
        one, tool = next((one for one in every(d.own_configs()) if one.id == name), None), tools.one(name)
        d.configs.setdefault("posted", {})[f"{name} {n}"] = status
        if not tool:
            d.add(f"POST {one.data['posts'][n]['name'] if one else name}: {status or 'no answer'}")
        elif status == 200:
            self.tool_on(d, tool)
            d.write()
        elif status in REFUSED:
            why, d.last_log = f"The Fire Stick refused OpenVega's key ({status}). It {'asked' if name in d.asked_now else 'did not ask'} for OpenVega's Turnstile config first.", []
            d.doing.go(name, FAILED, why)
            d.reported.discard(name)
            d.add(f"{tool.short} failed: key refused")
            self.keep_report(d, d.events[-1], name, tool.short, why)
        else:
            d.doing.go(name, NO_ANSWER)
            d.add(f"{tool.short}: no answer yet")
        if d is self.current:
            self.show_configs()
            self.show_overview()

    def learn(self, device, seen):
        """A stick told us something about itself."""
        version, first = seen["full_version"] or "", False
        listed = [(m, r) for m in MODELS for r in read_csv(m, "firmware.csv")]
        model, short = next(((m, r["firmware"]) for m, r in listed if r["full_version"] == version), (seen["model"] or "", seen["build"] or ""))
        model = seen["model"] or model  # what the stick says itself. Another model can have the same firmware
        if not version and short:
            version = next((r["full_version"] for m, r in listed if m == model and r["firmware"] == short), "")
        if seen["serial"] and seen["serial"] != device.serial:
            same = next((d for d in self.devices if d.serial == seen["serial"]), None)
            if device.serial or same:  # another stick now has this address, or we already know this one
                other = same or Device("", "", save=False, https=[])
                other.network, other.ip, other.mac, other.host = device.network, device.ip, device.mac, device.host
                if same and not device.serial:
                    self.same_stick(device, same)
                else:
                    device.network, device.ip, device.mac, device.host = None, "", "", ""
                    device.write()
                if not same:
                    self.devices.append(other)
                device = other
                device.write()
            if not device.serial:
                first = device.new = not device.events
                device.model = model or device.model
                device.keep(seen["serial"]) if self.save else setattr(device, "serial", seen["serial"])
            self.send_configs(device)
        if seen["serial"] and device.renamed:
            old = next((d for d in self.devices if not d.serial and d.host == device.renamed), None)
            device.host, device.renamed = device.renamed, ""
            if old:
                self.same_stick(old, device)
            device.write()
        news = bool(model and not device.model)
        device.model = model or device.model
        if seen.get("browser") and seen["browser"] != device.browser:
            device.browser = seen["browser"]
            device.add(f"Captive portal: {seen['browser']}")
        if short and not version and model:  # not listed yet: placed by its Chromium version
            short = firmware.place(model, short, seen.get("browser"))
        said = f"{short} ({version})" if short and version else short or (f"Unknown ({version})" if version else "")
        if said and device.state()["Firmware"][0] != said:
            device.add("First seen" if first else device.new_firmware(said), set={"Firmware": [said, "Confirmed"]})
            news = True
        elif first:
            device.add("First seen")
        if self.defaults(device):
            self.send_configs(device)
        if device.model and device.version() != "Unknown" and not device.counted:
            device.counted = True
            report.send("stick_found", **report.stick(device))
        if news or device is not self.current:
            self.show_found(device)
            self.show_networks()
        return device

    # its remote
    def look_for_ways(self):
        """What can reach this stick now? The answers come in show_ways()."""
        d = self.current
        self.board.look()
        if d and d.network and d.network.state == "on":
            d.network.tell(f"remote {d.ip}")
        self.show_ways()

    def ways(self, d):
        """How buttons can reach this stick now, which of those are ready, and whether a custom OS takes them: a board can still need your permission, and Bluetooth has to be paired."""
        custom, mine = bool(d.port and d.port.keys), d is self.board_stick()  # custom: it takes them over its own cable
        there = {USB: custom or self.board.locked or self.board.ready and mine, TURNSTILE: d.turnstile and d.network and d.network.state == "on",
                 BLUETOOTH: self.bluetooth() and not custom, CEC: self.board.cec and not custom and (mine or not self.board.ready)}
        ready = {USB: custom or self.board.awake, TURNSTILE: True, BLUETOOTH: self.paired(d), CEC: True}
        return [way for way in WAYS if there[way]], [way for way in WAYS if there[way] and ready[way]], custom

    def bluetooth(self):
        """What is the Bluetooth remote: this computer if you chose that, or else the ESP32-S3. Nothing without either."""
        if self.radio and self.settings["own_bluetooth"]:
            return self.radio
        return self.board if self.board.known and self.board.version >= 4 else None

    def paired(self, d):
        return bool(self.bluetooth() and d.bluetooth and d.bluetooth in self.bluetooth().remotes)

    def about_way(self, d, way):
        """What this way still needs, or nothing."""
        if way != BLUETOOTH or self.paired(d):
            return ""
        if self.pairing and self.pairing[0] is d:
            return PAIRING
        if self.bluetooth() is self.radio and self.radio.why:
            return self.radio.why
        return UNPAIRED[bool(d.bluetooth)]

    def pair(self):
        """Give the open stick a Bluetooth remote."""
        d, remote = self.current, self.bluetooth()
        if remote is self.radio and not self.radio.ready:
            return self.radio.on() or self.radio.start([one.bluetooth for one in self.devices if one.bluetooth], lambda: d is self.current and self.pair())
        self.pairing = d, set(remote.remotes), False
        remote.pair(True)
        self.show_ways()

    def show_remotes(self):
        """Which sticks take buttons over Bluetooth changed, or pairing began or ended."""
        remote = self.bluetooth()
        if self.pairing:
            d, before, began = self.pairing
            now = remote.remotes if remote else []
            taken = {one.bluetooth for one in self.devices if one is not d}
            new = d.bluetooth if d.bluetooth in now else next((a for a in now if a not in before and a not in taken), "")
            if new:
                self.pairing = None
                remote.pair(False)
                if new != d.bluetooth:
                    d.bluetooth = new
                    d.add("Bluetooth remote paired")
                    self.show_overview()
            elif not remote or began and not remote.pairing:
                self.pairing = None
            elif remote.pairing:
                self.pairing = d, before, True
        self.show_ways()

    def connections(self):
        """Each Bluetooth connection there is now, with the stick it is saved with."""
        remote = self.bluetooth()
        return [(address, next((d for d in self.devices if d.bluetooth == address), None)) for address in (remote.remotes if remote else ())]

    def choose_remote(self, address, d):
        """You said which stick a Bluetooth connection is with, like link() for the USB of the ESP32-S3. The connection itself stays as it is."""
        if self.pairing:
            self.pairing = None
            self.bluetooth().pair(False)
        for one in self.devices:
            if one is d or one.bluetooth == address:
                one.bluetooth = address if one is d else ""
                one.write()
        self.show_ways()
        self.show_list(self.current)

    def unpair(self, d):
        if self.bluetooth():
            self.bluetooth().forget(d.bluetooth)
        d.bluetooth = ""
        d.write()
        self.show_ways()

    def use_own_bluetooth(self, on):
        """This computer as the remote, or the ESP32-S3."""
        self.pairing = None
        self.change_setting("own_bluetooth", on)
        if not on and self.radio:
            self.radio.stop()
        self.show_ways()

    def press(self, way, key):
        """Send one button. False if it can't be; otherwise the answer comes in pressed() or from the board."""
        d = self.current
        if d and d.port:
            try:
                d.port.key(custom_os.KEYS[key])
            except OSError:  # just unplugged
                return False
            return True
        if way == BLUETOOTH and d and self.bluetooth():
            self.bluetooth().press(key, way, d.bluetooth)
        elif way in (USB, CEC):
            self.board.press(key, way)
        elif d and d.network:
            d.network.tell(f"press {d.ip} " + (ACTIONS.get(key) or "text " + urllib.parse.quote(key, safe="")))
        else:
            return False
        return None

    def reset_was_sent(self, d):
        d.reset_sent = time.monotonic()
        d.add("Factory reset sent")
        self.show_overview()

    # root and the patches
    def work(self, d, what, job):
        """One thing at a time per stick, beside the rest."""
        if d.doing.which(WORKING) or not d.endpoint:
            return
        for one in ("job", what):  # the whole job, and its part. Tried again: its problem card goes
            d.doing.go(one, WORKING)
        d.reported.discard(what)
        d.tried = len(d.events)
        work = Work(self.loop, d.endpoint, job, lambda: self.works.remove(work))
        work.told.connect(lambda part, how, words: self.work_told(d, part, how, words))
        work.ended.connect(lambda now, wrong: (setattr(d, "last_log", list(work.stick.log)), self.work_ended(d, what, now, wrong)))
        self.works.append(work)
        work.start()
        self.show_work(d)

    def work_told(self, d, what, how, words):
        if how == "installing":
            d.doing.go(what, WORKING)
        elif how == "failed":
            d.doing.go(what, FAILED, words)
        else:
            d.doing.end(what)
        name = next(p.name for p in rooting.PATCHES if p.id == what)
        if what != "look" and d.patches is None and not d.said_rooted:  # a part goes on, so root came first
            d.said_rooted = True
            d.add("Rooted", set={"Root": ["Rooted", "Confirmed"]})
        if how != "installing":
            d.add({"installed": f"{name} installed", "updated": f"{name} updated"}.get(how, f"{name} failed: {words}"))
        self.show_work(d)

    def keep_report(self, d, event, what, name, why):
        """Attach the failure report to its history entry, so it can still be sent from there later. With telemetry on, it has already been sent."""
        made = report.failed(d, what, name, why)
        event.update({"reported": True} if report.sharing else {"report": {**made, "what": what}})
        d.write()

    def work_ended(self, d, what, now, wrong):
        if what != "look":
            report.tool(d, what, "failed" if wrong else "ok", what if wrong else "")
            if wrong:
                name = next((p.name for p in rooting.PATCHES if p.id == what), "Root")
                d.add(f"{name} failed: {' '.join(wrong.split())}")
                self.keep_report(d, d.events[-1], what, name, wrong)
            for event in d.events[d.tried:]:  # parts that failed during this run get a report too, now that the log of the run is complete
                name, failed, why = event["what"].partition(" failed: ")
                if failed and "reported" not in event and "report" not in event:
                    self.keep_report(d, event, next((p.id for p in rooting.PATCHES if p.name == name), what), name, why)
        had = d.patches
        while d.doing.which(WORKING):
            d.doing.end(d.doing.which(WORKING))
        d.patches = now[1] if now else None
        d.root_helper = now[0] if now else d.root_helper
        if wrong:
            d.doing.go(what, FAILED, wrong)
        elif what == "root" and not d.said_rooted:
            d.add("Rooted", set={"Root": ["Rooted", "Confirmed"]})
        elif had and d.patches and had.get(what) and not d.patches.get(what):
            d.add(next(p.name for p in rooting.PATCHES if p.id == what) + " uninstalled")
        d.said_rooted = False
        self.show_work(d)

    def show_work(self, d):
        if d is self.current:
            self.show_overview()

    # a custom OS
    def start_system(self, d, image):
        """image: one of the list, or the path of your own."""
        if d.doing.which(WORKING) or not d.endpoint:
            return
        d.system = image["name"] if isinstance(image, dict) else Path(image).stem
        d.doing.go(CUSTOM_OS, WORKING)
        d.reported.discard(CUSTOM_OS)
        boot = custom_os.Boot(self.loop, d.endpoint, d.firmware(), image, USER.parent / "custom-os", lambda: self.boots.remove(boot))
        boot.said.connect(lambda words: (d.doing.go(CUSTOM_OS, WORKING), d.add(words), self.show_work(d)))
        boot.part.connect(lambda far: d.doing.why(CUSTOM_OS) != f"{far}%" and (d.doing.go(CUSTOM_OS, WORKING, f"{far}%"), self.show_work(d)))
        boot.ended.connect(lambda port, wrong: self.system_ended(d, boot, port, wrong))
        self.boots.append(boot)
        boot.start()
        self.show_work(d)

    look_at_ports = None

    def system_ended(self, d, boot, port, wrong):
        d.last_log = list(boot.stick.log)
        report.tool(d, CUSTOM_OS, "failed" if wrong else "ok")
        if wrong:
            d.doing.go(CUSTOM_OS, FAILED, wrong)
            d.add(f"{custom_os.TOOL.short} failed: {wrong}")
            self.keep_report(d, d.events[-1], CUSTOM_OS, custom_os.TOOL.short, wrong)
        else:
            d.port = port
            d.doing.go(CUSTOM_OS, ON)
            self.look_at_ports = self.look_at_ports or self.loop.every(1, self.systems_gone)
        self.show_list(self.current)

    def systems_gone(self):
        """Unplugged, or back in Vega OS by itself."""
        for d in [d for d in self.devices if d.port and d.port.gone]:
            d.port.close()
            d.port = None
            d.doing.end(CUSTOM_OS)
            d.add(f"{d.system} stopped")
            self.show_list(self.current)
        if self.look_at_ports and not any(d.port for d in self.devices):
            self.look_at_ports.stop()
            self.look_at_ports = None

    def look_for_root(self, d):
        self.work(d, "look", lambda stick, told: None)

    def install_patches(self, patches, strict, password):
        """Firmware nobody has tried gets a warning, but isn't refused."""
        def job(stick, told):
            rooting.get_root(stick)
            rooting.install(stick, patches, lambda p, how, words="": told(p.id, how, words), strict, password)
        d = self.current
        go = lambda: self.work(d, "root" if d.patches is None else patches[0].id, job)
        if d.patches is not None or firmware.number(d.version()) in firmware.numbers().values():
            go()
        else:
            self.confirm(f"Root hasn't been tested on {MODELS.get(d.model, d.model)}, {d.firmware()}.", "Try it", go)

    def update_patches(self):
        """Parts an earlier OpenVega put on the stick are swapped for this version's."""
        self.work(self.current, "update", lambda stick, told: rooting.update(stick, lambda p, how, words="": told(p.id, how, words)))

    def remove_patch(self, patch):
        self.work(self.current, patch.id, lambda stick, told: patch.remove(stick))

    def helper_way(self, d):
        """Without ADB, root still works through the root helper, if it went on: over USB, or on the network with its password."""
        if d.endpoint or not d.has_helper():
            return None
        ports = usb_ports()
        return HelperUsb(ports[0]) if len(ports) == 1 and not d.ip else "network" if d.ip else None

    def helper_at(self, d, password):
        """The root helper over the network."""
        return HelperNetwork(d.ip, password)
