"""Finds what to change in the Fire Stick's Settings app, on any version of it.

Settings is Hermes bytecode. The places are found by the names in it, not by position, so a new version needs no new numbers here.

offline   opens the Developer Mode menu without internet, and turns Developer Mode on without asking Amazon
wifi      stops Settings from turning Wi-Fi on at boot again
"""
import struct

GET, PUT, CALL1, CALL3, CALL4, TRUE, FALSE = 0x37, 0x3B, 0x51, 0x54, 0x55, 0x78, 0x79  # Hermes bytecode version 94


class Bundle:
    def __init__(self, data):
        self.data = data
        magic, self.version, functions, kinds, names, self.count, long = struct.unpack_from("<QI20x8x5I", data)
        if magic != 0x1F1903C103BC1FC6 or self.version != 94:
            raise ValueError(f"Settings uses Hermes bytecode version {self.version}, only 94 is known")
        self.small = 128 + 16 * functions + 4 * kinds + 4 * names
        self.long = self.small + 4 * self.count
        self.text = self.long + 8 * long
        self.functions = [self.function(128 + 16 * n) for n in range(functions)]
        self.ids = {}
        for n in range(self.count):
            self.ids.setdefault(self.string(n), n)

    def function(self, at):
        """Where a function's code starts and how long it is."""
        first, second, third, last = struct.unpack_from("<4I", self.data, at)
        if last >> 24 & 32:  # too big for the short header
            start, _, size = struct.unpack_from("<3I", self.data, (third & 0x1FFFFFF) << 16 | first & 0x1FFFFFF)
            return start, size
        return first & 0x1FFFFFF, second & 0x7FFF

    def string(self, n):
        value, = struct.unpack_from("<I", self.data, self.small + 4 * n)
        start, size = value >> 1 & 0x7FFFFF, value >> 24
        if size == 255:
            start, size = struct.unpack_from("<2I", self.data, self.long + 8 * start)
        wide = value & 1
        return self.data[self.text + start:self.text + start + size * (1 + wide)].decode("utf-16-le" if wide else "latin-1", "replace")

    def gets(self, name, start, size, op=GET):
        """Every place in this code that reads (or writes) this name."""
        n = self.ids.get(name)
        if n is None or n > 0xFFFF:
            return []
        code, want, found = self.data[start:start + size], struct.pack("<H", n), []
        at = code.find(want, 4)
        while at >= 0:
            if code[at - 4] == op:
                found.append(start + at - 4)
            at = code.find(want, at + 1)
        return found


def one(found, what):
    if len(found) != 1:
        raise ValueError(f"{what}: found {len(found)} places, need exactly 1")
    return found[0]


def swap(bundle, at, name, start, size):
    """Read this name instead of the one that is read here. Each name in a function has its own cache number, so that goes along."""
    same = [bundle.data[n + 3] for n in bundle.gets(name, start, size)]
    old = bundle.data[at:at + 6]
    return at, old, old[:3] + bytes([same[0] if same else old[3]]) + struct.pack("<H", bundle.ids[name])


def label(data):
    """Says on screen that it's unlocked. Only where this version has these texts."""
    found = []
    for old, new in ((b"development_settings_title", b"Developer (Unlocked)"),
                     (b"dev_options_develop_apps_message", b"Unlocked offline with OpenVega."),
                     (b"dev_options_getting_started_message", b"Unlocked offline with OpenVega."),
                     (b"https://developer.amazon.com/apps-and-games/vega", b"https://xdaforums.com/m/amodal.13504091/?from=ov")):
        if data.count(old) == 1:
            found.append((data.find(old), old, new.ljust(len(old))))
    return found


def offline(bundle):
    data, saved, shown, asked = bundle.data, [], [], []
    for start, size in bundle.functions:
        for at in bundle.gets("authenticating", start, size):
            if data[at + 6] == CALL3 and bundle.gets("DEVELOPER_OPTIONS", start, size):  # saves "ask Amazon first"
                saved.append((at, start, size))
            elif data[at + 6] == PUT and not bundle.gets("enable", start, size):  # shows it on screen
                shown.append((at, start, size))
        if bundle.gets("DeveloperOptionsClickedCount", start, size):  # pressing the menu
            asked += [at + 6 for at in bundle.gets("isNetworkConnected", start, size) if data[at + 6] == CALL1]
    if "enable" not in bundle.ids:
        raise ValueError("Developer Mode: no \"enable\" in this version")
    found = [swap(bundle, at, "enable", start, size) for at, start, size in (one(saved, "saving Developer Mode"), one(shown, "showing Developer Mode"))]
    found += label(data)
    if asked or "handleOnPressDeveloperOptions" in bundle.ids:  # older versions open the menu without checking
        at = one(asked, "internet check")
        found.append((at, data[at:at + 4], bytes([TRUE, data[at + 1]] * 2)))
    return found


def wifi(bundle):
    data, found = bundle.data, []
    for start, size in bundle.functions:
        if bundle.gets("enableNetworkInterface", start, size):
            found += [at + 6 for at in bundle.gets("WIFI_INTERFACE_ID", start, size) if data[at + 6] in (TRUE, FALSE) and data[at + 8] == CALL4]
    at = one(found, "Wi-Fi at boot")
    return [(at, data[at:at + 1], bytes([FALSE]))]


def edits(data):
    """{"offline": [(position, old bytes, new bytes)], "wifi": [...]}, or the reason as text when a part can't be found."""
    bundle, result = Bundle(data), {}
    for part, find in (("offline", offline), ("wifi", wifi)):
        try:
            result[part] = find(bundle)
        except ValueError as why:
            result[part] = str(why)
    return result
