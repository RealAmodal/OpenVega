"""Which firmware comes after which. The names don't say (534N came out after 536N), but every Fire Stick also reports a full version number,
and those only go up, on all models. So a range like 505N-536N is checked by comparing numbers, and nobody has to know the order."""
import csv
import re
from functools import lru_cache

from openvega import DATA

MODELS = {"AFTCA002": "4K Select", "AFTCL001": "HD", "AFTCR001": "4K 3rd Gen"}


def table(path):
    """The rows of one of the lists."""
    return list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))


@lru_cache(None)
def numbers():
    """The full version of every firmware in the lists, as a number."""
    return {r["firmware"]: int(r["full_version"]) for path in sorted(DATA.glob("AFT*/firmware.csv")) for r in table(path)}


def number(said):
    """said: "505N", or what a stick says about itself: "505N (1001010050520)" or only the number, or one that isn't listed yet: "550N (after 543N)"."""
    full = re.search(r"\d{9,}", said or "")
    after = re.search(r"\(after (\S+)\)", said or "")
    if full:
        return int(full[0])
    if after and after[1] in numbers():
        return numbers()[after[1]] + 1
    return numbers().get((said or " ").split(" ")[0])


def listed(model):
    """Every firmware in this model's list, oldest first."""
    path = DATA / model / "firmware.csv"
    return sorted((r["firmware"] for r in table(path)), key=number) if path.exists() else []


def chromium(version):
    return tuple(int(x) for x in re.findall(r"\d+", version or ""))


def place(model, build, browser):
    """A firmware that isn't listed yet, placed by the Chromium version of its captive portal: after the newest listed one with the same or an older one."""
    seen = chromium(browser)
    rows = [r for r in table(DATA / model / "firmware.csv") if r["chromium"]] if seen and (DATA / model / "firmware.csv").exists() else []
    older = [r for r in rows if chromium(r["chromium"]) <= seen]
    return f"{build} (after {max(older, key=lambda r: int(r['full_version']))['firmware']})" if older else build


def within(said, span):
    """span: "505N-536N", "534N-" for everything from there on, or one firmware."""
    first, dash, last = span.partition("-")
    now, start, end = number(said), number(first), number(last or first)
    return bool(now and start) and start <= now and (now <= end if last or not dash else True)


def issues(said):
    """What is wrong with this firmware, with a note on each. What does work is in each tool's own file."""
    return {r["what"]: r["note"] for r in table(DATA / "known_issues.csv") if within(said, r["firmware"])}


def patched():
    """What to call a stick that no longer takes our certificate: "534N or newer"."""
    return next(r["firmware"].strip("-") for r in table(DATA / "known_issues.csv") if r["what"] == "Patched") + " or newer"
