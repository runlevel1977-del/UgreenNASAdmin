"""Regression tests for bundled SSH downloads."""

import io
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from ugreen_app.bulk_download import (
    IncompleteDownloadError, build_download_batches, download_tar_batch,
)


def archive_bytes(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, content in files:
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


class Channel:
    def __init__(self, data, status=0):
        self.data = io.BytesIO(data)
        self.status = status
        self.closed = False

    def settimeout(self, timeout):
        pass

    def recv_stderr_ready(self):
        return False

    def recv(self, size):
        return self.data.read(min(size, 32768))

    def exit_status_ready(self):
        return True

    def recv_exit_status(self):
        return self.status

    def close(self):
        self.closed = True


class BulkDownloadTests(unittest.TestCase):
    def test_batch_uses_one_command_for_many_files(self):
        files = [("volume1/a b.txt", b"alpha"), ("volume1/ü.txt", b"beta")]
        channel = Channel(archive_bytes(files))
        commands = []

        def execute(command, **kwargs):
            commands.append(command)
            return None, SimpleNamespace(channel=channel), None

        with tempfile.TemporaryDirectory() as folder:
            entries = [(i, "/" + name, str(Path(folder) / str(i))) for i, (name, _) in enumerate(files)]
            events = []
            download_tar_batch(SimpleNamespace(exec_command=execute), entries,
                               threading.Event(), lambda *event: events.append(event))
            self.assertEqual([Path(dest).read_bytes() for _, _, dest in entries], [b"alpha", b"beta"])
            self.assertEqual(sum(event[-1] for event in events), 2)
        self.assertEqual(len(commands), 1)
        self.assertTrue(commands[0].startswith("tar "))
        self.assertTrue(channel.closed)

    def test_failed_tar_never_publishes_staged_files(self):
        channel = Channel(archive_bytes([("volume1/file", b"data")]), status=1)
        ssh = SimpleNamespace(exec_command=lambda *a, **k: (None, SimpleNamespace(channel=channel), None))
        with tempfile.TemporaryDirectory() as folder:
            entries = [(0, "/volume1/file", str(Path(folder) / "file"))]
            with self.assertRaises(OSError):
                download_tar_batch(ssh, entries, threading.Event(), lambda *a: None)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_truncated_archive_is_not_published(self):
        channel = Channel(archive_bytes([("volume1/file", b"x" * 10000)])[:700])
        ssh = SimpleNamespace(exec_command=lambda *a, **k: (None, SimpleNamespace(channel=channel), None))
        with tempfile.TemporaryDirectory() as folder:
            entries = [(0, "/volume1/file", str(Path(folder) / "file"))]
            with self.assertRaises(IncompleteDownloadError):
                download_tar_batch(ssh, entries, threading.Event(), lambda *a: None)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_unexpected_archive_path_is_rejected(self):
        channel = Channel(archive_bytes([("../escape", b"bad")]))
        ssh = SimpleNamespace(exec_command=lambda *a, **k: (None, SimpleNamespace(channel=channel), None))
        with tempfile.TemporaryDirectory() as folder:
            entries = [(0, "/volume1/file", str(Path(folder) / "file"))]
            with self.assertRaises(ValueError):
                download_tar_batch(ssh, entries, threading.Event(), lambda *a: None)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_existing_destination_is_preserved(self):
        channel = Channel(archive_bytes([("volume1/file", b"new")]))
        ssh = SimpleNamespace(exec_command=lambda *a, **k: (None, SimpleNamespace(channel=channel), None))
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "file"
            destination.write_bytes(b"existing")
            with self.assertRaises(FileExistsError):
                download_tar_batch(ssh, [(0, "/volume1/file", str(destination))],
                                   threading.Event(), lambda *a: None)
            self.assertEqual(destination.read_bytes(), b"existing")
            self.assertEqual(list(Path(folder).iterdir()), [destination])

    def test_cancel_does_not_publish(self):
        channel = Channel(archive_bytes([("volume1/file", b"data")]))
        ssh = SimpleNamespace(exec_command=lambda *a, **k: (None, SimpleNamespace(channel=channel), None))
        stop = threading.Event()
        stop.set()
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(RuntimeError):
                download_tar_batch(ssh, [(0, "/volume1/file", str(Path(folder) / "file"))],
                                   stop, lambda *a: None)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_batches_are_bounded_and_cover_each_file(self):
        pairs = [(f"/volume1/file{i}", f"file{i}") for i in range(500)]
        batches = build_download_batches(pairs)
        self.assertTrue(all(len(batch) <= 64 for batch in batches))
        self.assertEqual(sorted(index for batch in batches for index, _, _ in batch), list(range(500)))
        with self.assertRaises(ValueError):
            build_download_batches([("/volume1/../etc/passwd", "file")])


if __name__ == "__main__":
    unittest.main()
