"""Pressing a stick's buttons through something that presses for us: the ESP32-S3, or this computer's own Bluetooth. One button or combo at a time."""
import csv

from openvega import DATA
from openvega.core.loop import Signal
from openvega.core.names import BLUETOOTH, CEC, USB

SHIFT, HOLD = 0xE1, 60  # hold: ms each button stays down
OK = 0x58  # the remote's own OK button. Over USB, SELECT is Enter, but combos want this one

# what a USB keyboard and remote send: (key, media button). A Bluetooth remote sends the same
CODES = {"UP": (0x52, 0), "DOWN": (0x51, 0), "LEFT": (0x50, 0), "RIGHT": (0x4F, 0), "SELECT": (0x28, 0), "BACK": (0, 0x224), "HOME": (0, 0x223), "MENU": (0, 0x40),
         "PLAYPAUSE": (0, 0xCD), "REWIND": (0, 0xB4), "FASTFORWARD": (0, 0xB3), "VOLUMEUP": (0, 0xE9), "VOLUMEDOWN": (0, 0xEA), "MUTE": (0, 0xE2),
         "ALEXA": (0, 0x221), "GUIDE": (0, 0x8D),
         "Enter": (0x28, 0), "Esc": (0x29, 0), "Backspace": (0x2A, 0), "Tab": (0x2B, 0), "Insert": (0x49, 0), "Delete": (0x4C, 0),
         "Line start": (0x4A, 0), "Line end": (0x4D, 0), "Page up": (0x4B, 0), "Page down": (0x4E, 0)}
CODES.update({name: (code, 0) for name, code in {
    **{f"F{n}": (0x39 if n < 13 else 0x5B) + n for n in range(1, 25)}, **{f"Num {n}": 0x58 + (n or 10) for n in range(10)},
    "Num /": 0x54, "Num *": 0x55, "Num −": 0x56, "Num +": 0x57, "Num Enter": 0x58, "Num .": 0x63, "Num =": 0x67, "Num ,": 0x85, "Num (": 0xB6, "Num )": 0xB7,
    "Num lock": 0x53, "Scroll lock": 0x47, "PrtSc": 0x46, "Pause": 0x48, "Ctrl": 0xE0, "Alt": 0xE2, "Win": 0xE3, "Right Ctrl": 0xE4, "Right Alt": 0xE6, "Right Win": 0xE7,
    "Ro": 0x87, "Kata/Hira": 0x88, "Yen": 0x89, "Henkan": 0x8A, "Muhenkan": 0x8B, "Hangul": 0x90, "Hanja": 0x91, "Katakana": 0x92, "Hiragana": 0x93, "Zenkaku": 0x94,
    "Again": 0x79, "Front": 0x77}.items()})
MEDIA = {
    "Pro button 1": 0x36, "Voice": 0xCF, "App switch": 0x1A2, "TV": 0x89, "TV 2": 0x97, "Channel +": 0x9C, "Channel −": 0x9D, "Last channel": 0x83, "DVR": 0x9A, "Captions": 0x61, "Info": 0x60,
    "Red": 0x69, "Green": 0x6A, "Yellow": 0x6C, "Blue": 0x6B, "Satellite": 0x98, "TV data": 0x18B, "Zoom": 0x232, "Zoom in": 0x22D, "Zoom out": 0x22E, "Screen shape": 0x6D, "Tuner": 0x93, "PC": 0x88,
    "Previous": 0xB6, "Next": 0xB5, "Stop": 0xB7, "Record": 0xB2, "Eject": 0xB8, "Slow": 0xF5, "Shuffle": 0xB9, "Restart": 0x31, "Audio": 0x1B7, "Video": 0x1B8, "Player": 0x193, "Bass boost": 0xE5,
    "CD": 0x91, "DVD": 0x8B, "Tape": 0x96, "VCR": 0x92, "VCR 2": 0xA0, "Sleep": 0x32, "Brightness −": 0x70, "Brightness +": 0x6F, "Backlight": 0x7C, "Backlight −": 0x7A, "Backlight +": 0x79, "Help": 0x95,
    "Browser": 0x196, "Forward": 0x225, "Refresh": 0x227, "Bookmarks": 0x182, "Mail": 0x18A, "Contacts": 0x18D, "Calendar": 0x18E, "Calculator": 0x192, "Camera": 0x65, "Call": 0x8C, "Chat": 0x199, "Finance": 0x191,
    "Copy": 0x21B, "Cut": 0x21C, "Paste": 0x21D, "Undo": 0x21A, "Redo": 0x279, "Find": 0x21F, "Open": 0x202, "Close": 0x203, "New": 0x201, "File": 0x194, "Edit": 0x23D,
    "Print": 0x208, "Properties": 0x209, "Exit": 0x204, "Cancel": 0x25F, "Go to": 0x222, "Keyboard": 0x1AE, "Memo": 0x90, "Next item": 0x1A3, "Previous item": 0x1A4}
