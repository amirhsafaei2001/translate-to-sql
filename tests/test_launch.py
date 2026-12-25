"""The launcher, without the network. Installing from nothing is tested by hand: reports/step-08.md"""

import contextlib
import io
import json
import os
import socket
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import launch

os.environ["TRANSLATE_TO_SQL_LANGUAGE"] = "fa"
from translate_to_sql.config import ConfigError, load
from tests.test_api import ApiCase

ROOT = Path(launch.__file__).resolve().parent


class Installing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "پوشهٔ من (1)"
        self.root.mkdir()
        (self.root / "requirements.txt").write_text("fastapi==1\n")
        self.commands = []

    def run_command(self, command, **_):
        """Stands in for pip and venv: creates what they would create."""
        self.commands.append(command)
        if "venv" in command:
            launch.python_in(self.root).parent.mkdir(parents=True, exist_ok=True)
            launch.python_in(self.root).write_text("")
        return self.result

    def install(self, code=0):
        self.result = type("Done", (), {"returncode": code, "stdout": "site\n", "stderr": "boom"})()
        with patch.object(launch.subprocess, "run", self.run_command):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                launch.install(self.root)
        return output.getvalue()

    def pip_calls(self):
        return [c for c in self.commands if "pip" in c]

    def test_installs_once_and_again_only_when_the_list_changes(self):
        self.install()
        self.assertEqual(len(self.pip_calls()), 1)
        self.install()
        self.assertEqual(len(self.pip_calls()), 1)
        (self.root / "requirements.txt").write_text("fastapi==2\n")
        self.install()
        self.assertEqual(len(self.pip_calls()), 2)

    def test_a_failed_install_is_explained_and_tried_again_next_time(self):
        with self.assertRaisesRegex(launch.Stop, "[آ-ی]"):
            self.install(code=1)
        self.assertFalse((self.root / ".venv" / launch.STAMP).exists())
        self.install()
        self.assertTrue((self.root / ".venv" / launch.STAMP).exists())

    def test_a_moved_folder_repairs_itself_without_reinstalling(self):
        self.install()
        packages = self.root / ".venv" / "Lib" / "site-packages"
        packages.mkdir(parents=True)
        (packages / "translate_to_sql.pth").write_text("/old/place/src\n")
        self.install()
        path = (packages / "translate_to_sql.pth").read_text(encoding="utf-8").strip()
        self.assertEqual(Path(path), self.root / "src")
        self.assertEqual(len(self.pip_calls()), 1)

    def test_old_python_is_explained(self):
        with patch.object(launch.sys, "version_info", (3, 11, 9)):
            with self.assertRaisesRegex(launch.Stop, "3.12"):
                launch.check_python()


class ChoosingDatabase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.config = self.folder / "config.toml"

    def test_a_file_given_on_the_command_line_is_remembered(self):
        mine = self.folder / "داده من.db"
        with closing(sqlite3.connect(mine)) as db:
            db.execute("CREATE TABLE t (x)")
        self.config.write_text("preview = false\ntables = ['old']\nhidden_columns = ['old.x']\n")
        launch.choose_database(self.config, str(mine))
        settings = load(self.config)
        self.assertEqual(settings.database, mine.resolve())
        self.assertFalse(settings.preview)
        # Table names of the previous database would close the new one.
        self.assertEqual((settings.tables, settings.hidden_columns), ((), ()))

    def test_a_postgres_address_is_remembered_without_a_password(self):
        launch.choose_database(self.config, "postgresql://reader@localhost/shop")
        self.assertEqual(load(self.config).database, "postgresql://reader@localhost/shop")
        for wrong in ("postgresql://reader:secret@localhost/shop", "postgresql://r@h/s?options=x"):
            with self.assertRaisesRegex(ConfigError, "[آ-ی]"):
                launch.choose_database(self.config, wrong)
        self.assertNotIn("secret", self.config.read_text(encoding="utf-8"))

    def test_a_wrong_file_changes_nothing(self):
        text = self.folder / "notes.txt"
        text.write_text("hello")
        for path in (text, self.folder / "missing.db", self.folder):
            with self.subTest(path), self.assertRaisesRegex(launch.Stop, "[آ-ی]"):
                launch.choose_database(self.config, str(path))
        self.assertFalse(self.config.exists())

    def test_the_sample_is_built_only_when_it_is_the_chosen_database(self):
        with patch.object(launch, "language", return_value="fa"):
            launch.prepare_sample(self.config)
        sample = self.folder / "data" / "shop.db"
        self.assertTrue(sample.exists())
        sample.unlink()
        self.config.write_text('database = "other.db"')
        launch.prepare_sample(self.config)
        self.assertFalse(sample.exists())


    def test_the_first_sample_is_in_the_users_language(self):
        with patch.object(launch, "language", return_value="en"):
            launch.prepare_sample(self.config)
        self.assertEqual(load(self.config).database.name, "shop-en.db")
        self.assertTrue(load(self.config).database.exists())


class Running(ApiCase):
    def test_a_second_start_finds_the_running_app(self):
        self.assertTrue(launch.already_running(self.port))
        with socket.create_server(("127.0.0.1", 0)) as other:
            self.assertFalse(launch.already_running(other.getsockname()[1]))
        self.assertFalse(launch.already_running(9))

    def test_check_says_what_to_do_about_ollama(self):
        for found, words in ((None, "نصب"), ("ollama", "اجرا کنید")):
            with patch("translate_to_sql.service.find_ollama", return_value=found):
                self.service.settings = self.service.settings.__class__(
                    **vars(self.service.settings) | {"ollama_url": "http://127.0.0.1:9"}
                )
                message = self.service.health().checks[1].message
                self.assertIn(words, message)


class Files(unittest.TestCase):
    def test_mcp_configuration_has_real_absolute_paths(self):
        entry = json.loads(launch.mcp_configuration(ROOT))["mcpServers"]["translate-to-sql"]
        self.assertTrue(Path(entry["command"]).is_absolute())
        self.assertEqual(entry["args"][-2:], ["-m", "translate_to_sql.mcp_server"])

    def test_line_endings_and_names_the_shells_need(self):
        self.assertNotRegex((ROOT / "start.sh").read_bytes(), rb"\r")
        self.assertTrue((ROOT / "start.sh").read_bytes().startswith(b"#!/bin/sh\n"))
        batch = (ROOT / "start.bat").read_bytes()
        self.assertEqual(batch.count(b"\n"), batch.count(b"\r\n"))
        batch.decode("ascii")  # cmd misreads other text before chcp takes effect


if __name__ == "__main__":
    unittest.main()
