"""Regression checks for the public code review."""
import io
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nas_ssh import _read_stdout_stderr_with_timeout
from ugreen_app.docker_deploy_wizard import contains_default_password
from ugreen_app.mixin_config_telegram import MixinConfigTelegram
from ugreen_app.mixin_tabs_setup import MixinTabsSetup
from ugreen_app.mixin_transfer import IncompleteDownloadError, MixinTransfer
from ugreen_app.mixin_explorer import MixinExplorer
from ugreen_app.scheduled_backup_cron import build_backup_cron_lines
from ugreen_app.mixin_scripts_docker_monitor import MixinScriptsDockerMonitor
from ugreen_app.network_map_store import (
    empty_network, load_network_state, network_fingerprint, save_network,
)
from ugreen_app.ugos_api_client import UgosApiError, _read_limited_response, format_snapshot_text


class Channel:
    def __init__(self, out: bytes, err: bytes = b"", code: int = 0):
        self.out, self.err, self.code = out, err, code
        self.closed = False

    def recv_ready(self):
        return bool(self.out)

    def recv_stderr_ready(self):
        return bool(self.err)

    def recv(self, size):
        data, self.out = self.out[:size], self.out[size:]
        return data

    def recv_stderr(self, size):
        data, self.err = self.err[:size], self.err[size:]
        return data

    @property
    def eof_received(self):
        return not self.out and not self.err

    def exit_status_ready(self):
        return True

    def recv_exit_status(self):
        return self.code

    def close(self):
        self.closed = True


