import unittest

from jobhunt.textutil import dedupe_key, html_to_text, iso_date


class TextutilTest(unittest.TestCase):
    def test_html_to_text_strips_tags_and_scripts(self):
        self.assertEqual(
            html_to_text("<p>Hi &amp; <b>bye</b></p><script>x()</script><ul><li>a</li><li>b</li></ul>"),
            "Hi & bye\na\nb",
        )

    def test_html_to_text_passes_plain_text(self):
        self.assertEqual(html_to_text("a  b\n\n\nc"), "a b\nc")

    def test_dedupe_key(self):
        self.assertEqual(dedupe_key("MailerLite, Inc.", " Senior PHP  Engineer "), "mailerlite inc|senior php engineer")
        self.assertEqual(dedupe_key("", "Senior PHP Engineer"), "")

    def test_iso_date(self):
        self.assertEqual(iso_date(1795719509), "2026-11-26")
        self.assertEqual(iso_date("2026-12-14T03:20:46+00:00"), "2026-12-14")
        self.assertEqual(iso_date("Mon, 14 Dec 2026 10:00:00 +0000"), "2026-12-14")
        self.assertEqual(iso_date("2026-12-11T20:18:13"), "2026-12-11")
        self.assertEqual(iso_date("garbage"), "")
        self.assertEqual(iso_date(None), "")
