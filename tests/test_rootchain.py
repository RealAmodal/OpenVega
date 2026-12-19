from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from openvega.builds import BuildProfile
from openvega.rootchain import (
    _active_root_helper,
    _activate_systemglass_root,
    _classify_slot_risk,
    _connect,
    _custom_persistence_is_present,
    _openvega_persistence_is_present,
    _persistence_path,
    _probe_model,
    _persistence_is_installed,
    _verify_persistence_contract,
    _systemglass_request,
    DEVELOPER_ACTION,
    DeviceState,
    PERSISTENCE_HASHES,
    PERSISTENT_ROOT_HELPER,
    ROOT_HELPER_SHA256,
    ROOTD_SHA256,
    REMOTE_ROOT_HELPER,
    RUNTIME_ROOT_HELPER,
    RootChainError,
    SYSTEMGLASS_APP_ID,
    probe_build,
    probe_developer_port,
    probe_developer_shell,
    probe_device,
    probe_device_details,
    run_root_chain,
    vda_is_ready,
)


class RootChainProbeTests(unittest.TestCase):
    @patch("openvega.rootchain._custom_persistence_is_present", return_value=False)
    @patch("openvega.rootchain._openvega_persistence_is_present", return_value=False)
    @patch("openvega.rootchain._active_root_helper", return_value="")
    @patch("openvega.rootchain._adb")
    @patch("openvega.rootchain._connect")
    @patch("openvega.rootchain.find_adb", return_value=Path("adb"))
    def test_unknown_model_is_unverified_instead_of_blocked(
        self,
        _find_adb,
        _connect,
        adb,
        _active_root_helper_call,
        _openvega_present,
        _custom_present,
    ):
        adb.side_effect = [
            'PRODUCT_MODEL="AFTTEST999"\n',
            'BUILD_FINGERPRINT="4.0.555992.0(3072cab629675a74)/532N:user/release-keys"\n'
            'VERSION_NUMBER="2602000053220"\n',
            "789ce0f60d47554eb37481ae19ee6740df4e2ee24a786c0e3b7db937144d8c16  /usr/bin/SystemGlass\n",
        ]
        state = probe_device("TESTVDA0001")
        self.assertEqual(state.model_id, "AFTTEST999")
        self.assertEqual(state.model_name, "Unrecognized Vega device")
        self.assertEqual(state.compatibility, "unverified")
        self.assertIn("AFTTEST999", state.compatibility_notes[0])

    @patch("openvega.rootchain._adb", return_value='PRODUCT_MODEL="AFTCA002"\n')
    def test_product_model_is_read_from_platform_info(self, _adb_call):
        self.assertEqual(
            _probe_model(Path("adb"), "TESTVDA0001"),
            "AFTCA002",
        )

    @patch("openvega.rootchain._adb", return_value='PRODUCT_MODEL="AFTTEST999"\n')
    def test_other_product_model_is_reported(self, _adb_call):
        self.assertEqual(
            _probe_model(Path("adb"), "TESTVDA0001"),
            "AFTTEST999",
        )

    @patch("openvega.rootchain._adb")
    def test_unverified_persistence_contract_accepts_arm32_service_registrar(self, adb):
        header = [127, 69, 76, 70, 1, 1, 1, 0] + [0] * 10 + [40, 0]
        adb.side_effect = [
            "EnvironmentFile=-/var/lib/servicergrd/env.conf\n",
            " ".join(str(value) for value in header) + "\n",
        ]
        _verify_persistence_contract(Path("adb"), "TESTVDA0001")

    @patch("openvega.rootchain._adb")
    def test_persistence_contract_retries_systemctl_as_root(self, adb):
        header = [127, 69, 76, 70, 1, 1, 1, 0] + [0] * 10 + [40, 0]
        adb.side_effect = [
            RootChainError("System has not been booted with systemd"),
            "EnvironmentFile=-/var/lib/servicergrd/env.conf\n",
            " ".join(str(value) for value in header) + "\n",
        ]
        _verify_persistence_contract(Path("adb"), "TESTVDA0001")
        self.assertEqual(adb.call_args_list[1].args[3], RUNTIME_ROOT_HELPER)

    @patch("openvega.rootchain._adb")
    def test_unverified_persistence_contract_rejects_missing_environment_file(self, adb):
        adb.return_value = "[Service]\nExecStart=/usr/bin/servicergrd\n"
        with self.assertRaisesRegex(RootChainError, "environment file"):
            _verify_persistence_contract(Path("adb"), "TESTVDA0001")

    @patch("openvega.rootchain._adb", return_value="OPENVEGA_PRESENT\n")
    def test_partial_openvega_persistence_is_detected(self, _adb_call):
        self.assertTrue(
            _openvega_persistence_is_present(Path("adb"), "TESTVDA0001")
        )

    @patch("openvega.rootchain._adb", return_value="")
    def test_absent_openvega_persistence_is_not_reported_as_changed(self, _adb_call):
        self.assertFalse(
            _openvega_persistence_is_present(Path("adb"), "TESTVDA0001")
        )

    @patch("openvega.rootchain._adb")
    def test_custom_persistence_detects_an_unknown_environment_file(self, adb):
        path = "/var/lib/servicergrd/env.conf"
        adb.return_value = f"{'0' * 64}  {path}\n"
        self.assertTrue(
            _custom_persistence_is_present(Path("adb"), "TESTVDA0001")
        )

    @patch("openvega.rootchain._adb")
    def test_openvega_environment_is_not_called_custom_persistence(self, adb):
        path = "/var/lib/servicergrd/env.conf"
        adb.return_value = f"{PERSISTENCE_HASHES[path]}  {path}\n"
        self.assertFalse(
            _custom_persistence_is_present(Path("adb"), "TESTVDA0001")
        )

    @patch("openvega.rootchain._adb")
    @patch("openvega.rootchain._connect")
    @patch("openvega.rootchain.find_adb", return_value=Path("adb"))
    def test_device_details_parse_live_command_shape(self, _find_adb, _connect, adb):
        adb.return_value = (
            "hostname=firestick-test\n"
            "kernel=6.1.25-mainline+\n"
            "active_slot=a\n"
            "settings=1.0_kcli.378945.0\n"
            "home=1.72.0.420272.0\n"
            "storage_total_kib=4518936\n"
            "storage_free_kib=3008864\n"
        )
        details = probe_device_details("TESTVDA0001")
        self.assertEqual(details.hostname, "firestick-test")
        self.assertEqual(details.active_slot, "a")
        self.assertEqual(details.settings_version, "1.0_kcli.378945.0")
        self.assertEqual(details.home_version, "1.72.0.420272.0")
        self.assertEqual(details.storage_total_kib, 4518936)
        self.assertEqual(details.storage_free_kib, 3008864)

    @patch("openvega.rootchain._root_is_active", side_effect=[False, True])
    @patch("openvega.rootchain._adb")
    def test_systemglass_activation_uses_enable_gate_and_grpc(self, adb, _root_active):
        project_root = Path(__file__).resolve().parent.parent
        socket_checks = 0
        first_missing: set[str] = set()

        def adb_result(_adb_path, _endpoint, *arguments, **_kwargs):
            nonlocal socket_checks
            if "sha256sum" in arguments:
                paths = arguments[arguments.index("sha256sum") + 1:]
                if any(path not in first_missing for path in paths):
                    first_missing.update(paths)
                    raise RootChainError("helpers absent")
                return "\n".join(
                    f"{ROOT_HELPER_SHA256 if path == RUNTIME_ROOT_HELPER else ROOTD_SHA256}  {path}"
                    for path in paths
                ) + "\n"
            if arguments[1:] == ("test", "-S", "/tmp/systemglass.sock"):
                socket_checks += 1
                if socket_checks == 1:
                    raise RootChainError("socket absent")
            return ""

        adb.side_effect = adb_result
        _activate_systemglass_root(
            Path("adb"), "203.0.113.10:5555", project_root, lambda _message: None,
        )
        commands = [" ".join(str(item) for item in call.args[2:]) for call in adb.call_args_list]
        self.assertTrue(any("push" in command for command in commands))
        self.assertTrue(any("SystemGlass.enable" in command for command in commands))
        self.assertTrue(any("GetTopProcessData" in command for command in commands))
        self.assertTrue(any("-H 'content-type: application/grpc'" in command for command in commands))

    @patch("openvega.rootchain._root_is_active", side_effect=[False, True])
    @patch("openvega.rootchain._adb")
    def test_systemglass_activation_reuses_existing_socket(self, adb, _root_active):
        project_root = Path(__file__).resolve().parent.parent

        def adb_result(_adb_path, _endpoint, *arguments, **_kwargs):
            if "sha256sum" in arguments:
                paths = arguments[arguments.index("sha256sum") + 1:]
                return "\n".join(
                    f"{ROOT_HELPER_SHA256 if path == RUNTIME_ROOT_HELPER else ROOTD_SHA256}  {path}"
                    for path in paths
                ) + "\n"
            return ""

        adb.side_effect = adb_result
        _activate_systemglass_root(
            Path("adb"), "203.0.113.10:5555", project_root, lambda _message: None,
        )
        commands = [" ".join(str(item) for item in call.args[2:]) for call in adb.call_args_list]
        self.assertFalse(any("SystemGlass.enable" in command for command in commands))
        self.assertTrue(any("GetTopProcessData" in command for command in commands))

    @patch("openvega.rootchain._run_python_tool", return_value=0)
    @patch("openvega.rootchain._verify_persistence_contract")
    @patch("openvega.rootchain._ensure_runtime_root_helper")
    @patch("openvega.rootchain._activate_systemglass_root")
    @patch("openvega.rootchain.find_adb", return_value=Path("adb"))
    @patch("openvega.rootchain.probe_device")
    def test_root_chain_uses_deterministic_systemglass_path(
        self, probe, _find_adb, activate, ensure_runtime, verify_contract, run_tool,
    ):
        profile = BuildProfile("532N", "version", "fingerprint", "hash", "validated")
        probe.return_value = DeviceState(
            "Fire TV Stick 4K Select", "AFTCA002", profile, False, "", False,
            "unavailable",
        )
        self.assertEqual(run_root_chain("203.0.113.10:5555"), 0)
        activate.assert_called_once()
        ensure_runtime.assert_called_once()
        verify_contract.assert_called_once()
        self.assertIn("install_persistence.py", str(run_tool.call_args.args[1]))

    def test_systemglass_request_contains_proven_helper_command(self) -> None:
        request = _systemglass_request(SYSTEMGLASS_APP_ID)
        self.assertEqual(request[0], 0)
        self.assertEqual(int.from_bytes(request[1:5], "big"), len(request) - 5)
        self.assertIn(b"setsid /tmp/openvega-rootd", request)
        self.assertIn(b"</dev/null", request)

    def test_runtime_helper_uses_proven_tmp_location(self) -> None:
        self.assertEqual(REMOTE_ROOT_HELPER, "/tmp/openvega-rootd")

    def test_534n_selected_for_next_boot_is_critical(self) -> None:
        risk, warning = _classify_slot_risk("a", "b", "532N", "534N")
        self.assertEqual(risk, "critical")
        self.assertIn("selected for the next boot", warning)
        self.assertIn("Do not reboot", warning)

    def test_536n_is_known_and_not_misclassified_as_newer(self) -> None:
        risk, warning = _classify_slot_risk("a", "a", "532N", "536N")
        self.assertEqual((risk, warning), ("safe", ""))

    def test_unknown_slot_build_warns_without_guessing(self) -> None:
        risk, warning = _classify_slot_risk("a", "a", "532N", "999N")
        self.assertEqual(risk, "warning")
        self.assertIn("unknown build", warning)

    @patch("openvega.rootchain._adb")
    @patch("openvega.rootchain._connect")
    @patch("openvega.rootchain.find_adb", return_value=Path("adb"))
    def test_device_state_reads_firmware_and_openvega_root(self, _find_adb, _connect, adb):
        persistence_hashes = "\n".join(
            f"{digest}  {_persistence_path(path)}"
            for path, digest in PERSISTENCE_HASHES.items()
        ) + "\nOPENVEGA_EXIT=0\n"
        adb.side_effect = [
            'PRODUCT_MODEL="AFTCA002"\n',
            'BUILD_FINGERPRINT="4.0.555992.0(3072cab629675a74)/532N:user/release-keys"\n'
            'VERSION_NUMBER="2602000053220"\n',
            "789ce0f60d47554eb37481ae19ee6740df4e2ee24a786c0e3b7db937144d8c16  /usr/bin/SystemGlass\n",
            f"{ROOT_HELPER_SHA256}  {RUNTIME_ROOT_HELPER}\n",
            "uid=0(root) gid=0(root)\nOPENVEGA_EXIT=0\n",
            persistence_hashes,
            "developer_options=unlocked\nOPENVEGA_EXIT=0\n",
            f"{PERSISTENCE_HASHES['/var/lib/developer/openvega-ota.sh']}  /var/lib/developer/openvega-ota.sh\n",
            "ota_policy=not-managed\nOPENVEGA_EXIT=0\n",
        ]
        state = probe_device("203.0.113.10:5555")
        self.assertEqual(state.model_name, "Fire TV Stick 4K Select")
        self.assertEqual(state.model_id, "AFTCA002")
        self.assertEqual(state.profile.release, "532N")
        self.assertTrue(state.root_active)
        self.assertEqual(state.root_helper_path, RUNTIME_ROOT_HELPER)
        self.assertTrue(state.persistence_installed)
        persistence_call = next(
            call for call in adb.call_args_list
            if all(_persistence_path(path) in call.args for path in PERSISTENCE_HASHES)
        )
        self.assertIn(RUNTIME_ROOT_HELPER, persistence_call.args)
        self.assertIn("/usr/bin/sha256sum", persistence_call.args)
        self.assertTrue(
            all(_persistence_path(path) in persistence_call.args for path in PERSISTENCE_HASHES)
        )

    @patch("openvega.rootchain._adb")
    def test_changed_persistence_file_is_not_accepted(self, adb):
        changed = dict(PERSISTENCE_HASHES)
        first_path = next(iter(changed))
        changed[first_path] = "0" * 64
        adb.return_value = "\n".join(
            f"{digest}  {_persistence_path(path)}" for path, digest in changed.items()
        ) + "\nOPENVEGA_EXIT=0\n"
        self.assertFalse(
            _persistence_is_installed(
                Path("adb"), "203.0.113.10:5555", RUNTIME_ROOT_HELPER,
            )
        )

    @patch("openvega.rootchain._adb")
    def test_missing_developer_options_patch_requires_repair(self, adb):
        hashes = "\n".join(
            f"{digest}  {_persistence_path(path)}"
            for path, digest in PERSISTENCE_HASHES.items()
        ) + "\nOPENVEGA_EXIT=0\n"
        adb.side_effect = [
            hashes,
            "developer_options=not-managed\nOPENVEGA_EXIT=0\n",
        ]
        self.assertFalse(
            _persistence_is_installed(
                Path("adb"), "TESTVDA0001", RUNTIME_ROOT_HELPER,
            )
        )
        self.assertEqual(adb.call_args_list[-1].args[-2:], (DEVELOPER_ACTION, "status"))

    @patch("openvega.rootchain._adb", return_value="uid=0(root) gid=0(root)\nOPENVEGA_EXIT=0\n")
    @patch("openvega.rootchain._hashes_match", side_effect=[False, True])
    def test_persistent_root_helper_is_recognized(self, _hashes, _adb_call):
        self.assertEqual(
            _active_root_helper(Path("adb"), "TESTVDA0001"),
            PERSISTENT_ROOT_HELPER,
        )

    @patch("openvega.rootchain._connect")
    @patch("openvega.rootchain.find_adb", return_value=Path("adb"))
    @patch("openvega.rootchain.socket.create_connection")
    def test_vda_requires_successful_adb_handshake(self, _socket, _find_adb, connect):
        self.assertTrue(vda_is_ready("203.0.113.10:5555"))
        connect.assert_called_once_with(Path("adb"), "203.0.113.10:5555", timeout=3)

    @patch("openvega.rootchain._connect", side_effect=RootChainError("not ready"))
    @patch("openvega.rootchain.find_adb", return_value=Path("adb"))
    @patch("openvega.rootchain.socket.create_connection")
    def test_vda_rejects_open_port_without_adb_handshake(self, _socket, _find_adb, _connect):
        self.assertFalse(vda_is_ready("203.0.113.10:5555"))

    @patch("openvega.rootchain.socket.create_connection")
    def test_port_probe_does_not_require_adb(self, _socket):
        self.assertEqual(probe_developer_port("203.0.113.10:5555").state, "port-open")

    @patch("openvega.rootchain.socket.create_connection", side_effect=ConnectionRefusedError())
    def test_closed_port_is_distinct_from_unreachable_device(self, _socket):
        self.assertEqual(
            probe_developer_shell("203.0.113.10:5555").state,
            "port-closed",
        )

    @patch("openvega.rootchain.socket.create_connection", side_effect=TimeoutError())
    def test_timeout_reports_unreachable_device(self, _socket):
        self.assertEqual(
            probe_developer_shell("203.0.113.10:5555").state,
            "unreachable",
        )

    @patch("openvega.rootchain._adb", return_value="device\n")
    @patch("openvega.rootchain.subprocess.run")
    def test_usb_vda_does_not_run_adb_connect(self, run, adb):
        _connect(Path("adb"), "TESTVDA0001")
        run.assert_not_called()
        adb.assert_called_once_with(
            Path("adb"), "TESTVDA0001", "get-state", timeout=15,
        )

    @patch("openvega.rootchain.subprocess.run")
    def test_noninteractive_adb_does_not_consume_user_input(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "ok\n", "")
        from openvega.rootchain import _adb
        self.assertEqual(_adb(Path("adb"), "TESTVDA0001", "shell", "true"), "ok\n")
        self.assertIs(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    @patch("openvega.rootchain._adb")
    @patch("openvega.rootchain._connect")
    @patch("openvega.rootchain.find_adb", return_value=Path("adb"))
    def test_adb_responses_identify_532n(self, _find_adb, _connect, adb):
        adb.side_effect = [
            'BUILD_FINGERPRINT="4.0.555992.0(3072cab629675a74)/532N:user/release-keys"\n'
            'VERSION_NUMBER="2602000053220"\n',
            "789ce0f60d47554eb37481ae19ee6740df4e2ee24a786c0e3b7db937144d8c16  /usr/bin/SystemGlass\n",
        ]
        profile = probe_build("203.0.113.10:5555")
        self.assertEqual(profile.release, "532N")
        _connect.assert_called_once()


if __name__ == "__main__":
    unittest.main()
