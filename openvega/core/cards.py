"""What a stick's page shows, as plain data, and what its buttons do. Every version of OpenVega draws these same cards its own way, so a tool, a line or a rule is only
ever written once. tests/test_cards.py goes through them without any window.

Each card is one of these:
  {"kind": "tool", "id", "icon", "name", "line", "waiting", "controls": [...], "help": a title in data/help.md}
  {"kind": "problem", "id", "name", "line", "colour": "red" or "amber", "report": what to report or "", "help"}
  {"kind": "patches", "rows": [...]}   what Custom lists under Root. Each row: {"name", "pick": True, False or None, "enabled", "controls"}, and "do" where it can be picked
  {"kind": "note", "text", "look": "soft" or "ask"}
  {"kind": "all", "text", "open", "do"}   opens and closes the tools that aren't listed for this firmware, which come after it
and each control one of these. "do" goes back to do(), with the new value where there is one:
  {"kind": "switch", "on", "enabled", "do"}
  {"kind": "button", "words", "enabled", "main", "do"}, and "on" for one that stays down
  {"kind": "choice", "items", "now", "enabled", "do"}   a list to pick from; the value is its place
  {"kind": "pair", "items": [(value, words), ...], "now", "do"}   one of a few, side by side
  {"kind": "words", "words"}"""
import time
from pathlib import Path

from openvega.core import custom_os, firmware, report, tools
from openvega.core.session import PORTAL, answer
from openvega.core.tools import FAILED, ON, WAITING, WORKING
from openvega.root import rooting
from openvega.system import here as system

OFFLINE = "Keep this Fire Stick offline until OTA + telemetry blocking is on. Amazon could remove root."
AWAY = "Connect it to a hotspot first"  # the tools are answers to what the stick asks
GONE = "Fire Stick not connected"  # its hotspot is on, but it isn't there
ANSWERS = ("online", "Online"), ("off", "No internet")  # to its internet checks. The third one, captive, is what opens its captive portal
FILE = "Choose file\u2026"
LEVELS = "Reasonable", "Strict"


class View:
    """What is picked on the page of one stick, and not kept: it starts again with another stick."""

    def __init__(self):
        self.image = custom_os.IMAGES[0]  # the custom OS that is picked: one of the list, or the path of your own
        self.strict = False
        self.start()

    def start(self):
        self.custom, self.skip, self.all = False, set(), None  # skip: what Custom leaves out. all: whether All tools is open. None: only while one of them is used


def button(words, enabled, do, main=False, **more):
    return {"kind": "button", "words": words, "enabled": bool(enabled), "main": main, "do": do, **more}


def card(tool, line, *controls, waiting=False):
    """One tool, the same for all of them: its icon, its name, how it stands, then its buttons. waiting: a ring turns around the icon."""
    return {"kind": "tool", "id": tool.id, "icon": tool.icon, "name": tool.name, "line": line, "waiting": bool(waiting), "controls": list(controls), "help": tool.help}


def note(text, look="soft"):
    return {"kind": "note", "text": text, "look": look}


def failed(d, what, name, help="", why=""):
    """What failed gets a problem card under its tool, with the part of the Help page about it to open, and Report... while telemetry is off. Why is in the report,
    and on the card when it is written for the person using it. It goes when it is tried again."""
    if d.doing.state(what) != FAILED:
        return []
    return [{"kind": "problem", "id": what + " failed", "name": f"{name} failed", "line": why, "colour": "red", "report": "" if report.sharing or what in d.reported else what, "help": help}]


