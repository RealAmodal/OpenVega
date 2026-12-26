"""Sticks over ADB. Looks every few seconds which ones there are, and only reads from them."""
import re
import subprocess
import traceback

from openvega.core import log
from openvega.core.loop import Worker
from openvega.system import here as system

IDENTIFY = r"""cat /etc/os-release /etc/platform-info; echo
echo "SERIAL=$(tr -d '\000\r\n ' </proc/idme/serial)"
for h in /run/devmode/openvega-roothelper /var/lib/developer/openvega-roothelper; do
[ -x $h ] && $h /usr/bin/id | grep -q 'uid=0' && echo "ROOT_HELPER=$h" && break; done"""


def where():
    """The adb program, or nothing where OpenVega does without it."""
    return system.program("adb") or "adb"


def adb(*args, timeout=15):
    try:
        if system.ADB:
            said, wrong = system.ADB(args, timeout)[1], b""
        else:
            done = subprocess.run([where(), *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, **system.QUIET)
            said, wrong = done.stdout, done.stderr
        said, wrong = said.decode("utf-8", "replace"), wrong.decode("utf-8", "replace")
        log.changed("adb", args, f"$ adb {' '.join(args)}\n{said}{wrong}".rstrip())
        return said
    except (OSError, subprocess.TimeoutExpired):
        log.changed("adb", args, traceback.format_exc().rstrip())
        return ""


class Watcher(Worker):
    """seen: told what a stick says about itself. lost: told the serial of one that is gone."""

    def __init__(self, loop, seen, lost):
        super().__init__(loop)
        self.seen, self.lost = seen, lost

    def work(self):
        known = {}
        while not self.stopping:
            online = [line.split()[0] for line in adb("devices").splitlines()[1:] if line.rstrip("\r").endswith("\tdevice")]
            for endpoint in set(known) - set(online):
                self.say(self.lost, known.pop(endpoint))
            for endpoint in online:
                if endpoint not in known and (info := self.identify(endpoint)):
                    known[endpoint] = info["SERIAL"]
                    self.say(self.seen, info)
            for _ in range(30):
                if not self.stopping:
                    self.pause(.1)

    @staticmethod
    def identify(endpoint):
        info = {k: v.strip("\"'") for k, v in re.findall(r"^([A-Z_]+)=(.*?)\s*$", adb("-s", endpoint, "shell", IDENTIFY), re.M)}
        if not info.get("PRODUCT_MODEL") or not info.get("VERSION_NUMBER"):
            return None  # not a Vega OS stick, or not ready yet
        info["SERIAL"] = info.get("SERIAL") or endpoint
        return {**info, "ENDPOINT": endpoint}
