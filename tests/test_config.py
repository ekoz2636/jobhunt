import tempfile
import unittest
from pathlib import Path

from jobhunt.config import load
from jobhunt.sources import SOURCES

ROOT = Path(__file__).resolve().parent.parent


class ConfigTest(unittest.TestCase):
    def test_load_reads_values_and_derives_paths(self):
        cfg = load(ROOT / "config.example.toml")
        self.assertEqual(cfg.salary_min_usd_month, 3000)
        self.assertEqual(cfg.employment, ("full_time", "contract"))
        self.assertEqual(cfg.llm_model, "sonnet")
        self.assertEqual(cfg.llm_effort, "medium")
        self.assertEqual(cfg.llm_batch_size, 8)
        self.assertEqual(cfg.llm_max_batches, 10)
        self.assertEqual(cfg.llm_parallel, 3)
        self.assertEqual(cfg.db_path, ROOT / "var" / "jobhunt.sqlite3")
        self.assertEqual(len(cfg.sources), 22)
        self.assertEqual(set(cfg.sources) - set(SOURCES), set())  # every name is a registered source
        self.assertEqual(cfg.telegram_channels, ("remote_php_jobs",))
        self.assertEqual(cfg.allowed_countries, ("Georgia", "Armenia"))
        self.assertEqual((cfg.min_fit, cfg.europe_penalty), (40, 20))
        self.assertEqual(cfg.drop_rules, ())  # the rules are on trial
        self.assertFalse(hasattr(cfg, "home"))

    def test_config_without_threshold_and_penalty_has_neither(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write_config(d, False)
            text = path.read_text(encoding="utf-8")
            path.write_text("\n".join(l for l in text.splitlines() if not l.startswith(("min_fit", "europe_penalty"))),
                            encoding="utf-8")
            cfg = load(path)
        self.assertEqual((cfg.min_fit, cfg.europe_penalty), (0, 0))

    def test_config_without_parallel_batches_asks_one_at_a_time(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write_config(d, False)
            text = path.read_text(encoding="utf-8")
            path.write_text(text.replace("parallel_batches = 3", ""), encoding="utf-8")
            self.assertEqual(load(path).llm_parallel, 1)

    def test_config_that_still_has_home_loads(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write_config(d, False)
            path.write_text('home = "Lisbon (UTC+0)"\n' + path.read_text(encoding="utf-8"), encoding="utf-8")
            self.assertFalse(hasattr(load(path), "home"))

    def test_telegram_channels_are_read_as_a_tuple(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write_config(d, False)
            text = "\n".join(l for l in path.read_text(encoding="utf-8").splitlines() if not l.startswith("telegram_channels"))
            path.write_text('telegram_channels = ["remote_php_jobs", "other_channel"]\n' + text, encoding="utf-8")
            self.assertEqual(load(path).telegram_channels, ("remote_php_jobs", "other_channel"))

    def test_config_without_telegram_channels_has_none(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write_config(d, False)
            text = path.read_text(encoding="utf-8")
            path.write_text("\n".join(l for l in text.splitlines() if not l.startswith("telegram_channels")),
                            encoding="utf-8")
            self.assertEqual(load(path).telegram_channels, ())

    def test_config_without_allowed_countries_checks_no_geography(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write_config(d, False)
            text = path.read_text(encoding="utf-8")
            path.write_text("\n".join(l for l in text.splitlines() if not l.startswith("allowed_countries")),
                            encoding="utf-8")
            self.assertEqual(load(path).allowed_countries, ())

    def write_config(self, directory, with_export_days):
        text = (ROOT / "config.example.toml").read_text(encoding="utf-8")
        text = "\n".join(l for l in text.splitlines() if not l.startswith("export_days"))
        if with_export_days:
            text = "export_days = 30\n" + text
        path = Path(directory) / "config.toml"
        path.write_text(text + "\n", encoding="utf-8")
        return path

    def test_config_without_export_days_loads(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(load(self.write_config(d, False)).salary_min_usd_month, 3000)
        self.assertNotIn("export_days", (ROOT / "config.example.toml").read_text(encoding="utf-8"))

    def test_config_that_still_has_export_days_loads(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = load(self.write_config(d, True))
        self.assertEqual(cfg.salary_min_usd_month, 3000)
        self.assertFalse(hasattr(cfg, "export_days"))
