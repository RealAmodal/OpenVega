#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Answers a Fire Stick in place of the internet, and reports every request to OpenVega.

Based on Setup Bypass. Prints one JSON object per line. Stops when its input closes. The Android app runs it inside itself, with start()."""

from __future__ import annotations

import argparse
import base64
import fnmatch
import hashlib
import http.client
import json
import re
import signal
import socket
import socketserver
import ssl
import struct
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from openvega import HOME
from openvega.core import configs, ethernet, firmware, tools
from openvega.system import here as system

CORE = HOME / "responder/core"
ARCUS_HOST = "arcus-uswest.amazon.com"
MENU = "aizz6oj8", "amdytu4l"  # what the buttons of 70N open, and which button is which
OUTPUT, SAID = threading.Lock(), {}  # SAID: what raw_changed() said last
PORTS = {"dns": 1053, "ntp": 18123, "http": 18080, "https": 18445}  # linux-network.sh sends everything for the real ones here, so this needs no administrator
OWN = WIRE = None  # the network of our own, when the system has none for us, see ethernet.py, and what its frames go through
SNI_CERTS = {}  # hostname: (certificate, key), set by specialized responders


def write(line: str):
    """To OpenVega. Inside the Android app this is another function."""
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def tell(**fields):
    """One line to OpenVega."""
    with OUTPUT:
        write(json.dumps(fields))


def raw(text: str):
    """Only for OpenVega's log: as it is, on the way errors go. Inside the Android app this is another function."""
    with OUTPUT:
        sys.stderr.write("".join(f"~ {line}\n" for line in str(text).splitlines()))
        sys.stderr.flush()


def raw_changed(about, text: str):
    """The same, for what is tried or asked again and again."""
    if SAID.get(about) != text:
        SAID[about] = text
        raw(text)


def ask(connection, method: str, path: str, body=None, headers=None):
    """One request to the stick. Its answer, with what is in it."""
    to = f"{method} {connection.host}:{connection.port}{path}"
    raw(f"-> {to} {body or ''}".rstrip())
    connection.request(method, path, body, headers or {})
    answer = connection.getresponse()
    answer.body = answer.read()
    raw(f"<- {to}: {answer.status} {answer.reason} {dict(answer.getheaders())} {answer.body[:2000].decode('utf-8', 'replace')}")
    connection.close()
    return answer


def reach(peer: str, port: int, timeout: float):
    """A connection to a port on the stick."""
    return OWN.connect(peer, port, timeout) if OWN else socket.create_connection((peer, port), timeout)


def http_to(peer: str, port: int, timeout: float, tls: bool = False) -> http.client.HTTPConnection:
    """The same, to ask something over HTTP."""
    raw(f"connecting to {peer}:{port}")
    connection = http.client.HTTPConnection(peer, port, timeout=timeout)
    connection.sock = reach(peer, port, timeout)
    if tls:
        connection.sock = ssl._create_unverified_context().wrap_socket(connection.sock)
    return connection


def compact(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def client_attributes(body: bytes) -> dict:
    try:
        outer = json.loads(body)
        attributes = outer.get("clientAttributes", {})
        if isinstance(attributes, str):
            attributes = json.loads(attributes)
        return attributes if isinstance(attributes, dict) else {}
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, TypeError):
        return {}


def fingerprint(hello: bytes) -> str | None:
    """Which client on the stick is connecting (JA3). Several clients can share one domain."""
    def number(at):
        return int.from_bytes(hello[at:at + 2], "big")

    def join(values):
        return "-".join(str(value) for value in values if value & 0x0F0F != 0x0A0A or value >> 8 != value & 255)

    try:
        if hello[0] != 22 or hello[5] != 1:
            return None
        at = 44 + hello[43]
        ciphers = [number(i) for i in range(at + 2, at + 2 + number(at), 2)]
        at += 2 + number(at)
        at += 1 + hello[at]
        end = at + 2 + number(at)
        at += 2
        kinds, groups, points = [], [], []
        while at + 4 <= end:
            kind, size = number(at), number(at + 2)
            kinds.append(kind)
            if kind == 10:
                groups = [number(i) for i in range(at + 6, at + 4 + size, 2)]
            elif kind == 11:
                points = list(hello[at + 5:at + 4 + size])
            at += 4 + size
    except IndexError:
        return None
    text = f"{number(9)},{join(ciphers)},{join(kinds)},{join(groups)},{join(points)}"
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()


