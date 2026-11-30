import hashlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
import zipfile

from openvega.console import (
    ADB_FILES,
    _extract_portable_adb,
    adb_devices,
    confirm,
    main,
    normalize_endpoint,
    print_state,
    select_endpoint,
    show_device_information,
    show_firmware_slots,
    telemetry_settings_menu,
    update_settings_menu,
)
from openvega.builds import BuildProfile
from openvega.rootchain import DeviceDetails, DeviceState, SlotCheck


class EndpointTests(unittest.TestCase):
    def test_plain_ip_uses_standard_vda_port(self):
        self.assertEqual(normalize_endpoint("203.0.113.50"), "203.0.113.50:5555")

    def test_custom_port_is_preserved(self):
        self.assertEqual(normalize_endpoint("203.0.113.50:6000"), "203.0.113.50:6000")

    def test_usb_serial_is_preserved(self):
        self.assertEqual(normalize_endpoint("TESTVDA0001"), "TESTVDA0001")

    def test_invalid_port_is_refused(self):
        with self.assertRaisesRegex(ValueError, "port"):
            normalize_endpoint("203.0.113.50:99999")

    def test_end_of_input_is_a_safe_refusal(self):
        def no_input(_message):
            raise EOFError

        self.assertFalse(confirm("Install?", no_input))

    def test_minimal_google_adb_files_are_extracted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "platform-tools.zip"
            with zipfile.ZipFile(archive, "w") as package:
                for name in ADB_FILES:
                    package.writestr(f"platform-tools/{name}", name.encode())
                package.writestr("platform-tools/fastboot.exe", b"not needed")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            destination = root / "runtime" / "platform-tools"
            adb = _extract_portable_adb(archive, destination, digest)
            self.assertEqual(adb, destination / "adb.exe")
            self.assertEqual(
                {item.name for item in destination.iterdir()},
                set(ADB_FILES),
            )
            self.assertFalse((destination / "fastboot.exe").exists())



