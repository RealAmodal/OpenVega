"""Reports: a failure keeps its report on its history entry so it can be sent later, and the user's comment is prepended."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openvega.core import device, pages, report, session
from openvega.root import rooting


class Later:
    def later(self, *_, **__):
        return self

    soon = every = later


class Reports(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patch in (mock.patch.object(device, "USER", Path(folder.name)), mock.patch.object(report, "post"), mock.patch.object(report, "sharing", False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.session = session.Session()
        self.session.begin(Later(), [], False)
        self.d = device.Device("", "AFTCR001", save=False, events=[{"time": "2026-12-30 19:02", "what": "First seen", "set": {"Firmware": ["15N (2001010001520)", "Confirmed"]}}])
        self.d.serial = "G4N1AB12640" + "3" + "0ABC"  # made-up serial number in the real format

    def root_fails(self, wrong="Could not get root."):
        self.d.tried = len(self.d.events)
        self.d.last_log = ["19:15:02  shell /usr/bin/id  (exit 0)"]
        self.session.work_ended(self.d, "root", None, wrong)

    def test_failure_keeps_its_report(self):
        self.root_fails()
        event = self.d.events[-1]
        self.assertEqual(event["what"], "Root failed: Could not get root.")
        self.assertEqual((event["report"]["what"], event["report"]["title"]), ("root", "Root failed"))
        self.assertIn("shell /usr/bin/id", event["report"]["text"])
        self.assertEqual(self.d.waiting(), [event])
        report.post.assert_not_called()

    def test_failed_part_gets_a_report(self):
        self.d.tried = len(self.d.events)
        self.session.work_told(self.d, rooting.blocking.id, "failed", "no")
        self.session.work_ended(self.d, "root", ("", {}), "")
        self.assertEqual([e["report"]["what"] for e in self.d.waiting()], [rooting.blocking.id])

    def test_already_sent_with_telemetry_on(self):
        with mock.patch.object(report, "sharing", True):
            self.root_fails()
        self.assertEqual((self.d.waiting(), self.d.events[-1]["reported"]), ([], True))
        self.assertEqual([call.args[0]["event"] for call in report.post.call_args_list], ["tool_run", "report"])

    def test_report_sent_or_dismissed(self):
        self.root_fails()
        self.root_fails()
        first, second = self.d.waiting()
        self.d.settle(first, True)
        self.d.settle(second, False)
        self.assertEqual((self.d.waiting(), first["reported"], second["reported"], self.d.reported), ([], True, False, {"root"}))

    def test_old_unsent_report_stays_listed(self):
        self.root_fails()
        for n in range(6):
            self.d.add(f"line {n}")
        shown = pages.recent(self.d, 4)
        self.assertEqual([e["what"] for e in shown], ["line 5", "line 4", "line 3", "Root failed: Could not get root."])
        self.d.settle(shown[-1], False)
        self.assertEqual([e["what"] for e in pages.recent(self.d, 4)], ["line 5", "line 4", "line 3", "line 2"])

    def test_falls_back_to_openvega_log(self):
        self.d.last_log = []
        report.log.write("test", "a line of the log")
        self.assertIn("a line of the log", report.failure(self.d, "x", "Setup Bypass", "key refused")["text"])

    def test_comment_is_prepended(self):
        made = report.with_answers({"text": "the report"}, [("Comment", "it hung"), ("Left empty", "")])
        self.assertEqual(made["text"], "Comment: it hung\n\nthe report")
        self.assertEqual(report.with_answers({"text": "the report"}, [("Comment", "")])["text"], "the report")

    def test_github_issue_url(self):
        self.root_fails()
        address = report.issue(self.d.events[-1]["report"], "it hung")
        self.assertTrue(address.startswith("https://github.com/RealAmodal/OpenVega/issues/new?template=bug.yml&title=Root+failed"))
        self.assertIn("what=it+hung", address)


if __name__ == "__main__":
    unittest.main()
