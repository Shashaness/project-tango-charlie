"""Credential precedence, process isolation and redacted setup failures."""

import os
import subprocess
import sys
import tempfile
import traceback
import unittest
from pathlib import Path
from unittest.mock import patch

from distributed.cognition_credentials import CredentialError, consume_openai_credential


class CognitionCredentialTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.external = Path(folder.name) / "bob.env"
        context = patch.dict(os.environ, {}, clear=True)
        context.start()
        self.addCleanup(context.stop)

    def test_inherited_value_takes_precedence_and_does_not_reach_children(self):
        os.environ["OPENAI_API_KEY"] = "synthetic-canary"
        credential = consume_openai_credential(self.external)
        self.assertEqual(credential.for_provider(), "synthetic-canary")
        self.assertNotIn("synthetic-canary", repr(credential))
        subprocess.run(
            [sys.executable, "-B", "-c", "import os; assert 'OPENAI_API_KEY' not in os.environ"],
            check=True,
        )

    def test_explicit_file_and_no_discovery(self):
        self.external.write_bytes(b"\xef\xbb\xbf# sample\r\nOPENAI_API_KEY='synthetic-canary'\r\n")
        self.assertEqual(
            consume_openai_credential(self.external).for_provider(), "synthetic-canary"
        )
        self.assertNotIn("OPENAI_API_KEY", os.environ)
        self.external.rename(self.external.with_name(".env"))
        cwd = Path.cwd()
        try:
            os.chdir(self.external.parent)
            with self.assertRaises(CredentialError):
                consume_openai_credential()
        finally:
            os.chdir(cwd)
        with self.assertRaisesRegex(CredentialError, "Could not read"):
            consume_openai_credential(self.external)

    def test_tilde_expands_to_the_runtime_home_directory(self):
        home = self.external.parent
        profile = home / ".ptc"
        profile.mkdir()
        (profile / "ptc.env").write_text("OPENAI_API_KEY=synthetic-canary", encoding="utf-8")
        with patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}):
            credential = consume_openai_credential("~/.ptc/ptc.env")
        self.assertEqual(credential.for_provider(), "synthetic-canary")
        self.assertNotIn("OPENAI_API_KEY", os.environ)

    def test_empty_inherited_key_does_not_fall_back(self):
        self.external.write_text("OPENAI_API_KEY=synthetic-canary", encoding="utf-8")
        os.environ["OPENAI_API_KEY"] = ""
        with self.assertRaises(CredentialError):
            consume_openai_credential(self.external)

    def test_invalid_file_errors_exclude_contents_and_path(self):
        for contents in (
            b"OPENAI_API_KEY=replace-with-private-openai-api-key",
            b"OPENAI_API_KEY='synthetic-canary",
            b"OPENAI_API_KEY=synthetic-canary\nOPENAI_API_KEY=another",
            b"unrecognized=synthetic-canary",
            b"\xffsynthetic-canary",
        ):
            with self.subTest():
                self.external.write_bytes(contents)
                try:
                    consume_openai_credential(self.external)
                except CredentialError as error:
                    self.assertNotIn("synthetic-canary", traceback.format_exc())
                    self.assertNotIn(str(self.external), str(error))
                else:
                    self.fail("Unexpectedly accepted invalid credential configuration")

    def test_repository_file_is_not_a_credential_source(self):
        with self.assertRaisesRegex(CredentialError, "outside the repository"):
            consume_openai_credential("examples/bob.env.example")