class DeviceSelectionTests(unittest.TestCase):
    @patch("openvega.console.subprocess.run")
    def test_only_authorized_devices_are_listed(self, run):
        run.return_value = subprocess.CompletedProcess(
            [], 0,
            "List of devices attached\nSERIAL1\tdevice\nSERIAL2\tunauthorized\n\n",
            "",
        )
        self.assertEqual(adb_devices(Path("adb")), ["SERIAL1"])
        self.assertIs(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    @patch("openvega.console.device_name", return_value="firestick-test")
    @patch("openvega.console.adb_devices", return_value=["SERIAL1"])
    def test_single_device_is_default_selection(self, _devices, _name):
        self.assertEqual(select_endpoint(Path("adb"), lambda _message: ""), "SERIAL1")

    @patch("openvega.console.adb_devices", return_value=[])
    def test_manual_ip_selection(self, _devices):
        answers = iter(("c", "192.0.2.20"))
        self.assertEqual(
            select_endpoint(Path("adb"), lambda _message: next(answers)),
            "192.0.2.20:5555",
        )

class DeviceInformationTests(unittest.TestCase):
    def state(
        self,
        *,
        root: bool = False,
        persistence: bool = False,
        custom_persistence: bool = False,
        persistence_changed: bool = False,
    ) -> DeviceState:
        profile = BuildProfile(
            "532N",
            "2602000053220",
            "4.0.555992.0(3072cab629675a74)/532N:user/release-keys",
            "hash",
            "validated",
        )
        return DeviceState(
            "Fire TV Stick 4K Select",
            "AFTCA002",
            profile,
            root,
            "/run/devmode/openvega-roothelper" if root else "",
            persistence,
            "not-managed" if root else "unavailable",
            custom_persistence,
            persistence_changed,
        )

    def test_main_status_uses_aligned_labels_and_not_found(self):
        output = io.StringIO()
        with redirect_stdout(output):
            print_state("TESTVDA0001", self.state())
        lines = output.getvalue().strip().splitlines()
        self.assertEqual({line.index(":") for line in lines}, {15})
        self.assertIn("Root access    : Not found", lines)
        self.assertNotIn("not installed", output.getvalue().lower())

    def test_custom_persistence_is_reported_without_calling_it_openvega(self):
        output = io.StringIO()
        with redirect_stdout(output):
            print_state("TESTVDA0001", self.state(custom_persistence=True))
        text = output.getvalue()
        self.assertIn("Root access    : Other installation found", text)

    def test_changed_openvega_persistence_is_distinct_from_not_found(self):
        output = io.StringIO()
        with redirect_stdout(output):
            print_state("TESTVDA0001", self.state(persistence_changed=True))
        self.assertIn("Root access    : Damaged or incomplete", output.getvalue())

    @patch("openvega.console.probe_device_details")
    def test_device_information_includes_versions_storage_and_transport(self, details):
        details.return_value = DeviceDetails(
            hostname="firestick-test",
            kernel="6.1.25-mainline+",
            active_slot="a",
            settings_version="1.0_kcli.378945.0",
            home_version="1.72.0.420272.0",
            storage_total_kib=4518936,
            storage_free_kib=3008864,
        )
        output = io.StringIO()
        with redirect_stdout(output):
            show_device_information("TESTVDA0001", self.state(root=True))
        text = output.getvalue()
        self.assertIn("Model number       : AFTCA002", text)
        self.assertIn("Software version   : 2602000053220", text)
        self.assertIn("Settings app       : 1.0_kcli.378945.0", text)
        self.assertIn("Home app           : 1.72.0.420272.0", text)
        self.assertIn("Storage            : 2.9 GiB free of 4.3 GiB", text)
        self.assertIn("VDA transport      : USB", text)

    def test_slot_summary_marks_current_and_next_boot(self):
        slots = SlotCheck(
            active_slot="a",
            selected_slot="b",
            slot_a_build="532N",
            slot_b_build="534N",
            slot_a_status="active",
            slot_b_status="readable",
            risk="critical",
            warning="Slot B contains 534N. Do not reboot.",
            swupdate_state="inactive",
            ota_cache_state="present",
            ota_package_state="empty",
            rescue_request_state="absent",
        )
        output = io.StringIO()
        with redirect_stdout(output):
            show_firmware_slots(slots)
        text = output.getvalue()
        self.assertIn("Slot A: 532N (current)", text)
        self.assertIn("Slot B: 534N (next boot)", text)
        self.assertIn("OTA staging: Data found", text)
        self.assertIn("WARNING: Slot B contains 534N. Do not reboot.", text)

    def test_rescue_check_marker_is_not_reported_as_staged_ota(self):
        slots = SlotCheck(
            active_slot="b",
            selected_slot="b",
            slot_a_build="532N",
            slot_b_build="536N",
            slot_a_status="readable",
            slot_b_status="active",
            risk="safe",
            warning="",
            swupdate_state="inactive",
            ota_cache_state="empty",
            ota_package_state="empty",
            rescue_request_state="present",
        )
        output = io.StringIO()
        with redirect_stdout(output):
            show_firmware_slots(slots)
        text = output.getvalue()
        self.assertIn("OTA staging: None found", text)
        self.assertNotIn("OTA check marker", text)
        self.assertNotIn("WARNING:", text)

    @patch("openvega.console.confirm", return_value=False)
    @patch("openvega.console.sys.stdin.isatty", return_value=True)
    @patch("openvega.console.probe_device")
    @patch("openvega.console.select_endpoint", return_value="TESTVDA0001")
    @patch("openvega.console.ensure_adb", return_value=Path("adb"))
    def test_unverified_device_defaults_to_cancel(
        self,
        _ensure_adb,
        _select_endpoint,
        probe,
        _isatty,
        confirm_call,
    ):
        state = self.state()
        probe.return_value = DeviceState(
            state.model_name,
            state.model_id,
            BuildProfile(
                "500N",
                "2502000050020",
                "4.0.500000.0/example/500N:user/release-keys",
                "1" * 64,
                "unverified",
                "Firmware has not been verified",
            ),
            False,
            "",
            False,
            "unavailable",
            compatibility="unverified",
            compatibility_notes=("Firmware has not been verified",),
        )
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main([]), 0)
        self.assertIn("WARNING: OpenVega has not verified", output.getvalue())
        confirm_call.assert_called_once_with("Try this unverified device anyway?")