class ReviewRegressionTests(unittest.TestCase):
    def test_folder_label_double_click_opens_and_closes(self):
        ui = MixinExplorer()
        ui._explorer_type = lambda kind: kind
        calls = []
        ui._nas_explorer_on_expand_tree = lambda *args: calls.append(args)

        class Tree:
            opened = False

            def identify_row(self, y):
                return "folder"

            def identify_element(self, x, y):
                return "text"

            def focus(self, item):
                self.focused = item

            def item(self, item, option=None, **kwargs):
                if option == "values":
                    return ("folder",)
                if option == "open":
                    return self.opened
                self.opened = kwargs["open"]

        tree = Tree()
        event = SimpleNamespace(x=20, y=10)
        ui._nas_tree_double_click(tree, None, event)
        self.assertTrue(tree.opened)
        self.assertEqual(len(calls), 1)
        ui._nas_tree_double_click(tree, None, event)
        self.assertFalse(tree.opened)
        self.assertEqual(len(calls), 1)

    def test_backup_delete_requires_matching_checksum(self):
        import hashlib
        ui = MixinTabsSetup()
        with tempfile.TemporaryDirectory() as folder:
            local = Path(folder) / "backup"
            local.write_bytes(b"archive")
            ui.run_ssh_cmd_ex = lambda *args, **kwargs: SimpleNamespace(ok=True, output="wrong")
            with self.assertRaises(OSError):
                ui._backup_verify_pc_copy("/backup", str(local))
            checksum = hashlib.sha256(b"archive").hexdigest()
            ui.run_ssh_cmd_ex = lambda *args, **kwargs: SimpleNamespace(ok=True, output=checksum + "  /backup")
            ui._backup_verify_pc_copy("/backup", str(local))

    def test_tail_shares_budget(self):
        channel = Channel(b"abcde", b"12345")
        out, err = _read_stdout_stderr_with_timeout(
            SimpleNamespace(channel=channel), None, deadline=time.monotonic() + 5,
            max_bytes=5, keep_tail=True,
        )
        self.assertEqual(len((out + err).encode()), 5)
        self.assertEqual(err, "12345")

    def test_orphan_cron_comment_preserves_foreign_job(self):
        foreign = "0 4 * * * root /usr/bin/true"
        text = "# ScheduledBackup job: id=1 label=old\n" + foreign
        self.assertEqual(MixinTabsSetup._scheduled_backup_strip_cron_blocks(text), text.splitlines())

    def test_valid_cron_block_is_removed(self):
        text = ("# ScheduledBackup job: id=abc label=old\n"
                "0 4 * * * root /usr/bin/python3 /tmp/ugreen_scheduled_backup_runner.py abc /tmp/state\n"
                "0 5 * * * root /usr/bin/true")
        self.assertEqual(MixinTabsSetup._scheduled_backup_strip_cron_blocks(text),
                         ["0 5 * * * root /usr/bin/true"])

    def test_first_week_cron_is_removed_without_touching_other_jobs(self):
        job = {"id": "abc", "label": "test", "target_volume": "/volume1",
               "cron": ["0", "4", "*", "*", "*"], "first_week": True}
        lines = build_backup_cron_lines([job], "/var/lib/ugreen/backup-" + "a" * 32 + "-runner.py", "/state")
        foreign = "0 5 * * * root /usr/bin/true"
        self.assertEqual(MixinTabsSetup._scheduled_backup_strip_cron_blocks("\n".join([*lines, foreign])), [foreign])

    def test_ssh_snapshot_survives_profile_change(self):
        ui = MixinScriptsDockerMonitor()
        ui._ssh_tls = threading.local()
        snapshot = ("nas-a", "user", "secret", {"ssh_port": 2222, "ssh_use_key": False})
        ui._ssh_bind_thread(snapshot)
        ui._ssh_capture_conn = lambda: ("nas-b", "other", "", {"ssh_port": 22})
        self.assertEqual(ui._ssh_conn_now()[0], "nas-a")
        self.assertEqual(ui._ssh_connect_kwargs()["port"], 2222)

    def test_network_unknown_schema_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "network.json"
            original = b'{"version": 2, "devices": {}, "cables": []}'
            path.write_bytes(original)
            _, ok = load_network_state(path)
            self.assertFalse(ok)
            self.assertEqual(path.read_bytes(), original)

    def test_network_rejects_external_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "network.json"
            save_network(empty_network(), path)
            previous = network_fingerprint(path)
            path.write_text('{"version":1,"devices":[],"cables":[],"external":true}', encoding="utf-8")
            with self.assertRaises(OSError):
                save_network(empty_network(), path, expected_fingerprint=previous)
            self.assertIn("external", path.read_text(encoding="utf-8"))

    def test_telegram_cleared_pair_does_not_fall_back(self):
        monitor = MixinConfigTelegram()
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / "settings.json"
            settings.write_text("{}", encoding="utf-8")
            old = {"enabled": True, "bot_token": "old", "chat_id": "old-chat"}
            monitor._telegram_config_path = lambda: str(Path(folder) / "old.json")
            Path(monitor._telegram_config_path()).write_text("{}", encoding="utf-8")
            monitor._app_settings_path = lambda: str(settings)
            with patch("ugreen_app.mixin_config_telegram.read_settings_json",
                       side_effect=[old, {"telegram": {"bot_token": "", "chat_id": ""}}]):
                config = monitor._telegram_load_config()
            self.assertEqual((config["bot_token"], config["chat_id"]), ("", ""))

    def test_telegram_cooldown_only_after_success(self):
        monitor = MixinConfigTelegram()
        monitor._telegram_cooldown = {}
        key = ("nas", "raid")
        config = dict(enabled=True, bot_token="test", chat_id="test")
        monitor._telegram_load_config = lambda: config
        monitor.telegram_send_raw = lambda text, cfg: (False, "offline")
        monitor._telegram_send_alert(key, False, "test", config)
        self.assertNotIn(key, monitor._telegram_cooldown)
        self.assertFalse(monitor._telegram_cooldown_ok(key, 3600, False))
        monitor.telegram_send_raw = lambda text, cfg: (True, "")
        monitor._telegram_send_alert(key, False, "test", config)
        self.assertIn(key, monitor._telegram_cooldown)
        self.assertFalse(monitor._telegram_cooldown_ok(key, 3600, False))

    def test_default_password_and_response_limit(self):
        self.assertTrue(contains_default_password("POSTGRES_PASSWORD=change_me"))
        self.assertFalse(contains_default_password("POSTGRES_PASSWORD=unique-value"))
        self.assertEqual(_read_limited_response(io.BytesIO(b"123"), 3), b"123")
        with self.assertRaises(UgosApiError):
            _read_limited_response(io.BytesIO(b"1234"), 3)

    def test_snapshot_preserves_zero(self):
        text = format_snapshot_text({"stat": {"code": 200, "data": {"overview": {
            "cpu": {"usage": 0, "percent": 55}, "memory": {"usage": 0, "percent": 50},
        }}}})
        self.assertIn("CPU: 0%", text)
        self.assertIn("RAM: 0%", text)