CODES.update({name: (0, code) for name, code in MEDIA.items()})
PLAIN, SHIFTED = "abcdefghijklmnopqrstuvwxyz1234567890", "ABCDEFGHIJKLMNOPQRSTUVWXYZ!@#$%^&*()"
MARKS, SHIFTED_MARKS = " -=[]\\", " _+{}|"  # 0x2C to 0x31
MORE, SHIFTED_MORE = ";'`,./", ':"~<>?'     # 0x33 to 0x38
for start, plain, shifted in ((0x04, PLAIN, SHIFTED), (0x2C, MARKS, SHIFTED_MARKS), (0x33, MORE, SHIFTED_MORE)):
    for place, (one, other) in enumerate(zip(plain, shifted)):
        CODES[other] = (start + place, SHIFT)
        CODES[one] = (start + place, 0)
with (DATA / "combos.csv").open(newline="", encoding="utf-8") as f:
    COMBOS = {r["label"]: r for r in csv.DictReader(f)}  # buttons the stick wants held together, ms

APPS = {f"APP{n}": 0xA0 + n for n in range(1, 5)}  # only a Bluetooth remote has these

# what a TV sends over HDMI CEC. It has no Play/Pause, and can't hold two buttons
CEC_CODES = {"SELECT": 0x00, "UP": 0x01, "DOWN": 0x02, "LEFT": 0x03, "RIGHT": 0x04, "HOME": 0x09, "MENU": 0x0B, "BACK": 0x0D, "REWIND": 0x48, "FASTFORWARD": 0x49,
             "VOLUMEUP": 0x41, "VOLUMEDOWN": 0x42, "MUTE": 0x43, "GUIDE": 0x53, "Enter": 0x2B, "Esc": 0x0D, ".": 0x2A, "Page up": 0x37, "Page down": 0x38, "F5": 0x75,
             "Channel +": 0x30, "Channel −": 0x31, "Last channel": 0x32, "TV": 0x34, "Info": 0x35, "Help": 0x36, "Stop": 0x45, "Record": 0x47, "Eject": 0x4A, "Next": 0x4B, "Previous": 0x4C,
             "Blue": 0x71, "Red": 0x72, "Green": 0x73, "Yellow": 0x74, **{str(n): 0x20 + n for n in range(10)}}


class Presses:
    def __init__(self, loop):
        self.loop, self.done = loop, Signal()  # done: whether a button was pressed
        self.pressing, self.next, self.too_long = False, None, None  # next: the rest of a combo
        self.remotes, self.pairing = [], False  # remotes: the sticks that take buttons over Bluetooth now
        self.way, self.to = USB, ""  # to: the stick, over Bluetooth

    def say(self, text):
        """One line for what presses the buttons."""

    def can_send(self):
        """Whether it is there."""

    def pair(self, on):
        """Take a new stick over Bluetooth, for a minute. It ends by itself once one takes buttons."""
        self.say(f"PAIR {int(on)}")

    def forget(self, address):
        """That stick has to be paired again."""
        self.say(f"FORGET {address}")

    def press(self, key, way=USB, to=""):
        """Press a button, type a character, or hold a combo."""
        if self.pressing:
            return
        self.pressing, self.way, self.to = True, way, to
        if way == CEC:
            self.put(f"CEC {CEC_CODES[key]} {HOLD}", HOLD)
        elif key in APPS:
            self.put(f"BLE {to} 0 0 {APPS[key]} {HOLD}", HOLD)
        elif key in COMBOS:
            combo = COMBOS[key]
            both = [(OK, 0) if name == "SELECT" else CODES[name] for name in combo["hold"].split("+")]
            self.next = CODES[combo["then"]] if combo["then"] else None
            self.hold([code for code, _ in both if code], [media for _, media in both if media], ms=int(combo["ms"]))
        else:
            code, media = (OK, 0) if key == "SELECT" and way == BLUETOOTH else CODES[key]
            self.hold([code], [], True) if media == SHIFT else self.hold([code], [media])

    def hold(self, codes, media, shift=False, ms=HOLD):
        codes, media = ",".join(map(str, [SHIFT] * (shift and self.way == BLUETOOTH) + codes or [0])), ",".join(map(str, media or [0]))
        self.put(f"BLE {self.to} {codes} {media} 0 {ms}" if self.way == BLUETOOTH else f"KEY {codes} {media} {2 * shift} {ms}", ms)

    def put(self, line, ms):
        if not self.can_send():
            return self.finish(False)
        self.say(line)
        self.stop_waiting()
        self.too_long = self.loop.later(ms / 1000 + 4, lambda: self.finish(False))

    def stop_waiting(self):
        if self.too_long:
            self.too_long.stop()
            self.too_long = None

    def finish(self, ok):
        if not self.pressing:
            return
        self.stop_waiting()
        if ok and self.next:
            (code, media), self.next = self.next, None
            return self.loop.later(.15, lambda: self.hold([code], [media]))
        self.pressing, self.next = False, None
        self.done.emit(ok)