class State:
    UA = re.compile(r"\b(AFT[A-Z0-9]+)\s+user/(\d+)\b", re.I)
    BROWSER = re.compile(r"(?:Chrome|Chromium)/(\d+(?:\.\d+)+)", re.I)
    def __init__(self, data: dict, peer: str | None = None, quiet: bool = False):
        self.data = data
        self.mode = "captive"
        self.model = None
        self.build = None
        self.named = None
        self.peer = peer
        self.browser = None
        self.serial = None
        self.full_version = None
        self.device_type = None
        self.product = None
        self.locale = None
        self.arcus = set()
        self.on, self.newer = [], 0  # the configs that are on for this stick, and how often its binds changed
        self.answer = "captive"  # what OpenVega chose for its internet checks: captive (the portal opens), online, or off
        self.portal_open, self.portal_seen, self.close_portal = False, 0.0, False  # the portal page asks for /status every 0.75 s while it is open
        self.workflow = "detecting"
        self.told = threading.Event()  # OpenVega said what this stick gets
        self.lock = threading.Lock()
        self.output_lock = threading.Lock()
        self.logged = set()
        self.reported_identity = None
        self.quiet = quiet
        self.online_probe = threading.Event()  # set while the stick thinks it is online
        self.pressable = None
        self.turnstile_config_seen = threading.Event()
        self.launch_lock = threading.Lock()
        self.launch_active = False
        self.turnstile_armed = False
        self.turnstile_cache = "unknown"
        self.turnstile, self.api_key, self.turnstile_tag = self.load_turnstile()

    def begin_launch(self) -> bool:
        with self.launch_lock:
            if self.launch_active:
                return False
            self.launch_active = True
            return True

    def arm_turnstile(self):
        with self.lock:
            self.turnstile_armed = True
            self.turnstile_config_seen.clear()

    def is_turnstile_armed(self) -> bool:
        with self.lock:
            return self.turnstile_armed

    def end_launch(self):
        with self.launch_lock:
            self.launch_active = False

    def log(self, key, message: str, repeat: bool = False):
        if self.quiet:
            return
        with self.output_lock:
            if not repeat and key in self.logged:
                return
            self.logged.add(key)
            tell(peer=self.peer, log=message.strip())

    def observe(self, peer: str, user_agent: str | None = None,
                config_id: str | None = None, headers=None, attributes=None):
        with self.lock:
            self.peer = peer
            match = self.UA.search(user_agent or "")
            if match:
                identity = (match.group(1).upper(), match.group(2) + "N")
                if (self.model, self.build) not in ((None, None), identity):
                    self.arcus.clear()
                    self.turnstile_armed = False
                    self.turnstile_config_seen.clear()
                    self.turnstile_cache = "unknown"
                self.model, self.build = identity
            named = re.search(r"\bAFT[A-Z]{2}\d{3}\b", user_agent or "")
            if named:
                self.named = named[0]  # set-up sticks give only their model
            browser = self.BROWSER.search(user_agent or "")
            if browser:
                self.browser = "Chromium " + browser.group(1)
            if headers:
                for name in ("X-Amzn-Device-Serial", "X-Amz-Device-Serial",
                             "X-Device-Serial"):
                    if headers.get(name):
                        self.serial = headers.get(name)
                        break
            if attributes:
                def value(*names):
                    return next((str(attributes[name]) for name in names
                                 if attributes.get(name) not in (None, "")), None)
                self.serial = value("deviceSerialNumber", "DSN", "dsn") or self.serial
                self.full_version = value(
                    "fireosVersion", "softwareVersion", "firmwareVersion") or self.full_version
                self.device_type = value("deviceType", "deviceTypeId") or self.device_type
                self.product = value("product", "productName") or self.product
                explicit_locale = value("locale")
                country = (attributes.get("_localeCountry") or
                           attributes.get("_localeCountryCode"))
                language = attributes.get("_localeLanguage")
                if explicit_locale:
                    self.locale = explicit_locale
                elif country or language:
                    self.locale = "-".join(value for value in (language, country) if value)
            if config_id:
                self.arcus.add(config_id)
            identity = (self.model or self.named, self.build, self.browser, self.serial,
                        self.full_version, self.device_type, self.product, self.locale)
            new_identity = any(identity) and identity != self.reported_identity
            if new_identity:
                self.reported_identity = identity
        if new_identity:
            tell(peer=self.peer, stick={
                "model": self.model or self.named, "build": self.build, "serial": self.serial, "full_version": self.full_version,
                "browser": self.browser, "locale": self.locale, "actions": self.actions()})

    def firmware_label(self) -> str | None:
        if self.full_version:
            return f"{self.full_version} ({self.build})" if self.build else self.full_version
        return self.build

    def status(self) -> dict:
        with self.lock:
            return {
                "model": self.model,
                "model_name": f"Fire TV Stick {firmware.MODELS[self.model]}" if self.model in firmware.MODELS else self.model,
                "build": self.build,
                "firmware": self.firmware_label(),
                "browser": self.browser,
                "serial": self.serial,
                "device_type": self.device_type,
                "product": self.product,
                "locale": self.locale,
                "client_ip": self.peer,
                "actions": self.actions(),
                "support": self.support(),
                "mode": self.mode,
                "workflow": self.workflow,
                "menu_config_seen": {"aizz6oj8", "amdytu4l"} <= self.arcus,
                "turnstile_cache": self.turnstile_cache,
            }

    def use(self, on: list, newer: int, answer: str = "captive", model: str | None = None, build: str | None = None):
        """The configs that are on for this stick, and no other, the answer to its internet checks, and what OpenVega already knows about it.
        Captive and online can't both be on: the portal needs captive, Arcus (the 70N Menu button, Developer Mode) needs online."""
        self.on, self.newer, self.answer = on, newer, answer
        self.mode = "online" if answer == "online" or self.launch_active else "captive"
        self.model, self.build = self.model or model, self.build or build  # a new network or Ethernet identity starts it fresh, so it isn't asked again
        self.arcus -= set(MENU)
        self.pressable = None  # say it again: it may have joined again
        self.answers = ArcusData(self)
        self.told.set()

    def asked(self, *what: str):
        """The stick asked for these parts of its configs."""
        if what:
            tell(peer=self.peer, asked=list(what))

    def set_workflow(self, value: str):
        with self.lock:
            self.workflow = value
        tell(peer=self.peer, workflow=value)

    def note_rejected(self, client: str | None, error: ssl.SSLError, known: bool = False):
        """known: this client took our certificate before, so it is the stick that changed: 534N or newer no longer trusts it."""
        reason = re.sub(r"[^A-Z0-9]+", "_", str(error).upper())
        if any(value in reason for value in (
                "UNKNOWN_CA", "BAD_CERTIFICATE", "CERTIFICATE_UNKNOWN")):
            self.log(("rejected", client), f"One client on the stick rejected the certificate: {ARCUS_HOST} ({getattr(error, 'reason', None) or error}, client {client})")
            if known:
                tell(peer=self.peer, rejected=client)

    def works(self, tool) -> bool:
        """Whether this tool works on this stick. Set-up sticks give only their model at first, and some only a full version number."""
        return any(tool.fits(self.model or self.named, said) for said in (self.build, self.full_version) if said)

    def support(self) -> list[str]:
        """What the page on the TV says this firmware can do."""
        wrong, found = firmware.issues(self.full_version or self.build), [tool for tool in tools.switched() if self.works(tool)]
        developer = any(tool.until for tool in found)  # root needs Developer Mode first
        return [tool.short for tool in found] + (list(wrong.values()) if "USB bug" in wrong else [tools.one("root").short] * (developer and self.works(tools.one("root"))))

    def saw_portal(self):
        with self.lock:
            self.portal_seen, opened = time.monotonic(), not self.portal_open
            self.portal_open = True
        if opened:
            tell(peer=self.peer, portal="open")

    def by_menu(self) -> bool:
        """The remote's buttons do what a config says on this firmware, once the stick has downloaded it. On any other firmware too, once you switch that tool on."""
        return any(self.works(tool) or any(one["id"] == tool.id for one in self.on) for tool in tools.switched() if tool.data.get("binds"))

    def opener(self):
        """The tool that opens Settings on this firmware through Turnstile, and the path for it. Nothing if there is none."""
        found = ((tool, configs.for_firmware(tool.post.get("turnstile"), self.build)) for tool in tools.switched() if tool.post and self.works(tool))
        return next(((tool, path) for tool, path in found if path), None)

    def actions(self) -> list[str]:
        """What the page on the TV has a button for."""
        return ["setup"] if self.opener() else []

    def load_turnstile(self) -> tuple[dict, str, str]:
        settings = self.data["setup_bypass"]["turnstile_settings"]
        path = CORE / settings["response_source"]
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != settings["response_sha256"]:
            raise ValueError("Turnstile response hash mismatch")
        entry = json.loads(raw)["arcus"][settings["config_id"]]
        body = entry["body"]
        body["vendors"][0]["approved_endpoints"] += settings["remote"]["approved_endpoints"]
        return body, body["vendors"][0]["api_key"], settings["remote"]["entity_tag"]