class ExplorerListingRegressionTests(unittest.TestCase):
    def test_quoted_directory_and_unicode(self):
        from nas_utils import explorer_parse_ls_long_line
        line = r'drwxr-xr-x 1 0 0 4096 Jan 01 12:00 "Gr\303\274\303\237e"/'
        self.assertEqual(explorer_parse_ls_long_line(line)[:2], ("Grüße", True))

    def test_arrow_and_escaped_quote_in_filename(self):
        from nas_utils import explorer_parse_ls_long_line
        line = r'-rw-r--r-- 1 0 0 12 Jan 01 12:00 "a -> b\"c"'
        self.assertEqual(explorer_parse_ls_long_line(line)[:2], ('a -> b"c', False))

    def test_symlink_name(self):
        from nas_utils import explorer_parse_ls_long_line
        line = 'lrwxrwxrwx 1 0 0 12 Jan 01 12:00 "a -> b" -> "target"'
        self.assertEqual(explorer_parse_ls_long_line(line)[:2], ("a -> b", False))


class DownloadQueueRegressionTests(unittest.TestCase):
    def test_parallel_batches_use_bounded_connections(self):
        transfer = MixinTransfer()
        barrier = threading.Barrier(3, timeout=5)
        lock = threading.Lock()
        clients = []
        batches = []

        def connect():
            client = SimpleNamespace(closed=False)
            client.close = lambda: setattr(client, "closed", True)
            with lock:
                clients.append(client)
            return client

        def download(ssh, entries, stop, report):
            with lock:
                batches.append(entries)
            barrier.wait()
            for index, remote, destination in entries:
                report(index, remote, 4, 4, True)

        transfer._ssh_bind_thread = lambda snap: None
        transfer._open_download_ssh = connect
        transfer._win_long_path_local = lambda path: path
        events = []
        pairs = [(f"/file{i}", f"file{i}") for i in range(6)]
        with patch("ugreen_app.mixin_transfer.download_tar_batch", side_effect=download):
            result = transfer._run_parallel_downloads(pairs, (), threading.Event(), lambda *e: events.append(e))
        self.assertEqual(result, (6, []))
        self.assertEqual(len(batches), 3)
        self.assertEqual(len(clients), 3)
        self.assertTrue(all(client.closed for client in clients))
        self.assertEqual(len(events), 6)

    def test_cancelled_parallel_queue_does_not_connect(self):
        transfer = MixinTransfer()
        stop = threading.Event()
        stop.set()
        transfer._win_long_path_local = lambda path: path
        transfer._open_download_ssh = lambda: self.fail("unexpected connection")
        with self.assertRaisesRegex(RuntimeError, "abgebrochen"):
            transfer._run_parallel_downloads([("/file", "file")], (), stop, lambda *args: None)

    def test_incomplete_batch_is_retried(self):
        transfer = MixinTransfer()
        attempts = []
        transfer._ssh_bind_thread = lambda snap: None
        transfer._open_download_ssh = lambda: SimpleNamespace(close=lambda: None)
        transfer._win_long_path_local = lambda path: path

        def download(ssh, entries, stop, report):
            attempts.append(entries)
            if len(attempts) == 1:
                raise IncompleteDownloadError("short stream")

        with patch("ugreen_app.mixin_transfer.download_tar_batch", side_effect=download):
            result = transfer._run_parallel_downloads([("/file", "file")], (), threading.Event(), lambda *a: None)
        self.assertEqual(result, (1, []))
        self.assertEqual(len(attempts), 2)

    def test_folder_enumeration_preserves_whitespace_and_deduplicates(self):
        explorer = MixinExplorer()
        explorer.run_ssh_cmd_ex = lambda *args, **kwargs: SimpleNamespace(
            ok=True, output="/volume1/folder/a b.txt\0/volume1/folder/c.txt\0",
        )
        pairs, _, _ = explorer._nas_expand_download_selection([
            ("/volume1/folder/a b.txt", "file"), ("/volume1/folder", "folder"),
        ])
        self.assertEqual([remote for remote, _ in pairs],
                         ["/volume1/folder/a b.txt", "/volume1/folder/c.txt"])

    def test_folder_enumeration_error_is_reported(self):
        explorer = MixinExplorer()
        explorer.run_ssh_cmd_ex = lambda *args, **kwargs: SimpleNamespace(ok=False, output="Permission denied")
        with self.assertRaisesRegex(OSError, "Permission denied"):
            explorer._nas_expand_download_selection([("/volume1/folder", "folder")])


if __name__ == "__main__":
    unittest.main()
