"""The tools on a Fire Stick's page, and how anything that takes time is going.

Everything about a tool is in its own file, so a new tool or a new firmware needs no change here or in the window.
A tool that is also a config has it in the "tool" part of that config.json. The others are in data/tools.

name       what it is called
fits       {model: [firmware, ...]} it works on, as in configs.py. Left out: any
tool       icon      one of the icons in style.py
           short     what the History calls it, if that isn't the name up to its brackets
           default   true: it is on for every stick it works on, until it is switched off
           restart   the hotspot restart the stick needs before it asks again, called what the hotspot menu calls it
           use       what to do on the stick once it is on, in one short line. Anything longer belongs in Help
           hint      what may help while there is no answer, as short
           help      the title in data/help.md that is about it: its card opens to show that part
           about     the same, only for the page with every tool
           after     the tool that has to have worked first. One with this also needs a firmware without known issues
           failed    the title in data/help.md for when the stick has refused it: the problem card opens to show that part
           sets      {field: value} what is then known about the stick
           until     {field: value} it is finished, and goes, once this is known about the stick
           note      a line under it while it is on
           not on    the kinds of computer it can't work on, as in system/*.py: NAME
"""
import json
from functools import lru_cache

from openvega import DATA
from openvega.core import configs
from openvega.core import firmware
from openvega.system import here as system

FOLDER = DATA / "tools"
WAITING, WORKING = "Waiting for the Fire Stick\u2026", "Working\u2026"  # the only two: it is up to the stick, or to this computer
ON, NO_ANSWER, FAILED = "On", "No answer yet.", "Failed"


class Doing:
    """How things are going, each by its name. Every stick has one, and so has the ESP32-S3. What isn't in it isn't going on."""

    def __init__(self):
        self.all = {}

    def go(self, what, state, why=""):
        self.all[what] = state, why

    def end(self, *what):
        for one in what:
            self.all.pop(one, None)

    def state(self, what):
        return self.all.get(what, ("", ""))[0]

    def why(self, what):
        return self.all.get(what, ("", ""))[1]

    def which(self, state):
        """The first one that stands like this."""
        return next((what for what, (now, _) in self.all.items() if now == state), "")

    def left(self, but=()):
        """The stick is gone, so nothing is waiting for it any more. but: except these."""
        self.end(*[what for what, (state, _) in self.all.items() if state == ON or state == WAITING and what not in but])


class Tool:
    def __init__(self, id, data):
        self.id, self.data, self.name, about = id, data, data["name"], data["tool"]
        self.about, self.after = about.get("about", "") or about.get("help", ""), about.get("after", "")
        self.short, self.default = about.get("short") or self.name.split(" (")[0], about.get("default", False)
        self.icon, self.restart, self.use, self.note = about["icon"], about.get("restart", ""), about.get("use", ""), about.get("note", "")
        self.hint, self.help, self.failed, self.sets, self.until = about.get("hint", ""), about.get("help", ""), about.get("failed", ""), about.get("sets", {}), about.get("until", {})
        self.here = system.NAME not in about.get("not on", ())
        self.parts = [part for part in configs.answers(data) if part != "turnstile"]  # what the stick has to ask for. Turnstile asks for its own once it is used
        self.post = next(iter(data.get("posts", ())), None)  # something to send, instead of something to switch on

    def fits(self, model, version):
        return bool(version) and configs.fits(self.data, model, version)

    def works_on(self):
        """[(model, firmwares)]: every listed firmware it works on, with three or more in a row as "505-536N". Empty for a tool that works on all of them."""
        rows = []
        for model in firmware.MODELS if self.data.get("fits") else ():
            runs = [[]]
            for name in firmware.listed(model):
                works = self.fits(model, name) and (not self.after or one(self.after).fits(model, name) and not firmware.issues(name))
                runs[-1].append(name) if works else runs.append([])
            found = [text for run in runs for text in ([f"{run[0].rstrip('N')}-{run[-1]}"] if len(run) > 2 else run)]
            if found:
                rows.append((firmware.MODELS[model], ", ".join(found)))
        return rows

    def finished(self, state):
        return bool(self.until) and all(state[field][0] == value for field, value in self.until.items())

    def stands(self, d):
        """How it is going on this stick: nothing, waiting, on, no answer or failed."""
        going, asked = d.doing.state(self.id), d.configs["asked"].get(self.id, {})
        if going or self.post or self.id not in d.configs["on"]:
            return going
        return ON if not self.restart or all(part in asked for part in self.parts) else NO_ANSWER

    def says(self, d):
        """The line under its name."""
        now = self.stands(d)
        why = d.doing.why(self.id)
        return self.use if now == ON else f"{now} {self.hint}".strip() if now == NO_ANSWER else f"{now} {why}".strip() if now == WORKING else why or now if now == WAITING else ""


@lru_cache(None)
def every():
    """The configs that are tools, in their order, then the ones that are something else."""
    order = (configs.DEFAULTS / "order.txt").read_text(encoding="utf-8").split()
    ours = {path.parent.name: configs.parse(path.read_text(encoding="utf-8")) for path in configs.DEFAULTS.glob("*/" + configs.FILE)}
    last = (FOLDER / "order.txt").read_text(encoding="utf-8").split()
    others = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in FOLDER.glob("*.json")}
    return [Tool(id, ours[id]) for id in sorted(ours, key=lambda id: order.index(id) if id in order else 99) if "tool" in ours[id]] + [Tool(id, others[id]) for id in sorted(others, key=lambda id: last.index(id) if id in last else 99)]


def one(id):
    """The tool with this id, or None."""
    return next((tool for tool in every() if tool.id == id), None)


def switched():
    """The ones that are configs: the stick asks for them, or they are sent to it."""
    return [tool for tool in every() if tool.id in configs.BUILT_IN]