def config_id(body: bytes) -> str | None:
    match = re.search(rb"appConfig:([a-z0-9_-]+)", body)
    return match.group(1).decode() if match else None


class ArcusData:
    def __init__(self, state: State):
        self.state = state
        source = state.data["setup_bypass"]["inputd_lighthouse"]["response_source"]
        vendor = json.loads((CORE / source).read_text(encoding="utf-8"))
        self.configs = {
            key.rsplit(":", 1)[-1]: value["body"]
            for key, value in vendor["arcus"].items()
            if key != "*" and value.get("mode") == "configuration"
        }
        self.configs["an10xxl8"] = state.turnstile
        self.tags = {"an10xxl8": state.turnstile_tag}
        self.menu = {key: self.configs.pop(key) for key in MENU}  # as they are without any binds
        self.given = {}  # config id: which of your configs it is from
        for one in state.on:
            for key, body in one["config"].get("arcus", {}).items():
                self.configs[key], self.given[key] = body, one["id"]

    def response(self, identifier: str | None, request: bytes) -> dict:
        if identifier in MENU and identifier not in self.configs and self.state.newer and self.state.by_menu():  # by now it is known which firmware this is
            binds = [bind for one in self.state.on for bind in one["config"].get("binds", ())]
            self.configs.update(zip(MENU, configs.bound(*self.menu.values(), binds, self.state.newer)))
        if identifier == "an10xxl8" and not self.state.is_turnstile_armed():
            return {"updatedConfigurationAvailable": False}
        if identifier not in self.configs:
            return {"updatedConfigurationAvailable": False}
        if identifier in MENU and set(MENU) <= self.state.arcus:
            self.state.asked(*(f"{one['id']} binds" for one in self.state.on if one["config"].get("binds")), "* binds")
        elif identifier in self.given:
            self.state.asked(f"{self.given[identifier]} arcus {identifier}")
        elif identifier == "an10xxl8":
            self.state.asked(*(f"{one['id']} turnstile" for one in self.state.on if "turnstile" in configs.answers(one["config"])))
        body = compact(self.configs[identifier])
        tag = self.tags.get(identifier, hashlib.sha256(body.encode()).hexdigest()[:32])
        if tag.encode() in request:
            if identifier == "an10xxl8":
                self.state.turnstile_config_seen.set()
                self.state.turnstile_cache = "proven"
            return {"updatedConfigurationAvailable": False, "entityTag": tag}
        if identifier == "an10xxl8":
            self.state.turnstile_config_seen.set()
            self.state.turnstile_cache = "proven"
        return {"updatedConfigurationAvailable": True, "entityTag": tag, "resultVariables": body}


def hardware(peer: str) -> str | None:
    """The hardware address this computer really sees behind an IP address."""
    return (OWN.hardware(peer) if OWN else system.hardware(peer)) or None


class Sticks:
    """Everything known about each stick on this network. One stick can hold several IP addresses."""

    def __init__(self, data: dict):
        self.data, self.known, self.lock = data, {}, threading.Lock()  # known: by IP and by hardware address

    def find(self, peer: str) -> State | None:
        return self.known.get(peer) or self.known.get(hardware(peer))

    def check_portals(self):
        """A portal page that stopped asking for 3 seconds is closed."""
        for state in set(self.known.values()):
            if state.portal_open and time.monotonic() - state.portal_seen > 3:
                state.portal_open = state.close_portal = False
                tell(peer=state.peer, portal="closed")

    def get(self, peer: str) -> State:
        with self.lock:
            state = self.find(peer)
            if state is None:
                state = State(self.data, peer)
                state.answers = ArcusData(state)
            self.known[peer] = self.known[hardware(peer) or peer] = state
            return state


