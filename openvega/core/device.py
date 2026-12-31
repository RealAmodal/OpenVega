"""One Fire Stick: what is known about it, what happened to it, and what is kept of it on this computer."""
import json
import os
import re
import time

from openvega.core import firmware
from openvega.core.serial_number import breakdown
from openvega.core.tools import ON, WORKING, Doing
from openvega.root import rooting
from openvega.system import here as system

USER = system.data() / "devices"  # never leaves this computer
MODELS = firmware.MODELS
CUSTOM_OS = "custom-os"  # the tool that is about one: see custom_os.py
SLOW = 60  # seconds. A stick normally says its serial about 10 seconds after joining
ENDINGS = ".json", ".log", ".https.jsonl"  # the files each stick is saved in
FIELDS = ["Firmware", "Setup", "Developer Mode", "VDA shell", "Root", "OTA updates"]
# What a factory reset is expected to do. Firmware is not changed by a reset.
RESET = {"Setup": ["Back at setup screen", "Assumed"], "Developer Mode": ["Off", "Assumed"],
         "VDA shell": ["Not available", "Assumed"], "Root": ["Not rooted", "Assumed"],
         "OTA updates": ["Not blocked", "Assumed"]}


def pretty_key(name):
    return " + ".join(w if len(w) < 3 else w.replace("_", " ").capitalize() for w in name.split(" + "))


def pretty_action(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name) or "Passed to the open app"


def letter(number):
    """1 is A, 26 is Z, 27 is AA. Nothing for 0."""
    word = ""
    while number:
        number, rest = divmod(number - 1, 26)
        word = chr(65 + rest) + word
    return word


