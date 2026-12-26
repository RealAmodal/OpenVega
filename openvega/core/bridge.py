"""OpenVega for a front end that isn't Python: the Android app. It gets everything there is to show as one piece of JSON, each time something changed, and says what was
tapped with do(). What is in it and what it does comes from the same places as in the window: session.py, cards.py and pages.py."""
import json
import re

from openvega import DATA, VERSION
from openvega.core import adb_client, cards
from openvega.core import look as colours
from openvega.core import pages, remote, report, responder, tools, web
from openvega.core.names import BLUETOOTH
from openvega.core.presses import COMBOS
from openvega.core.device import pretty_key, saved
from openvega.core.inside import InsideNetwork
from openvega.core.loop import Loop
from openvega.core.names import ADAPTER, REPLUG, WIFI
from openvega.core.session import REFUSED, UNPAIRED, Session
from openvega.core.tools import WORKING
from openvega.system import here as system

PAGES = "new", "tools", "help", "status", "settings"
LINES = 4  # of history under the tools
COFFEE, BITCOIN = "https://buymeacoffee.com/amodal", "bc1qtq3d6jtja9sc5ayhmup5p0zhfd3alpgxj5np38"


def written(text):
    """Markdown as [(kind, words)]: 1 to 4 for a heading, a number or a dot for a line in a list, "" for the rest. **bold** and [links](https://...) stay in the words."""
    made, blank = [], True
    for line in re.sub(r"<(img|br)\b[^>]*> *", "", text).splitlines():  # pictures are only in the window
        heading, step = re.match(r"(#{1,4})#* (.*)", line), re.match(r"\s*(\d+\.|[-*]) (.*)", line)
        if heading:
            made.append((str(len(heading[1])), heading[2]))
        elif step:
            made.append(("\u2022" if step[1] in "-*" else step[1], step[2]))
        elif line.strip() and not line.startswith("!["):
            joined = made and made[-1][0] == "" and not blank
            made[-1:] = [("", made[-1][1] + " " + line.strip())] if joined else [*made[-1:], ("", line.strip())]
        blank = not line.strip()
    return made