class Handler(BaseHTTPRequestHandler):
    @property
    def state(self) -> State:
        return self.server.sticks.get(self.client_address[0])

    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def date_time_string(self, timestamp=None):
        return super().date_time_string(time.time() + NTP.ahead if timestamp is None else timestamp)

    def send_body(self, status: int, body: bytes = b"", content_type: str | None = None, headers=None):
        self.record(status, body)
        raw_changed((self.client_address[0], self.path.split("?")[0]) if self.path.startswith("/status") else object(),
                    f'{self.client_address[0]} {self.command} {self.headers.get("Host", "")}{self.path.split("?")[0] if self.path.startswith("/status") else self.path} {status} {len(body)} bytes, {self.headers.get("User-Agent", "")}')
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if body:
            self.wfile.write(body)
        self.close_connection = True

    def read_body(self) -> bytes:
        self.asked = self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1_048_576))
        return self.asked

    def wait_for_openvega(self):
        """A stick can ask within a few milliseconds of joining, before OpenVega has said what it gets. An answer that is only right a moment later could open its captive portal."""
        if not self.state.told.wait(1.5):
            self.state.told.set()  # there is no OpenVega to say so

    def from_configs(self, body: bytes) -> bool:
        """Answer with one of the configs that are on for this stick, if any of them is about this."""
        host, path, state = self.headers.get("Host", "").split(":", 1)[0], self.path.split("?", 1)[0], self.state
        for one in state.on:
            found = configs.response(one["config"], self.command, host, path)
            if found:
                n, status, answer, headers = found
                state.asked(f"{one['id']} response {n}")
                self.send_body(status, answer, None, headers)
                return True
            if one["config"].get("home") and host == configs.HOME_HOST:
                if configs.HOME.encode() in body:
                    state.asked(f"{one['id']} home")
                self.send_body(200, configs.home_answer(one["config"]["home"], body), "application/json")
                return True
            image = configs.home_picture(Path(one["folder"]), path) if host == configs.PICTURE_HOST else None
            if image:
                self.send_body(200, image, "image/png")
                return True
        return False

    def record(self, status: int, body: bytes):
        path = self.path.split("?", 1)[0]
        if path in ("/status", "/setup-bypass") or path.startswith("/action/"):
            return  # our own page
        tell(peer=self.client_address[0], exchange={
            "time": time.strftime("%Y-%m-%d %H:%M:%S"), "host": self.headers.get("Host", "").split(":", 1)[0],
            "method": self.command, "path": path, "op": self.headers.get("X-Amz-Target", "").rsplit(".", 1)[-1],
            "ask": self.asked.decode("utf-8", "replace"), "status": status, "answer": "" if body.startswith(b"\x89PNG") else body.decode("utf-8", "replace")})


class ArcusHandler(Handler):
    def handle_request(self):
        body = self.read_body()
        self.wait_for_openvega()
        if self.from_configs(body):
            return
        if self.headers.get("Host", "").split(":", 1)[0] != ARCUS_HOST:
            self.send_body(404)
            return
        identifier = config_id(body)
        self.state.observe(
            self.client_address[0], self.headers.get("User-Agent"), identifier,
            self.headers, client_attributes(body))
        encoded = compact(self.state.answers.response(identifier, body)).encode()
        self.send_body(200, encoded, "application/json")

    do_GET = do_POST = do_PUT = handle_request