def cards(d, view):
    """Only what works on this firmware and can be reached from where the stick is. What each tool is comes from its own file, see tools.py."""
    if not d.model:
        return [note(d.known())]
    state, there = d.state(), bool(d.network and d.network.state == "on" and not d.away)
    wrong, root, made = firmware.issues(d.version()), tools.one("root"), []
    fit = [tool for tool in tools.switched() if tool.fits(d.model, d.version())]
    shown = [tool for tool in fit if not tool.finished(state)]
    unsupported = "Patched" in wrong or "(after " in d.version() and not fit  # nothing is listed for it
    if unsupported:  # with telemetry on, its model and firmware went already
        made.append({"kind": "problem", "id": "firmware", "name": wrong.get("Patched", "Not supported yet"), "line": "", "colour": "amber",
                     "report": "" if report.sharing or "firmware" in d.reported else "firmware", "help": ""})
    if d.network and d.version().startswith("Unknown") and time.monotonic() - d.arrived < 60:  # its firmware is still coming
        made.append(note(WAITING))
    for tool in shown:
        made += switched(d, tool, there)
    nobody_knows = not fit and not wrong and not root.fits(d.model, d.version())  # root asks first on such a firmware
    running = d.doing.state(custom_os.ID) in (WORKING, ON)  # Vega OS is gone, or about to be
    rooting_works = not running and (root.fits(d.model, d.version()) or nobody_knows) and not wrong and (state["Developer Mode"][0] == "On" or bool(d.endpoint) or d.patches is not None)
    if rooting_works:
        made += show_root(d, root, view)
    booting_works = custom_os.TOOL.here and custom_os.TOOL.fits(d.model, d.version()) and d.patches is not None or bool(d.doing.state(custom_os.ID))
    if booting_works:
        made += show_custom_os(d, custom_os.TOOL, view)
    if d.network:  # every hotspot here answers the stick's internet checks
        made += [show_internet(d, tools.one("internet")), show_portal(d, tools.one(PORTAL), there)]
    if not (shown or rooting_works or booting_works or d.network or unsupported):  # its card says so
        made.append(note("None yet"))
    rest = [tool for tool in tools.switched() if tool not in fit]
    if rest:
        used = any(tool.id in d.configs["on"] or d.doing.state(tool.id) for tool in rest)
        made.append({"kind": "all", "text": "All tools", "open": used if view.all is None else view.all, "do": ["all"]})
        for tool in rest if made[-1]["open"] else ():
            made += switched(d, tool, there)
    return made


def switched(d, tool, there):
    """One that is a config: a switch, the same one as in Configs, or a button when it has something to send."""
    waiting = tool.stands(d) == WAITING
    if tool.post:
        control = button(tool.post["name"], there and not waiting, ["send", tool.id], main=True)
    else:
        control = {"kind": "switch", "on": tool.id in d.configs["on"], "enabled": bool(d.network), "do": ["turn", tool.id]}
    line = tool.says(d) if d.network or waiting else AWAY  # what waits for the stick also waits for its restart
    return [card(tool, GONE if d.away and not waiting else line, control, waiting=waiting), *failed(d, tool.id, tool.short, tool.failed)]


def missing(d):
    on = d.patches or {}
    return [p for p in rooting.PATCHES if not on.get(p.id)]


def chosen(d, view):
    """Which patches Install would put on."""
    return [p for p in missing(d) if not view.custom or p.id not in view.skip]


def show_root(d, root, view):
    on, free = d.patches or {}, not d.doing.which(WORKING)
    old = [p for p in rooting.PATCHES if on.get(p.id) not in (None, False, "current")]  # from an earlier OpenVega
    status = (WORKING if d.doing.state("job") else "Update available" if old else "Installed" if not missing(d) else "Partly installed" if d.patches is not None else
              "" if d.endpoint else system.PLUG[0] if d.network and d.network.kind == "Ethernet" else system.PLUG[1])  # an adapter or board takes the stick's only USB port
    ready = d.endpoint and free and (chosen(d, view) or d.patches is None)
    main = [button("Update", d.endpoint and free, ["update"], main=True)] if old else [button("Install", ready, ["install"], main=True)] if missing(d) else []
    made = [card(root, status, button("Custom", True, ["custom"], on=view.custom), *main, waiting=d.doing.state("job"))]
    if view.custom:
        made.append({"kind": "patches", "rows": [patch(d, p, on, view) for p in rooting.PATCHES]})
    for what, name in (("root", root.short), *((p.id, p.name) for p in rooting.PATCHES)):
        made += failed(d, what, name)
    if on.get("persistence") and not on.get("blocking") and free:
        made.append(note(OFFLINE, "ask"))
    return made