class Phone(Session):
    def __init__(self, show, usb):
        """show: told the JSON, on a thread of its own. usb: what is plugged into the phone, see system/android.py."""
        self.told, self.usb = show, usb
        self.page, self.adapter, self.view, self.shown_problem, self.asking_for = "new", "", cards.View(), None, None
        self.need = self.report = self.lost = None  # need: what a control still waits for. report: the one that is shown
        self.texts = {"help": written(pages.HELP.read_text(encoding="utf-8")), "status": []}
        self.way, self.by_hand, self.pressing, self.queue, self.last, self.due = "", "", None, [], "", False
        self.loop = Loop()
        self.loop.wrong = report.error
        report.listeners.append(lambda: self.loop.soon(lambda: self.problem("Something went wrong", report="error")))

    def open(self, save=True):
        self.begin(self.loop, saved() if save else [], save)
        self.board.done.connect(self.pressed_there)
        adb_client.reach = responder.reach
        self.changed()
        self.watch()

    # what is shown
    def changed(self, *_):
        """Not at once: a lot can change together."""
        if not self.due:
            self.due = True
            self.loop.later(.04, self.tell)

    def tell(self):
        self.due = False
        text = json.dumps(self.all(), ensure_ascii=False)
        if text != self.last:
            self.last = text
            self.told(text)

    draw_networks = show_overview = show_configs = show_ways = show_https = changed

    def show_list(self, select=None):
        if select in self.devices:
            if select is not self.current:
                self.way, self.by_hand, self.need = "", "", None
            self.current, self.page, self.waiting = select, "stick", False
        elif self.current not in self.devices:
            self.current = None
            self.page = "new" if self.page == "stick" else self.page
        self.changed()

    def idle(self):
        return self.page == "new"

    def show_lost(self, d):
        self.lost = d
        self.changed()

    def problem(self, title, why="", report=None, more=""):
        self.shown_problem = {"name": title, "line": why, "report": report or "", "help": more} if title else None
        mine = self.shown_problem
        self.loop.later(30, lambda: self.shown_problem is mine and self.problem(""))
        self.changed()

    def confirm(self, question, yes, then):
        self.asking_for = {"text": question, "yes": yes, "then": then}
        self.changed()

    def make_network(self, adapter, gateway):
        return InsideNetwork(self.loop, adapter, gateway)

    def start_network(self, adapter):
        if adapter["name"] == ADAPTER and not self.board.known:  # the page says what it needs first
            return self.changed()
        for n in [n for n in self.networks if n.adapter != adapter["name"]]:  # a phone has one USB port
            n.stop()
        super().start_network(adapter)

    def allow_board(self, then):
        """Android asks in its own window."""
        self.usb.ask(str(self.board.port))

    def plugged_in(self):
        """Something was plugged in or pulled out, or you just allowed it."""
        self.look_at_adapters()
        self.board.look()
        self.changed()

    def on_joined(self, network, ip, mac, name=""):
        d = super().on_joined(network, ip, mac, name)
        adb_client.sticks[f"{ip}:5555"] = True  # looked at every few seconds. It answers once Developer Mode is on
        return d

    def drop(self, d, network):
        adb_client.sticks.pop(f"{d.ip}:5555", None)
        super().drop(d, network)

    # everything there is to show
    def all(self):
        d = self.current if self.page == "stick" else None
        return {"version": VERSION, "page": self.page, "groups": self.list(), "board": self.about_board(), "on": any(n.state != "off" for n in self.networks), "stick": self.stick(d) if d else None,
                "new": self.new() if self.page == "new" else None,
                "tools": pages.every_tool() if self.page == "tools" else None,
                "text": self.texts.get(self.page), "problem": self.shown_problem and {**self.shown_problem, "help": pages.helps(self.shown_problem["help"])},
                "question": self.asking_for and {k: self.asking_for[k] for k in ("text", "yes")},
                "lost": self.lost and {"name": self.lost.called(), "answers": ["Marked rebooted", "Marked unplugged"], "words": ["It rebooted", "I unplugged it"]},
                "need": self.need and self.need["need"], "report": self.report and {k: self.report[k] for k in ("ask", "about", "text")},
                "settings": {"show_firmware": self.settings["show_firmware"], "share": self.settings["share"], "errors": [[e["line"], e["time"]] for e in report.ERRORS[-30:][::-1]]},
                "links": {"coffee": COFFEE, "bitcoin": BITCOIN}}

    def list(self):
        made = []
        for who, sticks in self.groups():
            n, mine = who if isinstance(who, InsideNetwork) else None, who is self.board
            if n or sticks or mine:
                made.append({"id": n.adapter if n else ADAPTER if mine else who, "board": mine, "name": "" if mine else n.label() if n else who, "icon": ("wifi" if n.kind == WIFI else "ethernet") if n else "", "on": bool(n and n.state == "on"),
                             "line": n.says() if n else "", "restarts": [words for words, *_ in REPLUG] if n else [], "sticks": [
                                 {"id": id(d), "name": d.title(), "model": d.model, "online": online, "firmware": firmware, "open": d is self.current and self.page == "stick"}
                                 for d in sticks for online, firmware in [self.in_list(d)]]})
        return made

    def about_board(self):
        """The ESP32-S3: its name, what a stick has of it, the stick it hangs under, the ones you can say it is in, and its hotspot."""
        n = self.board_network()
        return {"name": self.board.label(), "mark": self.board.mark(), "ready": self.board.ready, "uses": self.uses(), "hanging": id(self.hanging()) if self.hanging() else 0,
                "could_be": [{"id": id(d), "name": d.called()} for d in self.could_be()], "id": n.adapter if n else "", "on": bool(n and n.state == "on"), "line": n.says() if n else "",
                "restarts": [words for words, *_ in REPLUG] if n else []}

    def stick(self, d):
        known, serial = pages.facts(d)
        there, ready, _ = self.ways(d)
        self.way = remote.way_to_use(self.way, self.by_hand, there, ready)
        return {"id": id(d), "name": d.name, "title": d.title(), "model": d.model, "facts": [list(x) for x in known if x[1]], "serial": [["Serial", d.serial, "Confirmed"], *(list(x) for x in serial if x[1])] if d.serial else [],
                "cards": [{**one, "help": pages.helps(one["help"])} if "help" in one else one for one in cards.cards(d, self.view)], "history": pages.history(d, LINES), "all_history": d.log(),
                "remote": {"ways": there, "way": self.way, "usable": bool(ready), "said": self.about_way(d, self.way), "pair": self.about_way(d, self.way) in UNPAIRED, "sending": self.pressing or "", "keys": [key for key in remote.BUTTONS if self.way in ready and remote.can(self.way, key)],
                           "combos": [{"name": name, "ask": COMBOS[name]["ask"]} for name in COMBOS if self.way in ready and remote.can(self.way, name)],
                           "bound": [pretty_key(key[4:]) for key, value in d.state().items() if key.startswith("key:") and value[0] != "Stock"]}}

    def new(self):
        page = pages.connect(self.networks, [d for d in self.devices if d.network], self.board, self.adapter)
        if page["look"]:
            self.loop.soon(self.board.look)
        return {"ways": [[a["name"], words, chosen] for a, words, chosen in page["ways"]], "lines": page["lines"], "button": page["button"], "waiting": page["waiting"],
                "sticks": [{"id": id(d), "model": d.model, "name": pages.called(d) if d.model else "Fire Stick", "line": "" if d.model else d.known()} for d in page["sticks"]]}

    # what was tapped
    def do(self, what, *more):
        """From any thread."""
        self.loop.soon(lambda: (getattr(self, "do_" + what)(*more), self.changed()))

    def do_page(self, name):
        if name in PAGES:
            self.page, self.current = name, None  # as in the window: no stick is open while another page is
            if name in ("help", "status"):
                if name == "status" and not self.texts["status"]:
                    self.texts["status"] = [("", WORKING)]
                web.fetch(self.loop, web.HELP_FILE if name == "help" else web.STATUS_FILE, lambda words: self.came(name, words))

    def came(self, name, words):
        """The newest Help or Project Status from GitHub, or nothing."""
        if words:
            self.texts[name] = written(words)
        elif name == "status":
            self.texts[name] = [("", f"Could not load from GitHub. [Open it on GitHub]({web.GITHUB + web.STATUS_FILE}).")]
        self.changed()

    def do_open(self, which):
        self.show_list(next((d for d in self.devices if id(d) == which), None))

    def do_plugged(self):
        self.plugged_in()

    def do_adapter(self, name):
        self.adapter = name

    def do_connect(self):
        """The button under New."""
        page = pages.connect(self.networks, [], self.board, self.adapter)
        if page["button"] and page["button"][1] == "prepare":
            self.prepare_board()
        elif page["button"]:
            self.start_network(page["adapter"])

    def do_inside(self, which):
        """You said which stick the ESP32-S3 is in."""
        d = next((d for d in self.devices if id(d) == which), None)
        if d:
            self.link(d)

    def do_restart(self, adapter, words):
        n = next((n for n in self.networks if n.adapter == adapter and n.state == "on"), None)
        if n:
            self.replug(n, *next(what for name, *what in REPLUG if name == words))

    def do_stop(self, adapter):
        for n in [n for n in self.networks if n.adapter == adapter]:
            n.stop()

    def do_control(self, what, value=None):
        """One of the controls on a card: see cards.py, do()."""
        d = self.current
        if d:
            need = cards.do(self, d, self.view, json.loads(what), None if value is None else json.loads(value))
            self.need = {"need": need, "what": json.loads(what)} if need else None

    def do_password(self, words):
        """The root helper's network password. "" is none, and None is that you changed your mind."""
        waiting, self.need = self.need, None
        if waiting and words is not None and self.current:
            cards.do(self, self.current, self.view, waiting["what"], None, words)

    def do_rename(self, name):
        if self.current:
            self.rename(self.current, name)

    def do_reset(self):
        if self.current:
            self.reset()

    def do_delete(self):
        if self.current:
            self.delete(self.current)

    def do_lost(self, what):
        self.answer(what or None)

    def do_answer(self, yes):
        """To a question."""
        asked, self.asking_for = self.asking_for, None
        if asked and yes:
            asked["then"]()

    def do_setting(self, name, value):
        self.change_setting(name, value)

    def do_hide_problem(self):
        self.problem("")

    def do_report(self, what):
        """Report... shows it first."""
        d = self.current
        self.report = {**(report.crash(report.ERRORS[-1]) if what == "error" else cards.to_report(d, what)), "what": what, "stick": d}

    def do_send_report(self, yes):
        made, self.report = self.report, None
        if made and yes:
            report.deliver(made)
            if made["stick"]:
                made["stick"].reported.add(made["what"])
            if made["what"] == "error":
                self.problem("")

    # the remote
    def do_look_for_ways(self):
        self.look_for_ways()

    def do_way(self, way):
        self.way = self.by_hand = way

    def do_pair(self):
        if self.current:
            self.pair()

    def do_press(self, key):
        """One after another: a stick takes one at a time."""
        self.queue.append(key)
        self.next_press()

    def do_combo(self, name):
        """Buttons held together. Some ask first."""
        ask = COMBOS[name]["ask"]
        self.confirm(ask, name, lambda: self.do_press(name)) if ask else self.do_press(name)

    def next_press(self):
        if self.pressing or not self.queue:
            return
        self.pressing = key = self.queue.pop(0)
        if key == "Reset" and self.current:
            self.reset_was_sent(self.current)
        sent = self.press(self.way, key)
        if sent is not None:
            self.pressed_there(sent)
        self.loop.later(12, lambda: self.pressing is key and self.pressed_there(False))

    def pressed(self, d, status):
        self.pressed_there(status == 200)
        if status in REFUSED:  # Turnstile has a key from before, so it doesn't take ours
            self.problem("Remote failed", more=next(tool.failed for tool in tools.switched() if tool.failed))

    def pressed_there(self, ok):
        self.pressing = None
        self.changed()
        self.next_press()


def look():
    """The colours, the icons and where the remote's buttons are: asked for once."""
    return json.dumps({"colours": {**colours.DARK, "green": colours.GREEN, "amber": colours.AMBER, "red": colours.RED, "yellow": colours.YELLOW}, "ways": colours.WAY, "icons": colours.ICONS, "solid": colours.SOLID, "chip": colours.CHIP,
                       "remote": {"wide": remote.WIDE, "top": remote.TOP, "high": remote.HIGH, "buttons": remote.BUTTONS, "ring": remote.RING, "volume": remote.VOLUME}, "data": str(DATA)})


def under(x, y):
    return remote.under(x, y) or ""


def start(show, usb, save=True):
    """The app has started. show: an object with show(JSON). usb: an object as in system/android.py."""
    if hasattr(system, "usb"):
        system.usb = usb
    report.catch()
    phone = Phone(lambda text: show.show(text), usb)
    phone.loop.start()
    phone.loop.ask(lambda: phone.open(save))
    return phone

