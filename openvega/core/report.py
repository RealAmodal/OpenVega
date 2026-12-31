"""Errors and failures, listed in Settings. They go to PostHog only when "Anonymous telemetry" is on in Settings,
or when someone clicks Report…, which shows the report first, exactly as it will be uploaded.

A report has what is needed to fix the problem: what failed and why, the steps before it, the stick's model, firmware and state,
how it is connected, and OpenVega's own error. Never its serial, its name, an address, a Wi-Fi password or a path on the PC.
Usage, when telemetry is on, is only which tool ran on which model and firmware and whether it worked.
Each start of OpenVega gets a new random id, so nobody can be followed from one day to the next."""
import json
import platform
import queue
import re
import secrets
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
from pathlib import Path

from openvega import HOME as APP, VERSION
from openvega.core import log
from openvega.core.firmware import MODELS
from openvega.system import here as system

TOKEN = "phc_ybMW6rfDoComiwAqwvqszNdQasMq4tpeKpNi6eXo3MrJ"  # public by design: it can only send, never read
URL = "https://eu.i.posthog.com/batch/"
LAUNCH = secrets.token_hex(8)
GATHER = 5  # seconds to gather a few before sending
ERRORS = []  # newest last: {"time", "kind", "where", "text"}
sharing = False  # Settings > General: Anonymous telemetry
waiting = queue.Queue()
listeners = []  # told of each error, from any thread

ISSUE = "https://github.com/RealAmodal/OpenVega/issues/new?"


def scrub(text, d=None):
    """No addresses, serials, names or paths, also in an error's own words. d: the stick it is about, whose serial and name go too."""
    for own, said in ((getattr(d, "serial", ""), "SERIAL"), (getattr(d, "name", ""), "NAME")):
        if own:
            text = text.replace(own, said)
    text = text.replace(str(APP), "openvega").replace(str(Path.home()), "~")
    text = re.sub(r"(?<!Chromium )\b(?:\d{1,3}\.){3}\d{1,3}\b", "IP", text)  # a Chromium version can look like one
    text = re.sub(r"\b[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}\b", "MAC", text)
    text = re.sub(r"\bfirestick-[0-9a-fA-F]{16}\b", "NAME", text)  # what a stick calls itself on a network, which is also what its files are called
    return re.sub(r"\bG[0-9A-Z]{15}\b", "SERIAL", text)


def frames(tb):
    """Only the lines in OpenVega's own files: the file, the function and the line number."""
    found = []
    for frame in traceback.extract_tb(tb):
        path = Path(frame.filename).resolve()
        if APP in path.parents:
            found.append({"platform": "python", "filename": str(path.relative_to(APP)), "function": frame.name, "lineno": frame.lineno, "in_app": True})
    return found


def error(kind, value, tb):
    """An error nobody caught. OpenVega keeps going."""
    where = frames(tb)
    place = f"{where[-1]['filename']}, {where[-1]['function']}" if where else "Python"
    entry = {"time": time.strftime("%Y-%m-%d %H:%M"), "kind": kind.__name__, "where": place, "line": f"{kind.__name__} in {place}",
             "text": scrub("".join(traceback.format_exception(kind, value, tb)))}
    ERRORS.append(entry)
    log.write("openvega", "".join(traceback.format_exception(kind, value, tb)).rstrip())
    sys.__stderr__.write("".join(traceback.format_exception(kind, value, tb)))
    if sharing:
        post(made("$exception", {"$exception_list": [{"type": kind.__name__, "value": scrub(str(value)), "mechanism": {"handled": False, "type": "generic"},
                                                      "stacktrace": {"type": "raw", "frames": where}}]}))
        deliver(crash(entry))
    for tell in list(listeners):
        try:
            tell()
        except RuntimeError:  # its window is gone
            listeners.remove(tell)


def catch():
    """Without this, an error inside a button's handler closes the window."""
    sys.excepthook = error
    threading.excepthook = lambda what: error(what.exc_type, what.exc_value, what.exc_traceback)


def made(event, properties):
    return {"event": event, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "properties": {
        "distinct_id": LAUNCH, "app_version": VERSION, "os": system.NAME, "$process_person_profile": False, "$geoip_disable": True, **properties}}


def post(item):
    waiting.put(item)
    if not Sender.started.is_set():
        Sender.started.set()
        Sender().start()


def send(event, **properties):
    """Usage: only while telemetry is on."""
    if sharing:
        post(made(event, properties))


def header():
    return f"OpenVega {VERSION} on {system.NAME} {platform.release()}, Python {platform.python_version()}"