class Device:
    """One stick. Its state is worked out from its history, so nothing old is ever lost."""

    def __init__(self, serial, model, name="", events=None, save=True, https=None, mac="", serial_info=None, host="", number=0, configs=None):
        self.configs = {"on": [], "asked": {}, "loads": 0, **(configs or {})}  # which are on, what the stick asked for and when, how often its binds changed, and "answer" to its internet checks
        self.serial_info = serial_info or {}  # what the serial says, kept only where the serial is kept
        self.number = number  # in the order they were first seen. Shown as a letter until it gets a name
        self.host = host  # its own network name, the same on Wi-Fi and Ethernet until a factory reset
        self.mac = mac  # its Wi-Fi address, which never changes. On Ethernet it is the adapter's address instead
        self.serial, self.model, self.name, self.events, self.save = serial, model, name, events or [], save
        self.at = serial or host  # what it is saved as
        self.https = https if https is not None else self.read_https()
        self.endpoint = self.root_helper = self.ip = ""
        self.patches, self.doing = None, Doing()  # patches: which are on, once there is root. doing: how each tool is going
        self.port, self.system = None, ""  # the serial line of the custom OS that runs on it, and its name
        self.network, self.turnstile = None, False  # turnstile: it takes button presses over the network
        self.away = 0  # since when it is gone from its Ethernet adapter or ESP32-S3. 0: it is not
        self.renamed = ""  # its likely new hostname after a factory reset, until the serial number confirms it
        self.arrived, self.new, self.said_rooted = time.monotonic(), False, False
        self.asked_now = set()  # what it asked for since the last thing that was sent to it
        self.browser, self.reset_sent = "", 0  # the Chromium version its captive portal showed, and when a factory reset was sent to it
        self.counted, self.used, self.reported, self.last_log = False, set(), set(), []  # last_log: every step of its last try, for a report  # sent while OpenVega is open: that it was found, which tools worked, which failures were reported
        self.tried = 0  # index in events where the latest run starts

    def known(self):
        """While nothing is known about it yet. Empty once its model is: the serial can come much later, and nothing has to wait for it."""
        if not self.serial:
            return "" if self.model else "Identifying…" if time.monotonic() - self.arrived < SLOW else "Not identified"
        return "New" if self.new else ""

    def title(self):
        return self.name or letter(self.number) or MODELS.get(self.model, self.model) or self.known()

    def called(self):
        """Inside a sentence, where a letter alone says too little."""
        return self.name or f"{MODELS.get(self.model, self.model)} {letter(self.number)}".strip() or self.known()

    def state(self, upto=None):
        state = {field: ["Unknown", "Unknown"] for field in FIELDS}
        for event in self.events[:upto]:
            state.update(event["set"])
        return state

    def new_firmware(self, now):
        """It only changed if we knew another one before."""
        (was, old), (name, new) = (x.partition(" (")[::2] for x in (self.state()["Firmware"][0], now))
        return "Firmware changed" if (old != new if old and new else "Unknown" not in (was, name) and was != name) else "Firmware identified"

    def add(self, what, **changes):
        self.events.append({"time": time.strftime("%Y-%m-%d %H:%M"), "what": what, "set": changes.get("set", {})})
        self.write()

    def waiting(self):
        """Return the history entries that have an unsent report."""
        return [event for event in self.events if event.get("report")]

    def settle(self, event, sent):
        """Mark the report of a history entry as sent or dismissed."""
        if sent:
            self.reported.add(event["report"]["what"])
        del event["report"]
        event["reported"] = sent
        self.write()

    def changed(self, index):
        before, after = self.state(index), self.state(index + 1)
        return [(f"{pretty_key(k[4:])} button: " if k.startswith("key:") else f"{k}: ") + (f"{was} → " if (was := before.get(k, ["Stock"])[0]) != "Unknown" else "") + v[0]
                for k, v in after.items() if before.get(k, ["Stock"])[0] != v[0]]

    def log(self):
        """The whole history as plain text. Also kept beside the stick's data as SERIAL.log."""
        lines = []
        for n, e in enumerate(self.events):
            changes = ", ".join(self.changed(n))
            lines.append(f"{e['time']}  {e['what']}" + (f"  ({changes})" if changes else ""))
        return "\n".join(lines)

    @property
    def bluetooth(self):
        """Its Bluetooth address, once it was paired with OpenVega. Kept in configs, where earlier versions leave it alone."""
        return self.configs.get("bluetooth", "")

    @bluetooth.setter
    def bluetooth(self, address):
        self.configs["bluetooth"] = address

    def factory_reset(self, what="Marked factory reset"):
        keys = {k: ["Stock", "Assumed"] for k in self.state() if k.startswith("key:")}
        self.configs["asked"] = {}  # it has nothing of them any more
        self.doing, self.reset_sent = Doing(), 0  # and no key from before
        self.add(what, set={**RESET, **keys})

    def cabled(self):
        """ADB reaches it, or a custom OS runs on it or is starting."""
        return bool(self.endpoint) or self.doing.state(CUSTOM_OS) in (WORKING, ON)

    def firmware(self):
        return self.state()["Firmware"][0].split()[0]

    def version(self):
        """Its firmware with the full version number, as far as it's known."""
        return self.state()["Firmware"][0]

    def has_helper(self):
        """Its history says the root helper went on, and it hasn't come off since."""
        said = [e["what"] for e in self.events if e["what"].startswith(rooting.helper.name + " ")]
        return bool(said) and said[-1] == rooting.helper.name + " installed"

    def own_configs(self):
        """The folder with the configs you made for this stick. It stays when the stick is deleted, because you made them."""
        return USER.parent / "configs" / self.path("").name if self.serial or self.host else None

    def path(self, ending):
        return USER / (re.sub(r"[^A-Za-z0-9._-]", "_", self.at or self.serial or self.host) + ending)

    def read_https(self):
        path = self.path(".https.jsonl")
        return [json.loads(line) for line in path.open(encoding="utf-8")] if self.save and path.exists() else []

    def known_again(self):
        """Whether we would know it the next time: by its serial, or by its own network name until that has come."""
        return bool(self.serial or self.host)

    def keep(self, serial=""):
        """Save it from now on, or under its new name: its serial once that is known, and its own network name before."""
        self.serial = serial or self.serial
        now, before, saved_, seen = self.serial or self.host, [self.path(ending) for ending in ENDINGS], self.save, self.https
        if not now or saved_ and now == self.at:
            return
        folders, self.at = [USER.parent / "configs" / self.path("").name], now
        folders.append(USER.parent / "configs" / self.path("").name)
        if saved_:
            for old, ending in zip(before, ENDINGS):
                if old.exists():
                    old.replace(self.path(ending))
            if folders[0].is_dir() and not folders[1].exists():  # its own configs
                folders[0].rename(folders[1])
        else:
            self.save, self.https = True, []
            self.add_https(seen, live=True)
        self.write()

    def take(self, other):
        """The other one turned out to be this same stick, under its network name. What happened to it since goes in here."""
        self.events = sorted(self.events + [e for e in other.events if e["what"] != "First seen" or e["set"]], key=lambda e: e["time"])
        self.name, self.browser, self.turnstile = self.name or other.name, other.browser or self.browser, other.turnstile or self.turnstile
        for what in ("on", "default"):
            self.configs[what] = [*self.configs.get(what, []), *(one for one in other.configs.get(what, []) if one not in self.configs.get(what, []))]
        self.configs["asked"].update(other.configs["asked"])
        if "answer" in other.configs:
            self.configs["answer"] = other.configs["answer"]
        if other.doing.all:
            self.doing = other.doing
        self.add_https(other.https, live=True)
        self.write()

    def add_https(self, exchanges, live=False):
        """Add requests we don't have yet. Old ones are never changed."""
        have = set() if live else {(x["time"], x["host"], x["path"], x["ask"]) for x in self.https}
        new = [x for x in exchanges if (x["time"], x["host"], x["path"], x["ask"]) not in have]
        self.https = sorted(self.https + new, key=lambda x: x["time"])
        if self.save and new:
            USER.mkdir(parents=True, exist_ok=True, mode=0o700)
            with open(os.open(self.path(".https.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
                f.writelines(json.dumps(x) + "\n" for x in new)
        return len(new)

    def delete(self):
        """Forget this stick and everything saved about it."""
        if self.save:
            for ending in ENDINGS:
                self.path(ending).unlink(missing_ok=True)
        self.save, self.network = False, None

    def write(self):
        if not self.save:
            return
        USER.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.serial_info = breakdown(self.serial)
        everything = {k: getattr(self, k) for k in ("serial", "serial_info", "model", "name", "events", "mac", "host", "number", "configs")}
        for ending, text in ((".json", json.dumps(everything, indent=1)), (".log", self.log() + "\n")):
            path = self.path(ending)
            draft = path.with_suffix(".tmp")
            with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
                f.write(text)
            draft.replace(path)


def saved():
    """Every stick saved on this computer. Early versions also saved a colour."""
    devices = [Device(**{k: v for k, v in json.loads(p.read_text(encoding="utf-8")).items() if k != "colour"}) for p in USER.glob("*.json")]
    for d in devices:
        if d.serial_info != breakdown(d.serial):  # saved before OpenVega could read serials
            d.write()
    return sorted(devices, key=lambda d: d.number)
