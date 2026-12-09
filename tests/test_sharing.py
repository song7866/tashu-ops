import contextlib
import io
import json
import subprocess
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from scripts import sharing


class EmailTests(unittest.TestCase):
    def test_exact_email_list_deduplicates_without_broadening(self):
        self.assertEqual(sharing.parse_emails(["Alice@example.com, bob+demo@example.org", "alice@example.com"]),
                         ["Alice@example.com", "bob+demo@example.org"])

    def test_empty_wildcard_or_malformed_address_rejected(self):
        for value in ("", "  , ", "*@example.com", "alice@*", "--url", "alice@localhost",
                      "Alice <alice@example.com>", ".alice@example.com", "alice..x@example.com",
                      "alice@example.com --url https://example.org"):
            with self.subTest(value=value), self.assertRaises(sharing.ShareError):
                sharing.parse_emails([value])

    def test_too_many_addresses_rejected(self):
        with self.assertRaises(sharing.ShareError):
            sharing.parse_emails([",".join(f"user{i}@example.com" for i in range(21))])

    def test_command_always_contains_each_allowlist_and_fixed_local_origin(self):
        cmd = sharing.build_command("/tool/cloudflared", ["a@example.com,b@example.com"])
        self.assertEqual(cmd, ["/tool/cloudflared", "tunnel", "--url", "http://127.0.0.1:8766",
                               "--http-host-header", "localhost:8766",
                               "--allowed-mail", "a@example.com", "--allowed-mail", "b@example.com"])
        with self.assertRaises(sharing.ShareError):
            sharing.build_command("/tool/cloudflared", [])

    def test_log_redaction_handles_case(self):
        self.assertEqual(sharing.redact("ERR rejected A@EXAMPLE.COM", ["a@example.com"]),
                         "ERR rejected [허용된 이메일]")

    def test_public_command_is_explicit_and_keeps_fixed_origin(self):
        self.assertEqual(sharing.build_command("/tool/cloudflared", [], public=True),
                         ["/tool/cloudflared", "tunnel", "--url", "http://127.0.0.1:8766",
                          "--http-host-header", "localhost:8766"])
        with self.assertRaises(sharing.ShareError):
            sharing.build_command("/tool/cloudflared", ["a@example.com"], public=True)


