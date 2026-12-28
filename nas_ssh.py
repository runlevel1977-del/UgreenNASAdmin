# -*- coding: utf-8 -*-
"""Wiederverwendbare SSH-Sitzung für kurze Befehle (run_ssh_cmd). Langläufer (Download/Upload) nutzen eigene Verbindungen."""

from __future__ import annotations

import base64
from collections import deque
import hashlib
import io
import os
import posixpath
import stat
import re
import shlex
import threading
import tempfile
import uuid
from dataclasses import dataclass
from typing import Callable, Optional
import time

from ugreen_app.local_publish import publish_new_file
from ugreen_app.root_runtime import ROOT_RUNTIME_DIR, private_runtime_directory_code
from ugreen_app.ssh_host_keys import (
    HostKeyChangedError,
    HostKeyRejectedError,
    is_host_key_error,
    prepare_ssh_client,
    set_store_path as set_host_keys_store_path,
)

_paramiko_mod = None


def _atomic_root_write_code(path: str, mode: int, data_code: str) -> str:
    """Publish through pinned parent/staging handles; never reopen checked paths."""
    if not path.startswith("/") or path == "/" or posixpath.normpath(path) != path:
        raise ValueError("Canonical absolute root file path required")
    private = path.startswith(ROOT_RUNTIME_DIR + "/")
    if private and posixpath.dirname(path) != ROOT_RUNTIME_DIR:
        raise ValueError("Bundled helper files must be direct children of the private runtime directory")
    if private:
        prepare = private_runtime_directory_code(keep_open=True) + "parent = _ugreen_runtime_fd\n"
    else:
        prepare = (
            "def check_root_parent(fd):\n"
            "    info = os.fstat(fd)\n"
            + ("    if info.st_uid != 0 or info.st_mode & 0o022:\n"
               "        raise PermissionError('Untrusted system configuration directory')\n" if path.startswith('/etc/') else "    pass\n")
            +
            "flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW\n"
            "parent = os.open('/', flags)\n"
            "try:\n"
            "    check_root_parent(parent)\n"
            + f"    for component in {tuple(posixpath.dirname(path).strip('/').split('/')) if posixpath.dirname(path) != '/' else ()!r}:\n"
            "        child = os.open(component, flags, dir_fd=parent)\n"
            "        os.close(parent)\n"
            "        parent = child\n"
            "        check_root_parent(parent)\n"
            "except BaseException:\n"
            "    os.close(parent)\n"
            "    raise\n"
        )
    return "import base64,hashlib,os,stat,uuid\n" + prepare + (
        "staging = None\nstaging_fd = None\ncreated = False\ntry:\n"
        + "".join("    " + line + "\n" for line in data_code.splitlines())
        + f"    name = {posixpath.basename(path)!r}\n"
        "    try:\n"
        "        info = os.stat(name, dir_fd=parent, follow_symlinks=False)\n"
        "        if not stat.S_ISREG(info.st_mode):\n"
        "            raise ValueError('Refusing non-regular root destination')\n"
        "    except FileNotFoundError:\n"
        "        pass\n"
        "    staging = '.ugreen-root-' + uuid.uuid4().hex\n"
        "    os.mkdir(staging, 0o700, dir_fd=parent)\n"
        "    staging_fd = os.open(staging, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)\n"
        "    info = os.fstat(staging_fd)\n"
        "    if info.st_uid != 0 or info.st_mode & 0o077:\n"
        "        raise PermissionError('Unsafe root staging directory')\n"
        "    fd = os.open('payload', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=staging_fd)\n"
        "    created = True\n"
        "    with os.fdopen(fd, 'wb') as output:\n"
        "        output.write(data)\n"
        "        output.flush()\n"
        "        os.fchown(output.fileno(), 0, 0)\n"
        + f"        os.fchmod(output.fileno(), {mode})\n"
        "        os.fsync(output.fileno())\n"
        "    os.replace('payload', name, src_dir_fd=staging_fd, dst_dir_fd=parent)\n"
        "finally:\n"
        "    if staging_fd is not None:\n"
        "        if created:\n"
        "            try:\n"
        "                os.unlink('payload', dir_fd=staging_fd)\n"
        "            except FileNotFoundError:\n"
        "                pass\n"
        "        os.close(staging_fd)\n"
        "    if staging is not None:\n"
        "        try:\n"
        "            os.rmdir(staging, dir_fd=parent)\n"
        "        except FileNotFoundError:\n"
        "            pass\n"
        "    os.close(parent)\n"
    )


