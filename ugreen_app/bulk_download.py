"""Stream batches of explicitly selected NAS files over SSH as tar archives."""

import os
import posixpath
import shlex
import socket
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable
from typing import Any

from ugreen_app.local_publish import publish_new_file


class IncompleteDownloadError(OSError):
    """The SSH archive ended before all selected files arrived."""


Progress = Callable[[int, str, int, int | None, bool], None]
Entry = tuple[int, str, str]


def build_download_batches(pairs: list[tuple[str, str]], workers: int = 3) -> list[list[Entry]]:
    """Distribute files across streams and bound the remote command length."""
    if not pairs:
        return []
    lanes: list[list[list[Entry]]] = []
    for lane in range(min(max(workers, 1), len(pairs))):
        batches: list[list[Entry]] = []
        batch: list[Entry] = []
        command_bytes = 0
        for index in range(lane, len(pairs), max(workers, 1)):
            remote, destination = pairs[index]
            if not remote.startswith("/") or "\0" in remote or posixpath.normpath(remote) != remote or remote == "/":
                raise ValueError(f"Ungültiger NAS-Pfad: {remote!r}")
            size = len(shlex.quote(remote.lstrip("/")).encode("utf-8")) + 1
            if size > 24000:
                raise ValueError(f"NAS-Pfad ist zu lang: {remote!r}")
            if batch and (len(batch) >= 64 or command_bytes + size > 24000):
                batches.append(batch)
                batch, command_bytes = [], 0
            batch.append((index, remote, destination))
            command_bytes += size
        if batch:
            batches.append(batch)
        lanes.append(batches)
    return [lane[i] for i in range(max(map(len, lanes))) for lane in lanes if i < len(lane)]


class _ChannelReader:
    """Read SSH stdout while draining stderr and waiting for actual channel EOF."""

    def __init__(self, channel: Any, stop: threading.Event) -> None:
        self.channel = channel
        self.stop = stop
        self.last_data = time.monotonic()
        self.errors = bytearray()
        self.channel.settimeout(0.2)

    def read(self, size: int = -1) -> bytes:
        if size == 0:
            return b""
        while True:
            if self.stop.is_set():
                raise RuntimeError("Download abgebrochen")
            if self.channel.recv_stderr_ready():
                data = self.channel.recv_stderr(65536)
                self.errors.extend(data[:max(0, 2048 - len(self.errors))])
                self.last_data = time.monotonic()
            try:
                data = self.channel.recv(min(size if size > 0 else 262144, 262144))
            except socket.timeout:
                if time.monotonic() - self.last_data > 120:
                    raise TimeoutError("SSH-Download ohne Fortschritt")
                continue
            if data:
                self.last_data = time.monotonic()
            return data

    def finish(self) -> None:
        while self.read(262144):
            pass
        while not self.channel.exit_status_ready():
            if self.stop.wait(0.01):
                raise RuntimeError("Download abgebrochen")
            if time.monotonic() - self.last_data > 120:
                raise TimeoutError("SSH-Status fehlt")
        status = self.channel.recv_exit_status()
        if status == -1:
            raise IncompleteDownloadError("SSH-Archivstatus fehlt")
        if status != 0:
            raise OSError(f"NAS-Archivtransfer exit {status}: {self.errors.decode(errors='replace')}")


def download_tar_batch(ssh: Any, entries: list[Entry], stop: threading.Event, report: Progress) -> None:
    """Stage selected files from one SSH stream and publish after a successful tar exit."""
    expected = {remote.lstrip("/"): (index, remote, dest) for index, remote, dest in entries}
    if len(expected) != len(entries):
        raise ValueError("Doppelte NAS-Pfade im Download")
    args = " ".join(shlex.quote(name) for name in expected)
    command = "tar -C / --no-recursion --hard-dereference -cf - -- " + args
    _stdin, stdout, _stderr = ssh.exec_command(command, timeout=30)
    channel = stdout.channel
    reader = _ChannelReader(channel, stop)
    staged: list[tuple[str, str, Entry, int]] = []
    seen: set[str] = set()
    try:
        try:
            with tarfile.open(fileobj=reader, mode="r|", bufsize=1024 * 1024) as archive:
                for member in archive:
                    if member.name not in expected or member.name in seen or not member.isfile():
                        raise ValueError(f"Unerwarteter NAS-Archiveintrag: {member.name!r}")
                    seen.add(member.name)
                    entry = expected[member.name]
                    index, remote, destination = entry
                    parent = os.path.dirname(destination) or "."
                    os.makedirs(parent, exist_ok=True)
                    fd, temporary = tempfile.mkstemp(prefix=".ugreen-", suffix=".partial", dir=parent)
                    staged.append((temporary, destination, entry, member.size))
                    report(index, remote, 0, member.size, False)
                    received = 0
                    last_update = 0.0
                    with os.fdopen(fd, "wb", buffering=1024 * 1024) as output:
                        source = archive.extractfile(member)
                        if source is None:
                            raise IncompleteDownloadError(f"Keine Dateidaten: {remote}")
                        with source:
                            while chunk := source.read(1024 * 1024):
                                if stop.is_set():
                                    raise RuntimeError("Download abgebrochen")
                                output.write(chunk)
                                received += len(chunk)
                                now = time.monotonic()
                                if now - last_update >= 0.1:
                                    report(index, remote, received, member.size, False)
                                    last_update = now
                    if received != member.size:
                        raise IncompleteDownloadError(f"Unvollständige Datei: {remote}")
                    report(index, remote, received, member.size, False)
        except (tarfile.ReadError, tarfile.StreamError, EOFError) as exc:
            raise IncompleteDownloadError("Unvollständiger SSH-Archivstrom") from exc
        reader.finish()
        if seen != set(expected):
            raise IncompleteDownloadError("NAS-Archiv enthält nicht alle ausgewählten Dateien")
        if stop.is_set():
            raise RuntimeError("Download abgebrochen")
        for temporary, destination, (index, remote, _), size in staged:
            publish_new_file(temporary, destination)
            report(index, remote, size, size, True)
    finally:
        channel.close()
        for temporary, _, _, _ in staged:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
