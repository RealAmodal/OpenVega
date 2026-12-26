"""Configs: what OpenVega answers a Fire Stick, sends to it and binds on it. Each one is a folder with a config.json and maybe pictures,
so anyone can make, change and share them. Used by the window and by the responder.

name       what it is called
fits       {model: [firmware, ...]} it was made for, each one firmware or a range such as "505N-536N". Left out: any
binds      [{"key": "MENU", "name": "Settings/Home", "opens": "orpheus://..."}]
arcus      {config id: the raw answer}
responses  [{"host": "*.example.com", "path": "/x*", "method": "GET", "status": 200, "headers": {}, "body": anything}]
home       the raw parts of the Home screen
tool       only on the ones that are also a tool on the stick's page: see tools.py
posts      [{"name": "...", "method": "POST", "url": "http://{stick}:8009/...", "headers": {}, "body": ""}], or "turnstile": "/v1/..." to send it through Turnstile
"""
import base64
import fnmatch
import hashlib
import io
import json
import re
import zipfile

from openvega import DATA
from openvega.core.firmware import number, within

DEFAULTS, FILE = DATA / "configs", "config.json"
BUILT_IN = {p.name for p in DEFAULTS.iterdir() if p.is_dir()}  # the ones that ship with OpenVega: only these may be named when sharing
HOME_HOST, PICTURE_HOST = "fxpsbs-na.amazon.com", "www.amazon.com"
HOME = "[reftype=mb/screen,refid=HOME_DEFAULT]"  # what the stick asks for when Home opens
KINDS = {"name": str, "tool": dict, "fits": dict, "binds": list, "arcus": dict, "responses": list, "home": list, "posts": list}
NEEDS = {"binds": ("key", "opens"), "responses": ("host",), "home": ("ref",), "posts": ("name",)}