def _paramiko():
    global _paramiko_mod
    if _paramiko_mod is None:
        import paramiko as p

        _paramiko_mod = p
    return _paramiko_mod


def _decode_out(data: bytes) -> str:
    if not data:
        return ""
    return data.decode("utf-8", errors="replace")


def quote_remote_bash_lc(script: str) -> str:
    """Einfachquoting für bash -lc auf dem *Linux-NAS* — unabhängig vom Client-OS (Windows-shlex.quote ist für cmd.exe und zerstört sudo-Pipelines)."""
    return "'" + script.replace("'", "'\"'\"'") + "'"


@dataclass(frozen=True)
class SSHRunResult:
    output: str
    exit_code: int
    ok: bool
    timed_out: bool = False
    connection_error: bool = False


class SSHOutputLimitError(ValueError):
    """A short SSH command must not exhaust desktop memory."""


def _read_stdout_stderr_with_timeout(
    stdout, stderr, *, deadline: float | None, max_bytes=8*1024*1024, keep_tail: bool = False
) -> tuple[str, str]:
    ch = stdout.channel
    if not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ValueError("Positive SSH output limit required")
    out_chunks: deque[bytes] = deque()
    err_chunks: deque[bytes] = deque()
    total = 0
    history: deque[tuple[deque[bytes], bytes]] = deque()

    def receive(reader, chunks):
        nonlocal total
        chunk = reader(min(65536, max_bytes + 1 if keep_tail else max_bytes - total + 1))
        if not chunk:
            return
        chunks.append(chunk)
        total += len(chunk)
        if keep_tail:
            history.append((chunks, chunk))
            while total > max_bytes:
                oldest_list, oldest = history[0]
                excess = total - max_bytes
                if len(oldest) <= excess:
                    history.popleft()
                    oldest_list.popleft()
                    total -= len(oldest)
                else:
                    remaining = oldest[excess:]
                    oldest_list[0] = remaining
                    history[0] = (oldest_list, remaining)
                    total -= excess
        elif total > max_bytes:
            ch.close()
            raise SSHOutputLimitError(f"SSH output exceeded {max_bytes} bytes; command channel closed")

    while True:
        if deadline is not None and time.monotonic() > deadline:
            try:
                ch.close()
            except Exception:
                pass
            raise TimeoutError("SSH command timed out")
        if ch.recv_ready():
            receive(ch.recv, out_chunks)
        if ch.recv_stderr_ready():
            receive(ch.recv_stderr, err_chunks)
        if ch.exit_status_ready() and not ch.recv_ready() and not ch.recv_stderr_ready():
            break
        if not ch.recv_ready() and not ch.recv_stderr_ready():
            time.sleep(0.05)
    return _decode_out(b"".join(out_chunks)), _decode_out(b"".join(err_chunks))