PORTAL = r"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content='width=device-width,initial-scale=1'><title>Setup Bypass</title>
<style>
*{box-sizing:border-box}html,body{width:100%;min-height:100%;margin:0}body{background:#08121b;color:#f4f8fb;font-family:system-ui,sans-serif}main{min-height:100vh;padding:28px 48px;display:grid;grid-template-columns:minmax(300px,42%) 1fr;gap:46px;align-items:center}.stats{font-size:24px;line-height:1.65}.stats div{display:grid;grid-template-columns:130px 1fr;gap:12px}.stats b{color:#8fc8eb}.panel{text-align:center}h1{font-size:50px;margin:0 0 20px}p{font-size:26px;line-height:1.4;margin:0 0 26px;color:#cfdae2}.evidence{font-size:20px;color:#8fc8eb;margin-bottom:22px}button{min-width:330px;border:2px solid #4c9bc7;border-radius:14px;background:#123d55;color:white;padding:20px 28px;font:800 30px system-ui}button:focus{outline:6px solid white;outline-offset:5px;background:#1682b8}button:disabled{opacity:.55}@media(max-width:750px){main{grid-template-columns:1fr;gap:24px}.stats{font-size:20px}}
</style></head><body><main><section class=stats><div><b>Device:</b><span id=model></span></div><div><b>Firmware:</b><span id=firmware></span></div><div><b>Support:</b><span id=support></span></div><div><b>Device type:</b><span id=device_type></span></div><div><b>Product:</b><span id=product></span></div><div><b>Locale:</b><span id=locale></span></div><div><b>Browser:</b><span id=browser></span></div><div><b>Serial:</b><span id=serial></span></div></section><section class=panel><h1 id=title>Setup Bypass</h1><p id=message>Checking compatibility…</p><div class=evidence id=evidence></div><button id=open hidden>Open Settings</button></section></main>
<script>
const $=id=>document.getElementById(id),open=$('open');let busy=false;
function render(s){const pending='…';$('model').textContent=s.model_name||pending;$('firmware').textContent=s.firmware||pending;$('support').textContent=(s.support||[]).join('; ')||pending;$('device_type').textContent=s.device_type||pending;$('product').textContent=s.product||pending;$('locale').textContent=s.locale||pending;let b=s.browser||((navigator.userAgent.match(/(?:Chrome|Chromium)\/(\d+(?:\.\d+)+)/)||[])[1]||'');$('browser').textContent=b?(b.startsWith('Chromium')?b:'Chromium '+b):pending;$('serial').textContent=s.serial||pending;if(busy)return;$('title').textContent='Setup Bypass';$('evidence').textContent='';open.hidden=!s.actions.includes('setup');
 if(s.workflow==='opening_settings'){$('message').textContent='Sending Settings request…';open.hidden=true}
 else if(s.workflow==='turnstile_cache_mismatch'){$('message').textContent='Setup Bypass failed. See Help in OpenVega.';open.hidden=true}
 else if(s.workflow==='settings_launched'){$('message').textContent='Settings request accepted. If Settings did not open, try again.'}
 else if(s.workflow==='settings_launch_failed'){$('message').textContent='Settings request failed. Try again.'}
 else $('message').textContent='Select Open Settings.';
 if(!open.hidden&&document.activeElement===document.body)open.focus()}
async function refresh(){try{const s=await fetch('/status?x='+Date.now(),{cache:'no-store'}).then(r=>r.json());if(s.close)window.close();render(s)}catch(e){}setTimeout(refresh,750)}
open.onclick=async()=>{if(busy)return;busy=true;open.disabled=true;$('message').textContent='Sending Settings request…';try{const r=await fetch('/action/setup',{method:'POST',cache:'no-store'});if(!r.ok)throw Error();busy=false;open.disabled=false;refresh()}catch(e){busy=false;open.disabled=false;$('message').textContent='Settings request failed. Try again.'}}
refresh();
</script></body></html>"""


def open_settings(state: State) -> bool:
    """The button on the page on the TV: the same as the tool's button in OpenVega."""
    found = state.opener()
    return bool(found) and through_turnstile(state, found[0].id, 0, found[1])


def through_turnstile(state: State, name: str, n: int, path: str) -> bool:
    """Send a config's post through Turnstile. OpenVega is told that it is on its way, then what the stick answered, or 0."""
    if not state.begin_launch():
        return True
    state.arm_turnstile()
    state.set_workflow("opening_settings")
    tell(peer=state.peer, posting=[name, n])
    threading.Thread(target=launch_turnstile, args=(state, path, lambda status: tell(peer=state.peer, posted=[name, n, status])), daemon=True).start()
    return True


class HttpHandler(Handler):
    def handle_request(self):
        body = self.read_body()
        state = self.state
        state.observe(self.client_address[0], self.headers.get("User-Agent"), headers=self.headers)
        host = self.headers.get("Host", "").split(":", 1)[0]
        path = self.path.split("?", 1)[0]
        if path == "/status":  # the portal page, while it is open
            state.saw_portal()
            self.send_body(200, compact({**state.status(), **({"close": True} if state.close_portal else {})}).encode(), "application/json")
            return
        if path == "/setup-bypass":
            self.send_body(200, PORTAL.encode(), "text/html; charset=utf-8")
            return
        if path.startswith("/action/") and self.command == "POST":
            action = path.rsplit("/", 1)[-1]
            if action != "setup" or not open_settings(state):
                self.send_body(409)
                return
            self.send_body(200, b'{"ok":true}', "application/json")
            return
        self.wait_for_openvega()
        if self.from_configs(body):
            return
        rules = [] if state.answer == "off" else state.data["network"][state.mode]  # off: it finds no internet here, which is the truth
        for rule in rules:
            match = rule["match"]
            if match.get("host") and not fnmatch.fnmatch(host, match["host"]):
                continue
            if match.get("method") and self.command != match["method"]:
                continue
            if match.get("path") and path != match["path"]:
                continue
            if match.get("path_suffix") and not path.endswith(match["path_suffix"]):
                continue
            if match.get("query_contains") and match["query_contains"] not in self.path:
                continue
            headers = dict(rule.get("headers", {}))
            response = rule.get("body", "").replace("${client_ip}", self.client_address[0]).replace("${portal_html}", PORTAL)
            if "Location" in headers:
                headers["Location"] = headers["Location"].replace("${gateway_ip}", self.server.bind_ip)
            if path.endswith("/generate_204"):  # what the stick thinks from now on
                state.online_probe.set() if state.mode == "online" and rule["status"] == 204 else state.online_probe.clear()
            self.send_body(rule["status"], response.encode(), rule.get("content_type"), headers)
            return
        self.send_body(404)

    do_GET = handle_request
    do_POST = handle_request


def tcp_open(peer: str, port: int, timeout: float = .5) -> bool:
    try:
        with reach(peer, port, timeout):
            raw_changed((peer, port), f"connect {peer}:{port}: open")
            return True
    except OSError as why:
        raw_changed((peer, port), f"connect {peer}:{port}: {type(why).__name__}: {why}")
        return False


def reconnect_network(state: State):
    """The stick checks its connection again when its cable goes and comes back."""
    if OWN:
        WIRE.cable(False)
        time.sleep(1)
        WIRE.cable(True)
    else:
        tell(network="reconnect")  # OpenVega passes this on to what makes the hotspot
    time.sleep(1.5)


def send_shortcut(state: State, peer: str, path: str) -> int:
    status = 0
    for _ in range(6):
        connection = http_to(peer, 8080, 8, tls=True)
        status = ask(connection, "POST", path, headers={"x-api-key": state.api_key, "Content-Length": "0"}).status
        if status == 200 or status in (401, 403):
            break
        time.sleep(.5)
    return status


def go_online(state: State, end: float) -> bool:
    """Until the stick has found internet. While it starts it looks every few seconds. One that doesn't gets its cable pulled out and put back."""
    if not state.online_probe.wait(1.5) and is_here(state.peer):
        reconnect_network(state)
    return state.online_probe.wait(max(0, end - time.monotonic()))


def is_here(peer: str) -> bool:
    try:
        with reach(peer, 8009, .5):
            return True
    except ConnectionRefusedError:
        return True
    except OSError:
        return False


def wait_for(peer: str, ports: tuple, seconds: float):
    """Until one of these ports is open. It stops at once when the stick itself is gone."""
    end, gone = time.monotonic() + seconds, 0
    while not any(tcp_open(peer, port, .3) for port in ports):
        gone = 0 if is_here(peer) else gone + 1
        if gone > 2:
            raise ConnectionError(f"the stick was gone before port {ports[0]} was open")
        if time.monotonic() > end:
            raise TimeoutError(f"port {ports[0]} did not open")
        time.sleep(.1)


def start_turnstile(state: State, peer: str, seconds: float = 0):
    """DIAL is asked once. seconds: how long to wait for it, because it comes up some time after the stick itself."""
    if seconds:
        wait_for(peer, (8009, 8080), seconds)
    connection = http_to(peer, 8009, 6)
    dial_body = ask(connection, "GET", "/apps/FireTVRemote").body
    if b"<state>running</state>" not in dial_body and not tcp_open(peer, 8080):
        connection = http_to(peer, 8009, 8)
        status = ask(connection, "POST", "/apps/FireTVRemote", headers={"Content-Length": "0"}).status
        if status != 201:
            raise RuntimeError("DIAL launch failed")
        state.log("dial-launched", "DIAL launched", repeat=True)
    wait_for(peer, (8080,), 40)


def can_press(state: State, _):
    """Tell OpenVega when Turnstile is there to take button presses, and when it no longer is."""
    there = tcp_open(state.peer, 8080) or tcp_open(state.peer, 8009)
    if there != state.pressable:
        state.pressable = there
        tell(peer=state.peer, turnstile=there)


def press(state: State, what: str):
    """Press one button or type text, then tell OpenVega what the stick answered."""
    action, _, text = what.partition(" ")
    path, body = "/v1/FireTV?action=" + action, ""
    if action == "text":
        path, body = "/v1/FireTV/text", compact({"text": urllib.parse.unquote(text)})
    status = 0
    try:
        if not tcp_open(state.peer, 8080):
            state.arm_turnstile()
            start_turnstile(state, state.peer)
        connection = http_to(state.peer, 8080, 8, tls=True)
        status = ask(connection, "POST", path, body, {"x-api-key": state.api_key, "Content-Type": "application/json", "Content-Length": str(len(body.encode()))}).status
    except (OSError, http.client.HTTPException, RuntimeError):
        raw(traceback.format_exc())
    tell(peer=state.peer, pressed=status)


READY = 120  # seconds that a click stays good, so the stick can be restarted in between
JUMP = 7 * 24 * 3600  # Turnstile keeps a config for a day, by the stick's own clock, and only then asks for a new one


def until_restarted(peer: str, end: float):
    gone = 0
    while gone < 3 and time.monotonic() < end:
        gone = 0 if is_here(peer) else gone + 1
        time.sleep(.3)


def launch_turnstile(state: State, path: str, done):
    """The proven order: it finds internet, DIAL starts Turnstile once, Turnstile gets our config, then Settings opens. A stick that goes away in between
    gets the same again after its restart, because an HD with Developer Mode on loses its USB 17 seconds after each start. One that stays and doesn't do it isn't asked again.
    One that still has another key didn't ask for our config. With its clock ahead it does, but it only takes the time from us when it starts."""
    status, end, jumped = 0, time.monotonic() + READY, False
    state.mode = "online"
    while time.monotonic() < end:
        try:
            peer = state.peer
            if not tcp_open(peer, 8080):
                if not go_online(state, end):
                    break
                start_turnstile(state, peer, 40)
                state.turnstile_config_seen.wait(2)
            state.log("turnstile-started", "Turnstile started", repeat=True)
            status = send_shortcut(state, peer, path)
            if status not in (401, 403) or jumped:
                break
            jumped, end = True, time.monotonic() + READY
            NTP.ahead += JUMP
            tell(ahead=NTP.ahead)
            tell(peer=peer, restart=True)
            until_restarted(peer, end)
            state.online_probe.clear()
        except (OSError, http.client.HTTPException, RuntimeError):
            raw(traceback.format_exc())
            state.online_probe.clear()  # it has to find internet again
            if is_here(state.peer):
                break
    if status in (401, 403):
        state.turnstile_cache = "mismatch"
    state.set_workflow("settings_launched" if status == 200 else "turnstile_cache_mismatch" if status in (401, 403) else "settings_launch_failed")
    state.end_launch()
    done(status)


def post(state: State, which: str):
    """Send one of the posts of a config that is on, and tell OpenVega what the stick answered. Only ever to this stick."""
    name, _, n = which.partition(" ")
    one = next((one for one in state.on if one["id"] == name), None)
    what = one["config"]["posts"][int(n)] if one else {}
    own = one["config"].get("fits", {}).get(state.model or state.named, ()) if one else ()
    path, url = (configs.for_firmware(what.get(key), state.build, own) for key in ("turnstile", "url"))

    def done(status):
        tell(peer=state.peer, posted=[name, int(n), status])
    if path:
        return through_turnstile(state, name, int(n), path)
    status, to = 0, re.fullmatch(r"(https?)://\{stick\}(?::(\d+))?(/.*)?", url or "")
    if to:
        try:
            port = int(to[2] or (443 if to[1] == "https" else 80))
            connection = http_to(state.peer, port, 8, tls=to[1] == "https")
            body = what.get("body", "")
            status = ask(connection, what.get("method", "POST"), to[3] or "/", (body if isinstance(body, str) else json.dumps(body)).encode(), what.get("headers", {})).status
        except (OSError, http.client.HTTPException, ValueError):
            raw(traceback.format_exc())
    done(status)


class QuietErrors:
    def handle_error(self, _request, client_address):
        raw(f"{client_address[0]}: {traceback.format_exc()}")


class QuietHTTP(QuietErrors, ThreadingHTTPServer):
    pass


class ArcusHTTP(QuietHTTP):
    """HTTPS for every host, so OpenVega can show what else the stick asked for."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.accepting = set()  # clients known to take our certificate: from the data file, and every one seen taking it

    def finish_request(self, request, client_address):
        request.settimeout(15)
        hello = self.first_message(request)
        client = fingerprint(hello)
        if client in self.strict:  # it trusts only Amazon's own certificates, so it is never shown ours
            raw(f"{client_address[0]} TLS client {client}: trusts only Amazon, not answered")
            request.recv(len(hello))
            request.settimeout(8)
            request.recv(1)
            return
        with self.context.wrap_socket(request, server_side=True, do_handshake_on_connect=False) as secure:
            secure.host = None
            try:
                secure.do_handshake()
            except ssl.SSLError as error:
                raw(f"{client_address[0]} TLS {secure.host}: {error}")
                if secure.host == ARCUS_HOST:
                    self.sticks.get(client_address[0]).note_rejected(client, error, client in self.accepting)
                return
            if secure.host == ARCUS_HOST and client:
                self.accepting.add(client)  # seen taking it, on this or another stick
            self.RequestHandlerClass(secure, client_address, self)

    @staticmethod
    def first_message(request) -> bytes:
        """The client's opening message, left in place for the handshake."""
        size, end = 5, time.monotonic() + 5
        while time.monotonic() < end:
            data = request.recv(size, socket.MSG_PEEK)
            if len(data) == size > 5 or not data:
                return data
            if len(data) >= 5:
                size = 5 + int.from_bytes(data[3:5], "big")
            time.sleep(.005)
        return b""


def asked_name(query: bytes) -> str:
    pos, parts = 12, []
    while pos < len(query) and query[pos]:
        parts.append(query[pos + 1:pos + 1 + query[pos]].decode("latin-1"))
        pos += 1 + query[pos]
    return ".".join(parts)


def dns_reply(query: bytes, address: str) -> bytes:
    pos = 12
    while pos < len(query) and query[pos]:
        pos += 1 + query[pos]
    if pos + 5 > len(query):
        return b""
    question = query[12:pos + 5]
    qtype = int.from_bytes(query[pos + 1:pos + 3], "big")
    if qtype != 1:
        return query[:2] + struct.pack("!HHHHH", 0x8180, 1, 0, 0, 0) + question
    answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 30, 4) + socket.inet_aton(address)
    return query[:2] + struct.pack("!HHHHH", 0x8180, 1, 1, 0, 0) + question + answer


