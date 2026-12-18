import os
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from config.settings import _load_dotenv


class LoadDotenvTests(SimpleTestCase):
    def _write(self, content: str) -> Path:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".env", delete=False, encoding="utf-8")
        self.addCleanup(os.unlink, tmp.name)
        with tmp:
            tmp.write(content)
        return Path(tmp.name)

    def test_parses_lines_comments_quotes_and_export(self):
        path = self._write(
            "﻿# комментарий\n"
            "\n"
            "PLAIN=value\n"
            'QUOTED="значение с пробелами"\n'
            "SINGLE='single'\n"
            "export EXPORTED=42\n"
            "EMPTY=\n"
            "NO_EQUALS\n"
        )
        keys = ["PLAIN", "QUOTED", "SINGLE", "EXPORTED", "EMPTY", "NO_EQUALS"]
        with mock.patch.dict(os.environ):
            for key in keys:
                os.environ.pop(key, None)
            _load_dotenv(path)
            self.assertEqual(os.environ["PLAIN"], "value")
            self.assertEqual(os.environ["QUOTED"], "значение с пробелами")
            self.assertEqual(os.environ["SINGLE"], "single")
            self.assertEqual(os.environ["EXPORTED"], "42")
            self.assertNotIn("EMPTY", os.environ)
            self.assertNotIn("NO_EQUALS", os.environ)

    def test_does_not_override_existing_environment(self):
        path = self._write("KONVERTIK_TEST_VAR=from_file\n")
        with mock.patch.dict(os.environ, {"KONVERTIK_TEST_VAR": "from_env"}):
            _load_dotenv(path)
            self.assertEqual(os.environ["KONVERTIK_TEST_VAR"], "from_env")

    def test_missing_file_is_ignored(self):
        missing = Path(tempfile.gettempdir()) / "konvertik-no-such-file.env"
        self.assertFalse(missing.exists())
        _load_dotenv(missing)