class ToolReadinessTests(unittest.TestCase):
    def test_unsupported_binary_does_not_open_public_fallback(self):
        response = subprocess.CompletedProcess([], 0, "--url --http-host-header", "")
        with patch.object(sharing.subprocess, "run", return_value=response):
            with self.assertRaisesRegex(sharing.ShareError, "이메일 제한"):
                sharing.check_capabilities("/tool/cloudflared")

    def test_required_capabilities(self):
        response = subprocess.CompletedProcess([], 0, "--allowed-mail --http-host-header", "")
        with patch.object(sharing.subprocess, "run", return_value=response) as run:
            sharing.check_capabilities("/tool/cloudflared")
        self.assertEqual(run.call_args.args[0], ["/tool/cloudflared", "tunnel", "--help"])

    def test_tool_timeout_fails_closed(self):
        with patch.object(sharing.subprocess, "run", side_effect=subprocess.TimeoutExpired([], 15)):
            with self.assertRaises(sharing.ShareError):
                sharing.check_capabilities("/tool/cloudflared")

    def test_public_mode_still_requires_host_support(self):
        response = subprocess.CompletedProcess([], 0, "--http-host-header", "")
        with patch.object(sharing.subprocess, "run", return_value=response):
            sharing.check_capabilities("/tool/cloudflared", require_email=False)
        response = subprocess.CompletedProcess([], 0, "--url", "")
        with patch.object(sharing.subprocess, "run", return_value=response):
            with self.assertRaises(sharing.ShareError):
                sharing.check_capabilities("/tool/cloudflared", require_email=False)

    def response(self, data, status=200):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.status = status
        response.read.return_value = json.dumps(data).encode()
        return response

    def test_correct_local_health(self):
        data = {"status": "ok", "modelEndpoint": "/api/predictions", "version": "0.6", "keyConfigured": True}
        opener = Mock()
        opener.open.return_value = self.response(data)
        with patch.object(sharing, "build_opener", return_value=opener):
            self.assertEqual(sharing.check_server(), data)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8766/api/health")
        self.assertEqual(request.get_header("Host"), "localhost:8766")

    def test_wrong_app_or_missing_key_fails_closed(self):
        for data in ({"status": "ok"}, {"status": "ok", "modelEndpoint": "/api/predictions",
                                        "version": "0.6", "keyConfigured": False}):
            opener = Mock()
            opener.open.return_value = self.response(data)
            with patch.object(sharing, "build_opener", return_value=opener):
                with self.assertRaises(sharing.ShareError):
                    sharing.check_server()

    def test_redirect_is_not_allowed(self):
        self.assertIsNone(sharing.NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://example.org"))
        opener = Mock()
        opener.open.side_effect = HTTPError("http://127.0.0.1:8766/api/health", 302, "Found", {}, None)
        with patch.object(sharing, "build_opener", return_value=opener):
            with self.assertRaises(sharing.ShareError):
                sharing.check_server()

    def test_check_mode_never_starts_tunnel(self):
        with patch.object(sharing, "find_binary", return_value="/tool/cloudflared"), \
             patch.object(sharing, "check_capabilities"), patch.object(sharing, "check_server"), \
             patch.object(sharing, "run_tunnel") as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sharing.main(["--check", "--email", "a@example.com"]), 0)
        run.assert_not_called()

    def test_check_mode_needs_no_email_and_does_not_prompt(self):
        with patch.object(sharing, "find_binary", return_value="/tool/cloudflared"), \
             patch.object(sharing, "check_capabilities"), patch.object(sharing, "check_server"), \
             patch("builtins.input") as prompt, patch.object(sharing, "run_tunnel") as run, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sharing.main(["--check"]), 0)
        prompt.assert_not_called()
        run.assert_not_called()

    def test_shutdown_signals_only_owned_process_group(self):
        process = Mock(pid=23456)
        process.poll.return_value = None
        with patch.object(sharing.os, "killpg") as kill:
            sharing.stop_owned(process)
        kill.assert_called_once_with(23456, sharing.signal.SIGTERM)
        process.wait.assert_called_once_with(timeout=5)

    def test_finished_tunnel_never_signals_a_process(self):
        process = Mock()
        process.poll.return_value = 0
        with patch.object(sharing.os, "killpg") as kill:
            sharing.stop_owned(process)
        kill.assert_not_called()

    def test_no_email_never_starts_tunnel(self):
        with patch.object(sharing.sys.stdin, "isatty", return_value=False), \
             patch.object(sharing, "run_tunnel") as run, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sharing.main([]), 1)
        run.assert_not_called()

    def test_public_mode_needs_no_email_and_never_prompts(self):
        with patch.object(sharing, "find_binary", return_value="/tool/cloudflared"), \
             patch.object(sharing, "check_capabilities") as capabilities, \
             patch.object(sharing, "check_server") as server, patch("builtins.input") as prompt, \
             patch.object(sharing, "run_tunnel", return_value=0) as run:
            self.assertEqual(sharing.main(["--public"]), 0)
        prompt.assert_not_called()
        capabilities.assert_called_once_with("/tool/cloudflared", require_email=False)
        server.assert_called_once()
        run.assert_called_once_with(sharing.build_command("/tool/cloudflared", [], public=True),
                                    [], public=True)

    def test_public_check_never_starts_tunnel(self):
        with patch.object(sharing, "find_binary", return_value="/tool/cloudflared"), \
             patch.object(sharing, "check_capabilities"), patch.object(sharing, "check_server"), \
             patch.object(sharing, "run_tunnel") as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sharing.main(["--public", "--check"]), 0)
        run.assert_not_called()

    def test_public_and_email_arguments_are_mutually_exclusive(self):
        with patch.object(sharing, "run_tunnel") as run, \
             contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            sharing.main(["--public", "--email", "a@example.com"])
        self.assertEqual(error.exception.code, 2)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