class ThreadedUDP(QuietErrors, socketserver.ThreadingMixIn, socketserver.UDPServer):
    allow_reuse_address = True; daemon_threads = True


class DNS(socketserver.BaseRequestHandler):
    def handle(self):
        packet, sock = self.request
        answer = dns_reply(packet, self.server.bind_ip)
        raw(f"{self.client_address[0]} DNS {asked_name(packet)} -> {self.server.bind_ip if answer[-4:] == socket.inet_aton(self.server.bind_ip) else 'no address'}")
        sock.sendto(answer, self.client_address)


class NTP(socketserver.BaseRequestHandler):
    ahead, told = 0, {}  # seconds added to the real time, and what each stick was last given

    @staticmethod
    def reply(packet: bytes, peer: str) -> bytes:
        if len(packet) < 48:
            return b""
        now = time.time() + NTP.ahead + 2208988800
        stamp = struct.pack("!II", int(now), int(now % 1 * (1 << 32)))
        reply = bytearray(48)
        reply[0], reply[1], reply[24:32] = 0x24, 1, packet[40:48]
        reply[16:24] = reply[32:40] = reply[40:48] = stamp
        if NTP.told.get(peer, 0) != NTP.ahead:
            NTP.told[peer] = NTP.ahead
            tell(peer=peer, clock=NTP.ahead, log=f"Clock set {NTP.ahead // 3600} hours ahead" if NTP.ahead else "Clock set to the real time")
        return bytes(reply)

    def handle(self):
        packet, sock = self.request
        reply = self.reply(packet, self.client_address[0])
        raw(f"{self.client_address[0]} NTP, answered with the time {NTP.ahead} s ahead" if reply else f"{self.client_address[0]} NTP, not a question: {packet.hex()}")
        if reply:
            sock.sendto(reply, self.client_address)


