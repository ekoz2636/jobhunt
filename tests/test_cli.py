import io
import tempfile
import unittest
from contextlib import redirect_stderr
from dataclasses import replace
from pathlib import Path
from unittest import mock

from jobhunt import __main__ as cli
from jobhunt.store import Store
from tests.fakes import ROOT, FakeHttp
from tests.test_pipeline import NOW, Base, boom, good_runner, php, src


class CliTest(Base):
    def config_file(self) -> Path:
        # a config.toml in the temp dir: root-relative paths follow it, the CV path is overridden by text
        text = (ROOT / "config.example.toml").read_text(encoding="utf-8")
        lines = [l if not l.startswith("cv_path") else f'cv_path = "{self.cv}"' for l in text.splitlines()]
        path = self.dir / "config.toml"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        filters = (ROOT / "filters.example.toml").read_text(encoding="utf-8")
        (self.dir / "filters.toml").write_text(filters, encoding="utf-8")
        return path

    def main(self, *argv, **kw):
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stderr(err):
            try:
                code = cli.main(list(argv), out=out, **kw)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_no_subcommand_and_unknown_subcommand_exit_2_with_usage(self):
        for argv in ((), ("frobnicate",)):
            code, out, err = self.main(*argv)
            self.assertEqual(code, 2)
            self.assertIn("usage", err)

    def test_missing_config_is_one_line_and_code_2(self):
        code, out, err = self.main("run", "--config", str(self.dir / "nope.toml"))
        self.assertEqual(code, 2)
        self.assertEqual(len((out + err).strip().splitlines()), 1)
        self.assertIn("Settings file not found", out + err)

    def test_run_prints_summary_and_returns_0(self):
        path = self.config_file()
        self.store.close()
        code, out, err = self.main("run", "--config", str(path), "--no-notify", "--max-batches", "3",
                                   http=FakeHttp({}), runner=good_runner, now=NOW,
                                   sources={name: src(php(name)) if name == "hn" else src() for name in
                                            ("himalayas", "hn", "larajobs", "jobicy", "workingnomads", "wwr",
                                             "jobspresso", "remoteok", "remotive")})
        self.store = Store(":memory:")
        self.assertEqual(code, 0)
        self.assertIn("hn: 1", out)
        self.assertIn("himalayas: 0", out)
        self.assertIn("File: ", out)

    def test_rules_prints_the_report_and_changes_nothing(self):
        path = self.config_file()
        self.store.add(php("1"), "ready", "", "2026-12-23T04:30:00")
        code, out, err = self.main("rules", "--config", str(path))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("other_backend", out)
        self.assertEqual(self.status_of("1"), ("ready", 0))

    def test_run_reports_already_running(self):
        import fcntl
        path = self.config_file()
        lock = self.dir / "var" / "run.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, out, err = self.main("run", "--config", str(path), "--no-notify")
        self.assertEqual((code, out.strip()), (0, "Another run is in progress"))

    def test_run_notifies_about_a_model_problem_but_not_about_one_board(self):
        path = self.config_file()
        calls = []
        self.store.close()
        names = ("himalayas", "hn", "larajobs", "jobicy", "workingnomads", "wwr", "jobspresso", "remoteok", "remotive")
        def failing(prompt, cfg):
            raise cli.pipeline.assess.AssessError("usage limit")
        with mock.patch.object(cli.pipeline, "notify", side_effect=lambda *a, **k: calls.append((a, k))):
            self.main("run", "--config", str(path), http=FakeHttp({}), runner=failing, now=NOW,
                      sources={n: src(php(n)) if n == "hn" else src() for n in names})
            self.main("run", "--config", str(path), http=FakeHttp({}), runner=good_runner, now=NOW,
                      sources={n: boom if n == "hn" else src() for n in names})
        self.store = Store(":memory:")
        self.assertEqual(calls[0][1]["problems"],
                         ["The model did not answer, the check is put off until the next run"])
        self.assertEqual(calls[1][1]["problems"], [])

    def test_export_while_a_run_holds_the_lock(self):
        import fcntl
        path = self.config_file()
        lock = self.dir / "var" / "run.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, out, err = self.main("export", "--config", str(path))
        self.assertEqual((code, out.strip()), (0, "Another run is in progress"))
        self.assertFalse((self.dir / "out" / "vacancies.html").exists())

    def test_export_that_raises_is_one_line_and_code_1(self):
        path = self.config_file()
        with mock.patch.object(cli.export, "export", side_effect=OSError("disk\nfull")):
            code, out, err = self.main("export", "--config", str(path))
        self.assertEqual(code, 1)
        self.assertEqual(out.strip(), "Export: error: OSError: disk full")
        self.assertNotIn("Traceback", out + err)

    def test_export_rebuilds_files_from_the_database_and_prints_the_path(self):
        path = self.config_file()
        cfg_out = self.dir / "out"
        self.run_pipeline({"a": src(php("1"))})
        self.store.close()
        code, out, err = self.main("export", "--config", str(path))
        self.store = Store(":memory:")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), str(cfg_out / "vacancies.html"))
        self.assertTrue((cfg_out / "vacancies.html").exists())
        self.assertFalse((cfg_out / "vacancies.csv").exists())

    def test_export_makes_a_batch_of_what_was_never_exported(self):
        path = self.config_file()
        cfg_out = self.dir / "out"
        self.store.add(php("1"), "ready", "", "2026-12-15T09:00:00")
        vid = self.store.add(php("2"), "ready", "", "2026-12-15T09:00:00")
        self.store.save_verdict(vid, "accepted", "", {"contacts": []}, 70, [], "2026-12-15T09:00:00")
        self.store.close()
        code, out, err = self.main("export", "--config", str(path))
        self.store = Store(":memory:")
        self.assertEqual(code, 0)
        self.assertIn("Senior PHP Engineer", (cfg_out / "vacancies.html").read_text(encoding="utf-8"))
        self.assertEqual(len(list((cfg_out / "archive").glob("*.html"))), 1)

    def test_run_notifies_with_the_size_of_the_new_batch(self):
        path = self.config_file()
        self.store.close()
        with mock.patch.object(cli.pipeline.export, "export", return_value=7), \
                mock.patch.object(cli.pipeline, "notify") as notify:
            code, out, err = self.main("run", "--config", str(path), http=FakeHttp({}), runner=good_runner,
                                       now=NOW, sources={"himalayas": src(php("1"))})
        self.store = Store(":memory:")
        self.assertEqual(code, 0)
        self.assertEqual(notify.call_args.args[0], 7)

    def test_negative_max_batches_is_a_usage_error(self):
        code, out, err = self.main("run", "--max-batches", "-1")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