def parse(text):
    """The config in this text. ValueError says what is wrong with it."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("It has to start with { and end with }")
    for key, kind in KINDS.items():
        if key in data and not isinstance(data[key], kind):
            raise ValueError(f'"{key}" has to be {({str: "text", dict: "{ }", list: "[ ]"})[kind]}')
    for key, needs in NEEDS.items():
        for n, one in enumerate(data.get(key, ()), 1):
            missing = [need for need in needs if not isinstance(one, dict) or not isinstance(one.get(need), str)]
            if missing:
                raise ValueError(f'"{key}" number {n} needs "{missing[0]}"')
    return data


def fits(data, model, firmware):
    """firmware: with its full version number, because the config can say a range, such as "505N-536N"."""
    return not data.get("fits") or any(within(firmware, span) for span in data["fits"].get(model, ()))


def answers(data):
    """Everything in it that the stick has to ask for."""
    return (["binds"] if data.get("binds") else []) + [f"arcus {key}" for key in data.get("arcus", ())] + [f"response {n}" for n in range(len(data.get("responses", ())))] + (
        ["home"] if data.get("home") else []) + (["turnstile"] if any("turnstile" in post for post in data.get("posts", ())) else [])


def touches(data):
    """What only one config at a time can do."""
    return {f"bind {bind['key']}" for bind in data.get("binds", ())} | {f"arcus {key}" for key in data.get("arcus", ())} | {
        f"response {r.get('method', '*')} {r['host']} {r.get('path', '*')}" for r in data.get("responses", ())} | ({"home"} if data.get("home") else set())


def for_firmware(value, firmware, own=()):
    """Some values are different on each firmware: {"15N": ..., "20N": ...}. Any other firmware gets the newest from before it, or else the oldest.
    own: the ones that are for this model, which come first."""
    if not isinstance(value, dict) or firmware in value:
        return value[firmware] if isinstance(value, dict) else value
    names, now = sorted((name for name in value if name in own), key=number) or sorted(value, key=number), number(firmware)
    return value[next((name for name in reversed(names) if now and number(name) <= now), names[0])]


# sharing
def pack(folder):
    """One file with the config and its pictures."""
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as whole:
        for path in sorted(folder.iterdir()):
            if path.name == FILE or path.suffix == ".png":
                whole.writestr(path.name, path.read_bytes())
    return made.getvalue()


def unpack(packed, folder):
    """Someone else made this file, so only a config that can be read and pictures come out of it."""
    try:
        with zipfile.ZipFile(io.BytesIO(packed)) as whole:
            files = [f for f in whole.infolist() if f.filename == FILE or re.fullmatch(r"[\w-]+\.png", f.filename)]
            if sum(f.file_size for f in files) > 50_000_000:
                raise ValueError("It is too big")
            found = {f.filename: whole.read(f) for f in files}
    except zipfile.BadZipFile:
        found = {FILE: packed}  # only the text
    if FILE not in found:
        raise ValueError("There is no config in it")
    parse(found[FILE].decode("utf-8"))
    folder.mkdir(parents=True, mode=0o700)
    for name, inside in found.items():
        (folder / name).write_bytes(inside)


# what the responder answers
def bound(opens, buttons, binds, newer):
    """Amazon's two button configs of 70N with these binds in them. newer: the stick keeps what it has until it sees a newer version."""
    opens, buttons = (json.loads(json.dumps(one)) for one in (opens, buttons))
    ours = {a["application"] for a in opens["application_configs"] if a["application"].startswith("lab_")}
    opens["application_configs"] = [a for a in opens["application_configs"] if a["application"] not in ours]
    for keys in (buttons["remoteWithSkuidDefaultKeyMap"], *(remote["keyMap"] for remote in buttons["remotesWithSkuids"])):
        keys[:] = [key for key in keys if key["tag"] not in ours] + [{"event": "KEY_" + bind["key"], "tag": "openvega_" + bind["key"].lower()} for bind in binds]
    for bind in binds:
        tag = "openvega_" + bind["key"].lower()
        opens["application_configs"].append({"application": tag, "intent_uri": bind["opens"], "metric_key": tag, "disable_ingress_flag": True})
    for one in (opens, buttons):
        one["version"] += newer
    return opens, buttons


def response(data, method, host, path):
    """Its answer to this request, and which one it is."""
    for n, r in enumerate(data.get("responses", ())):
        if fnmatch.fnmatch(host, r["host"]) and fnmatch.fnmatch(path, r.get("path", "*")) and r.get("method", method) == method:
            body = r.get("body", "")
            return n, r.get("status", 200), body.encode() if isinstance(body, str) else json.dumps(body).encode(), {"Content-Type": "application/json", **r.get("headers", {})}
    return None


def home_answer(raw, request):
    """${version} in it is different after every change, because the stick keeps what it has until it sees new names."""
    text = json.dumps(raw)
    have = {part["ref"]: part for part in json.loads(text.replace("${version}", hashlib.sha256(text.encode()).hexdigest()[:12].upper()))}
    asked = list(dict.fromkeys(re.findall(r"\[reftype=[^\]]+\]", request.decode("utf-8", "replace"))))
    found = [ref for ref in asked if ref in have]
    if not found:
        return b"{}"

    def packed(refs):
        return [{"ref": ref, "content": have[ref], "control": {"_t": "NoCachePolicy"}, "tags": ["openvega"]} for ref in refs]

    whole = {"requested": packed(found), "additional": packed(ref for ref in have if ref not in found and HOME in found)}  # Home comes with all that is on it
    return json.dumps({"response": {"blob": base64.b64encode(json.dumps(whole, separators=(",", ":")).encode()).decode()}}).encode()


def home_picture(folder, path):
    """NAME.png beside the config. The stick puts the size it wants before the .png."""
    asked = re.match(r"/openvega/home/[^/]+/([\w-]+)\.", path)
    file = folder / f"{asked[1]}.png" if asked else None
    return file.read_bytes() if file and file.exists() else None
