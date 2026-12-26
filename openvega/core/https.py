"""Understanding the requests a stick made: what each one is called, and what is in it."""
import csv
import datetime
import functools
import json
import re
from pathlib import Path

from openvega import DATA as ALL

DATA = ALL / "https"


@functools.lru_cache
def table(name):
    """requests.csv: what each request is called. fields.csv: the fields in each answer."""
    if not (DATA / name).exists():
        return []
    with (DATA / name).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---- understanding requests ----------------------------------------------------------------

def unpack(value):
    """Amazon puts JSON inside text inside JSON. Open it all up."""
    if isinstance(value, str) and value.strip()[:1] in ("{", "["):
        try:
            return unpack(json.loads(value))
        except ValueError:
            return value
    if isinstance(value, dict):
        return {k: unpack(v) for k, v in value.items()}
    return [unpack(v) for v in value] if isinstance(value, list) else value


def pretty(text):
    value = unpack(text)
    return value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False)


def request_id(x):
    """The id used in requests.csv: a config id, or the server plus its operation or path."""
    config = re.search(r'"appConfigId"\s*:\s*"[^"]*:([a-z0-9]+)"', x["ask"])
    if config:
        return config[1]
    known = [r["id"] for r in table("requests.csv")]
    full = [f"{x['host']} {x['op']}", f"{x['host']} {x['path']}"]
    fits = [k for k in known if k == x["host"] or k == full[0] or full[1].startswith(k)]
    return max(fits, key=len) if fits else full[0] if x["op"] else full[1]


def lookup(value, path):
    """Find what an answer holds at a field path such as vendors[].name or apps.<package>.hidden."""
    steps = [p for p in re.split(r"\(.*?\)|[./\[\]]+", path) if p and p not in ("resultVariables", "$")]

    def walk(node, left):
        if not left:
            return [node]
        if isinstance(node, list):
            return [hit for item in node for hit in walk(item, left[1:] if left[0].isdigit() else left)]
        if isinstance(node, dict):
            if left[0][0] in "<*":
                return [hit for item in node.values() for hit in walk(item, left[1:])]
            return walk(node[left[0]], left[1:]) if left[0] in node else []
        return []

    if not steps:
        return []
    inner = value.get("resultVariables") if isinstance(value, dict) else None
    return walk(inner, steps) or walk(value, steps)


def read_log(path):
    """Read an OpenVega responder log. It holds times without dates, so count back from the file's own date."""
    found, day, last = [], 0, ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                x = json.loads(line)
            except ValueError:
                continue
            clock = str(x.get("t", ""))[:8]
            if clock[:2] < last[:2] and clock:
                day += 1
            last = clock or last
            if x.get("kind") == "request":
                headers = {name.lower(): value for name, value in (x.get("headers") or {}).items()}
                op, model = headers.get("x-amz-target", "").rsplit(".", 1)[-1], re.search(r"\bAFT[A-Z]{2}\d{3}\b", headers.get("user-agent", ""))
                found.append((day, {"time": clock, "host": x.get("host") or "", "method": x.get("method") or "", "path": x.get("path") or "/",
                                    "op": op, "ask": x.get("body_text") or "", "status": x.get("status"), "answer": x.get("resp_body"), **({"model": model[0]} if model else {})}))
    end = datetime.date.fromtimestamp(Path(path).stat().st_mtime)
    for n, x in found:
        x["time"] = f"{end - datetime.timedelta(days=day - n)} {x['time']}"
    return [x for _, x in found]


def who_asked(exchanges):
    """The stick's own serial, version number and model, as it wrote them in its requests."""
    text = "\n".join(x["ask"].replace("\\", "") for x in exchanges)
    serial = re.search(r'"(?:deviceSerialNumber|dsn|DSN)"\s*:\s*"([^"]+)"', text)
    version = re.search(r'"(?:softwareVersion|fireosVersion)"\s*:\s*"(\d{12,13})"', text)
    return serial and serial[1], version and version[1], next((x["model"] for x in exchanges if x.get("model")), "")
