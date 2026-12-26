"""The configs a stick can use: OpenVega's own, then the ones made for that stick."""
import re

from openvega.core import configs


class One:
    """A config, from OpenVega's own or from this stick's."""

    def __init__(self, folder, own):
        self.folder, self.own, self.id = folder, own, ("my/" if own else "") + folder.name
        self.text, self.data, self.wrong = (folder / configs.FILE).read_text(encoding="utf-8"), {}, ""
        try:
            self.data = configs.parse(self.text)
        except ValueError as wrong:
            self.wrong = str(wrong)
        self.name = self.data.get("name") or folder.name


def every(own):
    """All configs: OpenVega's, then the ones in this stick's folder."""
    order = (configs.DEFAULTS / "order.txt").read_text(encoding="utf-8").split()
    ours = sorted((path.parent for path in configs.DEFAULTS.glob("*/" + configs.FILE)), key=lambda folder: (order.index(folder.name) if folder.name in order else 99, folder.name))
    mine = sorted(path.parent for path in own.glob("*/" + configs.FILE)) if own else []
    return [One(folder, False) for folder in ours] + [One(folder, True) for folder in mine]


def free(place, name):
    """A folder that is not there yet, called about the same."""
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "config"
    return next(place / (base + end) for end in ("", *(f"-{n}" for n in range(2, 999))) if not (place / (base + end)).exists())
