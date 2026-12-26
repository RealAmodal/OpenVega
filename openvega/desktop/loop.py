"""core's loop, on the window's own: everything happens on the window's thread."""
from PyQt5 import sip
from PyQt5.QtCore import QObject, QProcess, Qt, QTimer, pyqtSignal

from openvega import HOME
from openvega.core import log


class Child:
    """See core/loop.py."""

    def __init__(self, loop, command, heard, ended, together=False):
        self.process, self.rest, self.error, self.code, self.over, self.ended, self.all = QProcess(), "", "", None, False, ended, loop.programs
        self.log, self.wrong = log.Program(command), ""  # wrong: the end of its errors, until the line is whole
        self.all.add(self)  # until it has ended, or Python would throw it away
        if together:
            self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.heard = heard
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.readyReadStandardError.connect(self.read_errors)
        self.process.finished.connect(lambda code, *_: self.end(code))
        self.process.errorOccurred.connect(lambda what: what == QProcess.FailedToStart and self.end(1))
        self.process.setWorkingDirectory(str(HOME.parent))  # there, "python -m openvega..." finds OpenVega
        self.process.start(command[0], list(map(str, command[1:])))

    def read(self):
        self.rest += bytes(self.process.readAllStandardOutput()).decode(errors="replace")
        *whole, self.rest = self.rest.split("\n")  # a long line can arrive in pieces
        for line in whole:
            self.log.said(line.rstrip("\r"))
            self.heard(line.rstrip("\r"))

    def read_errors(self):
        self.wrong += bytes(self.process.readAllStandardError()).decode(errors="replace")
        *whole, self.wrong = self.wrong.split("\n")
        for line in whole:
            self.log.failed(line.rstrip("\r"))

    def end(self, code):
        if self.over or sip.isdeleted(self.process):  # OpenVega is closing
            return
        self.read()
        self.read_errors()
        if self.wrong:
            self.log.failed(self.wrong)
        if self.rest:
            self.log.said(self.rest)
            self.heard(self.rest)
        self.over, self.code = True, code
        self.error = self.log.ended(code) or (self.process.errorString() if code and self.process.error() == QProcess.FailedToStart else "")
        self.all.discard(self)
        self.ended(self)

    def running(self):
        return not self.over and self.process.state() != QProcess.NotRunning

    def write(self, data):
        if not self.over:
            self.log.told(data)
            self.process.write(data)

    def close(self, wait=4):
        if self.running():
            self.process.closeWriteChannel()
            self.process.waitForFinished(int(wait * 1000))

    def kill(self):
        if self.running():
            self.process.kill()
            self.process.waitForFinished(1000)


class Timer(QTimer):
    """One that is gone once it has done its work."""

    def __init__(self, loop, seconds, do, again):
        super().__init__(loop, interval=round(seconds * 1000), singleShot=not again)
        self.timeout.connect(do)
        if not again:
            self.timeout.connect(self.deleteLater)
        self.start()


class Loop(QObject):
    called = pyqtSignal(object)  # from any thread: Qt brings it to the window's

    def __init__(self, parent=None):
        super().__init__(parent)
        self.programs = set()
        self.called.connect(lambda do: do(), Qt.QueuedConnection)

    def soon(self, do):
        self.called.emit(do)

    def later(self, seconds, do):
        return Timer(self, seconds, do, False)

    def every(self, seconds, do):
        return Timer(self, seconds, do, True)

    def run(self, command, heard, ended, together=False):
        return Child(self, command, heard, ended, together)
