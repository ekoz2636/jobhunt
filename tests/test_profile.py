import tempfile
import unittest
import zipfile
from pathlib import Path

from jobhunt.profile import ProfileError, load_profile

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def para(*runs: str) -> str:
    """One w:p; a run is text, or "\t" / "\n" for w:tab / w:br."""
    parts = []
    for r in runs:
        if r == "\t":
            parts.append("<w:r><w:tab/></w:r>")
        elif r == "\n":
            parts.append("<w:r><w:br/></w:r>")
        else:
            parts.append(f'<w:r><w:t xml:space="preserve">{r}</w:t></w:r>')
    return "<w:p>" + "".join(parts) + "</w:p>"


def document(body: str) -> str:
    return f'<?xml version="1.0"?><w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'


class LoadProfileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def docx(self, body: str | None, name="cv.docx") -> Path:
        path = self.dir / name
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            if body is not None:
                z.writestr("word/document.xml", document(body))
        return path

    def test_load_profile_drops_name_and_contact_lines(self):
        path = self.docx(
            para("Jane Doe")
            + para("Senior Backend Engineer (PHP)")
            + para("a@b.example · linkedin.com/in/x")
            + para("Summary")
        )
        self.assertEqual(load_profile(path), "Senior Backend Engineer (PHP)\nSummary")

    def test_first_paragraph_is_first_non_empty_and_empty_ones_are_skipped(self):
        path = self.docx(para() + para("  ") + para("Name") + para() + para("Body"))
        self.assertEqual(load_profile(path), "Body")

    def test_tab_and_br_count_as_one_space_and_text_is_stripped(self):
        path = self.docx(para("Name") + para("  Skills", "\t", "PHP", "\n", "SQL  "))
        self.assertEqual(load_profile(path), "Skills PHP SQL")

    def test_table_paragraphs_are_included_in_document_order(self):
        table = f"<w:tbl><w:tr><w:tc>{para('Cell A')}</w:tc><w:tc>{para('Cell B')}</w:tc></w:tr></w:tbl>"
        path = self.docx(para("Name") + para("Before") + table + para("After"))
        self.assertEqual(load_profile(path), "Before\nCell A\nCell B\nAfter")

    def test_contact_check_is_case_insensitive(self):
        path = self.docx(para("Name") + para("Me@Example.COM") + para("LinkedIn.com/in/me") + para("Keep"))
        self.assertEqual(load_profile(path), "Keep")

    def test_missing_file(self):
        missing = self.dir / "nope.docx"
        with self.assertRaises(ProfileError) as cm:
            load_profile(missing)
        self.assertIn(str(missing), str(cm.exception))

    def test_not_a_docx(self):
        path = self.dir / "bad.docx"
        path.write_text("plain text, not a zip")
        with self.assertRaises(ProfileError) as cm:
            load_profile(path)
        self.assertIn(str(path), str(cm.exception))

    def test_no_document_xml(self):
        path = self.docx(None)
        with self.assertRaises(ProfileError) as cm:
            load_profile(path)
        self.assertIn(str(path), str(cm.exception))

    def test_no_text_at_all(self):
        path = self.docx(para() + para("   "))
        with self.assertRaises(ProfileError) as cm:
            load_profile(path)
        self.assertIn(str(path), str(cm.exception))

    def test_broken_xml(self):
        path = self.dir / "broken.docx"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", "<w:document")
        with self.assertRaises(ProfileError):
            load_profile(path)
