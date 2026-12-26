"""What takes a while on a stick, beside the loop: getting root and the patches, and commands for the root helper."""
import time

from openvega.core import log
from openvega.core import adb
from openvega.core.loop import Signal, Worker
from openvega.root import rooting


class Work(Worker):
    """Rooting. told: (what, how it goes, words). ended: what is on the stick now, or None, and what went wrong."""

    def __init__(self, loop, endpoint, job, over=lambda: None):
        super().__init__(loop, over)
        self.told, self.ended = Signal(), Signal()
        self.stick, self.job = rooting.Stick(adb.where(), endpoint), job

    def work(self):
        wrong = ""

        def told(what, how, words=""):  # each step goes in the log too
            self.stick.log.append(f"{time.strftime('%H:%M:%S')}  ---   {what} {how}" + (f": {words}" if words else ""))
            self.say(self.told.emit, what, how, words)
        try:
            self.job(self.stick, told)
        except (rooting.Failed, OSError) as why:
            log.error("openvega")
            wrong = str(why)
        try:
            now = {p.id: p.installed(self.stick) and rooting.version(self.stick, p) for p in rooting.PATCHES} if self.stick.rooted() else None  # which version of it, once it's there
        except (rooting.Failed, OSError) as why:
            now, wrong = None, wrong or str(why)
        self.say(self.ended.emit, (self.stick.helper, now) if now is not None else None, wrong)


class Ask(Worker):
    """One command for the root helper, which waits on the network or the cable. Like a terminal, it shows each line as it comes and waits as long as the command takes.
    heard: a line of output. said: how it ended, and whether the password was wrong."""

    def __init__(self, loop, way, command, over=lambda: None):
        super().__init__(loop, over)
        self.heard, self.said, self.way, self.command = Signal(), Signal(), way, command

    def work(self):
        try:
            code, _ = self.way.root(self.command, heard=lambda line: self.say(self.heard.emit, line))
            self.say(self.said.emit, f"exit {code}" if code else "", False)
        except rooting.Failed as why:
            self.say(self.said.emit, str(why), str(why) == "Wrong password.")

    def stop(self):
        super().stop()
        self.way.stop()
