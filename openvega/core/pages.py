"""What the other pages show, as plain data: connecting a stick, what is known about one, what happened to it, the tools, and parts of the Help page.
Like cards.py: written once, drawn by every version its own way."""
import datetime
import re
from functools import lru_cache

from openvega import DATA
from openvega.core import network, tools
from openvega.core.device import MODELS
from openvega.core.names import ADAPTER, BOARD, ETHERNET, PASSWORD, WIFI
from openvega.core.serial_number import breakdown
from openvega.core.tools import WAITING, WORKING
from openvega.root import rooting
from openvega.system import here as system

HELP = DATA / "help.md"


# parts of the Help page
@lru_cache(None)
def helps(part):
    """One part of the Help page for a card, so it is only written once: all of it, or up to the end of its numbered steps.
    [(sign, words)]: the sign is a number, a dot or nothing. **bold** stays in the words."""
    found = re.search(rf"^#+ {re.escape(part)}\n+(.*?)(?=^#|\Z)", HELP.read_text(encoding="utf-8"), re.M | re.S) if part else None
    if not found:
        return ()
    lines = [line for line in found[1].strip().splitlines() if line]
    last = max((n for n, line in enumerate(lines) if re.match(r"\d+\. ", line)), default=len(lines))  # what comes after the steps is only for the Help page
    return tuple(("\u2022", line[2:]) if line.startswith("- ") else tuple(line.split(" ", 1)) if re.match(r"\d+\. ", line) else ("", line) for line in lines[:last + 1])


def about(tool):
    """One tool, without a stick: what it is for, which firmware of each model it works on, and how."""
    lines = helps(tool.about) or (tuple(("", part.name) for part in rooting.PATCHES) if tool.id == "root" else ())
    first = lines[:1] if lines and tool.id != "root" and not lines[0][0] else ()
    return {"id": tool.id, "icon": tool.icon, "name": tool.name, "first": first, "rows": tool.works_on(), "rest": lines[len(first):]}


# one stick
def pretty_date(day):
    """Without a zero in front, which not every system can leave out by itself."""
    return f"{day.day} {day:%b %Y}"


def when(said):
    """An event's time: only the clock for today, with the day before that."""
    try:
        at = datetime.datetime.strptime(said, "%Y-%m-%d %H:%M")
    except ValueError:
        return said
    return f"{at:%H:%M}" if at.date() == datetime.date.today() else f"{at.day} {at:%b %H:%M}"


def recent(d, count):
    """Return the latest history entries, newest first. Older entries with an unsent report stay in the list, so the report can still be sent."""
    waiting = [e for e in d.events[:-count] if e.get("report")][-(count - 1):]
    return (waiting + d.events[-(count - len(waiting)):])[::-1]


def history(d, count):
    """[(when, what)], newest first."""
    return [(when(e["time"]), e["what"]) for e in recent(d, count)]


def facts(d):
    """What is known about it, and what its serial number says: [(name, value, how sure)] twice."""
    info = breakdown(d.serial)
    made = pretty_date(datetime.date.fromisoformat(info["made"])) if info else ""
    model = f"{MODELS[d.model]} ({d.model})" if d.model in MODELS else d.model
    return (("Model", model, "Confirmed"), ("Firmware", *d.state()["Firmware"])), (
        ("Made", made, "Assumed"), *((name, info.get(what), "Assumed") for name, what in (("Hardware ID", "hardware_id"), ("Factory / revision", "factory_revision"), ("Unit", "unit"))), ("IP address", d.ip, "Confirmed"))


# connecting one
def called(d):
    firmware = d.firmware()
    return MODELS.get(d.model, d.model) + (f", {firmware}" if firmware != "Unknown" else "")


def connect(networks, sticks, board, chosen):
    """The page behind New. sticks: the ones on a hotspot. chosen: the name of the adapter that was picked, if any.
    ways: [(adapter, words, whether it is the one)]. lines: [(words, a big line under them or "")]. button: (words, what to do). waiting: the last line, while nothing is there yet."""
    on = {n.adapter: n for n in networks if n.state != "off"}
    every = system.adapters()
    free = sorted((a for a in every if a["name"] in on or not a["internet"]), key=lambda a: a["kind"] != WIFI)
    free = free or [a for a in every if a["kind"] == WIFI]  # the hotspot can still use the Wi-Fi this PC's internet is on, which then goes off
    a = next((a for a in free if a["name"] == chosen), None) or next((a for a in free if a["name"] in on), None) or next(iter(free), None)
    n = a and next((n for n in networks if n.adapter == a["name"]), None)
    here = [d for d in sticks if n and d.network is n]
    wired = [x for x in free if x["kind"] == ETHERNET and x["name"] != ADAPTER]
    made = {"ways": [(x, ETHERNET if wired == [x] else network.port(x), x is a) for x in free], "adapter": a, "lines": [], "button": None, "sticks": here, "waiting": "",
            "look": False}  # look: the board has not been started, so see how it is
    if a and a["name"] == ADAPTER and not (n and n.state != "off"):
        made["look"], needs = True, board.state()
        if needs:
            made["lines"].append(({"allow": f"OpenVega needs permission to use the {BOARD}.", "wait": board.says() or WORKING,
                                   "install": f"The {BOARD} needs OpenVega's firmware. " + ("This replaces what is on it." if system.FLASH else "Install it with OpenVega on a computer.")}[needs], ""))
            if needs == "allow" or needs == "install" and system.FLASH:
                made["button"] = "Allow" if needs == "allow" else "Install firmware", "prepare"
            return made
    if not a:
        made["lines"].append((system.NOTHING if every else system.EMPTY, ""))
    elif not n or n.state == "off":
        if a["internet"]:
            made["lines"].append(("This PC's internet goes off while the hotspot is on.", ""))
        made["button"] = "Start hotspot", "start"
    elif n.state != "on":
        made["lines"].append((n.says(), ""))
    else:
        made["lines"] += [("On the Fire Stick, join", n.name), ("Password", PASSWORD)] if n.name else [(f"Connect the {BOARD}'s USB port to the Fire Stick with a powered OTG cable" if n.board else "Connect the Fire Stick with an Ethernet cable", "")]
        made["waiting"] = "" if here else WAITING
    return made


def every_tool():
    return [about(tool) for tool in tools.every() if tool.here]
