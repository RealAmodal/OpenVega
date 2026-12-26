"""The HTTPS page: every request a stick made, in order, with what it sent and what it was answered."""
import datetime
import html
import json

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFontDatabase
from PyQt5.QtWidgets import QCheckBox, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSplitter, QStackedWidget, QVBoxLayout, QWidget

from openvega.core.https import lookup, pretty, request_id, table, unpack
from openvega.desktop.widgets import Choice, Table, column, label, row

# ---- the page ------------------------------------------------------------------------------

class HttpsPage(QWidget):
    """Every request in order, newest first. Group similar puts the same kind of request on one line."""

    def __init__(self):
        super().__init__()
        self.exchanges, self.ids, self.seen, self.now, self.stick, self.filling = [], [], {}, None, None, False
        self.search = QLineEdit(placeholderText="Filter requests", clearButtonEnabled=True)
        self.group = QPushButton("Group similar", checkable=True)
        self.all = QCheckBox("Show all known")
        self.count = label(look="soft")
        self.list = Table(["Endpoint", "Purpose", "Status", "Time", "Key"])
        self.list.setColumnHidden(4, True)
        self.list.stretch(1)
        self.ages = QTimer(self, interval=30000, timeout=lambda: self.isVisible() and self.show_list())  # "53h" goes on counting
        self.about = QLabel(wordWrap=True, textInteractionFlags=Qt.TextSelectableByMouse)
        self.when = Choice()
        self.ask, self.answer = QPlainTextEdit(readOnly=True), QPlainTextEdit(readOnly=True)
        for box in (self.ask, self.answer):
            box.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.fields = Table(["Field", "We sent"])
        self.fields.stretch(1)
        self.show_fields_too = QPushButton(checkable=True)  # the answer, or the fields in it
        self.sent = QStackedWidget()
        self.sent.addWidget(self.answer)
        self.sent.addWidget(self.fields)
        sides = QSplitter(childrenCollapsible=False)  # what the stick sent, and what it got back, side by side
        sides.addWidget(column(label("Request", "section"), self.ask, margin=0))
        sides.addWidget(column(row(label("Response", "section"), None, self.show_fields_too), self.sent, margin=0))
        split = QSplitter(Qt.Vertical, childrenCollapsible=False)
        split.addWidget(column(row(self.search, self.group, self.all, None, self.count), self.list, margin=0))
        top = row(self.about, self.when)
        top.setStretch(0, 1)
        split.addWidget(column(top, sides, margin=0))
        split.setSizes([320, 280])
        layout = QVBoxLayout(self)
        layout.addWidget(split)

        self.search.textChanged.connect(self.list.view.setFilterFixedString)
        self.search.textChanged.connect(lambda: self.show_count())
        for button in (self.group, self.all):
            button.toggled.connect(lambda: self.show_list())
        self.show_fields_too.toggled.connect(lambda: self.show_fields())
        self.when.currentIndexChanged.connect(lambda: self.show_exchange())
        self.list.selectionModel().currentRowChanged.connect(lambda index, _: index.isValid() and not self.filling and self.pick(index.siblingAtColumn(4).data()))
        self.ages.start()
        self.show_stick([])

    def show_stick(self, exchanges, stick=None):
        if stick != self.stick:
            self.stick, self.now = stick, None
        self.exchanges, self.ids, self.seen = exchanges, [request_id(x) for x in exchanges], {}
        for k, x in zip(self.ids, exchanges):
            self.seen.setdefault(k, []).append(x)
        self.show_list()

    def show_list(self):
        known, grouped = {r["id"]: r for r in table("requests.csv")}, self.group.isChecked()
        name = lambda k: known.get(k, {}).get("name") or k
        when = lambda x: (since(x["time"]), x["time"], x["time"]) if x else ""
        if grouped:
            order = sorted(self.seen, key=lambda k: self.seen[k][-1]["time"], reverse=True)
            rows = [(hits[-1]["host"] if hits else "", name(k), status(hits[-1]) if hits else "", when(hits[-1] if hits else None), k)
                    for k in [*order, *([k for k in known if k not in self.seen] if self.all.isChecked() else [])] for hits in [self.seen.get(k, [])]]
        else:  # each one on its own line, newest first. The key stays the same when newer ones arrive
            rows = [(x["host"], name(self.ids[n]), status(x), when(x), f"#{n}") for n, x in reversed(list(enumerate(self.exchanges)))]
        self.all.setVisible(grouped and bool(known))
        keys, shown = [r[4] for r in rows], self.when.count()
        self.filling = True  # new requests must not move what is being read
        self.list.fill(rows)
        self.list.resizeColumnToContents(0)
        self.list.setColumnWidth(0, min(self.list.columnWidth(0) + 8, 230))  # wide enough for the longest one, up to 230
        stay = self.now in keys
        if rows:
            self.list.setCurrentIndex(self.list.view.mapFromSource(self.list.source.index(keys.index(self.now) if stay else 0, 0)))
        self.filling = False
        self.show_count()
        if not stay or grouped and len(self.seen.get(self.now, [])) != shown:
            self.pick(self.now if stay else keys[0] if keys else None)

    def show_count(self):
        self.count.setText(f"{self.list.view.rowCount()} requests")

    def kind(self):
        """Which request the picked line is: its config id, or its server and path."""
        return self.ids[int(self.now[1:])] if self.now and self.now.startswith("#") else self.now

    def pick(self, key):
        self.now = key
        k = self.kind()
        r = next((r for r in table("requests.csv") if r["id"] == k), None)
        if key is None:
            self.about.setText("No HTTPS requests yet.")
        elif r is None:
            self.about.setText(f"<b>{html.escape(k)}</b>")
        else:
            self.about.setText(f"<b>{r['name']}</b><br>{r['what_it_does']}." + (f"<br><b>When:</b> {r['when']}" if r["when"] else ""))
            self.about.setToolTip(f"{r['asked_by']}   {k}")
        grouped = bool(key) and not key.startswith("#")
        self.when.blockSignals(True)
        self.when.clear()
        self.when.addItems([f"{x['time']}   {status(x)}" for x in reversed(self.seen.get(k, []))] if grouped else [])
        self.when.blockSignals(False)
        self.when.setVisible(self.when.count() > 1)
        self.show_exchange()

    def exchange(self):
        if self.now and self.now.startswith("#"):
            return self.exchanges[int(self.now[1:])]
        hits = self.seen.get(self.now, [])
        return hits[-1 - max(0, self.when.currentIndex())] if hits else None

    def show_exchange(self):
        x = self.exchange()
        self.ask.setPlainText(f"{x['method']} {x['host']}{x['path']}\n{x['op']}\n\n{pretty(x['ask'])}" if x else "Not requested yet.")
        self.answer.setPlainText("" if not x else "Not recorded." if x["answer"] is None else pretty(x["answer"]) or "(empty)")
        self.show_fields()

    def show_fields(self):
        """The fields this request has, and what we sent in each. Only when there is a list of them."""
        x, rows = self.exchange(), []
        answer = unpack(x["answer"]) if x and x["answer"] else None
        for f in (f for f in table("fields.csv") if f["id"] == self.kind()):
            sent = lookup(answer, f["field"]) if answer is not None else []
            rows.append((f["field"], json.dumps(sent[0], ensure_ascii=False)[:80] + (f"  (+{len(sent) - 1} more)" if len(sent) > 1 else "") if sent else ""))
        self.fields.fill(rows)
        self.show_fields_too.setVisible(bool(rows))
        self.show_fields_too.setText("Response" if self.show_fields_too.isChecked() else f"Fields {len(rows)}")
        self.sent.setCurrentWidget(self.fields if rows and self.show_fields_too.isChecked() else self.answer)

def since(when):
    """How long ago: now, 12s, 5m, 53h."""
    seconds = max(0, (datetime.datetime.now() - datetime.datetime.fromisoformat(when)).total_seconds())
    return "now" if seconds < 1 else f"{round(seconds)}s" if seconds < 60 else f"{round(seconds / 60)}m" if seconds < 3600 else f"{round(seconds / 3600)}h"


def status(x):
    return f"{x['status']}" + ("" if x["answer"] is not None else ", not recorded")
