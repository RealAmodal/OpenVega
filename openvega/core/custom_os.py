"""Custom OS (alpha): starts Android, Linux or your own image on a rooted stick, over USB. Nothing is installed on the stick.

custom_os/openvega_boot.py and devicetree.py do the work. They are the ones from the Custom OS repository, unchanged.
Which files there are, for which firmware and where they come from is in data/tools/custom-os.json. They are downloaded once and kept."""
import http.client

from openvega.core import log
from openvega.core import adb, tools, web
from openvega.core.loop import Signal, Worker
from openvega.custom_os import openvega_boot
from openvega.root import rooting
from openvega.system import here as system

ID = "custom-os"
TOOL = tools.one(ID)
IMAGES, LOADERS, FROM = TOOL.data["images"], TOOL.data["chainloaders"], TOOL.data["from"]
KEYS = {"UP": "up", "DOWN": "down", "LEFT": "left", "RIGHT": "right", "SELECT": "ok", "Enter": "ok", "BACK": "back", "Esc": "back", "HOME": "home", "MENU": "menu",
        "PLAYPAUSE": "playpause", "VOLUMEUP": "volup", "VOLUMEDOWN": "voldown", "MUTE": "mute"}  # what the remote on screen can press in it
Failed = openvega_boot.Failed


def loader(firmware):
    """The chainloader for this firmware. One belongs to a kernel, so it is for every firmware with that same kernel."""
    return next(one for one in LOADERS if firmware in one["firmware"])


class Stick(rooting.Stick):
    def root(self, script, timeout=60):
        """The stick's hardware description has its serial number and addresses in it, so that never goes in the log."""
        before = len(self.log)
        answer = super().root(script, timeout)
        if "/sys/firmware/fdt" in script:
            self.log[before + 1:] = ["          (left out)"]
        return answer


def right(path, about):
    return web.right(path, about["size"], about["sha256"])


def fetch(about, folder, far, stopped=lambda: False):
    """The file, from last time or downloaded now. far: told how much of it there is, from 0 to 1."""
    try:
        return web.download(FROM + about["file"], folder / about["file"], about["size"], about["sha256"], far, stopped)
    except (InterruptedError, web.Damaged) as why:
        raise Failed(str(why))
    except (OSError, http.client.HTTPException):  # every way a download goes wrong
        raise Failed(f"Could not download {about['name']}.")


class Boot(Worker):
    """Downloads what is missing, then starts it, beside the loop. said: what it is doing. part: how far that is, in percent.
    ended: the serial line of the running custom OS, or None and why not."""

    def __init__(self, loop, endpoint, firmware, image, folder, over=lambda: None):
        """image: one of IMAGES, or the path of your own."""
        super().__init__(loop, over)
        self.said, self.part, self.ended = Signal(), Signal(), Signal()
        self.stick, self.firmware, self.image, self.folder = Stick(adb.where(), endpoint), firmware, image, folder

    def far(self, part):
        self.say(self.part.emit, int(part * 100))

    def get(self, about):
        if not right(self.folder / about["file"], about):
            self.say(self.said.emit, f"Downloading {about['name']}")
        return fetch(about, self.folder, self.far, lambda: self.stopping)

    def work(self):
        allow = None
        try:
            chainloader = openvega_boot.Chainloader(self.get(loader(self.firmware)))
            image = openvega_boot.Image(self.get(self.image) if isinstance(self.image, dict) else self.image)
            if not self.stick.rooted():
                raise Failed("The Fire Stick needs root first.")
            allow = system.allow_line(image.about["usb"]["serial"])
            port = openvega_boot.boot(self.stick, chainloader, image, say=lambda words: (log.write("custom os", words), self.say(self.said.emit, words.split(". ")[0])), progress=self.far)  # the first sentence: the card says the rest
            port.keys = bool(image.about["usb"].get("keys"))
            self.say(self.ended.emit, port, "")
        except (Failed, rooting.Failed, OSError, KeyError, ValueError) as why:
            log.error("custom os")
            self.say(self.ended.emit, None, str(why))
        finally:
            if allow:
                allow.close()