def serve(server, sticks=None, bind_ip=None):
    if sticks: server.sticks = sticks
    if bind_ip: server.bind_ip = bind_ip
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def way(peer: str, port: int):
    """For the rest of OpenVega, such as ADB: a port on this computer that leads to one on a stick of our own network."""
    door = socket.create_server(("127.0.0.1", 0))

    def pump(one, other):
        try:
            while data := one.recv(65536):
                other.sendall(data)
            other.shutdown(socket.SHUT_WR)
        except OSError:
            for end in (one, other):
                try:
                    end.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def through(inside):
        try:
            outside = OWN.connect(peer, port, 8)
        except OSError:
            return inside.close()
        outside.settimeout(None)
        back = threading.Thread(target=pump, args=(outside, inside), daemon=True)
        back.start()
        pump(inside, outside)
        back.join()
        inside.close()
        outside.close()

    def wait():
        while True:
            threading.Thread(target=through, args=(door.accept()[0],), daemon=True).start()
    threading.Thread(target=wait, daemon=True).start()
    tell(way=[peer, port, door.getsockname()[1]])


class Passed:
    """The frames of our own network when OpenVega passes them on, as for the ESP32-S3."""

    @staticmethod
    def write(frame: bytes):
        tell(frame=base64.b64encode(frame).decode())

    @staticmethod
    def cable(on: bool):
        tell(line="link " + ("on" if on else "off"))

    @staticmethod
    def address(wanted: str) -> str:
        """The hardware address sticks see. Some adapters only take their own."""
        return wanted


