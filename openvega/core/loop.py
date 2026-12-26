"""When things happen. Everything in core runs on one thread, one thing after another, so nothing has to be locked.

Each version has its own loop: the window uses Qt's (desktop/loop.py), Android and the checks use Loop in here.
Work that takes long runs in a Worker beside it, and says how it goes with loop.soon()."""
import heapq
import itertools
import subprocess
import threading
import time

from openvega import HOME
from openvega.core import log

QUIET = {"creationflags": 0x08000000} if hasattr(subprocess, "CREATE_NO_WINDOW") else {}  # Windows: no black window for each program


class Signal:
    """Tells everyone who asked, in the order they asked."""

    def __init__(self):
        self.told = []

    def connect(self, do):
        self.told.append(do)

    def disconnect(self, do):
        self.told.remove(do)

    def emit(self, *what):
        for do in list(self.told):
            do(*what)


class Timer:
    def __init__(self, do, every=0):
        self.do, self.every, self.on = do, every, True

    def stop(self):
        self.on = False


class Child:
    """A program that runs beside OpenVega: its lines come in through heard, and ended is told once, with the child."""

    def __init__(self, loop, command, heard, ended, together=False):
        self.loop, self.heard, self.told_end, self.error, self.code, self.log = loop, heard, ended, "", None, log.Program(command)
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT if together else subprocess.PIPE,
                                            cwd=HOME.parent, **QUIET)  # there, "python -m openvega..." finds OpenVega
        except OSError as why:
            self.process, self.error, self.code = None, str(why), 1
            self.log.failed(str(why))
            loop.soon(lambda: ended(self))
            return
        threading.Thread(target=self.read, daemon=True).start()
        if not together:
            self.errors = threading.Thread(target=self.read_errors, daemon=True)
            self.errors.start()

    def read(self):
        for line in self.process.stdout:
            text = line.decode(errors="replace").rstrip("\r\n")
            self.log.said(text)
            self.loop.soon(lambda text=text: self.heard(text))
        self.code = self.process.wait()
        if hasattr(self, "errors"):
            self.errors.join(1)
        self.error = self.log.ended(self.code)
        self.loop.soon(lambda: self.told_end(self))

    def read_errors(self):
        for line in self.process.stderr:
            self.log.failed(line.decode(errors="replace").rstrip("\r\n"))

    def running(self):
        return self.process is not None and self.process.poll() is None

    def write(self, data):
        self.log.told(data)
        try:
            self.process.stdin.write(data)
            self.process.stdin.flush()
        except (OSError, ValueError):  # it just ended, or was told to
            pass

    def close(self, wait=4):
        """Ask it to end by closing its input, and wait for that."""
        if not self.running():
            return
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(wait)
        except subprocess.TimeoutExpired:
            pass

    def kill(self):
        if self.running():
            self.process.kill()


class Loop:
    """Without a window: a list of what to do and when, on a thread of its own."""

    def __init__(self):
        self.list, self.order, self.more, self.over = [], itertools.count(), threading.Condition(), False
        self.wrong = None  # told of an error nobody caught

    def soon(self, do):
        """As soon as what is going on now is done. May be called from any thread."""
        return self.later(0, do)

    def later(self, seconds, do, every=0):
        timer = Timer(do, every)
        with self.more:
            heapq.heappush(self.list, (time.monotonic() + seconds, next(self.order), timer))
            self.more.notify()
        return timer

    def every(self, seconds, do):
        return self.later(seconds, do, seconds)

    def run(self, command, heard, ended, together=False):
        """Run another program. together: its errors come in as lines too."""
        return Child(self, command, heard, ended, together)

    def go(self):
        """Do everything in its turn, until stop()."""
        while not self.over:
            with self.more:
                while not self.over and (not self.list or self.list[0][0] > time.monotonic()):
                    self.more.wait(max(0, self.list[0][0] - time.monotonic()) if self.list else None)
                if self.over:
                    return
                _, _, timer = heapq.heappop(self.list)
            if not timer.on:
                continue
            if timer.every:
                with self.more:
                    heapq.heappush(self.list, (time.monotonic() + timer.every, next(self.order), timer))
            try:
                timer.do()
            except Exception as error:
                if not self.wrong:
                    raise
                self.wrong(type(error), error, error.__traceback__)

    def start(self):
        threading.Thread(target=self.go, daemon=True, name="OpenVega").start()
        return self

    def ask(self, do, wait=10):
        """From another thread: do this in the loop, and give back what it says."""
        done, box = threading.Event(), []

        def now():
            try:
                box.append(do())
            finally:
                done.set()
        self.soon(now)
        done.wait(wait)
        return box[0] if box else None

    def stop(self):
        with self.more:
            self.over = True
            self.more.notify()


class Worker(threading.Thread):
    """Something that takes long, beside the loop. Its work() may only touch the rest through self.say()."""

    def __init__(self, loop, over=lambda: None):
        super().__init__(daemon=True)
        self.loop, self.over, self.stopping = loop, over, False

    def say(self, do, *what):
        self.loop.soon(lambda: do(*what))

    def run(self):
        try:
            self.work()
        finally:
            self.say(self.over)

    @staticmethod
    def pause(seconds):
        time.sleep(seconds)

    def stop(self):
        """Ask it to stop. It does at the next place where that does no harm."""
        self.stopping = True

    def wait(self, seconds):
        self.join(seconds) if self.ident else None
        return not self.is_alive()
