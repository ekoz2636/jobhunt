import tempfile
import unittest
from pathlib import Path

from jobhunt.config import load
from jobhunt.filters import SettingsError
from jobhunt.sources import SOURCES
from tests.fakes import ROOT


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.dir = Path(self._dir.name)

    def write(self, drop=(), extra=""):
        """The example files as config.toml and filters.toml, without the config lines that start with `drop`."""
        text = (ROOT / "config.example.toml").read_text(encoding="utf-8")
        kept = [l for l in text.splitlines() if not (drop and l.startswith(tuple(drop)))]
        path = self.dir / "config.toml"
        path.write_text(extra + "\n".join(kept) + "\n", encoding="utf-8")
        filters = (ROOT / "filters.example.toml").read_text(encoding="utf-8")
        (self.dir / "filters.toml").write_text(filters, encoding="utf-8")
        return path

    def test_load_reads_values_and_derives_paths(self):
        cfg = load(ROOT / "config.example.toml", ROOT / "filters.example.toml")
        self.assertEqual((cfg.llm_model, cfg.llm_effort), ("sonnet", "medium"))
        self.assertEqual((cfg.llm_batch_size, cfg.llm_max_batches, cfg.llm_parallel), (8, 10, 3))
        self.assertEqual(cfg.db_path, ROOT / "var" / "jobhunt.sqlite3")
        self.assertEqual(len(cfg.sources), 22)
        self.assertEqual(set(cfg.sources) - set(SOURCES), set())  # every name is a registered source
        self.assertEqual(cfg.telegram_channels, ("remote_php_jobs",))
        self.assertEqual(cfg.salary_min_usd_month, 3000)

    def test_filters_stand_next_to_the_config(self):
        self.assertEqual(load(self.write()).allowed_countries, ("Georgia", "Armenia"))

    def test_missing_filters_file_says_what_to_copy(self):
        path = self.write()
        (self.dir / "filters.toml").unlink()
        with self.assertRaisesRegex(SettingsError, "filters.example.toml"):
            load(path)

    def test_a_filter_left_in_the_config_is_an_error(self):
        with self.assertRaisesRegex(SettingsError, "belong in filters.toml now: min_fit"):
            load(self.write(extra="min_fit = 40\n"))

    def test_optional_settings_have_defaults(self):
        cfg = load(self.write(drop=("parallel_batches", "telegram_channels")))
        self.assertEqual((cfg.llm_parallel, cfg.telegram_channels), (1, ()))

    def test_old_unused_keys_do_no_harm(self):
        load(self.write(extra="export_days = 30\n"))


if __name__ == "__main__":
    unittest.main()