def facts(d):
    """The stick, in the app's own words: its model and firmware, where it is in the sidebar, and its state as the right sidebar has it."""
    lines = [header(), f"Fire TV Stick {MODELS.get(d.model, d.model)} ({d.model}), firmware {d.version()}" + (f", {d.browser}" if d.browser else ""),
             f"Hotspot: {d.network.label()}" if d.network else "ADB only"]
    return lines + [f"{field}: {value[0]}" for field, value in d.state().items() if field != "Firmware" and ":" not in field]


def steps(d, count=15):
    """What happened to it just before, from its history."""
    return [f"  {e['time']}  {e['what']}" for e in d.events[-count:]]


def own_log(count=40):
    """Return the last lines of OpenVega's own log, for a failure that has no log of its own."""
    with log.lock:
        return [line[:300] for line in list(log.LINES)[-count:]]


def failure(d, what, name, why):
    """A part that failed on this stick: the stick, the reason, every step and command of the try with what came back, then its history."""
    text = "\n".join(facts(d) + ["", f"{name} failed: {why}", "", "Log:"] + (d.last_log or own_log()) + ["", "History:"] + steps(d))
    return {"title": f"{name} failed", "text": scrub(text, d), "props": {"kind": "failure", "tool": what, **stick(d)},
            "ask": "Upload an error report?", "about": "An error report was created for this problem. Uploading it can help get it fixed sooner."}


def unsupported(d):
    """A stick on a firmware OpenVega can't unlock yet, so it can be looked at."""
    text = "\n".join(facts(d) + ["", "Not supported yet", "", "History:"] + steps(d))
    return {"title": "Not supported yet", "text": scrub(text, d), "props": {"kind": "unsupported", **stick(d)},
            "ask": "Upload a report?", "about": "A report was created for this firmware. Uploading it can help get it supported sooner."}


def crash(entry):
    """OpenVega's own error."""
    return {"title": "Something went wrong", "text": header() + "\n\n" + entry["text"], "props": {"kind": "error", "type": entry["kind"], "where": entry["where"]},
            "ask": "Upload an error report?", "about": "An error report was created for this problem. Uploading it can help get it fixed sooner."}


def deliver(report):
    """Sent exactly as it was shown."""
    post(made("report", {**report["props"], "report": report["text"]}))


def with_answers(report, answers):
    """Prepend what the user entered in the report dialog to the report text. answers: [(label, text)]; empty ones are skipped."""
    lines = [f"{name}: {words}" for name, words in answers if words]
    return {**report, "text": "\n".join([*lines, *[""] * bool(lines), report["text"]])}


def issue(report, comment=""):
    """Return the URL of a pre-filled GitHub issue form. Nothing is submitted until the user does so on GitHub."""
    props = report["props"]
    return ISSUE + urllib.parse.urlencode({"template": "bug.yml", "title": report["title"], "version": VERSION, "os": system.NAME, "model": props.get("model", ""),
                                           "firmware": props.get("firmware", ""), "what": comment, "log": report["text"][-3000:]})


def failed(d, what, name, why):
    """Kept for Settings and Export log, and sent while telemetry is on."""
    report = failure(d, what, name, why)
    ERRORS.append({"time": time.strftime("%Y-%m-%d %H:%M"), "kind": report["title"], "where": f"{MODELS.get(d.model, d.model)}, {d.version().split(' (')[0]}",
                   "line": f"{report['title']} on a {MODELS.get(d.model, d.model)}, {d.version().split(' (')[0]}", "text": report["text"]})
    if sharing:
        deliver(report)
    return report


def stick(d):
    """What may be said about a stick: its model, its firmware and how it is connected. Nothing that tells which one it is."""
    adapter = "esp32-s3" if d.network and d.network.board else (d.network.kind.lower().replace("-", "") if d.network else "adb" if d.endpoint else "")
    return {"model": d.model or "", "firmware": d.version().split(" (")[0], "adapter": adapter}


def tool(d, name, result, step=""):
    """result: ok, failed or cancelled. step: which part, as a fixed name."""
    send("tool_run", tool=name, result=result, step=step, **stick(d))


class Sender(threading.Thread):
    """A few at a time, in the background. If it can't send, they are dropped and nobody is told."""
    started = threading.Event()

    def __init__(self):
        super().__init__(daemon=True)

    def run(self):
        while True:
            batch = [waiting.get()]
            time.sleep(GATHER)
            while len(batch) < 50 and not waiting.empty():
                batch.append(waiting.get_nowait())
            try:
                ask = urllib.request.Request(URL, data=json.dumps({"api_key": TOKEN, "batch": batch}).encode(), headers={"Content-Type": "application/json"})
                urllib.request.urlopen(ask, timeout=10).read()
            except Exception:
                pass
