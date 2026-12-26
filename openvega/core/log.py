"""Everything that goes in and out of OpenVega, as it is: the programs it runs and every line they print, what it sends them, ADB, root, the ESP32-S3's messages, what the
stick asks and gets, and every error with where it happened. Nothing is reworded or left out, except passwords, and the network packets themselves.

What repeats every second is written once, and again when it changes. It is also in log.txt, beside the sticks. The one from last time is log-previous.txt."""
import os
import re
import threading
import time
import traceback
from collections import deque

LINES, MOST = deque(maxlen=20000), 6000  # MOST: characters of one line
RAW = "~ "  # what a program puts before a line that is only for the log, where others are an answer or an error
secrets, last, lock = set(), {}, threading.Lock()
count, file = 0, None


def keep(folder):
    """In a file too, from now on."""
    global file
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / "log.txt"
    if path.exists():
        path.replace(folder / "log-previous.txt")
    file = open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8", buffering=1)


def write(source, text):
    """From any thread."""
    global count
    now = time.time()
    stamp = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 1000):03}"
    with lock:
        for line in str(text).splitlines() or [""]:
            for word in secrets:
                line = line.replace(word, "****")
            if len(line) > MOST:
                line = f"{line[:MOST]} ... {len(line) - MOST} more characters"
            LINES.append(f"{stamp}  {source}  {line}")
            count += 1
            if file:
                file.write(LINES[-1] + "\n")


def changed(source, about, text):
    """Something that is said again and again: only when it is not what it was."""
    if last.get((source, about)) != text:
        last[source, about] = text
        write(source, text)


def error(source):
    """The error that is being handled now, all of it."""
    write(source, traceback.format_exc().rstrip())


def hide(password):
    if password:
        secrets.add(password)


def name(command):
    """What to call a program: "responder", "linux-network.sh", "esptool"."""
    words = [str(word) for word in command]
    script = next((word for word in words if re.search(r"\.(sh|py)$", word)), None)
    module = words[words.index("-m") + 1].split(".")[-1] if "-m" in words[:-1] else None
    return os.path.basename(script or module or words[0])


class Program:
    """One that OpenVega runs: both kinds of Child use this. Its own answers go on as they are, and so does its last error."""

    def __init__(self, command):
        self.name, self.errors = name(command), []
        write(self.name, "$ " + " ".join(str(word) for word in command))

    def said(self, line):
        if not line.startswith('{"frame"'):  # a network packet
            write(self.name, line)

    def failed(self, line):
        """A line of its errors. Returns nothing for one that is only for here."""
        only_here = line.startswith(RAW)
        write(self.name, line[len(RAW):] if only_here else line)
        if not only_here:
            self.errors.append(line)

    def told(self, data):
        text = data.decode("utf-8", "replace").rstrip("\n")
        if text.startswith("remote "):  # asked every 3 seconds
            changed(self.name, "remote", "< " + text)
        elif not text.startswith("frame "):
            write(self.name, "< " + text)

    def ended(self, code):
        write(self.name, f"ended, exit code {code}")
        return "\n".join(self.errors).strip()