class SSHManager:
    """Eine SSH-Verbindung pro Auth-Kontext, serialisiert mit Lock."""

    def __init__(self):
        self._client = None
        self._lock = threading.RLock()
        self._last_key: Optional[tuple] = None

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None
            self._last_key = None

    def close_best_effort(self) -> None:
        """Beim App-Exit: nicht ewig auf laufenden Befehl warten (Windows „keine Rückmeldung“)."""
        acquired = self._lock.acquire(timeout=0.15)
        try:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None
            self._last_key = None
        finally:
            if acquired:
                self._lock.release()

    def _ensure_client(
        self,
        host: str,
        user: str,
        password: str,
        *,
        ssh_port: int = 22,
        ssh_use_key: bool = False,
        ssh_key_path: str = "",
        ssh_key_passphrase: str = "",
    ) -> None:
        key = (
            host.strip(),
            user,
            password,
            int(ssh_port or 22),
            bool(ssh_use_key),
            (ssh_key_path or "").strip(),
            ssh_key_passphrase or "",
        )
        if self._client is not None and self._last_key == key:
            try:
                t = self._client.get_transport()
                if t is not None and t.is_active():
                    return
            except Exception:
                pass
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None
        pk = _paramiko()
        ssh = pk.SSHClient()
        prepare_ssh_client(ssh, host.strip(), int(ssh_port or 22))
        conn_kwargs = {
            "username": user,
            "password": password,
            "port": int(ssh_port or 22),
            "timeout": 12,
            "banner_timeout": 30,
            "auth_timeout": 30,
            "look_for_keys": False,
            "allow_agent": False,
            "compress": True,
        }
        key_path = (ssh_key_path or "").strip()
        if ssh_use_key and key_path:
            conn_kwargs["key_filename"] = key_path
            if ssh_key_passphrase:
                conn_kwargs["passphrase"] = ssh_key_passphrase
        try:
            ssh.connect(host.strip(), **conn_kwargs)
        except Exception as exc:
            if isinstance(exc, pk.BadHostKeyException):
                raise HostKeyChangedError.from_bad_host_key(
                    host.strip(), int(ssh_port or 22), exc
                ) from exc
            if is_host_key_error(exc):
                raise
            raise
        try:
            tr = ssh.get_transport()
            if tr is not None:
                # SSH-Idle-Timeouts vermeiden ⇒ weniger neue Sitzungen (= oft weniger NAS-„Login“-Meldungen).
                tr.set_keepalive(45)
        except Exception:
            pass
        self._client = ssh
        self._last_key = key

    def run_ex(
        self,
        host: str,
        user: str,
        password: str,
        cmd: str,
        *,
        ssh_port: int = 22,
        ssh_use_key: bool = False,
        ssh_key_path: str = "",
        ssh_key_passphrase: str = "",
        use_sudo: bool = False,
        command_timeout: int | None = 120,
        set_status: Optional[Callable[[str, object], None]] = None,
        connected_flag: bool = True,
        status_connected: Optional[str] = None,
        status_failed: Optional[str] = None,
        error_message_fmt: Optional[str] = None,
        timeout_message: Optional[str] = None,
        keep_tail: bool = False,
    ) -> SSHRunResult:
        """Führt Befehl aus; liefert Exit-Code. command_timeout: Sekunden, 0/None = unbegrenzt."""
        ok_msg = status_connected or "SSH verbunden"
        fail_msg = status_failed or "SSH Fehler"
        err_fmt = error_message_fmt or "Fehler bei SSH-Verbindung: {err}"
        to_msg = timeout_message or "SSH-Befehl abgebrochen (Timeout)."
        unlimited = command_timeout is None or int(command_timeout) <= 0
        deadline = None if unlimited else time.monotonic() + max(1, int(command_timeout))
        with self._lock:
            try:
                self._ensure_client(
                    host,
                    user,
                    password,
                    ssh_port=ssh_port,
                    ssh_use_key=ssh_use_key,
                    ssh_key_path=ssh_key_path,
                    ssh_key_passphrase=ssh_key_passphrase,
                )
                if set_status:
                    set_status(ok_msg, connected=connected_flag)
                if use_sudo:
                    inner = cmd
                    full = f"sudo -S bash -lc {quote_remote_bash_lc(inner)}"
                    stdin, stdout, stderr = self._client.exec_command(full)
                    stdin.write((password or "") + "\n")
                    stdin.flush()
                    try:
                        stdin.channel.shutdown_write()
                    except Exception:
                        pass
                else:
                    stdin, stdout, stderr = self._client.exec_command(cmd)
                    try:
                        stdin.close()
                    except Exception:
                        pass
                try:
                    decoded_out, decoded_err = _read_stdout_stderr_with_timeout(
                        stdout, stderr, deadline=deadline, keep_tail=keep_tail
                    )
                except SSHOutputLimitError as exc:
                    return SSHRunResult(output=str(exc), exit_code=-1, ok=False)
                except TimeoutError:
                    return SSHRunResult(
                        output=to_msg,
                        exit_code=-1,
                        ok=False,
                        timed_out=True,
                    )
                code = stdout.channel.recv_exit_status()
                if use_sudo and code == 0:
                    return SSHRunResult(output=decoded_out, exit_code=code, ok=True)
                combined = decoded_out + decoded_err
                return SSHRunResult(output=combined, exit_code=code, ok=(code == 0))
            except Exception as e:
                try:
                    self.close()
                except Exception:
                    pass
                if set_status:
                    set_status(fail_msg, connected=False)
                return SSHRunResult(
                    output=err_fmt.format(err=str(e)),
                    exit_code=-1,
                    ok=False,
                    connection_error=True,
                )

    def run(
        self,
        host: str,
        user: str,
        password: str,
        cmd: str,
        *,
        ssh_port: int = 22,
        ssh_use_key: bool = False,
        ssh_key_path: str = "",
        ssh_key_passphrase: str = "",
        use_sudo: bool = False,
        command_timeout: int | None = 120,
        set_status: Optional[Callable[[str, object], None]] = None,
        connected_flag: bool = True,
        status_connected: Optional[str] = None,
        status_failed: Optional[str] = None,
        error_message_fmt: Optional[str] = None,
        timeout_message: Optional[str] = None,
    ) -> str:
        """Führt Befehl aus. Bei sudo: Passwort über stdin an sudo -S (nicht in der Shell-Zeile)."""
        res = self.run_ex(
            host,
            user,
            password,
            cmd,
            ssh_port=ssh_port,
            ssh_use_key=ssh_use_key,
            ssh_key_path=ssh_key_path,
            ssh_key_passphrase=ssh_key_passphrase,
            use_sudo=use_sudo,
            command_timeout=command_timeout,
            set_status=set_status,
            connected_flag=connected_flag,
            status_connected=status_connected,
            status_failed=status_failed,
            error_message_fmt=error_message_fmt,
            timeout_message=timeout_message,
        )
        return res.output

    def pull_remote_file_via_exec(
        self,
        host: str,
        user: str,
        password: str,
        remote_posix_path: str,
        local_dest_path: str,
        *,
        ssh_port: int = 22,
        ssh_use_key: bool = False,
        ssh_key_path: str = "",
        ssh_key_passphrase: str = "",
        chunk_bytes: int = 1024 * 1024,
    ) -> None:
        """Datei ohne SFTP ziehen: gleiche Rechte wie Shell-SSH.

        Bei manchen NAS-Umgebungen ist SFTP chroot-gekoppelt; dann können Pfade unter
        /volume1 über SFTP fehlen oder leer wirken — `exec`/cat nutzt denselben
        Namensraum wie `run_ssh_cmd` / tar.
        """
        rp = str(remote_posix_path or "").strip()
        lp = os.path.abspath(str(local_dest_path or "").strip())
        if not rp:
            raise ValueError("remote_posix_path missing")
        if not lp:
            raise ValueError("local_dest_path missing")
        os.makedirs(os.path.dirname(lp) or ".", exist_ok=True)

        remote_cmd = f"/bin/cat {shlex.quote(rp)}"

        with self._lock:
            self._ensure_client(
                host, user, password, ssh_port=ssh_port, ssh_use_key=ssh_use_key,
                ssh_key_path=ssh_key_path, ssh_key_passphrase=ssh_key_passphrase,
            )
            stdin, stdout, stderr = self._client.exec_command(remote_cmd)
            staged = None
            try:
                stdin.close()
                fd, staged = tempfile.mkstemp(prefix=".ugreen-", suffix=".partial", dir=os.path.dirname(lp) or ".")
                written = 0
                with os.fdopen(fd, "wb") as stream:
                    while True:
                        chunk = stdout.read(max(8192, int(chunk_bytes)))
                        if not chunk:
                            break
                        stream.write(chunk)
                        written += len(chunk)
                error = stderr.read() or b""
                code = stdout.channel.recv_exit_status()
                if code != 0:
                    raise RuntimeError(error.decode("utf-8", errors="replace")[:900] or f"pull exit {code}")
                if not written or os.path.getsize(staged) != written:
                    raise RuntimeError("Downloaded file is empty or incomplete")
                publish_new_file(staged, lp)
            finally:
                stdout.channel.close()
                if staged is not None:
                    try:
                        os.unlink(staged)
                    except FileNotFoundError:
                        pass

    def _remote_home_for_sftp(self, login_user: str) -> str:
        """HOME per SSH (ohne sudo). Fallback /home/<user> bzw. /root — für SFTP-Chroots ohne /tmp."""
        try:
            stdin, stdout, stderr = self._client.exec_command("printf %s \"$HOME\"")
            try:
                stdin.close()
            except Exception:
                pass
            home = _decode_out(stdout.read()).strip()
            stdout.channel.recv_exit_status()
            if home.startswith("/"):
                return home
        except Exception:
            pass
        u = (login_user or "").strip()
        if u == "root":
            return "/root"
        return f"/home/{u}"

    def _write_remote_file_sudo_base64(
        self,
        password: str,
        local_bytes: bytes,
        rp_final: str,
        chmod_mode: str,
    ) -> tuple[bool, str]:
        """Ohne SFTP: denselben atomaren Root-Schreibweg mit Base64 verwenden."""
        b64 = base64.b64encode(local_bytes).decode("ascii")
        try:
            mode_oct = int(str(chmod_mode).strip(), 8)
        except ValueError:
            return False, "Invalid file mode"
        py_code = _atomic_root_write_code(
            rp_final, mode_oct, f"data = base64.b64decode({b64!r}, validate=True)"
        )
        return self._exec_root_write_code(password, py_code)

    def _exec_root_write_code(self, password: str, py_code: str) -> tuple[bool, str]:
        max_source = 16 * 1024 * 1024
        if len(py_code.encode("utf-8")) > max_source:
            return False, "Root transaction exceeds input limit"
        # Neither helper source nor configuration values belong in argv (ps,
        # /proc/*/cmdline and ordinary sudo command logs can expose them).
        # sudo may consume the password line, or leave it on stdin when a
        # timestamp/NOPASSWD rule is active. A fresh marker handles both cases.
        marker = "UGREEN_STDIN_" + uuid.uuid4().hex
        bootstrap = (
            "import base64,hashlib,sys\n"
            f"marker = {marker.encode('ascii')!r} + b'\\n'\n"
            "stream = sys.stdin.buffer\n"
            "for attempt in range(2):\n"
            "    line = stream.readline(65537)\n"
            "    if not line:\n"
            "        raise SystemExit('Missing root-write input')\n"
            "    if line == marker:\n"
            "        break\n"
            "else:\n"
            "    raise SystemExit('Missing root-write marker')\n"
            f"encoded = stream.read({((max_source + 2)//3)*4 + 1})\n"
            f"if len(encoded) > {((max_source + 2)//3)*4}:\n"
            "    raise SystemExit('Root-write input exceeds limit')\n"
            "source = base64.b64decode(encoded, validate=True)\n"
            f"if hashlib.sha256(source).hexdigest() != {hashlib.sha256(py_code.encode('utf-8')).hexdigest()!r}:\n"
            "    raise SystemExit('Incomplete root-write input')\n"
            "exec(compile(source, '<ugreen-root-write>', 'exec'))\n"
        )
        cmd = f"sudo -S -p '' /usr/bin/python3 -c {shlex.quote(bootstrap)}"
        stdin, stdout, stderr = self._client.exec_command(cmd)
        stdin.channel.settimeout(120)
        stdin.write((password or "") + "\n")
        stdin.write(marker + "\n")
        stdin.write(base64.b64encode(py_code.encode("utf-8")).decode("ascii"))
        stdin.flush()
        try:
            stdin.channel.shutdown_write()
        except Exception:
            pass
        try:
            decoded_out, decoded_err = _read_stdout_stderr_with_timeout(stdout, stderr, deadline=time.monotonic() + 120)
        except (TimeoutError, SSHOutputLimitError) as exc:
            return False, str(exc)
        code = stdout.channel.recv_exit_status()
        msg = (decoded_out + decoded_err).strip()
        if code != 0:
            return False, msg or f"exit {code}"
        return True, ""

    def write_remote_file_sudo(
        self,
        host: str,
        user: str,
        password: str,
        local_bytes: bytes,
        remote_final_path: str,
        *,
        chmod_mode: str = "644",
        ssh_port: int = 22,
        ssh_use_key: bool = False,
        ssh_key_path: str = "",
        ssh_key_passphrase: str = "",
    ) -> tuple[bool, str]:
        """Datei atomar als root veröffentlichen; SFTP-Staging oder Base64-Fallback."""
        rp_final = remote_final_path.strip()
        mode = str(chmod_mode).strip()
        if not posixpath.isabs(rp_final) or rp_final == "/" or "\x00" in rp_final:
            return False, "Absolute remote file path required"
        if not re.fullmatch(r"0?[0-7]{3}", mode):
            return False, "Invalid file mode (expected 000 through 777)"
        chmod_mode = mode
        with self._lock:
            try:
                self._ensure_client(
                    host,
                    user,
                    password,
                    ssh_port=ssh_port,
                    ssh_use_key=ssh_use_key,
                    ssh_key_path=ssh_key_path,
                    ssh_key_passphrase=ssh_key_passphrase,
                )
                home = self._remote_home_for_sftp(user)
                uid = uuid.uuid4().hex[:12]
                candidates = [
                    f"nas_admin_{uid}.upload",
                    f"{home}/.nas_admin_upload_{uid}.tmp",
                    f"/tmp/nas_admin_{uid}.tmp",
                ]
                tmp_abs: str | None = None
                staging_cand: str | None = None
                try:
                    sftp = self._client.open_sftp()
                except Exception:
                    return self._write_remote_file_sudo_base64(
                        password, local_bytes, rp_final, chmod_mode
                    )
                try:
                    for cand in candidates:
                        created = False
                        try:
                            with sftp.file(cand, "wx") as fh:
                                created = True
                                fh.chmod(0o600)
                                fh.write(local_bytes)
                            staging_cand = cand
                            if cand.startswith("/"):
                                tmp_abs = cand
                            else:
                                try:
                                    cwd = sftp.getcwd()
                                except Exception:
                                    cwd = None
                                if cwd:
                                    tmp_abs = posixpath.join(cwd, cand)
                                else:
                                    tmp_abs = posixpath.join(home, cand)
                            break
                        except OSError:
                            if created:
                                try:
                                    sftp.remove(cand)
                                except OSError:
                                    pass
                            continue
                finally:
                    try:
                        sftp.close()
                    except Exception:
                        pass

                if tmp_abs is None or staging_cand is None:
                    return self._write_remote_file_sudo_base64(
                        password, local_bytes, rp_final, chmod_mode
                    )

                data_code = (
                    f"source_fd = os.open({tmp_abs!r}, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)\n"
                    "with os.fdopen(source_fd, 'rb') as source:\n"
                    "    if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):\n"
                    "        raise ValueError('Staging source is not a regular file')\n"
                    + f"    data = source.read({len(local_bytes) + 1})\n"
                    + f"if hashlib.sha256(data).hexdigest() != {hashlib.sha256(local_bytes).hexdigest()!r}:\n"
                    "    raise ValueError('Staging content changed or upload incomplete')"
                )
                try:
                    return self._exec_root_write_code(
                        password, _atomic_root_write_code(rp_final, int(mode, 8), data_code)
                    )
                finally:
                    try:
                        cleanup_sftp = self._client.open_sftp()
                        try:
                            cleanup_sftp.remove(staging_cand)
                        finally:
                            cleanup_sftp.close()
                    except Exception:
                        pass
            except Exception as e:
                try:
                    self.close()
                except Exception:
                    pass
                return False, str(e)

    def run_root_transaction(self, host, user, password, source, **auth) -> tuple[bool, str]:
        """Send a reviewed root transaction through the bounded stdin bootstrap."""
        with self._lock:
            try:
                self._ensure_client(host, user, password, **auth)
                return self._exec_root_write_code(password, source)
            except Exception as exc:
                self.close()
                return False, str(exc)

    def write_remote_file_user(
        self,
        host: str,
        user: str,
        password: str,
        local_bytes: bytes,
        remote_path: str,
        *,
        ssh_port: int = 22,
        ssh_use_key: bool = False,
        ssh_key_path: str = "",
        ssh_key_passphrase: str = "",
        chmod_mode: str | None = None,
    ) -> tuple[bool, str]:
        """Schreibt per SFTP direkt (ohne sudo), wenn der Nutzer Schreibrechte hat."""
        rp = remote_path.strip()
        with self._lock:
            try:
                self._ensure_client(
                    host,
                    user,
                    password,
                    ssh_port=ssh_port,
                    ssh_use_key=ssh_use_key,
                    ssh_key_path=ssh_key_path,
                    ssh_key_passphrase=ssh_key_passphrase,
                )
                sftp = self._client.open_sftp()
                tmp = rp + ".ugreen-partial"
                try:
                    try:
                        sftp.remove(tmp)
                    except Exception:
                        pass
                    keep_mode = None
                    try:
                        keep_mode = stat.S_IMODE(sftp.stat(rp).st_mode)
                    except OSError:
                        keep_mode = None
                    f = sftp.file(tmp, "wb")
                    f.write(local_bytes)
                    f.flush()
                    if keep_mode is not None:
                        f.chmod(keep_mode)
                    elif chmod_mode and re.fullmatch(r"0?[0-7]{3}", chmod_mode):
                        f.chmod(int(chmod_mode, 8))
                    f.close()
                    renamed = False
                    rename_err = "rename failed"
                    try:
                        sftp.posix_rename(tmp, rp)
                        renamed = True
                    except Exception:
                        try:
                            sftp.rename(tmp, rp)
                            renamed = True
                        except Exception as rename_exc:
                            rename_err = str(rename_exc)
                    if not renamed:
                        try:
                            sftp.remove(tmp)
                        except Exception:
                            pass
                        return False, rename_err
                finally:
                    try:
                        sftp.close()
                    except Exception:
                        pass
                return True, ""
            except Exception as e:
                return False, str(e)
