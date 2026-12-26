"""The Fire TV remote on screen: where each button is on data/remote.png, in its pixels, and which one is under a finger or a mouse."""
import math

from openvega.core.names import BLUETOOTH, CEC, TURNSTILE, USB
from openvega.core.presses import APPS, CEC_CODES, CODES, COMBOS
from openvega.core.session import ACTIONS

WIDE, TOP, HIGH = 236, 54, 785  # of the picture, without its power button, which is above TOP
BUTTONS = {  # (what it is called, its shape, and where that is)
    "ALEXA": ("Alexa", "circle", 118, 90, 31),
    "UP": ("Up", "quarter", 90), "RIGHT": ("Right", "quarter", 0), "DOWN": ("Down", "quarter", 270), "LEFT": ("Left", "quarter", 180), "SELECT": ("Select", "circle", 119, 255, 66),
    "BACK": ("Back", "circle", 33, 417, 26), "HOME": ("Home", "circle", 118, 417, 26), "MENU": ("Menu", "circle", 201, 417, 26),
    "REWIND": ("Rewind", "circle", 33, 497, 26), "PLAYPAUSE": ("Play/Pause", "circle", 118, 497, 26), "FASTFORWARD": ("Fast forward", "circle", 201, 497, 26),
    "MUTE": ("Mute", "circle", 33, 579, 26), "VOLUMEUP": ("Volume +", "half", 1), "VOLUMEDOWN": ("Volume \u2212", "half", 0), "GUIDE": ("Live TV", "circle", 201, 579, 26),
    "APP1": ("App 1", "pill", 6, 714, 101, 40), "APP2": ("App 2", "pill", 126, 714, 102, 40), "APP3": ("App 3", "pill", 6, 779, 102, 42), "APP4": ("App 4", "pill", 126, 779, 102, 42)}
RING = 119, 256, 113, 68  # the four arrows are quarters of it: its middle, and how far out and in it goes
VOLUME = 90, 552, 56, 137, 28, 620  # one long button: x, y, wide, high, its round ends, and where it changes from up to down


def under(x, y):
    """The button at this place in the picture, or nothing."""
    for key, (_, shape, *at) in BUTTONS.items():
        if shape == "circle" and math.hypot(x - at[0], y - at[1]) <= at[2]:
            return key
        if shape == "pill" and at[0] <= x <= at[0] + at[2] and at[1] <= y <= at[1] + at[3]:
            return key
        if shape == "half" and VOLUME[0] <= x <= VOLUME[0] + VOLUME[2] and VOLUME[1] <= y <= VOLUME[1] + VOLUME[3] and (y < VOLUME[5]) == bool(at[0]):
            return key
    out = math.hypot(x - RING[0], y - RING[1])
    if RING[3] <= out <= RING[2]:
        angle = math.degrees(math.atan2(RING[1] - y, x - RING[0])) % 360
        return next(key for key, (_, shape, *at) in BUTTONS.items() if shape == "quarter" and (angle - at[0] + 45) % 360 < 90)
    return None


def can(way, key):
    """Whether this button works this way."""
    if way in (USB, BLUETOOTH):
        return key in CODES or key in COMBOS or way == BLUETOOTH and key in APPS
    return key in CEC_CODES if way == CEC else way == TURNSTILE and (key in ACTIONS or len(key) == 1)


def way_to_use(now, picked, there, ready):
    """The way in use stays while it works, and one you picked yourself also while it needs something. Otherwise the first that works. Bluetooth that isn't paired is only for who picks it."""
    return now if now in ready or now and now == picked and now in there else next(iter(ready or [way for way in there if way != BLUETOOTH]), "")