class Responder:
    """Everything that answers sticks on one network."""

    def __init__(self, cert, key, wire=None, ports=None):
        """wire: with a network of our own, what its frames go through: write(frame), cable(on) and address(wanted). What comes back goes to OWN.feed()."""
        global WIRE
        WIRE = wire
        self.cert, self.key, self.wire, self.ports = cert, key, wire, ports or PORTS
        self.data, self.servers, self.sticks = json.loads((CORE / "responses.json").read_text(encoding="utf-8")), [], None
        threading.Thread(target=lambda: [time.sleep(1) or self.sticks and self.sticks.check_portals() for _ in iter(int, 1)], daemon=True).start()

    def start(self, bind: str, mac: str = "", pause: float = 0):
        """pause: seconds without a cable first, long enough for a stick to see it go."""
        global OWN
        self.sticks = Sticks(self.data)
        listen = not self.wire
        https = self.open(lambda: ArcusHTTP((bind, self.ports["https"]), ArcusHandler, bind_and_activate=listen), 443)
        https.strict, https.accepting = self.data["strict_clients"], set(self.data.get("accepting_clients", {}))
        https.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        https.context.load_cert_chain(self.cert, self.key)
        sni_contexts = {}
        for hostname, (certificate, private_key) in SNI_CERTS.items():
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certificate, private_key)
            sni_contexts[hostname] = context

        def select_certificate(secure, name, _):
            secure.host = name
            if name in sni_contexts:
                secure.context = sni_contexts[name]

        https.context.sni_callback = select_certificate
        plain = self.open(lambda: QuietHTTP((bind, self.ports["http"]), HttpHandler, bind_and_activate=listen), 80)
        for server in (https, plain):
            server.sticks, server.bind_ip = self.sticks, bind
        if self.wire:
            self.relink(False, pause)
            NTP.told.clear()
            OWN = ethernet.Ethernet(bind, self.wire.address(mac or ethernet.ADDRESS), self.wire.write, {443: https.process_request, 80: plain.process_request},
                                    lambda asked: dns_reply(asked, bind), NTP.reply, lambda *said: tell(line=" ".join(said).strip())).start()
            self.relink(True)
        else:
            self.servers = [serve(https), serve(plain), serve(self.open(lambda: ThreadedUDP((bind, self.ports["dns"]), DNS), 53), bind_ip=bind),
                            serve(self.open(lambda: ThreadedUDP((bind, self.ports["ntp"]), NTP), 123))]
        tell(ready=True)

    @staticmethod
    def open(make, port: int):
        try:
            return make()
        except OSError as why:
            sys.exit(f"Port {port} could not be used: {why.strerror or why}")

    def relink(self, on: bool, pause: float = 0):
        self.wire.cable(on)
        time.sleep(pause)

    def stop(self):
        global OWN
        for server in self.servers:
            server.shutdown()
            server.server_close()
        if OWN:
            OWN.stop()
        self.servers, OWN = [], None

    def obey(self, line: str):
        """One command from OpenVega."""
        command, _, peer = line.strip().partition(" ")
        sticks = self.sticks
        if command == "frame":  # from the stick, for our own network
            if OWN:
                OWN.feed(base64.b64decode(peer))
        elif command == "replug":  # only on our own network. The others restart this whole program
            address, _, mac = peer.partition(" ")
            self.stop()
            self.start(address, mac.strip("-"), 3)
        elif command == "ahead":
            NTP.ahead = int(peer)
        elif command == "way":
            peer, _, port = peer.partition(" ")
            way(peer, int(port))
        elif command == "configs":
            peer, _, what = peer.partition(" ")
            state, what = sticks.get(peer), json.loads(what)
            state.use(what["on"], what["newer"], what.get("answer") or ("captive" if what.get("internet", True) else "off"), what.get("model"), what.get("build"))
        elif command == "close-portal" and sticks.find(peer):
            sticks.get(peer).close_portal = True  # the page closes itself at its next ask
        elif command in ("remote", "press", "post"):
            peer, _, what = peer.partition(" ")
            if sticks.find(peer):
                threading.Thread(target={"remote": can_press, "press": press, "post": post}[command], args=(sticks.get(peer), what), daemon=True).start()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind")
    parser.add_argument("--cert", type=Path)
    parser.add_argument("--key", type=Path)
    parser.add_argument("--ahead", type=int, default=0)
    parser.add_argument("--own", default="", help="use a network of our own: \"frames\" for one whose frames OpenVega passes on, or the name of an adapter")
    parser.add_argument("--mac", default="", help="its hardware address")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    NTP.ahead = args.ahead
    data = json.loads((CORE / "responses.json").read_text(encoding="utf-8"))
    if args.check:
        state = State(data, quiet=True)
        built_in = [{"id": path.parent.name, "folder": str(path.parent), "config": configs.parse(path.read_text(encoding="utf-8"))} for path in sorted(configs.DEFAULTS.glob("*/" + configs.FILE))]
        state.model, state.build = "AFTCA002", "70N"
        if any(ArcusData(state).response(key, b"{}")["updatedConfigurationAvailable"] for key in (*MENU, "albp25g6", "aaaju865")):
            raise SystemExit("Self-test failed: answers while every config is off")
        state.use(built_in, 1)
        arcus = state.answers
        if not all(arcus.response(key, b"{}")["updatedConfigurationAvailable"] for key in MENU):
            raise SystemExit("Self-test failed: missing response")
        if state.api_key != "0987654321" or state.turnstile_tag != "turnstile-v8-remote-1":
            raise SystemExit("Self-test failed: Turnstile identity")
        vendor = state.turnstile["vendors"][0]
        if vendor["name"] != "yactiles" or len(vendor["approved_endpoints"]) != 25:
            raise SystemExit("Self-test failed: Turnstile v8 policy")
        certificate_hash = hashlib.sha256(
            state.turnstile["defaultCertificate"].encode()).hexdigest()
        if certificate_hash != "97860ce3762378d8bbd6fab96b6c7730e1eae18aeb818a61d17e12b90edbbd7a":
            raise SystemExit("Self-test failed: Turnstile certificate")
        dns_query = b"\x00\x01" + b"\x00" * 10 + b"\x01x\x00\x00\x01\x00\x01"
        if len(dns_reply(dns_query, "127.0.0.1")) < 20:
            raise SystemExit("Self-test failed: DNS")
        if int.from_bytes(dns_reply(dns_query[:-4] + b"\x00\x1c\x00\x01", "127.0.0.1")[6:8], "big") != 0:
            raise SystemExit("Self-test failed: DNS AAAA")
        cases = [
            ("AFTCA002", "70N", None),
            ("AFTCR001", "15N", "com.amazon.vegatvsettings.settingsGrid?x=com.amazon.tv.turnstileui.main"),
            ("AFTCL001", "20N", "com.amazon.smplighthouse.launcher.main/home?nav=l_settings"),
        ]
        for model, build, target in cases:
            state.model, state.build = model, build
            found = state.opener()
            if (found and found[1]) != (target and "/v1/FireTV/shortcut/" + urllib.parse.quote(target, safe="")):
                raise SystemExit(f"Self-test failed: how Settings opens on {model}/{build}")
            if state.actions() != ["setup"] * bool(target):
                raise SystemExit(f"Self-test failed: actions for {model}/{build}")
        if arcus.response("albp25g6", b"{}").get("updatedConfigurationAvailable") is not True:
            raise SystemExit("Self-test failed: Developer Mode response")
        tag = arcus.response("albp25g6", b"{}")["entityTag"]
        if arcus.response("albp25g6", tag.encode()).get("updatedConfigurationAvailable") is not False:
            raise SystemExit("Self-test failed: Arcus entity-tag reuse")
        if len(data["network"]["captive"]) != 6 or len(data["network"]["online"]) != 6:
            raise SystemExit("Self-test failed: network replies")
        public_data = (compact(data)
                       + (CORE / "vendor/70n-inputd-known-working.json").read_text(encoding="utf-8")
                       + (CORE / "vendor/turnstile-proven-v8.json").read_text(encoding="utf-8"))
        if re.search(r"(?:/home/|/Users/|\bG07[A-Z0-9]{10,}|\bGT[A-Z0-9]{10,})", public_data):
            raise SystemExit("Self-test failed: private identity/path in core data")
        print("Setup Bypass self-test passed.")
        return 0
    if not args.bind or not args.cert or not args.key:
        parser.error("--bind, --cert and --key are required unless --check is used")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    wire = Passed if args.own == "frames" else system.Frames(args.own, lambda frame: OWN and OWN.feed(frame)) if args.own else None  # frames, or an adapter
    responder = Responder(args.cert, args.key, wire, system.ANSWER_ON)
    responder.start(args.bind, args.mac.strip("-"), 3 if wire and wire is not Passed else 0)
    for line in sys.stdin:
        responder.obey(line)
    responder.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