def patch(d, p, on, view):
    """One line of Custom. What is already on can come off."""
    busy, right = bool(d.doing.which(WORKING)), []
    if p is rooting.blocking:
        right.append({"kind": "choice", "items": list(LEVELS), "now": int(view.strict), "enabled": True, "do": ["strict"]})
    if d.doing.state(p.id) == WORKING:
        right.append({"kind": "words", "words": WORKING})
    elif on.get(p.id):
        right.append(button("Uninstall", d.endpoint and not busy, ["remove", p.id]))
    return {"name": p.name, "pick": None if on.get(p.id) else p.id not in view.skip, "enabled": not busy, "do": ["skip", p.id], "controls": right}


def show_custom_os(d, tool, view):
    """Pick one or your own file, then Start. While it runs there is only one thing to do, and that is on the stick."""
    now, own = tool.stands(d), isinstance(view.image, str)
    if now == ON:
        return [card(tool, tool.says(d))]
    pick = {"kind": "choice", "items": [image["name"] for image in custom_os.IMAGES] + ([Path(view.image).name] if own else []) + [FILE],
            "now": len(custom_os.IMAGES) if own else custom_os.IMAGES.index(view.image), "enabled": now != WORKING, "do": ["image"]}
    start = button("Start", now != WORKING and d.endpoint and not d.doing.which(WORKING), ["boot"], main=True)
    return [card(tool, tool.says(d) or tool.note, pick, start, waiting=now == WORKING), *failed(d, tool.id, tool.short, why=d.doing.why(tool.id))]


def show_internet(d, tool):
    """Whether its internet checks find internet here. While its captive portal is what they find, they find no internet."""
    online = answer(d) == "online"
    return card(tool, tool.note if online else "", {"kind": "pair", "items": [list(one) for one in ANSWERS], "now": "online" if online else "off", "do": ["answer"]})


def show_portal(d, tool, there):
    """Open it on the TV. OpenVega sees that it is open while its page asks for updates. Its user agent also gives the firmware and Chromium version,
    on every firmware, so this is the one to use when OpenVega doesn't know the stick's firmware."""
    now = tool.stands(d)
    found = f"{d.version().split(' (')[0]}, {d.browser}" if d.browser else ""
    return card(tool, GONE if d.away else tool.says(d) or found, button("Close" if now == ON else "Open", there and now != WAITING, ["portal", now != ON]), waiting=now == WAITING)


def to_report(d, what):
    """The report about this problem card."""
    if what == "firmware":
        return report.unsupported(d)
    names = {"root": tools.one("root").short, **{p.id: p.name for p in rooting.PATCHES}, **{tool.id: tool.short for tool in tools.every()}}
    return report.failure(d, what, names[what], d.doing.why(what))


def do(session, d, view, what, value=None, password=None):
    """What a control does. Says what it still needs from whoever is using it, or nothing: "password" (then call it again with one, "" for none) or
    "file" (then call it with ["image file"] and its path)."""
    name, *more = what
    if name == "turn":
        session.turn_config(session.config(more[0]), value, d)
    elif name == "send":
        session.send_tool(tools.one(more[0]))
    elif name == "answer":
        session.set_answer(d, value)
    elif name == "portal":
        session.open_portal(d, more[0])
    elif name == "custom":
        view.custom = not view.custom
    elif name == "all":
        view.all = value
    elif name == "strict":
        view.strict = bool(value)
    elif name == "skip":
        view.skip = view.skip - {more[0]} if value else view.skip | {more[0]}
    elif name == "install":
        put = chosen(d, view)
        if rooting.helper in put and password is None:  # it gives root over the network too. Without a password it only works over USB. It is never kept
            return "password"
        session.install_patches(put, view.strict, password or "")
    elif name == "update":
        session.update_patches()
    elif name == "remove":
        session.remove_patch(next(p for p in rooting.PATCHES if p.id == more[0]))
    elif name == "boot":
        session.start_system(d, view.image)
    elif name == "image":
        if value < len(custom_os.IMAGES):
            view.image = custom_os.IMAGES[value]
        elif value == len(custom_os.IMAGES) + isinstance(view.image, str):
            return "file"
    elif name == "image file":
        try:
            custom_os.openvega_boot.Image(value)
        except custom_os.Failed as why:
            session.problem("Custom OS not opened", str(why))
        else:
            view.image = value
    return None
