import unittest

from jobhunt.sources import SOURCES, REMOTE_ONLY, FetchContext, telegram
from tests.fakes import FakeHttp

CUTOFF = "2026-09-01"
POST = ('<div class="tgme_widget_message" data-post="remote_php_jobs/542">'
        '<div class="tgme_widget_message_text js-message_text" dir="auto"><b>Company name</b>: Reiz Tech<br/>'
        '<b>Title</b>: Mid PHP Developer (Symfony)<br/><b>Salary</b>: €5,000-€5,800 gross per month<br/>'
        '<b>Location</b>: European Union</div><time datetime="2026-10-24T06:22:37+00:00">Oct 24</time></div>')
PLAIN = ('<div class="tgme_widget_message" data-post="remote_php_jobs/543">'
         '<div class="tgme_widget_message_text js-message_text" dir="auto">Senior Laravel developer wanted<br/>'
         'Remote, contract, PHP 8.3</div><time datetime="2026-10-26T06:24:35+00:00">Oct 26</time></div>')
EMPTY = ('<div class="tgme_widget_message" data-post="remote_php_jobs/544">'
         '<div class="tgme_widget_message_photo"></div><time datetime="2026-10-27T06:00:00+00:00">Oct 27</time></div>')
PAGE = f"<html><body>{POST}{PLAIN}{EMPTY}</body></html>"


class TelegramTest(unittest.TestCase):
    def test_structured_post(self):
        v = telegram.parse(POST, "remote_php_jobs")[0]
        self.assertEqual((v.source, v.source_id, v.url),
                         ("telegram", "remote_php_jobs/542", "https://t.me/remote_php_jobs/542"))
        self.assertEqual((v.company, v.title, v.salary, v.location),
                         ("Reiz Tech", "Mid PHP Developer (Symfony)", "€5,000-€5,800 gross per month", "European Union"))
        self.assertEqual(v.posted_at, "2026-10-24")
        self.assertIn("Mid PHP Developer (Symfony)", v.description)

    def test_unstructured_post_takes_the_first_line_as_title(self):
        v = telegram.parse(PLAIN, "remote_php_jobs")[0]
        self.assertEqual((v.title, v.company), ("Senior Laravel developer wanted", ""))
        self.assertIn("PHP 8.3", v.description)

    def test_long_first_line_is_cut(self):
        long_post = PLAIN.replace("Senior Laravel developer wanted", "x" * 300)
        self.assertEqual(len(telegram.parse(long_post, "remote_php_jobs")[0].title), telegram.TITLE_LIMIT)

    def test_post_without_text_is_skipped(self):
        self.assertEqual([v.source_id for v in telegram.parse(PAGE, "remote_php_jobs")],
                         ["remote_php_jobs/542", "remote_php_jobs/543"])

    def test_fetch_reads_every_channel(self):
        other = POST.replace("remote_php_jobs/542", "php_jobs_eu/7")
        http = FakeHttp({"https://t.me/s/remote_php_jobs": PAGE, "https://t.me/s/php_jobs_eu": other})
        ctx = FetchContext(http, CUTOFF, lambda s, i: False, telegram_channels=("remote_php_jobs", "php_jobs_eu"))
        self.assertEqual([v.source_id for v in telegram.fetch(ctx)],
                         ["remote_php_jobs/542", "remote_php_jobs/543", "php_jobs_eu/7"])

    def test_old_posts_are_dropped(self):
        http = FakeHttp({"https://t.me/s/remote_php_jobs": PAGE})
        ctx = FetchContext(http, "2026-10-25", lambda s, i: False, telegram_channels=("remote_php_jobs",))
        self.assertEqual([v.source_id for v in telegram.fetch(ctx)], ["remote_php_jobs/543"])

    def test_bad_channel_name_is_not_requested_and_reported_after_the_others(self):
        http = FakeHttp({"https://t.me/s/remote_php_jobs": PAGE})
        ctx = FetchContext(http, CUTOFF, lambda s, i: False, telegram_channels=("bad name/../x", "remote_php_jobs"))
        got = []
        with self.assertRaises(ValueError) as err:
            for v in telegram.fetch(ctx):
                got.append(v.source_id)
        self.assertEqual(http.calls, ["https://t.me/s/remote_php_jobs"])
        self.assertEqual(len(got), 2)
        self.assertIn("недопустимое имя канала", str(err.exception))

    def test_no_channels_means_no_requests(self):
        http = FakeHttp({})
        self.assertEqual(list(telegram.fetch(FetchContext(http, CUTOFF, lambda s, i: False))), [])
        self.assertEqual(http.calls, [])

    def test_registered_and_mixed(self):
        self.assertIs(SOURCES["telegram"], telegram.fetch)
        self.assertNotIn("telegram", REMOTE_ONLY)


if __name__ == "__main__":
    unittest.main()
