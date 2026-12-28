"""Check SSH root-write framing without executing remote code on Windows."""
import ast
import base64
import hashlib
import io
import shlex
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from nas_ssh import SSHManager


class RootWriteStdinTests(unittest.TestCase):
    def capture(self, source: str, password: str = "synthetic-password") -> tuple[str, str]:
        manager = SSHManager()
        channel = SimpleNamespace(
            shutdown_write=Mock(), settimeout=Mock(), recv_exit_status=lambda: 0,
            recv_ready=lambda: False, recv_stderr_ready=lambda: False,
            exit_status_ready=lambda: True,
        )
        incoming = io.StringIO()
        incoming.channel = channel
        outgoing = io.BytesIO()
        outgoing.channel = channel
        manager._client = Mock()
        manager._client.exec_command.return_value = incoming, outgoing, io.BytesIO()
        self.assertEqual(manager._exec_root_write_code(password, source), (True, ""))
        channel.shutdown_write.assert_called_once()
        return manager._client.exec_command.call_args.args[0], incoming.getvalue()

    def test_secrets_and_encoded_payload_are_absent_from_command(self) -> None:
        source = "synthetic fixture"
        command, payload = self.capture(source)
        encoded = base64.b64encode(source.encode()).decode()
        for value in ("synthetic-password", source, encoded):
            self.assertNotIn(value, command)
        self.assertTrue(payload.endswith(encoded))

    def test_payload_framing_with_and_without_consumed_password(self) -> None:
        source = "synthetic fixture"
        command, payload = self.capture(source)
        bootstrap = shlex.split(command)[-1]
        ast.parse(bootstrap)
        password, marker, encoded = payload.split("\n", 2)
        self.assertEqual(password, "synthetic-password")
        self.assertTrue(marker.startswith("UGREEN_STDIN_"))
        self.assertIn(repr((marker).encode("ascii")), bootstrap)
        for stream in (payload, marker + "\n" + encoded):
            lines = stream.split("\n", 2)
            self.assertEqual(base64.b64decode(lines[-1], validate=True), source.encode())

    def test_large_unicode_payload_and_digest(self) -> None:
        source = "Grüße\n" * 100_000
        command, payload = self.capture(source, "synthetic-ä'password")
        self.assertLess(len(command), 1500)
        decoded = base64.b64decode(payload.split("\n", 2)[-1], validate=True)
        self.assertEqual(decoded, source.encode("utf-8"))
        self.assertIn(hashlib.sha256(decoded).hexdigest(), shlex.split(command)[-1])

    def test_bootstrap_validates_before_remote_execution(self) -> None:
        command, _ = self.capture("synthetic fixture")
        tree = ast.parse(shlex.split(command)[-1])
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
        decode = next(node for node in calls if isinstance(node.func, ast.Attribute)
                      and node.func.attr == "b64decode")
        self.assertTrue(any(kw.arg == "validate" and isinstance(kw.value, ast.Constant)
                            and kw.value.value is True for kw in decode.keywords))
        execution = next(node for node in calls if isinstance(node.func, ast.Name)
                         and node.func.id == "exec")
        digest_check = next(node for node in ast.walk(tree) if isinstance(node, ast.If)
                            and any(isinstance(child, ast.Attribute) and child.attr == "hexdigest"
                                    for child in ast.walk(node.test)))
        self.assertLess(decode.lineno, digest_check.lineno)
        self.assertLess(digest_check.lineno, execution.lineno)
        self.assertTrue(any(isinstance(node, ast.Raise) for node in ast.walk(digest_check)))
        self.assertTrue(any(isinstance(node, ast.Raise) for node in ast.walk(tree)))

    def test_oversized_source_is_rejected_before_ssh(self) -> None:
        manager = SSHManager()
        manager._client = Mock()
        ok, message = manager._exec_root_write_code("", "x" * (16 * 1024 * 1024 + 1))
        self.assertFalse(ok)
        self.assertIn("limit", message)
        manager._client.exec_command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