class ManagementMenuTests(unittest.TestCase):
    @patch("openvega.console.protection_mode", return_value="protected")
    def test_telemetry_menu_uses_approved_labels(self, _mode):
        output = io.StringIO()
        with redirect_stdout(output):
            telemetry_settings_menu("TESTVDA0001", lambda _message: "b")
        text = output.getvalue()
        self.assertIn(
            "[1] Reasonable (blocks Arcus, Minerva and known telemetry)", text
        )
        self.assertIn(
            "[2] Strict (may interfere with some stock apps or features)", text
        )
        self.assertIn("[3] No telemetry blocking (Not Recommended)", text)
        self.assertNotIn("Lockdown", text)

    @patch("openvega.console.set_protection_mode")
    @patch(
        "openvega.console.protection_mode",
        side_effect=("protected", "lockdown"),
    )
    def test_strict_label_maps_to_internal_restricted_mode(self, _mode, set_mode):
        answers = iter(("2", "y", "b"))
        with redirect_stdout(io.StringIO()):
            telemetry_settings_menu("TESTVDA0001", lambda _message: next(answers))
        self.assertEqual(set_mode.call_args.args[:2], ("TESTVDA0001", "lockdown"))

    @patch("openvega.console.set_ota_policy")
    @patch("openvega.console.probe_device")
    def test_allowing_ota_is_not_a_direct_main_menu_action(self, probe, set_ota):
        probe.return_value = type("State", (), {"ota_policy": "blocked"})()
        answers = iter(("2", "n", "b"))
        output = io.StringIO()
        with redirect_stdout(output):
            update_settings_menu("TESTVDA0001", lambda _message: next(answers))
        self.assertIn("OTA updates: Blocked", output.getvalue())
        self.assertIn("can install 534N, remove root", output.getvalue())
        set_ota.assert_not_called()

    @patch("openvega.console.confirm", return_value=True)
    @patch("openvega.console.sys.stdin.isatty", return_value=True)
    @patch("openvega.console.input", side_effect=("i", "q"))
    @patch("openvega.console.getpass.getpass", return_value="")
    @patch("openvega.console.check_and_show_firmware_slots")
    @patch("openvega.console.set_ota_policy", return_value="blocked")
    @patch("openvega.console.run_root_chain", return_value=0)
    @patch("openvega.console.probe_device")
    @patch("openvega.console.select_endpoint", return_value="TESTVDA0001")
    @patch("openvega.console.ensure_adb", return_value=Path("adb"))
    def test_install_blocks_ota_without_an_optional_prompt(
        self,
        _ensure_adb,
        _select_endpoint,
        probe,
        _run_root_chain,
        set_ota,
        _slot_check,
        _getpass,
        _input,
        _isatty,
        _confirm,
    ):
        profile = BuildProfile(
            "532N",
            "2602000053220",
            "4.0.555992.0(3072cab629675a74)/532N:user/release-keys",
            "hash",
            "validated",
        )

        def state(root, persistence, ota):
            return DeviceState(
                "Fire TV Stick 4K Select",
                "AFTCA002",
                profile,
                root,
                "/run/devmode/openvega-roothelper" if root else "",
                persistence,
                ota,
            )

        probe.side_effect = (
            state(False, False, "unavailable"),
            state(True, True, "not-managed"),
            state(True, True, "blocked"),
        )
        self.assertEqual(main([]), 0)
        self.assertEqual(set_ota.call_args.args[:2], ("TESTVDA0001", True))


if __name__ == "__main__":
    unittest.main()
